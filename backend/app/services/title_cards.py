"""Title cards: where they sit in time, how the type is laid out and how it moves.

``TITLE_CARDS`` mirrors ``frontend/src/engine/title-cards.json`` and the
functions mirror ``frontend/src/engine/titleCards.ts`` (a parity test keeps
them in sync), so a card comes out the same in the preview and the export.
Sizes are shares of the frame's short side and lengths of type are in ems
unless a name says otherwise. Times are seconds.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

from .backdrops import BACKDROP_PRESETS
from .caption_styles import CAPTION_FONTS, hex_to_rgb, relative_luminance

TITLE_CARDS: dict[str, Any] = {
    "minDuration": 1,
    "maxDuration": 10,
    "maxLines": 3,
    "maxLineChars": 80,
    "maxChipChars": 24,
    "maxWordmarkChars": 40,
    "defaultAccent": "#f97316",
    "defaultFont": "inter",
    "fadeSec": 0.2,
    "minVisibleSec": 0.4,
    "leadSec": 0.12,
    "luminanceSplit": 0.4,
    "grounds": {
        "light": {"ground": "#f6f5f1", "text": "#16150f"},
        "dark": {"ground": "#0b0b0d", "text": "#f5f5f2"},
        "blur": {"ground": "#000000", "text": "#ffffff", "dim": 0.52, "blur": 28},
    },
    "kinds": {
        "title": {"size": 0.124, "duration": 2.8},
        "section": {"size": 0.1, "duration": 2.6},
        "end": {"size": 0.124, "duration": 3.6},
    },
    "type": {
        "leading": 1.08,
        "tracking": -0.022,
        "maxWidth": 0.86,
        "maxHeight": 0.72,
        "minSize": 0.03,
        "shrink": 0.94,
        "keepSingleLandscape": 0.55,
        "keepSinglePortrait": 0.8,
        "wrapsLandscape": 2,
        "wrapsPortrait": 3,
        "rowsLandscape": 4,
        "rowsPortrait": 7,
        "opticalLift": 0.012,
    },
    "chip": {
        "size": 0.72,
        "padX": 0.42,
        "padY": 0.24,
        "radius": 0.3,
        "gap": 0.3,
        "fill": 0.09,
        "border": 0.22,
        "borderWidth": 0.03,
        "in": 0.3,
    },
    "wordmark": {
        "size": 0.18,
        "tracking": -0.04,
        "at": 0.55,
        "cross": 0.22,
        "in": 0.5,
        "distance": 0.14,
    },
    "words": {
        "stagger": 0.09,
        "in": 0.34,
        "hold": 0.16,
        "settle": 0.42,
        "distance": 0.16,
        "budget": 0.55,
    },
    "rise": {"stagger": 0.12, "in": 0.55, "distance": 0.45, "budget": 0.5},
    "fade": {"in": 0.5},
    "typed": {
        "charsPerSec": 24,
        "budget": 0.6,
        "caretWidth": 0.06,
        "caretGap": 0.05,
        "caretBlink": 1.06,
    },
}

Measure = Callable[[str, float], float]
_FONTS_BY_ID = {font["id"]: font for font in CAPTION_FONTS}
_PRESETS_BY_ID = {preset["id"]: preset for preset in BACKDROP_PRESETS}


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def ease_out(value: float) -> float:
    """Cubic ease out: fast at first, then settling."""
    rest = 1.0 - _clamp01(value)
    return 1.0 - rest * rest * rest


def mix_rgb(
    first: tuple[int, int, int], second: tuple[int, int, int], share: float
) -> tuple[int, int, int]:
    """Blend two colors, ``share`` 0 giving the first and 1 the second."""
    amount = _clamp01(share)
    return tuple(  # type: ignore[return-value]
        int(a + (b - a) * amount + 0.5) for a, b in zip(first, second)
    )


# --- Where a card sits in time ------------------------------------------------


def source_to_edited(source_t: float, spans: Sequence[Any]) -> float:
    """Mirrors frontend/src/engine/playback.ts::sourceToEditedTime."""
    edited = 0.0
    for span in spans:
        speed = max(1.0, float(span.speed))
        if source_t <= span.start:
            break
        if source_t >= span.end:
            edited += (span.end - span.start) / speed
        else:
            edited += (source_t - span.start) / speed
            break
    return edited


@dataclass(frozen=True)
class ResolvedCard:
    """A card placed on the edited timeline, where cuts take no time."""

    card: Any
    start: float
    end: float
    # True when the card opens or closes the video, so that side does not fade.
    opens: bool
    closes: bool


def resolve_cards(
    cards: Sequence[Any], spans: Sequence[Any], source_duration: float
) -> list[ResolvedCard]:
    """Place the enabled cards on the edited timeline, in order.

    A card that a cut leaves with almost no screen time is dropped, so it
    does not flash. A card that runs into the next one ends where that starts.
    """
    total = source_to_edited(source_duration, spans)
    placed: list[tuple[Any, float, float]] = []
    ordered = sorted(
        (card for card in cards if card.enabled and (card.lines or card.wordmark)),
        key=lambda card: card.start,
    )
    for card in ordered:
        start = source_to_edited(card.start, spans)
        end = source_to_edited(min(source_duration, card.start + card.duration), spans)
        if placed and start < placed[-1][2]:
            previous = placed[-1]
            placed[-1] = (previous[0], previous[1], start)
        placed.append((card, start, end))
    least = TITLE_CARDS["minVisibleSec"]
    return [
        ResolvedCard(
            card=card,
            start=start,
            end=end,
            opens=start <= 1e-3,
            closes=end >= total - 1e-3,
        )
        for card, start, end in placed
        if end - start >= least
    ]


def card_at(
    resolved: Sequence[ResolvedCard], edited_t: float
) -> tuple[ResolvedCard, float] | None:
    """The card on screen at an edited time, with the time since it started."""
    for item in resolved:
        if item.start <= edited_t < item.end or (item.closes and edited_t >= item.start):
            return item, edited_t - item.start
    return None


def card_envelope(local: float, length: float, opens: bool, closes: bool) -> float:
    """How opaque the whole card is, 0 to 1."""
    fade = TITLE_CARDS["fadeSec"]
    rise = 1.0 if opens else _clamp01(local / fade)
    fall = 1.0 if closes else _clamp01((length - local) / fade)
    return min(rise, fall)


def lines_end(length: float, has_lines: bool, has_wordmark: bool) -> float:
    """When the lines give way to the wordmark. The card's length with no wordmark."""
    if not has_wordmark:
        return length
    if not has_lines:
        return 0.0
    return length * TITLE_CARDS["wordmark"]["at"]


