from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
import threading
import uuid
import wave
from pathlib import Path

import cv2
import numpy as np

from ..models import (
    ChapterMarker,
    ProjectEDL,
    SourceMedia,
    TranscriptWord,
    WaveformData,
)
from .analyzer import analyze_transcript
from .autozoom import detect_auto_zoom
from .ffmpeg_utils import (
    compute_waveform_peaks,
    extract_mono_wav,
    probe_video,
    resolve_ffmpeg,
)

SAMPLE_WIDTH = 1280
SAMPLE_HEIGHT = 720
SAMPLE_FPS = 30
SAMPLE_DURATION = 12.0
SAMPLE_AUDIO_RATE = 48000

# Transcript aligned to the synthetic demo's speech cadence:
# - fillers: "um", "uh"
# - 1.6s silence pause: 4.40 -> 6.00
# - false-start retake: "click deploy wait" before "click build and run"
SAMPLE_WORDS: list[tuple[str, float, float]] = [
    ("um", 0.40, 0.70),
    ("let's", 0.85, 1.15),
    ("build", 1.20, 1.55),
    ("the", 1.60, 1.75),
    ("dashboard", 1.80, 2.35),
    ("with", 2.45, 2.70),
    ("live", 2.75, 3.00),
    ("preview", 3.05, 3.50),
    ("and", 3.60, 3.75),
    ("smart", 3.80, 4.05),
    ("cuts.", 4.10, 4.40),
    ("uh", 6.00, 6.30),
    ("click", 6.75, 7.05),
    ("deploy", 7.10, 7.45),
    ("wait", 7.50, 7.80),
    ("click", 7.87, 8.17),
    ("build", 8.22, 8.52),
    ("and", 8.57, 8.72),
    ("run", 8.77, 9.07),
    ("the", 9.17, 9.32),
    ("test", 9.37, 9.67),
    ("suite", 9.72, 10.07),
    ("now.", 10.12, 10.42),
    ("ship", 10.60, 10.87),
    ("it.", 10.92, 11.30),
]

_SAMPLE_LOCK = threading.Lock()


def default_sample_path() -> Path:
    # backend/app/services/sample_demo.py -> backend/data/sample-demo.mp4
    return Path(__file__).resolve().parents[2] / "data" / "sample-demo.mp4"


def _bgr(color: str) -> tuple[int, int, int]:
    h = color.lstrip("#")
    return (int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16))


# ---------------------------------------------------------------------------
# Synthetic audio
# ---------------------------------------------------------------------------


def _synthesize_audio(
    duration: float, words: list[tuple[str, float, float]], sample_rate: int = SAMPLE_AUDIO_RATE
) -> np.ndarray:
    total_samples = int(round(duration * sample_rate))
    audio = np.zeros(total_samples, dtype=np.float32)
    rng = np.random.default_rng(7)

    for word_index, (text, start, end) in enumerate(words):
        word_start = max(0.0, start)
        word_end = min(duration, end)
        if word_end <= word_start:
            continue
        syllable_count = max(1, int(round(len(text) / 2.5)))
        span = (word_end - word_start) / syllable_count
        base_freq = 132.0 + (word_index % 5) * 9.0

        for syllable in range(syllable_count):
            syl_start = word_start + syllable * span
            syl_len = span * 0.82
            if syl_len <= 0.01:
                continue
            i0 = int(round(syl_start * sample_rate))
            i1 = min(total_samples, int(round((syl_start + syl_len) * sample_rate)))
            if i1 <= i0:
                continue

            tt = np.arange(i1 - i0, dtype=np.float32) / sample_rate
            freq = base_freq * (1.0 + 0.035 * np.sin(2.0 * math.pi * 4.5 * tt + syllable))
            phase = 2.0 * math.pi * np.cumsum(freq) / sample_rate
            tone = (
                0.55 * np.sin(phase)
                + 0.28 * np.sin(2.0 * phase)
                + 0.12 * np.sin(3.0 * phase)
                + 0.05 * np.sin(4.0 * phase)
            )
            noise = rng.normal(0.0, 0.07, size=i1 - i0).astype(np.float32)
            amplitude = 0.30 + 0.24 * float(rng.random())
            signal = (tone * 0.72 + noise) * amplitude

            envelope = np.ones(i1 - i0, dtype=np.float32)
            ramp = max(1, int(0.012 * sample_rate))
            edge = min(ramp, len(envelope) // 2)
            if edge > 0:
                envelope[:edge] = np.linspace(0.0, 1.0, edge, dtype=np.float32)
                envelope[-edge:] = np.linspace(1.0, 0.0, edge, dtype=np.float32)
            audio[i0:i1] += signal * envelope

    return (np.tanh(audio * 1.4) * 0.82).astype(np.float32)


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int = SAMPLE_AUDIO_RATE) -> None:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


