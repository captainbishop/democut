from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Literal, NamedTuple

import httpx

from ..models import ProjectEDL
from .director_tools import TOOL_SCHEMAS, ToolActionResult, execute_tool_calls

logger = logging.getLogger(__name__)

FIREWORKS_CHAT_URL = "https://api.fireworks.ai/inference/v1/chat/completions"
DEFAULT_FIREWORKS_MODEL = "auto"
FIREWORKS_DIRECTOR_MODEL = (
    os.environ.get("FIREWORKS_DIRECTOR_MODEL") or DEFAULT_FIREWORKS_MODEL
)
FIREWORKS_TIMEOUT_SEC = 60.0


class DirectorResult(NamedTuple):
    """Outcome of a director command plus Fireworks Nexus Auto telemetry."""

    edl: ProjectEDL
    actions: list[ToolActionResult]
    engine: Literal["fireworks", "local"]
    model: str | None
    latency_ms: int | None

_QUOTED_SPANS = (
    re.compile(r'"[^"]*"'),
    re.compile(r"“[^”]*”"),
    re.compile(r"(?<![\w])'[^']+'(?![\w])"),
)
_SPLIT_RE = re.compile(r"\s*(?:;|,|\band\b|\bthen\b|(?<!\d)\.(?!\d))\s*", re.I)

_BACKDROP_ALIASES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bmidnight[\s-]*indigo\b|\bmidnight\b|\bindigo\b", re.I), "midnight-indigo"),
    (re.compile(r"\bember[\s-]*slate\b|\bember\b|\bslate\b", re.I), "ember-slate"),
    (re.compile(r"\bemerald[\s-]*dusk\b|\bemerald\b|\bdusk\b", re.I), "emerald-dusk"),
    (re.compile(r"\bclean[\s-]*dark\b|\bgraphite\b", re.I), "clean-dark"),
    (re.compile(r"\baurora\b", re.I), "aurora"),
    (re.compile(r"\borchid\b", re.I), "orchid"),
    (re.compile(r"\bsunset\b", re.I), "sunset"),
    (re.compile(r"\bocean\b", re.I), "ocean"),
    (re.compile(r"\blagoon\b", re.I), "lagoon"),
    (re.compile(r"\bpeach\b", re.I), "peach"),
    (re.compile(r"\bmist\b", re.I), "mist"),
    (re.compile(r"\bsteel\b", re.I), "steel"),
)

# Solid presets only match when the clause is clearly about the backdrop.
_BACKDROP_WORD = re.compile(r"\b(?:backdrop|background|bg|solid)\b", re.I)
_SOLID_ALIASES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bblack\b", re.I), "solid-black"),
    (re.compile(r"\bcharcoal\b", re.I), "solid-charcoal"),
    (re.compile(r"\bnavy\b", re.I), "solid-navy"),
    (re.compile(r"\bforest\b|\bgreen\b", re.I), "solid-forest"),
    (re.compile(r"\bsand\b|\bbeige\b", re.I), "solid-sand"),
    (re.compile(r"\bwhite\b", re.I), "solid-white"),
)
_HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")

_CHAPTER_ADD_TIME_FIRST = re.compile(
    r"\b(?:add|create|insert|put)\s+(?:a\s+)?chapter\s+(?:at\s+|from\s+)?"
    r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)?"
    r"(?:\s*(?:titled|named|called|with\s+title|:|-|—)\s*(.+?))?\s*$",
    re.I,
)
_CHAPTER_ADD_TITLE_FIRST = re.compile(
    r"\b(?:add|create|insert|put)\s+(?:a\s+)?chapter\s+"
    r"(?:titled|named|called)\s+(.+?)\s+at\s+(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)?\s*$",
    re.I,
)
_CHAPTER_ADD_BARE_TITLE = re.compile(
    r"\b(?:add|create|insert|put)\s+(?:a\s+)?chapter\s+(.+?)\s+at\s+"
    r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)?\s*$",
    re.I,
)
_CHAPTER_REMOVE = re.compile(
    r"\b(?:remove|delete|drop)\s+(?:the\s+)?(last\s+)?chapters?\b(?:\s+(.*))?$",
    re.I,
)
_AUTO_CHAPTERS = re.compile(
    r"\bauto[\s-]?(?:chapters?|chapter\s+markers?|chapterize)\b"
    r"|\bauto[\s-]?(?:generate|create|add|build)\b.*\b(?:chapters?|chapter\s+markers?)\b"
    r"|\b(?:generate|create|make|build)\s+(?:all\s+)?(?:the\s+)?(?:ai\s+|smart\s+|auto\s+)?"
    r"(?:(?:up\s+to|max(?:imum)?(?:\s+of)?)\s+)?(?:\d+\s+)?(?:chapters?|chapter\s+markers?)\b"
    r"|\badd\s+(?:all\s+)?(?:the\s+)?(?:ai\s+|smart\s+|auto\s+)?(?:chapters|chapter\s+markers)\b"
    r"|\b(?:chapters?|chapter\s+markers?)\s+automatically\b"
    r"|\bchapterize\b",
    re.I,
)
_CHAPTER_COUNT = re.compile(
    r"\b(\d+)\s+(?:auto[\s-]?|smart\s+|ai\s+)?(?:chapters?|chapter\s+markers?)\b"
    r"|\bmax(?:imum)?(?:\s+of)?\s+(\d+)\b",
    re.I,
)
_POLISH_DEMO = re.compile(
    r"\bdemo[\s-]?polish\b"
    r"|\bone[\s-]?click\s+polish\b"
    r"|\bpolish\s+(?:the\s+|this\s+|my\s+)?(?:demo|video|edit|project)\b"
    r"|\bpolish\s+for\s+(?:a\s+|the\s+)?demo\b"
    r"|\bdemo[\s-]?ready\b"
    r"|\bauto[\s-]?polish\b"
    r"|\bpolish\s+it\b",
    re.I,
)

