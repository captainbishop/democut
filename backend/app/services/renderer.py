from __future__ import annotations

import math
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..models import ChapterMarker, ExportPreset, ProjectEDL, TranscriptWord
from .analyzer import PlaybackSpan, compute_playback_spans
from .autozoom import evaluate_camera
from .ffmpeg_utils import resolve_ffmpeg

TARGET_FPS = 30
ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "16:9": (1920, 1080),
    "16:10": (1920, 1200),
    "4:3": (1440, 1080),
}

PRESET_DIMENSIONS: dict[str, dict[str, tuple[int, int]]] = {
    "studio-1080p": {
        "16:9": (1920, 1080),
        "16:10": (1920, 1200),
        "4:3": (1440, 1080),
    },
    "social-720p": {
        "16:9": (1280, 720),
        "16:10": (1280, 800),
        "4:3": (960, 720),
    },
    "preview-gif": {
        "16:9": (960, 540),
        "16:10": (960, 600),
        "4:3": (720, 540),
    },
}

_GIF_FILTER = (
    "split[s0][s1];"
    "[s0]palettegen=stats_mode=diff[p];"
    "[s1][p]paletteuse=dither=bayer:bayer_scale=3"
)


@dataclass(frozen=True)
class _PresetSpec:
    fps: int
    is_gif: bool = False
    crf: str = "20"
    audio_bitrate: str = "192k"
    audio_sample_rate: int = 48000


_PRESET_SPECS: dict[str, _PresetSpec] = {
    "studio-1080p": _PresetSpec(
        fps=30, crf="20", audio_bitrate="192k", audio_sample_rate=48000
    ),
    "social-720p": _PresetSpec(
        fps=30, crf="23", audio_bitrate="128k", audio_sample_rate=44100
    ),
    "preview-gif": _PresetSpec(fps=12, is_gif=True),
}

# Mirrors frontend/src/engine/camera.ts::BACKDROP_GRADIENTS.
_BACKDROP_RADIAL: dict[str, tuple[tuple[float, float], list[tuple[float, str]]]] = {
    "midnight-indigo": ((0.18, 0.08), [(0.0, "#3730a3"), (0.40, "#1e1b4b"), (1.0, "#09090f")]),
    "ember-slate": ((0.82, 0.12), [(0.0, "#c2410c"), (0.42, "#3b2320"), (1.0, "#0b0d12")]),
    "emerald-dusk": ((0.20, 0.85), [(0.0, "#059669"), (0.38, "#134e4a"), (1.0, "#141126")]),
}
_CLEAN_DARK_STOPS: list[tuple[float, str]] = [
    (0.0, "#27272a"),
    (0.45, "#18181b"),
    (1.0, "#09090b"),
]
_CLEAN_DARK_ANGLE_DEG = 160.0

_FONT_CANDIDATES = (
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)

_MONO_FONT_CANDIDATES = (
    "C:/Windows/Fonts/consolab.ttf",
    "C:/Windows/Fonts/consola.ttf",
    "C:/Windows/Fonts/courbd.ttf",
    "C:/Windows/Fonts/cour.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "/System/Library/Fonts/Menlo.ttc",
)

_CHAPTER_FADE_SEC = 0.25


def _hex_to_bgr(color: str) -> tuple[int, int, int]:
    h = color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b, g, r)


def _interpolate_stops(
    t: np.ndarray, stops: list[tuple[float, tuple[int, int, int]]]
) -> np.ndarray:
    """Piecewise-linear color lookup; returns float32 (H, W, 3) BGR."""
    out = np.empty(t.shape + (3,), dtype=np.float32)
    xs = [stop[0] for stop in stops]
    for channel in range(3):
        ys = [float(stop[1][channel]) for stop in stops]
        out[..., channel] = np.interp(t, xs, ys)
    return out


