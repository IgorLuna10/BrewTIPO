"""Unit tests for VISTA (CC BY 4.0) and BARISTA-schema (CC BY-NC 4.0) adapters."""

from __future__ import annotations

from datasets.adapters.barista import BaristaCocoDocument, barista_document_to_schema_preview
from datasets.adapters.vista import (
    VistaMetadataEntry,
    brew_state_graph_to_vista_transforms,
    vista_transformations_to_brew_state_graph,
)
from schema.brew_graph import BrewPhase, TransformationType
from tipo import validate_brew_state_graph


def test_vista_moka_sequence_converts_and_validates() -> None:
    moka_records = [
        {
            "id": 3,
            "frameIdx": 443,
            "beforeObjects": [
                {"obj_id": 1, "name": "collector"},
                {"obj_id": 5, "name": "boiler and filter basket"},
            ],
            "afterObjects": [{"obj_id": 6, "name": "moka"}],
            "description": "put together and screw",
        },
        {
            "id": 2,
            "frameIdx": 230,
            "beforeObjects": [
                {"obj_id": 3, "name": "boiler"},
                {"obj_id": 4, "name": "filter basket"},
            ],
            "afterObjects": [{"obj_id": 5, "name": "boiler and filter basket"}],
            "description": "insert",
        },
        {
            "id": 1,
            "frameIdx": 148,
            "beforeObjects": [{"obj_id": 2, "name": "moka's bottom parts"}],
            "afterObjects": [
                {"obj_id": 3, "name": "boiler"},
                {"obj_id": 4, "name": "filter basket"},
            ],
            "description": "remove",
        },
        {
            "id": 0,
            "frameIdx": 108,
            "beforeObjects": [{"obj_id": 0, "name": "moka"}],
            "afterObjects": [
                {"obj_id": 1, "name": "moka's top part"},
                {"obj_id": 2, "name": "moka's bottom piece"},
            ],
            "description": "unscrew and remove",
        },
    ]

    meta = VistaMetadataEntry.model_validate({"fps": 10.0, "prompt_masks": {"0": [0]}})
    assert meta.fps == 10.0

    graph = vista_transformations_to_brew_state_graph(moka_records, fps=meta.fps)
    validate_brew_state_graph(graph)
    assert [t.type for t in graph.transformations] == [
        TransformationType.DISASSEMBLY,
        TransformationType.DISASSEMBLY,
        TransformationType.ASSEMBLY,
        TransformationType.ASSEMBLY,
    ]
    assert graph.transformations[0].t_s == 10.8

    exported = brew_state_graph_to_vista_transforms(graph)
    assert len(exported) == 4
    assert exported[0]["frameIdx"] == 108
    assert exported[3]["frameIdx"] == 443


def test_barista_schema_adapter_enforces_non_commercial_boundary() -> None:
    sample = {
        "video_metadata": [
            {
                "document_id": "synthetic-test-001",
                "video_index": 0,
                "height": 1080,
                "width": 1920,
                "frame_count": 3000,
                "fps": 30.0,
                "length_in_ms": 100000.0,
                "recording_device_type": "iPhone",
                "recording_device_version": "16 Pro",
            }
        ],
        "categories": [{"id": "cat-1", "name": "kettle"}],
        "annotations": [],
        "attributes": [
            {
                "id": 0,
                "object_id": "obj-switch",
                "attribute_type": "state",
                "value": "closed",
                "image_ranges": [{"image_id_start": 0, "image_id_end": 1200}],
            }
        ],
        "relations": [
            {
                "id": 0,
                "source_object_id": "obj-kettle",
                "target_object_id": "obj-dripper",
                "relation_type": "position",
                "value": "above",
                "image_ranges": [{"image_id_start": 300, "image_id_end": 900}],
            }
        ],
        "activities": [],
        "process_steps": [
            {
                "id": 0,
                "display_name": "Bloom pour: wetting coffee bed",
                "activity_class_id": "act-1",
                "image_range": {"image_id_start": 0, "image_id_end": 900},
            },
            {
                "id": 1,
                "display_name": "Wait for coffee drawdown",
                "activity_class_id": "act-2",
                "image_range": {"image_id_start": 900, "image_id_end": 2700},
            },
        ],
        "object_id_to_category_id": {},
        "split": "train",
    }

    doc = BaristaCocoDocument.model_validate(sample)
    preview = barista_document_to_schema_preview(doc)
    assert preview["commercial_export_allowed"] is False
    assert preview["source_license"] == "CC-BY-NC-4.0"
    assert [s.phase for s in preview["process_steps"]] == [
        BrewPhase.BLOOM,
        BrewPhase.DRAWDOWN,
    ]
    assert preview["relations"][0].value == "above"