_ZOOM_CLEAR = re.compile(
    r"\b(?:clear|remove|delete|reset|wipe)\s+(?:all\s+)?(?:the\s+)?zooms?\b(?!\s*#?\d)",
    re.I,
)
_ZOOM_ADD = re.compile(
    r"\bzoom(?:\s+in)?(?:\s+(?:on|from|between|region))?\s+"
    r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds)\s*(?:to|until|through|-|–)\s*"
    r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds)?"
    r"(?:\s*(?:at|by|to)\s*(\d+(?:\.\d+)?)\s*x)?",
    re.I,
)
_ZOOM_ADD_FROM = re.compile(
    r"\bzoom(?:\s+in)?\s+(?:from|between)\s+(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)?\s*"
    r"(?:to|and|-|–)\s*(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds)?"
    r"(?:\s*(?:at|by|to)\s*(\d+(?:\.\d+)?)\s*x)?",
    re.I,
)
_ZOOM_INDEX_SCALE = re.compile(
    r"\bzoom\s*#?(\d+)\s*(?:scale\s*)?(?:to|at|=)?\s*(\d+(?:\.\d+)?)\s*x\b",
    re.I,
)
_ZOOM_SCALE = re.compile(
    r"\b(?:set|change|make|adjust)\s+(?:all\s+)?(?:the\s+)?zooms?(?:\s+keyframes?)?"
    r"(?:\s+scale)?\s*(?:to|at|=)?\s*(\d+(?:\.\d+)?)\s*x?\b",
    re.I,
)
_ZOOM_SCALE_SHORT = re.compile(
    r"\bzooms?(?:\s+scale)?\s+(?:to|at)\s+(\d+(?:\.\d+)?)\s*x\b",
    re.I,
)
_ZOOM_SCALE_LABEL = re.compile(
    r"\bzoom\s+scale\s*(?:to|at|=)?\s*(\d+(?:\.\d+)?)\s*x?\b",
    re.I,
)
_ZOOM_SCALE_BARE = re.compile(
    r"\bzoom(?:\s+in)?\s*(?:to|at|=)?\s*(\d+(?:\.\d+)?)\s*x\b",
    re.I,
)

_CUT_RANGE = re.compile(
    r"\b(?:cut|trim|remove|delete)\b(?:\s+out)?\s+(?:from\s+)?"
    r"(\d+(?::\d{2})?(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)?\s*"
    r"(?:to|through|until|-|–)\s*"
    r"(\d+(?::\d{2})?(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)?",
    re.I,
)
_CUT_QUOTED = re.compile(
    r"\b(?:cut|remove|delete|drop|trim)\b(?:\s+out)?\s+(?:all\s+)?(?:the\s+)?"
    r"(?:(?:word|words|phrase|phrases|term|terms|saying|everything)\s+)?"
    r"(?:\"([^\"]+)\"|“([^”]+)”|‘([^’]+)’|'([^']+)')",
    re.I,
)
_CUT_PHRASE = re.compile(
    r"\b(?:cut|remove|delete|drop|trim)\b(?:\s+out)?\s+(?:all\s+)?(?:the\s+)?"
    r"(?:word|words|phrase|phrases|term|terms|saying)\s+(.+)$",
    re.I,
)
_CUT_BARE = re.compile(
    r"^(?:cut|remove|delete|drop|trim)\s+(?:out\s+)?(?:the\s+)?([a-z][\w'-]*)$",
    re.I,
)
_CUT_STOPWORDS = frozenset(
    {
        "pauses", "pause", "silences", "silence", "it", "that", "this",
        "video", "everything", "all", "clip", "zoom", "zooms", "chapter",
        "chapters", "captions", "caption", "shadow", "audio", "words", "word",
    }
)

