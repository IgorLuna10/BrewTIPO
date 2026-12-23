"""Commercial-safe (Apache-2.0 / MIT) two-layer dripper rim + true coffee-bed localizer.

Separates:
  - Layer 1 (``dripper_rim`` / outer cone): used for sub-pixel edge stabilization,
    Rim NCC template locking, and outer-collar occlusion rejection.
  - Layer 2 (``coffee_bed``): 45°-parallax-corrected warm dark-brown coffee bed inside
    the paper cone used as the normalized polar coordinate frame for pour mapping.

Supported localizers (zero AGPL dependencies):
  1. ``UserAnchorLocalizer`` (MIT): explicit 1-tap or box anchor from the web/mobile UI.
  2. ``RfDetrOnnxLocalizer`` (Apache-2.0 model + MIT onnxruntime): modern ICLR 2026
     RF-DETR-Seg exported to ONNX for 2-class ``dripper_rim`` + ``coffee_bed`` segmentation.
  3. ``Sam21SingleFrameLocalizer`` (Apache-2.0, optional local): single calm-frame OWLv2 +
     SAM 2.1 image segmentation (never runs slow multi-frame video propagation).
  4. ``AutoPaperBedLocalizer`` (Apache-2.0 OpenCV/NumPy): zero-GPU automatic detector
     working natively on 512 MB cloud servers without ML weights.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from schema.api import ObjectPromptItem
from schema.brew_graph import GeometryProfile

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EllipseFit:
    """Pixel-space or normalized ellipse geometry."""

    cx: float
    cy: float
    rx: float
    ry: float
    angle_deg: float = 0.0


@dataclass(frozen=True)
class DripperLocalization:
    """Normalized [0, 1] dripper cone and optional pre-localized true coffee bed."""

    cone_center: tuple[float, float]
    cone_radii: tuple[float, float]
    angle_deg: float
    confidence: float
    localizer_name: str
    licence: str = "Apache-2.0"
    bed_center: tuple[float, float] | None = None
    bed_radii: tuple[float, float] | None = None
    source_frame_idx: int = 0


class DripperLocalizer(Protocol):
    """Protocol implemented by all dripper/bed localization backends."""

    name: str
    licence: str

    def localize(self, frames: Sequence[np.ndarray]) -> DripperLocalization | None: ...


def mask_to_ellipse(mask: np.ndarray) -> EllipseFit | None:
    """Fit a robust ellipse to the largest connected contour of a binary mask."""
    if mask.ndim != 2 or mask.size == 0:
        return None
    binary = (mask > 0).astype(np.uint8) * 255
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    largest = max(contours, key=cv2.contourArea)
    area = float(cv2.contourArea(largest))
    if area < 16.0:
        return None

    if len(largest) >= 5:
        (ecx, ecy), (w_ax, h_ax), angle = cv2.fitEllipse(largest)
        rad_a = float(np.deg2rad(angle))
        ra, rb = max(2.0, float(w_ax) / 2.0), max(2.0, float(h_ax) / 2.0)
        # Project rotated semi-axes onto image horizontal/vertical axes cleanly.
        rx = float(np.hypot(ra * np.cos(rad_a), rb * np.sin(rad_a)))
        ry = float(np.hypot(ra * np.sin(rad_a), rb * np.cos(rad_a)))
        return EllipseFit(
            cx=float(ecx),
            cy=float(ecy),
            rx=max(2.0, rx),
            ry=max(2.0, ry),
            angle_deg=float(angle),
        )

    x, y, bw, bh = cv2.boundingRect(largest)
    return EllipseFit(
        cx=float(x + bw / 2.0),
        cy=float(y + bh / 2.0),
        rx=max(2.0, float(bw) / 2.0),
        ry=max(2.0, float(bh) / 2.0),
        angle_deg=0.0,
    )


def segment_true_coffee_bed(
    ref_rgb: np.ndarray,
    cone_rx: float,
    cone_ry: float,
    *,
    profile: GeometryProfile = GeometryProfile.CONICAL,
) -> tuple[EllipseFit, float]:
    """Segment the warm dark-brown coffee bed inside a calm stabilized cone patch.

    Corrects 45° conical parallax where the top paper filter rim sits above and
    offset from the actual coffee bed inside the cone.

    Returns ``(bed_ellipse_in_patch_px, confidence)``.
    """
    roi = int(ref_rgb.shape[0])
    c = roi / 2.0
    fallback_scale = 0.66 if profile == GeometryProfile.CONICAL else 0.78
    fallback = EllipseFit(
        cx=c,
        cy=c,
        rx=max(8.0, cone_rx * fallback_scale),
        ry=max(8.0, cone_ry * fallback_scale),
        angle_deg=0.0,
    )
    if ref_rgb.ndim != 3 or ref_rgb.shape[2] < 3:
        return fallback, 0.35

    yy, xx = np.ogrid[:roi, :roi]
    # Search inside upper/mid cone interior (avoiding dark ceramic base below filter lip).
    search_rx = max(10.0, cone_rx * 0.92)
    search_ry = max(10.0, cone_ry * 0.90)
    cone_mask = (((xx - c) / search_rx) ** 2 + ((yy - c) / search_ry) ** 2) <= 1.0
    if int(np.count_nonzero(cone_mask)) < 40:
        return fallback, 0.35

    collar_ring = (
        (((xx - c) / (cone_rx * 1.15)) ** 2 + ((yy - c) / (cone_ry * 1.15)) ** 2) <= 1.0
    ) & ((((xx - c) / (cone_rx * 0.84)) ** 2 + ((yy - c) / (cone_ry * 0.84)) ** 2) >= 1.0)

    luma = cv2.cvtColor(ref_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    r_ch = ref_rgb[:, :, 0].astype(np.float32)
    b_ch = ref_rgb[:, :, 2].astype(np.float32)
    warmth = r_ch - b_ch  # Wet coffee grounds & tan crema have warm R > B vs cool white paper.

    paper_luma = float(np.percentile(luma[cone_mask], 88))
    if int(np.count_nonzero(collar_ring)) >= 20:
        paper_luma = max(paper_luma, float(np.percentile(luma[collar_ring], 78)))
        paper_warmth = float(np.percentile(warmth[collar_ring], 35))
    else:
        paper_warmth = float(np.percentile(warmth[cone_mask], 15))

    dark_warm = np.clip((paper_luma - luma) / 55.0, 0.0, 1.5) * np.clip(
        (warmth - 8.0) / 32.0, 0.0, 1.5
    )
    # Also capture bright warm tan crema/foam in top-down foamy beds where R >> B even at high luma.
    crema_warm = np.clip((warmth - 18.0) / 26.0, 0.0, 1.35) * np.clip(
        (paper_luma - luma + 28.0) / 68.0, 0.0, 1.0
    )
    # Relative chroma contrast captures full 360-deg bed edge inside tinted drippers (e.g. Origami).
    chroma_contrast = np.clip((warmth - paper_warmth - 14.0) / 22.0, 0.0, 1.45) * np.clip(
        (paper_luma - luma + 35.0) / 72.0, 0.0, 1.0
    )
    bed_score = np.maximum(np.maximum(dark_warm, crema_warm), chroma_contrast)
    bed_score = cv2.GaussianBlur(bed_score, (7, 7), 0) * cone_mask.astype(np.float32)

    pos = bed_score[bed_score > 0.15]
    if len(pos) < 30:
        return fallback, 0.40

    thr = max(0.22, float(np.percentile(pos, 14)))
    bed_bin = ((bed_score >= thr) & cone_mask).astype(np.uint8)
    close_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    bed_bin = cv2.morphologyEx(bed_bin, cv2.MORPH_CLOSE, close_k)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(bed_bin)
    if num_labels <= 1:
        return fallback, 0.40

    best_label = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    bed_clean = (labels == best_label).astype(np.uint8) * 255
    fit = mask_to_ellipse(bed_clean)
    if fit is None:
        return fallback, 0.40

    # Expand slightly (~1.06x) so full-slurry perimeter during later pours fits cleanly.
    min_scale = 0.42 if profile == GeometryProfile.CONICAL else 0.55
    max_scale = 0.88 if profile == GeometryProfile.CONICAL else 0.94
    bed_rx = float(np.clip(fit.rx * 1.06, cone_rx * min_scale, cone_rx * max_scale))
    bed_ry = float(np.clip(fit.ry * 1.06, cone_ry * min_scale, cone_ry * max_scale))

    # Projective consistency: a horizontal circular slurry shares viewing pitch with the cone rim,
    # preventing foamy or shaded edges from squashing bed_ry below the cone's perspective aspect.
    cone_aspect = cone_ry / max(1.0, cone_rx)
    min_expected_ry = bed_rx * 0.90 * min(1.0, cone_aspect)
    if bed_ry < min_expected_ry:
        bed_ry = float(np.clip(min_expected_ry, cone_ry * min_scale, cone_ry * max_scale))

    # Clamp extreme shift to stay strictly inside the cone.
    max_dx = cone_rx * 0.45
    max_dy = cone_ry * 0.45
    bed_cx = float(np.clip(fit.cx, c - max_dx, c + max_dx))
    bed_cy = float(np.clip(fit.cy, c - max_dy, c + max_dy))

    area_ratio = float(stats[best_label, cv2.CC_STAT_AREA]) / max(
        1.0, float(np.count_nonzero(cone_mask))
    )
    conf = float(np.clip(0.55 + min(0.40, area_ratio * 1.1), 0.50, 0.96))
    return (
        EllipseFit(cx=bed_cx, cy=bed_cy, rx=bed_rx, ry=bed_ry, angle_deg=fit.angle_deg),
        conf,
    )


class UserAnchorLocalizer:
    """Uses an explicit user tap point or normalized box from ``ObjectPromptItem``."""

    name = "user_anchor"
    licence = "MIT"

    def __init__(self, prompts: Sequence[ObjectPromptItem]) -> None:
        self._prompts = list(prompts)

    def localize(self, frames: Sequence[np.ndarray]) -> DripperLocalization | None:
        del frames
        if not self._prompts:
            return None
        chosen = next(
            (
                p
                for p in self._prompts
                if any(tok in p.label.lower() for tok in ("dripper", "filter", "bed", "cone"))
            ),
            self._prompts[0],
        )
        if chosen.box is not None and len(chosen.box) == 4:
            x1, y1, x2, y2 = (float(v) for v in chosen.box)
            cx = float(np.clip((x1 + x2) / 2.0, 0.1, 0.9))
            cy = float(np.clip((y1 + y2) / 2.0, 0.1, 0.9))
            rx = float(np.clip(abs(x2 - x1) / 2.0, 0.04, 0.25))
            ry = float(np.clip(abs(y2 - y1) / 2.0, 0.04, 0.30))
        else:
            pos_pts = [pt for pt in chosen.points if pt.positive] or chosen.points
            cx = float(np.clip(np.mean([pt.x for pt in pos_pts]), 0.1, 0.9))
            cy = float(np.clip(np.mean([pt.y for pt in pos_pts]), 0.1, 0.9))
            rx, ry = 0.09, 0.11
        return DripperLocalization(
            cone_center=(cx, cy),
            cone_radii=(rx, ry),
            angle_deg=0.0,
            confidence=1.0,
            localizer_name=self.name,
            licence=self.licence,
        )


class RfDetrOnnxLocalizer:
    """Apache-2.0 RF-DETR-Seg ONNX localizer (2-class ``dripper_rim`` + ``coffee_bed``).

    Expects an ONNX model exported via ``scripts/train_rfdetr_seg.py`` (or any
    RF-DETR-Seg ONNX export) producing boxes/scores/masks. Runs only on a small
    sample of early calm frames or single-frame drift recovery.
    """

    name = "rfdetr_onnx"
    licence = "Apache-2.0"

    def __init__(self, onnx_path: Path, *, conf_threshold: float = 0.35) -> None:
        self.onnx_path = Path(onnx_path)
        self.conf_threshold = conf_threshold
        self._session: Any | None = None

    def _ensure_session(self) -> Any | None:
        if self._session is not None:
            return self._session
        if not self.onnx_path.exists():
            return None
        try:
            import onnxruntime as ort  # type: ignore[import-not-found]
        except ImportError:
            logger.warning("onnxruntime not installed; skipping RfDetrOnnxLocalizer")
            return None
        providers = ["CoreMLExecutionProvider", "CPUExecutionProvider"]
        avail = set(ort.get_available_providers())
        active = [p for p in providers if p in avail] or ["CPUExecutionProvider"]
        self._session = ort.InferenceSession(str(self.onnx_path), providers=active)
        return self._session

    def localize_frame(self, frame: np.ndarray) -> DripperLocalization | None:
        """Run single-frame RF-DETR-Seg ONNX inference."""
        sess = self._ensure_session()
        if sess is None or frame.ndim != 3:
            return None
        inp = sess.get_inputs()[0]
        shape = inp.shape
        ih = int(shape[2]) if len(shape) >= 4 and isinstance(shape[2], int) else 384
        iw = int(shape[3]) if len(shape) >= 4 and isinstance(shape[3], int) else 384

        h, w = frame.shape[:2]
        resized = cv2.resize(frame, (iw, ih), interpolation=cv2.INTER_LINEAR).astype(np.float32)
        # ImageNet normalization used by RF-DETR DINOv2 backbones
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
        tensor = ((resized / 255.0 - mean) / std).transpose(2, 0, 1)[None, ...]

        try:
            outputs = sess.run(None, {inp.name: tensor})
        except Exception as exc:
            logger.warning("RF-DETR ONNX inference failed: %s", exc)
            return None

        if len(outputs) < 2:
            return None

        # Standard RF-DETR-Seg ONNX outputs: boxes [1, N, 4], logits [1, N, C], optional masks.
        boxes = np.asarray(outputs[0])[0]
        logits = np.asarray(outputs[1])[0]
        masks = np.asarray(outputs[2])[0] if len(outputs) >= 3 else None

        probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -20.0, 20.0)))
        if probs.ndim != 2 or boxes.ndim != 2:
            return None

        best_rim: tuple[float, EllipseFit] | None = None
        best_bed: tuple[float, EllipseFit] | None = None

        for idx in range(probs.shape[0]):
            cls_id = int(np.argmax(probs[idx]))
            score = float(probs[idx, cls_id])
            if score < self.conf_threshold:
                continue

            fit: EllipseFit | None = None
            if masks is not None and idx < masks.shape[0]:
                m_prob = 1.0 / (1.0 + np.exp(-np.clip(masks[idx], -20.0, 20.0)))
                m_up = cv2.resize(m_prob.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
                fit = mask_to_ellipse((m_up >= 0.5).astype(np.uint8))

            if fit is None:
                bx, by, bw, bh = (float(v) for v in boxes[idx][:4])
                # Normalized cx, cy, w, h -> pixel ellipse
                fit = EllipseFit(
                    cx=bx * w,
                    cy=by * h,
                    rx=max(4.0, (bw * w) / 2.0),
                    ry=max(4.0, (bh * h) / 2.0),
                    angle_deg=0.0,
                )

            if cls_id == 0 and (best_rim is None or score > best_rim[0]):
                best_rim = (score, fit)
            elif cls_id == 1 and (best_bed is None or score > best_bed[0]):
                best_bed = (score, fit)

        if best_rim is None and best_bed is None:
            return None

        rim_score, rim_fit = best_rim if best_rim is not None else best_bed  # type: ignore[misc]
        bed_center: tuple[float, float] | None = None
        bed_radii: tuple[float, float] | None = None
        if best_bed is not None:
            _, bfit = best_bed
            bed_center = (bfit.cx / w, bfit.cy / h)
            bed_radii = (bfit.rx / w, bfit.ry / h)

        return DripperLocalization(
            cone_center=(rim_fit.cx / w, rim_fit.cy / h),
            cone_radii=(rim_fit.rx / w, rim_fit.ry / h),
            angle_deg=rim_fit.angle_deg,
            confidence=float(np.clip(rim_score, 0.0, 1.0)),
            localizer_name=self.name,
            licence=self.licence,
            bed_center=bed_center,
            bed_radii=bed_radii,
        )

    def localize(self, frames: Sequence[np.ndarray]) -> DripperLocalization | None:
        if not frames:
            return None
        best: DripperLocalization | None = None
        step = max(1, len(frames) // 6)
        for frame in frames[::step][:6]:
            cand = self.localize_frame(frame)
            if cand is not None and (best is None or cand.confidence > best.confidence):
                best = cand
                if best.confidence >= 0.80:
                    break
        return best


class AutoPaperBedLocalizer:
    """Zero-GPU Apache-2.0 OpenCV localizer for pour-over drippers & coffee beds.

    Works on 512 MB cloud servers with zero ML weights by locating the strongest
    bright-paper-collar + dark-warm-coffee-bed circular signature near the center
    of early calm frames.
    """

    name = "auto_bed"
    licence = "Apache-2.0"

    def _score_frame(self, ref: np.ndarray) -> tuple[float, float, float, float, int, int] | None:
        h, w = ref.shape[:2]
        if h < 48 or w < 48:
            return None

        # Compute downscaled map (~160px wide) for fast multi-scale circular template search.
        scale = 160.0 / float(w)
        sw = max(48, int(round(w * scale)))
        sh = max(36, int(round(h * scale)))
        small = cv2.resize(ref, (sw, sh), interpolation=cv2.INTER_AREA)

        luma = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32)
        r_ch = small[:, :, 0].astype(np.float32)
        g_ch = small[:, :, 1].astype(np.float32)
        b_ch = small[:, :, 2].astype(np.float32)
        sat = np.maximum(np.maximum(r_ch, g_ch), b_ch) - np.minimum(np.minimum(r_ch, g_ch), b_ch)
        rb_diff = r_ch - b_ch
        warmth = np.clip(rb_diff / 40.0, 0.0, 1.5)

        # Paper filter ring = bright + low saturation (works in daylight & warm indoor bulbs).
        paper_map = np.clip((luma - 105.0) / 85.0, 0.0, 1.5) * np.clip(
            (80.0 - sat) / 60.0, 0.2, 1.0
        )
        # Coffee bed = dark + warm brown (R > B). Strictly excludes bright tan countertops!
        bed_map = np.clip((145.0 - luma) / 90.0, 0.0, 1.5) * np.clip(warmth, 0.15, 1.5)

        # Central workspace prior (brewers keep the dripper near the middle of the frame).
        yy, xx = np.ogrid[:sh, :sw]
        center_prior = np.exp(
            -(((xx / sw - 0.5) / 0.26) ** 2 + ((yy / sh - 0.5) / 0.28) ** 2)
        ).astype(np.float32)

        best_score = -1.0
        best_cx, best_cy, best_r = sw * 0.5, sh * 0.5, min(sw, sh) * 0.14

        for rad_frac in (0.09, 0.12, 0.15, 0.19, 0.23, 0.28):
            r_px = max(5, int(round(min(sw, sh) * rad_frac)))
            ky, kx = np.ogrid[-r_px : r_px + 1, -r_px : r_px + 1]
            disk = (kx * kx + ky * ky <= r_px * r_px).astype(np.float32)
            disk /= max(1.0, float(disk.sum()))

            r_out = int(round(r_px * 1.65))
            oy, ox = np.ogrid[-r_out : r_out + 1, -r_out : r_out + 1]
            dist2 = ox * ox + oy * oy
            ring_base = (dist2 >= (r_px * 1.05) ** 2) & (dist2 <= r_out * r_out)
            # Require bright white/cool paper filter on ALL 4 sides (top/bottom/left/right) so
            # glass servers or tan countertops can never mimic the coffee bed!
            q_masks = (
                ring_base & (oy < 0),  # top arc
                ring_base & (oy > 0),  # bottom arc
                ring_base & (ox < 0),  # left arc
                ring_base & (ox > 0),  # right arc
            )
            q_resps = []
            for qm in q_masks:
                qf = qm.astype(np.float32)
                qf /= max(1.0, float(qf.sum()))
                q_resps.append(cv2.filter2D(paper_map, cv2.CV_32F, qf))
            surround_paper = np.minimum(
                np.minimum(q_resps[0], q_resps[1]),
                np.minimum(q_resps[2], q_resps[3]),
            )
            mean_paper = 0.25 * (q_resps[0] + q_resps[1] + q_resps[2] + q_resps[3])

            bed_resp = cv2.filter2D(bed_map, cv2.CV_32F, disk)
            score_map = bed_resp * (surround_paper * 0.75 + mean_paper * 0.25) * center_prior
            margin_x = max(2, int(sw * 0.16))
            margin_y = max(2, int(sh * 0.14))
            interior = score_map[margin_y : sh - margin_y, margin_x : sw - margin_x]
            if interior.size == 0:
                continue
            max_val = float(interior.max())
            if max_val > best_score:
                best_score = max_val
                iy, ix = np.unravel_index(int(np.argmax(interior)), interior.shape)
                best_cx = float(ix + margin_x)
                best_cy = float(iy + margin_y)
                best_r = float(r_px)

        return best_score, best_cx, best_cy, best_r, sw, sh

    def localize(self, frames: Sequence[np.ndarray]) -> DripperLocalization | None:
        if not frames:
            return None

        # Score individual sharp frames (never blur moving handheld frames with unaligned median!)
        sample_count = min(len(frames), 12)
        indices = np.linspace(0, len(frames) - 1, sample_count, dtype=int)
        best_overall: tuple[float, float, float, float, int, int, int] | None = None
        for idx_arr in indices:
            fi = int(idx_arr)
            scored = self._score_frame(frames[fi])
            if scored is None:
                continue
            sc, cx_s, cy_s, r_s, sw, sh = scored
            if best_overall is None or sc > best_overall[0]:
                best_overall = (sc, cx_s, cy_s, r_s, sw, sh, fi)

        if best_overall is None or best_overall[0] < 0.04:
            # Clean central fallback when scene has very low contrast (e.g., synthetic tests).
            return DripperLocalization(
                cone_center=(0.5, 0.5),
                cone_radii=(0.10, 0.12),
                angle_deg=0.0,
                confidence=0.35,
                localizer_name=self.name,
                licence=self.licence,
                source_frame_idx=0,
            )

        best_score, best_cx, best_cy, best_r, sw, sh, best_fi = best_overall
        # Convert back to normalized [0, 1] coordinates; cone rim is ~1.38x inner bed radius.
        cone_rx = float(np.clip((best_r * 1.38) / sw, 0.055, 0.30))
        cone_ry = float(np.clip((best_r * 1.38) / sh, 0.065, 0.36))
        cx_n = float(np.clip(best_cx / sw, 0.15, 0.85))
        cy_n = float(np.clip(best_cy / sh, 0.15, 0.85))
        conf = float(np.clip(0.55 + best_score * 0.6, 0.55, 0.94))
        return DripperLocalization(
            cone_center=(cx_n, cy_n),
            cone_radii=(cone_rx, cone_ry),
            angle_deg=0.0,
            confidence=conf,
            localizer_name=self.name,
            licence=self.licence,
            source_frame_idx=best_fi,
        )


class Sam21SingleFrameLocalizer:
    """Optional local-only Apache-2.0 single-frame OWLv2 + SAM 2.1 dripper localizer.

    Runs only on ONE calm frame (< 2 s on Apple Silicon) instead of propagating
    masks across the entire video.
    """

    name = "sam2_frame0"
    licence = "Apache-2.0"

    def __init__(self, variant: str = "sam2.1_hiera_small") -> None:
        self.variant = variant

    def localize(self, frames: Sequence[np.ndarray]) -> DripperLocalization | None:
        if not frames:
            return None
        from .auto_prompts import OWLv2Detector, detect_auto_prompts
        from .tracker import resolve_sam2_checkpoint

        if resolve_sam2_checkpoint(self.variant) is None:
            return None
        try:
            # Run OWLv2 on a single representative frame (mid-early calm frame).
            target_idx = min(len(frames) - 1, max(0, len(frames) // 2))
            auto_res = detect_auto_prompts(
                [frames[target_idx]],
                timestamps_s=[0.0],
                detector=OWLv2Detector(),
            )
        except Exception as exc:
            logger.info("Sam21SingleFrameLocalizer skipped: %s", exc)
            return None

        dripper_prompt = next(
            (
                p
                for p in auto_res.prompts
                if any(tok in p.label.lower() for tok in ("dripper", "filter"))
            ),
            None,
        )
        if dripper_prompt is None or not dripper_prompt.box:
            return None

        x1, y1, x2, y2 = (float(v) for v in dripper_prompt.box)
        return DripperLocalization(
            cone_center=((x1 + x2) / 2.0, (y1 + y2) / 2.0),
            cone_radii=(max(0.05, (x2 - x1) / 2.0), max(0.05, (y2 - y1) / 2.0)),
            angle_deg=0.0,
            confidence=0.88,
            localizer_name=self.name,
            licence=self.licence,
        )


def resolve_localizer(
    *,
    prompts: Sequence[ObjectPromptItem] = (),
    onnx_path: str | Path | None = None,
    prefer_sam_frame0: bool = False,
) -> DripperLocalizer:
    """Select the highest-priority commercial-safe localizer available on this host."""
    if prompts:
        return UserAnchorLocalizer(prompts)
    if onnx_path:
        candidate = Path(onnx_path)
        if candidate.exists():
            return RfDetrOnnxLocalizer(candidate)
    if prefer_sam_frame0:
        from .tracker import resolve_sam2_checkpoint

        if resolve_sam2_checkpoint("sam2.1_hiera_small") is not None:
            return Sam21SingleFrameLocalizer()
    return AutoPaperBedLocalizer()
