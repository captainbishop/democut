from __future__ import annotations

import os
import subprocess
import tempfile
import time
import wave
from pathlib import Path
from typing import Literal

import httpx
import numpy as np

from ..models import ProjectEDL, WaveformData
from .analyzer import analyze_transcript
from .ffmpeg_utils import (
    compute_waveform_peaks,
    extract_mono_wav,
    probe_video,
    project_media_paths,
    resolve_ffmpeg,
)
from .transcribe import transcribe_audio

ELEVENLABS_VOICES_URL = "https://api.elevenlabs.io/v1/voices"
ELEVENLABS_VOICE_ADD_URL = "https://api.elevenlabs.io/v1/voices/add"
ELEVENLABS_VOICE_DELETE_URL = "https://api.elevenlabs.io/v1/voices/{voice_id}"
ELEVENLABS_TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
ELEVENLABS_LIST_TIMEOUT_SEC = 6.0
ELEVENLABS_CLONE_TIMEOUT_SEC = 60.0
ELEVENLABS_TTS_TIMEOUT_SEC = 60.0
# The multilingual model keeps a cloned voice closer to its sample than the turbo one.
ELEVENLABS_DEFAULT_MODEL = "eleven_multilingual_v2"
ELEVENLABS_DEFAULT_VOICE_ID = "21m00Tcm4TlvDq8ikWAM"  # Rachel

# Small curated fallback of popular ElevenLabs voices used when the live
# listing is unavailable (offline, unconfigured, or API error).
CURATED_ELEVENLABS_VOICES: list[dict[str, str]] = [
    {"id": "21m00Tcm4TlvDq8ikWAM", "name": "Rachel", "description": "Calm American female narrator", "category": "premade"},
    {"id": "pNInz6obpgDQGcFmaJgB", "name": "Adam", "description": "Deep American male narrator", "category": "premade"},
    {"id": "EXAVITQu4vr4xnSDxMaL", "name": "Bella", "description": "Soft American female narrator", "category": "premade"},
    {"id": "ErXwobaYiN019PkySvjV", "name": "Antoni", "description": "Warm American male narrator", "category": "premade"},
    {"id": "TxGEqnHWrfWFTfGW9XjX", "name": "Josh", "description": "Youthful American male narrator", "category": "premade"},
    {"id": "XB0fDUnXU5powFXDhCwa", "name": "Charlotte", "description": "Poised Swedish-accent female narrator", "category": "premade"},
]

SAMPLE_RATE = 16000
XFADE_SEC = 0.02  # 20ms linear fade edges to avoid clicks and pops
SPLIT_PAUSE_SEC = 0.45  # natural silence pause that splits a continuous take
SPLIT_RMS_THRESHOLD = 0.01
MIN_SEGMENT_SEC = 0.2
DEAD_AIR_THRESHOLD = 0.01
LEAD_IN_SEC = 0.08  # gentle lead-in/tail kept around trimmed speech
FFMPEG_DECODE_TIMEOUT_SEC = 90.0
FFMPEG_MUX_TIMEOUT_SEC = 300.0

PlacementMode = Literal["auto", "replace", "at"]

ALLOWED_AUDIO_EXTENSIONS = {".webm", ".wav", ".mp3", ".m4a", ".ogg"}


# ---------------------------------------------------------------------------
# ElevenLabs voice catalog and text-to-speech
# ---------------------------------------------------------------------------


def _resolve_api_key(api_key: str | None = None) -> str:
    """Return a stripped ElevenLabs API key from the argument or env (never logged)."""
    return ((api_key or "").strip()) or ((os.environ.get("ELEVENLABS_API_KEY") or "").strip())


def _describe_elevenlabs_voice(item: dict) -> str:
    description = str(item.get("description") or "").strip()
    labels = item.get("labels")
    bits: list[str] = []
    if isinstance(labels, dict):
        for field in ("accent", "age", "gender", "descriptive", "use_case"):
            value = str(labels.get(field) or "").strip()
            if value and value.lower() not in ("unknown", "none"):
                bits.append(value)
    label_text = " · ".join(bits)
    if description and label_text:
        return f"{description} ({label_text})"
    return description or label_text or "ElevenLabs voice"