_SILENCE_THRESHOLD = re.compile(
    r"\b(?:silence|pause)\s+threshold\s*(?:to|at|of|=)?\s*(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)?",
    re.I,
)
_SILENCE_THRESHOLD_OVER = re.compile(
    r"\b(?:cut|remove|drop)\s+(?:out\s+)?(?:the\s+)?(?:silences?|pauses?)\s+"
    r"(?:longer\s+than|over|above|greater\s+than)\s+(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)?",
    re.I,
)
_SILENCE_THRESHOLD_BARE = re.compile(
    r"\bthreshold\s*(?:to|at|=)?\s*(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)?",
    re.I,
)

_PAUSE_SPEEDUP = re.compile(
    r"\b(?:fast[\s-]?forward|speed[\s-]?up|speedup)\b"
    r"(?:\s+(?:the\s+)?(?:pauses?|silences?|gaps?))?"
    r"(?:\s*(?:at|to|by)?\s*(\d+(?:\.\d+)?)\s*x)?",
    re.I,
)
_PAUSE_PLAY_AT = re.compile(
    r"\b(?:play|run|fast[\s-]?forward)\s+(?:the\s+)?(?:pauses?|silences?)\s+"
    r"(?:at|to)\s+(\d+(?:\.\d+)?)\s*x\b",
    re.I,
)
_PAUSE_CUT = re.compile(
    r"\b(?:cut|remove|drop)\s+(?:out\s+)?(?:the\s+)?(?:pauses?|silences?)\b"
    r"(?!\s+(?:longer|over|above|greater)\b)"
    r"|\b(?:pauses?|silences?)\s+(?:mode\s+)?(?:to\s+|=\s*)?cut\b"
    r"|\bsilence\s+mode\s+cut\b",
    re.I,
)

_FIT = re.compile(
    r"\b(?:fit|shorten|compress)\b.*?(\d+(?:\.\d+)?)\s*"
    r"(s|sec|secs|seconds?|min|mins|minutes?)\b",
    re.I,
)
_TIGHTEN = re.compile(r"\b(?:tighten|tighten\s+up|tighter|snappier)\b", re.I)
_RESTORE = re.compile(
    r"\b(?:restore|un[-\s]?cut|revert|bring\s+back)\b", re.I
)

_CAPTION_DISABLE = re.compile(
    r"\b(?:disable|turn\s+off|hide|remove|delete|no|without|kill)\b.*\bcaptions?\b"
    r"|\bcaptions?\s+(?:off|disabled?|hidden)\b",
    re.I,
)
_CAPTION_ENABLE = re.compile(
    r"\b(?:enable|turn\s+on|show|add|with|on)\b.*\bcaptions?\b"
    r"|\bcaptions?\s+(?:on|enabled?)\b",
    re.I,
)

_CAPTION_PRESET_WORD = r"(?:karaoke|minimal(?:ist)?|outlined?|band(?:ed)?|pop(?:s|py)?|pill)"
_CAPTION_DEFAULT_WORD = r"(?:default|normal|standard|original|regular)"
_CAPTION_PRESET_WORDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bkaraoke\b", re.I), "karaoke"),
    (re.compile(r"\bminimal(?:ist)?\b", re.I), "minimal"),
    (re.compile(r"\boutlined?\b", re.I), "outline"),
    (re.compile(r"\bband(?:ed)?\b", re.I), "band"),
    (re.compile(r"\bpop(?:s|py)?\b", re.I), "pop"),
    (
        re.compile(
            r"\bpill\b"
            rf"|\b{_CAPTION_DEFAULT_WORD}\s+(?:captions?|style|look)\b"
            rf"|\bto\s+(?:the\s+)?{_CAPTION_DEFAULT_WORD}\b(?!\s+(?:siz|position))",
            re.I,
        ),
        "pill",
    ),
)
# "Back to normal" wins over any style word that comes before it.
_CAPTION_PRESET_RESET = re.compile(
    rf"\b(?:back|reset|revert|return)\s+to\s+(?:the\s+)?{_CAPTION_DEFAULT_WORD}\b(?!\s+siz)",
    re.I,
)
# A style the clause moves away from is not the style to apply.
_CAPTION_PRESET_REJECTED = re.compile(
    r"\b(?:from|instead\s+of|rather\s+than|not|no|without|remove|disable|drop|"
    r"turn\s+off|hide|delete|kill|lose)\s+(?:the\s+)?"
    rf"{_CAPTION_PRESET_WORD}\b",
    re.I,
)
# "Remove the outline from the captions" drops the style and keeps the captions,
# while "remove the outline captions" turns the captions off.
_CAPTION_PRESET_REMOVED = re.compile(
    r"\b(?:no|without|remove|disable|drop|turn\s+off|hide|delete|kill|lose)\s+"
    rf"(?:the\s+)?{_CAPTION_PRESET_WORD}\b(?!\s+captions?\b)",
    re.I,
)
_CAPTION_MODIFIER = re.compile(
    r"^(?:(?:make|set|keep|put|move)\s+them\s+)?(?:(?:at|on|to|in)\s+)?(?:the\s+)?"
    r"(large|larger|big|bigger|small|smaller|tiny|medium|top|bottom|"
    rf"{_CAPTION_PRESET_WORD})"
    r"(?:\s+(?:size|sized|text|style))?$",
    re.I,
)
_CAPTION_MODIFIER_ARGS: dict[str, tuple[str, str]] = {
    "large": ("size", "large"),
    "larger": ("size", "large"),
    "big": ("size", "large"),
    "bigger": ("size", "large"),
    "small": ("size", "small"),
    "smaller": ("size", "small"),
    "tiny": ("size", "small"),
    "medium": ("size", "medium"),
    "top": ("position", "top"),
    "bottom": ("position", "bottom"),
}