def _build_backdrop(width: int, height: int, name: str) -> np.ndarray:
    """Pre-render the gradient backdrop canvas as BGR uint8."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = (xx + 0.5) / float(width)
    ny = (yy + 0.5) / float(height)

    if name in _BACKDROP_RADIAL:
        (cx, cy), hex_stops = _BACKDROP_RADIAL[name]
        stops = [(pos, _hex_to_bgr(color)) for pos, color in hex_stops]
        # CSS: radial-gradient(130% 130% at cx cy, ...)
        dist = np.sqrt(((nx - cx) / 1.3) ** 2 + ((ny - cy) / 1.3) ** 2)
        rgb = _interpolate_stops(dist, stops)
    else:
        stops = [(pos, _hex_to_bgr(color)) for pos, color in _CLEAN_DARK_STOPS]
        angle = math.radians(_CLEAN_DARK_ANGLE_DEG)
        dx, dy = math.sin(angle), -math.cos(angle)
        line_length = abs(width * dx) + abs(height * dy)
        projection = ((xx + 0.5 - width / 2.0) * dx + (yy + 0.5 - height / 2.0) * dy) / line_length
        rgb = _interpolate_stops(projection + 0.5, stops)

    return np.clip(rgb, 0.0, 255.0).round().astype(np.uint8)


def _compute_inner_rect(
    width: int, height: int, padding: int, source_width: int, source_height: int
) -> tuple[int, int, int, int]:
    """Return (inner_w, inner_h, offset_x, offset_y) preserving source aspect."""
    safe_pad = max(0, min(padding, min(width, height) // 2 - 8))
    avail_w = max(2, width - 2 * safe_pad)
    avail_h = max(2, height - 2 * safe_pad)

    src_aspect = (
        source_width / source_height
        if source_width > 0 and source_height > 0
        else 16.0 / 9.0
    )
    if avail_w / avail_h > src_aspect:
        inner_h = avail_h
        inner_w = int(round(avail_h * src_aspect))
    else:
        inner_w = avail_w
        inner_h = int(round(avail_w / src_aspect))

    inner_w = max(2, inner_w - (inner_w % 2))
    inner_h = max(2, inner_h - (inner_h % 2))
    offset_x = (width - inner_w) // 2
    offset_y = (height - inner_h) // 2
    return inner_w, inner_h, offset_x, offset_y


def _apply_drop_shadow(
    backdrop: np.ndarray,
    inner_w: int,
    inner_h: int,
    offset_x: int,
    offset_y: int,
    corner_radius: int,
) -> np.ndarray:
    height, width = backdrop.shape[:2]
    radius = min(corner_radius, min(inner_w, inner_h) // 2)
    shadow = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(shadow)
    drop = max(6, int(round(height * 0.012)))
    blur = max(8, int(round(height * 0.022)))
    draw.rounded_rectangle(
        [offset_x, offset_y + drop, offset_x + inner_w - 1, offset_y + inner_h - 1 + drop],
        radius=radius,
        fill=255,
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(blur))
    alpha = (np.asarray(shadow, dtype=np.float32) / 255.0) * 0.55
    result = backdrop.astype(np.float32) * (1.0 - alpha[..., None])
    return np.clip(result, 0.0, 255.0).round().astype(np.uint8)


def _build_corner_mask(inner_w: int, inner_h: int, corner_radius: int) -> np.ndarray:
    """Anti-aliased float32 alpha mask in [0, 1], shape (inner_h, inner_w)."""
    radius = min(corner_radius, min(inner_w, inner_h) // 2)
    supersample = 2
    mask_img = Image.new("L", (inner_w * supersample, inner_h * supersample), 0)
    draw = ImageDraw.Draw(mask_img)
    draw.rounded_rectangle(
        [0, 0, inner_w * supersample - 1, inner_h * supersample - 1],
        radius=radius * supersample,
        fill=255,
    )
    mask_img = mask_img.resize((inner_w, inner_h), Image.Resampling.LANCZOS)
    if radius > 0:
        mask_img = mask_img.filter(ImageFilter.GaussianBlur(0.6))
    return np.asarray(mask_img, dtype=np.float32) / 255.0


def _corner_patches(
    corner_mask: np.ndarray,
) -> list[tuple[int, int, int, int, np.ndarray]]:
    """Return (y0, y1, x0, x1, alpha) boxes covering mask < 1.0 per corner.

    The rounded-corner mask is 1.0 everywhere except the four small corner
    squares, so compositing only these boxes is visually identical to blending
    the whole inner rect.
    """
    height, width = corner_mask.shape[:2]
    mid_y, mid_x = height // 2, width // 2
    quadrants = (
        (0, mid_y, 0, mid_x),
        (0, mid_y, mid_x, width),
        (mid_y, height, 0, mid_x),
        (mid_y, height, mid_x, width),
    )
    patches: list[tuple[int, int, int, int, np.ndarray]] = []
    for qy0, qy1, qx0, qx1 in quadrants:
        sub = corner_mask[qy0:qy1, qx0:qx1]
        ys, xs = np.nonzero(sub < 1.0)
        if ys.size == 0:
            continue
        y0 = qy0 + int(ys.min())
        y1 = qy0 + int(ys.max()) + 1
        x0 = qx0 + int(xs.min())
        x1 = qx0 + int(xs.max()) + 1
        patches.append((y0, y1, x0, x1, corner_mask[y0:y1, x0:x1, None]))
    return patches


def _muldiv255(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Round-to-nearest a*b/255, matching Pillow's MULDIV255."""
    tmp = a.astype(np.uint16) * b.astype(np.uint16) + 128
    return ((tmp >> 8) + tmp) >> 8


