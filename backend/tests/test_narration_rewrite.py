from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
import uuid
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import DATA_DIR, app
from app.models import (
    ChapterMarker,
    CutSegment,
    ProjectEDL,
    SourceMedia,
    TranscriptWord,
    VideoStyle,
    ZoomKeyframe,
)
from app.services import director_agent, narration_rewrite
from app.services.director_agent import (
    NEEDS_MODEL_DETAIL,
    _system_prompt,
    command_message,
    run_director_command,
)
from app.services.director_tools import (
    TOOL_SCHEMAS,
    _sync_words,
    narration_lines,
    rewrite_narration,
)
from app.services.ffmpeg_utils import probe_video, project_media_paths, resolve_ffmpeg
from app.services.narration_rewrite import (
    NarrationRewriteError,
    rewrite_project_narration,
)
from app.services.repo_demo import _word_timings

RATE = 16000
DURATION = 20.0
OLD_HZ, NEW_HZ = 440.0, 880.0
SECONDS_PER_WORD = 0.25

# Five spoken lines. The second starts with a filler that is cut.
_SCRIPT = [
    ("Welcome", 0.5, 0.9), ("to", 1.0, 1.2), ("the", 1.3, 1.5), ("dashboard.", 1.6, 2.5),
    ("um", 3.5, 3.8), ("Click", 4.0, 4.4), ("deploy", 4.5, 5.0), ("to", 5.1, 5.3),
    ("ship", 5.4, 5.8), ("your", 5.9, 6.1), ("app.", 6.2, 6.5),
    ("The", 8.0, 8.2), ("build", 8.3, 8.7), ("takes", 8.8, 9.1), ("two", 9.2, 9.5),
    ("minutes.", 9.6, 10.0),
    ("Then", 12.0, 12.3), ("you", 12.4, 12.6), ("are", 12.7, 12.9), ("live.", 13.0, 13.5),
    ("Thanks", 16.0, 16.4), ("for", 16.5, 16.7), ("watching", 16.8, 17.3),
    ("this", 17.4, 17.6), ("demo.", 17.7, 18.2),
]
LINES = [
    (0.5, 2.5, "Welcome to the dashboard."),
    (3.5, 6.5, "Click deploy to ship your app."),
    (8.0, 10.0, "The build takes two minutes."),
    (12.0, 13.5, "Then you are live."),
    (16.0, 18.2, "Thanks for watching this demo."),
]
FULL_REWRITE = [
    {"start": 0.5, "end": 2.5, "text": "Here is your dashboard."},
    {"start": 3.5, "end": 6.5, "text": "Press deploy and your app ships."},
    {"start": 8.0, "end": 10.0, "text": "Builds finish in about two minutes."},
    {"start": 12.0, "end": 13.5, "text": "Now you are live."},
    {"start": 16.0, "end": 18.2, "text": "Thanks for watching."},
]
ONE_LINE = [{"start": 8.0, "end": 10.0, "text": "The build is done in two minutes."}]
BUILT_IN = "the built-in voice"


def _edl(project_id: str) -> ProjectEDL:
    """A 20 s walkthrough with every kind of cut, two zooms and two chapters."""
    words = [
        TranscriptWord(id=f"w_{idx}", text=text, start=start, end=end)
        for idx, (text, start, end) in enumerate(_SCRIPT)
    ]
    cuts = [
        CutSegment(id="silence_0", start=2.58, end=3.42, reason="silence"),
        CutSegment(id="filler_0", start=3.45, end=3.85, reason="filler"),
        CutSegment(id="silence_1", start=6.58, end=7.92, reason="silence"),
        CutSegment(id="silence_2", start=10.08, end=11.92, reason="silence"),
        CutSegment(id="silence_3", start=13.58, end=15.92, reason="silence", enabled=False),
        CutSegment(id="silence_4", start=18.28, end=20.0, reason="silence"),
        CutSegment(id="manual_0", start=18.6, end=19.6, reason="manual"),
    ]
    return ProjectEDL(
        projectId=project_id,
        source=SourceMedia(
            filename="walkthrough.mp4",
            width=320,
            height=180,
            fps=25.0,
            duration=DURATION,
            mediaUrl=f"/media/{project_id}/normalized.mp4",
        ),
        words=_sync_words(words, cuts),
        cuts=cuts,
        zoomKeyframes=[
            ZoomKeyframe(id="zoom_0", start=4.0, end=6.4, scale=1.6),
            ZoomKeyframe(id="zoom_1", start=8.2, end=9.8, scale=1.8, source="manual"),
        ],
        chapters=[
            ChapterMarker(id="chapter_0", time=0.5, title="Dashboard"),
            ChapterMarker(id="chapter_1", time=8.0, title="Build"),
        ],
        style=VideoStyle(padding=64, backdrop="ocean"),
        status="ready",
    )