_PADDING = re.compile(
    r"\b(?:padding|pad)\s*(?:to|of|=)?\s*(\d+)\b|\b(\d+)\s*(?:px)?\s+padding\b",
    re.I,
)
_CORNER_RADIUS = re.compile(
    r"\b(?:corner[\s-]?radius|rounded\s+corners?|corner\s+rounding|radius)\s*"
    r"(?:to|of|=)?\s*(\d+)\b|\b(\d+)\s*(?:px)?\s+(?:corner[\s-]?)?radius\b",
    re.I,
)
_SHADOW_OFF = re.compile(
    r"\b(?:no|without|remove|disable|turn\s+off|hide|drop)\s+(?:the\s+)?shadow\b"
    r"|\bshadow\s+(?:off|false|disabled?)\b",
    re.I,
)
_SHADOW_ON = re.compile(
    r"\b(?:enable|add|with|turn\s+on|show|keep)\s+(?:the\s+)?shadow\b"
    r"|\bshadow\s+(?:on|true|enabled?)\b",
    re.I,
)
_ASPECT = re.compile(
    r"\b(16\s*:\s*9|16\s*:\s*10|4\s*:\s*3|1\s*:\s*1|9\s*:\s*16|"
    r"16\s*[x×]\s*9|16\s*[x×]\s*10|4\s*[x×]\s*3|1\s*[x×]\s*1|9\s*[x×]\s*16)\b",
    re.I,
)
_ASPECT_WORDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:vertical|portrait|reels?|shorts|tiktok|stories)\b", re.I), "9:16"),
    (re.compile(r"\bsquare\b", re.I), "1:1"),
)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _parse_time(raw: str) -> float:
    if ":" in raw:
        minutes, seconds = raw.split(":", 1)
        return float(minutes) * 60.0 + float(seconds)
    return float(raw)


def _split_clauses(instruction: str) -> list[str]:
    """Split a compound instruction into clauses, keeping quoted spans intact."""
    store: list[str] = []

    def _stash(match: re.Match[str]) -> str:
        store.append(match.group(0))
        return f"\x00{len(store) - 1}\x00"

    protected = instruction
    for pattern in _QUOTED_SPANS:
        protected = pattern.sub(_stash, protected)

    clauses: list[str] = []
    for part in _SPLIT_RE.split(protected):
        restored = part
        for idx, original in enumerate(store):
            restored = restored.replace(f"\x00{idx}\x00", original)
        restored = restored.strip()
        if restored:
            clauses.append(restored)
    return clauses


def _scrub_quotes(clause: str) -> str:
    scrubbed = clause
    for pattern in _QUOTED_SPANS:
        scrubbed = pattern.sub(" ", scrubbed)
    return scrubbed


def _clean_phrase(raw: str) -> str:
    cleaned = raw.strip()
    cleaned = re.sub(
        r"\s+(?:from|in)\s+(?:the\s+)?(?:video|transcript|edit|recording)\.?$",
        "",
        cleaned,
        flags=re.I,
    )
    cleaned = cleaned.strip().strip("\"'“”‘’").strip()
    cleaned = re.sub(r"[.,;:!?]+$", "", cleaned).strip()
    return cleaned