def _parse_elevenlabs_voice_list(payload: dict) -> list[dict[str, str]]:
    voices: list[dict[str, str]] = []
    for item in payload.get("voices", []):
        if not isinstance(item, dict):
            continue
        voice_id = str(item.get("voice_id") or item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        if not voice_id or not name:
            continue
        category = str(item.get("category") or "premade").strip().lower() or "premade"
        voices.append(
            {
                "id": voice_id,
                "name": name,
                "description": _describe_elevenlabs_voice(item),
                "category": category,
            }
        )
    # Put cloned/custom user voices first so freshly cloned voices are front-and-center.
    voices.sort(key=lambda v: (0 if v["category"] == "cloned" else 1))
    return voices


def _extract_elevenlabs_error(response: httpx.Response, fallback: str) -> str:
    """Return a concise, key-free error detail from an ElevenLabs error response."""
    try:
        payload = response.json()
    except Exception:
        return f"{fallback} (HTTP {response.status_code})"
    detail = payload.get("detail") if isinstance(payload, dict) else None
    if isinstance(detail, dict):
        msg = str(detail.get("message") or "").strip()
        if msg:
            return f"{fallback}: {msg}"
    elif isinstance(detail, str) and detail.strip():
        return f"{fallback}: {detail.strip()}"
    return f"{fallback} (HTTP {response.status_code})"


def clone_elevenlabs_voice(
    name: str,
    sample_audio: Path,
    description: str = "",
    remove_background_noise: bool = True,
    api_key: str | None = None,
) -> dict[str, str]:
    """Create an ElevenLabs Instant Voice Clone from an audio sample.

    Decodes the uploaded sample to a clean 16kHz mono WAV first so browser
    ``.webm``/``.ogg``/``.m4a`` recordings always upload cleanly to ElevenLabs
    ``POST /v1/voices/add``. Returns ``{id, name, description, category}``.
    The API key is never logged or echoed in errors.
    """
    key = _resolve_api_key(api_key)
    if not key:
        raise ValueError(
            "ElevenLabs API key is not configured. Set ELEVENLABS_API_KEY or "
            "send the X-ElevenLabs-Api-Key header."
        )
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Voice name is required")
    if len(clean_name) > 80:
        raise ValueError("Voice name must be 80 characters or fewer")

    sample_path = Path(sample_audio)
    if not sample_path.is_file():
        raise ValueError(f"Voice sample '{sample_path.name}' is missing")

    clean_desc = (description or "").strip() or "Cloned in DemoCut Voiceover Studio"
    with tempfile.TemporaryDirectory(prefix="democut-clone-") as tmp:
        clean_wav = Path(tmp) / "voice_sample.wav"
        duration = normalize_uploaded_audio(sample_path, clean_wav)
        if duration < 1.0:
            raise ValueError(
                "Voice sample is too short — record at least 5–10 seconds of clear speech."
            )
        with clean_wav.open("rb") as handle:
            response = httpx.post(
                ELEVENLABS_VOICE_ADD_URL,
                headers={"xi-api-key": key},
                data={
                    "name": clean_name,
                    "description": clean_desc,
                    "remove_background_noise": "true" if remove_background_noise else "false",
                },
                files=[("files", ("voice_sample.wav", handle, "audio/wav"))],
                timeout=ELEVENLABS_CLONE_TIMEOUT_SEC,
            )

    if response.status_code not in (200, 201):
        raise RuntimeError(
            _extract_elevenlabs_error(response, "ElevenLabs voice cloning failed")
        )
    try:
        payload = response.json()
    except Exception as exc:
        raise RuntimeError("ElevenLabs returned an invalid clone response") from exc
    voice_id = str(payload.get("voice_id") or "").strip()
    if not voice_id:
        raise RuntimeError("ElevenLabs did not return a voice_id for the cloned voice")
    return {
        "id": voice_id,
        "name": clean_name,
        "description": clean_desc,
        "category": "cloned",
    }


def delete_elevenlabs_voice(voice_id: str, api_key: str | None = None) -> None:
    """Delete a custom/cloned ElevenLabs voice by ID."""
    key = _resolve_api_key(api_key)
    if not key:
        raise ValueError(
            "ElevenLabs API key is not configured. Set ELEVENLABS_API_KEY or "
            "send the X-ElevenLabs-Api-Key header."
        )
    vid = (voice_id or "").strip()
    if not vid:
        raise ValueError("Voice ID is required")
    response = httpx.delete(
        ELEVENLABS_VOICE_DELETE_URL.format(voice_id=vid),
        headers={"xi-api-key": key},
        timeout=ELEVENLABS_LIST_TIMEOUT_SEC,
    )
    if response.status_code not in (200, 204):
        raise RuntimeError(
            _extract_elevenlabs_error(response, "ElevenLabs voice delete failed")
        )


def list_elevenlabs_voices(api_key: str | None = None) -> tuple[list[dict[str, str]], bool]:
    """List ElevenLabs voices as (voices, configured).

    When a key is available (argument or ``ELEVENLABS_API_KEY`` env var) the
    live ``GET /v1/voices`` listing is tried with a short timeout and parsed
    into ``{id, name, description}`` entries; on any error the curated
    fallback list is returned instead. Without a key the curated list is
    returned with ``configured=False``. The key is never logged or returned.
    """
    key = _resolve_api_key(api_key)
    if not key:
        return [dict(voice) for voice in CURATED_ELEVENLABS_VOICES], False
    try:
        response = httpx.get(
            ELEVENLABS_VOICES_URL,
            headers={"xi-api-key": key},
            timeout=ELEVENLABS_LIST_TIMEOUT_SEC,
        )
        response.raise_for_status()
        voices = _parse_elevenlabs_voice_list(response.json())
        if not voices:
            raise ValueError("ElevenLabs returned an empty voice list")
        return voices, True
    except Exception:
        return [dict(voice) for voice in CURATED_ELEVENLABS_VOICES], True


def synthesize_elevenlabs_audio(
    text: str,
    output_wav: Path,
    voice_id: str | None = None,
    model_id: str | None = None,
    api_key: str | None = None,
) -> Path:
    """Synthesize speech with ElevenLabs TTS and decode it to a 16kHz mono WAV.

    Raises a clean ``ValueError``/``RuntimeError`` on a missing key or API
    error; exception text never contains the API key.
    """
    key = _resolve_api_key(api_key)
    if not key:
        raise ValueError(
            "ElevenLabs API key is not configured. Set ELEVENLABS_API_KEY or "
            "send the X-ElevenLabs-Api-Key header."
        )
    script = (text or "").strip()
    if not script:
        raise ValueError("Voiceover script is empty")

    voice = (voice_id or "").strip() or ELEVENLABS_DEFAULT_VOICE_ID
    model = (model_id or "").strip() or ELEVENLABS_DEFAULT_MODEL
    response = httpx.post(
        ELEVENLABS_TTS_URL.format(voice_id=voice),
        headers={"xi-api-key": key, "Accept": "audio/mpeg", "Content-Type": "application/json"},
        json={
            "text": script,
            "model_id": model,
            "voice_settings": {
                "stability": 0.45,
                "similarity_boost": 0.9,
                "style": 0.0,
                "use_speaker_boost": True,
            },
        },
        timeout=ELEVENLABS_TTS_TIMEOUT_SEC,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"ElevenLabs text-to-speech failed with HTTP {response.status_code}"
        )
    audio_bytes = response.content
    if not audio_bytes:
        raise RuntimeError("ElevenLabs text-to-speech returned empty audio")

    output_wav = Path(output_wav)
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="democut-tts-") as tmp:
        raw_audio = Path(tmp) / "tts.mp3"
        raw_audio.write_bytes(audio_bytes)
        _decode_to_16k_mono(raw_audio, output_wav)
    return output_wav


