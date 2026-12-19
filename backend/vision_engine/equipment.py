"""Zero-shot equipment identification from SAM 2.1 tracks using SigLIP (Apache 2.0)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
from PIL import Image

from schema.brew_graph import (
    DetectedEquipmentItem,
    EquipmentCategory,
    EquipmentSource,
    ModelProvenance,
    MyGearProfile,
)
from tipo import BoolMask

from .decoder import RGBFrame

SIGLIP_MODEL_NAME = "google/siglip-base-patch16-224"
SIGLIP_LICENCE = "Apache-2.0"
DEFAULT_CONFIDENCE_THRESHOLD = 0.6

BUILTIN_EQUIPMENT_CATALOG: dict[EquipmentCategory, list[str]] = {
    EquipmentCategory.DRIPPER: ["Origami", "Hario V60", "Hario Switch", "other"],
    EquipmentCategory.FILTER_SHAPE: ["cone", "wave"],
    EquipmentCategory.KETTLE: ["Fellow Stagg EKG", "Hario Buono", "other gooseneck"],
    EquipmentCategory.SCALE: ["Acaia", "Timemore", "Hario", "other"],
}

_PROMPT_TEMPLATES: dict[EquipmentCategory, str] = {
    EquipmentCategory.DRIPPER: "a photo of a {} coffee pour-over dripper",
    EquipmentCategory.FILTER_SHAPE: "a {} shaped coffee paper filter inside a dripper",
    EquipmentCategory.KETTLE: "a photo of a {} gooseneck pour-over kettle",
    EquipmentCategory.SCALE: "a photo of a {} digital coffee scale",
    EquipmentCategory.GRINDER: "a photo of a {} coffee grinder",
    EquipmentCategory.FILTER: "a photo of {} coffee paper filters",
    EquipmentCategory.OTHER: "a photo of {}",
}


class EquipmentClassifier(Protocol):
    """Abstract zero-shot image-text classifier over cropped object frames."""

    model_name: str
    model_licence: str

    def score_crops(
        self,
        crops: Sequence[Image.Image],
        candidate_labels: Sequence[str],
        *,
        category: EquipmentCategory,
    ) -> dict[str, float]: ...


def compute_crop_sharpness(crop_rgb: np.ndarray) -> float:
    """Compute gradient-variance sharpness score for an RGB crop (pure NumPy)."""
    if crop_rgb.size == 0 or crop_rgb.shape[0] < 4 or crop_rgb.shape[1] < 4:
        return 0.0
    gray = crop_rgb.astype(np.float32).mean(axis=2)
    dx = np.diff(gray, axis=1)
    dy = np.diff(gray, axis=0)
    return float(np.var(dx) + np.var(dy))


def extract_sharp_object_crops(
    frames: Sequence[RGBFrame],
    per_frame_masks: dict[int, dict[int, BoolMask]],
    per_frame_names: dict[int, dict[int, str]],
    *,
    timestamps_s: Sequence[float] | None = None,
    gear_window_s: float = 3.0,
    max_crops_per_object: int = 3,
    min_mask_pixels: int = 64,
) -> dict[str, list[Image.Image]]:
    """Select sharpest crops per object, preferring the opening 3 s gear-shot window."""
    window_candidates: dict[str, list[tuple[float, Image.Image]]] = {}
    fallback_candidates: dict[str, list[tuple[float, Image.Image]]] = {}

    for frame_idx, masks_map in sorted(per_frame_masks.items()):
        if frame_idx < 0 or frame_idx >= len(frames):
            continue
        frame = frames[frame_idx]
        h, w = int(frame.shape[0]), int(frame.shape[1])
        names_map = per_frame_names.get(frame_idx, {})
        t_s = (
            timestamps_s[frame_idx]
            if timestamps_s is not None and frame_idx < len(timestamps_s)
            else frame_idx * 0.1
        )
        in_window = t_s <= gear_window_s

        for obj_id, mask in masks_map.items():
            area = int(np.count_nonzero(mask))
            if area < min_mask_pixels:
                continue
            ys, xs = np.where(mask)
            y0, y1 = int(ys.min()), int(ys.max()) + 1
            x0, x1 = int(xs.min()), int(xs.max()) + 1
            pad_y = max(4, int(0.1 * (y1 - y0)))
            pad_x = max(4, int(0.1 * (x1 - x0)))
            cy0 = max(0, y0 - pad_y)
            cy1 = min(h, y1 + pad_y)
            cx0 = max(0, x0 - pad_x)
            cx1 = min(w, x1 + pad_x)

            crop_arr = frame[cy0:cy1, cx0:cx1]
            sharpness = compute_crop_sharpness(crop_arr)
            label = names_map.get(obj_id, f"object_{obj_id}")
            pil_crop = Image.fromarray(crop_arr)
            if in_window:
                window_candidates.setdefault(label, []).append((sharpness, pil_crop))
            fallback_candidates.setdefault(label, []).append((sharpness, pil_crop))

    selected: dict[str, list[Image.Image]] = {}
    for label, all_scored in fallback_candidates.items():
        preferred = window_candidates.get(label) or all_scored
        preferred.sort(key=lambda item: item[0], reverse=True)
        selected[label] = [img for _, img in preferred[:max_crops_per_object]]
    return selected


class SigLIPClassifier:
    """Zero-shot image-text classifier backed by ``google/siglip-base-patch16-224``."""

    model_name = SIGLIP_MODEL_NAME
    model_licence = SIGLIP_LICENCE

    def __init__(self, model_id: str = SIGLIP_MODEL_NAME) -> None:
        self.model_name = model_id
        self._model: Any = None
        self._processor: Any = None
        self._device: str = "cpu"

    def _ensure_loaded(self) -> None:
        if self._model is not None and self._processor is not None:
            return
        try:
            import torch  # pyright: ignore[reportMissingImports]
            from transformers import (  # pyright: ignore[reportMissingImports]
                AutoModel,
                AutoProcessor,
            )
        except ImportError as exc:
            raise RuntimeError(
                "SigLIP requires 'torch' and 'transformers'. "
                "Install vision extras or use MockEquipmentClassifier."
            ) from exc

        if torch.cuda.is_available():
            self._device = "cuda"
        elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            self._device = "mps"
        else:
            self._device = "cpu"
        self._processor = AutoProcessor.from_pretrained(self.model_name)
        self._model = AutoModel.from_pretrained(self.model_name).to(self._device)
        self._model.eval()

    def score_crops(
        self,
        crops: Sequence[Image.Image],
        candidate_labels: Sequence[str],
        *,
        category: EquipmentCategory,
    ) -> dict[str, float]:
        if not crops or not candidate_labels:
            return {}
        self._ensure_loaded()
        import torch  # pyright: ignore[reportMissingImports]

        template = _PROMPT_TEMPLATES.get(category, "a photo of {}")
        texts = [template.format(label) for label in candidate_labels]

        inputs = self._processor(
            text=texts,
            images=list(crops),
            padding="max_length",
            return_tensors="pt",
        ).to(self._device)
        with torch.no_grad():
            outputs = self._model(**inputs)
            logits_per_image = outputs.logits_per_image
            probs_per_image = torch.softmax(logits_per_image, dim=-1)
            avg_probs = probs_per_image.mean(dim=0).detach().cpu().tolist()

        return {label: float(prob) for label, prob in zip(candidate_labels, avg_probs, strict=True)}


class MockEquipmentClassifier:
    """Deterministic CPU classifier for testing equipment matching without SigLIP weights."""

    model_name = "mock_siglip"
    model_licence = "Apache-2.0"

    def __init__(
        self,
        score_fn: Callable[
            [Sequence[Image.Image], Sequence[str], EquipmentCategory], dict[str, float]
        ]
        | None = None,
    ) -> None:
        self._score_fn = score_fn

    def score_crops(
        self,
        crops: Sequence[Image.Image],
        candidate_labels: Sequence[str],
        *,
        category: EquipmentCategory,
    ) -> dict[str, float]:
        if not crops or not candidate_labels:
            return {}
        if self._score_fn is not None:
            return self._score_fn(crops, candidate_labels, category)
        # Uniform low-confidence scores by default so unknown threshold behavior is exercised.
        uniform = 1.0 / len(candidate_labels)
        return {label: uniform for label in candidate_labels}


def _track_categories(track_name: str) -> list[EquipmentCategory]:
    lower = track_name.lower()
    cats: list[EquipmentCategory] = []
    if any(tok in lower for tok in ("dripper", "origami", "v60", "switch")):
        cats.append(EquipmentCategory.DRIPPER)
        cats.append(EquipmentCategory.FILTER_SHAPE)
    if "filter" in lower and EquipmentCategory.FILTER_SHAPE not in cats:
        cats.append(EquipmentCategory.FILTER_SHAPE)
    if "kettle" in lower:
        cats.append(EquipmentCategory.KETTLE)
    if "scale" in lower:
        cats.append(EquipmentCategory.SCALE)
    return cats


def _gear_candidates(my_gear: MyGearProfile | None, category: EquipmentCategory) -> list[str]:
    if my_gear is None:
        return []
    mapping = {
        EquipmentCategory.DRIPPER: my_gear.drippers,
        EquipmentCategory.FILTER: my_gear.filters,
        EquipmentCategory.GRINDER: my_gear.grinders,
        EquipmentCategory.KETTLE: my_gear.kettles,
        EquipmentCategory.SCALE: my_gear.scales,
    }
    return [item.strip() for item in mapping.get(category, []) if item.strip()]


@dataclass
class EquipmentDetectionResult:
    """Detected equipment items plus model provenance."""

    items: list[DetectedEquipmentItem]
    provenance: list[ModelProvenance]


def detect_equipment(
    *,
    frames: Sequence[RGBFrame],
    per_frame_masks: dict[int, dict[int, BoolMask]],
    per_frame_names: dict[int, dict[int, str]],
    timestamps_s: Sequence[float] | None = None,
    my_gear: MyGearProfile | None = None,
    classifier: EquipmentClassifier | None = None,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> EquipmentDetectionResult:
    """Identify drippers, filter shapes, kettles, and scales from tracked object crops."""
    active_classifier: EquipmentClassifier = classifier or SigLIPClassifier()
    crops_by_track = extract_sharp_object_crops(
        frames,
        per_frame_masks,
        per_frame_names,
        timestamps_s=timestamps_s,
    )

    # Group crops by inferred equipment category
    crops_by_cat: dict[EquipmentCategory, list[Image.Image]] = {}
    for track_name, crops in crops_by_track.items():
        for cat in _track_categories(track_name):
            crops_by_cat.setdefault(cat, []).extend(crops)

    detected: list[DetectedEquipmentItem] = []
    for category, crops in crops_by_cat.items():
        user_candidates = _gear_candidates(my_gear, category)
        catalog_candidates = BUILTIN_EQUIPMENT_CATALOG.get(category, [])

        best_label = "unknown"
        best_conf = 0.0

        # 1. Try user's closed My Gear list first (more reliable than open catalog).
        if user_candidates:
            user_scores = active_classifier.score_crops(crops, user_candidates, category=category)
            if user_scores:
                top_label, top_conf = max(user_scores.items(), key=lambda kv: kv[1])
                best_label, best_conf = top_label, float(top_conf)

        # 2. Fall back to built-in catalog if My Gear was empty or below threshold.
        if best_conf < confidence_threshold and catalog_candidates:
            cat_scores = active_classifier.score_crops(crops, catalog_candidates, category=category)
            if cat_scores:
                top_label, top_conf = max(cat_scores.items(), key=lambda kv: kv[1])
                if float(top_conf) >= best_conf:
                    best_label, best_conf = top_label, float(top_conf)

        # 3. Apply confidence threshold; below threshold marks "unknown" for user confirmation.
        final_label = best_label if best_conf >= confidence_threshold else "unknown"
        detected.append(
            DetectedEquipmentItem(
                category=category,
                label=final_label,
                confidence=round(max(0.0, min(1.0, best_conf)), 4),
                source=EquipmentSource.DETECTED,
            )
        )

    provenance = [
        ModelProvenance(
            name=active_classifier.model_name,
            licence=active_classifier.model_licence,
        )
    ]
    return EquipmentDetectionResult(items=detected, provenance=provenance)
