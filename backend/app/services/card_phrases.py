"""Everyday wording for title cards, read without a model.

``card_call`` turns one clause into a title card tool call, or returns None
so the other readers get their turn. "Card" and "title card" always mean a
title card. Looser words such as "the intro" only do once the project has
cards, because they also describe footage and narration.
"""

from __future__ import annotations

import re
from typing import Any

from ..models import ProjectEDL
from .color_names import COLOR_WORD
from .director_phrases import (
    _LEAD_IN,
    _ORDINAL,
    _ORDINAL_INDEX,
    SPAN,
    TIME,
    parse_time,
)

Call = dict[str, Any]

_A = r"(?:(?:a|an|another|new|the|one\s+more)\s+)*"
_INTRO = r"(?:intro(?:duction)?|opening)"
_END = r"(?:end(?:ing)?|closing|outro|final)"
_CARD = r"(?:title\s+)?card"
_SAYS = (
    r"(?:that\s+(?:says|reads)|which\s+(?:says|reads)|saying|reading"
    r"|with\s+(?:the\s+)?(?:text|words|title|line)|:)"
)
_NAMED = r"(?:titled|called)"
_AT = rf"(?:\s+(?:at|from|@)\s*(?P<time>{TIME}))?"
_NAME = (
    r"(?:(?:our|my|the|its)\s+)?(?:(?:product|brand|company|app|project)(?:'s)?\s+)?"
    r"(?:name|logo|wordmark|brand(?:\s+name)?)"
)
_FILM = r"(?:(?:it|this|the\s+(?:video|demo|film|clip))\s+)?"
_OPEN = r"(?:open|start|begin|kick\s+off|lead)"
_CLOSE = r"(?:end|finish|close|wrap\s+up|sign\s+off)"
_SET = r"(?:change|set|update|edit|rewrite|reword)"
_REMOVE = (
    r"(?:remove|delete|drop|clear|erase|wipe|take\s+out|take\s+away|get\s+rid\s+of"
    r"|lose|ditch|scrap)"
)
_COPY = r"(?:text|words|wording|copy|line|lines)"

_ADD_CARD = re.compile(
    rf"^(?:add|create|insert|make|show|put|give\s+(?:me|it|us))\s+{_A}"
    rf"(?:(?P<intro>{_INTRO})|(?P<end>{_END})|(?P<section>section))?\s*"
    rf"{_CARD}{_AT}\s*(?:{_SAYS}|{_NAMED})\s*(?P<text>.+)$",
    re.I | re.S,
)
_ADD_CARD_NAME = re.compile(
    rf"^(?:add|create|insert|make|show|put)\s+{_A}(?:(?:{_END}|{_INTRO})\s+)?{_CARD}\s+"
    rf"(?:with|showing|for)\s+{_NAME}\s*[:,]?\s*(?P<mark>.+)$",
    re.I | re.S,
)
# "Put a title at 0:08 that says Setup" has always added a chapter, so a bare
# "title" is a card only with these verbs.
_ADD_TITLE = re.compile(
    rf"^(?:add|create|insert|show)\s+{_A}"
    rf"(?:(?P<intro>{_INTRO})\s+|(?P<end>{_END})\s+)?title{_AT}\s*{_SAYS}\s*(?P<text>.+)$",
    re.I | re.S,
)
_OPEN_WITH = re.compile(
    rf"^{_OPEN}\s+{_FILM}(?:with|on)\s+{_A}(?:(?:{_INTRO}|title)\s+)?"
    rf"(?:{_CARD}|title|words|text|line)\s*(?:{_SAYS}|{_NAMED})?\s*(?P<text>.+)$",
    re.I | re.S,
)
_CLOSE_WITH_NAME = re.compile(
    rf"^{_CLOSE}\s+{_FILM}(?:with|on)\s+{_NAME}\s*[:,]?\s*(?P<mark>.+)$", re.I | re.S
)
_CLOSE_WITH = re.compile(
    rf"^{_CLOSE}\s+{_FILM}(?:with|on)\s+{_A}(?:{_END}\s+)?"
    rf"(?:{_CARD}|title|words|text|line)\s*(?:{_SAYS}|{_NAMED})?\s*(?P<text>.+)$",
    re.I | re.S,
)
_EDIT_TEXT = (
    re.compile(
        rf"^(?:{_SET}|make)\s+(?P<which>.+?)(?:'s)?\s+{_COPY}\s+(?:to(?:\s+say)?|say|read)\s+"
        r"(?P<text>.+)$",
        re.I | re.S,
    ),
    re.compile(
        rf"^{_SET}\s+(?:the\s+)?{_COPY}\s+(?:of|on|in)\s+(?P<which>.+?)\s+to(?:\s+say)?\s+"
        r"(?P<text>.+)$",
        re.I | re.S,
    ),
    re.compile(r"^(?:make|have)\s+(?P<which>.+?)\s+(?:say|read)\s+(?P<text>.+)$", re.I | re.S),
)