def _chapter_add(clause: str) -> dict[str, Any] | None:
    match = _CHAPTER_ADD_TITLE_FIRST.search(clause)
    if match:
        title, time_raw = match.group(1), match.group(2)
    else:
        match = _CHAPTER_ADD_BARE_TITLE.search(clause)
        if match:
            title, time_raw = match.group(1), match.group(2)
        else:
            match = _CHAPTER_ADD_TIME_FIRST.search(clause)
            if not match or not match.group(2):
                return None
            time_raw, title = match.group(1), match.group(2)

    duration = 2.6
    duration_match = re.search(
        r"\s+for\s+(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)\s*$", title, re.I
    )
    if duration_match:
        duration = _clamp(float(duration_match.group(1)), 1.0, 6.0)
        title = title[: duration_match.start()]

    clean_title = _clean_phrase(title)
    if not clean_title:
        return None
    return {
        "name": "add_chapter",
        "arguments": {
            "time": round(max(0.0, float(time_raw)), 3),
            "title": clean_title[:60],
            "durationSec": round(duration, 2),
        },
    }


def _chapter_remove(clause: str) -> dict[str, Any] | None:
    match = _CHAPTER_REMOVE.search(clause)
    if not match:
        return None
    is_last, suffix = match.group(1), (match.group(2) or "").strip()
    if is_last or not suffix:
        return {"name": "remove_chapter", "arguments": {"query_or_index": None}}
    digits = re.fullmatch(r"#?(\d+)", suffix)
    if digits:
        return {
            "name": "remove_chapter",
            "arguments": {"query_or_index": int(digits.group(1))},
        }
    cleaned = re.sub(r"^(?:titled|named|called)\s+", "", suffix, flags=re.I)
    cleaned = _clean_phrase(cleaned)
    if not cleaned:
        return None
    return {"name": "remove_chapter", "arguments": {"query_or_index": cleaned}}


def _chapter_count(clause: str) -> int | None:
    match = _CHAPTER_COUNT.search(clause)
    if not match:
        return None
    raw = match.group(1) or match.group(2)
    if not raw:
        return None
    return int(_clamp(int(raw), 2, 8))


def _caption_preset(text: str) -> str | None:
    """Return the caption style a clause asks for, if it names one."""
    if _CAPTION_PRESET_RESET.search(text):
        return "pill"
    remaining = _CAPTION_PRESET_REJECTED.sub(" ", text)
    found = [
        (match.start(), preset)
        for pattern, preset in _CAPTION_PRESET_WORDS
        if (match := pattern.search(remaining))
    ]
    return min(found)[1] if found else None


def _caption_modifier(clause: str) -> dict[str, Any] | None:
    """Read a bare follow-up such as "large" or "at the top" after a caption clause."""
    match = _CAPTION_MODIFIER.match(_scrub_quotes(clause).strip().lower())
    if not match:
        return None
    word = match.group(1)
    if word in _CAPTION_MODIFIER_ARGS:
        key, value = _CAPTION_MODIFIER_ARGS[word]
        return {key: value}
    return {"preset": _caption_preset(word)}


