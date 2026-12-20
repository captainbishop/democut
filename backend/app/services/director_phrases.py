"""Local reading of one clause of a typed instruction.

``everyday`` rewrites plain wording into the words the patterns know, so
"get rid of the awkward silences" is read as "remove the pauses".
``specific_call`` then tries the handlers that address one thing (a single
cut, zoom or chapter, or a stretch of time). The caller falls back to its
broader patterns only when none of them claims the clause. Chapter titles and
new narration are the user's own words, so ``chapter_call`` and
``narration_call`` read the clause before ``everyday`` rewrites it.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from ..models import ProjectEDL
from .backdrops import BACKDROP_PRESETS
from .color_names import COLOR_MENTION, COLOR_WORD, color_hex
from .director_tools import (
    NARRATION_WORDS_PER_SEC,
    _covering,
    _match_runs,
    _pick_zoom,
    narration_lines,
)
from .look import LOOK_STEP

QUOTED_SPANS = (
    re.compile(r'"[^"]*"'),
    re.compile(r"“[^”]*”"),
    re.compile(r"(?<![\w])'[^']+'(?![\w])"),
)

NUMBER = r"\d+(?:\.\d+)?"
_SECONDS = r"(?:seconds?|secs?|s)"
_MINUTES = r"(?:minutes?|mins?|m)"
# A length of time that names its unit: 2 seconds, 1m30s, 0:15.
SPAN = (
    rf"(?<![\d.:])(?:\d+:\d{{2}}(?::\d{{2}})?(?:\.\d+)?"
    rf"|{NUMBER}\s*{_MINUTES}\b(?:\s*{NUMBER}\s*{_SECONDS}\b)?"
    rf"|{NUMBER}\s*{_SECONDS}\b)"
)
# A moment in the video. A bare number counts as seconds.
TIME = rf"(?:{SPAN}|(?<![\d.:]){NUMBER}(?![\d:]))"

_ORDINAL_INDEX = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
    "last": -1, "final": -1,
}
_ORDINAL = (
    r"(?P<ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth"
    r"|last|final|\d+(?:st|nd|rd|th))"
)
_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45,
    "fifty": 50, "sixty": 60, "ninety": 90,
}
_NUMBER_WORD = "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True))
_UNIT_AHEAD = r"(?=\s*(?:seconds?|secs?|minutes?|mins?|x\b|times\b|pixels?\b|px\b))"

_REMOVE = r"(?:remove|delete|cut|trim|clear|wipe|reset|erase)"
_CHAPTER = r"(?:chapter|heading|title\s+card|section\s+(?:title|heading|marker|label))"
# A bare "section" can also mean a stretch of footage, so it only counts as a
# chapter when it is being added, named or moved.
_SECTION = r"(?:chapter|heading|title(?:\s+card)?|section(?:\s+(?:title|heading|marker|label))?)"
_PART = r"(?:chapter|heading|section|part)"


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_time(raw: str) -> float:
    """Seconds from 0:05, 1:02.5, 5s, "5 seconds", 1m30s, "2 minutes" or 7."""
    text = raw.strip().lower()
    if ":" in text:
        total = 0.0
        for piece in text.split(":"):
            total = total * 60.0 + float(piece)
        return total
    minutes = re.fullmatch(
        rf"({NUMBER})\s*{_MINUTES}(?:\s*({NUMBER})\s*{_SECONDS}?)?", text
    )
    if minutes:
        return float(minutes.group(1)) * 60.0 + float(minutes.group(2) or 0.0)
    return float(re.match(NUMBER, text).group(0))  # type: ignore[union-attr]


def scrub_quotes(clause: str) -> str:
    scrubbed = clause
    for pattern in QUOTED_SPANS:
        scrubbed = pattern.sub(" ", scrubbed)
    return scrubbed


def clean_phrase(raw: str) -> str:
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


def _quoted(clause: str) -> str | None:
    """Text of the first quoted span in a clause."""
    found = [match for pattern in QUOTED_SPANS for match in pattern.finditer(clause)]
    if not found:
        return None
    first = min(found, key=lambda match: match.start())
    return clean_phrase(first.group(0)) or None


# --- Clauses that must change nothing -----------------------------------------

# Spans the clause splitter keeps whole even though they contain "and".
KEEP_TOGETHER = (
    re.compile(
        rf"\bbetween\s+(?:{TIME}|{_NUMBER_WORD})\s+and\s+(?:{TIME}|{_NUMBER_WORD})\b", re.I
    ),
    re.compile(
        r"\b(?:um+|uh+|er+)s?(?:'s)?\s+and\s+(?:ah+|uh+|er+|um+)s?(?:'s)?\b"
        r"|\bum+ing\s+and\s+ah+ing\b",
        re.I,
    ),
    re.compile(r"\bgo\s+ahead\s+and\b", re.I),
    re.compile(r"\bblack\s*(?:and|&|n)\s*white\b|\bb\s*&\s*w\b", re.I),
    re.compile(
        r"\b(?:clean|light|dark|simple|minimal)\s+and\s+"
        r"(?:clean|light|dark|simple|minimal|techy|moody)\b",
        re.I,
    ),
)

_LEAD_IN = re.compile(
    r"^(?:(?:hey|hi|ok|okay|so|now|also|and|then|please|pls|just|maybe|actually)[\s,]+)*"
    r"(?:(?:can|could|would|will)\s+(?:you|we)\s+"
    r"|(?:i|we)\s+(?:want|need|would\s+like|wanna)\s+(?:you\s+)?to\s+"
    r"|(?:i|we)'d\s+like\s+(?:you\s+)?to\s+"
    r"|let'?s\s+|go\s+ahead\s+and\s+|you\s+(?:should|can|could)\s+|try\s+to\s+"
    r"|(?:don't|do\s+not)\s+forget\s+to\s+)?"
    r"(?:(?:please|pls|just|also)\s+)*",
    re.I,
)
_SIGN_OFF = re.compile(
    r"(?:[\s,]+(?:please|pls|thanks|thank\s+you|for\s+me|if\s+you\s+can|if\s+possible))*"
    r"[\s.!?]*$",
    re.I,
)
_NEGATED = re.compile(
    r"^(?:not|never|no\s+need)\b"
    r"|\b(?:do\s+not|don't|dont|never|shouldn't|should\s+not|must\s+not|mustn't"
    r"|not\s+to|no\s+need\s+to|refrain\s+from|avoid)\b",
    re.I,
)
_KEEP = re.compile(
    r"^(?:keep|leave|preserve|retain|maintain)\b"
    r"|\b(?:as\s+(?:it\s+)?is|as\s+they\s+are|alone|untouched|unchanged|intact)$",
    re.I,
)
# "keep it under 30 seconds" and "keep only the first 5 seconds" are edits.
_KEEP_EDIT = re.compile(
    r"^keep\s+(?:(?:it|this|the\s+\w+)\s+(?:under|below|within|to)\s+\d"
    r"|(?:only|just)\s+the\s+(?:first|last)\b)",
    re.I,
)
_QUESTION_WORD = re.compile(
    r"^(?:what(?!(?:'s|\s+is)\s+behind\b)|how|why|who|which|whose|is|are|was|were|does|did"
    r"|do\s+(?:i|you|we|they)|should\s+i|am\s+i|shall\s+i)\b",
    re.I,
)


def strip_lead_in(clause: str) -> str:
    """Drop polite openers and sign-offs: "could you please ... thanks"."""
    text = clause.replace("’", "'").replace("‘", "'").strip()
    text = _SIGN_OFF.sub("", text)
    return _LEAD_IN.sub("", text, count=1).strip()


def is_told_not_to(clause: str) -> bool:
    """True when the clause forbids an edit or asks to keep something as it is."""
    text = strip_lead_in(scrub_quotes(clause))
    if _NEGATED.search(text):
        return True
    return bool(_KEEP.search(text)) and not _KEEP_EDIT.search(text)


_UNWANTED = (
    (
        re.compile(
            r"^(?:i|we)\s+(?:do\s+not|don't|dont)\s+(?:want|need|like)\s+(?!to\b)"
            r"(?:(?:any|the|a|an|those|these|that|this)\s+)?(?P<what>.+)$",
            re.I,
        ),
        r"remove the \g<what>",
    ),
    (
        re.compile(
            r"^(?:do\s+not|don't|dont)\s+(?:show|display|include|use|have)\s+"
            r"(?:(?:any|the|a|an)\s+)?(?P<what>.+)$",
            re.I,
        ),
        r"remove the \g<what>",
    ),
    (
        re.compile(r"^(?:do\s+not|don't|dont)\s+highlight\b.*$", re.I),
        "turn off the caption highlight",
    ),
    (re.compile(r"^no\s+more\s+(?P<what>.+)$", re.I), r"remove the \g<what>"),
)


def as_removal(clause: str) -> str | None:
    """Reword "I don't want the shadow" as the removal it asks for.

    These read like refusals but name something to take away, so they must
    not be treated as "leave it alone".
    """
    text = strip_lead_in(scrub_quotes(clause))
    for pattern, replacement in _UNWANTED:
        if pattern.match(text):
            return pattern.sub(replacement, text, count=1)
    return None


_COURTESY = re.compile(
    r"^(?:thanks|thank\s+you|thx|cheers|please|pls|ok|okay|great|cool|nice|perfect)"
    r"(?:\s+(?:a\s+lot|so\s+much|very\s+much))?[\s.!]*$",
    re.I,
)


def is_courtesy(clause: str) -> bool:
    """True for a clause that is only politeness: "thanks", "please"."""
    return bool(_COURTESY.match(clause.strip()))


def is_question(clause: str) -> bool:
    text = clause.strip()
    if _QUESTION_WORD.search(text):
        return True
    return text.endswith("?") and bool(
        re.match(r"(?:when|where|will|would|could|can)\b(?!\s+(?:you|we)\b)", text, re.I)
    )


# --- Everyday wording ----------------------------------------------------------

_SAID = r"(?:say|says|said|saying|mention|mentions|mentioned|mentioning)"
_SPOKEN_REF = re.compile(
    r"(?:\b(?:the\s+)?(?:bits?|parts?|moments?|sections?|places?|points?|spots?|lines?)\s+)?"
    r"(?:\b(?:(?:every|each|any)\s*time|whenever|wherever|everywhere|where|when|that"
    r"|in\s+which|as|while)\s+)?"
    r"\b(?:(?:i|we|you|he|she|they|it|someone)\s+" + _SAID + r"|me\s+saying)\s+"
    r"(?:the\s+(?:words?|phrase)\s+)?(?P<said>.+)$",
    re.I,
)
_NAMED_WORDS = re.compile(
    r"\bthe\s+(?:words?|phrases?|terms?|saying)\s+(?P<said>[^\x00]+)$", re.I
)

_TITLE = re.compile(r"\b(?:called|titled|named|labell?ed)\b", re.I)

_RESTORE_ALL = re.compile(
    r"\b(?:restore|un-?cut|revert)\s+(?:all|everything|every\s+cut|it\s+all|all\s+of\s+it"
    r"|all\s+(?:of\s+)?(?:the\s+|my\s+)?cuts|the\s+cuts|my\s+cuts|cuts"
    r"|the\s+original(?:\s+(?:video|length|recording))?"
    r"|the\s+(?:whole|full)\s+(?:video|thing|recording))"
    r"(?:\s+(?:that\s+)?(?:you|i|we|was|were|got)\s+\w+(?:\s+out)?)?$",
    re.I,
)

_PADDING_AREA = (
    r"(?:\s+around\s+(?:the\s+(?:video|recording|screen|edges?|outside|window|clip)"
    r"|it|everything))"
)
_PADDING_WORDS = re.compile(
    r"\b(?:breathing\s+(?:room|space)|margins?|borders?"
    r"|(?:white\s*space|blank\s+space|empty\s+space|space|room|gap)(?=\s+around\b))"
    + _PADDING_AREA + r"?",
    re.I,
)
_AMOUNT = (
    r"(?P<amount>(?:(?:a\s+)?(?:little|bit|tad|touch)\s+(?:of\s+)?|slightly\s+|some\s+"
    r"|a\s+lot\s+(?:of\s+)?|lots\s+(?:of\s+)?|much\s+|way\s+|far\s+|even\s+)*)"
)
_NO_NUMBER = r"(?!\s*(?:to|of|=|at|by)?\s*\d)"
_PADDING_BY = re.compile(
    r"\b(?:(?P<up>increase|raise|bump\s+up|grow|widen|expand|add\s+to)"
    r"|(?P<down>reduce|decrease|shrink|lower|trim))\s+(?:the\s+)?padding\s+by\s+(?P<by>\d+)\b",
    re.I,
)
_PADDING_NONE = re.compile(
    r"\b(?:no|zero|without(?:\s+any)?|remove\s+(?:all\s+)?(?:the\s+)?"
    r"|turn\s+off\s+(?:the\s+)?)\s*padding\b",
    re.I,
)
_PADDING_MORE = re.compile(
    rf"\b{_AMOUNT}(?:more|extra|bigger|larger|wider|additional|added|thicker|roomier"
    r"|big|large|wide|thick|generous)"
    rf"\s+(?:of\s+)?(?:the\s+)?padding\b{_NO_NUMBER}"
    rf"|\b(?:increase|raise|bump\s+up|grow|widen|expand|add|boost)\s+(?:the\s+|a\s+)?"
    rf"(?P<amount2>(?:some|a\s+little|a\s+bit\s+of|a\s+lot\s+of|lots\s+of)\s+)?padding\b{_NO_NUMBER}"
    r"|\bpadding\s+(?:up|bigger|larger|wider)\b",
    re.I,
)
_PADDING_LESS = re.compile(
    rf"\b{_AMOUNT}(?:less|smaller|narrower|thinner|tighter|slimmer)"
    rf"\s+(?:of\s+)?(?:the\s+)?padding\b{_NO_NUMBER}"
    rf"|\b(?:reduce|decrease|shrink|lower|tighten|trim)\s+(?:the\s+)?padding\b{_NO_NUMBER}"
    r"|\bpadding\s+(?:down|smaller|tighter)\b",
    re.I,
)
_EDGE = r"(?:corners?|edges?)"
_CORNERS_SHARP = re.compile(
    rf"\b(?:sharp|square|squared(?:[- ]off)?|hard|pointed|pointy|straight|unrounded)\s+{_EDGE}\b"
    rf"|\b{_EDGE}\s+(?:sharp|square|squared(?:[- ]off)?|pointy)\b"
    rf"|\bsquare\s+off\s+the\s+{_EDGE}\b"
    rf"|\b(?:no|remove\s+(?:the\s+)?|without)\s*(?:rounded\s+{_EDGE}|rounding"
    r"|corner\s+(?:rounding|radius))\b",
    re.I,
)
_CORNERS_LESS = re.compile(
    rf"\bless\s+round(?:ed|ing|ness)?(?:\s+{_EDGE})?\b"
    rf"|\b{_EDGE}\s+(?:a\s+(?:bit|little)\s+)?(?:less\s+round(?:ed)?|sharper)\b"
    rf"|\bsharper\s+{_EDGE}\b"
    rf"|\b(?:reduce|decrease|lower)\s+(?:the\s+)?(?:rounding|roundness|corner\s+radius)\b{_NO_NUMBER}",
    re.I,
)
_CORNERS_MORE = re.compile(
    rf"\bround(?:er|ed)?\s+(?:off\s+)?(?:the\s+)?{_EDGE}\b(?:\s+{_AMOUNT}more\b)?{_NO_NUMBER}"
    rf"|\bmore\s+round(?:ed|ing|ness)?(?:\s+{_EDGE})?\b"
    rf"|\b{_EDGE}\s+(?:a\s+(?:bit|little|lot)\s+)?(?:more\s+round(?:ed)?|rounder|softer|smoother)\b"
    rf"|\b(?:soften|smooth)\s+(?:the\s+)?{_EDGE}\b|\bsofter\s+{_EDGE}\b"
    rf"|\b(?:increase|raise|bump\s+up)\s+(?:the\s+)?(?:rounding|roundness|corner\s+radius)\b{_NO_NUMBER}",
    re.I,
)

_SHADOW_SOFTER = re.compile(
    rf"\b{_AMOUNT}(?:softer|lighter|subtler|fainter|weaker|gentler|less)\s+(?:of\s+)?"
    r"(?:(?:a|the)\s+)?shadow\b"
    r"|\b(?:soften|lighten|reduce|tone\s+down)\s+(?:the\s+)?shadow\b"
    r"|\bshadow\s+(?P<amount2>(?:a\s+(?:little|bit|lot)\s+|slightly\s+|much\s+)?)"
    r"(?:softer|lighter|subtler|fainter|weaker)\b",
    re.I,
)
_SHADOW_STRONGER = re.compile(
    rf"\b{_AMOUNT}(?:stronger|darker|heavier|deeper|harder|bolder|more)\s+(?:of\s+)?"
    r"(?:(?:a|the)\s+)?shadow\b"
    r"|\b(?:strengthen|darken|deepen|boost)\s+(?:the\s+)?shadow\b"
    r"|\bshadow\s+(?P<amount2>(?:a\s+(?:little|bit|lot)\s+|slightly\s+|much\s+)?)"
    r"(?:stronger|darker|heavier|deeper|bolder)\b",
    re.I,
)

_PAUSE_WORDS = re.compile(
    r"\b(?:(?:awkward|long|dead|boring|annoying|quiet|empty|silent|pointless"
    r"|uncomfortable|big|unnecessary|needless|extra)\s+)*"
    r"(?:silences|gaps|dead\s+(?:air|space|time)"
    r"|(?:quiet|silent)\s+(?:bits?|parts?|moments?|spots?|patches|stretches)"
    r"|waiting(?:\s+around|\s+time)?|lulls?|downtime|pauses"
    r"|silence(?!\s+(?:threshold|mode)))\b",
    re.I,
)
_THRESHOLD = re.compile(
    r"\b(?:treat|count|consider|class|classify|mark|flag)\s+(?:any\s+|all\s+|the\s+)?pauses?\s+"
    r"(?:that\s+are\s+|which\s+are\s+)?(?:longer|more|over|greater|above|of\s+more)\s*"
    rf"(?:than\s+)?(?P<len>{TIME})\s+as\s+(?:a\s+)?(?:silence|pauses?)\b",
    re.I,
)
_FILLER_WORDS = re.compile(
    r"\b(?:um+|uh+|er+)s?(?:'s)?(?:\s*,\s*|\s+and\s+|\s+or\s+)(?:ah+|uh+|er+|um+)s?(?:'s)?\b"
    r"|\bum+ing(?:\s+and\s+ah+ing)?\b"
    r"|\b(?:stumbles?|stammers?|stammering|stutters?|stuttering|hesitations?"
    r"|verbal\s+tics?|filler\s+(?:sounds?|noises?)|fillers)\b",
    re.I,
)

_VIDEO = r"(?:it|this|that|the\s+(?:video|demo|clip|recording|whole\s+thing|edit))"
_FIT_PHRASE = re.compile(
    rf"^(?:(?:make|get|keep|bring|cut|trim|squeeze|shrink|shorten|extend|stretch|lengthen)\s+{_VIDEO}"
    rf"|{_VIDEO}\s+(?:should|needs\s+to|has\s+to|must))\s+"
    r"(?:down\s+)?(?:(?:up\s+to|to|under|below|within|at\s+most|about|around|roughly|just|only|an?"
    r"|be|last|run|fit\s+in|no\s+(?:more|longer)\s+than|less\s+than|shorter\s+than)\s+)*"
    rf"(?P<len>{NUMBER}\s*(?:{_MINUTES}|{_SECONDS})\b(?:\s*{NUMBER}\s*{_SECONDS}\b)?"
    r"|\d+:\d{2}(?=\s+(?:long|in\s+length)))"
    r"(?:\s+(?:long|in\s+length|or\s+(?:less|shorter|under)|max|tops|total|video|demo|clip))*$",
    re.I,
)
_KEEP_FIRST = re.compile(rf"^keep\s+(?:only|just)\s+the\s+first\s+(?P<len>{SPAN})$", re.I)
_KEEP_LAST = re.compile(rf"^keep\s+(?:only|just)\s+the\s+last\s+(?P<len>{SPAN})$", re.I)

_PACE_DEGREE = r"(?:(?:a\s+(?:bit|little|lot|touch)|much|way|really|so|very|kind\s+of|too)\s+)*"
_TOO_SLOW = re.compile(
    rf"^(?:it|this|the\s+(?:video|demo|pacing|pace|whole\s+thing))(?:'s|\s+is|\s+feels|\s+seems)?\s+"
    rf"{_PACE_DEGREE}(?:drags?(?:\s+on)?|dragging|slow|sluggish|boring|long|long-?winded)$"
    r"|^(?:too\s+(?:slow|long|boring)|drags)$",
    re.I,
)
_MAKE_FASTER = re.compile(
    rf"^(?:make|get)\s+(?:it|this|the\s+(?:video|demo|pacing|pace|whole\s+thing))\s+{_PACE_DEGREE}"
    r"(?:shorter|snappier|faster|quicker|tighter|punchier|brisker|zippier|faster[- ]paced"
    r"|less\s+(?:boring|slow|draggy|long)|more\s+(?:concise|snappy|punchy)"
    r"|move\s+(?:faster|quicker|along))$"
    r"|^(?:speed\s+(?:it|things|the\s+video)\s+up|speed\s+up\s+the\s+(?:video|pace|pacing)"
    r"|pick\s+up\s+the\s+pace|shorten\s+(?:it|the\s+video)|shorter|faster[- ]paced|less\s+boring"
    r"|(?:shorten\s+the|shorter|fewer|less)\s+pauses)$",
    re.I,
)

Rewrite = tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]]


def _rules(*pairs: tuple[str, str | Callable[[re.Match[str]], str]]) -> tuple[Rewrite, ...]:
    return tuple((re.compile(pattern, re.I), repl) for pattern, repl in pairs)


def _digit(match: re.Match[str]) -> str:
    return str(_NUMBER_WORDS[match.group(1).lower()])


_NUMBERS = _rules(
    (r"\bhalf\s+a\s+minute\b", "30 seconds"),
    (r"\bhalf\s+a\s+second\b", "0.5 seconds"),
    (r"\ba\s+couple\s+of(?=\s+(?:seconds|minutes))", "2"),
    (r"\ba\s+few(?=\s+seconds)", "3"),
    (rf"\b({_NUMBER_WORD})\b{_UNIT_AHEAD}", _digit),
    (rf"\b({_NUMBER_WORD})\b(?=\s+(?:to|and|until|through)\s+\d)", _digit),
    (rf"\b(from|between|after|before|until|past)\s+({_NUMBER_WORD})\b",
     lambda m: f"{m.group(1)} {_NUMBER_WORDS[m.group(2).lower()]}"),
    (r"\b(?:at\s+)?double(?:\s+(?:the\s+)?speed)?\b|\btwice\s+as\s+fast\b", "at 2x"),
    (r"\b(?:at\s+)?triple(?:\s+(?:the\s+)?speed)?\b", "at 3x"),
    (rf"(?<=\bzoom\s)({_NUMBER_WORD})\b|(?<=\bcut\s)({_NUMBER_WORD})\b",
     lambda m: str(_NUMBER_WORDS[(m.group(1) or m.group(2)).lower()])),
    (r"\b(first|last|final|opening)\s+(minute|second)\b(?!\s+(?:zoom|cut|one|thing))", r"\1 1 \2"),
    (r"\ban?\s+(minute|second)\b(?=\s*(?:$|long\b|of\b|from\b|off\b|or\b|max\b|tops\b))", r"1 \1"),
    (r"(\d)\s*times\b", r"\1x"),
    (r"(\d)\s*(?:px|pixels?)\b", r"\1"),
)

_VERBS = _rules(
    (r"\b(?:take|cut|edit|chop|strip|leave|trim|shave|lop)\s+(?P<what>(?!(?:out|off|away)\b).+?)"
     r"\s+(?:out|off|away)$", r"remove \g<what>"),
    (r"\b(?:take\s+out|take\s+away|get\s+rid\s+of|strip\s+out|chop\s+(?:off|out)|leave\s+out"
     r"|edit\s+out|lose|skip(?:\s+(?:over|past))?|ditch|scrap|omit|throw\s+(?:away|out)"
     r"|drop(?![- ]shadow))\b", "remove"),
    (r"\bput\s+(it|that|this|them|those|everything|it\s+all)\s+back(?:\s+in)?\b", r"restore \1"),
    (r"\b(?:put|bring|add|get)\s+back(?:\s+in)?\b", "restore"),
    (r"\b(?:put|bring|add)\s+(?P<what>.+?)\s+back(?:\s+in)?$", r"restore \g<what>"),
    (r"\bundo\s+(?=\S)", "restore "),
    (r"\b(?:un-?remove|un-?delete|reinstate|recover)\b", "restore"),
)

_SHADOW = _rules(
    (r"\b(?:(?:a|the|some)\s+)?drop[- ]shadow\b", "shadow"),
    (r"\b(?:a|some)\s+shadow\b", "shadow"),
    (r"\b(?:restore|give\s+(?:it|the\s+video)|put|use|apply|have)\s+(?:the\s+)?shadow\b", "add shadow"),
)

_PAUSES = _rules(
    (r"\b(?:all\s+(?:of\s+)?(?:the\s+)?|every\s+|any\s+)pauses\b", "the pauses"),
    (r"\b(?:speed|skip|race|rush|fly|zip|hurry|breeze|blast|whiz+|zoom|fast[\s-]?forward)\s+through\b",
     "fast-forward"),
    (r"\b(?:play|run|make)\s+(the\s+pauses)\s+(?:go\s+(?:by\s+)?|play\s+|run\s+)?"
     r"(?:faster|quicker|quickly|fast|sped\s+up)\b", r"fast-forward \1"),
    (r"\b(?:there(?:'s|\s+is|\s+are)\s+)?too\s+(?:much|many)\s+(?:the\s+)?pauses\b"
     r"|\b(?:the\s+)?pauses\s+(?:are|feel)\s+too\s+long\b", "remove the pauses"),
)

_ZOOMS = _rules(
    (r"\bclose[- ]?ups\b", "zooms"),
    (r"\bclose[- ]?up\b", "zoom"),
    (r"\b(?:get|take|have|give\s+(?:me|us)|show(?:\s+(?:me|us))?)\s+a\s+(?:closer|close|better)\s+look\s+at\b",
     "zoom in on"),
    (r"\b(?:get|take|have|give\s+(?:me|us)|show(?:\s+(?:me|us))?)\s+a\s+(?:closer|close|better)\s+look\b",
     "zoom in"),
    (r"\b(?:get|go|move|come|push|lean)\s+(?:in\s+)?(?:a\s+(?:bit|little)\s+)?(?:closer|close)\b(?:\s+in\b)?",
     "zoom in"),
    (r"\b(?:magnify|enlarge|blow\s+up|punch\s+in(?:\s+on)?|focus(?:\s+in)?\s+on|hone\s+in\s+on"
     r"|home\s+in\s+on)\b", "zoom in on"),
    (r"\b(?:make|get)\s+(?:it|this|things|the\s+(?:screen|picture|view))\s+(?:bigger|larger|closer)"
     r"(?=\s+(?:when|where|as|while|at|from|on|the\s+words)\b)", "zoom in"),
    (r"\bshow\s+(?P<what>.+?)\s+up\s+close$", r"zoom in on \g<what>"),
)

_CHAPTERS = _rules(
    (r"\b(?:split|break|divide|carve|chop|organi[sz]e|cut)\s+" + _VIDEO + r"\s+(?:up\s+)?into\s+"
     r"(?:(?P<count>\d+)\s+)?(?:\w+\s+)?(?:sections|parts|chapters|segments|pieces|chunks)"
     r"(?:\s+with\s+(?:titles?|headings?|names?|labels?|title\s+cards?))?",
     lambda m: f"generate {m.group('count')} chapters" if m.group("count") else "auto chapters"),
    (r"\badd\s+(?:some\s+)?titles(?:\s+(?:to|for)\s+(?:each|every|the)\s+(?:part|section)s?)?$",
     "auto chapters"),
    (r"\b(?:section\s+)?(?:title\s+cards|headings|headers)\b|\bsection\s+(?:titles|names|markers|labels)\b",
     "chapters"),
    (r"\b(?:section\s+)?(?:title\s+card|heading|header)\b|\bsection\s+(?:title|name|marker|label)\b",
     "chapter"),
)

_BACKDROP = _rules(
    (r"\bwhat(?:'s|\s+is)\s+behind\s+(?:the\s+(?:video|recording|screen)|it)\b"
     r"|\bthe\s+(?:area|bit|part|space|colou?r|stuff)\s+behind\s+(?:the\s+(?:video|recording|screen)|it)\b"
     r"|\bwallpaper\b", "the background"),
)

_CAPTIONS = _rules(
    (r"\bsubtitles?\b", "captions"),
    (r"\b(?:the\s+)?on[- ]screen\s+(?:text|words|writing)\b", "the captions"),
    (r"\b(?:the\s+)?(?:words|text|writing|lettering)\s+"
     r"(?:on\s+(?:the\s+)?screen|(?:at|along|across)\s+the\s+bottom|under\s+the\s+video)", "the captions"),
    (r"\bthe\s+text\b", "the captions"),
    # "Make the words yellow" restyles the captions. It does not name a word.
    (rf"\b(make|turn|colou?r|paint|set|change|show|put)\s+the\s+words\s+"
     rf"(?=(?:(?:to|in|a\s+(?:bit|little|lot))\s+)?(?:{COLOR_WORD}|#[0-9a-f]{{3}}|bigger|larger|smaller"
     r"|uppercase|all\s+caps|capitals)\b)", r"\1 the captions "),
    (r"\bthe\s+word\s+(?:that(?:'s|\s+is)\s+)?being\s+(?:spoken|said|read(?:\s+out)?)\b"
     r"|\bthe\s+word\s+(?:i'?m|i\s+am)\s+saying\b", "the spoken word"),
    (r"^highlight\s+(?:the\s+|each\s+|every\s+)?words?\b.*$", "turn on the caption highlight"),
)

_ASPECT = _rules(
    (r"\b(?:for|as|into|like)\s+(?:an?\s+)?(?:instagram\s+|tiktok\s+|youtube\s+)?(?:story|reel|shorts?)\b",
     "vertical"),
    (r"\b(?:fit|for|on|suit|suits)\s+(?:a\s+|an\s+|my\s+|the\s+)?(?:phone|mobile|iphone|android|smartphone)s?"
     r"(?:\s+screens?)?\b", "vertical"),
    (r"\b(?:tall|upright|phone[- ](?:shaped|sized|friendly)|mobile[- ]friendly)\b", "vertical"),
    (r"\b(?:wide|widescreen|wide[- ]screen|landscape)\b", "16:9"),
    (r"\b(?:fit|for|on|suit|suits)\s+(?:a\s+|my\s+|the\s+)?(?:desktop|youtube|laptop|monitor|tv|computer"
     r"|big\s+screen)s?(?:\s+screens?)?\b", "16:9"),
)


def _apply(text: str, rules: tuple[Rewrite, ...]) -> str:
    for pattern, repl in rules:
        text = pattern.sub(repl, text)
    return text


def _step(amount: str | None, base: int) -> int:
    """Size of a relative change: "a bit more" is half a step, "a lot more" two."""
    words = (amount or "").lower()
    if re.search(r"\b(?:lot|lots|much|way|far)\b", words):
        return base * 2
    if re.search(r"\b(?:little|bit|tad|touch|slightly)\b", words):
        return base // 2
    return base


def _framing(text: str, edl: ProjectEDL) -> str:
    """Turn worded framing into the numbers set_framing takes."""
    padding = edl.style.padding
    radius = edl.style.cornerRadius

    def _pad(value: float) -> str:
        return f"padding {int(clamp(value, 0, 160))}"

    def _corner(value: float) -> str:
        return f"corner radius {int(clamp(value, 0, 48))}"

    def _amount(match: re.Match[str]) -> str | None:
        groups = match.groupdict()
        return groups.get("amount") or groups.get("amount2")

    text = _PADDING_WORDS.sub("padding", text)
    text = re.sub(rf"\bpadding{_PADDING_AREA}", "padding", text, flags=re.I)
    text = _PADDING_BY.sub(
        lambda m: _pad(padding + int(m.group("by")) * (1 if m.group("up") else -1)), text
    )
    text = _PADDING_NONE.sub(_pad(0), text)
    text = _PADDING_MORE.sub(lambda m: _pad(padding + _step(_amount(m), 16)), text)
    text = _PADDING_LESS.sub(lambda m: _pad(padding - _step(_amount(m), 16)), text)
    text = _CORNERS_SHARP.sub(_corner(0), text)
    text = _CORNERS_LESS.sub(_corner(radius - 8), text)
    text = _CORNERS_MORE.sub(lambda m: _corner(radius + _step(_amount(m), 8)), text)
    text = _apply(text, _SHADOW)
    strength = round(edl.style.shadowStrength * 100)

    def _shadow(value: float) -> str:
        return f"shadow strength {int(clamp(value, 0, 100))}"

    text = _SHADOW_SOFTER.sub(lambda m: _shadow(strength - _step(_amount(m), 15)), text)
    return _SHADOW_STRONGER.sub(lambda m: _shadow(strength + _step(_amount(m), 15)), text)


def everyday(clause: str, edl: ProjectEDL) -> str:
    """Rewrite plain wording into the words the patterns know.

    Quoted text is left as typed. Words the user says they spoke ("the bit
    where I say you know") come back quoted, so nothing later rewrites them.
    """
    store: list[str] = []

    def _stash(match: re.Match[str]) -> str:
        store.append(match.group(0))
        return f"\x00{len(store) - 1}\x00"

    def _unstash(value: str) -> str:
        for idx, original in enumerate(store):
            value = value.replace(f"\x00{idx}\x00", original)
        return value

    text = strip_lead_in(clause)
    for pattern in QUOTED_SPANS:
        text = pattern.sub(_stash, text)
    # "The words on screen" are the captions, not something that was said.
    text = _apply(text, _CAPTIONS)
    for pattern in (_SPOKEN_REF, _NAMED_WORDS):
        match = pattern.search(text)
        if match:
            said = clean_phrase(_unstash(match.group("said")))
            if said:
                store.append(f'"{said}"')
                text = f"{text[: match.start()]}the words \x00{len(store) - 1}\x00"
            break

    duration = edl.source.duration
    text = _apply(text, _NUMBERS)
    text = _KEEP_FIRST.sub(
        lambda m: f"remove everything after {parse_time(m.group('len')):g} seconds", text
    )
    text = _KEEP_LAST.sub(
        lambda m: "remove everything before "
        f"{max(0.0, duration - parse_time(m.group('len'))):g} seconds",
        text,
    )
    text = _apply(text, _VERBS)
    text = _RESTORE_ALL.sub("restore all cuts", text)
    text = _framing(text, edl)
    text = _PAUSE_WORDS.sub("pauses", text)
    text = _apply(text, _PAUSES)
    text = _THRESHOLD.sub(
        lambda m: f"silence threshold {parse_time(m.group('len')):g} seconds", text
    )
    text = _FILLER_WORDS.sub("filler words", text)
    text = _apply(text, _ZOOMS)
    text = _apply(text, _CHAPTERS)
    text = _apply(text, _BACKDROP)
    if re.search(r"\b(?:background|backdrop)\b", text, re.I):
        text = re.sub(r"\s+behind\s+(?:it|the\s+(?:video|recording|screen))\b", "", text, flags=re.I)
    else:
        text = re.sub(
            r"\bbehind\s+(?:it|the\s+(?:video|recording|screen))\b", "background", text, flags=re.I
        )
    text = _apply(text, _ASPECT)
    text = _FIT_PHRASE.sub(
        lambda m: f"fit to {int(round(parse_time(m.group('len'))))} seconds", text
    )
    if _TOO_SLOW.search(text) or _MAKE_FASTER.search(text):
        text = "tighten the pacing"

    return " ".join(_unstash(text).split())


# --- Handlers, most specific first --------------------------------------------

Call = dict[str, Any]


def _call(name: str, **arguments: Any) -> Call:
    return {"name": name, "arguments": arguments}


def _index(raw: str) -> int:
    word = raw.lower()
    if word in _ORDINAL_INDEX:
        return _ORDINAL_INDEX[word]
    return int(re.match(r"\d+", word).group(0))  # type: ignore[union-attr]


def _address(text: str, noun: str) -> tuple[dict[str, Any] | None, str]:
    """Which one a clause points at, by number or by a time it covers.

    Returns the address and the clause with that reference taken out, so a
    number in it is not read again as a time or a scale.
    """
    match = re.search(rf"\b{_ORDINAL}\s+{noun}\b", text, re.I)
    if match:
        address: dict[str, Any] = {"index": _index(match.group("ordinal"))}
        return address, text[: match.start()] + " " + text[match.end() :]
    match = re.search(
        rf"\b{noun}s?\s+(?:that(?:'s|\s+is)\s+)?(?:at|around|near|covering|over|starting\s+at"
        rf"|that\s+starts\s+at)\s+(?P<time>{TIME})",
        text,
        re.I,
    )
    if match:
        address = {"time": parse_time(match.group("time"))}
        return address, text[: match.start()] + " " + text[match.end() :]
    match = re.search(
        rf"\b{noun}\s*(?:#\s*|number\s+|no\.?\s*)?(?P<number>\d+)\b"
        rf"(?!\s*(?:{_SECONDS}|{_MINUTES})\b|[:.]\d|\s*(?:to|until|through|-|–)\s*\d)",
        text,
        re.I,
    )
    if match:
        address = {"index": int(match.group("number"))}
        return address, text[: match.start()] + " " + text[match.end() :]
    return None, text


def _take_scale(text: str) -> tuple[float | None, str]:
    match = re.search(rf"(?<![\d.:])({NUMBER})\s*x\b", text, re.I)
    if not match:
        return None, text
    scale = round(clamp(float(match.group(1)), 1.0, 3.0), 2)
    return scale, text[: match.start()] + " " + text[match.end() :]


_RANGE = re.compile(
    rf"\bbetween\s+(?P<a>{TIME})\s+and\s+(?P<b>{TIME})"
    rf"|(?:\bfrom\s+)?(?P<c>{TIME})\s*(?:to|until|till|through|-|–)\s*(?P<d>{TIME})",
    re.I,
)


def _range(text: str) -> tuple[float, float] | None:
    match = _RANGE.search(text)
    if not match:
        return None
    start = parse_time(match.group("a") or match.group("c"))
    end = parse_time(match.group("b") or match.group("d"))
    return (start, end) if end > start else None


_SUBTLER = re.compile(
    r"\b(?:subtler?|gentler?|softer|soft|weaker|calmer|milder|smaller"
    r"|less\s+(?:intense|aggressive|strong|dramatic|zoomed(?:\s+in)?|close|tight|extreme|jarring)"
    r"|tone\s+(?:it\s+|them\s+)?down|toned\s+down|zoom\s+(?:in\s+)?less|less\s+zoom|zoom\s+out)\b",
    re.I,
)
_STRONGER = re.compile(
    r"\b(?:stronger|strong|bigger|closer|tighter|punchier|bolder"
    r"|more\s+(?:intense|aggressive|dramatic|pronounced|obvious|noticeable|zoomed(?:\s+in)?)"
    r"|zoom\s+(?:in\s+)?(?:a\s+(?:bit|little)\s+)?(?:more|further|closer)|more\s+zoom)\b",
    re.I,
)


def _strength(text: str) -> str | None:
    if _SUBTLER.search(text):
        return "subtler"
    if _STRONGER.search(text):
        return "stronger"
    return None


def _spoken_query(edl: ProjectEDL, phrase: str) -> str:
    """The wording to look up for "when I click deploy".

    The transcript rarely holds the whole phrase, so shorter forms are tried
    until one is spoken: without articles, then the last word on its own.
    """
    words = sorted(edl.words, key=lambda w: w.start)
    full = clean_phrase(phrase)
    bare = " ".join(
        token for token in full.split() if token.lower() not in {"the", "a", "an", "my", "on", "to"}
    )
    for candidate in (full, bare, bare.split()[-1] if bare else ""):
        if candidate and _match_runs(words, candidate):
            return candidate
    return full


def _zoom_call(edl: ProjectEDL, clause: str) -> Call | None:
    text = scrub_quotes(clause)
    if not re.search(r"\bzoom", text, re.I):
        return None
    scale, rest = _take_scale(text)
    address, rest = _address(rest, r"zoom(?:\s+keyframe)?")
    span = _range(rest)
    strength = None if scale is not None else _strength(rest)

    if re.search(rf"\b{_REMOVE}\b|\b(?:no|without(?:\s+any)?)\s+zooms?\b", rest, re.I):
        if address:
            return _call("remove_zoom", **address)
        if re.search(r"\bzooms\b|\b(?:all|every|each|any)\b", rest, re.I):
            return _call("clear_zooms")
        return _call("remove_zoom")

    if address:
        changes: dict[str, Any] = {}
        if span:
            changes.update(start=span[0], end=span[1])
        else:
            starts = re.search(rf"\b(?:start|begin)s?\s+(?:at|from)\s+({TIME})", rest, re.I)
            ends = re.search(rf"\b(?:end|stop|finish)(?:es|s)?\s+(?:at|on)\s+({TIME})", rest, re.I)
            if starts:
                changes["start"] = parse_time(starts.group(1))
            if ends:
                changes["end"] = parse_time(ends.group(1))
        if scale is not None:
            changes["scale"] = scale
        elif strength:
            target, _name, _why = _pick_zoom(edl, address.get("index"), address.get("time"))
            current = edl.zoomKeyframes[target].scale if target is not None else 1.75
            step = -0.25 if strength == "subtler" else 0.25
            changes["scale"] = round(clamp(current + step, 1.1, 3.0), 2)
        return _call("update_zoom", **address, **changes) if changes else None

    if scale is None and not span:
        match = re.search(
            rf"\bzooms?(?:\s+keyframes?)?(?:\s+(?:scale|level|amount))?\s*(?:to|at|=)\s*({NUMBER})\s*$"
            rf"|\bzoom\s+scale\s*({NUMBER})\s*$",
            rest,
            re.I,
        )
        if match:
            scale = round(clamp(float(match.group(1) or match.group(2)), 1.0, 3.0), 2)
            return _call("set_zoom_scale", scale=scale)

    extra = {"scale": scale} if scale is not None else {}
    if span:
        return _call("add_zoom", start=span[0], end=span[1], **extra)
    said = _quoted(clause)
    if said:
        return _call("zoom_on_words", query=said, **extra)
    match = re.search(
        r"\bzoom(?:\s+in)?\s+(?:when|where|as|while|once)\s+(?:i|we|you|it|he|she|they)\s+(.+)$",
        rest,
        re.I,
    )
    if match:
        return _call("zoom_on_words", query=_spoken_query(edl, match.group(1)), **extra)
    match = re.search(rf"\bzoom(?:\s+in)?\s+(?:at|around)\s+({TIME})\s*$", rest, re.I)
    if match:
        start = parse_time(match.group(1))
        return _call("add_zoom", start=start, end=start + 2.5, **extra)
    match = re.search(
        r"\bzoom(?:\s+in)?\s+(?:on|onto|into|to|at|over)\s+(?:the\s+)?"
        r"(?:(?:words?|moment|part|bit)\s+)?([^\d\s].*)$",
        rest,
        re.I,
    )
    if match and not strength:
        return _call("zoom_on_words", query=_spoken_query(edl, match.group(1)), **extra)

    if strength and re.search(r"\b(?:the|this|that)\s+zoom\b", rest, re.I):
        # One zoom is meant. With several, update_zoom asks which.
        step = -0.25 if strength == "subtler" else 0.25
        current = edl.zoomKeyframes[0].scale if len(edl.zoomKeyframes) == 1 else 1.75
        return _call("update_zoom", scale=round(clamp(current + step, 1.1, 3.0), 2))
    if strength:
        return _call("adjust_zoom_scales", direction=strength)
    if scale is not None:
        return _call("set_zoom_scale", scale=scale)
    return None


_NOT_A_TITLE = frozenset({"a", "an", "the", "that", "this", "new", "another", "my"})


def _chapter_ref(raw: str, noun: str = _SECTION) -> str | int | None:
    """The chapter a phrase points at: a 1-based number, -1 for last, or a title."""
    text = raw.strip()
    match = re.fullmatch(rf"(?:the\s+)?{_ORDINAL}\s+{noun}", text, re.I)
    if match:
        return _index(match.group("ordinal"))
    match = re.fullmatch(
        rf"(?:the\s+)?{noun}\s*(?:#\s*|number\s+)?(\d+|{_NUMBER_WORD})", text, re.I
    )
    if match:
        number = match.group(1).lower()
        return _NUMBER_WORDS[number] if number in _NUMBER_WORDS else int(number)
    match = re.fullmatch(
        rf"(?:the\s+)?{noun}\s+(?:(?:called|titled|named|labell?ed)\s+)?(.+)", text, re.I
    ) or re.fullmatch(rf"(?:the\s+)?(.+?)\s+{noun}", text, re.I)
    if not match:
        return None
    title = clean_phrase(match.group(1))
    return title if title and title.lower() not in _NOT_A_TITLE else None


_CHAPTER_REMOVE = (
    r"(?:remove|delete|drop|clear|erase|wipe|take\s+out|take\s+away|get\s+rid\s+of|lose|ditch|scrap)"
)
_CHAPTER_ADD = r"\b(?:add|create|insert|put|make|start)\s+(?:(?:a|another|new)\s+)*" + _SECTION
_CHAPTER_ADD_TITLE_FIRST = re.compile(
    rf"{_CHAPTER_ADD}\s+(?:titled|named|called|labell?ed)\s+(?P<title>.+?)\s+(?:at|from|@)\s+(?P<time>{TIME})"
    rf"(?:\s+for\s+(?P<hold>{SPAN}))?\s*$",
    re.I,
)
_CHAPTER_ADD_TIME_FIRST = re.compile(
    rf"{_CHAPTER_ADD}\s+(?:at\s+|from\s+|@\s*)?(?P<time>{TIME})"
    r"\s*(?:titled|named|called|labell?ed|with\s+(?:the\s+)?title|that\s+(?:says|reads)|saying"
    r"|:|-|—)\s*(?P<title>.+?)\s*$",
    re.I,
)
_CHAPTER_ADD_BARE_TITLE = re.compile(
    rf"{_CHAPTER_ADD}\s+(?P<title>.+?)\s+(?:at|@)\s+(?P<time>{TIME})"
    rf"(?:\s+for\s+(?P<hold>{SPAN}))?\s*$",
    re.I,
)
_CHAPTER_RENAME = (
    re.compile(r"(?:rename|retitle|relabel)\s+(?P<which>.+?)\s+(?:to|as)\s+(?P<title>.+)$", re.I),
    re.compile(
        r"change\s+(?:the\s+)?(?:title|name)\s+of\s+(?P<which>.+?)\s+to\s+(?P<title>.+)$", re.I
    ),
    re.compile(
        rf"(?:call|name|title)\s+(?P<which>(?:the\s+)?(?:{_ORDINAL}\s+{_PART}"
        rf"|{_SECTION}\s*#?\d+|\S+\s+{_SECTION}))\s+(?P<title>.+)$",
        re.I,
    ),
)
_CHAPTER_MOVE = re.compile(
    rf"(?:move|shift|drag|push|pull|slide|set)\s+(?P<which>.+?)\s+(?:to|at)\s+(?P<time>{TIME})$",
    re.I,
)
_SPOKEN_TIME = re.compile(rf"\b(at|to|for)\s+({_NUMBER_WORD})\s+(seconds?|minutes?)\b", re.I)


def _chapter_add(clause: str) -> Call | None:
    match = (
        _CHAPTER_ADD_TITLE_FIRST.search(clause)
        or _CHAPTER_ADD_TIME_FIRST.search(clause)
        or _CHAPTER_ADD_BARE_TITLE.search(clause)
    )
    if not match:
        return None
    title = match.group("title")
    hold = match.groupdict().get("hold")
    if hold is None:
        trailing = re.search(rf"\s+for\s+({SPAN})\s*$", title, re.I)
        if trailing:
            hold, title = trailing.group(1), title[: trailing.start()]
    clean_title = clean_phrase(title)
    if not clean_title:
        return None
    return _call(
        "add_chapter",
        time=round(max(0.0, parse_time(match.group("time"))), 3),
        title=clean_title[:60],
        durationSec=round(clamp(parse_time(hold), 1.0, 6.0) if hold else 2.6, 2),
    )


def _chapter_call(edl: ProjectEDL, clause: str) -> Call | None:
    """Chapter edits, read from the clause as typed so titles stay untouched."""
    if not re.search(
        rf"\b{_SECTION}s?\b|^(?:call|name|title)\s+the\s+\w+\s+part\b", scrub_quotes(clause), re.I
    ):
        return None
    text = _SPOKEN_TIME.sub(
        lambda m: f"{m.group(1)} {_NUMBER_WORDS[m.group(2).lower()]} {m.group(3)}", clause
    )

    for pattern in _CHAPTER_RENAME:
        match = pattern.match(text)
        if not match:
            continue
        which = _chapter_ref(match.group("which"), _PART)
        title = clean_phrase(match.group("title"))
        if which is not None and title:
            return _call("update_chapter", query_or_index=which, title=title[:60])

    match = re.match(rf"{_CHAPTER_REMOVE}\s+(?P<which>.+)$", text, re.I)
    if match or re.fullmatch(rf"(?:no|without(?:\s+any)?)\s+{_CHAPTER}s", text, re.I):
        which_text = match.group("which") if match else "all chapters"
        if re.fullmatch(
            rf"(?:(?:all|every|each)\s+(?:of\s+)?)?(?:the\s+|my\s+)?{_CHAPTER}s"
            rf"|(?:every|each)\s+{_CHAPTER}",
            which_text,
            re.I,
        ):
            return _call("clear_chapters")
        if re.fullmatch(rf"(?:the\s+|that\s+|this\s+)?{_CHAPTER}", which_text, re.I):
            # With several chapters there is no telling which one is meant.
            if len(edl.chapters) > 1:
                return None
            return _call("remove_chapter", query_or_index=None)
        named = re.search(r"\bsection\s+(?:called|titled|named)\b", which_text, re.I)
        which = _chapter_ref(which_text, _SECTION if named else _CHAPTER)
        if which is None:
            return None
        return _call("remove_chapter", query_or_index=None if which == -1 else which)

    added = _chapter_add(text)
    if added is not None:
        return added

    match = _CHAPTER_MOVE.match(text)
    if match:
        which = _chapter_ref(match.group("which"))
        if which is not None:
            return _call(
                "update_chapter", query_or_index=which, time=parse_time(match.group("time"))
            )
    return None


_OTHER_THAN_CUTS = re.compile(
    r"\b(?:zooms?|chapters?|captions?|subtitles?|shadow|padding|corners?|backdrop|background"
    r"|highlight|pauses?|filler)\b",
    re.I,
)
_CUT_THING = r"(?:cut|thing|bit|part|piece|section|one|edit|removal)"


def _restore_call(edl: ProjectEDL, clause: str) -> Call | None:
    text = scrub_quotes(clause)
    if not re.search(r"\b(?:restore|un-?cut|revert)\b", text, re.I):
        return None
    if _OTHER_THAN_CUTS.search(text) or re.search(r"\ball\s+cuts\b", text, re.I):
        return None
    address, rest = _address(text, _CUT_THING)
    if address:
        return _call("restore_cut", **address)
    match = re.search(rf"\b(?:at|around|near|from)\s+({TIME})", rest, re.I)
    if match:
        return _call("restore_cut", time=parse_time(match.group(1)))
    if re.search(
        r"\b(?:the|that|this|my)\s+cut\b|\b(?:restore|un-?cut|revert)\s+(?:it|that|this)\b"
        r"|\bwhat\s+(?:you|i|we)\s+(?:just\s+)?(?:removed|cut|took\s+out|deleted)\b",
        rest,
        re.I,
    ):
        return _call("restore_cut")
    return None


def _filler_call(edl: ProjectEDL, clause: str) -> Call | None:
    text = scrub_quotes(clause)
    if re.search(
        rf"\b(?:{_REMOVE}|clean\s+up)\b.*\bfiller\s+words?\b"
        r"|^(?:no|without)\s+filler\s+words?$",
        text,
        re.I,
    ):
        return _call("cut_fillers")
    return None


_CUT = r"\b(?:cut|trim|remove|delete|clip|snip|crop|shave)\b(?:\s+(?:out|off|away))?"
_STRETCH = (
    r"(?:\s+(?:everything|anything|all|it\s+all|the\s+(?:whole\s+)?(?:rest|remainder|end|ending"
    r"|tail|start|beginning|opening|intro|part|bit|section|segment|portion|stretch|chunk|piece"
    r"|stuff|video|footage|recording|clip)))?(?:\s+of\s+(?:the\s+)?(?:video|recording|clip|it))?"
)
_TO_END = r"(?:onwards?|on|forwards?|(?:to|until|till)\s+the\s+end)"
_CUT_SPANS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.I), kind)
    for pattern, kind in (
        (rf"{_CUT}\s+(?:the\s+)?(?:first|opening|initial|starting)\s+(?P<a>{SPAN})", "first"),
        (rf"{_CUT}\s+(?P<a>{SPAN})\s+(?:from|off|at|of)\s+the\s+(?:start|beginning|front|top|opening)", "first"),
        (rf"{_CUT}\s+(?:the\s+)?(?:last|final|closing|ending)\s+(?P<a>{SPAN})", "last"),
        (rf"{_CUT}\s+(?P<a>{SPAN})\s+(?:from|off|at|of)\s+the\s+(?:end|ending|back|tail)", "last"),
        (rf"{_CUT}{_STRETCH}\s+from\s+the\s+(?:start|beginning)\s+(?:to|until|till|up\s+to)\s+(?P<a>{TIME})", "before"),
        (rf"{_CUT}{_STRETCH}\s+from\s+(?P<a>{TIME})\s+{_TO_END}", "after"),
        (rf"{_CUT}{_STRETCH}\s+between\s+(?P<a>{TIME})\s+and\s+(?P<b>{TIME})", "range"),
        (rf"{_CUT}{_STRETCH}\s+(?:from\s+)?(?P<a>{TIME})\s*(?:to|until|till|through|-|–)\s*(?P<b>{TIME})", "range"),
        (rf"{_CUT}{_STRETCH}\s+(?:that\s+comes\s+|that's\s+)?(?:after|past|beyond|following)\s+(?P<a>{TIME})\s*$", "after"),
        (rf"{_CUT}{_STRETCH}\s+(?:that\s+comes\s+|that's\s+)?(?:before|up\s+to|until|up\s+until|prior\s+to)\s+(?P<a>{TIME})\s*$", "before"),
        (rf"^(?:make\s+{_VIDEO}\s+)?(?:start|begin)(?:\s+{_VIDEO})?\s+(?:at|from)\s+(?P<a>{TIME})$", "before"),
        (rf"^(?:make\s+{_VIDEO}\s+)?(?:end|stop|finish)(?:\s+{_VIDEO})?\s+(?:at|on|after)\s+(?P<a>{TIME})$", "after"),
        (rf"^(?:cut|chop|trim|remove)\s+{_VIDEO}\s+(?:off|short)\s+at\s+(?P<a>{TIME})$", "after"),
    )
)


def _cut_span_call(edl: ProjectEDL, clause: str) -> Call | None:
    """Cuts named by position: a range, the first or last stretch, before or after a time."""
    text = scrub_quotes(clause).strip()
    duration = edl.source.duration
    for pattern, kind in _CUT_SPANS:
        match = pattern.search(text)
        if not match:
            continue
        first = parse_time(match.group("a"))
        if kind == "range":
            start, end = first, parse_time(match.group("b"))
        elif kind == "first":
            start, end = 0.0, first
        elif kind == "last":
            start, end = max(0.0, duration - first), duration
        elif kind == "after":
            start, end = first, duration
        else:
            start, end = 0.0, first
        if kind == "range" and end <= start:
            return None
        return _call("cut_time_range", start=round(start, 3), end=round(end, 3))
    return None


def _luminance(color: str) -> float:
    digits = color.lstrip("#")
    red, green, blue = (int(digits[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _preset_brightness(preset: dict[str, Any]) -> float:
    colors = [preset["color"]] if "color" in preset else [stop[1] for stop in preset["stops"]]
    return sum(_luminance(color) for color in colors) / len(colors)


_BRIGHTNESS = {preset["id"]: _preset_brightness(preset) for preset in BACKDROP_PRESETS}
_COLOR_PRESETS: tuple[tuple[re.Pattern[str], Call], ...] = tuple(
    (re.compile(pattern, re.I), call)
    for pattern, call in (
        (r"\bblue\b", _call("set_backdrop", backdrop="ocean")),
        (r"\b(?:purple|violet)\b", _call("set_backdrop", backdrop="orchid")),
        (r"\borange\b", _call("set_backdrop", backdrop="sunset")),
        (r"\bpink\b", _call("set_backdrop", backdrop="peach")),
        (r"\b(?:teal|turquoise|aqua|cyan)\b", _call("set_backdrop", backdrop="lagoon")),
        (r"\bgr[ae]y\b", _call("set_backdrop", backdrop="steel")),
        (r"\bred\b", _call("set_backdrop_color", color="#7f1d1d")),
        (r"\byellow\b", _call("set_backdrop_color", color="#ca8a04")),
        (r"\bdark\b", _call("set_backdrop", backdrop="clean-dark")),
        (r"\b(?:light|bright|pale)\b", _call("set_backdrop", backdrop="mist")),
    )
)


CAPTION_BACKGROUND = re.compile(
    r"\bcaptions?(?:'s)?\s+(?:background|backdrop)\b"
    r"|\b(?:background|backdrop)\s+(?:of|behind|for|on|to|under)\s+(?:the\s+)?captions?\b",
    re.I,
)


def _backdrop_call(edl: ProjectEDL, clause: str) -> Call | None:
    """Backdrops named by shade or by a colour with no preset of that name."""
    text = scrub_quotes(clause)
    if not re.search(r"\b(?:backdrop|background|bg)\b", text, re.I) or "#" in text:
        return None
    if CAPTION_BACKGROUND.search(text):
        # "The caption background" is the box behind the caption text.
        return None
    style = edl.style
    brightness = _BRIGHTNESS.get(style.backdrop)
    if brightness is None and style.backdrop in ("custom-color", "custom-gradient"):
        brightness = _luminance(style.backdropColor)
    if re.search(r"\b(?:darker|darken|dimmer|less\s+bright)\b", text, re.I):
        already_dark = brightness is not None and brightness <= _BRIGHTNESS["clean-dark"]
        return _call("set_backdrop", backdrop="solid-black" if already_dark else "clean-dark")
    if re.search(r"\b(?:lighter|lighten|brighter|brighten|less\s+dark)\b", text, re.I):
        already_light = brightness is not None and brightness >= _BRIGHTNESS["mist"]
        return _call("set_backdrop", backdrop="solid-white" if already_light else "mist")
    for pattern, call in _COLOR_PRESETS:
        if pattern.search(text):
            return {"name": call["name"], "arguments": dict(call["arguments"])}
    return None


# --- Themes, accent and look ---------------------------------------------------

# The first name found wins, so the full names come before the loose words.
_THEME_NAMES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.I), theme_id)
    for pattern, theme_id in (
        (r"\bclean[\s-]*light\b", "clean-light"),
        (r"\bmidnight\b", "midnight"),
        (r"\bpaper\b", "paper"),
        (r"\bgraphite\b", "graphite"),
        (r"\baurora\b", "aurora"),
        (r"\bsunset\b", "sunset"),
        (r"\bocean\b", "ocean"),
        (r"\bterminal\b", "terminal"),
        (r"\bblueprint\b", "blueprint"),
        (r"\bmono(?:chrome)?\b|\bblack\s*(?:and|&|n)\s*white\b|\bhigh[\s-]contrast\b", "mono"),
        (r"\b(?:default|original|standard|normal|usual)\b", "midnight"),
        (r"\b(?:code|coding|coder|hacker|techy|tech)\b", "terminal"),
        (r"\b(?:cream|warm)\b", "paper"),
        (r"\b(?:clean|cleaner|minimal|simple|light|lighter|bright|white)\b", "clean-light"),
        (r"\b(?:dark|darker|black|gr[ae]y)\b", "graphite"),
    )
)
# A whole-video restyle asked for without the word "theme".
_THEME_WORDING: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.I), theme_id)
    for pattern, theme_id in (
        (
            rf"^(?:make|get|have)\s+{_VIDEO}\s+look\s+(?:a\s+(?:bit|little|lot)\s+|much\s+)?"
            r"(?:cleaner|clean|clean\s+and\s+(?:light|simple|minimal)"
            r"|(?:light|simple|minimal)\s+and\s+clean)$",
            "clean-light",
        ),
        (
            rf"^(?:(?:make|get|have)\s+{_VIDEO}\s+(?:look\s+)?|something\s+|go\s+)"
            r"dark\s+and\s+techy$",
            "terminal",
        ),
    )
)


def _theme_call(edl: ProjectEDL, clause: str) -> Call | None:
    """A named theme, or wording that asks for one."""
    text = scrub_quotes(clause).strip()
    if re.search(r"\bthemes?\b", text, re.I):
        for pattern, theme_id in _THEME_NAMES:
            if pattern.search(text):
                return _call("set_theme", theme=theme_id)
        return None
    for pattern, theme_id in _THEME_WORDING:
        if pattern.match(text):
            return _call("set_theme", theme=theme_id)
    return None


_ACCENT = re.compile(r"\b(?:accent|(?:brand|theme)\s+colou?r)\b", re.I)
# The spoken word in captions has an accent color of its own.
_CAPTION_ACCENT = re.compile(
    r"\b(?:captions?|spoken|word|words|text|box|highlight(?:ed|ing|s)?)\b", re.I
)
_ACCENT_CLEARED = re.compile(
    r"\b(?:remove|reset|clear|no|without|default|original)\b", re.I
)


def _accent_call(edl: ProjectEDL, clause: str) -> Call | None:
    """The accent color of the whole video."""
    text = scrub_quotes(clause)
    if not _ACCENT.search(text) or _CAPTION_ACCENT.search(text):
        return None
    color = COLOR_MENTION.search(text)
    if color:
        return _call("set_framing", accentColor=color_hex(color.group(0)))
    if _ACCENT_CLEARED.search(text):
        return _call("set_framing", accentColor="default")
    return None


_PICTURE = (
    r"(?:it|this|that|everything|the\s+(?:video|recording|picture|image|footage|screen|clip"
    r"|demo|whole\s+thing|colou?rs?|look|lighting))"
)
_LOOK_MAKE = rf"(?:(?:make|turn|get|have)\s+{_PICTURE}\s+(?:look\s+|feel\s+)?)?"
_LOOK_AMOUNT = (
    r"(?P<amount>(?:(?:a\s+)?(?:little|bit|tad|touch|smidge)(?:\s+bit)?\s+(?:of\s+)?"
    r"|slightly\s+|somewhat\s+|a\s+lot\s+(?:of\s+)?|lots\s+(?:of\s+)?|much\s+|way\s+"
    r"|far\s+|even\s+)*)"
)
_LOOK_NOUN = (
    r"(?:look|lighting|colou?r\s+grad(?:e|ing)|grad(?:e|ing)|filters?|tone|tint"
    r"|picture\s+(?:settings|adjustments))"
)
_LOOK_VALUE = r"(?P<field>contrast|saturation|brightness|warmth)"
_BLACK_AND_WHITE = (
    r"(?:black\s*(?:and|&|n)\s*white|b\s*&\s*w|gr[ae]y[\s-]?scale|monochrome)"
)
_VIGNETTE = r"vignett(?:e|ing)"

# Each pattern is a whole clause, so "use a darker shade of green" is not a look.
_LOOK_SHIFTS: tuple[tuple[re.Pattern[str], str, int], ...] = tuple(
    (re.compile(pattern, re.I), field, sign)
    for pattern, field, sign in (
        (rf"^{_LOOK_MAKE}{_LOOK_AMOUNT}warmer$", "warmth", 1),
        (rf"^{_LOOK_MAKE}{_LOOK_AMOUNT}(?:cooler|colder)$", "warmth", -1),
        (rf"^{_LOOK_MAKE}{_LOOK_AMOUNT}(?:brighter|lighter)$", "brightness", 1),
        (rf"^{_LOOK_MAKE}{_LOOK_AMOUNT}(?:darker|dimmer)$", "brightness", -1),
        (
            rf"^{_LOOK_MAKE}{_LOOK_AMOUNT}more\s+(?:saturated|colou?rful|vibrant|vivid)$",
            "saturation",
            1,
        ),
        (
            rf"^{_LOOK_MAKE}{_LOOK_AMOUNT}(?:less\s+(?:saturated|colou?rful|vibrant|vivid)"
            r"|more\s+muted)$",
            "saturation",
            -1,
        ),
        (rf"^{_LOOK_MAKE}{_LOOK_AMOUNT}(?:more\s+contrasty|contrastier)$", "contrast", 1),
        (rf"^{_LOOK_MAKE}{_LOOK_AMOUNT}(?:less\s+contrasty|flatter)$", "contrast", -1),
    )
)
_LOOK_MORE = re.compile(
    rf"^(?:(?:add|give\s+it|use|with)\s+)?{_LOOK_AMOUNT}(?:more|extra|higher|added)\s+"
    rf"(?:of\s+)?(?:the\s+)?{_LOOK_VALUE}$"
    rf"|^(?:increase|raise|boost|bump\s+up|turn\s+up)\s+(?:the\s+)?(?P<field2>contrast"
    r"|saturation|brightness|warmth)(?P<amount2>\s+(?:a\s+(?:little|bit|lot|touch)|slightly))?$",
    re.I,
)
_LOOK_LESS = re.compile(
    rf"^(?:(?:use|with)\s+)?{_LOOK_AMOUNT}(?:less|lower)\s+(?:of\s+)?(?:the\s+)?{_LOOK_VALUE}$"
    rf"|^(?:reduce|decrease|lower|turn\s+down|tone\s+down)\s+(?:the\s+)?(?P<field2>contrast"
    r"|saturation|brightness|warmth)(?P<amount2>\s+(?:a\s+(?:little|bit|lot|touch)|slightly))?$",
    re.I,
)
_LOOK_RESET = re.compile(
    rf"^(?:reset|clear|remove|restore|turn\s+off|no)\s+(?:the\s+|all\s+(?:the\s+)?)?"
    rf"(?:{_LOOK_NOUN}|picture)$"
    r"|^(?:reset|restore)\s+(?:the\s+)?colou?rs?$"
    r"|^(?:(?:go\s+)?back\s+to\s+)?(?:the\s+)?(?:natural|original|normal)\s+"
    r"(?:look|lighting|colou?rs?|picture)$",
    re.I,
)
_LOOK_BLACK_AND_WHITE = re.compile(
    rf"^{_LOOK_MAKE}(?:(?:in|to|into|go|use)\s+)?{_BLACK_AND_WHITE}"
    rf"(?:\s+(?:{_LOOK_NOUN}|video|picture))?$"
    r"|^(?:remove|take\s+away)\s+(?:all\s+)?(?:the\s+)?colou?rs?$|^desaturate(?:\s+it)?$",
    re.I,
)
_LOOK_NAMED = re.compile(
    r"^(?:(?:use|apply|try|switch\s+to|go\s+with|give\s+it|set)\s+)?(?:(?:a|an|the)\s+)?"
    rf"(?P<name>natural|vivid|soft|warm|cool)\s+{_LOOK_NOUN}$",
    re.I,
)
_VIGNETTE_OFF = re.compile(
    rf"^(?:remove|no|without|turn\s+off|hide)\s+(?:the\s+|a\s+|any\s+)?{_VIGNETTE}$"
    rf"|^{_VIGNETTE}\s+off$",
    re.I,
)
_VIGNETTE_MORE = re.compile(
    rf"^{_LOOK_AMOUNT}(?:more|stronger|heavier|darker)\s+(?:of\s+)?(?:(?:a|the)\s+)?{_VIGNETTE}$",
    re.I,
)
_VIGNETTE_LESS = re.compile(
    rf"^{_LOOK_AMOUNT}(?:less|weaker|lighter|softer|subtler)\s+(?:of\s+)?(?:(?:a|the)\s+)?"
    rf"{_VIGNETTE}$",
    re.I,
)
_VIGNETTE_ON = re.compile(
    r"^(?:(?:add|use|apply|give\s+it|with|put\s+on)\s+)?(?:(?:a|an|the|some)\s+)?"
    rf"(?P<weight>(?:subtle|slight|light|soft|strong|heavy|dark)\s+)?{_VIGNETTE}$"
    r"|^darken\s+the\s+(?:edges|corners)$",
    re.I,
)
_VIGNETTE_WEIGHTS = {"subtle": 0.2, "slight": 0.2, "light": 0.2, "soft": 0.2}
_VIGNETTE_AMOUNT = 0.4
_VIGNETTE_HEAVY = 0.7


def _look_step(amount: str | None) -> float:
    """Size of a worded nudge: "a bit" is half a step and "a lot" is two."""
    words = (amount or "").lower()
    if re.search(r"\b(?:lot|lots|much|way|far)\b", words):
        return LOOK_STEP * 2
    if re.search(r"\b(?:little|bit|tad|touch|smidge|slightly|somewhat)\b", words):
        return LOOK_STEP / 2
    return LOOK_STEP


def _look_call(edl: ProjectEDL, clause: str) -> Call | None:
    """Picture adjustments in plain words: "warmer", "a bit more contrast".

    A nudge is turned into the value it lands on, so saying "warmer" twice
    is two different calls and both apply.
    """
    look = edl.style.look

    def _nudge(field: str, by: float) -> Call:
        low = 0.0 if field == "vignette" else -1.0
        return _call("set_look", **{field: round(clamp(getattr(look, field) + by, low, 1.0), 2)})

    text = re.sub(r"[.!]+$", "", scrub_quotes(clause).strip())
    if _LOOK_RESET.match(text):
        return _call("set_look", reset=True)
    if _LOOK_BLACK_AND_WHITE.match(text):
        return _call("set_look", preset="black-and-white")
    match = _LOOK_NAMED.match(text)
    if match:
        return _call("set_look", preset=match.group("name").lower())
    for pattern, field, sign in _LOOK_SHIFTS:
        match = pattern.match(text)
        if match:
            return _nudge(field, sign * _look_step(match.group("amount")))
    for pattern, sign in ((_LOOK_MORE, 1), (_LOOK_LESS, -1)):
        match = pattern.match(text)
        if match:
            field = (match.group("field") or match.group("field2")).lower()
            amount = match.group("amount") or match.group("amount2")
            return _nudge(field, sign * _look_step(amount))
    if _VIGNETTE_OFF.match(text):
        return _call("set_look", vignette=0)
    for pattern, sign in ((_VIGNETTE_MORE, 1), (_VIGNETTE_LESS, -1)):
        match = pattern.match(text)
        if match:
            return _nudge("vignette", sign * _look_step(match.group("amount")))
    match = _VIGNETTE_ON.match(text)
    if match:
        weight = (match.group("weight") or "").strip().lower()
        if weight:
            return _call("set_look", vignette=_VIGNETTE_WEIGHTS.get(weight, _VIGNETTE_HEAVY))
        if look.vignette > 0:
            # A second "add a vignette" makes the one that is there stronger.
            return _nudge("vignette", LOOK_STEP)
        return _call("set_look", vignette=_VIGNETTE_AMOUNT)
    return None


# --- Narration -----------------------------------------------------------------

_NARRATION = (
    r"(?:script|narration|narrator|voice[\s-]?over|commentary|wording"
    r"|what\s+(?:i|we|it|the\s+narrator)\s+(?:say|says|said|am\s+saying|is\s+saying)"
    r"|what(?:'s|\s+is)\s+(?:said|being\s+said))"
)
_SPOKEN_LINE = r"(?:line|sentence)"
# Text on screen has its own tools, and loudness is not wording.
_NOT_NARRATION = re.compile(
    r"\b(?:chapters?|titles?|headings?|captions?|subtitles?|zooms?|backdrop|background"
    r"|loud|louder|quiet|quieter|volume|mute|muted)\b",
    re.I,
)
_MASKED = "\x00(?:\\d+)\x00"
_SAYS = r"(?:(?:i|we|it|the\s+narrator)\s+(?:say|says|said))"
_INTO = r"(?:to\s+say|so\s+it\s+says|to|with|for|into|by|say|read)"
_REPLACE = r"(?:change|replace|swap|switch|turn|correct|fix|make|update|edit|set|rewrite|reword)"
_LINE_AT = (
    rf"(?:what\s+{_SAYS}|what(?:'s|\s+is)\s+said"
    rf"|the\s+(?:{_SPOKEN_LINE}|words?|narration|script|voice[\s-]?over|wording|commentary))"
)
_WHICH_LINE = (
    r"(?:(?P<ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth"
    r"|last|final|opening|intro|closing|outro|ending|\d+(?:st|nd|rd|th))"
    rf"\s+(?:narration\s+|script\s+)?{_SPOKEN_LINE}|{_SPOKEN_LINE}\s+(?:#\s*|number\s+)?(?P<number>\d+))"
)
_LINE_ORDINALS = {"opening": 1, "intro": 1, "closing": -1, "outro": -1, "ending": -1}

# "change "a" to "b"" could be about anything, so both sides must be quoted.
_QUOTED_SWAPS = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        rf"^{_REPLACE}\s+(?:(?:the\s+)?(?:words?|phrase|part|bit|{_SPOKEN_LINE})\s+)?"
        rf"(?:(?:where|when|every\s*time|each\s+time|everywhere|wherever)\s+{_SAYS}\s+)?"
        rf"(?P<old>{_MASKED})\s+{_INTO}\s+(?P<new>{_MASKED})"
        rf"(?:\s+(?:in|throughout)\s+the\s+{_NARRATION})?$",
        rf"^(?P<old>{_MASKED})\s+should\s+(?:be|say|read|become)\s+(?P<new>{_MASKED})$",
    )
)
_SPOKEN_SWAPS = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        r"^(?:say|have\s+(?:it|me|the\s+narrator)\s+say)\s+(?P<new>.+?)\s+"
        r"(?:instead\s+of|rather\s+than|in\s+place\s+of)\s+(?P<old>.+)$",
        r"^instead\s+of\s+(?:saying\s+)?(?P<old>.+?)\s+say\s+(?P<new>.+)$",
        rf"^{_REPLACE}\s+(?:where|when|every\s*time|each\s+time|everywhere|wherever)\s+{_SAYS}\s+"
        rf"(?P<old>.+?)\s+{_INTO}\s+(?P<new>.+)$",
    )
)
_LINE_AT_TIME = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        rf"^(?:at|around|from)\s+(?P<time>{TIME})\s+"
        rf"(?:(?:i|we|it|the\s+narrator)\s+should\s+)?says?\s+(?P<new>.+)$",
        rf"^say\s+(?P<new>{_MASKED})\s+(?:at|around|from)\s+(?P<time>{TIME})$",
        rf"^{_REPLACE}\s+{_LINE_AT}\s+(?:at|around|near)\s+(?P<time>{TIME})\s+{_INTO}\s+(?P<new>.+)$",
    )
)
_LINE_BY_NUMBER = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        rf"^{_REPLACE}\s+(?:the\s+)?{_WHICH_LINE}(?:\s+(?:of|in)\s+the\s+{_NARRATION})?"
        rf"\s+{_INTO}\s+(?P<new>.+)$",
        rf"^(?:the\s+)?{_WHICH_LINE}\s+should\s+(?:be|say|read)\s+(?P<new>.+)$",
    )
)

_REWORD = r"(?:re-?write|re-?word|re-?phrase|paraphrase|translate|proof-?read)"
_IMPROVE = (
    r"(?:improve|polish|fix|clean\s+up|tidy(?:\s+up)?|tighten(?:\s+up)?|simplify|shorten|refine"
    r"|rework|redo|update|edit|change|correct|freshen(?:\s+up)?|smooth(?:\s+out)?|sharpen)"
)
_NEW_WORDING = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        rf"^{_REWORD}\b",
        rf"^{_IMPROVE}\b.*\b(?:{_NARRATION}|{_SPOKEN_LINE})\b",
        r"^(?:fix|correct|check|clean\s+up|sort\s+out)\b.*"
        r"\b(?:typos?|grammar|spelling|misspell\w*|mispronounc\w*)\b",
        rf"^(?:make|have|get)\s+(?:the\s+|my\s+)?(?:\w+\s+)?(?:{_NARRATION}|{_SPOKEN_LINE})\b",
        r"^(?:make|have)\s+(?:it|this|that|everything|the\s+(?:video|demo))\s+(?:sound|read)\b",
        rf"\b{_NARRATION}\s+(?:is|are|was|were|sounds?|feels?|reads?|seems?)\b",
    )
)
_SAME_REQUEST = re.compile(
    r"^(?:(?:fix|improve|rewrite|redo|change|sort|clean|tidy|polish)\s+(?:it|that|this|them)"
    r"(?:\s+(?:up|out))?|make\s+(?:it|that|them)\s+(?:better|good|nicer|right)"
    r"|do\s+(?:it|that)\s+(?:again|over|better))$",
    re.I,
)


def _mask_quotes(text: str) -> tuple[str, list[str]]:
    """Swap each quoted span for a marker and return the spans as typed."""
    found = sorted(
        (match for pattern in QUOTED_SPANS for match in pattern.finditer(text)),
        key=lambda match: match.start(),
    )
    spans: list[str] = []
    masked = ""
    position = 0
    for match in found:
        if match.start() < position:
            continue
        masked += f"{text[position:match.start()]}\x00{len(spans)}\x00"
        spans.append(match.group(0)[1:-1].strip())
        position = match.end()
    return masked + text[position:], spans


def _wording(raw: str, spans: list[str]) -> str:
    """The user's own words for a line, without the quote marks around them."""
    text = raw.strip()
    whole = re.fullmatch("\x00(\\d+)\x00", text)
    if whole:
        return spans[int(whole.group(1))]
    for idx, span in enumerate(spans):
        text = text.replace(f"\x00{idx}\x00", f'"{span}"')
    return text


def _line_at(edl: ProjectEDL, time: float, text: str) -> dict[str, Any]:
    """The line heard at a time, or a new stretch there when nothing is said."""
    lines = narration_lines(edl)
    position = _covering([(line.start, line.end) for line in lines], time)
    if position is not None:
        return {"line": position + 1, "text": text}
    duration = edl.source.duration
    end = min(duration, time + len(text.split()) / NARRATION_WORDS_PER_SEC + 0.35)
    later = [line.start for line in lines if line.start > time]
    if later:
        end = min(end, max(time + 0.3, min(later) - 0.12))
    return {"start": round(time, 3), "end": round(end, 3), "text": text}


def narration_call(edl: ProjectEDL, clause: str) -> Call | None:
    """Read a change to the narration that comes with its new wording.

    Covers a spoken phrase swapped for another and a line picked by its time
    or its number. The new words go to the tool as the user typed them.
    """
    masked, spans = _mask_quotes(strip_lead_in(clause))
    if _NOT_NARRATION.search(masked):
        return None
    for pattern in (*_QUOTED_SWAPS, *_SPOKEN_SWAPS):
        match = pattern.match(masked)
        if match:
            old = clean_phrase(_wording(match.group("old"), spans))
            new = _wording(match.group("new"), spans)
            if old and new:
                return _call("rewrite_narration", find=old, replace=new)
    for pattern in _LINE_AT_TIME:
        match = pattern.match(masked)
        if match:
            new = _wording(match.group("new"), spans)
            if new:
                line = _line_at(edl, parse_time(match.group("time")), new)
                return _call("rewrite_narration", lines=[line])
    for pattern in _LINE_BY_NUMBER:
        match = pattern.match(masked)
        if match:
            new = _wording(match.group("new"), spans)
            ordinal = (match.group("ordinal") or "").lower()
            number = (
                int(match.group("number"))
                if match.group("number")
                else _LINE_ORDINALS.get(ordinal) or _index(ordinal)
            )
            if new:
                return _call("rewrite_narration", lines=[{"line": number, "text": new}])
    return None


def wants_new_wording(edl: ProjectEDL, clause: str) -> bool:
    """True when a clause asks for new narration without giving the words.

    "Rewrite the script" and "make it sound friendlier" need someone to write
    the new lines, which the local reader cannot do.
    """
    masked, _spans = _mask_quotes(strip_lead_in(clause))
    if _NOT_NARRATION.search(masked) or narration_call(edl, clause) is not None:
        return False
    return any(pattern.search(masked) for pattern in _NEW_WORDING)


def repeats_request(clause: str) -> bool:
    """True for a tail like "fix it" that restates the clause before it."""
    return bool(_SAME_REQUEST.match(strip_lead_in(clause)))


def specific_call(edl: ProjectEDL, clause: str) -> Call | None:
    """Read a clause already passed through ``everyday`` with the specific handlers."""
    for handler in (
        _zoom_call,
        _restore_call,
        _filler_call,
        _cut_span_call,
        _accent_call,
        _theme_call,
        _look_call,
        _backdrop_call,
    ):
        call = handler(edl, clause)
        if call is not None:
            return call
    return None


def chapter_call(edl: ProjectEDL, clause: str) -> Call | None:
    """Read a chapter edit from a clause as typed, before ``everyday`` touches it."""
    return _chapter_call(edl, strip_lead_in(clause))
