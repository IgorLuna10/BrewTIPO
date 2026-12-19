"""Unit tests for cross-platform RapidOCR scale reading and SAM 2.1 checkpoint discovery."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from vision_engine.scale_ocr import (
    RapidOCRScaleReader,
    SevenSegmentClassifier,
    parse_scale_weight_text,
)
from vision_engine.tracker import resolve_sam2_checkpoint


def test_parse_scale_weight_ignores_timer_and_prefers_decimal() -> None:
    assert parse_scale_weight_text("01:24  142.6 g") == 142.6
    assert parse_scale_weight_text("00:45") is None
    assert parse_scale_weight_text("250,4g") == 250.4
    assert parse_scale_weight_text("15.0") == 15.0
    assert parse_scale_weight_text("-5.0") is None


def test_rapidocr_reader_v1_tuple_output_prefers_decimal_weight() -> None:
    def fake_engine(_img: np.ndarray):
        return (
            [
                [[[0, 0], [10, 0], [10, 10], [0, 10]], "01:35", 0.98],
                [[[20, 0], [40, 0], [40, 10], [20, 10]], "186.4", 0.91],
            ],
            [0.01],
        )

    reader = RapidOCRScaleReader(engine=fake_engine)
    crop = np.zeros((32, 96, 3), dtype=np.uint8)
    assert reader.read_weight_g(crop) == 186.4


def test_rapidocr_reader_v2_object_output_and_confidence_filter() -> None:
    def fake_engine(_img: np.ndarray):
        return SimpleNamespace(txts=("999.9", "210.5"), scores=(0.12, 0.88))

    reader = RapidOCRScaleReader(engine=fake_engine, min_confidence=0.35)
    crop = np.zeros((64, 128, 3), dtype=np.uint8)
    assert reader.read_weight_g(crop) == 210.5


def test_rapidocr_reader_falls_back_cleanly_on_error() -> None:
    class StubFallback(SevenSegmentClassifier):
        def read_weight_g(self, crop_rgb: np.ndarray) -> float | None:
            del crop_rgb
            return 48.0

    def broken_engine(_img: np.ndarray):
        raise RuntimeError("boom")

    reader = RapidOCRScaleReader(engine=broken_engine, fallback=StubFallback())
    crop = np.zeros((64, 128, 3), dtype=np.uint8)
    assert reader.read_weight_g(crop) == 48.0


def test_resolve_sam2_checkpoint_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ckpt = tmp_path / "sam2.1_hiera_small.pt"
    ckpt.write_bytes(b"weights")
    monkeypatch.setenv("BREWTIPO_SAM2_CHECKPOINT", str(ckpt))
    assert resolve_sam2_checkpoint("sam2.1_hiera_small") == ckpt

    monkeypatch.setenv("BREWTIPO_SAM2_CHECKPOINT", str(tmp_path / "missing.pt"))
    assert resolve_sam2_checkpoint("sam2.1_hiera_small") is None