def _parse_clause(clause: str) -> dict[str, Any] | None:
    lowered = clause.lower()
    scrubbed = _scrub_quotes(clause)
    scrubbed_lower = scrubbed.lower()
    about_captions = bool(re.search(r"\bcaptions?\b", scrubbed_lower))
    caption_preset = _caption_preset(scrubbed_lower) if about_captions else None

    # --- One-click demo polish -------------------------------------------
    if _POLISH_DEMO.search(scrubbed):
        polish_args: dict[str, Any] = {}
        count = _chapter_count(scrubbed)
        if count is not None:
            polish_args["maxChapters"] = count
        return {"name": "polish_demo", "arguments": polish_args}

    # --- Chapters ---------------------------------------------------------
    call = _chapter_remove(clause)
    if call is not None:
        return call
    call = _chapter_add(clause)
    if call is not None:
        return call
    if _AUTO_CHAPTERS.search(scrubbed):
        chapter_args: dict[str, Any] = {}
        count = _chapter_count(scrubbed)
        if count is not None:
            chapter_args["maxChapters"] = count
        return {"name": "auto_chapters", "arguments": chapter_args}

    # --- Zooms ------------------------------------------------------------
    if _ZOOM_CLEAR.search(scrubbed):
        return {"name": "clear_zooms", "arguments": {}}

    for pattern in (_ZOOM_ADD, _ZOOM_ADD_FROM):
        match = pattern.search(scrubbed)
        if match:
            start, end = float(match.group(1)), float(match.group(2))
            if end <= start:
                return None
            args: dict[str, Any] = {"start": start, "end": end}
            if match.group(3):
                args["scale"] = round(_clamp(float(match.group(3)), 1.0, 3.0), 2)
            return {"name": "add_zoom", "arguments": args}

    match = _ZOOM_INDEX_SCALE.search(scrubbed)
    if match:
        index = max(0, int(match.group(1)) - 1)
        scale = round(_clamp(float(match.group(2)), 1.0, 3.0), 2)
        return {
            "name": "set_zoom_scale",
            "arguments": {"scale": scale, "index": index},
        }
    for pattern in (
        _ZOOM_SCALE,
        _ZOOM_SCALE_SHORT,
        _ZOOM_SCALE_LABEL,
        _ZOOM_SCALE_BARE,
    ):
        match = pattern.search(scrubbed)
        if match:
            scale = round(_clamp(float(match.group(1)), 1.0, 3.0), 2)
            return {"name": "set_zoom_scale", "arguments": {"scale": scale}}

    # --- Cut time range ---------------------------------------------------
    match = _CUT_RANGE.search(scrubbed)
    if match:
        start, end = _parse_time(match.group(1)), _parse_time(match.group(2))
        if end <= start:
            return None
        return {"name": "cut_time_range", "arguments": {"start": start, "end": end}}

    # --- Silence threshold ------------------------------------------------
    for pattern in (_SILENCE_THRESHOLD, _SILENCE_THRESHOLD_OVER):
        match = pattern.search(scrubbed)
        if match:
            seconds = round(_clamp(float(match.group(1)), 0.25, 2.0), 2)
            return {"name": "set_silence_threshold", "arguments": {"seconds": seconds}}
    if "silence" in scrubbed_lower or "pause" in scrubbed_lower:
        match = _SILENCE_THRESHOLD_BARE.search(scrubbed)
        if match:
            seconds = round(_clamp(float(match.group(1)), 0.25, 2.0), 2)
            return {"name": "set_silence_threshold", "arguments": {"seconds": seconds}}

    # --- Pauses mode ------------------------------------------------------
    match = _PAUSE_PLAY_AT.search(scrubbed)
    if match:
        speed = round(_clamp(float(match.group(1)), 1.5, 4.0), 2)
        return {
            "name": "set_pauses_mode",
            "arguments": {"mode": "speedup", "speed": speed},
        }
    match = _PAUSE_SPEEDUP.search(scrubbed)
    if match:
        args = {"mode": "speedup"}
        if match.group(1):
            args["speed"] = round(_clamp(float(match.group(1)), 1.5, 4.0), 2)
        return {"name": "set_pauses_mode", "arguments": args}
    if _PAUSE_CUT.search(scrubbed):
        return {"name": "set_pauses_mode", "arguments": {"mode": "cut"}}

    # --- Cut words / phrase ----------------------------------------------
    match = _CUT_QUOTED.search(clause)
    if match:
        query = next(group for group in match.groups() if group)
        query = _clean_phrase(query)
        if query:
            return {"name": "cut_words_matching", "arguments": {"query": query}}
    match = _CUT_PHRASE.search(clause)
    if match:
        query = _clean_phrase(match.group(1))
        if query:
            return {"name": "cut_words_matching", "arguments": {"query": query}}
    match = _CUT_BARE.search(clause.strip())
    if match:
        token = match.group(1)
        if token.lower() not in _CUT_STOPWORDS:
            return {"name": "cut_words_matching", "arguments": {"query": token}}

    # --- Fit to duration --------------------------------------------------
    match = _FIT.search(scrubbed)
    if match:
        value = float(match.group(1))
        unit = match.group(2).lower()
        if unit.startswith("min"):
            value *= 60.0
        target = int(round(_clamp(value, 15.0, 600.0)))
        return {"name": "fit_to_duration", "arguments": {"targetSec": target}}

    # --- Tighten / restore ------------------------------------------------
    if _TIGHTEN.search(scrubbed):
        return {"name": "tighten_pacing", "arguments": {}}
    # "Restore the default captions" is about the caption style, not the cuts.
    if _RESTORE.search(scrubbed) and caption_preset is None:
        return {"name": "restore_all_cuts", "arguments": {}}

    # --- Captions ---------------------------------------------------------
    if about_captions:
        caption_args: dict[str, Any] = {}
        if _CAPTION_DISABLE.search(scrubbed):
            caption_args["enabled"] = False
        elif _CAPTION_ENABLE.search(scrubbed):
            caption_args["enabled"] = True
        if re.search(r"\btop\b", scrubbed_lower):
            caption_args["position"] = "top"
        elif re.search(r"\bbottom\b", scrubbed_lower):
            caption_args["position"] = "bottom"
        if re.search(r"\b(?:large|larger|big|bigger)\b", scrubbed_lower):
            caption_args["size"] = "large"
        elif re.search(r"\b(?:small|smaller|tiny)\b", scrubbed_lower):
            caption_args["size"] = "small"
        elif re.search(
            r"\bmedium\s+(?:size|captions?)\b|\b(?:normal|default)\s+siz(?:e|ed)\b",
            scrubbed_lower,
        ):
            caption_args["size"] = "medium"
        if re.search(r"\bhighlight", scrubbed_lower):
            caption_args["highlight"] = not re.search(
                r"\b(?:no|without|disable|turn\s+off|stop)\b[^.]*highlight|highlight\w*\s+off\b",
                scrubbed_lower,
            )
            # "Turn off the highlight" is about the highlight, not the captions.
            if not re.search(r"\bcaptions?\s+(?:on|off)\b", scrubbed_lower):
                caption_args.pop("enabled", None)
        if caption_preset is not None:
            caption_args["preset"] = caption_preset
        elif _CAPTION_PRESET_REMOVED.search(scrubbed_lower):
            caption_args["preset"] = "pill"
            if not re.search(r"\bcaptions?\s+(?:on|off)\b", scrubbed_lower):
                caption_args.pop("enabled", None)
        if caption_args:
            return {"name": "set_captions", "arguments": caption_args}

    # --- Framing ----------------------------------------------------------
    framing: dict[str, Any] = {}
    match = _PADDING.search(scrubbed)
    if match:
        raw = match.group(1) or match.group(2)
        framing["padding"] = int(_clamp(int(raw), 0, 160))
    match = _CORNER_RADIUS.search(scrubbed)
    if match:
        raw = match.group(1) or match.group(2)
        framing["cornerRadius"] = int(_clamp(int(raw), 0, 48))
    if _SHADOW_OFF.search(scrubbed):
        framing["shadow"] = False
    elif _SHADOW_ON.search(scrubbed):
        framing["shadow"] = True
    if framing:
        return {"name": "set_framing", "arguments": framing}

    # --- Aspect ratio -----------------------------------------------------
    match = _ASPECT.search(scrubbed)
    if match:
        ratio = re.sub(r"\s+", "", match.group(1)).replace("x", ":").replace("×", ":")
        return {"name": "set_aspect_ratio", "arguments": {"ratio": ratio}}
    for pattern, ratio in _ASPECT_WORDS:
        if pattern.search(scrubbed) and not _BACKDROP_WORD.search(scrubbed):
            return {"name": "set_aspect_ratio", "arguments": {"ratio": ratio}}

    # --- Backdrop ---------------------------------------------------------
    if _BACKDROP_WORD.search(clause):
        colors = _HEX_COLOR.findall(clause)
        if colors:
            arguments: dict[str, Any] = {"color": colors[0]}
            if len(colors) > 1:
                arguments["color2"] = colors[1]
            return {"name": "set_backdrop_color", "arguments": arguments}
    for pattern, backdrop in _BACKDROP_ALIASES:
        if pattern.search(scrubbed):
            return {"name": "set_backdrop", "arguments": {"backdrop": backdrop}}
    if _BACKDROP_WORD.search(scrubbed):
        for pattern, backdrop in _SOLID_ALIASES:
            if pattern.search(scrubbed):
                return {"name": "set_backdrop", "arguments": {"backdrop": backdrop}}

    return None


