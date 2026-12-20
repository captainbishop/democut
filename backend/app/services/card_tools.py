"""Edit with Text tools for title cards.

Each tool takes the project and returns the new project with what it did.
``director_tools`` wraps these into its tool table, so nothing here depends
on it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..models import (
    TITLE_CARD_CHIP_CHARS,
    TITLE_CARD_LINE_CHARS,
    TITLE_CARD_MAX_LINES,
    TITLE_CARD_MAX_SEC,
    TITLE_CARD_MIN_SEC,
    TITLE_CARD_WORDMARK_CHARS,
    ProjectEDL,
    TitleCard,
)
from .color_names import color_hex, is_color
from .title_cards import TITLE_CARDS, card_text

KINDS = ("title", "section", "end")
ANIMATIONS = ("words", "rise", "fade", "type")
GROUNDS = ("auto", "light", "dark", "blur")
ALIGNS = ("center", "left")
_HEX = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")
_ROLES = {
    "intro": "title", "title": "title", "opening": "title",
    "end": "end", "outro": "end", "section": "section",
}
_ROLE_NAMES = {"title": "intro card", "end": "end card", "section": "section card"}


@dataclass
class CardOutcome:
    summary: str
    args: dict[str, Any]
    changed: bool = True


def _clock(seconds: float) -> str:
    total = max(0.0, round(float(seconds), 2))
    minutes = int(total // 60)
    rest = f"{total - minutes * 60:05.2f}".rstrip("0").rstrip(".")
    return f"{minutes}:{rest}"


def _seconds(value: float) -> str:
    return f"{value:g} second" + ("" if value == 1 else "s")


def _count(number: int) -> str:
    return f"{number} title card" + ("" if number == 1 else "s")


def _unchanged(summary: str, args: dict[str, Any]) -> CardOutcome:
    return CardOutcome(summary=summary, args=args, changed=False)


def _lines(text: Any) -> list[str]:
    """Lines from a list, or from text split at line breaks or " / "."""
    if isinstance(text, str):
        text = re.split(r"\s*\n\s*|\s+/\s+", text)
    if not isinstance(text, (list, tuple)):
        return []
    cleaned = [" ".join(str(line).split())[:TITLE_CARD_LINE_CHARS].strip() for line in text]
    return [line for line in cleaned if line][:TITLE_CARD_MAX_LINES]


def _short(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    return " ".join(str(value).split())[:limit].strip() or None


def _accent(value: Any) -> tuple[str | None, str]:
    """A color as ``#rrggbb``, or why it is not one."""
    raw = str(value).strip()
    match = _HEX.match(raw)
    if match:
        digits = match.group(1)
        if len(digits) == 3:
            digits = "".join(char * 2 for char in digits)
        return f"#{digits.lower()}", ""
    if is_color(raw):
        return color_hex(raw).lower(), ""
    return None, f"'{raw}' is not a color this can use. Try a name like orange or a hex code."


def _quote(card: TitleCard) -> str:
    return f"'{card_text(card)}'"


def _next_id(cards: list[TitleCard]) -> str:
    used = {card.id for card in cards}
    index = 0
    while f"card_{index}" in used:
        index += 1
    return f"card_{index}"


def _room(
    cards: list[TitleCard], start: float, source_duration: float, ignore: str | None = None
) -> tuple[float, TitleCard | None]:
    """Seconds free from ``start`` to the next card or the end of the video.

    Also returns the card that already covers ``start``, if one does.
    """
    limit = source_duration
    for card in cards:
        if card.id == ignore:
            continue
        if card.start <= start < card.start + card.duration:
            return 0.0, card
        if card.start > start:
            limit = min(limit, card.start)
    return max(0.0, limit - start), None


def _find(
    cards: list[TitleCard], which: Any
) -> tuple[int | None, str]:
    """Pick one card by number, by a role word or by words from its text.

    Numbers are 1-based in time order and negative numbers count from the
    end. Returns the position in ``cards``, or the reason nothing was picked.
    """
    if not cards:
        return None, "There are no title cards."
    order = sorted(range(len(cards)), key=lambda idx: cards[idx].start)
    raw = which
    if isinstance(raw, str) and re.fullmatch(r"#?-?\d+", raw.strip()):
        raw = int(raw.strip().lstrip("#"))
    if raw is None:
        if len(order) == 1:
            return order[0], ""
        return None, f"There are {_count(len(order))}. Say which one by its number or its text."
    if isinstance(raw, bool):
        return None, "Say which title card, by its number or its text."
    if isinstance(raw, int):
        position = raw - 1 if raw > 0 else len(order) + raw
        if raw == 0 or not 0 <= position < len(order):
            return None, f"There is no title card {raw}. There are {_count(len(order))}."
        return order[position], ""
    needle = " ".join(str(raw).split()).lower()
    if not needle:
        return None, "Say which title card, by its number or its text."
    role = _ROLES.get(needle)
    if role is not None:
        matches = [idx for idx in order if cards[idx].kind == role]
        name = _ROLE_NAMES[role]
        if not matches:
            return None, f"There is no {name} yet. Add one first."
        if role == "section" and len(matches) > 1:
            return None, f"There are {len(matches)} {name}s. Use the card's number."
        return (matches[-1] if role == "end" else matches[0]), ""
    exact = [idx for idx in order if card_text(cards[idx]).lower() == needle]
    partial = [idx for idx in order if needle in card_text(cards[idx]).lower()]
    matches = exact or partial
    if len(matches) == 1:
        return matches[0], ""
    if not matches:
        return None, f"No title card says '{raw}'."
    return None, f"{len(matches)} title cards say '{raw}'. Use the card's number."


