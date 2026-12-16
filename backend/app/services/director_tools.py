from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Literal

from ..models import ChapterMarker, CutSegment, ProjectEDL, TranscriptWord, ZoomKeyframe
from .analyzer import compute_playback_spans, rebuild_silence_cuts

BACKDROPS = ("midnight-indigo", "ember-slate", "emerald-dusk", "clean-dark")
ASPECT_RATIOS = ("16:9", "16:10", "4:3")
CAPTION_POSITIONS = ("bottom", "top")
PAUSE_MODES = ("cut", "speedup")

_NON_WORD_RE = re.compile(r"[^\w']+")


@dataclass
class ToolActionResult:
    tool: str
    summary: str
    args: dict[str, Any]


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
    new_edl.cuts = [
        cut.model_copy(update={"enabled": False}) for cut in new_edl.cuts
    ]
    new_edl.words = _sync_words(new_edl.words, new_edl.cuts)
    return new_edl, ToolActionResult(
        tool="restore_all_cuts",
        summary=f"Restored all cuts ({restored} cut segment(s) disabled).",
        args={"restored": restored},
    )


def cut_words_matching(
    edl: ProjectEDL, query: str
) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    clean_query = query.strip()
    query_tokens = [_norm(token) for token in clean_query.split() if _norm(token)]
    if not query_tokens:
        return edl, ToolActionResult(
            tool="cut_words_matching",
            summary="No search query supplied.",
            args={"query": query, "matched": 0},
        )

    words = sorted(new_edl.words, key=lambda w: w.start)
    matched_indices: list[int] = []
    if len(query_tokens) == 1:
        needle = query_tokens[0]
        matched_indices = [
            idx for idx, word in enumerate(words) if needle in _norm(word.text)
        ]
    else:
        tokens = [_norm(word.text) for word in words]
        size = len(query_tokens)
        for idx in range(len(tokens) - size + 1):
            if tokens[idx : idx + size] == query_tokens:
                matched_indices.extend(range(idx, idx + size))

    if not matched_indices:
        return edl, ToolActionResult(
            tool="cut_words_matching",
            summary=f"No words matched '{clean_query}'.",
            args={"query": clean_query, "matched": 0},
        )

    # Group consecutive matched words into contiguous cut segments.
    runs: list[list[int]] = []
    for idx in sorted(set(matched_indices)):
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
        summary=f"Cut {matched_count} word(s) matching '{clean_query}'.",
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
            summary=f"Invalid time range {start}-{end}s; nothing cut.",
            args={"start": start, "end": end},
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
        summary=f"Cut {clamped_start:.2f}s to {clamped_end:.2f}s.",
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
    backdrop: Literal["midnight-indigo", "ember-slate", "emerald-dusk", "clean-dark"],
) -> tuple[ProjectEDL, ToolActionResult]:
    if backdrop not in BACKDROPS:
        raise ValueError(f"Unsupported backdrop '{backdrop}'")
    new_edl = edl.model_copy(deep=True)
    new_edl.style.backdrop = backdrop
    return new_edl, ToolActionResult(
        tool="set_backdrop",
        summary=f"Backdrop set to {backdrop}.",
        args={"backdrop": backdrop},
    )


def set_aspect_ratio(
    edl: ProjectEDL, ratio: Literal["16:9", "16:10", "4:3"]
) -> tuple[ProjectEDL, ToolActionResult]:
    if ratio not in ASPECT_RATIOS:
        raise ValueError(f"Unsupported aspect ratio '{ratio}'")
    new_edl = edl.model_copy(deep=True)
    new_edl.style.aspectRatio = ratio
    return new_edl, ToolActionResult(
        tool="set_aspect_ratio",
        summary=f"Aspect ratio set to {ratio}.",
        args={"ratio": ratio},
    )


