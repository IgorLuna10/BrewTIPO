"""Unit tests for TIPO Directed Acyclic State Graph invariants (Appendix A)."""

from __future__ import annotations

import pytest

from schema.brew_graph import BrewStateGraph, StateNode, TransformationEvent, TransformationType
from tipo import DenseStateGraph, StateGraphEdge, validate_brew_state_graph


def test_dense_state_graph_with_late_entering_object_exports_valid_brew_graph() -> None:
    dense = DenseStateGraph(
        nodes=[
            StateNode(id=0, frame=0, name="paper_filter"),
            StateNode(id=0, frame=1, name="paper_filter"),
            StateNode(id=1, frame=1, name="hario_v60"),
            StateNode(id=2, frame=2, name="v60_with_filter"),
        ],
        edges=[
            StateGraphEdge(src_frame=0, src_id=0, dst_frame=1, dst_id=0, description="NONE"),
            StateGraphEdge(
                src_frame=1, src_id=0, dst_frame=2, dst_id=2, description="insert filter"
            ),
            StateGraphEdge(
                src_frame=1, src_id=1, dst_frame=2, dst_id=2, description="insert filter"
            ),
        ],
    )

    compact = dense.to_brew_state_graph(fps=10.0)
    validate_brew_state_graph(compact)
    assert [(n.id, n.frame) for n in compact.nodes] == [(0, 0), (1, 1), (2, 2)]
    assert len(compact.transformations) == 1
    assert compact.transformations[0].type == TransformationType.ASSEMBLY
    assert compact.transformations[0].t_s == 0.2


def test_dense_state_graph_enforces_appendix_a_equations() -> None:
    bad_eq8 = DenseStateGraph(
        nodes=[StateNode(id=0, frame=0, name="a"), StateNode(id=0, frame=2, name="a")],
        edges=[StateGraphEdge(src_frame=0, src_id=0, dst_frame=2, dst_id=0, description="NONE")],
    )
    with pytest.raises(ValueError, match=r"Eq\. \(8\)"):
        bad_eq8.validate()

    bad_eq9 = DenseStateGraph(
        nodes=[StateNode(id=0, frame=0, name="a"), StateNode(id=1, frame=1, name="a")],
        edges=[StateGraphEdge(src_frame=0, src_id=0, dst_frame=1, dst_id=1, description="NONE")],
    )
    with pytest.raises(ValueError, match=r"Eq\. \(9\)"):
        bad_eq9.validate()

    bad_eq10 = DenseStateGraph(
        nodes=[StateNode(id=0, frame=0, name="a"), StateNode(id=0, frame=1, name="b")],
        edges=[StateGraphEdge(src_frame=0, src_id=0, dst_frame=1, dst_id=0, description="unscrew")],
    )
    with pytest.raises(ValueError, match=r"Eq\. \(10\)"):
        bad_eq10.validate()

    bad_eq12 = DenseStateGraph(
        nodes=[
            StateNode(id=0, frame=0, name="a"),
            StateNode(id=1, frame=0, name="b"),
            StateNode(id=2, frame=1, name="ab"),
        ],
        edges=[
            StateGraphEdge(src_frame=0, src_id=0, dst_frame=1, dst_id=2, description="insert"),
            StateGraphEdge(src_frame=0, src_id=1, dst_frame=1, dst_id=2, description="screw"),
        ],
    )
    with pytest.raises(ValueError, match=r"Eq\. \(12\)"):
        bad_eq12.validate()


def test_compact_state_graph_rejects_temporal_inversion() -> None:
    bad_graph = BrewStateGraph(
        nodes=[
            StateNode(id=0, frame=50, name="dripper"),
            StateNode(id=1, frame=50, name="filter"),
            StateNode(id=2, frame=40, name="merged"),
        ],
        transformations=[
            TransformationEvent(
                frame=40,
                t_s=4.0,
                type=TransformationType.ASSEMBLY,
                pre_ids=[0, 1],
                post_ids=[2],
                action="insert",
            )
        ],
    )
    with pytest.raises(ValueError, match=">= event frame"):
        validate_brew_state_graph(bad_graph)