def parse_local_commands(
    edl: ProjectEDL, instruction: str
) -> list[dict[str, Any]]:
    """Parse compound natural-language instructions into validated tool calls."""
    if not instruction or not instruction.strip():
        return []
    calls: list[dict[str, Any]] = []
    after_captions = False
    for clause in _split_clauses(instruction):
        call = _parse_clause(clause)
        if call is not None:
            calls.append(call)
            after_captions = call["name"] == "set_captions"
            continue
        # "Karaoke captions at the top, large" splits at the comma, so a bare
        # size, position or style joins the caption clause right before it.
        modifier = _caption_modifier(clause) if after_captions else None
        if modifier is None:
            after_captions = False
            continue
        for key, value in modifier.items():
            calls[-1]["arguments"].setdefault(key, value)
    return calls


def _transcript_excerpt(
    edl: ProjectEDL, max_words: int = 60, max_chars: int = 900
) -> str:
    """Compact source-time:word transcript excerpt for semantic chapter titles."""
    enabled_cuts = [cut for cut in edl.cuts if cut.enabled]

    def _is_cut(word: Any) -> bool:
        if word.cut:
            return True
        midpoint = (word.start + word.end) / 2.0
        return any(cut.start <= midpoint <= cut.end for cut in enabled_cuts)

    words = [
        w for w in sorted(edl.words, key=lambda w: w.start) if not _is_cut(w)
    ]
    if not words:
        return "No transcript words available."
    parts: list[str] = []
    total = 0
    for word in words[:max_words]:
        text = " ".join(word.text.split())
        if not text:
            continue
        piece = f"{word.start:.1f}s:{text}"
        if total + len(piece) + 1 > max_chars:
            break
        parts.append(piece)
        total += len(piece) + 1
    return " ".join(parts) if parts else "No transcript words available."