# The splitter keeps these whole, so a card's words may hold "and" or a full
# stop. The words run to the end, or to ";" or "then". Quoted words are kept
# whole already.
_STOP = r"(?=\s*;|\s*,?\s+(?:and\s+)?then\s+|\s*$)"
_FREE = rf"\s*(?![\s\x00])[^;\n]+?{_STOP}"
_BRIDGE = r"[^;,\n]{0,24}?"
CARD_SPANS = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        rf"\b(?:add|create|insert|make|show|put|give\s+(?:me|it|us))\s+(?:[\w-]+\s+){{0,4}}?"
        rf"(?:card|title)\b{_BRIDGE}(?:{_SAYS}|{_NAMED}|\b{_NAME}){_FREE}",
        rf"\b(?:{_OPEN}|{_CLOSE})\s+{_FILM}(?:with|on)\s+(?:[\w']+\s+){{0,3}}?"
        rf"(?:card|title|name|logo|wordmark|brand|words|text|line)\b{_FREE}",
        rf"\b{_SET}\s+(?:the\s+)?(?:{_INTRO}|{_END}|title|last|first|second|third)\s+"
        rf"(?:{_CARD}(?:'s)?\s+)?{_COPY}\s+to(?:\s+say)?{_FREE}",
        rf"\b{_SET}\s+(?:the\s+)?{_COPY}\s+(?:of|on|in)\s+[^;,\n]{{0,30}}?card\s+to(?:\s+say)?{_FREE}",
        rf"\b(?:make|have)\s+[^;,\n]{{0,30}}?card\s+(?:say|read){_FREE}",
    )
)

_GROUND_WORDS = {
    "dark": "dark", "black": "dark", "light": "light", "white": "light",
    "blurred": "blur", "blurry": "blur", "blur": "blur", "frosted": "blur",
    "automatic": "auto", "auto": "auto",
}
_GROUND = "|".join(_GROUND_WORDS)
_BACKGROUND = r"(?:background|backdrop|ground|bg)"
_ANIMATION_WORDS = (
    (r"typed|typing|typewriter|type(?:d)?[- ]out|type", "type"),
    (r"word[- ]by[- ]word|words?", "words"),
    (r"ris(?:e|ing)|slide(?:[- ]up)?", "rise"),
    (r"fad(?:e|ing)(?:[- ]in)?", "fade"),
)
_ANIMATION = "|".join(pattern for pattern, _name in _ANIMATION_WORDS)
_EFFECT = r"(?:animation|effect|reveal|entrance)"
_DEGREE = r"(?:(?P<little>a\s+(?:bit|little|touch))|(?P<lot>a\s+lot|much|way))"


