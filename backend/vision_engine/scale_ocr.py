"""Scale display OCR reading (RapidOCR Apache-2.0 + 7-segment fallback) and jump filtering."""

from __future__ import annotations

import csv
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from schema.brew_graph import TelemetryRef
from tipo import BoolMask

from .decoder import RGBFrame

_WEIGHT_RE = re.compile(r"(-?\d{1,4}(?:\.\d{1,2})?)")
_TIMER_RE = re.compile(r"\b\d{1,2}:\d{2}\b")

# Canonical 7-segment patterns: (top, top_left, top_right, middle, bot_left, bot_right, bottom)
_SEVEN_SEG_CODES: dict[tuple[int, ...], str] = {
    (1, 1, 1, 0, 1, 1, 1): "0",
    (0, 0, 1, 0, 0, 1, 0): "1",
    (1, 0, 1, 1, 1, 0, 1): "2",
    (1, 0, 1, 1, 0, 1, 1): "3",
    (0, 1, 1, 1, 0, 1, 0): "4",
    (1, 1, 0, 1, 0, 1, 1): "5",
    (1, 1, 0, 1, 1, 1, 1): "6",
    (1, 0, 1, 0, 0, 1, 0): "7",
    (1, 1, 1, 1, 1, 1, 1): "8",
    (1, 1, 1, 1, 0, 1, 1): "9",
}


class ScaleDigitReader(Protocol):
    """Abstract OCR reader returning grams from a cropped scale display."""

    def read_weight_g(self, crop_rgb: np.ndarray) -> float | None: ...


def parse_scale_weight_text(text: str) -> float | None:
    """Extract a valid non-negative gram reading from OCR text (ignoring mm:ss timers)."""
    cleaned = _TIMER_RE.sub(" ", text.strip()).replace(",", ".")
    matches = _WEIGHT_RE.findall(cleaned)
    if not matches:
        return None

    # Prefer readings containing a decimal point (coffee scales typically show tenths of a gram).
    ordered = sorted(matches, key=lambda tok: ("." not in tok, len(tok) == 0))
    for tok in ordered:
        try:
            value = float(tok)
        except ValueError:
            continue
        if 0.0 <= value <= 5000.0:
            return round(value, 1)
    return None