def _system_prompt(edl: ProjectEDL) -> str:
    style = edl.style
    return (
        "You are the DemoCut Studio text-edit director. Translate the user's "
        "instruction into one or more tool calls that edit the project EDL. "
        "Use multiple tool calls for compound instructions. Only call tools "
        "that are relevant; never invent tool names.\n"
        f"Source duration: {edl.source.duration:.2f}s. "
        f"Words: {len(edl.words)}, cuts: {len(edl.cuts)}, "
        f"zooms: {len(edl.zoomKeyframes)}, chapters: {len(edl.chapters)}. "
        f"Current style: backdrop={style.backdrop}, aspectRatio={style.aspectRatio}, "
        f"padding={style.padding}, cornerRadius={style.cornerRadius}, "
        f"shadow={style.shadow}, captions.enabled={style.captions.enabled}, "
        f"captions.position={style.captions.position}, "
        f"captions.preset={style.captions.preset}, "
        f"silenceMode={style.silenceMode}, silenceSpeed={style.silenceSpeed}, "
        f"silenceThreshold={style.silenceThreshold}, "
        f"targetDurationSec={style.targetDurationSec}.\n"
        f"Transcript excerpt (source time:word): {_transcript_excerpt(edl)}\n"
        "For auto_chapters, prefer passing chapters=[{time, title}] with concise "
        "2-4 word Title-Case titles grounded in the transcript; otherwise pass "
        "maxChapters (2-8) to let the deterministic segmenter pick well-spaced "
        "anchors. Use polish_demo for one-click demo polish (tighten pacing, "
        "clean studio framing, captions, and auto chapters)."
    )


def _nexus_providers_header(model: str) -> str | None:
    """Resolve the x-nexus-providers value, keeping Nexus Auto open-weight."""
    providers = os.environ.get("FIREWORKS_NEXUS_PROVIDERS")
    if providers is not None:
        return providers or None
    return "fireworks" if model == DEFAULT_FIREWORKS_MODEL else None


def _fireworks_tool_calls(
    edl: ProjectEDL, instruction: str, api_key: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Call Fireworks, returning (tool_calls, telemetry) with served model
    and measured latency."""
    payload = {
        "model": FIREWORKS_DIRECTOR_MODEL,
        "messages": [
            {"role": "system", "content": _system_prompt(edl)},
            {"role": "user", "content": instruction},
        ],
        "tools": TOOL_SCHEMAS,
        "tool_choice": "auto",
        "temperature": 0,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    nexus_providers = _nexus_providers_header(FIREWORKS_DIRECTOR_MODEL)
    if nexus_providers:
        headers["x-nexus-providers"] = nexus_providers
    started = time.perf_counter()
    response = httpx.post(
        FIREWORKS_CHAT_URL,
        headers=headers,
        json=payload,
        timeout=FIREWORKS_TIMEOUT_SEC,
    )
    latency_ms = int(round((time.perf_counter() - started) * 1000))
    response.raise_for_status()
    data = response.json()
    choices = data.get("choices") or []
    message = choices[0].get("message") or {} if choices else {}
    tool_calls = message.get("tool_calls") or []
    calls = [call for call in tool_calls if isinstance(call, dict)]
    telemetry = {
        "model": str(data.get("model") or FIREWORKS_DIRECTOR_MODEL),
        "latency_ms": latency_ms,
    }
    return calls, telemetry


def run_director_command(
    edl: ProjectEDL,
    instruction: str,
    use_fireworks: bool = True,
    fireworks_api_key: str | None = None,
) -> DirectorResult:
    """Run a natural-language director command, returning (edl, actions,
    engine, model, latency_ms)."""
    text = (instruction or "").strip()
    if not text:
        return DirectorResult(edl, [], "local", None, None)

    if use_fireworks:
        api_key = (
            fireworks_api_key or os.environ.get("FIREWORKS_API_KEY") or ""
        ).strip()
        if api_key:
            try:
                calls, telemetry = _fireworks_tool_calls(edl, text, api_key)
                if calls:
                    new_edl, actions = execute_tool_calls(edl, calls)
                    return DirectorResult(
                        new_edl,
                        actions,
                        "fireworks",
                        telemetry["model"],
                        telemetry["latency_ms"],
                    )
            except Exception as exc:
                logger.warning(
                    "Fireworks director command failed (%s); falling back to local parser",
                    exc,
                )
        else:
            logger.debug(
                "Fireworks requested without an API key; using local parser"
            )

    started = time.perf_counter()
    calls = parse_local_commands(edl, text)
    new_edl, actions = execute_tool_calls(edl, calls)
    latency_ms = int(round((time.perf_counter() - started) * 1000))
    return DirectorResult(new_edl, actions, "local", None, latency_ms)
