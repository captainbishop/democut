"""Music, effects and voice mixed on the export's timeline.

Everything here works in output time, the clock of the finished video after
cuts and sped-up pauses. ``frontend/src/engine/sound.ts`` runs the same
schedule and gain curves for the preview (parity-tested).
"""

from __future__ import annotations

import math
import os
import subprocess
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np

from ..models import ProjectEDL
from ..sound_models import SoundDesign
from .analyzer import PlaybackSpan
from .sound_design import (
    BED_IDS,
    DUCK,
    KEY_PATTERN,
    LIMITER_CEILING,
    MIN_GAP_SEC,
    SEAM_FADE_SEC,
    SNAP_SEC,
    bed_sound_id,
    effect_sound_id,
    load_sound,
)

Interval = tuple[float, float]
_KIND_ORDER = {"click": 0, "key": 1, "whoosh": 2, "pop": 3}


# --- Timeline -------------------------------------------------------------------


def _span_length(span: PlaybackSpan) -> float:
    return max(0.0, span.end - span.start) / max(1.0, span.speed)


def output_duration(spans: Sequence[PlaybackSpan]) -> float:
    return sum(_span_length(span) for span in spans)


def source_to_output(
    time: float, spans: Sequence[PlaybackSpan], snap: float = 0.0
) -> float | None:
    """Where a source moment lands in the finished video.

    A moment inside a cut or a sped-up pause has no place there. With
    ``snap``, it moves to the start of the next normal stretch when that is
    close enough, which keeps the sound for a title whose first frames
    were cut.
    """
    elapsed = 0.0
    for span in spans:
        if not span.muted:
            if span.start <= time < span.end:
                return elapsed + (time - span.start) / max(1.0, span.speed)
            if time < span.start:
                return elapsed if span.start - time <= snap else None
        elif time < span.start:
            return None
        elapsed += _span_length(span)
    return None


def speech_intervals(words: Iterable[Any], spans: Sequence[PlaybackSpan]) -> list[Interval]:
    """Stretches of the finished video where someone is speaking.

    Words closer together than the merge gap count as one stretch, so the
    music does not rise and fall between them.
    """
    pieces: list[Interval] = []
    elapsed = 0.0
    kept = [word for word in words if not word.cut and word.end > word.start]
    for span in spans:
        if not span.muted:
            for word in kept:
                start, end = max(word.start, span.start), min(word.end, span.end)
                if end > start:
                    pieces.append(
                        (elapsed + (start - span.start), elapsed + (end - span.start))
                    )
        elapsed += _span_length(span)
    pieces.sort()
    merged: list[Interval] = []
    for start, end in pieces:
        if merged and start - merged[-1][1] <= DUCK["mergeGapSec"]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


# --- Curves ---------------------------------------------------------------------


def _ease(x: Any) -> Any:
    return 0.5 - 0.5 * np.cos(np.pi * np.clip(x, 0.0, 1.0))


def duck_envelope_at(time: float, intervals: Sequence[Interval]) -> float:
    """How fully the music is ducked at one moment: 0 not at all, 1 fully.

    The music is already down when the first word starts, holds a moment
    after the last one, then comes back up slowly.
    """
    attack, hold, release = DUCK["attackSec"], DUCK["holdSec"], DUCK["releaseSec"]
    level = 0.0
    for start, end in intervals:
        if time < start - attack or time > end + hold + release:
            continue
        if time < start:
            value = float(_ease((time - (start - attack)) / attack))
        elif time <= end + hold:
            value = 1.0
        else:
            value = float(_ease((end + hold + release - time) / release))
        level = max(level, value)
    return level


def duck_envelope(
    intervals: Sequence[Interval], frames: int, sample_rate: int
) -> np.ndarray:
    """``duck_envelope_at`` for every sample of the export."""
    attack, hold, release = DUCK["attackSec"], DUCK["holdSec"], DUCK["releaseSec"]
    envelope = np.zeros(frames, dtype=np.float32)
    for start, end in intervals:
        first = max(0, int(math.floor((start - attack) * sample_rate)))
        last = min(frames, int(math.ceil((end + hold + release) * sample_rate)) + 1)
        if last <= first:
            continue
        t = np.arange(first, last) / sample_rate
        rise = _ease((t - (start - attack)) / attack)
        fall = _ease((end + hold + release - t) / release)
        shape = np.where(t < start, rise, np.where(t <= end + hold, 1.0, fall))
        envelope[first:last] = np.maximum(envelope[first:last], shape)
    return envelope