def _trim(clause: str) -> str:
    """The clause without its polite opener or sign-off, keeping its punctuation."""
    text = clause.replace("’", "'").replace("‘", "'").strip()
    text = _LEAD_IN.sub("", text, count=1)
    return re.sub(
        r"(?:[\s,]+(?:please|pls|thanks|thank\s+you))+[\s.!]*$", "", text, flags=re.I
    ).strip()


def _call(name: str, **arguments: Any) -> Call:
    return {"name": name, "arguments": arguments}


def _words(raw: str) -> tuple[str, dict[str, Any]]:
    """Card text as typed, with a trailing "at 0:14" or "for 3 seconds" split off."""
    text = raw.strip()
    extra: dict[str, Any] = {}
    for _ in range(2):
        hold = re.search(rf"\s+for\s+(?P<len>{SPAN})\s*$", text, re.I)
        if hold and "duration" not in extra:
            extra["duration"] = parse_time(hold.group("len"))
            text = text[: hold.start()]
            continue
        moment = re.search(rf"\s+(?:at|from|@)\s*(?P<time>{SPAN})\s*$", text, re.I)
        if moment and "time" not in extra:
            extra["time"] = parse_time(moment.group("time"))
            text = text[: moment.start()]
    text = text.strip()
    for opener, closer in (('"', '"'), ("“", "”"), ("'", "'")):
        if len(text) >= 2 and text.startswith(opener) and text.endswith(closer):
            return text[1:-1].strip(), extra
    return text, extra


def _ref(edl: ProjectEDL, phrase: str) -> tuple[dict[str, Any] | None, bool]:
    """Which card a phrase points at, and whether it names cards outright."""
    text = " ".join(phrase.lower().split()).strip(" .!?")
    text = re.sub(r"^(?:the|my|that|this|those|these|our)\s+", "", text)
    if re.fullmatch(
        r"(?:(?:all|every|each|both)\s+(?:of\s+)?(?:the\s+|my\s+)?)?(?:title\s+)?cards"
        r"|(?:every|each)\s+(?:title\s+)?card|(?:all\s+(?:of\s+)?(?:the\s+|my\s+)?)?titles",
        text,
    ):
        return {"all": True}, True
    match = re.fullmatch(
        rf"(?P<role>{_INTRO}|{_END}|last)(?P<noun>\s+{_CARD}|\s+title)?", text
    )
    if match:
        role = match.group("role")
        which: Any = -1 if role == "last" else "intro" if re.fullmatch(_INTRO, role) else "end"
        return {"card": which}, "card" in (match.group("noun") or "")
    match = re.fullmatch(rf"{_ORDINAL}\s+(?P<noun>{_CARD}|title)", text)
    if match:
        word = match.group("ordinal")
        index = _ORDINAL_INDEX.get(word) or int(re.match(r"\d+", word).group(0))  # type: ignore[union-attr]
        return {"card": index}, "card" in match.group("noun")
    match = re.fullmatch(rf"{_CARD}\s*(?:#\s*|number\s+)?(\d+)", text)
    if match:
        return {"card": int(match.group(1))}, True
    if re.fullmatch(rf"section\s+{_CARD}", text):
        return {"card": "section"}, True
    if re.fullmatch(_CARD, text):
        return {}, True
    if text == "title":
        return {"card": "intro"}, False
    match = re.fullmatch(rf"{_CARD}\s+(?:that\s+says|saying|with)\s+(?P<says>.+)", text)
    if match:
        return {"card": match.group("says").strip("\"'“”")}, True
    return None, False


def _target(edl: ProjectEDL, phrase: str) -> dict[str, Any] | None:
    """The card a phrase names, or None when it is not about cards here."""
    ref, named = _ref(edl, phrase)
    if ref is None or (not named and not edl.cards):
        return None
    return ref