# ---------------------------------------------------------------------------
# Synthetic IDE video
# ---------------------------------------------------------------------------

_TITLE_H = 44
_SIDEBAR_W = 210
_STATUS_H = 26

_EDITOR_RECT = (230, 64, 850, 410)
_TERMINAL_RECT = (760, 430, 1245, 692)

_EDITOR_GUTTER_W = 44
_EDITOR_FONT_SCALE = 0.75
_EDITOR_CHAR_ADVANCE = 14
_EDITOR_LINE_H = 32

_TERMINAL_FONT_SCALE = 0.85
_TERMINAL_CHAR_ADVANCE = 14
_TERMINAL_LINE_H = 28

_TYPING_START = 1.0
_TYPING_END = 4.5
_TERMINAL_START = 6.25
_TERMINAL_CHARS_PER_SEC = 25.0
_BANNER_START = 10.2

_CODE_LINES: list[list[tuple[str, str]]] = [
    [("const", "#c792ea"), (" edl = ", "#e6edf3"), ("loadProject", "#82aaff"), ('("demo")', "#c3e88d")],
    [("const", "#c792ea"), (" cuts = ", "#e6edf3"), ("detectSilence", "#82aaff"), ("(edl)", "#e6edf3")],
    [("const", "#c792ea"), (" zoom = ", "#e6edf3"), ("detectAutoZoom", "#82aaff"), ("(edl)", "#e6edf3")],
    [("const", "#c792ea"), (" ranges = ", "#e6edf3"), ("computeKept", "#82aaff"), ("(edl)", "#e6edf3")],
    [("renderProject", "#82aaff"), ("(edl, ranges, {", "#e6edf3")],
    [("  aspect: ", "#e6edf3"), ('"16:9"', "#c3e88d"), (",", "#e6edf3")],
    [("})", "#e6edf3")],
]

_TERMINAL_LINES: list[list[tuple[str, str]]] = [
    [("$ npm run test", "#e6edf3")],
    [("PASS ", "#3fb950"), ("camera.test.ts", "#e6edf3")],
    [("PASS ", "#3fb950"), ("playback.test.ts", "#e6edf3")],
    [("PASS ", "#3fb950"), ("client.test.ts", "#e6edf3")],
    [("Tests: 42 passed", "#79c0ff")],
    [("Time: 3.12s", "#8b949e")],
]

_CODE_TOTAL_CHARS = sum(
    len(text) for line in _CODE_LINES for text, _ in line
)
_TERMINAL_TOTAL_CHARS = sum(
    len(text) for line in _TERMINAL_LINES for text, _ in line
)