def fade_at(time: float, total: float, fade_in: float, fade_out: float) -> float:
    level = 1.0
    if fade_in > 0.0:
        level *= float(_ease(time / fade_in))
    if fade_out > 0.0:
        level *= float(_ease((total - time) / fade_out))
    return level


def music_gain_at(
    time: float, sound: SoundDesign, total: float, intervals: Sequence[Interval]
) -> float:
    """The music's gain at one moment: volume, fades and ducking together."""
    music = sound.music
    duck = music.duck * duck_envelope_at(time, intervals) if voice_is_heard(sound) else 0.0
    return music.volume * fade_at(time, total, music.fadeIn, music.fadeOut) * (1.0 - duck)


def music_gain_curve(
    sound: SoundDesign, intervals: Sequence[Interval], frames: int, sample_rate: int
) -> np.ndarray:
    """``music_gain_at`` for every sample of the export."""
    music = sound.music
    total = frames / sample_rate
    t = np.arange(frames) / sample_rate
    gain = np.full(frames, music.volume, dtype=np.float32)
    if music.fadeIn > 0.0:
        gain *= _ease(t / music.fadeIn).astype(np.float32)
    if music.fadeOut > 0.0:
        gain *= _ease((total - t) / music.fadeOut).astype(np.float32)
    if voice_is_heard(sound) and music.duck > 0.0:
        gain *= 1.0 - music.duck * duck_envelope(intervals, frames, sample_rate)
    return gain


# --- What plays -----------------------------------------------------------------


def voice_is_heard(sound: SoundDesign) -> bool:
    return not sound.voice.muted and sound.voice.volume > 0.0


def music_is_on(sound: SoundDesign) -> bool:
    music = sound.music
    if music.muted or music.volume <= 0.0:
        return False
    if music.track == "upload":
        return bool(music.file)
    return music.track in BED_IDS


def effects_are_on(sound: SoundDesign) -> bool:
    effects = sound.effects
    return (
        effects.enabled
        and effects.volume > 0.0
        and (effects.clicks or effects.typing or effects.whoosh or effects.pop)
    )


def sound_changes_export(sound: SoundDesign) -> bool:
    """False for the default sound, which leaves the export's audio as it was."""
    voice = sound.voice
    return (
        voice.muted
        or abs(voice.volume - 1.0) > 1e-9
        or music_is_on(sound)
        or effects_are_on(sound)
    )


