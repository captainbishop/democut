"""Video themes: named bundles of style values.

The table mirrors ``frontend/src/engine/themes.json`` exactly (a parity test
keeps them in sync). Applying a theme copies its values into the style, so
each one stays editable afterwards.
"""

from __future__ import annotations

from typing import Any

# How the drop shadow under the recording is drawn. ``drop`` and ``blur`` are
# shares of the frame height. A strength of ``SHADOW_DEFAULT_STRENGTH`` gives
# ``SHADOW_DEFAULT_OPACITY``, which is the shadow every project had before the
# strength could be set.
SHADOW_DEFAULT_STRENGTH = 0.5
SHADOW_DEFAULT_OPACITY = 0.55
SHADOW_MAX_OPACITY = 0.9
SHADOW_DROP = 0.012
SHADOW_BLUR = 0.022

# The accent of chapter cards while the style has no accent of its own.
DEFAULT_ACCENT = "#818cf8"

THEMES: list[dict[str, Any]] = [
    {
        "id": "midnight", "label": "Midnight", "hint": "Indigo glow on black, the look every project starts with",
        "style": {"backdrop": "midnight-indigo", "backdropColor": "#1f1f23", "backdropColor2": "#0a0a0a", "backdropAngle": 135, "padding": 48, "cornerRadius": 18, "shadow": True, "shadowStrength": 0.5, "accentColor": None, "headingFont": "default"},
        "captions": {"preset": "pill", "font": "default", "textColor": None, "accentColor": None, "boxColor": None, "boxOpacity": None},
    },
    {
        "id": "clean-light", "label": "Clean Light", "hint": "Off-white stage, soft shadow, dark type, one orange accent",
        "style": {"backdrop": "custom-gradient", "backdropColor": "#f7f6f2", "backdropColor2": "#e8e6df", "backdropAngle": 160, "padding": 72, "cornerRadius": 14, "shadow": True, "shadowStrength": 0.3, "accentColor": "#f26a1b", "headingFont": "inter"},
        "captions": {"preset": "pill", "font": "inter", "textColor": "#18181b", "accentColor": None, "boxColor": "#ffffff", "boxOpacity": 0.94},
    },
    {
        "id": "paper", "label": "Paper", "hint": "Warm cream page, slab serif headings, terracotta accent",
        "style": {"backdrop": "custom-gradient", "backdropColor": "#f4ecdc", "backdropColor2": "#e6d8bd", "backdropAngle": 150, "padding": 64, "cornerRadius": 8, "shadow": True, "shadowStrength": 0.35, "accentColor": "#c2603a", "headingFont": "roboto-slab"},
        "captions": {"preset": "pill", "font": "roboto-slab", "textColor": "#2a2118", "accentColor": None, "boxColor": "#fbf6ea", "boxOpacity": 0.95},
    },
    {
        "id": "graphite", "label": "Graphite", "hint": "Neutral dark grey, quiet, with an amber accent",
        "style": {"backdrop": "custom-gradient", "backdropColor": "#2c2c30", "backdropColor2": "#131315", "backdropAngle": 160, "padding": 56, "cornerRadius": 12, "shadow": True, "shadowStrength": 0.6, "accentColor": "#e5b567", "headingFont": "montserrat"},
        "captions": {"preset": "pill", "font": "inter", "textColor": "#18181b", "accentColor": None, "boxColor": "#e4e4e7", "boxOpacity": 0.94},
    },
    {
        "id": "aurora", "label": "Aurora", "hint": "Teal fading to violet, rounded and soft",
        "style": {"backdrop": "custom-gradient", "backdropColor": "#14716c", "backdropColor2": "#43267e", "backdropAngle": 135, "padding": 56, "cornerRadius": 20, "shadow": True, "shadowStrength": 0.6, "accentColor": "#5eead4", "headingFont": "comfortaa"},
        "captions": {"preset": "pill", "font": "comfortaa", "textColor": "#10282c", "accentColor": None, "boxColor": "#f0fdfa", "boxOpacity": 0.92},
    },
    {
        "id": "sunset", "label": "Sunset", "hint": "Burnt orange fading to rose, warm and bold",
        "style": {"backdrop": "custom-gradient", "backdropColor": "#d9773f", "backdropColor2": "#a5345a", "backdropAngle": 135, "padding": 60, "cornerRadius": 22, "shadow": True, "shadowStrength": 0.5, "accentColor": "#ffd08a", "headingFont": "montserrat"},
        "captions": {"preset": "outline", "font": "montserrat", "textColor": None, "accentColor": None, "boxColor": None, "boxOpacity": None},
    },
    {
        "id": "ocean", "label": "Ocean", "hint": "Deep blue, calm, with an azure accent",
        "style": {"backdrop": "custom-gradient", "backdropColor": "#0d4a7a", "backdropColor2": "#061f3e", "backdropAngle": 165, "padding": 52, "cornerRadius": 16, "shadow": True, "shadowStrength": 0.65, "accentColor": "#1d8fe1", "headingFont": "inter"},
        "captions": {"preset": "pill", "font": "default", "textColor": "#ffffff", "accentColor": None, "boxColor": "#061a33", "boxOpacity": 0.88},
    },
    {
        "id": "terminal", "label": "Terminal", "hint": "Near black, green accent, code font, dark and techy",
        "style": {"backdrop": "custom-gradient", "backdropColor": "#0e130f", "backdropColor2": "#050705", "backdropAngle": 180, "padding": 40, "cornerRadius": 6, "shadow": True, "shadowStrength": 0.5, "accentColor": "#22c55e", "headingFont": "jetbrains-mono"},
        "captions": {"preset": "band", "font": "jetbrains-mono", "textColor": "#e5e7eb", "accentColor": None, "boxColor": "#040604", "boxOpacity": 0.82},
    },
    {
        "id": "blueprint", "label": "Blueprint", "hint": "Navy drafting sheet, pale blue accent, tall capitals",
        "style": {"backdrop": "custom-gradient", "backdropColor": "#17315d", "backdropColor2": "#0c1d3c", "backdropAngle": 180, "padding": 64, "cornerRadius": 4, "shadow": True, "shadowStrength": 0.4, "accentColor": "#8ec5ff", "headingFont": "bebas-neue"},
        "captions": {"preset": "band", "font": "default", "textColor": "#ffffff", "accentColor": None, "boxColor": "#0a1830", "boxOpacity": 0.8},
    },
    {
        "id": "mono", "label": "Mono", "hint": "White stage, black caption box, high contrast, no color",
        "style": {"backdrop": "custom-color", "backdropColor": "#ffffff", "backdropColor2": "#e5e5e5", "backdropAngle": 135, "padding": 64, "cornerRadius": 0, "shadow": True, "shadowStrength": 0.7, "accentColor": "#ffffff", "headingFont": "inter"},
        "captions": {"preset": "pill", "font": "inter", "textColor": "#ffffff", "accentColor": "#52525b", "boxColor": "#000000", "boxOpacity": 1},
    },
]

