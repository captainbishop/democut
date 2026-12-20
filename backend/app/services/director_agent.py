from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple

import httpx

from ..models import ProjectEDL
from .analyzer import SINGLE_WORD_FILLERS
from .caption_styles import CAPTION_FONTS, CAPTION_SCALE_MAX, CAPTION_SCALE_MIN
from .card_phrases import CARD_SPANS, card_call
from .color_names import COLOR_MENTION, COLOR_WORD, color_hex
from .director_cursor import cursor_call, cursor_modifier, cursor_values
from .director_phrases import (
    CAPTION_BACKGROUND,
    KEEP_TOGETHER,
    QUOTED_SPANS as _QUOTED_SPANS,
    as_removal,
    chapter_call,
    clean_phrase as _clean_phrase,
    everyday,
    is_courtesy,
    is_question,
    is_told_not_to,
    narration_call,
    repeats_request,
    scrub_quotes as _scrub_quotes,
    specific_call,
    wants_new_wording,
)
from .title_cards import card_text
from .sound_phrases import sound_call
from .sound_tool import sound_values
from .director_tools import (
    NARRATION_WORDS_PER_SEC,
    TOOL_SCHEMAS,
    ToolActionResult,
    execute_tool_calls,
    narration_lines,
)
from .look import LOOK_FIELDS
from .themes import THEME_IDS

logger = logging.getLogger(__name__)

FIREWORKS_CHAT_URL = "https://api.fireworks.ai/inference/v1/chat/completions"
DEFAULT_FIREWORKS_MODEL = "auto"
FIREWORKS_DIRECTOR_MODEL = (
    os.environ.get("FIREWORKS_DIRECTOR_MODEL") or DEFAULT_FIREWORKS_MODEL
)
FIREWORKS_TIMEOUT_SEC = 60.0
# Room for a rewrite of every narration line in one reply.
FIREWORKS_MAX_TOKENS = 4096


@dataclass
class UnappliedPart:
    """A part of an instruction that changed nothing, and why.

    ``needs_model`` is a request only the AI model can carry out, read while
    the model was not available. ``failed`` is an edit that was understood
    and started but could not be finished. Both carry a ``detail`` written
    for the user.
    """

    text: str
    reason: Literal["not_understood", "negated", "needs_model", "failed"]
    detail: str = ""
    suggestion: str = ""


_SUPPLY_WORDING = 'or give the new words yourself, like: change "old words" to "new words".'
# Why a rewrite that needs the model could not be written, by what stopped it.
NEEDS_MODEL_DETAIL = {
    "off": (
        "Rewriting the narration needs the AI model, and it is switched off. "
        f"Switch the command bar from Local to Nexus Auto and try again, {_SUPPLY_WORDING}"
    ),
    "no_key": (
        "Rewriting the narration needs the AI model, and this server has no "
        f"Fireworks API key. Add FIREWORKS_API_KEY and try again, {_SUPPLY_WORDING}"
    ),
    "no_answer": (
        "Rewriting the narration needs the AI model, and it did not come back "
        f"with new lines. Try again in a moment, {_SUPPLY_WORDING}"
    ),
}


class DirectorResult(NamedTuple):
    """Outcome of a director command plus Fireworks Nexus Auto telemetry."""

    edl: ProjectEDL
    actions: list[ToolActionResult]
    engine: Literal["fireworks", "local"]
    model: str | None
    latency_ms: int | None
    unapplied: tuple[UnappliedPart, ...] = ()

_SPLIT_RE = re.compile(
    r"\s*(?:;|,|&|\band\b|\bthen\b|\bbut\b|\bplus\b|(?<!\d)\.(?!\d))\s*", re.I
)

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

