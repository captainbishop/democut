from __future__ import annotations

import math
import shutil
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
from .backdrops import build_backdrop
from .caption_styles import (
    BAND_ALPHA,
    BAND_PAD_Y,
    CAPTION_ACCENT,
    CAPTION_INK,
    GUARD_STROKE,
    PILL_ACCENT,
    PILL_ALPHA,
    POP_PAIR_MAX_GAP_SEC,
    CaptionLook,
    caption_font_path,
    caption_look,
    caption_preset,
    halo_is_light,
    hex_to_rgb,
    needs_guard,
)
from .ffmpeg_utils import project_media_paths, resolve_ffmpeg
from .look import FrameLook
from .themes import DEFAULT_ACCENT, SHADOW_DEFAULT_OPACITY, shadow_opacity
from .pointer import cursor_renderer
from .title_card_render import TitleCardRenderer
from .sound_mix import mix_export_audio, sound_changes_export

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
        "1:1": (1080, 1080),
        "9:16": (1080, 1920),
    },
    "social-720p": {
        "16:9": (1280, 720),
        "16:10": (1280, 800),
        "4:3": (960, 720),
        "1:1": (720, 720),
        "9:16": (720, 1280),
    },
    "preview-gif": {
        "16:9": (960, 540),
        "16:10": (960, 600),
        "4:3": (720, 540),
        "1:1": (540, 540),
        "9:16": (540, 960),
    },
}

# The palette is built from every frame, then applied in a second pass.
# A finer Bayer scale keeps the dither pattern out of flat dark areas.
_GIF_PALETTE_FILTER = "palettegen=stats_mode=full"
_GIF_ENCODE_FILTER = (
    "[0:v][1:v]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle"
)

# Past this a GIF takes minutes to encode and can run to tens of megabytes.
GIF_MAX_DURATION_SEC = 180.0

# Share of the progress bar a GIF spends on each stage after "Preparing".
_GIF_PALETTE_PROGRESS = 0.70
_GIF_ENCODE_PROGRESS = 0.75


class ExportNotPossible(ValueError):
    """The edit can't be exported as asked. The message and hint are shown to users."""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.hint = hint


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

_FONT_CANDIDATES = (
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)

# The preview sets captions in Inter. The styled presets use it when it is
# installed so their letters come out the same width as in the preview.
_STYLED_FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
    "/usr/share/fonts/truetype/inter/Inter-Bold.ttf",
    str(caption_font_path("inter")),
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

# Mirrors frontend/src/engine/captionStyles.ts::CAPTION_SIZE_FACTORS.
CAPTION_SIZE_FACTORS: dict[str, float] = {"small": 0.8, "medium": 1.0, "large": 1.3}

_SENTENCE_END_PUNCT = ".!?"
_CLOSING_PUNCT = "\"')]”’"
# Styled overlays are only reused while the same words stay on screen.
_STYLED_CACHE_SIZE = 16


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
    opacity: float = SHADOW_DEFAULT_OPACITY,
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
    alpha = (np.asarray(shadow, dtype=np.float32) / 255.0) * opacity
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


def _load_styled_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _STYLED_FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                continue
    return _load_caption_font(size)


