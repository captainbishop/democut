from __future__ import annotations

import logging
import os
import threading
import wave
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from ..models import TranscriptWord

logger = logging.getLogger(__name__)

FIREWORKS_TRANSCRIPTIONS_URL = "https://api.fireworks.ai/inference/v1/audio/transcriptions"
FIREWORKS_MODEL = "whisper-v3-turbo"
FIREWORKS_TIMEOUT_SEC = 120.0

_model_cache: dict[str, Any] = {}
_model_lock = threading.Lock()


def _get_local_model(model_size: str) -> Any:
    """Load and cache a faster-whisper model for the given size on CPU (int8)."""
    with _model_lock:
        cached = _model_cache.get(model_size)
        if cached is None:
            from faster_whisper import WhisperModel

            cached = WhisperModel(model_size, device="cpu", compute_type="int8")
            _model_cache[model_size] = cached
        return cached


def _clamp_confidence(value: Any, default: float = 1.0) -> float:
    try:
        conf = float(value)
    except (TypeError, ValueError):
        return default
    if conf != conf:  # NaN guard
        return default
    return round(max(0.0, min(1.0, conf)), 4)


def _as_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _load_wav_float32(wav_path: Path) -> np.ndarray:
    """Read a 16-bit PCM WAV directly into a 1D float32 array in [-1, 1] without PyAV."""
    with wave.open(str(wav_path), "rb") as wf:
        channels = wf.getnchannels()
        sample_width = wf.getsampwidth()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if not raw or sample_width != 2:
        return np.zeros(0, dtype=np.float32)

    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return audio


def _transcribe_local(wav_path: Path, model_size: str) -> list[TranscriptWord]:
    audio = _load_wav_float32(wav_path)
    if audio.size == 0:
        return []
    model = _get_local_model(model_size)
    segments, _info = model.transcribe(
        audio,
        word_timestamps=True,
        vad_filter=True,
    )

    words: list[TranscriptWord] = []
    for segment in segments:
        segment_words = getattr(segment, "words", None) or []
        for raw_word in segment_words:
            text = str(getattr(raw_word, "word", "") or "").strip()
            if not text:
                continue
            start = round(_as_float(getattr(raw_word, "start", 0.0)), 3)
            end = round(_as_float(getattr(raw_word, "end", start), start), 3)
            if end < start:
                end = start
            confidence = _clamp_confidence(getattr(raw_word, "probability", 1.0))
            words.append(
                TranscriptWord(
                    id=f"w_{len(words)}",
                    text=text,
                    start=start,
                    end=end,
                    confidence=confidence,
                )
            )
    return words


def _transcribe_fireworks(wav_path: Path, api_key: str) -> list[TranscriptWord]:
    data = {
        "model": FIREWORKS_MODEL,
        "response_format": "verbose_json",
        "timestamp_granularities[]": "word",
    }
    with wav_path.open("rb") as handle:
        response = httpx.post(
            FIREWORKS_TRANSCRIPTIONS_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            data=data,
            files={"file": (wav_path.name, handle, "audio/wav")},
            timeout=FIREWORKS_TIMEOUT_SEC,
        )
    response.raise_for_status()
    payload = response.json()

    raw_words = payload.get("words") or []
    if not raw_words:
        raise ValueError("Fireworks response contained no word timestamps")

    words: list[TranscriptWord] = []
    for item in raw_words:
        if not isinstance(item, dict):
            continue
        text = str(item.get("word") or item.get("text") or "").strip()
        if not text:
            continue
        start = round(_as_float(item.get("start", 0.0)), 3)
        end = round(_as_float(item.get("end", start), start), 3)
        if end < start:
            end = start
        raw_confidence = item.get("probability", item.get("confidence", 1.0))
        words.append(
            TranscriptWord(
                id=f"w_{len(words)}",
                text=text,
                start=start,
                end=end,
                confidence=_clamp_confidence(raw_confidence),
            )
        )
    return words


def transcribe_audio(
    wav_path: Path,
    model_size: str = "base.en",
    use_fireworks: bool = False,
    fireworks_api_key: str | None = None,
) -> list[TranscriptWord]:
    """Transcribe a 16kHz mono WAV file into word-level timestamps.

    Uses local faster-whisper by default. When ``use_fireworks`` is enabled and an
    API key is available (argument or ``FIREWORKS_API_KEY`` env var), tries the
    Fireworks Whisper v3 Turbo endpoint first and falls back to local
    faster-whisper on any failure.
    """
    path = Path(wav_path)
    if not path.is_file() or path.stat().st_size == 0:
        return []

    if use_fireworks:
        api_key = (fireworks_api_key or os.environ.get("FIREWORKS_API_KEY") or "").strip()
        if api_key:
            try:
                return _transcribe_fireworks(path, api_key)
            except Exception as exc:
                logger.warning(
                    "Fireworks transcription failed (%s); falling back to local faster-whisper",
                    exc,
                )
        else:
            logger.warning(
                "Fireworks transcription requested without an API key; "
                "falling back to local faster-whisper"
            )

    return _transcribe_local(path, model_size)
