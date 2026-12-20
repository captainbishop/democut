from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class MediaProbe:
    width: int
    height: int
    fps: float
    duration: float
    has_audio: bool


# A rewrite of the narration writes the new video and audio next to the
# originals under this name, and the EDL's media URL names the video.
NARRATION_MEDIA_RE = re.compile(r"^narration-[0-9a-f]{8}\.mp4$")


def project_media_paths(project_dir: Path, media_url: str = "") -> tuple[Path, Path]:
    """The video and the mono WAV a project's EDL is pointing at.

    That is ``normalized.mp4`` and ``audio.wav`` until the narration is
    rewritten. Undoing a rewrite restores the earlier EDL, and with it the
    earlier files. A URL that names anything else, or a file that is gone,
    falls back to the originals.
    """
    project_dir = Path(project_dir)
    name = (media_url or "").split("?", 1)[0].rsplit("/", 1)[-1]
    if NARRATION_MEDIA_RE.match(name) and (project_dir / name).is_file():
        return project_dir / name, project_dir / f"{name[:-4]}.wav"
    return project_dir / "normalized.mp4", project_dir / "audio.wav"


def resolve_ffmpeg() -> str:
    """Return path to system ffmpeg or pip-bundled imageio-ffmpeg fallback."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError(
            "FFmpeg not found on PATH and imageio-ffmpeg fallback is unavailable. "
            "Install FFmpeg or run: pip install imageio-ffmpeg"
        ) from exc


def resolve_ffprobe() -> str | None:
    """Return path to system ffprobe if installed."""
    return shutil.which("ffprobe")


def _parse_fps(rate_str: str) -> float:
    if not rate_str or rate_str == "0/0":
        return 30.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        den_val = float(den)
        return round(float(num) / den_val, 3) if den_val > 0 else 30.0
    return round(float(rate_str), 3)


def probe_video(video_path: Path) -> MediaProbe:
    """Inspect video resolution, fps, duration, and audio stream presence."""
    ffprobe = resolve_ffprobe()
    if ffprobe:
        cmd = [
            ffprobe,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        payload = json.loads(result.stdout)
        streams = payload.get("streams", [])
        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        if not video_stream:
            raise ValueError(f"No video stream found in {video_path.name}")
        has_audio = any(s.get("codec_type") == "audio" for s in streams)
        width = int(video_stream["width"])
        height = int(video_stream["height"])
        fps = _parse_fps(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate", "30/1"))
        duration_raw = payload.get("format", {}).get("duration") or video_stream.get("duration") or 0
        duration = round(float(duration_raw), 3)
        return MediaProbe(width=width, height=height, fps=fps, duration=duration, has_audio=has_audio)

    # Fallback via OpenCV if ffprobe is absent
    import cv2

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"Unable to open video file: {video_path.name}")
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
    cap.release()
    duration = round(frame_count / fps, 3) if fps > 0 else 0.0
    return MediaProbe(width=width, height=height, fps=round(fps, 3), duration=duration, has_audio=True)


def normalize_to_cfr(
    input_path: Path,
    output_path: Path,
    target_fps: int = 30,
    max_width: int = 1920,
) -> MediaProbe:
    """Normalize uploaded recording to constant frame rate H.264/AAC MP4 with even dimensions."""
    ffmpeg = resolve_ffmpeg()
    probe = probe_video(input_path)

    scale_filter = (
        f"scale='min({max_width},iw)':-2:flags=lanczos,"
        f"scale=trunc(iw/2)*2:trunc(ih/2)*2,fps={target_fps}"
    )

    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(input_path),
        "-vf",
        scale_filter,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
    ]
    if probe.has_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"])
    else:
        cmd.append("-an")
    cmd.append(str(output_path))

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg normalization failed: {proc.stderr[-600:]}")

    return probe_video(output_path)


def extract_mono_wav(video_path: Path, wav_path: Path, sample_rate: int = 16000) -> bool:
    """Extract 16kHz mono PCM WAV for transcription and waveform analysis. Returns False if no audio."""
    probe = probe_video(video_path)
    if not probe.has_audio:
        return False

    ffmpeg = resolve_ffmpeg()
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg audio extraction failed: {proc.stderr[-600:]}")
    return True


def compute_waveform_peaks(wav_path: Path, samples_per_second: int = 20) -> list[float]:
    """Compute normalized [0.0..1.0] RMS/peak buckets from a 16-bit mono WAV file."""
    if not wav_path.exists():
        return []

    with wave.open(str(wav_path), "rb") as wf:
        sample_rate = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if not raw or sample_rate <= 0:
        return []

    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    bucket_size = max(1, int(sample_rate / samples_per_second))
    n_buckets = math.ceil(len(audio) / bucket_size)

    peaks: list[float] = []
    for idx in range(n_buckets):
        chunk = audio[idx * bucket_size : (idx + 1) * bucket_size]
        peak = float(np.max(np.abs(chunk))) if len(chunk) else 0.0
        peaks.append(round(min(1.0, peak), 4))
    return peaks
