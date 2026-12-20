"""Built-in music beds and sound effects, synthesized with numpy.

The tables mirror ``frontend/src/engine/sound-design.json`` (parity-tested).
Every sound is generated from fixed seeds, so the same id always gives the
same samples, and written once to a cache folder as a 48 kHz stereo WAV.
The preview fetches these files and the export mixes the same samples.
"""

from __future__ import annotations

import math
import os
import wave
from functools import lru_cache
from pathlib import Path
from typing import Callable

import numpy as np

SAMPLE_RATE = 48000
# Part of the cached file name. Raise it when a sound changes.
SYNTH_VERSION = 1

SOUND_DEFAULTS = {
    "voice": {"volume": 1, "muted": False},
    "music": {
        "track": "none",
        "file": None,
        "volume": 0.25,
        "muted": False,
        "duck": 0.6,
        "fadeIn": 1,
        "fadeOut": 2,
    },
    "effects": {
        "enabled": False,
        "volume": 0.6,
        "pack": "soft",
        "clicks": True,
        "typing": True,
        "whoosh": True,
        "pop": True,
    },
}
SOUND_LIMITS = {
    "voiceVolume": [0, 1.5],
    "musicVolume": [0, 1],
    "effectsVolume": [0, 1],
    "duck": [0, 1],
    "fade": [0, 10],
}
MUSIC_BEDS = [
    {"id": "calm", "label": "Calm", "hint": "Slow warm pad"},
    {"id": "pulse", "label": "Pulse", "hint": "Soft steady pulse"},
    {"id": "bright", "label": "Bright", "hint": "Light plucks"},
    {"id": "deep", "label": "Deep", "hint": "Low, cinematic"},
]
EFFECT_PACKS = [
    {"id": "soft", "label": "Soft", "hint": "Muted taps"},
    {"id": "crisp", "label": "Crisp", "hint": "Sharp mechanical ticks"},
    {"id": "retro", "label": "Retro", "hint": "Arcade blips"},
]
KEY_VARIANTS = 3
KEY_PATTERN = [0, 2, 1, 0, 1, 2, 1, 0, 2, 0, 2, 1]
DUCK = {"attackSec": 0.2, "holdSec": 0.25, "releaseSec": 0.7, "mergeGapSec": 0.5}
MIN_GAP_SEC = {"click": 0.06, "key": 0.045, "whoosh": 0.3, "pop": 0.3}
SNAP_SEC = 0.4
SEAM_FADE_SEC = 0.03
LIMITER_CEILING = 0.85

BED_IDS = tuple(bed["id"] for bed in MUSIC_BEDS)
PACK_IDS = tuple(pack["id"] for pack in EFFECT_PACKS)

# Every bed sits at the same loudness so one volume setting suits them all.
BED_RMS = 0.1
_EFFECT_PEAKS = {"click": 0.5, "key": 0.35, "whoosh": 0.45, "pop": 0.5}
# Square waves carry more energy than the other packs at the same peak, so
# the retro pack is turned down to sit at a similar loudness.
_RETRO_PEAK = 0.5


def bed_sound_id(track: str) -> str:
    return f"bed-{track}"


def effect_sound_id(pack: str, kind: str, variant: int = 0) -> str:
    if kind == "key":
        return f"fx-{pack}-key-{variant % KEY_VARIANTS + 1}"
    return f"fx-{pack}-{kind}"


def sound_ids() -> tuple[str, ...]:
    """Every sound the app can serve, beds first."""
    ids = [bed_sound_id(track) for track in BED_IDS]
    for pack in PACK_IDS:
        ids.append(effect_sound_id(pack, "click"))
        ids.extend(effect_sound_id(pack, "key", v) for v in range(KEY_VARIANTS))
        ids.append(effect_sound_id(pack, "whoosh"))
        ids.append(effect_sound_id(pack, "pop"))
    return tuple(ids)


# --- Building blocks ------------------------------------------------------------


def _ease(x: np.ndarray) -> np.ndarray:
    return 0.5 - 0.5 * np.cos(np.pi * np.clip(x, 0.0, 1.0))


def _hz(midi: float) -> float:
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


