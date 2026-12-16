from __future__ import annotations

from typing import Literal

from ..models import ProjectEDL
from .analyzer import PlaybackSpan, compute_playback_spans

CUE_MAX_GAP_SEC = 0.7
_SENTENCE_END_PUNCT = frozenset(".!?")


def remap_source_time(t: float, spans: list[PlaybackSpan]) -> float | None:
    """Map a source timestamp to its exact edited output timestamp.

    Returns ``None`` when ``t`` falls inside a removed gap or a muted span.
    Non-muted spans are compressed by their playback speed
    (``(span.end - span.start) / span.speed``).
    """
    output_cursor = 0.0
    total_spans = len(spans)
    for index, span in enumerate(spans):
        span_duration = max(0.0, span.end - span.start)
        rate = max(span.speed, 1e-6)
        output_duration = span_duration / rate

        if span.start <= t < span.end:
            if span.muted:
                return None
            return output_cursor + (t - span.start) / rate

        # Exact right edge: only resolve here when no following span starts
        # at the same source time (contiguous spans continue to the next one).
        if t == span.end and (
            index + 1 >= total_spans or spans[index + 1].start > span.end
        ):
            if span.muted:
                return None
            return output_cursor + output_duration

        output_cursor += output_duration
    return None


def _remap_words(
    edl: ProjectEDL, spans: list[PlaybackSpan]
) -> list[tuple[float, float, str]]:
    remapped: list[tuple[float, float, str]] = []
    for word in sorted(edl.words, key=lambda item: item.start):
        if word.cut:
            continue
        text = word.text.strip()
        if not text:
            continue
        start = remap_source_time(word.start, spans)
        if start is None:
            continue
        end = remap_source_time(word.end, spans)
        if end is None:
            end = start + max(0.0, word.end - word.start)
        if end < start:
            end = start
        remapped.append((start, end, text))
    remapped.sort(key=lambda item: item[0])
    return remapped


def _group_cues(
    words: list[tuple[float, float, str]], max_words: int
) -> list[list[tuple[float, float, str]]]:
    cue_limit = max(1, int(max_words))
    cues: list[list[tuple[float, float, str]]] = []
    current: list[tuple[float, float, str]] = []
    for word in words:
        if current:
            prev = current[-1]
            gap = word[0] - prev[1]
            ends_sentence = bool(prev[2]) and prev[2][-1] in _SENTENCE_END_PUNCT
            if len(current) >= cue_limit or ends_sentence or gap > CUE_MAX_GAP_SEC:
                cues.append(current)
                current = []
        current.append(word)
    if current:
        cues.append(current)
    return cues


def _format_timestamp(seconds: float, separator: str) -> str:
    total_ms = max(0, int(round(seconds * 1000.0)))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{millis:03d}"


def _render(
    cues: list[list[tuple[float, float, str]]],
    fmt: Literal["srt", "vtt"],
) -> str:
    separator = "," if fmt == "srt" else "."
    blocks: list[str] = []
    for index, cue in enumerate(cues, start=1):
        start = cue[0][0]
        end = cue[-1][1]
        if end < start:
            end = start
        timing = (
            f"{_format_timestamp(start, separator)} --> "
            f"{_format_timestamp(end, separator)}"
        )
        text = " ".join(item[2] for item in cue)
        if fmt == "srt":
            blocks.append(f"{index}\n{timing}\n{text}")
        else:
            blocks.append(f"{timing}\n{text}")

    if fmt == "srt":
        return "\n\n".join(blocks) + ("\n" if blocks else "")

    if not blocks:
        return "WEBVTT\n"
    return "WEBVTT\n\n" + "\n\n".join(blocks) + "\n"


def export_subtitles(
    edl: ProjectEDL,
    fmt: Literal["srt", "vtt"] = "srt",
    max_words: int = 6,
) -> str:
    """Export time-remapped SRT or WebVTT subtitles for the edited timeline."""
    spans = compute_playback_spans(
        edl.source.duration,
        edl.cuts,
        edl.style.silenceMode,
        edl.style.silenceSpeed,
    )
    words = _remap_words(edl, spans)
    if not words:
        return "" if fmt == "srt" else "WEBVTT\n"
    cues = _group_cues(words, max_words)
    return _render(cues, fmt)
