"""Integration tests for offline vision pipeline (PyAV + MockTracker + TIPO + render)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from schema.api import ObjectPromptItem, PromptPoint
from schema.brew_graph import TransformationType
from tipo import validate_brew_state_graph
from vision_engine.decoder import extract_jpeg_frame, probe_video
from vision_engine.pipeline import run_offline_pipeline
from vision_engine.tracker import MockTracker


def _make_synthetic_video(
    target: Path, *, with_audio: bool = True, duration_s: float = 0.8
) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        pytest.skip("ffmpeg binary not found")
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=white:s=320x240:r=10:d={duration_s}",
    ]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration_s}"])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p"])
    if with_audio:
        cmd.extend(["-c:a", "aac", "-shortest"])
    cmd.append(str(target))
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


def test_offline_pipeline_detects_disassembly_and_renders_overlay(tmp_path: Path) -> None:
    video_path = tmp_path / "sample.mp4"
    _make_synthetic_video(video_path, with_audio=True, duration_s=0.6)

    probed = probe_video(video_path)
    assert probed.has_audio is True
    assert probed.width == 320
    assert probed.height == 240

    jpeg = extract_jpeg_frame(video_path, 0.2)
    assert jpeg.startswith(b"\xff\xd8")

    # 1. Occlusion case: mask splits visually at frame 2, but single-point decoder
    #    reconstructs the intact object (part_a | part_b), so TIPO suppresses split.
    def _occluded_frames(frame_idx: int, h: int, w: int):
        if frame_idx < 2:
            m0 = np.zeros((h, w), dtype=bool)
            m0[40:140, 80:200] = True
            return {0: m0}, {0: "dripper_unit"}, {0: m0}
        if frame_idx == 2:
            part_a = np.zeros((h, w), dtype=bool)
            part_b = np.zeros((h, w), dtype=bool)
            part_a[30:90, 80:160] = True
            part_b[120:180, 160:240] = True
            return {0: part_a | part_b}, {0: "dripper_unit"}, {0: part_a | part_b}
        return None

    occluded_result = run_offline_pipeline(
        video_path=video_path,
        video_filename="sample.mp4",
        prompts=[
            ObjectPromptItem(
                label="dripper_unit",
                frame=0,
                points=[PromptPoint(x=0.4, y=0.4, positive=True)],
            )
        ],
        output_dir=tmp_path / "out_occluded",
        tracker=MockTracker(frame_override_fn=_occluded_frames),
        analysis_fps=10.0,
        tau=0.8,
        n_samples=4,
    )
    assert occluded_result.state_graph.transformations == []

    # 2. Genuine disassembly: frame 2 splits and each component decodes independently
    def _scripted_frames(frame_idx: int, h: int, w: int):
        if frame_idx < 2:
            m0 = np.zeros((h, w), dtype=bool)
            m0[40:140, 80:200] = True
            return {0: m0}, {0: "dripper_unit"}, {}
        if frame_idx == 2:
            part_a = np.zeros((h, w), dtype=bool)
            part_b = np.zeros((h, w), dtype=bool)
            part_a[30:90, 80:160] = True
            part_b[120:180, 160:240] = True
            return {0: part_a | part_b}, {0: "dripper_unit"}, {}
        return None

    tracker = MockTracker(frame_override_fn=_scripted_frames)
    prompts = [
        ObjectPromptItem(
            label="dripper_unit",
            frame=0,
            points=[PromptPoint(x=0.4, y=0.4, positive=True)],
        )
    ]

    out_dir = tmp_path / "out"
    result = run_offline_pipeline(
        video_path=video_path,
        video_filename="sample.mp4",
        prompts=prompts,
        output_dir=out_dir,
        tracker=tracker,
        analysis_fps=10.0,
        tau=0.8,
        n_samples=4,
    )

    validate_brew_state_graph(result.state_graph)
    assert len(result.state_graph.transformations) == 1
    ev = result.state_graph.transformations[0]
    assert ev.type == TransformationType.DISASSEMBLY
    assert ev.pre_ids == [0]
    assert len(ev.post_ids) == 2

    assert result.overlay_path.exists()
    overlay_info = probe_video(result.overlay_path)
    assert overlay_info.has_audio is False
    assert "0" in result.masks_rle
    assert len(result.process_steps) >= 1