def _filter(
    signal: np.ndarray,
    low: float | None = None,
    high: float | None = None,
    order: int = 2,
) -> np.ndarray:
    """Zero-phase filter in the frequency domain.

    It treats the signal as periodic, which is what keeps a loop seamless.
    Short effects are padded with silence by the caller instead.
    """
    spectrum = np.fft.rfft(signal, axis=0)
    freqs = np.fft.rfftfreq(signal.shape[0], 1.0 / SAMPLE_RATE)
    response = np.ones_like(freqs)
    if high is not None:
        response *= 1.0 / np.sqrt(1.0 + (freqs / high) ** (2 * order))
    if low is not None:
        ratio = np.divide(low, freqs, out=np.full_like(freqs, np.inf), where=freqs > 0)
        response *= 1.0 / np.sqrt(1.0 + ratio ** (2 * order))
    if signal.ndim == 2:
        response = response[:, None]
    return np.fft.irfft(spectrum * response, n=signal.shape[0], axis=0)


def _add_wrapped(buffer: np.ndarray, start: int, segment: np.ndarray) -> None:
    """Add a note into a loop, carrying a tail past the end back to the start."""
    total = buffer.shape[0]
    start %= total
    first = min(segment.shape[0], total - start)
    buffer[start : start + first] += segment[:first]
    rest = segment.shape[0] - first
    if rest > 0:
        buffer[:rest] += segment[first : first + rest]


def _pad_note(
    freq: float,
    hold: float,
    attack: float,
    release: float,
    partials: tuple[float, ...],
    rng: np.random.RandomState,
    detune_cents: float = 4.0,
) -> np.ndarray:
    """One sustained note as stereo: two slightly detuned voices, one a side."""
    count = int(round((hold + release) * SAMPLE_RATE))
    t = np.arange(count) / SAMPLE_RATE
    envelope = _ease(t / attack) * _ease((hold + release - t) / release)
    sides = []
    for sign in (-1.0, 1.0):
        tuned = freq * 2.0 ** (sign * detune_cents / 1200.0)
        voice = np.zeros(count)
        for index, level in enumerate(partials, start=1):
            phase = rng.uniform(0.0, 2.0 * math.pi)
            voice += level * np.sin(2.0 * math.pi * tuned * index * t + phase)
        sides.append(voice * envelope)
    left = 0.62 * sides[0] + 0.38 * sides[1]
    right = 0.38 * sides[0] + 0.62 * sides[1]
    return np.stack([left, right], axis=1)


def _pluck(freq: float, length: float, pan: float) -> np.ndarray:
    """A plucked note: upper partials die away faster than the fundamental."""
    count = int(round(length * SAMPLE_RATE))
    t = np.arange(count) / SAMPLE_RATE
    tone = np.zeros(count)
    for index in range(1, 7):
        tone += (
            index**-1.2
            * np.exp(-t * (2.5 + 1.8 * index))
            * np.sin(2.0 * math.pi * freq * index * t)
        )
    tone *= _ease(t / 0.004) * _ease((length - t) / 0.05)
    return np.stack([tone * (0.5 - 0.5 * pan), tone * (0.5 + 0.5 * pan)], axis=1)


def _mono_to_stereo(mono: np.ndarray) -> np.ndarray:
    return np.stack([mono, mono], axis=1)


def _finish_bed(mix: np.ndarray, lowpass: float) -> np.ndarray:
    mix = _filter(mix, low=28.0, high=lowpass, order=2)
    mix -= mix.mean(axis=0)
    rms = float(np.sqrt(np.mean(mix**2)))
    return (mix * (BED_RMS / max(rms, 1e-9))).astype(np.float32)


# --- Music beds -----------------------------------------------------------------


def _bed_calm() -> np.ndarray:
    chord_sec = 6.0
    chords = [(48, 55, 59, 64), (45, 52, 55, 60), (41, 48, 57, 64), (43, 50, 57, 59)]
    rng = np.random.RandomState(11)
    mix = np.zeros((int(round(chord_sec * len(chords) * SAMPLE_RATE)), 2))
    for index, chord in enumerate(chords):
        start = int(round(index * chord_sec * SAMPLE_RATE))
        for midi in chord:
            note = _pad_note(_hz(midi), chord_sec, 2.2, 2.6, (1.0, 0.4, 0.18, 0.08), rng)
            _add_wrapped(mix, start, note)
    return _finish_bed(mix, 1800.0)