# --- How the type moves -------------------------------------------------------


def _stagger(base: float, lead_in: float, count: int, phase: float, budget: float) -> float:
    """The delay between items, shortened so the reveal fits its share of the card."""
    if count <= 1:
        return 0.0
    room = max(0.0, phase * budget - TITLE_CARDS["leadSec"] - lead_in)
    return min(base, room / (count - 1))


def token_state(
    animation: str, order: int, count: int, line: int, line_count: int, local: float, phase: float
) -> tuple[float, float, float]:
    """One word at one moment: opacity, drop in ems, and color mix.

    The mix runs from 0, the accent color, to 1, the text color. ``phase`` is
    how long the lines stay up. Typed cards use ``typed_chars`` instead.
    """
    lead = TITLE_CARDS["leadSec"]
    if animation == "words":
        spec = TITLE_CARDS["words"]
        gap = _stagger(spec["stagger"], spec["in"], count, phase, spec["budget"])
        since = local - lead - order * gap
        shown = ease_out(since / spec["in"])
        settled = ease_out((since - spec["in"] - spec["hold"]) / spec["settle"])
        return shown, (1.0 - shown) * spec["distance"], settled
    if animation == "rise":
        spec = TITLE_CARDS["rise"]
        gap = _stagger(spec["stagger"], spec["in"], line_count, phase, spec["budget"])
        shown = ease_out((local - lead - line * gap) / spec["in"])
        return shown, (1.0 - shown) * spec["distance"], 1.0
    if animation == "fade":
        return ease_out((local - lead) / TITLE_CARDS["fade"]["in"]), 0.0, 1.0
    return 1.0, 0.0, 1.0