# ---------------------------------------------------------------------------
# WAV helpers
# ---------------------------------------------------------------------------


def _decode_to_16k_mono(input_path: Path, output_wav: Path) -> None:
    """Decode any audio file into a clean 16kHz mono 16-bit PCM WAV via FFmpeg."""
    ffmpeg = resolve_ffmpeg()
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
        str(output_wav),
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=FFMPEG_DECODE_TIMEOUT_SEC
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Timed out decoding audio with FFmpeg") from exc
    if proc.returncode != 0 or not output_wav.is_file():
        raise RuntimeError(f"FFmpeg audio decode failed: {proc.stderr[-300:]}")


def _load_wav_samples(path: Path) -> np.ndarray:
    """Read a 16-bit PCM WAV as a mono float32 array in [-1, 1] at 16kHz."""
    with wave.open(str(path), "rb") as wf:
        rate = wf.getframerate()
        channels = wf.getnchannels()
        sample_width = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())

    if sample_width != 2:
        raise ValueError(f"Unsupported WAV sample width in '{path.name}'")
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)

    if rate != SAMPLE_RATE:
        with tempfile.TemporaryDirectory(prefix="democut-resample-") as tmp:
            resampled = Path(tmp) / "resampled.wav"
            _decode_to_16k_mono(Path(path), resampled)
            return _load_wav_samples(resampled)
    return samples.copy()


