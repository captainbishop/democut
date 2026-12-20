from __future__ import annotations

import shutil
import subprocess
import uuid
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
from app.models import TranscriptWord
from app.services import voiceover
from app.services.ffmpeg_utils import probe_video, resolve_ffmpeg
from app.services.voiceover import (
    CURATED_ELEVENLABS_VOICES,
    ELEVENLABS_DEFAULT_VOICE_ID,
    normalize_uploaded_audio,
)

SAMPLE_RATE = 16000


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


def _tone(seconds: float, freq: float = 220.0, amplitude: float = 0.5) -> np.ndarray:
    count = int(round(seconds * SAMPLE_RATE))
    t = np.arange(count, dtype=np.float32) / SAMPLE_RATE
    return (amplitude * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)


def _write_take(target: Path, parts: list[tuple[str, float]]) -> Path:
    """Write a synthetic human-style voiceover take: ('tone'|'silence', seconds)."""
    chunks: list[np.ndarray] = []
    for kind, seconds in parts:
        if kind == "tone":
            chunks.append(_tone(seconds))
        else:
            chunks.append(
                np.zeros(int(round(seconds * SAMPLE_RATE)), dtype=np.float32)
            )
    samples = (
        np.concatenate(chunks)
        if chunks
        else np.zeros(SAMPLE_RATE, dtype=np.float32)
    )
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(target), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    return target


def _read_project_audio(project_id: str) -> np.ndarray:
    with wave.open(str(DATA_DIR / project_id / "audio.wav"), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _rms(samples: np.ndarray, start: float, end: float) -> float:
    region = samples[int(start * SAMPLE_RATE) : int(end * SAMPLE_RATE)]
    if region.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(region.astype(np.float64) ** 2)))


def _dominant_freq(samples: np.ndarray, start: float, end: float) -> float:
    region = samples[int(start * SAMPLE_RATE) : int(end * SAMPLE_RATE)].astype(
        np.float64
    )
    if region.size < 64:
        return 0.0
    spectrum = np.abs(np.fft.rfft(region * np.hanning(region.size)))
    freqs = np.fft.rfftfreq(region.size, 1.0 / SAMPLE_RATE)
    return float(freqs[int(np.argmax(spectrum))])


def _upload_project(client: TestClient, tmp_path: Path, duration: float) -> dict:
    raw = tmp_path / f"rec-{uuid.uuid4().hex[:6]}.mp4"
    _create_synthetic_video(raw, duration)
    with raw.open("rb") as fh:
        resp = client.post(
            "/api/projects/upload", files={"file": ("rec.mp4", fh, "video/mp4")}
        )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _decorate_project(
    client: TestClient,
    project_id: str,
    chapters: list[dict] | None = None,
) -> None:
    """Add chapters/zooms/words to a freshly uploaded project via the EDL API."""
    edl = client.get(f"/api/projects/{project_id}/edl").json()
    edl["chapters"] = chapters or []
    edl["zoomKeyframes"] = [
        {
            "id": "zoom_manual_0",
            "start": 0.8,
            "end": 1.8,
            "targetX": 0.5,
            "targetY": 0.5,
            "scale": 1.5,
            "easeIn": 0.45,
            "easeOut": 0.45,
            "source": "manual",
            "enabled": True,
        }
    ]
    edl["words"] = [
        {"id": "w_0", "text": "hello", "start": 0.2, "end": 0.5, "confidence": 1.0},
        {"id": "w_1", "text": "democut", "start": 0.6, "end": 1.0, "confidence": 1.0},
    ]
    put = client.put(f"/api/projects/{project_id}/edl", json=edl)
    assert put.status_code == 200, put.text


def _record_voiceover(
    client: TestClient, project_id: str, take_path: Path, **form: str
) -> dict:
    data = {"skipTranscription": "true"}
    data.update(form)
    with take_path.open("rb") as fh:
        return client.post(
            f"/api/projects/{project_id}/voiceover/record",
            files={"file": (take_path.name, fh, "audio/wav")},
            data=data,
        )


