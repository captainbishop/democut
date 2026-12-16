from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
from app.models import (
    CutSegment,
    ProjectEDL,
    SourceMedia,
)
from app.services.ffmpeg_utils import probe_video
from app.services.renderer import render_project


def test_sample_project_end_to_end() -> None:
    client = TestClient(app)
    resp = client.post("/api/projects/sample")
    assert resp.status_code == 200
    edl = resp.json()
    project_id = edl["projectId"]
    try:
        assert edl["status"] == "ready"
        assert edl["source"]["hasAudio"] is True
        assert edl["source"]["duration"] > 10.0

        words = edl["words"]
        assert len(words) > 10
        kinds = {word["kind"] for word in words}
        assert "filler" in kinds
        assert "retake" in kinds
        assert any(word["cut"] for word in words)

        cut_reasons = {cut["reason"] for cut in edl["cuts"]}
        assert {"silence", "filler", "retake"}.issubset(cut_reasons)

        keyframes = edl["zoomKeyframes"]
        assert len(keyframes) >= 1
        assert all(kf["source"] == "auto" for kf in keyframes)

        peaks = edl["waveform"]["peaks"]
        assert len(peaks) > 50
        assert max(peaks) > 0.05
        # The 1.6s silence pause should be visible as quiet waveform buckets.
        assert min(peaks[90:115]) < 0.05

        saved = DATA_DIR / project_id / "edl.json"
        assert saved.is_file()
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_export_endpoint_renders_cut_video() -> None:
    client = TestClient(app)
    sample_resp = client.post("/api/projects/sample")
    assert sample_resp.status_code == 200
    edl = sample_resp.json()
    project_id = edl["projectId"]
    proj_dir = DATA_DIR / project_id
    try:
        raw_duration = float(edl["source"]["duration"])

        start_resp = client.post(f"/api/projects/{project_id}/export")
        assert start_resp.status_code == 200
        job = start_resp.json()
        job_id = job["jobId"]
        assert job["status"] in {"queued", "rendering", "completed"}

        deadline = time.time() + 120.0
        status = job
        while time.time() < deadline:
            poll = client.get(f"/api/exports/{job_id}")
            assert poll.status_code == 200
            status = poll.json()
            if status["status"] in {"completed", "failed"}:
                break
            time.sleep(0.2)

        assert status["status"] == "completed", status.get("error") or status.get("message")
        assert status["progress"] == pytest.approx(1.0)
        assert status["outputUrl"] == f"/media/{project_id}/export_{job_id}.mp4"

        output_path = proj_dir / f"export_{job_id}.mp4"
        assert output_path.is_file()
        assert output_path.stat().st_size > 10_000

        probe = probe_video(output_path)
        assert (probe.width, probe.height) == (1920, 1080)
        assert probe.has_audio is True
        assert probe.duration < raw_duration - 1.0
        assert probe.duration > 3.0

        unknown = client.get("/api/exports/does-not-exist")
        assert unknown.status_code == 404
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def _wait_for_export(client: TestClient, job_id: str) -> dict:
    deadline = time.time() + 120.0
    status: dict = {}
    while time.time() < deadline:
        poll = client.get(f"/api/exports/{job_id}")
        assert poll.status_code == 200
        status = poll.json()
        if status["status"] in {"completed", "failed"}:
            return status
        time.sleep(0.2)
    return status


def test_export_social_720p_preset() -> None:
    client = TestClient(app)
    sample_resp = client.post("/api/projects/sample")
    assert sample_resp.status_code == 200
    project_id = sample_resp.json()["projectId"]
    proj_dir = DATA_DIR / project_id
    try:
        start_resp = client.post(
            f"/api/projects/{project_id}/export", json={"preset": "social-720p"}
        )
        assert start_resp.status_code == 200
        job = start_resp.json()
        assert job["preset"] == "social-720p"

        status = _wait_for_export(client, job["jobId"])
        assert status["status"] == "completed", status.get("error") or status.get("message")
        assert status["preset"] == "social-720p"
        assert status["outputUrl"] == f"/media/{project_id}/export_{job['jobId']}.mp4"
        assert status["fileSizeBytes"] is not None
        assert status["fileSizeBytes"] > 0

        output_path = proj_dir / f"export_{job['jobId']}.mp4"
        assert output_path.is_file()
        probe = probe_video(output_path)
        assert (probe.width, probe.height) == (1280, 720)
        assert probe.has_audio is True
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def test_export_preview_gif_preset() -> None:
    client = TestClient(app)
    sample_resp = client.post("/api/projects/sample")
    assert sample_resp.status_code == 200
    project_id = sample_resp.json()["projectId"]
    proj_dir = DATA_DIR / project_id
    try:
        start_resp = client.post(
            f"/api/projects/{project_id}/export", json={"preset": "preview-gif"}
        )
        assert start_resp.status_code == 200
        job = start_resp.json()
        assert job["preset"] == "preview-gif"

        status = _wait_for_export(client, job["jobId"])
        assert status["status"] == "completed", status.get("error") or status.get("message")
        assert status["preset"] == "preview-gif"
        assert status["outputUrl"] is not None
        assert status["outputUrl"].endswith(".gif")
        assert status["fileSizeBytes"] is not None
        assert status["fileSizeBytes"] > 0

        output_path = proj_dir / f"export_{job['jobId']}.gif"
        assert output_path.is_file()
        assert output_path.read_bytes()[:6] == b"GIF89a"
        assert output_path.stat().st_size > 0
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def test_render_project_raises_when_all_content_is_cut(tmp_path: Path) -> None:
    edl = ProjectEDL(
        projectId="all_cut",
        source=SourceMedia(
            filename="synthetic.mp4",
            width=1280,
            height=720,
            fps=30.0,
            duration=5.0,
            hasAudio=False,
            mediaUrl="/media/all_cut/normalized.mp4",
        ),
        cuts=[
            CutSegment(
                id="cut_0",
                start=0.0,
                end=5.0,
                reason="manual",
                enabled=True,
            )
        ],
        status="ready",
    )
    output_path = tmp_path / "out.mp4"
    with pytest.raises(ValueError, match="All content is cut"):
        render_project(tmp_path, edl, output_path)
    assert not output_path.exists()
