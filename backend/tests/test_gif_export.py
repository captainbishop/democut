from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import cv2
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import app.main as main_module
from app.main import DATA_DIR, app
from app.models import ProjectEDL
from app.services import renderer
from app.services.analyzer import PlaybackSpan
from app.services.renderer import (
    GIF_MAX_DURATION_SEC,
    ExportNotPossible,
    _allocate_frames,
    plan_export,
    render_project,
)

GIF_FPS = 12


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


def _edited_duration(edl: ProjectEDL) -> float:
    return sum(
        (span.end - span.start) / span.speed
        for span in plan_export(edl, "preview-gif")
    )


def _read_gif(path: Path) -> dict:
    with Image.open(path) as gif:
        delays = []
        for index in range(gif.n_frames):
            gif.seek(index)
            delays.append(gif.info.get("duration", 0))
        return {
            "format": gif.format,
            "size": gif.size,
            "frames": gif.n_frames,
            "animated": gif.is_animated,
            "loop": gif.info.get("loop"),
            "duration": sum(delays) / 1000.0,
        }


@pytest.fixture()
def sample_project():
    client = TestClient(app)
    resp = client.post("/api/projects/sample")
    assert resp.status_code == 200
    edl = resp.json()
    proj_dir = DATA_DIR / edl["projectId"]
    try:
        yield client, edl, proj_dir
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def test_gif_export_is_a_looping_animation_of_the_edit(sample_project) -> None:
    client, edl, proj_dir = sample_project
    project_id = edl["projectId"]
    expected = _edited_duration(ProjectEDL.model_validate(edl))
    assert expected < float(edl["source"]["duration"]) - 1.0

    start = client.post(
        f"/api/projects/{project_id}/export", json={"preset": "preview-gif"}
    )
    assert start.status_code == 200
    status = _wait_for_export(client, start.json()["jobId"])
    assert status["status"] == "completed", status.get("error")
    assert status["preset"] == "preview-gif"
    assert status["progress"] == 1.0
    assert status["error"] is None

    output_path = proj_dir / f"export_{status['jobId']}.gif"
    assert status["outputUrl"] == f"/media/{project_id}/{output_path.name}"
    assert status["fileSizeBytes"] == output_path.stat().st_size

    gif = _read_gif(output_path)
    assert gif["format"] == "GIF"
    assert gif["animated"] is True
    assert gif["loop"] == 0
    assert gif["size"] == (960, 540)
    assert abs(gif["frames"] - expected * GIF_FPS) <= 1
    assert gif["duration"] == pytest.approx(expected, abs=0.15)
    # Under 1.5 MB for the eight-second sample.
    assert status["fileSizeBytes"] < 1_500_000

    served = client.get(status["outputUrl"])
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/gif"
    assert served.content[:6] == b"GIF89a"

    # The lossless frames file and palette are removed after the encode.
    assert not list(proj_dir.glob("gif-*"))


@pytest.mark.parametrize(
    "ratio,expected_size",
    [("1:1", (540, 540)), ("9:16", (540, 960)), ("16:10", (960, 600))],
)
def test_gif_frame_size_follows_the_aspect_ratio(
    sample_project, tmp_path: Path, ratio: str, expected_size: tuple[int, int]
) -> None:
    _, edl_json, proj_dir = sample_project
    edl = ProjectEDL.model_validate(edl_json)
    edl.style.aspectRatio = ratio
    output_path = tmp_path / "out.gif"
    render_project(proj_dir, edl, output_path, preset="preview-gif")
    gif = _read_gif(output_path)
    assert gif["size"] == expected_size
    assert gif["loop"] == 0
    assert gif["duration"] == pytest.approx(_edited_duration(edl), abs=0.15)


def test_gif_keeps_fast_forwarded_pauses_at_their_shortened_length(
    sample_project, tmp_path: Path
) -> None:
    _, edl_json, proj_dir = sample_project
    edl = ProjectEDL.model_validate(edl_json)
    cut_duration = _edited_duration(edl)
    edl.style.silenceMode = "speedup"
    expected = _edited_duration(edl)
    assert cut_duration + 0.5 < expected < edl.source.duration

    output_path = tmp_path / "out.gif"
    render_project(proj_dir, edl, output_path, preset="preview-gif")
    assert _read_gif(output_path)["duration"] == pytest.approx(expected, abs=0.15)


def test_frame_counts_do_not_drift_across_many_cuts() -> None:
    # 0.13s is 1.56 frames at 12fps. Rounded span by span, 200 of them come
    # out as 400 frames, 33.3s of GIF for a 26s edit.
    spans = [
        PlaybackSpan(start=index * 1.0, end=index * 1.0 + 0.13, speed=1.0, muted=False)
        for index in range(200)
    ]
    counts = _allocate_frames(spans, GIF_FPS)
    assert sum(counts) == round(200 * 0.13 * GIF_FPS)
    assert min(counts) >= 0

    sped_up = [PlaybackSpan(start=0.0, end=10.0, speed=2.5, muted=True)]
    assert _allocate_frames(sped_up, GIF_FPS) == [48]

    tiny = [PlaybackSpan(start=0.0, end=0.01, speed=1.0, muted=False)]
    assert _allocate_frames(tiny, GIF_FPS) == [1]


