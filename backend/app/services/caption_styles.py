"""Caption style presets.

The table mirrors ``frontend/src/engine/caption-presets.json`` exactly (a
parity test keeps them in sync) so the export matches the live preview.
Lengths are in ems of the caption font size.
"""

from __future__ import annotations

from typing import Any

CAPTION_TEXT = "#ffffff"
CAPTION_ACCENT = "#a5b4fc"
CAPTION_INK = "#0a0a10"
BAND_ALPHA = 0.72
BAND_PAD_Y = 0.55
POP_PAIR_MAX_GAP_SEC = 0.6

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

CAPTION_PRESET_IDS: tuple[str, ...] = tuple(item["id"] for item in CAPTION_PRESETS)
DEFAULT_CAPTION_PRESET = "pill"

_PRESETS_BY_ID = {item["id"]: item for item in CAPTION_PRESETS}


def caption_preset(preset_id: str) -> dict[str, Any]:
    """Return the preset table row, falling back to the default look."""
    return _PRESETS_BY_ID.get(preset_id, _PRESETS_BY_ID[DEFAULT_CAPTION_PRESET])


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    value = color.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))
