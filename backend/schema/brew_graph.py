"""BrewTIPO v2 Pydantic schemas for ``brew_graph.json`` and setup metadata."""

from __future__ import annotations

import os
import re
import time
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

_CROCKFORD_BASE32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_PATTERN = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")


def _validate_ulid(value: str) -> str:
    upper = value.strip().upper()
    if not _ULID_PATTERN.match(upper):
        raise ValueError(f"Invalid ULID: {value!r}")
    return upper


ULIDStr = Annotated[str, AfterValidator(_validate_ulid)]


def new_ulid(timestamp_ms: int | None = None) -> str:
    """Generate a Crockford Base32 26-character ULID."""
    ms = int(time.time_ns() // 1_000_000) if timestamp_ms is None else int(timestamp_ms)
    if ms < 0 or ms >= (1 << 48):
        raise ValueError(f"ULID timestamp out of 48-bit range: {ms}")
    rand_bytes = os.urandom(10)
    value = (ms << 80) | int.from_bytes(rand_bytes, "big")
    chars = ["0"] * 26
    for idx in range(25, -1, -1):
        chars[idx] = _CROCKFORD_BASE32[value & 0x1F]
        value >>= 5
    return "".join(chars)


class DripperType(StrEnum):
    """Supported specialty pour-over drippers."""

    V60 = "v60"
    ORIGAMI = "origami"
    HARIO_SWITCH = "hario_switch"


class FilterShape(StrEnum):
    """Paper filter geometry."""

    CONE = "cone"
    WAVE = "wave"


class RoastLevel(StrEnum):
    """Specialty roast degree taxonomy."""

    LIGHT = "light"
    MEDIUM_LIGHT = "medium_light"
    MEDIUM = "medium"
    MEDIUM_DARK = "medium_dark"
    DARK = "dark"


class ValveState(StrEnum):
    """Hario Switch valve state."""

    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"


class TransformationType(StrEnum):
    """Physical transformation categories in a TIPO state graph."""

    ASSEMBLY = "assembly"
    DISASSEMBLY = "disassembly"
    NONE = "none"


class BrewPhase(StrEnum):
    """Pour-over procedural phase state machine."""

    SETUP = "setup"
    RINSE = "rinse"
    DOSE = "dose"
    BLOOM = "bloom"
    POUR_PULSE = "pour_pulse"
    IMMERSION_STEEP = "immersion_steep"
    SWIRL = "swirl"
    DRAWDOWN = "drawdown"
    FINISHED = "finished"


class PhaseSource(StrEnum):
    """Origin of a process step timeline segment."""

    AUTO = "auto"
    USER = "user"


class PourPattern(StrEnum):
    """Detected gooseneck stream trajectory relative to the dripper rim."""

    CENTER = "center"
    CONCENTRIC = "concentric"
    SPIRAL = "spiral"
    PULSE = "pulse"
    WALL_BYPASS = "wall_bypass"
    NONE = "none"
    UNKNOWN = "unknown"


class PourMapPattern(StrEnum):
    """Deterministic spatial pattern classified from true coffee-bed water impact points."""

    CENTER = "center"
    CIRCULAR = "circular"
    SPIRAL_OUT = "spiral_out"
    SPIRAL_IN = "spiral_in"
    WALL_BYPASS = "wall_bypass"
    MIXED = "mixed"


class GeometryProfile(StrEnum):
    """Dripper geometry family governing concentric rim/collar mask ratios."""

    CONICAL = "conical"
    FLAT_BOTTOM = "flat_bottom"


class AnalysisMode(StrEnum):
    """TIPO state validation mode."""

    JUDGE_FREE = "judge_free"
    MLLM_JUDGE = "mllm_judge"


class ProvenanceSource(StrEnum):
    """Origin classification for dataset records."""

    USER_CAPTURE = "user_capture"


class EquipmentCategory(StrEnum):
    """Detected or user-corrected coffee equipment categories."""

    DRIPPER = "dripper"
    FILTER_SHAPE = "filter_shape"
    KETTLE = "kettle"
    SCALE = "scale"
    GRINDER = "grinder"
    FILTER = "filter"
    OTHER = "other"


class EquipmentSource(StrEnum):
    """Origin of an equipment classification item."""

    DETECTED = "detected"
    USER = "user"


class MeasurementTag(StrEnum):
    """Provenance tag for extracted brew-method metrics."""

    MEASURED = "measured"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"


class VideoInfo(BaseModel):
    """Video stream metadata stored inside ``brew_graph.json``."""

    model_config = ConfigDict(extra="forbid")

    file: str = Field(min_length=1)
    fps: float = Field(gt=0.0, le=240.0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    analysis_fps: float = Field(gt=0.0, le=240.0)
    has_audio: bool = False


class SetupHardware(BaseModel):
    """Brewing hardware configuration (all fields optional in v2.1)."""

    model_config = ConfigDict(extra="forbid")

    dripper: DripperType | None = None
    filter: str | None = None
    filter_shape: FilterShape | None = None
    grinder: str | None = None
    grind_setting: str | None = None
    kettle: str | None = None

    @model_validator(mode="after")
    def _validate_dripper_filter_shape(self) -> SetupHardware:
        if (
            self.dripper is not None
            and self.dripper in (DripperType.V60, DripperType.HARIO_SWITCH)
            and self.filter_shape is not None
            and self.filter_shape != FilterShape.CONE
        ):
            raise ValueError(
                f"{self.dripper.value} only supports 'cone' filter_shape, "
                f"got {self.filter_shape.value!r}"
            )
        return self


class SetupBean(BaseModel):
    """Coffee bean provenance and roast metadata (all fields optional in v2.1)."""

    model_config = ConfigDict(extra="forbid")

    roaster: str | None = None
    origin: str | None = None
    variety: str | None = None
    process: str | None = None
    roast_level: RoastLevel | None = None
    roast_date: date | None = None


class SetupWater(BaseModel):
    """Brew water chemistry profile (all fields optional in v2.1)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    tds_ppm: float | None = Field(default=None, ge=0.0, le=2000.0)
    hardness_ppm: float | None = Field(default=None, ge=0.0, le=2000.0)
    alkalinity_ppm: float | None = Field(default=None, ge=0.0, le=2000.0)


class RecipeStep(BaseModel):
    """Planned pour or valve event in a brew recipe."""

    model_config = ConfigDict(extra="forbid")

    at_s: float = Field(ge=0.0)
    target_g: float | None = Field(default=None, ge=0.0, le=5000.0)
    valve: ValveState | None = None
    note: str | None = None


class SetupRecipe(BaseModel):
    """Target brew recipe parameters (all fields optional in v2.1)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    dose_g: float | None = Field(default=None, gt=0.0, le=500.0)
    water_g: float | None = Field(default=None, gt=0.0, le=5000.0)
    water_temp_c: float | None = Field(default=None, ge=0.0, le=105.0)
    steps: list[RecipeStep] = Field(default_factory=list[RecipeStep])

    @model_validator(mode="after")
    def _validate_step_order(self) -> SetupRecipe:
        for prev, curr in zip(self.steps, self.steps[1:], strict=False):
            if curr.at_s < prev.at_s:
                raise ValueError("recipe steps must be ordered by non-decreasing at_s")
        return self


class BrewSetup(BaseModel):
    """Optional pre-brew setup captured before recording."""

    model_config = ConfigDict(extra="forbid")

    hardware: SetupHardware | None = None
    bean: SetupBean | None = None
    water: SetupWater | None = None
    recipe: SetupRecipe | None = None


class GearItem(BaseModel):
    """Rich user gear card stored in ``MyGearProfile.items`` (v2.2)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    category: Literal["dripper", "filter", "grinder", "kettle", "scale", "water"]
    name: str = Field(min_length=1)
    subtitle: str = ""
    is_default: bool = False
    usual_clicks: int | None = Field(default=None, ge=0, le=500)
    tds_ppm: float | None = Field(default=None, ge=0.0, le=2000.0)
    color: Literal["yellow", "card", "sky", "mint", "cobalt", "red"] = "card"


class MyGearProfile(BaseModel):
    """User's saved equipment list used as a closed-set prior for vision detection."""

    model_config = ConfigDict(extra="forbid")

    drippers: list[str] = Field(default_factory=list[str])
    filters: list[str] = Field(default_factory=list[str])
    grinders: list[str] = Field(default_factory=list[str])
    kettles: list[str] = Field(default_factory=list[str])
    scales: list[str] = Field(default_factory=list[str])
    items: list[GearItem] = Field(default_factory=list[GearItem])


class DetectedEquipmentItem(BaseModel):
    """Identified or user-corrected brewing equipment item."""

    model_config = ConfigDict(extra="forbid")

    category: EquipmentCategory
    label: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    source: EquipmentSource = EquipmentSource.DETECTED


class BrewNoteTimelineItem(BaseModel):
    """Single measurable or unknown event in the extracted brew method timeline."""

    model_config = ConfigDict(extra="forbid")

    event: str = Field(min_length=1)
    start_s: float | None = Field(default=None, ge=0.0)
    end_s: float | None = Field(default=None, ge=0.0)
    duration_s: float | None = Field(default=None, ge=0.0)
    tag: MeasurementTag = MeasurementTag.MEASURED
    detail: str = ""


class BrewNoteSuggestion(BaseModel):
    """Rule-backed brewing suggestion citing the exact facts it rests on."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    based_on: list[str] = Field(min_length=1)
    helpful: bool | None = None
    chip_label: str | None = None
    action_patch: dict[str, Any] | None = None


class BeanComparison(BaseModel):
    """Comparison summary against the most recent previous brew of the same bean."""

    model_config = ConfigDict(extra="forbid")

    previous_brew_id: ULIDStr
    previous_brew_label: str = ""
    changes: list[str] = Field(default_factory=list[str])
    overall_score_delta: int | None = None


class BrewNote(BaseModel):
    """Structured brew summary, pour timeline, and fact-grounded suggestions."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    timeline: list[BrewNoteTimelineItem] = Field(default_factory=list[BrewNoteTimelineItem])
    suggestions: list[BrewNoteSuggestion] = Field(default_factory=list[BrewNoteSuggestion])
    plan_vs_actual: list[str] = Field(default_factory=list[str])
    bean_comparison: BeanComparison | None = None
    generated_by: str = Field(min_length=1)


class RLEMask(BaseModel):
    """COCO-style Run-Length Encoded binary mask."""

    model_config = ConfigDict(extra="forbid")

    counts: str = Field(min_length=1)
    size: tuple[Annotated[int, Field(gt=0)], Annotated[int, Field(gt=0)]]


class StateNode(BaseModel):
    """Single tracked entity state at frame ``t``: v_t^i = (t, i, m_t^i, n)."""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(ge=0)
    frame: int = Field(ge=0)
    name: str = Field(min_length=1)
    attributes: dict[str, str] = Field(default_factory=dict[str, str])


class TransformationEvent(BaseModel):
    """Physical state transition linking pre- and post-transformation object IDs."""

    model_config = ConfigDict(extra="forbid")

    frame: int = Field(ge=0)
    t_s: float = Field(ge=0.0)
    type: TransformationType
    pre_ids: list[int] = Field(min_length=1)
    post_ids: list[int] = Field(min_length=1)
    action: str = Field(min_length=1)
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    judge_verified: bool | None = None

    @model_validator(mode="after")
    def _validate_structure(self) -> TransformationEvent:
        if any(obj_id < 0 for obj_id in self.pre_ids + self.post_ids):
            raise ValueError("object IDs in pre_ids and post_ids must be non-negative")
        if len(set(self.pre_ids)) != len(self.pre_ids):
            raise ValueError("pre_ids must not contain duplicates")
        if len(set(self.post_ids)) != len(self.post_ids):
            raise ValueError("post_ids must not contain duplicates")

        if self.type == TransformationType.ASSEMBLY and len(self.pre_ids) < 2:
            raise ValueError("assembly transformation requires at least 2 pre_ids")
        if self.type == TransformationType.DISASSEMBLY and len(self.post_ids) < 2:
            raise ValueError("disassembly transformation requires at least 2 post_ids")
        if self.type != TransformationType.NONE and not set(self.pre_ids).isdisjoint(self.post_ids):
            raise ValueError(
                "pre_ids and post_ids must be disjoint after an assembly or disassembly"
            )
        return self


class ObjectRelation(BaseModel):
    """BARISTA-inspired directed typed relation between tracked objects."""

    model_config = ConfigDict(extra="forbid")

    source_id: int = Field(ge=0)
    target_id: int = Field(ge=0)
    relation_type: str = Field(min_length=1)
    value: str = Field(min_length=1)
    frame_start: int = Field(ge=0)
    frame_end: int = Field(ge=0)

    @model_validator(mode="after")
    def _validate_range(self) -> ObjectRelation:
        if self.frame_end < self.frame_start:
            raise ValueError("frame_end must be >= frame_start")
        return self


class BrewStateGraph(BaseModel):
    """Directed acyclic state graph plus optional object relations."""

    model_config = ConfigDict(extra="forbid")

    nodes: list[StateNode] = Field(default_factory=list[StateNode])
    transformations: list[TransformationEvent] = Field(default_factory=list[TransformationEvent])
    relations: list[ObjectRelation] = Field(default_factory=list[ObjectRelation])


class ProcessStep(BaseModel):
    """Continuous brewing phase segment with optional Phase 2 pouring mechanics."""

    model_config = ConfigDict(extra="forbid")

    phase: BrewPhase
    start_s: float = Field(ge=0.0)
    end_s: float = Field(ge=0.0)
    source: PhaseSource = PhaseSource.USER
    water_added_g: float | None = Field(default=None, ge=0.0)
    avg_flow_gs: float | None = Field(default=None, ge=0.0)
    avg_pour_height_cm: float | None = Field(default=None, ge=0.0)
    pour_pattern: PourPattern | None = None
    valve_state: ValveState | None = None
    swirl_detected: bool | None = None

    @model_validator(mode="after")
    def _validate_timestamps(self) -> ProcessStep:
        if self.end_s < self.start_s:
            raise ValueError("end_s must be >= start_s")
        return self


class TelemetryRef(BaseModel):
    """Reference to the standalone ``telemetry.csv`` time series file."""

    model_config = ConfigDict(extra="forbid")

    file: str | None = None
    columns: list[str] = Field(
        default_factory=lambda: ["t_s", "weight_g", "flow_gs", "spout_height_cm"]
    )


class Keyframes(BaseModel):
    """Relative paths to diagnostic brew keyframes."""

    model_config = ConfigDict(extra="forbid")

    bed_photo: str | None = None
    bloom_peak: str | None = None
    mid_pour: str | None = None


class AnalysisMeta(BaseModel):
    """Reproducibility parameters for the vision + TIPO pipeline run."""

    model_config = ConfigDict(extra="forbid")

    pipeline_version: str = Field(min_length=1)
    tracker: str = Field(min_length=1)
    mode: AnalysisMode
    tau: float = Field(ge=0.0, le=1.0)
    n_samples: int = Field(ge=1, le=64)
    k_points: int = Field(ge=1, le=16)


class MLLMCritique(BaseModel):
    """End-of-brew critique synthesized in Phase 2."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    bed_assessment: str = Field(min_length=1)
    actionable_tips: list[str] = Field(default_factory=list[str])
    model_id: str | None = None
    bypass_risk: str | None = None


class DatasetConsent(BaseModel):
    """Per-brew user consent for inclusion in ``BrewDataset/``."""

    model_config = ConfigDict(extra="forbid")

    dataset_use: bool
    consented_at: datetime | None = None

    @model_validator(mode="after")
    def _require_timestamp_when_consented(self) -> DatasetConsent:
        if self.dataset_use and self.consented_at is None:
            raise ValueError("consented_at is required when dataset_use is true")
        return self


class ModelProvenance(BaseModel):
    """Model name and licence attached to a dataset artifact."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    licence: str = Field(min_length=1)

    @field_validator("licence")
    @classmethod
    def _reject_agpl(cls, value: str) -> str:
        if "agpl" in value.lower():
            raise ValueError(
                f"AGPL-licensed models cannot be recorded for shipped exports: {value!r}"
            )
        return value


class Provenance(BaseModel):
    """Commercial-safe dataset provenance and consent record."""

    model_config = ConfigDict(extra="forbid")

    source: ProvenanceSource = ProvenanceSource.USER_CAPTURE
    contains_non_commercial_media: bool = False
    audio_stripped: bool = True
    consent: DatasetConsent
    models: list[ModelProvenance] = Field(default_factory=list[ModelProvenance])

    @model_validator(mode="after")
    def _enforce_commercial_safe(self) -> Provenance:
        if self.contains_non_commercial_media:
            raise ValueError(
                "BrewDataset entries must not contain non-commercial media "
                "(e.g., raw BARISTA CC BY-NC-4.0 assets)."
            )
        return self


class BedGeometry(BaseModel):
    """Two-layer dripper cone + 45°-parallax-corrected true coffee-bed geometry."""

    model_config = ConfigDict(extra="forbid")

    cone_center: tuple[float, float]
    cone_radii: tuple[float, float]
    bed_center: tuple[float, float]
    bed_radii: tuple[float, float]
    parallax_shift_px: tuple[float, float] = (0.0, 0.0)
    angle_deg: float = 0.0
    confidence: float = Field(ge=0.0, le=1.0)
    localizer: str = Field(min_length=1)


class PourMapEpisode(BaseModel):
    """Single validated water-pour episode mapped onto normalized true coffee-bed space."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1)
    start_s: float = Field(ge=0.0)
    end_s: float = Field(ge=0.0)
    duration_s: float = Field(ge=0.0)
    sample_count: int = Field(ge=0)
    center_pct: float = Field(ge=0.0, le=100.0)
    mid_ring_pct: float = Field(ge=0.0, le=100.0)
    wall_pct: float = Field(ge=0.0, le=100.0)
    pattern: PourMapPattern = PourMapPattern.MIXED
    net_rotations: float = Field(default=0.0, ge=0.0)
    mean_radius: float = Field(default=0.0, ge=0.0, le=1.5)
    radial_std: float = Field(default=0.0, ge=0.0, le=1.5)
    radial_trend: float = 0.0
    color_hex: str = Field(default="#FFD23F", min_length=4, max_length=9)
    points: list[tuple[float, float, float, float]] = Field(
        default_factory=list[tuple[float, float, float, float]]
    )


class PourMapResult(BaseModel):
    """Post-video spatial pour coverage map, bypass metrics, and per-pour kinematics."""

    model_config = ConfigDict(extra="forbid")

    fps: float = Field(gt=0.0, le=240.0)
    geometry_profile: GeometryProfile = GeometryProfile.CONICAL
    bed_geometry: BedGeometry
    bed_coverage_pct: float = Field(ge=0.0, le=100.0)
    center_pct: float = Field(ge=0.0, le=100.0)
    mid_ring_pct: float = Field(ge=0.0, le=100.0)
    wall_pct: float = Field(ge=0.0, le=100.0)
    overall_pattern: PourMapPattern = PourMapPattern.MIXED
    total_samples: int = Field(ge=0)
    quadrant_pct: dict[str, float] = Field(default_factory=dict[str, float])
    evenness_score: float = Field(default=0.0, ge=0.0, le=100.0)
    episodes: list[PourMapEpisode] = Field(default_factory=list[PourMapEpisode])


class BrewGraph(BaseModel):
    """Top-level ``brew_graph.json`` v2.2 schema (backward-compatible with v2.0/v2.1)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.0", "2.1", "2.2"] = "2.2"
    brew_id: ULIDStr
    label: str = Field(min_length=1)
    created_at: datetime
    video: VideoInfo
    setup: BrewSetup = Field(default_factory=BrewSetup)
    detected_equipment: list[DetectedEquipmentItem] = Field(
        default_factory=list[DetectedEquipmentItem]
    )
    brew_note: BrewNote | None = None
    pour_map: PourMapResult | None = None
    state_graph: BrewStateGraph = Field(default_factory=BrewStateGraph)
    process_steps: list[ProcessStep] = Field(default_factory=list[ProcessStep])
    telemetry: TelemetryRef = Field(default_factory=TelemetryRef)
    keyframes: Keyframes = Field(default_factory=Keyframes)
    analysis: AnalysisMeta | None = None
    critique: MLLMCritique | None = None
    provenance: Provenance