def _bed_pulse() -> np.ndarray:
    beat = 60.0 / 100.0
    chords = [(45, 52, 57, 60), (41, 48, 57, 60), (48, 55, 60, 64), (43, 50, 59, 62)]
    span_beats = 8
    rng = np.random.RandomState(23)
    total = int(round(beat * span_beats * len(chords) * SAMPLE_RATE))
    mix = np.zeros((total, 2))
    pulse_len = 0.55
    t = np.arange(int(round(pulse_len * SAMPLE_RATE))) / SAMPLE_RATE
    pulse_env = _ease(t / 0.012) * np.exp(-t / 0.16) * _ease((pulse_len - t) / 0.05)
    thump_len = 0.3
    tt = np.arange(int(round(thump_len * SAMPLE_RATE))) / SAMPLE_RATE
    thump = (
        np.sin(2.0 * math.pi * (46.0 * tt + 14.0 * 0.05 * (1.0 - np.exp(-tt / 0.05))))
        * _ease(tt / 0.01)
        * np.exp(-tt / 0.09)
        * _ease((thump_len - tt) / 0.04)
    )
    for index, chord in enumerate(chords):
        chord_start = index * span_beats * beat
        for midi in chord:
            note = _pad_note(
                _hz(midi), span_beats * beat, 0.5, 0.9, (1.0, 0.3, 0.1), rng
            )
            _add_wrapped(mix, int(round(chord_start * SAMPLE_RATE)), 0.45 * note)
        for step in range(span_beats * 2):
            on_beat = step % 2 == 0
            freq = _hz(chord[0] + 12 if on_beat else chord[1] + 12)
            tone = (
                np.sin(2.0 * math.pi * freq * t)
                + 0.45 * np.sin(2.0 * math.pi * 2.0 * freq * t)
                + 0.2 * np.sin(2.0 * math.pi * 3.0 * freq * t)
            ) * pulse_env
            pan = -0.2 if on_beat else 0.2
            level = 1.0 if on_beat else 0.7
            stereo = np.stack([tone * (0.5 - 0.5 * pan), tone * (0.5 + 0.5 * pan)], axis=1)
            start = int(round((chord_start + step * beat / 2.0) * SAMPLE_RATE))
            _add_wrapped(mix, start, 2.2 * level * stereo)
            if step % 4 == 0:
                _add_wrapped(mix, start, 0.9 * _mono_to_stereo(thump))
    return _finish_bed(mix, 2500.0)


def _bed_bright() -> np.ndarray:
    beat = 60.0 / 110.0
    chords = [(60, 64, 67, 72), (59, 62, 67, 71), (57, 60, 64, 69), (57, 60, 65, 69)]
    order = (0, 1, 2, 3, 2, 1, 2, 3, 0, 2, 1, 3, 2, 1, 2, 1)
    span_beats = 8
    rng = np.random.RandomState(37)
    total = int(round(beat * span_beats * len(chords) * SAMPLE_RATE))
    mix = np.zeros((total, 2))
    for index, chord in enumerate(chords):
        chord_start = index * span_beats * beat
        for midi in (chord[0] - 12, chord[2] - 12):
            note = _pad_note(_hz(midi), span_beats * beat, 0.8, 1.2, (1.0, 0.25), rng)
            _add_wrapped(mix, int(round(chord_start * SAMPLE_RATE)), 0.16 * note)
        for step, pick in enumerate(order):
            level = 1.0 if step % 4 == 0 else 0.72
            pan = 0.3 if step % 2 else -0.3
            note = _pluck(_hz(chord[pick] + 12), 1.4, pan)
            start = int(round((chord_start + step * beat / 2.0) * SAMPLE_RATE))
            _add_wrapped(mix, start, level * note)
    return _finish_bed(mix, 5000.0)