def typed_chars(local: float, chars: int, phase: float) -> float:
    """How many characters a typed card has written out, as a fraction."""
    spec = TITLE_CARDS["typed"]
    room = max(0.2, phase * spec["budget"] - TITLE_CARDS["leadSec"])
    rate = max(spec["charsPerSec"], chars / room)
    return max(0.0, min(float(chars), (local - TITLE_CARDS["leadSec"]) * rate))


def typed_done_at(chars: int, phase: float) -> float:
    """When a typed card finishes writing."""
    spec = TITLE_CARDS["typed"]
    room = max(0.2, phase * spec["budget"] - TITLE_CARDS["leadSec"])
    return TITLE_CARDS["leadSec"] + chars / max(spec["charsPerSec"], chars / room)


def caret_on(local: float, chars: int, phase: float) -> bool:
    """The caret is solid while typing and blinks once the text is written."""
    since = local - typed_done_at(chars, phase)
    if since <= 0.0:
        return local >= 0.0
    blink = TITLE_CARDS["typed"]["caretBlink"]
    return (since % blink) < blink / 2.0


def chip_state(animation: str, order: int, count: int, line: int, line_count: int,
               chars: int, local: float, phase: float) -> float:
    """Opacity of the chip, which arrives as the last word of the card."""
    if animation == "type":
        return ease_out((local - typed_done_at(chars, phase)) / TITLE_CARDS["chip"]["in"])
    return token_state(animation, order, count, line, line_count, local, phase)[0]


def lines_exit(local: float, length: float, has_lines: bool, has_wordmark: bool) -> float:
    """Opacity the lines keep while they give way to the wordmark."""
    if not (has_lines and has_wordmark):
        return 1.0
    end = lines_end(length, has_lines, has_wordmark)
    cross = TITLE_CARDS["wordmark"]["cross"]
    return _clamp01((end - local) / cross)


def wordmark_state(
    animation: str, local: float, length: float, has_lines: bool
) -> tuple[float, float, float]:
    """The wordmark at one moment: opacity, drop in ems, and color mix."""
    spec = TITLE_CARDS["wordmark"]
    start = lines_end(length, has_lines, True)
    since = local - start - (0.0 if has_lines else TITLE_CARDS["leadSec"])
    shown = ease_out(since / spec["in"])
    drop = 0.0 if animation == "fade" else (1.0 - shown) * spec["distance"]
    if animation != "words":
        return shown, drop, 1.0
    words = TITLE_CARDS["words"]
    settled = ease_out((since - spec["in"] - words["hold"]) / words["settle"])
    return shown, drop, settled


# --- How the type is laid out -------------------------------------------------


def _wrap(widths: list[float], leads: list[float], limit: float) -> list[list[int]]:
    """Greedy line breaking. ``leads`` is the gap before each token mid-line."""
    rows: list[list[int]] = []
    row: list[int] = []
    used = 0.0
    for index, width in enumerate(widths):
        extra = width if not row else leads[index] + width
        if row and used + extra > limit + 1e-6:
            rows.append(row)
            row = [index]
            used = width
        else:
            row.append(index)
            used += extra
    if row:
        rows.append(row)
    return rows


def _row_width(row: list[int], widths: list[float], leads: list[float]) -> float:
    return sum(widths[i] for i in row) + sum(leads[i] for i in row[1:])


def _balanced(widths: list[float], leads: list[float], limit: float) -> list[list[int]]:
    """Break a line into as few rows as fit, then even the rows out."""
    rows = _wrap(widths, leads, limit)
    if len(rows) <= 1:
        return rows
    low = max(widths)
    high = limit
    for _ in range(16):
        middle = (low + high) / 2.0
        if len(_wrap(widths, leads, middle)) <= len(rows):
            high = middle
        else:
            low = middle
    return _wrap(widths, leads, high)