def _load_look_font(
    font_id: str, size: int, styled: bool
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load the chosen caption font, or the preset's own face for "default"."""
    path = caption_font_path(font_id)
    if path is not None and path.is_file():
        try:
            return ImageFont.truetype(str(path), size)
        except Exception:
            pass
    return _load_styled_font(size) if styled else _load_caption_font(size)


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


def _ends_sentence(text: str) -> bool:
    stripped = text.strip().rstrip(_CLOSING_PUNCT)
    return bool(stripped) and stripped[-1] in _SENTENCE_END_PUNCT


def _pop_groups(visible: list[TranscriptWord]) -> list[tuple[int, int]]:
    """Mirrors frontend/src/engine/playback.ts::popCaptionGroups."""
    groups: list[tuple[int, int]] = []
    index = 0
    while index < len(visible):
        first = visible[index]
        paired = (
            index + 1 < len(visible)
            and not _ends_sentence(first.text)
            and visible[index + 1].start - first.end <= POP_PAIR_MAX_GAP_SEC
        )
        size = 2 if paired else 1
        groups.append((index, index + size))
        index += size
    return groups


def _pop_caption_chunk(
    t: float,
    visible: list[TranscriptWord],
    groups: list[tuple[int, int]] | None = None,
) -> tuple[list[TranscriptWord], str | None]:
    """Mirrors frontend/src/engine/playback.ts::getPopCaptionChunk."""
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

    if groups is None:
        groups = _pop_groups(visible)
    start, end = next(group for group in groups if group[0] <= anchor < group[1])
    return visible[start:end], (
        visible[active_index].id if active_index >= 0 else None
    )


def _caption_font_size(
    preset: str,
    size_factor: float,
    short_side: int,
    min_size: int = 14,
    scale: float = 1.0,
) -> int:
    """Mirrors frontend/src/engine/captionStyles.ts::captionFontSize."""
    preset_scale = caption_preset(preset)["scale"]
    # The floor follows a scale under 1 so the smallest sizes still differ.
    floor = int(round(min_size * min(1.0, scale)))
    return max(
        floor, int(round(short_side * 0.026 * size_factor * preset_scale * scale))
    )


def _pill_metrics(font_size: int, shrunk: bool) -> tuple[int, int, int]:
    """Gap, side padding and top padding of the pill at a font size.

    Mirrors frontend/src/engine/captionStyles.ts::captionPillMetrics.
    """
    if shrunk:
        return (
            max(4, int(round(font_size * 0.35))),
            max(10, int(round(font_size * 0.75))),
            max(6, int(round(font_size * 0.42))),
        )
    return (
        max(5, int(round(font_size * 0.35))),
        max(10, int(round(font_size * 0.7))),
        max(6, int(round(font_size * 0.36))),
    )


def _caption_word_states(
    preset: str,
    chunk: list[TranscriptWord],
    active_id: str | None,
    t: float,
    highlight: bool,
) -> list[str]:
    """Mirrors frontend/src/engine/captionStyles.ts::captionWordStates."""
    if not highlight:
        return ["plain"] * len(chunk)
    if caption_preset(preset)["fill"]:
        return ["accent" if word.start <= t else "dim" for word in chunk]
    return ["accent" if word.id == active_id else "plain" for word in chunk]


def _halo_rgb(light: bool) -> tuple[int, int, int]:
    """Outline color for a word: white around a dark fill, ink otherwise."""
    return (255, 255, 255) if light else hex_to_rgb(CAPTION_INK)


@dataclass(frozen=True)
class _StyledOverlay:
    """A rendered caption line and where it sits on the frame."""

    bgr: np.ndarray
    alpha: np.ndarray
    x: int
    y: int
    band: tuple[int, int] | None


class _CaptionRenderer:
    """Draws captions in the project's style preset with word highlighting."""

    def __init__(
        self,
        words: list[TranscriptWord],
        width: int,
        height: int,
        position: str,
        highlight_active: bool,
        size_factor: float = 1.0,
        preset: str = "pill",
        look: CaptionLook | None = None,
    ) -> None:
        self.visible = sorted(
            (word for word in words if not word.cut and word.end > word.start),
            key=lambda word: word.start,
        )
        self.width = width
        self.height = height
        self.position = position
        self.highlight_active = highlight_active
        # Scale from the short side so vertical and square frames match 16:9.
        self.base = min(width, height)
        self.size_factor = size_factor
        self._margin = max(12, self.base // 44)
        # Cache the small caption pill as pre-split BGR + alpha arrays so each
        # frame only alpha-composites its bounding box directly in NumPy.
        self._cache: dict[
            tuple[tuple[str, ...], str | None], tuple[np.ndarray, np.ndarray]
        ] = {}
        self.spec = caption_preset(preset)
        self.look = look if look is not None else CaptionLook(
            accent=PILL_ACCENT if self.spec["box"] == "pill" else CAPTION_ACCENT,
            box_alpha=PILL_ALPHA if self.spec["box"] == "pill" else BAND_ALPHA,
        )
        self._pop_groups = (
            _pop_groups(self.visible) if self.spec["chunk"] == "pairs" else None
        )
        self._styled_cache: dict[
            tuple[tuple[str, ...], tuple[str, ...]], _StyledOverlay
        ] = {}

    def apply(self, frame: np.ndarray, t: float) -> None:
        if not self.visible:
            return
        if self.spec["box"] != "pill":
            self._apply_styled(frame, t)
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

    def _text(self, word: TranscriptWord) -> str:
        return word.text.upper() if self.look.uppercase else word.text

    def _font(self, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        return _load_look_font(self.look.font, size, self.spec["box"] != "pill")

    def _render_overlay(
        self, chunk: list[TranscriptWord], active_id: str | None
    ) -> Image.Image:
        look = self.look
        texts = [self._text(word) for word in chunk]
        base_size = _caption_font_size(
            "pill", self.size_factor, self.base, scale=look.scale
        )
        measure_draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        font = self._font(base_size)
        font_size = base_size
        gap, pad_x, pad_y = _pill_metrics(font_size, False)
        max_text_width = int(self.width * 0.88) - 2 * pad_x

        def measure(font_obj: ImageFont.FreeTypeFont | ImageFont.ImageFont, gap_px: int):
            widths = [float(measure_draw.textlength(text, font=font_obj)) for text in texts]
            total = sum(widths) + gap_px * max(0, len(chunk) - 1)
            return widths, total

        widths, total_width = measure(font, gap)
        while total_width > max_text_width and font_size > 12:
            font_size -= 2
            font = self._font(font_size)
            gap, pad_x, pad_y = _pill_metrics(font_size, True)
            max_text_width = int(self.width * 0.88) - 2 * pad_x
            widths, total_width = measure(font, gap)

        bbox = font.getbbox("Ag")
        text_height = max(1, int(bbox[3] - bbox[1]))
        pill_w = int(math.ceil(total_width)) + 2 * pad_x
        pill_h = text_height + 2 * pad_y
        radius = max(6, min(pill_h // 2, int(round(pill_h * 0.32))))

        overlay = Image.new("RGBA", (pill_w, pill_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        box_alpha = int(round(look.box_alpha * 255))
        draw.rounded_rectangle(
            [0, 0, pill_w - 1, pill_h - 1],
            radius=radius,
            fill=hex_to_rgb(look.box) + (box_alpha,),
            # The hairline fades out with a box more see-through than the default.
            outline=(255, 255, 255, min(34, int(round(34 * look.box_alpha / PILL_ALPHA)))),
            width=1,
        )

        text_y = pad_y - bbox[1]
        text_rgb = hex_to_rgb(look.text)
        positions: list[float] = []
        active: list[bool] = []
        cursor_x = float(pad_x)
        for word, text, word_width in zip(chunk, texts, widths):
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
                    fill=hex_to_rgb(look.accent) + (255,),
                )
            if not look.recolored:
                draw.text((cursor_x, text_y), text, font=font, fill=text_rgb + (255,))
            positions.append(cursor_x)
            active.append(is_active)
            cursor_x += word_width + gap
        if not look.recolored:
            return overlay

        # With a chosen color the box may be clear, and text drawn straight
        # onto a clear image darkens at its edges, so the letters go on as
        # flat layers. A word too close in color to what is behind it gets a
        # thin outline.
        guard = max(1, int(round(font_size * GUARD_STROKE)))
        guarded = [
            needs_guard(look.text, look.accent, 1.0)
            if is_active
            else needs_guard(look.text, look.box, look.box_alpha)
            for is_active in active
        ]

        def mask_of(indices: list[int], stroke_width: int) -> Image.Image:
            mask = Image.new("L", overlay.size, 0)
            mask_draw = ImageDraw.Draw(mask)
            for index in indices:
                mask_draw.text(
                    (positions[index], text_y),
                    texts[index],
                    font=font,
                    fill=255,
                    stroke_width=stroke_width,
                    stroke_fill=255,
                )
            return mask

        def layer(color: tuple[int, int, int], mask: Image.Image) -> Image.Image:
            flat = Image.new("RGBA", overlay.size, color + (0,))
            flat.putalpha(mask)
            return flat

        outlined = [index for index, flag in enumerate(guarded) if flag]
        if outlined:
            overlay.alpha_composite(
                layer(_halo_rgb(halo_is_light(look.text)), mask_of(outlined, guard))
            )
        overlay.alpha_composite(layer(text_rgb, mask_of(list(range(len(chunk))), 0)))
        return overlay

    def _apply_styled(self, frame: np.ndarray, t: float) -> None:
        if self._pop_groups is not None:
            chunk, active_id = _pop_caption_chunk(t, self.visible, self._pop_groups)
        else:
            chunk, active_id = _caption_chunk(t, self.visible)
        if not chunk:
            return

        states = _caption_word_states(
            self.spec["id"], chunk, active_id, t, self.highlight_active
        )
        key = (tuple(word.id for word in chunk), tuple(states))
        overlay = self._styled_cache.get(key)
        if overlay is None:
            overlay = self._render_styled(chunk, states)
            if len(self._styled_cache) >= _STYLED_CACHE_SIZE:
                self._styled_cache.pop(next(iter(self._styled_cache)))
            self._styled_cache[key] = overlay

        if overlay.band is not None:
            top, bottom = overlay.band
            strip = frame[top:bottom]
            alpha = int(round(self.look.box_alpha * 255))
            ink = np.array(hex_to_rgb(self.look.box)[::-1], dtype=np.uint8)
            tint = _muldiv255(np.broadcast_to(ink, strip.shape), np.uint8(alpha))
            strip[:] = np.clip(
                tint + _muldiv255(strip, np.uint8(255 - alpha)), 0, 255
            ).astype(np.uint8)

        # The shadow and stroke reach past the text, so the overlay can hang
        # over the frame edge and has to be clipped.
        frame_h, frame_w = frame.shape[:2]
        over_h, over_w = overlay.alpha.shape
        x0, y0 = max(0, overlay.x), max(0, overlay.y)
        x1 = min(frame_w, overlay.x + over_w)
        y1 = min(frame_h, overlay.y + over_h)
        if x1 <= x0 or y1 <= y0:
            return
        crop = (slice(y0 - overlay.y, y1 - overlay.y), slice(x0 - overlay.x, x1 - overlay.x))
        region = frame[y0:y1, x0:x1]
        alpha = overlay.alpha[crop][..., None]
        blended = _muldiv255(overlay.bgr[crop], alpha) + _muldiv255(region, 255 - alpha)
        region[:] = np.clip(blended, 0, 255).astype(np.uint8)

    def _render_styled(
        self, chunk: list[TranscriptWord], states: list[str]
    ) -> _StyledOverlay:
        spec = self.spec
        look = self.look
        texts = [self._text(word) for word in chunk]
        measure_draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        max_text_width = int(self.width * 0.88)
        font_size = _caption_font_size(
            spec["id"], self.size_factor, self.base, scale=look.scale
        )

        def measure(size: int):
            font_obj = self._font(size)
            gap_px = max(2, int(round(size * spec["gap"])))
            widths = [
                float(measure_draw.textlength(text, font=font_obj))
                for text in texts
            ]
            total = sum(widths) + gap_px * max(0, len(chunk) - 1)
            return font_obj, gap_px, widths, total

        font, gap, widths, total_width = measure(font_size)
        while total_width > max_text_width and font_size > 12:
            font_size -= 2
            font, gap, widths, total_width = measure(font_size)

        bbox = font.getbbox("Ag")
        text_h = max(1, int(bbox[3] - bbox[1]))
        text_w = int(math.ceil(total_width))
        stroke = (
            max(1, int(round(font_size * spec["stroke"]))) if spec["stroke"] > 0 else 0
        )
        everything = list(range(len(chunk)))
        fill_hex = {"plain": look.text, "accent": look.accent, "dim": look.text}
        # A dark word gets a light outline and shadow, so it stays readable
        # over a dark video. A word too close in color to the band behind it
        # gets a thin outline.
        light = [False] * len(chunk)
        stroked = everything if stroke else []
        if look.recolored:
            light = [halo_is_light(fill_hex[state]) for state in states]
            if spec["box"] == "band":
                stroked = [
                    index
                    for index in everything
                    if needs_guard(fill_hex[states[index]], look.box, look.box_alpha)
                ]
                if stroked:
                    stroke = max(1, int(round(font_size * GUARD_STROKE)))
        tones = [tone for tone in (False, True) if tone in light]
        shadows = [
            (
                int(round(font_size * offset)),
                font_size * blur,
                opacity,
            )
            for offset, blur, opacity in spec["shadows"]
        ]
        # A Gaussian blur fades out about three sigma from the edge.
        reach = max((dy + blur * 1.5 for dy, blur, _ in shadows), default=0.0)
        bleed = stroke + int(math.ceil(reach)) + 1

        band: tuple[int, int] | None = None
        if spec["box"] == "band":
            band_h = text_h + 2 * int(round(font_size * BAND_PAD_Y))
            band_top = 0 if self.position == "top" else self.height - band_h
            band = (max(0, band_top), min(self.height, band_top + band_h))
            text_y = band_top + (band_h - text_h) // 2
        elif self.position == "top":
            text_y = self._margin
        else:
            text_y = self.height - self._margin - text_h
        text_x = (self.width - text_w) // 2

        size = (text_w + 2 * bleed, text_h + 2 * bleed)
        positions: list[float] = []
        cursor_x = float(bleed)
        for word_width in widths:
            positions.append(cursor_x)
            cursor_x += word_width + gap
        baseline_y = bleed - bbox[1]

        def mask_of(indices: list[int], stroke_width: int) -> Image.Image:
            mask = Image.new("L", size, 0)
            draw = ImageDraw.Draw(mask)
            for index in indices:
                draw.text(
                    (positions[index], baseline_y),
                    texts[index],
                    font=font,
                    fill=255,
                    stroke_width=stroke_width,
                    stroke_fill=255,
                )
            return mask

        # Drawing text straight onto a clear image darkens its edges, so every
        # color goes on as a flat layer with the glyph shapes as its alpha.
        def layer(color: tuple[int, int, int], mask: Image.Image) -> Image.Image:
            flat = Image.new("RGBA", size, color + (0,))
            flat.putalpha(mask)
            return flat

        overlay = Image.new("RGBA", size, (0, 0, 0, 0))
        for tone in tones if shadows else []:
            # CSS casts a text shadow from the letters alone, without the stroke.
            letters = mask_of([i for i in everything if light[i] == tone], 0)
            for dy, blur, opacity in shadows:
                shifted = Image.new("L", size, 0)
                shifted.paste(letters, (0, dy))
                shadow = shifted.filter(ImageFilter.GaussianBlur(blur / 2.0))
                shadow = shadow.point(lambda value, k=opacity: int(round(value * k)))
                overlay.alpha_composite(
                    layer((255, 255, 255) if tone else (0, 0, 0), shadow)
                )
        for tone in tones:
            indices = [index for index in stroked if light[index] == tone]
            if indices:
                overlay.alpha_composite(
                    layer(_halo_rgb(tone), mask_of(indices, stroke))
                )

        fills = {
            "plain": (hex_to_rgb(look.text), 1.0),
            "accent": (hex_to_rgb(look.accent), 1.0),
            "dim": (hex_to_rgb(look.text), float(spec["dim"])),
        }
        for state, (color, opacity) in fills.items():
            indices = [index for index in everything if states[index] == state]
            if not indices:
                continue
            mask = mask_of(indices, 0)
            if opacity < 1.0:
                mask = mask.point(lambda value, k=opacity: int(round(value * k)))
            overlay.alpha_composite(layer(color, mask))

        rgba = np.asarray(overlay)
        return _StyledOverlay(
            bgr=np.ascontiguousarray(rgba[..., 2::-1]),
            alpha=np.ascontiguousarray(rgba[..., 3]),
            x=text_x - bleed,
            y=text_y - bleed,
            band=band,
        )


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
        accent: str | None = None,
        heading_font: str = "default",
    ) -> None:
        self.chapters = list(chapters)
        self.accent = hex_to_rgb(accent or DEFAULT_ACCENT)
        self.heading_font = heading_font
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

    def _title_font(self, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        """The heading font, or the card's own face while none is chosen."""
        return _load_look_font(self.heading_font, size, False)

    def _render_overlay(self, index: int, title: str) -> Image.Image:
        unit = self.unit
        measure_draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        number_text = f"{index + 1:02d}"

        title_size = max(13, int(round(28 * unit)))
        number_size = max(11, int(round(21 * unit)))
        title_font = self._title_font(title_size)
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
            title_font = self._title_font(title_size)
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

        # 2px vertical accent bar.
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
            fill=self.accent + (255,),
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


def _format_clock(seconds: float) -> str:
    whole = int(round(seconds))
    return f"{whole // 60}:{whole % 60:02d}"


def plan_export(edl: ProjectEDL, preset: ExportPreset) -> list[PlaybackSpan]:
    """Return the spans to render, or raise ExportNotPossible with the reason."""
    spans = compute_playback_spans(
        edl.source.duration,
        edl.cuts,
        edl.style.silenceMode,
        edl.style.silenceSpeed,
    )
    if not spans:
        raise ExportNotPossible(
            "All content is cut; restore at least one segment before exporting."
        )
    spec = _PRESET_SPECS.get(preset)
    if spec is not None and spec.is_gif:
        duration = sum(
            (span.end - span.start) / max(1e-6, span.speed) for span in spans
        )
        # Half a second of slack so an edit shown as 3:00 is never refused.
        if duration > GIF_MAX_DURATION_SEC + 0.5:
            raise ExportNotPossible(
                f"This edit runs {_format_clock(duration)}, and GIF export stops "
                f"at {_format_clock(GIF_MAX_DURATION_SEC)}.",
                hint="Cut it down, or export an MP4 instead.",
            )
    return spans


def _allocate_frames(spans: list[PlaybackSpan], fps: int) -> list[int]:
    """Frames per span, rounded on the running output timeline.

    Rounding each span on its own lets the error add up across cuts, and at
    12fps a heavily cut edit ends up visibly shorter or longer than it should.
    """
    counts: list[int] = []
    elapsed = 0.0
    placed = 0
    for span in spans:
        elapsed += (span.end - span.start) / max(1e-6, span.speed)
        boundary = int(math.floor(elapsed * fps + 0.5))
        counts.append(max(0, boundary - placed))
        placed = max(placed, boundary)
    if placed == 0 and counts:
        counts[0] = 1
    return counts


def _encode_gif(
    ffmpeg: str,
    frames_path: Path,
    output_path: Path,
    frame_count: int,
    report: Callable[[float, str], None],
) -> None:
    """Turn the lossless frames file into a looping GIF with one shared palette."""
    palette_path = frames_path.with_name("palette.png")
    report(_GIF_PALETTE_PROGRESS, "Building color palette")
    palette = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(frames_path),
            "-vf",
            _GIF_PALETTE_FILTER,
            "-frames:v",
            "1",
            "-update",
            "1",
            str(palette_path),
        ],
        capture_output=True,
        text=True,
    )
    if palette.returncode != 0:
        raise RuntimeError(f"FFmpeg GIF palette failed: {palette.stderr[-800:]}")

    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(frames_path),
        "-i",
        str(palette_path),
        "-lavfi",
        _GIF_ENCODE_FILTER,
        "-loop",
        "0",
        "-progress",
        "pipe:1",
        "-nostats",
        str(output_path),
    ]
    with tempfile.TemporaryFile(mode="w+b") as stderr_file:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=stderr_file, text=True
        )
        try:
            assert proc.stdout is not None
            total = max(1, frame_count)
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key != "frame" or not value.isdigit():
                    continue
                done = min(total, int(value))
                report(
                    _GIF_ENCODE_PROGRESS
                    + (0.99 - _GIF_ENCODE_PROGRESS) * done / total,
                    f"Encoding GIF frame {done}/{total}",
                )
            returncode = proc.wait()
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        if returncode != 0:
            stderr_file.seek(0)
            stderr_tail = stderr_file.read()[-1200:].decode("utf-8", errors="replace")
            raise RuntimeError(f"FFmpeg GIF encode failed ({returncode}): {stderr_tail}")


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

    spans = plan_export(edl, preset_key)

    def report(progress: float, message: str) -> None:
        if progress_cb is not None:
            progress_cb(max(0.05, min(1.0, float(progress))), message)

    preset_dims = PRESET_DIMENSIONS[preset_key]
    width, height = preset_dims.get(edl.style.aspectRatio, preset_dims["16:9"])
    source_video, _audio = project_media_paths(project_dir, edl.source.mediaUrl)
    if not source_video.is_file():
        raise FileNotFoundError(f"Normalized source video not found: {source_video}")

    report(0.05, "Preparing export")

    # Style values are authored against the 1080p reference canvas; scale them
    # with the output height so 720p / 540p exports match 1080p proportions.
    # Style values are tuned on the 1080p short side; vertical and square
    # outputs scale from their short side too so framing stays proportional.
    visual_scale = min(width, height) / 1080.0
    padding = max(0, int(round(edl.style.padding * visual_scale)))
    corner_radius = max(0, int(round(edl.style.cornerRadius * visual_scale)))

    inner_w, inner_h, offset_x, offset_y = _compute_inner_rect(
        width, height, padding, edl.source.width, edl.source.height
    )
    backdrop = build_backdrop(
        width, height, edl.style, project_dir=project_dir, visual_scale=visual_scale
    )
    shadow = shadow_opacity(edl.style.shadowStrength) if edl.style.shadow else 0.0
    if shadow > 0.0:
        backdrop = _apply_drop_shadow(
            backdrop, inner_w, inner_h, offset_x, offset_y, corner_radius, shadow
        )
    frame_look = FrameLook(edl.style.look, inner_w, inner_h)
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
            size_factor=CAPTION_SIZE_FACTORS.get(edl.style.captions.size, 1.0),
            preset=edl.style.captions.preset,
            look=caption_look(edl.style.captions, edl.style.accentColor),
        )

    pointer_cursor = cursor_renderer(edl, inner_w, inner_h)

    chapter_renderer: _ChapterRenderer | None = None
    if any(chapter.enabled for chapter in edl.chapters):
        chapter_renderer = _ChapterRenderer(
            edl.chapters,
            inner_w,
            inner_h,
            offset_x,
            offset_y,
            min(width, height),
            at_bottom=(
                edl.style.captions.enabled
                and edl.style.captions.position == "top"
            ),
            accent=edl.style.accentColor,
            heading_font=edl.style.headingFont,
        )

    card_renderer = TitleCardRenderer(
        edl.cards, spans, edl.style, edl.source.duration, width, height
    )

    ffmpeg = resolve_ffmpeg()
    temp_audio = project_dir / "rendered_audio.m4a"
    audio_path: Path | None = None
    gif_work_dir: Path | None = None
    cap = cv2.VideoCapture(str(source_video))
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open source video: {source_video}")

    proc: subprocess.Popen[bytes] | None = None
    stderr_file = tempfile.TemporaryFile(mode="w+b")
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if spec.is_gif:
            # Building the palette in the same FFmpeg run as the encode makes
            # it hold every frame in memory, about 2 MB each. The frames go to
            # a lossless file first and the GIF is encoded from that.
            gif_work_dir = Path(
                tempfile.mkdtemp(prefix="gif-", dir=output_path.parent)
            )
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
        if not spec.is_gif and sound_changes_export(edl.sound):
            report(0.1, "Mixing sound")
            audio_path = mix_export_audio(
                ffmpeg,
                project_dir,
                edl,
                spans,
                audio_path,
                temp_audio,
                sample_rate=spec.audio_sample_rate,
                bitrate=spec.audio_bitrate,
            )

        fps = spec.fps
        src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if src_fps <= 0.0:
            src_fps = float(TARGET_FPS)
        total_src_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

        segment_counts = _allocate_frames(spans, fps)
        total_output_frames = sum(segment_counts)
        frame_progress_span = (_GIF_PALETTE_PROGRESS - 0.15) if spec.is_gif else 0.80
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
        if gif_work_dir is not None:
            frames_path = gif_work_dir / "frames.mp4"
            cmd.extend(
                [
                    "-an",
                    "-c:v",
                    "libx264rgb",
                    "-preset",
                    "ultrafast",
                    "-qp",
                    "0",
                    str(frames_path),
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
        next_src_index = 0
        # A 12fps export and fast-forwarded pauses step over source frames.
        # Decoding past a short gap is far cheaper than a seek, which restarts
        # from the previous keyframe.
        max_skip = int(round(src_fps * 2))

        def read_source_frame(index: int) -> np.ndarray:
            nonlocal last_src_index, last_frame, next_src_index
            if total_src_frames > 0:
                index = max(0, min(total_src_frames - 1, index))
            else:
                index = max(0, index)
            if index == last_src_index and last_frame is not None:
                return last_frame
            if next_src_index < index <= next_src_index + max_skip:
                while next_src_index < index and cap.grab():
                    next_src_index += 1
            if next_src_index != index:
                cap.set(cv2.CAP_PROP_POS_FRAMES, float(index))
                next_src_index = index
            ok, frame = cap.read()
            if not ok or frame is None:
                if last_frame is not None:
                    return last_frame
                raise RuntimeError(f"Failed to read source frame at index {index}")
            next_src_index = index + 1
            last_src_index = index
            if not frame_look.neutral:
                frame = frame_look.grade(frame)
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
                if not frame_look.neutral:
                    warped = frame_look.vignette(warped)
                if pointer_cursor is not None:
                    pointer_cursor.apply(warped, src_t, (center_x, center_y, scale))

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

                # A title card covers the frame, captions and chapter titles included.
                if not (card_renderer and card_renderer.apply(canvas, src_t)):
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
                        0.15 + frame_progress_span * fraction,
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

        if gif_work_dir is not None:
            _encode_gif(ffmpeg, frames_path, output_path, written, report)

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
        if gif_work_dir is not None:
            shutil.rmtree(gif_work_dir, ignore_errors=True)
        if temp_audio.exists():
            try:
                temp_audio.unlink()
            except OSError:
                pass
