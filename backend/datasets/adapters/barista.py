"""BARISTA (ramblr/BARISTA, CC BY-NC 4.0) read-only schema parser for offline experiments."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from schema.brew_graph import (
    BrewPhase,
    ObjectRelation,
    PhaseSource,
    ProcessStep,
    RLEMask,
    ValveState,
)


class BaristaImageRange(BaseModel):
    """Frame index span ``[image_id_start, image_id_end]`` in BARISTA."""

    model_config = ConfigDict(extra="ignore")

    image_id_start: int = Field(ge=0)
    image_id_end: int = Field(ge=0)

    @model_validator(mode="after")
    def _validate_span(self) -> BaristaImageRange:
        if self.image_id_end < self.image_id_start:
            raise ValueError("image_id_end must be >= image_id_start")
        return self


class BaristaCategory(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str


class BaristaAttributeRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    object_id: str
    attribute_type: str
    value: str
    image_ranges: list[BaristaImageRange] = Field(default_factory=list[BaristaImageRange])


class BaristaRelationRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    source_object_id: str
    target_object_id: str
    relation_type: str
    value: str
    image_ranges: list[BaristaImageRange] = Field(default_factory=list[BaristaImageRange])


class BaristaActivityRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    display_name: str
    activity_class_id: str
    image_range: BaristaImageRange


class BaristaVideoMetadata(BaseModel):
    model_config = ConfigDict(extra="ignore")

    document_id: str
    video_index: int = 0
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    frame_count: int = Field(gt=0)
    fps: float = Field(gt=0.0)
    length_in_ms: float = Field(gt=0.0)
    recording_device_type: str = ""
    recording_device_version: str = ""


class BaristaAnnotationItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    image_id: int = Field(ge=0)
    object_id: str
    bbox: list[float] = Field(min_length=4, max_length=4)
    segmentation: RLEMask | list[Any] | None = None
    area: float = Field(ge=0.0)


class BaristaCocoDocument(BaseModel):
    """Read-only schema parser for BARISTA ``coco_annotation.json`` files."""

    model_config = ConfigDict(extra="ignore")

    video_metadata: list[BaristaVideoMetadata] = Field(min_length=1)
    categories: list[BaristaCategory] = Field(default_factory=list[BaristaCategory])
    annotations: list[BaristaAnnotationItem] = Field(default_factory=list[BaristaAnnotationItem])
    attributes: list[BaristaAttributeRecord] = Field(default_factory=list[BaristaAttributeRecord])
    relations: list[BaristaRelationRecord] = Field(default_factory=list[BaristaRelationRecord])
    activities: list[BaristaActivityRecord] = Field(default_factory=list[BaristaActivityRecord])
    process_steps: list[BaristaActivityRecord] = Field(default_factory=list[BaristaActivityRecord])
    object_id_to_category_id: dict[str, str] = Field(default_factory=dict[str, str])
    split: str | None = None


_POUR_OVER_STEP_MAPPING: tuple[tuple[str, BrewPhase], ...] = (
    ("rinse", BrewPhase.RINSE),
    ("wet filter", BrewPhase.RINSE),
    ("dose", BrewPhase.DOSE),
    ("grind", BrewPhase.DOSE),
    ("bloom", BrewPhase.BLOOM),
    ("steep", BrewPhase.IMMERSION_STEEP),
    ("immersion", BrewPhase.IMMERSION_STEEP),
    ("swirl", BrewPhase.SWIRL),
    ("stir", BrewPhase.SWIRL),
    ("drawdown", BrewPhase.DRAWDOWN),
    ("wait for coffee", BrewPhase.DRAWDOWN),
    ("pour", BrewPhase.POUR_PULSE),
    ("extract", BrewPhase.POUR_PULSE),
    ("finish", BrewPhase.FINISHED),
)


def map_step_label_to_brew_phase(display_name: str) -> BrewPhase:
    """Map a BARISTA-style process step label onto BrewTIPO's pour-over state machine."""
    lowered = display_name.lower()
    for keyword, phase in _POUR_OVER_STEP_MAPPING:
        if keyword in lowered:
            return phase
    return BrewPhase.SETUP


def barista_document_to_schema_preview(doc: BaristaCocoDocument) -> dict[str, Any]:
    """Convert a BARISTA document into non-exportable ProcessStep/ObjectRelation previews."""
    fps = doc.video_metadata[0].fps
    uuid_to_int: dict[str, int] = {}

    def _int_id(raw_uuid: str) -> int:
        if raw_uuid not in uuid_to_int:
            uuid_to_int[raw_uuid] = len(uuid_to_int)
        return uuid_to_int[raw_uuid]

    steps: list[ProcessStep] = []
    for step in sorted(doc.process_steps, key=lambda s: s.image_range.image_id_start):
        phase = map_step_label_to_brew_phase(step.display_name)
        steps.append(
            ProcessStep(
                phase=phase,
                start_s=round(step.image_range.image_id_start / fps, 3),
                end_s=round(step.image_range.image_id_end / fps, 3),
                source=PhaseSource.AUTO,
                valve_state=ValveState.UNKNOWN,
                swirl_detected=(phase == BrewPhase.SWIRL),
            )
        )

    relations: list[ObjectRelation] = []
    for rel in doc.relations:
        src_id = _int_id(rel.source_object_id)
        dst_id = _int_id(rel.target_object_id)
        for span in rel.image_ranges:
            relations.append(
                ObjectRelation(
                    source_id=src_id,
                    target_id=dst_id,
                    relation_type=rel.relation_type,
                    value=rel.value,
                    frame_start=span.image_id_start,
                    frame_end=span.image_id_end,
                )
            )

    return {
        "source_license": "CC-BY-NC-4.0",
        "commercial_export_allowed": False,
        "fps": fps,
        "process_steps": steps,
        "relations": relations,
    }