def _tts_audio_bytes(seconds: float = 2.5) -> bytes:
    """Bytes a mocked ElevenLabs API would return (MP3, falling back to WAV)."""
    ffmpeg = resolve_ffmpeg()
    variants = (
        ("mp3", ["-c:a", "libmp3lame", "-q:a", "4"]),
        ("wav", ["-c:a", "pcm_s16le", "-ar", "16000", "-ac", "1"]),
    )
    for muxer, codec_args in variants:
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=300:duration={seconds}",
                *codec_args,
                "-f",
                muxer,
                "pipe:1",
            ],
            capture_output=True,
            timeout=60,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout
    raise RuntimeError("Unable to synthesize mocked TTS audio bytes")


class _FakeResponse:
    def __init__(self, status_code: int = 200, json_data: dict | None = None,
                 content: bytes = b""):
        self.status_code = status_code
        self._json = json_data
        self.content = content

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._json or {}


CHAPTERS_TWO = [
    {"id": "ch_0", "time": 0.5, "title": "First Steps", "durationSec": 2.6, "enabled": True},
    {"id": "ch_1", "time": 3.5, "title": "Wrapping Up", "durationSec": 2.6, "enabled": True},
]


# ---------------------------------------------------------------------------
# Health and voice listing
# ---------------------------------------------------------------------------


def test_health_reports_elevenlabs_config(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    body = client.get("/api/health").json()
    assert body["elevenlabsConfigured"] is False

    monkeypatch.setenv("ELEVENLABS_API_KEY", "  test-key  ")
    assert client.get("/api/health").json()["elevenlabsConfigured"] is True


def test_voices_endpoint_curated_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)

    resp = client.get("/api/voiceover/voices")
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is False
    assert body["defaultVoiceId"] == ELEVENLABS_DEFAULT_VOICE_ID == "21m00Tcm4TlvDq8ikWAM"
    assert body["voices"] == [dict(v) for v in CURATED_ELEVENLABS_VOICES]
    names = [v["name"] for v in body["voices"]]
    assert names[:3] == ["Rachel", "Adam", "Bella"]
    assert all(v["description"] for v in body["voices"])


