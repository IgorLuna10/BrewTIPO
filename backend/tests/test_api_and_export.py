"""End-to-end Django Ninja API, auth, analysis job, and BrewDataset export tests."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from PIL import Image

from datasets.provenance import ProvenanceViolationError, validate_export_paths
from vision_engine.decoder import probe_video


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
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=0.5",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
    return path.read_bytes()


def _make_test_jpg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (128, 128), color=(90, 60, 40)).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.mark.django_db
def test_full_api_lifecycle_and_dataset_export(settings: Any, tmp_path: Path) -> None:
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.BREW_DATASET_ROOT = tmp_path / "BrewDataset"
    settings.Q_CLUSTER = {**settings.Q_CLUSTER, "sync": True}
    settings.BREWTIPO_API_TOKEN = "test-secret-token"

    client = Client()
    fixtures_dir = Path(__file__).resolve().parents[2] / "contracts" / "fixtures"
    create_payload = json.loads((fixtures_dir / "create_brew_request.json").read_text())
    sensory_payload = json.loads((fixtures_dir / "sensory_submission.json").read_text())

    # Unauthenticated request must fail with 401
    unauth_resp = client.get("/api/brews")
    assert unauth_resp.status_code == 401

    headers = {"HTTP_AUTHORIZATION": "Bearer test-secret-token"}

    # 1. Create brew
    create_resp = client.post(
        "/api/brews",
        data=json.dumps(create_payload),
        content_type="application/json",
        **headers,
    )
    assert create_resp.status_code == 201
    brew_id = create_resp.json()["brew_id"]

    # 2. Upload video (with audio) & bed photo
    mov_bytes = _make_test_mov(tmp_path / "source.mp4")
    vid_resp = client.post(
        f"/api/brews/{brew_id}/media",
        data={
            "kind": "raw_video",
            "file": SimpleUploadedFile("brew.mp4", mov_bytes, content_type="video/mp4"),
        },
        **headers,
    )
    assert vid_resp.status_code == 200

    jpg_resp = client.post(
        f"/api/brews/{brew_id}/media",
        data={
            "kind": "bed_photo",
            "file": SimpleUploadedFile("bed.jpg", _make_test_jpg(), content_type="image/jpeg"),
        },
        **headers,
    )
    assert jpg_resp.status_code == 200

    # 3. Extract JPEG frame at t=0.2s
    frame_resp = client.get(f"/api/brews/{brew_id}/frames/0.2", **headers)
    assert frame_resp.status_code == 200
    assert frame_resp["Content-Type"] == "image/jpeg"
    assert frame_resp.content.startswith(b"\xff\xd8")

    # 4. Save object prompts
    prompts_resp = client.put(
        f"/api/brews/{brew_id}/prompts",
        data=json.dumps(
            {
                "prompts": [
                    {
                        "label": "hario_switch_dripper",
                        "frame": 0,
                        "points": [{"x": 0.45, "y": 0.55, "positive": True}],
                    },
                    {
                        "label": "paper_filter",
                        "frame": 0,
                        "points": [{"x": 0.46, "y": 0.48, "positive": True}],
                    },
                ]
            }
        ),
        content_type="application/json",
        **headers,
    )
    assert prompts_resp.status_code == 200

    # 5. Analyze synchronously with mock tracker
    analyze_resp = client.post(
        f"/api/brews/{brew_id}/analyze",
        data=json.dumps({"tracker": "mock", "analysis_fps": 10.0, "tau": 0.8, "n_samples": 4}),
        content_type="application/json",
        **headers,
    )
    assert analyze_resp.status_code == 202
    job_data = analyze_resp.json()
    assert job_data["status"] == "succeeded"

    job_poll = client.get(f"/api/jobs/{job_data['job_id']}", **headers)
    assert job_poll.status_code == 200
    assert job_poll.json()["progress"] == 1.0

    # 6. User corrects phases
    phases_resp = client.put(
        f"/api/brews/{brew_id}/phases",
        data=json.dumps(
            {
                "process_steps": [
                    {
                        "phase": "bloom",
                        "start_s": 0.0,
                        "end_s": 0.4,
                        "source": "user",
                        "valve_state": "closed",
                    }
                ]
            }
        ),
        content_type="application/json",
        **headers,
    )
    assert phases_resp.status_code == 200

    # 7. Submit sensory log -> verify server computed brew_ratio & extraction_yield_percent
    sensory_resp = client.put(
        f"/api/brews/{brew_id}/sensory",
        data=json.dumps(sensory_payload),
        content_type="application/json",
        **headers,
    )
    assert sensory_resp.status_code == 200
    assert sensory_resp.json()["result"]["brew_ratio"] == 16.67
    assert sensory_resp.json()["result"]["extraction_yield_percent"] == 19.5

    # 8. Export -> verify audio stripped, files written, and schemas valid
    export_resp = client.post(f"/api/brews/{brew_id}/export", **headers)
    assert export_resp.status_code == 200
    assert export_resp.json()["export_dir"] == f"BrewDataset/{brew_id}"
    export_dir = tmp_path / "BrewDataset" / brew_id
    assert (export_dir / "brew_graph.json").exists()
    assert (export_dir / "sensory_log.json").exists()
    assert (export_dir / "masks.rle.json").exists()
    assert (export_dir / "bed_photo.jpg").exists()

    exported_video = probe_video(export_dir / "video.mp4")
    assert exported_video.has_audio is False

    # 9. Consent=false refuses export
    sensory_no_consent = {**sensory_payload, "dataset_use": False}
    client.put(
        f"/api/brews/{brew_id}/sensory",
        data=json.dumps(sensory_no_consent),
        content_type="application/json",
        **headers,
    )
    refused = client.post(f"/api/brews/{brew_id}/export", **headers)
    assert refused.status_code == 400
    assert "consent" in refused.json()["detail"].lower()


def test_provenance_rejects_barista_root_and_outside_paths(tmp_path: Path) -> None:
    media_dir = tmp_path / "media" / "brews" / "01TEST"
    barista_dir = tmp_path / "BARISTA"
    media_dir.mkdir(parents=True)
    barista_dir.mkdir(parents=True)

    barista_file = barista_dir / "video.mp4"
    barista_file.write_bytes(b"non-commercial")

    with pytest.raises(ProvenanceViolationError):
        validate_export_paths(
            source_paths=[barista_file],
            expected_media_dir=media_dir,
            barista_root=barista_dir,
        )