def _write_wav_mono(path: Path, samples: np.ndarray) -> None:
    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())


def _wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wf:
        rate = wf.getframerate()
        frames = wf.getnframes()
    return frames / float(rate) if rate > 0 else 0.0


def _trim_dead_air(
    samples: np.ndarray,
    threshold: float = DEAD_AIR_THRESHOLD,
    lead_sec: float = LEAD_IN_SEC,
    tail_sec: float = LEAD_IN_SEC,
) -> np.ndarray:
    """Trim extreme leading/trailing dead air, keeping a gentle lead-in/tail."""
    if samples.size == 0:
        return samples
    window = max(1, int(round(0.05 * SAMPLE_RATE)))
    n_windows = samples.size // window
    if n_windows == 0:
        return samples
    frames = samples[: n_windows * window].reshape(n_windows, window)
    rms = np.sqrt(np.mean(frames.astype(np.float32) ** 2, axis=1))
    active = np.nonzero(rms > threshold)[0]
    if active.size == 0:
        return samples
    lead = int(round(lead_sec * SAMPLE_RATE))
    tail = int(round(tail_sec * SAMPLE_RATE))
    start = max(0, int(active[0]) * window - lead)
    end = min(samples.size, (int(active[-1]) + 1) * window + tail)
    return samples[start:end].copy()


# ---------------------------------------------------------------------------
# Uploaded human voiceover normalization
# ---------------------------------------------------------------------------


def normalize_uploaded_audio(raw_audio: Path, output_wav: Path) -> float:
    """Convert an uploaded browser recording into a clean 16kHz mono PCM WAV.

    Accepts ``.webm``/``.wav``/``.mp3``/``.m4a``/``.ogg`` via FFmpeg, trims
    extreme leading/trailing dead air conservatively (keeping a gentle 80ms
    lead-in/tail), and returns the final duration in seconds.
    """
    raw_audio = Path(raw_audio)
    output_wav = Path(output_wav)
    if not raw_audio.is_file():
        raise ValueError(f"Voiceover recording '{raw_audio.name}' is missing")
    output_wav.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="democut-vo-") as tmp:
        decoded = Path(tmp) / "decoded.wav"
        _decode_to_16k_mono(raw_audio, decoded)
        samples = _load_wav_samples(decoded)
    if samples.size == 0:
        raise ValueError("Voiceover recording contains no audio")

    trimmed = _trim_dead_air(samples)
    _write_wav_mono(output_wav, trimmed)
    return trimmed.size / float(SAMPLE_RATE)


# ---------------------------------------------------------------------------
# Smart placement onto a project
# ---------------------------------------------------------------------------