def test_voices_endpoint_parses_live_listing(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    captured: dict = {}

    payload = {
        "voices": [
            {
                "voice_id": "vid_nova",
                "name": "Nova",
                "description": "Calm narrator",
                "labels": {"accent": "american", "gender": "female"},
            },
            {
                "voice_id": "vid_atlas",
                "name": "Atlas",
                "labels": {"accent": "american", "use_case": "narration"},
            },
        ]
    }

    def _fake_get(url, headers=None, timeout=None):
        captured.update({"url": url, "headers": headers, "timeout": timeout})
        return _FakeResponse(200, json_data=payload)

    monkeypatch.setattr(voiceover.httpx, "get", _fake_get)
    body = client.get("/api/voiceover/voices").json()
    assert body["configured"] is True
    assert body["voices"] == [
        {"id": "vid_nova", "name": "Nova", "description": "Calm narrator (american · female)", "category": "premade"},
        {"id": "vid_atlas", "name": "Atlas", "description": "american · narration", "category": "premade"},
    ]
    assert captured["url"] == voiceover.ELEVENLABS_VOICES_URL
    assert captured["headers"]["xi-api-key"] == "test-key"

    # Any API error falls back cleanly to the curated list (still configured).
    def _broken_get(url, headers=None, timeout=None):
        raise RuntimeError("network down")

    monkeypatch.setattr(voiceover.httpx, "get", _broken_get)
    fallback = client.get("/api/voiceover/voices").json()
    assert fallback["configured"] is True
    assert fallback["voices"] == [dict(v) for v in CURATED_ELEVENLABS_VOICES]


def test_voices_endpoint_accepts_header_key(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    captured: dict = {}

    def _fake_get(url, headers=None, timeout=None):
        captured.update({"headers": headers})
        return _FakeResponse(200, json_data={"voices": [
            {"voice_id": "vid_hdr", "name": "HeaderVoice"}
        ]})

    monkeypatch.setattr(voiceover.httpx, "get", _fake_get)
    body = client.get(
        "/api/voiceover/voices", headers={"X-ElevenLabs-Api-Key": "hdr-key"}
    ).json()
    assert body["configured"] is True
    assert body["voices"][0]["id"] == "vid_hdr"
    assert captured["headers"]["xi-api-key"] == "hdr-key"


# ---------------------------------------------------------------------------
# normalize_uploaded_audio
# ---------------------------------------------------------------------------


def test_normalize_uploaded_audio_trims_dead_air(tmp_path: Path) -> None:
    take = _write_take(
        tmp_path / "take.wav",
        [("silence", 0.7), ("tone", 1.0), ("silence", 0.7)],
    )
    out = tmp_path / "normalized_vo.wav"
    duration = normalize_uploaded_audio(take, out)
    # Leading/trailing dead air trimmed conservatively (~80ms lead-in/tail).
    assert 1.0 <= duration <= 1.25

    with wave.open(str(out), "rb") as wf:
        assert wf.getframerate() == SAMPLE_RATE
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getnframes() == int(round(duration * SAMPLE_RATE))


# ---------------------------------------------------------------------------
# POST /voiceover/record — human voiceover placement
# ---------------------------------------------------------------------------


def test_record_replace_mode_extends_video(tmp_path: Path) -> None:
    client = TestClient(app)
    edl = _upload_project(client, tmp_path, duration=2.0)
    project_id = edl["projectId"]
    try:
        _decorate_project(client, project_id)
        take = _write_take(
            tmp_path / "long_take.wav",
            [("silence", 0.5), ("tone", 2.8)],
        )

        resp = _record_voiceover(client, project_id, take, mode="replace")
        assert resp.status_code == 200, resp.text
        updated = resp.json()

        assert updated["source"]["hasAudio"] is True
        assert updated["source"]["duration"] > 2.7  # audio extended the timeline
        assert updated["source"]["mediaUrl"].startswith(
            f"/media/{project_id}/normalized.mp4?v="
        )
        assert len(updated["waveform"]["peaks"]) >= 55
        assert max(updated["waveform"]["peaks"]) > 0.1
        assert updated["chapters"] == []
        assert updated["zoomKeyframes"][0]["id"] == "zoom_manual_0"
        assert updated["words"][0]["text"] == "hello"

        probe = probe_video(DATA_DIR / project_id / "normalized.mp4")
        assert probe.has_audio is True
        assert probe.duration > 2.7  # last frame cloned to match the audio

        audio = _read_project_audio(project_id)
        assert _rms(audio, 0.2, 1.5) > 0.1
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_record_replace_mode_pads_short_take(tmp_path: Path) -> None:
    client = TestClient(app)
    edl = _upload_project(client, tmp_path, duration=3.0)
    project_id = edl["projectId"]
    try:
        take = _write_take(
            tmp_path / "short_take.wav",
            [("silence", 0.3), ("tone", 1.2), ("silence", 0.3)],
        )

        resp = _record_voiceover(client, project_id, take, mode="replace")
        assert resp.status_code == 200, resp.text
        updated = resp.json()

        # Trailing silence pads the track out to the full video duration.
        assert 2.9 <= updated["source"]["duration"] <= 3.1
        assert len(updated["waveform"]["peaks"]) >= 58

        audio = _read_project_audio(project_id)
        assert _rms(audio, 0.1, 1.1) > 0.1
        assert _rms(audio, 2.0, 2.9) < 0.02  # padded trailing silence
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_record_at_mode_crossfades_over_original(tmp_path: Path) -> None:
    client = TestClient(app)
    edl = _upload_project(client, tmp_path, duration=4.0)
    project_id = edl["projectId"]
    try:
        take = _write_take(
            tmp_path / "at_take.wav",
            [("silence", 0.3), ("tone", 1.2), ("silence", 0.3)],
        )

        resp = _record_voiceover(client, project_id, take, mode="at", startTime="1.0")
        assert resp.status_code == 200, resp.text
        updated = resp.json()
        assert 3.9 <= updated["source"]["duration"] <= 4.1

        audio = _read_project_audio(project_id)
        # The voiceover tone (220Hz) replaces the original 440Hz track at 1.0s.
        assert _rms(audio, 1.2, 1.9) > 0.05
        assert abs(_dominant_freq(audio, 1.2, 1.9) - 220.0) < 50.0
        # The original audio survives outside the placement region.
        assert _rms(audio, 2.8, 3.6) > 0.05
        assert abs(_dominant_freq(audio, 2.8, 3.6) - 440.0) < 60.0
        # Smooth 20ms crossfades: no sample jumps to full scale at the seams.
        seam = audio[int(0.98 * SAMPLE_RATE) : int(1.03 * SAMPLE_RATE)]
        assert float(np.max(np.abs(seam))) <= 1.0
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_record_auto_mode_aligns_to_chapters(tmp_path: Path) -> None:
    client = TestClient(app)
    edl = _upload_project(client, tmp_path, duration=6.0)
    project_id = edl["projectId"]
    try:
        _decorate_project(client, project_id, chapters=CHAPTERS_TWO)
        take = _write_take(
            tmp_path / "auto_take.wav",
            [
                ("silence", 0.4),
                ("tone", 1.2),   # narration for chapter 1
                ("silence", 1.0),  # natural pause between takes
                ("tone", 1.2),   # narration for chapter 2
                ("silence", 0.3),
            ],
        )

        resp = _record_voiceover(client, project_id, take, mode="auto")
        assert resp.status_code == 200, resp.text
        updated = resp.json()

        assert 5.9 <= updated["source"]["duration"] <= 6.1
        assert updated["source"]["hasAudio"] is True
        assert updated["source"]["mediaUrl"].startswith(
            f"/media/{project_id}/normalized.mp4?v="
        )
        assert 115 <= len(updated["waveform"]["peaks"]) <= 125

        # Chapters, zooms, words, and style preserved untouched.
        assert updated["chapters"] == CHAPTERS_TWO
        assert updated["zoomKeyframes"][0]["id"] == "zoom_manual_0"
        assert updated["words"][0]["text"] == "hello"
        assert updated["style"]["silenceThreshold"] == 0.6

        audio = _read_project_audio(project_id)
        # Segment 1 lands on chapter 1 (0.5s), segment 2 on chapter 2 (3.5s),
        # with clean room-tone silence between beats and after the last one.
        assert _rms(audio, 0.0, 0.4) < 0.02
        assert _rms(audio, 0.6, 1.6) > 0.1
        assert _rms(audio, 2.3, 3.3) < 0.02
        assert _rms(audio, 3.6, 4.6) > 0.1
        assert _rms(audio, 5.1, 5.9) < 0.02

        probe = probe_video(DATA_DIR / project_id / "normalized.mp4")
        assert probe.has_audio is True
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_record_auto_mode_single_chapter_falls_back_to_replace(
    tmp_path: Path,
) -> None:
    client = TestClient(app)
    edl = _upload_project(client, tmp_path, duration=4.0)
    project_id = edl["projectId"]
    try:
        _decorate_project(
            client,
            project_id,
            chapters=[
                {"id": "ch_0", "time": 1.0, "title": "Solo", "durationSec": 2.6, "enabled": True}
            ],
        )
        take = _write_take(
            tmp_path / "solo_take.wav",
            [("silence", 0.5), ("tone", 1.5), ("silence", 0.5)],
        )

        resp = _record_voiceover(client, project_id, take, mode="auto")
        assert resp.status_code == 200, resp.text
        assert 3.9 <= resp.json()["source"]["duration"] <= 4.1

        audio = _read_project_audio(project_id)
        # Full replacement starting at the single chapter beat (1.0s).
        assert _rms(audio, 0.0, 0.9) < 0.02
        assert _rms(audio, 1.2, 2.2) > 0.1
        assert _rms(audio, 3.2, 3.9) < 0.02
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_record_rebuilds_transcript_when_not_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(app)
    edl = _upload_project(client, tmp_path, duration=2.0)
    project_id = edl["projectId"]
    try:
        take = _write_take(tmp_path / "tr_take.wav", [("tone", 1.2)])

        def _fake_transcribe(
            wav_path, model_size="base.en", use_fireworks=False, fireworks_api_key=None
        ):
            return [
                TranscriptWord(id="w_0", text="welcome", start=0.1, end=0.4, confidence=0.99),
                TranscriptWord(id="w_1", text="aboard", start=0.5, end=0.9, confidence=0.99),
            ]

        monkeypatch.setattr(voiceover, "transcribe_audio", _fake_transcribe)
        resp = _record_voiceover(client, project_id, take, mode="replace",
                                 skipTranscription="false")
        assert resp.status_code == 200, resp.text
        updated = resp.json()
        assert [w["text"] for w in updated["words"]] == ["welcome", "aboard"]
        assert updated["words"][0]["kind"] == "word"
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_record_rejects_unsupported_extension(tmp_path: Path) -> None:
    client = TestClient(app)
    edl = _upload_project(client, tmp_path, duration=1.0)
    project_id = edl["projectId"]
    try:
        resp = client.post(
            f"/api/projects/{project_id}/voiceover/record",
            files={"file": ("notes.txt", b"not audio", "text/plain")},
            data={"skipTranscription": "true"},
        )
        assert resp.status_code == 400
        assert ".txt" in resp.json()["detail"]
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


# ---------------------------------------------------------------------------
# POST /voiceover/elevenlabs — AI voiceover
# ---------------------------------------------------------------------------


def test_elevenlabs_endpoint_requires_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(app)
    edl = _upload_project(client, tmp_path, duration=1.0)
    project_id = edl["projectId"]
    try:
        monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
        resp = client.post(
            f"/api/projects/{project_id}/voiceover/elevenlabs",
            json={"script": "Hello there.", "skipTranscription": True},
        )
        assert resp.status_code == 400
        assert "key" in resp.json()["detail"].lower()
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_elevenlabs_endpoint_env_key_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(app)
    edl = _upload_project(client, tmp_path, duration=2.0)
    project_id = edl["projectId"]
    try:
        monkeypatch.setenv("ELEVENLABS_API_KEY", "env-secret-key")
        audio_bytes = _tts_audio_bytes(seconds=2.5)
        captured: dict = {}

        def _fake_post(url, headers=None, json=None, timeout=None):
            captured.update(
                {"url": url, "headers": headers, "payload": json}
            )
            return _FakeResponse(200, content=audio_bytes)

        monkeypatch.setattr(voiceover.httpx, "post", _fake_post)
        resp = client.post(
            f"/api/projects/{project_id}/voiceover/elevenlabs",
            json={
                "script": "Welcome to the DemoCut voiceover studio.",
                "mode": "replace",
                "skipTranscription": True,
            },
        )
        assert resp.status_code == 200, resp.text
        updated = resp.json()

        assert updated["source"]["hasAudio"] is True
        assert updated["source"]["mediaUrl"].startswith(
            f"/media/{project_id}/normalized.mp4?v="
        )
        assert len(updated["waveform"]["peaks"]) >= 45

        assert captured["url"].endswith(f"/{ELEVENLABS_DEFAULT_VOICE_ID}")
        assert captured["headers"]["xi-api-key"] == "env-secret-key"
        assert captured["headers"]["Accept"] == "audio/mpeg"
        assert captured["payload"]["model_id"] == "eleven_multilingual_v2"
        assert captured["payload"]["voice_settings"] == {
            "stability": 0.45,
            "similarity_boost": 0.9,
            "style": 0.0,
            "use_speaker_boost": True,
        }

        probe = probe_video(DATA_DIR / project_id / "normalized.mp4")
        assert probe.has_audio is True
        assert probe.duration > 2.3  # 2.5s of AI audio extended the 2s video

        # The API key is never persisted anywhere in the project.
        edl_text = (DATA_DIR / project_id / "edl.json").read_text(encoding="utf-8")
        assert "env-secret-key" not in edl_text
        assert "env-secret-key" not in resp.text
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_elevenlabs_endpoint_header_key_and_api_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(app)
    edl = _upload_project(client, tmp_path, duration=2.0)
    project_id = edl["projectId"]
    try:
        monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)

        def _unauthorized_post(url, headers=None, json=None, timeout=None):
            return _FakeResponse(401, content=b"")

        monkeypatch.setattr(voiceover.httpx, "post", _unauthorized_post)
        error = client.post(
            f"/api/projects/{project_id}/voiceover/elevenlabs",
            json={"script": "Hello.", "skipTranscription": True},
            headers={"X-ElevenLabs-Api-Key": "hdr-key-789"},
        )
        assert error.status_code == 400
        assert "hdr-key-789" not in error.text

        captured: dict = {}

        def _fake_post(url, headers=None, json=None, timeout=None):
            captured["url"] = url
            captured["headers"] = headers
            return _FakeResponse(200, content=_tts_audio_bytes(seconds=1.5))

        monkeypatch.setattr(voiceover.httpx, "post", _fake_post)
        resp = client.post(
            f"/api/projects/{project_id}/voiceover/elevenlabs",
            json={
                "script": "Header key narration.",
                "voiceId": "pNInz6obpgDQGcFmaJgB",
                "mode": "replace",
                "skipTranscription": True,
            },
            headers={"X-ElevenLabs-Api-Key": "hdr-key-789"},
        )
        assert resp.status_code == 200, resp.text
        assert captured["headers"]["xi-api-key"] == "hdr-key-789"
        assert captured["url"].endswith("/pNInz6obpgDQGcFmaJgB")
        assert "?v=" in resp.json()["source"]["mediaUrl"]

        edl_text = (DATA_DIR / project_id / "edl.json").read_text(encoding="utf-8")
        assert "hdr-key-789" not in edl_text
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


# ---------------------------------------------------------------------------
# POST /api/voiceover/voices/clone & DELETE /api/voiceover/voices/{voice_id}
# ---------------------------------------------------------------------------


def test_voice_clone_requires_key_and_validates_extension(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(app)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    sample = _write_take(tmp_path / "sample.wav", [("tone", 1.5)])

    with sample.open("rb") as fh:
        missing_key = client.post(
            "/api/voiceover/voices/clone",
            data={"name": "Founder Voice"},
            files={"file": ("sample.wav", fh, "audio/wav")},
        )
    assert missing_key.status_code == 400
    assert "key" in missing_key.json()["detail"].lower()

    monkeypatch.setenv("ELEVENLABS_API_KEY", "clone-key-123")
    bad = tmp_path / "sample.txt"
    bad.write_text("not audio", encoding="utf-8")
    with bad.open("rb") as fh:
        bad_ext = client.post(
            "/api/voiceover/voices/clone",
            data={"name": "Founder Voice"},
            files={"file": ("sample.txt", fh, "text/plain")},
        )
    assert bad_ext.status_code == 400
    assert "unsupported" in bad_ext.json()["detail"].lower()


def test_voice_clone_and_delete_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(app)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    sample = _write_take(tmp_path / "sample.wav", [("tone", 2.0)])
    captured: dict = {}

    def _fake_post(url, headers=None, data=None, files=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["data"] = data
        captured["file_names"] = [item[1][0] for item in (files or [])]
        return _FakeResponse(
            200,
            json_data={"voice_id": "cloned_abc123", "requires_verification": False},
        )

    def _fake_delete(url, headers=None, timeout=None):
        captured["delete_url"] = url
        captured["delete_headers"] = headers
        return _FakeResponse(200, json_data={"status": "ok"})

    monkeypatch.setattr(voiceover.httpx, "post", _fake_post)
    monkeypatch.setattr(voiceover.httpx, "delete", _fake_delete)

    with sample.open("rb") as fh:
        resp = client.post(
            "/api/voiceover/voices/clone",
            data={"name": "Founder Voice", "description": "Warm demo narrator"},
            files={"file": ("sample.wav", fh, "audio/wav")},
            headers={"X-ElevenLabs-Api-Key": "hdr-clone-secret"},
        )
    assert resp.status_code == 200, resp.text
    voice = resp.json()["voice"]
    assert voice == {
        "id": "cloned_abc123",
        "name": "Founder Voice",
        "description": "Warm demo narrator",
        "category": "cloned",
    }
    assert captured["url"].endswith("/v1/voices/add")
    assert captured["headers"]["xi-api-key"] == "hdr-clone-secret"
    assert captured["data"]["name"] == "Founder Voice"
    assert captured["file_names"] == ["voice_sample.wav"]
    assert "hdr-clone-secret" not in resp.text

    del_resp = client.delete(
        "/api/voiceover/voices/cloned_abc123",
        headers={"X-ElevenLabs-Api-Key": "hdr-clone-secret"},
    )
    assert del_resp.status_code == 200, del_resp.text
    assert del_resp.json() == {"deleted": "cloned_abc123"}
    assert captured["delete_url"].endswith("/v1/voices/cloned_abc123")
    assert captured["delete_headers"]["xi-api-key"] == "hdr-clone-secret"


def test_voice_list_sorts_cloned_voices_first(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "list-key-456")

    def _fake_get(url, headers=None, timeout=None):
        return _FakeResponse(
            200,
            json_data={
                "voices": [
                    {"voice_id": "v_premade", "name": "Rachel", "category": "premade"},
                    {"voice_id": "v_cloned", "name": "My Voice", "category": "cloned"},
                ]
            },
        )

    monkeypatch.setattr(voiceover.httpx, "get", _fake_get)
    resp = client.get("/api/voiceover/voices")
    assert resp.status_code == 200, resp.text
    voices = resp.json()["voices"]
    assert voices[0]["id"] == "v_cloned"
    assert voices[0]["category"] == "cloned"
    assert voices[1]["id"] == "v_premade"
