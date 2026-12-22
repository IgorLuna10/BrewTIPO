"""Modular TrackerBackend interface: Sam21Tracker (MPS/CUDA) and MockTracker (CPU)."""

from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from schema.api import ObjectPromptItem
from tipo import BoolMask

from .decoder import RGBFrame
from .sampler import sample_single_points

DEFAULT_CHECKPOINTS_DIR = Path(__file__).resolve().parent.parent / "checkpoints"


def resolve_sam2_checkpoint(variant: str = "sam2.1_hiera_small") -> Path | None:
    """Return configured or default local SAM 2.1 checkpoint path if it exists."""
    env_path = os.environ.get("BREWTIPO_SAM2_CHECKPOINT")
    if env_path:
        candidate = Path(env_path).expanduser()
        return candidate if candidate.exists() else None
    filename = "sam2.1_hiera_base_plus.pt" if "base" in variant else "sam2.1_hiera_small.pt"
    default_path = DEFAULT_CHECKPOINTS_DIR / filename
    return default_path if default_path.exists() else None


def _select_torch_device(torch_mod: Any) -> str:
    if torch_mod.cuda.is_available():
        return "cuda"
    if hasattr(torch_mod.backends, "mps") and torch_mod.backends.mps.is_available():
        return "mps"
    return "cpu"


class TrackerBackend(Protocol):
    """Abstract video object tracker + single-point mask sampler."""

    model_name: str
    model_licence: str

    def initialize(
        self,
        frames: Sequence[RGBFrame],
        prompts: Sequence[ObjectPromptItem],
        *,
        analysis_fps: float,
    ) -> None: ...

    def iter_frames(self) -> Iterator[tuple[int, dict[int, BoolMask], dict[int, str]]]: ...

    def sample_point_union(
        self,
        frame_idx: int,
        component_mask: BoolMask,
        *,
        n_samples: int = 8,
        min_iou: float = 0.8,
    ) -> BoolMask: ...

    def register_object(self, frame_idx: int, obj_id: int, mask: BoolMask, name: str) -> None: ...

    def remove_object(self, obj_id: int) -> None: ...


@dataclass
class MockSyntheticObject:
    """Internal track state for deterministic CPU testing."""

    obj_id: int
    name: str
    start_frame: int
    cx: float
    cy: float
    radius: float
    box: tuple[float, float, float, float] | None = None
    active: bool = True


