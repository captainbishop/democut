"""Caption style presets.

The table mirrors ``frontend/src/engine/caption-presets.json`` exactly (a
parity test keeps them in sync) so the export matches the live preview.
Lengths are in ems of the caption font size.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

CAPTION_TEXT = "#ffffff"
CAPTION_ACCENT = "#a5b4fc"
CAPTION_INK = "#0a0a10"
BAND_ALPHA = 0.72
BAND_PAD_Y = 0.55
POP_PAIR_MAX_GAP_SEC = 0.6
# The pill draws the spoken word on a filled box, so its accent is darker.
PILL_ACCENT = "#4f46e5"
PILL_ALPHA = 0.784
CAPTION_SCALE_MIN = 0.5
CAPTION_SCALE_MAX = 2.5
# A fill darker than this gets a light outline and shadow instead of dark ones.
DARK_FILL = 0.18
# Text closer than this contrast ratio to its box gets a thin outline.
LOW_CONTRAST = 3.0
GUARD_STROKE = 0.06

# Each shadow is (offset down, blur, opacity), as in CSS ``text-shadow``.
_SOFT_SHADOW = [(0.02, 0.06, 0.9), (0.05, 0.18, 0.85), (0.1, 0.45, 0.6)]

CAPTION_PRESETS: list[dict[str, Any]] = [
    {"id": "pill", "label": "Pill", "box": "pill", "chunk": "window", "scale": 1, "gap": 0.35, "stroke": 0, "shadows": [], "dim": 1, "fill": False},
    {"id": "minimal", "label": "Minimal", "box": "none", "chunk": "window", "scale": 1, "gap": 0.35, "stroke": 0, "shadows": _SOFT_SHADOW, "dim": 1, "fill": False},
    {"id": "outline", "label": "Outline", "box": "none", "chunk": "window", "scale": 1, "gap": 0.4, "stroke": 0.1, "shadows": [], "dim": 1, "fill": False},
    {"id": "band", "label": "Band", "box": "band", "chunk": "window", "scale": 1, "gap": 0.35, "stroke": 0, "shadows": [], "dim": 1, "fill": False},
    {"id": "karaoke", "label": "Karaoke", "box": "none", "chunk": "window", "scale": 1, "gap": 0.35, "stroke": 0, "shadows": _SOFT_SHADOW, "dim": 0.5, "fill": True},
    {"id": "pop", "label": "Pop", "box": "none", "chunk": "pairs", "scale": 1.9, "gap": 0.3, "stroke": 0.07, "shadows": [(0.06, 0.3, 0.55)], "dim": 1, "fill": False},
]

# The fonts and the values above from PILL_ACCENT on mirror
# ``frontend/src/engine/caption-look.json`` (parity-tested). The preview loads
# these same files, so a face comes out the same in both places. capHeight and
# descent are the ink of "Ag" above and below the baseline, and lineAscent and
# lineDescent are the font's own line metrics, all in ems.
FONT_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
CAPTION_FONTS: list[dict[str, Any]] = [
    {"id": "inter", "label": "Inter", "file": "Inter-Bold.otf", "hint": "Clean sans serif", "capHeight": 0.728, "descent": 0.216, "lineAscent": 0.969, "lineDescent": 0.241},
    {"id": "montserrat", "label": "Montserrat", "file": "Montserrat-Bold.otf", "hint": "Wide geometric sans serif", "capHeight": 0.7, "descent": 0.202, "lineAscent": 0.968, "lineDescent": 0.251},
    {"id": "roboto-slab", "label": "Roboto Slab", "file": "RobotoSlab-Bold.otf", "hint": "Slab serif", "capHeight": 0.711, "descent": 0.214, "lineAscent": 1.048, "lineDescent": 0.271},
    {"id": "jetbrains-mono", "label": "JetBrains Mono", "file": "JetBrainsMono-Bold.ttf", "hint": "Monospaced code font", "capHeight": 0.73, "descent": 0.18, "lineAscent": 1.02, "lineDescent": 0.3},
    {"id": "bebas-neue", "label": "Bebas Neue", "file": "BebasNeue-Bold.otf", "hint": "Tall condensed capitals", "capHeight": 0.708, "descent": 0.008, "lineAscent": 0.75, "lineDescent": 0.25},
    {"id": "comfortaa", "label": "Comfortaa", "file": "Comfortaa-Bold.ttf", "hint": "Rounded letters", "capHeight": 0.781, "descent": 0.227, "lineAscent": 0.881, "lineDescent": 0.234},
]
CAPTION_FONT_IDS: tuple[str, ...] = tuple(item["id"] for item in CAPTION_FONTS)
CAPTION_FONT_FILES: frozenset[str] = frozenset(item["file"] for item in CAPTION_FONTS)
DEFAULT_CAPTION_FONT = "default"

CAPTION_PRESET_IDS: tuple[str, ...] = tuple(item["id"] for item in CAPTION_PRESETS)
DEFAULT_CAPTION_PRESET = "pill"

_PRESETS_BY_ID = {item["id"]: item for item in CAPTION_PRESETS}
_FONTS_BY_ID = {item["id"]: item for item in CAPTION_FONTS}


def caption_preset(preset_id: str) -> dict[str, Any]:
    """Return the preset table row, falling back to the default look."""
    return _PRESETS_BY_ID.get(preset_id, _PRESETS_BY_ID[DEFAULT_CAPTION_PRESET])


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    value = color.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def caption_font_path(font_id: str) -> Path | None:
    """Return the bundled file for a font id, or None for the preset's own face."""
    font = _FONTS_BY_ID.get(font_id)
    return FONT_DIR / font["file"] if font else None