def _bed_deep() -> np.ndarray:
    chord_sec = 6.0
    chords = [(38, 45, 53), (34, 41, 50), (41, 48, 57), (36, 43, 52)]
    rng = np.random.RandomState(53)
    total = int(round(chord_sec * len(chords) * SAMPLE_RATE))
    mix = np.zeros((total, 2))
    boom_len = 3.0
    t = np.arange(int(round(boom_len * SAMPLE_RATE))) / SAMPLE_RATE
    boom = (
        np.sin(2.0 * math.pi * (42.0 * t + 28.0 * 0.12 * (1.0 - np.exp(-t / 0.12))))
        * _ease(t / 0.015)
        * np.exp(-t / 0.9)
        * _ease((boom_len - t) / 0.4)
    )
    for index, chord in enumerate(chords):
        start = int(round(index * chord_sec * SAMPLE_RATE))
        for midi in chord:
            note = _pad_note(
                _hz(midi), chord_sec, 2.6, 3.0, (1.0, 0.5, 0.25, 0.12, 0.06), rng, 6.0
            )
            _add_wrapped(mix, start, note)
        if index % 2 == 0:
            _add_wrapped(mix, start, 2.2 * _mono_to_stereo(boom))
    # A faint band of noise that swells twice a loop, for air above the drone.
    air = _filter(rng.standard_normal((total, 2)), low=300.0, high=1500.0, order=2)
    swell = 0.5 - 0.5 * np.cos(2.0 * math.pi * 2.0 * np.arange(total) / total)
    pad_rms = float(np.sqrt(np.mean(mix**2)))
    air_rms = float(np.sqrt(np.mean(air**2)))
    mix += air * swell[:, None] * (0.05 * pad_rms / max(air_rms, 1e-9))
    return _finish_bed(mix, 700.0)


_BEDS: dict[str, Callable[[], np.ndarray]] = {
    "calm": _bed_calm,
    "pulse": _bed_pulse,
    "bright": _bed_bright,
    "deep": _bed_deep,
}


# --- Effects --------------------------------------------------------------------

_KEY_PITCH = (1.0, 1.09, 0.93)


def _time(length: float) -> np.ndarray:
    return np.arange(int(round(length * SAMPLE_RATE))) / SAMPLE_RATE


def _decay(t: np.ndarray, attack: float, tau: float) -> np.ndarray:
    return _ease(t / attack) * np.exp(-t / tau)


def _square(phase: np.ndarray) -> np.ndarray:
    return np.where(np.sin(phase) >= 0.0, 1.0, -1.0)


def _sweep_phase(t: np.ndarray, start: float, end: float) -> np.ndarray:
    """Phase of a tone gliding from one pitch to another over the whole length."""
    freqs = start * (end / start) ** (t / max(t[-1], 1e-9))
    return 2.0 * math.pi * np.cumsum(freqs) / SAMPLE_RATE


def _noise(seed: int, count: int) -> np.ndarray:
    return np.random.RandomState(seed).standard_normal(count)


def _finish_effect(
    mono: np.ndarray, peak: float, lowpass: float, highpass: float = 60.0
) -> np.ndarray:
    # Silence either side keeps the periodic filter from wrapping the tail.
    pad = int(0.05 * SAMPLE_RATE)
    padded = np.concatenate([np.zeros(pad), mono, np.zeros(pad)])
    shaped = _filter(padded, low=highpass, high=lowpass, order=3)[pad : pad + mono.shape[0]]
    t = np.arange(shaped.shape[0]) / SAMPLE_RATE
    length = shaped.shape[0] / SAMPLE_RATE
    shaped = shaped * _ease(t / 0.0015) * _ease((length - t) / 0.004)
    shaped = shaped * (peak / max(float(np.max(np.abs(shaped))), 1e-9))
    return _mono_to_stereo(shaped).astype(np.float32)


def _click(pack: str) -> np.ndarray:
    if pack == "soft":
        t = _time(0.07)
        tone = 0.8 * np.sin(_sweep_phase(t, 900.0, 500.0)) * _decay(t, 0.001, 0.009)
        body = 0.6 * np.sin(2.0 * math.pi * 190.0 * t) * _decay(t, 0.002, 0.022)
        return _finish_effect(tone + body, _EFFECT_PEAKS["click"], 3500.0)
    if pack == "crisp":
        t = _time(0.04)
        tick = _filter(_noise(101, t.shape[0]), low=1800.0, high=5000.0) * _decay(
            t, 0.0004, 0.0035
        )
        ping = 0.5 * np.sin(2.0 * math.pi * 2600.0 * t) * _decay(t, 0.0005, 0.007)
        return _finish_effect(
            tick / np.max(np.abs(tick)) + ping, _EFFECT_PEAKS["click"], 6500.0, 400.0
        )
    t = _time(0.055)
    blip = _square(2.0 * math.pi * 988.0 * t) * _decay(t, 0.001, 0.02)
    return _finish_effect(
        np.round(blip * 12.0) / 12.0, _RETRO_PEAK * _EFFECT_PEAKS["click"], 6000.0
    )


