"""Commercial-safe ``BrewDataset/<brew_id>/`` exporter."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from schema.brew_graph import (
    AnalysisMeta,
    BrewGraph,
    BrewNote,
    BrewSetup,
    BrewStateGraph,
    DatasetConsent,
    DetectedEquipmentItem,
    Keyframes,
    ModelProvenance,
    ProcessStep,
    TelemetryRef,
    VideoInfo,
)
from schema.sensory_log import SensoryLog
from vision_engine.decoder import probe_video

from .provenance import ProvenanceViolationError, build_verified_provenance, validate_export_paths


@dataclass(frozen=True)
class ExportOutcome:
    """Summary of files written to ``BrewDataset/<brew_id>/``."""

    brew_id: str
    export_dir: Path
    files: list[str]
    exported_at: datetime


def strip_audio_to_mp4(source_video: Path, target_video: Path) -> VideoInfo:
    """Re-mux or transcode ``source_video`` into an audio-free H.264 MP4."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required to strip audio and write video.mp4")

    target_video.parent.mkdir(parents=True, exist_ok=True)
    # Try stream copy if source is already mp4/mov H.264, otherwise transcode cleanly.
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(source_video),
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(target_video),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=180)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ffmpeg audio-strip timed out after 180s") from exc
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg audio-strip failed ({res.returncode}): {res.stderr}")

    probed = probe_video(target_video)
    if probed.has_audio:
        raise ProvenanceViolationError("Exported video.mp4 still contains an audio stream")
    return VideoInfo(
        file="video.mp4",
        fps=round(probed.fps, 3),
        width=probed.width,
        height=probed.height,
        analysis_fps=10.0,
        has_audio=False,
    )


def export_brew_bundle(
    *,
    brew_id: str,
    label: str,
    created_at: datetime,
    setup: BrewSetup,
    state_graph: BrewStateGraph,
    process_steps: list[ProcessStep],
    sensory: SensoryLog,
    consent: DatasetConsent,
    analysis_meta: AnalysisMeta | None,
    models: list[ModelProvenance],
    detected_equipment: list[DetectedEquipmentItem] | None = None,
    brew_note: BrewNote | None = None,
    telemetry_ref: TelemetryRef | None = None,
    source_telemetry_csv_path: Path | None = None,
    source_video_path: Path,
    source_bed_photo_path: Path,
    source_masks_rle_path: Path | None,
    brew_media_dir: Path,
    dataset_root: Path,
    analysis_fps: float = 10.0,
    barista_root: Path | None = None,
    denylist_sha256: set[str] | None = None,
) -> ExportOutcome:
    """Validate provenance & schemas and write a complete ``BrewDataset/<brew_id>/`` folder."""
    sources = [source_video_path, source_bed_photo_path]
    if source_masks_rle_path is not None:
        sources.append(source_masks_rle_path)
    if source_telemetry_csv_path is not None:
        sources.append(source_telemetry_csv_path)

    validate_export_paths(
        source_paths=sources,
        expected_media_dir=brew_media_dir,
        barista_root=barista_root,
        denylist_sha256=denylist_sha256,
    )

    # Pre-validate consent and licences before touching filesystem
    provenance = build_verified_provenance(
        consent=consent,
        models=models,
        audio_stripped=True,
    )

    export_dir = dataset_root / brew_id
    tmp_dir = dataset_root / f".{brew_id}.tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    try:
        video_info = strip_audio_to_mp4(source_video_path, tmp_dir / "video.mp4")
        if analysis_meta is not None or analysis_fps != 10.0:
            video_info = VideoInfo(
                file="video.mp4",
                fps=video_info.fps,
                width=video_info.width,
                height=video_info.height,
                analysis_fps=analysis_fps,
                has_audio=False,
            )

        shutil.copy2(source_bed_photo_path, tmp_dir / "bed_photo.jpg")
        written_files = ["video.mp4", "bed_photo.jpg", "brew_graph.json", "sensory_log.json"]

        if source_masks_rle_path is not None:
            shutil.copy2(source_masks_rle_path, tmp_dir / "masks.rle.json")
            written_files.append("masks.rle.json")

        if source_telemetry_csv_path is not None:
            shutil.copy2(source_telemetry_csv_path, tmp_dir / "telemetry.csv")
            written_files.append("telemetry.csv")

        brew_graph = BrewGraph(
            brew_id=brew_id,
            label=label,
            created_at=created_at,
            video=video_info,
            setup=setup,
            detected_equipment=list(detected_equipment or []),
            brew_note=brew_note,
            state_graph=state_graph,
            process_steps=process_steps,
            telemetry=telemetry_ref or TelemetryRef(),
            keyframes=Keyframes(bed_photo="bed_photo.jpg"),
            analysis=analysis_meta,
            critique=None,
            provenance=provenance,
        )

        (tmp_dir / "brew_graph.json").write_text(
            json.dumps(brew_graph.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (tmp_dir / "sensory_log.json").write_text(
            json.dumps(sensory.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        if export_dir.exists():
            shutil.rmtree(export_dir)
        tmp_dir.replace(export_dir)
    except Exception:
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
        raise

    return ExportOutcome(
        brew_id=brew_id,
        export_dir=export_dir,
        files=sorted(written_files),
        exported_at=datetime.now(UTC),
    )