def _field(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def build_sound_events(
    sound: SoundDesign,
    spans: Sequence[PlaybackSpan],
    *,
    zooms: Iterable[Any] = (),
    chapters: Iterable[Any] = (),
    pointer_events: Iterable[Any] = (),
    cards: Iterable[Any] = (),
) -> list[dict[str, Any]]:
    """Every effect the export plays: ``{"t", "kind", "variant"}`` in output time."""
    if not effects_are_on(sound):
        return []
    effects = sound.effects
    wanted: list[tuple[float, str, float]] = []
    for event in pointer_events:
        kind, time = _field(event, "kind"), _field(event, "t")
        if not isinstance(time, (int, float)):
            continue
        if kind == "click" and effects.clicks:
            wanted.append((float(time), "click", 0.0))
        elif kind == "key" and effects.typing:
            wanted.append((float(time), "key", 0.0))
    if effects.whoosh:
        for zoom in zooms:
            if _field(zoom, "enabled", True):
                wanted.append((float(_field(zoom, "start", 0.0)), "whoosh", SNAP_SEC))
        for card in cards:
            start = _field(card, "start")
            if isinstance(start, (int, float)) and _field(card, "enabled", True):
                wanted.append((float(start), "whoosh", SNAP_SEC))
    if effects.pop:
        for chapter in chapters:
            if _field(chapter, "enabled", True):
                wanted.append((float(_field(chapter, "time", 0.0)), "pop", SNAP_SEC))

    placed: list[tuple[float, int, str]] = []
    for time, kind, snap in wanted:
        at = source_to_output(time, spans, snap)
        if at is not None:
            placed.append((at, _KIND_ORDER[kind], kind))
    placed.sort()

    events: list[dict[str, Any]] = []
    last: dict[str, float] = {}
    keys = 0
    for at, _order, kind in placed:
        # Two sounds of one kind on top of each other read as a glitch.
        if kind in last and at - last[kind] < MIN_GAP_SEC[kind]:
            continue
        last[kind] = at
        variant = 0
        if kind == "key":
            variant = KEY_PATTERN[keys % len(KEY_PATTERN)]
            keys += 1
        events.append({"t": at, "kind": kind, "variant": variant})
    return events


def sound_events_for(edl: ProjectEDL, spans: Sequence[PlaybackSpan]) -> list[dict[str, Any]]:
    """The effect schedule for a project, reading the optional pointer track and cards."""
    pointer = getattr(edl, "pointer", None)
    return build_sound_events(
        edl.sound,
        spans,
        zooms=edl.zoomKeyframes,
        chapters=edl.chapters,
        pointer_events=_field(pointer, "events", None) or (),
        cards=getattr(edl, "cards", None) or (),
    )


# --- Mixing ---------------------------------------------------------------------


def soften_seam(samples: np.ndarray, sample_rate: int) -> np.ndarray:
    """Fade both ends of an uploaded track so it can repeat without a click."""
    count = min(int(SEAM_FADE_SEC * sample_rate), samples.shape[0] // 2)
    if count <= 0:
        return samples
    ramp = _ease(np.arange(count) / count).astype(np.float32)[:, None]
    softened = samples.copy()
    softened[:count] *= ramp
    softened[-count:] *= ramp[::-1]
    return softened


def loop_to_length(samples: np.ndarray, frames: int) -> np.ndarray:
    if samples.shape[0] == 0:
        return np.zeros((frames, 2), dtype=np.float32)
    return samples[np.arange(frames) % samples.shape[0]]


def limit(mix: np.ndarray, sample_rate: int, ceiling: float = LIMITER_CEILING) -> np.ndarray:
    """Hold peaks under the ceiling by turning the mix down around them.

    The gain is worked out per millisecond and reaches its low point before
    the peak arrives, so nothing is flattened and no click is added.
    """
    if mix.shape[0] == 0 or float(np.max(np.abs(mix))) <= ceiling:
        return mix
    block = max(1, sample_rate // 1000)
    blocks = int(math.ceil(mix.shape[0] / block))
    padded = np.zeros(blocks * block, dtype=np.float32)
    padded[: mix.shape[0]] = np.max(np.abs(mix), axis=1)
    peaks = padded.reshape(blocks, block).max(axis=1)
    gain = np.minimum(1.0, ceiling / np.maximum(peaks, 1e-9))

    # The smoothed gain at a block and at both its neighbours stays at or
    # under what that block needs, as the minimum reaches one block further
    # than the average does.
    reach = 5
    lowest = np.pad(gain, reach + 1, mode="edge")
    windows = np.lib.stride_tricks.sliding_window_view(lowest, 2 * (reach + 1) + 1)
    held = np.pad(windows.min(axis=1), reach, mode="edge")
    smooth = np.convolve(held, np.full(2 * reach + 1, 1.0 / (2 * reach + 1)), mode="valid")

    centres = (np.arange(blocks) + 0.5) * block
    per_sample = np.interp(np.arange(mix.shape[0]), centres, smooth).astype(np.float32)
    return np.clip(mix * per_sample[:, None], -ceiling, ceiling)


def mix_tracks(
    sound: SoundDesign,
    frames: int,
    sample_rate: int,
    *,
    voice: np.ndarray | None = None,
    music: np.ndarray | None = None,
    intervals: Sequence[Interval] = (),
    events: Sequence[dict[str, Any]] = (),
    effects: dict[str, np.ndarray] | None = None,
) -> np.ndarray:
    """Voice, music and effects as one stereo track of ``frames`` samples."""
    mix = np.zeros((frames, 2), dtype=np.float32)
    if voice is not None and voice_is_heard(sound):
        count = min(frames, voice.shape[0])
        mix[:count] += voice[:count] * np.float32(sound.voice.volume)
    if music is not None and music_is_on(sound):
        gain = music_gain_curve(sound, intervals, frames, sample_rate)
        mix += loop_to_length(music, frames) * gain[:, None]
    if effects and effects_are_on(sound):
        level = np.float32(sound.effects.volume)
        for event in events:
            clip = effects.get(effect_sound_id(sound.effects.pack, event["kind"], event["variant"]))
            start = int(round(event["t"] * sample_rate))
            if clip is None or start >= frames or start < 0:
                continue
            count = min(clip.shape[0], frames - start)
            mix[start : start + count] += clip[:count] * level
    return limit(mix, sample_rate)


# --- Files ----------------------------------------------------------------------


def _decode(ffmpeg: str, path: Path, sample_rate: int, max_sec: float | None = None) -> np.ndarray:
    cmd = [ffmpeg, "-v", "error", "-i", str(path)]
    if max_sec is not None:
        cmd.extend(["-t", f"{max_sec:.3f}"])
    cmd.extend(["-vn", "-f", "f32le", "-ac", "2", "-ar", str(sample_rate), "pipe:1"])
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"FFmpeg could not read {path.name}: {proc.stderr.decode(errors='replace')[-400:]}"
        )
    return np.frombuffer(proc.stdout, dtype="<f4").reshape(-1, 2).copy()


def _encode(
    ffmpeg: str, samples: np.ndarray, output: Path, sample_rate: int, bitrate: str
) -> None:
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-f", "f32le", "-ar", str(sample_rate), "-ac", "2", "-i", "pipe:0",
        "-c:a", "aac", "-b:a", bitrate, "-ar", str(sample_rate), "-ac", "2",
        str(output),
    ]  # fmt: skip
    proc = subprocess.run(cmd, input=samples.astype("<f4").tobytes(), capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"FFmpeg audio mix failed: {proc.stderr.decode(errors='replace')[-400:]}"
        )


def _music_samples(
    ffmpeg: str, project_dir: Path, sound: SoundDesign, total: float, sample_rate: int
) -> np.ndarray | None:
    if not music_is_on(sound):
        return None
    if sound.music.track != "upload":
        return load_sound(bed_sound_id(sound.music.track), sample_rate)
    path = project_dir / str(sound.music.file)
    if not path.is_file():
        return None
    return soften_seam(_decode(ffmpeg, path, sample_rate, max_sec=total + 1.0), sample_rate)


def mix_export_audio(
    ffmpeg: str,
    project_dir: Path,
    edl: ProjectEDL,
    spans: Sequence[PlaybackSpan],
    voice_path: Path | None,
    output: Path,
    sample_rate: int,
    bitrate: str,
) -> Path:
    """Write the export's audio with music and effects mixed in.

    ``voice_path`` is the edited voice track, or None when the recording has
    no sound. The result replaces ``output``, which may be the same file.
    """
    sound = edl.sound
    total = output_duration(spans)
    frames = max(1, int(round(total * sample_rate)))

    voice = None
    if voice_path is not None and voice_is_heard(sound):
        voice = _decode(ffmpeg, voice_path, sample_rate)
    events = sound_events_for(edl, spans)
    clips = {
        sound_id: load_sound(sound_id, sample_rate)
        for sound_id in {
            effect_sound_id(sound.effects.pack, event["kind"], event["variant"])
            for event in events
        }
    }
    mixed = mix_tracks(
        sound,
        frames,
        sample_rate,
        voice=voice,
        music=_music_samples(ffmpeg, project_dir, sound, total, sample_rate),
        intervals=speech_intervals(edl.words, spans) if voice is not None else (),
        events=events,
        effects=clips,
    )
    staging = output.with_name(f"mix-{output.name}")
    try:
        _encode(ffmpeg, mixed, staging, sample_rate, bitrate)
        os.replace(staging, output)
    finally:
        staging.unlink(missing_ok=True)
    return output


MUSIC_UPLOAD_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg"}
MUSIC_UPLOAD_MAX_BYTES = 30 * 1024 * 1024
MUSIC_UPLOAD_MAX_SEC = 600
_MUSIC_MIN_SEC = 1.0


def store_uploaded_music(ffmpeg: str, raw: Path, output: Path) -> None:
    """Decode an uploaded track and save it as AAC at the beds' loudness.

    Raises ValueError when the file holds no audio FFmpeg can read.
    """
    cmd = [
        ffmpeg, "-y", "-v", "error", "-i", str(raw),
        "-vn", "-t", str(MUSIC_UPLOAD_MAX_SEC),
        "-af", "loudnorm=I=-20:TP=-2:LRA=11",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
        str(output),
    ]  # fmt: skip
    proc = subprocess.run(cmd, capture_output=True)
    try:
        if proc.returncode != 0 or not output.is_file():
            raise ValueError("not audio")
        head = _decode(ffmpeg, output, 48000, max_sec=_MUSIC_MIN_SEC * 2)
        if head.shape[0] < _MUSIC_MIN_SEC * 48000:
            raise ValueError("too short")
    except (ValueError, RuntimeError) as exc:
        output.unlink(missing_ok=True)
        raise ValueError(str(exc)) from exc
