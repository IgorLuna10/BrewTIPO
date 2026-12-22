"""Django-Q2 and background-thread tasks running the offline vision pipeline."""

from __future__ import annotations

import gc
import json
import logging
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from django.conf import settings
from django.db import connections
from django.utils import timezone
from django_q.tasks import async_task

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

logger = logging.getLogger(__name__)

# Serialize in-process background analyses so Render's 512 MB container never runs 2 at once.
_ANALYSIS_SEMAPHORE = threading.Semaphore(1)
_ACTIVE_JOBS_LOCK = threading.Lock()
_ACTIVE_JOB_IDS: set[str] = set()


def is_job_running_locally(job_id: str) -> bool:
    """Return True if ``job_id`` is currently queued or executing in a local worker thread."""
    with _ACTIVE_JOBS_LOCK:
        return job_id in _ACTIVE_JOB_IDS


def _run_analysis_in_thread(job_id: str) -> None:
    try:
        with _ANALYSIS_SEMAPHORE:
            try:
                run_brew_analysis(job_id)
            except Exception:
                # run_brew_analysis already persisted job.status = "failed" and logged traceback.
                pass
    finally:
        with _ACTIVE_JOBS_LOCK:
            _ACTIVE_JOB_IDS.discard(job_id)
        connections.close_all()
        gc.collect()


def dispatch_brew_analysis(job_id: str) -> None:
    """Dispatch analysis via background thread (Render single-dyno) or Django-Q2."""
    if getattr(settings, "BREWTIPO_BACKGROUND_THREADS", False):
        with _ACTIVE_JOBS_LOCK:
            if job_id in _ACTIVE_JOB_IDS:
                return
            _ACTIVE_JOB_IDS.add(job_id)
        thread = threading.Thread(
            target=_run_analysis_in_thread,
            args=(job_id,),
            name=f"brewtipo-analysis-{job_id[:8]}",
            daemon=True,
        )
        thread.start()
        return

    async_task(
        "brews.tasks.run_brew_analysis",
        job_id,
        sync=bool(settings.Q_CLUSTER.get("sync", False)),
    )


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


def _analysis_limits(tracker_name: str) -> tuple[int, int]:
    """Return ``(max_long_side, max_frames)`` tuned for low-memory cloud vs local GPU/MPS."""
    if tracker_name == "pour_map":
        pm_long_side = int(getattr(settings, "BREWTIPO_POUR_MAP_MAX_LONG_SIDE", 640) or 640)
        pm_max_frames = int(getattr(settings, "BREWTIPO_POUR_MAP_MAX_FRAMES", 6000) or 6000)
        return max(320, pm_long_side), max(300, pm_max_frames)
    env_long_side = int(getattr(settings, "BREWTIPO_ANALYSIS_MAX_LONG_SIDE", 0) or 0)
    env_max_frames = int(getattr(settings, "BREWTIPO_ANALYSIS_MAX_FRAMES", 0) or 0)
    is_mock = tracker_name == "mock"
    max_long_side = env_long_side if env_long_side > 0 else (360 if is_mock else 960)
    max_frames = env_max_frames if env_max_frames > 0 else (90 if is_mock else 3600)
    return max_long_side, max_frames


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
        raw_cfg.pop("auto_triggered", None)
        config = AnalyzeRequest.model_validate(raw_cfg)
        raw_asset = brew.media_assets.get(kind="raw_video")
        video_path = Path(settings.MEDIA_ROOT) / raw_asset.relative_path
        if not video_path.exists():
            storage_service.ensure_local_file(raw_asset.relative_path, video_path)
        if not video_path.exists():
            raise FileNotFoundError(
                "Uploaded brew video could not be found on server storage. Please re-upload it."
            )
        out_dir = brew_media_dir(brew.id)
        prompts = [
            ObjectPromptItem.model_validate(
                {"label": p.label, "frame": p.frame, "points": p.points}
            )
            for p in brew.prompts.all()
        ]

        tracker_name = config.tracker
        if (
            tracker_name not in ("mock", "pour_map")
            and resolve_sam2_checkpoint(tracker_name) is None
        ):
            # Always fall back cleanly when SAM 2.1 weights/runtime are not installed on this host.
            tracker_name = "mock"

        max_long_side, max_frames = _analysis_limits(tracker_name)
        if config.analysis_fps is not None:
            resolved_fps = float(config.analysis_fps)
        elif tracker_name == "pour_map":
            resolved_fps = float(getattr(settings, "BREWTIPO_POUR_MAP_FPS", 15.0))
        else:
            resolved_fps = 10.0

        onnx_path = str(getattr(settings, "BREWTIPO_SEG_ONNX_PATH", "") or "").strip() or None

        setup = BrewSetup.model_validate(brew.setup or {})
        sensory = SensoryLog.model_validate(brew.sensory) if brew.sensory is not None else None
        my_gear = config.my_gear or load_my_gear(owner=brew.owner)
        bean_comparison = compute_bean_comparison(brew)
        llm_enabled = bool(
            config.llm_rewrite or getattr(settings, "BREWTIPO_BREW_NOTE_LLM_ENABLED", False)
        )

        def _on_progress(progress: float, stage: str) -> None:
            AnalysisJob.objects.filter(id=job.id).update(
                progress=progress,
                stage=stage,
                updated_at=timezone.now(),
            )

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
            analysis_fps=resolved_fps,
            max_long_side=max_long_side,
            max_frames=max_frames,
            tau=config.tau,
            n_samples=config.n_samples,
            onnx_path=onnx_path,
            progress_cb=_on_progress,
        )

        _on_progress(0.97, "saving_results")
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
        if result.pour_map_png_path is not None and result.pour_map_png_path.exists():
            pm_rel = f"brews/{brew.id}/{result.pour_map_png_path.name}"
            storage_service.upload_file(result.pour_map_png_path, pm_rel, content_type="image/png")
            MediaAsset.objects.update_or_create(
                brew=brew,
                kind="pour_map_png",
                defaults={
                    "relative_path": pm_rel,
                    "content_type": "image/png",
                    "size_bytes": result.pour_map_png_path.stat().st_size,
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
        brew.pour_map = (
            result.pour_map.model_dump(mode="json") if result.pour_map is not None else None
        )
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
                "pour_map",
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
        if getattr(settings, "DEBUG", False):
            safe_error = str(exc)
        elif isinstance(exc, FileNotFoundError):
            safe_error = (
                "The uploaded video is no longer on server storage. "
                "Please upload the video again from this brew page."
            )
        else:
            safe_error = "Video analysis failed. Please tap Retry analysis or re-upload the video."
        job.status = "failed"
        job.stage = "failed"
        job.error = safe_error
        job.save(update_fields=["status", "stage", "error", "updated_at"])
        raise
    finally:
        gc.collect()