_AUTO_CHAPTERS = re.compile(
    r"\bauto[\s-]?(?:chapters?|chapter\s+markers?|chapterize)\b"
    r"|\bauto[\s-]?(?:generate|create|add|build)\b.*\b(?:chapters?|chapter\s+markers?)\b"
    r"|(?:^|(?<=\bto\s)|(?<=\bplease\s))(?:generate|create|make|build)\s+"
    r"(?:all\s+)?(?:the\s+)?(?:ai\s+|smart\s+|auto\s+)?"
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
    r"^(?:cut|remove|delete|drop|trim)\s+(?:out\s+)?(?P<all>(?:all|every)\s+)?(?:of\s+)?"
    r"(?P<the>the\s+)?(?P<word>[a-z][\w'-]*)$",
    re.I,
)
_CUT_STOPWORDS = frozenset(
    {
        "pauses", "pause", "silences", "silence", "it", "that", "this",
        "video", "everything", "all", "clip", "zoom", "zooms", "chapter",
        "chapters", "captions", "caption", "shadow", "audio", "words", "word",
        "cut", "cuts", "edits", "changes", "anything", "nothing", "something",
        "stuff", "them", "those", "these", "one", "recording", "start", "end",
        "beginning", "ending", "rest", "part", "bit", "section", "sections",
        "padding", "corners", "background", "backdrop", "subtitles", "text",
        "title", "titles", "heading", "headings", "border", "margin", "space",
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
    r"(?=\s*$|\s+(?:the\s+)?(?:pauses?|silences?|gaps?)\b|\s*(?:at|to|by)?\s*\d)"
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
    r"\b(?:cut|remove|drop)\s+(?:out\s+)?(?:all\s+)?(?:the\s+)?(?:pauses?|silences?)\b"
    r"(?!\s+(?:longer|over|above|greater)\b)"
    r"|\b(?:pauses?|silences?)\s+(?:mode\s+)?(?:to\s+|=\s*)?cut\b"
    r"|\bsilence\s+mode\s+cut\b",
    re.I,
)

_FIT = re.compile(
    r"\b(?:fit|shorten|compress|extend|lengthen|stretch)\b.*?(\d+(?:\.\d+)?)\s*"
    r"(s|sec|secs|seconds?|min|mins|minutes?)\b",
    re.I,
)
_TIGHTEN = re.compile(r"\b(?:tighten|tighten\s+up|tighter|snappier)\b", re.I)
_RESTORE = re.compile(
    r"\b(?:restore|un[-\s]?cut|revert|bring\s+back)\s+all\s+(?:the\s+)?cuts\b"
    r"|^\s*(?:restore|un[-\s]?cut)\s*$",
    re.I,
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

# What a caption clause can name besides the word "captions" itself.
_COLOR = rf"(?:\b(?:{COLOR_WORD})\b|#(?:[0-9a-f]{{6}}|[0-9a-f]{{3}})\b)"
_CAPTION_CAPS = (
    r"(?:all[\s-]caps|caps|upper[\s-]?case|capitals?|capital\s+letters|capitali[sz]ed?"
    r"|block\s+letters|shout(?:ing|y|s)?)"
)
_ABOUT_CAPTIONS = re.compile(
    r"\bcaptions?\b|\b(?:font|typeface)s?\b"
    r"|\b(?:spoken|active|current|highlighted)\s+words?\b"
    rf"|{_COLOR}\s+(?:text|lettering|letters|writing)\b"
    rf"|\b{_CAPTION_CAPS}\s+(?:text|words|letters|lettering)\b",
    re.I,
)
_CAPTION_ON = re.compile(
    r"\b(?:enable|turn\s+on|show|add)\s+(?:the\s+)?captions?\b|\bcaptions?\s+(?:on|enabled?)\b",
    re.I,
)
_CAPTION_OFF = re.compile(
    r"\b(?:disable|turn\s+off|hide|remove|delete|kill|no|without)\s+(?:the\s+)?captions?\b"
    r"|\bcaptions?\s+(?:off|disabled?|hidden)\b",
    re.I,
)

# The noun a color sits next to says what it colors. The spoken word is tried
# first because "spoken word" also ends in a text noun.
_COLOR_TARGETS: tuple[tuple[str, str], ...] = (
    (
        "accentColor",
        r"(?:(?:spoken|active|current|highlighted|highlight)\s+words?"
        r"|highlight(?:ed|ing|s)?|accent|fill)",
    ),
    ("boxColor", r"(?:box|pill|band|bar|strip|backing)"),
    ("textColor", r"(?:text|words|letters|lettering|writing|fonts?|captions?)"),
)
_COLOR_JOIN = r"(?:(?:colou?r|to|in|into|is|as|be|of)\s+)*(?:an?\s+)?$"
_BACKDROP_NOUN = r"(?:background|backdrop|bg)\b"

_PERCENT = r"(\d+(?:\.\d+)?)\s*(?:%|percent)"
_BOX_OPACITY = re.compile(
    rf"{_PERCENT}\s+(?P<word>opaque|opacity|solid|transparent|see[\s-]through|clear)\b"
    rf"|\b(?P<noun>opacity|transparency)\s*(?:to|of|at|=)?\s*{_PERCENT}",
    re.I,
)
_GROW = r"(?:bigger|larger|enlarge[sd]?|grow|increase[sd]?|bump(?:ed)?\s+up)"
_SHRINK = r"(?:smaller|shrink|shrunk|reduce[sd]?|decrease[sd]?)"
_SCALE_UP_BY = re.compile(
    rf"{_PERCENT}\s+(?:bigger|larger)\b|\b{_GROW}\b.*?\bby\s+{_PERCENT}", re.I
)
_SCALE_DOWN_BY = re.compile(
    rf"{_PERCENT}\s+smaller\b|\b{_SHRINK}\b.*?\bby\s+{_PERCENT}", re.I
)
_SCALE_TO = re.compile(
    rf"\b(?:size|scale|sized)\s*(?:to|at|of|=|:)?\s*{_PERCENT}"
    rf"|{_PERCENT}\s+(?:size|scale|of\s+(?:the\s+)?(?:normal|default|usual))\b"
    rf"|\b(?:at|to)\s+{_PERCENT}",
    re.I,
)
_SCALE_TIMES = re.compile(
    r"(\d+(?:\.\d+)?)\s*x\b(?=.*\b(?:size|big|bigger|large|larger)\b)"
    r"|\b(?:size|big|bigger|large|larger)\b.*?(\d+(?:\.\d+)?)\s*x\b",
    re.I,
)
_SCALE_WORDS: tuple[tuple[re.Pattern[str], float], ...] = (
    (re.compile(r"\btwice\s+(?:as\s+(?:big|large)|the\s+size)\b", re.I), 2.0),
    (re.compile(r"\bhalf\s+(?:as\s+(?:big|large)|the\s+size)\b", re.I), 0.5),
)
_A_LITTLE = re.compile(
    r"\b(?:a\s+(?:little|bit|tad|touch|smidge)(?:\s+bit)?|slightly|somewhat)\b", re.I
)
_A_LOT = re.compile(r"\b(?:a\s+lot|lots|much|way|far)\b", re.I)

_CAPS_OFF = re.compile(
    r"\b(?:no|not|without|stop|stops|disable|remove|turn\s+off|switch\s+off|quit)\b"
    rf"[^.]*?\b{_CAPTION_CAPS}\b"
    rf"|\b{_CAPTION_CAPS}\s+off\b"
    r"|\b(?:lower[\s-]?case|sentence\s+case|normal\s+case|mixed\s+case)\b",
    re.I,
)
_CAPS_ON = re.compile(rf"\b{_CAPTION_CAPS}\b", re.I)

_FONT_NOUN = r"(?:(?:style\s+|looking\s+)?(?:fonts?|typefaces?|lettering|letters|type|captions?|text))"
_CAPTION_FONT_WORDS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.I), font)
    for pattern, font in (
        (r"\bmontserrat\b", "montserrat"),
        (r"\broboto(?:[\s-]*slab)?\b", "roboto-slab"),
        (r"\bjet\s*brains(?:[\s-]*mono)?\b", "jetbrains-mono"),
        (r"\bbebas(?:[\s-]*neue)?\b", "bebas-neue"),
        (r"\bcomfortaa\b", "comfortaa"),
        (r"\binter\b", "inter"),
        (r"\b(?:default|normal|original|standard|regular|usual)\s+(?:fonts?|typefaces?)\b", "default"),
        (r"\bsans(?:[\s-]*serif)?\b", "inter"),
        (r"\b(?:slab|serif)\b", "roboto-slab"),
        (r"\bmono(?:space[d]?)?\b|\bfixed[\s-]width\b", "jetbrains-mono"),
        (rf"\b(?:code|coding|coder|programming|terminal|typewriter)\s+{_FONT_NOUN}\b", "jetbrains-mono"),
        (rf"\b(?:rounded|round|bubbly|curvy|friendly|soft)\s+{_FONT_NOUN}\b", "comfortaa"),
        (rf"\b(?:condensed|narrow|poster|headline|blocky)\s+{_FONT_NOUN}\b", "bebas-neue"),
        (rf"\bgeometric\s+{_FONT_NOUN}\b", "montserrat"),
        (rf"\b(?:clean|plain|simple)\s+{_FONT_NOUN}\b", "inter"),
    )
)

