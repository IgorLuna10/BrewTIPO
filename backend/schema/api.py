"""API request/response Pydantic schemas shared with Django Ninja and web/iOS clients."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .brew_graph import (
    BrewNote,
    BrewSetup,
    BrewStateGraph,
    DatasetConsent,
    DetectedEquipmentItem,
    DripperType,
    MyGearProfile,
    PourMapResult,
    ProcessStep,
    ULIDStr,
)
from .sensory_log import SensoryDefects, SensoryLog, SensoryRatings


class PromptPoint(BaseModel):
    """Normalized [0, 1] point prompt for SAM 2.1 initialization."""

    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    positive: bool = True


class ObjectPromptItem(BaseModel):
    """Point (and optional normalized [x1, y1, x2, y2] box) prompts for one object."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1)
    frame: int = Field(ge=0)
    points: list[PromptPoint] = Field(min_length=1)
    box: list[float] | None = Field(default=None, min_length=4, max_length=4)


class PromptsUpdatePayload(BaseModel):
    """Payload for ``PUT /api/brews/{id}/prompts``."""

    model_config = ConfigDict(extra="forbid")

    prompts: list[ObjectPromptItem] = Field(min_length=1)


class PhasesUpdatePayload(BaseModel):
    """Payload for ``PUT /api/brews/{id}/phases``."""

    model_config = ConfigDict(extra="forbid")

    process_steps: list[ProcessStep]


class SensorySubmission(BaseModel):
    """Client submission payload for ``PUT /api/brews/{id}/sensory`` (omits computed ratios)."""

    model_config = ConfigDict(extra="forbid")

    taster_id: str = Field(min_length=1)
    tasted_at: datetime
    blind: bool = False
    beverage_g: float | None = Field(default=None, gt=0.0, le=5000.0)
    tds_percent: float | None = Field(default=None, gt=0.0, le=25.0)
    ratings: SensoryRatings
    defects: SensoryDefects
    flavor_notes: list[str] = Field(default_factory=list[str])
    comments: str = ""
    dataset_use: bool | None = None


class CreateBrewRequest(BaseModel):
    """Payload for ``POST /api/brews``."""

    model_config = ConfigDict(extra="forbid")

    brew_id: ULIDStr | None = None
    label: str | None = None
    created_at: datetime | None = None
    setup: BrewSetup = Field(default_factory=BrewSetup)
    consent: DatasetConsent | None = None


class AnalyzeRequest(BaseModel):
    """Optional parameters for ``POST /api/brews/{id}/analyze``."""

    model_config = ConfigDict(extra="forbid")

    tracker: Literal["pour_map", "sam2.1_hiera_small", "sam2.1_hiera_base_plus", "mock"] = (
        "pour_map"
    )
    analysis_fps: float | None = Field(default=None, gt=0.0, le=60.0)
    tau: float = Field(default=0.8, ge=0.0, le=1.0)
    n_samples: int = Field(default=8, ge=1, le=32)
    my_gear: MyGearProfile | None = None
    llm_rewrite: bool = False


class EquipmentUpdatePayload(BaseModel):
    """Payload for ``PUT /api/brews/{id}/equipment``."""

    model_config = ConfigDict(extra="forbid")

    detected_equipment: list[DetectedEquipmentItem]


class SuggestionFeedbackPayload(BaseModel):
    """Payload for ``PUT /api/brews/{id}/suggestions/feedback``."""

    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    helpful: bool | None = None


class MediaAssetOut(BaseModel):
    """Uploaded or generated media asset descriptor."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal[
        "raw_video",
        "bed_photo",
        "overlay_video",
        "pour_map_png",
        "masks_rle",
        "telemetry_csv",
    ]
    url: str
    content_type: str
    size_bytes: int = Field(ge=0)


class AnalysisJobStatus(BaseModel):
    """Job status returned by ``POST /api/brews/{id}/analyze`` and ``GET /api/jobs/{id}``."""

    model_config = ConfigDict(extra="forbid")

    job_id: ULIDStr
    brew_id: ULIDStr
    status: Literal["queued", "running", "succeeded", "failed"]
    progress: float = Field(ge=0.0, le=1.0)
    stage: str = ""
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class BrewListItem(BaseModel):
    """Compact summary item returned by ``GET /api/brews``."""

    model_config = ConfigDict(extra="forbid")

    brew_id: ULIDStr
    label: str
    created_at: datetime
    dripper: DripperType | None = None
    bean_summary: str = ""
    overall_rating: int | None = None
    overall_scale: Literal["1-5", "1-9"] = "1-9"
    has_sensory: bool = False
    dose_g: float | None = None
    water_g: float | None = None
    total_brew_time_s: float | None = None
    job_status: Literal["none", "queued", "running", "succeeded", "failed"] = "none"
    analysis_progress: float = Field(default=0.0, ge=0.0, le=1.0)
    analysis_error: str | None = None
    has_brew_note: bool = False
    has_video: bool = False
    has_bed_photo: bool = False
    exported: bool = False


class BrewDetail(BaseModel):
    """Full brew detail returned by ``GET /api/brews/{id}``."""

    model_config = ConfigDict(extra="forbid")

    brew_id: ULIDStr
    label: str
    created_at: datetime
    setup: BrewSetup
    detected_equipment: list[DetectedEquipmentItem] = Field(
        default_factory=list[DetectedEquipmentItem]
    )
    brew_note: BrewNote | None = None
    pour_map: PourMapResult | None = None
    needs_manual_prompts: bool = False
    graph: BrewStateGraph
    process_steps: list[ProcessStep]
    sensory: SensoryLog | None = None
    prompts: list[ObjectPromptItem] = Field(default_factory=list[ObjectPromptItem])
    media: list[MediaAssetOut] = Field(default_factory=list[MediaAssetOut])
    latest_job: AnalysisJobStatus | None = None
    tracker_name: str | None = None
    tipo_match_percent: int | None = Field(default=None, ge=0, le=100)
    total_brew_time_s: float | None = Field(default=None, ge=0.0)
    dataset_consent: DatasetConsent
    exported_path: str | None = None


class ExportResponse(BaseModel):
    """Response from ``POST /api/brews/{id}/export``."""

    model_config = ConfigDict(extra="forbid")

    brew_id: ULIDStr
    export_dir: str
    files: list[str]
    exported_at: datetime