class MockTracker:
    """Deterministic CPU tracker generating synthetic circular masks from user prompts.

    Supports optional scripted split/merge callbacks for testing full pipeline
    transformations without SAM 2.1 weights.
    """

    model_name = "mock_tracker"
    model_licence = "Apache-2.0"

    def __init__(
        self,
        *,
        blob_radius_ratio: float = 0.12,
        frame_override_fn: Any = None,
    ) -> None:
        self._blob_radius_ratio = blob_radius_ratio
        self._frame_override_fn = frame_override_fn
        self._frames: list[RGBFrame] = []
        self._objects: dict[int, MockSyntheticObject] = {}
        self._custom_masks: dict[int, BoolMask] = {}
        self._sampled_overrides: dict[tuple[int, int], BoolMask] = {}
        self._rng = np.random.default_rng(0)

    def initialize(
        self,
        frames: Sequence[RGBFrame],
        prompts: Sequence[ObjectPromptItem],
        *,
        analysis_fps: float,
    ) -> None:
        del analysis_fps
        self._frames = list(frames)
        self._objects.clear()
        self._custom_masks.clear()
        for next_id, item in enumerate(sorted(prompts, key=lambda p: (p.frame, p.label))):
            pos_points = [pt for pt in item.points if pt.positive] or item.points
            cx = sum(pt.x for pt in pos_points) / len(pos_points)
            cy = sum(pt.y for pt in pos_points) / len(pos_points)
            box_tuple: tuple[float, float, float, float] | None = None
            if item.box is not None and len(item.box) == 4:
                box_tuple = (
                    float(item.box[0]),
                    float(item.box[1]),
                    float(item.box[2]),
                    float(item.box[3]),
                )
            self._objects[next_id] = MockSyntheticObject(
                obj_id=next_id,
                name=item.label,
                start_frame=item.frame,
                cx=cx,
                cy=cy,
                radius=self._blob_radius_ratio,
                box=box_tuple,
            )

    def _box_mask(
        self, height: int, width: int, box: tuple[float, float, float, float]
    ) -> BoolMask:
        x1 = max(0, min(width - 1, int(round(box[0] * width))))
        y1 = max(0, min(height - 1, int(round(box[1] * height))))
        x2 = max(x1 + 1, min(width, int(round(box[2] * width))))
        y2 = max(y1 + 1, min(height, int(round(box[3] * height))))
        mask = np.zeros((height, width), dtype=bool)
        mask[y1:y2, x1:x2] = True
        return np.ascontiguousarray(mask)

    def _circle_mask(
        self, height: int, width: int, cx: float, cy: float, r_norm: float
    ) -> BoolMask:
        yy, xx = np.ogrid[:height, :width]
        px = cx * width
        py = cy * height
        rad = max(4.0, r_norm * min(height, width))
        return np.ascontiguousarray(((xx - px) ** 2 + (yy - py) ** 2) <= rad**2)

    def iter_frames(self) -> Iterator[tuple[int, dict[int, BoolMask], dict[int, str]]]:
        if not self._frames:
            return
        h, w = int(self._frames[0].shape[0]), int(self._frames[0].shape[1])

        for frame_idx in range(len(self._frames)):
            if self._frame_override_fn is not None:
                override = self._frame_override_fn(frame_idx, h, w)
                if override is not None:
                    masks, names, sampled_map = override
                    for oid, s_mask in sampled_map.items():
                        self._sampled_overrides[(frame_idx, oid)] = s_mask
                    yield frame_idx, masks, names
                    continue

            masks: dict[int, BoolMask] = {}
            names: dict[int, str] = {}
            for oid, obj in list(self._objects.items()):
                if not obj.active or frame_idx < obj.start_frame:
                    continue
                if oid in self._custom_masks:
                    masks[oid] = self._custom_masks[oid]
                elif obj.box is not None:
                    masks[oid] = self._box_mask(h, w, obj.box)
                else:
                    masks[oid] = self._circle_mask(h, w, obj.cx, obj.cy, obj.radius)
                names[oid] = obj.name
            yield frame_idx, masks, names

    def sample_point_union(
        self,
        frame_idx: int,
        component_mask: BoolMask,
        *,
        n_samples: int = 8,
        min_iou: float = 0.8,
    ) -> BoolMask:
        del min_iou
        points = sample_single_points(component_mask, n_samples=n_samples, rng=self._rng)
        if not points:
            return np.zeros_like(component_mask, dtype=bool)
        for (_, _oid), override_mask in self._sampled_overrides.items():
            # Match override if sampled point falls inside it
            px, py = points[0]
            if override_mask[py, px]:
                return np.ascontiguousarray(override_mask)
        return np.ascontiguousarray(component_mask.copy())

    def register_object(self, frame_idx: int, obj_id: int, mask: BoolMask, name: str) -> None:
        ys, xs = np.where(mask)
        h, w = mask.shape
        cx = float(xs.mean() / w) if len(xs) else 0.5
        cy = float(ys.mean() / h) if len(ys) else 0.5
        self._objects[obj_id] = MockSyntheticObject(
            obj_id=obj_id,
            name=name,
            start_frame=frame_idx,
            cx=cx,
            cy=cy,
            radius=self._blob_radius_ratio,
        )
        self._custom_masks[obj_id] = np.ascontiguousarray(mask.copy())

    def remove_object(self, obj_id: int) -> None:
        if obj_id in self._objects:
            self._objects[obj_id].active = False