def set_framing(
    edl: ProjectEDL,
    padding: int | None = None,
    cornerRadius: int | None = None,
    shadow: bool | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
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
    if not applied:
        return edl, ToolActionResult(
            tool="set_framing",
            summary="No framing changes supplied.",
            args={},
        )
    parts = [f"{key}={value}" for key, value in applied.items()]
    return new_edl, ToolActionResult(
        tool="set_framing",
        summary=f"Framing updated: {', '.join(parts)}.",
        args=applied,
    )


def set_captions(
    edl: ProjectEDL,
    enabled: bool | None = None,
    position: Literal["bottom", "top"] | None = None,
) -> tuple[ProjectEDL, ToolActionResult]:
    if position is not None and position not in CAPTION_POSITIONS:
        raise ValueError(f"Unsupported caption position '{position}'")
    new_edl = edl.model_copy(deep=True)
    applied: dict[str, Any] = {}
    if enabled is not None:
        new_edl.style.captions.enabled = bool(enabled)
        applied["enabled"] = bool(enabled)
    if position is not None:
        new_edl.style.captions.position = position
        applied["position"] = position
    if not applied:
        return edl, ToolActionResult(
            tool="set_captions",
            summary="No caption changes supplied.",
            args={},
        )
    if "enabled" in applied:
        status = "enabled" if applied["enabled"] else "disabled"
        summary = f"Captions {status}"
        if "position" in applied:
            summary += f" at {applied['position']}"
        summary += "."
    else:
        summary = f"Captions moved to {applied['position']}."
    return new_edl, ToolActionResult(
        tool="set_captions", summary=summary, args=applied
    )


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
        raise ValueError(f"Invalid zoom range {start}-{end}s")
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
            f"Added {keyframe.scale:.2f}x zoom from {clamped_start:.2f}s "
            f"to {clamped_end:.2f}s."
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
            summary="No zoom keyframes to scale.",
            args={"scale": clamped, "index": index, "updated": 0},
        )
    if index is not None:
        if index < 0 or index >= len(new_edl.zoomKeyframes):
            return edl, ToolActionResult(
                tool="set_zoom_scale",
                summary=f"Zoom index {index} is out of range.",
                args={"scale": clamped, "index": index, "updated": 0},
            )
        targets = [index]
    else:
        targets = list(range(len(new_edl.zoomKeyframes)))
    for idx in targets:
        new_edl.zoomKeyframes[idx] = new_edl.zoomKeyframes[idx].model_copy(
            update={"scale": clamped}
        )
    scope = f"zoom #{index}" if index is not None else "all zooms"
    return new_edl, ToolActionResult(
        tool="set_zoom_scale",
        summary=f"Set {scope} scale to {clamped:.2f}x.",
        args={"scale": clamped, "index": index, "updated": len(targets)},
    )


def clear_zooms(edl: ProjectEDL) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    removed = len(new_edl.zoomKeyframes)
    new_edl.zoomKeyframes = []
    return new_edl, ToolActionResult(
        tool="clear_zooms",
        summary=f"Cleared {removed} zoom keyframe(s).",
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
        summary=f"Added chapter '{chapter.title}' at {chapter.time:.2f}s.",
        args={"time": chapter.time, "title": chapter.title, "durationSec": chapter.durationSec},
    )


def remove_chapter(
    edl: ProjectEDL, query_or_index: str | int | None = None
) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    if not new_edl.chapters:
        return edl, ToolActionResult(
            tool="remove_chapter",
            summary="No chapters to remove.",
            args={"query_or_index": query_or_index},
        )

    target_index: int | None = None
    if query_or_index is None:
        target_index = len(new_edl.chapters) - 1
    elif isinstance(query_or_index, int):
        # 1-based index for natural-language parity ("remove chapter 2").
        candidate = query_or_index - 1
        if 0 <= candidate < len(new_edl.chapters):
            target_index = candidate
    else:
        raw = str(query_or_index).strip()
        if raw.isdigit():
            candidate = int(raw) - 1
            if 0 <= candidate < len(new_edl.chapters):
                target_index = candidate
        else:
            needle = raw.lower()
            for idx, chapter in enumerate(new_edl.chapters):
                if needle and needle in chapter.title.lower():
                    target_index = idx
                    break

    if target_index is None:
        return edl, ToolActionResult(
            tool="remove_chapter",
            summary=f"No chapter matched {query_or_index!r}.",
            args={"query_or_index": query_or_index},
        )

    removed = new_edl.chapters.pop(target_index)
    return new_edl, ToolActionResult(
        tool="remove_chapter",
        summary=f"Removed chapter '{removed.title}'.",
        args={"query_or_index": query_or_index, "title": removed.title},
    )


def fit_to_duration(
    edl: ProjectEDL, targetSec: float
) -> tuple[ProjectEDL, ToolActionResult]:
    new_edl = edl.model_copy(deep=True)
    target = int(round(_clamp(float(targetSec), 15.0, 600.0)))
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