def add_title_card(
    edl: ProjectEDL,
    text: Any = None,
    kind: str = "title",
    time: float | None = None,
    duration: float | None = None,
    chip: str | None = None,
    wordmark: str | None = None,
    animation: str = "words",
    ground: str = "auto",
    accent: str | None = None,
    align: str = "center",
) -> tuple[ProjectEDL, CardOutcome]:
    args: dict[str, Any] = {"text": text, "kind": kind, "time": time}
    lines = _lines(text)
    mark = _short(wordmark, TITLE_CARD_WORDMARK_CHARS)
    if not lines and not mark:
        return edl, _unchanged("A title card needs some text.", args)
    if kind not in KINDS:
        kind = "title"
    source = edl.source.duration
    least = TITLE_CARD_MIN_SEC
    wanted = float(duration) if duration is not None else TITLE_CARDS["kinds"][kind]["duration"]
    wanted = max(least, min(TITLE_CARD_MAX_SEC, wanted))
    if source < least:
        return edl, _unchanged("This video is too short for a title card.", args)
    if time is None and kind == "section":
        return edl, _unchanged(
            "Say where the section card goes, like: add a title at 0:14 saying ...", args
        )
    if time is None and kind == "end":
        # An end card closes the video, after any card already near the end.
        last = max((card.start + card.duration for card in edl.cards), default=0.0)
        start = max(0.0, source - wanted, min(last, source - least))
    elif time is None:
        start = 0.0
    else:
        start = float(time)
        if start > source:
            return edl, _unchanged(
                f"{_clock(start)} is past the end of this {_clock(source)} video, "
                "so no title card was added.",
                args,
            )
        start = max(0.0, min(start, source - least))
    room, blocker = _room(edl.cards, start, source)
    if blocker is not None:
        return edl, _unchanged(
            f"The title card {_quote(blocker)} already covers {_clock(start)}. "
            "Change it, move it or remove it first.",
            args,
        )
    if room < least:
        return edl, _unchanged(
            f"There is less than a second free at {_clock(start)} before the next "
            "title card, so no card was added.",
            args,
        )
    length = round(min(wanted, room), 3)
    color = None
    if accent is not None:
        color, why_not = _accent(accent)
        if color is None:
            return edl, _unchanged(why_not, args)
    new_edl = edl.model_copy(deep=True)
    card = TitleCard(
        id=_next_id(new_edl.cards),
        start=round(start, 3),
        duration=length,
        lines=lines,
        kind=kind,
        chip=_short(chip, TITLE_CARD_CHIP_CHARS),
        wordmark=mark,
        animation=animation if animation in ANIMATIONS else "words",
        ground=ground if ground in GROUNDS else "auto",
        accent=color,
        align=align if align in ALIGNS else "center",
    )
    new_edl.cards = sorted(new_edl.cards + [card], key=lambda item: item.start)
    summary = f"Added a title card {_quote(card)} at {_clock(card.start)} for {_seconds(length)}."
    if length < wanted - 1e-6:
        summary += " It is shorter than asked so it ends where the next card starts."
    return new_edl, CardOutcome(
        summary=summary,
        args={**args, "text": lines, "kind": kind, "time": card.start, "duration": length},
    )