def _split_voiceover_segments(
    samples: np.ndarray,
    pause_sec: float = SPLIT_PAUSE_SEC,
    threshold: float = SPLIT_RMS_THRESHOLD,
) -> list[tuple[int, int]]:
    """Split a continuous take on natural silence pauses into (start, end) sample spans."""
    window = max(1, int(round(0.025 * SAMPLE_RATE)))
    n_windows = samples.size // window
    if n_windows == 0:
        return []
    frames = samples[: n_windows * window].reshape(n_windows, window)
    rms = np.sqrt(np.mean(frames.astype(np.float32) ** 2, axis=1))
    loud = rms > threshold

    pause_windows = max(1, int(round(pause_sec * SAMPLE_RATE / window)))
    spans: list[tuple[int, int]] = []
    seg_start: int | None = None
    quiet_run = 0
    for index, is_loud in enumerate(loud):
        if is_loud:
            if seg_start is None:
                seg_start = index
            quiet_run = 0
        elif seg_start is not None:
            quiet_run += 1
            if quiet_run >= pause_windows:
                spans.append((seg_start, index - quiet_run + 1))
                seg_start = None
    if seg_start is not None:
        spans.append((seg_start, n_windows))

    pad = int(round(0.04 * SAMPLE_RATE))
    min_len = int(round(MIN_SEGMENT_SEC * SAMPLE_RATE))
    segments: list[tuple[int, int]] = []
    for win_start, win_end in spans:
        start = max(0, win_start * window - pad)
        end = min(samples.size, win_end * window + pad)
        if end - start >= min_len:
            segments.append((start, end))
    return segments


def _fade_edges(samples: np.ndarray, fade_sec: float = XFADE_SEC) -> np.ndarray:
    """Apply short linear fade-in/out edges so placements never click or pop."""
    fade_n = int(round(fade_sec * SAMPLE_RATE))
    if fade_n <= 0 or samples.size <= fade_n * 2:
        return samples
    faded = samples.copy()
    ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
    faded[:fade_n] *= ramp
    faded[-fade_n:] *= ramp[::-1]
    return faded


def _compose_replace_mode(
    vo_samples: np.ndarray, video_duration: float, start_sec: float = 0.0
) -> np.ndarray:
    """Full track replacement: voiceover across the timeline, silence elsewhere.

    Shorter takes are padded with trailing silence to the video duration; longer
    takes extend the timeline so the video's last frame gets cloned at mux time.
    """
    clip = _fade_edges(vo_samples)
    offset = int(round(max(0.0, start_sec) * SAMPLE_RATE))
    target = int(round(max(0.0, video_duration) * SAMPLE_RATE))
    length = max(target, offset + clip.size)
    track = np.zeros(length, dtype=np.float32)
    track[offset : offset + clip.size] = clip
    return track


def _compose_at_mode(
    original: np.ndarray,
    vo_samples: np.ndarray,
    start_time: float,
    end_time: float | None,
) -> np.ndarray:
    """Place the voiceover clip at a timestamp over the existing audio track.

    The original audio is muted inside the placement region with smooth 20ms
    linear fade-out/fade-in crossfades so there are zero clicks; the tail is
    padded if the clip runs past the end of the video.
    """
    clip = _fade_edges(vo_samples)
    fade_n = int(round(XFADE_SEC * SAMPLE_RATE))
    region_start = max(0.0, float(start_time))
    clip_end = region_start + clip.size / float(SAMPLE_RATE)
    region_end = max(clip_end, float(end_time or 0.0))
    region_start_n = int(round(region_start * SAMPLE_RATE))
    region_end_n = int(round(region_end * SAMPLE_RATE))

    length = max(original.size, region_end_n + fade_n)
    track = np.zeros(length, dtype=np.float32)
    track[: original.size] = original

    # Duck the original around the region with linear crossfades.
    duck_start = max(0, region_start_n - fade_n)
    if region_start_n > duck_start:
        track[duck_start:region_start_n] *= np.linspace(
            1.0, 0.0, region_start_n - duck_start, dtype=np.float32
        )
    track[region_start_n:region_end_n] = 0.0
    restore_end = min(length, region_end_n + fade_n)
    if restore_end > region_end_n:
        track[region_end_n:restore_end] *= np.linspace(
            0.0, 1.0, restore_end - region_end_n, dtype=np.float32
        )

    # Lay the clip into the muted region.
    clip_end_n = min(length, region_start_n + clip.size)
    if clip_end_n > region_start_n:
        track[region_start_n:clip_end_n] = clip[: clip_end_n - region_start_n]
    return track