@pytest.fixture(scope="module")
def recording(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder with a 20 s test video and its mono WAV, made once."""
    folder = tmp_path_factory.mktemp("recording")
    ffmpeg = resolve_ffmpeg()
    video = folder / "normalized.mp4"
    subprocess.run(
        [
            ffmpeg, "-y",
            "-f", "lavfi", "-i", f"testsrc=duration={DURATION}:size=320x180:rate=25",
            "-f", "lavfi", "-i", f"sine=frequency={OLD_HZ}:duration={DURATION}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            ffmpeg, "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", str(RATE),
            "-c:a", "pcm_s16le", str(folder / "audio.wav"),
        ],
        check=True,
        capture_output=True,
    )
    return folder


@pytest.fixture()
def project(recording: Path):
    project_id = f"nar{uuid.uuid4().hex[:8]}"
    proj_dir = DATA_DIR / project_id
    shutil.copytree(recording, proj_dir)
    (proj_dir / "edl.json").write_text(
        _edl(project_id).model_dump_json(indent=2), encoding="utf-8"
    )
    try:
        yield project_id, proj_dir
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


# --- Stand-ins for the voice and the model -------------------------------------


def _write_tone(path: Path, seconds: float, hz: float = NEW_HZ) -> None:
    t = np.arange(int(round(seconds * RATE)), dtype=np.float32) / RATE
    pcm = (0.5 * np.sin(2.0 * np.pi * hz * t) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(pcm.tobytes())


def _tone_seconds(text: str) -> float:
    return len(text.split()) * SECONDS_PER_WORD


@pytest.fixture()
def voice(monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    """Voice each line as a tone a quarter of a second per word, or as long as set here."""
    lengths: dict[str, float] = {}

    def _speak(text: str, out_wav: Path, voice: Any) -> str:
        _write_tone(out_wav, lengths.get(text, _tone_seconds(text)))
        return "system"

    monkeypatch.setattr(narration_rewrite, "_speak", _speak)
    return lengths


class _Recorded:
    """A recorded Fireworks chat completion."""

    def __init__(self, calls: list[tuple[str, dict[str, Any]]]):
        self._calls = calls

    def raise_for_status(self) -> None:
        pass

    def json(self) -> dict[str, Any]:
        return {
            "model": "accounts/fireworks/models/qwen3-30b-a3b",
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {"function": {"name": name, "arguments": json.dumps(args)}}
                            for name, args in self._calls
                        ]
                    }
                }
            ],
        }


def _with_model(
    monkeypatch: pytest.MonkeyPatch, calls: list[tuple[str, dict[str, Any]]]
) -> dict[str, Any]:
    sent: dict[str, Any] = {}

    def _post(url, headers=None, json=None, timeout=None):
        sent.update({"url": url, "payload": json})
        return _Recorded(calls)

    monkeypatch.setenv("FIREWORKS_API_KEY", "test-key")
    monkeypatch.setattr(director_agent.httpx, "post", _post)
    return sent


def _command(project_id: str, instruction: str, use_model: bool) -> dict[str, Any]:
    response = TestClient(app).post(
        f"/api/projects/{project_id}/command",
        json={"instruction": instruction, "useFireworks": use_model},
    )
    assert response.status_code == 200
    return response.json()


# --- Reading the project -------------------------------------------------------


def _samples(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        assert (wf.getframerate(), wf.getnchannels(), wf.getsampwidth()) == (RATE, 1, 2)
        return np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)


def _pitch(samples: np.ndarray, start: float, end: float) -> float:
    region = samples[int(start * RATE) : int(end * RATE)].astype(np.float64)
    spectrum = np.abs(np.fft.rfft(region * np.hanning(region.size)))
    return float(np.fft.rfftfreq(region.size, 1.0 / RATE)[int(np.argmax(spectrum))])


def _loudness(samples: np.ndarray, start: float, end: float) -> float:
    region = samples[int(start * RATE) : int(end * RATE)].astype(np.float64) / 32768.0
    return float(np.sqrt(np.mean(region**2))) if region.size else 0.0


def _changed_span(before: np.ndarray, after: np.ndarray) -> tuple[float, float]:
    """First and last second where two tracks of the same length differ."""
    assert before.size == after.size
    differs = np.nonzero(before != after)[0]
    return differs[0] / RATE, (differs[-1] + 1) / RATE


def _same_outside(before: np.ndarray, after: np.ndarray, spans: list[tuple[float, float]]) -> bool:
    keep = np.ones(before.size, dtype=bool)
    for start, end in spans:
        keep[int(round(start * RATE)) : int(round(end * RATE))] = False
    return before.size == after.size and bool(np.array_equal(before[keep], after[keep]))


def _fingerprint(folder: Path) -> dict[str, tuple[str, int]]:
    """Every file under a folder with its hash and when it was last written."""
    return {
        str(path.relative_to(folder)): (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "folder",
            path.stat().st_mtime_ns,
        )
        for path in sorted(folder.rglob("*"))
    }


def _spoken(edl: dict[str, Any], start: float, end: float) -> list[dict[str, Any]]:
    return [
        word for word in edl["words"] if start <= (word["start"] + word["end"]) / 2 <= end
    ]


def _cuts(edl: dict[str, Any], reason: str) -> list[tuple[float, float, bool]]:
    return [
        (cut["start"], cut["end"], cut["enabled"])
        for cut in edl["cuts"]
        if cut["reason"] == reason
    ]


def _media(proj_dir: Path, edl: dict[str, Any]) -> tuple[Path, Path]:
    return project_media_paths(proj_dir, edl["source"]["mediaUrl"])


# --- A rewrite the model wrote, or one the user worded -------------------------

REWRITES = [
    pytest.param(
        "rewrite the script",
        [("rewrite_narration", {"lines": FULL_REWRITE})],
        FULL_REWRITE,
        [f"Rewrote 5 narration lines and re-voiced them with {BUILT_IN}."],
        {},
        id="the model rewrites every line",
    ),
    pytest.param(
        "change what I say at 0:08 to The build is done in two minutes",
        [("rewrite_narration", {"lines": ONE_LINE})],
        ONE_LINE,
        [f"Rewrote 1 narration line and re-voiced it with {BUILT_IN}."],
        {},
        id="the model changes one line",
    ),
    pytest.param(
        "rewrite the script and make it fit a phone screen",
        [
            ("rewrite_narration", {"lines": FULL_REWRITE}),
            ("set_aspect_ratio", {"ratio": "9:16"}),
        ],
        FULL_REWRITE,
        [
            f"Rewrote 5 narration lines and re-voiced them with {BUILT_IN}.",
            "Aspect ratio set to 9:16.",
        ],
        {"aspectRatio": "9:16"},
        id="the model rewrites and reframes in one go",
    ),
    pytest.param(
        'change "two minutes" to "ten seconds"',
        None,
        [{"start": 8.0, "end": 10.0, "text": "The build takes ten seconds."}],
        [f"Rewrote 1 narration line and re-voiced it with {BUILT_IN}."],
        {},
        id="the user words the change, with no model",
    ),
]


@pytest.mark.parametrize(("phrase", "calls", "lines", "summaries", "style"), REWRITES)
def test_rewrite_changes_the_narration_and_nothing_else(
    project,
    voice,
    monkeypatch: pytest.MonkeyPatch,
    phrase: str,
    calls: list[tuple[str, dict[str, Any]]] | None,
    lines: list[dict[str, Any]],
    summaries: list[str],
    style: dict[str, Any],
) -> None:
    project_id, proj_dir = project
    before = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
    originals = {name: (proj_dir / name).read_bytes() for name in ("normalized.mp4", "audio.wav")}
    old_track = _samples(proj_dir / "audio.wav")
    if calls is not None:
        _with_model(monkeypatch, calls)

    body = _command(project_id, phrase, use_model=calls is not None)
    after = body["edl"]

    assert body["engine"] == ("fireworks" if calls is not None else "local")
    assert [action["summary"] for action in body["actions"]] == summaries
    assert all(action["changed"] for action in body["actions"])
    assert body["unapplied"] == []
    assert body["message"] == " ".join(summaries)

    # The new words sit where the new audio is, timed the way generated demos time them.
    rewritten = [(line["start"], line["end"]) for line in lines]
    for line in lines:
        said = _spoken(after, line["start"], line["end"])
        timed = _word_timings(
            line["text"], line["start"], line["start"] + _tone_seconds(line["text"])
        )
        assert [word["text"] for word in said] == line["text"].split()
        assert [word["start"] for word in said] == pytest.approx(
            [start for _token, start, _end in timed]
        )
        assert [word["end"] for word in said] == pytest.approx(
            [end for _token, _start, end in timed]
        )
        assert not any(word["cut"] for word in said)
    untouched = [
        word
        for word in before["words"]
        if not any(start <= (word["start"] + word["end"]) / 2 <= end for start, end in rewritten)
    ]
    assert [word for word in after["words"] if word in untouched] == untouched
    assert len(after["words"]) == len(untouched) + sum(len(line["text"].split()) for line in lines)
    assert len({word["id"] for word in after["words"]}) == len(after["words"])

    # The audio is new inside each stretch and the same, sample for sample, outside.
    video, audio = _media(proj_dir, after)
    assert video.name.startswith("narration-") and video.parent == proj_dir
    new_track = _samples(audio)
    assert _same_outside(old_track, new_track, rewritten)
    for line in lines:
        spoken_end = line["start"] + _tone_seconds(line["text"])
        assert _pitch(new_track, line["start"] + 0.05, spoken_end - 0.05) == pytest.approx(NEW_HZ, abs=5)
        assert _loudness(new_track, spoken_end + 0.02, line["end"] - 0.05) < 0.001
    assert probe_video(video).has_audio
    assert after["waveform"]["peaks"] != before["waveform"]["peaks"]

    # Everything that is not narration is as it was.
    assert after["zoomKeyframes"] == before["zoomKeyframes"]
    assert after["chapters"] == before["chapters"]
    assert after["style"] == {**before["style"], **style}
    assert _cuts(after, "manual") == _cuts(before, "manual")
    filler_rewritten = (3.5, 6.5) in rewritten
    assert _cuts(after, "filler") == ([] if filler_rewritten else _cuts(before, "filler"))
    pauses_after = [
        (line["start"] + _tone_seconds(line["text"]) + 0.08, line["end"]) for line in lines
    ]
    kept_pauses = [
        cut
        for cut in before["cuts"]
        if cut["reason"] == "silence"
        and not any(start <= cut["start"] + 0.5 and cut["start"] < end + 1.0 for start, end in pauses_after)
    ]
    assert [cut for cut in after["cuts"] if cut in kept_pauses] == kept_pauses

    # The earlier media is kept so the change can be undone, and the result is saved.
    for name, content in originals.items():
        assert (proj_dir / name).read_bytes() == content
    assert json.loads((proj_dir / "edl.json").read_text(encoding="utf-8")) == after
    assert sorted(path.name for path in proj_dir.iterdir()) == sorted(
        ["audio.wav", "edl.json", "normalized.mp4", video.name, audio.name]
    )


def test_pause_after_a_shorter_line_is_cut_again_and_a_kept_pause_stays_kept(
    project, voice, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, _proj_dir = project
    _with_model(monkeypatch, [("rewrite_narration", {"lines": FULL_REWRITE})])
    after = _command(project_id, "rewrite the script", use_model=True)["edl"]
    # Each pause now starts where the shorter line stops. The pause after the
    # fourth line was restored by hand, so it is still not cut.
    assert _cuts(after, "silence") == [
        (1.58, 3.42, True),
        (5.08, 7.92, True),
        (9.58, 11.92, True),
        (13.08, 15.92, False),
        (16.83, 20.0, True),
    ]


def test_model_window_a_little_off_a_line_is_moved_onto_it() -> None:
    edl = _edl("snap")
    _same, action = rewrite_narration(
        edl, lines=[{"start": 7.8, "end": 10.2, "text": "Builds are quick."}]
    )
    assert action.pending and not action.changed
    assert action.args["lines"] == [{"start": 8.0, "end": 10.0, "text": "Builds are quick."}]
    # An edge inside a word moves out to take the word or in to leave it.
    _same, action = rewrite_narration(
        edl, lines=[{"start": 4.2, "end": 5.65, "text": "Press deploy to ship"}]
    )
    assert action.args["lines"][0]["start"] == 4.0
    assert action.args["lines"][0]["end"] == 5.8


def test_director_returns_a_checked_request_and_leaves_the_edl_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_model(monkeypatch, [("rewrite_narration", {"lines": ONE_LINE})])
    before = _edl("pending")
    result = run_director_command(before, "tidy up the build line", use_fireworks=True)
    assert result.edl.model_dump() == before.model_dump()
    assert [(a.tool, a.pending, a.changed, a.args["lines"]) for a in result.actions] == [
        ("rewrite_narration", True, False, ONE_LINE)
    ]


# --- Requests that must change nothing ------------------------------------------

REJECTED = [
    pytest.param(
        [
            {"start": 8.0, "end": 10.0, "text": "The build is quick."},
            {"start": 9.5, "end": 11.0, "text": "It takes two minutes."},
        ],
        "The new lines at 0:08 and 0:09.5 overlap. Each line needs its own stretch of the video.",
        id="two lines overlap",
    ),
    pytest.param(
        [{"start": 8.0, "end": 10.0, "text": "   "}],
        "New line 1 has no words. Every line needs something to say.",
        id="a line is empty",
    ),
    pytest.param(
        [{"start": 30.0, "end": 34.0, "text": "After the end."}],
        "New line 1 is placed outside the video, which is 0:20 long.",
        id="a line is past the end",
    ),
    pytest.param([], "There were no new narration lines to voice.", id="no lines at all"),
]


@pytest.mark.parametrize(("lines", "summary"), REJECTED)
def test_bad_lines_are_refused_in_plain_words_and_nothing_is_written(
    project, voice, monkeypatch: pytest.MonkeyPatch, lines: list[dict[str, Any]], summary: str
) -> None:
    project_id, proj_dir = project
    saved = _fingerprint(proj_dir)
    _with_model(monkeypatch, [("rewrite_narration", {"lines": lines})])
    body = _command(project_id, "rewrite the script", use_model=True)
    assert body["actions"] == [
        {"tool": "rewrite_narration", "summary": summary, "changed": False}
    ]
    assert body["message"] == summary
    assert _fingerprint(proj_dir) == saved


def _voice_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def _speak(text: str, out_wav: Path, voice: Any) -> str:
        raise RuntimeError("HTTP 500 from tts host, token sk-do-not-show")

    monkeypatch.setattr(narration_rewrite, "_speak", _speak)


def _mux_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def _mux(video_path: Path, audio_wav: Path) -> None:
        raise RuntimeError("FFmpeg audio mux failed: /tmp/x.mp4: Invalid data")

    monkeypatch.setattr(narration_rewrite, "_mux_audio_to_video", _mux)


FAILURES = [
    pytest.param(
        _voice_fails,
        "The built-in voice couldn't voice the new narration, so nothing was changed. "
        "Try again in a moment.",
        id="the voice fails",
    ),
    pytest.param(
        _mux_fails,
        "The new narration couldn't be joined to the video, so nothing was changed. "
        "Try again in a moment.",
        id="joining audio and video fails",
    ),
]


@pytest.mark.parametrize(("break_it", "message"), FAILURES)
def test_failed_rewrite_leaves_every_project_file_as_it_was(
    project, voice, monkeypatch: pytest.MonkeyPatch, break_it, message: str
) -> None:
    project_id, proj_dir = project
    saved = _fingerprint(proj_dir)
    _with_model(monkeypatch, [("rewrite_narration", {"lines": FULL_REWRITE})])
    break_it(monkeypatch)

    response = TestClient(app).post(
        f"/api/projects/{project_id}/command",
        json={"instruction": "rewrite the script", "useFireworks": True},
    )
    body = response.json()

    assert response.status_code == 200
    assert _fingerprint(proj_dir) == saved
    assert body["actions"] == []
    assert [(part["reason"], part["detail"]) for part in body["unapplied"]] == [
        ("failed", message)
    ]
    assert body["message"] == message
    assert body["edl"] == json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
    for leak in ("sk-do-not-show", "HTTP 500", "/tmp/", "FFmpeg"):
        assert leak not in response.text


def test_failed_rewrite_does_not_stop_the_other_edit_in_the_same_request(
    project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, proj_dir = project
    media = {name: (proj_dir / name).read_bytes() for name in ("normalized.mp4", "audio.wav")}
    _with_model(
        monkeypatch,
        [
            ("rewrite_narration", {"lines": ONE_LINE}),
            ("set_aspect_ratio", {"ratio": "9:16"}),
        ],
    )
    _voice_fails(monkeypatch)
    body = _command(project_id, "fix the build line and make it tall", use_model=True)
    assert [action["tool"] for action in body["actions"]] == ["set_aspect_ratio"]
    assert [part["reason"] for part in body["unapplied"]] == ["failed"]
    saved = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
    assert saved["style"]["aspectRatio"] == "9:16"
    assert saved["source"]["mediaUrl"].endswith("/normalized.mp4")
    assert saved["words"] == json.loads(_edl(project_id).model_dump_json())["words"]
    assert sorted(path.name for path in proj_dir.iterdir()) == [
        "audio.wav", "edl.json", "normalized.mp4",
    ]
    for name, content in media.items():
        assert (proj_dir / name).read_bytes() == content


# --- Undo ------------------------------------------------------------------------


def _save(project_id: str, edl: dict[str, Any]) -> None:
    """What the editor does on Undo: save the EDL it had before."""
    response = TestClient(app).put(f"/api/projects/{project_id}/edl", json=edl)
    assert response.status_code == 200


def _export_audio(project_id: str, proj_dir: Path) -> np.ndarray:
    client = TestClient(app)
    job = client.post(
        f"/api/projects/{project_id}/export", json={"preset": "social-720p"}
    ).json()
    deadline = time.time() + 120
    while job["status"] not in ("completed", "failed"):
        assert time.time() < deadline
        time.sleep(0.2)
        job = client.get(f"/api/exports/{job['jobId']}").json()
    assert job["status"] == "completed", job
    exported = proj_dir / job["outputUrl"].rsplit("/", 1)[-1]
    wav_path = exported.with_suffix(".wav")
    subprocess.run(
        [
            resolve_ffmpeg(), "-y", "-i", str(exported), "-vn", "-ac", "1",
            "-ar", str(RATE), "-c:a", "pcm_s16le", str(wav_path),
        ],
        check=True,
        capture_output=True,
    )
    return _samples(wav_path)


def test_undo_brings_the_old_narration_back(project, voice) -> None:
    project_id, proj_dir = project
    client = TestClient(app)
    before = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
    # Leave only the manual cut on, so export time is source time up to 18.6 s.
    for cut in before["cuts"]:
        cut["enabled"] = cut["reason"] == "manual"
    _save(project_id, before)
    old_track = _samples(proj_dir / "audio.wav")
    old_video = client.get(before["source"]["mediaUrl"]).content

    rewritten = _command(project_id, 'at 0:08 say "Builds finish fast."', use_model=False)["edl"]
    new_url = rewritten["source"]["mediaUrl"]
    assert new_url != before["source"]["mediaUrl"]
    assert client.get(new_url).status_code == 200
    assert [w["text"] for w in _spoken(rewritten, 8.0, 10.0)] == ["Builds", "finish", "fast."]
    assert _pitch(_export_audio(project_id, proj_dir), 8.1, 8.6) == pytest.approx(NEW_HZ, abs=5)

    _save(project_id, before)
    video, audio = _media(proj_dir, client.get(f"/api/projects/{project_id}/edl").json())
    assert (video.name, audio.name) == ("normalized.mp4", "audio.wav")
    assert np.array_equal(_samples(audio), old_track)
    assert client.get(before["source"]["mediaUrl"]).content == old_video
    assert _pitch(_export_audio(project_id, proj_dir), 8.1, 8.6) == pytest.approx(OLD_HZ, abs=5)

    # Redo is the same save with the newer EDL, and its media is still there.
    _save(project_id, rewritten)
    video, audio = _media(proj_dir, rewritten)
    assert video.name == new_url.rsplit("/", 1)[-1]
    assert _pitch(_samples(audio), 8.1, 8.6) == pytest.approx(NEW_HZ, abs=5)


def test_rewrite_after_an_undo_starts_from_the_restored_narration(project, voice) -> None:
    project_id, proj_dir = project
    before = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
    old_track = _samples(proj_dir / "audio.wav")
    _command(project_id, 'at 0:08 say "Builds finish fast."', use_model=False)
    _save(project_id, before)
    second = _command(project_id, 'at 0:12 say "You are live."', use_model=False)["edl"]
    _video, audio = _media(proj_dir, second)
    assert _same_outside(old_track, _samples(audio), [(12.0, 13.5)])
    assert [w["text"] for w in _spoken(second, 8.0, 10.0)] == [
        "The", "build", "takes", "two", "minutes.",
    ]


def test_media_url_that_names_anything_else_falls_back_to_the_original(project) -> None:
    _project_id, proj_dir = project
    original = (proj_dir / "normalized.mp4", proj_dir / "audio.wav")
    for url in (
        "/media/x/narration-0000beef.mp4",
        "/media/x/../../etc/passwd",
        "/media/x/narration-zzzzzzzz.mp4",
        "/media/x/edl.json",
        "",
    ):
        assert project_media_paths(proj_dir, url) == original


# --- Lines that run long -----------------------------------------------------------

BUILD_LINE = "The build is done in about two minutes flat."
TOO_LONG = [
    pytest.param(2.3, 10.0, 1, 0, " 1 line was sped up to fit.", id="a little long: sped up to fit"),
    pytest.param(3.5, 10.8, 1, 0, " 1 line was sped up to fit.", id="longer: runs into the quiet after it"),
    pytest.param(
        8.0,
        11.88,
        1,
        1,
        " 1 line was sped up to fit. 1 line was still too long and got cut off."
        " Give it fewer words to hear it in full.",
        id="far too long: stops before the next line",
    ),
]


@pytest.mark.parametrize(("seconds", "spoken_end", "sped_up", "cut_short", "note"), TOO_LONG)
def test_line_too_long_for_its_stretch(
    project, voice, seconds: float, spoken_end: float, sped_up: int, cut_short: int, note: str
) -> None:
    _project_id, proj_dir = project
    edl = ProjectEDL.model_validate_json((proj_dir / "edl.json").read_text(encoding="utf-8"))
    old_track = _samples(proj_dir / "audio.wav")
    voice[BUILD_LINE] = seconds

    outcome = rewrite_project_narration(
        proj_dir, edl, [{"start": 8.0, "end": 10.0, "text": BUILD_LINE}]
    )

    assert (outcome.sped_up, outcome.cut_short) == (sped_up, cut_short)
    assert outcome.summary == (
        f"Rewrote 1 narration line and re-voiced it with {BUILT_IN}.{note}"
    )
    words = [w for w in outcome.edl.words if 8.0 <= (w.start + w.end) / 2 < 12.0]
    assert [w.text for w in words] == BUILD_LINE.split()
    assert spoken_end - 0.3 < words[-1].end <= spoken_end + 0.05
    assert words[-1].end <= 11.88
    # The next line starts at 0:12 and is never touched.
    _video, audio = project_media_paths(proj_dir, outcome.edl.source.mediaUrl)
    new_track = _samples(audio)
    start, end = _changed_span(old_track, new_track)
    assert start >= 8.0 and end <= 11.88 + 1e-6
    assert end == pytest.approx(spoken_end, abs=0.06)
    assert _pitch(new_track, 8.1, 9.9) == pytest.approx(NEW_HZ, abs=5)
    # The pause that is left is cut from where the line now stops.
    pause = [c for c in outcome.edl.cuts if c.reason == "silence" and c.end == 11.92]
    assert [c.start for c in pause] == (
        [pytest.approx(spoken_end + 0.08, abs=0.06)] if 11.92 - spoken_end > 0.6 else []
    )


# --- Joins when the word timings are a little off --------------------------------------

# Two sentences spoken back to back from 7.88 s to 10.12 s, with the real
# pause between them at 9.20 s. The transcript puts them at 8.0-8.9 and
# 9.0-10.0, the way a generated demo estimates its timings.
SPOKEN = [(7.88, 9.20), (9.36, 10.12), (11.95, 13.55)]
FIRST = {"start": 8.0, "end": 8.9, "text": "Builds run here."}
SECOND = {"start": 9.0, "end": 10.0, "text": "Two minutes."}


@pytest.fixture()
def estimated(project):
    """The project with speech only where SPOKEN says, and timings that are estimates."""
    project_id, proj_dir = project
    t = np.arange(int(DURATION * RATE), dtype=np.float64) / RATE
    track = np.zeros(t.size)
    for start, end in SPOKEN:
        inside = (t >= start) & (t < end)
        track[inside] = 0.3 * np.sin(2.0 * np.pi * OLD_HZ * t[inside])
    with wave.open(str(proj_dir / "audio.wav"), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes((track * 32767.0).astype(np.int16).tobytes())
    edl = _edl(project_id)
    words = [word for word in edl.words if not 7.9 < word.start < 10.1]
    words += [
        TranscriptWord(id=f"e_{idx}", text=text, start=start, end=end)
        for idx, (text, start, end) in enumerate(
            [
                ("The", 8.0, 8.2), ("build", 8.3, 8.5), ("runs.", 8.6, 8.9),
                ("It", 9.0, 9.2), ("takes", 9.3, 9.5), ("two", 9.6, 9.75), ("minutes.", 9.8, 10.0),
            ]
        )
    ]
    edl.words = sorted(words, key=lambda word: word.start)
    return proj_dir, edl


def _old_voice(samples: np.ndarray, start: float, end: float) -> float:
    """How much of the old 440 Hz narration is left in a stretch."""
    region = samples[int(start * RATE) : int(end * RATE)].astype(np.float64) / 32768.0
    t = np.arange(region.size) / RATE
    return float(abs(np.sum(region * np.exp(-2j * np.pi * OLD_HZ * t))) * 2.0 / region.size)


def test_rewriting_both_sentences_leaves_no_scrap_of_the_old_voice(estimated, voice) -> None:
    proj_dir, edl = estimated
    old_track = _samples(proj_dir / "audio.wav")
    assert _old_voice(old_track, 7.8, 10.2) > 0.2

    outcome = rewrite_project_narration(proj_dir, edl, [FIRST, SECOND])

    _video, audio = project_media_paths(proj_dir, outcome.edl.source.mediaUrl)
    new_track = _samples(audio)
    assert _old_voice(new_track, 7.8, 10.2) < 0.002
    assert _same_outside(old_track, new_track, [(7.85, 10.15)])
    # Each new line starts where the old one really started, not where it was guessed.
    first, second = (
        [w for w in outcome.edl.words if a <= w.start < b] for a, b in ((7.8, 9.1), (9.1, 10.2))
    )
    assert [w.text for w in first] == FIRST["text"].split()
    assert [w.text for w in second] == SECOND["text"].split()
    assert first[0].start == pytest.approx(7.88, abs=0.08)
    assert second[0].start == pytest.approx(9.22, abs=0.08)
    assert _pitch(new_track, 7.95, 8.5) == pytest.approx(NEW_HZ, abs=5)
    assert _pitch(new_track, 9.3, 9.6) == pytest.approx(NEW_HZ, abs=5)


def test_rewriting_one_sentence_joins_at_the_real_pause(estimated, voice) -> None:
    proj_dir, edl = estimated
    old_track = _samples(proj_dir / "audio.wav")

    outcome = rewrite_project_narration(proj_dir, edl, [SECOND])

    _video, audio = project_media_paths(proj_dir, outcome.edl.source.mediaUrl)
    new_track = _samples(audio)
    # The sentence before it is whole, and nothing of the old second one is left.
    assert _same_outside(old_track, new_track, [(9.2, 10.15)])
    assert _old_voice(new_track, 7.9, 9.19) == pytest.approx(_old_voice(old_track, 7.9, 9.19))
    assert _old_voice(new_track, 9.2, 10.2) < 0.002
    assert _pitch(new_track, 9.3, 9.6) == pytest.approx(NEW_HZ, abs=5)
    assert [w.text for w in outcome.edl.words if 8.0 <= w.start < 8.95] == ["The", "build", "runs."]


# --- The voice ---------------------------------------------------------------------

RACHEL = "21m00Tcm4TlvDq8ikWAM"


def _elevenlabs(monkeypatch: pytest.MonkeyPatch, voice_id: str = RACHEL) -> list[tuple[str, str]]:
    used: list[tuple[str, str]] = []

    def _synthesize(text, output_wav, voice_id=None, model_id=None, api_key=None):
        used.append((voice_id, api_key))
        _write_tone(output_wav, _tone_seconds(text))
        return output_wav

    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-secret-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", voice_id)
    monkeypatch.setattr(narration_rewrite, "synthesize_elevenlabs_audio", _synthesize)
    return used


def _local_voice(monkeypatch: pytest.MonkeyPatch, installed: bool) -> None:
    def _system(text: str, out_wav: Path, sample_rate: int) -> bool:
        if installed:
            _write_tone(out_wav, _tone_seconds(text))
        return installed

    monkeypatch.setattr(narration_rewrite, "_try_system_tts", _system)


def test_elevenlabs_voice_is_used_and_named_when_a_key_and_voice_are_set(
    project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, _proj_dir = project
    used = _elevenlabs(monkeypatch)
    response = TestClient(app).post(
        f"/api/projects/{project_id}/command",
        json={"instruction": 'at 0:08 say "Builds finish fast."', "useFireworks": False},
    )
    assert response.json()["message"] == "Rewrote 1 narration line and re-voiced it with Rachel."
    assert used == [(RACHEL, "el-secret-key")]
    assert "el-secret-key" not in response.text


def test_voice_cloned_by_someone_else_is_not_used(
    project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, _proj_dir = project
    used = _elevenlabs(monkeypatch, voice_id="someone-elses-clone")
    monkeypatch.setattr(main.auth_store, "get_cloned_voice_owner", lambda voice_id: "another-user")
    _local_voice(monkeypatch, installed=True)
    body = _command(project_id, 'at 0:08 say "Builds finish fast."', use_model=False)
    assert body["message"] == f"Rewrote 1 narration line and re-voiced it with {BUILT_IN}."
    assert used == []


def test_generated_demo_is_revoiced_in_the_voice_it_was_narrated_with(
    project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, proj_dir = project
    used = _elevenlabs(monkeypatch)
    main._remember_narration_voice(proj_dir, True, "voice-picked-at-generation")
    _command(project_id, 'at 0:08 say "Builds finish fast."', use_model=False)
    assert used == [("voice-picked-at-generation", "el-secret-key")]


def test_demo_narrated_with_the_built_in_voice_keeps_it(
    project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, proj_dir = project
    used = _elevenlabs(monkeypatch)
    _local_voice(monkeypatch, installed=True)
    main._remember_narration_voice(proj_dir, False, None)
    body = _command(project_id, 'at 0:08 say "Builds finish fast."', use_model=False)
    assert body["message"] == f"Rewrote 1 narration line and re-voiced it with {BUILT_IN}."
    assert used == []


def test_model_call_leaves_room_for_a_full_rewrite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _with_model(monkeypatch, [])
    run_director_command(_edl("room-check"), "rewrite the script")
    assert sent["payload"]["max_tokens"] >= 4096


def test_elevenlabs_failure_is_not_covered_up_with_another_voice(
    project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, proj_dir = project
    saved = _fingerprint(proj_dir)
    _elevenlabs(monkeypatch)

    def _down(text, output_wav, voice_id=None, model_id=None, api_key=None):
        raise RuntimeError("ElevenLabs text-to-speech failed with HTTP 429")

    monkeypatch.setattr(narration_rewrite, "synthesize_elevenlabs_audio", _down)
    _local_voice(monkeypatch, installed=True)
    body = _command(project_id, 'at 0:08 say "Builds finish fast."', use_model=False)
    assert body["message"] == (
        "ElevenLabs couldn't voice the new narration, so nothing was changed. Try again "
        "in a moment. If it keeps failing, check the ElevenLabs key and your voice in Voiceover."
    )
    assert _fingerprint(proj_dir) == saved


def test_receipt_says_so_when_only_placeholder_tones_are_available(
    project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, _proj_dir = project
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    _local_voice(monkeypatch, installed=False)
    body = _command(project_id, 'at 0:08 say "Builds finish fast."', use_model=False)
    assert body["message"] == (
        "Rewrote 1 narration line and re-voiced it with placeholder tones, because "
        "this server has no text-to-speech voice installed."
    )


def test_rewrite_counts_against_the_voice_limit_and_other_edits_do_not(
    project, voice, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, proj_dir = project
    monkeypatch.setenv("DEMOCUT_RATE_LIMIT_VOICE", "1")
    client = TestClient(app)

    def _post(instruction: str):
        return client.post(
            f"/api/projects/{project_id}/command",
            json={"instruction": instruction, "useFireworks": False},
        )

    assert _post("more padding").status_code == 200
    assert _post('at 0:08 say "Builds finish fast."').status_code == 200
    saved = _fingerprint(proj_dir)
    refused = _post('at 0:12 say "You are live."')
    assert refused.status_code == 429
    assert refused.json()["detail"].startswith("You've re-voiced narration a lot")
    assert _fingerprint(proj_dir) == saved
    assert _post("less padding").status_code == 200


def test_only_the_newest_rewrites_are_kept_on_disk(
    project, voice, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, proj_dir = project
    monkeypatch.setattr(narration_rewrite, "_KEPT_VERSIONS", 2)
    for word in ("one", "two", "three", "four"):
        current = _command(project_id, f'at 0:08 say "Take {word}."', use_model=False)["edl"]
    videos = sorted(path.name for path in proj_dir.glob("narration-*.mp4"))
    sounds = sorted(path.name for path in proj_dir.glob("narration-*.wav"))
    assert len(videos) == 2 and [name[:-4] for name in videos] == [name[:-4] for name in sounds]
    assert current["source"]["mediaUrl"].rsplit("/", 1)[-1] in videos
    assert (proj_dir / "normalized.mp4").is_file() and (proj_dir / "audio.wav").is_file()


# --- The local reader ----------------------------------------------------------------

SUPPLIED_WORDING = [
    ('change "ship your app" to "go live"', (3.5, 6.5, "Click deploy to go live.")),
    ('replace "dashboard" with "home page"', (0.5, 2.5, "Welcome to the home page.")),
    ('say "the pipeline" instead of "the build"', (8.0, 10.0, "the pipeline takes two minutes.")),
    ("say ten seconds instead of two minutes", (8.0, 10.0, "The build takes ten seconds.")),
    ('could you change "two minutes" to "ten seconds", please', (8.0, 10.0, "The build takes ten seconds.")),
    ('at 0:08 say "Now we deploy"', (8.0, 10.0, "Now we deploy")),
    ('at 9 seconds say "Now we deploy, then we wait."', (8.0, 10.0, "Now we deploy, then we wait.")),
    ("replace what I say at 0:12 with Now you are live", (12.0, 13.5, "Now you are live")),
    ('change what I say at 0:05 to "Hit deploy."', (3.5, 6.5, "Hit deploy.")),
    ('change the second line to "Hit deploy."', (3.5, 6.5, "Hit deploy.")),
    ('change the last line to "Bye for now."', (16.0, 18.2, "Bye for now.")),
    ('make the opening line say "Hello."', (0.5, 2.5, "Hello.")),
    # Nothing is said at 0:11, so the line gets a stretch of its own before the next one.
    ('at 0:11 say "Almost there."', (11.0, 11.88, "Almost there.")),
]


@pytest.mark.parametrize(("phrase", "line"), SUPPLIED_WORDING, ids=[p for p, _ in SUPPLIED_WORDING])
def test_wording_the_user_supplies_becomes_a_rewrite_without_the_model(
    phrase: str, line: tuple[float, float, str]
) -> None:
    before = _edl("local")
    result = run_director_command(before, phrase, use_fireworks=False)
    assert result.engine == "local"
    assert result.unapplied == ()
    assert [(a.tool, a.pending) for a in result.actions] == [("rewrite_narration", True)]
    start, end, text = line
    assert result.actions[0].args["lines"] == [{"start": start, "end": end, "text": text}]
    assert result.edl.model_dump() == before.model_dump()


NEEDS_NEW_WORDING = [
    "rewrite the script",
    "make the narration better",
    "the narration is clumsy, fix it",
    "the script is poorly written",
    "translate the narration to French",
    "make it sound friendlier",
    "make the intro line punchier",
    "fix the typo in the second line",
    "reword what I say at the start",
    "improve the voiceover",
    "polish the wording",
    "change the commentary",
]


@pytest.mark.parametrize("phrase", NEEDS_NEW_WORDING)
def test_request_for_new_wording_without_the_model_says_what_it_needs(phrase: str) -> None:
    before = _edl("local")
    result = run_director_command(before, phrase, use_fireworks=False)
    assert result.edl.model_dump() == before.model_dump()
    assert result.actions == []
    assert [(part.text, part.reason) for part in result.unapplied] == [(phrase, "needs_model")]
    message = command_message(result.actions, result.unapplied)
    assert message == NEEDS_MODEL_DETAIL["off"]
    assert message.startswith("Rewriting the narration needs the AI model, and it is switched off.")
    assert 'change "old words" to "new words"' in message
    assert "understand" not in message.lower() and "understood" not in message.lower()


def test_reason_names_what_stopped_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    edl = _edl("local")
    monkeypatch.delenv("FIREWORKS_API_KEY", raising=False)
    no_key = run_director_command(edl, "rewrite the script", use_fireworks=True)
    assert [part.detail for part in no_key.unapplied] == [NEEDS_MODEL_DETAIL["no_key"]]
    assert "no Fireworks API key" in no_key.unapplied[0].detail

    def _down(*args, **kwargs):
        raise director_agent.httpx.ConnectError("no route")

    monkeypatch.setattr(director_agent.httpx, "post", _down)
    silent = run_director_command(
        edl, "rewrite the script", use_fireworks=True, fireworks_api_key="test-key"
    )
    assert [part.detail for part in silent.unapplied] == [NEEDS_MODEL_DETAIL["no_answer"]]
    assert "did not come back" in silent.unapplied[0].detail


def test_other_parts_of_the_request_still_apply_without_the_model() -> None:
    before = _edl("local")
    result = run_director_command(
        before, "rewrite the script and make it fit a phone screen", use_fireworks=False
    )
    assert result.edl.style.aspectRatio == "9:16"
    assert [action.tool for action in result.actions] == ["set_aspect_ratio"]
    assert [(part.text, part.reason) for part in result.unapplied] == [
        ("rewrite the script", "needs_model")
    ]
    assert command_message(result.actions, result.unapplied) == (
        f"Aspect ratio set to 9:16. {NEEDS_MODEL_DETAIL['off']}"
    )


def test_endpoint_reports_a_rewrite_it_cannot_write_and_saves_nothing(project) -> None:
    project_id, proj_dir = project
    saved = _fingerprint(proj_dir)
    body = _command(project_id, "rewrite the script", use_model=False)
    assert body["actions"] == []
    assert body["unapplied"] == [
        {
            "text": "rewrite the script",
            "reason": "needs_model",
            "detail": NEEDS_MODEL_DETAIL["off"],
            "suggestion": "",
        }
    ]
    assert body["message"] == NEEDS_MODEL_DETAIL["off"]
    assert _fingerprint(proj_dir) == saved


NOTHING_TO_CHANGE = [
    ('change "banana" to "apple"', "'banana' is not in the transcript."),
    ('change the ninth line to "Hello."', "There is no ninth narration line."),
    ('at 0:45 say "Hello."', "New line 1 is placed outside the video, which is 0:20 long."),
]


@pytest.mark.parametrize(("phrase", "summary"), NOTHING_TO_CHANGE)
def test_wording_for_a_line_that_is_not_there_says_so(phrase: str, summary: str) -> None:
    before = _edl("local")
    result = run_director_command(before, phrase, use_fireworks=False)
    assert [(a.summary, a.changed, a.pending) for a in result.actions] == [(summary, False, False)]
    assert result.unapplied == ()


@pytest.mark.parametrize(
    "phrase",
    [
        "don't rewrite the script",
        "keep the narration as it is",
        'rename chapter Build to "the script"',
        "make it punchier",
        "use ocean instead of midnight",
        "make the captions bigger",
    ],
)
def test_requests_about_other_things_are_not_read_as_narration(phrase: str) -> None:
    result = run_director_command(_edl("local"), phrase, use_fireworks=False)
    assert not [a for a in result.actions if a.tool == "rewrite_narration"]
    assert not [part for part in result.unapplied if part.reason == "needs_model"]


# --- What the model is told ------------------------------------------------------------


def test_narration_lines_leave_out_cut_fillers_and_words_cut_by_hand() -> None:
    edl = _edl("lines")
    assert [(line.start, line.end, line.text) for line in narration_lines(edl)] == LINES
    cut_by_hand = edl.model_copy(
        update={
            "cuts": [*edl.cuts, CutSegment(id="manual_1", start=7.9, end=10.05, reason="manual")]
        }
    )
    assert [line.text for line in narration_lines(cut_by_hand)] == [
        text for _start, _end, text in LINES if text != "The build takes two minutes."
    ]


def test_prompt_lists_each_narration_line_with_its_start_end_and_text() -> None:
    prompt = _system_prompt(_edl("prompt"))
    assert "Narration lines (number. start-end, word limit, what is said):" in prompt
    for listed in (
        '1. 0.50-2.50s, up to 5 words: "Welcome to the dashboard."',
        '2. 3.50-6.50s, up to 7 words: "Click deploy to ship your app."',
        '3. 8.00-10.00s, up to 5 words: "The build takes two minutes."',
        '4. 12.00-13.50s, up to 4 words: "Then you are live."',
        '5. 16.00-18.20s, up to 5 words: "Thanks for watching this demo."',
    ):
        assert listed in prompt
    for guidance in (
        '"the script", "the narration", "the voiceover", "what I say"',
        "write a new line for every\nnarration line",
        "send only\nthe lines that change",
        "Keep product names and numbers exactly as they are.",
        "No markup, no stage directions.",
        "about 2.5 words a second",
        "use them exactly as typed",
    ):
        assert guidance in prompt


def test_prompt_lists_only_the_first_lines_of_a_long_narration() -> None:
    edl = _edl("long")
    words = [
        TranscriptWord(id=f"w_{i}", text=f"word{i}.", start=i * 1.0, end=i * 1.0 + 0.4)
        for i in range(600)
    ]
    long_edl = edl.model_copy(
        update={
            "source": edl.source.model_copy(update={"duration": 600.0}),
            "words": words,
            "cuts": [],
        }
    )
    prompt = _system_prompt(long_edl)
    listing = prompt.split("Narration lines", 1)[1].split("Transcript excerpt", 1)[0]
    assert '\n80. 79.00-79.40s, up to 1 word: "word79."' in listing
    assert "\n81. " not in listing
    assert (
        "and 520 more from 80.0s on, not listed; a rewrite of the whole narration "
        "covers only the lines listed here"
    ) in listing
    assert len(prompt) < 20000


def test_narration_listing_shrinks_to_fit_a_prompt_that_is_already_long() -> None:
    edl = _edl("long")
    words = [
        TranscriptWord(id=f"w_{i}", text=f"word{i}", start=i * 0.5, end=i * 0.5 + 0.4)
        for i in range(3000)
    ]
    long_edl = edl.model_copy(
        update={
            "source": edl.source.model_copy(update={"duration": 1600.0}),
            "words": words,
            "cuts": [],
            "zoomKeyframes": [
                ZoomKeyframe(id=f"z_{i}", start=i * 10.0, end=i * 10.0 + 2) for i in range(55)
            ],
            "chapters": [
                ChapterMarker(id=f"ch_{i}", time=i * 20.0, title=f"Part {i}") for i in range(50)
            ],
        }
    )
    prompt = _system_prompt(long_edl)
    listing = prompt.split("Narration lines", 1)[1].split("Transcript excerpt", 1)[0]
    assert len(prompt) < 20000
    assert '\n1. 0.00-19.90s, up to 49 words: "word0 word1 ' in listing
    assert "and 65 more from 200.0s on, not listed" in listing


def test_tool_description_tells_the_model_how_to_use_it() -> None:
    schema = next(
        tool["function"] for tool in TOOL_SCHEMAS if tool["function"]["name"] == "rewrite_narration"
    )
    description = schema["description"]
    for told in (
        "'rewrite the script'",
        "'the narration is clumsy, fix it'",
        "every line in the Narration lines list",
        "'change what I say at 0:05 to ...'",
        "'say X instead of Y'",
        "'fix the typo in the second line'",
        "'make the intro line punchier'",
        "'translate the narration to French'",
        "'make it sound friendlier'",
        "send only the lines that change",
        "about 2.5 words for each second",
        "use it exactly as typed",
    ):
        assert told in " ".join(description.split())
    line = schema["parameters"]["properties"]["lines"]["items"]
    assert line["required"] == ["start", "end", "text"]
    assert schema["parameters"]["required"] == ["lines"]


def test_rewrite_error_is_a_message_for_the_user(project, voice) -> None:
    _project_id, proj_dir = project
    edl = ProjectEDL.model_validate_json((proj_dir / "edl.json").read_text(encoding="utf-8"))
    (proj_dir / "normalized.mp4").unlink()
    with pytest.raises(NarrationRewriteError, match="video file is missing"):
        rewrite_project_narration(proj_dir, edl, ONE_LINE)
