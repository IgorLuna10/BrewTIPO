"""Domain service operations for brew CRUD, media handling, jobs, and exports."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.utils import timezone
from PIL import Image

from brews.models import AnalysisJob, Brew, ExportRecord, GearProfile, MediaAsset, ObjectPrompt
from brews.services import storage_service
from datasets.exporter import export_brew_bundle, strip_audio_to_mp4
from schema.api import (
    AnalysisJobStatus,
    AnalyzeRequest,
    BrewDetail,
    BrewListItem,
    CreateBrewRequest,
    EquipmentUpdatePayload,
    ExportResponse,
    MediaAssetOut,
    ObjectPromptItem,
    PhasesUpdatePayload,
    PromptsUpdatePayload,
    SensorySubmission,
    SuggestionFeedbackPayload,
)
from schema.brew_graph import (
    AnalysisMeta,
    BeanComparison,
    BrewNote,
    BrewSetup,
    BrewStateGraph,
    DatasetConsent,
    DetectedEquipmentItem,
    MeasurementTag,
    ModelProvenance,
    MyGearProfile,
    PourMapResult,
    ProcessStep,
    TelemetryRef,
    VideoInfo,
)
from schema.sensory_log import SensoryLog, build_sensory_log
from vision_engine.brew_note import build_brew_note
from vision_engine.decoder import probe_video
from vision_engine.method import BrewMethodFacts, PourEventFact, ValveEventFact

_ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm"}
_ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic"}
_MAX_UPLOAD_BYTES = 524_288_000  # 500 MB
_MAX_VIDEO_DURATION_S = 900.0  # 15 minutes
_MAX_IMAGE_PIXELS = 40_000_000  # 40 MP decompression-bomb guard


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65_536):
            hasher.update(chunk)
    return hasher.hexdigest()


def _strip_audio_on_upload(source: Path, target_mp4: Path, *, is_webm: bool) -> bool:
    """Strip audio immediately on upload. Uses fast stream copy for MP4/MOV when possible."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return False

    tmp_out = target_mp4.with_name(f".{target_mp4.stem}.noaudio.mp4")
    if not is_webm:
        fast_cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            str(source),
            "-an",
            "-c:v",
            "copy",
            "-movflags",
            "+faststart",
            str(tmp_out),
        ]
        try:
            res = subprocess.run(
                fast_cmd,
                capture_output=True,
                text=True,
                check=False,
                timeout=180,
            )
        except subprocess.TimeoutExpired:
            res = None
        if res is not None and res.returncode == 0 and tmp_out.exists():
            try:
                probed = probe_video(tmp_out)
                if not probed.has_audio:
                    tmp_out.replace(target_mp4)
                    return True
            except Exception:
                pass
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)

    try:
        strip_audio_to_mp4(source, tmp_out)
        tmp_out.replace(target_mp4)
        return True
    except Exception:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
        return False


def brew_media_dir(brew_id: str) -> Path:
    """Return the canonical directory under ``MEDIA_ROOT`` for a brew."""
    return Path(settings.MEDIA_ROOT) / "brews" / brew_id


def _my_gear_path() -> Path:
    return Path(settings.MEDIA_ROOT) / "my_gear.json"


def load_my_gear(owner: Any = None) -> MyGearProfile:
    """Load the user's saved My Gear profile from DB (with legacy file fallback)."""
    if owner is not None and getattr(owner, "is_authenticated", False):
        rec = GearProfile.objects.filter(owner=owner).first()
        if rec is not None:
            try:
                return MyGearProfile.model_validate(rec.profile or {})
            except Exception:
                return MyGearProfile()
        # One-time migration fallback for staff account if legacy JSON exists
        if getattr(owner, "is_staff", False):
            path = _my_gear_path()
            if path.exists():
                try:
                    return MyGearProfile.model_validate_json(path.read_text(encoding="utf-8"))
                except Exception:
                    return MyGearProfile()
        return MyGearProfile()

    path = _my_gear_path()
    if not path.exists():
        return MyGearProfile()
    try:
        return MyGearProfile.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:
        return MyGearProfile()


