"""Local reading of a clause about the recorded pointer.

``cursor_call`` claims a clause only when it names the pointer itself
("pointer", "cursor", "mouse") or the effect drawn on a click ("click
effect", "a ripple when I click"). A click named as a moment in the video, as
in "zoom in on the click", is left to the other handlers.
"""

from __future__ import annotations

import re
from typing import Any

from ..models import CursorStyle, ProjectEDL
from .color_names import COLOR_MENTION
from .director_phrases import scrub_quotes, strip_lead_in
from .pointer import CURSOR_LOOK, has_pointer

Call = dict[str, Any]

_SIZE_MIN = float(CURSOR_LOOK["sizeMin"])
_SIZE_MAX = float(CURSOR_LOOK["sizeMax"])

_POINTER = re.compile(r"\b(?:pointers?|cursors?|mouse)\b")
_EFFECT_WORD = r"(?:effects?|animations?|ripples?|rings?|circles?|pulses?|highlights?|feedback)"
_CLICK_EFFECT = re.compile(
    rf"\bclick(?:ing|s)?\s+{_EFFECT_WORD}\b"
    rf"|\b{_EFFECT_WORD}\s+(?:(?:on|for|with|at|per)\s+)?(?:(?:the|a|each|every|my)\s+)?click(?:s|ing)?\b"
)
_ON_CLICK = re.compile(
    r"\bwhen(?:ever)?\s+(?:i|you|we|it|the\s+(?:pointer|cursor|mouse))\s+clicks?\b"
    r"|\b(?:on|for|with|at|per)\s+(?:(?:each|every|a|the|my)\s+)?clicks?\b"
)
# Subjects that belong to other handlers, even with a pointer word in the clause.
_OTHER_SUBJECT = re.compile(
    r"\b(?:zoom\w*|cuts?|trim\w*|chapters?|captions?|subtitles?|the\s+words?|"
    r"say|says|said|saying|narrat\w*|voice\w*|backdrop|background)\b"
)

_TAKE_AWAY = (
    r"(?:hide|hidden|remove|no|without|lose|drop|kill|disable|delete|"
    r"turn\s+off|switch\s+off|get\s+rid\s+of|take\s+(?:out|away|off))"
)
_HIDE = re.compile(rf"\b{_TAKE_AWAY}\b|\boff$")
_SHOW = re.compile(
    r"\b(?:show|shown|display|unhide|enable|add|turn\s+on|switch\s+on|bring\s+back|put\s+back)\b"
    r"|\b(?:visible|on)$"
)
_RESET = re.compile(r"\b(?:reset|restore|revert)\b|\bback\s+to\s+(?:normal|default|how\s+it\s+was)\b")
_DEFAULT_WORD = r"(?:default|original|own|usual|normal)"
_DEFAULT_POINTER = re.compile(rf"\b{_DEFAULT_WORD}\s+(?:mouse\s+)?(?:pointer|cursor)\b")

_IDLE = re.compile(
    r"\b(?:idle|inactive|stationary|at\s+rest|auto[\s-]?hides?|not\s+in\s+use|"
    r"not\s+moving|isn't\s+moving|does\s+not\s+move|doesn't\s+move)\b"
    r"|\b(?:when|while|once|after|if)\s+"
    r"(?:it\s+is\s+|it's\s+|it\s+|the\s+(?:pointer|cursor|mouse)\s+(?:is\s+)?)?"
    r"(?:still|stops?|stopped|resting|not\s+used)\b"
)
_STAY = re.compile(r"\b(?:always|keep|keeps|stay|stays|even|stop\s+hiding|never\s+hide|show|shown|visible)\b")

_SHAPES = (
    ("ring", re.compile(r"\b(?:ring|hollow|donut|doughnut)\b")),
    ("hand", re.compile(r"\b(?:hand|finger)\b")),
    ("dot", re.compile(r"\b(?:dot|circle|ball|spot|round)\b")),
    ("arrow", re.compile(r"\b(?:arrow|classic|regular|standard)\b")),
)

