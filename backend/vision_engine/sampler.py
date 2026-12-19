"""Single-point (K=1) sampling utilities for TIPO mask-decoder queries."""

from __future__ import annotations

import numpy as np

from tipo import BoolMask


def sample_single_points(
    component_mask: BoolMask,
    *,
    n_samples: int = 8,
    rng: np.random.Generator | None = None,
) -> list[tuple[int, int]]:
    """Sample ``n_samples`` independent single-point coordinates inside ``component_mask``.

    Per TIPO Table 5, keeping K=1 per query preserves decoder ambiguity so occluded
    intact objects reconstruct their full silhouette instead of collapsing on sub-parts.
    """
    ys, xs = np.where(component_mask)
    if len(xs) == 0:
        return []
    generator = rng or np.random.default_rng(0)
    chosen = generator.integers(0, len(xs), size=n_samples)
    return [(int(xs[i]), int(ys[i])) for i in chosen]