class SevenSegmentClassifier:
    """Lightweight 7-segment digit classifier trained/tuned on normalized segment grids."""

    def __init__(self, extra_templates: dict[tuple[int, ...], str] | None = None) -> None:
        self._patterns = dict(_SEVEN_SEG_CODES)
        if extra_templates:
            self._patterns.update(extra_templates)

    def fit(self, samples: Sequence[tuple[np.ndarray, str]]) -> None:
        """Register additional binary digit crop templates from user-annotated brews."""
        for crop, digit in samples:
            bits = self._extract_segment_bits(crop)
            if bits is not None:
                self._patterns[bits] = digit

    @staticmethod
    def _extract_segment_bits(bin_digit: np.ndarray) -> tuple[int, ...] | None:
        h, w = bin_digit.shape
        if h < 7 or w < 4:
            return None
        zones = [
            bin_digit[0 : max(1, h // 5), w // 5 : max(w // 5 + 1, 4 * w // 5)],
            bin_digit[h // 8 : h // 2, 0 : max(1, w // 3)],
            bin_digit[h // 8 : h // 2, (2 * w) // 3 : w],
            bin_digit[(2 * h) // 5 : max((2 * h) // 5 + 1, (3 * h) // 5), w // 5 : (4 * w) // 5],
            bin_digit[h // 2 : (7 * h) // 8, 0 : max(1, w // 3)],
            bin_digit[h // 2 : (7 * h) // 8, (2 * w) // 3 : w],
            bin_digit[(4 * h) // 5 : h, w // 5 : max(w // 5 + 1, (4 * w) // 5)],
        ]
        bits = tuple(1 if (z.size > 0 and float(np.mean(z)) >= 0.35) else 0 for z in zones)
        return bits

    def _classify_digit(self, bin_digit: np.ndarray) -> str | None:
        bits = self._extract_segment_bits(bin_digit)
        if bits is None:
            return None
        if bits in self._patterns:
            return self._patterns[bits]
        best_digit: str | None = None
        best_dist = 2  # Allow up to 1 segment bit flip
        for pattern, digit in self._patterns.items():
            dist = sum(a != b for a, b in zip(bits, pattern, strict=True))
            if dist < best_dist:
                best_dist = dist
                best_digit = digit
        return best_digit

    def read_weight_g(self, crop_rgb: np.ndarray) -> float | None:
        """Read 7-segment display digits from an RGB crop."""
        if crop_rgb.size == 0 or crop_rgb.shape[0] < 10 or crop_rgb.shape[1] < 10:
            return None
        gray = crop_rgb.astype(np.float32).mean(axis=2)
        thresh = max(140.0, float(np.percentile(gray, 82)))
        binary = gray >= thresh
        if int(np.count_nonzero(binary)) < 8:
            return None

        col_active = np.any(binary, axis=0)
        spans: list[tuple[int, int]] = []
        start: int | None = None
        for x, active in enumerate(col_active):
            if active and start is None:
                start = x
            elif not active and start is not None:
                spans.append((start, x))
                start = None
        if start is not None:
            spans.append((start, len(col_active)))

        chars: list[str] = []
        for x0, x1 in spans:
            sub = binary[:, x0:x1]
            ys = np.where(np.any(sub, axis=1))[0]
            if len(ys) == 0:
                continue
            y0, y1 = int(ys.min()), int(ys.max()) + 1
            comp = sub[y0:y1, :]
            ch, cw = comp.shape
            if ch <= 3 and cw <= 4:
                chars.append(".")
                continue
            if cw < 3 and ch >= 7:
                chars.append("1")
                continue
            digit = self._classify_digit(comp)
            if digit is not None:
                chars.append(digit)

        return parse_scale_weight_text("".join(chars))


class RapidOCRScaleReader:
    """Cross-platform Apache-2.0 scale OCR using RapidOCR (ONNX) with 7-segment fallback."""

    model_name = "rapidocr-onnxruntime"
    model_licence = "Apache-2.0"

    def __init__(
        self,
        *,
        engine: Any = None,
        fallback: SevenSegmentClassifier | None = None,
        min_confidence: float = 0.35,
    ) -> None:
        self._engine: Any = engine
        self._engine_checked = engine is not None
        self._fallback = fallback or SevenSegmentClassifier()
        self._min_confidence = min_confidence

    def _ensure_engine(self) -> Any:
        if self._engine_checked:
            return self._engine
        self._engine_checked = True
        try:
            from rapidocr_onnxruntime import RapidOCR  # pyright: ignore[reportMissingImports]

            self._engine = RapidOCR()
            return self._engine
        except ImportError:
            pass
        try:
            from rapidocr import RapidOCR  # pyright: ignore[reportMissingImports]

            self._engine = RapidOCR()
        except ImportError:
            self._engine = None
        return self._engine

    @staticmethod
    def _prepare_crop(crop_rgb: np.ndarray) -> np.ndarray:
        """Upscale small scale crops so RapidOCR detects LED/LCD digits reliably."""
        h, w = int(crop_rgb.shape[0]), int(crop_rgb.shape[1])
        if h < 48 and h > 0 and w > 0:
            from PIL import Image

            scale = min(4.0, 64.0 / h)
            new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
            resized = Image.fromarray(crop_rgb).resize(new_size, Image.Resampling.BICUBIC)
            return np.asarray(resized, dtype=np.uint8)
        return crop_rgb

    def _extract_texts(self, raw_out: Any) -> list[tuple[str, float]]:
        if raw_out is None:
            return []
        # rapidocr v2/v3 RapidOCROutput object (.txts, .scores)
        if hasattr(raw_out, "txts"):
            txts = list(raw_out.txts or [])
            scores = list(getattr(raw_out, "scores", None) or [1.0] * len(txts))
            return [
                (str(t), float(s))
                for t, s in zip(txts, scores, strict=False)
                if float(s) >= self._min_confidence
            ]
        # rapidocr_onnxruntime v1 tuple: ([[box, text, score], ...], elapse)
        entries = raw_out[0] if isinstance(raw_out, tuple) else raw_out
        if not entries:
            return []
        parsed: list[tuple[str, float]] = []
        for entry in entries:
            if isinstance(entry, (list, tuple)) and len(entry) >= 3:
                score = float(entry[2])
                if score >= self._min_confidence:
                    parsed.append((str(entry[1]), score))
            elif isinstance(entry, (list, tuple)) and len(entry) == 2:
                parsed.append((str(entry[1]), 1.0))
        return parsed

    def _try_rapidocr(self, crop_rgb: np.ndarray) -> float | None:
        if crop_rgb.size == 0 or crop_rgb.shape[0] < 8 or crop_rgb.shape[1] < 8:
            return None
        engine = self._ensure_engine()
        if engine is None:
            return None
        try:
            prepared = self._prepare_crop(crop_rgb)
            raw_out = engine(prepared)
            candidates = self._extract_texts(raw_out)
            if not candidates:
                return None

            # Evaluate individual boxes first (preferring decimal weight over integer timer),
            # then fall back to concatenated text.
            scored_weights: list[tuple[bool, float, float]] = []
            for text, conf in candidates:
                val = parse_scale_weight_text(text)
                if val is not None:
                    has_decimal = "." in text or "," in text
                    scored_weights.append((has_decimal, conf, val))
            if scored_weights:
                scored_weights.sort(key=lambda item: (item[0], item[1]), reverse=True)
                return scored_weights[0][2]

            joined = " ".join(text for text, _ in candidates)
            return parse_scale_weight_text(joined)
        except Exception:
            return None

    def read_weight_g(self, crop_rgb: np.ndarray) -> float | None:
        ocr_val = self._try_rapidocr(crop_rgb)
        if ocr_val is not None:
            return ocr_val
        return self._fallback.read_weight_g(crop_rgb)


class AppleVisionScaleReader:
    """Scale display reader preferring Apple Vision text recognition with 7-segment fallback."""

    def __init__(self, fallback: SevenSegmentClassifier | None = None) -> None:
        self._fallback = fallback or SevenSegmentClassifier()
        self._vision_mod: Any = None
        self._vision_checked = False

    def _try_apple_vision(self, crop_rgb: np.ndarray) -> float | None:
        if not self._vision_checked:
            self._vision_checked = True
            try:
                import Vision  # pyright: ignore[reportMissingImports]

                self._vision_mod = Vision
            except ImportError:
                self._vision_mod = None
        if self._vision_mod is None:
            return None
        try:
            import io

            from Foundation import NSData  # pyright: ignore[reportMissingImports]
            from PIL import Image

            buf = io.BytesIO()
            Image.fromarray(crop_rgb).save(buf, format="PNG")
            ns_data = NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
            req = self._vision_mod.VNRecognizeTextRequest.alloc().init()
            handler = self._vision_mod.VNImageRequestHandler.alloc().initWithData_options_(
                ns_data, None
            )
            ok, _ = handler.performRequests_error_([req], None)
            if not ok:
                return None
            texts: list[str] = []
            for obs in req.results() or []:
                cands = obs.topCandidates_(1)
                if cands:
                    texts.append(str(cands[0].string()))
            return parse_scale_weight_text(" ".join(texts))
        except Exception:
            return None

    def read_weight_g(self, crop_rgb: np.ndarray) -> float | None:
        vision_val = self._try_apple_vision(crop_rgb)
        if vision_val is not None:
            return vision_val
        return self._fallback.read_weight_g(crop_rgb)


class MockScaleReader:
    """Deterministic scale OCR reader for unit/integration tests."""

    def __init__(self, read_fn: Callable[[np.ndarray], float | None] | None = None) -> None:
        self._read_fn = read_fn

    def read_weight_g(self, crop_rgb: np.ndarray) -> float | None:
        if self._read_fn is not None:
            return self._read_fn(crop_rgb)
        return None


@dataclass(frozen=True)
class ScaleTelemetryRow:
    """Validated OCR telemetry row tagged as ``source='ocr'`` and ``estimated``."""

    t_s: float
    weight_g: float
    flow_gs: float | None
    spout_height_cm: float | None = None
    source: str = "ocr"
    tag: str = "estimated"


def filter_scale_readings(
    raw_readings: Sequence[tuple[float, float | None]],
    *,
    max_rate_gs: float = 80.0,
    max_spike_g: float = 35.0,
) -> list[ScaleTelemetryRow]:
    """Reject physically impossible jumps and compute flow rate from OCR readings."""
    valid_raw: list[tuple[float, float]] = [
        (round(float(t), 3), round(float(w), 1))
        for t, w in raw_readings
        if w is not None and 0.0 <= float(w) <= 5000.0
    ]
    if not valid_raw:
        return []

    # First pass: drop isolated single-frame spikes that immediately revert.
    despiked: list[tuple[float, float]] = []
    for i, (t, w) in enumerate(valid_raw):
        if 0 < i < len(valid_raw) - 1:
            prev_w = valid_raw[i - 1][1]
            next_w = valid_raw[i + 1][1]
            if abs(w - prev_w) > max_spike_g and abs(w - next_w) > max_spike_g:
                if abs(next_w - prev_w) <= max_spike_g:
                    continue
        despiked.append((t, w))

    rows: list[ScaleTelemetryRow] = []
    for t_s, w_g in despiked:
        if not rows:
            rows.append(ScaleTelemetryRow(t_s=t_s, weight_g=w_g, flow_gs=0.0))
            continue
        prev = rows[-1]
        dt = t_s - prev.t_s
        if dt > 0.0:
            rate = (w_g - prev.weight_g) / dt
            if abs(rate) > max_rate_gs:
                # Physically impossible jump -> reject reading
                continue
            flow_gs = max(0.0, round(rate, 2))
        else:
            flow_gs = 0.0
        rows.append(ScaleTelemetryRow(t_s=t_s, weight_g=w_g, flow_gs=flow_gs))
    return rows


def extract_scale_telemetry(
    *,
    frames: Sequence[RGBFrame],
    per_frame_masks: dict[int, dict[int, BoolMask]],
    per_frame_names: dict[int, dict[int, str]],
    timestamps_s: Sequence[float],
    reader: ScaleDigitReader | None = None,
) -> list[ScaleTelemetryRow]:
    """Read scale display digits across tracked scale masks and filter jumps."""
    active_reader: ScaleDigitReader = reader or RapidOCRScaleReader()
    raw_readings: list[tuple[float, float | None]] = []

    for f_idx in sorted(per_frame_masks.keys()):
        if f_idx < 0 or f_idx >= len(frames):
            continue
        masks = per_frame_masks[f_idx]
        names = per_frame_names.get(f_idx, {})
        scale_masks = [
            m for oid, m in masks.items() if "scale" in names.get(oid, "").lower() and np.any(m)
        ]
        if not scale_masks:
            continue
        merged = np.logical_or.reduce(scale_masks)
        ys, xs = np.where(merged)
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        crop = frames[f_idx][y0:y1, x0:x1]
        t_s = timestamps_s[f_idx] if f_idx < len(timestamps_s) else round(f_idx * 0.1, 3)
        raw_readings.append((t_s, active_reader.read_weight_g(crop)))

    return filter_scale_readings(raw_readings)


def write_telemetry_csv(rows: Sequence[ScaleTelemetryRow], path: Path) -> TelemetryRef:
    """Write ``telemetry.csv`` with ``source='ocr'`` and ``tag='estimated'``."""
    columns = ["t_s", "weight_g", "flow_gs", "spout_height_cm", "source", "tag"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for r in rows:
            writer.writerow(
                [
                    f"{r.t_s:.3f}",
                    f"{r.weight_g:.1f}",
                    "" if r.flow_gs is None else f"{r.flow_gs:.2f}",
                    "" if r.spout_height_cm is None else f"{r.spout_height_cm:.2f}",
                    r.source,
                    r.tag,
                ]
            )
    return TelemetryRef(file=path.name, columns=columns)
