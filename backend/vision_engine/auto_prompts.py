"""Automatic licence-checked open-vocabulary object prompts to seed SAM 2.1."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from PIL import Image

from schema.api import ObjectPromptItem, PromptPoint
from schema.brew_graph import ModelProvenance

from .decoder import RGBFrame

AUTO_PROMPT_LABELS: tuple[str, ...] = (
    "kettle",
    "dripper",
    "paper filter",
    "server",
    "scale",
    "grinder cup",
)

_NORMALIZED_TRACK_LABELS: dict[str, str] = {
    "kettle": "kettle",
    "dripper": "dripper",
    "paper filter": "paper_filter",
    "server": "server",
    "scale": "scale",
    "grinder cup": "grinder_cup",
}

OWLV2_MODEL_NAME = "google/owlv2-base-patch16-ensemble"
OWLV2_LICENCE = "Apache-2.0"

_DISALLOWED_TOKENS = ("agpl", "ultralytics", "yolo-world", "yolo11", "fastsam")


def validate_detector_licence(model_name: str, licence: str) -> None:
    """Enforce Phase 1 licence policy: reject AGPL / Ultralytics detectors before use."""
    combined = f"{model_name} {licence}".lower()
    for token in _DISALLOWED_TOKENS:
        if token in combined:
            raise ValueError(
                f"Detector {model_name!r} ({licence}) is excluded by licence policy ({token})."
            )


@dataclass(frozen=True)
class DetectedBox:
    """Normalized [x1, y1, x2, y2] detection in [0, 1] coordinates."""

    label: str
    box_xyxy: tuple[float, float, float, float]
    score: float


class ObjectBoxDetector(Protocol):
    """Abstract open-vocabulary bounding-box detector."""

    model_name: str
    model_licence: str

    def detect_boxes(
        self,
        frame: RGBFrame,
        labels: Sequence[str],
        *,
        score_threshold: float = 0.25,
    ) -> list[DetectedBox]: ...


class OWLv2Detector:
    """Apache-2.0 zero-shot open-vocabulary detector (``google/owlv2-base-patch16-ensemble``)."""

    model_name = OWLV2_MODEL_NAME
    model_licence = OWLV2_LICENCE

    def __init__(self, model_id: str = OWLV2_MODEL_NAME) -> None:
        self.model_name = model_id
        validate_detector_licence(self.model_name, self.model_licence)
        self._processor: Any = None
        self._model: Any = None
        self._device: str = "cpu"

    def _ensure_loaded(self) -> None:
        validate_detector_licence(self.model_name, self.model_licence)
        if self._model is not None and self._processor is not None:
            return
        try:
            import torch  # pyright: ignore[reportMissingImports]
            from transformers import (  # pyright: ignore[reportMissingImports]
                Owlv2ForObjectDetection,
                Owlv2Processor,
            )
        except ImportError as exc:
            raise RuntimeError(
                "OWLv2 requires 'torch' and 'transformers'. "
                "Install optional vision extras or use MockBoxDetector."
            ) from exc

        if torch.cuda.is_available():
            self._device = "cuda"
        elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            self._device = "mps"
        else:
            self._device = "cpu"
        self._processor = Owlv2Processor.from_pretrained(self.model_name)
        model: Any = Owlv2ForObjectDetection.from_pretrained(self.model_name)
        self._model = model.to(self._device)
        self._model.eval()

    def detect_boxes(
        self,
        frame: RGBFrame,
        labels: Sequence[str],
        *,
        score_threshold: float = 0.25,
    ) -> list[DetectedBox]:
        self._ensure_loaded()
        import torch  # pyright: ignore[reportMissingImports]

        pil_image = Image.fromarray(frame)
        w, h = pil_image.size
        inputs = self._processor(text=[list(labels)], images=pil_image, return_tensors="pt").to(
            self._device
        )
        with torch.no_grad():
            outputs = self._model(**inputs)

        target_sizes = torch.tensor([[h, w]], device=self._device)
        results = self._processor.post_process_object_detection(
            outputs=outputs,
            threshold=score_threshold,
            target_sizes=target_sizes,
        )[0]

        detected: list[DetectedBox] = []
        for score, label_idx, box in zip(
            results["scores"], results["labels"], results["boxes"], strict=True
        ):
            idx = int(label_idx)
            if idx < 0 or idx >= len(labels):
                continue
            x1, y1, x2, y2 = [float(v) for v in box.tolist()]
            norm_box = (
                max(0.0, min(1.0, x1 / max(1, w))),
                max(0.0, min(1.0, y1 / max(1, h))),
                max(0.0, min(1.0, x2 / max(1, w))),
                max(0.0, min(1.0, y2 / max(1, h))),
            )
            detected.append(
                DetectedBox(
                    label=labels[idx],
                    box_xyxy=norm_box,
                    score=float(score),
                )
            )
        return detected


class MockBoxDetector:
    """Deterministic CPU box detector for tests without OWLv2 weights."""

    model_name = "mock_owlv2"
    model_licence = "Apache-2.0"

    def __init__(
        self,
        detect_fn: Callable[[RGBFrame, Sequence[str], float], list[DetectedBox]] | None = None,
    ) -> None:
        self._detect_fn = detect_fn

    def detect_boxes(
        self,
        frame: RGBFrame,
        labels: Sequence[str],
        *,
        score_threshold: float = 0.25,
    ) -> list[DetectedBox]:
        if self._detect_fn is not None:
            return [
                box
                for box in self._detect_fn(frame, labels, score_threshold)
                if box.score >= score_threshold
            ]
        return []


@dataclass
class AutoPromptResult:
    """Automatic box-seeded prompts plus fallback flag and detector provenance."""

    prompts: list[ObjectPromptItem]
    needs_manual_prompts: bool
    provenance: list[ModelProvenance]


def detect_auto_prompts(
    frames: Sequence[RGBFrame],
    *,
    timestamps_s: Sequence[float] | None = None,
    detector: ObjectBoxDetector | None = None,
    labels: Sequence[str] = AUTO_PROMPT_LABELS,
    score_threshold: float = 0.25,
    gear_window_s: float = 3.0,
) -> AutoPromptResult:
    """Detect initial bounding-box prompts over the opening frames to seed SAM 2.1."""
    if not frames:
        return AutoPromptResult(prompts=[], needs_manual_prompts=True, provenance=[])

    active_detector: ObjectBoxDetector = detector or OWLv2Detector()
    validate_detector_licence(active_detector.model_name, active_detector.model_licence)

    # Sample up to 6 frames within the opening gear-shot window.
    candidate_indices: list[int] = []
    for idx in range(len(frames)):
        t_s = timestamps_s[idx] if timestamps_s and idx < len(timestamps_s) else idx * 0.1
        if t_s <= gear_window_s:
            candidate_indices.append(idx)
    if not candidate_indices:
        candidate_indices = [0]
    step = max(1, len(candidate_indices) // 6)
    sample_indices = candidate_indices[::step][:6]

    best_by_label: dict[str, tuple[int, DetectedBox]] = {}
    for frame_idx in sample_indices:
        boxes = active_detector.detect_boxes(
            frames[frame_idx],
            labels,
            score_threshold=score_threshold,
        )
        for box in boxes:
            if box.score < score_threshold:
                continue
            norm_name = _NORMALIZED_TRACK_LABELS.get(
                box.label.strip().lower(),
                box.label.strip().lower().replace(" ", "_"),
            )
            prev = best_by_label.get(norm_name)
            if prev is None or box.score > prev[1].score:
                best_by_label[norm_name] = (frame_idx, box)

    prompts: list[ObjectPromptItem] = []
    for norm_name, (frame_idx, box) in sorted(best_by_label.items()):
        x1, y1, x2, y2 = box.box_xyxy
        if x2 <= x1 or y2 <= y1:
            continue
        cx = round(max(0.0, min(1.0, (x1 + x2) / 2.0)), 4)
        cy = round(max(0.0, min(1.0, (y1 + y2) / 2.0)), 4)
        prompts.append(
            ObjectPromptItem(
                label=norm_name,
                frame=frame_idx,
                points=[PromptPoint(x=cx, y=cy, positive=True)],
                box=[round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)],
            )
        )

    has_core = any(p.label in ("dripper", "kettle") for p in prompts)
    needs_manual = len(prompts) == 0 or not has_core
    provenance = [
        ModelProvenance(
            name=active_detector.model_name,
            licence=active_detector.model_licence,
        )
    ]
    return AutoPromptResult(
        prompts=prompts,
        needs_manual_prompts=needs_manual,
        provenance=provenance,
    )