def _align_segments_to_chapters(
    vo_samples: np.ndarray,
    segments: list[tuple[int, int]],
    chapter_times: list[float],
    video_duration: float,
) -> np.ndarray:
    """Align spoken segments onto chapter beats with room-tone silence between."""
    beat_gap = 0.05  # room-tone gap kept before the next chapter beat
    placements: list[tuple[int, np.ndarray]] = []
    next_free = 0
    for index, (seg_start, seg_end) in enumerate(segments):
        if index < len(chapter_times):
            offset = int(round(max(0.0, chapter_times[index]) * SAMPLE_RATE))
        else:
            # More spoken segments than beats: merge the extras in sequence
            # after the previous narration so nothing overlaps.
            offset = next_free + int(round(0.3 * SAMPLE_RATE))
        data = vo_samples[seg_start:seg_end]
        if index + 1 < len(chapter_times):
            limit = int(round((chapter_times[index + 1] - beat_gap) * SAMPLE_RATE))
            keep = limit - offset
            if keep < int(round(0.05 * SAMPLE_RATE)):
                continue  # no room for narration before the next beat
            data = data[:keep]
        if data.size == 0:
            continue
        placements.append((offset, _fade_edges(data)))
        next_free = offset + data.size

    target = int(round(max(0.0, video_duration) * SAMPLE_RATE))
    length = max([target] + [offset + data.size for offset, data in placements])
    track = np.zeros(length, dtype=np.float32)
    for offset, data in placements:
        track[offset : offset + data.size] = data
    return track


def _compose_auto_mode(
    vo_samples: np.ndarray, edl: ProjectEDL, video_duration: float
) -> np.ndarray:
    """Smart auto-place: align the take onto chapter beats, or replace from the first beat."""
    chapters = sorted(
        (chapter for chapter in edl.chapters if chapter.enabled),
        key=lambda chapter: chapter.time,
    )
    segments = _split_voiceover_segments(vo_samples)
    if len(chapters) >= 2 and len(segments) >= 2:
        return _align_segments_to_chapters(
            vo_samples, segments, [chapter.time for chapter in chapters], video_duration
        )

    # Single chapter or one continuous spoken take: full replacement starting
    # right at the first chapter beat (or 0.0) with leading dead air trimmed.
    start = chapters[0].time if chapters else 0.0
    trimmed = _trim_dead_air(vo_samples)
    return _compose_replace_mode(trimmed, video_duration, start_sec=start)


def _load_project_audio(
    proj_dir: Path, video_path: Path, video_duration: float, wav_path: Path | None = None
) -> np.ndarray:
    """Load the project's current audio track, padded/truncated to the video duration."""
    wav_path = wav_path or proj_dir / "audio.wav"
    samples = np.zeros(0, dtype=np.float32)
    if wav_path.is_file():
        samples = _load_wav_samples(wav_path)
    elif extract_mono_wav(video_path, wav_path):
        samples = _load_wav_samples(wav_path)

    target = int(round(max(0.0, video_duration) * SAMPLE_RATE))
    if samples.size >= target:
        return samples[:target].copy()
    padded = np.zeros(target, dtype=np.float32)
    padded[: samples.size] = samples
    return padded


def _mux_audio_to_video(video_path: Path, audio_wav: Path) -> None:
    """Replace the video's audio track with a 48kHz stereo AAC mux of the new WAV.

    The video stream is stream-copied unless the new audio runs past the end of
    the video, in which case the last frame is cloned (``tpad``) so A/V
    durations stay matched accurately.
    """
    ffmpeg = resolve_ffmpeg()
    video_duration = probe_video(video_path).duration
    audio_duration = _wav_duration(audio_wav)

    temp_path = video_path.with_name(f"{video_path.stem}.mux_tmp{video_path.suffix}")
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(video_path),
        "-i",
        str(audio_wav),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
    ]
    if audio_duration > video_duration + 0.05:
        pad = audio_duration - video_duration
        cmd.extend(
            [
                "-vf",
                f"tpad=stop_mode=clone:stop_duration={pad:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
            ]
        )
    else:
        cmd.extend(["-c:v", "copy"])
    cmd.extend(
        [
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
            str(temp_path),
        ]
    )
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=FFMPEG_MUX_TIMEOUT_SEC
        )
    except subprocess.TimeoutExpired as exc:
        temp_path.unlink(missing_ok=True)
        raise RuntimeError("Timed out muxing voiceover audio into the project video") from exc
    if proc.returncode != 0:
        temp_path.unlink(missing_ok=True)
        raise RuntimeError(f"FFmpeg audio mux failed: {proc.stderr[-400:]}")
    temp_path.replace(video_path)


