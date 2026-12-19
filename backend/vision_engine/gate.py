"""Topology gate deciding which frames enter full TIPO proposal evaluation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from tipo import BoolMask, ComponentDecomposition, extract_components
from tipo.components import DEFAULT_MIN_COMPONENT_AREA_RATIO


@dataclass(frozen=True)
class GateDecision:
    """Output of the per-frame topology gate."""

    run_disassembly: bool
    run_assembly: bool
    components_by_obj: dict[int, ComponentDecomposition]

    @property
    def should_run_tipo(self) -> bool:
        return self.run_disassembly or self.run_assembly


def evaluate_topology_gate(
    masks_by_obj: Mapping[int, BoolMask],
    *,
    min_area_ratio: float = DEFAULT_MIN_COMPONENT_AREA_RATIO,
    ioa_threshold: float = 0.05,
) -> GateDecision:
    """Trigger TIPO only when an object splits into >=2 components or masks overlap > IoA."""
    components_by_obj: dict[int, ComponentDecomposition] = {}
    run_disassembly = False

    obj_ids = sorted(masks_by_obj.keys())
    for oid in obj_ids:
        decomp = extract_components(masks_by_obj[oid], min_area_ratio=min_area_ratio)
        components_by_obj[oid] = decomp
        if len(decomp.components) > 1:
            run_disassembly = True

    run_assembly = False
    areas = {oid: int(np.count_nonzero(masks_by_obj[oid])) for oid in obj_ids}
    for idx, oid_i in enumerate(obj_ids):
        area_i = areas[oid_i]
        if area_i == 0:
            continue
        mask_i = masks_by_obj[oid_i]
        for oid_j in obj_ids[idx + 1 :]:
            area_j = areas[oid_j]
            if area_j == 0:
                continue
            inter = int(np.count_nonzero(mask_i & masks_by_obj[oid_j]))
            if max(inter / area_i, inter / area_j) > ioa_threshold:
                run_assembly = True
                break
        if run_assembly:
            break

    return GateDecision(
        run_disassembly=run_disassembly,
        run_assembly=run_assembly,
        components_by_obj=components_by_obj,
    )
