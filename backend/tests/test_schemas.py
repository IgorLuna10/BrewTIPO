"""Unit tests for v2 Pydantic schemas and golden contract parity."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from schema import (
    BrewGraph,
    DatasetConsent,
    DripperType,
    FilterShape,
    ModelProvenance,
    Provenance,
    SensoryDefects,
    SensoryLog,
    SensoryRatings,
    SensorySubmission,
    SetupHardware,
    TransformationEvent,
    TransformationType,
    new_ulid,
)
from schema.sensory_log import build_sensory_log

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "contracts" / "fixtures"


def test_golden_v2_fixtures_round_trip() -> None:
    brew_raw = json.loads((FIXTURES_DIR / "brew_graph.json").read_text(encoding="utf-8"))
    brew = BrewGraph.model_validate(brew_raw)
    assert brew.schema_version == "2.1"
    assert brew.setup.hardware is not None
    assert brew.setup.hardware.dripper == DripperType.HARIO_SWITCH
    assert len(brew.detected_equipment) > 0
    assert brew.brew_note is not None
    assert len(brew.brew_note.suggestions) > 0
    assert brew.provenance.models[0].licence == "Apache-2.0"
    assert BrewGraph.model_validate_json(brew.model_dump_json()) == brew

    # Old v2.0 fixture without detected_equipment / brew_note must still decode cleanly (C5)
    old_raw = json.loads((FIXTURES_DIR / "brew_graph_v2_0.json").read_text(encoding="utf-8"))
    old_brew = BrewGraph.model_validate(old_raw)
    assert old_brew.schema_version == "2.0"
    assert old_brew.detected_equipment == []
    assert old_brew.brew_note is None

    sensory_raw = json.loads((FIXTURES_DIR / "sensory_log.json").read_text(encoding="utf-8"))
    sensory = SensoryLog.model_validate(sensory_raw)
    assert sensory.ratings.scale == "1-9 liking"
    assert sensory.result.brew_ratio == 16.67
    assert sensory.result.extraction_yield_percent == 19.5
    assert SensoryLog.model_validate_json(sensory.model_dump_json()) == sensory


def test_server_computed_sensory_ratios_and_nullable_tds() -> None:
    sub = SensorySubmission(
        taster_id="igor",
        tasted_at=datetime(2026, 11, 25, 9, 20, 0, tzinfo=UTC),
        beverage_g=212.0,
        tds_percent=None,
        ratings=SensoryRatings(
            acidity=7, sweetness=7, mouthfeel=6, clarity=8, aftertaste=7, overall=7
        ),
        defects=SensoryDefects(bitterness=0, astringency=0),
    )
    log = build_sensory_log(brew_id=new_ulid(), submission=sub, dose_g=15.0, water_g=250.0)
    assert log.result.brew_ratio == 16.67
    assert log.result.extraction_yield_percent is None


def test_v2_validation_rules_and_licence_guards() -> None:
    # V60 rejects wave filter shape
    with pytest.raises(ValidationError, match="cone"):
        SetupHardware(
            dripper=DripperType.V60,
            filter="kalita_185",
            filter_shape=FilterShape.WAVE,
        )

    # Origami allows wave
    origami = SetupHardware(
        dripper=DripperType.ORIGAMI,
        filter="kalita_185",
        filter_shape=FilterShape.WAVE,
    )
    assert origami.filter_shape == FilterShape.WAVE

    # Assembly requires >= 2 pre_ids and disjoint IDs
    with pytest.raises(ValidationError):
        TransformationEvent(
            frame=10,
            t_s=1.0,
            type=TransformationType.ASSEMBLY,
            pre_ids=[0],
            post_ids=[1],
            action="merge",
        )

    # AGPL models and non-commercial media are rejected
    with pytest.raises(ValidationError, match="AGPL"):
        ModelProvenance(name="yolo11", licence="AGPL-3.0")

    with pytest.raises(ValidationError, match="non-commercial"):
        Provenance(
            contains_non_commercial_media=True,
            consent=DatasetConsent(dataset_use=False),
        )


def test_v22_quick_mobile_tasting_scale_and_optional_yield() -> None:
    sub = SensorySubmission(
        taster_id="barista",
        tasted_at=datetime(2026, 12, 18, 8, 0, 0, tzinfo=UTC),
        beverage_g=None,
        tds_percent=None,
        ratings=SensoryRatings(
            scale="1-5 quick",
            acidity=4,
            sweetness=4,
            body=2,
            overall=4,
        ),
        defects=SensoryDefects(bitterness=1),
        flavor_notes=["Berry", "Citrus"],
        comments="Blueberry on the finish, clean and juicy.",
    )
    log = build_sensory_log(brew_id=new_ulid(), submission=sub, dose_g=15.0, water_g=250.0)
    assert log.schema_version == "2.2"
    assert log.ratings.scale == "1-5 quick"
    assert log.ratings.mouthfeel == 2
    assert log.result.beverage_g is None
    assert log.result.brew_ratio == 16.67
    assert log.result.extraction_yield_percent is None