def place_voiceover_on_project(
    proj_dir: Path,
    edl: ProjectEDL,
    voiceover_wav: Path,
    mode: PlacementMode = "auto",
    start_time: float = 0.0,
    end_time: float | None = None,
    use_fireworks: bool = False,
    skip_transcription: bool = False,
) -> ProjectEDL:
    """Place a 16kHz mono voiceover WAV onto a project and remux its video.

    Supports three placement modes: ``replace`` (full track replacement),
    ``at`` (clip at a specific timestamp with 20ms crossfades over the
    original audio), and ``auto`` (smart alignment of a continuous human take
    onto chapter beats). After composing the new ``audio.wav`` the video is
    remuxed with a 48kHz stereo AAC track, the waveform is recomputed, the
    media URL gets a cache-buster, and (unless skipped) the transcript and
    cuts are rebuilt while preserving zooms, chapters, and style.
    """
    proj_dir = Path(proj_dir)
    voiceover_wav = Path(voiceover_wav)
    # After a narration rewrite the project's media is the rewritten pair.
    video_path, audio_path = project_media_paths(proj_dir, edl.source.mediaUrl)
    if not video_path.is_file():
        raise ValueError(f"Project video '{video_path.name}' is missing for '{edl.projectId}'")

    vo_samples = _load_wav_samples(voiceover_wav)
    if vo_samples.size == 0:
        raise ValueError("Voiceover audio is empty")

    probe = probe_video(video_path)
    video_duration = probe.duration if probe.duration > 0 else float(edl.source.duration)
    if video_duration <= 0:
        raise ValueError("Project video duration is unknown")

    original = _load_project_audio(proj_dir, video_path, video_duration, audio_path)

    if mode == "at":
        final = _compose_at_mode(original, vo_samples, start_time, end_time)
    elif mode == "replace":
        final = _compose_replace_mode(vo_samples, video_duration)
    else:
        final = _compose_auto_mode(vo_samples, edl, video_duration)

    _write_wav_mono(audio_path, final)
    _mux_audio_to_video(video_path, audio_path)

    final_duration = final.size / float(SAMPLE_RATE)
    edl.source.hasAudio = True
    edl.source.duration = round(final_duration, 3)
    base_url = edl.source.mediaUrl.split("?", 1)[0] or (
        f"/media/{edl.projectId}/normalized.mp4"
    )
    # Cache-buster so the browser <video> element reloads the newly muxed audio.
    edl.source.mediaUrl = f"{base_url}?v={int(time.time() * 1000)}"
    edl.waveform = WaveformData(
        samplesPerSecond=20,
        peaks=compute_waveform_peaks(audio_path, samples_per_second=20),
    )

    if not skip_transcription:
        words = transcribe_audio(audio_path, use_fireworks=use_fireworks)
        edl.words, edl.cuts = analyze_transcript(
            words,
            edl.source.duration,
            silence_threshold=edl.style.silenceThreshold,
        )

    (proj_dir / "edl.json").write_text(edl.model_dump_json(indent=2), encoding="utf-8")
    return edl


__all__ = [
    "ALLOWED_AUDIO_EXTENSIONS",
    "CURATED_ELEVENLABS_VOICES",
    "ELEVENLABS_DEFAULT_VOICE_ID",
    "clone_elevenlabs_voice",
    "delete_elevenlabs_voice",
    "list_elevenlabs_voices",
    "normalize_uploaded_audio",
    "place_voiceover_on_project",
    "synthesize_elevenlabs_audio",
]