def _add(edl: ProjectEDL, text: str) -> Call | None:
    for pattern in (_ADD_CARD_NAME, _CLOSE_WITH_NAME):
        match = pattern.match(text)
        if match:
            mark, extra = _words(match.group("mark"))
            if mark:
                extra.pop("time", None)
                return _call("add_title_card", kind="end", wordmark=mark, **extra)
    for pattern, fixed in (
        (_ADD_CARD, None),
        (_ADD_TITLE, None),
        (_OPEN_WITH, "title"),
        (_CLOSE_WITH, "end"),
    ):
        match = pattern.match(text)
        if not match:
            continue
        words, extra = _words(match.group("text"))
        if not words or words.lower() in {"card", "cards", "title", "title card"}:
            return None
        groups = match.groupdict()
        if groups.get("time"):
            extra["time"] = parse_time(groups["time"])
        kind = fixed
        if kind is None:
            if groups.get("end"):
                kind = "end"
            elif groups.get("section") or (extra.get("time", 0.0) > 0.5 and not groups.get("intro")):
                kind = "section"
            else:
                kind = "title"
        if fixed is not None:
            extra.pop("time", None)
        return _call("add_title_card", text=words, kind=kind, **extra)
    return None


def _edit_text(edl: ProjectEDL, text: str) -> Call | None:
    for pattern in _EDIT_TEXT:
        match = pattern.match(text)
        if not match:
            continue
        ref = _target(edl, match.group("which"))
        if ref is None or ref.get("all"):
            continue
        words, _extra = _words(match.group("text"))
        if words:
            return _call("update_title_card", **ref, text=words)
    return None


def _remove(edl: ProjectEDL, bare: str) -> Call | None:
    if re.fullmatch(r"(?:no|without(?:\s+any)?)\s+(?:title\s+)?cards", bare, re.I):
        return _call("remove_title_card", all=True)
    match = re.match(rf"^{_REMOVE}\s+(?P<which>.+)$", bare, re.I)
    if not match:
        return None
    # "Remove the intro" can mean the footage, so a removal has to say "card".
    ref, named = _ref(edl, match.group("which"))
    return _call("remove_title_card", **ref) if ref is not None and named else None


def _animation(word: str) -> str:
    for pattern, name in _ANIMATION_WORDS:
        if re.fullmatch(pattern, word, re.I):
            return name
    return "words"


