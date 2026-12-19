"""Connected-component extraction and pixel-mask recall primitives for TIPO."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage  # pyright: ignore[reportMissingTypeStubs]

BoolMask = NDArray[np.bool_]
IntMask = NDArray[np.int32]

DEFAULT_MIN_COMPONENT_AREA_RATIO: float = 2e-4  # 0.02% of image area (Appendix B.1)


def to_bool_mask(mask: Any) -> BoolMask:
    """Convert a 2D array or tensor-like mask into a contiguous boolean ``(H, W)`` array."""
    if hasattr(mask, "detach") and hasattr(mask, "cpu") and hasattr(mask, "numpy"):
        arr = mask.detach().cpu().numpy()
    else:
        arr = np.asarray(mask)

    if arr.ndim == 3 and arr.shape[0] == 1:
        arr = arr[0]
    if arr.ndim != 2:
        raise ValueError(f"Expected 2D mask (H, W), got shape {arr.shape}")
    if arr.shape[0] == 0 or arr.shape[1] == 0:
        raise ValueError(f"Mask dimensions must be non-empty, got shape {arr.shape}")

    return np.ascontiguousarray(arr.astype(bool))


def validate_same_shape(masks: list[BoolMask]) -> tuple[int, int]:
    """Ensure every mask in ``masks`` shares the exact same ``(H, W)`` shape."""
    if not masks:
        raise ValueError("At least one mask is required")
    expected_shape = masks[0].shape
    for mask in masks[1:]:
        if mask.shape != expected_shape:
            raise ValueError(
                f"All masks must share the same shape; expected {expected_shape}, got {mask.shape}"
            )
    return expected_shape


@dataclass(frozen=True)
class ComponentDecomposition:
    """Result of connected-component decomposition on a binary object mask."""

    labeled_mask: IntMask
    components: dict[int, BoolMask]
    filtered_fragment_count: int


def extract_components(
    mask: Any,
    min_area_ratio: float = DEFAULT_MIN_COMPONENT_AREA_RATIO,
    connectivity: int = 8,
) -> ComponentDecomposition:
    """Decompose a binary mask into spatially disjoint connected components.

    Components with area strictly below ``H * W * min_area_ratio`` (default 0.02%
    of image resolution, per Appendix B.1) are filtered out as noise. Surviving
    components are labeled ``1..K`` ordered deterministically by descending area.
    """
    if min_area_ratio < 0.0 or min_area_ratio >= 1.0:
        raise ValueError(f"min_area_ratio must be in [0, 1), got {min_area_ratio}")
    if connectivity not in (4, 8):
        raise ValueError(f"connectivity must be 4 or 8, got {connectivity}")

    bool_mask = to_bool_mask(mask)
    structure = (
        np.ones((3, 3), dtype=np.int32)
        if connectivity == 8
        else np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=np.int32)
    )
    label_fn = cast(
        Callable[[BoolMask, IntMask], tuple[NDArray[np.int32], int]],
        ndimage.label,  # pyright: ignore[reportUnknownMemberType]
    )
    raw_labels, num_features = label_fn(bool_mask, structure)
    if num_features == 0:
        return ComponentDecomposition(
            labeled_mask=np.zeros(bool_mask.shape, dtype=np.int32),
            components={},
            filtered_fragment_count=0,
        )

    min_pixels = bool_mask.size * min_area_ratio
    areas = np.bincount(raw_labels.ravel())

    surviving: list[tuple[int, int, int, int]] = []
    filtered_count = 0
    for raw_id in range(1, num_features + 1):
        area = int(areas[raw_id])
        if area < min_pixels:
            filtered_count += 1
            continue
        ys, xs = np.where(raw_labels == raw_id)
        surviving.append((-area, int(ys[0]), int(xs[0]), raw_id))

    surviving.sort()

    labeled_out = np.zeros(bool_mask.shape, dtype=np.int32)
    components: dict[int, BoolMask] = {}
    for new_id, (_, _, _, raw_id) in enumerate(surviving, start=1):
        comp_mask = np.ascontiguousarray(raw_labels == raw_id)
        labeled_out[comp_mask] = new_id
        components[new_id] = comp_mask

    return ComponentDecomposition(
        labeled_mask=labeled_out,
        components=components,
        filtered_fragment_count=filtered_count,
    )


def mask_recall(a: Any, b: Any) -> float:
    """Compute mask recall R(a, b) = |a ∩ b| / |a|, returning 0.0 when |a| == 0."""
    mask_a = to_bool_mask(a)
    mask_b = to_bool_mask(b)
    if mask_a.shape != mask_b.shape:
        raise ValueError(f"Mask shape mismatch: {mask_a.shape} vs {mask_b.shape}")

    area_a = int(np.count_nonzero(mask_a))
    if area_a == 0:
        return 0.0
    intersection = int(np.count_nonzero(mask_a & mask_b))
    return float(intersection / area_a)