def _load_caption_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _load_mono_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _MONO_FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _caption_chunk(
    t: float, visible: list[TranscriptWord], max_words: int = 6
) -> tuple[list[TranscriptWord], str | None]:
    """Mirrors frontend/src/engine/playback.ts::getCaptionChunk."""
    if not visible:
        return [], None

    active_index = -1
    for index, word in enumerate(visible):
        if word.start <= t <= word.end:
            active_index = index
            break

    if active_index >= 0:
        anchor = active_index
    else:
        anchor = next(
            (index for index, word in enumerate(visible) if word.start > t),
            len(visible) - 1,
        )

    window = max(1, max_words)
    start_index = max(0, min(anchor - (window - 1) // 2, len(visible) - window))
    chunk = visible[start_index : start_index + window]
    return chunk, (visible[active_index].id if active_index >= 0 else None)


class _CaptionRenderer:
    """Draws a translucent rounded caption pill with word highlighting."""

    def __init__(
        self,
        words: list[TranscriptWord],
        width: int,
        height: int,
        position: str,
        highlight_active: bool,
    ) -> None:
        self.visible = sorted(
            (word for word in words if not word.cut and word.end > word.start),
            key=lambda word: word.start,
        )
        self.width = width
        self.height = height
        self.position = position
        self.highlight_active = highlight_active
        self._margin = max(16, height // 36)
        # Cache the small caption pill as pre-split BGR + alpha arrays so each
        # frame only alpha-composites its bounding box directly in NumPy.
        self._cache: dict[
            tuple[tuple[str, ...], str | None], tuple[np.ndarray, np.ndarray]
        ] = {}

    def apply(self, frame: np.ndarray, t: float) -> None:
        if not self.visible:
            return
        chunk, active_id = _caption_chunk(t, self.visible)
        if not chunk:
            return

        key = (
            tuple(word.id for word in chunk),
            active_id if self.highlight_active else None,
        )
        cached = self._cache.get(key)
        if cached is None:
            overlay = self._render_overlay(chunk, key[1])
            rgba = np.asarray(overlay)
            cached = (
                np.ascontiguousarray(rgba[..., 2::-1]),  # RGB -> BGR
                np.ascontiguousarray(rgba[..., 3]),
            )
            self._cache[key] = cached

        pill_bgr, pill_alpha = cached
        pill_h, pill_w = pill_alpha.shape
        x = max(0, (self.width - pill_w) // 2)
        if self.position == "top":
            y = self._margin
        else:
            y = self.height - self._margin - pill_h
        y = max(0, min(self.height - pill_h, y))

        region = frame[y : y + pill_h, x : x + pill_w]
        alpha = pill_alpha[..., None]
        inv_alpha = 255 - alpha
        blended = _muldiv255(pill_bgr, alpha) + _muldiv255(region, inv_alpha)
        region[:] = np.clip(blended, 0, 255).astype(np.uint8)

    def _render_overlay(
        self, chunk: list[TranscriptWord], active_id: str | None
    ) -> Image.Image:
        base_size = max(16, int(round(self.height * 0.034)))
        measure_draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        font = _load_caption_font(base_size)
        font_size = base_size
        gap = max(6, int(round(font_size * 0.35)))
        pad_x = max(12, int(round(font_size * 0.75)))
        pad_y = max(8, int(round(font_size * 0.42)))
        max_text_width = int(self.width * 0.88) - 2 * pad_x

        def measure(font_obj: ImageFont.FreeTypeFont | ImageFont.ImageFont, gap_px: int):
            widths = [float(measure_draw.textlength(word.text, font=font_obj)) for word in chunk]
            total = sum(widths) + gap_px * max(0, len(chunk) - 1)
            return widths, total

        widths, total_width = measure(font, gap)
        while total_width > max_text_width and font_size > 12:
            font_size -= 2
            font = _load_caption_font(font_size)
            gap = max(4, int(round(font_size * 0.35)))
            pad_x = max(10, int(round(font_size * 0.75)))
            pad_y = max(6, int(round(font_size * 0.42)))
            max_text_width = int(self.width * 0.88) - 2 * pad_x
            widths, total_width = measure(font, gap)

        bbox = font.getbbox("Ag")
        text_height = max(1, int(bbox[3] - bbox[1]))
        pill_w = int(math.ceil(total_width)) + 2 * pad_x
        pill_h = text_height + 2 * pad_y
        radius = max(6, min(pill_h // 2, int(round(pill_h * 0.32))))

        overlay = Image.new("RGBA", (pill_w, pill_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle(
            [0, 0, pill_w - 1, pill_h - 1],
            radius=radius,
            fill=(10, 10, 16, 200),
            outline=(255, 255, 255, 34),
            width=1,
        )

        text_y = pad_y - bbox[1]
        cursor_x = float(pad_x)
        for word, word_width in zip(chunk, widths):
            is_active = self.highlight_active and word.id == active_id
            if is_active:
                highlight_pad_x = max(4, font_size // 8)
                highlight_pad_y = max(2, font_size // 12)
                draw.rounded_rectangle(
                    [
                        cursor_x - highlight_pad_x,
                        pad_y - highlight_pad_y,
                        cursor_x + word_width + highlight_pad_x,
                        pad_y + text_height + highlight_pad_y,
                    ],
                    radius=max(4, font_size // 4),
                    fill=(79, 70, 229, 255),
                )
            draw.text((cursor_x, text_y), word.text, font=font, fill=(255, 255, 255, 255))
            cursor_x += word_width + gap

        return overlay


class _ChapterRenderer:
    """Draws a minimalist matte chapter title card in the framed video's corner."""

    def __init__(
        self,
        chapters: list[ChapterMarker],
        inner_w: int,
        inner_h: int,
        offset_x: int,
        offset_y: int,
        height: int,
        at_bottom: bool = False,
    ) -> None:
        self.chapters = list(chapters)
        self.inner_w = inner_w
        self.inner_h = inner_h
        self.offset_x = offset_x
        self.offset_y = offset_y
        self.at_bottom = at_bottom
        self.unit = height / 1080.0
        self.margin = max(10, int(round(26 * self.unit)))
        # Cache each chapter badge as pre-split BGR + alpha arrays, matching
        # _CaptionRenderer's fast small-strip NumPy compositing pattern.
        self._cache: dict[tuple[int, str, str], tuple[np.ndarray, np.ndarray]] = {}

    def apply(self, frame: np.ndarray, t: float) -> None:
        if not self.chapters:
            return

        active: tuple[int, ChapterMarker, float] | None = None
        for index, chapter in enumerate(self.chapters):
            if not chapter.enabled:
                continue
            end = chapter.time + chapter.durationSec
            if chapter.time <= t <= end:
                fade = min(
                    1.0,
                    (t - chapter.time) / _CHAPTER_FADE_SEC,
                    (end - t) / _CHAPTER_FADE_SEC,
                )
                if fade > 0.0:
                    active = (index, chapter, fade)
                    break
        if active is None:
            return

        index, chapter, fade = active
        key = (index, chapter.id, chapter.title)
        cached = self._cache.get(key)
        if cached is None:
            rgba = np.asarray(self._render_overlay(index, chapter.title))
            cached = (
                np.ascontiguousarray(rgba[..., 2::-1]),  # RGB -> BGR
                np.ascontiguousarray(rgba[..., 3]),
            )
            self._cache[key] = cached

        pill_bgr, pill_alpha = cached
        pill_h, pill_w = pill_alpha.shape
        frame_h, frame_w = frame.shape[:2]
        x = min(max(0, self.offset_x + self.margin), max(0, frame_w - pill_w))
        if self.at_bottom:
            y = self.offset_y + self.inner_h - self.margin - pill_h
        else:
            y = self.offset_y + self.margin
        y = min(max(0, y), max(0, frame_h - pill_h))

        region = frame[y : y + pill_h, x : x + pill_w]
        if fade < 1.0:
            alpha = np.clip(
                pill_alpha.astype(np.float32) * fade, 0.0, 255.0
            ).round().astype(np.uint8)[..., None]
        else:
            alpha = pill_alpha[..., None]
        inv_alpha = 255 - alpha
        blended = _muldiv255(pill_bgr, alpha) + _muldiv255(region, inv_alpha)
        region[:] = np.clip(blended, 0, 255).astype(np.uint8)

    def _render_overlay(self, index: int, title: str) -> Image.Image:
        unit = self.unit
        measure_draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        number_text = f"{index + 1:02d}"

        title_size = max(13, int(round(28 * unit)))
        number_size = max(11, int(round(21 * unit)))
        title_font = _load_caption_font(title_size)
        number_font = _load_mono_font(number_size)

        pad_x = max(10, int(round(18 * unit)))
        pad_y = max(7, int(round(13 * unit)))
        accent_w = max(1, int(round(2 * unit)))
        accent_gap = max(8, int(round(12 * unit)))
        number_gap = max(8, int(round(12 * unit)))
        radius = max(6, int(round(11 * unit)))
        max_pill_w = max(80, self.inner_w - 2 * self.margin)

        def measure(font_t, font_n):
            title_bbox = font_t.getbbox("Ag")
            num_bbox = font_n.getbbox("01")
            title_w = float(measure_draw.textlength(title, font=font_t))
            num_w = float(measure_draw.textlength(number_text, font=font_n))
            text_h = max(
                1,
                int(title_bbox[3] - title_bbox[1]),
                int(num_bbox[3] - num_bbox[1]),
            )
            content_w = accent_w + accent_gap + num_w + number_gap + title_w
            pill_w = int(math.ceil(content_w)) + 2 * pad_x
            pill_h = text_h + 2 * pad_y
            return title_bbox, num_bbox, num_w, text_h, pill_w, pill_h

        title_bbox, num_bbox, num_w, text_h, pill_w, pill_h = measure(
            title_font, number_font
        )
        while pill_w > max_pill_w and title_size > 13:
            title_size -= 1
            title_font = _load_caption_font(title_size)
            title_bbox, num_bbox, num_w, text_h, pill_w, pill_h = measure(
                title_font, number_font
            )

        overlay = Image.new("RGBA", (pill_w, pill_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle(
            [0, 0, pill_w - 1, pill_h - 1],
            radius=radius,
            fill=(9, 9, 11, 224),  # rgba(9, 9, 11, 0.88)
            outline=(255, 255, 255, 41),  # rgba(255, 255, 255, 0.16)
            width=1,
        )

        # 2px vertical indigo accent bar.
        accent_x = pad_x
        accent_y = pad_y
        draw.rounded_rectangle(
            [
                accent_x,
                accent_y,
                accent_x + accent_w - 1,
                accent_y + text_h - 1,
            ],
            radius=max(1, accent_w // 2),
            fill=(129, 140, 248, 255),
        )

        number_x = pad_x + accent_w + accent_gap
        number_h = int(num_bbox[3] - num_bbox[1])
        number_y = pad_y + (text_h - number_h) // 2 - num_bbox[1]
        draw.text(
            (number_x, number_y),
            number_text,
            font=number_font,
            fill=(161, 161, 170, 255),  # muted zinc
        )

        title_x = number_x + num_w + number_gap
        title_h = int(title_bbox[3] - title_bbox[1])
        title_y = pad_y + (text_h - title_h) // 2 - title_bbox[1]
        draw.text(
            (title_x, title_y),
            title,
            font=title_font,
            fill=(250, 250, 250, 255),  # crisp white
        )

        return overlay


def _splice_audio(
    ffmpeg: str,
    source_video: Path,
    spans: list[PlaybackSpan],
    output_audio: Path,
    sample_rate: int = 48000,
    bitrate: str = "192k",
) -> None:
    """Trim normal spans, synthesize muted spans, join with 15ms acrossfade, loudnorm."""
    segment_count = len(spans)
    parts: list[str] = []
    durations: list[float] = []
    for index, span in enumerate(spans):
        out_dur = max(0.0, (span.end - span.start) / max(1e-6, span.speed))
        durations.append(out_dur)
        if span.muted:
            parts.append(
                f"anullsrc=channel_layout=stereo:sample_rate={sample_rate},"
                f"atrim=duration={out_dur:.4f},asetpts=PTS-STARTPTS,"
                f"aformat=sample_fmts=fltp:sample_rates={sample_rate}:channel_layouts=stereo[a{index}]"
            )
        else:
            parts.append(
                f"[0:a]atrim=start={span.start:.6f}:end={span.end:.6f},"
                f"asetpts=PTS-STARTPTS,"
                f"aformat=sample_fmts=fltp:sample_rates={sample_rate}:channel_layouts=stereo[a{index}]"
            )

    if segment_count == 1:
        current = "a0"
    elif any(duration < 0.04 for duration in durations):
        joined = "".join(f"[a{index}]" for index in range(segment_count))
        parts.append(f"{joined}concat=n={segment_count}:v=0:a=1[joined]")
        current = "joined"
    else:
        current = "a0"
        for index in range(1, segment_count):
            label = f"xf{index}"
            parts.append(
                f"[{current}][a{index}]acrossfade=d=0.015:c1=tri:c2=tri[{label}]"
            )
            current = label

    parts.append(f"[{current}]loudnorm=I=-16:TP=-1.5:LRA=11[outa]")
    filter_complex = ";".join(parts)

    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(source_video),
        "-filter_complex",
        filter_complex,
        "-map",
        "[outa]",
        "-vn",
        "-c:a",
        "aac",
        "-b:a",
        bitrate,
        "-ar",
        str(sample_rate),
        "-ac",
        "2",
        str(output_audio),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg audio splice failed: {proc.stderr[-800:]}")


def render_project(
    project_dir: Path,
    edl: ProjectEDL,
    output_path: Path,
    progress_cb: Callable[[float, str], None] | None = None,
    preset: ExportPreset = "studio-1080p",
) -> Path:
    """Render the EDL into a deterministic framed, captioned, cut export."""
    project_dir = Path(project_dir)
    output_path = Path(output_path)
    preset_key = preset if preset in _PRESET_SPECS else "studio-1080p"
    spec = _PRESET_SPECS[preset_key]

    spans = compute_playback_spans(
        edl.source.duration,
        edl.cuts,
        edl.style.silenceMode,
        edl.style.silenceSpeed,
    )
    if not spans:
        raise ValueError(
            "All content is cut; restore at least one segment before exporting."
        )

    def report(progress: float, message: str) -> None:
        if progress_cb is not None:
            progress_cb(max(0.05, min(1.0, float(progress))), message)

    preset_dims = PRESET_DIMENSIONS[preset_key]
    width, height = preset_dims.get(edl.style.aspectRatio, preset_dims["16:9"])
    source_video = project_dir / "normalized.mp4"
    if not source_video.is_file():
        raise FileNotFoundError(f"Normalized source video not found: {source_video}")

    report(0.05, "Preparing export")

    # Style values are authored against the 1080p reference canvas; scale them
    # with the output height so 720p / 540p exports match 1080p proportions.
    visual_scale = height / 1080.0
    padding = max(0, int(round(edl.style.padding * visual_scale)))
    corner_radius = max(0, int(round(edl.style.cornerRadius * visual_scale)))

    inner_w, inner_h, offset_x, offset_y = _compute_inner_rect(
        width, height, padding, edl.source.width, edl.source.height
    )
    backdrop = _build_backdrop(width, height, edl.style.backdrop)
    if edl.style.shadow:
        backdrop = _apply_drop_shadow(
            backdrop, inner_w, inner_h, offset_x, offset_y, corner_radius
        )
    corner_mask = _build_corner_mask(inner_w, inner_h, corner_radius)
    corner_patches = _corner_patches(corner_mask)

    caption_renderer: _CaptionRenderer | None = None
    if edl.style.captions.enabled:
        caption_renderer = _CaptionRenderer(
            edl.words,
            width,
            height,
            edl.style.captions.position,
            edl.style.captions.highlightActiveWord,
        )

    chapter_renderer: _ChapterRenderer | None = None
    if any(chapter.enabled for chapter in edl.chapters):
        chapter_renderer = _ChapterRenderer(
            edl.chapters,
            inner_w,
            inner_h,
            offset_x,
            offset_y,
            height,
            at_bottom=(
                edl.style.captions.enabled
                and edl.style.captions.position == "top"
            ),
        )

    ffmpeg = resolve_ffmpeg()
    temp_audio = project_dir / "rendered_audio.m4a"
    audio_path: Path | None = None
    cap = cv2.VideoCapture(str(source_video))
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open source video: {source_video}")

    proc: subprocess.Popen[bytes] | None = None
    stderr_file = tempfile.TemporaryFile(mode="w+b")
    try:
        if not spec.is_gif and edl.source.hasAudio:
            report(0.08, "Splicing audio")
            _splice_audio(
                ffmpeg,
                source_video,
                spans,
                temp_audio,
                sample_rate=spec.audio_sample_rate,
                bitrate=spec.audio_bitrate,
            )
            audio_path = temp_audio

        fps = spec.fps
        src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if src_fps <= 0.0:
            src_fps = float(TARGET_FPS)
        total_src_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

        segment_counts = [
            max(1, int(round(((span.end - span.start) / span.speed) * fps)))
            for span in spans
        ]
        total_output_frames = sum(segment_counts)
        written = 0
        last_reported = -1

        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{width}x{height}",
            "-r",
            str(fps),
            "-i",
            "pipe:0",
        ]
        if spec.is_gif:
            cmd.extend(
                [
                    "-vf",
                    _GIF_FILTER,
                    "-loop",
                    "0",
                    str(output_path),
                ]
            )
        else:
            if audio_path is not None:
                cmd.extend(
                    [
                        "-i",
                        str(audio_path),
                        "-map",
                        "0:v:0",
                        "-map",
                        "1:a:0",
                        "-c:a",
                        "copy",
                    ]
                )
            else:
                cmd.append("-an")
            cmd.extend(
                [
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    spec.crf,
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    "-shortest",
                    str(output_path),
                ]
            )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=stderr_file,
        )
        assert proc.stdin is not None

        report(0.12, "Compositing frames")

        last_src_index = -1
        last_frame: np.ndarray | None = None

        def read_source_frame(index: int) -> np.ndarray:
            nonlocal last_src_index, last_frame
            if total_src_frames > 0:
                index = max(0, min(total_src_frames - 1, index))
            else:
                index = max(0, index)
            if index == last_src_index and last_frame is not None:
                return last_frame
            if index != last_src_index + 1:
                cap.set(cv2.CAP_PROP_POS_FRAMES, float(index))
            ok, frame = cap.read()
            if not ok or frame is None:
                if last_frame is not None:
                    return last_frame
                raise RuntimeError(f"Failed to read source frame at index {index}")
            last_src_index = index
            last_frame = frame
            return frame

        pipe_broken = False
        for span, frame_count in zip(spans, segment_counts):
            if pipe_broken:
                break
            for frame_in_seg in range(frame_count):
                src_t = min(
                    span.end - 1e-4,
                    span.start + (frame_in_seg / float(fps)) * span.speed,
                )
                src_index = int(round(src_t * src_fps))
                frame = read_source_frame(src_index)

                center_x, center_y, scale = evaluate_camera(src_t, edl.zoomKeyframes)
                scale = max(1.0, float(scale))
                src_h, src_w = frame.shape[:2]
                crop_w = src_w / scale
                crop_h = src_h / scale
                origin_x = center_x * src_w - crop_w / 2.0
                origin_y = center_y * src_h - crop_h / 2.0
                scale_x = inner_w / crop_w
                scale_y = inner_h / crop_h
                matrix = np.array(
                    [
                        [scale_x, 0.0, -origin_x * scale_x],
                        [0.0, scale_y, -origin_y * scale_y],
                    ],
                    dtype=np.float32,
                )
                warped = cv2.warpAffine(
                    frame,
                    matrix,
                    (inner_w, inner_h),
                    flags=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REPLICATE,
                )

                canvas = backdrop.copy()
                canvas[offset_y : offset_y + inner_h, offset_x : offset_x + inner_w] = warped
                # Only the four small corner boxes need alpha blending; the rest
                # of the video rect has mask 1.0 and was copied directly above.
                for py0, py1, px0, px1, corner_alpha in corner_patches:
                    cy0, cy1 = offset_y + py0, offset_y + py1
                    cx0, cx1 = offset_x + px0, offset_x + px1
                    base = backdrop[cy0:cy1, cx0:cx1].astype(np.float32)
                    src = warped[py0:py1, px0:px1].astype(np.float32)
                    blended = base * (1.0 - corner_alpha) + src * corner_alpha
                    canvas[cy0:cy1, cx0:cx1] = (
                        np.clip(blended, 0.0, 255.0).round().astype(np.uint8)
                    )

                if caption_renderer is not None and not span.muted:
                    caption_renderer.apply(canvas, src_t)
                if chapter_renderer is not None and not span.muted:
                    chapter_renderer.apply(canvas, src_t)

                try:
                    proc.stdin.write(canvas.tobytes())
                except BrokenPipeError:
                    pipe_broken = True
                    break

                written += 1
                fraction = written / float(total_output_frames)
                percent_step = int(fraction * 100)
                if percent_step != last_reported:
                    last_reported = percent_step
                    report(
                        0.15 + 0.80 * fraction,
                        f"Rendering frame {written}/{total_output_frames}",
                    )

        try:
            proc.stdin.close()
        except Exception:
            pass
        returncode = proc.wait()

        if returncode != 0:
            stderr_file.seek(0)
            stderr_tail = stderr_file.read()[-1200:].decode("utf-8", errors="replace")
            raise RuntimeError(f"FFmpeg video encode failed ({returncode}): {stderr_tail}")

        report(1.0, "Export complete")
        return output_path
    except Exception:
        if proc is not None:
            try:
                if proc.stdin is not None and not proc.stdin.closed:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:
                pass
        raise
    finally:
        cap.release()
        stderr_file.close()
        if temp_audio.exists():
            try:
                temp_audio.unlink()
            except OSError:
                pass