def test_gif_render_does_not_seek_for_every_frame(
    sample_project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, edl_json, proj_dir = sample_project
    edl = ProjectEDL.model_validate(edl_json)
    seeks: list[float] = []
    real_capture = cv2.VideoCapture

    class CountingCapture:
        def __init__(self, *args, **kwargs) -> None:
            self._cap = real_capture(*args, **kwargs)

        def set(self, prop, value):
            if prop == cv2.CAP_PROP_POS_FRAMES:
                seeks.append(value)
            return self._cap.set(prop, value)

        def __getattr__(self, name):
            return getattr(self._cap, name)

    monkeypatch.setattr(renderer.cv2, "VideoCapture", CountingCapture)
    render_project(proj_dir, edl, tmp_path / "out.gif", preset="preview-gif")
    # 12fps output steps over source frames. Only a jump across a cut may seek.
    assert len(seeks) <= len(plan_export(edl, "preview-gif"))


def test_gif_palette_and_encode_run_as_separate_ffmpeg_passes(
    sample_project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, edl_json, proj_dir = sample_project
    edl = ProjectEDL.model_validate(edl_json)
    commands: list[list[str]] = []
    real_popen = subprocess.Popen

    class RecordingPopen(real_popen):
        def __init__(self, args, *rest, **kwargs) -> None:
            commands.append([str(arg) for arg in args])
            super().__init__(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", RecordingPopen)
    render_project(proj_dir, edl, tmp_path / "out.gif", preset="preview-gif")

    # One FFmpeg run that both builds and applies the palette has to buffer
    # every frame in memory, which is gigabytes for a long edit.
    joined = [" ".join(command) for command in commands]
    assert any("palettegen" in command for command in joined)
    assert any("paletteuse" in command for command in joined)
    assert not any(
        "palettegen" in command and "paletteuse" in command for command in joined
    )


def test_gif_longer_than_the_limit_is_refused_with_a_reason(sample_project) -> None:
    client, edl_json, _ = sample_project
    project_id = edl_json["projectId"]
    edl_json["source"]["duration"] = GIF_MAX_DURATION_SEC + 20.0
    edl_json["cuts"] = []
    saved = client.put(f"/api/projects/{project_id}/edl", json=edl_json)
    assert saved.status_code == 200, saved.text

    edl = ProjectEDL.model_validate(saved.json())
    with pytest.raises(ExportNotPossible, match="3:20"):
        plan_export(edl, "preview-gif")
    assert plan_export(edl, "studio-1080p")

    resp = client.post(
        f"/api/projects/{project_id}/export", json={"preset": "preview-gif"}
    )
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == "export_not_possible"
    assert "3:00" in body["detail"]
    assert "MP4" in body["hint"]


def test_gif_at_the_limit_is_allowed(sample_project) -> None:
    _, edl_json, _ = sample_project
    edl = ProjectEDL.model_validate(edl_json)
    edl.source.duration = GIF_MAX_DURATION_SEC + 0.4
    edl.cuts = []
    assert plan_export(edl, "preview-gif")


def test_export_with_everything_cut_is_refused_before_a_job_starts(
    sample_project,
) -> None:
    client, edl_json, _ = sample_project
    project_id = edl_json["projectId"]
    edl_json["cuts"] = [
        {
            **edl_json["cuts"][0],
            "start": 0.0,
            "end": edl_json["source"]["duration"],
            "reason": "manual",
            "enabled": True,
        }
    ]
    saved = client.put(f"/api/projects/{project_id}/edl", json=edl_json)
    assert saved.status_code == 200, saved.text

    resp = client.post(
        f"/api/projects/{project_id}/export", json={"preset": "preview-gif"}
    )
    assert resp.status_code == 400
    assert "All content is cut" in resp.json()["detail"]


def test_failed_gif_export_does_not_suggest_a_larger_preset(
    sample_project, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, edl_json, _ = sample_project

    def broken_render(*args, **kwargs):
        raise RuntimeError("FFmpeg GIF encode failed (1): out of memory")

    monkeypatch.setattr(main_module, "render_project", broken_render)
    start = client.post(
        f"/api/projects/{edl_json['projectId']}/export",
        json={"preset": "preview-gif"},
    )
    assert start.status_code == 200
    status = _wait_for_export(client, start.json()["jobId"])
    assert status["status"] == "failed"
    assert status["error"] == status["message"]
    assert "GIF" in status["error"]
    assert "MP4" in status["error"]
    assert "720p" not in status["error"]
    assert "FFmpeg" not in status["error"]