def save_my_gear(profile: MyGearProfile, owner: Any = None) -> MyGearProfile:
    """Persist the user's My Gear profile and keep closed-set string lists in sync."""
    if profile.items:
        cat_map: dict[str, list[str]] = {
            "dripper": list(profile.drippers),
            "filter": list(profile.filters),
            "grinder": list(profile.grinders),
            "kettle": list(profile.kettles),
            "scale": list(profile.scales),
        }
        for item in profile.items:
            if item.category in cat_map and item.name not in cat_map[item.category]:
                cat_map[item.category].append(item.name)
        profile = profile.model_copy(
            update={
                "drippers": cat_map["dripper"],
                "filters": cat_map["filter"],
                "grinders": cat_map["grinder"],
                "kettles": cat_map["kettle"],
                "scales": cat_map["scale"],
            }
        )

    if owner is not None and getattr(owner, "is_authenticated", False):
        GearProfile.objects.update_or_create(
            owner=owner,
            defaults={"profile": profile.model_dump(mode="json")},
        )
        return profile

    path = _my_gear_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(profile.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return profile


def _deserialize_method_facts(raw: dict[str, Any]) -> BrewMethodFacts:
    pours = [
        PourEventFact(
            index=int(p["index"]),
            start_s=float(p["start_s"]),
            end_s=float(p["end_s"]),
            duration_s=float(p["duration_s"]),
            water_added_g=p.get("water_added_g"),
            cumulative_g=p.get("cumulative_g"),
            avg_flow_gs=p.get("avg_flow_gs"),
            tag=MeasurementTag(p.get("tag", "measured")),
        )
        for p in raw.get("pour_events", [])
    ]
    valves = [
        ValveEventFact(
            t_s=float(v["t_s"]),
            state=v["state"],
            tag=MeasurementTag(v.get("tag", "measured")),
        )
        for v in raw.get("valve_events", [])
    ]
    return BrewMethodFacts(
        pour_events=pours,
        pour_events_tag=MeasurementTag(raw.get("pour_events_tag", "unknown")),
        bloom_start_s=raw.get("bloom_start_s"),
        bloom_end_s=raw.get("bloom_end_s"),
        bloom_duration_s=raw.get("bloom_duration_s"),
        bloom_tag=MeasurementTag(raw.get("bloom_tag", "unknown")),
        pour_count=raw.get("pour_count"),
        pour_count_tag=MeasurementTag(raw.get("pour_count_tag", "unknown")),
        pour_style=raw.get("pour_style", "unknown"),
        pour_style_tag=MeasurementTag(raw.get("pour_style_tag", "unknown")),
        drawdown_end_s=raw.get("drawdown_end_s"),
        drawdown_end_tag=MeasurementTag(raw.get("drawdown_end_tag", "unknown")),
        total_brew_time_s=raw.get("total_brew_time_s"),
        total_brew_time_tag=MeasurementTag(raw.get("total_brew_time_tag", "unknown")),
        is_switch=bool(raw.get("is_switch", False)),
        valve_events=valves,
        valve_tag=MeasurementTag(raw.get("valve_tag", "unknown")),
        has_scale=bool(raw.get("has_scale", False)),
        total_water_g=raw.get("total_water_g"),
        bloom_water_g=raw.get("bloom_water_g"),
        avg_flow_gs=raw.get("avg_flow_gs"),
        weight_tag=MeasurementTag(raw.get("weight_tag", "unknown")),
        telemetry_source=raw.get("telemetry_source"),
    )


def _normalized_bean_key(setup_dict: dict[str, Any] | None) -> str | None:
    if not isinstance(setup_dict, dict):
        return None
    bean = setup_dict.get("bean")
    if not isinstance(bean, dict):
        return None
    parts = [
        str(bean.get(k) or "").strip().lower()
        for k in ("roaster", "origin")
        if str(bean.get(k) or "").strip().lower() not in ("", "unknown")
    ]
    return " | ".join(parts) if parts else None


def compute_bean_comparison(brew: Brew) -> BeanComparison | None:
    """Find the most recent earlier brew of the same bean for the same owner."""
    key = _normalized_bean_key(brew.setup)
    if not key:
        return None
    qs = Brew.objects.filter(created_at__lt=brew.created_at).exclude(id=brew.id)
    if brew.owner_id is not None:
        qs = qs.filter(owner_id=brew.owner_id)
    else:
        qs = qs.filter(owner__isnull=True)
    earlier_brews = qs.order_by("-created_at")[:30]
    prev_brew: Brew | None = None
    for cand in earlier_brews:
        if _normalized_bean_key(cand.setup) == key:
            prev_brew = cand
            break
    if prev_brew is None:
        return None

    curr_setup = BrewSetup.model_validate(brew.setup or {})
    prev_setup = BrewSetup.model_validate(prev_brew.setup or {})
    changes: list[str] = []

    curr_drip = (
        curr_setup.hardware.dripper.value
        if curr_setup.hardware and curr_setup.hardware.dripper
        else None
    )
    prev_drip = (
        prev_setup.hardware.dripper.value
        if prev_setup.hardware and prev_setup.hardware.dripper
        else None
    )
    if curr_drip != prev_drip and (curr_drip or prev_drip):
        changes.append(f"Dripper: {prev_drip or 'unknown'} → {curr_drip or 'unknown'}")

    curr_grind = curr_setup.hardware.grind_setting if curr_setup.hardware else None
    prev_grind = prev_setup.hardware.grind_setting if prev_setup.hardware else None
    if curr_grind != prev_grind and (curr_grind or prev_grind):
        changes.append(f"Grind: {prev_grind or 'unknown'} → {curr_grind or 'unknown'}")

    curr_dose = curr_setup.recipe.dose_g if curr_setup.recipe else None
    prev_dose = prev_setup.recipe.dose_g if prev_setup.recipe else None
    if curr_dose != prev_dose and (curr_dose is not None or prev_dose is not None):
        changes.append(f"Dose: {prev_dose or '—'} g → {curr_dose or '—'} g")

    curr_water = curr_setup.recipe.water_g if curr_setup.recipe else None
    prev_water = prev_setup.recipe.water_g if prev_setup.recipe else None
    if curr_water != prev_water and (curr_water is not None or prev_water is not None):
        changes.append(f"Water: {prev_water or '—'} g → {curr_water or '—'} g")

    curr_pours = (
        (brew.method_facts or {}).get("pour_count") if isinstance(brew.method_facts, dict) else None
    )
    prev_pours = (
        (prev_brew.method_facts or {}).get("pour_count")
        if isinstance(prev_brew.method_facts, dict)
        else None
    )
    if curr_pours != prev_pours and (curr_pours is not None or prev_pours is not None):
        prev_s = prev_pours if prev_pours is not None else "unknown"
        curr_s = curr_pours if curr_pours is not None else "unknown"
        changes.append(f"Pours: {prev_s} → {curr_s}")

    score_delta: int | None = None
    if isinstance(brew.sensory, dict) and isinstance(prev_brew.sensory, dict):
        c_ratings = brew.sensory.get("ratings") or {}
        p_ratings = prev_brew.sensory.get("ratings") or {}
        c_ovr = c_ratings.get("overall")
        p_ovr = p_ratings.get("overall")
        if isinstance(c_ovr, int) and isinstance(p_ovr, int):
            c_max = 5 if c_ratings.get("scale") == "1-5 quick" else 9
            p_max = 5 if p_ratings.get("scale") == "1-5 quick" else 9
            if c_max == p_max:
                score_delta = c_ovr - p_ovr
                sign = "+" if score_delta > 0 else ""
                changes.append(
                    f"Overall score: {p_ovr}/{p_max} → {c_ovr}/{c_max} ({sign}{score_delta})"
                )
            else:
                changes.append(f"Overall score: {p_ovr}/{p_max} → {c_ovr}/{c_max}")

    if not changes:
        changes.append("Same setup recorded as previous brew of this bean.")

    return BeanComparison(
        previous_brew_id=prev_brew.id,
        previous_brew_label=prev_brew.label,
        changes=changes,
        overall_score_delta=score_delta,
    )


def _refresh_brew_note(brew: Brew) -> None:
    if not brew.method_facts:
        return
    facts = _deserialize_method_facts(brew.method_facts)
    equipment = [
        DetectedEquipmentItem.model_validate(item) for item in (brew.detected_equipment or [])
    ]
    sensory = SensoryLog.model_validate(brew.sensory) if brew.sensory is not None else None
    setup = BrewSetup.model_validate(brew.setup or {})
    existing_feedback: dict[str, bool | None] = {}
    if isinstance(brew.brew_note, dict):
        for s in brew.brew_note.get("suggestions", []):
            if isinstance(s, dict) and "text" in s:
                existing_feedback[str(s["text"])] = s.get("helpful")
    pour_map_obj = (
        PourMapResult.model_validate(brew.pour_map) if brew.pour_map is not None else None
    )
    note = build_brew_note(
        facts=facts,
        detected_equipment=equipment,
        sensory=sensory,
        setup=setup,
        bean_comparison=compute_bean_comparison(brew),
        pour_map=pour_map_obj,
        existing_feedback=existing_feedback,
    )
    brew.brew_note = note.model_dump(mode="json")


def create_brew(payload: CreateBrewRequest, *, owner: Any = None) -> BrewDetail:
    """Persist a new Brew record validated with v2.2 Pydantic schemas."""
    created_at = payload.created_at or timezone.now()
    dripper_label = (
        payload.setup.hardware.dripper.value
        if payload.setup.hardware and payload.setup.hardware.dripper
        else "brew"
    )
    label = (payload.label or "").strip() or f"{created_at.strftime('%Y-%m-%d')} {dripper_label}"
    consent = payload.consent or DatasetConsent(dataset_use=False, consented_at=None)
    brew_kwargs: dict[str, Any] = {
        "owner": owner if getattr(owner, "is_authenticated", False) else None,
        "label": label,
        "created_at": created_at,
        "setup": payload.setup.model_dump(mode="json"),
        "detected_equipment": [],
        "brew_note": None,
        "graph": BrewStateGraph().model_dump(mode="json"),
        "phases": [],
        "dataset_use": consent.dataset_use,
        "consented_at": consent.consented_at,
        "status": "created",
    }
    if payload.brew_id is not None:
        existing = Brew.objects.filter(id=payload.brew_id).first()
        if existing is not None:
            if (
                owner is not None
                and existing.owner_id is not None
                and existing.owner_id != getattr(owner, "id", None)
            ):
                raise PermissionError("Brew ID belongs to another user")
            return build_brew_detail(existing)
        brew_kwargs["id"] = payload.brew_id

    brew = Brew.objects.create(**brew_kwargs)
    return build_brew_detail(brew)


def delete_brew(brew: Brew) -> None:
    """Delete a brew record and purge its media from disk and cloud storage."""
    media_dir = brew_media_dir(brew.id)
    rel_paths = list(brew.media_assets.values_list("relative_path", flat=True))
    brew.delete()
    if media_dir.exists():
        shutil.rmtree(media_dir, ignore_errors=True)
    storage_service.delete_files(rel_paths)


def save_media_asset(brew: Brew, *, kind: str, uploaded: UploadedFile) -> MediaAssetOut:
    """Save an uploaded video (audio-stripped) or bed photo under ``media/brews/<id>/``."""
    if kind not in ("raw_video", "bed_photo"):
        raise ValueError("Upload kind must be 'raw_video' or 'bed_photo'")

    orig_name = uploaded.name or ""
    ext = Path(orig_name).suffix.lower()

    if kind == "raw_video":
        if ext not in _ALLOWED_VIDEO_EXTS:
            ext = ".mp4"
        target_name = f"raw_video{ext}"
        default_ct = (
            "video/webm" if ext == ".webm" else "video/quicktime" if ext == ".mov" else "video/mp4"
        )
    else:
        if ext not in _ALLOWED_IMAGE_EXTS:
            ext = ".jpg"
        target_name = f"bed_photo{ext}"
        default_ct = "image/jpeg"

    target_dir = brew_media_dir(brew.id)
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / target_name

    hasher = hashlib.sha256()
    size = 0
    try:
        with target_path.open("wb") as out:
            for chunk in uploaded.chunks():
                size += len(chunk)
                if size > _MAX_UPLOAD_BYTES:
                    raise ValueError("Upload exceeds maximum size of 500 MB")
                out.write(chunk)
                hasher.update(chunk)
    except Exception:
        target_path.unlink(missing_ok=True)
        raise

    digest = hasher.hexdigest()
    content_type = getattr(uploaded, "content_type", None) or default_ct

    if kind == "bed_photo":
        try:
            with Image.open(target_path) as img:
                w, h = img.size
                if w <= 0 or h <= 0 or (w * h) > _MAX_IMAGE_PIXELS:
                    raise ValueError("Image dimensions exceed safety limit (40 MP)")
                img.verify()
        except ValueError:
            target_path.unlink(missing_ok=True)
            raise
        except Exception as exc:
            target_path.unlink(missing_ok=True)
            raise ValueError("Uploaded bed_photo is not a valid image") from exc
    else:
        try:
            probed = probe_video(target_path)
        except Exception as exc:
            target_path.unlink(missing_ok=True)
            raise ValueError(f"Uploaded file is not a valid video: {exc}") from exc

        if probed.duration_s > _MAX_VIDEO_DURATION_S:
            target_path.unlink(missing_ok=True)
            raise ValueError("Video exceeds the 15-minute maximum brew duration")

        # Immediately strip audio (and normalize .webm -> .mp4) so voices are never persisted.
        if probed.has_audio or ext == ".webm":
            final_mp4 = target_dir / "raw_video.mp4"
            stripped = _strip_audio_on_upload(target_path, final_mp4, is_webm=(ext == ".webm"))
            if stripped:
                if target_path != final_mp4 and target_path.exists():
                    target_path.unlink(missing_ok=True)
                target_path = final_mp4
                target_name = "raw_video.mp4"
                content_type = "video/mp4"
                size = target_path.stat().st_size
                digest = _sha256_file(target_path)
                probed = probe_video(target_path)

        brew.video_meta = VideoInfo(
            file=target_name,
            fps=round(probed.fps, 3),
            width=probed.width,
            height=probed.height,
            analysis_fps=10.0,
            has_audio=probed.has_audio,
        ).model_dump(mode="json")
        if brew.status == "created":
            brew.status = "uploaded"
        brew.save(update_fields=["video_meta", "status", "updated_at"])

    rel_path = f"brews/{brew.id}/{target_name}"
    storage_service.upload_file(target_path, rel_path, content_type=content_type)
    asset, _ = MediaAsset.objects.update_or_create(
        brew=brew,
        kind=kind,
        defaults={
            "relative_path": rel_path,
            "content_type": content_type,
            "size_bytes": size,
            "sha256": digest,
        },
    )
    return _asset_to_schema(asset)


@transaction.atomic
def save_prompts(brew: Brew, payload: PromptsUpdatePayload) -> list[ObjectPromptItem]:
    """Replace object point prompts for ``brew``."""
    brew.prompts.all().delete()
    created: list[ObjectPromptItem] = []
    for item in payload.prompts:
        ObjectPrompt.objects.create(
            brew=brew,
            label=item.label,
            frame=item.frame,
            points=[pt.model_dump(mode="json") for pt in item.points],
        )
        created.append(item)
    if brew.status in ("created", "uploaded"):
        brew.status = "prompted"
        brew.save(update_fields=["status", "updated_at"])
    return created


def update_phases(brew: Brew, payload: PhasesUpdatePayload) -> list[ProcessStep]:
    """Validate and save user-corrected phase timeline segments."""
    ordered = sorted(payload.process_steps, key=lambda s: s.start_s)
    brew.phases = [step.model_dump(mode="json") for step in ordered]
    brew.save(update_fields=["phases", "updated_at"])
    return ordered


def update_equipment(brew: Brew, payload: EquipmentUpdatePayload) -> list[DetectedEquipmentItem]:
    """Save user-corrected detected equipment chips and refresh the brew note."""
    brew.detected_equipment = [item.model_dump(mode="json") for item in payload.detected_equipment]
    _refresh_brew_note(brew)
    brew.save(update_fields=["detected_equipment", "brew_note", "updated_at"])
    return list(payload.detected_equipment)


def save_suggestion_feedback(brew: Brew, payload: SuggestionFeedbackPayload) -> BrewNote:
    """Persist helpful / not helpful feedback on a brew note suggestion."""
    if brew.brew_note is None:
        raise ValueError("Brew has no brew_note yet")
    note = BrewNote.model_validate(brew.brew_note)
    if payload.index >= len(note.suggestions):
        raise ValueError(f"Suggestion index {payload.index} out of range")
    note.suggestions[payload.index].helpful = payload.helpful
    brew.brew_note = note.model_dump(mode="json")
    brew.save(update_fields=["brew_note", "updated_at"])
    return note


def save_sensory(brew: Brew, submission: SensorySubmission) -> SensoryLog:
    """Compute ratios from ``brew.setup.recipe`` when present and save ``SensoryLog``."""
    setup = BrewSetup.model_validate(brew.setup or {})
    dose_g = setup.recipe.dose_g if setup.recipe else None
    water_g = setup.recipe.water_g if setup.recipe else None
    sensory_log = build_sensory_log(
        brew_id=brew.id,
        submission=submission,
        dose_g=dose_g,
        water_g=water_g,
    )
    brew.sensory = sensory_log.model_dump(mode="json")
    update_fields = ["sensory", "updated_at"]

    if brew.method_facts:
        _refresh_brew_note(brew)
        update_fields.append("brew_note")

    if submission.dataset_use is not None:
        brew.dataset_use = submission.dataset_use
        brew.consented_at = timezone.now() if submission.dataset_use else None
        update_fields.extend(["dataset_use", "consented_at"])

    brew.save(update_fields=update_fields)
    return sensory_log


def reap_stale_jobs(brew: Brew | None = None, *, owner: Any = None) -> int:
    """Mark orphaned queued/running jobs (e.g. after worker OOM or restart) as failed."""
    from brews.tasks import is_job_running_locally

    timeout_s = max(30, int(getattr(settings, "BREWTIPO_ANALYSIS_STALE_TIMEOUT_S", 180)))
    cutoff = timezone.now() - timedelta(seconds=timeout_s)
    qs = AnalysisJob.objects.filter(status__in=("queued", "running"), updated_at__lt=cutoff)
    if brew is not None:
        qs = qs.filter(brew=brew)
    elif owner is not None and getattr(owner, "is_authenticated", False):
        qs = qs.filter(brew__owner=owner)

    stale_ids = [
        job_id for job_id in qs.values_list("id", flat=True) if not is_job_running_locally(job_id)
    ]
    if not stale_ids:
        return 0
    return AnalysisJob.objects.filter(id__in=stale_ids, status__in=("queued", "running")).update(
        status="failed",
        stage="failed",
        error=(
            "Analysis was interrupted on the server (worker restarted or ran out of memory). "
            "Tap Retry analysis to run it again."
        ),
        updated_at=timezone.now(),
    )


def queue_analysis_job(
    brew: Brew,
    config: AnalyzeRequest,
    *,
    require_prompts: bool = False,
    auto_triggered: bool = False,
    supersede_active: bool = False,
) -> AnalysisJobStatus:
    """Create an ``AnalysisJob`` after verifying raw_video exists."""
    if not brew.media_assets.filter(kind="raw_video").exists():
        raise ValueError("Cannot analyze brew without an uploaded raw_video")
    if require_prompts and not brew.prompts.exists():
        raise ValueError("Cannot analyze brew without object prompts")

    reap_stale_jobs(brew=brew)

    existing_active = brew.jobs.filter(status__in=("queued", "running")).first()
    if existing_active is not None:
        if supersede_active:
            brew.jobs.filter(status__in=("queued", "running")).update(
                status="failed",
                stage="superseded",
                error="Superseded by a new video upload.",
                updated_at=timezone.now(),
            )
        else:
            return job_to_schema(existing_active)

    cfg_dict = config.model_dump(mode="json")
    if auto_triggered:
        cfg_dict["auto_triggered"] = True

    job = AnalysisJob.objects.create(
        brew=brew,
        status="queued",
        progress=0.0,
        stage="queued",
        config=cfg_dict,
    )
    return job_to_schema(job)


def export_brew(brew: Brew) -> ExportResponse:
    """Export a complete, consent- and provenance-verified ``BrewDataset/<brew_id>/`` bundle."""
    if brew.sensory is None:
        raise ValueError("Sensory tasting log is required before exporting to BrewDataset")

    raw_video = brew.media_assets.filter(kind="raw_video").first()
    bed_photo = brew.media_assets.filter(kind="bed_photo").first()
    if raw_video is None or bed_photo is None:
        raise ValueError("Both raw_video and bed_photo must be uploaded before exporting")
    masks_asset = brew.media_assets.filter(kind="masks_rle").first()
    telemetry_asset = brew.media_assets.filter(kind="telemetry_csv").first()

    media_root = Path(settings.MEDIA_ROOT)
    source_video = media_root / raw_video.relative_path
    source_bed = media_root / bed_photo.relative_path
    storage_service.ensure_local_file(raw_video.relative_path, source_video)
    storage_service.ensure_local_file(bed_photo.relative_path, source_bed)
    source_masks = (media_root / masks_asset.relative_path) if masks_asset is not None else None
    if masks_asset is not None and source_masks is not None:
        storage_service.ensure_local_file(masks_asset.relative_path, source_masks)
    source_telemetry = (
        (media_root / telemetry_asset.relative_path) if telemetry_asset is not None else None
    )
    if telemetry_asset is not None and source_telemetry is not None:
        storage_service.ensure_local_file(telemetry_asset.relative_path, source_telemetry)
    telemetry_ref = (
        TelemetryRef(
            file="telemetry.csv",
            columns=["t_s", "weight_g", "flow_gs", "spout_height_cm", "source", "tag"],
        )
        if source_telemetry is not None
        else TelemetryRef()
    )

    setup = BrewSetup.model_validate(brew.setup or {})
    detected_equipment = [
        DetectedEquipmentItem.model_validate(item) for item in (brew.detected_equipment or [])
    ]
    brew_note = BrewNote.model_validate(brew.brew_note) if brew.brew_note is not None else None
    graph = BrewStateGraph.model_validate(brew.graph or {})
    steps = [ProcessStep.model_validate(p) for p in (brew.phases or [])]
    sensory = SensoryLog.model_validate(brew.sensory)
    analysis_meta = (
        AnalysisMeta.model_validate(brew.analysis_meta) if brew.analysis_meta is not None else None
    )
    consent = DatasetConsent(dataset_use=brew.dataset_use, consented_at=brew.consented_at)

    if brew.model_provenance:
        models_prov = [ModelProvenance.model_validate(m) for m in brew.model_provenance]
    else:
        models_prov = []
        if analysis_meta is not None:
            models_prov.append(ModelProvenance(name=analysis_meta.tracker, licence="Apache-2.0"))

    analysis_fps = float(brew.video_meta.get("analysis_fps", 10.0)) if brew.video_meta else 10.0

    outcome = export_brew_bundle(
        brew_id=brew.id,
        label=brew.label,
        created_at=brew.created_at,
        setup=setup,
        state_graph=graph,
        process_steps=steps,
        sensory=sensory,
        consent=consent,
        analysis_meta=analysis_meta,
        models=models_prov,
        detected_equipment=detected_equipment,
        brew_note=brew_note,
        telemetry_ref=telemetry_ref,
        source_telemetry_csv_path=source_telemetry,
        source_video_path=source_video,
        source_bed_photo_path=source_bed,
        source_masks_rle_path=source_masks,
        brew_media_dir=brew_media_dir(brew.id),
        dataset_root=Path(settings.BREW_DATASET_ROOT),
        analysis_fps=analysis_fps,
        barista_root=getattr(settings, "BARISTA_ROOT", None),
    )

    safe_export_ref = f"BrewDataset/{brew.id}"
    ExportRecord.objects.update_or_create(
        brew=brew,
        defaults={
            "export_dir": safe_export_ref,
            "files": outcome.files,
            "exported_at": outcome.exported_at,
        },
    )
    brew.status = "exported"
    brew.save(update_fields=["status", "updated_at"])

    return ExportResponse(
        brew_id=brew.id,
        export_dir=safe_export_ref,
        files=outcome.files,
        exported_at=outcome.exported_at,
    )


def _asset_to_schema(asset: MediaAsset) -> MediaAssetOut:
    return MediaAssetOut(
        kind=asset.kind,  # type: ignore[arg-type]
        url=f"/api/brews/{asset.brew_id}/media/{asset.kind}",
        content_type=asset.content_type,
        size_bytes=asset.size_bytes,
    )


def job_to_schema(job: AnalysisJob) -> AnalysisJobStatus:
    return AnalysisJobStatus(
        job_id=job.id,
        brew_id=job.brew_id,
        status=job.status,  # type: ignore[arg-type]
        progress=job.progress,
        stage=job.stage,
        error=job.error,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _extract_total_brew_time_s(brew: Brew, steps: list[ProcessStep]) -> float | None:
    if isinstance(brew.method_facts, dict):
        t = brew.method_facts.get("total_brew_time_s") or brew.method_facts.get("drawdown_end_s")
        if isinstance(t, (int, float)) and t >= 0:
            return float(t)
    if steps:
        return float(max(s.end_s for s in steps))
    return None


def _compute_tipo_match_percent(graph: BrewStateGraph) -> int | None:
    scores = [
        float(ev.score)
        for ev in graph.transformations
        if ev.score is not None and ev.type.value != "none"
    ]
    if not scores:
        return None
    return max(0, min(100, int(round((sum(scores) / len(scores)) * 100))))


def build_brew_list_item(brew: Brew) -> BrewListItem:
    setup = BrewSetup.model_validate(brew.setup or {})
    overall_rating: int | None = None
    overall_scale: str = "1-9"
    has_sensory = brew.sensory is not None
    if brew.sensory and isinstance(brew.sensory, dict):
        ratings = brew.sensory.get("ratings")
        if isinstance(ratings, dict):
            if isinstance(ratings.get("overall"), int):
                overall_rating = ratings["overall"]
            if ratings.get("scale") == "1-5 quick":
                overall_scale = "1-5"

    latest_job = brew.jobs.first()
    media_kinds = set(brew.media_assets.values_list("kind", flat=True))
    exported = hasattr(brew, "export_record")
    steps = [ProcessStep.model_validate(p) for p in (brew.phases or [])]

    dripper = setup.hardware.dripper if setup.hardware else None
    bean_parts = [
        part
        for part in (
            setup.bean.roaster if setup.bean else None,
            setup.bean.origin if setup.bean else None,
        )
        if part
    ]
    bean_summary = " — ".join(bean_parts) if bean_parts else "No bean details"

    return BrewListItem(
        brew_id=brew.id,
        label=brew.label,
        created_at=brew.created_at,
        dripper=dripper,
        bean_summary=bean_summary,
        overall_rating=overall_rating,
        overall_scale=overall_scale,  # type: ignore[arg-type]
        has_sensory=has_sensory,
        dose_g=(setup.recipe.dose_g if setup.recipe else None),
        water_g=(setup.recipe.water_g if setup.recipe else None),
        total_brew_time_s=_extract_total_brew_time_s(brew, steps),
        job_status=(latest_job.status if latest_job else "none"),  # type: ignore[arg-type]
        analysis_progress=(float(latest_job.progress) if latest_job else 0.0),
        analysis_error=(latest_job.error if latest_job else None),
        has_brew_note=brew.brew_note is not None,
        has_video="raw_video" in media_kinds,
        has_bed_photo="bed_photo" in media_kinds,
        exported=exported,
    )


def build_brew_detail(brew: Brew) -> BrewDetail:
    setup = BrewSetup.model_validate(brew.setup or {})
    detected_equipment = [
        DetectedEquipmentItem.model_validate(item) for item in (brew.detected_equipment or [])
    ]
    brew_note = BrewNote.model_validate(brew.brew_note) if brew.brew_note is not None else None
    pour_map = PourMapResult.model_validate(brew.pour_map) if brew.pour_map is not None else None
    graph = BrewStateGraph.model_validate(brew.graph or {})
    steps = [ProcessStep.model_validate(p) for p in (brew.phases or [])]
    sensory = SensoryLog.model_validate(brew.sensory) if brew.sensory is not None else None
    prompts = [
        ObjectPromptItem.model_validate({"label": p.label, "frame": p.frame, "points": p.points})
        for p in brew.prompts.all()
    ]
    media = [_asset_to_schema(asset) for asset in brew.media_assets.all()]
    latest_job = brew.jobs.first()
    export_rec = getattr(brew, "export_record", None)
    tracker_name = (
        str(brew.analysis_meta.get("tracker"))
        if isinstance(brew.analysis_meta, dict) and brew.analysis_meta.get("tracker")
        else None
    )

    return BrewDetail(
        brew_id=brew.id,
        label=brew.label,
        created_at=brew.created_at,
        setup=setup,
        detected_equipment=detected_equipment,
        brew_note=brew_note,
        pour_map=pour_map,
        needs_manual_prompts=bool(brew.needs_manual_prompts),
        graph=graph,
        process_steps=steps,
        sensory=sensory,
        prompts=prompts,
        media=media,
        latest_job=(job_to_schema(latest_job) if latest_job else None),
        tracker_name=tracker_name,
        tipo_match_percent=_compute_tipo_match_percent(graph),
        total_brew_time_s=_extract_total_brew_time_s(brew, steps),
        dataset_consent=DatasetConsent(
            dataset_use=brew.dataset_use,
            consented_at=brew.consented_at,
        ),
        exported_path=(f"BrewDataset/{brew.id}" if export_rec else None),
    )
