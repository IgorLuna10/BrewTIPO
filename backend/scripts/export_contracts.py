"""Generate deterministic JSON Schemas and golden JSON fixtures into ``contracts/``.

Run from ``backend/``::

    uv run python scripts/export_contracts.py
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from schema.api import (
    AnalysisJobStatus,
    BrewDetail,
    BrewListItem,
    CreateBrewRequest,
    EquipmentUpdatePayload,
    ExportResponse,
    MediaAssetOut,
    ObjectPromptItem,
    PhasesUpdatePayload,
    PromptPoint,
    PromptsUpdatePayload,
    SensorySubmission,
    SuggestionFeedbackPayload,
)
from schema.brew_graph import (
    AnalysisMeta,
    AnalysisMode,
    BrewGraph,
    BrewNote,
    BrewNoteSuggestion,
    BrewNoteTimelineItem,
    BrewPhase,
    BrewSetup,
    BrewStateGraph,
    DatasetConsent,
    DetectedEquipmentItem,
    DripperType,
    EquipmentCategory,
    EquipmentSource,
    FilterShape,
    Keyframes,
    MeasurementTag,
    ModelProvenance,
    PhaseSource,
    ProcessStep,
    Provenance,
    ProvenanceSource,
    RecipeStep,
    RoastLevel,
    SetupBean,
    SetupHardware,
    SetupRecipe,
    SetupWater,
    StateNode,
    TelemetryRef,
    TransformationEvent,
    TransformationType,
    ValveState,
    VideoInfo,
)
from schema.sensory_log import (
    SensoryDefects,
    SensoryLog,
    SensoryRatings,
    SensoryResult,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACTS_DIR = REPO_ROOT / "contracts"
SCHEMAS_DIR = CONTRACTS_DIR / "schemas"
FIXTURES_DIR = CONTRACTS_DIR / "fixtures"

_CET = timezone(timedelta(hours=1))


def build_golden_brew_graph() -> BrewGraph:
    """Return the canonical v2.1 ``brew_graph.json`` fixture."""
    return BrewGraph(
        schema_version="2.1",
        brew_id="01JDX6K8M3Q4R5S6T7V8W9XYZA",
        label="2026-11-25 Switch #1",
        created_at=datetime(2026, 11, 25, 9, 12, 0, tzinfo=_CET),
        video=VideoInfo(
            file="video.mp4",
            fps=30,
            width=1920,
            height=1080,
            analysis_fps=10,
            has_audio=False,
        ),
        setup=BrewSetup(
            hardware=SetupHardware(
                dripper=DripperType.HARIO_SWITCH,
                filter="cafec_abaca",
                filter_shape=FilterShape.CONE,
                grinder="comandante_c40",
                grind_setting="22 clicks",
                kettle="fellow_stagg_ekg",
            ),
            bean=SetupBean(
                roaster="Example Roasters",
                origin="Ethiopia Guji",
                variety=None,
                process="washed",
                roast_level=RoastLevel.LIGHT,
                roast_date=date(2026, 11, 10),
            ),
            water=SetupWater(
                name="Volvic",
                tds_ppm=130,
                hardness_ppm=None,
                alkalinity_ppm=None,
            ),
            recipe=SetupRecipe(
                name="Switch hybrid",
                dose_g=15.0,
                water_g=250.0,
                water_temp_c=93.0,
                steps=[
                    RecipeStep(at_s=0, target_g=50, valve=ValveState.CLOSED, note="bloom"),
                    RecipeStep(at_s=45, target_g=250, valve=ValveState.CLOSED, note=None),
                    RecipeStep(at_s=120, target_g=None, valve=ValveState.OPEN, note="release"),
                ],
            ),
        ),
        detected_equipment=[
            DetectedEquipmentItem(
                category=EquipmentCategory.DRIPPER,
                label="Hario Switch",
                confidence=0.92,
                source=EquipmentSource.DETECTED,
            ),
            DetectedEquipmentItem(
                category=EquipmentCategory.FILTER_SHAPE,
                label="cone",
                confidence=0.89,
                source=EquipmentSource.DETECTED,
            ),
            DetectedEquipmentItem(
                category=EquipmentCategory.KETTLE,
                label="Fellow Stagg EKG",
                confidence=0.87,
                source=EquipmentSource.DETECTED,
            ),
        ],
        brew_note=BrewNote(
            summary=(
                "Hario Switch, cone filter, Fellow Stagg EKG. "
                "40 s bloom, then 1 pour, drawdown ended at 02:35."
            ),
            timeline=[
                BrewNoteTimelineItem(
                    event="bloom",
                    start_s=12.0,
                    end_s=52.0,
                    duration_s=40.0,
                    tag=MeasurementTag.MEASURED,
                    detail="First pour and bloom wait (40 s)",
                ),
                BrewNoteTimelineItem(
                    event="pour_2",
                    start_s=52.0,
                    end_s=85.0,
                    duration_s=33.0,
                    tag=MeasurementTag.MEASURED,
                    detail="Main pour (33 s)",
                ),
                BrewNoteTimelineItem(
                    event="drawdown_end",
                    start_s=155.0,
                    end_s=155.0,
                    duration_s=None,
                    tag=MeasurementTag.ESTIMATED,
                    detail="Drawdown ended around 02:35",
                ),
            ],
            suggestions=[
                BrewNoteSuggestion(
                    text="Try opening the Switch 10 s earlier if dryness lingers in the finish.",
                    based_on=["astringency=1", "dripper=Hario Switch"],
                    helpful=None,
                ),
                BrewNoteSuggestion(
                    text="Keep the 40 s bloom duration steady for consistent degassing.",
                    based_on=["bloom_duration_s=40.0"],
                    helpful=None,
                ),
            ],
            plan_vs_actual=[],
            bean_comparison=None,
            generated_by="template",
        ),
        state_graph=BrewStateGraph(
            nodes=[
                StateNode(
                    id=0,
                    frame=0,
                    name="hario_switch_dripper",
                    attributes={"valve": "closed"},
                ),
                StateNode(id=1, frame=0, name="paper_filter", attributes={}),
                StateNode(
                    id=2,
                    frame=120,
                    name="switch_with_filter",
                    attributes={"valve": "closed"},
                ),
            ],
            transformations=[
                TransformationEvent(
                    frame=120,
                    t_s=4.0,
                    type=TransformationType.ASSEMBLY,
                    pre_ids=[0, 1],
                    post_ids=[2],
                    action="insert filter",
                    score=0.91,
                    judge_verified=False,
                )
            ],
            relations=[],
        ),
        process_steps=[
            ProcessStep(
                phase=BrewPhase.BLOOM,
                start_s=12.0,
                end_s=52.0,
                source=PhaseSource.USER,
                water_added_g=None,
                avg_flow_gs=None,
                avg_pour_height_cm=None,
                pour_pattern=None,
                valve_state=ValveState.CLOSED,
                swirl_detected=None,
            )
        ],
        telemetry=TelemetryRef(
            file=None,
            columns=["t_s", "weight_g", "flow_gs", "spout_height_cm"],
        ),
        keyframes=Keyframes(bed_photo="bed_photo.jpg", bloom_peak=None, mid_pour=None),
        analysis=AnalysisMeta(
            pipeline_version="0.1.0",
            tracker="sam2.1_hiera_small",
            mode=AnalysisMode.JUDGE_FREE,
            tau=0.8,
            n_samples=8,
            k_points=1,
        ),
        critique=None,
        provenance=Provenance(
            source=ProvenanceSource.USER_CAPTURE,
            contains_non_commercial_media=False,
            audio_stripped=True,
            consent=DatasetConsent(
                dataset_use=True,
                consented_at=datetime(2026, 11, 25, 9, 20, 0, tzinfo=_CET),
            ),
            models=[ModelProvenance(name="sam2.1_hiera_small", licence="Apache-2.0")],
        ),
    )


def build_golden_sensory_log() -> SensoryLog:
    """Return the canonical v2.0 ``sensory_log.json`` fixture from ARCHITECTURE.md §5.3."""
    return SensoryLog(
        schema_version="2.0",
        brew_id="01JDX6K8M3Q4R5S6T7V8W9XYZA",
        taster_id="igor",
        tasted_at=datetime(2026, 11, 25, 9, 20, 0, tzinfo=_CET),
        blind=False,
        result=SensoryResult(
            beverage_g=212.0,
            tds_percent=1.38,
            brew_ratio=16.67,
            extraction_yield_percent=19.5,
        ),
        ratings=SensoryRatings(
            scale="1-9 liking",
            acidity=7,
            sweetness=7,
            mouthfeel=5,
            clarity=8,
            aftertaste=6,
            overall=7,
        ),
        defects=SensoryDefects(
            scale="0-3 intensity",
            bitterness=0,
            astringency=1,
        ),
        flavor_notes=["bergamot", "jasmine"],
        comments="Slight dry finish, open the Switch 10 s earlier next time.",
    )


def build_golden_brew_detail() -> BrewDetail:
    """Return a representative ``GET /api/brews/{id}`` fixture."""
    graph = build_golden_brew_graph()
    sensory = build_golden_sensory_log()
    return BrewDetail(
        brew_id=graph.brew_id,
        label=graph.label,
        created_at=graph.created_at,
        setup=graph.setup,
        detected_equipment=graph.detected_equipment,
        brew_note=graph.brew_note,
        graph=graph.state_graph,
        process_steps=graph.process_steps,
        sensory=sensory,
        prompts=[
            ObjectPromptItem(
                label="hario_switch_dripper",
                frame=0,
                points=[PromptPoint(x=0.45, y=0.52, positive=True)],
            ),
            ObjectPromptItem(
                label="paper_filter",
                frame=0,
                points=[PromptPoint(x=0.46, y=0.44, positive=True)],
            ),
        ],
        media=[
            MediaAssetOut(
                kind="raw_video",
                url="/media/brews/01JDX6K8M3Q4R5S6T7V8W9XYZA/video.mp4",
                content_type="video/mp4",
                size_bytes=12_480_000,
            )
        ],
        latest_job=AnalysisJobStatus(
            job_id="01JDX6M9Z0Q4R5S6T7V8W9XYZB",
            brew_id=graph.brew_id,
            status="succeeded",
            progress=1.0,
            stage="done",
            error=None,
            created_at=datetime(2026, 11, 25, 9, 13, 0, tzinfo=UTC),
            updated_at=datetime(2026, 11, 25, 9, 15, 0, tzinfo=UTC),
        ),
        dataset_consent=graph.provenance.consent,
        exported_path="BrewDataset/01JDX6K8M3Q4R5S6T7V8W9XYZA",
    )


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8")


def export_all() -> None:
    """Write all JSON Schemas and golden JSON fixtures deterministically."""
    schema_models = {
        "brew_graph.schema.json": BrewGraph,
        "sensory_log.schema.json": SensoryLog,
        "create_brew_request.schema.json": CreateBrewRequest,
        "brew_list_item.schema.json": BrewListItem,
        "brew_detail.schema.json": BrewDetail,
        "prompts_update.schema.json": PromptsUpdatePayload,
        "phases_update.schema.json": PhasesUpdatePayload,
        "equipment_update.schema.json": EquipmentUpdatePayload,
        "suggestion_feedback.schema.json": SuggestionFeedbackPayload,
        "sensory_submission.schema.json": SensorySubmission,
        "analysis_job_status.schema.json": AnalysisJobStatus,
        "export_response.schema.json": ExportResponse,
    }
    for filename, model_cls in schema_models.items():
        _write_json(SCHEMAS_DIR / filename, model_cls.model_json_schema())

    brew_graph = build_golden_brew_graph()
    sensory_log = build_golden_sensory_log()
    brew_detail = build_golden_brew_detail()

    _write_json(FIXTURES_DIR / "brew_graph.json", brew_graph.model_dump(mode="json"))
    # Golden v2.0 old-schema parity fixture (pre-v2.1: no detected_equipment/brew_note).
    v2_0_payload = brew_graph.model_dump(mode="json")
    v2_0_payload["schema_version"] = "2.0"
    v2_0_payload.pop("detected_equipment", None)
    v2_0_payload.pop("brew_note", None)
    _write_json(FIXTURES_DIR / "brew_graph_v2_0.json", v2_0_payload)
    _write_json(FIXTURES_DIR / "sensory_log.json", sensory_log.model_dump(mode="json"))
    _write_json(FIXTURES_DIR / "brew_detail.json", brew_detail.model_dump(mode="json"))
    _write_json(
        FIXTURES_DIR / "create_brew_request.json",
        CreateBrewRequest(
            brew_id=brew_graph.brew_id,
            label=brew_graph.label,
            created_at=brew_graph.created_at,
            setup=brew_graph.setup,
            consent=brew_graph.provenance.consent,
        ).model_dump(mode="json"),
    )
    _write_json(
        FIXTURES_DIR / "sensory_submission.json",
        SensorySubmission(
            taster_id=sensory_log.taster_id,
            tasted_at=sensory_log.tasted_at,
            blind=sensory_log.blind,
            beverage_g=sensory_log.result.beverage_g,
            tds_percent=sensory_log.result.tds_percent,
            ratings=sensory_log.ratings,
            defects=sensory_log.defects,
            flavor_notes=sensory_log.flavor_notes,
            comments=sensory_log.comments,
            dataset_use=True,
        ).model_dump(mode="json"),
    )
    _write_json(
        FIXTURES_DIR / "export_response.json",
        ExportResponse(
            brew_id=brew_graph.brew_id,
            export_dir=f"BrewDataset/{brew_graph.brew_id}",
            files=["brew_graph.json", "sensory_log.json", "video.mp4", "bed_photo.jpg"],
            exported_at=datetime(2026, 11, 25, 9, 25, 0, tzinfo=UTC),
        ).model_dump(mode="json"),
    )


if __name__ == "__main__":
    export_all()
