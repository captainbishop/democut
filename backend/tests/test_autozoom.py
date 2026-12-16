from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.main import DATA_DIR, app
from app.models import ProjectEDL, SourceMedia, TranscriptWord, ZoomKeyframe
from app.services.autozoom import detect_auto_zoom, evaluate_camera


def _triangle(phase: float) -> float:
    p = phase % 1.0
    return 2.0 * p if p < 0.5 else 2.0 - 2.0 * p


def _make_zoom_video(path: Path, duration: float = 4.0, fps: int = 30) -> None:
    """Dark static background with a bright rectangle moving in the bottom-right quadrant."""
    width, height = 640, 360
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height)
    )
    assert writer.isOpened(), "OpenCV VideoWriter could not open mp4v output"

    rect_w, rect_h = 34, 24
    for index in range(int(duration * fps)):
        t = index / fps
        frame = np.full((height, width, 3), 12, dtype=np.uint8)
        if 0.6 <= t <= 3.2:
            center_x = (0.775 + 0.07 * (2.0 * _triangle(t / 1.8) - 1.0)) * width
            center_y = (0.775 + 0.07 * (2.0 * _triangle(t / 1.3) - 1.0)) * height
            x0 = int(round(center_x - rect_w / 2))
            y0 = int(round(center_y - rect_h / 2))
            cv2.rectangle(frame, (x0, y0), (x0 + rect_w, y0 + rect_h), (245, 245, 245), -1)
        writer.write(frame)
    writer.release()


def _make_static_video(path: Path, duration: float = 3.0, fps: int = 30) -> None:
    width, height = 640, 360
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height)
    )
    assert writer.isOpened()
    frame = np.full((height, width, 3), 24, dtype=np.uint8)
    for _ in range(int(duration * fps)):
        writer.write(frame)
    writer.release()


def _create_project(
    video_src: Path | None = None,
    *,
    duration: float = 4.0,
    has_audio: bool = False,
    with_wav: bool = False,
) -> tuple[str, Path]:
    project_id = f"test_{uuid.uuid4().hex[:10]}"
    proj_dir = DATA_DIR / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    if video_src is not None:
        shutil.copyfile(video_src, proj_dir / "normalized.mp4")
    if with_wav:
        (proj_dir / "audio.wav").write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
    edl = ProjectEDL(
        projectId=project_id,
        source=SourceMedia(
            filename="synthetic.mp4",
            width=640,
            height=360,
            fps=30.0,
            duration=duration,
            hasAudio=has_audio,
            mediaUrl=f"/media/{project_id}/normalized.mp4",
        ),
        status="ingested",
    )
    (proj_dir / "edl.json").write_text(edl.model_dump_json(indent=2), encoding="utf-8")
    return project_id, proj_dir


# ---------------------------------------------------------------------------
# detect_auto_zoom
# ---------------------------------------------------------------------------


def test_detect_auto_zoom_finds_localized_activity(tmp_path: Path) -> None:
    video = tmp_path / "zoom.mp4"
    _make_zoom_video(video)

    keyframes = detect_auto_zoom(video)

    assert len(keyframes) >= 1
    kf = keyframes[0]
    assert kf.id == "z_0"
    assert kf.targetX > 0.55
    assert kf.targetY > 0.55
    assert kf.scale > 1.2
    assert kf.scale <= 1.75
    assert kf.easeIn == 0.45
    assert kf.easeOut == 0.45
    assert kf.source == "auto"
    assert kf.enabled is True
    assert 0.0 <= kf.start < kf.end <= 4.0
    assert [k.id for k in keyframes] == [f"z_{i}" for i in range(len(keyframes))]


def test_detect_auto_zoom_returns_empty_for_static_video(tmp_path: Path) -> None:
    video = tmp_path / "static.mp4"
    _make_static_video(video)
    assert detect_auto_zoom(video) == []


def test_detect_auto_zoom_returns_empty_for_missing_or_invalid_video(tmp_path: Path) -> None:
    assert detect_auto_zoom(tmp_path / "missing.mp4") == []

    bogus = tmp_path / "bogus.mp4"
    bogus.write_bytes(b"not a video")
    assert detect_auto_zoom(bogus) == []


# ---------------------------------------------------------------------------
# evaluate_camera
# ---------------------------------------------------------------------------


def test_evaluate_camera_smoothstep_and_plateau() -> None:
    kf = ZoomKeyframe(
        id="z_0",
        start=2.0,
        end=4.0,
        targetX=0.65,
        targetY=0.60,
        scale=1.8,
        easeIn=0.5,
        easeOut=0.5,
        source="manual",
    )

    # Outside the active window (active starts at 2.0 - 0.5 = 1.5).
    assert evaluate_camera(1.0, [kf]) == (0.5, 0.5, 1.0)
    assert evaluate_camera(4.6, [kf]) == (0.5, 0.5, 1.0)

    # During ease-in at u = 0.5 -> smoothstep(0.5) = 0.5.
    cx, cy, scale = evaluate_camera(1.75, [kf])
    assert cx == pytest.approx(0.575)
    assert cy == pytest.approx(0.55)
    assert scale == pytest.approx(1.4)

    # During ease-in at u = 0.25 -> smoothstep = 3(0.0625) - 2(0.015625) = 0.15625.
    cx, cy, scale = evaluate_camera(1.625, [kf])
    w = 0.15625
    assert cx == pytest.approx(0.5 + 0.15 * w)
    assert cy == pytest.approx(0.5 + 0.10 * w)
    assert scale == pytest.approx(1.0 + 0.8 * w)

    # Plateau between start and end.
    cx, cy, scale = evaluate_camera(3.0, [kf])
    assert cx == pytest.approx(0.65)
    assert cy == pytest.approx(0.60)
    assert scale == pytest.approx(1.8)

    # During ease-out at u = 0.5 -> weight 0.5.
    cx, cy, scale = evaluate_camera(4.25, [kf])
    assert cx == pytest.approx(0.575)
    assert cy == pytest.approx(0.55)
    assert scale == pytest.approx(1.4)