def _fill_rounded_rect(
    frame: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    radius: int,
    color: tuple[int, int, int],
) -> None:
    radius = max(0, min(radius, (x1 - x0) // 2, (y1 - y0) // 2))
    if radius == 0:
        cv2.rectangle(frame, (x0, y0), (x1, y1), color, -1)
        return
    cv2.rectangle(frame, (x0 + radius, y0), (x1 - radius, y1), color, -1)
    cv2.rectangle(frame, (x0, y0 + radius), (x1, y1 - radius), color, -1)
    for cx, cy in (
        (x0 + radius, y0 + radius),
        (x1 - radius, y0 + radius),
        (x0 + radius, y1 - radius),
        (x1 - radius, y1 - radius),
    ):
        cv2.circle(frame, (cx, cy), radius, color, -1)


def _build_base_frame() -> np.ndarray:
    frame = np.full((SAMPLE_HEIGHT, SAMPLE_WIDTH, 3), _bgr("#0b0f17"), dtype=np.uint8)

    # Title bar
    cv2.rectangle(frame, (0, 0), (SAMPLE_WIDTH, _TITLE_H), _bgr("#161b22"), -1)
    for index, color in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        cv2.circle(frame, (26 + index * 24, _TITLE_H // 2), 7, _bgr(color), -1)
    cv2.putText(
        frame,
        "DemoCut Studio - demo-project",
        (130, 29),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        _bgr("#8b949e"),
        1,
        cv2.LINE_AA,
    )

    # Sidebar explorer
    cv2.rectangle(
        frame, (0, _TITLE_H), (_SIDEBAR_W, SAMPLE_HEIGHT - _STATUS_H), _bgr("#11151c"), -1
    )
    cv2.line(
        frame,
        (_SIDEBAR_W, _TITLE_H),
        (_SIDEBAR_W, SAMPLE_HEIGHT - _STATUS_H),
        _bgr("#1f2937"),
        1,
    )
    cv2.putText(
        frame,
        "EXPLORER",
        (14, _TITLE_H + 26),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        _bgr("#6b7280"),
        1,
        cv2.LINE_AA,
    )
    tree = [
        ("v DEMOCUT", "#9ca3af", 0),
        ("  v src", "#9ca3af", 12),
        ("    App.tsx", "#e6edf3", 24),
        ("    camera.ts", "#8b949e", 24),
        ("    playback.ts", "#8b949e", 24),
        ("    renderer.py", "#8b949e", 24),
        ("    sample_demo.py", "#8b949e", 24),
        ("  v tests", "#9ca3af", 12),
        ("    test_renderer.py", "#8b949e", 24),
        ("  edl.json", "#8b949e", 12),
    ]
    for index, (label, color, indent) in enumerate(tree):
        cv2.putText(
            frame,
            label,
            (12 + indent, _TITLE_H + 56 + index * 26),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.44,
            _bgr(color),
            1,
            cv2.LINE_AA,
        )

    # Editor pane (top-left)
    ex0, ey0, ex1, ey1 = _EDITOR_RECT
    _fill_rounded_rect(frame, ex0, ey0, ex1, ey1, 10, _bgr("#0f141c"))
    cv2.rectangle(frame, (ex0 + 1, ey0 + 1), (ex1 - 1, ey0 + 30), _bgr("#161b22"), -1)
    cv2.putText(
        frame,
        "src/App.tsx",
        (ex0 + 16, ey0 + 21),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.48,
        _bgr("#e6edf3"),
        1,
        cv2.LINE_AA,
    )
    cv2.line(
        frame,
        (ex0 + _EDITOR_GUTTER_W, ey0 + 30),
        (ex0 + _EDITOR_GUTTER_W, ey1 - 4),
        _bgr("#1c2533"),
        1,
    )
    for line_index in range(len(_CODE_LINES)):
        y = ey0 + 58 + line_index * _EDITOR_LINE_H
        cv2.putText(
            frame,
            str(line_index + 1),
            (ex0 + 12, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            _bgr("#4b5563"),
            1,
            cv2.LINE_AA,
        )

    # Terminal pane (bottom-right)
    tx0, ty0, tx1, ty1 = _TERMINAL_RECT
    _fill_rounded_rect(frame, tx0, ty0, tx1, ty1, 10, _bgr("#0a0e14"))
    cv2.rectangle(frame, (tx0 + 1, ty0 + 1), (tx1 - 1, ty0 + 28), _bgr("#161b22"), -1)
    cv2.putText(
        frame,
        "TERMINAL - zsh",
        (tx0 + 14, ty0 + 19),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.44,
        _bgr("#8b949e"),
        1,
        cv2.LINE_AA,
    )

    # Status bar
    cv2.rectangle(
        frame,
        (0, SAMPLE_HEIGHT - _STATUS_H),
        (SAMPLE_WIDTH, SAMPLE_HEIGHT),
        _bgr("#161b22"),
        -1,
    )
    cv2.putText(
        frame,
        "main   TypeScript   UTF-8   Ln 7, Col 3",
        (12, SAMPLE_HEIGHT - 8),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        _bgr("#8b949e"),
        1,
        cv2.LINE_AA,
    )
    return frame


def _draw_segmented_line(
    frame: np.ndarray,
    x_start: int,
    baseline_y: int,
    segments: list[tuple[str, str]],
    char_advance: int,
    font_scale: float,
    max_chars: int | None,
    thickness: int = 2,
) -> int:
    """Draw text char-by-char on a fixed grid; returns number of chars drawn."""
    drawn = 0
    col = 0
    for text, color in segments:
        bgr = _bgr(color)
        for char in text:
            if max_chars is not None and drawn >= max_chars:
                return drawn
            x = x_start + col * char_advance
            cv2.putText(
                frame,
                char,
                (x, baseline_y),
                cv2.FONT_HERSHEY_SIMPLEX,
                font_scale,
                bgr,
                thickness,
                cv2.LINE_AA,
            )
            col += 1
            drawn += 1
    return drawn


def _draw_editor(frame: np.ndarray, t: float) -> None:
    ex0, ey0, _ex1, _ey1 = _EDITOR_RECT
    x_start = ex0 + _EDITOR_GUTTER_W + 14
    if t <= _TYPING_START:
        revealed = 0
    elif t >= _TYPING_END:
        revealed = _CODE_TOTAL_CHARS
    else:
        revealed = int((t - _TYPING_START) * _CODE_TOTAL_CHARS / (_TYPING_END - _TYPING_START))

    budget = revealed
    cursor_x = x_start
    cursor_y = ey0 + 58
    for line_index, segments in enumerate(_CODE_LINES):
        baseline_y = ey0 + 58 + line_index * _EDITOR_LINE_H
        line_length = sum(len(text) for text, _ in segments)
        if budget <= 0:
            break
        drawn = _draw_segmented_line(
            frame,
            x_start,
            baseline_y,
            segments,
            _EDITOR_CHAR_ADVANCE,
            _EDITOR_FONT_SCALE,
            min(budget, line_length),
        )
        if drawn < line_length:
            cursor_x = x_start + drawn * _EDITOR_CHAR_ADVANCE
            cursor_y = baseline_y
            budget = 0
            break
        budget -= drawn
        cursor_x = x_start + line_length * _EDITOR_CHAR_ADVANCE
        cursor_y = baseline_y

    if _TYPING_START <= t < _TYPING_END + 0.1:
        cv2.rectangle(
            frame,
            (cursor_x + 2, cursor_y - 18),
            (cursor_x + 4, cursor_y + 4),
            _bgr("#e6edf3"),
            -1,
        )


def _draw_terminal(frame: np.ndarray, t: float) -> None:
    tx0, ty0, tx1, ty1 = _TERMINAL_RECT
    x_start = tx0 + 16
    if t <= _TERMINAL_START:
        revealed = 0
    else:
        revealed = min(
            _TERMINAL_TOTAL_CHARS,
            int((t - _TERMINAL_START) * _TERMINAL_CHARS_PER_SEC),
        )

    budget = revealed
    cursor_x = x_start
    cursor_y = ty0 + 56
    for line_index, segments in enumerate(_TERMINAL_LINES):
        baseline_y = ty0 + 56 + line_index * _TERMINAL_LINE_H
        line_length = sum(len(text) for text, _ in segments)
        if budget <= 0:
            break
        drawn = _draw_segmented_line(
            frame,
            x_start,
            baseline_y,
            segments,
            _TERMINAL_CHAR_ADVANCE,
            _TERMINAL_FONT_SCALE,
            min(budget, line_length),
        )
        if drawn < line_length:
            cursor_x = x_start + drawn * _TERMINAL_CHAR_ADVANCE
            cursor_y = baseline_y
            budget = 0
            break
        budget -= drawn
        cursor_x = x_start + line_length * _TERMINAL_CHAR_ADVANCE
        cursor_y = baseline_y

    if _TERMINAL_START <= t < _TERMINAL_START + _TERMINAL_TOTAL_CHARS / _TERMINAL_CHARS_PER_SEC:
        cv2.rectangle(
            frame,
            (cursor_x + 2, cursor_y - 17),
            (cursor_x + 4, cursor_y + 4),
            _bgr("#e6edf3"),
            -1,
        )

    # Progress bar fills smoothly through the terminal phase.
    if t > _TERMINAL_START:
        bar_x0 = tx0 + 16
        bar_x1 = tx1 - 16
        bar_y0 = ty1 - 32
        bar_y1 = ty1 - 20
        cv2.rectangle(frame, (bar_x0, bar_y0), (bar_x1, bar_y1), _bgr("#1f2937"), -1)
        progress = max(0.0, min(1.0, (t - _TERMINAL_START) / (_BANNER_START - _TERMINAL_START)))
        fill_x = bar_x0 + int(round((bar_x1 - bar_x0) * progress))
        if fill_x > bar_x0:
            cv2.rectangle(frame, (bar_x0, bar_y0), (fill_x, bar_y1), _bgr("#3fb950"), -1)


def _draw_banner(frame: np.ndarray, t: float) -> None:
    if t < _BANNER_START:
        return
    banner_w, banner_h = 560, 92
    x0 = (SAMPLE_WIDTH - banner_w) // 2
    y0 = int(SAMPLE_HEIGHT * 0.44)
    x1, y1 = x0 + banner_w, y0 + banner_h
    _fill_rounded_rect(frame, x0, y0, x1, y1, 22, _bgr("#3fb950"))
    _fill_rounded_rect(frame, x0 + 3, y0 + 3, x1 - 3, y1 - 3, 19, _bgr("#111a16"))
    cv2.circle(frame, (x0 + 54, y0 + banner_h // 2), 18, _bgr("#3fb950"), -1)
    cv2.line(
        frame,
        (x0 + 45, y0 + banner_h // 2),
        (x0 + 52, y0 + banner_h // 2 + 7),
        _bgr("#0b0f17"),
        4,
        cv2.LINE_AA,
    )
    cv2.line(
        frame,
        (x0 + 52, y0 + banner_h // 2 + 7),
        (x0 + 64, y0 + banner_h // 2 - 8),
        _bgr("#0b0f17"),
        4,
        cv2.LINE_AA,
    )
    cv2.putText(
        frame,
        "Build passed - ready to ship",
        (x0 + 92, y0 + banner_h // 2 + 10),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.82,
        _bgr("#e6edf3"),
        2,
        cv2.LINE_AA,
    )


def _render_frame(base: np.ndarray, t: float) -> np.ndarray:
    frame = base.copy()
    _draw_editor(frame, t)
    _draw_terminal(frame, t)
    _draw_banner(frame, t)
    return frame


def _generate_sample_video(target: Path) -> None:
    ffmpeg = resolve_ffmpeg()
    target.parent.mkdir(parents=True, exist_ok=True)

    audio = _synthesize_audio(SAMPLE_DURATION, SAMPLE_WORDS)
    wav_path = target.parent / f".sample-demo-{uuid.uuid4().hex[:8]}.wav"
    temp_video = target.with_name(f"{target.stem}.tmp{target.suffix}")
    stderr_file = tempfile.TemporaryFile(mode="w+b")
    proc: subprocess.Popen[bytes] | None = None
    try:
        _write_wav(wav_path, audio)
        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{SAMPLE_WIDTH}x{SAMPLE_HEIGHT}",
            "-r",
            str(SAMPLE_FPS),
            "-i",
            "pipe:0",
            "-i",
            str(wav_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            "-shortest",
            str(temp_video),
        ]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=stderr_file,
        )
        assert proc.stdin is not None
        base = _build_base_frame()
        total_frames = int(round(SAMPLE_DURATION * SAMPLE_FPS))
        for index in range(total_frames):
            t = index / float(SAMPLE_FPS)
            frame = _render_frame(base, t)
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        returncode = proc.wait()
        if returncode != 0:
            stderr_file.seek(0)
            tail = stderr_file.read()[-1200:].decode("utf-8", errors="replace")
            raise RuntimeError(f"FFmpeg sample generation failed ({returncode}): {tail}")
        temp_video.replace(target)
    finally:
        stderr_file.close()
        if wav_path.exists():
            try:
                wav_path.unlink()
            except OSError:
                pass
        if temp_video.exists():
            try:
                temp_video.unlink()
            except OSError:
                pass


def ensure_sample_video(sample_path: Path) -> Path:
    """Return path to cached 12s synthetic developer demo MP4, generating once."""
    sample_path = Path(sample_path)
    with _SAMPLE_LOCK:
        if sample_path.is_file() and sample_path.stat().st_size > 0:
            return sample_path
        _generate_sample_video(sample_path)
        return sample_path


def create_sample_project(data_dir: Path) -> ProjectEDL:
    """Create a fresh ready-to-export sample project with real analysis output."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    sample_video = ensure_sample_video(default_sample_path())

    project_id = uuid.uuid4().hex[:12]
    proj_dir = data_dir / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)

    try:
        normalized_path = proj_dir / "normalized.mp4"
        shutil.copyfile(sample_video, normalized_path)
        probe = probe_video(normalized_path)

        wav_path = proj_dir / "audio.wav"
        peaks: list[float] = []
        if probe.has_audio and extract_mono_wav(normalized_path, wav_path):
            peaks = compute_waveform_peaks(wav_path, samples_per_second=20)

        words = [
            TranscriptWord(
                id=f"w_{index}",
                text=text,
                start=start,
                end=end,
                confidence=0.96,
            )
            for index, (text, start, end) in enumerate(SAMPLE_WORDS)
        ]
        analyzed_words, cuts = analyze_transcript(
            words, probe.duration, silence_threshold=0.6
        )
        zoom_keyframes = detect_auto_zoom(normalized_path)

        edl = ProjectEDL(
            projectId=project_id,
            source=SourceMedia(
                filename="sample-demo.mp4",
                width=probe.width,
                height=probe.height,
                fps=probe.fps,
                duration=probe.duration,
                hasAudio=probe.has_audio,
                mediaUrl=f"/media/{project_id}/normalized.mp4",
            ),
            words=analyzed_words,
            cuts=cuts,
            zoomKeyframes=zoom_keyframes,
            chapters=[
                ChapterMarker(
                    id="ch_0",
                    time=1.3,
                    title="Live Code Editor",
                    durationSec=2.4,
                ),
                ChapterMarker(
                    id="ch_1",
                    time=6.3,
                    title="Test Suite & Ship",
                    durationSec=2.4,
                ),
            ],
            waveform=WaveformData(samplesPerSecond=20, peaks=peaks),
            status="ready",
        )
        (proj_dir / "edl.json").write_text(
            edl.model_dump_json(indent=2), encoding="utf-8"
        )
        return edl
    except Exception:
        shutil.rmtree(proj_dir, ignore_errors=True)
        raise


SAMPLE_WALKTHROUGH_DIR = Path(__file__).resolve().parent.parent / "assets" / "sample"


def create_sample_walkthrough(data_dir: Path) -> ProjectEDL:
    """Open the bundled walkthrough film as a new project.

    The film was generated by DemoCut from a small sample app, so it arrives the way
    any generated walkthrough does: title cards, pointer, zooms, theme and sound.
    """
    recording = SAMPLE_WALKTHROUGH_DIR / "walkthrough.mp4"
    template = json.loads((SAMPLE_WALKTHROUGH_DIR / "walkthrough.json").read_text(encoding="utf-8"))

    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    project_id = uuid.uuid4().hex[:12]
    proj_dir = data_dir / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    try:
        normalized_path = proj_dir / "normalized.mp4"
        shutil.copyfile(recording, normalized_path)
        peaks: list[float] = []
        wav_path = proj_dir / "audio.wav"
        if extract_mono_wav(normalized_path, wav_path):
            peaks = compute_waveform_peaks(wav_path, samples_per_second=20)

        edl = ProjectEDL.model_validate(template)
        edl.projectId = project_id
        edl.source.mediaUrl = f"/media/{project_id}/normalized.mp4"
        edl.waveform = WaveformData(samplesPerSecond=20, peaks=peaks)
        edl.status = "ready"
        (proj_dir / "edl.json").write_text(edl.model_dump_json(indent=2), encoding="utf-8")
        return edl
    except Exception:
        shutil.rmtree(proj_dir, ignore_errors=True)
        raise