def _key(pack: str, variant: int) -> np.ndarray:
    pitch = _KEY_PITCH[variant % KEY_VARIANTS]
    if pack == "soft":
        t = _time(0.05)
        body = np.sin(2.0 * math.pi * 330.0 * pitch * t) * _decay(t, 0.001, 0.012)
        tap = _filter(_noise(211 + variant, t.shape[0]), high=1600.0) * _decay(
            t, 0.0005, 0.005
        )
        return _finish_effect(
            body + 0.5 * tap / np.max(np.abs(tap)), _EFFECT_PEAKS["key"], 3000.0
        )
    if pack == "crisp":
        t = _time(0.032)
        tick = _filter(
            _noise(307 + variant, t.shape[0]), low=2400.0 * pitch, high=5000.0
        ) * _decay(t, 0.0003, 0.0025)
        ring = 0.4 * np.sin(2.0 * math.pi * 1900.0 * pitch * t) * _decay(t, 0.0004, 0.005)
        return _finish_effect(
            tick / np.max(np.abs(tick)) + ring, _EFFECT_PEAKS["key"], 6500.0, 500.0
        )
    t = _time(0.03)
    blip = _square(2.0 * math.pi * 1320.0 * pitch * t) * _decay(t, 0.0008, 0.012)
    return _finish_effect(
        np.round(blip * 12.0) / 12.0, _RETRO_PEAK * _EFFECT_PEAKS["key"], 6000.0
    )


def _swept_noise(
    seed: int, length: float, low: float, high: float, first: float, last: float, width: float
) -> np.ndarray:
    """Noise whose pitch rises: narrow bands, each loudest a little later."""
    t = _time(length)
    noise = _noise(seed, t.shape[0])
    bands = 8
    out = np.zeros(t.shape[0])
    for index in range(bands):
        centre = low * (high / low) ** (index / (bands - 1))
        band = _filter(noise, low=centre / 1.25, high=centre * 1.25, order=3)
        peak_at = first + (last - first) * index / (bands - 1)
        out += band / max(float(np.std(band)), 1e-9) * np.exp(
            -0.5 * ((t - peak_at) / width) ** 2
        )
    return out * _ease(t / (0.25 * length)) * _ease((length - t) / (0.45 * length))


def _whoosh(pack: str) -> np.ndarray:
    if pack == "soft":
        body = _swept_noise(401, 0.5, 250.0, 2200.0, 0.12, 0.34, 0.09)
        return _finish_effect(body, _EFFECT_PEAKS["whoosh"], 4000.0, 120.0)
    if pack == "crisp":
        body = _swept_noise(409, 0.34, 600.0, 4800.0, 0.06, 0.2, 0.055)
        return _finish_effect(body, _EFFECT_PEAKS["whoosh"], 6500.0, 300.0)
    t = _time(0.26)
    glide = _square(_sweep_phase(t, 180.0, 1100.0))
    shape = _ease(t / 0.08) * _ease((0.26 - t) / 0.12)
    return _finish_effect(
        np.round(glide * shape * 10.0) / 10.0, 0.7 * _RETRO_PEAK * _EFFECT_PEAKS["whoosh"], 5000.0
    )