def _apply(
    cards: list[TitleCard],
    position: int,
    source: float,
    changes: dict[str, Any],
    longer_by: float | None,
) -> tuple[TitleCard, list[str], str]:
    """One card with the changes applied, what changed, and any note."""
    old = cards[position]
    update: dict[str, Any] = {}
    note = ""
    for key in ("lines", "chip", "wordmark", "kind", "animation", "ground", "accent", "align", "enabled"):
        if key in changes and changes[key] != getattr(old, key):
            update[key] = changes[key]
    start = old.start
    if "time" in changes:
        start = round(max(0.0, min(float(changes["time"]), source - TITLE_CARD_MIN_SEC)), 3)
    length = old.duration
    if "duration" in changes:
        length = float(changes["duration"])
    if longer_by is not None:
        length = old.duration + longer_by
    length = max(TITLE_CARD_MIN_SEC, min(TITLE_CARD_MAX_SEC, length))
    if start != old.start or length != old.duration:
        room, blocker = _room(cards, start, source, ignore=old.id)
        if blocker is not None:
            return old, [], (
                f"The title card {_quote(blocker)} already covers {_clock(start)}."
            )
        if room < TITLE_CARD_MIN_SEC:
            return old, [], f"There is less than a second free at {_clock(start)}."
        if length > room + 1e-6:
            length = room
            note = " It stops where the next card or the end of the video begins."
        length = round(length, 3)
        if start != old.start:
            update["start"] = start
        if length != old.duration:
            update["duration"] = length
    return old.model_copy(update=update), sorted(update), note


_CHANGE_WORDS = {
    "lines": "text",
    "start": "time",
    "duration": "length",
    "ground": "background",
    "align": "alignment",
    "accent": "accent color",
    "enabled": "visibility",
}


def update_title_card(
    edl: ProjectEDL,
    card: Any = None,
    all: bool = False,  # noqa: A002 - the tool's argument name
    text: Any = None,
    time: float | None = None,
    duration: float | None = None,
    longerBy: float | None = None,
    chip: str | None = None,
    wordmark: str | None = None,
    kind: str | None = None,
    animation: str | None = None,
    ground: str | None = None,
    accent: str | None = None,
    align: str | None = None,
    enabled: bool | None = None,
) -> tuple[ProjectEDL, CardOutcome]:
    args: dict[str, Any] = {"card": card, "all": bool(all)}
    changes: dict[str, Any] = {}
    if text is not None:
        lines = _lines(text)
        if not lines:
            return edl, _unchanged("Give the new text for the card.", args)
        changes["lines"] = lines
    if time is not None:
        changes["time"] = float(time)
    if duration is not None:
        changes["duration"] = float(duration)
    if chip is not None:
        changes["chip"] = _short(chip, TITLE_CARD_CHIP_CHARS)
    if wordmark is not None:
        changes["wordmark"] = _short(wordmark, TITLE_CARD_WORDMARK_CHARS)
    for key, value, known in (
        ("kind", kind, KINDS),
        ("animation", animation, ANIMATIONS),
        ("ground", ground, GROUNDS),
        ("align", align, ALIGNS),
    ):
        if value is None:
            continue
        if value not in known:
            return edl, _unchanged(
                f"'{value}' is not one of: {', '.join(known)}.", args
            )
        changes[key] = value
    if accent is not None:
        if str(accent).strip().lower() in {"", "default", "project", "none", "reset"}:
            changes["accent"] = None
        else:
            color, why_not = _accent(accent)
            if color is None:
                return edl, _unchanged(why_not, args)
            changes["accent"] = color
    if enabled is not None:
        changes["enabled"] = bool(enabled)
    args.update({key: value for key, value in changes.items()})
    if longerBy is not None:
        args["longerBy"] = float(longerBy)
    if not changes and longerBy is None:
        return edl, _unchanged("No title card changes supplied.", args)

    if all:
        if not edl.cards:
            return edl, _unchanged("There are no title cards.", args)
        if "lines" in changes or "time" in changes:
            return edl, _unchanged(
                "Text and time are set one card at a time. Say which card.", args
            )
        targets = list(range(len(edl.cards)))
    else:
        target, why_not = _find(edl.cards, card)
        if target is None:
            return edl, _unchanged(why_not, args)
        targets = [target]

    new_edl = edl.model_copy(deep=True)
    changed: set[str] = set()
    notes: list[str] = []
    touched = 0
    # Later cards first when growing, so each one sees the room the next left.
    for position in sorted(targets, key=lambda idx: -new_edl.cards[idx].start):
        updated, keys, note = _apply(
            new_edl.cards, position, edl.source.duration, changes, longerBy
        )
        if note and not keys and not all:
            return edl, _unchanged(note, args)
        if keys:
            new_edl.cards[position] = updated
            changed.update(keys)
            touched += 1
        if note and keys:
            notes.append(note)
    if not touched:
        which = "The title cards are" if all else "That title card is"
        return edl, _unchanged(f"{which} already set that way.", args)
    new_edl.cards.sort(key=lambda item: item.start)
    what = ", ".join(_CHANGE_WORDS.get(key, key) for key in sorted(changed))
    if all:
        summary = f"Changed the {what} of {_count(touched)}."
    else:
        summary = f"Changed the {what} of the title card {_quote(edl.cards[targets[0]])}."
    if notes:
        summary += notes[0]
    return new_edl, CardOutcome(summary=summary, args=args)


