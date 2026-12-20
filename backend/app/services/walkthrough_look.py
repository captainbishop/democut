"""The designed finish of a generated walkthrough: its look and its title cards.

The look comes from the product's own page: its background picks a light or
dark stage, and its brand colour becomes the accent. Card text is cut to
what a full-frame title can carry.
"""

from __future__ import annotations

import colorsys
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from ..models import TITLE_CARD_LINE_CHARS, TITLE_CARD_WORDMARK_CHARS, VideoStyle
from .caption_styles import contrast_ratio, hex_to_rgb, relative_luminance
from .themes import DEFAULT_ACCENT, THEMES, apply_theme, theme
from .title_cards import TITLE_CARDS, auto_ground

DARK_STAGE = "graphite"
LIGHT_STAGE = "clean-light"
# Below this the page reads as dark.
DARK_PAGE_LUMINANCE = 0.3
# Title-size type needs less contrast than body text.
ACCENT_MIN_CONTRAST = 3.0

INTRO_MAX_WORDS = 6
SECTION_MIN_WORDS = 2
SECTION_MAX_WORDS = 5
MAX_SECTION_CARDS = 4

INTRO_CARD_SEC = 2.8
SECTION_CARD_SEC = 2.2
END_CARD_SEC = 3.2

# Read in the browser: the page's own colours, as hex, with see-through ones left out.
PAGE_COLORS_SCRIPT = r"""
() => {
  const hex = (value) => {
    const m = /rgba?\(([^)]+)\)/.exec(value || "");
    if (!m) return null;
    const parts = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number);
    if (parts.length < 3 || parts.slice(0, 3).some((v) => Number.isNaN(v))) return null;
    if (parts.length > 3 && parts[3] < 0.5) return null;
    return "#" + parts.slice(0, 3).map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0")).join("");
  };
  const bg = (el) => (el ? hex(getComputedStyle(el).backgroundColor) : null);
  const main = document.querySelector("main, [role='main'], #root > *, #app > *, #__next > *");
  const fills = {};
  for (const el of document.querySelectorAll("button, a, [role='button']")) {
    const rect = el.getBoundingClientRect();
    if (rect.width < 24 || rect.height < 16) continue;
    const style = getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") continue;
    const fill = hex(style.backgroundColor);
    if (fill) fills[fill] = (fills[fill] || 0) + 1;
  }
  return {
    themeColor: document.querySelector('meta[name="theme-color"]')?.getAttribute("content") || "",
    html: bg(document.documentElement),
    body: bg(document.body),
    main: bg(main),
    text: hex(getComputedStyle(document.body).color),
    fills,
  };
}
"""

_HEX6 = re.compile(r"^#[0-9a-f]{6}$")
_HEX3 = re.compile(r"^#[0-9a-f]{3}$")
_RGB = re.compile(r"rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)")


