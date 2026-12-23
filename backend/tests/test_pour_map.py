"""Unit and end-to-end tests for the streaming 15/30 fps Post-Video Pour Map backbone."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import av
import cv2
import numpy as np
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from schema.api import ObjectPromptItem, PromptPoint
from schema.brew_graph import (
    BrewGraph,
    GeometryProfile,
    ModelProvenance,
    PourMapPattern,
    PourMapResult,
)
from vision_engine.decoder import probe_video
from vision_engine.dripper_detector import (
    AutoPaperBedLocalizer,
    UserAnchorLocalizer,
    mask_to_ellipse,
    segment_true_coffee_bed,
)
from vision_engine.pipeline import run_pour_map_pipeline
from vision_engine.pour_map import (
    classify_pour_pattern,
    compute_ema_alpha,
    compute_lag_frames,
    compute_min_episode_samples,
    compute_spatial_metrics,
    compute_trim_frames,
)


def _write_synthetic_pour_video(
    path: Path,
    *,
    fps: int = 15,
    duration_s: float = 5.0,
    width: int = 320,
    height: int = 240,
) -> Path:
    """Create a realistic synthetic overhead pour-over MP4 with a circular water pour."""
    total = int(round(fps * duration_s))
    container = av.open(str(path), mode="w")
    try:
        stream: Any = container.add_stream("libx264", rate=fps)
        stream.width = width
        stream.height = height
        stream.pix_fmt = "yuv420p"
        stream.options = {"preset": "ultrafast", "crf": "20"}

        cx, cy = width // 2, height // 2
        for i in range(total):
            t_s = i / float(fps)
            # Warm wooden counter background
            frame = np.full((height, width, 3), (186, 146, 98), dtype=np.uint8)
            # White fluted paper filter cone
            cv2.circle(frame, (cx, cy), 56, (238, 236, 230), -1)
            for ang_deg in range(0, 360, 18):
                rad = math.radians(ang_deg)
                p1 = (int(cx + 34 * math.cos(rad)), int(cy + 34 * math.sin(rad)))
                p2 = (int(cx + 55 * math.cos(rad)), int(cy + 55 * math.sin(rad)))
                cv2.line(frame, p1, p2, (205, 202, 196), 1)
            # Warm dark-brown coffee bed offset slightly down-right (45° conical parallax!)
            bed_cx, bed_cy = cx + 6, cy + 5
            cv2.circle(frame, (bed_cx, bed_cy), 30, (78, 52, 32), -1)

            # Active circular water pour from t=1.2s to t=3.8s
            if 1.2 <= t_s <= 3.8:
                theta = (t_s - 1.2) * 3.8  # ~1.5 full circular turns
                r_pour = 14.0
                px = int(round(bed_cx + r_pour * math.cos(theta)))
                py = int(round(bed_cy + r_pour * math.sin(theta)))
                cv2.circle(frame, (px, py), 6, (245, 232, 200), -1)

            vf = av.VideoFrame.from_ndarray(frame, format="rgb24")
            for pkt in stream.encode(vf):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)
    finally:
        container.close()
    return path


def test_mask_to_ellipse_and_45deg_true_coffee_bed_parallax() -> None:
    # 1. Synthetic polygon/ellipse mask fitting
    mask = np.zeros((160, 160), dtype=np.uint8)
    cv2.ellipse(mask, (88, 76), (34, 24), 15, 0, 360, 255, -1)
    fit = mask_to_ellipse(mask)
    assert fit is not None
    assert abs(fit.cx - 88.0) < 2.0
    assert abs(fit.cy - 76.0) < 2.0
    assert fit.rx > 20.0 and fit.ry > 18.0

    # 2. 45° conical parallax recovery: white paper cone at (80, 80), warm brown bed at (94, 88)
    patch = np.full((160, 160, 3), (235, 232, 226), dtype=np.uint8)
    cv2.circle(patch, (94, 88), 24, (72, 46, 26), -1)
    bed_fit, conf = segment_true_coffee_bed(
        patch, cone_rx=52.0, cone_ry=48.0, profile=GeometryProfile.CONICAL
    )
    assert conf >= 0.55
    assert abs(bed_fit.cx - 94.0) < 3.5
    assert abs(bed_fit.cy - 88.0) < 3.5
    assert 18.0 <= bed_fit.rx <= 42.0


def test_frame_rate_invariance_10_15_30_fps() -> None:
    assert compute_lag_frames(10.0) == 1
    assert compute_lag_frames(15.0) == 2
    assert compute_lag_frames(30.0) == 3

    assert compute_min_episode_samples(10.0) == 15
    assert compute_min_episode_samples(15.0) == 22
    assert compute_min_episode_samples(30.0) == 45

    assert compute_trim_frames(10.0) == 2
    assert compute_trim_frames(15.0) == 3
    assert compute_trim_frames(30.0) == 5

    # Verify exponential EMA decays identically over 1.0 second at 10, 15, and 30 fps
    tau = 0.144
    remaining = []
    for fps in (10.0, 15.0, 30.0):
        alpha = compute_ema_alpha(fps, tau)
        val = 1.0
        for _ in range(int(round(1.0 * fps))):
            val *= 1.0 - alpha
        remaining.append(val)
    assert abs(remaining[0] - remaining[1]) < 1e-9
    assert abs(remaining[1] - remaining[2]) < 1e-9


def test_classify_pour_patterns_deterministic() -> None:
    # Center pour
    center_pts = [(i * 0.1, 0.10 * math.cos(i), 0.10 * math.sin(i), 1.5) for i in range(30)]
    c_res = classify_pour_pattern(center_pts)
    assert c_res.pattern == PourMapPattern.CENTER
    assert c_res.center_pct >= 90.0

    # Steady circular mid-ring pour (~1.5 rotations at r=0.52)
    circ_pts = [
        (i * 0.1, 0.52 * math.cos(i * 0.35), 0.52 * math.sin(i * 0.35), 1.5) for i in range(30)
    ]
    cir_res = classify_pour_pattern(circ_pts)
    assert cir_res.pattern == PourMapPattern.CIRCULAR
    assert cir_res.net_rotations >= 1.0
    assert cir_res.mid_ring_pct >= 90.0

    # Outward spiral (r from 0.12 -> 0.72 over ~1.5 rotations)
    spiral_out_pts = [
        (
            i * 0.1,
            (0.12 + 0.60 * (i / 29.0)) * math.cos(i * 0.35),
            (0.12 + 0.60 * (i / 29.0)) * math.sin(i * 0.35),
            1.5,
        )
        for i in range(30)
    ]
    so_res = classify_pour_pattern(spiral_out_pts)
    assert so_res.pattern == PourMapPattern.SPIRAL_OUT
    assert so_res.radial_trend > 0.0

    # Inward spiral (r from 0.72 -> 0.12)
    spiral_in_pts = [
        (
            i * 0.1,
            (0.72 - 0.60 * (i / 29.0)) * math.cos(i * 0.35),
            (0.72 - 0.60 * (i / 29.0)) * math.sin(i * 0.35),
            1.5,
        )
        for i in range(30)
    ]
    si_res = classify_pour_pattern(spiral_in_pts)
    assert si_res.pattern == PourMapPattern.SPIRAL_IN
    assert si_res.radial_trend < 0.0

    # Wall bypass (>= 15% at r >= 0.75)
    wall_pts = [
        (i * 0.1, 0.85 * math.cos(i * 0.2), 0.85 * math.sin(i * 0.2), 1.5) for i in range(25)
    ]
    w_res = classify_pour_pattern(wall_pts)
    assert w_res.pattern == PourMapPattern.WALL_BYPASS
    assert w_res.wall_pct >= 90.0

    # Quadrant evenness should be high (~100) for full circle
    cov, quads, evenness = compute_spatial_metrics(circ_pts)
    assert cov > 20.0
    assert evenness > 75.0
    assert set(quads.keys()) == {"NE", "NW", "SE", "SW"}


def test_localizers_auto_and_user_anchor() -> None:
    frame = np.full((240, 320, 3), (186, 146, 98), dtype=np.uint8)
    cv2.circle(frame, (168, 118), 54, (238, 236, 230), -1)
    cv2.circle(frame, (172, 122), 28, (72, 46, 26), -1)

    auto_loc = AutoPaperBedLocalizer().localize([frame, frame, frame])
    assert auto_loc is not None
    assert abs(auto_loc.cone_center[0] - 172 / 320.0) < 0.08
    assert abs(auto_loc.cone_center[1] - 122 / 240.0) < 0.08
    assert auto_loc.licence == "Apache-2.0"

    prompt = ObjectPromptItem(
        label="dripper",
        frame=0,
        points=[PromptPoint(x=0.52, y=0.48, positive=True)],
    )
    user_loc = UserAnchorLocalizer([prompt]).localize([frame])
    assert user_loc is not None
    assert user_loc.cone_center == (0.52, 0.48)
    assert user_loc.licence == "MIT"


def test_pour_map_pipeline_end_to_end_synthetic(tmp_path: Path) -> None:
    video_path = _write_synthetic_pour_video(tmp_path / "pour.mp4", fps=15, duration_s=5.0)
    out_dir = tmp_path / "out"

    res = run_pour_map_pipeline(
        video_path=video_path,
        video_filename="pour.mp4",
        prompts=[],
        output_dir=out_dir,
        target_fps=15.0,
    )
    assert res.pour_map is not None
    PourMapResult.model_validate(res.pour_map.model_dump(mode="json"))
    assert res.analysis_meta.tracker.startswith("pour_map:")
    assert res.pour_map_png_path is not None and res.pour_map_png_path.exists()
    assert res.overlay_path.exists()
    assert probe_video(res.overlay_path).width == 320

    # Commercial-safe licence verification (ModelProvenance rejects AGPL automatically).
    for prov in res.model_provenance:
        ModelProvenance.model_validate(prov.model_dump(mode="json"))
        assert "agpl" not in prov.licence.lower()

    # Synthetic circular pour from t=1.2..3.8s should be detected cleanly!
    assert len(res.pour_map.episodes) == 1
    ep = res.pour_map.episodes[0]
    assert ep.label == "Bloom"
    assert 0.9 <= ep.start_s <= 1.8
    assert 3.2 <= ep.end_s <= 4.2
    assert ep.pattern in (
        PourMapPattern.CIRCULAR,
        PourMapPattern.SPIRAL_OUT,
        PourMapPattern.SPIRAL_IN,
    )
    assert res.pour_map.bed_coverage_pct > 20.0
    assert any(step.phase.value == "bloom" for step in res.process_steps)


@pytest.mark.django_db
def test_api_default_pour_map_analysis_returns_map_and_png(settings: Any, tmp_path: Path) -> None:
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.Q_CLUSTER = {**settings.Q_CLUSTER, "sync": True}
    settings.BREWTIPO_API_TOKEN = "test-pour-map-token"
    settings.BREWTIPO_BACKGROUND_THREADS = False
    settings.BREWTIPO_POUR_MAP_FPS = 15.0

    client = Client()
    headers = {"HTTP_AUTHORIZATION": "Bearer test-pour-map-token"}

    create_resp = client.post(
        "/api/brews",
        data=json.dumps({"label": "Origami Pour Map Test", "setup": {}}),
        content_type="application/json",
        **headers,
    )
    assert create_resp.status_code == 201
    brew_id = create_resp.json()["brew_id"]

    vid_path = _write_synthetic_pour_video(tmp_path / "api_pour.mp4", fps=15, duration_s=4.5)
    up_resp = client.post(
        f"/api/brews/{brew_id}/media",
        data={
            "kind": "raw_video",
            "file": SimpleUploadedFile(
                "api_pour.mp4", vid_path.read_bytes(), content_type="video/mp4"
            ),
        },
        **headers,
    )
    assert up_resp.status_code == 200

    detail_resp = client.get(f"/api/brews/{brew_id}", **headers)
    assert detail_resp.status_code == 200
    data = detail_resp.json()
    assert data["tracker_name"].startswith("pour_map:")
    assert data["pour_map"] is not None
    assert data["pour_map"]["fps"] > 0
    assert len(data["pour_map"]["episodes"]) >= 1
    media_kinds = {m["kind"] for m in data["media"]}
    assert "pour_map_png" in media_kinds
    assert "overlay_video" in media_kinds

    png_resp = client.get(f"/api/brews/{brew_id}/media/pour_map_png", **headers)
    assert png_resp.status_code == 200
    assert png_resp["Content-Type"] == "image/png"

    # Single-page Pour Map PDF endpoint (attachment + inline preview)
    pdf_resp = client.get(f"/api/brews/{brew_id}/pour-map.pdf", **headers)
    assert pdf_resp.status_code == 200
    assert pdf_resp["Content-Type"] == "application/pdf"
    assert (
        'attachment; filename="brewtipo_pour_map_origami_pour_map_test.pdf"'
        in (pdf_resp["Content-Disposition"])
    )
    assert pdf_resp.content.startswith(b"%PDF-1.4")
    assert b"/Count 1" in pdf_resp.content
    assert pdf_resp.content.rstrip().endswith(b"%%EOF")

    inline_resp = client.get(f"/api/brews/{brew_id}/pour-map.pdf?inline=1", **headers)
    assert inline_resp.status_code == 200
    assert inline_resp["Content-Disposition"].startswith("inline;")

    # Fallback works even if cached PNG file is absent on ephemeral cloud storage.
    png_disk = settings.MEDIA_ROOT / "brews" / brew_id / "pour_map.png"
    if png_disk.exists():
        png_disk.unlink()
    fallback_pdf_resp = client.get(f"/api/brews/{brew_id}/pour-map.pdf", **headers)
    assert fallback_pdf_resp.status_code == 200
    assert fallback_pdf_resp.content.startswith(b"%PDF-1.4")

    # Draft brew without pour_map returns 404 cleanly.
    draft_resp = client.post(
        "/api/brews",
        data=json.dumps({"label": "Empty Draft", "setup": {}}),
        content_type="application/json",
        **headers,
    )
    draft_id = draft_resp.json()["brew_id"]
    assert client.get(f"/api/brews/{draft_id}/pour-map.pdf", **headers).status_code == 404

    # Confirm BrewGraph accepts pour_map cleanly.
    assert BrewGraph.model_fields["pour_map"] is not None


def test_pour_map_cloud_limits_ignore_legacy_mock_caps(settings: Any) -> None:
    from brews.tasks import _analysis_limits

    settings.BREWTIPO_ANALYSIS_MAX_LONG_SIDE = 360
    settings.BREWTIPO_ANALYSIS_MAX_FRAMES = 90
    settings.BREWTIPO_POUR_MAP_MAX_LONG_SIDE = 640
    settings.BREWTIPO_POUR_MAP_MAX_FRAMES = 6000
    assert _analysis_limits("pour_map") == (640, 6000)
    assert _analysis_limits("mock") == (360, 90)


def test_zero_lag_smoother_and_landing_prior() -> None:
    from vision_engine.pour_map import (
        PourSample,
        _build_landing_prior,
        _zero_lag_smooth_samples,
    )

    # Zero-lag smoother preserves peak timing of a symmetric wave (0 phase shift).
    n = 41
    samples = [
        PourSample(i, i / 30.0, float(np.sin(np.pi * i / (n - 1))), 0.0, 1.5) for i in range(n)
    ]
    smoothed = _zero_lag_smooth_samples(samples, fps=30.0)
    peak_idx = int(np.argmax([s.nx for s in smoothed]))
    assert abs(peak_idx - (n // 2)) <= 1

    # Landing prior falls back to uniform 1.0 when no dark spout tip is visible.
    yy, xx = np.ogrid[:160, :160]
    uniform = _build_landing_prior(None, xx, yy, 160, 80.0, 30.0, 30.0)
    assert float(uniform.min()) == 1.0 and float(uniform.max()) == 1.0

    # When spout tip points left from right side, prior peaks ahead of tip inside bed
    # while staying high across the far left wall (no short-range rim lock).
    guided = _build_landing_prior((105.0, 78.0, -1.0, 0.0), xx, yy, 160, 80.0, 30.0, 30.0)
    assert 0.19 <= float(guided.min()) <= 0.30
    assert float(guided.max()) >= 0.98
    assert float(guided[78, 56]) >= 0.85  # Far left side ahead of nozzle remains sensitive


def test_circular_pour_with_lower_right_metallic_spout_tracks_full_circle(tmp_path: Path) -> None:
    """Verify full 360-deg circular tracking on a foamy bed when a shiny silver/dark
    gooseneck spout sweeps continuously from the lower-right (SE) with SE hand shadow.
    """
    from vision_engine.pour_map import analyze_pour_map

    path = tmp_path / "spout_circle_foam.mp4"
    fps = 15
    width, height = 320, 240
    total = int(fps * 6.0)
    cx, cy = width // 2, height // 2

    container = av.open(str(path), mode="w")
    try:
        stream: Any = container.add_stream("libx264", rate=fps)
        stream.width = width
        stream.height = height
        stream.pix_fmt = "yuv420p"
        stream.options = {"preset": "ultrafast", "crf": "18"}

        yy, xx = np.ogrid[:height, :width]
        bed_mask = (xx - cx) ** 2 + (yy - cy) ** 2 <= 38**2
        # Subtle SE hand shadow gradient across lower-right half of the foamy bed
        se_shadow = np.clip(((xx - cx) + (yy - cy)) / 70.0, 0.0, 1.0) * 26.0

        for i in range(total):
            t_s = i / float(fps)
            frame = np.full((height, width, 3), (186, 152, 114), dtype=np.uint8)
            # Cool white/cyan fluted dripper collar
            cv2.circle(frame, (cx, cy), 64, (205, 228, 238), -1)
            # Warm pale-cream foamy coffee bed with SE hand shadow
            bed_f = np.full((height, width, 3), (195.0, 178.0, 146.0), dtype=np.float32)
            bed_f -= se_shadow[..., None]
            frame[bed_mask] = np.clip(bed_f[bed_mask], 0, 255).astype(np.uint8)

            if 1.0 <= t_s <= 4.6:
                theta = (t_s - 1.0) * 3.6  # ~2 full circular turns across NW, NE, SW, SE
                # True water impact crater (warm dark brown punching into pale foam!)
                r_hit = 18.0
                hx = int(round(cx + r_hit * math.cos(theta)))
                hy = int(round(cy + r_hit * math.sin(theta)))
                cv2.circle(frame, (hx, hy), 6, (92, 62, 34), -1)
                cv2.circle(frame, (hx, hy), 3, (140, 96, 54), -1)

                # Metallic gooseneck spout ALWAYS entering from right/lower-right (SE)
                tip_x = int(round(cx + 38 + 4 * math.cos(theta)))
                tip_y = int(round(hy + 2))
                hand_x = width - 1
                hand_y = int(round(cy + 36 + 8 * math.sin(theta)))
                # Dark underside + bright silver-gray achromatic top ridge
                cv2.line(frame, (hand_x, hand_y), (tip_x, tip_y), (62, 66, 70), 8)
                cv2.line(frame, (hand_x, hand_y - 2), (tip_x, tip_y - 2), (178, 182, 186), 3)

            vf = av.VideoFrame.from_ndarray(frame, format="rgb24")
            for pkt in stream.encode(vf):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)
    finally:
        container.close()

    run_out = analyze_pour_map(path, target_fps=15.0, max_long_side=320)
    res = run_out.result
    assert len(res.episodes) == 1
    assert res.evenness_score >= 65.0
    assert res.quadrant_pct["NW"] >= 12.0
    assert res.quadrant_pct["SW"] >= 12.0
    assert res.quadrant_pct["SE"] <= 48.0
