from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Literal

from ..models import ChapterMarker, CutSegment, ProjectEDL, TranscriptWord, ZoomKeyframe
from .backdrops import PRESET_IDS
from .card_tools import CARD_TOOL_SCHEMAS, CARD_TOOLS
from .caption_styles import (
    CAPTION_FONTS,
    CAPTION_PRESET_IDS,
    CAPTION_SCALE_MAX,
    CAPTION_SCALE_MIN,
)
from .color_names import color_hex, is_color
from .pointer import CLICK_EFFECT_IDS, CURSOR_LOOK, CURSOR_SHAPE_IDS, has_pointer
from .look import LOOK_FIELDS, LOOK_PRESETS, LOOK_PRESET_IDS, look_preset
from .themes import THEME_IDS, THEMES, apply_theme, theme_matches
from .sound_tool import SET_SOUND_DESCRIPTION, SET_SOUND_PROPERTIES, apply_sound_change
from .analyzer import (
    MULTI_WORD_FILLERS,
    SINGLE_WORD_FILLERS,
    _pair_is_isolated,
    compute_playback_spans,
    rebuild_silence_cuts,
)

BACKDROPS = PRESET_IDS
ASPECT_RATIOS = ("16:9", "16:10", "4:3", "1:1", "9:16")
CAPTION_POSITIONS = ("bottom", "top")
CAPTION_SIZES = ("small", "medium", "large")
CAPTION_PRESETS = CAPTION_PRESET_IDS
CAPTION_FONT_LABELS = {
    "default": "the style's own",
    **{font["id"]: font["label"] for font in CAPTION_FONTS},
}
CAPTION_FONT_CHOICES = tuple(CAPTION_FONT_LABELS)
PAUSE_MODES = ("cut", "speedup")

_NON_WORD_RE = re.compile(r"[^\w']+")
_SENTENCE_END_RE = re.compile(r"[.!?][\"')\]]*$")

_CHAPTER_STOP_WORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
        "here", "i", "in", "is", "it", "just", "let", "let's", "like",
        "now", "of", "ok", "okay", "on", "or", "right", "so", "that",
        "the", "then", "this", "to", "uh", "um", "we", "well", "with",
    }
)


@dataclass
class ToolActionResult:
    tool: str
    summary: str
    args: dict[str, Any]
    # False when the tool ran but the project is the same as before.
    changed: bool = True
    # True when the request is valid but the caller still has to carry it out,
    # because it rewrites project files and not only the EDL.
    pending: bool = False


def _norm(text: str) -> str:
    return _NON_WORD_RE.sub("", text.replace("’", "'")).lower()


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _next_id(prefix: str, existing: set[str]) -> str:
    index = 0
    while f"{prefix}_{index}" in existing:
        index += 1
    return f"{prefix}_{index}"


def _sync_words(
    words: list[TranscriptWord], cuts: list[CutSegment]
) -> list[TranscriptWord]:
    """Mark each word's ``cut`` flag from the enabled cut segments."""
    enabled = [cut for cut in cuts if cut.enabled]
    synced: list[TranscriptWord] = []
    for word in words:
        midpoint = (word.start + word.end) / 2.0
        reason = None
        for cut in enabled:
            if cut.start <= midpoint <= cut.end:
                reason = cut.reason
                break
        synced.append(
            word.model_copy(update={"cut": reason is not None, "cutReason": reason})
        )
    return synced


def _edited_duration(edl: ProjectEDL) -> float:
    spans = compute_playback_spans(
        edl.source.duration,
        edl.cuts,
        edl.style.silenceMode,
        edl.style.silenceSpeed,
    )
    return round(sum((span.end - span.start) / span.speed for span in spans), 3)


def _dump(value: Any) -> Any:
    """Plain data for comparing a model, or a list of models, by value."""
    if isinstance(value, list):
        return [item.model_dump() for item in value]
    return value.model_dump()


_ORDINALS = (
    "first", "second", "third", "fourth", "fifth",
    "sixth", "seventh", "eighth", "ninth", "tenth",
)


