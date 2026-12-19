"""VISTA (davidegarde/VISTA, CC BY 4.0) state-graph conversion adapter."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from schema.brew_graph import (
    BrewStateGraph,
    StateNode,
    TransformationEvent,
    TransformationType,
)
from tipo.state_graph import validate_brew_state_graph


class VistaMetadataEntry(BaseModel):
    """Per-sequence entry from VISTA ``metadata.json``."""

    model_config = ConfigDict(extra="ignore")

    fps: float = Field(gt=0.0)
    prompt_masks: dict[str, list[int]] = Field(default_factory=dict[str, list[int]])


class VistaObjectRef(BaseModel):
    """Object reference inside VISTA ``Transformations/*.json``."""

    model_config = ConfigDict(extra="ignore")

    obj_id: int = Field(ge=0)
    name: str = Field(min_length=1)


class VistaTransformationRecord(BaseModel):
    """Single transformation record from VISTA ``Transformations/*.json``."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: int = Field(ge=0)
    frame_idx: int = Field(ge=0, alias="frameIdx")
    before_objects: list[VistaObjectRef] = Field(min_length=1, alias="beforeObjects")
    after_objects: list[VistaObjectRef] = Field(min_length=1, alias="afterObjects")
    description: str = Field(min_length=1)


def vista_transformations_to_brew_state_graph(
    records: list[VistaTransformationRecord] | list[dict[str, Any]],
    *,
    fps: float = 10.0,
    initial_frame: int = 0,
) -> BrewStateGraph:
    """Convert VISTA transformation records into a validated v2 ``BrewStateGraph``."""
    if fps <= 0.0:
        raise ValueError(f"fps must be positive, got {fps}")
    parsed = [
        r
        if isinstance(r, VistaTransformationRecord)
        else VistaTransformationRecord.model_validate(r)
        for r in records
    ]
    parsed.sort(key=lambda item: (item.frame_idx, item.id))

    produced_ids: set[int] = set()
    first_seen_frame: dict[int, int] = {}
    node_names: dict[int, str] = {}
    transformations: list[TransformationEvent] = []

    for rec in parsed:
        pre_ids = [obj.obj_id for obj in rec.before_objects]
        post_ids = [obj.obj_id for obj in rec.after_objects]

        for obj in rec.before_objects:
            node_names.setdefault(obj.obj_id, obj.name)
            if obj.obj_id not in produced_ids and obj.obj_id not in first_seen_frame:
                first_seen_frame[obj.obj_id] = initial_frame

        for obj in rec.after_objects:
            node_names[obj.obj_id] = obj.name
            produced_ids.add(obj.obj_id)
            first_seen_frame[obj.obj_id] = rec.frame_idx

        if len(pre_ids) >= 2 and len(post_ids) == 1:
            t_type = TransformationType.ASSEMBLY
        elif len(pre_ids) == 1 and len(post_ids) >= 2:
            t_type = TransformationType.DISASSEMBLY
        elif len(pre_ids) > len(post_ids):
            t_type = TransformationType.ASSEMBLY
        else:
            t_type = TransformationType.DISASSEMBLY

        transformations.append(
            TransformationEvent(
                frame=rec.frame_idx,
                t_s=round(rec.frame_idx / fps, 3),
                type=t_type,
                pre_ids=pre_ids,
                post_ids=post_ids,
                action=rec.description,
            )
        )

    nodes = [
        StateNode(
            id=oid,
            frame=first_seen_frame[oid],
            name=node_names[oid],
        )
        for oid in sorted(first_seen_frame, key=lambda item: (first_seen_frame[item], item))
    ]

    return BrewStateGraph(nodes=nodes, transformations=transformations)


def brew_state_graph_to_vista_transforms(graph: BrewStateGraph) -> list[dict[str, Any]]:
    """Export transformations into ``davidegarde/VISTA`` ``Transformations/<seq>.json`` format."""
    validate_brew_state_graph(graph)
    latest_name: dict[int, str] = {}
    for node in sorted(graph.nodes, key=lambda n: (n.frame, n.id)):
        latest_name[node.id] = node.name

    events = sorted(
        (t for t in graph.transformations if t.type != TransformationType.NONE),
        key=lambda t: t.frame,
    )
    records: list[dict[str, Any]] = []
    for idx, event in enumerate(events):
        records.append(
            {
                "id": idx,
                "frameIdx": event.frame,
                "beforeObjects": [
                    {"obj_id": oid, "name": latest_name.get(oid, f"object_{oid}")}
                    for oid in event.pre_ids
                ],
                "afterObjects": [
                    {"obj_id": oid, "name": latest_name.get(oid, f"object_{oid}")}
                    for oid in event.post_ids
                ],
                "description": event.action,
            }
        )
    return records
