"""Common web color names and their hex values."""

from __future__ import annotations

import re

COLOR_NAMES: dict[str, str] = {
    "black": "#000000",
    "white": "#ffffff",
    "gray": "#808080",
    "grey": "#808080",
    "silver": "#c0c0c0",
    "red": "#ff0000",
    "dark red": "#8b0000",
    "maroon": "#800000",
    "crimson": "#dc143c",
    "orange": "#ffa500",
    "coral": "#ff7f50",
    "salmon": "#fa8072",
    "gold": "#ffd700",
    "yellow": "#ffff00",
    "olive": "#808000",
    "lime": "#00ff00",
    "green": "#008000",
    "light green": "#90ee90",
    "dark green": "#006400",
    "teal": "#008080",
    "turquoise": "#40e0d0",
    "cyan": "#00ffff",
    "aqua": "#00ffff",
    "blue": "#0000ff",
    "light blue": "#add8e6",
    "sky blue": "#87ceeb",
    "dark blue": "#00008b",
    "navy": "#000080",
    "indigo": "#4b0082",
    "purple": "#800080",
    "violet": "#ee82ee",
    "lavender": "#e6e6fa",
    "magenta": "#ff00ff",
    "fuchsia": "#ff00ff",
    "pink": "#ffc0cb",
    "hot pink": "#ff69b4",
    "brown": "#a52a2a",
    "beige": "#f5f5dc",
    "tan": "#d2b48c",
}

# Longest names first, so "dark blue" is not read as "blue".
COLOR_WORD = "|".join(
    name.replace(" ", r"[\s-]*")
    for name in sorted(COLOR_NAMES, key=len, reverse=True)
)
_BY_COMPACT_NAME = {name.replace(" ", ""): value for name, value in COLOR_NAMES.items()}
_HEX = r"#(?:[0-9a-f]{6}|[0-9a-f]{3})\b"
COLOR_MENTION = re.compile(rf"\b(?:{COLOR_WORD})\b|{_HEX}", re.I)


def is_color(mention: str) -> bool:
    return bool(COLOR_MENTION.fullmatch(mention.strip()))


def color_hex(mention: str) -> str:
    """Hex value of a color as typed: a name from the table or a hex code."""
    text = mention.strip().lower()
    if text.startswith("#"):
        digits = text[1:]
        if len(digits) == 3:
            digits = "".join(ch * 2 for ch in digits)
        return f"#{digits}"
    return _BY_COMPACT_NAME[re.sub(r"[\s-]+", "", text)]
