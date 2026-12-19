"""Django-Q2 background tasks running the offline vision pipeline."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

from django.conf import settings

logger = logging.getLogger(__name__)

from brews.models import AnalysisJob, MediaAsset, ObjectPrompt
from brews.services import storage_service
from brews.services.brew_service import brew_media_dir, compute_bean_comparison, load_my_gear
from schema.api import AnalyzeRequest, ObjectPromptItem
from schema.brew_graph import (
    BrewSetup,
    DetectedEquipmentItem,
    EquipmentSource,
    MeasurementTag,
)
from schema.sensory_log import SensoryLog
from vision_engine.pipeline import run_offline_pipeline
from vision_engine.tracker import resolve_sam2_checkpoint


def _serialize_method_facts(facts: Any) -> dict[str, Any]:
    raw = asdict(facts)
    for key, val in list(raw.items()):
        if isinstance(val, MeasurementTag):
            raw[key] = val.value
    for ev in raw.get("pour_events", []):
        if isinstance(ev.get("tag"), MeasurementTag):
            ev["tag"] = ev["tag"].value
    for vev in raw.get("valve_events", []):
        if isinstance(vev.get("tag"), MeasurementTag):
            vev["tag"] = vev["tag"].value
    return raw


def run_brew_analysis(job_id: str) -> str:
    """Execute offline SAM 2.1 / MockTracker + TIPO + Equipment + BrewNote analysis."""
    job = AnalysisJob.objects.select_related("brew").get(id=job_id)
    brew = job.brew

    job.status = "running"
    job.progress = 0.02
    job.stage = "starting"
    job.error = None
    job.save(update_fields=["status", "progress", "stage", "error", "updated_at"])

    try:
        raw_cfg = dict(job.config or {})
        auto_triggered = bool(raw_cfg.pop("auto_triggered", False))
        config = AnalyzeRequest.model_validate(raw_cfg)
        raw_asset = brew.media_assets.get(kind="raw_video")
        video_path = Path(settings.MEDIA_ROOT) / raw_asset.relative_path
        storage_service.ensure_local_file(raw_asset.relative_path, video_path)
        out_dir = brew_media_dir(brew.id)
        prompts = [
            ObjectPromptItem.model_validate(
                {"label": p.label, "frame": p.frame, "points": p.points}
            )
            for p in brew.prompts.all()
        ]

        tracker_name = config.tracker
        if tracker_name != "mock" and resolve_sam2_checkpoint(tracker_name) is None:
            # Fall back to lightweight mock tracker only when no SAM 2.1 checkpoint is configured.
            if auto_triggered:
                tracker_name = "mock"

        setup = BrewSetup.model_validate(brew.setup or {})
        sensory = SensoryLog.model_validate(brew.sensory) if brew.sensory is not None else None
        my_gear = config.my_gear or load_my_gear(owner=brew.owner)
        bean_comparison = compute_bean_comparison(brew)
        llm_enabled = bool(
            config.llm_rewrite or getattr(settings, "BREWTIPO_BREW_NOTE_LLM_ENABLED", False)
        )

        def _on_progress(progress: float, stage: str) -> None:
            AnalysisJob.objects.filter(id=job.id).update(progress=progress, stage=stage)

        result = run_offline_pipeline(
            video_path=video_path,
            video_filename=video_path.name,
            prompts=prompts,
            output_dir=out_dir,
            tracker_name=tracker_name,
            my_gear=my_gear,
            setup=setup,
            sensory=sensory,
            bean_comparison=bean_comparison,
            llm_rewrite=llm_enabled,
            llm_endpoint=getattr(settings, "BREWTIPO_BREW_NOTE_LLM_ENDPOINT", None),
            llm_model=getattr(settings, "BREWTIPO_BREW_NOTE_LLM_MODEL", None),
            analysis_fps=config.analysis_fps,
            tau=config.tau,
            n_samples=config.n_samples,
            progress_cb=_on_progress,
        )

        if not prompts and result.prompts_used:
            for item in result.prompts_used:
                ObjectPrompt.objects.create(
                    brew=brew,
                    label=item.label,
                    frame=item.frame,
                    points=[pt.model_dump(mode="json") for pt in item.points],
                )

        if result.telemetry_path is not None and result.telemetry_path.exists():
            telemetry_rel = f"brews/{brew.id}/{result.telemetry_path.name}"
            storage_service.upload_file(
                result.telemetry_path, telemetry_rel, content_type="text/csv"
            )
            MediaAsset.objects.update_or_create(
                brew=brew,
                kind="telemetry_csv",
                defaults={
                    "relative_path": telemetry_rel,
                    "content_type": "text/csv",
                    "size_bytes": result.telemetry_path.stat().st_size,
                    "sha256": "",
                },
            )

        masks_path = out_dir / "masks.rle.json"
        masks_bytes = json.dumps(result.masks_rle, sort_keys=True).encode("utf-8")
        masks_path.write_bytes(masks_bytes)
        masks_rel = f"brews/{brew.id}/masks.rle.json"
        storage_service.upload_file(masks_path, masks_rel, content_type="application/json")

        MediaAsset.objects.update_or_create(
            brew=brew,
            kind="masks_rle",
            defaults={
                "relative_path": masks_rel,
                "content_type": "application/json",
                "size_bytes": len(masks_bytes),
                "sha256": "",
            },
        )
        overlay_rel = f"brews/{brew.id}/{result.overlay_path.name}"
        storage_service.upload_file(result.overlay_path, overlay_rel, content_type="video/mp4")
        MediaAsset.objects.update_or_create(
            brew=brew,
            kind="overlay_video",
            defaults={
                "relative_path": overlay_rel,
                "content_type": "video/mp4",
                "size_bytes": result.overlay_path.stat().st_size,
                "sha256": "",
            },
        )

        # Preserve any user-corrected equipment chips already recorded for this brew.
        existing_user_by_cat = {
            item.category: item
            for item in (
                DetectedEquipmentItem.model_validate(raw) for raw in (brew.detected_equipment or [])
            )
            if item.source == EquipmentSource.USER
        }
        merged_equipment: list[DetectedEquipmentItem] = []
        seen_cats = set()
        for item in result.detected_equipment:
            seen_cats.add(item.category)
            merged_equipment.append(existing_user_by_cat.get(item.category, item))
        for cat, item in existing_user_by_cat.items():
            if cat not in seen_cats:
                merged_equipment.append(item)

        brew.graph = result.state_graph.model_dump(mode="json")
        # Preserve user-edited phases if already manually edited; otherwise seed.
        if not brew.phases or all(p.get("source") == "auto" for p in brew.phases):
            brew.phases = [step.model_dump(mode="json") for step in result.process_steps]
        brew.detected_equipment = [item.model_dump(mode="json") for item in merged_equipment]
        brew.brew_note = result.brew_note.model_dump(mode="json")
        brew.method_facts = _serialize_method_facts(result.method_facts)
        brew.model_provenance = [m.model_dump(mode="json") for m in result.model_provenance]
        brew.needs_manual_prompts = result.needs_manual_prompts
        brew.video_meta = result.video_info.model_dump(mode="json")
        brew.analysis_meta = result.analysis_meta.model_dump(mode="json")
        brew.status = "analyzed"
        brew.save(
            update_fields=[
                "graph",
                "phases",
                "detected_equipment",
                "brew_note",
                "method_facts",
                "model_provenance",
                "needs_manual_prompts",
                "video_meta",
                "analysis_meta",
                "status",
                "updated_at",
            ]
        )

        job.status = "succeeded"
        job.progress = 1.0
        job.stage = "done"
        job.save(update_fields=["status", "progress", "stage", "updated_at"])
        return "succeeded"
    except Exception as exc:
        logger.exception("Brew analysis job %s failed", job_id)
        safe_error = (
            str(exc)
            if getattr(settings, "DEBUG", False)
            else "Video analysis failed. Please try re-uploading or adjusting prompts."
        )
        job.status = "failed"
        job.stage = "failed"
        job.error = safe_error
        job.save(update_fields=["status", "stage", "error", "updated_at"])
        raise
