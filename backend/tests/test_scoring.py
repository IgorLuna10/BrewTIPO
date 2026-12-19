"""Unit and property tests for TIPO mathematical scoring, cached subsets, and Bell bounds."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tipo import (
    DEFAULT_JUDGE_THRESHOLD,
    DEFAULT_NO_JUDGE_THRESHOLD,
    bell_number,
    evaluate_assembly,
    evaluate_assembly_bruteforce,
    evaluate_disassembly,
    evaluate_disassembly_bruteforce,
    extract_components,
    generate_set_partitions,
    mask_recall,
    phi_ex,
    phi_in,
    psi_ex,
    psi_in,
    score_assembly_proposal,
    score_disassembly_proposal,
)


def _blank(h: int = 100, w: int = 100) -> np.ndarray:
    return np.zeros((h, w), dtype=bool)


def test_mask_recall_exact_and_zero_area_guard() -> None:
    a = _blank(20, 20)
    b = _blank(20, 20)
    assert mask_recall(a, b) == 0.0

    a[0:10, 0:10] = True
    b[0:5, 0:10] = True
    assert mask_recall(a, b) == pytest.approx(0.5)
    assert mask_recall(b, a) == pytest.approx(1.0)

    with pytest.raises(ValueError, match="shape mismatch"):
        mask_recall(a, _blank(10, 10))


def test_extract_components_filters_tiny_noise_and_respects_connectivity() -> None:
    mask = _blank(100, 100)
    mask[10:30, 10:30] = True
    mask[60:65, 60:70] = True
    mask[65:70, 70:80] = True
    mask[95, 95] = True

    decomp_8 = extract_components(mask, min_area_ratio=2e-4, connectivity=8)
    assert decomp_8.filtered_fragment_count == 1
    assert set(decomp_8.components.keys()) == {1, 2}
    assert int(np.count_nonzero(decomp_8.components[1])) == 400
    assert int(np.count_nonzero(decomp_8.components[2])) == 100

    decomp_4 = extract_components(mask, min_area_ratio=2e-4, connectivity=4)
    assert decomp_4.filtered_fragment_count == 1
    assert set(decomp_4.components.keys()) == {1, 2, 3}


def test_genuine_disassembly_scores_higher_than_occluded_intact_object() -> None:
    c1 = _blank(100, 100)
    c2 = _blank(100, 100)
    c1[10:40, 20:80] = True
    c2[60:90, 20:80] = True
    components = {1: c1, 2: c2}

    sampled_genuine = {1: c1.copy(), 2: c2.copy()}
    res_genuine = evaluate_disassembly(components, sampled_genuine, tau=DEFAULT_NO_JUDGE_THRESHOLD)
    split_score_genuine = score_disassembly_proposal([[1], [2]], components, sampled_genuine)
    intact_score_genuine = score_disassembly_proposal([[1, 2]], components, sampled_genuine)

    assert split_score_genuine == pytest.approx(1.0)
    assert intact_score_genuine == pytest.approx(0.5)
    assert res_genuine.triggered is True
    assert res_genuine.best_partition == [[1], [2]]
    assert res_genuine.best_score > res_genuine.intact_score

    full_object = c1 | c2
    sampled_occluded = {1: full_object.copy(), 2: full_object.copy()}
    res_occluded = evaluate_disassembly(components, sampled_occluded, tau=DEFAULT_JUDGE_THRESHOLD)
    split_score_occluded = score_disassembly_proposal([[1], [2]], components, sampled_occluded)
    intact_score_occluded = score_disassembly_proposal([[1, 2]], components, sampled_occluded)

    assert split_score_occluded == pytest.approx(0.0)
    assert intact_score_occluded == pytest.approx(1.0)
    assert res_occluded.triggered is False
    assert res_occluded.best_partition == [[1, 2]]
    assert split_score_genuine > split_score_occluded


def test_disassembly_external_recall_phi_ex_penalizes_mask_bleed() -> None:
    c1 = _blank(100, 100)
    c2 = _blank(100, 100)
    c1[10:40, 10:90] = True
    c2[50:80, 10:90] = True
    components = {1: c1, 2: c2}

    clean_sampled = {1: c1.copy(), 2: c2.copy()}
    clean_split = score_disassembly_proposal([[1], [2]], components, clean_sampled)

    s1_bleed = c1.copy()
    s1_bleed[50:65, 10:90] = True
    s2_bleed = c2.copy()
    s2_bleed[25:40, 10:90] = True
    bleed_sampled = {1: s1_bleed, 2: s2_bleed}

    assert phi_in([1], components, bleed_sampled) == pytest.approx(1.0)
    assert phi_ex([1], components, bleed_sampled) == pytest.approx(0.5)
    assert phi_ex([2], components, bleed_sampled) == pytest.approx(0.5)

    bleed_split = score_disassembly_proposal([[1], [2]], components, bleed_sampled)
    assert bleed_split == pytest.approx(0.25)
    assert bleed_split < clean_split

    eval_bleed = evaluate_disassembly(components, bleed_sampled, tau=DEFAULT_JUDGE_THRESHOLD)
    assert eval_bleed.triggered is False
    assert eval_bleed.best_partition == [[1, 2]]


def test_assembly_scoring_and_psi_ex_bleed_penalty() -> None:
    dripper = _blank(100, 100)
    paper_filter = _blank(100, 100)
    kettle = _blank(100, 100)

    dripper[40:80, 20:60] = True
    paper_filter[42:75, 25:55] = True
    kettle[10:35, 70:95] = True

    merged_union = dripper | paper_filter
    sampled_merged = {0: merged_union.copy(), 1: merged_union.copy(), 2: kettle.copy()}

    assert psi_in([0, 1], sampled_merged) == pytest.approx(1.0)
    assert psi_ex([0, 1], sampled_merged) == pytest.approx(0.0)

    res_asm = evaluate_assembly(sampled_merged, tau=DEFAULT_NO_JUDGE_THRESHOLD)
    assert res_asm.triggered is True
    assert res_asm.best_partition == [[0, 1], [2]]
    assert res_asm.best_score == pytest.approx(1.0)

    kettle_touch = kettle.copy()
    kettle_touch[40:44, 55:60] = True
    res_sep = evaluate_assembly({0: dripper, 2: kettle_touch}, tau=DEFAULT_JUDGE_THRESHOLD)
    assert res_sep.triggered is False
    assert res_sep.best_partition == [[0], [2]]

    with_bleed = {0: merged_union, 1: merged_union, 3: merged_union.copy()}
    assert psi_ex([0, 1], with_bleed) == pytest.approx(1.0)
    assert score_assembly_proposal([[0, 1], [3]], with_bleed) == pytest.approx(0.0)
    assert score_assembly_proposal([[0, 1, 3]], with_bleed) == pytest.approx(1.0)


def test_bell_number_bounds_and_disassembly_cap() -> None:
    expected_bells = [1, 1, 2, 5, 15, 52, 203, 877]
    for n, expected in enumerate(expected_bells):
        assert bell_number(n) == expected
        if n > 0:
            assert sum(1 for _ in generate_set_partitions(list(range(n)))) == expected

    comp7 = {}
    samp7 = {}
    for idx in range(1, 8):
        m = _blank(100, 100)
        m[idx * 10 : idx * 10 + 5, 10:20] = True
        comp7[idx] = m
        samp7[idx] = m.copy()

    res7 = evaluate_disassembly(comp7, samp7, tau=0.5, max_interacting=7)
    assert res7.capped_by_bound is False
    assert res7.proposals_evaluated == 877
    assert res7.triggered is True

    comp8 = dict(comp7)
    samp8 = dict(samp7)
    m8 = _blank(100, 100)
    m8[80:85, 10:20] = True
    comp8[8] = m8
    samp8[8] = m8.copy()
    res8 = evaluate_disassembly(comp8, samp8, tau=0.5, max_interacting=7)
    assert res8.capped_by_bound is True
    assert res8.proposals_evaluated == 1
    assert res8.triggered is False


def test_assembly_overlap_prefilter_and_top7_cap() -> None:
    masks = {}
    base = _blank(120, 120)
    base[10:50, 10:50] = True
    for i in range(8):
        m = base.copy()
        m[10 + i : 20 + i, 50:60] = True
        masks[i] = m

    distant1 = _blank(120, 120)
    distant1[90:105, 10:25] = True
    distant2 = _blank(120, 120)
    distant2[90:105, 80:95] = True
    masks[8] = distant1
    masks[9] = distant2

    res = evaluate_assembly(masks, tau=0.5, max_interacting=7)
    assert res.capped_by_bound is True
    assert len(res.interacting_object_ids) == 7
    assert res.proposals_evaluated == 877
    assert [8] in res.best_partition
    assert [9] in res.best_partition


@given(
    seed=st.integers(min_value=0, max_value=10_000),
    n_items=st.integers(min_value=2, max_value=5),
    disjoint=st.booleans(),
)
@settings(max_examples=40, deadline=None)
def test_cached_disassembly_matches_bruteforce_oracle(
    seed: int, n_items: int, disjoint: bool
) -> None:
    rng = np.random.default_rng(seed)
    h, w = 24, 24
    components: dict[int, np.ndarray] = {}
    sampled: dict[int, np.ndarray] = {}

    if disjoint:
        label_grid = rng.integers(0, n_items + 1, size=(h, w))
        for i in range(1, n_items + 1):
            components[i] = label_grid == i
            sampled[i] = rng.random((h, w)) > 0.45
    else:
        for i in range(1, n_items + 1):
            components[i] = rng.random((h, w)) > 0.6
            sampled[i] = rng.random((h, w)) > 0.45

    fast = evaluate_disassembly(components, sampled, tau=0.5, top_k=10)
    oracle = evaluate_disassembly_bruteforce(components, sampled, tau=0.5, top_k=10)

    assert fast.proposals_evaluated == oracle.proposals_evaluated
    assert fast.best_score == pytest.approx(oracle.best_score, abs=1e-12)
    assert fast.intact_score == pytest.approx(oracle.intact_score, abs=1e-12)
    if (
        len(fast.top_proposals) < 2
        or abs(fast.top_proposals[0].score - fast.top_proposals[1].score) > 1e-12
    ):
        assert fast.best_partition == oracle.best_partition
        assert fast.triggered == oracle.triggered


@given(
    seed=st.integers(min_value=0, max_value=10_000),
    n_items=st.integers(min_value=2, max_value=5),
)
@settings(max_examples=40, deadline=None)
def test_cached_assembly_matches_bruteforce_oracle(seed: int, n_items: int) -> None:
    rng = np.random.default_rng(seed)
    h, w = 24, 24
    sampled = {i: (rng.random((h, w)) > 0.5) for i in range(n_items)}

    fast = evaluate_assembly(sampled, tau=0.5, overlap_threshold=0.05, top_k=10)
    oracle = evaluate_assembly_bruteforce(sampled, tau=0.5, overlap_threshold=0.05, top_k=10)

    assert fast.proposals_evaluated == oracle.proposals_evaluated
    assert fast.best_score == pytest.approx(oracle.best_score, abs=1e-12)
    assert fast.no_merge_score == pytest.approx(oracle.no_merge_score, abs=1e-12)
    if (
        len(fast.top_proposals) < 2
        or abs(fast.top_proposals[0].score - fast.top_proposals[1].score) > 1e-12
    ):
        assert fast.best_partition == oracle.best_partition
        assert fast.triggered == oracle.triggered
