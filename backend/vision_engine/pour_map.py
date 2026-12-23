"""Streaming 15/30 fps Post-Video Pour Map engine with 45° true coffee-bed lock.

Key properties:
  - Frame-rate invariant across 10, 15, 30, and 60 fps (fixed 100 ms temporal lag,
    FPS-scaled episode thresholds, exponential time-constant EMA smoothing).
  - Streaming low-RAM execution (< 130 MB peak): keeps only 160x160 grayscale patches
    and a tiny calm RGB reservoir in memory, and stream-encodes ``overlay.mp4``
    frame-by-frame directly into PyAV without buffering RGB frames.
  - Two-layer 45° parallax correction: stabilizes on the outer cone rim, then segments
    and re-centers onto the actual warm brown coffee bed before mapping water impacts.
  - Deterministic polar pour-pattern classification + quadrant evenness analysis.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import av
import av.error
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from schema.api import ObjectPromptItem
from schema.brew_graph import (
    BedGeometry,
    BrewSetup,
    DripperType,
    FilterShape,
    GeometryProfile,
    PourMapEpisode,
    PourMapPattern,
    PourMapResult,
)

from .dripper_detector import (
    AutoPaperBedLocalizer,
    DripperLocalization,
    DripperLocalizer,
    RfDetrOnnxLocalizer,
    resolve_localizer,
    segment_true_coffee_bed,
)

ProgressCallback = Callable[[float, str], None]

# Parameterized concentric mask multipliers relative to TRUE coffee-bed radii.
GEOMETRY_PROFILES: dict[GeometryProfile, dict[str, float]] = {
    GeometryProfile.CONICAL: {
        "impact_scale": 0.98,
        "rim_inner": 1.08,
        "rim_outer": 1.60,
        "outer_inner": 1.40,
        "outer_outer": 2.15,
        "max_impact_area_frac": 0.40,
    },
    GeometryProfile.FLAT_BOTTOM: {
        "impact_scale": 0.98,
        "rim_inner": 1.04,
        "rim_outer": 1.50,
        "outer_inner": 1.32,
        "outer_outer": 2.00,
        "max_impact_area_frac": 0.44,
    },
}

EPISODE_PALETTE_RGB: tuple[tuple[int, int, int], ...] = (
    (255, 210, 63),  # Bloom - Gold
    (240, 101, 72),  # Pour 1 - Coral
    (72, 202, 228),  # Pour 2 - Cyan
    (199, 125, 255),  # Pour 3 - Violet
    (128, 237, 153),  # Pour 4 - Mint
)

EPISODE_PALETTE_HEX: tuple[str, ...] = (
    "#FFD23F",
    "#F06548",
    "#48CAE4",
    "#C77DFF",
    "#80ED99",
)


@dataclass
class PourSample:
    """Single detected water-impact point inside normalized true coffee-bed space."""

    frame_idx: int
    t_s: float
    nx: float
    ny: float
    strength: float


@dataclass
class PatternMetrics:
    """Deterministic polar kinematics and pattern label for a pour trajectory."""

    pattern: PourMapPattern
    center_pct: float
    mid_ring_pct: float
    wall_pct: float
    net_rotations: float
    mean_radius: float
    radial_std: float
    radial_trend: float


@dataclass
class PourMapRunOutput:
    """Full output of running the streaming Pour Map analyzer on one video."""

    result: PourMapResult
    source_fps: float
    width: int
    height: int
    has_audio: bool
    duration_s: float
    localizer_name: str
    localizer_licence: str
    frame_centers: list[tuple[float, float]]
    frame_timestamps_s: list[float]
    valid_lock: np.ndarray
    bed_rx_px: float
    bed_ry_px: float
    episode_samples_by_frame: dict[int, tuple[PourSample, str, tuple[int, int, int]]]


# ---------------------------------------------------------------------------
# Frame-rate-invariant constants
# ---------------------------------------------------------------------------
def compute_lag_frames(fps: float) -> int:
    """Fixed 100 ms temporal lag for frame-rate-invariant water motion magnitude."""
    return max(1, int(round(0.10 * max(1.0, fps))))


def compute_min_episode_samples(fps: float) -> int:
    """Minimum validated impact samples (~1.5 s of active hits) scaled by FPS."""
    return max(10, int(round(1.5 * max(1.0, fps))))


def compute_trim_frames(fps: float) -> int:
    """Leading/trailing spout-entry frames (~180 ms) to trim near the rim edge."""
    return max(1, int(round(0.18 * max(1.0, fps))))


def compute_ema_alpha(fps: float, tau_s: float) -> float:
    """Time-constant exponential smoothing factor ``1 - exp(-dt / tau)``."""
    dt = 1.0 / max(1.0, fps)
    return float(1.0 - math.exp(-dt / max(1e-4, tau_s)))


def infer_geometry_profile(setup: BrewSetup | None) -> GeometryProfile:
    """Select ``conical`` vs ``flat_bottom`` geometry profile from BrewSetup."""
    if setup is not None and setup.hardware is not None:
        if setup.hardware.filter_shape == FilterShape.WAVE:
            return GeometryProfile.FLAT_BOTTOM
        if setup.hardware.dripper in (
            DripperType.V60,
            DripperType.ORIGAMI,
            DripperType.HARIO_SWITCH,
        ):
            return GeometryProfile.CONICAL
    return GeometryProfile.CONICAL


def _fmt_mmss(sec: float) -> str:
    total = max(0, int(round(sec)))
    return f"{total // 60}:{total % 60:02d}"


def _scaled_even_dims(src_w: int, src_h: int, max_long_side: int) -> tuple[int, int]:
    long_side = max(src_w, src_h)
    if long_side <= max_long_side:
        tw, th = src_w, src_h
    else:
        scale = max_long_side / float(long_side)
        tw = max(2, int(round(src_w * scale)))
        th = max(2, int(round(src_h * scale)))
    return max(2, tw - (tw % 2)), max(2, th - (th % 2))


# ---------------------------------------------------------------------------
# Polar kinematics & deterministic pour-pattern classification
# ---------------------------------------------------------------------------
def classify_pour_pattern(
    points: Sequence[tuple[float, float, float, float]],
) -> PatternMetrics:
    """Classify a sequence of ``(t_s, nx, ny, strength)`` points deterministically."""
    if not points:
        return PatternMetrics(
            pattern=PourMapPattern.MIXED,
            center_pct=0.0,
            mid_ring_pct=0.0,
            wall_pct=0.0,
            net_rotations=0.0,
            mean_radius=0.0,
            radial_std=0.0,
            radial_trend=0.0,
        )

    ts = np.array([p[0] for p in points], dtype=np.float64)
    xs = np.array([p[1] for p in points], dtype=np.float64)
    ys = np.array([p[2] for p in points], dtype=np.float64)
    rs = np.hypot(xs, ys)

    n = len(rs)
    center_pct = round(100.0 * float(np.sum(rs < 0.35)) / n, 1)
    mid_ring_pct = round(100.0 * float(np.sum((rs >= 0.35) & (rs < 0.75))) / n, 1)
    wall_pct = round(100.0 * float(np.sum(rs >= 0.75)) / n, 1)

    mean_radius = round(float(np.mean(rs)), 4)
    radial_std = round(float(np.std(rs)), 4)

    # Unwrapped angular sweep (ignore very near-origin points where angle is noisy).
    non_origin = rs >= 0.08
    if int(np.sum(non_origin)) >= 3:
        thetas = np.arctan2(ys[non_origin], xs[non_origin])
        unwrapped = np.unwrap(thetas)
        net_sweep_rad = abs(float(unwrapped[-1] - unwrapped[0]))
        # Also track cumulative directional sweep for multi-loop circular pours.
        dtheta = np.diff(unwrapped)
        pos_sweep = float(np.sum(dtheta[dtheta > 0]))
        neg_sweep = abs(float(np.sum(dtheta[dtheta < 0])))
        dominant_sweep = max(net_sweep_rad, max(pos_sweep, neg_sweep) * 0.85)
        net_rotations = round(dominant_sweep / (2.0 * math.pi), 3)
    else:
        net_rotations = 0.0

    # Linear radial trend (radius per second): positive = outward spiral, negative = inward.
    if len(ts) >= 3 and float(ts[-1] - ts[0]) > 0.25:
        t_rel = ts - ts[0]
        denom = float(np.dot(t_rel - t_rel.mean(), t_rel - t_rel.mean()))
        if denom > 1e-6:
            slope = float(np.dot(t_rel - t_rel.mean(), rs - rs.mean()) / denom)
        else:
            slope = 0.0
    else:
        slope = 0.0
    radial_trend = round(slope, 4)

    # Deterministic transparent rule hierarchy
    if wall_pct >= 15.0:
        pattern = PourMapPattern.WALL_BYPASS
    elif center_pct >= 65.0 and mean_radius < 0.35:
        pattern = PourMapPattern.CENTER
    elif net_rotations >= 0.75 and radial_std >= 0.16:
        pattern = PourMapPattern.SPIRAL_OUT if radial_trend >= 0.0 else PourMapPattern.SPIRAL_IN
    elif net_rotations >= 0.75 and (mid_ring_pct >= 35.0 or mean_radius >= 0.25):
        pattern = PourMapPattern.CIRCULAR
    else:
        pattern = PourMapPattern.MIXED

    return PatternMetrics(
        pattern=pattern,
        center_pct=center_pct,
        mid_ring_pct=mid_ring_pct,
        wall_pct=wall_pct,
        net_rotations=net_rotations,
        mean_radius=mean_radius,
        radial_std=radial_std,
        radial_trend=radial_trend,
    )


def compute_spatial_metrics(
    points: Sequence[tuple[float, float, float, float]],
) -> tuple[float, dict[str, float], float]:
    """Return ``(bed_coverage_pct, quadrant_pct, evenness_score)``."""
    if not points:
        return 0.0, {"NE": 0.0, "NW": 0.0, "SE": 0.0, "SW": 0.0}, 0.0

    cov_grid = np.zeros((64, 64), dtype=np.float32)
    counts = {"NE": 0, "NW": 0, "SE": 0, "SW": 0}
    for _, nx, ny, _ in points:
        gx = int(round((nx * 0.45 + 0.5) * 63))
        gy = int(round((ny * 0.45 + 0.5) * 63))
        if 0 <= gx < 64 and 0 <= gy < 64:
            cv2.circle(cov_grid, (gx, gy), 5, 1.0, -1)
        if nx >= 0 and ny < 0:
            counts["NE"] += 1
        elif nx < 0 and ny < 0:
            counts["NW"] += 1
        elif nx >= 0 and ny >= 0:
            counts["SE"] += 1
        else:
            counts["SW"] += 1

    cy_g, cx_g = np.ogrid[:64, :64]
    bed_g = np.hypot(cx_g - 31.5, cy_g - 31.5) <= 28.8
    coverage_pct = round(
        100.0 * float(np.sum((cov_grid > 0) & bed_g)) / max(1, int(np.sum(bed_g))),
        1,
    )

    total = len(points)
    quad_pct = {k: round(100.0 * v / total, 1) for k, v in counts.items()}
    # Evenness score: 100 when all 4 quadrants receive 25% each; 0 when 100% in 1 quadrant.
    l1_dev = sum(abs(v - 25.0) for v in quad_pct.values())  # range [0, 150]
    evenness = round(max(0.0, 100.0 * (1.0 - l1_dev / 150.0)), 1)
    return coverage_pct, quad_pct, evenness


# ---------------------------------------------------------------------------
# Fast probe & streaming video analyzer
# ---------------------------------------------------------------------------
def _sample_probe_frames(
    video_path: Path,
    *,
    max_long_side: int = 640,
    num_samples: int = 12,
) -> tuple[list[np.ndarray], float, int, int, bool, float]:
    """Quickly sample ~12 evenly-spaced RGB frames for initial dripper localization."""
    container = av.open(str(video_path))
    try:
        if not container.streams.video:
            raise ValueError(f"Video has no video stream: {video_path}")
        vstream = container.streams.video[0]
        vstream.thread_type = "AUTO"
        vstream.thread_count = 1
        has_audio = len(container.streams.audio) > 0
        src_fps = float(vstream.average_rate or vstream.guessed_rate or 30.0)
        if src_fps <= 0:
            src_fps = 30.0

        dur_s = 0.0
        if vstream.duration is not None and vstream.time_base is not None:
            dur_s = float(vstream.duration * vstream.time_base)
        elif container.duration is not None:
            dur_s = float(container.duration) / float(av.time_base)

        src_w = int(vstream.codec_context.width or 640)
        src_h = int(vstream.codec_context.height or 360)
        tw, th = _scaled_even_dims(src_w, src_h, max_long_side)

        frames: list[np.ndarray] = []
        if dur_s > 2.0:
            # Include t=0.0 (calm dry-grounds setup on top-down brews) plus 10%..78% mid-brew.
            targets = np.concatenate(
                ([0.0], np.linspace(dur_s * 0.10, dur_s * 0.78, max(2, num_samples - 1)))
            )
            for t_sec in targets:
                try:
                    container.seek(int(t_sec * av.time_base), any_frame=False, backward=True)
                    for pkt_frame in container.decode(vstream):
                        frames.append(pkt_frame.to_ndarray(width=tw, height=th, format="rgb24"))
                        break
                except av.error.FFmpegError:
                    continue
        if not frames:
            container.seek(0)
            for idx, pkt_frame in enumerate(container.decode(vstream)):
                if idx % max(1, int(src_fps // 2)) == 0:
                    frames.append(pkt_frame.to_ndarray(width=tw, height=th, format="rgb24"))
                if len(frames) >= num_samples:
                    break
        return frames, src_fps, tw, th, has_audio, dur_s
    finally:
        container.close()


def _detect_spout_and_tip(
    pf: np.ndarray,
    diff_gate: np.ndarray,
    bg_patch: np.ndarray,
    xx_f: np.ndarray,
    yy_f: np.ndarray,
    bed_cx: float,
    bed_cy: float,
    bed_rx: float,
    bed_ry: float,
    *,
    wf: np.ndarray | None = None,
    bg_warmth: np.ndarray | None = None,
    prev_spout_ang: float | None = None,
    scene_is_color: bool = True,
) -> tuple[np.ndarray, tuple[float, float, float, float] | None, float | None]:
    """Detect a moving or newly-entered dark/metallic gooseneck spout crossing the collar.

    Uses short-lag temporal collar motion + rolling background contrast on bright collar pixels
    (``bg_patch >= 82.0``, strictly excluding pitch-black digital scale displays and static
    countertop shadows), then traces the narrow spout shaft corridor inward into the coffee bed
    using both darkening and achromatic metallic chroma contrast without masking white foam.
    """
    dx_c = xx_f - bed_cx
    dy_c = yy_f - bed_cy
    r_norm = np.hypot(dx_c / max(1.0, bed_rx), dy_c / max(1.0, bed_ry))
    angles = np.arctan2(dy_c, dx_c)
    bed_r = 0.5 * (bed_rx + bed_ry)
    impact_mask = r_norm <= 0.98

    collar_ring = (r_norm >= 1.02) & (r_norm <= 1.58) & (bg_patch >= 82.0)
    if int(np.count_nonzero(collar_ring)) < 35:
        return np.zeros(pf.shape, dtype=bool), None, prev_spout_ang

    dist_px = np.maximum(1.0, np.hypot(dx_c, dy_c))
    ur_x = dx_c / dist_px
    ur_y = dy_c / dist_px

    gx = cv2.Sobel(pf, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(pf, cv2.CV_32F, 0, 1, ksize=3)
    tang_grad = np.abs(-gx * ur_y + gy * ur_x) / 4.0

    gx_bg = cv2.Sobel(bg_patch, cv2.CV_32F, 1, 0, ksize=3)
    gy_bg = cv2.Sobel(bg_patch, cv2.CV_32F, 0, 1, ksize=3)
    bg_tang_grad = np.abs(-gx_bg * ur_y + gy_bg * ur_x) / 4.0

    collar_motion = np.clip(diff_gate - 10.0, 0.0, 95.0)
    collar_dark = np.clip((bg_patch - pf) - 18.0, 0.0, 90.0) * (bg_patch >= 105.0).astype(
        np.float32
    )
    collar_new_edge = np.clip((tang_grad - bg_tang_grad) - 11.0, 0.0, 70.0)
    collar_ev = (
        collar_motion * 1.4 + collar_dark * 1.1 + collar_new_edge * 1.3
    ) * collar_ring.astype(np.float32)

    active_collar = collar_ev >= 14.0
    if int(np.count_nonzero(active_collar)) < 8:
        return np.zeros(pf.shape, dtype=bool), None, None

    ys_a, xs_a = np.where(active_collar)
    ang_a = angles[ys_a, xs_a]
    bins = np.floor((ang_a + math.pi) / (2.0 * math.pi) * 36.0).astype(int) % 36
    w_pix = collar_ev[ys_a, xs_a]
    hist = np.bincount(bins, weights=w_pix, minlength=36).astype(np.float32)
    cnt_hist = np.bincount(bins, minlength=36).astype(np.float32)

    win3_w = np.roll(hist, -1) + hist + np.roll(hist, 1)
    win3_c = np.roll(cnt_hist, -1) + cnt_hist + np.roll(cnt_hist, 1)

    if prev_spout_ang is not None:
        bin_angs = (np.arange(36, dtype=np.float32) + 0.5) / 36.0 * (2.0 * math.pi) - math.pi
        adiff = np.abs(
            np.arctan2(np.sin(bin_angs - prev_spout_ang), np.cos(bin_angs - prev_spout_ang))
        )
        cont_bonus = 1.0 + 0.40 * np.exp(-0.5 * (adiff / math.radians(55.0)) ** 2)
        win3_score = win3_w * cont_bonus
    else:
        win3_score = win3_w

    best_bin = int(np.argmax(win3_score))
    if float(win3_c[best_bin]) < 10.0 or float(win3_w[best_bin]) < 300.0:
        return np.zeros(pf.shape, dtype=bool), None, None

    # Reject global 360-deg camera shake where collar changes uniformly all around.
    win7_w = win3_w + np.roll(hist, -2) + np.roll(hist, 2) + np.roll(hist, -3) + np.roll(hist, 3)
    if float(hist.sum()) > 0.0 and (float(win7_w[best_bin]) / float(hist.sum())) < 0.42:
        return np.zeros(pf.shape, dtype=bool), None, None

    center_ang = (best_bin + 0.5) / 36.0 * (2.0 * math.pi) - math.pi
    ang_diff = np.abs(np.arctan2(np.sin(angles - center_ang), np.cos(angles - center_ang)))
    wedge = collar_ring & (ang_diff <= math.radians(16.0)) & active_collar
    if int(np.count_nonzero(wedge)) < 8:
        wedge = collar_ring & (ang_diff <= math.radians(22.0)) & active_collar
        if int(np.count_nonzero(wedge)) < 8:
            return np.zeros(pf.shape, dtype=bool), None, None

    # Measure outer-to-inner chord across extended collar (1.02..1.85 on bright background)
    # so horizontal top-arc spouts keep their true pointing direction across the upper bed.
    chord_zone = (
        (r_norm >= 1.02) & (r_norm <= 1.85) & (bg_patch >= 78.0) & (ang_diff <= math.radians(18.0))
    )
    chord_ev = (
        collar_motion * 1.4 + collar_dark * 1.1 + collar_new_edge * 1.3
    ) * chord_zone.astype(np.float32)
    chord_m = chord_ev >= 14.0
    if int(np.count_nonzero(chord_m)) >= 10:
        ys_w, xs_w = np.where(chord_m)
        ww = chord_ev[ys_w, xs_w]
    else:
        ys_w, xs_w = np.where(wedge)
        ww = collar_ev[ys_w, xs_w]

    rw = r_norm[ys_w, xs_w]
    outer_m = rw >= float(np.percentile(rw, 70))
    inner_m = rw <= float(np.percentile(rw, 30))
    base_x = float(np.sum(xs_w[outer_m] * ww[outer_m]) / max(1e-6, float(np.sum(ww[outer_m]))))
    base_y = float(np.sum(ys_w[outer_m] * ww[outer_m]) / max(1e-6, float(np.sum(ww[outer_m]))))
    in_x = float(np.sum(xs_w[inner_m] * ww[inner_m]) / max(1e-6, float(np.sum(ww[inner_m]))))
    in_y = float(np.sum(ys_w[inner_m] * ww[inner_m]) / max(1e-6, float(np.sum(ww[inner_m]))))

    chord_vx, chord_vy = in_x - base_x, in_y - base_y
    cn = float(np.hypot(chord_vx, chord_vy))
    rad_vx, rad_vy = bed_cx - base_x, bed_cy - base_y
    rn = max(1.0, float(np.hypot(rad_vx, rad_vy)))

    if cn >= 6.0 and ((chord_vx * rad_vx + chord_vy * rad_vy) / (cn * rn)) >= 0.30:
        ux = 0.85 * (chord_vx / cn) + 0.15 * (rad_vx / rn)
        uy = 0.85 * (chord_vy / cn) + 0.15 * (rad_vy / rn)
    else:
        ux, uy = rad_vx / rn, rad_vy / rn
    un = max(1e-6, float(np.hypot(ux, uy)))
    ux, uy = ux / un, uy / un

    rel_x = xx_f - base_x
    rel_y = yy_f - base_y
    s_in = rel_x * ux + rel_y * uy
    s_perp = -rel_x * uy + rel_y * ux
    half_w = max(8.5, 0.21 * bed_r)
    corridor = (s_in >= -6.0) & (np.abs(s_perp) <= half_w) & (r_norm <= 1.75)

    perp_grad = np.abs(-gx * uy + gy * ux) / 4.0
    bed_dark = impact_mask & corridor & ((bg_patch - pf) >= 16.0) & (pf < 108.0)
    if scene_is_color and wf is not None and bg_warmth is not None:
        bed_metal = (
            impact_mask
            & corridor
            & (wf <= 10.0)
            & ((bg_warmth - wf) >= 9.0)
            & ((perp_grad >= 14.0) | (diff_gate >= 12.0) | (pf < 145.0))
        )
        bed_shaft = bed_dark | bed_metal
    else:
        bed_shaft = bed_dark | (impact_mask & corridor & (perp_grad >= 20.0) & (diff_gate >= 14.0))

    cand = (wedge | (collar_ring & corridor & (collar_ev >= 10.0)) | bed_shaft).astype(np.uint8)
    bridge_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    cand = cv2.morphologyEx(cand, cv2.MORPH_CLOSE, bridge_k)

    num_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(cand)
    spout_bin = np.zeros_like(cand)
    best_comp: np.ndarray | None = None
    best_reach = -1.0
    for lbl in range(1, num_lbl):
        if int(stats[lbl, cv2.CC_STAT_AREA]) < 10:
            continue
        comp = labels == lbl
        if int(np.count_nonzero(comp & wedge)) < 5:
            continue
        spout_bin[comp] = 1
        reach = float(np.max(s_in[comp]))
        if reach > best_reach:
            best_reach = reach
            best_comp = comp

    tip_info: tuple[float, float, float, float] | None = None
    if best_comp is not None:
        ys_b, xs_b = np.where(best_comp)
        s_vals = s_in[ys_b, xs_b]
        if float(np.max(s_vals) - np.min(s_vals)) >= 14.0:
            outer_b = s_vals <= float(np.percentile(s_vals, 20))
            tip_b = s_vals >= float(np.percentile(s_vals, 90))
            bx2 = float(np.mean(xs_b[outer_b]))
            by2 = float(np.mean(ys_b[outer_b]))
            tx2 = float(np.mean(xs_b[tip_b]))
            ty2 = float(np.mean(ys_b[tip_b]))
            vx, vy = tx2 - bx2, ty2 - by2
            vn = float(np.hypot(vx, vy))
            if vn >= 10.0 and ((vx * ux + vy * uy) / vn) >= 0.70:
                tip_info = (tx2, ty2, vx / vn, vy / vn)
        if tip_info is None:
            tip_b = s_vals >= float(np.percentile(s_vals, 90))
            tip_info = (float(np.mean(xs_b[tip_b])), float(np.mean(ys_b[tip_b])), ux, uy)

    if np.any(spout_bin):
        # Include trailing corridor motion behind the tip so moving spout edges are erased cleanly.
        if tip_info is not None:
            prev_diff_corr = corridor & (diff_gate >= 16.0) & (s_in <= max(10.0, best_reach + 3.0))
            spout_bin[prev_diff_corr] = 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
        spout_bin = cv2.dilate(spout_bin, kernel, iterations=1)

    return spout_bin.astype(bool), tip_info, center_ang


def _build_landing_prior(
    tip_info: tuple[float, float, float, float] | None,
    xx: np.ndarray,
    yy: np.ndarray,
    roi_size: int,
    c_roi: float,
    bed_rx: float,
    bed_ry: float,
) -> np.ndarray:
    """Directional forward-jet half-space prior along the gooseneck spout's pointing ray.

    Suppresses motion behind the nozzle tip (hand/spout-shaft side) and off-axis wakes far
    outside the jet corridor down to ``floor_w = 0.20``, while maintaining full sensitivity
    all the way across the coffee bed diameter to the far wall so high-arc circular pours
    never collapse back toward the spout entry side.
    """
    del c_roi
    if tip_info is None:
        return np.ones((roi_size, roi_size), dtype=np.float32)

    tip_x, tip_y, ux, uy = tip_info
    bed_r = 0.5 * (bed_rx + bed_ry)
    dx = (xx - tip_x).astype(np.float32)
    dy = (yy - tip_y).astype(np.float32)
    s_par = dx * ux + dy * uy
    s_perp = -dx * uy + dy * ux

    forward_gate = 1.0 / (1.0 + np.exp(-(s_par - 0.08 * bed_r) / max(2.0, 0.14 * bed_r)))
    fan_sigma = np.maximum(0.40 * bed_r, 0.36 * bed_r + 0.22 * np.maximum(0.0, s_par))
    lateral_w = np.exp(-0.5 * (s_perp / fan_sigma) ** 2)
    range_w = np.exp(-0.5 * (np.maximum(0.0, s_par - 1.75 * bed_r) / max(4.0, 0.90 * bed_r)) ** 2)

    floor_w = 0.20
    g = (forward_gate * lateral_w * range_w).astype(np.float32)
    return (floor_w + (1.0 - floor_w) * g).astype(np.float32)


def _suppress_proximal_airborne_stream(
    impact_map: np.ndarray,
    tip_info: tuple[float, float, float, float] | None,
    clean_bed_mask: np.ndarray,
    xx_f: np.ndarray,
    yy_f: np.ndarray,
    bed_rx: float,
    bed_ry: float,
) -> np.ndarray:
    """Attenuate proximal airborne stream off the nozzle when distal bed impact exists.

    Preserves near-wall pours (e.g., rinsing the entry wall) whenever the distal bed ahead
    of the nozzle is quiet.
    """
    if tip_info is None or not np.any(clean_bed_mask):
        return impact_map

    tx, ty, ux, uy = tip_info
    br = 0.5 * (bed_rx + bed_ry)
    s_par = (xx_f - tx) * ux + (yy_f - ty) * uy
    s_perp = -(xx_f - tx) * uy + (yy_f - ty) * ux

    prox = (
        clean_bed_mask
        & (s_par >= -0.10 * br)
        & (s_par <= 0.55 * br)
        & (np.abs(s_perp) <= 0.40 * br)
    )
    distal = clean_bed_mask & (s_par > 0.50 * br) & (np.abs(s_perp) <= 0.85 * br)
    if not np.any(prox) or not np.any(distal):
        return impact_map

    p_max = float(impact_map[prox].max())
    d_max = float(impact_map[distal].max())
    if d_max >= max(4.0, 0.22 * p_max):
        taper = np.clip((s_par - 0.08 * br) / max(1.0, 0.52 * br), 0.10, 1.0)
        lat = np.exp(-0.5 * (s_perp / max(1.0, 0.34 * br)) ** 2)
        return (impact_map * (1.0 - (1.0 - taper) * lat)).astype(np.float32)
    return impact_map


def _zero_lag_smooth_samples(samples: list[PourSample], fps: float) -> list[PourSample]:
    """Zero-phase forward-backward EMA smoother (0 ms lag on circular post-video pours)."""
    if len(samples) < 3:
        return list(samples)
    alpha_n = compute_ema_alpha(fps, tau_s=0.085)
    alpha_j = compute_ema_alpha(fps, tau_s=0.28)

    fx: list[float] = [samples[0].nx]
    fy: list[float] = [samples[0].ny]
    for s in samples[1:]:
        jump = float(np.hypot(s.nx - fx[-1], s.ny - fy[-1]))
        alpha = alpha_j if jump > 0.65 else alpha_n
        fx.append((1.0 - alpha) * fx[-1] + alpha * s.nx)
        fy.append((1.0 - alpha) * fy[-1] + alpha * s.ny)

    bx = [0.0] * len(samples)
    by = [0.0] * len(samples)
    bx[-1], by[-1] = fx[-1], fy[-1]
    for idx in range(len(samples) - 2, -1, -1):
        jump = float(np.hypot(fx[idx] - bx[idx + 1], fy[idx] - by[idx + 1]))
        alpha = alpha_j if jump > 0.65 else alpha_n
        bx[idx] = (1.0 - alpha) * bx[idx + 1] + alpha * fx[idx]
        by[idx] = (1.0 - alpha) * by[idx + 1] + alpha * fy[idx]

    return [PourSample(s.frame_idx, s.t_s, bx[i], by[i], s.strength) for i, s in enumerate(samples)]


def _extract_patch(img: np.ndarray, cx: float, cy: float, roi_size: int) -> np.ndarray:
    c = roi_size / 2.0
    m_mat = np.array([[1.0, 0.0, c - cx], [0.0, 1.0, c - cy]], dtype=np.float32)
    return cv2.warpAffine(
        img,
        m_mat,
        (roi_size, roi_size),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def analyze_pour_map(
    video_path: Path,
    *,
    prompts: Sequence[ObjectPromptItem] = (),
    setup: BrewSetup | None = None,
    target_fps: float = 15.0,
    max_long_side: int = 640,
    max_frames: int = 6000,
    onnx_path: str | Path | None = None,
    prefer_sam_frame0: bool = False,
    localizer: DripperLocalizer | None = None,
    progress_cb: ProgressCallback | None = None,
) -> PourMapRunOutput:
    """Run the streaming, 45°-parallax-corrected Post-Video Pour Map analyzer."""

    def _report(p: float, stage: str) -> None:
        if progress_cb is not None:
            progress_cb(max(0.0, min(1.0, p)), stage)

    profile = infer_geometry_profile(setup)
    profile_cfg = GEOMETRY_PROFILES[profile]

    _report(0.05, "locating_dripper")
    probe_frames, src_fps, w, h, has_audio, est_dur_s = _sample_probe_frames(
        video_path, max_long_side=max_long_side
    )
    eff_target_fps = min(max(1.0, target_fps), max(1.0, src_fps))

    active_localizer = (
        localizer
        if localizer is not None
        else resolve_localizer(
            prompts=prompts,
            onnx_path=onnx_path,
            prefer_sam_frame0=prefer_sam_frame0,
        )
    )
    loc = active_localizer.localize(probe_frames)
    if loc is None:
        loc = DripperLocalization(
            cone_center=(0.5, 0.5),
            cone_radii=(0.10, 0.12),
            angle_deg=0.0,
            confidence=0.35,
            localizer_name=active_localizer.name,
            licence=active_localizer.licence,
        )
    # Localize on the first decoded frame if clear (critical for handheld top-down videos where
    # the camera shifts 60-120px between t=0 and mid-brew!), else fall back to best probe frame.
    init_frame0 = probe_frames[0] if probe_frames else None
    del probe_frames

    cx = loc.cone_center[0] * w
    cy = loc.cone_center[1] * h
    cone_rx = max(14.0, loc.cone_radii[0] * w)
    cone_ry = max(14.0, loc.cone_radii[1] * h)
    if init_frame0 is not None and isinstance(active_localizer, AutoPaperBedLocalizer):
        loc0 = active_localizer.localize([init_frame0])
        if loc0 is not None and loc0.confidence >= 0.60:
            cx = loc0.cone_center[0] * w
            cy = loc0.cone_center[1] * h
            cone_rx = max(14.0, max(cone_rx, loc0.cone_radii[0] * w))
            cone_ry = max(14.0, max(cone_ry, loc0.cone_radii[1] * h))
    del init_frame0

    # Adaptive ROI size chosen strictly from even optimal DFT sizes (160, 192, 240, 256);
    # cv2.phaseCorrelate drifts +0.5px/frame when getOptimalDFTSize(n) is odd (e.g. 224->225).
    raw_roi = max(cone_rx, cone_ry) * 3.6
    roi_size = next((sz for sz in (160, 192, 240, 256) if sz >= raw_roi), 256)
    c_roi = roi_size / 2.0
    hann = cv2.createHanningWindow((roi_size, roi_size), cv2.CV_32F)
    yy, xx = np.ogrid[:roi_size, :roi_size]

    # Pass 1: Stream-decode at target_fps, storing grayscale patches + compact half-res warmth
    # patches (~14 KB/frame) + tiny calm RGB reservoir!
    _report(0.12, "stabilizing_dripper")
    half_roi = roi_size // 2
    patches_p1: list[np.ndarray] = []
    warm_p1: list[np.ndarray] = []
    centers_p1: list[tuple[float, float]] = []
    timestamps_s: list[float] = []
    diffs_p1: list[float] = []
    # Max-heap (negated diff) keeping the 28 calmest RGB patches (~2-5 MB RAM total!)
    calm_rgb_heap: list[tuple[float, int, np.ndarray]] = []
    calm_reservoir_size = 28

    prev_stab_p: np.ndarray | None = None
    stab_stride = max(1, int(round(eff_target_fps / 15.0)))
    pending_inter: list[tuple[int, np.ndarray, np.ndarray, float]] = []
    last_stab_center = (cx, cy)
    last_calm_bucket = -1
    lost_streak = 0
    drift_lost_limit = max(3, int(round(0.5 * eff_target_fps)))

    container = av.open(str(video_path))
    try:
        vstream = container.streams.video[0]
        vstream.thread_type = "AUTO"
        vstream.thread_count = 1
        time_base = float(vstream.time_base) if vstream.time_base is not None else 1.0 / src_fps
        step_s = 1.0 / eff_target_fps
        next_t = 0.0
        raw_idx = 0

        for pkt_frame in container.decode(vstream):
            if pkt_frame.pts is not None:
                t_s = float(pkt_frame.pts * time_base)
            else:
                t_s = raw_idx / src_fps
            raw_idx += 1

            if len(patches_p1) > 0 and t_s + 1e-4 < next_t:
                continue
            next_t = t_s + step_s

            rgb = pkt_frame.to_ndarray(width=w, height=h, format="rgb24")
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            warm_frame = np.clip(
                rgb[:, :, 0].astype(np.int16) - rgb[:, :, 2].astype(np.int16) + 128, 0, 255
            ).astype(np.uint8)

            cur_idx = len(patches_p1)
            is_stab_frame = (cur_idx % stab_stride == 0) or (prev_stab_p is None)

            if is_stab_frame:
                if prev_stab_p is not None:
                    cand = _extract_patch(gray, cx, cy, roi_size)
                    e_prev = cv2.Laplacian(prev_stab_p, cv2.CV_32F) * hann
                    e_curr = cv2.Laplacian(cand, cv2.CV_32F) * hann
                    (dx, dy), response = cv2.phaseCorrelate(e_prev, e_curr)
                    if response > 0.08 and abs(dx) < 25.0 and abs(dy) < 25.0:
                        cx = float(np.clip(cx + dx, 40.0, w - 40.0))
                        cy = float(np.clip(cy + dy, 40.0, h - 40.0))
                        lost_streak = 0
                    else:
                        lost_streak += 1
                        if lost_streak >= drift_lost_limit and isinstance(
                            active_localizer, RfDetrOnnxLocalizer
                        ):
                            reloc = active_localizer.localize_frame(rgb)
                            if reloc is not None and reloc.confidence >= 0.45:
                                cx = float(np.clip(reloc.cone_center[0] * w, 40.0, w - 40.0))
                                cy = float(np.clip(reloc.cone_center[1] * h, 40.0, h - 40.0))
                                lost_streak = 0

                # Smoothly linearly interpolate intermediate frames (>15 fps) so there is zero
                # stair-step shift between adjacent keyframes while keeping 15 Hz drift immunity!
                if pending_inter:
                    n_pend = len(pending_inter)
                    for k_p, (p_idx, p_gray, p_warm, _) in enumerate(pending_inter, start=1):
                        frac = k_p / float(n_pend + 1)
                        icx = last_stab_center[0] + frac * (cx - last_stab_center[0])
                        icy = last_stab_center[1] + frac * (cy - last_stab_center[1])
                        centers_p1[p_idx] = (icx, icy)
                        patches_p1[p_idx] = _extract_patch(p_gray, icx, icy, roi_size)
                        warm_p1[p_idx] = cv2.resize(
                            _extract_patch(p_warm, icx, icy, roi_size),
                            (half_roi, half_roi),
                            interpolation=cv2.INTER_AREA,
                        )
                    pending_inter.clear()

                patch = _extract_patch(gray, cx, cy, roi_size)
                warm_small = cv2.resize(
                    _extract_patch(warm_frame, cx, cy, roi_size),
                    (half_roi, half_roi),
                    interpolation=cv2.INTER_AREA,
                )
                diff_val = (
                    float(cv2.absdiff(patch, prev_stab_p).mean())
                    if prev_stab_p is not None
                    else 99.0
                )
                prev_stab_p = patch
                last_stab_center = (cx, cy)
            else:
                # Placeholder updated smoothly once the next 15 Hz stabilization frame arrives.
                patch = _extract_patch(gray, cx, cy, roi_size)
                warm_small = cv2.resize(
                    _extract_patch(warm_frame, cx, cy, roi_size),
                    (half_roi, half_roi),
                    interpolation=cv2.INTER_AREA,
                )
                diff_val = (
                    float(cv2.absdiff(patch, prev_stab_p).mean())
                    if prev_stab_p is not None
                    else 99.0
                )
                pending_inter.append((cur_idx, gray, warm_frame, t_s))

            patches_p1.append(patch)
            warm_p1.append(warm_small)
            centers_p1.append((cx, cy))
            timestamps_s.append(round(t_s, 4))
            diffs_p1.append(diff_val)

            # Maintain calmest RGB reservoir across distinct 0.5s buckets (~2.1 MB RAM total).
            calm_bucket = int(t_s * 2.0)
            if cur_idx > 0 and is_stab_frame and calm_bucket != last_calm_bucket:
                last_calm_bucket = calm_bucket
                rgb_patch = _extract_patch(rgb, cx, cy, roi_size)
                entry = (-diff_val, cur_idx, rgb_patch)
                if len(calm_rgb_heap) < calm_reservoir_size:
                    heapq.heappush(calm_rgb_heap, entry)
                elif diff_val < -calm_rgb_heap[0][0]:
                    heapq.heapreplace(calm_rgb_heap, entry)

            if est_dur_s > 0.5 and cur_idx % 30 == 0:
                _report(0.12 + 0.36 * min(1.0, t_s / est_dur_s), "stabilizing_dripper")
            if len(patches_p1) >= max_frames:
                break
        pending_inter.clear()
    finally:
        container.close()

    total_frames = len(patches_p1)
    if total_frames == 0:
        raise ValueError(f"No decodable video frames found in {video_path}")

    duration_s = timestamps_s[-1] if timestamps_s else 0.0
    actual_fps = (
        (total_frames - 1) / duration_s
        if total_frames > 1 and duration_s > 0.05
        else eff_target_fps
    )
    actual_fps = float(np.clip(actual_fps, 1.0, 60.0))

    # Pass 2: True Coffee-Bed 45° Parallax Correction (re-center patches in-memory!)
    _report(0.52, "locking_coffee_bed")
    if calm_rgb_heap:
        ref_rgb_p1 = np.median(
            np.stack([item[2] for item in calm_rgb_heap], axis=0), axis=0
        ).astype(np.uint8)
    else:
        ref_rgb_p1 = np.repeat(patches_p1[0][..., None], 3, axis=2)

    if loc.bed_center is not None and loc.bed_radii is not None:
        shift_x = (loc.bed_center[0] - loc.cone_center[0]) * w
        shift_y = (loc.bed_center[1] - loc.cone_center[1]) * h
        bed_rx = max(10.0, loc.bed_radii[0] * w)
        bed_ry = max(10.0, loc.bed_radii[1] * h)
        bed_angle = loc.angle_deg
        bed_conf = loc.confidence
    else:
        bed_fit, bed_conf = segment_true_coffee_bed(ref_rgb_p1, cone_rx, cone_ry, profile=profile)
        shift_x = bed_fit.cx - c_roi
        shift_y = bed_fit.cy - c_roi
        bed_rx = bed_fit.rx
        bed_ry = bed_fit.ry
        bed_angle = bed_fit.angle_deg

    # Re-center gray & half-res warmth patches IN-PLACE onto the TRUE coffee bed
    # (0 video re-reads AND avoids 2x peak RAM duplication on 512 MB cloud workers!).
    del calm_rgb_heap
    if abs(shift_x) >= 0.25 or abs(shift_y) >= 0.25:
        m_shift = np.array([[1.0, 0.0, -shift_x], [0.0, 1.0, -shift_y]], dtype=np.float32)
        m_shift_h = np.array(
            [[1.0, 0.0, -shift_x * 0.5], [0.0, 1.0, -shift_y * 0.5]], dtype=np.float32
        )
        for i in range(total_frames):
            patches_p1[i] = cv2.warpAffine(
                patches_p1[i],
                m_shift,
                (roi_size, roi_size),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REPLICATE,
            )
            warm_p1[i] = cv2.warpAffine(
                warm_p1[i],
                m_shift_h,
                (half_roi, half_roi),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REPLICATE,
            )
        centers = [
            (
                float(np.clip(cxy[0] + shift_x, 20.0, w - 20.0)),
                float(np.clip(cxy[1] + shift_y, 20.0, h - 20.0)),
            )
            for cxy in centers_p1
        ]
    else:
        centers = centers_p1
    patches = patches_p1
    warm_patches = warm_p1
    del patches_p1, warm_p1

    # Clean reference grayscale patch from up to 80 calmest frames centered on TRUE coffee bed.
    calm_count = min(total_frames, max(10, min(80, total_frames // 5)))
    calm_indices = np.argsort(diffs_p1)[:calm_count]
    ref_patch = np.median(np.stack([patches[int(i)] for i in calm_indices], axis=0), axis=0).astype(
        np.float32
    )

    # Concentric masks parameterized by geometry profile, centered on TRUE coffee bed.
    imp_s = profile_cfg["impact_scale"]
    rim_in, rim_out = profile_cfg["rim_inner"], profile_cfg["rim_outer"]
    out_in, out_out = profile_cfg["outer_inner"], profile_cfg["outer_outer"]

    xx_f = np.broadcast_to(xx.astype(np.float32), (roi_size, roi_size))
    yy_f = np.broadcast_to(yy.astype(np.float32), (roi_size, roi_size))
    max_ring_rx = min(bed_rx * out_out, c_roi - 10.0)
    max_ring_ry = min(bed_ry * out_out, c_roi - 10.0)
    in_ring_rx = min(bed_rx * out_in, max_ring_rx * 0.72)
    in_ring_ry = min(bed_ry * out_in, max_ring_ry * 0.72)

    base_impact_mask = (
        ((xx - c_roi) / (bed_rx * imp_s)) ** 2 + ((yy - c_roi) / (bed_ry * imp_s)) ** 2
    ) <= 1.0
    rim_mask = (
        (
            ((xx - c_roi) / min(bed_rx * rim_out, c_roi - 8.0)) ** 2
            + ((yy - c_roi) / min(bed_ry * rim_out, c_roi - 8.0)) ** 2
        )
        <= 1.0
    ) & ((((xx - c_roi) / (bed_rx * rim_in)) ** 2 + ((yy - c_roi) / (bed_ry * rim_in)) ** 2) >= 1.0)
    outer_mask = (
        (((xx - c_roi) / max_ring_rx) ** 2 + ((yy - c_roi) / max_ring_ry) ** 2) <= 1.0
    ) & ((((xx - c_roi) / in_ring_rx) ** 2 + ((yy - c_roi) / in_ring_ry) ** 2) >= 1.0)

    # Guard against tiny/clipped masks near ROI boundary.
    if int(np.count_nonzero(rim_mask)) < 20:
        rim_mask = ~base_impact_mask
    if int(np.count_nonzero(outer_mask)) < 20:
        outer_mask = rim_mask

    ref_rim = ref_patch[rim_mask]
    ref_rim_mean = float(ref_rim.mean())
    ref_rim_z = ref_rim - ref_rim_mean
    ref_rim_norm = float(np.linalg.norm(ref_rim_z)) + 1e-6
    ref_out = ref_patch[outer_mask]
    ref_out_z = ref_out - ref_out.mean()
    ref_out_norm = float(np.linalg.norm(ref_out_z)) + 1e-6

    # Pass 3: Frame-Rate-Invariant Occlusion Gate + Spout-Guided Illumination-Invariant Impact Map
    _report(0.60, "mapping_water_impacts")
    lag_k = compute_lag_frames(actual_fps)
    lag_loc = max(1, int(round(0.067 * max(1.0, actual_fps))))
    bg_alpha = compute_ema_alpha(actual_fps, tau_s=1.20)
    bed_trk_alpha = compute_ema_alpha(actual_fps, tau_s=1.60)
    bg_patch = patches[0].astype(np.float32)
    w0 = (
        cv2.resize(warm_patches[0], (roi_size, roi_size), interpolation=cv2.INTER_LINEAR).astype(
            np.float32
        )
        - 128.0
    )
    bg_warmth = w0.copy()

    raw_samples: list[PourSample] = []
    valid_lock = np.zeros(total_frames, dtype=bool)

    # Pre-check static-reference lock coverage across the brew so stable-angle cameras keep
    # strict dosing/swirl rejection, while rotating handheld top-down POVs automatically
    # enable the rotation-invariant rolling background ring lock.
    static_locked_flags = np.zeros(total_frames, dtype=bool)
    rim_means = np.zeros(total_frames, dtype=np.float32)
    for idx, patch in enumerate(patches):
        pf = patch.astype(np.float32)
        cur_rim = pf[rim_mask]
        cur_rim_mean = float(cur_rim.mean())
        rim_means[idx] = cur_rim_mean
        cur_rim_z = cur_rim - cur_rim_mean
        cur_rim_norm = float(np.linalg.norm(cur_rim_z)) + 1e-6
        rim_ncc = float(np.dot(cur_rim_z, ref_rim_z) / (cur_rim_norm * ref_rim_norm + 1e-6))

        cur_out = pf[outer_mask]
        cur_out_z = cur_out - cur_out.mean()
        cur_out_norm = float(np.linalg.norm(cur_out_z)) + 1e-6
        out_ncc = float(np.dot(cur_out_z, ref_out_z) / (cur_out_norm * ref_out_norm + 1e-6))

        outer_change = float(np.mean(np.abs(ref_patch[outer_mask] - cur_out) > 22.0))
        outer_dark_change = float(np.mean((ref_patch[outer_mask] - cur_out) > 22.0))
        static_locked_flags[idx] = (
            rim_ncc >= 0.50
            and out_ncc >= 0.55
            and (rim_ncc >= 0.62 or out_ncc >= 0.72)
            and outer_change <= 0.46
            and outer_dark_change <= 0.28
        )

    allow_rolling_lock = float(np.mean(static_locked_flags)) < 0.45

    # Calm-frame dynamic warm-bed tracker eliminates long-brew phaseCorrelate drift and tracks
    # slurry growth from early dry-grounds Bloom to full swelled cone (no-op on grayscale tests).
    bed_aspect = bed_ry / max(1.0, bed_rx)
    cone_interior = (
        ((xx - c_roi) / (bed_rx * 1.45)) ** 2 + ((yy - c_roi) / (bed_ry * 1.45)) ** 2
    ) <= 1.0
    scene_is_color = (
        float(np.percentile(np.abs(w0[base_impact_mask]), 90)) >= 8.0
        if np.any(base_impact_mask)
        else False
    )
    dyn_cx, dyn_cy = c_roi, c_roi
    dyn_rx, dyn_ry = bed_rx, bed_ry
    high_water_rx = bed_rx * 0.68
    init_warm = cone_interior & (w0 >= 14.0) & (bg_patch <= 178.0)
    if scene_is_color and int(np.count_nonzero(init_warm)) >= 120:
        wy, wx = np.where(init_warm)
        dyn_cx = float(np.clip(np.mean(wx), c_roi - 0.40 * bed_rx, c_roi + 0.40 * bed_rx))
        dyn_cy = float(np.clip(np.mean(wy), c_roi - 0.45 * bed_ry, c_roi + 0.45 * bed_ry))
        est_r = math.sqrt(float(len(wx)) / math.pi) * 1.08
        dyn_rx = float(
            np.clip(est_r / math.sqrt(max(0.5, bed_aspect)), bed_rx * 0.68, bed_rx * 1.06)
        )
        dyn_ry = float(np.clip(dyn_rx * bed_aspect, bed_ry * 0.68, bed_ry * 1.06))
        high_water_rx = dyn_rx

    prev_spout_ang: float | None = None
    last_tip_info: tuple[float, float, float, float] | None = None
    tip_hold_frames = 0
    tip_hold_limit = max(2, int(round(0.20 * actual_fps)))

    for idx, patch in enumerate(patches):
        t_s = timestamps_s[idx]
        pf = patch.astype(np.float32)
        wf = (
            cv2.resize(
                warm_patches[idx], (roi_size, roi_size), interpolation=cv2.INTER_LINEAR
            ).astype(np.float32)
            - 128.0
        )
        static_locked = bool(static_locked_flags[idx])

        rolling_locked = False
        if allow_rolling_lock and not static_locked and idx >= lag_k:
            cur_rim = pf[rim_mask]
            cur_rim_z = cur_rim - float(rim_means[idx])
            cur_rim_norm = float(np.linalg.norm(cur_rim_z)) + 1e-6
            cur_out = pf[outer_mask]
            cur_out_z = cur_out - cur_out.mean()
            cur_out_norm = float(np.linalg.norm(cur_out_z)) + 1e-6

            bg_rim = bg_patch[rim_mask]
            bg_rim_z = bg_rim - bg_rim.mean()
            bg_rim_ncc = float(
                np.dot(cur_rim_z, bg_rim_z)
                / (cur_rim_norm * (float(np.linalg.norm(bg_rim_z)) + 1e-6))
            )
            bg_out = bg_patch[outer_mask]
            bg_out_z = bg_out - bg_out.mean()
            bg_out_ncc = float(
                np.dot(cur_out_z, bg_out_z)
                / (cur_out_norm * (float(np.linalg.norm(bg_out_z)) + 1e-6))
            )
            collar_intact = float(rim_means[idx]) >= ref_rim_mean - 36.0
            rolling_locked = (
                collar_intact
                and bg_rim_ncc >= 0.76
                and bg_out_ncc >= 0.81
                and float(np.mean((bg_out - cur_out) > 28.0)) <= 0.18
            )

        is_locked = static_locked or rolling_locked
        valid_lock[idx] = is_locked

        diff_gate = cv2.absdiff(patch, patches[max(0, idx - lag_k)]).astype(np.float32)
        rim_err = float(np.median(diff_gate[rim_mask]))

        if scene_is_color and is_locked and rim_err < 4.5:
            warm_bed_now = cone_interior & (wf >= 13.0) & (pf <= 200.0)
            n_wb = int(np.count_nonzero(warm_bed_now))
            min_vis_px = int(0.65 * math.pi * high_water_rx * (high_water_rx * bed_aspect))
            if n_wb >= max(160, min_vis_px):
                wy, wx = np.where(warm_bed_now)
                tcx = float(np.clip(np.mean(wx), c_roi - 0.42 * bed_rx, c_roi + 0.42 * bed_rx))
                tcy = float(np.clip(np.mean(wy), c_roi - 0.48 * bed_ry, c_roi + 0.48 * bed_ry))
                est_r = math.sqrt(float(n_wb) / math.pi) * 1.05
                cand_rx = float(
                    np.clip(est_r / math.sqrt(max(0.5, bed_aspect)), bed_rx * 0.68, bed_rx * 1.06)
                )
                high_water_rx = max(high_water_rx * 0.998, cand_rx)
                trx = max(cand_rx, high_water_rx * 0.94)
                try_ = float(np.clip(trx * bed_aspect, bed_ry * 0.68, bed_ry * 1.06))
                dyn_cx = (1.0 - bed_trk_alpha) * dyn_cx + bed_trk_alpha * tcx
                dyn_cy = (1.0 - bed_trk_alpha) * dyn_cy + bed_trk_alpha * tcy
                dyn_rx = (1.0 - bed_trk_alpha) * dyn_rx + bed_trk_alpha * trx
                dyn_ry = (1.0 - bed_trk_alpha) * dyn_ry + bed_trk_alpha * try_

        # Keep overlay bed centers synced with the drift-free dynamic warm bed.
        centers[idx] = (
            float(np.clip(centers[idx][0] + (dyn_cx - c_roi), 20.0, w - 20.0)),
            float(np.clip(centers[idx][1] + (dyn_cy - c_roi), 20.0, h - 20.0)),
        )

        impact_mask = (
            ((xx_f - dyn_cx) / (dyn_rx * imp_s)) ** 2 + ((yy_f - dyn_cy) / (dyn_ry * imp_s)) ** 2
        ) <= 1.0

        spout_mask = np.zeros_like(impact_mask, dtype=bool)
        if idx >= lag_k and is_locked:
            diff_loc = cv2.absdiff(patch, patches[idx - lag_loc]).astype(np.float32)
            outer_err = float(np.median(diff_gate[outer_mask]))

            spout_mask, tip_info, new_ang = _detect_spout_and_tip(
                pf,
                diff_gate,
                bg_patch,
                xx_f,
                yy_f,
                dyn_cx,
                dyn_cy,
                dyn_rx,
                dyn_ry,
                wf=wf,
                bg_warmth=bg_warmth,
                prev_spout_ang=prev_spout_ang,
                scene_is_color=scene_is_color,
            )
            if tip_info is not None:
                prev_spout_ang = new_ang
                last_tip_info = tip_info
                tip_hold_frames = tip_hold_limit
            elif tip_hold_frames > 0:
                tip_info = last_tip_info
                tip_hold_frames -= 1
            else:
                prev_spout_ang = None

            clean_bed_mask = impact_mask & (~spout_mask)
            clean_bed_f = clean_bed_mask.astype(np.float32)

            bed_diff_gate = diff_gate * clean_bed_f
            bed_blur = cv2.GaussianBlur(bed_diff_gate, (9, 9), 0) * clean_bed_f
            max_bed = float(bed_blur.max())
            loc_blur = cv2.GaussianBlur(diff_loc * clean_bed_f, (7, 7), 0)
            p92_loc = (
                float(np.percentile(loc_blur[clean_bed_mask], 92))
                if np.any(clean_bed_mask)
                else 0.0
            )

            landing_prior = _build_landing_prior(
                tip_info, xx_f, yy_f, roi_size, c_roi, dyn_rx, dyn_ry
            )
            bed_med_luma = (
                float(np.median(bg_patch[clean_bed_mask])) if np.any(clean_bed_mask) else 90.0
            )
            foam_regime = float(np.clip((bed_med_luma - 102.0) / 48.0, 0.0, 1.0))

            if scene_is_color:
                cool_drop = np.clip(bg_warmth - wf, 0.0, 60.0)
                chroma_gate = np.clip(1.0 - np.maximum(0.0, cool_drop - 6.0) / 14.0, 0.15, 1.0)
            else:
                chroma_gate = np.ones_like(pf)

            # Illumination-invariant local foam crater (compares pf against its 25x25 local foam
            # surround rather than global bed brightness, eliminating hand/kettle shadow bias!).
            local_surround = cv2.GaussianBlur(pf, (25, 25), 0)
            local_crater = np.clip(local_surround - pf, 0.0, 255.0) * foam_regime
            bright_delta = np.clip(pf - bg_patch, 0.0, 255.0) * (1.0 - 0.75 * foam_regime)
            temporal_dimple = np.clip(bg_patch - pf, 0.0, 255.0) * foam_regime

            surface_boost = (
                1.0 + (bright_delta + 0.70 * temporal_dimple + 0.80 * local_crater) / 24.0
            )
            active_motion = (0.75 * diff_loc + 0.25 * diff_gate) * clean_bed_f * chroma_gate
            impact_map = (
                cv2.GaussianBlur(active_motion * surface_boost, (9, 9), 0)
                * clean_bed_f
                * landing_prior
            )
            impact_map = _suppress_proximal_airborne_stream(
                impact_map, tip_info, clean_bed_mask, xx_f, yy_f, dyn_rx, dyn_ry
            )
            max_imp = float(impact_map.max())

            has_spout = tip_info is not None
            no_spout_loc_thr = 9.5 if foam_regime >= 0.50 else 5.5
            active_jet_ok = (has_spout and p92_loc >= 4.4) or (p92_loc >= no_spout_loc_thr)
            snr_mult = 3.2 if static_locked else 4.5
            min_bed_thr = 12.0 if static_locked else 18.0
            max_rim_allowed = 5.2 if static_locked else 4.2
            max_out_allowed = 5.0 if static_locked else 4.0

            if (
                active_jet_ok
                and rim_err < max_rim_allowed
                and outer_err < max_out_allowed
                and max_bed >= min_bed_thr
                and max_bed > rim_err * snr_mult
                and max_bed > outer_err * 3.6
                and max_imp > 0.0
            ):
                # Single-stream focal peak centroiding: average only within the local splash
                # neighborhood around argmax(impact_map) so opposite-side foam wakes never pull
                # NW impacts back toward SE or collapse circular orbits toward the origin.
                py_pk, px_pk = np.unravel_index(int(np.argmax(impact_map)), impact_map.shape)
                local_r = 0.44 * 0.5 * (dyn_rx + dyn_ry)
                focal_zone = (
                    clean_bed_mask
                    & (((xx_f - px_pk) ** 2 + (yy_f - py_pk) ** 2) <= local_r**2)
                    & (impact_map >= max(6.0, max_imp * 0.65))
                )
                hy, hx = np.where(focal_zone)
                if len(hx) >= 3:
                    weights = impact_map[hy, hx] ** 2
                    w_sum = float(np.sum(weights))
                    if w_sum > 0:
                        px = float(np.sum(hx * weights) / w_sum)
                        py = float(np.sum(hy * weights) / w_sum)
                        nx = (px - dyn_cx) / dyn_rx
                        ny = (py - dyn_cy) / dyn_ry
                        if nx * nx + ny * ny <= 1.0:
                            raw_samples.append(PourSample(idx, t_s, nx, ny, max_bed / 15.0))

        # Never bake a hovering kettle spout into the running coffee-bed background!
        if np.any(spout_mask):
            bg_patch = np.where(spout_mask, bg_patch, (1.0 - bg_alpha) * bg_patch + bg_alpha * pf)
            bg_warmth = np.where(
                spout_mask, bg_warmth, (1.0 - bg_alpha) * bg_warmth + bg_alpha * wf
            )
        else:
            bg_patch = (1.0 - bg_alpha) * bg_patch + bg_alpha * pf
            bg_warmth = (1.0 - bg_alpha) * bg_warmth + bg_alpha * wf

    # Free grayscale & warmth patches now that impact detection is complete.
    del patches, warm_patches

    # Pass 4: Time-Invariant Episode Validation, Zero-Lag Smoothing & Pattern Classification
    _report(0.74, "classifying_pour_patterns")
    min_samples = compute_min_episode_samples(actual_fps)
    trim_n = compute_trim_frames(actual_fps)

    episodes_out: list[PourMapEpisode] = []
    episode_samples_by_frame: dict[int, tuple[PourSample, str, tuple[int, int, int]]] = {}
    all_clean_points: list[tuple[float, float, float, float]] = []

    if raw_samples:
        groups: list[list[PourSample]] = [[raw_samples[0]]]
        for s in raw_samples[1:]:
            if s.t_s - groups[-1][-1].t_s <= 1.4:
                groups[-1].append(s)
            else:
                groups.append([s])

        min_peak_strength = 2.0 if allow_rolling_lock else 1.5
        valid_groups = [
            g
            for g in groups
            if (g[-1].t_s - g[0].t_s) >= 1.8
            and len(g) >= min_samples
            and max(s.strength for s in g) >= min_peak_strength
            and (
                not allow_rolling_lock
                or (len(g) / max(1.0, (g[-1].t_s - g[0].t_s) * actual_fps)) >= 0.48
            )
        ]

        for gi, g in enumerate(valid_groups):
            # Trim sparse isolated pre-pour tilt / post-pour bubble-pop islands separated by
            # >= 0.70 s silence gaps at the leading/trailing edges of a dense pour episode.
            trimmed = list(g)
            max_island = max(6, int(round(0.45 * actual_fps)))
            changed = True
            while changed and len(trimmed) > min_samples:
                changed = False
                for split_i in range(1, min(len(trimmed) - min_samples, max_island + 1)):
                    if trimmed[split_i].t_s - trimmed[split_i - 1].t_s >= 0.70:
                        trimmed = trimmed[split_i:]
                        changed = True
                        break
                if changed:
                    continue
                for back_k in range(1, min(len(trimmed) - min_samples, max_island + 1)):
                    split_i = len(trimmed) - back_k
                    if trimmed[split_i].t_s - trimmed[split_i - 1].t_s >= 0.70:
                        trimmed = trimmed[:split_i]
                        changed = True
                        break

            # Trim spout-entry rim outliers up to ~180 ms at start/end of episode.
            trimmed_head = 0
            while (
                len(trimmed) > 6
                and trimmed_head < trim_n
                and float(np.hypot(trimmed[0].nx, trimmed[0].ny)) > 0.85
            ):
                trimmed.pop(0)
                trimmed_head += 1
            trimmed_tail = 0
            while (
                len(trimmed) > 6
                and trimmed_tail < trim_n
                and float(np.hypot(trimmed[-1].nx, trimmed[-1].ny)) > 0.85
            ):
                trimmed.pop()
                trimmed_tail += 1

            # Zero-lag bidirectional post-video smoothing (eliminates causal chase lag!)
            smoothed = _zero_lag_smooth_samples(trimmed, actual_fps)

            label = "Bloom" if gi == 0 else f"Pour {gi}"
            col_rgb = EPISODE_PALETTE_RGB[gi % len(EPISODE_PALETTE_RGB)]
            col_hex = EPISODE_PALETTE_HEX[gi % len(EPISODE_PALETTE_HEX)]

            pts_tuples = [
                (round(s.t_s, 3), round(s.nx, 4), round(s.ny, 4), round(s.strength, 3))
                for s in smoothed
            ]
            metrics = classify_pour_pattern(pts_tuples)

            # Downsample stored JSON polyline to <= 120 points/episode to keep API payload snappy.
            if len(pts_tuples) > 120:
                keep_idx = np.linspace(0, len(pts_tuples) - 1, 120, dtype=int)
                stored_pts = [pts_tuples[int(i)] for i in keep_idx]
            else:
                stored_pts = pts_tuples

            episodes_out.append(
                PourMapEpisode(
                    label=label,
                    start_s=round(smoothed[0].t_s, 3),
                    end_s=round(smoothed[-1].t_s, 3),
                    duration_s=round(max(0.0, smoothed[-1].t_s - smoothed[0].t_s), 3),
                    sample_count=len(smoothed),
                    center_pct=metrics.center_pct,
                    mid_ring_pct=metrics.mid_ring_pct,
                    wall_pct=metrics.wall_pct,
                    pattern=metrics.pattern,
                    net_rotations=metrics.net_rotations,
                    mean_radius=metrics.mean_radius,
                    radial_std=metrics.radial_std,
                    radial_trend=metrics.radial_trend,
                    color_hex=col_hex,
                    points=stored_pts,
                )
            )
            for s in smoothed:
                episode_samples_by_frame[s.frame_idx] = (s, label, col_rgb)
            all_clean_points.extend(pts_tuples)

    overall_metrics = classify_pour_pattern(all_clean_points)
    coverage_pct, quad_pct, evenness = compute_spatial_metrics(all_clean_points)

    # Final representative normalized bed center from calm median center
    med_cx = float(np.median([cxy[0] for cxy in centers]))
    med_cy = float(np.median([cxy[1] for cxy in centers]))

    bed_geom = BedGeometry(
        cone_center=(round(loc.cone_center[0], 4), round(loc.cone_center[1], 4)),
        cone_radii=(round(loc.cone_radii[0], 4), round(loc.cone_radii[1], 4)),
        bed_center=(round(med_cx / w, 4), round(med_cy / h, 4)),
        bed_radii=(round(bed_rx / w, 4), round(bed_ry / h, 4)),
        parallax_shift_px=(round(shift_x, 2), round(shift_y, 2)),
        angle_deg=round(bed_angle, 2),
        confidence=round(float(np.clip(bed_conf, 0.0, 1.0)), 3),
        localizer=loc.localizer_name,
    )

    pour_map_result = PourMapResult(
        fps=round(actual_fps, 2),
        geometry_profile=profile,
        bed_geometry=bed_geom,
        bed_coverage_pct=coverage_pct,
        center_pct=overall_metrics.center_pct,
        mid_ring_pct=overall_metrics.mid_ring_pct,
        wall_pct=overall_metrics.wall_pct,
        overall_pattern=overall_metrics.pattern,
        total_samples=len(all_clean_points),
        quadrant_pct=quad_pct,
        evenness_score=evenness,
        episodes=episodes_out,
    )

    return PourMapRunOutput(
        result=pour_map_result,
        source_fps=src_fps,
        width=w,
        height=h,
        has_audio=has_audio,
        duration_s=duration_s,
        localizer_name=loc.localizer_name,
        localizer_licence=loc.licence,
        frame_centers=centers,
        frame_timestamps_s=timestamps_s,
        valid_lock=valid_lock,
        bed_rx_px=bed_rx,
        bed_ry_px=bed_ry,
        episode_samples_by_frame=episode_samples_by_frame,
    )


# ---------------------------------------------------------------------------
# Post-Video Pour Map PNG Renderer
# ---------------------------------------------------------------------------
def _hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    cleaned = hex_str.lstrip("#")
    if len(cleaned) != 6:
        return (255, 210, 63)
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def _load_font(size: int) -> Any:
    for candidate in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _draw_bed_circle(
    episodes: Sequence[PourMapEpisode],
    *,
    size: int = 400,
    grid_size: int = 128,
) -> Image.Image:
    hm = np.zeros((grid_size, grid_size), dtype=np.float32)
    for ep in episodes:
        for _, nx, ny, strength in ep.points:
            gx = int(round((nx * 0.45 + 0.5) * (grid_size - 1)))
            gy = int(round((ny * 0.45 + 0.5) * (grid_size - 1)))
            if 0 <= gx < grid_size and 0 <= gy < grid_size:
                hm[gy, gx] += max(0.5, min(2.0, strength))

    if float(hm.max()) > 0:
        hm_s = cv2.GaussianBlur(hm, (25, 25), 0)
        hm_norm = (hm_s / max(1e-6, float(hm_s.max()))).astype(np.float32)
    else:
        hm_norm = hm.astype(np.float32)

    hm_u8 = np.clip(hm_norm * 255, 0, 255).astype(np.uint8)
    hm_color = cv2.cvtColor(cv2.applyColorMap(hm_u8, cv2.COLORMAP_TURBO), cv2.COLOR_BGR2RGB)
    hm_big = cv2.resize(hm_color, (size, size), interpolation=cv2.INTER_CUBIC)
    alpha_map = np.clip(
        cv2.resize(hm_norm, (size, size), interpolation=cv2.INTER_CUBIC)[..., None] * 1.35,
        0.0,
        0.90,
    )

    vy, vx = np.ogrid[:size, :size]
    c = size / 2.0
    rad = size * 0.44
    dist = np.hypot(vx - c, vy - c)

    paper_bg = np.full((size, size, 3), (246, 238, 220), dtype=np.uint8)
    bed_bg = np.full((size, size, 3), (56, 40, 29), dtype=np.uint8)
    out_img = np.where(
        (dist <= rad)[..., None],
        (bed_bg * (1.0 - alpha_map) + hm_big * alpha_map).astype(np.uint8),
        paper_bg,
    )

    pil = Image.fromarray(out_img)
    draw = ImageDraw.Draw(pil)
    for frac, width_px, col in (
        (1.0, 3, (22, 20, 15)),
        (0.75, 2, (255, 251, 241)),
        (0.35, 2, (255, 210, 63)),
    ):
        r = rad * frac
        draw.ellipse([c - r, c - r, c + r, c + r], outline=col, width=width_px)

    draw.line([(c - rad, c), (c + rad, c)], fill=(255, 251, 241), width=1)
    draw.line([(c, c - rad), (c, c + rad)], fill=(255, 251, 241), width=1)

    for ep in episodes:
        col = _hex_to_rgb(ep.color_hex)
        pts = [(c + nx * rad, c + ny * rad) for _, nx, ny, _ in ep.points]
        if len(pts) >= 2:
            draw.line(pts, fill=col, width=2)
            sx, sy = pts[0]
            draw.ellipse([sx - 4, sy - 4, sx + 4, sy + 4], fill=(22, 20, 15), outline=col, width=2)
            ex, ey = pts[-1]
            draw.ellipse([ex - 5, ey - 5, ex + 5, ey + 5], fill=col, outline=(22, 20, 15), width=2)

    return pil


def render_pour_map_png(pour_map: PourMapResult, output_path: Path) -> Path:
    """Render the publication-grade Post-Video Pour Map summary PNG."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    main_map = _draw_bed_circle(pour_map.episodes, size=420)

    n_ep = max(1, len(pour_map.episodes))
    mini_size = 176
    card_w = max(880, 48 + n_ep * (mini_size + 20))
    card_h = 420 + 110 + (mini_size + 78 if pour_map.episodes else 40)
    card = Image.new("RGB", (card_w, card_h), (246, 238, 220))
    draw = ImageDraw.Draw(card)

    f_title = _load_font(26)
    f_sub = _load_font(15)
    f_sm = _load_font(13)

    draw.text((28, 20), "BrewTIPO · Post-Video Pour Map", fill=(22, 20, 15), font=f_title)
    draw.text(
        (28, 52),
        (
            f"{len(pour_map.episodes)} pours detected · {pour_map.total_samples} impact samples · "
            f"{pour_map.fps:.0f} fps · {pour_map.bed_geometry.localizer}"
        ),
        fill=(92, 83, 68),
        font=f_sub,
    )
    card.paste(main_map, (24, 88))

    sx0 = 468
    draw.text((sx0, 102), "POUR COVERAGE & EVENNESS", fill=(92, 83, 68), font=f_sm)
    draw.text(
        (sx0, 126),
        f"Coverage: {pour_map.bed_coverage_pct:.0f}% · Evenness: {pour_map.evenness_score:.0f}/100",
        fill=(22, 20, 15),
        font=f_sub,
    )
    draw.text(
        (sx0, 156),
        f"Overall Pattern: {pour_map.overall_pattern.value.replace('_', ' ').title()}",
        fill=(22, 20, 15),
        font=f_sub,
    )
    draw.text(
        (sx0, 190),
        f"Center (<35% radius):  {pour_map.center_pct:.1f}%",
        fill=(22, 20, 15),
        font=f_sub,
    )
    draw.text(
        (sx0, 214),
        f"Mid-ring (35–75%):     {pour_map.mid_ring_pct:.1f}%",
        fill=(22, 20, 15),
        font=f_sub,
    )
    draw.text(
        (sx0, 238),
        f"Outer / Wall (>75%):   {pour_map.wall_pct:.1f}%",
        fill=(22, 20, 15),
        font=f_sub,
    )

    draw.text((sx0, 280), "DETECTED POUR PHASES", fill=(92, 83, 68), font=f_sm)
    for ei, ep in enumerate(pour_map.episodes[:6]):
        y_row = 306 + ei * 32
        col = _hex_to_rgb(ep.color_hex)
        draw.ellipse(
            [sx0, y_row + 2, sx0 + 14, y_row + 16], fill=col, outline=(22, 20, 15), width=2
        )
        pat = ep.pattern.value.replace("_", " ")
        ep_line = (
            f"{ep.label}: {_fmt_mmss(ep.start_s)}–{_fmt_mmss(ep.end_s)} "
            f"({ep.duration_s:.1f}s) · {pat}"
        )
        draw.text(
            (sx0 + 24, y_row),
            ep_line,
            fill=(22, 20, 15),
            font=f_sm,
        )

    if pour_map.episodes:
        y_mini = 532
        draw.text((28, y_mini - 24), "PER-POUR BREAKDOWN", fill=(92, 83, 68), font=f_sm)
        for ei, ep in enumerate(pour_map.episodes):
            mx = 24 + ei * (mini_size + 20)
            mini = _draw_bed_circle([ep], size=mini_size)
            card.paste(mini, (mx, y_mini))
            pat = ep.pattern.value.replace("_", " ").title()
            draw.text(
                (mx + 6, y_mini + mini_size + 6),
                f"{ep.label} · {_fmt_mmss(ep.start_s)}–{_fmt_mmss(ep.end_s)}",
                fill=(22, 20, 15),
                font=f_sm,
            )
            draw.text(
                (mx + 6, y_mini + mini_size + 24),
                f"{pat} · C {ep.center_pct:.0f}% / M {ep.mid_ring_pct:.0f}%",
                fill=(92, 83, 68),
                font=f_sm,
            )

    card.save(output_path)
    return output_path