def remove_title_card(
    edl: ProjectEDL,
    card: Any = None,
    all: bool = False,  # noqa: A002 - the tool's argument name
) -> tuple[ProjectEDL, CardOutcome]:
    args = {"card": card, "all": bool(all)}
    if all:
        removed = len(edl.cards)
        if not removed:
            return edl, _unchanged("There are no title cards to remove.", args)
        new_edl = edl.model_copy(deep=True)
        new_edl.cards = []
        return new_edl, CardOutcome(
            summary=f"Removed all {_count(removed)}.", args={**args, "removed": removed}
        )
    target, why_not = _find(edl.cards, card)
    if target is None:
        return edl, _unchanged(why_not, args)
    new_edl = edl.model_copy(deep=True)
    gone = new_edl.cards.pop(target)
    return new_edl, CardOutcome(
        summary=f"Removed the title card {_quote(gone)}.", args={**args, "removed": 1}
    )


CARD_TOOLS = {
    "add_title_card": add_title_card,
    "update_title_card": update_title_card,
    "remove_title_card": remove_title_card,
}

_LOOK = {
    "chip": {
        "type": "string",
        "description": "A short label shown in a rounded chip after the text, like macOS.",
    },
    "wordmark": {
        "type": "string",
        "description": "A product name shown large, after the text has had its moment.",
    },
    "animation": {
        "type": "string",
        "enum": list(ANIMATIONS),
        "description": (
            "How the text arrives. words: word by word in the accent color. "
            "rise: lines rise and fade in. fade: fades in. type: typed out with a caret."
        ),
    },
    "ground": {
        "type": "string",
        "enum": list(GROUNDS),
        "description": (
            "What is behind the text. auto: light or dark to suit the backdrop. "
            "blur: the video, blurred and dimmed."
        ),
    },
    "accent": {
        "type": "string",
        "description": "Accent color as a name or a hex code.",
    },
    "align": {"type": "string", "enum": list(ALIGNS)},
}
_WHICH = {
    "card": {
        "anyOf": [{"type": "integer"}, {"type": "string"}],
        "description": (
            "Which card: its number in the Title cards list (-1 for the last), "
            "words from its text, or 'intro' or 'end'."
        ),
    },
    "all": {"type": "boolean", "description": "True to pick every title card."},
}

# Each entry is (name, description, properties, required).
CARD_TOOL_SCHEMAS: list[tuple[str, str, dict[str, Any], list[str]]] = [
    (
        "add_title_card",
        "Add a title card: a few words that fill the whole frame for a moment "
        "while the video plays on underneath. Use for 'add an intro card that "
        "says ...', 'open with the title ...', 'add a title at 0:14 saying ...', "
        "'end with our name ...'. Chapters are a different thing: small "
        "labels in a corner, added with add_chapter.",
        {
            "text": {
                "anyOf": [
                    {"type": "string"},
                    {"type": "array", "items": {"type": "string"}},
                ],
                "description": (
                    "The words on the card, as the user gave them. Up to three "
                    "lines: pass a list, or one string with ' / ' between lines."
                ),
            },
            "kind": {
                "type": "string",
                "enum": list(KINDS),
                "description": (
                    "title: an intro at the start. section: a title partway "
                    "through. end: a closing card at the end."
                ),
            },
            "time": {
                "type": "number",
                "description": (
                    "Where the card starts, in seconds. Leave out for an intro "
                    "(the start) or an end card (the end)."
                ),
            },
            "duration": {
                "type": "number",
                "description": "Seconds on screen, 1 to 10. Leave out for the usual length.",
            },
            **_LOOK,
        },
        [],
    ),
    (
        "update_title_card",
        "Change one title card, or every title card with all=true: its text, "
        "time, length or look. Send only what changes.",
        {
            **_WHICH,
            "text": {
                "anyOf": [
                    {"type": "string"},
                    {"type": "array", "items": {"type": "string"}},
                ],
                "description": "New words for the card, replacing all its lines.",
            },
            "time": {"type": "number", "description": "New start in seconds."},
            "duration": {"type": "number", "description": "New length in seconds, 1 to 10."},
            "longerBy": {
                "type": "number",
                "description": "Seconds to add to the length. Negative makes it shorter.",
            },
            "kind": {"type": "string", "enum": list(KINDS)},
            "enabled": {"type": "boolean", "description": "False hides the card without removing it."},
            **_LOOK,
        },
        [],
    ),
    (
        "remove_title_card",
        "Remove one title card, or every title card with all=true.",
        dict(_WHICH),
        [],
    ),
]
