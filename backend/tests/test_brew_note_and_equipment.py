"""Tests for B1 equipment detection, B2 method extraction, B3 brew notes, and v2.1 APIs."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from PIL import Image

from schema.brew_graph import (
    BrewSetup,
    BrewStateGraph,
    DetectedEquipmentItem,
    DripperType,
    EquipmentCategory,
    EquipmentSource,
    MeasurementTag,
    MyGearProfile,
    SetupHardware,
    StateNode,
)
from schema.sensory_log import (
    SensoryDefects,
    SensoryLog,
    SensoryRatings,
    SensoryResult,
)
from vision_engine.brew_note import build_brew_note
from vision_engine.equipment import MockEquipmentClassifier, detect_equipment
from vision_engine.method import BrewMethodFacts, PourEventFact, extract_brew_method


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
        "color=c=white:s=320x240:r=10:d=0.5",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
    return path.read_bytes()


def test_equipment_detection_prioritizes_my_gear_and_flags_unknown_below_threshold() -> None:
    frames = [np.full((120, 160, 3), 180, dtype=np.uint8) for _ in range(3)]
    # Add texture to frame 1 so sharpness selection prefers it.
    frames[1][20:80, 20:80, 0] = 40
    frames[1][30:70, 30:70, 1] = 220

    dripper_mask = np.zeros((120, 160), dtype=bool)
    dripper_mask[20:80, 20:80] = True
    kettle_mask = np.zeros((120, 160), dtype=bool)
    kettle_mask[10:50, 90:150] = True

    per_frame_masks = {1: {0: dripper_mask, 1: kettle_mask}}
    per_frame_names = {1: {0: "dripper", 1: "kettle"}}

    def _score_fn(_crops: Any, labels: Any, category: EquipmentCategory) -> dict[str, float]:
        if category == EquipmentCategory.DRIPPER and "Origami M" in labels:
            return {"Origami M": 0.91}
        if category == EquipmentCategory.KETTLE:
            # Below 0.6 threshold -> should become "unknown"
            return {lbl: 0.33 for lbl in labels}
        if category == EquipmentCategory.FILTER_SHAPE:
            return {"wave": 0.85, "cone": 0.15}
        return {lbl: 0.5 for lbl in labels}

    res = detect_equipment(
        frames=frames,
        per_frame_masks=per_frame_masks,
        per_frame_names=per_frame_names,
        my_gear=MyGearProfile(drippers=["Origami M"]),
        classifier=MockEquipmentClassifier(score_fn=_score_fn),
        confidence_threshold=0.6,
    )

    by_cat = {item.category: item for item in res.items}
    assert by_cat[EquipmentCategory.DRIPPER].label == "Origami M"
    assert by_cat[EquipmentCategory.DRIPPER].confidence == 0.91
    assert by_cat[EquipmentCategory.DRIPPER].source == EquipmentSource.DETECTED

    assert by_cat[EquipmentCategory.FILTER_SHAPE].label == "wave"
    assert by_cat[EquipmentCategory.KETTLE].label == "unknown"
    assert by_cat[EquipmentCategory.KETTLE].confidence < 0.6
    assert res.provenance[0].licence == "Apache-2.0"


def test_deterministic_method_extraction_measures_pours_bloom_and_drawdown() -> None:
    # 10 fps over 25 seconds -> 250 frames
    fps = 10.0
    h, w = 120, 160
    timestamps = [round(i / fps, 2) for i in range(250)]

    dripper_mask = np.zeros((h, w), dtype=bool)
    dripper_mask[60:100, 60:100] = True

    kettle_pouring_mask = np.zeros((h, w), dtype=bool)
    kettle_pouring_mask[35:65, 65:110] = True  # Overlaps above-rim zone of dripper

    kettle_away_mask = np.zeros((h, w), dtype=bool)
    kettle_away_mask[70:110, 120:155] = True

    stream_mask = np.zeros((h, w), dtype=bool)
    stream_mask[100:115, 75:85] = True

    per_frame_masks: dict[int, dict[int, np.ndarray]] = {}
    per_frame_names: dict[int, dict[int, str]] = {}

    for idx in range(250):
        # Pour 1 (bloom): 2.0s..6.0s (frames 20..59)
        # Brief 0.4s hover: 8.0s..8.4s (frames 80..83) -> ignored (<= 1.0s)
        # Pour 2: 40.0s? Keep inside 25s -> 12.0s..16.0s (frames 120..159)
        is_pouring = (20 <= idx <= 59) or (80 <= idx <= 83) or (120 <= idx <= 159)
        masks: dict[int, np.ndarray] = {
            0: dripper_mask,
            1: kettle_pouring_mask if is_pouring else kettle_away_mask,
        }
        names = {0: "hario_switch_dripper", 1: "kettle"}
        if 25 <= idx <= 210:
            masks[2] = stream_mask
            names[2] = "stream"
        per_frame_masks[idx] = masks
        per_frame_names[idx] = names

    graph = BrewStateGraph(
        nodes=[
            StateNode(id=0, frame=0, name="hario_switch_dripper", attributes={"valve": "closed"}),
            StateNode(id=3, frame=150, name="hario_switch_dripper", attributes={"valve": "open"}),
        ]
    )

    facts = extract_brew_method(
        per_frame_masks=per_frame_masks,
        per_frame_names=per_frame_names,
        timestamps_s=timestamps,
        state_graph=graph,
        setup=BrewSetup(hardware=SetupHardware(dripper=DripperType.HARIO_SWITCH)),
    )

    assert len(facts.pour_events) == 2
    assert facts.pour_count == 2
    assert facts.pour_style == "pulse"
    assert facts.bloom_duration_s == pytest.approx(10.0, abs=0.2)
    assert facts.bloom_tag == MeasurementTag.MEASURED
    assert facts.drawdown_end_s == pytest.approx(21.0, abs=0.2)
    assert facts.drawdown_end_tag == MeasurementTag.MEASURED
    assert facts.is_switch is True
    assert len(facts.valve_events) == 2
    assert facts.valve_tag == MeasurementTag.MEASURED


def test_brew_note_rules_use_sensory_and_facts_without_inventing_grams() -> None:
    facts = BrewMethodFacts(
        pour_events=[
            PourEventFact(index=1, start_s=0.0, end_s=10.0, duration_s=10.0),
            PourEventFact(index=2, start_s=40.0, end_s=70.0, duration_s=30.0),
            PourEventFact(index=3, start_s=90.0, end_s=115.0, duration_s=25.0),
        ],
        pour_events_tag=MeasurementTag.MEASURED,
        bloom_start_s=0.0,
        bloom_end_s=40.0,
        bloom_duration_s=40.0,
        bloom_tag=MeasurementTag.MEASURED,
        pour_count=3,
        pour_count_tag=MeasurementTag.MEASURED,
        pour_style="pulse",
        pour_style_tag=MeasurementTag.MEASURED,
        drawdown_end_s=195.0,
        drawdown_end_tag=MeasurementTag.MEASURED,
        total_brew_time_s=195.0,
        total_brew_time_tag=MeasurementTag.MEASURED,
        has_scale=False,
    )
    equipment = [
        DetectedEquipmentItem(
            category=EquipmentCategory.DRIPPER,
            label="Origami",
            confidence=0.92,
            source=EquipmentSource.DETECTED,
        ),
        DetectedEquipmentItem(
            category=EquipmentCategory.FILTER_SHAPE,
            label="wave",
            confidence=0.88,
            source=EquipmentSource.DETECTED,
        ),
    ]
    sensory = SensoryLog(
        brew_id="01JDX6K8M3Q4R5S6T7V8W9XYZA",
        taster_id="igor",
        tasted_at=datetime(2026, 11, 25, 9, 20, 0, tzinfo=UTC),
        result=SensoryResult(beverage_g=210.0),
        ratings=SensoryRatings(
            acidity=7, sweetness=7, mouthfeel=5, clarity=7, aftertaste=5, overall=6
        ),
        defects=SensoryDefects(bitterness=1, astringency=2),
    )

    note = build_brew_note(facts=facts, detected_equipment=equipment, sensory=sensory)
    assert "Origami" in note.summary
    assert "40 s bloom" in note.summary
    assert "3:15" in note.summary
    # Never output grams without a scale
    assert not re.search(r"\b\d+(?:\.\d+)?\s*g\b", note.summary)
    assert 2 <= len(note.suggestions) <= 4
    assert any("coarser grind" in s.text.lower() for s in note.suggestions)
    assert all(len(s.based_on) >= 1 for s in note.suggestions)
    assert note.generated_by == "template"


@pytest.mark.django_db
def test_empty_setup_auto_analysis_and_equipment_correction_api(
    settings: Any, tmp_path: Path
) -> None:
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.BREW_DATASET_ROOT = tmp_path / "BrewDataset"
    settings.Q_CLUSTER = {**settings.Q_CLUSTER, "sync": True}
    settings.BREWTIPO_API_TOKEN = "test-secret-token"
    settings.BREWTIPO_AUTO_ANALYZE_ON_UPLOAD = True

    client = Client()
    headers = {"HTTP_AUTHORIZATION": "Bearer test-secret-token"}

    # 1. Create brew with empty optional setup
    create_resp = client.post(
        "/api/brews",
        data=json.dumps({"setup": {}}),
        content_type="application/json",
        **headers,
    )
    assert create_resp.status_code == 201
    brew_id = create_resp.json()["brew_id"]

    # 2. Save My Gear
    gear_resp = client.put(
        "/api/gear",
        data=json.dumps(
            {
                "drippers": ["Origami M"],
                "filters": ["Kalita 185"],
                "grinders": ["Comandante C40"],
                "kettles": ["Fellow Stagg EKG"],
                "scales": ["Acaia Pearl"],
            }
        ),
        content_type="application/json",
        **headers,
    )
    assert gear_resp.status_code == 200

    # 3. Upload raw_video -> auto-triggers analysis without prompts
    mov_bytes = _make_test_mov(tmp_path / "auto.mp4")
    vid_resp = client.post(
        f"/api/brews/{brew_id}/media",
        data={
            "kind": "raw_video",
            "file": SimpleUploadedFile("auto.mp4", mov_bytes, content_type="video/mp4"),
        },
        **headers,
    )
    assert vid_resp.status_code == 200

    detail = client.get(f"/api/brews/{brew_id}", **headers).json()
    assert detail["latest_job"]["status"] == "succeeded"
    assert detail["brew_note"] is not None
    assert "unknown" in detail["brew_note"]["summary"].lower()

    # 4. Submit tasting with no dose/water -> ratio/EY stay null, brew_note refreshes
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(100, 70, 50)).save(buf, format="JPEG")
    client.post(
        f"/api/brews/{brew_id}/media",
        data={
            "kind": "bed_photo",
            "file": SimpleUploadedFile("bed.jpg", buf.getvalue(), content_type="image/jpeg"),
        },
        **headers,
    )
    sensory_resp = client.put(
        f"/api/brews/{brew_id}/sensory",
        data=json.dumps(
            {
                "taster_id": "igor",
                "tasted_at": "2026-11-28T10:00:00Z",
                "blind": False,
                "beverage_g": 205.0,
                "tds_percent": None,
                "ratings": {
                    "scale": "1-9 liking",
                    "acidity": 7,
                    "sweetness": 7,
                    "mouthfeel": 6,
                    "clarity": 7,
                    "aftertaste": 7,
                    "overall": 7,
                },
                "defects": {"scale": "0-3 intensity", "bitterness": 0, "astringency": 0},
                "flavor_notes": [],
                "comments": "",
                "dataset_use": True,
            }
        ),
        content_type="application/json",
        **headers,
    )
    assert sensory_resp.status_code == 200
    assert sensory_resp.json()["result"]["brew_ratio"] is None

    # 5. User corrects equipment chip -> saved with source="user"
    equip_resp = client.put(
        f"/api/brews/{brew_id}/equipment",
        data=json.dumps(
            {
                "detected_equipment": [
                    {
                        "category": "dripper",
                        "label": "Origami",
                        "confidence": 1.0,
                        "source": "user",
                    }
                ]
            }
        ),
        content_type="application/json",
        **headers,
    )
    assert equip_resp.status_code == 200
    assert equip_resp.json()[0]["source"] == "user"
    updated_detail = client.get(f"/api/brews/{brew_id}", **headers).json()
    assert "Origami" in updated_detail["brew_note"]["summary"]