def _channel(value: int) -> float:
    share = value / 255.0
    return share / 12.92 if share <= 0.04045 else ((share + 0.055) / 1.055) ** 2.4


def relative_luminance(color: str) -> float:
    """WCAG relative luminance, 0 for black to 1 for white."""
    red, green, blue = hex_to_rgb(color)
    return 0.2126 * _channel(red) + 0.7152 * _channel(green) + 0.0722 * _channel(blue)


def contrast_ratio(first: str, second: str) -> float:
    lighter, darker = sorted(
        (relative_luminance(first), relative_luminance(second)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


def halo_is_light(fill: str) -> bool:
    """Mirrors frontend/src/engine/captionStyles.ts::captionHaloIsLight."""
    return relative_luminance(fill) < DARK_FILL


def needs_guard(fill: str, box: str, box_alpha: float) -> bool:
    """Mirrors frontend/src/engine/captionStyles.ts::captionNeedsGuard."""
    return box_alpha < 0.5 or contrast_ratio(fill, box) < LOW_CONTRAST


@dataclass(frozen=True)
class CaptionLook:
    """A caption style with every unset value filled in from its preset."""

    font: str = DEFAULT_CAPTION_FONT
    scale: float = 1.0
    text: str = CAPTION_TEXT
    accent: str = PILL_ACCENT
    box: str = CAPTION_INK
    box_alpha: float = PILL_ALPHA
    uppercase: bool = False
    # False while every color is the preset's own, so the drawing is unchanged.
    recolored: bool = False


def caption_look(captions: Any, accent: str | None = None) -> CaptionLook:
    """Mirrors frontend/src/engine/captionStyles.ts::captionLook.

    ``accent`` is the video's accent color. The spoken word takes it while
    the captions have no accent of their own.
    """
    spec = caption_preset(captions.preset)
    is_pill = spec["box"] == "pill"
    opacity = captions.boxOpacity
    own_accent = captions.accentColor or accent
    return CaptionLook(
        font=captions.font if captions.font in _FONTS_BY_ID else DEFAULT_CAPTION_FONT,
        scale=min(CAPTION_SCALE_MAX, max(CAPTION_SCALE_MIN, float(captions.scale))),
        text=captions.textColor or CAPTION_TEXT,
        accent=own_accent or (PILL_ACCENT if is_pill else CAPTION_ACCENT),
        box=captions.boxColor or CAPTION_INK,
        box_alpha=(
            float(opacity)
            if opacity is not None
            else (PILL_ALPHA if is_pill else BAND_ALPHA)
        ),
        uppercase=bool(captions.uppercase),
        recolored=any(
            value is not None
            for value in (
                captions.textColor,
                own_accent,
                captions.boxColor,
                captions.boxOpacity,
            )
        ),
    )