# ---------------------------------------------------------------------------
# Streaming Frame-by-Frame Overlay Video Renderer (< 100 MB RAM even at 30 fps!)
# ---------------------------------------------------------------------------
def stream_render_pour_overlay_video(
    video_path: Path,
    run_out: PourMapRunOutput,
    output_path: Path,
    *,
    progress_cb: ProgressCallback | None = None,
) -> Path:
    """Stream-encode ``overlay.mp4`` frame-by-frame with live heatmap, trail & bed ring."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = run_out.width, run_out.height
    fps = max(1.0, run_out.result.fps)
    total_frames = len(run_out.frame_centers)
    if total_frames == 0:
        raise ValueError("Cannot render pour overlay with 0 frames")

    bed_rx = run_out.bed_rx_px
    bed_ry = run_out.bed_ry_px
    grid_size = 128
    live_hm = np.zeros((grid_size, grid_size), dtype=np.float32)
    recent_pts: list[tuple[float, float, tuple[int, int, int]]] = []
    max_trail = max(12, int(round(1.8 * fps)))
    bw = max(4, int(round(bed_rx * 2)))
    bh = max(4, int(round(bed_ry * 2)))
    c0 = int(round(0.05 * grid_size))
    c1 = grid_size - c0

    in_container = av.open(str(video_path))
    out_container = av.open(str(output_path), mode="w", options={"movflags": "+faststart"})
    try:
        in_stream = in_container.streams.video[0]
        in_stream.thread_type = "AUTO"
        in_stream.thread_count = 1
        src_fps = run_out.source_fps
        time_base = float(in_stream.time_base) if in_stream.time_base is not None else 1.0 / src_fps

        out_stream: Any = out_container.add_stream("libx264", rate=int(round(fps)))
        out_stream.width = w
        out_stream.height = h
        out_stream.pix_fmt = "yuv420p"
        out_stream.options = {
            "preset": "ultrafast",
            "tune": "zerolatency",
            "crf": "25",
            "threads": "2",
        }

        step_s = 1.0 / fps
        next_t = 0.0
        out_idx = 0
        raw_idx = 0

        for pkt_frame in in_container.decode(in_stream):
            if out_idx >= total_frames:
                break
            t_s = (
                float(pkt_frame.pts * time_base) if pkt_frame.pts is not None else raw_idx / src_fps
            )
            raw_idx += 1
            if out_idx > 0 and t_s + 1e-4 < next_t:
                continue
            next_t = t_s + step_s

            canvas = pkt_frame.to_ndarray(width=w, height=h, format="rgb24").copy()
            fcx, fcy = run_out.frame_centers[out_idx]
            locked = bool(run_out.valid_lock[out_idx])

            if locked:
                cv2.ellipse(
                    canvas,
                    (int(fcx), int(fcy)),
                    (int(bed_rx), int(bed_ry)),
                    0,
                    0,
                    360,
                    (255, 210, 63),
                    2,
                    cv2.LINE_AA,
                )

            active_label: str | None = None
            active_col: tuple[int, int, int] = (255, 210, 63)
            if out_idx in run_out.episode_samples_by_frame:
                s, active_label, active_col = run_out.episode_samples_by_frame[out_idx]
                gx = int(round((s.nx * 0.45 + 0.5) * (grid_size - 1)))
                gy = int(round((s.ny * 0.45 + 0.5) * (grid_size - 1)))
                if 0 <= gx < grid_size and 0 <= gy < grid_size:
                    live_hm[gy, gx] += max(0.5, min(2.0, s.strength))
                recent_pts.append((s.nx, s.ny, active_col))
                if len(recent_pts) > max_trail:
                    recent_pts.pop(0)
            elif recent_pts:
                recent_pts.pop(0)

            if locked and float(live_hm.max()) > 0:
                hm_s = cv2.GaussianBlur(live_hm, (13, 13), 0)
                hm_n = (hm_s / max(1e-6, float(hm_s.max()))).astype(np.float32)
                hm_crop = cv2.resize(hm_n[c0:c1, c0:c1], (bw, bh), interpolation=cv2.INTER_LINEAR)
                hm_col = cv2.cvtColor(
                    cv2.applyColorMap(
                        np.clip(hm_crop * 255, 0, 255).astype(np.uint8), cv2.COLORMAP_TURBO
                    ),
                    cv2.COLOR_BGR2RGB,
                )
                x0 = int(round(fcx - bw / 2.0))
                y0 = int(round(fcy - bh / 2.0))
                ex0, ey0 = max(0, x0), max(0, y0)
                ex1, ey1 = min(w, x0 + bw), min(h, y0 + bh)
                if ex1 > ex0 and ey1 > ey0:
                    sub_col = hm_col[ey0 - y0 : ey1 - y0, ex0 - x0 : ex1 - x0]
                    sub_a = hm_crop[ey0 - y0 : ey1 - y0, ex0 - x0 : ex1 - x0]
                    sy_g, sx_g = np.ogrid[ey0 - y0 : ey1 - y0, ex0 - x0 : ex1 - x0]
                    ell = (
                        ((sx_g - bw / 2.0) / (bw / 2.0)) ** 2
                        + ((sy_g - bh / 2.0) / (bh / 2.0)) ** 2
                    ) <= 1.0
                    a = np.where(ell & (sub_a > 0.08), np.clip(sub_a * 0.65, 0.0, 0.65), 0.0)[
                        ..., None
                    ]
                    roi = canvas[ey0:ey1, ex0:ex1].astype(np.float32)
                    canvas[ey0:ey1, ex0:ex1] = np.clip(
                        roi * (1.0 - a) + sub_col * a, 0, 255
                    ).astype(np.uint8)

            if locked and len(recent_pts) >= 2:
                pts_px = [
                    (int(round(fcx + pnx * bed_rx)), int(round(fcy + pny * bed_ry)), col)
                    for pnx, pny, col in recent_pts
                ]
                for i in range(1, len(pts_px)):
                    cv2.line(
                        canvas,
                        (pts_px[i - 1][0], pts_px[i - 1][1]),
                        (pts_px[i][0], pts_px[i][1]),
                        pts_px[i][2],
                        2,
                        cv2.LINE_AA,
                    )
                if active_label is not None:
                    lx, ly, lcol = pts_px[-1]
                    cv2.circle(canvas, (lx, ly), 6, lcol, -1, cv2.LINE_AA)
                    cv2.circle(canvas, (lx, ly), 6, (255, 251, 241), 2, cv2.LINE_AA)

            if active_label is not None:
                cv2.rectangle(canvas, (14, 14), (176, 44), (22, 20, 15), -1)
                cv2.circle(canvas, (30, 29), 6, active_col, -1, cv2.LINE_AA)
                cv2.putText(
                    canvas,
                    f"{active_label.upper()}  {_fmt_mmss(run_out.frame_timestamps_s[out_idx])}",
                    (44, 34),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.50,
                    (255, 251, 241),
                    1,
                    cv2.LINE_AA,
                )

            vframe = av.VideoFrame.from_ndarray(canvas, format="rgb24")
            for packet in out_stream.encode(vframe):
                out_container.mux(packet)

            out_idx += 1
            if progress_cb is not None and out_idx % 40 == 0:
                progress_cb(min(1.0, out_idx / total_frames), "rendering_overlay")

        for packet in out_stream.encode():
            out_container.mux(packet)
    finally:
        in_container.close()
        out_container.close()

    return output_path
