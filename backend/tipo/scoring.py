"""TIPO proposal scoring: fast cached-subset engine + brute-force test oracle.

Implements exact Eqs. (5)-(7) from "Taking Apart and Putting Together: Tracking
Objects Through Physical Transformations" (arXiv:2611.27398v1):

* Disassembly inner/external recall (Phi_in, Phi_ex) and score D(h).
* Assembly inner/external recall (Psi_in, Psi_ex) and score A(g).
* Fast scoring via disjoint-component intersection counts, incremental 2^n
  sampled-mask subset unions, and 2^n - 1 block-score caching across B_7 = 877.
* Brute-force oracle evaluators retained for property testing.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .components import BoolMask, mask_recall, to_bool_mask, validate_same_shape
from .partitions import (
    DEFAULT_MAX_INTERACTING_OBJECTS,
    bell_number,
    generate_set_partitions,
    index_partitions_as_bitmasks,
)

DEFAULT_JUDGE_THRESHOLD: float = 0.5
DEFAULT_NO_JUDGE_THRESHOLD: float = 0.8
DEFAULT_ASSEMBLY_OVERLAP_THRESHOLD: float = 0.05


def _normalize_mask_mapping(masks: Mapping[int, Any]) -> dict[int, BoolMask]:
    normalized = {int(key): to_bool_mask(val) for key, val in masks.items()}
    if normalized:
        validate_same_shape(list(normalized.values()))
    return normalized


def _validate_partition(partition: Sequence[Sequence[int]], expected_ids: set[int]) -> None:
    seen: list[int] = []
    for group in partition:
        if not group:
            raise ValueError("Partition cannot contain empty groups")
        seen.extend(int(item) for item in group)
    if len(seen) != len(set(seen)):
        raise ValueError("Partition contains duplicate IDs across groups")
    if set(seen) != expected_ids:
        raise ValueError(
            f"Partition IDs {sorted(seen)} do not match expected IDs {sorted(expected_ids)}"
        )


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def phi_in(
    group_component_ids: Sequence[int],
    component_masks: Mapping[int, Any],
    sampled_masks: Mapping[int, Any],
) -> float:
    """Disassembly Inner Recall Phi_in(C_n) (Eq. 6)."""
    if not group_component_ids:
        raise ValueError("group_component_ids must be non-empty")
    comp_map = _normalize_mask_mapping(component_masks)
    samp_map = _normalize_mask_mapping(sampled_masks)
    validate_same_shape(list(comp_map.values()) + list(samp_map.values()))

    missing_comp = [cid for cid in group_component_ids if cid not in comp_map]
    missing_samp = [cid for cid in group_component_ids if cid not in samp_map]
    if missing_comp or missing_samp:
        raise KeyError(f"Missing masks: comp={missing_comp}, samp={missing_samp}")

    group_union = np.logical_or.reduce([comp_map[cid] for cid in group_component_ids])
    if not np.any(group_union):
        return 0.0

    recalls = [mask_recall(group_union, samp_map[cid]) for cid in group_component_ids]
    return float(sum(recalls) / len(group_component_ids))


def phi_ex(
    group_component_ids: Sequence[int],
    component_masks: Mapping[int, Any],
    sampled_masks: Mapping[int, Any],
) -> float:
    """Disassembly External Recall Phi_ex(C_n) (Eq. 7)."""
    if not group_component_ids:
        raise ValueError("group_component_ids must be non-empty")
    comp_map = _normalize_mask_mapping(component_masks)
    samp_map = _normalize_mask_mapping(sampled_masks)
    validate_same_shape(list(comp_map.values()) + list(samp_map.values()))

    group_set = set(group_component_ids)
    missing_comp = [cid for cid in group_set if cid not in comp_map]
    missing_samp = [cid for cid in group_set if cid not in samp_map]
    if missing_comp or missing_samp:
        raise KeyError(f"Missing masks: comp={missing_comp}, samp={missing_samp}")

    external_ids = [cid for cid in comp_map if cid not in group_set]
    if not external_ids:
        return 0.0

    external_union = np.logical_or.reduce([comp_map[cid] for cid in external_ids])
    sampled_union = np.logical_or.reduce([samp_map[cid] for cid in group_component_ids])
    return mask_recall(external_union, sampled_union)


def score_disassembly_proposal(
    partition: Sequence[Sequence[int]],
    component_masks: Mapping[int, Any],
    sampled_masks: Mapping[int, Any],
) -> float:
    """Score disassembly proposal D(h) = prod_{C_n in h} Phi_in(C_n) * (1 - Phi_ex(C_n))."""
    comp_map = _normalize_mask_mapping(component_masks)
    samp_map = _normalize_mask_mapping(sampled_masks)
    _validate_partition(partition, set(comp_map.keys()))
    validate_same_shape(list(comp_map.values()) + list(samp_map.values()))
    return _score_disassembly_direct(partition, comp_map, samp_map)


def _phi_in_bool(
    group: Sequence[int],
    comp_map: dict[int, BoolMask],
    samp_map: dict[int, BoolMask],
) -> float:
    group_union = np.logical_or.reduce([comp_map[cid] for cid in group])
    area_union = int(np.count_nonzero(group_union))
    if area_union == 0:
        return 0.0
    acc = 0.0
    for cid in group:
        acc += int(np.count_nonzero(group_union & samp_map[cid])) / area_union
    return acc / len(group)


def _phi_ex_bool(
    group: Sequence[int],
    comp_map: dict[int, BoolMask],
    samp_map: dict[int, BoolMask],
) -> float:
    group_set = set(group)
    external_ids = [cid for cid in comp_map if cid not in group_set]
    if not external_ids:
        return 0.0
    external_union = np.logical_or.reduce([comp_map[cid] for cid in external_ids])
    ext_area = int(np.count_nonzero(external_union))
    if ext_area == 0:
        return 0.0
    sampled_union = np.logical_or.reduce([samp_map[cid] for cid in group])
    return int(np.count_nonzero(external_union & sampled_union)) / ext_area


def _score_disassembly_direct(
    partition: Sequence[Sequence[int]],
    comp_map: dict[int, BoolMask],
    samp_map: dict[int, BoolMask],
) -> float:
    total = 1.0
    for group in partition:
        inner = _phi_in_bool(group, comp_map, samp_map)
        ext = _phi_ex_bool(group, comp_map, samp_map)
        total *= _clamp01(inner * (1.0 - ext))
    return float(total)


def psi_in(
    group_object_ids: Sequence[int],
    sampled_masks: Mapping[int, Any],
) -> float:
    """Assembly Inner Recall Psi_in(O_n) (Eq. 6)."""
    if not group_object_ids:
        raise ValueError("group_object_ids must be non-empty")
    samp_map = _normalize_mask_mapping(sampled_masks)
    missing = [oid for oid in group_object_ids if oid not in samp_map]
    if missing:
        raise KeyError(f"Missing sampled masks for object IDs: {missing}")
    return _psi_in_bool(group_object_ids, samp_map)


def _psi_in_bool(group: Sequence[int], samp_map: dict[int, BoolMask]) -> float:
    total = 0.0
    for oid_i in group:
        mask_i = samp_map[oid_i]
        area_i = int(np.count_nonzero(mask_i))
        if area_i == 0:
            continue
        prod = 1.0
        for oid_j in group:
            if oid_i == oid_j:
                continue
            inter = int(np.count_nonzero(mask_i & samp_map[oid_j]))
            prod *= inter / area_i
            if prod == 0.0:
                break
        total += prod
    return total / len(group)


def psi_ex(
    group_object_ids: Sequence[int],
    sampled_masks: Mapping[int, Any],
) -> float:
    """Assembly External Recall Psi_ex(O_n) (Eq. 7)."""
    if not group_object_ids:
        raise ValueError("group_object_ids must be non-empty")
    samp_map = _normalize_mask_mapping(sampled_masks)
    missing = [oid for oid in group_object_ids if oid not in samp_map]
    if missing:
        raise KeyError(f"Missing sampled masks for object IDs: {missing}")
    return _psi_ex_bool(group_object_ids, samp_map)


def _psi_ex_bool(group: Sequence[int], samp_map: dict[int, BoolMask]) -> float:
    group_set = set(group)
    external_ids = [oid for oid in samp_map if oid not in group_set]
    if not external_ids:
        return 0.0
    external_union = np.logical_or.reduce([samp_map[oid] for oid in external_ids])
    ext_area = int(np.count_nonzero(external_union))
    if ext_area == 0:
        return 0.0
    group_union = np.logical_or.reduce([samp_map[oid] for oid in group])
    return int(np.count_nonzero(external_union & group_union)) / ext_area


def score_assembly_proposal(
    partition: Sequence[Sequence[int]],
    sampled_masks: Mapping[int, Any],
) -> float:
    """Score assembly proposal A(g) = prod_{O_n in g} Psi_in(O_n) * (1 - Psi_ex(O_n))."""
    samp_map = _normalize_mask_mapping(sampled_masks)
    _validate_partition(partition, set(samp_map.keys()))
    return _score_assembly_direct(partition, samp_map)


def _score_assembly_direct(
    partition: Sequence[Sequence[int]],
    samp_map: dict[int, BoolMask],
) -> float:
    total = 1.0
    for group in partition:
        inner = _psi_in_bool(group, samp_map)
        ext = _psi_ex_bool(group, samp_map)
        total *= _clamp01(inner * (1.0 - ext))
    return float(total)


@dataclass(frozen=True)
class ScoredProposal:
    """A single evaluated partition proposal and its TIPO score."""

    partition: list[list[int]]
    score: float


@dataclass(frozen=True)
class DisassemblyEvaluation:
    """Result of Bell-bounded disassembly evaluation on one tracked object."""

    best_partition: list[list[int]]
    best_score: float
    intact_score: float
    triggered: bool
    threshold: float
    proposals_evaluated: int
    capped_by_bound: bool
    top_proposals: list[ScoredProposal]


@dataclass(frozen=True)
class AssemblyEvaluation:
    """Result of overlap-filtered, Bell-bounded assembly evaluation across tracked objects."""

    best_partition: list[list[int]]
    best_score: float
    no_merge_score: float
    triggered: bool
    threshold: float
    interacting_object_ids: list[int]
    proposals_evaluated: int
    capped_by_bound: bool
    top_proposals: list[ScoredProposal]


def _bitmask_to_partition(bitmasks: tuple[int, ...], ids: list[int]) -> list[list[int]]:
    n = len(ids)
    return [[ids[i] for i in range(n) if mask & (1 << i)] for mask in bitmasks]


def _build_incremental_unions(masks: list[BoolMask]) -> list[BoolMask]:
    """Build U[S] = U[S \\ {min S}] | masks[min S] for all 2^n subsets."""
    n = len(masks)
    shape = masks[0].shape
    unions: list[BoolMask] = [np.zeros(shape, dtype=bool)]
    for subset in range(1, 1 << n):
        lsb = subset & -subset
        lsb_idx = lsb.bit_length() - 1
        prev = subset ^ lsb
        unions.append(unions[prev] | masks[lsb_idx])
    return unions


def _precompute_disassembly_block_scores(
    comp_list: list[BoolMask],
    samp_list: list[BoolMask],
) -> list[float]:
    """Compute exact Phi_in(S) * (1 - Phi_ex(S)) for every non-empty subset bitmask."""
    n = len(comp_list)
    num_subsets = 1 << n
    block_scores = [0.0] * num_subsets
    samp_unions = _build_incremental_unions(samp_list)

    comp_areas = [int(np.count_nonzero(m)) for m in comp_list]
    total_union = np.logical_or.reduce(comp_list)
    is_disjoint = int(np.count_nonzero(total_union)) == sum(comp_areas)

    if is_disjoint:
        # Disjointness identity (ARCHITECTURE.md §4):
        # |union(C) & s_i| = sum |c_j & s_i| and |union(C)| = sum |c_j|
        flat_labels = np.zeros(total_union.size, dtype=np.int32)
        for idx, comp_mask in enumerate(comp_list, start=1):
            flat_labels[comp_mask.ravel()] = idx

        inter_mat = np.zeros((n, n), dtype=np.int64)
        for i, samp_mask in enumerate(samp_list):
            counts = np.bincount(flat_labels[samp_mask.ravel()], minlength=n + 1)
            inter_mat[:, i] = counts[1:]

        ext_leak_mat = np.zeros((num_subsets, n), dtype=np.int64)
        for subset in range(1, num_subsets):
            counts = np.bincount(flat_labels[samp_unions[subset].ravel()], minlength=n + 1)
            ext_leak_mat[subset, :] = counts[1:]

        comp_areas_arr = np.asarray(comp_areas, dtype=np.int64)
        all_bits = num_subsets - 1

        for subset in range(1, num_subsets):
            indices = [idx for idx in range(n) if subset & (1 << idx)]
            union_area = int(comp_areas_arr[indices].sum())
            if union_area == 0:
                inner = 0.0
            else:
                col_sums = inter_mat[np.ix_(indices, indices)].sum(axis=0)
                inner = float(col_sums.sum() / (union_area * len(indices)))

            ext_mask_bits = all_bits ^ subset
            if ext_mask_bits == 0:
                ext = 0.0
            else:
                ext_indices = [idx for idx in range(n) if ext_mask_bits & (1 << idx)]
                ext_area = int(comp_areas_arr[ext_indices].sum())
                if ext_area == 0:
                    ext = 0.0
                else:
                    ext_inter = int(ext_leak_mat[subset, ext_indices].sum())
                    ext = float(ext_inter / ext_area)

            block_scores[subset] = _clamp01(inner * (1.0 - ext))
        return block_scores

    # Fallback for overlapping manual component masks: build exact component subset unions.
    comp_unions = _build_incremental_unions(comp_list)
    all_bits = num_subsets - 1
    for subset in range(1, num_subsets):
        indices = [idx for idx in range(n) if subset & (1 << idx)]
        grp_union = comp_unions[subset]
        union_area = int(np.count_nonzero(grp_union))
        if union_area == 0:
            inner = 0.0
        else:
            acc = 0.0
            for idx in indices:
                acc += int(np.count_nonzero(grp_union & samp_list[idx])) / union_area
            inner = acc / len(indices)

        ext_bits = all_bits ^ subset
        if ext_bits == 0:
            ext = 0.0
        else:
            ext_union = comp_unions[ext_bits]
            ext_area = int(np.count_nonzero(ext_union))
            if ext_area == 0:
                ext = 0.0
            else:
                ext = int(np.count_nonzero(ext_union & samp_unions[subset])) / ext_area

        block_scores[subset] = _clamp01(inner * (1.0 - ext))

    return block_scores


def _precompute_assembly_block_scores(
    cand_masks: list[BoolMask],
    non_overlapping_union: BoolMask,
) -> list[float]:
    """Compute exact Psi_in(S) * (1 - Psi_ex(S)) for every non-empty candidate subset."""
    n = len(cand_masks)
    num_subsets = 1 << n
    block_scores = [0.0] * num_subsets

    areas = [int(np.count_nonzero(m)) for m in cand_masks]
    recall_mat = np.zeros((n, n), dtype=np.float64)
    for i in range(n):
        if areas[i] == 0:
            continue
        recall_mat[i, i] = 1.0
        for j in range(i + 1, n):
            if areas[j] == 0:
                continue
            inter = int(np.count_nonzero(cand_masks[i] & cand_masks[j]))
            recall_mat[i, j] = inter / areas[i]
            recall_mat[j, i] = inter / areas[j]

    samp_unions = _build_incremental_unions(cand_masks)
    has_non_overlapping = bool(np.any(non_overlapping_union))
    all_bits = num_subsets - 1

    for subset in range(1, num_subsets):
        indices = [idx for idx in range(n) if subset & (1 << idx)]
        inner_sum = 0.0
        for i in indices:
            if areas[i] == 0:
                continue
            row_prod = 1.0
            for j in indices:
                if i == j:
                    continue
                row_prod *= float(recall_mat[i, j])
                if row_prod == 0.0:
                    break
            inner_sum += row_prod
        inner = inner_sum / len(indices)

        ext_bits = all_bits ^ subset
        if ext_bits == 0 and not has_non_overlapping:
            ext = 0.0
        else:
            ext_union = samp_unions[ext_bits]
            if has_non_overlapping:
                ext_union = ext_union | non_overlapping_union
            ext_area = int(np.count_nonzero(ext_union))
            if ext_area == 0:
                ext = 0.0
            else:
                ext = int(np.count_nonzero(ext_union & samp_unions[subset])) / ext_area

        block_scores[subset] = _clamp01(inner * (1.0 - ext))

    return block_scores


def evaluate_disassembly(
    component_masks: Mapping[int, Any],
    sampled_masks: Mapping[int, Any],
    *,
    tau: float = DEFAULT_JUDGE_THRESHOLD,
    max_interacting: int = DEFAULT_MAX_INTERACTING_OBJECTS,
    top_k: int = 5,
) -> DisassemblyEvaluation:
    """Fast cached-subset evaluation of all Bell-bounded disassembly proposals."""
    if not (0.0 <= tau <= 1.0):
        raise ValueError(f"tau must be in [0, 1], got {tau}")
    if max_interacting < 1:
        raise ValueError(f"max_interacting must be >= 1, got {max_interacting}")

    comp_map = _normalize_mask_mapping(component_masks)
    samp_map = _normalize_mask_mapping(sampled_masks)
    if set(comp_map.keys()) != set(samp_map.keys()):
        raise KeyError("component_masks and sampled_masks must have identical component IDs")

    comp_ids = sorted(comp_map.keys())
    if not comp_ids:
        return DisassemblyEvaluation(
            best_partition=[],
            best_score=0.0,
            intact_score=0.0,
            triggered=False,
            threshold=tau,
            proposals_evaluated=0,
            capped_by_bound=False,
            top_proposals=[],
        )

    validate_same_shape(list(comp_map.values()) + list(samp_map.values()))

    if len(comp_ids) == 1:
        single_part = [comp_ids]
        score = _score_disassembly_direct(single_part, comp_map, samp_map)
        return DisassemblyEvaluation(
            best_partition=single_part,
            best_score=score,
            intact_score=score,
            triggered=False,
            threshold=tau,
            proposals_evaluated=1,
            capped_by_bound=False,
            top_proposals=[ScoredProposal(partition=single_part, score=score)],
        )

    if len(comp_ids) > max_interacting:
        intact_part = [comp_ids]
        intact_score = _score_disassembly_direct(intact_part, comp_map, samp_map)
        return DisassemblyEvaluation(
            best_partition=intact_part,
            best_score=intact_score,
            intact_score=intact_score,
            triggered=False,
            threshold=tau,
            proposals_evaluated=1,
            capped_by_bound=True,
            top_proposals=[ScoredProposal(partition=intact_part, score=intact_score)],
        )

    comp_list = [comp_map[cid] for cid in comp_ids]
    samp_list = [samp_map[cid] for cid in comp_ids]
    block_scores = _precompute_disassembly_block_scores(comp_list, samp_list)

    bitmask_partitions = index_partitions_as_bitmasks(len(comp_ids))
    intact_score = block_scores[(1 << len(comp_ids)) - 1]

    scored_bits: list[tuple[float, int, tuple[int, ...]]] = []
    for part_bits in bitmask_partitions:
        score = math.prod(block_scores[b] for b in part_bits)
        scored_bits.append((score, len(part_bits), part_bits))

    # Stable descending score; fewer blocks (intact) wins exact ties.
    scored_bits.sort(key=lambda item: (-item[0], item[1]))
    top_proposals = [
        ScoredProposal(partition=_bitmask_to_partition(part_bits, comp_ids), score=score)
        for score, _, part_bits in scored_bits[:top_k]
    ]
    best = top_proposals[0]
    triggered = len(best.partition) > 1 and best.score > tau

    return DisassemblyEvaluation(
        best_partition=best.partition,
        best_score=best.score,
        intact_score=intact_score,
        triggered=triggered,
        threshold=tau,
        proposals_evaluated=len(scored_bits),
        capped_by_bound=False,
        top_proposals=top_proposals,
    )


def evaluate_disassembly_bruteforce(
    component_masks: Mapping[int, Any],
    sampled_masks: Mapping[int, Any],
    *,
    tau: float = DEFAULT_JUDGE_THRESHOLD,
    max_interacting: int = DEFAULT_MAX_INTERACTING_OBJECTS,
    top_k: int = 5,
) -> DisassemblyEvaluation:
    """Reference brute-force oracle for property testing ``evaluate_disassembly``."""
    comp_map = _normalize_mask_mapping(component_masks)
    samp_map = _normalize_mask_mapping(sampled_masks)
    if set(comp_map.keys()) != set(samp_map.keys()):
        raise KeyError("component_masks and sampled_masks must have identical component IDs")

    comp_ids = sorted(comp_map.keys())
    if not comp_ids or len(comp_ids) == 1 or len(comp_ids) > max_interacting:
        return evaluate_disassembly(
            comp_map,
            samp_map,
            tau=tau,
            max_interacting=max_interacting,
            top_k=top_k,
        )

    scored: list[ScoredProposal] = []
    intact_score = 0.0
    for idx, part in enumerate(generate_set_partitions(comp_ids)):
        score = _score_disassembly_direct(part, comp_map, samp_map)
        if idx == 0:
            intact_score = score
        scored.append(ScoredProposal(partition=part, score=score))

    scored.sort(key=lambda item: (-item.score, len(item.partition)))
    best = scored[0]
    return DisassemblyEvaluation(
        best_partition=best.partition,
        best_score=best.score,
        intact_score=intact_score,
        triggered=len(best.partition) > 1 and best.score > tau,
        threshold=tau,
        proposals_evaluated=len(scored),
        capped_by_bound=False,
        top_proposals=scored[:top_k],
    )


def _find_overlapping_candidates(
    all_ids: list[int],
    samp_map: dict[int, BoolMask],
    overlap_threshold: float,
    max_interacting: int,
) -> tuple[list[int], bool]:
    max_pairwise: dict[int, float] = {oid: 0.0 for oid in all_ids}
    overlapping: set[int] = set()
    areas = {oid: int(np.count_nonzero(samp_map[oid])) for oid in all_ids}

    for i_idx, oid_i in enumerate(all_ids):
        area_i = areas[oid_i]
        if area_i == 0:
            continue
        mask_i = samp_map[oid_i]
        for oid_j in all_ids[i_idx + 1 :]:
            area_j = areas[oid_j]
            if area_j == 0:
                continue
            inter = int(np.count_nonzero(mask_i & samp_map[oid_j]))
            pair_max = max(inter / area_i, inter / area_j)
            if pair_max > max_pairwise[oid_i]:
                max_pairwise[oid_i] = pair_max
            if pair_max > max_pairwise[oid_j]:
                max_pairwise[oid_j] = pair_max
            if pair_max > overlap_threshold:
                overlapping.add(oid_i)
                overlapping.add(oid_j)

    if not overlapping:
        return [], False
    if len(overlapping) > max_interacting:
        ranked = sorted(overlapping, key=lambda oid: (-max_pairwise[oid], oid))
        return sorted(ranked[:max_interacting]), True
    return sorted(overlapping), False


def evaluate_assembly(
    sampled_masks: Mapping[int, Any],
    *,
    tau: float = DEFAULT_JUDGE_THRESHOLD,
    overlap_threshold: float = DEFAULT_ASSEMBLY_OVERLAP_THRESHOLD,
    max_interacting: int = DEFAULT_MAX_INTERACTING_OBJECTS,
    top_k: int = 5,
) -> AssemblyEvaluation:
    """Fast cached-subset evaluation of overlap-prefiltered, Bell-bounded assembly proposals."""
    if not (0.0 <= tau <= 1.0):
        raise ValueError(f"tau must be in [0, 1], got {tau}")
    if not (0.0 <= overlap_threshold < 1.0):
        raise ValueError(f"overlap_threshold must be in [0, 1), got {overlap_threshold}")
    if max_interacting < 2:
        raise ValueError(f"max_interacting must be >= 2, got {max_interacting}")

    samp_map = _normalize_mask_mapping(sampled_masks)
    all_ids = sorted(samp_map.keys())
    if len(all_ids) < 2:
        singleton_part = [[oid] for oid in all_ids]
        score = _score_assembly_direct(singleton_part, samp_map) if all_ids else 0.0
        return AssemblyEvaluation(
            best_partition=singleton_part,
            best_score=score,
            no_merge_score=score,
            triggered=False,
            threshold=tau,
            interacting_object_ids=[],
            proposals_evaluated=1 if all_ids else 0,
            capped_by_bound=False,
            top_proposals=(
                [ScoredProposal(partition=singleton_part, score=score)] if all_ids else []
            ),
        )

    shape = validate_same_shape(list(samp_map.values()))
    candidate_ids, capped = _find_overlapping_candidates(
        all_ids, samp_map, overlap_threshold, max_interacting
    )

    if not candidate_ids:
        no_merge_part = [[oid] for oid in all_ids]
        no_merge_score = _score_assembly_direct(no_merge_part, samp_map)
        return AssemblyEvaluation(
            best_partition=no_merge_part,
            best_score=no_merge_score,
            no_merge_score=no_merge_score,
            triggered=False,
            threshold=tau,
            interacting_object_ids=[],
            proposals_evaluated=1,
            capped_by_bound=False,
            top_proposals=[ScoredProposal(partition=no_merge_part, score=no_merge_score)],
        )

    candidate_set = set(candidate_ids)
    fixed_ids = [oid for oid in all_ids if oid not in candidate_set]
    fixed_singletons = [[oid] for oid in fixed_ids]

    fixed_factor = 1.0
    for oid in fixed_ids:
        inner = _psi_in_bool([oid], samp_map)
        ext = _psi_ex_bool([oid], samp_map)
        fixed_factor *= _clamp01(inner * (1.0 - ext))

    if fixed_ids:
        non_overlapping_union = np.logical_or.reduce([samp_map[oid] for oid in fixed_ids])
    else:
        non_overlapping_union = np.zeros(shape, dtype=bool)

    cand_masks = [samp_map[oid] for oid in candidate_ids]
    block_scores = _precompute_assembly_block_scores(cand_masks, non_overlapping_union)

    n = len(candidate_ids)
    bitmask_partitions = index_partitions_as_bitmasks(n)
    no_merge_cand_score = math.prod(block_scores[1 << i] for i in range(n))
    no_merge_score = _clamp01(no_merge_cand_score * fixed_factor)

    scored_bits: list[tuple[float, int, tuple[int, ...]]] = []
    for part_bits in bitmask_partitions:
        cand_score = math.prod(block_scores[b] for b in part_bits)
        full_score = _clamp01(cand_score * fixed_factor)
        scored_bits.append((full_score, len(part_bits) + len(fixed_singletons), part_bits))

    max_bell = bell_number(min(n, max_interacting))
    if len(scored_bits) > max_bell:  # pragma: no cover - defensive invariant
        raise RuntimeError(f"Partition count {len(scored_bits)} exceeded Bell bound {max_bell}")

    # Descending score; more blocks (all singletons / fewer merges) wins exact ties.
    scored_bits.sort(key=lambda item: (-item[0], -item[1]))

    top_proposals: list[ScoredProposal] = []
    for score, _, part_bits in scored_bits[:top_k]:
        cand_part = _bitmask_to_partition(part_bits, candidate_ids)
        full_part = sorted(cand_part + fixed_singletons, key=lambda grp: grp[0])
        top_proposals.append(ScoredProposal(partition=full_part, score=score))

    best = top_proposals[0]
    has_merge = any(len(group) > 1 for group in best.partition)
    triggered = has_merge and best.score > tau

    return AssemblyEvaluation(
        best_partition=best.partition,
        best_score=best.score,
        no_merge_score=no_merge_score,
        triggered=triggered,
        threshold=tau,
        interacting_object_ids=candidate_ids,
        proposals_evaluated=len(scored_bits),
        capped_by_bound=capped,
        top_proposals=top_proposals,
    )


def evaluate_assembly_bruteforce(
    sampled_masks: Mapping[int, Any],
    *,
    tau: float = DEFAULT_JUDGE_THRESHOLD,
    overlap_threshold: float = DEFAULT_ASSEMBLY_OVERLAP_THRESHOLD,
    max_interacting: int = DEFAULT_MAX_INTERACTING_OBJECTS,
    top_k: int = 5,
) -> AssemblyEvaluation:
    """Reference brute-force oracle for property testing ``evaluate_assembly``."""
    samp_map = _normalize_mask_mapping(sampled_masks)
    all_ids = sorted(samp_map.keys())
    if len(all_ids) < 2:
        return evaluate_assembly(
            samp_map,
            tau=tau,
            overlap_threshold=overlap_threshold,
            max_interacting=max_interacting,
            top_k=top_k,
        )

    validate_same_shape(list(samp_map.values()))
    candidate_ids, capped = _find_overlapping_candidates(
        all_ids, samp_map, overlap_threshold, max_interacting
    )
    if not candidate_ids:
        return evaluate_assembly(
            samp_map,
            tau=tau,
            overlap_threshold=overlap_threshold,
            max_interacting=max_interacting,
            top_k=top_k,
        )

    fixed_singletons = [[oid] for oid in all_ids if oid not in set(candidate_ids)]
    no_merge_part = [[oid] for oid in all_ids]
    no_merge_score = _score_assembly_direct(no_merge_part, samp_map)

    scored: list[ScoredProposal] = []
    for cand_part in generate_set_partitions(candidate_ids):
        full_part = sorted(cand_part + fixed_singletons, key=lambda grp: grp[0])
        score = _score_assembly_direct(full_part, samp_map)
        scored.append(ScoredProposal(partition=full_part, score=score))

    scored.sort(key=lambda item: (-item.score, -len(item.partition)))
    best = scored[0]
    has_merge = any(len(group) > 1 for group in best.partition)
    return AssemblyEvaluation(
        best_partition=best.partition,
        best_score=best.score,
        no_merge_score=no_merge_score,
        triggered=has_merge and best.score > tau,
        threshold=tau,
        interacting_object_ids=candidate_ids,
        proposals_evaluated=len(scored),
        capped_by_bound=capped,
        top_proposals=scored[:top_k],
    )