_A_LITTLE = re.compile(r"\b(?:a\s+(?:little|bit|touch|tad)|slightly|somewhat)\b")
_A_LOT = re.compile(r"\b(?:a\s+lot|lots|much|way|far)\b")
_GROW = re.compile(r"\b(?:bigger|larger|enlarge[sd]?|grow|increase[sd]?|bump(?:ed)?\s+up|big|large|huge)\b")
_SHRINK = re.compile(r"\b(?:smaller|shrink|shrunk|reduce[sd]?|decrease[sd]?|small|tiny)\b")
_TOO = re.compile(r"\btoo\s+(?:big|large|huge|small|tiny)\b")
_PERCENT = r"(\d+(?:\.\d+)?)\s*(?:%|percent)"
_BY_PERCENT = re.compile(rf"{_PERCENT}\s+(?:bigger|larger|smaller)|\bby\s+{_PERCENT}")
_TO_PERCENT = re.compile(rf"\b(?:to|at|size|of)\s+{_PERCENT}")
_TIMES = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:x|times)\b")
_TWICE = re.compile(r"\b(?:twice|double)\b")
_HALF = re.compile(r"\bhalf\b")
_NORMAL_SIZE = re.compile(rf"\b{_DEFAULT_WORD}\s+size\b|\bsize\s+(?:back\s+)?to\s+{_DEFAULT_WORD}\b")

_SMOOTH = re.compile(
    r"\b(?:smooth(?:er|ly|ed|ing|ness)?|glid(?:e|es|ing)|fluid|steadier|steady|"
    r"stabili[sz]e[sd]?|eas(?:e|ed|ier)|jitter\w*|shak[ye]\w*|jerk\w*)\b"
)
_SMOOTH_NONE = re.compile(
    rf"\b{_TAKE_AWAY}\s+(?:the\s+|any\s+)?(?:smoothing|easing)\b"
    r"|\b(?:exactly\s+)?as\s+recorded\b|\braw\s+(?:path|movement|motion)\b"
)
_SMOOTH_LESS = re.compile(r"\b(?:less|not\s+(?:so|as)|reduce[sd]?|lower)\s+(?:smooth\w*|easing)\b")
_SMOOTH_MOST = re.compile(r"\b(?:as\s+smooth\s+as\s+possible|smoothest|max(?:imum)?\s+smooth\w*|fully\s+smooth\w*)\b")
_SMOOTH_TO = re.compile(rf"\b(?:smoothing|easing)\s+(?:(?:to|at|of)\s+)?{_PERCENT}")

_DEFAULT_COLOR = re.compile(rf"\b{_DEFAULT_WORD}\s+colou?rs?\b|\bcolou?rs?\s+(?:back\s+)?to\s+{_DEFAULT_WORD}\b")


def _call(**arguments: Any) -> Call:
    return {"name": "set_cursor", "arguments": arguments}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _color(text: str) -> str | None:
    """The color a clause names, as typed, or "default"."""
    if _DEFAULT_COLOR.search(text):
        return "default"
    match = COLOR_MENTION.search(text)
    return match.group(0) if match else None


def _size(text: str, current: float) -> float | None:
    if _NORMAL_SIZE.search(text):
        return 1.0
    grow, shrink = bool(_GROW.search(text)), bool(_SHRINK.search(text))
    if _TOO.search(text):
        # "Too small" asks for a bigger pointer.
        grow, shrink = shrink, grow
    by = _BY_PERCENT.search(text)
    if by and (grow or shrink):
        share = float(by.group(1) or by.group(2)) / 100
        value = current * (1 + share if grow else 1 - share)
    elif _TO_PERCENT.search(text) and not _SMOOTH.search(text):
        value = float(_TO_PERCENT.search(text).group(1)) / 100  # type: ignore[union-attr]
    elif _TIMES.search(text):
        factor = float(_TIMES.search(text).group(1))  # type: ignore[union-attr]
        value = current / factor if shrink else current * factor
    elif _TWICE.search(text):
        value = current * 2
    elif _HALF.search(text):
        value = current / 2
    elif grow or shrink:
        step = 0.1 if _A_LITTLE.search(text) else 0.5 if _A_LOT.search(text) else 0.25
        value = current + step if grow else current - step
    else:
        return None
    return round(_clamp(value, _SIZE_MIN, _SIZE_MAX), 2)


def _smoothing(text: str, current: float) -> float | None:
    to = _SMOOTH_TO.search(text)
    if to:
        return round(_clamp(float(to.group(1)) / 100, 0.0, 1.0), 2)
    if _SMOOTH_NONE.search(text):
        return 0.0
    if _SMOOTH_MOST.search(text):
        return 1.0
    if not _SMOOTH.search(text):
        return None
    step = 0.1 if _A_LITTLE.search(text) else 0.5 if _A_LOT.search(text) else 0.25
    if _SMOOTH_LESS.search(text):
        step = -step
    return round(_clamp(current + step, 0.0, 1.0), 2)