THEME_IDS: tuple[str, ...] = tuple(item["id"] for item in THEMES)
THEME_STYLE_FIELDS: tuple[str, ...] = tuple(THEMES[0]["style"])
THEME_CAPTION_FIELDS: tuple[str, ...] = tuple(THEMES[0]["captions"])

_THEMES_BY_ID = {item["id"]: item for item in THEMES}


def theme(theme_id: str | None) -> dict[str, Any] | None:
    """Return the theme table row, or None for an id that is not a theme."""
    return _THEMES_BY_ID.get(theme_id or "")


def shadow_opacity(strength: float) -> float:
    """How dark the drop shadow is at a strength from 0 to 1.

    Mirrors frontend/src/engine/themes.ts::shadowOpacity.
    """
    value = min(1.0, max(0.0, float(strength)))
    if value <= SHADOW_DEFAULT_STRENGTH:
        return SHADOW_DEFAULT_OPACITY * (value / SHADOW_DEFAULT_STRENGTH)
    over = (value - SHADOW_DEFAULT_STRENGTH) / (1.0 - SHADOW_DEFAULT_STRENGTH)
    return SHADOW_DEFAULT_OPACITY + (SHADOW_MAX_OPACITY - SHADOW_DEFAULT_OPACITY) * over


def apply_theme(style: Any, theme_id: str) -> None:
    """Copy a theme's values into ``style`` and record which theme it was."""
    spec = _THEMES_BY_ID[theme_id]
    for key, value in spec["style"].items():
        setattr(style, key, value)
    for key, value in spec["captions"].items():
        setattr(style.captions, key, value)
    style.theme = theme_id


def theme_matches(style: Any, theme_id: str | None) -> bool:
    """True while the style still has every value the theme set.

    Mirrors frontend/src/engine/themes.ts::themeMatches.
    """
    spec = theme(theme_id)
    if spec is None:
        return False
    return all(
        getattr(style, key) == value for key, value in spec["style"].items()
    ) and all(
        getattr(style.captions, key) == value
        for key, value in spec["captions"].items()
    )


__all__ = [
    "DEFAULT_ACCENT",
    "SHADOW_BLUR",
    "SHADOW_DEFAULT_OPACITY",
    "SHADOW_DEFAULT_STRENGTH",
    "SHADOW_DROP",
    "SHADOW_MAX_OPACITY",
    "THEMES",
    "THEME_CAPTION_FIELDS",
    "THEME_IDS",
    "THEME_STYLE_FIELDS",
    "apply_theme",
    "shadow_opacity",
    "theme",
    "theme_matches",
]