TOOL_FUNCS: dict[str, Callable[..., tuple[ProjectEDL, ToolActionResult]]] = {
    "tighten_pacing": tighten_pacing,
    "restore_all_cuts": restore_all_cuts,
    "cut_words_matching": cut_words_matching,
    "cut_time_range": cut_time_range,
    "set_pauses_mode": set_pauses_mode,
    "set_silence_threshold": set_silence_threshold,
    "set_backdrop": set_backdrop,
    "set_aspect_ratio": set_aspect_ratio,
    "set_framing": set_framing,
    "set_captions": set_captions,
    "add_zoom": add_zoom,
    "set_zoom_scale": set_zoom_scale,
    "clear_zooms": clear_zooms,
    "add_chapter": add_chapter,
    "remove_chapter": remove_chapter,
    "fit_to_duration": fit_to_duration,
}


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
    _schema("tighten_pacing", "Tighten the edit pacing: enable all cuts and cut shorter pauses.", {}, []),
    _schema("restore_all_cuts", "Restore all cuts, returning the video to its original length.", {}, []),
    _schema(
        "cut_words_matching",
        "Cut all transcript words or phrases matching the query.",
        {"query": {"type": "string", "description": "Word or phrase to remove."}},
        ["query"],
    ),
    _schema(
        "cut_time_range",
        "Cut a manual time range from the source video.",
        {
            "start": {"type": "number", "description": "Range start in seconds."},
            "end": {"type": "number", "description": "Range end in seconds."},
        },
        ["start", "end"],
    ),
    _schema(
        "set_pauses_mode",
        "Choose whether pauses are cut or fast-forwarded.",
        {
            "mode": {"type": "string", "enum": ["cut", "speedup"]},
            "speed": {"type": "number", "description": "Playback speed for fast-forward mode (1.5-4.0)."},
        },
        ["mode"],
    ),
    _schema(
        "set_silence_threshold",
        "Set the minimum pause length in seconds that counts as silence.",
        {"seconds": {"type": "number", "description": "Threshold in seconds (0.25-2.0)."}},
        ["seconds"],
    ),
    _schema(
        "set_backdrop",
        "Set the studio backdrop theme.",
        {"backdrop": {"type": "string", "enum": list(BACKDROPS)}},
        ["backdrop"],
    ),
    _schema(
        "set_aspect_ratio",
        "Set the output aspect ratio.",
        {"ratio": {"type": "string", "enum": list(ASPECT_RATIOS)}},
        ["ratio"],
    ),
    _schema(
        "set_framing",
        "Adjust video framing: padding, corner radius, and shadow.",
        {
            "padding": {"type": "integer", "description": "Padding in pixels (0-160)."},
            "cornerRadius": {"type": "integer", "description": "Corner radius in pixels (0-48)."},
            "shadow": {"type": "boolean", "description": "Whether to show the drop shadow."},
        },
        [],
    ),
    _schema(
        "set_captions",
        "Enable/disable captions or move them between bottom and top.",
        {
            "enabled": {"type": "boolean"},
            "position": {"type": "string", "enum": list(CAPTION_POSITIONS)},
        },
        [],
    ),
    _schema(
        "add_zoom",
        "Add a manual zoom keyframe over a time range.",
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
        "Change the scale of all zoom keyframes or one by index.",
        {
            "scale": {"type": "number", "description": "Zoom scale 1-3."},
            "index": {"type": "integer", "description": "Optional 0-based zoom index."},
        },
        ["scale"],
    ),
    _schema("clear_zooms", "Remove all zoom keyframes.", {}, []),
    _schema(
        "add_chapter",
        "Add a chapter title card at a source time.",
        {
            "time": {"type": "number", "description": "Chapter time in seconds."},
            "title": {"type": "string", "description": "Chapter title."},
            "durationSec": {"type": "number", "description": "Title card duration 1-6s (default 2.6)."},
        },
        ["time", "title"],
    ),
    _schema(
        "remove_chapter",
        "Remove a chapter by title substring, 1-based index, or omit to remove the last one.",
        {
            "query_or_index": {
                "anyOf": [{"type": "string"}, {"type": "integer"}, {"type": "null"}],
                "description": "Title substring, 1-based chapter index, or null for last chapter.",
            }
        },
        [],
    ),
    _schema(
        "fit_to_duration",
        "Fit the edited video within a target duration in seconds.",
        {"targetSec": {"type": "number", "description": "Target duration in seconds."}},
        ["targetSec"],
    ),
]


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
                    )
                )
                continue
            current, action = func(current, **args)
            actions.append(action)
        except Exception as exc:
            actions.append(
                ToolActionResult(
                    tool=name,
                    summary=f"Tool '{name}' failed: {exc}",
                    args={},
                )
            )
    return current, actions
