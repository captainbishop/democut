from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.ffmpeg_utils import (
    compute_waveform_peaks,
    extract_mono_wav,
    normalize_to_cfr,
    probe_video,
    resolve_ffmpeg,
)


def _create_synthetic_video(target: Path, duration: float = 2.0) -> None:
    ffmpeg = resolve_ffmpeg()
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={duration}:size=640x360:rate=25",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(target),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def test_health_endpoint() -> None:
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["ffmpeg"] is not None
    assert isinstance(body["fireworksConfigured"], bool)
    assert body["nexusModel"]


def test_health_fireworks_config_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(app)
    monkeypatch.setenv("FIREWORKS_API_KEY", "test-key")
    monkeypatch.setenv("FIREWORKS_DIRECTOR_MODEL", "accounts/fireworks/models/deepseek-v3p1")
    configured = client.get("/api/health").json()
    assert configured["fireworksConfigured"] is True
    assert configured["nexusModel"] == "accounts/fireworks/models/deepseek-v3p1"

    monkeypatch.delenv("FIREWORKS_API_KEY")
    monkeypatch.delenv("FIREWORKS_DIRECTOR_MODEL")
    plain = client.get("/api/health").json()
    assert plain["fireworksConfigured"] is False
    assert plain["nexusModel"] == "auto"


def test_cfr_normalize_and_waveform(tmp_path: Path) -> None:
    raw = tmp_path / "raw.mp4"
    norm = tmp_path / "norm.mp4"
    wav = tmp_path / "audio.wav"
    _create_synthetic_video(raw, duration=2.0)

    probe = normalize_to_cfr(raw, norm, target_fps=30)
    assert probe.width == 640
    assert probe.height == 360
    assert abs(probe.fps - 30.0) < 0.5
    assert probe.has_audio is True
    assert 1.8 <= probe.duration <= 2.2

    assert extract_mono_wav(norm, wav) is True
    peaks = compute_waveform_peaks(wav, samples_per_second=20)
    assert len(peaks) >= 35
    assert max(peaks) > 0.05


def test_upload_endpoint_end_to_end(tmp_path: Path) -> None:
    import shutil
    from app.main import DATA_DIR

    raw = tmp_path / "sample.mp4"
    _create_synthetic_video(raw, duration=1.5)

    client = TestClient(app)
    with raw.open("rb") as fh:
        resp = client.post("/api/projects/upload", files={"file": ("sample.mp4", fh, "video/mp4")})
    assert resp.status_code == 200
    edl = resp.json()
    project_id = edl["projectId"]
    try:
        assert edl["status"] == "ingested"
        assert edl["source"]["hasAudio"] is True
        assert len(edl["waveform"]["peaks"]) >= 25

        fetch = client.get(f"/api/projects/{project_id}/edl")
        assert fetch.status_code == 200
        assert fetch.json()["projectId"] == project_id
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_list_and_delete_projects(tmp_path: Path) -> None:
    import shutil
    from app.main import DATA_DIR

    raw = tmp_path / "shelf.mp4"
    _create_synthetic_video(raw, duration=1.5)

    client = TestClient(app)
    with raw.open("rb") as fh:
        resp = client.post(
            "/api/projects/upload", files={"file": ("shelf.mp4", fh, "video/mp4")}
        )
    assert resp.status_code == 200
    project_id = resp.json()["projectId"]

    try:
        listed = client.get("/api/projects")
        assert listed.status_code == 200
        projects = listed.json()
        assert isinstance(projects, list)
        match = next((p for p in projects if p["projectId"] == project_id), None)
        assert match is not None
        assert match["filename"] == "shelf.mp4"
        assert match["duration"] > 0
        assert match["editedDuration"] > 0
        assert match["cutCount"] == 0
        assert match["zoomCount"] == 0
        assert match["status"] == "ingested"
        assert match["updatedAt"] > 0

        deleted = client.delete(f"/api/projects/{project_id}")
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": project_id}
        assert not (DATA_DIR / project_id).exists()

        missing = client.delete(f"/api/projects/{project_id}")
        assert missing.status_code == 404
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)
