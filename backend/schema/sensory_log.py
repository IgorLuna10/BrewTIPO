"""BrewTIPO v2.2 Pydantic schemas for ``sensory_log.json``."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .brew_graph import ULIDStr

if TYPE_CHECKING:
    from .api import SensorySubmission


class SensoryResult(BaseModel):
    """Measured beverage metrics plus server-computed extraction ratios."""

    model_config = ConfigDict(extra="forbid")

    beverage_g: float | None = Field(default=None, gt=0.0, le=5000.0)
    tds_percent: float | None = Field(default=None, gt=0.0, le=25.0)
    brew_ratio: float | None = Field(default=None, gt=0.0, le=100.0)
    extraction_yield_percent: float | None = Field(default=None, gt=0.0, le=45.0)


class SensoryRatings(BaseModel):
    """Tasting ratings for SCA CVA 1-9 liking (v2.0) and 1-5 quick mobile scale (v2.2)."""

    model_config = ConfigDict(extra="forbid")

    scale: Literal["1-9 liking", "1-5 quick"] = "1-9 liking"
    acidity: int = Field(ge=1, le=9)
    sweetness: int = Field(ge=1, le=9)
    mouthfeel: int | None = Field(default=None, ge=1, le=9)
    body: int | None = Field(default=None, ge=1, le=5)
    clarity: int | None = Field(default=None, ge=1, le=9)
    aftertaste: int | None = Field(default=None, ge=1, le=9)
    overall: int = Field(ge=1, le=9)

    @model_validator(mode="after")
    def _validate_scale_bounds(self) -> SensoryRatings:
        if self.scale == "1-5 quick":
            for name, val in (
                ("acidity", self.acidity),
                ("sweetness", self.sweetness),
                ("overall", self.overall),
            ):
                if val > 5:
                    raise ValueError(f"{name} must be <= 5 when scale='1-5 quick', got {val}")
            if self.mouthfeel is not None and self.mouthfeel > 5:
                raise ValueError("mouthfeel must be <= 5 when scale='1-5 quick'")
            if self.body is None and self.mouthfeel is not None:
                self.body = self.mouthfeel
            elif self.mouthfeel is None and self.body is not None:
                self.mouthfeel = self.body
        else:
            for name, val in (
                ("mouthfeel", self.mouthfeel),
                ("clarity", self.clarity),
                ("aftertaste", self.aftertaste),
            ):
                if val is None:
                    raise ValueError(f"{name} is required when scale='1-9 liking'")
        return self


class SensoryDefects(BaseModel):
    """Sensory defect intensities on a 0-to-3 scale."""

    model_config = ConfigDict(extra="forbid")

    scale: Literal["0-3 intensity"] = "0-3 intensity"
    bitterness: int = Field(default=0, ge=0, le=3)
    astringency: int = Field(default=0, ge=0, le=3)


class SensoryLog(BaseModel):
    """Top-level ``sensory_log.json`` v2.2 schema (backward-compatible with v2.0)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.0", "2.2"] = "2.2"
    brew_id: ULIDStr
    taster_id: str = Field(min_length=1)
    tasted_at: datetime
    blind: bool = False
    result: SensoryResult
    ratings: SensoryRatings
    defects: SensoryDefects
    flavor_notes: list[str] = Field(default_factory=list[str])
    comments: str = ""


def build_sensory_log(
    *,
    brew_id: str,
    submission: SensorySubmission,
    dose_g: float | None = None,
    water_g: float | None = None,
) -> SensoryLog:
    """Construct a validated ``SensoryLog`` with server-computed ratios when dose/water exist."""
    brew_ratio: float | None = None
    if dose_g is not None and dose_g > 0.0 and water_g is not None and water_g > 0.0:
        brew_ratio = round(water_g / dose_g, 2)

    extraction_yield: float | None = None
    if (
        submission.tds_percent is not None
        and submission.beverage_g is not None
        and dose_g is not None
        and dose_g > 0.0
    ):
        extraction_yield = round((submission.tds_percent * submission.beverage_g) / dose_g, 2)

    schema_version: Literal["2.0", "2.2"] = (
        "2.0"
        if submission.ratings.scale == "1-9 liking" and submission.beverage_g is not None
        else "2.2"
    )

    return SensoryLog(
        schema_version=schema_version,
        brew_id=brew_id,
        taster_id=submission.taster_id,
        tasted_at=submission.tasted_at,
        blind=submission.blind,
        result=SensoryResult(
            beverage_g=submission.beverage_g,
            tds_percent=submission.tds_percent,
            brew_ratio=brew_ratio,
            extraction_yield_percent=extraction_yield,
        ),
        ratings=submission.ratings,
        defects=submission.defects,
        flavor_notes=list(submission.flavor_notes),
        comments=submission.comments,
    )