def _spaced(text: str, size: float, tracking: float, measure: Measure) -> float:
    """Width of a run with letter spacing between its characters."""
    return measure(text, size) + tracking * size * max(0, len(text) - 1)


def layout_card(
    lines: Sequence[str],
    chip: str | None,
    kind: str,
    align: str,
    width: float,
    height: float,
    cap_height: float,
    measure: Measure,
) -> dict[str, Any]:
    """Size, wrap and place a card's lines in a frame.

    ``measure(text, size)`` is the width of a run with no letter spacing.
    Returns pixel positions: each token's left edge and baseline, each row's
    extent, and the chip's box.
    """
    spec = TITLE_CARDS["type"]
    chip_spec = TITLE_CARDS["chip"]
    short = min(width, height)
    base = TITLE_CARDS["kinds"].get(kind, TITLE_CARDS["kinds"]["title"])["size"] * short
    least = spec["minSize"] * short
    limit = spec["maxWidth"] * width
    tallest = spec["maxHeight"] * height
    tracking = spec["tracking"]
    words = [line.split() for line in lines]
    words = [row for row in words if row]
    chip_text = " ".join(chip.split()) if chip else ""
    if chip_text and not words:
        words = [[]]

    def attempt(size: float, wraps: int, most: int = 99) -> dict[str, Any] | None:
        gap = measure(" ", size) + 2.0 * tracking * size
        chip_size = chip_spec["size"] * size
        rows: list[dict[str, Any]] = []
        tokens: list[dict[str, Any]] = []
        order = 0
        chars = 0
        fits = True
        for source, line_words in enumerate(words):
            texts = list(line_words)
            widths = [_spaced(text, size, tracking, measure) for text in texts]
            leads = [gap] * len(texts)
            has_chip = bool(chip_text) and source == len(words) - 1
            if has_chip:
                texts.append(chip_text)
                widths.append(
                    _spaced(chip_text, chip_size, tracking, measure)
                    + 2.0 * chip_spec["padX"] * chip_size
                )
                leads.append(chip_spec["gap"] * size)
            if max(widths) > limit + 1e-6:
                fits = False
            broken = _balanced(widths, leads, limit)
            if len(broken) > wraps:
                fits = False
            for row in broken:
                offset = 0.0
                for position, index in enumerate(row):
                    if position:
                        offset += leads[index]
                    is_chip = has_chip and index == len(texts) - 1
                    tokens.append(
                        {
                            "text": texts[index],
                            "x": offset,
                            "width": widths[index],
                            "row": len(rows),
                            "source": source,
                            "order": order,
                            "chars": chars,
                            "chip": is_chip,
                        }
                    )
                    order += 1
                    if not is_chip:
                        chars += len(texts[index])
                    offset += widths[index]
                rows.append({"width": _row_width(row, widths, leads), "source": source})
        line_height = spec["leading"] * size
        cap = cap_height * size
        block = cap + line_height * max(0, len(rows) - 1)
        if block > tallest + 1e-6 or len(rows) > most:
            fits = False
        if not fits and wraps < 99:
            return None
        top = (height - block) / 2.0 - spec["opticalLift"] * height
        left = (width - limit) / 2.0
        for position, row in enumerate(rows):
            row["x"] = left if align == "left" else (width - row["width"]) / 2.0
            row["baseline"] = top + cap + position * line_height
        chip_box = None
        for token in tokens:
            row = rows[token["row"]]
            token["x"] += row["x"]
            token["baseline"] = row["baseline"]
            if token["chip"]:
                chip_cap = cap_height * chip_size
                box_height = chip_cap + 2.0 * chip_spec["padY"] * chip_size
                middle = row["baseline"] - cap / 2.0
                chip_box = {
                    "x": token["x"],
                    "y": middle - box_height / 2.0,
                    "width": token["width"],
                    "height": box_height,
                    "radius": chip_spec["radius"] * box_height,
                    "size": chip_size,
                    "textX": token["x"] + chip_spec["padX"] * chip_size,
                    "baseline": middle + chip_cap / 2.0,
                }
                token["baseline"] = chip_box["baseline"]
        return {
            "size": size,
            "lineHeight": line_height,
            "tracking": tracking,
            "rows": rows,
            "tokens": tokens,
            "chip": chip_box,
            "count": order,
            "chars": chars,
        }

    wide = width > height
    wraps = spec["wrapsLandscape"] if wide else spec["wrapsPortrait"]
    most = spec["rowsLandscape"] if wide else spec["rowsPortrait"]
    keep = spec["keepSingleLandscape"] if wide else spec["keepSinglePortrait"]
    size = base
    # A line that nearly fits is set smaller before it is broken. A wide
    # frame has less height to spare, so it shrinks further first.
    while size >= base * keep - 1e-9:
        found = attempt(size, 1)
        if found is not None:
            return found
        size *= spec["shrink"]
    size = base
    while size > least:
        found = attempt(size, wraps, most)
        if found is not None:
            return found
        size *= spec["shrink"]
    forced = attempt(least, 99)
    assert forced is not None
    return forced