def _shape(text: str) -> str | None:
    for shape, pattern in _SHAPES:
        if pattern.search(text):
            return shape
    return None


def _look(edl: ProjectEDL, text: str) -> dict[str, Any]:
    """Shape, size, color and smoothing a clause asks for, the pointer being its subject."""
    cursor = edl.style.cursor
    args: dict[str, Any] = {}
    smoothing = _smoothing(text, cursor.smoothing)
    if smoothing is not None:
        args["smoothing"] = smoothing
    shape = _shape(text)
    if shape is not None:
        args["shape"] = shape
    size = _size(text, cursor.size)
    if size is not None:
        args["size"] = size
    color = _color(text)
    if color is not None:
        args["color"] = color
    return args


def _click_effect(edl: ProjectEDL, text: str) -> dict[str, Any]:
    """What a clause about the click effect asks for."""
    current = edl.style.cursor.clickEffect
    color = _color(text)
    named = "ripple" if re.search(r"\bripples?\b", text) else None
    if named is None and re.search(r"\b(?:rings?|hollow)\b", text):
        named = "ring"
    if color is not None:
        args: dict[str, Any] = {"clickColor": color}
        if current == "none":
            # A color on an effect that is switched off would not show.
            args["clickEffect"] = named or "ripple"
        return args
    if _HIDE.search(text):
        return {"clickEffect": "none"}
    if named is not None:
        return {"clickEffect": named}
    if _RESET.search(text):
        return {"clickEffect": "ripple", "clickColor": "default"}
    if _SHOW.search(text):
        return {"clickEffect": "ripple" if current == "none" else current}
    return {}


def cursor_call(edl: ProjectEDL, clause: str) -> Call | None:
    """Read a clause about the pointer or its click effect, or None when it is about neither."""
    text = " ".join(strip_lead_in(scrub_quotes(clause)).lower().split())
    about_click = bool(_CLICK_EFFECT.search(text)) or (
        bool(_ON_CLICK.search(text)) and bool(re.search(rf"\b{_EFFECT_WORD}\b|\bnothing\b", text))
    )
    if not (about_click or _POINTER.search(text)) or _OTHER_SUBJECT.search(text):
        return None
    if about_click:
        args = _click_effect(edl, text)
        return _call(**args) if args else None

    if _IDLE.search(text):
        return _call(hideWhenIdle=not _STAY.search(text))
    if re.search(r"\balways\s+(?:show|visible|on\s+screen)\b", text):
        return _call(visible=True, hideWhenIdle=False)
    look = _look(edl, text)
    if look:
        return _call(**look)
    if _RESET.search(text) or _DEFAULT_POINTER.search(text):
        return _call(reset=True)
    if _HIDE.search(text):
        return _call(visible=False)
    if _SHOW.search(text):
        return _call(visible=True)
    return None


def cursor_modifier(edl: ProjectEDL, clause: str) -> dict[str, Any] | None:
    """Read a short tail such as "bigger" or "orange" that follows a pointer clause."""
    text = " ".join(strip_lead_in(scrub_quotes(clause)).lower().split())
    if len(text.split()) > 5 or _OTHER_SUBJECT.search(text):
        return None
    return _look(edl, text) or None


def cursor_values(edl: ProjectEDL) -> str:
    """The cursor style as the model should read it back in set_cursor.

    A project with no recorded pointer and an untouched cursor gets nothing,
    which keeps room in the prompt for the narration. Otherwise the text ends
    with ", " so it sits in the style list as is.
    """
    cursor = edl.style.cursor
    if not has_pointer(edl) and cursor == CursorStyle():
        return ""
    values = ", ".join(
        f"cursor.{name}={value if value is not None else 'default'}"
        for name, value in (
            ("visible", cursor.visible),
            ("shape", cursor.shape),
            ("size", f"{cursor.size:g}"),
            ("color", cursor.color),
            ("clickEffect", cursor.clickEffect),
            ("clickColor", cursor.clickColor),
            ("smoothing", f"{cursor.smoothing:g}"),
            ("hideWhenIdle", cursor.hideWhenIdle),
        )
    )
    return f"{values}, pointerRecorded={has_pointer(edl)}, "


__all__ = ["cursor_call", "cursor_modifier", "cursor_values"]
