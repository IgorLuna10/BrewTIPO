"""Directed Acyclic State Graph G = (V, E) and structural invariant validators.

Enforces TIPO Appendix A Eqs. (8)-(12) for dense per-frame state graphs as well as
compact keyframe BrewStateGraph validation.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from schema.brew_graph import (
    BrewStateGraph,
    ObjectRelation,
    StateNode,
    TransformationEvent,
    TransformationType,
)


@dataclass(frozen=True)
class StateGraphEdge:
    """Directed temporal edge e = (v_{t_a}^j, v_{t_b}^i, d) in G = (V, E)."""

    src_frame: int
    src_id: int
    dst_frame: int
    dst_id: int
    description: str = "NONE"


@dataclass
class DenseStateGraph:
    """Formal dense per-frame TIPO Directed Acyclic Graph G = (V, E)."""

    nodes: list[StateNode] = field(default_factory=list[StateNode])
    edges: list[StateGraphEdge] = field(default_factory=list[StateGraphEdge])
    relations: list[ObjectRelation] = field(default_factory=list[ObjectRelation])

    def validate(self) -> None:
        """Verify Appendix A Eqs. (8)-(12) strictly on the dense graph."""
        node_index: dict[tuple[int, int], StateNode] = {}
        for node in self.nodes:
            key = (node.frame, node.id)
            if key in node_index:
                raise ValueError(
                    f"Duplicate object id {node.id} at frame {node.frame} violates Eq. (11)"
                )
            node_index[key] = node

        non_none_by_frame: dict[int, list[StateGraphEdge]] = defaultdict(list)

        for edge in self.edges:
            if (edge.src_frame, edge.src_id) not in node_index:
                raise ValueError(
                    f"Edge references missing source node ({edge.src_frame}, {edge.src_id})"
                )
            if (edge.dst_frame, edge.dst_id) not in node_index:
                raise ValueError(
                    f"Edge references missing target node ({edge.dst_frame}, {edge.dst_id})"
                )

            if edge.dst_frame != edge.src_frame + 1:
                raise ValueError(
                    f"Edge ({edge.src_frame} -> {edge.dst_frame}) violates Eq. (8) "
                    "temporal adjacency t_b = t_a + 1"
                )

            if edge.description == "NONE":
                if edge.src_id != edge.dst_id:
                    raise ValueError(
                        f"NONE edge changed ID {edge.src_id} -> {edge.dst_id} "
                        f"at frame {edge.src_frame}, violating Eq. (9)"
                    )
            else:
                if edge.src_id == edge.dst_id:
                    raise ValueError(
                        f"Transformation edge {edge.description!r} kept same ID {edge.src_id} "
                        f"at frame {edge.src_frame}, violating Eq. (10)"
                    )
                non_none_by_frame[edge.src_frame].append(edge)

        for src_frame, edges in non_none_by_frame.items():
            adjacency: dict[tuple[str, int], set[tuple[str, int]]] = defaultdict(set)
            for edge in edges:
                u = ("src", edge.src_id)
                v = ("dst", edge.dst_id)
                adjacency[u].add(v)
                adjacency[v].add(u)

            visited: set[tuple[str, int]] = set()
            for edge in edges:
                start = ("src", edge.src_id)
                if start in visited:
                    continue
                component_nodes: set[tuple[str, int]] = set()
                stack: list[tuple[str, int]] = [start]
                while stack:
                    cur = stack.pop()
                    if cur in visited:
                        continue
                    visited.add(cur)
                    component_nodes.add(cur)
                    stack.extend(adjacency[cur] - visited)

                descriptions = {
                    e.description
                    for e in edges
                    if ("src", e.src_id) in component_nodes or ("dst", e.dst_id) in component_nodes
                }
                if len(descriptions) > 1:
                    raise ValueError(
                        f"Transformation at frame {src_frame}->{src_frame + 1} has "
                        f"inconsistent descriptions {sorted(descriptions)}, violating Eq. (12)"
                    )

    def to_brew_state_graph(self, *, fps: float = 10.0) -> BrewStateGraph:
        """Convert this dense graph into the compact v2.0 ``BrewStateGraph`` schema."""
        if fps <= 0.0:
            raise ValueError(f"fps must be positive, got {fps}")
        self.validate()

        non_none_by_frame: dict[int, list[StateGraphEdge]] = defaultdict(list)
        for edge in self.edges:
            if edge.description != "NONE":
                non_none_by_frame[edge.dst_frame].append(edge)

        transformations: list[TransformationEvent] = []
        active_node_keys: set[tuple[int, int]] = set()

        nodes_with_incoming = {(edge.dst_frame, edge.dst_id) for edge in self.edges}
        for node in self.nodes:
            key = (node.frame, node.id)
            if key not in nodes_with_incoming:
                active_node_keys.add(key)

        for dst_frame in sorted(non_none_by_frame):
            edges = non_none_by_frame[dst_frame]
            adjacency: dict[tuple[str, int], set[tuple[str, int]]] = defaultdict(set)
            for edge in edges:
                u = ("src", edge.src_id)
                v = ("dst", edge.dst_id)
                adjacency[u].add(v)
                adjacency[v].add(u)

            visited: set[tuple[str, int]] = set()
            for edge in edges:
                start = ("src", edge.src_id)
                if start in visited:
                    continue
                comp: set[tuple[str, int]] = set()
                stack: list[tuple[str, int]] = [start]
                while stack:
                    cur = stack.pop()
                    if cur in visited:
                        continue
                    visited.add(cur)
                    comp.add(cur)
                    stack.extend(adjacency[cur] - visited)

                pre_ids = sorted(oid for kind, oid in comp if kind == "src")
                post_ids = sorted(oid for kind, oid in comp if kind == "dst")

                if len(pre_ids) >= 2 and len(post_ids) == 1:
                    t_type = TransformationType.ASSEMBLY
                elif len(pre_ids) == 1 and len(post_ids) >= 2:
                    t_type = TransformationType.DISASSEMBLY
                elif len(pre_ids) > 1:
                    t_type = TransformationType.ASSEMBLY
                else:
                    t_type = TransformationType.DISASSEMBLY

                transformations.append(
                    TransformationEvent(
                        frame=dst_frame,
                        t_s=round(dst_frame / fps, 3),
                        type=t_type,
                        pre_ids=pre_ids,
                        post_ids=post_ids,
                        action=edge.description,
                    )
                )
                for oid in post_ids:
                    active_node_keys.add((dst_frame, oid))

        compact_nodes = sorted(
            (n for n in self.nodes if (n.frame, n.id) in active_node_keys),
            key=lambda n: (n.frame, n.id),
        )
        return BrewStateGraph(
            nodes=compact_nodes,
            transformations=transformations,
            relations=list(self.relations),
        )


def validate_brew_state_graph(graph: BrewStateGraph) -> None:
    """Validate structural DAG invariants on a compact ``BrewStateGraph``."""
    nodes_by_id: dict[int, list[StateNode]] = defaultdict(list)
    seen_frame_id: set[tuple[int, int]] = set()
    for node in graph.nodes:
        key = (node.frame, node.id)
        if key in seen_frame_id:
            raise ValueError(f"Duplicate node id {node.id} at frame {node.frame}")
        seen_frame_id.add(key)
        nodes_by_id[node.id].append(node)

    for oid, oid_nodes in nodes_by_id.items():
        oid_nodes.sort(key=lambda n: n.frame)
        nodes_by_id[oid] = oid_nodes

    children: dict[int, set[int]] = defaultdict(set)
    for event in sorted(graph.transformations, key=lambda e: e.frame):
        if event.type == TransformationType.NONE:
            continue

        for pre_id in event.pre_ids:
            if pre_id not in nodes_by_id:
                raise ValueError(
                    f"Transformation at frame {event.frame} references unknown pre_id {pre_id}"
                )
            earliest_pre = nodes_by_id[pre_id][0].frame
            if earliest_pre >= event.frame:
                raise ValueError(
                    f"Pre-object {pre_id} appears at frame {earliest_pre} "
                    f">= event frame {event.frame}"
                )

        for post_id in event.post_ids:
            if post_id not in nodes_by_id:
                raise ValueError(
                    f"Transformation at frame {event.frame} references unknown post_id {post_id}"
                )
            earliest_post = nodes_by_id[post_id][0].frame
            if earliest_post != event.frame:
                raise ValueError(
                    f"Post-object {post_id} first appears at frame {earliest_post}, "
                    f"expected transformation frame {event.frame}"
                )

        for pre_id in event.pre_ids:
            for post_id in event.post_ids:
                children[pre_id].add(post_id)

    visit_state: dict[int, int] = {}

    def _dfs(node_id: int) -> None:
        visit_state[node_id] = 1
        for nxt in children.get(node_id, ()):
            nxt_state = visit_state.get(nxt, 0)
            if nxt_state == 1:
                raise ValueError(f"Cycle detected in state graph involving object id {nxt}")
            if nxt_state == 0:
                _dfs(nxt)
        visit_state[node_id] = 2

    for oid in list(nodes_by_id.keys()):
        if visit_state.get(oid, 0) == 0:
            _dfs(oid)