class Sam21Tracker:
    """SAM 2.1 video predictor + single-point image decoder wrapper (MPS/CUDA/CPU)."""

    model_licence = "Apache-2.0"

    def __init__(self, variant: str = "sam2.1_hiera_small") -> None:
        self.model_name = variant
        self._frames: list[RGBFrame] = []
        self._prompts: list[ObjectPromptItem] = []
        self._predictor: Any = None
        self._image_predictor: Any = None
        self._state: Any = None
        self._cached_image_frame_idx: int | None = None

    def _load_models(self) -> None:
        try:
            import torch  # pyright: ignore[reportMissingImports]
            from sam2.build_sam import (  # pyright: ignore[reportMissingImports]
                build_sam2,
                build_sam2_video_predictor,
            )
            from sam2.sam2_image_predictor import (  # pyright: ignore[reportMissingImports]
                SAM2ImagePredictor,
            )
        except ImportError as exc:
            raise RuntimeError(
                "SAM 2.1 runtime dependencies ('torch' and 'sam2') are not installed. "
                "Install optional vision extras or run with tracker='mock' for testing."
            ) from exc

        checkpoint_path = resolve_sam2_checkpoint(self.model_name)
        config_name = os.environ.get(
            "BREWTIPO_SAM2_CONFIG",
            "configs/sam2.1/sam2.1_hiera_s.yaml"
            if "small" in self.model_name
            else "configs/sam2.1/sam2.1_hiera_b+.yaml",
        )
        if checkpoint_path is None:
            raise RuntimeError(
                "SAM 2.1 checkpoint not found. Run 'uv run python scripts/setup_vision.py' "
                "or set BREWTIPO_SAM2_CHECKPOINT to a valid Apache-2.0 SAM 2.1 .pt file."
            )

        device = _select_torch_device(torch)
        self._predictor = build_sam2_video_predictor(
            config_name, str(checkpoint_path), device=device
        )
        image_model = build_sam2(config_name, str(checkpoint_path), device=device)
        self._image_predictor = SAM2ImagePredictor(image_model)

    def initialize(
        self,
        frames: Sequence[RGBFrame],
        prompts: Sequence[ObjectPromptItem],
        *,
        analysis_fps: float,
    ) -> None:
        del analysis_fps
        self._frames = list(frames)
        self._prompts = list(prompts)
        self._names: dict[int, str] = {}
        self._state = None
        self._cached_image_frame_idx = None
        if not self._frames or not self._prompts:
            return

        self._load_models()

        import tempfile

        import torch  # pyright: ignore[reportMissingImports]
        from PIL import Image

        self._tmp_dir = tempfile.TemporaryDirectory(prefix="brewtipo_sam2_")
        for idx, rgb in enumerate(self._frames):
            Image.fromarray(rgb).save(os.path.join(self._tmp_dir.name, f"{idx:05d}.jpg"))

        h, w = int(self._frames[0].shape[0]), int(self._frames[0].shape[1])
        with torch.inference_mode():
            self._state = self._predictor.init_state(video_path=self._tmp_dir.name)
            for oid, item in enumerate(self._prompts):
                self._names[oid] = item.label
                coords = np.array([[pt.x * w, pt.y * h] for pt in item.points], dtype=np.float32)
                labels = np.array([1 if pt.positive else 0 for pt in item.points], dtype=np.int32)
                box_arr = (
                    np.array(
                        [
                            item.box[0] * w,
                            item.box[1] * h,
                            item.box[2] * w,
                            item.box[3] * h,
                        ],
                        dtype=np.float32,
                    )
                    if item.box is not None and len(item.box) == 4
                    else None
                )
                self._predictor.add_new_points_or_box(
                    inference_state=self._state,
                    frame_idx=item.frame,
                    obj_id=oid,
                    points=coords,
                    labels=labels,
                    box=box_arr,
                )

    def iter_frames(self) -> Iterator[tuple[int, dict[int, BoolMask], dict[int, str]]]:
        if not self._frames:
            return
        if self._state is None or not self._prompts:
            for f_idx in range(len(self._frames)):
                yield f_idx, {}, {}
            return

        import torch  # pyright: ignore[reportMissingImports]

        self._dirty = False
        idx = 0
        total = len(self._frames)
        try:
            with torch.inference_mode():
                while idx < total:
                    self._dirty = False
                    stepped = False
                    for f_idx, obj_ids, mask_logits in self._predictor.propagate_in_video(
                        self._state,
                        start_frame_idx=idx,
                        max_frame_num_to_track=total - idx,
                    ):
                        masks: dict[int, BoolMask] = {}
                        names: dict[int, str] = {}
                        for i, oid in enumerate(obj_ids):
                            oid_int = int(oid)
                            masks[oid_int] = np.ascontiguousarray(
                                (mask_logits[i, 0] > 0.0).cpu().numpy()
                            )
                            names[oid_int] = self._names.get(oid_int, f"object_{oid_int}")
                        yield int(f_idx), masks, names
                        idx = int(f_idx) + 1
                        stepped = True
                        if self._dirty:
                            break
                    if not stepped:
                        break
        finally:
            if hasattr(self, "_tmp_dir") and self._tmp_dir is not None:
                self._tmp_dir.cleanup()
                self._tmp_dir = None
            if hasattr(torch, "mps") and hasattr(torch.mps, "empty_cache"):
                torch.mps.empty_cache()

    def sample_point_union(
        self,
        frame_idx: int,
        component_mask: BoolMask,
        *,
        n_samples: int = 8,
        min_iou: float = 0.8,
    ) -> BoolMask:
        points = sample_single_points(component_mask, n_samples=n_samples)
        if not points:
            return np.zeros_like(component_mask, dtype=bool)
        import torch  # pyright: ignore[reportMissingImports]

        with torch.inference_mode():
            if self._cached_image_frame_idx != frame_idx:
                self._image_predictor.set_image(self._frames[frame_idx])
                self._cached_image_frame_idx = frame_idx
            union = np.zeros_like(component_mask, dtype=bool)
            for px, py in points:
                masks, scores, _ = self._image_predictor.predict(
                    point_coords=np.array([[px, py]], dtype=np.float32),
                    point_labels=np.array([1], dtype=np.int32),
                    multimask_output=True,
                )
                best_idx = int(np.argmax(scores))
                if float(scores[best_idx]) >= min_iou:
                    union |= masks[best_idx].astype(bool)
        return np.ascontiguousarray(union if np.any(union) else component_mask)

    def register_object(self, frame_idx: int, obj_id: int, mask: BoolMask, name: str) -> None:
        import torch  # pyright: ignore[reportMissingImports]

        self._names[obj_id] = name
        self._dirty = True
        with torch.inference_mode():
            self._predictor.add_new_mask(
                inference_state=self._state,
                frame_idx=frame_idx,
                obj_id=obj_id,
                mask=mask.astype(np.uint8),
            )

    def remove_object(self, obj_id: int) -> None:
        self._names.pop(obj_id, None)
        self._dirty = True
        self._predictor.remove_object(self._state, obj_id)