_CAPTION_RESET = re.compile(r"\b(?:reset|clear|restore|revert)\b(?!\s+to\b)", re.I)
_CAPTION_STYLE_NOUN = re.compile(
    r"\bcaptions?(?:'s)?\s+(?:style|styling|look|fonts?|typeface|colou?rs?|size|settings|formatting)\b",
    re.I,
)
_DEFAULT_COLORS = re.compile(
    r"\b(?:default|normal|original|standard|usual)\s+colou?rs?\b", re.I
)
_ALL_CAPTION_COLORS = ("textColor", "accentColor", "boxColor")
_TAKE_AWAY = r"(?:remove|delete|hide|kill|no|without)"
_COLOR_REMOVED = re.compile(rf"\b{_TAKE_AWAY}\b[^.]*?\bcolou?rs?\b", re.I)
_BOX_REMOVED = re.compile(
    rf"\b{_TAKE_AWAY}\s+(?:the\s+|a\s+)?(?:caption\s+)?box\b|\b(?:clear|see[\s-]through)\s+box\b",
    re.I,
)
_BOX_SOLID = re.compile(r"\b(?:solid|opaque)\s+(?:caption\s+)?box\b|\bbox\s+(?:solid|opaque)\b", re.I)
# Words that mean the clause is about something else that has text of its own.
_NOT_CAPTIONS = re.compile(
    r"\b(?:chapters?|headings?|titles?|called|titled|named|labell?ed|narration|script"
    r"|voice[\s-]?over)\b",
    re.I,
)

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
_SHADOW_STRENGTH = re.compile(
    r"\bshadow\s+(?:strength|opacity|darkness|intensity)\s*(?:to|of|at|=)?\s*(\d+)", re.I
)
_HEADING_FONT = re.compile(
    r"\b(?:chapters?|headings?|titles?)\b.*\b(?:fonts?|typefaces?)\b"
    r"|\b(?:fonts?|typefaces?)\b.*\b(?:chapters?|headings?|titles?)\b"
    r"|\b(?:for|on|in)\s+(?:the\s+)?(?:chapters?|headings?|titles?)(?:\s+cards?)?$",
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


def _split_clauses(instruction: str) -> list[str]:
    """Split a compound instruction into clauses, keeping quoted spans intact."""
    store: list[str] = []

    def _stash(match: re.Match[str]) -> str:
        store.append(match.group(0))
        return f"\x00{len(store) - 1}\x00"

    protected = instruction
    for pattern in (*_QUOTED_SPANS, *KEEP_TOGETHER, *CARD_SPANS):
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


def _caption_colors(text: str) -> dict[str, str]:
    """Colors a caption clause names, keyed by what each one colors."""
    found: dict[str, str] = {}
    for match in COLOR_MENTION.finditer(text):
        before, after = text[: match.start()], text[match.end() :]
        # "Yellow captions on a blue background" leaves the backdrop alone.
        if re.match(rf"\s+{_BACKDROP_NOUN}", after) or re.search(
            rf"\b{_BACKDROP_NOUN}\s+{_COLOR_JOIN}", before
        ):
            continue
        key = next(
            (name for name, noun in _COLOR_TARGETS if re.match(rf"\s+{noun}\b", after)),
            None,
        ) or next(
            (
                name
                for name, noun in _COLOR_TARGETS
                if re.search(rf"\b{noun}(?:'s)?\s+{_COLOR_JOIN}", before)
            ),
            None,
        )
        if key is None and re.search(rf"{_COLOR}\s+on\s+(?:an?\s+)?$", before):
            # "White on blue" is text on a box.
            key = "boxColor"
        found.setdefault(key or "textColor", color_hex(match.group(0)))
    return found


def _caption_size(text: str) -> str | None:
    if re.search(r"\b(?:large|larger|big|bigger|enlarge)\b", text):
        return "large"
    if re.search(r"\b(?:small|smaller|tiny|shrink)\b", text):
        return "small"
    if re.search(
        r"\bmedium\s+(?:size|captions?)\b|\b(?:normal|default)\s+siz(?:e|ed)\b", text
    ):
        return "medium"
    return None


def _caption_scale(text: str, current: float) -> float | None:
    """The size multiple a clause asks for, worked out from the current one."""
    value: float | None = None
    if match := _SCALE_UP_BY.search(text):
        value = current * (1 + float(match.group(1) or match.group(2)) / 100)
    elif match := _SCALE_DOWN_BY.search(text):
        value = current * (1 - float(match.group(1) or match.group(2)) / 100)
    elif match := _SCALE_TO.search(text):
        value = float(next(group for group in match.groups() if group)) / 100
    elif match := _SCALE_TIMES.search(text):
        value = current * float(match.group(1) or match.group(2))
    else:
        for pattern, factor in _SCALE_WORDS:
            if pattern.search(text):
                value = current * factor
        step = 0.1 if _A_LITTLE.search(text) else 0.5 if _A_LOT.search(text) else None
        if value is None and step is not None:
            if re.search(rf"\b{_GROW}\b", text):
                value = current + step
            elif re.search(rf"\b{_SHRINK}\b", text):
                value = current - step
    if value is None:
        return None
    return round(_clamp(value, CAPTION_SCALE_MIN, CAPTION_SCALE_MAX), 2)


def _caption_font(text: str) -> str | None:
    for pattern, font in _CAPTION_FONT_WORDS:
        if pattern.search(text):
            return font
    return None


def _caption_look(text: str, edl: ProjectEDL | None) -> dict[str, Any]:
    """Font, size, color and capitals a caption clause asks for."""
    args: dict[str, Any] = {}
    captions = edl.style.captions if edl is not None else None
    # "The caption background" is the box. Any other background is the backdrop.
    text = CAPTION_BACKGROUND.sub("caption box", text)
    # "Restore the default captions" picks the default style and keeps the
    # rest, so a reset needs the style named or no "default" in the clause.
    resetting = bool(_CAPTION_RESET.search(text)) and bool(
        _CAPTION_STYLE_NOUN.search(text)
        or not re.search(rf"\b{_CAPTION_DEFAULT_WORD}\b", text)
    )
    if re.search(r"\bcolou?rs?\b", text) and (resetting or _COLOR_REMOVED.search(text)):
        # "Remove the box color" puts back the color the style comes with.
        named = [
            name for name, noun in _COLOR_TARGETS[:2] if re.search(rf"\b{noun}\b", text)
        ]
        if re.search(r"\b(?:text|words|letters|lettering|fonts?)\b", text):
            named.append("textColor")
        return {name: "default" for name in named or _ALL_CAPTION_COLORS}
    if resetting:
        if re.search(r"\b(?:fonts?|typefaces?)\b", text):
            return {"font": "default"}
        if re.search(r"\bsize\b", text):
            return {"size": "medium", "scale": 1.0}
        return {"reset": True}
    if _DEFAULT_COLORS.search(text):
        args.update({name: "default" for name in _ALL_CAPTION_COLORS})
    if _BOX_REMOVED.search(text):
        args["boxOpacity"] = 0.0
    elif _BOX_SOLID.search(text):
        args["boxOpacity"] = 1.0

    opacity = _BOX_OPACITY.search(text)
    if opacity:
        share = float(opacity.group(1) or opacity.group(4)) / 100
        see_through = (opacity.group("word") or opacity.group("noun") or "").lower()
        if see_through.startswith(("transparen", "see", "clear")):
            share = 1 - share
        args["boxOpacity"] = round(_clamp(share, 0.0, 1.0), 2)
        text = text[: opacity.start()] + " " + text[opacity.end() :]

    scale = _caption_scale(text, captions.scale if captions is not None else 1.0)
    if scale is not None:
        args["scale"] = scale
    elif captions is not None:
        # The largest and smallest named sizes keep going in steps.
        step = 0.0
        if captions.size == "large" and re.search(rf"\b{_GROW}\b", text):
            step = 0.2
        elif captions.size == "small" and re.search(rf"\b{_SHRINK}\b", text):
            step = -0.2
        if step:
            args["scale"] = round(
                _clamp(captions.scale + step, CAPTION_SCALE_MIN, CAPTION_SCALE_MAX), 2
            )

    font = _caption_font(text)
    if font is not None:
        args["font"] = font
    args.update(_caption_colors(text))
    if _CAPS_OFF.search(text):
        args["uppercase"] = False
    elif _CAPS_ON.search(text):
        args["uppercase"] = True
    return args


def _caption_modifier(clause: str, edl: ProjectEDL | None = None) -> dict[str, Any] | None:
    """Read a bare follow-up such as "large" or "at the top" after a caption clause."""
    text = _scrub_quotes(clause).strip().lower()
    match = _CAPTION_MODIFIER.match(text)
    if not match:
        # "White text on a blue box and all caps": a short tail that only
        # names a font, size, color or capitals belongs to the captions too.
        look = _caption_look(text, edl) if len(text.split()) <= 6 else {}
        return look or None
    word = match.group(1)
    if word in _CAPTION_MODIFIER_ARGS:
        key, value = _CAPTION_MODIFIER_ARGS[word]
        return {key: value}
    return {"preset": _caption_preset(word)}


def _parse_clause(clause: str, edl: ProjectEDL | None = None) -> dict[str, Any] | None:
    """Read a clause with the broad patterns, after the specific handlers passed on it."""
    lowered = clause.lower()
    scrubbed = _scrub_quotes(clause)
    scrubbed_lower = scrubbed.lower()
    about_captions = bool(_ABOUT_CAPTIONS.search(scrubbed_lower)) and (
        "caption" in scrubbed_lower or not _NOT_CAPTIONS.search(scrubbed_lower)
    )
    caption_preset = _caption_preset(scrubbed_lower) if about_captions else None

    # --- One-click demo polish -------------------------------------------
    if _POLISH_DEMO.search(scrubbed):
        polish_args: dict[str, Any] = {}
        count = _chapter_count(scrubbed)
        if count is not None:
            polish_args["maxChapters"] = count
        return {"name": "polish_demo", "arguments": polish_args}

    # --- Chapters ---------------------------------------------------------
    if _AUTO_CHAPTERS.search(scrubbed):
        chapter_args: dict[str, Any] = {}
        count = _chapter_count(scrubbed)
        if count is not None:
            chapter_args["maxChapters"] = count
        return {"name": "auto_chapters", "arguments": chapter_args}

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
        args: dict[str, Any] = {"mode": "speedup"}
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
        token = match.group("word")
        # "remove the intro" names a part of the video, not every spoken "intro".
        names_a_thing = (
            match.group("the")
            and not match.group("all")
            and not token.lower().endswith("s")
            and token.lower() not in SINGLE_WORD_FILLERS
        )
        if token.lower() not in _CUT_STOPWORDS and not names_a_thing:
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

    # --- Heading font -----------------------------------------------------
    if _HEADING_FONT.search(scrubbed_lower) and "caption" not in scrubbed_lower:
        heading_font = _caption_font(scrubbed_lower)
        if heading_font is not None:
            return {"name": "set_framing", "arguments": {"headingFont": heading_font}}

    # --- Captions ---------------------------------------------------------
    if about_captions:
        caption_args: dict[str, Any] = {}
        look = _caption_look(scrubbed_lower, edl)
        if look:
            # "Add a yellow box to the captions" restyles them. Only a verb
            # right next to "captions" turns them on or off.
            if _CAPTION_OFF.search(scrubbed):
                caption_args["enabled"] = False
            elif _CAPTION_ON.search(scrubbed):
                caption_args["enabled"] = True
        elif _CAPTION_DISABLE.search(scrubbed):
            caption_args["enabled"] = False
        elif _CAPTION_ENABLE.search(scrubbed):
            caption_args["enabled"] = True
        if re.search(r"\btop\b", scrubbed_lower):
            caption_args["position"] = "top"
        elif re.search(r"\bbottom\b", scrubbed_lower):
            caption_args["position"] = "bottom"
        # A size given as an amount is a scale and leaves the named size alone.
        size = None if "scale" in look or "size" in look else _caption_size(scrubbed_lower)
        if size is not None:
            caption_args["size"] = size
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
        # "No caps on the captions" and "remove the caption box" restyle the
        # captions and leave them showing.
        takes_away_a_look = (
            look.get("uppercase") is False
            or look.get("boxOpacity") == 0.0
            or "default" in look.values()
        )
        if takes_away_a_look and not re.search(
            r"\bcaptions?\s+(?:on|off)\b", scrubbed_lower
        ):
            caption_args.pop("enabled", None)
        caption_args.update(look)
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
    match = _SHADOW_STRENGTH.search(scrubbed)
    if match:
        framing["shadowStrength"] = round(_clamp(int(match.group(1)), 0, 100) / 100, 2)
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


_REMOVING = re.compile(r"(?:remove|cut|delete)\b", re.I)
_BARE_OBJECT = re.compile(r"(?:the|all|every|any|my|those|these)\b", re.I)


def _read_clause(edl: ProjectEDL, clause: str) -> dict[str, Any] | None:
    """Read one clause, trying the most specific reading first."""
    # Chapter titles and new narration are free text, so they are read as typed.
    call = chapter_call(edl, clause) or narration_call(edl, clause) or cursor_call(edl, clause) or sound_call(edl, clause)
    if call is not None:
        return call
    plain = everyday(clause, edl)
    return specific_call(edl, plain) or _parse_clause(plain, edl)


def _read_locally(
    edl: ProjectEDL, instruction: str
) -> tuple[ProjectEDL, list[dict[str, Any]], list[ToolActionResult], list[UnappliedPart]]:
    """Read an instruction clause by clause and apply each one in turn.

    Each clause is read against the project as the clauses before it left it,
    so "more padding" twice adds two steps. Clauses that forbid an edit and
    clauses nothing matches are returned instead of being dropped.
    """
    current = edl
    calls: list[dict[str, Any]] = []
    actions: list[ToolActionResult] = []
    unapplied: list[UnappliedPart] = []
    removing = False
    rewording: UnappliedPart | None = None
    for clause in _split_clauses(instruction):
        if is_courtesy(clause):
            continue
        clause = as_removal(clause) or clause
        # A title card's words are free text, so a card edit is read before
        # anything in those words can look like a refusal or a rewrite.
        card = card_call(current, clause)
        if card is None and is_told_not_to(clause):
            unapplied.append(UnappliedPart(clause, "negated"))
            continue
        if card is None and not is_question(clause):
            # "The narration is clumsy, fix it" is one request in two clauses.
            if rewording is not None and (
                repeats_request(clause) or wants_new_wording(current, clause)
            ):
                rewording.text = f"{rewording.text}, {clause}"
                continue
            if wants_new_wording(current, clause):
                rewording = UnappliedPart(clause, "needs_model")
                unapplied.append(rewording)
                removing = False
                continue
        rewording = None
        call = card or (None if is_question(clause) else _read_clause(current, clause))
        if call is None and removing and _BARE_OBJECT.match(clause):
            # "remove the dead air and the ums": the second part borrows the verb.
            call = _read_clause(current, f"remove {clause}")
        if call is None and calls and calls[-1]["name"] == "set_captions":
            # "Karaoke captions at the top, large" splits at the comma, so a
            # bare size, position or style joins the caption clause before it.
            modifier = _caption_modifier(everyday(clause, current), current)
            if modifier is not None:
                for key, value in modifier.items():
                    calls[-1]["arguments"].setdefault(key, value)
                current, done = execute_tool_calls(
                    current, [{"name": "set_captions", "arguments": modifier}]
                )
                actions.extend(done)
                continue
        if call is None and calls and calls[-1]["name"] == "set_cursor":
            # "Use a hand pointer, bigger": a short tail joins the pointer clause.
            modifier = cursor_modifier(current, clause)
            if modifier is not None:
                calls[-1]["arguments"].update(modifier)
                current, done = execute_tool_calls(
                    current, [{"name": "set_cursor", "arguments": modifier}]
                )
                actions.extend(done)
                continue
        if call is None:
            unapplied.append(UnappliedPart(clause, "not_understood"))
            removing = False
            continue
        removing = bool(_REMOVING.match(everyday(clause, current))) or (
            removing and bool(_BARE_OBJECT.match(clause))
        )
        if calls and call == calls[-1]:
            # Two wordings of the same request ("it drags, make it snappier").
            continue
        calls.append(call)
        current, done = execute_tool_calls(current, [call])
        actions.extend(done)
    return current, calls, actions, unapplied


def parse_local_commands(
    edl: ProjectEDL, instruction: str
) -> list[dict[str, Any]]:
    """Parse compound natural-language instructions into validated tool calls."""
    if not instruction or not instruction.strip():
        return []
    return _read_locally(edl, instruction)[1]


_PHRASE_WORDS = 8
_MAX_LISTED = 40


def _spoken_words(edl: ProjectEDL) -> list[Any]:
    """Transcript words that are still in the edit, in time order."""
    enabled_cuts = [cut for cut in edl.cuts if cut.enabled]

    def _is_cut(word: Any) -> bool:
        if word.cut:
            return True
        midpoint = (word.start + word.end) / 2.0
        return any(cut.start <= midpoint <= cut.end for cut in enabled_cuts)

    return [
        word
        for word in sorted(edl.words, key=lambda w: w.start)
        if not _is_cut(word) and " ".join(word.text.split())
    ]


def _transcript_excerpt(
    edl: ProjectEDL, max_words: int = 400, max_chars: int = 6000, tail_chars: int = 2550
) -> str:
    """Source-time:word transcript for the model, without the words that are cut.

    Every word carries its start time up to the caps. Past them only the first
    word of each phrase does, for up to ``tail_chars`` more, so a long
    recording still shows where each part is without the prompt growing with it.
    """
    words = _spoken_words(edl)
    if not words:
        return "No transcript words available."
    parts: list[str] = []
    total = 0
    used = 0
    for word in words[:max_words]:
        piece = f"{word.start:.1f}s:{' '.join(word.text.split())}"
        if total + len(piece) + 1 > max_chars:
            break
        parts.append(piece)
        total += len(piece) + 1
        used += 1

    rest = words[used:]
    budget = tail_chars
    for start in range(0, len(rest), _PHRASE_WORDS):
        phrase = rest[start : start + _PHRASE_WORDS]
        piece = f"{phrase[0].start:.1f}s:" + " ".join(
            " ".join(word.text.split()) for word in phrase
        )
        if budget - len(piece) - 1 < 0:
            parts.append(f"(transcript stops here, at {phrase[0].start:.1f}s)")
            break
        parts.append(piece)
        budget -= len(piece) + 1
    return " ".join(parts) if parts else "No transcript words available."


def _numbered(lines: list[str]) -> str:
    """A numbered list, capped so a long project stays a short prompt."""
    if not lines:
        return "none"
    shown = [f"{number}. {line}" for number, line in enumerate(lines[:_MAX_LISTED], 1)]
    if len(lines) > _MAX_LISTED:
        shown.append(
            f"and {len(lines) - _MAX_LISTED} more, not listed; pick those by time"
        )
    return "\n".join(shown)


_MAX_NARRATION_LINES = 80
_NARRATION_CHARS = (1500, 6000)
# The caption look and the font list take about 420 of these in every prompt.
_PROMPT_CHARS = 19920


def _narration_listing(edl: ProjectEDL, max_chars: int = _NARRATION_CHARS[1]) -> str:
    """Narration lines with the stretch each is heard in and its word limit."""
    lines = narration_lines(edl)
    if not lines:
        return "none"
    shown: list[str] = []
    used = 0
    for number, line in enumerate(lines[:_MAX_NARRATION_LINES], 1):
        limit = "1 word" if line.word_budget == 1 else f"{line.word_budget} words"
        entry = f'{number}. {line.start:.2f}-{line.end:.2f}s, up to {limit}: "{line.text}"'
        if shown and used + len(entry) > max_chars:
            break
        shown.append(entry)
        used += len(entry) + 1
    if len(shown) < len(lines):
        shown.append(
            f"and {len(lines) - len(shown)} more from {lines[len(shown)].start:.1f}s on, "
            "not listed; a rewrite of the whole narration covers only the lines listed here"
        )
    return "\n".join(shown)


def _project_listing(edl: ProjectEDL) -> str:
    """Cuts, zooms and chapters numbered the way the tools address them."""
    cuts = sorted(
        (cut for cut in edl.cuts if cut.enabled), key=lambda c: (c.start, c.end)
    )
    words = sorted(edl.words, key=lambda w: w.start)
    cut_lines: list[str] = []
    for cut in cuts:
        removed = " ".join(
            " ".join(word.text.split())
            for word in words
            if cut.start <= (word.start + word.end) / 2.0 <= cut.end
        )
        line = f"{cut.start:.2f}-{cut.end:.2f}s {cut.reason}"
        if removed:
            line += f' "{removed[:60]}"'
        cut_lines.append(line)
    zooms = sorted(edl.zoomKeyframes, key=lambda z: (z.start, z.end))
    zoom_lines = [f"{z.start:.2f}-{z.end:.2f}s {z.scale:.2f}x" for z in zooms]
    chapters = sorted(edl.chapters, key=lambda c: c.time)
    chapter_lines = [f'{c.time:.2f}s "{c.title}"' for c in chapters]
    cards = sorted(edl.cards, key=lambda c: c.start)
    card_lines = [
        f'{c.start:.2f}s, {c.duration:.1f}s, {c.kind} "{card_text(c)}"' for c in cards
    ]
    return (
        "Cuts in effect (number. start-end, reason, words removed):\n"
        f"{_numbered(cut_lines)}\n"
        "Zooms (number. start-end, scale):\n"
        f"{_numbered(zoom_lines)}\n"
        "Chapters (number. time, title):\n"
        f"{_numbered(chapter_lines)}\n"
        "Title cards, full-frame titles (number. start, length, text):\n"
        f"{_numbered(card_lines)}"
    )


_DIRECTOR_RULES = """\
You are the text-edit director for DemoCut, a screen-recording studio. The
user types what they want done to their video, often in everyday words with
no editing terms. Work out what they mean and call the tools that make that
change to the project.

Rules
- Change only what the instruction names. Leave everything else as it is.
- Make one tool call per change. A compound instruction needs several calls.
- Never call a tool for something the user said not to do or asked to keep.
- When the wording is loose, pick the single most likely reading and apply
only that one.
- If the message is not an edit request (a greeting, a question, a comment),
call no tool.
- If it asks for an edit but you cannot tell what is meant, or no tool can do
it, call cannot_apply for that part with a short reason and a rephrasing
that would work. Still apply the parts you do understand.
- Times are seconds from the start of the source recording. When the user
points at a moment ("when I open the settings", "the part about pricing"),
find the words in the transcript below and use their timings. The transcript
gives the time each word starts; a stretch ends where the word after it starts.
- Pick one cut, zoom or chapter by its number in the lists below, or by a
time it covers.
- For "more" or "less" of something, work from the current style values.
- Never invent tool names.

What the edits do
- A cut removes a stretch of the recording from the final video. Restoring
a cut puts that stretch back.
- Pauses are the silent gaps between spoken words. They can be cut out or
played fast. The silence threshold is how long a gap must be to count.
- Filler words are sounds like "um" and "uh".
- A zoom moves the camera in on the screen for a stretch of time. Scale 1.0
is no zoom and 2.0 is twice as close.
- A chapter is a small corner label shown at a moment in the video to mark
the start of a section.
- Captions are the spoken words shown as text on the video.
- Framing is how the recording sits in the frame: padding is the space around
it, the corner radius rounds its corners, the shadow sits under it. The
backdrop is what shows behind it.
- The aspect ratio is the shape of the final video: 16:9 is wide, 9:16 is
tall for phones, 1:1 is square.
- A theme restyles the whole video at once. The look is the lighting and
color of the recording itself, 0 when untouched.
- The narration is what the narrator says. It is listed below as lines, each
with the stretch of the video it is heard in. Rewriting a line replaces what
is said in that stretch and voices the new words.

Reading everyday wording
- "it drags", "too slow", "make it snappier", "less boring": tighten_pacing.
- "dead air", "awkward gaps", "quiet bits", "waiting around": pauses
(set_pauses_mode, set_silence_threshold).
- "ums and ahs", "stumbles": cut_fillers.
- "skip", "take out", "get rid of", "lose" a stretch: cut_time_range. For
"skip the bit where I mess up the password", cut from the first to the last
transcript word of that moment.
- "every time I say X": cut_words_matching.
- "put it back", "bring back what you removed": restore_cut, or
restore_all_cuts for everything.
- "get closer", "magnify", "focus on", "close-up": a zoom. "get closer when
I click deploy" is a zoom over those words (zoom_on_words or add_zoom).
- "the words on screen", "the text at the bottom", "subtitles": captions.
- "make the words yellow", "white text on a blue box", "a rounded font",
"20% bigger", "all caps", "stop shouting": set_captions.
- "space around the video", "margin", "border", "breathing room": padding.
- "what's behind the video", "the background": the backdrop.
- "make it fit a phone", "tall", "for reels": 9:16. "wide", "for YouTube":
16:9. "square": 1:1.
- "make it look clean", "something dark and techy": set_theme. "warmer",
"more contrast", "black and white", "the lighting": set_look.
- "split it into sections with titles", "headings": chapters (auto_chapters,
add_chapter).
- "make it 30 seconds", "make it a 1 min video": fit_to_duration.
- "the script", "the narration", "the voiceover", "what I say", "the
wording", "the commentary": the narration (rewrite_narration). "rewrite the
script", "the narration is clumsy, fix it": write a new line for every
narration line. "change what I say at 0:05 to ...", "say X instead of Y",
"fix the typo in the second line", "make the intro line punchier": send only
the lines that change.
"""

_NARRATION_RULES = f"""\
Writing narration
- Keep what each line means and the on-screen action it describes.
- Keep product names and numbers exactly as they are.
- Write plain sentences meant to be spoken. No markup, no stage directions.
- Keep each line in its own start and end and within its word limit. The
voice speaks about {NARRATION_WORDS_PER_SEC:g} words a second.
- When the user gives the new words, use them exactly as typed.
"""


# The tool schema describes each font. The prompt only needs their ids.
_CAPTION_FONT_LIST = ", ".join(["default"] + [font["id"] for font in CAPTION_FONTS])
# The same goes for the themes.
_THEME_LIST = ", ".join(THEME_IDS)


def _theme_values(edl: ProjectEDL) -> str:
    """The theme, accent, heading font and look as the model should read them."""
    style = edl.style
    look = ", ".join(f"look.{field}={getattr(style.look, field):g}" for field in LOOK_FIELDS)
    return (
        f"theme={style.theme or 'none'}, accentColor={style.accentColor or 'default'}, "
        f"headingFont={style.headingFont}, {look}"
    )


def _caption_values(edl: ProjectEDL) -> str:
    """The caption look as the model should read it back in set_captions."""
    captions = edl.style.captions
    return ", ".join(
        f"captions.{name}={value if value is not None else 'default'}"
        for name, value in (
            ("size", captions.size),
            ("scale", f"{captions.scale:g}"),
            ("font", captions.font),
            ("textColor", captions.textColor),
            ("accentColor", captions.accentColor),
            ("boxColor", captions.boxColor),
            ("boxOpacity", captions.boxOpacity),
            ("uppercase", captions.uppercase),
        )
    )


def _system_prompt(edl: ProjectEDL) -> str:
    style = edl.style
    before = (
        f"{_DIRECTOR_RULES}\n"
        f"{_NARRATION_RULES}\n"
        "Project\n"
        f"Source duration: {edl.source.duration:.2f}s. "
        f"Words: {len(edl.words)}, cuts: {len(edl.cuts)}, "
        f"zooms: {len(edl.zoomKeyframes)}, chapters: {len(edl.chapters)}. "
        f"Current style: backdrop={style.backdrop}, aspectRatio={style.aspectRatio}, "
        f"padding={style.padding}, cornerRadius={style.cornerRadius}, "
        f"shadow={style.shadow}, shadowStrength={style.shadowStrength:g}, "
        f"{_theme_values(edl)}, captions.enabled={style.captions.enabled}, "
        f"captions.position={style.captions.position}, "
        f"captions.preset={style.captions.preset}, "
        f"{_caption_values(edl)}, "
        f"{cursor_values(edl)}"
        f"silenceMode={style.silenceMode}, silenceSpeed={style.silenceSpeed}, "
        f"silenceThreshold={style.silenceThreshold}, "
        f"targetDurationSec={style.targetDurationSec}.\n"
        f"Caption fonts: {_CAPTION_FONT_LIST}.\n"
        f"Themes: {_THEME_LIST}.\n"
        f"{sound_values(edl)}"
        f"{_project_listing(edl)}\n"
        "Narration lines (number. start-end, word limit, what is said):\n"
    )
    after = (
        f"Transcript excerpt (source time:word): {_transcript_excerpt(edl)}\n"
        "For auto_chapters, prefer passing chapters=[{time, title}] with concise "
        "2-4 word Title-Case titles grounded in the transcript; otherwise pass "
        "maxChapters (2-8) to let the deterministic segmenter pick well-spaced "
        "anchors. Use polish_demo for one-click demo polish (tighten pacing, "
        "clean studio framing, captions, and auto chapters)."
    )
    # The narration gets the room the rest of the prompt leaves, within limits.
    least, most = _NARRATION_CHARS
    room = max(least, min(most, _PROMPT_CHARS - len(before) - len(after)))
    return f"{before}{_narration_listing(edl, room)}\n{after}"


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
        "max_tokens": FIREWORKS_MAX_TOKENS,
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


def _split_unapplied(
    actions: list[ToolActionResult],
) -> tuple[list[ToolActionResult], list[UnappliedPart]]:
    """Move the model's cannot_apply reports out of the list of edits."""
    edits: list[ToolActionResult] = []
    unapplied: list[UnappliedPart] = []
    for action in actions:
        if action.tool != "cannot_apply":
            edits.append(action)
            continue
        unapplied.append(
            UnappliedPart(
                text=action.args.get("part") or action.summary,
                reason="not_understood",
                detail=action.args.get("reason", ""),
                suggestion=action.args.get("suggestion", ""),
            )
        )
    return edits, unapplied


EXAMPLE_PHRASINGS = ("skip the first two seconds", "make it fit a phone screen")


def command_message(
    actions: list[ToolActionResult], unapplied: tuple[UnappliedPart, ...]
) -> str:
    """One line for the command bar saying what was done and what was not."""
    missed = [part for part in unapplied if part.reason == "not_understood"]
    kept = [part for part in unapplied if part.reason == "negated"]
    blocked = [part for part in unapplied if part.reason in ("needs_model", "failed")]
    if not actions and not kept and not blocked:
        examples = [part.suggestion for part in missed if part.suggestion]
        examples += [text for text in EXAMPLE_PHRASINGS if text not in examples]
        hint = f'Try "{examples[0]}" or "{examples[1]}".'
        if not missed:
            return f"Nothing to apply. {hint}"
        named = " and ".join(f'"{part.text}"' for part in missed)
        return f"Didn't understand {named}, so nothing changed. {hint}"
    lines = [action.summary for action in actions]
    lines += [part.detail for part in blocked]
    lines += [f'Not understood: "{part.text}".' for part in missed]
    lines += [f'Left unchanged: "{part.text}".' for part in kept]
    return " ".join(lines)


def run_director_command(
    edl: ProjectEDL,
    instruction: str,
    use_fireworks: bool = True,
    fireworks_api_key: str | None = None,
) -> DirectorResult:
    """Run a natural-language director command, returning (edl, actions,
    engine, model, latency_ms, unapplied)."""
    text = (instruction or "").strip()
    if not text:
        return DirectorResult(edl, [], "local", None, None)

    without_model = "off"
    if use_fireworks:
        api_key = (
            fireworks_api_key or os.environ.get("FIREWORKS_API_KEY") or ""
        ).strip()
        without_model = "no_answer" if api_key else "no_key"
        if api_key:
            try:
                calls, telemetry = _fireworks_tool_calls(edl, text, api_key)
                if calls:
                    new_edl, actions = execute_tool_calls(edl, calls)
                    actions, unapplied = _split_unapplied(actions)
                    return DirectorResult(
                        new_edl,
                        actions,
                        "fireworks",
                        telemetry["model"],
                        telemetry["latency_ms"],
                        tuple(unapplied),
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
    new_edl, _calls, actions, unapplied = _read_locally(edl, text)
    for part in unapplied:
        if part.reason == "needs_model":
            part.detail = NEEDS_MODEL_DETAIL[without_model]
    latency_ms = int(round((time.perf_counter() - started) * 1000))
    return DirectorResult(
        new_edl, actions, "local", None, latency_ms, tuple(unapplied)
    )
