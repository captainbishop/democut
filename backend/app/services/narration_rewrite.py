"""Change what the narrator says in a project.

A rewrite voices each new line, lays it over the project's audio inside the
line's stretch and writes the result as a new video and WAV next to the ones
it started from. The EDL it returns points at the new pair, so restoring an
earlier EDL brings the earlier narration back with it.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..models import CutSegment, ProjectEDL, TranscriptWord, WaveformData
from .analyzer import _detect_silences
from .director_tools import NARRATION_MAX_TEMPO, _count, _next_id, _sync_words
from .ffmpeg_utils import (
    NARRATION_MEDIA_RE,
    compute_waveform_peaks,
    extract_mono_wav,
    project_media_paths,
    resolve_ffmpeg,
)
from .repo_demo import _fallback_speech, _try_system_tts, _word_timings
from .voiceover import (
    SAMPLE_RATE,
    XFADE_SEC,
    _fade_edges,
    _load_wav_samples,
    _mux_audio_to_video,
    _trim_dead_air,
    _write_wav_mono,
    synthesize_elevenlabs_audio,
)

logger = logging.getLogger(__name__)

BUILT_IN_VOICE = "the built-in voice"
PLACEHOLDER_VOICE = (
    "placeholder tones, because this server has no text-to-speech voice installed"
)
# Quiet kept between a line that runs long and whatever is said after it.
_GAP_BEFORE_NEXT_SEC = 0.12
# How far a stretch edge may move to find a quiet moment, and how quiet that is.
_EDGE_REACH_SEC = 0.3
_QUIET_LEVEL = 0.004
# Two rewritten lines this close, with nothing kept between them, share one join.
_JOIN_GAP_SEC = 0.6
_CUT_SHORT_FADE_SEC = 0.06
_SILENCE_PAD_SEC = 0.08
_KEPT_VERSIONS = 8
_VOICING_WORKERS = 4
# ElevenLabs allows only a few requests at once on its smaller plans.
_ELEVENLABS_WORKERS = 2
_TEMPO_TIMEOUT_SEC = 60.0


class NarrationRewriteError(RuntimeError):
    """A rewrite that changed nothing. The message is written for the user."""


@dataclass(frozen=True)
class NarrationVoice:
    """Who speaks the new lines: an ElevenLabs voice, or the local voice."""

    name: str = BUILT_IN_VOICE
    elevenlabs_voice_id: str | None = None
    api_key: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class RewriteOutcome:
    edl: ProjectEDL
    summary: str
    lines: int
    sped_up: int
    cut_short: int


@dataclass(frozen=True)
class _Placed:
    """A voiced line where it sits on the timeline, in seconds.

    ``start`` and ``end`` are the stretch whose words the line replaces. The
    audio is replaced from ``audio_start`` to ``audio_end``, which is that
    stretch with each edge moved onto the nearest quiet moment.
    """

    start: float
    end: float
    audio_start: float
    audio_end: float
    spoken_end: float
    text: str
    clip: np.ndarray


def _speak(text: str, out_wav: Path, voice: NarrationVoice) -> str:
    """Voice one line to a 16 kHz mono WAV and say what spoke it.

    ElevenLabs errors are raised, so a cloned voice is never swapped for the
    local one halfway through a rewrite. Without an ElevenLabs voice this is
    the chain generated demos use: the system voice, then placeholder tones.
    """
    if voice.elevenlabs_voice_id and voice.api_key:
        synthesize_elevenlabs_audio(
            text, out_wav, voice_id=voice.elevenlabs_voice_id, api_key=voice.api_key
        )
        return "elevenlabs"
    try:
        if _try_system_tts(text, out_wav, SAMPLE_RATE):
            return "system"
    except Exception:
        pass
    _fallback_speech(text, out_wav, SAMPLE_RATE)
    return "tones"


def _change_tempo(samples: np.ndarray, tempo: float, work_dir: Path, name: str) -> np.ndarray:
    """Speed speech up without changing its pitch."""
    source = work_dir / f"{name}.wav"
    target = work_dir / f"{name}.tempo.wav"
    _write_wav_mono(source, samples)
    cmd = [
        resolve_ffmpeg(), "-y", "-i", str(source),
        "-filter:a", f"atempo={tempo:.4f}",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(target),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=_TEMPO_TIMEOUT_SEC)
    if proc.returncode != 0 or not target.is_file():
        raise RuntimeError(f"FFmpeg atempo failed: {proc.stderr[-300:]}")
    return _load_wav_samples(target)


def _read_track(
    audio_path: Path, video_path: Path, duration: float, work_dir: Path
) -> np.ndarray:
    """The project's audio as 16 kHz mono int16, at least as long as the video.

    Samples are kept as integers so everything outside the rewritten
    stretches is written back unchanged.
    """
    samples = np.zeros(0, dtype=np.int16)
    if not audio_path.is_file():
        audio_path = work_dir / "extracted.wav"
        extract_mono_wav(video_path, audio_path)
    if audio_path.is_file():
        with wave.open(str(audio_path), "rb") as wf:
            plain = (
                wf.getframerate() == SAMPLE_RATE
                and wf.getnchannels() == 1
                and wf.getsampwidth() == 2
            )
            raw = wf.readframes(wf.getnframes()) if plain else b""
        if plain:
            samples = np.frombuffer(raw, dtype=np.int16).copy()
        else:
            samples = _to_int16(_load_wav_samples(audio_path))
    target = int(round(max(0.0, duration) * SAMPLE_RATE))
    if samples.size >= target:
        return samples
    padded = np.zeros(target, dtype=np.int16)
    padded[: samples.size] = samples
    return padded


def _to_int16(samples: np.ndarray) -> np.ndarray:
    return np.clip(np.round(samples.astype(np.float64) * 32768.0), -32768, 32767).astype(np.int16)


def _write_track(path: Path, samples: np.ndarray) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(samples.astype(np.int16).tobytes())


def _quiet_edge(track: np.ndarray, at: float, low: float, high: float, inward: int) -> float:
    """Move a stretch edge onto the nearest quiet moment between two bounds.

    Word timings in a generated demo are estimates, so an edge can land a
    little inside a spoken word. A join there leaves a scrap of the old line
    or clips the line next to it. An edge that is already quiet, or has
    nothing quieter near it, stays where it is. ``inward`` is +1 for the
    start of a stretch and -1 for its end; a quiet moment outside the stretch
    is preferred to one the same distance inside it.
    """
    frame = int(0.02 * SAMPLE_RATE)
    first = max(0, int(round(low * SAMPLE_RATE)) - frame // 2)
    last = min(track.size, int(round(high * SAMPLE_RATE)) + frame // 2)
    if last - first < frame * 2:
        return at
    region = track[first:last].astype(np.float64) / 32768.0
    energy = np.concatenate(([0.0], np.cumsum(region**2)))
    starts = np.arange(0, region.size - frame + 1, int(0.005 * SAMPLE_RATE))
    levels = np.sqrt((energy[starts + frame] - energy[starts]) / frame)
    centers = (first + starts + frame // 2) / float(SAMPLE_RATE)
    here = int(np.argmin(np.abs(centers - at)))
    quiet = max(_QUIET_LEVEL, float(levels.min()) * 1.25)
    if levels[here] <= quiet:
        return at
    candidates = np.nonzero(levels <= quiet)[0]
    steps = (candidates - here) * inward
    cost = np.where(steps > 0, steps * 2, -steps)
    return float(centers[candidates[np.argmin(cost)]])


def _audio_edges(
    track: np.ndarray, lines: list[dict[str, Any]], kept: list[TranscriptWord], duration: float
) -> list[tuple[float, float]]:
    """Where each line's audio is replaced: its stretch, with edges on quiet moments.

    An edge never moves past the middle of a word that stays, or more than
    a short way into a rewritten line. A line followed closely by another
    rewritten line ends where that one starts, so no old audio is left in
    the gap between them.
    """
    middles = sorted((word.start + word.end) / 2.0 for word in kept)
    spans = [(float(line["start"]), float(line["end"])) for line in lines]
    inward = [min(_EDGE_REACH_SEC, (end - start) / 3.0) for start, end in spans]

    starts: list[float] = []
    for index, (start, end) in enumerate(spans):
        low = max((middle for middle in middles if middle <= start), default=0.0)
        if index:
            low = max(low, spans[index - 1][1] - inward[index - 1], starts[-1])
        low = max(low, start - _EDGE_REACH_SEC)
        starts.append(max(low, _quiet_edge(track, start, low, start + inward[index], 1)))

    edges: list[tuple[float, float]] = []
    for index, (start, end) in enumerate(spans):
        after = min((middle for middle in middles if middle >= end), default=duration)
        follows = index + 1 < len(spans) and spans[index + 1][0] <= after
        if follows and starts[index + 1] - end < _JOIN_GAP_SEC:
            audio_end = starts[index + 1]
        else:
            high = min(end + _EDGE_REACH_SEC, after, duration)
            if follows:
                high = min(high, starts[index + 1])
            audio_end = _quiet_edge(track, end, end - inward[index], high, -1)
        edges.append((starts[index], max(audio_end, starts[index])))
    return edges


def _lay_in(track: np.ndarray, placed: _Placed) -> None:
    """Replace the track inside one line's audio stretch with the new line.

    The old audio fades out over the first 20 ms of the stretch and back in
    over the last 20 ms, so the joins do not click and nothing outside the
    stretch changes.
    """
    first = int(round(placed.audio_start * SAMPLE_RATE))
    last = min(track.size, int(round(max(placed.audio_end, placed.spoken_end) * SAMPLE_RATE)))
    if last <= first:
        return
    region = np.zeros(last - first, dtype=np.float32)
    clip = _fade_edges(placed.clip)[: region.size]
    region[: clip.size] = clip
    before = track[first:last].astype(np.float32) / 32768.0
    fade = min(int(round(XFADE_SEC * SAMPLE_RATE)), region.size // 2)
    if fade > 0:
        region[:fade] += before[:fade] * np.linspace(1.0, 0.0, fade, dtype=np.float32)
        region[-fade:] += before[-fade:] * np.linspace(0.0, 1.0, fade, dtype=np.float32)
    track[first:last] = _to_int16(region)


def _inside(word: TranscriptWord, lines: list[dict[str, Any]]) -> bool:
    midpoint = (word.start + word.end) / 2.0
    return any(line["start"] <= midpoint <= line["end"] for line in lines)


def _room_end(
    index: int,
    lines: list[dict[str, Any]],
    edges: list[tuple[float, float]],
    kept: list[TranscriptWord],
    duration: float,
) -> float:
    """How far a line may run: up to just before whatever is said next."""
    end = edges[index][1]
    following = [edges[index + 1][0]] if index + 1 < len(lines) else []
    following += [word.start for word in kept if word.start >= lines[index]["end"] - 0.001]
    if not following:
        return duration
    return max(end, min(following) - _GAP_BEFORE_NEXT_SEC)


def _fit(
    clip: np.ndarray, window_sec: float, room_sec: float, work_dir: Path, name: str
) -> tuple[np.ndarray, bool, bool]:
    """Fit a voiced line to its stretch. Returns the clip, sped up?, cut short?

    A line that runs long is sped up, by no more than NARRATION_MAX_TEMPO. If
    that is not enough it runs on into the quiet after its stretch, and is
    cut off only where the next thing is said.
    """
    sped_up = cut_short = False
    seconds = clip.size / float(SAMPLE_RATE)
    if seconds > window_sec + max(0.03, window_sec * 0.02):
        tempo = min(NARRATION_MAX_TEMPO, seconds / max(window_sec, 0.05))
        clip = _change_tempo(clip, tempo, work_dir, name)
        sped_up = True
    room = int(round(room_sec * SAMPLE_RATE))
    if clip.size > room:
        cut_short = clip.size - room > int(0.03 * SAMPLE_RATE)
        clip = clip[:room].copy()
        fade = min(int(round(_CUT_SHORT_FADE_SEC * SAMPLE_RATE)), clip.size)
        if cut_short and fade > 0:
            clip[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
    return clip, sped_up, cut_short


def _overlaps(start: float, end: float, spans: list[tuple[float, float]]) -> bool:
    return any(start < span_end and end > span_start for span_start, span_end in spans)


def _rewritten_edl(
    edl: ProjectEDL, placed: list[_Placed], media_url: str, peaks: list[float]
) -> ProjectEDL:
    """The EDL after a rewrite: new words, and only the cuts they made stale."""
    new_edl = edl.model_copy(deep=True)
    duration = float(new_edl.source.duration)
    stretches = [{"start": line.start, "end": line.end} for line in placed]
    kept = sorted(
        (word for word in new_edl.words if not _inside(word, stretches)),
        key=lambda w: w.start,
    )

    used_ids = {word.id for word in new_edl.words}
    fresh: list[TranscriptWord] = []
    for line in placed:
        for token, start, end in _word_timings(line.text, line.audio_start, line.spoken_end):
            word_id = _next_id("w", used_ids)
            used_ids.add(word_id)
            fresh.append(
                TranscriptWord(id=word_id, text=token, start=start, end=end, confidence=0.97)
            )

    # A filler or retake cut inside a rewritten stretch removed a word that
    # is no longer there. A pause changes only between a rewritten line and
    # whatever is said next, so only the silence cuts there are worked out again.
    windows = [(line.start, line.end) for line in placed]
    after: list[tuple[float, float]] = []
    grew: list[bool] = []
    for line in placed:
        replaced = [
            word.end
            for word in new_edl.words
            if line.start <= (word.start + word.end) / 2.0 <= line.end
        ]
        right = min(
            (word.start for word in kept if word.start >= line.end - 0.001), default=duration
        )
        after.append((line.audio_start, right))
        grew.append(line.spoken_end < max(replaced, default=line.audio_start) - 0.05)

    cuts: list[CutSegment] = []
    stale: list[CutSegment] = []
    for cut in new_edl.cuts:
        if cut.reason in ("filler", "retake") and _overlaps(cut.start, cut.end, windows):
            continue
        if cut.reason == "silence" and _overlaps(cut.start, cut.end, after):
            stale.append(cut)
            continue
        cuts.append(cut)

    spoken = sorted(
        kept
        + [
            TranscriptWord(
                id="", text="-", start=line.audio_start, end=max(line.spoken_end, line.audio_start)
            )
            for line in placed
        ],
        key=lambda w: w.start,
    )
    segments: list[tuple[float, float, str]] = []
    _detect_silences(spoken, duration, new_edl.style.silenceThreshold, _SILENCE_PAD_SEC, segments)
    used_cut_ids = {cut.id for cut in new_edl.cuts}
    for start, end, _reason in segments:
        start = round(max(0.0, min(start, duration)), 3)
        end = round(max(0.0, min(end, duration)), 3)
        before = [old for old in stale if _overlaps(start, end, [(old.start, old.end)])]
        newly_quiet = any(
            longer and _overlaps(start, end, [span]) for span, longer in zip(after, grew)
        )
        if end <= start or not (before or newly_quiet):
            continue
        same = [old for old in before if abs(old.start - start) < 0.002 and abs(old.end - end) < 0.002]
        if same:
            cuts.append(same[0])
            continue
        cut_id = _next_id("silence", used_cut_ids)
        used_cut_ids.add(cut_id)
        # A pause the user chose to keep stays kept when its length changes.
        enabled = all(old.enabled for old in before)
        cuts.append(CutSegment(id=cut_id, start=start, end=end, reason="silence", enabled=enabled))

    cuts.sort(key=lambda cut: (cut.start, cut.end))
    new_edl.cuts = cuts
    new_edl.words = _sync_words(sorted(kept + fresh, key=lambda w: w.start), cuts)
    new_edl.source.mediaUrl = media_url
    new_edl.source.hasAudio = True
    new_edl.waveform = WaveformData(samplesPerSecond=20, peaks=peaks)
    return new_edl


def _summary(count: int, voice: str, sped_up: int, cut_short: int) -> str:
    them = "it" if count == 1 else "them"
    text = f"Rewrote {_count(count, 'narration line')} and re-voiced {them} with {voice}."
    if sped_up:
        was = "was" if sped_up == 1 else "were"
        text += f" {_count(sped_up, 'line')} {was} sped up to fit."
    if cut_short:
        was, it = ("was", "it") if cut_short == 1 else ("were", "them")
        text += (
            f" {_count(cut_short, 'line')} {was} still too long and got cut off."
            f" Give {it} fewer words to hear {it} in full."
        )
    return text


def _drop_old_versions(proj_dir: Path, keep: tuple[Path, ...]) -> None:
    """Keep the newest few rewrites, which is as far back as undo reaches them."""
    versions = sorted(
        (path for path in proj_dir.iterdir() if NARRATION_MEDIA_RE.match(path.name)),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for old in versions[_KEPT_VERSIONS:]:
        if old in keep:
            continue
        old.unlink(missing_ok=True)
        old.with_suffix(".wav").unlink(missing_ok=True)


def rewrite_project_narration(
    proj_dir: Path,
    edl: ProjectEDL,
    lines: list[dict[str, Any]],
    voice: NarrationVoice | None = None,
) -> RewriteOutcome:
    """Voice the new lines and put them in the project's audio and transcript.

    ``lines`` are the checked ``{start, end, text}`` items from the
    ``rewrite_narration`` tool. Everything is built in a scratch folder and
    moved into place at the end, so a failure leaves the project as it was
    and raises ``NarrationRewriteError`` with a message for the user. The
    caller saves the returned EDL.
    """
    proj_dir = Path(proj_dir)
    voice = voice or NarrationVoice()
    video_path, audio_path = project_media_paths(proj_dir, edl.source.mediaUrl)
    if not video_path.is_file():
        raise NarrationRewriteError(
            "This project's video file is missing, so its narration can't be changed. "
            "Open the project again or re-upload the recording."
        )
    lines = sorted(lines, key=lambda line: (line["start"], line["end"]))
    duration = float(edl.source.duration)
    kept = [word for word in edl.words if not _inside(word, lines)]
    token = uuid.uuid4().hex[:8]
    work_dir = proj_dir / f".narration-{token}"
    final_video = proj_dir / f"narration-{token}.mp4"
    final_audio = final_video.with_suffix(".wav")

    try:
        work_dir.mkdir()

        def _voice(index: int) -> tuple[str, np.ndarray]:
            line_wav = work_dir / f"line_{index}.wav"
            engine = _speak(lines[index]["text"], line_wav, voice)
            return engine, _trim_dead_air(_load_wav_samples(line_wav))

        try:
            workers = _ELEVENLABS_WORKERS if voice.elevenlabs_voice_id else _VOICING_WORKERS
            with ThreadPoolExecutor(max_workers=workers) as pool:
                voiced = list(pool.map(_voice, range(len(lines))))
        except Exception as exc:
            logger.warning("Voicing a rewritten line failed for %s: %s", edl.projectId, exc)
            who = "ElevenLabs" if voice.elevenlabs_voice_id else "The built-in voice"
            tip = (
                " If it keeps failing, check the ElevenLabs key and your voice in Voiceover."
                if voice.elevenlabs_voice_id
                else ""
            )
            raise NarrationRewriteError(
                f"{who} couldn't voice the new narration, so nothing was changed. "
                f"Try again in a moment.{tip}"
            ) from exc
        if any(clip.size == 0 for _engine, clip in voiced):
            raise NarrationRewriteError(
                "The new narration came out silent, so nothing was changed. Try again in a moment."
            )

        engines = {engine for engine, _clip in voiced}
        track = _read_track(audio_path, video_path, duration, work_dir)
        edges = _audio_edges(track, lines, kept, duration)
        placed: list[_Placed] = []
        sped_up = cut_short = 0
        for index, (line, (_engine, clip)) in enumerate(zip(lines, voiced)):
            audio_start, audio_end = edges[index]
            room = _room_end(index, lines, edges, kept, duration) - audio_start
            clip, fast, short = _fit(clip, audio_end - audio_start, room, work_dir, f"fit_{index}")
            sped_up += fast
            cut_short += short
            spoken_end = round(audio_start + clip.size / float(SAMPLE_RATE), 3)
            placed.append(
                _Placed(
                    float(line["start"]), float(line["end"]),
                    audio_start, audio_end, spoken_end, line["text"], clip,
                )
            )

        for line in placed:
            _lay_in(track, line)
        work_audio = work_dir / "audio.wav"
        work_video = work_dir / "video.mp4"
        _write_track(work_audio, track)
        shutil.copyfile(video_path, work_video)
        _mux_audio_to_video(work_video, work_audio)
        new_edl = _rewritten_edl(
            edl,
            placed,
            f"/media/{edl.projectId}/{final_video.name}",
            compute_waveform_peaks(work_audio, samples_per_second=20),
        )
        os.replace(work_audio, final_audio)
        try:
            os.replace(work_video, final_video)
        except OSError:
            final_audio.unlink(missing_ok=True)
            raise
    except NarrationRewriteError:
        raise
    except Exception as exc:
        logger.warning("Narration rewrite failed for %s: %s", edl.projectId, exc)
        raise NarrationRewriteError(
            "The new narration couldn't be joined to the video, so nothing was changed. "
            "Try again in a moment."
        ) from exc
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    _drop_old_versions(proj_dir, (final_video, video_path))
    if "elevenlabs" in engines:
        spoken_by = voice.name
    elif "tones" in engines:
        spoken_by = PLACEHOLDER_VOICE
    else:
        spoken_by = BUILT_IN_VOICE
    return RewriteOutcome(
        edl=new_edl,
        summary=_summary(len(placed), spoken_by, sped_up, cut_short),
        lines=len(placed),
        sped_up=sped_up,
        cut_short=cut_short,
    )


__all__ = [
    "BUILT_IN_VOICE",
    "NarrationRewriteError",
    "NarrationVoice",
    "RewriteOutcome",
    "rewrite_project_narration",
]