def _restyle(edl: ProjectEDL, bare: str) -> Call | None:
    def update(which: str | None, **changes: Any) -> Call | None:
        ref = _target(edl, which) if which else ({"all": True} if edl.cards else None)
        return None if ref is None else _call("update_title_card", **ref, **changes)

    match = re.match(
        rf"^(?:make|set|have|keep|hold|show)\s+(?P<which>.+?)\s+"
        rf"(?:(?:last|run|stay(?:\s+(?:up|on\s+screen|on))?|show)\s+)?(?:for\s+|to\s+)?"
        rf"(?P<len>{SPAN})(?:\s+long)?$",
        bare,
        re.I,
    )
    if match:
        return update(match.group("which"), duration=parse_time(match.group("len")))

    match = re.match(
        rf"^(?:make|have|let|keep)\s+(?P<which>.+?)\s+"
        rf"(?:(?:stay|last|run|linger|hold|show)(?:\s+(?:up|on\s+screen|around|on))?\s+)?"
        rf"(?:for\s+)?(?:{_DEGREE}\s+)?(?P<dir>longer|shorter|briefer|quicker)$",
        bare,
        re.I,
    )
    if match:
        step = 0.5 if match.group("little") else 2.0 if match.group("lot") else 1.0
        if match.group("dir").lower() != "longer":
            step = -step
        return update(match.group("which"), longerBy=step)

    match = re.match(
        rf"^(?:use|set|apply|try|switch\s+to|change\s+to)\s+{_A}(?P<anim>{_ANIMATION})\s+"
        rf"(?:in\s+)?{_EFFECT}(?:\s+(?:on|for|to)\s+(?P<which>.+))?$",
        bare,
        re.I,
    ) or re.match(
        rf"^give\s+(?P<which>.+?)\s+{_A}(?P<anim>{_ANIMATION})\s+(?:in\s+)?{_EFFECT}$",
        bare,
        re.I,
    )
    if match:
        return update(match.group("which"), animation=_animation(match.group("anim")))

    match = re.match(
        rf"^(?:put|set|show|make|give|change|switch)\s+(?P<which>.+?)\s+"
        rf"(?:on|to|onto|over|with|have)\s+{_A}(?P<ground>{_GROUND})(?:\s+{_BACKGROUND})?$",
        bare,
        re.I,
    ) or re.match(
        rf"^(?:use|set|give|make|put)\s+{_A}(?P<ground>{_GROUND})\s+{_BACKGROUND}\s+"
        r"(?:on|for|behind|under)\s+(?P<which>.+)$",
        bare,
        re.I,
    )
    if match:
        return update(
            match.group("which"), ground=_GROUND_WORDS[match.group("ground").lower()]
        )

    match = re.match(
        rf"^(?:make|set|change|use)\s+(?P<which>.+?)(?:'s|')?\s+accent(?:\s+colou?r)?\s+"
        rf"(?:to\s+)?(?P<color>{COLOR_WORD}|#[0-9a-f]{{3,6}})$",
        bare,
        re.I,
    ) or re.match(
        rf"^(?:use|set|give)\s+{_A}(?P<color>{COLOR_WORD}|#[0-9a-f]{{3,6}})\s+accent"
        r"(?:\s+colou?r)?\s+(?:on|for|to)\s+(?P<which>.+)$",
        bare,
        re.I,
    )
    if match:
        return update(match.group("which"), accent=match.group("color").lower())

    match = re.match(
        r"^(?:left[- ]align|align\s+left)\s+(?P<which>.+)$", bare, re.I
    )
    if match:
        return update(match.group("which"), align="left")
    match = re.match(
        r"^(?:align|move|put|set)\s+(?P<which>.+?)\s+(?:to\s+|on\s+|in\s+)?(?:the\s+)?"
        r"(?P<side>left|cent(?:er|re)|middle)$",
        bare,
        re.I,
    ) or re.match(r"^(?P<side>cent(?:er|re))\s+(?P<which>.+)$", bare, re.I)
    if match:
        side = "left" if match.group("side").lower() == "left" else "center"
        return update(match.group("which"), align=side)

    match = re.match(
        r"^(?:add|put)\s+(?:a\s+|an\s+|the\s+)?(?P<chip>.+?)\s+chip\s+(?:to|on|after)\s+"
        r"(?P<which>.+)$",
        bare,
        re.I,
    )
    if match:
        return update(match.group("which"), chip=match.group("chip").strip("\"'“”"))

    match = re.match(
        rf"^(?:move|shift|drag|push|pull|slide)\s+(?P<which>.+?)\s+(?:to|at)\s+(?P<time>{TIME})$",
        bare,
        re.I,
    )
    if match:
        ref = _target(edl, match.group("which"))
        if ref is not None and not ref.get("all"):
            return _call("update_title_card", **ref, time=parse_time(match.group("time")))

    match = re.match(r"^(?P<verb>hide|disable|turn\s+off|show|enable|turn\s+on)\s+(?P<which>.+)$", bare, re.I)
    if match:
        ref, named = _ref(edl, match.group("which"))
        if ref is not None and named:
            shown = match.group("verb").lower() in {"show", "enable", "turn on"}
            return _call("update_title_card", **ref, enabled=shown)
    return None


def card_call(edl: ProjectEDL, clause: str) -> Call | None:
    """Read a title card edit from a clause as typed, or None when it is not one."""
    text = _trim(clause)
    if not text:
        return None
    call = _add(edl, text) or _edit_text(edl, text)
    if call is not None:
        return call
    bare = text.rstrip(" .!?")
    return _remove(edl, bare) or _restyle(edl, bare)