def _clock(seconds: float) -> str:
    """Seconds as m:ss, with a fraction only when there is one (0:02.8)."""
    total = max(0.0, round(float(seconds), 2))
    minutes = int(total // 60)
    rest = f"{total - minutes * 60:05.2f}".rstrip("0").rstrip(".")
    return f"{minutes}:{rest}"


def _nth(index: int, noun: str) -> str:
    """Name an item the way a person would: 'third zoom', 'last cut', 'zoom 12'."""
    if index < 0:
        return f"last {noun}" if index == -1 else f"{noun} {index}"
    if 1 <= index <= len(_ORDINALS):
        return f"{_ORDINALS[index - 1]} {noun}"
    return f"{noun} {index}"


def _position(count: int, index: int) -> int | None:
    """Turn a 1-based index (negative counts from the end) into a list position."""
    position = index - 1 if index > 0 else count + index
    if index == 0 or not 0 <= position < count:
        return None
    return position


def _covering(spans: list[tuple[float, float]], time: float) -> int | None:
    """Position of the span that covers a time, or the nearest within half a second."""
    best: tuple[float, float, int] | None = None
    for position, (start, end) in enumerate(spans):
        distance = max(start - time, time - end, 0.0)
        if distance > 0.5:
            continue
        rank = (distance, abs(start - time), position)
        if best is None or rank < best:
            best = rank
    return best[2] if best else None


def _is_sorted(values: list[float]) -> bool:
    return all(a <= b for a, b in zip(values, values[1:]))


def tighten_pacing(edl: ProjectEDL) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    new_edl.style.silenceMode = "cut"
    threshold = min(new_edl.style.silenceThreshold, 0.45)
    new_edl.style.silenceThreshold = round(threshold, 2)
    new_edl.cuts = [cut.model_copy(update={"enabled": True}) for cut in new_edl.cuts]
    new_edl.words, new_edl.cuts = rebuild_silence_cuts(
        new_edl.words,
        new_edl.source.duration,
        new_edl.cuts,
        silence_threshold=new_edl.style.silenceThreshold,
    )
    new_edl.words = _sync_words(new_edl.words, new_edl.cuts)
    return new_edl, ToolActionResult(
        tool="tighten_pacing",
        summary=(
            f"Tightened pacing: all {len(new_edl.cuts)} cuts enabled, "
            f"silence threshold {new_edl.style.silenceThreshold:.2f}s."
        ),
        args={"silenceThreshold": new_edl.style.silenceThreshold},
    )


def restore_all_cuts(edl: ProjectEDL) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    restored = sum(1 for cut in new_edl.cuts if cut.enabled)
    if not restored:
        return edl, ToolActionResult(
            tool="restore_all_cuts",
            summary="There are no cuts to restore.",
            args={"restored": 0},
            changed=False,
        )
    new_edl.cuts = [
        cut.model_copy(update={"enabled": False}) for cut in new_edl.cuts
    ]
    new_edl.words = _sync_words(new_edl.words, new_edl.cuts)
    return new_edl, ToolActionResult(
        tool="restore_all_cuts",
        summary=f"Restored all cuts ({restored} cut segment(s) disabled).",
        args={"restored": restored},
    )


def _match_runs(words: list[TranscriptWord], query: str) -> list[list[int]]:
    """Find a spoken word or phrase, as runs of indices into time-sorted words.

    One word matches whole words only. A plural with no match of its own falls
    back to the singular, so "ums" finds "um".
    """
    query_tokens = [_norm(token) for token in query.split() if _norm(token)]
    if not query_tokens:
        return []
    tokens = [_norm(word.text) for word in words]
    if len(query_tokens) == 1:
        needle = query_tokens[0]
        hits = [idx for idx, token in enumerate(tokens) if token == needle]
        if not hits and len(needle) > 2 and needle.endswith("s"):
            hits = [idx for idx, token in enumerate(tokens) if token == needle[:-1]]
        return [[idx] for idx in hits]
    size = len(query_tokens)
    return [
        list(range(idx, idx + size))
        for idx in range(len(tokens) - size + 1)
        if tokens[idx : idx + size] == query_tokens
    ]


def cut_words_matching(
    edl: ProjectEDL, query: str
) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    clean_query = query.strip()
    if not any(_norm(token) for token in clean_query.split()):
        return edl, ToolActionResult(
            tool="cut_words_matching",
            summary="No search query supplied.",
            args={"query": query, "matched": 0},
            changed=False,
        )

    words = sorted(new_edl.words, key=lambda w: w.start)
    found = {idx for run in _match_runs(words, clean_query) for idx in run}
    if not found:
        return edl, ToolActionResult(
            tool="cut_words_matching",
            summary=f"No words matched '{clean_query}'.",
            args={"query": clean_query, "matched": 0},
            changed=False,
        )

    enabled_cuts = [cut for cut in new_edl.cuts if cut.enabled]
    matched_indices = [
        idx for idx in sorted(found) if not _word_is_cut(words[idx], enabled_cuts)
    ]
    if not matched_indices:
        return edl, ToolActionResult(
            tool="cut_words_matching",
            summary=f"'{clean_query}' is already cut.",
            args={"query": clean_query, "matched": 0},
            changed=False,
        )

    # Group consecutive matched words into contiguous cut segments.
    runs: list[list[int]] = []
    for idx in matched_indices:
        if runs and idx == runs[-1][-1] + 1:
            runs[-1].append(idx)
        else:
            runs.append([idx])

    existing_ids = {cut.id for cut in new_edl.cuts}
    duration = new_edl.source.duration
    new_cuts: list[CutSegment] = []
    for run in runs:
        start = round(_clamp(words[run[0]].start, 0.0, duration), 3)
        end = round(_clamp(words[run[-1]].end, 0.0, duration), 3)
        if end <= start:
            continue
        cut_id = _next_id("cut", existing_ids)
        existing_ids.add(cut_id)
        new_cuts.append(
            CutSegment(id=cut_id, start=start, end=end, reason="manual", enabled=True)
        )
    new_edl.cuts = sorted(new_edl.cuts + new_cuts, key=lambda c: (c.start, c.end))
    new_edl.words = _sync_words(new_edl.words, new_edl.cuts)
    matched_count = sum(len(run) for run in runs)
    return new_edl, ToolActionResult(
        tool="cut_words_matching",
        summary=f"Cut {_count(matched_count, 'word')} matching '{clean_query}'.",
        args={"query": clean_query, "matched": matched_count, "segments": len(new_cuts)},
    )


def cut_time_range(
    edl: ProjectEDL, start: float, end: float
) -> tuple[ProjectEDL, ToolActionResult]:
    duration = edl.source.duration
    clamped_start = round(_clamp(float(start), 0.0, duration), 3)
    clamped_end = round(_clamp(float(end), 0.0, duration), 3)
    if clamped_end <= clamped_start:
        return edl, ToolActionResult(
            tool="cut_time_range",
            summary=(
                f"{_clock(start)} to {_clock(end)} is not a stretch of this "
                f"{_clock(duration)} video, so nothing was cut."
            ),
            args={"start": start, "end": end},
            changed=False,
        )
    if any(
        cut.enabled and cut.start <= clamped_start and clamped_end <= cut.end
        for cut in edl.cuts
    ):
        return edl, ToolActionResult(
            tool="cut_time_range",
            summary=f"{_clock(clamped_start)} to {_clock(clamped_end)} is already cut.",
            args={"start": clamped_start, "end": clamped_end},
            changed=False,
        )
    new_edl = edl.model_copy(deep=True)
    existing_ids = {cut.id for cut in new_edl.cuts}
    cut_id = _next_id("cut", existing_ids)
    new_edl.cuts = sorted(
        new_edl.cuts
        + [
            CutSegment(
                id=cut_id,
                start=clamped_start,
                end=clamped_end,
                reason="manual",
                enabled=True,
            )
        ],
        key=lambda c: (c.start, c.end),
    )
    new_edl.words = _sync_words(new_edl.words, new_edl.cuts)
    return new_edl, ToolActionResult(
        tool="cut_time_range",
        summary=f"Cut {_clock(clamped_start)} to {_clock(clamped_end)}.",
        args={"start": clamped_start, "end": clamped_end},
    )


def set_pauses_mode(
    edl: ProjectEDL,
    mode: Literal["cut", "speedup"],
    speed: float | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    if mode not in PAUSE_MODES:
        raise ValueError(f"Unsupported pause mode '{mode}'")
    new_edl = edl.model_copy(deep=True)
    new_edl.style.silenceMode = mode
    if speed is not None:
        new_edl.style.silenceSpeed = round(_clamp(float(speed), 1.5, 4.0), 2)
    if _dump(new_edl.style) == _dump(edl.style):
        if mode == "speedup":
            summary = (
                "Pauses already fast-forward at "
                f"{edl.style.silenceSpeed:.2f}x."
            )
        else:
            summary = (
                f"Pauses longer than {edl.style.silenceThreshold:.2f}s are already "
                "cut. To cut shorter ones, lower the silence threshold."
            )
        return edl, ToolActionResult(
            tool="set_pauses_mode",
            summary=summary,
            args={"mode": mode, "speed": edl.style.silenceSpeed},
            changed=False,
        )
    if mode == "speedup":
        summary = (
            f"Pauses set to fast-forward at {new_edl.style.silenceSpeed:.2f}x."
        )
    else:
        summary = "Pauses set to cut."
    return new_edl, ToolActionResult(
        tool="set_pauses_mode",
        summary=summary,
        args={"mode": mode, "speed": new_edl.style.silenceSpeed},
    )


def set_silence_threshold(
    edl: ProjectEDL, seconds: float
) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    threshold = round(_clamp(float(seconds), 0.25, 2.0), 2)
    new_edl.style.silenceThreshold = threshold
    new_edl.words, new_edl.cuts = rebuild_silence_cuts(
        new_edl.words,
        new_edl.source.duration,
        new_edl.cuts,
        silence_threshold=threshold,
    )
    new_edl.words = _sync_words(new_edl.words, new_edl.cuts)
    silence_count = sum(1 for cut in new_edl.cuts if cut.reason == "silence")
    return new_edl, ToolActionResult(
        tool="set_silence_threshold",
        summary=(
            f"Silence threshold set to {threshold:.2f}s "
            f"({silence_count} silence cut(s))."
        ),
        args={"seconds": threshold},
    )


def set_backdrop(
    edl: ProjectEDL,
    backdrop: str,
) -> tuple[ProjectEDL, ToolActionResult]:
    if backdrop not in BACKDROPS:
        raise ValueError(f"Unsupported backdrop '{backdrop}'")
    if edl.style.backdrop == backdrop:
        return edl, ToolActionResult(
            tool="set_backdrop",
            summary=f"The backdrop is already {backdrop}.",
            args={"backdrop": backdrop},
            changed=False,
        )
    new_edl = edl.model_copy(deep=True)
    new_edl.style.backdrop = backdrop
    return new_edl, ToolActionResult(
        tool="set_backdrop",
        summary=f"Backdrop set to {backdrop}.",
        args={"backdrop": backdrop},
    )


_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")


def _normalize_hex(value: str) -> str:
    match = _HEX_RE.match((value or "").strip())
    if not match:
        raise ValueError(f"'{value}' is not a hex color like #1f2937")
    digits = match.group(1)
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    return f"#{digits.lower()}"


def set_backdrop_color(
    edl: ProjectEDL,
    color: str,
    color2: str | None = None,
    angle: int | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    first = _normalize_hex(color)
    new_edl = edl.model_copy(deep=True)
    style = new_edl.style
    style.backdropColor = first
    if color2:
        second = _normalize_hex(color2)
        style.backdropColor2 = second
        if angle is not None:
            style.backdropAngle = int(_clamp(int(angle), 0, 360))
        style.backdrop = "custom-gradient"
        summary = f"Backdrop set to a {first} to {second} gradient."
        args: dict[str, Any] = {"color": first, "color2": second, "angle": style.backdropAngle}
    else:
        style.backdrop = "custom-color"
        summary = f"Backdrop set to solid {first}."
        args = {"color": first}
    return new_edl, ToolActionResult(tool="set_backdrop_color", summary=summary, args=args)


def set_aspect_ratio(
    edl: ProjectEDL, ratio: str
) -> tuple[ProjectEDL, ToolActionResult]:
    if ratio not in ASPECT_RATIOS:
        raise ValueError(f"Unsupported aspect ratio '{ratio}'")
    if edl.style.aspectRatio == ratio:
        return edl, ToolActionResult(
            tool="set_aspect_ratio",
            summary=f"The aspect ratio is already {ratio}.",
            args={"ratio": ratio},
            changed=False,
        )
    new_edl = edl.model_copy(deep=True)
    new_edl.style.aspectRatio = ratio
    return new_edl, ToolActionResult(
        tool="set_aspect_ratio",
        summary=f"Aspect ratio set to {ratio}.",
        args={"ratio": ratio},
    )


def _font_id(value: str, what: str) -> str:
    """A font id from an id or a display name such as "Roboto Slab"."""
    font = "-".join(str(value).lower().split())
    if font not in CAPTION_FONT_CHOICES:
        raise ValueError(f"Unsupported {what} font '{value}'")
    return font


def _amount(value: float, low: float) -> float:
    """A share from ``low`` to 1. A number over 1 is read as a percentage."""
    number = float(value)
    if abs(number) > 1:
        number /= 100
    return round(_clamp(number, low, 1.0), 2)


def set_framing(
    edl: ProjectEDL,
    padding: int | None = None,
    cornerRadius: int | None = None,
    shadow: bool | None = None,
    shadowStrength: float | None = None,
    accentColor: str | None = None,
    headingFont: str | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    if headingFont is not None:
        headingFont = _font_id(headingFont, "heading")
    new_edl = edl.model_copy(deep=True)
    applied: dict[str, Any] = {}
    if padding is not None:
        value = int(_clamp(int(padding), 0, 160))
        new_edl.style.padding = value
        applied["padding"] = value
    if cornerRadius is not None:
        value = int(_clamp(int(cornerRadius), 0, 48))
        new_edl.style.cornerRadius = value
        applied["cornerRadius"] = value
    if shadow is not None:
        new_edl.style.shadow = bool(shadow)
        applied["shadow"] = bool(shadow)
    if shadowStrength is not None:
        strength = _amount(shadowStrength, 0.0)
        new_edl.style.shadowStrength = strength
        applied["shadowStrength"] = strength
        if strength > 0 and shadow is None and not new_edl.style.shadow:
            # A shadow given a strength is one the user wants to see.
            new_edl.style.shadow = True
            applied["shadow"] = True
    if accentColor is not None:
        try:
            color = _caption_color(accentColor, "accent color")
        except ValueError:
            raise ValueError(
                f"'{accentColor}' is not an accent color like #f26a1b"
            ) from None
        new_edl.style.accentColor = color
        applied["accentColor"] = color or "default"
    if headingFont is not None:
        new_edl.style.headingFont = headingFont
        applied["headingFont"] = headingFont
    if not applied:
        return edl, ToolActionResult(
            tool="set_framing",
            summary="No framing changes supplied.",
            args={},
            changed=False,
        )
    parts: list[str] = []
    if "padding" in applied:
        parts.append(f"padding {applied['padding']}")
    if "cornerRadius" in applied:
        parts.append(f"corner radius {applied['cornerRadius']}")
    if "shadow" in applied:
        parts.append("shadow on" if applied["shadow"] else "shadow off")
    if "shadowStrength" in applied:
        parts.append(f"shadow strength {round(applied['shadowStrength'] * 100)}%")
    if "accentColor" in applied:
        color = new_edl.style.accentColor
        parts.append(f"accent color {color}" if color else "no accent color")
    if "headingFont" in applied:
        parts.append(f"{CAPTION_FONT_LABELS[applied['headingFont']]} heading font")
    if _dump(new_edl.style) == _dump(edl.style):
        return edl, ToolActionResult(
            tool="set_framing",
            summary=f"Framing is already {', '.join(parts)}.",
            args=applied,
            changed=False,
        )
    return new_edl, ToolActionResult(
        tool="set_framing",
        summary=f"Framing updated: {', '.join(parts)}.",
        args=applied,
    )


def _caption_color(value: str, what: str) -> str | None:
    """A hex color, or None when the value asks for the preset's own color."""
    if (value or "").strip().lower() in ("default", "preset", "none", "auto", ""):
        return None
    if is_color(value):
        return color_hex(value)
    try:
        return _normalize_hex(value)
    except ValueError:
        raise ValueError(f"'{value}' is not a caption {what} like #facc15") from None


_THEME_LABELS = {item["id"]: item["label"] for item in THEMES}


def set_theme(edl: ProjectEDL, theme: str) -> tuple[ProjectEDL, ToolActionResult]:
    # A model may send the theme's display name: "Clean Light".
    theme_id = "-".join(str(theme).lower().split())
    if theme_id not in THEME_IDS:
        raise ValueError(f"Unsupported theme '{theme}'")
    label = _THEME_LABELS[theme_id]
    args = {"theme": theme_id}
    if edl.style.theme == theme_id and theme_matches(edl.style, theme_id):
        return edl, _unchanged("set_theme", f"The theme is already {label}.", args)
    new_edl = edl.model_copy(deep=True)
    apply_theme(new_edl.style, theme_id)
    return new_edl, ToolActionResult(
        tool="set_theme", summary=f"Theme set to {label}.", args=args
    )


_LOOK_LABELS = {item["id"]: item["label"] for item in LOOK_PRESETS}


def _signed_percent(value: float) -> str:
    percent = round(value * 100)
    return f"+{percent}" if percent > 0 else str(percent)


def set_look(
    edl: ProjectEDL,
    preset: str | None = None,
    reset: bool | None = None,
    brightness: float | None = None,
    contrast: float | None = None,
    saturation: float | None = None,
    warmth: float | None = None,
    vignette: float | None = None,
    brightnessBy: float | None = None,
    contrastBy: float | None = None,
    saturationBy: float | None = None,
    warmthBy: float | None = None,
    vignetteBy: float | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    if preset is not None:
        # A model may send the look's display name: "Black and white".
        preset = "-".join(str(preset).lower().split())
        if preset not in LOOK_PRESET_IDS:
            raise ValueError(f"Unsupported look '{preset}'")
    new_edl = edl.model_copy(deep=True)
    look = new_edl.style.look
    applied: dict[str, Any] = {}
    parts: list[str] = []
    if reset:
        preset = "natural"
        applied["reset"] = True
    if preset is not None:
        for field, value in (look_preset(preset) or {}).items():
            setattr(look, field, float(value))
        if not reset:
            applied["preset"] = preset
    values = {
        "brightness": (brightness, brightnessBy),
        "contrast": (contrast, contrastBy),
        "saturation": (saturation, saturationBy),
        "warmth": (warmth, warmthBy),
        "vignette": (vignette, vignetteBy),
    }
    for field in LOOK_FIELDS:
        exact, nudge = values[field]
        low = 0.0 if field == "vignette" else -1.0
        if exact is not None:
            setattr(look, field, _amount(exact, low))
            applied[field] = getattr(look, field)
        if nudge is not None:
            step = float(nudge)
            if abs(step) > 1:
                step /= 100
            setattr(look, field, round(_clamp(getattr(look, field) + step, low, 1.0), 2))
            applied[f"{field}By"] = round(step, 2)
        if exact is not None or nudge is not None:
            parts.append(f"{field} {_signed_percent(getattr(look, field))}")
    if not applied:
        return edl, _unchanged("set_look", "No look changes supplied.", {})
    named = "untouched" if reset else _LOOK_LABELS.get(preset or "", "")
    if _dump(look) == _dump(edl.style.look):
        state = named if named and not parts else "set to " + ", ".join(parts)
        return edl, _unchanged("set_look", f"The look is already {state}.", applied)
    if reset:
        parts.insert(0, "reset")
    elif named:
        parts.insert(0, f"set to {named}")
    else:
        parts[0] = f"updated: {parts[0]}"
    return new_edl, ToolActionResult(
        tool="set_look", summary="Look " + ", ".join(parts) + ".", args=applied
    )


def set_captions(
    edl: ProjectEDL,
    enabled: bool | None = None,
    position: Literal["bottom", "top"] | None = None,
    size: Literal["small", "medium", "large"] | None = None,
    highlight: bool | None = None,
    preset: str | None = None,
    font: str | None = None,
    scale: float | None = None,
    textColor: str | None = None,
    accentColor: str | None = None,
    boxColor: str | None = None,
    boxOpacity: float | None = None,
    uppercase: bool | None = None,
    reset: bool | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    if position is not None and position not in CAPTION_POSITIONS:
        raise ValueError(f"Unsupported caption position '{position}'")
    if size is not None and size not in CAPTION_SIZES:
        raise ValueError(f"Unsupported caption size '{size}'")
    if preset is not None and preset not in CAPTION_PRESETS:
        raise ValueError(f"Unsupported caption style '{preset}'")
    if font is not None:
        # A model may send the font's display name: "Roboto Slab".
        font = "-".join(str(font).lower().split())
        if font not in CAPTION_FONT_CHOICES:
            raise ValueError(f"Unsupported caption font '{font}'")
    new_edl = edl.model_copy(deep=True)
    captions = new_edl.style.captions
    applied: dict[str, Any] = {}
    parts: list[str] = []
    if reset:
        # Font, size, colors and capitals go back to the preset's own look.
        # The preset, the position and whether captions show stay as they are.
        captions.font = "default"
        captions.size = "medium"
        captions.scale = 1.0
        captions.textColor = None
        captions.accentColor = None
        captions.boxColor = None
        captions.boxOpacity = None
        captions.uppercase = False
        applied["reset"] = True
        parts.append("font, size and colors reset")
    if enabled is not None:
        captions.enabled = bool(enabled)
        applied["enabled"] = bool(enabled)
        parts.append("on" if applied["enabled"] else "off")
    if preset is not None:
        captions.preset = preset
        applied["preset"] = preset
        parts.append(f"{preset} style")
    if position is not None:
        captions.position = position
        applied["position"] = position
        parts.append(f"at the {position}")
    if size is not None:
        captions.size = size
        applied["size"] = size
        parts.append(f"{size} text")
    if scale is not None:
        value = float(scale)
        if value > 10:
            # 120 is a percentage, not 120 times the size.
            value /= 100
        value = round(_clamp(value, CAPTION_SCALE_MIN, CAPTION_SCALE_MAX), 2)
        captions.scale = value
        applied["scale"] = value
        parts.append(f"size {round(value * 100)}%")
    if font is not None:
        captions.font = font
        applied["font"] = font
        parts.append(f"{CAPTION_FONT_LABELS[font]} font")
    for key, raw, label in (
        ("textColor", textColor, "text"),
        ("accentColor", accentColor, "spoken word"),
        ("boxColor", boxColor, "box"),
    ):
        if raw is None:
            continue
        color = _caption_color(raw, f"{label} color")
        setattr(captions, key, color)
        applied[key] = color or "default"
        parts.append(f"{label} {color}" if color else f"{label} in the style's own color")
    if boxOpacity is not None:
        value = round(_clamp(float(boxOpacity), 0.0, 1.0), 2)
        captions.boxOpacity = value
        applied["boxOpacity"] = value
        parts.append(f"box {round(value * 100)}% solid")
    if uppercase is not None:
        captions.uppercase = bool(uppercase)
        applied["uppercase"] = bool(uppercase)
        parts.append("in capitals" if applied["uppercase"] else "capitals off")
    if highlight is not None:
        captions.highlightActiveWord = bool(highlight)
        applied["highlight"] = bool(highlight)
        parts.append("word highlight " + ("on" if applied["highlight"] else "off"))
    if not applied:
        return edl, ToolActionResult(
            tool="set_captions",
            summary="No caption changes supplied.",
            args={},
        )
    if _dump(captions) == _dump(edl.style.captions):
        return edl, ToolActionResult(
            tool="set_captions",
            summary=f"Captions were already set this way ({', '.join(parts)}).",
            args=applied,
            changed=False,
        )
    return new_edl, ToolActionResult(
        tool="set_captions",
        summary="Captions " + ", ".join(parts) + ".",
        args=applied,
    )


CURSOR_SIZE_MIN = float(CURSOR_LOOK["sizeMin"])
CURSOR_SIZE_MAX = float(CURSOR_LOOK["sizeMax"])
# Added to a receipt when the project has no pointer for the setting to show on.
NO_POINTER_NOTE = (
    "This recording has no pointer data. The setting is saved and takes effect "
    "on walkthroughs that recorded a pointer."
)


def _cursor_color(value: str, what: str) -> str | None:
    """A hex color, or None when the value asks for the default color."""
    if (value or "").strip().lower() in ("default", "none", "auto", ""):
        return None
    if is_color(value):
        return color_hex(value)
    try:
        return _normalize_hex(value)
    except ValueError:
        raise ValueError(f"'{value}' is not a {what} like #fb923c") from None


def set_cursor(
    edl: ProjectEDL,
    visible: bool | None = None,
    shape: str | None = None,
    size: float | None = None,
    color: str | None = None,
    clickEffect: str | None = None,
    clickColor: str | None = None,
    smoothing: float | None = None,
    hideWhenIdle: bool | None = None,
    reset: bool | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    if shape is not None:
        shape = str(shape).strip().lower()
        if shape not in CURSOR_SHAPE_IDS:
            raise ValueError(f"Unsupported cursor shape '{shape}'")
    if clickEffect is not None:
        clickEffect = str(clickEffect).strip().lower()
        if clickEffect not in CLICK_EFFECT_IDS:
            raise ValueError(f"Unsupported click effect '{clickEffect}'")
    new_edl = edl.model_copy(deep=True)
    cursor = new_edl.style.cursor
    applied: dict[str, Any] = {}
    parts: list[str] = []
    if reset:
        # Whether the cursor shows stays as it is.
        defaults = CURSOR_LOOK["defaults"]
        cursor.shape = defaults["shape"]
        cursor.size = float(defaults["size"])
        cursor.color = defaults["color"]
        cursor.clickEffect = defaults["clickEffect"]
        cursor.clickColor = defaults["clickColor"]
        cursor.smoothing = float(defaults["smoothing"])
        cursor.hideWhenIdle = defaults["hideWhenIdle"]
        applied["reset"] = True
        parts.append("shape, size, colors and click effect reset")
    if visible is not None:
        cursor.visible = bool(visible)
        applied["visible"] = cursor.visible
        parts.append("shown" if cursor.visible else "hidden")
    if shape is not None:
        cursor.shape = shape
        applied["shape"] = shape
        parts.append(f"{shape} shape")
    if size is not None:
        value = float(size)
        if value > 10:
            # 150 is a percentage, not 150 times the size.
            value /= 100
        value = round(_clamp(value, CURSOR_SIZE_MIN, CURSOR_SIZE_MAX), 2)
        cursor.size = value
        applied["size"] = value
        parts.append(f"size {round(value * 100)}%")
    if color is not None:
        cursor.color = _cursor_color(color, "cursor color")
        applied["color"] = cursor.color or "default"
        parts.append(f"color {cursor.color}" if cursor.color else "in the shape's own color")
    if clickEffect is not None:
        cursor.clickEffect = clickEffect
        applied["clickEffect"] = clickEffect
        parts.append("click effect off" if clickEffect == "none" else f"{clickEffect} on each click")
    if clickColor is not None:
        cursor.clickColor = _cursor_color(clickColor, "click color")
        applied["clickColor"] = cursor.clickColor or "default"
        parts.append(
            f"click color {cursor.clickColor}"
            if cursor.clickColor
            else "click effect in the default color"
        )
    if smoothing is not None:
        value = float(smoothing)
        if value > 1:
            value /= 100
        value = round(_clamp(value, 0.0, 1.0), 2)
        cursor.smoothing = value
        applied["smoothing"] = value
        parts.append(f"smoothing {round(value * 100)}%")
    if hideWhenIdle is not None:
        cursor.hideWhenIdle = bool(hideWhenIdle)
        applied["hideWhenIdle"] = cursor.hideWhenIdle
        parts.append("hidden while idle" if cursor.hideWhenIdle else "shown while idle")
    if not applied:
        return edl, ToolActionResult(
            tool="set_cursor",
            summary="No cursor changes supplied.",
            args={},
            changed=False,
        )
    if _dump(cursor) == _dump(edl.style.cursor):
        return edl, ToolActionResult(
            tool="set_cursor",
            summary=f"The cursor was already set this way ({', '.join(parts)}).",
            args=applied,
            changed=False,
        )
    summary = "Cursor " + ", ".join(parts) + "."
    if not has_pointer(edl):
        summary = f"{summary} {NO_POINTER_NOTE}"
    return new_edl, ToolActionResult(tool="set_cursor", summary=summary, args=applied)


def add_zoom(
    edl: ProjectEDL,
    start: float,
    end: float,
    targetX: float = 0.5,
    targetY: float = 0.5,
    scale: float = 1.75,
) -> tuple[ProjectEDL, ToolActionResult]:
    duration = edl.source.duration
    clamped_start = round(_clamp(float(start), 0.0, duration), 3)
    clamped_end = round(_clamp(float(end), 0.0, duration), 3)
    if clamped_end <= clamped_start:
        return edl, ToolActionResult(
            tool="add_zoom",
            summary=(
                f"{_clock(start)} to {_clock(end)} is not a stretch of this "
                f"{_clock(duration)} video, so no zoom was added."
            ),
            args={"start": start, "end": end},
            changed=False,
        )
    new_edl = edl.model_copy(deep=True)
    existing_ids = {zoom.id for zoom in new_edl.zoomKeyframes}
    zoom_id = _next_id("zoom", existing_ids)
    keyframe = ZoomKeyframe(
        id=zoom_id,
        start=clamped_start,
        end=clamped_end,
        targetX=round(_clamp(float(targetX), 0.0, 1.0), 3),
        targetY=round(_clamp(float(targetY), 0.0, 1.0), 3),
        scale=round(_clamp(float(scale), 1.0, 3.0), 2),
        source="manual",
    )
    new_edl.zoomKeyframes = sorted(
        new_edl.zoomKeyframes + [keyframe], key=lambda z: z.start
    )
    return new_edl, ToolActionResult(
        tool="add_zoom",
        summary=(
            f"Added a {keyframe.scale:.2f}x zoom from {_clock(clamped_start)} "
            f"to {_clock(clamped_end)}."
        ),
        args={
            "start": clamped_start,
            "end": clamped_end,
            "targetX": keyframe.targetX,
            "targetY": keyframe.targetY,
            "scale": keyframe.scale,
        },
    )


def set_zoom_scale(
    edl: ProjectEDL, scale: float, index: int | None = None
) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    clamped = round(_clamp(float(scale), 1.0, 3.0), 2)
    if not new_edl.zoomKeyframes:
        return edl, ToolActionResult(
            tool="set_zoom_scale",
            summary="There are no zooms to scale.",
            args={"scale": clamped, "index": index, "updated": 0},
            changed=False,
        )
    if index is not None:
        if index < 0 or index >= len(new_edl.zoomKeyframes):
            return edl, ToolActionResult(
                tool="set_zoom_scale",
                summary=f"Zoom index {index} is out of range.",
                args={"scale": clamped, "index": index, "updated": 0},
                changed=False,
            )
        targets = [index]
    else:
        targets = list(range(len(new_edl.zoomKeyframes)))
    for idx in targets:
        new_edl.zoomKeyframes[idx] = new_edl.zoomKeyframes[idx].model_copy(
            update={"scale": clamped}
        )
    scope = f"zoom #{index}" if index is not None else "all zooms"
    if _dump(new_edl.zoomKeyframes) == _dump(edl.zoomKeyframes):
        return edl, ToolActionResult(
            tool="set_zoom_scale",
            summary=f"Scale is already {clamped:.2f}x on {scope}.",
            args={"scale": clamped, "index": index, "updated": 0},
            changed=False,
        )
    return new_edl, ToolActionResult(
        tool="set_zoom_scale",
        summary=f"Set {scope} scale to {clamped:.2f}x.",
        args={"scale": clamped, "index": index, "updated": len(targets)},
    )


def clear_zooms(edl: ProjectEDL) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    removed = len(new_edl.zoomKeyframes)
    if not removed:
        return edl, ToolActionResult(
            tool="clear_zooms",
            summary="There are no zooms to remove.",
            args={"removed": 0},
            changed=False,
        )
    new_edl.zoomKeyframes = []
    return new_edl, ToolActionResult(
        tool="clear_zooms",
        summary=f"Removed all {_count(removed, 'zoom')}.",
        args={"removed": removed},
    )


def add_chapter(
    edl: ProjectEDL,
    time: float,
    title: str,
    durationSec: float = 2.6,
) -> tuple[ProjectEDL, ToolActionResult]:
    clean_title = " ".join(str(title).split())[:60]
    if not clean_title:
        raise ValueError("Chapter title must not be empty")
    duration = edl.source.duration
    if duration > 0 and float(time) > duration:
        return edl, ToolActionResult(
            tool="add_chapter",
            summary=(
                f"{_clock(time)} is past the end of this {_clock(duration)} video, "
                "so no chapter was added."
            ),
            args={"time": time, "title": clean_title},
            changed=False,
        )
    new_edl = edl.model_copy(deep=True)
    existing_ids = {chapter.id for chapter in new_edl.chapters}
    chapter = ChapterMarker(
        id=_next_id("chapter", existing_ids),
        time=round(max(0.0, float(time)), 3),
        title=clean_title,
        durationSec=round(_clamp(float(durationSec), 1.0, 6.0), 2),
    )
    new_edl.chapters = sorted(
        new_edl.chapters + [chapter], key=lambda c: c.time
    )
    return new_edl, ToolActionResult(
        tool="add_chapter",
        summary=f"Added chapter '{chapter.title}' at {_clock(chapter.time)}.",
        args={"time": chapter.time, "title": chapter.title, "durationSec": chapter.durationSec},
    )


def _find_chapter(
    chapters: list[ChapterMarker], query_or_index: str | int | None
) -> tuple[int | None, str]:
    """Pick one chapter by title or 1-based number, in time order.

    Returns its position in ``chapters``, or the reason nothing was picked.
    ``None`` picks the last chapter.
    """
    if not chapters:
        return None, "There are no chapters."
    order = sorted(range(len(chapters)), key=lambda idx: chapters[idx].time)
    raw = query_or_index
    if isinstance(raw, str) and re.fullmatch(r"#?-?\d+", raw.strip()):
        raw = int(raw.strip().lstrip("#"))
    if raw is None:
        return order[-1], ""
    if isinstance(raw, int):
        position = _position(len(order), raw)
        if position is None:
            return None, f"There is no {_nth(raw, 'chapter')}."
        return order[position], ""
    needle = " ".join(str(raw).split()).lower()
    if not needle:
        return None, "Say which chapter, by its title or number."
    exact = [idx for idx in order if chapters[idx].title.lower() == needle]
    partial = [idx for idx in order if needle in chapters[idx].title.lower()]
    matches = exact or partial
    if len(matches) == 1:
        return matches[0], ""
    if not matches:
        return None, f"There is no chapter called '{raw}'."
    return None, (
        f"{len(matches)} chapters match '{raw}'. "
        "Use the full title or the chapter number."
    )


def remove_chapter(
    edl: ProjectEDL, query_or_index: str | int | None = None
) -> tuple[ProjectEDL, ToolActionResult]:
    target, why_not = _find_chapter(edl.chapters, query_or_index)
    if target is None:
        return edl, ToolActionResult(
            tool="remove_chapter",
            summary=why_not,
            args={"query_or_index": query_or_index},
            changed=False,
        )
    new_edl = edl.model_copy(deep=True)
    removed = new_edl.chapters.pop(target)
    return new_edl, ToolActionResult(
        tool="remove_chapter",
        summary=f"Removed chapter '{removed.title}'.",
        args={"query_or_index": query_or_index, "title": removed.title},
    )


def _clean_token(text: str) -> str:
    return _NON_WORD_RE.sub("", text.replace("’", "'")).strip("'")


def _build_utterances(words: list[TranscriptWord]) -> list[list[TranscriptWord]]:
    """Group non-cut words into utterances split by pauses and long sentences."""
    utterances: list[list[TranscriptWord]] = []
    current: list[TranscriptWord] = []
    for word in words:
        if not current:
            current = [word]
            continue
        prev = current[-1]
        pause = word.start - prev.end
        sentence_break = bool(_SENTENCE_END_RE.search(prev.text)) and len(current) >= 8
        if pause >= 0.7 or sentence_break:
            utterances.append(current)
            current = [word]
        else:
            current.append(word)
    if current:
        utterances.append(current)
    return utterances


def _chapter_title(
    utterances: list[list[TranscriptWord]], anchor: int, index: int
) -> str:
    """Derive a concise 2-4 word Title-Case title from opening content words."""
    content: list[str] = []
    for utterance in utterances[anchor:]:
        for word in utterance:
            token = _clean_token(word.text)
            if not token or token.lower() in _CHAPTER_STOP_WORDS:
                continue
            content.append(token[:1].upper() + token[1:])
            if len(content) >= 4:
                break
        if len(content) >= 2:
            break
    if not content:
        return f"Chapter {index + 1}"
    if len(content) == 1:
        return f"{content[0]} Demo"
    return " ".join(content)


def _build_auto_chapters(
    pairs: list[tuple[float, str]], duration: float
) -> list[ChapterMarker]:
    return [
        ChapterMarker(
            id=f"ch_auto_{index}",
            time=round(_clamp(float(time), 0.0, duration), 3),
            title=title[:60],
            durationSec=2.4,
            enabled=True,
        )
        for index, (time, title) in enumerate(sorted(pairs, key=lambda p: p[0]))
    ]


def _normalize_explicit_chapters(
    chapters: Any, max_chapters: int, duration: float
) -> list[tuple[float, str]]:
    if not isinstance(chapters, list):
        return []
    raw_pairs: list[tuple[float, str]] = []
    for item in chapters:
        if isinstance(item, dict):
            raw_time = item.get("time", item.get("t", item.get("start")))
            raw_title = item.get("title", item.get("label", ""))
        else:
            raw_time = getattr(item, "time", None)
            raw_title = getattr(item, "title", "")
        if raw_time is None:
            continue
        try:
            time = round(_clamp(float(raw_time), 0.0, duration), 3)
        except (TypeError, ValueError):
            continue
        title = " ".join(str(raw_title).split())[:60]
        if not title:
            continue
        raw_pairs.append((time, title))
    raw_pairs.sort(key=lambda pair: pair[0])
    pairs: list[tuple[float, str]] = []
    for time, title in raw_pairs:
        if pairs and abs(pairs[-1][0] - time) < 0.05:
            continue
        pairs.append((time, title))
    return pairs[:max_chapters]


def _word_is_cut(word: TranscriptWord, enabled_cuts: list[CutSegment]) -> bool:
    if word.cut:
        return True
    midpoint = (word.start + word.end) / 2.0
    return any(cut.start <= midpoint <= cut.end for cut in enabled_cuts)


def _deterministic_chapters(
    edl: ProjectEDL, max_chapters: int
) -> tuple[list[tuple[float, str]], str]:
    duration = max(0.0, float(edl.source.duration))
    enabled_cuts = [cut for cut in edl.cuts if cut.enabled]
    words = [
        word
        for word in sorted(edl.words, key=lambda w: w.start)
        if not _word_is_cut(word, enabled_cuts) and _clean_token(word.text)
    ]
    utterances = _build_utterances(words)
    if len(utterances) < 2 or duration <= 0:
        if duration <= 0:
            return [], "beats"
        return (
            [
                (
                    round(_clamp(duration * idx / max_chapters, 0.0, duration), 3),
                    f"Chapter {idx + 1}",
                )
                for idx in range(max_chapters)
            ],
            "beats",
        )

    count = min(max_chapters, len(utterances))
    if count <= 1:
        anchors = [0]
    else:
        anchors = sorted(
            {round(k * (len(utterances) - 1) / (count - 1)) for k in range(count)}
        )
    pairs: list[tuple[float, str]] = []
    seen_times: set[float] = set()
    for chapter_index, anchor in enumerate(anchors):
        time = round(_clamp(utterances[anchor][0].start, 0.0, duration), 3)
        if time in seen_times:
            continue
        seen_times.add(time)
        pairs.append((time, _chapter_title(utterances, anchor, chapter_index)))
    return pairs, "transcript"


def auto_chapters(
    edl: ProjectEDL,
    maxChapters: int = 5,
    chapters: list[dict[str, Any]] | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    duration = max(0.0, float(new_edl.source.duration))
    try:
        requested = int(maxChapters)
    except (TypeError, ValueError):
        requested = 5
    max_chapters = int(_clamp(requested, 2, 8))

    source = "explicit"
    pairs = _normalize_explicit_chapters(chapters, max_chapters, duration)
    if not pairs:
        pairs, source = _deterministic_chapters(new_edl, max_chapters)
    new_edl.chapters = _build_auto_chapters(pairs, duration)
    chapter_list = [
        {"time": chapter.time, "title": chapter.title} for chapter in new_edl.chapters
    ]
    return new_edl, ToolActionResult(
        tool="auto_chapters",
        summary=f"Generated {len(new_edl.chapters)} auto chapter(s).",
        args={
            "maxChapters": max_chapters,
            "count": len(new_edl.chapters),
            "source": source,
            "chapters": chapter_list,
        },
    )


def polish_demo(
    edl: ProjectEDL, maxChapters: int = 4
) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    style = new_edl.style
    style.silenceMode = "cut"
    style.silenceThreshold = round(min(style.silenceThreshold, 0.4), 2)
    style.backdrop = "clean-dark"
    style.aspectRatio = "16:9"
    style.padding = 48
    style.cornerRadius = 18
    style.shadow = True
    style.captions.enabled = True
    style.captions.position = "bottom"
    new_edl.cuts = [cut.model_copy(update={"enabled": True}) for cut in new_edl.cuts]
    new_edl.words, new_edl.cuts = rebuild_silence_cuts(
        new_edl.words,
        new_edl.source.duration,
        new_edl.cuts,
        silence_threshold=style.silenceThreshold,
    )
    new_edl.words = _sync_words(new_edl.words, new_edl.cuts)
    new_edl, _ = auto_chapters(new_edl, maxChapters=maxChapters)
    chapter_count = len(new_edl.chapters)
    return new_edl, ToolActionResult(
        tool="polish_demo",
        summary=(
            "Polished demo: tightened pacing, clean-dark 16:9 framing, "
            f"captions on, and {chapter_count} auto chapter(s)."
        ),
        args={
            "backdrop": style.backdrop,
            "aspectRatio": style.aspectRatio,
            "silenceThreshold": style.silenceThreshold,
            "chapters": chapter_count,
        },
    )


def fit_to_duration(
    edl: ProjectEDL, targetSec: float
) -> tuple[ProjectEDL, ToolActionResult]:
    asked = float(targetSec)
    recorded = float(edl.source.duration)
    if asked > recorded + 0.5:
        # Editing removes time. It has no footage to add.
        return edl, ToolActionResult(
            tool="fit_to_duration",
            summary=(
                f"This recording is {_clock(recorded)} long, already under "
                f"{_clock(asked)}. Editing can shorten a video but cannot lengthen it. "
                "For a longer demo, generate it again with a longer Length."
            ),
            args={"targetSec": asked, "achievedSec": recorded, "fits": False},
            changed=False,
        )
    new_edl = edl.model_copy(deep=True)
    target = int(round(_clamp(asked, 15.0, 600.0)))
    new_edl.style.targetDurationSec = target
    new_edl.cuts = [cut.model_copy(update={"enabled": True}) for cut in new_edl.cuts]

    def _duration() -> float:
        spans = compute_playback_spans(
            new_edl.source.duration,
            new_edl.cuts,
            new_edl.style.silenceMode,
            new_edl.style.silenceSpeed,
        )
        return round(sum((span.end - span.start) / span.speed for span in spans), 3)

    duration = _duration()
    # Progressively cut shorter silences until the edit fits the target.
    threshold = new_edl.style.silenceThreshold
    while duration > target and threshold > 0.25:
        threshold = round(max(0.25, threshold - 0.1), 2)
        new_edl.style.silenceThreshold = threshold
        new_edl.words, new_edl.cuts = rebuild_silence_cuts(
            new_edl.words,
            new_edl.source.duration,
            new_edl.cuts,
            silence_threshold=threshold,
        )
        duration = _duration()

    # In speedup mode, raise the silence playback speed as a final lever.
    if duration > target and new_edl.style.silenceMode == "speedup":
        needed = new_edl.style.silenceSpeed * (duration / target)
        new_edl.style.silenceSpeed = round(_clamp(needed, 1.5, 4.0), 2)
        duration = _duration()

    new_edl.words = _sync_words(new_edl.words, new_edl.cuts)
    fits = duration <= target
    summary = (
        f"Fitted edit to {duration:.2f}s (target {target}s)."
        if fits
        else f"Best effort: edit is {duration:.2f}s against target {target}s."
    )
    return new_edl, ToolActionResult(
        tool="fit_to_duration",
        summary=summary,
        args={"targetSec": target, "achievedSec": duration, "fits": fits},
    )


# --- One cut, zoom or chapter at a time ---------------------------------------

_WORD_ZOOM_LEAD_SEC = 0.3
_WORD_ZOOM_HOLD_SEC = 1.0
_WORD_ZOOM_MIN_SEC = 2.0
_SUBTLEST_ZOOM = 1.1
_STRONGEST_ZOOM = 3.0


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _unchanged(tool: str, summary: str, args: dict[str, Any]) -> ToolActionResult:
    return ToolActionResult(tool=tool, summary=summary, args=args, changed=False)


def _pick(
    spans: list[tuple[float, float]],
    index: int | None,
    time: float | None,
    noun: str,
) -> tuple[int | None, str]:
    """Choose one span by 1-based number or by a time it covers.

    Returns its position in ``spans``, or the reason nothing was picked. With
    neither given, a lone span is picked and several are left alone.
    """
    if not spans:
        return None, f"There are no {noun}s."
    if index is not None:
        position = _position(len(spans), int(index))
        if position is None:
            return None, f"There is no {_nth(int(index), noun)}."
        return position, ""
    if time is not None:
        position = _covering(spans, float(time))
        if position is None:
            return None, f"No {noun} covers {_clock(float(time))}."
        return position, ""
    if len(spans) == 1:
        return 0, ""
    return None, (
        f"There are {len(spans)} {noun}s. Say which one by its number or time."
    )


def restore_cut(
    edl: ProjectEDL, index: int | None = None, time: float | None = None
) -> tuple[ProjectEDL, ToolActionResult]:
    args = {"index": index, "time": time}
    order = sorted(
        (idx for idx, cut in enumerate(edl.cuts) if cut.enabled),
        key=lambda idx: (edl.cuts[idx].start, edl.cuts[idx].end),
    )
    spans = [(edl.cuts[idx].start, edl.cuts[idx].end) for idx in order]
    position, why_not = _pick(spans, index, time, "cut")
    if position is None:
        return edl, _unchanged("restore_cut", why_not, args)
    new_edl = edl.model_copy(deep=True)
    target = order[position]
    cut = new_edl.cuts[target]
    new_edl.cuts[target] = cut.model_copy(update={"enabled": False})
    new_edl.words = _sync_words(new_edl.words, new_edl.cuts)
    return new_edl, ToolActionResult(
        tool="restore_cut",
        summary=f"Restored the cut at {_clock(cut.start)} to {_clock(cut.end)}.",
        args={**args, "start": cut.start, "end": cut.end},
    )


def _zoom_order(edl: ProjectEDL) -> list[int]:
    zooms = edl.zoomKeyframes
    return sorted(range(len(zooms)), key=lambda idx: (zooms[idx].start, zooms[idx].end))


def _pick_zoom(
    edl: ProjectEDL, index: int | None, time: float | None
) -> tuple[int | None, str, str]:
    """Position of one zoom in ``edl.zoomKeyframes``, its name, or why not."""
    order = _zoom_order(edl)
    spans = [(edl.zoomKeyframes[idx].start, edl.zoomKeyframes[idx].end) for idx in order]
    position, why_not = _pick(spans, index, time, "zoom")
    if position is None:
        return None, "", why_not
    return order[position], _nth(position + 1, "zoom"), ""


def remove_zoom(
    edl: ProjectEDL, index: int | None = None, time: float | None = None
) -> tuple[ProjectEDL, ToolActionResult]:
    args = {"index": index, "time": time}
    target, name, why_not = _pick_zoom(edl, index, time)
    if target is None:
        return edl, _unchanged("remove_zoom", why_not, args)
    new_edl = edl.model_copy(deep=True)
    removed = new_edl.zoomKeyframes.pop(target)
    return new_edl, ToolActionResult(
        tool="remove_zoom",
        summary=(
            f"Removed the {name} ({_clock(removed.start)} to {_clock(removed.end)})."
        ),
        args={**args, "start": removed.start, "end": removed.end},
    )


def update_zoom(
    edl: ProjectEDL,
    index: int | None = None,
    time: float | None = None,
    start: float | None = None,
    end: float | None = None,
    scale: float | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    args = {"index": index, "time": time, "start": start, "end": end, "scale": scale}
    target, name, why_not = _pick_zoom(edl, index, time)
    if target is None:
        return edl, _unchanged("update_zoom", why_not, args)
    if start is None and end is None and scale is None:
        return edl, _unchanged("update_zoom", "No zoom changes supplied.", args)

    old = edl.zoomKeyframes[target]
    duration = edl.source.duration
    new_start = old.start if start is None else round(_clamp(float(start), 0.0, duration), 3)
    new_end = old.end if end is None else round(_clamp(float(end), 0.0, duration), 3)
    new_scale = old.scale if scale is None else round(_clamp(float(scale), 1.0, 3.0), 2)
    was = f"{_clock(old.start)} to {_clock(old.end)}"
    if new_end <= new_start:
        return edl, _unchanged(
            "update_zoom",
            f"A zoom from {_clock(new_start)} to {_clock(new_end)} has no length, "
            f"so the {name} stays at {was}.",
            args,
        )

    changes: list[str] = []
    if (new_start, new_end) != (old.start, old.end):
        changes.append(f"now {_clock(new_start)} to {_clock(new_end)}")
    if new_scale != old.scale:
        changes.append(f"scale {old.scale:.2f}x to {new_scale:.2f}x")
    if not changes:
        return edl, _unchanged(
            "update_zoom", f"The {name} is already {new_scale:.2f}x from {was}.", args
        )

    new_edl = edl.model_copy(deep=True)
    keep_sorted = _is_sorted([zoom.start for zoom in new_edl.zoomKeyframes])
    new_edl.zoomKeyframes[target] = old.model_copy(
        update={"start": new_start, "end": new_end, "scale": new_scale}
    )
    if keep_sorted:
        new_edl.zoomKeyframes.sort(key=lambda zoom: zoom.start)
    return new_edl, ToolActionResult(
        tool="update_zoom",
        summary=f"Changed the {name} ({was}): {', '.join(changes)}.",
        args={**args, "start": new_start, "end": new_end, "scale": new_scale},
    )


def adjust_zoom_scales(
    edl: ProjectEDL,
    direction: Literal["subtler", "stronger"],
    step: float = 0.25,
) -> tuple[ProjectEDL, ToolActionResult]:
    if direction not in ("subtler", "stronger"):
        raise ValueError(f"Unsupported zoom direction '{direction}'")
    amount = round(_clamp(abs(float(step)), 0.05, 1.0), 2)
    args = {"direction": direction, "step": amount}
    if not edl.zoomKeyframes:
        return edl, _unchanged("adjust_zoom_scales", "There are no zooms to adjust.", args)

    def _stepped(scale: float) -> float:
        if direction == "subtler":
            return round(min(scale, max(_SUBTLEST_ZOOM, scale - amount)), 2)
        return round(max(scale, min(_STRONGEST_ZOOM, scale + amount)), 2)

    new_edl = edl.model_copy(deep=True)
    new_edl.zoomKeyframes = [
        zoom.model_copy(update={"scale": _stepped(zoom.scale)})
        for zoom in new_edl.zoomKeyframes
    ]
    moved = sum(
        1
        for old, new in zip(edl.zoomKeyframes, new_edl.zoomKeyframes)
        if old.scale != new.scale
    )
    if not moved:
        limit = _SUBTLEST_ZOOM if direction == "subtler" else _STRONGEST_ZOOM
        return edl, _unchanged(
            "adjust_zoom_scales",
            f"The zooms are already as {'subtle' if direction == 'subtler' else 'strong'} "
            f"as they go ({limit:.2f}x).",
            args,
        )
    scales = sorted({zoom.scale for zoom in new_edl.zoomKeyframes})
    if len(scales) > 3:
        now = f"{scales[0]:.2f}x to {scales[-1]:.2f}x"
    else:
        now = ", ".join(f"{scale:.2f}x" for scale in scales)
    return new_edl, ToolActionResult(
        tool="adjust_zoom_scales",
        summary=f"Made {_count(moved, 'zoom')} {direction}, now {now}.",
        args={**args, "updated": moved},
    )


def zoom_on_words(
    edl: ProjectEDL, query: str, scale: float = 1.75
) -> tuple[ProjectEDL, ToolActionResult]:
    clean_query = " ".join(str(query).split())
    args: dict[str, Any] = {"query": clean_query}
    words = sorted(edl.words, key=lambda w: w.start)
    runs = _match_runs(words, clean_query)
    if not runs:
        return edl, _unchanged(
            "zoom_on_words", f"'{clean_query}' is not in the transcript.", args
        )
    enabled_cuts = [cut for cut in edl.cuts if cut.enabled]
    spoken = [
        run for run in runs if not all(_word_is_cut(words[idx], enabled_cuts) for idx in run)
    ]
    if not spoken:
        return edl, _unchanged(
            "zoom_on_words",
            f"'{clean_query}' is only said in a part that is cut.",
            args,
        )
    first, last = words[spoken[0][0]], words[spoken[0][-1]]
    middle = (first.start + last.end) / 2.0
    for zoom in edl.zoomKeyframes:
        if zoom.enabled and zoom.start <= middle <= zoom.end:
            return edl, _unchanged(
                "zoom_on_words",
                f"A zoom already covers '{clean_query}' "
                f"({_clock(zoom.start)} to {_clock(zoom.end)}).",
                args,
            )
    duration = edl.source.duration
    start = max(0.0, first.start - _WORD_ZOOM_LEAD_SEC)
    end = min(duration, max(last.end + _WORD_ZOOM_HOLD_SEC, start + _WORD_ZOOM_MIN_SEC))
    new_edl, added = add_zoom(edl, start, end, scale=scale)
    return new_edl, ToolActionResult(
        tool="zoom_on_words",
        summary=(
            f"Added a {added.args['scale']:.2f}x zoom over '{clean_query}' from "
            f"{_clock(added.args['start'])} to {_clock(added.args['end'])}."
        ),
        args={**args, **added.args},
    )


def update_chapter(
    edl: ProjectEDL,
    query_or_index: str | int,
    title: str | None = None,
    time: float | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    args = {"query_or_index": query_or_index, "title": title, "time": time}
    target, why_not = _find_chapter(edl.chapters, query_or_index)
    if target is None:
        return edl, _unchanged("update_chapter", why_not, args)
    old = edl.chapters[target]
    new_title = old.title if title is None else " ".join(str(title).split())[:60]
    if not new_title:
        return edl, _unchanged("update_chapter", "A chapter needs a title.", args)
    new_time = old.time
    if time is not None:
        new_time = round(_clamp(float(time), 0.0, edl.source.duration), 3)

    renamed = new_title != old.title
    moved = new_time != old.time
    if not renamed and not moved:
        if title is None and time is None:
            summary = "No chapter changes supplied."
        elif time is None:
            summary = f"The chapter is already called '{old.title}'."
        else:
            summary = f"Chapter '{old.title}' is already at {_clock(old.time)}."
        return edl, _unchanged("update_chapter", summary, args)

    new_edl = edl.model_copy(deep=True)
    keep_sorted = _is_sorted([chapter.time for chapter in new_edl.chapters])
    new_edl.chapters[target] = old.model_copy(
        update={"title": new_title, "time": new_time}
    )
    if keep_sorted:
        new_edl.chapters.sort(key=lambda chapter: chapter.time)
    if renamed and moved:
        summary = (
            f"Renamed chapter '{old.title}' to '{new_title}' and moved it "
            f"from {_clock(old.time)} to {_clock(new_time)}."
        )
    elif renamed:
        summary = f"Renamed chapter '{old.title}' to '{new_title}'."
    else:
        summary = (
            f"Moved chapter '{old.title}' from {_clock(old.time)} "
            f"to {_clock(new_time)}."
        )
    return new_edl, ToolActionResult(
        tool="update_chapter",
        summary=summary,
        args={**args, "title": new_title, "time": new_time},
    )


def clear_chapters(edl: ProjectEDL) -> tuple[ProjectEDL, ToolActionResult]:
    removed = len(edl.chapters)
    if not removed:
        return edl, _unchanged(
            "clear_chapters", "There are no chapters to remove.", {"removed": 0}
        )
    new_edl = edl.model_copy(deep=True)
    new_edl.chapters = []
    return new_edl, ToolActionResult(
        tool="clear_chapters",
        summary=f"Removed all {_count(removed, 'chapter')}.",
        args={"removed": removed},
    )


def cut_fillers(edl: ProjectEDL) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    words = sorted(new_edl.words, key=lambda w: w.start)
    tokens = [_norm(word.text) for word in words]
    fillers: list[list[int]] = []
    idx = 0
    while idx < len(words):
        if (
            idx + 1 < len(words)
            and (tokens[idx], tokens[idx + 1]) in MULTI_WORD_FILLERS
            and _pair_is_isolated(words, idx)
        ):
            fillers.append([idx, idx + 1])
            idx += 2
            continue
        if tokens[idx] in SINGLE_WORD_FILLERS:
            fillers.append([idx])
        idx += 1
    if not fillers:
        return edl, _unchanged("cut_fillers", "No filler words found.", {"matched": 0})

    enabled_cuts = [cut for cut in new_edl.cuts if cut.enabled]
    pending = [
        run
        for run in fillers
        if not all(_word_is_cut(words[i], enabled_cuts) for i in run)
    ]
    if not pending:
        return edl, _unchanged(
            "cut_fillers", "The filler words are already cut.", {"matched": 0}
        )

    existing_ids = {cut.id for cut in new_edl.cuts}
    spoken: list[str] = []
    for run in pending:
        start, end = words[run[0]].start, words[run[-1]].end
        label = " ".join(tokens[i] for i in run)
        if label not in spoken:
            spoken.append(label)
        middle = (start + end) / 2.0
        # A filler cut the user restored earlier is switched back on in place.
        restored = next(
            (
                position
                for position, cut in enumerate(new_edl.cuts)
                if not cut.enabled
                and cut.reason == "filler"
                and cut.start <= middle <= cut.end
            ),
            None,
        )
        if restored is not None:
            new_edl.cuts[restored] = new_edl.cuts[restored].model_copy(
                update={"enabled": True}
            )
            continue
        cut_id = _next_id("cut", existing_ids)
        existing_ids.add(cut_id)
        new_edl.cuts.append(
            CutSegment(
                id=cut_id,
                start=round(start, 3),
                end=round(end, 3),
                reason="filler",
                enabled=True,
            )
        )
    new_edl.cuts.sort(key=lambda cut: (cut.start, cut.end))
    new_edl.words = _sync_words(new_edl.words, new_edl.cuts)
    return new_edl, ToolActionResult(
        tool="cut_fillers",
        summary=f"Cut {_count(len(pending), 'filler')}: {', '.join(spoken)}.",
        args={"matched": len(pending), "fillers": spoken},
    )


# Speaking rate the narration is planned at. Lines are sped up by at most
# NARRATION_MAX_TEMPO to fit, so a little over this still fits.
NARRATION_WORDS_PER_SEC = 2.5
NARRATION_MAX_TEMPO = 1.25
_LINE_PAUSE_SEC = 0.45
_LINE_MIN_WORDS = 5
_LINE_MAX_WORDS = 40
_LINE_SNAP_SEC = 0.3


@dataclass(frozen=True)
class NarrationLine:
    """One spoken line: the stretch it is heard in and the words still spoken."""

    start: float
    end: float
    words: tuple[TranscriptWord, ...]

    @property
    def text(self) -> str:
        return " ".join(" ".join(word.text.split()) for word in self.words)

    @property
    def word_budget(self) -> int:
        """How many words a rewrite of this line can hold."""
        return max(len(self.words), int((self.end - self.start) * NARRATION_WORDS_PER_SEC), 1)


def narration_lines(edl: ProjectEDL) -> list[NarrationLine]:
    """The transcript as spoken lines, split at pauses and sentence ends.

    A line's stretch includes filler and retake words that are cut, because
    their audio sits inside it, but its text leaves them out. Words under a
    manual cut are not narration any more, so they end the line before them.
    """
    cuts = [cut for cut in edl.cuts if cut.enabled]
    manual = [cut for cut in cuts if cut.reason == "manual"]
    lines: list[NarrationLine] = []
    current: list[TranscriptWord] = []

    def _close() -> None:
        spoken = tuple(word for word in current if not _word_is_cut(word, cuts))
        if spoken:
            lines.append(
                NarrationLine(round(current[0].start, 3), round(current[-1].end, 3), spoken)
            )
        current.clear()

    for word in sorted(edl.words, key=lambda w: w.start):
        if not word.text.strip():
            continue
        midpoint = (word.start + word.end) / 2.0
        if (word.cut and word.cutReason == "manual") or any(
            cut.start <= midpoint <= cut.end for cut in manual
        ):
            _close()
            continue
        if current and word.start - current[-1].end >= _LINE_PAUSE_SEC:
            _close()
        current.append(word)
        spoken_count = sum(1 for item in current if not _word_is_cut(item, cuts))
        ends_sentence = bool(_SENTENCE_END_RE.search(word.text.strip()))
        if (ends_sentence and spoken_count >= _LINE_MIN_WORDS) or spoken_count >= _LINE_MAX_WORDS:
            _close()
    _close()
    return lines


def _swap_phrase(line: NarrationLine, find: str, replace: str) -> str | None:
    """A line's text with every place ``find`` is said replaced, or None if it is not said."""
    words = list(line.words)
    runs = _match_runs(words, find)
    if not runs:
        return None
    pieces: list[str] = []
    position = 0
    for run in runs:
        if run[0] < position:
            continue
        pieces.extend(" ".join(word.text.split()) for word in words[position : run[0]])
        last = words[run[-1]].text.strip()
        tail = re.search(r"[.,;:!?]+[\"')\]]*$", last)
        keeps_tail = tail is not None and not re.search(r"[.,;:!?]$", replace)
        pieces.append(replace + (tail.group(0) if keeps_tail else ""))
        position = run[-1] + 1
    pieces.extend(" ".join(word.text.split()) for word in words[position:])
    return " ".join(piece for piece in pieces if piece)


def _fit_stretch_to_words(
    start: float, end: float, words: list[TranscriptWord]
) -> tuple[float, float]:
    """Move a stretch's edges off the middle of a word.

    A word is replaced when its midpoint is inside the stretch, so an edge
    that lands in a word moves out to take the whole word or in to leave it.
    """
    for word in words:
        inside = start <= (word.start + word.end) / 2.0 <= end
        if word.start < start < word.end:
            start = word.start if inside else word.end
        if word.start < end < word.end:
            end = word.end if inside else word.start
    return start, end


def _snap_to_lines(start: float, end: float, lines: list[NarrationLine]) -> tuple[float, float]:
    """Pull edges that are a little off a listed line onto that line."""
    for line in lines:
        if abs(start - line.start) <= _LINE_SNAP_SEC:
            start = line.start
        if abs(end - line.end) <= _LINE_SNAP_SEC:
            end = line.end
    return start, end


def rewrite_narration(
    edl: ProjectEDL,
    lines: list[dict[str, Any]] | None = None,
    find: str | None = None,
    replace: str | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    """Check a request to change what the narrator says and record it.

    The new lines have to be voiced and mixed into the project's audio, which
    this function cannot do, so a valid request comes back ``pending`` with
    the lines in ``args`` for the caller to apply. A line is addressed by its
    stretch (``start`` and ``end``) or by its number in ``narration_lines``
    (``line``). ``find`` and ``replace`` swap a spoken phrase wherever it is
    said and re-voice the lines it is in.
    """
    tool = "rewrite_narration"
    duration = float(edl.source.duration)
    listed = narration_lines(edl)
    requested: list[dict[str, Any]] = []

    if find is not None:
        phrase = " ".join(str(find).split())
        wording = " ".join(str(replace or "").split())
        args: dict[str, Any] = {"find": phrase, "replace": wording}
        if not wording:
            return edl, _unchanged(tool, f"Say what to put in place of '{phrase}'.", args)
        for line in listed:
            swapped = _swap_phrase(line, phrase, wording)
            if swapped is not None:
                requested.append({"start": line.start, "end": line.end, "text": swapped})
        if not requested:
            return edl, _unchanged(tool, f"'{phrase}' is not in the transcript.", args)
    else:
        args = {}
        if not isinstance(lines, list) or not lines:
            return edl, _unchanged(tool, "There were no new narration lines to voice.", args)
        requested = [dict(item) if isinstance(item, dict) else {} for item in lines]

    words = sorted(edl.words, key=lambda w: w.start)
    checked: list[dict[str, Any]] = []
    for number, item in enumerate(requested, 1):
        text = " ".join(str(item.get("text") or "").split())
        if not text:
            return edl, _unchanged(
                tool, f"New line {number} has no words. Every line needs something to say.", args
            )
        try:
            which = int(item["line"]) if item.get("line") is not None else None
            start, end = (0.0, 0.0) if which is not None else (float(item["start"]), float(item["end"]))
        except (KeyError, TypeError, ValueError):
            return edl, _unchanged(tool, f"New line {number} does not say when it is heard.", args)
        if which is not None:
            position = _position(len(listed), which)
            if position is None:
                return edl, _unchanged(
                    tool, f"There is no {_nth(which, 'narration line')}.", args
                )
            start, end = listed[position].start, listed[position].end
        else:
            start, end = _snap_to_lines(start, end, listed)
            start, end = _fit_stretch_to_words(start, end, words)
            start, end = _clamp(start, 0.0, duration), _clamp(end, 0.0, duration)
        if end - start < 0.05:
            return edl, _unchanged(
                tool,
                f"New line {number} is placed outside the video, which is {_clock(duration)} long.",
                args,
            )
        checked.append({"start": round(start, 3), "end": round(end, 3), "text": text})

    checked.sort(key=lambda item: (item["start"], item["end"]))
    for before, after in zip(checked, checked[1:]):
        if after["start"] < before["end"] - 0.001:
            return edl, _unchanged(
                tool,
                f"The new lines at {_clock(before['start'])} and {_clock(after['start'])} "
                "overlap. Each line needs its own stretch of the video.",
                args,
            )
    return edl, ToolActionResult(
        tool=tool,
        summary=f"Rewrite {_count(len(checked), 'narration line')}.",
        args={**args, "lines": checked},
        changed=False,
        pending=True,
    )


def cannot_apply(
    edl: ProjectEDL, part: str = "", reason: str = "", suggestion: str = ""
) -> tuple[ProjectEDL, ToolActionResult]:
    """Record a part of the instruction the model could not turn into an edit."""
    clean = {
        "part": " ".join(str(part).split()),
        "reason": " ".join(str(reason).split()),
        "suggestion": " ".join(str(suggestion).split()),
    }
    return edl, _unchanged(
        "cannot_apply", clean["reason"] or "Could not tell what was meant.", clean
    )


def set_sound(edl: ProjectEDL, **changes: Any) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl, summary, args, changed = apply_sound_change(edl, **changes)
    return new_edl, ToolActionResult("set_sound", summary, args, changed)


TOOL_FUNCS: dict[str, Callable[..., tuple[ProjectEDL, ToolActionResult]]] = {
    "tighten_pacing": tighten_pacing,
    "restore_all_cuts": restore_all_cuts,
    "cut_words_matching": cut_words_matching,
    "cut_time_range": cut_time_range,
    "set_pauses_mode": set_pauses_mode,
    "set_silence_threshold": set_silence_threshold,
    "set_backdrop": set_backdrop,
    "set_backdrop_color": set_backdrop_color,
    "set_aspect_ratio": set_aspect_ratio,
    "set_framing": set_framing,
    "set_theme": set_theme,
    "set_look": set_look,
    "set_captions": set_captions,
    "set_cursor": set_cursor,
    "add_zoom": add_zoom,
    "set_zoom_scale": set_zoom_scale,
    "clear_zooms": clear_zooms,
    "add_chapter": add_chapter,
    "remove_chapter": remove_chapter,
    "fit_to_duration": fit_to_duration,
    "auto_chapters": auto_chapters,
    "polish_demo": polish_demo,
    "restore_cut": restore_cut,
    "cut_fillers": cut_fillers,
    "zoom_on_words": zoom_on_words,
    "update_zoom": update_zoom,
    "remove_zoom": remove_zoom,
    "adjust_zoom_scales": adjust_zoom_scales,
    "update_chapter": update_chapter,
    "clear_chapters": clear_chapters,
    "rewrite_narration": rewrite_narration,
    "set_sound": set_sound,
    "cannot_apply": cannot_apply,
}


def _card_tool(name: str) -> Callable[..., tuple[ProjectEDL, ToolActionResult]]:
    def run(edl: ProjectEDL, **arguments: Any) -> tuple[ProjectEDL, ToolActionResult]:
        new_edl, outcome = CARD_TOOLS[name](edl, **arguments)
        return new_edl, ToolActionResult(
            tool=name, summary=outcome.summary, args=outcome.args, changed=outcome.changed
        )

    return run


TOOL_FUNCS.update({name: _card_tool(name) for name in CARD_TOOLS})


def _schema(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


TOOL_SCHEMAS: list[dict[str, Any]] = [
    _schema("set_sound", SET_SOUND_DESCRIPTION, SET_SOUND_PROPERTIES, []),
    _schema(
        "tighten_pacing",
        "Make the whole video move faster: turn on every suggested cut and cut "
        "shorter pauses. Use for 'it drags', 'too slow', 'make it snappier', "
        "'less boring'.",
        {},
        [],
    ),
    _schema(
        "restore_all_cuts",
        "Put back everything that was cut, so the video plays at its full "
        "length. Use only when the user asks to undo every cut.",
        {},
        [],
    ),
    _schema(
        "cut_words_matching",
        "Cut every place a word or phrase is spoken. A single word matches "
        "whole words only. Use for 'cut the word basically' or 'remove every "
        "time I say you know'. To cut one moment, use cut_time_range instead.",
        {"query": {"type": "string", "description": "Word or phrase to remove, as spoken."}},
        ["query"],
    ),
    _schema(
        "cut_time_range",
        "Remove one stretch of the recording. Use for 'cut from 0:02 to 0:04', "
        "'skip the first two seconds' (start 0), 'lose everything after 0:15' "
        "(end is the source duration), and for a moment the user describes: "
        "take the times of its first and last words from the transcript.",
        {
            "start": {"type": "number", "description": "Where the cut starts, in seconds."},
            "end": {"type": "number", "description": "Where the cut ends, in seconds."},
        },
        ["start", "end"],
    ),
    _schema(
        "set_pauses_mode",
        "Choose what happens to pauses (silent gaps, dead air): 'cut' removes "
        "them, 'speedup' plays them fast.",
        {
            "mode": {"type": "string", "enum": ["cut", "speedup"]},
            "speed": {"type": "number", "description": "Playback speed for fast-forward mode (1.5-4.0)."},
        },
        ["mode"],
    ),
    _schema(
        "set_silence_threshold",
        "Set how long a silent gap must be, in seconds, before it counts as a "
        "pause. A lower value treats shorter gaps as pauses.",
        {"seconds": {"type": "number", "description": "Threshold in seconds (0.25-2.0)."}},
        ["seconds"],
    ),
    _schema(
        "set_backdrop",
        "Change what shows behind the recording to a named preset. For a "
        "colour or mood, pick the closest preset (green: solid-forest, dark: "
        "clean-dark, light: mist).",
        {"backdrop": {"type": "string", "enum": list(BACKDROPS)}},
        ["backdrop"],
    ),
    _schema(
        "set_backdrop_color",
        "Set what shows behind the recording to an exact colour: one hex "
        "colour for a solid fill, or two for a gradient. Use when no preset "
        "is close to what the user asked for.",
        {
            "color": {"type": "string", "description": "Hex color, e.g. #0f172a."},
            "color2": {"type": "string", "description": "Optional second hex color for a gradient."},
            "angle": {"type": "integer", "description": "Gradient angle in degrees (0-360)."},
        },
        ["color"],
    ),
    _schema(
        "set_aspect_ratio",
        "Set the shape of the final video: 16:9 is wide (desktop, YouTube), "
        "9:16 is tall (phones, reels, stories), 1:1 is square.",
        {"ratio": {"type": "string", "enum": list(ASPECT_RATIOS)}},
        ["ratio"],
    ),
    _schema(
        "set_framing",
        "Change how the recording sits in the frame. padding is the space "
        "around it, cornerRadius rounds its corners (0 is sharp), shadow turns "
        "the drop shadow on or off and shadowStrength sets how dark it is. "
        "accentColor is the one highlight color of the whole video and "
        "headingFont is the font of chapter title cards. Pass only the values "
        "the user asked to change. For 'more' or 'less', work from the "
        "current values.",
        {
            "padding": {"type": "integer", "description": "Padding in pixels (0-160)."},
            "cornerRadius": {"type": "integer", "description": "Corner radius in pixels (0-48)."},
            "shadow": {"type": "boolean", "description": "Whether to show the drop shadow."},
            "shadowStrength": {
                "type": "number",
                "description": (
                    "How dark the drop shadow is, from 0 (none) to 1 (darkest). "
                    "0.5 is the normal shadow, 0.3 is soft."
                ),
            },
            "accentColor": {
                "type": "string",
                "description": (
                    "Accent color as #rrggbb, or 'default' for none. The spoken "
                    "word in captions follows it unless the captions have "
                    "their own accentColor."
                ),
            },
            "headingFont": {
                "type": "string",
                "enum": list(CAPTION_FONT_CHOICES),
                "description": "Font of chapter title cards. The ids are the caption fonts.",
            },
        },
        [],
    ),
    _schema(
        "set_theme",
        "Restyle the whole video at once with a named theme. A theme sets the "
        "backdrop, padding, corners, shadow, caption style and colors, accent "
        "color and heading font, and leaves everything else alone. Each value "
        "can still be changed afterwards. Pick the theme whose description is "
        "closest to what the user asked for: 'make it look clean and light' is "
        "clean-light, 'something dark and techy' is terminal.",
        {
            "theme": {
                "type": "string",
                "enum": list(THEME_IDS),
                "description": " ".join(
                    f"{item['id']}: {item['hint']}." for item in THEMES
                ),
            }
        },
        ["theme"],
    ),
    _schema(
        "set_look",
        "Adjust the picture of the recording itself (its lighting and color), "
        "not the backdrop. Every value is 0 when untouched. Pass preset for a "
        "named look, a plain value to set an amount, or a By value to nudge it "
        "from where it is now: 'warmer' is warmthBy 0.2, 'a bit more "
        "contrast' is contrastBy 0.1, 'much brighter' is brightnessBy 0.4, "
        "'cooler', 'darker' and 'less saturated' are negative. 'black and "
        "white' is the black-and-white preset. 'reset the look' is reset true.",
        {
            "preset": {
                "type": "string",
                "enum": list(LOOK_PRESET_IDS),
                "description": "A named look. It replaces all five values. "
                + " ".join(f"{item['id']}: {item['hint'].lower()}." for item in LOOK_PRESETS),
            },
            "reset": {"type": "boolean", "description": "Put all five values back to 0."},
            "brightness": {"type": "number", "description": "-1 (darker) to 1 (brighter)."},
            "contrast": {"type": "number", "description": "-1 (flatter) to 1 (more contrast)."},
            "saturation": {
                "type": "number",
                "description": "-1 (black and white) to 1 (twice as colorful).",
            },
            "warmth": {"type": "number", "description": "-1 (cool, blue) to 1 (warm, orange)."},
            "vignette": {
                "type": "number",
                "description": "0 (none) to 1 (dark corners). 0.4 is a clear vignette.",
            },
            "brightnessBy": {"type": "number", "description": "Amount to add to brightness."},
            "contrastBy": {"type": "number", "description": "Amount to add to contrast."},
            "saturationBy": {"type": "number", "description": "Amount to add to saturation."},
            "warmthBy": {"type": "number", "description": "Amount to add to warmth."},
            "vignetteBy": {"type": "number", "description": "Amount to add to the vignette."},
        },
        [],
    ),
    _schema(
        "set_captions",
        "Change the captions: turn them on or off, move them, pick a style, "
        "or change the font, size, colors and capitals. Pass only the values "
        "the user asked to change. For 'bigger' or 'smaller' by an amount, "
        "work from the current scale.",
        {
            "enabled": {"type": "boolean"},
            "position": {"type": "string", "enum": list(CAPTION_POSITIONS)},
            "size": {"type": "string", "enum": list(CAPTION_SIZES)},
            "highlight": {"type": "boolean", "description": "Highlight the word being spoken."},
            "preset": {
                "type": "string",
                "enum": list(CAPTION_PRESETS),
                "description": (
                    "Caption style. "
                    "pill: text in a dark rounded box (the default look). "
                    "minimal: plain white text with a soft shadow, no box. "
                    "outline: bold text with a dark stroke, no box. "
                    "band: a translucent bar across the full width behind the text. "
                    "karaoke: words fill with the accent color as they are spoken, the rest dimmed. "
                    "pop: large bold text, one or two words at a time, the spoken word emphasized."
                ),
            },
            "font": {
                "type": "string",
                "enum": list(CAPTION_FONT_CHOICES),
                "description": (
                    "Caption font. default: the font the style comes with. "
                    + " ".join(
                        f"{font['id']}: {font['hint'].lower()}." for font in CAPTION_FONTS
                    )
                ),
            },
            "scale": {
                "type": "number",
                "description": (
                    f"Text size as a multiple of the small, medium or large size "
                    f"({CAPTION_SCALE_MIN:g}-{CAPTION_SCALE_MAX:g}). 1 is normal, "
                    "1.2 is 20% bigger, 0.8 is 20% smaller."
                ),
            },
            "textColor": {
                "type": "string",
                "description": "Text color as #rrggbb, or 'default' for the style's own color.",
            },
            "accentColor": {
                "type": "string",
                "description": (
                    "Color of the word being spoken as #rrggbb, or 'default'. "
                    "It is the fill in karaoke and the highlight box in pill."
                ),
            },
            "boxColor": {
                "type": "string",
                "description": (
                    "Color of the box behind the text as #rrggbb, or 'default'. "
                    "Only pill and band have a box."
                ),
            },
            "boxOpacity": {
                "type": "number",
                "description": "How solid the box is, from 0 (clear) to 1 (solid).",
            },
            "uppercase": {"type": "boolean", "description": "Show the text in capital letters."},
            "reset": {
                "type": "boolean",
                "description": (
                    "True puts font, size, colors and capitals back to the "
                    "style's own look. The style, position and on/off stay."
                ),
            },
        },
        [],
    ),
    _schema(
        "set_cursor",
        "Change the mouse pointer drawn over the recording: show or hide it, "
        "or change its shape, size, color, the effect shown on each click, how "
        "smooth its path is and whether it hides while it is still. Pass only "
        "the values the user asked to change. Only generated walkthroughs "
        "have a recorded pointer.",
        {
            "visible": {"type": "boolean", "description": "False hides the pointer."},
            "shape": {
                "type": "string",
                "enum": list(CURSOR_SHAPE_IDS),
                "description": (
                    "arrow: the usual pointer. hand: a pointing hand. "
                    "dot: a filled circle. ring: a hollow circle."
                ),
            },
            "size": {
                "type": "number",
                "description": (
                    f"Size as a multiple of the normal size ({CURSOR_SIZE_MIN:g}-"
                    f"{CURSOR_SIZE_MAX:g}). 1 is normal, 1.5 is half as big again. "
                    "For 'bigger' or 'smaller', work from the current size."
                ),
            },
            "color": {
                "type": "string",
                "description": "Pointer color as #rrggbb, or 'default' for the shape's own color.",
            },
            "clickEffect": {
                "type": "string",
                "enum": list(CLICK_EFFECT_IDS),
                "description": (
                    "What appears where the pointer clicks. ripple: a filled "
                    "circle that spreads out. ring: a hollow circle that "
                    "spreads out. none: nothing."
                ),
            },
            "clickColor": {
                "type": "string",
                "description": "Color of the click effect as #rrggbb, or 'default'.",
            },
            "smoothing": {
                "type": "number",
                "description": (
                    "How much the pointer's path is eased, from 0 (exactly as "
                    "recorded) to 1 (smoothest)."
                ),
            },
            "hideWhenIdle": {
                "type": "boolean",
                "description": (
                    "True hides the pointer after about two seconds without "
                    "movement and shows it again when it moves."
                ),
            },
            "reset": {
                "type": "boolean",
                "description": (
                    "True puts shape, size, colors, click effect and smoothing "
                    "back to their defaults. Shown or hidden stays."
                ),
            },
        },
        [],
    ),
    _schema(
        "add_zoom",
        "Add a zoom: the camera moves in on the screen from start to end. "
        "When the user names a moment, take its times from the transcript.",
        {
            "start": {"type": "number", "description": "Start time in seconds."},
            "end": {"type": "number", "description": "End time in seconds."},
            "targetX": {"type": "number", "description": "Horizontal focus 0-1 (default 0.5)."},
            "targetY": {"type": "number", "description": "Vertical focus 0-1 (default 0.5)."},
            "scale": {"type": "number", "description": "Zoom scale 1-3 (default 1.75)."},
        },
        ["start", "end"],
    ),
    _schema(
        "set_zoom_scale",
        "Set how far every zoom moves in. 1.0 is no zoom, 2.0 is twice as "
        "close. To change one zoom, use update_zoom.",
        {"scale": {"type": "number", "description": "Zoom scale 1-3."}},
        ["scale"],
    ),
    _schema("clear_zooms", "Remove every zoom. To remove one, use remove_zoom.", {}, []),
    _schema(
        "add_chapter",
        "Add a chapter: a title card shown at a moment in the video to mark "
        "the start of a section.",
        {
            "time": {"type": "number", "description": "Chapter time in seconds."},
            "title": {"type": "string", "description": "Chapter title."},
            "durationSec": {"type": "number", "description": "Title card duration 1-6s (default 2.6)."},
        },
        ["time", "title"],
    ),
    _schema(
        "remove_chapter",
        "Remove one chapter, picked by its title or its number in the chapters "
        "list. Leave query_or_index out to remove the last one. To remove "
        "every chapter, use clear_chapters.",
        {
            "query_or_index": {
                "anyOf": [{"type": "string"}, {"type": "integer"}, {"type": "null"}],
                "description": "Chapter title, chapter number, or null for the last chapter.",
            }
        },
        [],
    ),
    _schema(
        "fit_to_duration",
        "Shorten the video to fit a target length by cutting more pauses. "
        "Use for 'make it 30 seconds' or 'get it under a minute'.",
        {"targetSec": {"type": "number", "description": "Target duration in seconds."}},
        ["targetSec"],
    ),
    _schema(
        "auto_chapters",
        "Split the video into sections with title cards, replacing any "
        "chapters already there. "
        "Pass explicit chapters with times and titles grounded in the transcript "
        "for semantic titles, or omit chapters to let the deterministic segmenter "
        "pick well-spaced anchors.",
        {
            "maxChapters": {
                "type": "integer",
                "description": "Maximum chapters to generate (2-8, default 5).",
            },
            "chapters": {
                "type": "array",
                "description": "Optional explicit chapters [{time, title}].",
                "items": {
                    "type": "object",
                    "properties": {
                        "time": {"type": "number", "description": "Source time in seconds."},
                        "title": {"type": "string", "description": "2-4 word chapter title."},
                    },
                    "required": ["time", "title"],
                },
            },
        },
        [],
    ),
    _schema(
        "polish_demo",
        "One-click demo polish: tighten pacing, apply clean studio framing and "
        "captions, and auto-generate chapter markers.",
        {
            "maxChapters": {
                "type": "integer",
                "description": "Maximum auto chapters to generate (2-8, default 4).",
            },
        },
        [],
    ),
    _schema(
        "restore_cut",
        "Put back one stretch that was cut. Use for 'restore the cut at 0:02', "
        "'put back what you removed at 2 seconds', 'undo the second cut'. "
        "Pick the cut by index or by time.",
        {
            "index": {
                "type": "integer",
                "description": "The cut's number in the cuts list (-1 for the last).",
            },
            "time": {"type": "number", "description": "Any second inside that cut."},
        },
        [],
    ),
    _schema(
        "cut_fillers",
        "Cut the filler sounds in the transcript: um, uh, erm, and a "
        "stand-alone 'you know' or 'I mean'. Use for 'remove filler words' or "
        "'get rid of the ums and ahs'.",
        {},
        [],
    ),
    _schema(
        "zoom_on_words",
        "Add a zoom over the moment a word or phrase is spoken, using its "
        "timing in the transcript. Use for 'zoom in on the click' or 'get "
        "closer when I say dashboard'.",
        {
            "query": {"type": "string", "description": "The word or phrase, as spoken."},
            "scale": {"type": "number", "description": "Zoom scale 1-3 (default 1.75)."},
        },
        ["query"],
    ),
    _schema(
        "update_zoom",
        "Change one zoom: its start, its end or its scale. Pick the zoom by "
        "index or by time, and pass only the values to change.",
        {
            "index": {
                "type": "integer",
                "description": "The zoom's number in the zooms list (-1 for the last).",
            },
            "time": {"type": "number", "description": "Any second inside that zoom."},
            "start": {"type": "number", "description": "New start in seconds."},
            "end": {"type": "number", "description": "New end in seconds."},
            "scale": {"type": "number", "description": "New zoom scale 1-3."},
        },
        [],
    ),
    _schema(
        "remove_zoom",
        "Remove one zoom, picked by index or by time, and leave the others.",
        {
            "index": {
                "type": "integer",
                "description": "The zoom's number in the zooms list (-1 for the last).",
            },
            "time": {"type": "number", "description": "Any second inside that zoom."},
        },
        [],
    ),
    _schema(
        "adjust_zoom_scales",
        "Make every zoom a step gentler or a step stronger. Use for 'make the "
        "zooms subtler', 'zoom in less', 'stronger zooms'.",
        {
            "direction": {"type": "string", "enum": ["subtler", "stronger"]},
            "step": {"type": "number", "description": "Scale step (default 0.25)."},
        },
        ["direction"],
    ),
    _schema(
        "update_chapter",
        "Rename or move one chapter and leave the others. Pick it by its "
        "title or its number in the chapters list.",
        {
            "query_or_index": {
                "anyOf": [{"type": "string"}, {"type": "integer"}],
                "description": "Chapter title or chapter number.",
            },
            "title": {"type": "string", "description": "New title, when renaming."},
            "time": {"type": "number", "description": "New time in seconds, when moving."},
        },
        ["query_or_index"],
    ),
    _schema("clear_chapters", "Remove every chapter.", {}, []),
    _schema(
        "rewrite_narration",
        "Change what the narrator says. Each new line replaces everything "
        "said in its stretch of the video and is voiced again. For 'rewrite "
        "the script' or 'the narration is clumsy, fix it', send a new line for "
        "every line in the Narration lines list. For 'change what I say at "
        "0:05 to ...', 'say X instead of Y', 'fix the typo in the second "
        "line', 'make the intro line punchier', 'translate the narration to "
        "French' or 'make it sound friendlier', send only the lines that "
        "change. Keep each line in the start and end listed for it, and short "
        f"enough to say there: about {NARRATION_WORDS_PER_SEC:g} words for each second, "
        "and no more than the word count listed for the line. When the user "
        "gives the new wording, use it exactly as typed.",
        {
            "lines": {
                "type": "array",
                "description": "The new lines. Their stretches must not overlap.",
                "items": {
                    "type": "object",
                    "properties": {
                        "start": {
                            "type": "number",
                            "description": "Where the line starts, in seconds.",
                        },
                        "end": {
                            "type": "number",
                            "description": "Where the line ends, in seconds.",
                        },
                        "text": {
                            "type": "string",
                            "description": "What the narrator says, as plain spoken words.",
                        },
                    },
                    "required": ["start", "end", "text"],
                },
            }
        },
        ["lines"],
    ),
    _schema(
        "cannot_apply",
        "Report a part of the instruction that asks for an edit you cannot "
        "make, because you cannot tell what is meant or no tool does it. Call "
        "this instead of guessing. Still apply the parts you do understand.",
        {
            "part": {
                "type": "string",
                "description": "The user's words that could not be applied.",
            },
            "reason": {"type": "string", "description": "One short sentence saying why."},
            "suggestion": {
                "type": "string",
                "description": "A rephrasing the user could type that would work.",
            },
        },
        ["part", "reason"],
    ),
]


# The title card tools go before cannot_apply, which stays last.
TOOL_SCHEMAS[-1:-1] = [_schema(*entry) for entry in CARD_TOOL_SCHEMAS]


def _normalize_call(call: Any) -> tuple[str, dict[str, Any]]:
    if not isinstance(call, dict):
        raise ValueError("Tool call must be an object")
    if isinstance(call.get("function"), dict):
        fn = call["function"]
        name = fn.get("name")
        raw_args = fn.get("arguments", {})
    else:
        name = call.get("name") or call.get("tool")
        raw_args = call.get("arguments", call.get("args", {}))
    if not isinstance(name, str) or not name:
        raise ValueError("Tool call missing name")
    if isinstance(raw_args, str):
        raw_args = json.loads(raw_args) if raw_args.strip() else {}
    if raw_args is None:
        raw_args = {}
    if not isinstance(raw_args, dict):
        raise ValueError("Tool arguments must be an object")
    return name, raw_args


def execute_tool_calls(
    edl: ProjectEDL, calls: list[dict[str, Any]]
) -> tuple[ProjectEDL, list[ToolActionResult]]:
    """Execute tool calls sequentially against an EDL, returning the new EDL."""
    current = edl
    actions: list[ToolActionResult] = []
    for call in calls:
        name = "unknown"
        try:
            name, args = _normalize_call(call)
            func = TOOL_FUNCS.get(name)
            if func is None:
                actions.append(
                    ToolActionResult(
                        tool=name,
                        summary=f"Unknown tool '{name}'.",
                        args=args,
                        changed=False,
                    )
                )
                continue
            updated, action = func(current, **args)
            if action.changed and updated.model_dump() == current.model_dump():
                action.changed = False
            current = updated
            actions.append(action)
        except Exception as exc:
            actions.append(
                ToolActionResult(
                    tool=name,
                    summary=f"Tool '{name}' failed: {exc}",
                    args={},
                    changed=False,
                )
            )
    return current, actions