def test_evaluate_camera_clamps_corners_to_viewport() -> None:
    kf = ZoomKeyframe(
        id="z_0",
        start=1.0,
        end=3.0,
        targetX=0.0,
        targetY=0.0,
        scale=2.0,
        easeIn=0.2,
        easeOut=0.2,
    )
    cx, cy, scale = evaluate_camera(2.0, [kf])
    assert (cx, cy, scale) == pytest.approx((0.25, 0.25, 2.0))

    # Top-right corner likewise stays framed.
    kf_tr = ZoomKeyframe(
        id="z_1",
        start=1.0,
        end=3.0,
        targetX=1.0,
        targetY=0.0,
        scale=2.0,
        easeIn=0.2,
        easeOut=0.2,
    )
    cx, cy, _ = evaluate_camera(2.0, [kf_tr])
    assert (cx, cy) == pytest.approx((0.75, 0.25))


def test_evaluate_camera_ignores_disabled_keyframes() -> None:
    kf = ZoomKeyframe(
        id="z_0",
        start=1.0,
        end=3.0,
        targetX=0.7,
        targetY=0.7,
        scale=1.6,
        enabled=False,
    )
    assert evaluate_camera(2.0, [kf]) == (0.5, 0.5, 1.0)
    assert evaluate_camera(2.0, []) == (0.5, 0.5, 1.0)


# ---------------------------------------------------------------------------
# POST /api/projects/{id}/analyze
# ---------------------------------------------------------------------------


def test_analyze_endpoint_skip_transcription(tmp_path: Path) -> None:
    video = tmp_path / "zoom.mp4"
    _make_zoom_video(video)
    project_id, proj_dir = _create_project(video)

    try:
        client = TestClient(app)
        resp = client.post(
            f"/api/projects/{project_id}/analyze",
            json={"skipTranscription": True},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["projectId"] == project_id
        assert body["status"] == "ready"
        assert body["errorMessage"] is None
        assert len(body["zoomKeyframes"]) >= 1
        assert body["zoomKeyframes"][0]["source"] == "auto"
        assert body["zoomKeyframes"][0]["targetX"] > 0.55
        assert body["zoomKeyframes"][0]["targetY"] > 0.55
        assert body["zoomKeyframes"][0]["scale"] > 1.2

        saved = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
        assert saved["status"] == "ready"
        assert len(saved["zoomKeyframes"]) >= 1
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def test_analyze_endpoint_with_mocked_transcription(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = tmp_path / "zoom.mp4"
    _make_zoom_video(video)
    project_id, proj_dir = _create_project(video, has_audio=True, with_wav=True)

    fake_words = [
        TranscriptWord(id="w_0", text="um", start=0.2, end=0.5, confidence=0.9),
        TranscriptWord(id="w_1", text="hello", start=0.7, end=1.0, confidence=0.95),
        TranscriptWord(id="w_2", text="world", start=1.1, end=1.4, confidence=0.95),
    ]
    calls: list[tuple[Path, str, bool]] = []

    def fake_transcribe(
        wav_path: Path,
        model_size: str = "base.en",
        use_fireworks: bool = False,
        fireworks_api_key: str | None = None,
    ) -> list[TranscriptWord]:
        calls.append((Path(wav_path), model_size, use_fireworks))
        return [word.model_copy() for word in fake_words]

    monkeypatch.setattr(main_module, "transcribe_audio", fake_transcribe)

    try:
        client = TestClient(app)
        resp = client.post(
            f"/api/projects/{project_id}/analyze",
            json={
                "modelSize": "tiny.en",
                "silenceThreshold": 0.5,
                "useFireworks": False,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ready"
        assert len(calls) == 1
        assert calls[0][0] == proj_dir / "audio.wav"
        assert calls[0][1] == "tiny.en"
        assert calls[0][2] is False

        assert [w["text"] for w in body["words"]] == ["um", "hello", "world"]
        filler = next(w for w in body["words"] if w["text"] == "um")
        assert filler["kind"] == "filler"
        assert filler["cut"] is True
        assert any(c["reason"] == "filler" for c in body["cuts"])
        assert len(body["zoomKeyframes"]) >= 1
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def test_analyze_endpoint_records_error_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, proj_dir = _create_project(None)

    def boom(*_args: object, **_kwargs: object) -> list[ZoomKeyframe]:
        raise RuntimeError("zoom detector exploded")

    monkeypatch.setattr(main_module, "detect_auto_zoom", boom)

    try:
        client = TestClient(app)
        resp = client.post(
            f"/api/projects/{project_id}/analyze",
            json={"skipTranscription": True},
        )
        assert resp.status_code == 500
        saved = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
        assert saved["status"] == "error"
        assert "zoom detector exploded" in saved["errorMessage"]
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)
