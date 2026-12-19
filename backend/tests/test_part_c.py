"""Part C tests: auto prompts, 3s gear window, scale OCR, plan vs actual, bean linking, v2.0 DB."""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone

from brews.models import Brew, MediaAsset
from brews.services.brew_service import (
    build_brew_detail,
    build_brew_list_item,
    compute_bean_comparison,
    save_suggestion_feedback,
)
from schema import PromptPoint, SensoryLog
from schema.api import ObjectPromptItem, SuggestionFeedbackPayload
from schema.brew_graph import (
    BrewSetup,
    BrewStateGraph,
    DetectedEquipmentItem,
    RecipeStep,
    SetupRecipe,
)
from vision_engine.auto_prompts import (
    DetectedBox,
    MockBoxDetector,
    detect_auto_prompts,
    validate_detector_licence,
)
from vision_engine.brew_note import build_brew_note, build_plan_vs_actual
from vision_engine.equipment import extract_sharp_object_crops
from vision_engine.method import extract_brew_method
from vision_engine.scale_ocr import (
    ScaleTelemetryRow,
    SevenSegmentClassifier,
    filter_scale_readings,
    write_telemetry_csv,
)
from vision_engine.tracker import MockTracker


def _render_7seg_digit(canvas: np.ndarray, x0: int, y0: int, w: int, h: int, digit: str) -> None:
    """Render a synthetic white 7-segment digit onto an RGB canvas."""
    segs = {
        "0": (1, 1, 1, 0, 1, 1, 1),
        "1": (0, 0, 1, 0, 0, 1, 0),
        "2": (1, 0, 1, 1, 1, 0, 1),
        "3": (1, 0, 1, 1, 0, 1, 1),
        "4": (0, 1, 1, 1, 0, 1, 0),
        "5": (1, 1, 0, 1, 0, 1, 1),
        "6": (1, 1, 0, 1, 1, 1, 1),
        "7": (1, 0, 1, 0, 0, 1, 0),
        "8": (1, 1, 1, 1, 1, 1, 1),
        "9": (1, 1, 1, 1, 0, 1, 1),
    }[digit]
    t = 2
    mid_y = y0 + h // 2
    if segs[0]:
        canvas[y0 : y0 + t, x0 + t : x0 + w - t] = 255
    if segs[1]:
        canvas[y0 + t : mid_y, x0 : x0 + t] = 255
    if segs[2]:
        canvas[y0 + t : mid_y, x0 + w - t : x0 + w] = 255
    if segs[3]:
        canvas[mid_y - t // 2 : mid_y + (t + 1) // 2, x0 + t : x0 + w - t] = 255
    if segs[4]:
        canvas[mid_y : y0 + h - t, x0 : x0 + t] = 255
    if segs[5]:
        canvas[mid_y : y0 + h - t, x0 + w - t : x0 + w] = 255
    if segs[6]:
        canvas[y0 + h - t : y0 + h, x0 + t : x0 + w - t] = 255


def _make_test_mov(path: Path) -> bytes:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        pytest.skip("ffmpeg binary not found")
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=white:s=320x240:r=10:d=0.4",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
    return path.read_bytes()


def test_c1_auto_prompts_licence_check_and_box_seeded_tracker() -> None:
    with pytest.raises(ValueError, match="excluded by licence policy"):
        validate_detector_licence("yolov8", "AGPL-3.0")
    with pytest.raises(ValueError, match="excluded by licence policy"):
        validate_detector_licence("ultralytics/yolo-world", "MIT")

    validate_detector_licence("google/owlv2-base-patch16-ensemble", "Apache-2.0")

    frames = [np.zeros((64, 64, 3), dtype=np.uint8) for _ in range(4)]

    def fake_detect(_frame: np.ndarray, _labels: Any, _thresh: float) -> list[DetectedBox]:
        return [
            DetectedBox(label="dripper", box_xyxy=(0.2, 0.2, 0.5, 0.5), score=0.88),
            DetectedBox(label="kettle", box_xyxy=(0.55, 0.15, 0.9, 0.6), score=0.82),
            DetectedBox(label="scale", box_xyxy=(0.15, 0.55, 0.55, 0.9), score=0.76),
        ]

    auto_res = detect_auto_prompts(
        frames,
        timestamps_s=[0.0, 0.5, 1.0, 1.5],
        detector=MockBoxDetector(detect_fn=fake_detect),
    )
    assert not auto_res.needs_manual_prompts
    assert {p.label for p in auto_res.prompts} == {"dripper", "kettle", "scale"}
    assert all(p.box is not None and len(p.box) == 4 for p in auto_res.prompts)
    assert auto_res.provenance[0].licence == "Apache-2.0"

    empty_res = detect_auto_prompts(
        frames,
        detector=MockBoxDetector(detect_fn=lambda *_args: []),
    )
    assert empty_res.prompts == []
    assert empty_res.needs_manual_prompts is True

    # Box-seeded prompt updates MockTracker masks directly.
    box_prompt = ObjectPromptItem(
        label="dripper",
        frame=0,
        points=[PromptPoint(x=0.4, y=0.4, positive=True)],
        box=[0.2, 0.2, 0.6, 0.6],
    )
    tracker = MockTracker()
    tracker.initialize(frames, [box_prompt], analysis_fps=1.0)
    frame_idx, masks, names = next(tracker.iter_frames())
    assert frame_idx == 0
    assert "dripper" in names.values()
    dripper_oid = next(oid for oid, nm in names.items() if nm == "dripper")
    assert int(np.count_nonzero(masks[dripper_oid])) > 0


def test_c2_equipment_prefers_3s_gear_window() -> None:
    # Frame 0 (t=0.5s) has low contrast; Frame 1 (t=2.5s) is sharp in window;
    # Frame 2 (t=6.0s) is ultra-sharp but outside the 3.0s gear-shot window.
    f0 = np.full((48, 48, 3), 120, dtype=np.uint8)
    f1 = np.full((48, 48, 3), 50, dtype=np.uint8)
    f1[10:30, 10:30:2] = 200
    f2 = np.zeros((48, 48, 3), dtype=np.uint8)
    f2[::2, ::2] = 255

    mask = np.zeros((48, 48), dtype=bool)
    mask[8:36, 8:36] = True
    per_frame_masks = {0: {1: mask}, 1: {1: mask}, 2: {1: mask}}
    per_frame_names = {0: {1: "dripper"}, 1: {1: "dripper"}, 2: {1: "dripper"}}

    crops = extract_sharp_object_crops(
        [f0, f1, f2],
        per_frame_masks,
        per_frame_names,
        timestamps_s=[0.5, 2.5, 6.0],
        gear_window_s=3.0,
        max_crops_per_object=1,
    )
    selected = np.asarray(crops["dripper"][0])
    # Must choose frame 1 (mean around ~80-90) from t<=3s rather than frame 2 outside window
    assert float(np.mean(selected)) > 30.0
    assert not np.array_equal(selected, f2[4:40, 4:40])


def test_c3_seven_seg_ocr_jump_filter_telemetry_and_method() -> None:
    canvas = np.zeros((40, 80, 3), dtype=np.uint8)
    _render_7seg_digit(canvas, 6, 8, 12, 24, "1")
    _render_7seg_digit(canvas, 22, 8, 12, 24, "2")
    _render_7seg_digit(canvas, 38, 8, 12, 24, "5")

    reader = SevenSegmentClassifier()
    assert reader.read_weight_g(canvas) == 125.0

    # Jump & spike rejection
    filtered = filter_scale_readings(
        [
            (0.0, 0.0),
            (1.0, 20.0),
            (2.0, 480.0),  # physically impossible spike -> dropped
            (2.5, 42.0),
            (3.5, 290.0),  # >80 g/s jump -> dropped
            (4.0, 60.0),
        ]
    )
    weights = [r.weight_g for r in filtered]
    assert weights == [0.0, 20.0, 42.0, 60.0]
    assert filtered[1].flow_gs == 20.0

    # Without telemetry, never outputs grams
    masks: dict[int, dict[int, np.ndarray]] = {}
    names: dict[int, dict[int, str]] = {}
    kettle_m = np.zeros((100, 100), dtype=bool)
    kettle_m[15:40, 30:55] = True
    dripper_m = np.zeros((100, 100), dtype=bool)
    dripper_m[45:75, 25:60] = True
    for i in range(15):
        masks[i] = {1: kettle_m, 2: dripper_m}
        names[i] = {1: "kettle", 2: "dripper"}
    timestamps = [round(i * 0.2, 2) for i in range(15)]

    no_scale = extract_brew_method(
        per_frame_masks=masks,
        per_frame_names=names,
        timestamps_s=timestamps,
        state_graph=BrewStateGraph(nodes=[]),
    )
    assert no_scale.has_scale is False
    assert no_scale.total_water_g is None
    assert no_scale.pour_events[0].water_added_g is None

    # With OCR telemetry + detected scale, brew facts & note include estimated grams & flow
    telemetry = [
        ScaleTelemetryRow(t_s=0.0, weight_g=0.0, flow_gs=0.0),
        ScaleTelemetryRow(t_s=2.8, weight_g=48.0, flow_gs=17.1),
    ]
    with_scale = extract_brew_method(
        per_frame_masks=masks,
        per_frame_names=names,
        timestamps_s=timestamps,
        state_graph=BrewStateGraph(nodes=[]),
        detected_equipment=[
            DetectedEquipmentItem(category="scale", label="Acaia", confidence=0.9),
        ],
        telemetry_rows=telemetry,
    )
    assert with_scale.has_scale is True
    assert with_scale.total_water_g == 48.0
    assert with_scale.pour_events[0].water_added_g == 48.0

    note = build_brew_note(
        facts=with_scale,
        detected_equipment=[
            DetectedEquipmentItem(category="dripper", label="Origami", confidence=0.9)
        ],
    )
    assert "~48 g estimated" in note.summary
    assert any("~48 g" in item.detail for item in note.timeline)


def test_c3_write_telemetry_csv(tmp_path: Path) -> None:
    out_csv = tmp_path / "telemetry.csv"
    ref = write_telemetry_csv(
        [ScaleTelemetryRow(t_s=1.0, weight_g=45.0, flow_gs=8.5)],
        out_csv,
    )
    assert ref.file == "telemetry.csv"
    with out_csv.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["source"] == "ocr"
    assert rows[0]["tag"] == "estimated"
    assert rows[0]["weight_g"] == "45.0"


@pytest.mark.django_db
def test_c4_plan_vs_actual_bean_linking_feedback_and_c5_v20_compat(
    settings: Any, tmp_path: Path
) -> None:
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.Q_CLUSTER = {**settings.Q_CLUSTER, "sync": True}

    # 1. Pre-v2.1 legacy Brew row with minimal v2.0 setup, no brew_note, no detected_equipment
    legacy_id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    legacy = Brew.objects.create(
        id=legacy_id,
        label="April · Ethiopia Worka",
        created_at=timezone.now(),
        status="done",
        setup={
            "hardware": {
                "dripper": "v60",
                "filter": "hario_02",
                "filter_shape": "cone",
                "grinder": "c40",
                "grind_setting": "22",
                "kettle": "stagg",
            },
            "bean": {"roaster": "April", "origin": "Ethiopia Worka", "roast_date": "2026-10-01"},
            "water": {"name": "Volvic", "tds_ppm": 130},
            "recipe": {"dose_g": 15.0, "water_g": 250.0, "water_temp_c": 93.0, "steps": []},
        },
        sensory={
            "brew_id": legacy_id,
            "tasted_at": "2026-10-10T10:00:00Z",
            "taster_id": "igor",
            "ratings": {
                "sweetness": 6,
                "acidity": 6,
                "mouthfeel": 6,
                "clarity": 7,
                "aftertaste": 6,
                "overall": 6,
            },
            "defects": {"bitterness": 0, "astringency": 2},
            "result": {"beverage_g": 212.0},
        },
        detected_equipment=[],
        brew_note=None,
    )
    detail = build_brew_detail(legacy)
    item = build_brew_list_item(legacy)
    assert detail.brew_note is None
    assert detail.needs_manual_prompts is False
    assert item.dripper == "v60"
    assert item.has_brew_note is False

    # 2. Second brew with same bean -> links previous brew, shows changes & score delta
    curr_id = "01ARZ3NDEKTSV4RRFFQ69G5FAW"
    current = Brew.objects.create(
        id=curr_id,
        label="April · Ethiopia Worka",
        created_at=timezone.now(),
        status="done",
        setup={
            "hardware": {"dripper": "origami", "filter_shape": "wave"},
            "bean": {"roaster": "April", "origin": "Ethiopia Worka", "roast_date": "2026-10-01"},
            "recipe": {
                "dose_g": 15.0,
                "water_g": 250.0,
                "steps": [{"at_s": 0.0, "target_g": 50.0, "note": "Bloom"}],
            },
        },
        method_facts={"pour_count": 3, "total_brew_time_s": 185.0},
        sensory={
            "brew_id": curr_id,
            "tasted_at": "2026-10-12T10:00:00Z",
            "taster_id": "igor",
            "ratings": {
                "sweetness": 8,
                "acidity": 7,
                "mouthfeel": 7,
                "clarity": 8,
                "aftertaste": 8,
                "overall": 8,
            },
            "defects": {"bitterness": 0, "astringency": 1},
            "result": {"beverage_g": 215.0},
        },
    )
    comparison = compute_bean_comparison(current)
    assert comparison is not None
    assert comparison.previous_brew_id == legacy.id
    assert comparison.overall_score_delta == 2
    assert any("origami" in c for c in comparison.changes)

    # Plan vs actual check
    setup_obj = BrewSetup.model_validate(current.setup)
    k_mask = np.zeros((100, 100), dtype=bool)
    k_mask[15:40, 30:55] = True
    d_mask = np.zeros((100, 100), dtype=bool)
    d_mask[45:75, 25:60] = True
    masks = {i: {1: k_mask, 2: d_mask} for i in range(10)}
    facts = extract_brew_method(
        per_frame_masks=masks,
        per_frame_names={i: {1: "kettle", 2: "dripper"} for i in range(10)},
        timestamps_s=[round(2.0 + i * 0.2, 2) for i in range(10)],
        state_graph=BrewStateGraph(nodes=[]),
    )
    plan_diffs = build_plan_vs_actual(
        facts,
        BrewSetup(
            recipe=SetupRecipe(
                water_g=250.0,
                steps=[RecipeStep(at_s=0.0, target_g=50.0, note="Bloom")],
            )
        ),
    )
    assert any("Step 1: planned 0:00 vs actual 0:02 (+2 s)" in line for line in plan_diffs)
    assert any("Total water: planned 250 g vs actual unknown" in line for line in plan_diffs)

    # Build note and persist suggestion feedback
    sensory_obj = SensoryLog.model_validate(
        {
            "brew_id": current.id,
            "tasted_at": "2026-10-12T10:00:00Z",
            "taster_id": "igor",
            "ratings": {
                "sweetness": 7,
                "acidity": 7,
                "mouthfeel": 7,
                "clarity": 8,
                "aftertaste": 7,
                "overall": 8,
            },
            "defects": {"bitterness": 0, "astringency": 1},
            "result": {"beverage_g": 215.0},
        }
    )
    note = build_brew_note(
        facts=facts,
        setup=setup_obj,
        sensory=sensory_obj,
        bean_comparison=comparison,
    )
    current.brew_note = note.model_dump(mode="json")
    current.save(update_fields=["brew_note"])

    updated_note = save_suggestion_feedback(
        current,
        SuggestionFeedbackPayload(index=0, helpful=True),
    )
    assert updated_note.suggestions[0].helpful is True


@pytest.mark.django_db
def test_zero_field_zero_prompt_brew_produces_note(settings: Any, tmp_path: Path) -> None:
    """Extra done-when: brew with {} setup and zero manual prompts ends with a brew note."""
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.BREW_DATASET_ROOT = tmp_path / "BrewDataset"
    settings.Q_CLUSTER = {**settings.Q_CLUSTER, "sync": True}
    settings.BREWTIPO_API_TOKEN = "test-secret-token"

    client = Client()
    headers = {"HTTP_AUTHORIZATION": "Bearer test-secret-token"}

    create_resp = client.post(
        "/api/brews",
        data=json.dumps({"setup": {}}),
        content_type="application/json",
        **headers,
    )
    assert create_resp.status_code == 201
    brew_id = create_resp.json()["brew_id"]

    mov_bytes = _make_test_mov(tmp_path / "zero.mp4")
    vid_resp = client.post(
        f"/api/brews/{brew_id}/media",
        data={
            "kind": "raw_video",
            "file": SimpleUploadedFile("zero.mp4", mov_bytes, content_type="video/mp4"),
        },
        **headers,
    )
    assert vid_resp.status_code == 200

    # Zero manual prompts -> triggers auto prompts + analysis -> generates brew_note
    job_resp = client.post(
        f"/api/brews/{brew_id}/analyze",
        data=json.dumps({"analysis_fps": 2.0, "tracker": "mock"}),
        content_type="application/json",
        **headers,
    )
    assert job_resp.status_code == 202

    detail = client.get(f"/api/brews/{brew_id}", **headers).json()
    assert detail["latest_job"]["status"] == "succeeded"
    assert detail["brew_note"] is not None
    assert len(detail["brew_note"]["summary"]) > 0
    assert len(detail["brew_note"]["suggestions"]) >= 2

    # Feedback endpoint works end-to-end
    fb_resp = client.put(
        f"/api/brews/{brew_id}/suggestions/feedback",
        data=json.dumps({"index": 0, "helpful": True}),
        content_type="application/json",
        **headers,
    )
    assert fb_resp.status_code == 200
    assert fb_resp.json()["suggestions"][0]["helpful"] is True
    assert MediaAsset.objects.filter(brew_id=brew_id, kind="raw_video").exists()