def normalize_hex(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if _HEX6.match(text):
        return text
    if _HEX3.match(text):
        return "#" + "".join(ch * 2 for ch in text[1:])
    match = _RGB.match(text)
    if match:
        return "#" + "".join(f"{min(255, int(v)):02x}" for v in match.groups())
    return None


def _hls(color: str) -> tuple[float, float, float]:
    red, green, blue = hex_to_rgb(color)
    return colorsys.rgb_to_hls(red / 255, green / 255, blue / 255)


def _from_hls(hue: float, lightness: float, saturation: float) -> str:
    red, green, blue = colorsys.hls_to_rgb(hue, lightness, saturation)
    return "#" + "".join(f"{int(round(v * 255)):02x}" for v in (red, green, blue))


def is_saturated(color: str) -> bool:
    _, lightness, saturation = _hls(color)
    return saturation >= 0.35 and 0.12 <= lightness <= 0.88


def is_orange(color: str) -> bool:
    hue, _, _ = _hls(color)
    return is_saturated(color) and 15 / 360 <= hue <= 48 / 360


def brand_color(colors: dict[str, Any]) -> str | None:
    """The most common saturated fill among buttons and links, else a saturated theme-color."""
    fills = Counter()
    for raw, count in (colors.get("fills") or {}).items():
        color = normalize_hex(raw)
        if color and is_saturated(color):
            fills[color] += int(count or 0)
    if fills:
        return fills.most_common(1)[0][0]
    meta = normalize_hex(colors.get("themeColor"))
    if meta and is_saturated(meta):
        return meta
    return None


def page_ground(colors: dict[str, Any]) -> str:
    for key in ("main", "body", "html"):
        color = normalize_hex(colors.get(key))
        if color:
            return color
    return "#ffffff"


def stage_ground(theme_id: str) -> str:
    """The ground a title card gets on this theme."""
    style = VideoStyle()
    apply_theme(style, theme_id)
    return TITLE_CARDS["grounds"][auto_ground(style)]["ground"]


def fit_accent(color: str, ground: str) -> tuple[str, bool]:
    """Move only the lightness until the accent stands out on the card ground."""
    if contrast_ratio(color, ground) >= ACCENT_MIN_CONTRAST:
        return color, False
    hue, lightness, saturation = _hls(color)
    step = 0.02 if relative_luminance(ground) < 0.4 else -0.02
    fitted = color
    for _ in range(45):
        lightness = min(1.0, max(0.0, lightness + step))
        fitted = _from_hls(hue, lightness, saturation)
        if contrast_ratio(fitted, ground) >= ACCENT_MIN_CONTRAST:
            break
    return fitted, True


@dataclass
class Look:
    theme: str
    accent: str
    page_dark: bool
    brand: str | None
    reason: str

    def for_director(self) -> dict[str, Any]:
        return {"page_is_dark": self.page_dark, "brand_color": self.brand, "suggested_theme": self.theme}


def offered_themes(look: Look) -> list[dict[str, str]]:
    """Themes a director may pick. Warm orange stages only suit an orange product."""
    keep_orange = bool(look.brand and is_orange(look.brand))
    return [
        {"id": item["id"], "label": item["label"], "hint": item["hint"]}
        for item in THEMES
        if keep_orange or item["id"] != "sunset"
    ]


def read_look(colors: dict[str, Any]) -> Look:
    ground = page_ground(colors)
    dark = relative_luminance(ground) < DARK_PAGE_LUMINANCE
    return finish_look(DARK_STAGE if dark else LIGHT_STAGE, dark, brand_color(colors))


def finish_look(theme_id: str, page_dark: bool, brand: str | None) -> Look:
    """Set the accent for a theme and say why, in one sentence."""
    if theme(theme_id) is None:
        theme_id = DARK_STAGE if page_dark else LIGHT_STAGE
    label = theme(theme_id)["label"]
    page = "dark" if page_dark else "light"
    if brand:
        accent, moved = fit_accent(brand, stage_ground(theme_id))
        source = f"the page's own colour {brand}"
        if moved:
            source += f", shifted to {accent} so it reads on the cards"
        reason = f"{label} sets off the {page} page, and the accent is {source}."
    else:
        accent, _ = fit_accent(DEFAULT_ACCENT, stage_ground(theme_id))
        reason = f"{label} sets off the {page} page. The page has no clear brand colour, so the accent stays the default."
    return Look(theme=theme_id, accent=accent, page_dark=page_dark, brand=brand, reason=reason)


# --- Card text ------------------------------------------------------------------


def card_words(text: Any, most: int, least: int = 1) -> str:
    """Words for a card: cleaned, cut to ``most`` words, or empty below ``least``."""
    cleaned = re.sub(r"[^\w\s&'+./-]", " ", str(text or ""))
    words = cleaned.split()
    if len(words) < least:
        return ""
    line = " ".join(words[:most]).strip(" .,-/")
    return line[:TITLE_CARD_LINE_CHARS].strip()


def intro_text(headline: str, director_words: str, name: str) -> str:
    """The page's headline when it is short, otherwise the director's words, otherwise the name."""
    short = card_words(headline, INTRO_MAX_WORDS + 1)
    if short and len(short.split()) <= INTRO_MAX_WORDS:
        return short
    return card_words(director_words, INTRO_MAX_WORDS) or card_words(name, INTRO_MAX_WORDS) or "Product tour"


def section_text(kind: str, label: str) -> str:
    """Two to five words naming the part a step starts."""
    words = card_words(label, SECTION_MAX_WORDS)
    if not words:
        return "A closer look"
    if len(words.split()) >= SECTION_MIN_WORDS:
        return words
    lead = {"click": "Try", "type": "Fill in", "hover": "Meet", "press": "Back to"}.get(kind, "Inside")
    return card_words(f"{lead} {words}", SECTION_MAX_WORDS)


def clean_section(text: Any) -> str:
    words = card_words(text, SECTION_MAX_WORDS)
    return words if len(words.split()) >= SECTION_MIN_WORDS else ""


def wordmark_text(name: str) -> str:
    return card_words(name, 6)[:TITLE_CARD_WORDMARK_CHARS].strip() or "Demo"


def end_line(host: str) -> str:
    host = re.sub(r"^www\.", "", (host or "").strip().lower())
    if not host or re.match(r"^(localhost|\d{1,3}(\.\d{1,3}){3}|\[)", host):
        return "Try it yourself"
    return host[:TITLE_CARD_LINE_CHARS]