def layout_wordmark(
    text: str, width: float, height: float, cap_height: float, measure: Measure
) -> dict[str, Any]:
    """Size and center a wordmark on one line."""
    spec = TITLE_CARDS["wordmark"]
    kind = TITLE_CARDS["type"]
    short = min(width, height)
    size = spec["size"] * short
    limit = kind["maxWidth"] * width
    clean = " ".join(text.split())
    run = _spaced(clean, size, spec["tracking"], measure)
    if run > limit:
        size *= limit / run
        run = _spaced(clean, size, spec["tracking"], measure)
    cap = cap_height * size
    return {
        "text": clean,
        "size": size,
        "tracking": spec["tracking"],
        "x": (width - run) / 2.0,
        "width": run,
        "baseline": (height - cap) / 2.0 - kind["opticalLift"] * height + cap,
    }


# --- Colors and face ----------------------------------------------------------


def _backdrop_colors(style: Any) -> list[str]:
    if style.backdrop == "custom-color":
        return [style.backdropColor]
    if style.backdrop == "custom-gradient":
        return [style.backdropColor, style.backdropColor2]
    if style.backdrop == "custom-image":
        return []
    preset = _PRESETS_BY_ID.get(style.backdrop, _PRESETS_BY_ID["midnight-indigo"])
    if preset["kind"] == "solid":
        return [preset["color"]]
    return [color for _position, color in preset["stops"]]


def auto_ground(style: Any) -> str:
    """Light or dark, whichever the project's backdrop is closer to."""
    colors = _backdrop_colors(style)
    if not colors:
        return "dark"
    brightness = sum(relative_luminance(color) for color in colors) / len(colors)
    return "light" if brightness > TITLE_CARDS["luminanceSplit"] else "dark"


def card_ground(card: Any, style: Any) -> str:
    return auto_ground(style) if card.ground == "auto" else card.ground


def card_accent(card: Any, style: Any) -> str:
    """The card's accent, else the project's, else the default."""
    for value in (card.accent, getattr(style, "accentColor", None)):
        if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
            try:
                hex_to_rgb(value)
            except ValueError:
                continue
            return value.lower()
    return TITLE_CARDS["defaultAccent"]


def heading_font(style: Any) -> dict[str, Any]:
    """The table row of the project's heading font."""
    chosen = getattr(style, "headingFont", None)
    return _FONTS_BY_ID.get(chosen) or _FONTS_BY_ID[TITLE_CARDS["defaultFont"]]


def card_text(card: Any) -> str:
    """A card's words on one line, for lists and messages."""
    parts = list(card.lines)
    if card.chip:
        parts.append(f"[{card.chip}]")
    if card.wordmark:
        parts.append(card.wordmark)
    return " / ".join(parts)