def _pop(pack: str) -> np.ndarray:
    if pack == "soft":
        t = _time(0.12)
        phase = _sweep_phase(t, 360.0, 640.0)
        tone = (np.sin(phase) + 0.2 * np.sin(2.0 * phase)) * _decay(t, 0.003, 0.028)
        return _finish_effect(tone, _EFFECT_PEAKS["pop"], 3500.0)
    if pack == "crisp":
        t = _time(0.085)
        tone = np.sin(_sweep_phase(t, 620.0, 1150.0)) * _decay(t, 0.0015, 0.018)
        tick = _filter(_noise(503, t.shape[0]), low=3000.0, high=5500.0) * _decay(
            t, 0.0003, 0.002
        )
        return _finish_effect(
            tone + 0.25 * tick / np.max(np.abs(tick)), _EFFECT_PEAKS["pop"], 6500.0, 200.0
        )
    t = _time(0.12)
    pitch = np.where(t < 0.045, 660.0, 990.0)
    tone = _square(2.0 * math.pi * np.cumsum(pitch) / SAMPLE_RATE)
    shape = np.where(t < 0.045, 1.0, np.exp(-(t - 0.045) / 0.03)) * _ease(t / 0.001)
    return _finish_effect(
        np.round(tone * shape * 12.0) / 12.0, _RETRO_PEAK * _EFFECT_PEAKS["pop"], 6000.0
    )


def synthesize(sound_id: str) -> np.ndarray:
    """Samples for one sound as float32, shape (frames, 2), at 48 kHz."""
    parts = sound_id.split("-")
    if parts[0] == "bed" and len(parts) == 2 and parts[1] in _BEDS:
        return _BEDS[parts[1]]()
    if parts[0] == "fx" and len(parts) >= 3 and parts[1] in PACK_IDS:
        pack, kind = parts[1], parts[2]
        if kind == "click" and len(parts) == 3:
            return _click(pack)
        if kind == "whoosh" and len(parts) == 3:
            return _whoosh(pack)
        if kind == "pop" and len(parts) == 3:
            return _pop(pack)
        if kind == "key" and len(parts) == 4 and parts[3] in ("1", "2", "3"):
            return _key(pack, int(parts[3]) - 1)
    raise KeyError(f"Unknown sound '{sound_id}'")


# --- Cache ----------------------------------------------------------------------


def sound_cache_dir() -> Path:
    override = (os.environ.get("DEMOCUT_SOUND_CACHE_DIR") or "").strip()
    if override:
        return Path(override)
    data_root = (os.environ.get("DEMOCUT_DATA_DIR") or "").strip()
    root = Path(data_root) if data_root else Path(__file__).resolve().parents[2] / "data"
    return root / "sounds"


def _write_wav(path: Path, samples: np.ndarray) -> None:
    pcm = np.clip(np.round(samples * 32767.0), -32768, 32767).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the target and moved into place, so a request that
    # arrives while it is being written never reads half a file.
    staging = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with wave.open(str(staging), "wb") as handle:
            handle.setnchannels(2)
            handle.setsampwidth(2)
            handle.setframerate(SAMPLE_RATE)
            handle.writeframes(pcm.tobytes())
        os.replace(staging, path)
    finally:
        staging.unlink(missing_ok=True)


def _read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as handle:
        frames = handle.readframes(handle.getnframes())
    return (np.frombuffer(frames, dtype="<i2").reshape(-1, 2) / 32767.0).astype(np.float32)


def sound_path(sound_id: str) -> Path:
    """The cached WAV for a sound, generated on first use."""
    if sound_id not in sound_ids():
        raise KeyError(f"Unknown sound '{sound_id}'")
    path = sound_cache_dir() / f"{sound_id}.v{SYNTH_VERSION}.wav"
    if not path.is_file():
        _write_wav(path, synthesize(sound_id))
    return path


@lru_cache(maxsize=64)
def _load_cached(path: str, sample_rate: int) -> np.ndarray:
    samples = _read_wav(Path(path))
    if sample_rate != SAMPLE_RATE:
        samples = resample(samples, SAMPLE_RATE, sample_rate)
    samples.setflags(write=False)
    return samples


def load_sound(sound_id: str, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Samples as served to the preview, at the export's sample rate."""
    return _load_cached(str(sound_path(sound_id)), sample_rate)


def resample(samples: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    """Linear resampling. The sounds carry little above 8 kHz, so it is enough."""
    if source_rate == target_rate:
        return samples
    count = int(round(samples.shape[0] * target_rate / source_rate))
    positions = np.arange(count) * (source_rate / target_rate)
    base = np.arange(samples.shape[0])
    return np.stack(
        [np.interp(positions, base, samples[:, ch]) for ch in range(samples.shape[1])],
        axis=1,
    ).astype(np.float32)
