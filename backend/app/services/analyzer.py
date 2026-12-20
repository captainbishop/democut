from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Literal

from ..models import CutSegment, TranscriptWord

CutReason = Literal["silence", "filler", "retake", "manual"]
RawSegment = tuple[float, float, CutReason]

SINGLE_WORD_FILLERS = frozenset(
    {"um", "uh", "uhm", "erm", "hmm", "ah", "umm", "uhh", "mm", "mmm", "hm"}
)
MULTI_WORD_FILLERS = (("you", "know"), ("i", "mean"))

RETAKE_WINDOW_SEC = 2.5
RETAKE_MIN_PHRASE_WORDS = 2
PHRASE_BREAK_GAP_SEC = 0.4
BIGRAM_ISOLATION_GAP_SEC = 0.25
BIGRAM_MAX_INTERNAL_GAP_SEC = 0.5
CONSECUTIVE_CUE_MAX_GAP_SEC = 1.0
RETAKE_LOOKBACK_MAX_WORDS = 6
RETAKE_LOOKBACK_MAX_GAP_SEC = 1.5

CORRECTION_SINGLE_CUES = frozenset({"wait", "sorry", "actually"})
CORRECTION_MULTI_CUES = (("let", "me", "redo"),)

_BREAK_PUNCT = ",.;:!?…"
_SENTENCE_END_PUNCT = ".!?…"
_NON_WORD_RE = re.compile(r"[^\w']+")


def _norm(text: str) -> str:
    return _NON_WORD_RE.sub("", text.replace("’", "'")).lower()


def _gap(prev: TranscriptWord, nxt: TranscriptWord) -> float:
    return max(0.0, nxt.start - prev.end)


def _ends_with_break(text: str) -> bool:
    stripped = text.strip()
    return bool(stripped) and stripped[-1] in _BREAK_PUNCT


def _ends_sentence(text: str) -> bool:
    stripped = text.strip()
    return bool(stripped) and stripped[-1] in _SENTENCE_END_PUNCT


def _starts_with_punct(text: str) -> bool:
    stripped = text.strip()
    return bool(stripped) and stripped[0] in _BREAK_PUNCT


def _mark_cut(
    word: TranscriptWord,
    kind: Literal["filler", "retake"],
    reason: Literal["filler", "retake"],
) -> None:
    word.kind = kind
    word.cut = True
    word.cutReason = reason


def _pair_is_isolated(words: list[TranscriptWord], index: int) -> bool:
    """True when the two words at index/index+1 form a standalone filler aside."""
    first, second = words[index], words[index + 1]
    if _gap(first, second) > BIGRAM_MAX_INTERNAL_GAP_SEC:
        return False

    left_ok = (
        index == 0
        or _gap(words[index - 1], first) >= BIGRAM_ISOLATION_GAP_SEC
        or _ends_with_break(words[index - 1].text)
        or _starts_with_punct(first.text)
    )
    right_index = index + 2
    right_ok = (
        right_index >= len(words)
        or _gap(second, words[right_index]) >= BIGRAM_ISOLATION_GAP_SEC
        or _ends_with_break(second.text)
        or _starts_with_punct(words[right_index].text)
    )
    return left_ok and right_ok


def _detect_fillers(words: list[TranscriptWord], segments: list[RawSegment]) -> None:
    tokens = [_norm(word.text) for word in words]
    index = 0
    total = len(words)
    while index < total:
        if (
            index + 1 < total
            and (tokens[index], tokens[index + 1]) in MULTI_WORD_FILLERS
            and _pair_is_isolated(words, index)
        ):
            _mark_cut(words[index], "filler", "filler")
            _mark_cut(words[index + 1], "filler", "filler")
            segments.append((words[index].start, words[index + 1].end, "filler"))
            index += 2
            continue

        if tokens[index] in SINGLE_WORD_FILLERS:
            _mark_cut(words[index], "filler", "filler")
            segments.append((words[index].start, words[index].end, "filler"))
        index += 1


def _detect_silences(
    words: list[TranscriptWord],
    duration: float,
    silence_threshold: float,
    pad_sec: float,
    segments: list[RawSegment],
) -> None:
    if duration <= 0.0:
        return

    if not words:
        if duration > silence_threshold:
            segments.append((0.0, duration, "silence"))
        return

    first, last = words[0], words[-1]

    if first.start > silence_threshold:
        cut_end = first.start - pad_sec
        if cut_end > 0.0:
            segments.append((0.0, min(cut_end, duration), "silence"))

    for prev, nxt in zip(words, words[1:]):
        if nxt.start - prev.end > silence_threshold:
            cut_start = prev.end + pad_sec
            cut_end = nxt.start - pad_sec
            if cut_end > cut_start:
                segments.append((max(0.0, cut_start), min(cut_end, duration), "silence"))

    if duration - last.end > silence_threshold:
        cut_start = last.end + pad_sec
        if cut_start < duration:
            segments.append((max(0.0, cut_start), duration, "silence"))


def _detect_repeated_retakes(
    words: list[TranscriptWord],
    tokens: list[str],
    segments: list[RawSegment],
) -> None:
    total = len(words)
    index = 0
    while index < total:
        restart_index: int | None = None
        for candidate in range(index + 1, total):
            if words[candidate].start - words[index].start > RETAKE_WINDOW_SEC:
                break
            common = 0
            while (
                index + common < total
                and candidate + common < total
                and tokens[index + common]
                and tokens[index + common] == tokens[candidate + common]
            ):
                common += 1
            if common >= RETAKE_MIN_PHRASE_WORDS and candidate >= index + common:
                restart_index = candidate
                break

        if restart_index is None:
            index += 1
            continue

        for idx in range(index, restart_index):
            _mark_cut(words[idx], "retake", "retake")
        segments.append((words[index].start, words[restart_index].start, "retake"))
        index = restart_index


def _match_correction_cue(tokens: list[str], index: int) -> int:
    if tokens[index] in CORRECTION_SINGLE_CUES:
        return 1
    for cue in CORRECTION_MULTI_CUES:
        if tuple(tokens[index : index + len(cue)]) == cue:
            return len(cue)
    return 0


def _phrase_start(words: list[TranscriptWord], cue_index: int) -> int:
    """Walk back to the start of the utterance containing the correction cue."""
    start = cue_index
    while start > 0:
        previous = words[start - 1]
        if previous.cutReason == "retake":
            break
        if _gap(previous, words[start]) > PHRASE_BREAK_GAP_SEC:
            break
        if _ends_sentence(previous.text):
            break
        start -= 1
    return start


def _detect_correction_retakes(
    words: list[TranscriptWord],
    tokens: list[str],
    segments: list[RawSegment],
) -> None:
    total = len(words)
    index = 0
    while index < total:
        if words[index].cutReason == "retake":
            index += 1
            continue

        cue_len = _match_correction_cue(tokens, index)
        if cue_len == 0:
            index += 1
            continue

        # Consecutive correction cues ("Wait, actually,") form one cue block
        # when separated by only a small pause.
        cue_end = index + cue_len
        while cue_end < total:
            next_cue_len = _match_correction_cue(tokens, cue_end)
            if next_cue_len == 0:
                break
            if _gap(words[cue_end - 1], words[cue_end]) > CONSECUTIVE_CUE_MAX_GAP_SEC:
                break
            cue_end += next_cue_len

        restart_index = cue_end
        # A retake requires an actual restarted phrase (at least 2 words) after the cue.
        if restart_index + 1 >= total:
            index += 1
            continue

        abandoned_start = _phrase_start(words, index)
        # Real Whisper output often puts a period and/or a ~0.7-1.2s pause right
        # before the correction cue, stranding the abandoned phrase on the other
        # side of the break. Look back a few words for the word that restarts
        # after the cue so the whole retake is cut as one block.
        if abandoned_start == index and index > 0:
            previous = words[index - 1]
            if _gap(previous, words[index]) <= RETAKE_LOOKBACK_MAX_GAP_SEC:
                anchor = tokens[restart_index]
                if anchor:
                    lookback_floor = max(0, index - RETAKE_LOOKBACK_MAX_WORDS)
                    for candidate in range(index - 1, lookback_floor - 1, -1):
                        if tokens[candidate] == anchor:
                            abandoned_start = candidate
                            break

        for idx in range(abandoned_start, restart_index):
            _mark_cut(words[idx], "retake", "retake")
        segments.append(
            (words[abandoned_start].start, words[restart_index].start, "retake")
        )
        index = restart_index


def analyze_transcript(
    words: list[TranscriptWord],
    duration: float,
    silence_threshold: float = 0.6,
    pad_sec: float = 0.08,
    scripted: bool = False,
) -> tuple[list[TranscriptWord], list[CutSegment]]:
    """Analyze a transcript for filler words, silences, and retakes.

    Returns cloned, annotated words plus de-duplicated ``CutSegment`` entries
    sorted by start time.

    Pass ``scripted=True`` for narration that was written rather than spoken
    off the cuff. A script has no fillers or false starts, and a phrase it
    repeats on purpose must not be cut as a retake, so only silences are
    flagged.
    """
    clamped_duration = max(0.0, float(duration))
    analyzed = [word.model_copy() for word in sorted(words, key=lambda w: w.start)]
    raw_segments: list[RawSegment] = []

    if not scripted:
        _detect_fillers(analyzed, raw_segments)
    _detect_silences(
        analyzed,
        clamped_duration,
        silence_threshold,
        pad_sec,
        raw_segments,
    )

    if not scripted:
        tokens = [_norm(word.text) for word in analyzed]
        _detect_repeated_retakes(analyzed, tokens, raw_segments)
        _detect_correction_retakes(analyzed, tokens, raw_segments)

    cuts: list[CutSegment] = []
    for start, end, reason in sorted(raw_segments, key=lambda seg: (seg[0], seg[1])):
        cut_start = round(max(0.0, min(start, clamped_duration)), 3)
        cut_end = round(max(0.0, min(end, clamped_duration)), 3)
        if cut_end <= cut_start:
            continue
        cuts.append(
            CutSegment(
                id=f"cut_{len(cuts)}",
                start=cut_start,
                end=cut_end,
                reason=reason,
            )
        )
    return analyzed, cuts


def compute_kept_ranges(
    duration: float,
    cuts: list[CutSegment],
    min_segment_sec: float = 0.05,
) -> list[tuple[float, float]]:
    """Compute sorted kept (start, end) ranges after removing enabled cuts."""
    if duration <= 0.0:
        return []

    spans: list[tuple[float, float]] = []
    for cut in cuts:
        if not cut.enabled:
            continue
        start = max(0.0, min(cut.start, duration))
        end = max(0.0, min(cut.end, duration))
        if end <= start:
            continue
        spans.append((start, end))

    spans.sort()
    merged: list[tuple[float, float]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    kept: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in merged:
        if start > cursor:
            kept.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < duration:
        kept.append((cursor, duration))

    return [
        (round(start, 3), round(end, 3))
        for start, end in kept
        if end - start >= min_segment_sec
    ]


@dataclass(frozen=True)
class PlaybackSpan:
    """A timeline span with playback speed and audio mute state."""

    start: float
    end: float
    speed: float = 1.0
    muted: bool = False


def _merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    merged: list[tuple[float, float]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def compute_playback_spans(
    duration: float,
    cuts: list[CutSegment],
    silence_mode: Literal["cut", "speedup"] = "cut",
    silence_speed: float = 2.5,
    min_segment_sec: float = 0.05,
) -> list[PlaybackSpan]:
    """Compute playback spans honoring the silence handling mode.

    In ``cut`` mode every enabled cut is removed (identical to
    :func:`compute_kept_ranges`). In ``speedup`` mode silence cuts are kept
    in the timeline as muted spans played at ``silence_speed``, while all
    other cuts (filler, retake, manual) remain hard cuts. Hard cuts take
    precedence where they overlap a silence interval.
    """
    if duration <= 0.0:
        return []

    if silence_mode != "speedup":
        return [
            PlaybackSpan(start=start, end=end, speed=1.0, muted=False)
            for start, end in compute_kept_ranges(duration, cuts, min_segment_sec)
        ]

    speed = max(1.0, float(silence_speed))
    hard_intervals: list[tuple[float, float]] = []
    silence_intervals: list[tuple[float, float]] = []
    for cut in cuts:
        if not cut.enabled:
            continue
        start = max(0.0, min(cut.start, duration))
        end = max(0.0, min(cut.end, duration))
        if end <= start:
            continue
        if cut.reason == "silence":
            silence_intervals.append((start, end))
        else:
            hard_intervals.append((start, end))

    hard_merged = _merge_intervals(hard_intervals)
    silence_merged = _merge_intervals(silence_intervals)

    kept: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in hard_merged:
        if start > cursor:
            kept.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < duration:
        kept.append((cursor, duration))
    kept = [
        (round(start, 3), round(end, 3))
        for start, end in kept
        if end - start >= min_segment_sec
    ]

    spans: list[PlaybackSpan] = []
    for keep_start, keep_end in kept:
        cursor = keep_start
        for sil_start, sil_end in silence_merged:
            if sil_end <= cursor or sil_start >= keep_end:
                continue
            overlap_start = max(sil_start, cursor)
            overlap_end = min(sil_end, keep_end)
            if overlap_start - cursor >= min_segment_sec:
                spans.append(
                    PlaybackSpan(
                        start=round(cursor, 3),
                        end=round(overlap_start, 3),
                        speed=1.0,
                        muted=False,
                    )
                )
            if overlap_end - overlap_start >= min_segment_sec:
                spans.append(
                    PlaybackSpan(
                        start=round(overlap_start, 3),
                        end=round(overlap_end, 3),
                        speed=speed,
                        muted=True,
                    )
                )
            cursor = max(cursor, overlap_end)
        if keep_end - cursor >= min_segment_sec:
            spans.append(
                PlaybackSpan(
                    start=round(cursor, 3),
                    end=round(keep_end, 3),
                    speed=1.0,
                    muted=False,
                )
            )
    return spans


def rebuild_silence_cuts(
    words: list[TranscriptWord],
    duration: float,
    cuts: list[CutSegment],
    silence_threshold: float = 0.6,
    pad_sec: float = 0.08,
) -> tuple[list[TranscriptWord], list[CutSegment]]:
    """Recompute only silence cuts, preserving filler/retake/manual cuts.

    Returns cloned, time-sorted words together with the rebuilt cut list.
    """
    clamped_duration = max(0.0, float(duration))
    synced_words = [word.model_copy() for word in sorted(words, key=lambda w: w.start)]

    raw_segments: list[RawSegment] = []
    _detect_silences(
        synced_words,
        clamped_duration,
        silence_threshold,
        pad_sec,
        raw_segments,
    )

    new_cuts: list[CutSegment] = [
        cut.model_copy() for cut in cuts if cut.reason != "silence"
    ]
    silence_count = 0
    for start, end, _reason in sorted(raw_segments, key=lambda seg: (seg[0], seg[1])):
        cut_start = round(max(0.0, min(start, clamped_duration)), 3)
        cut_end = round(max(0.0, min(end, clamped_duration)), 3)
        if cut_end <= cut_start:
            continue
        new_cuts.append(
            CutSegment(
                id=f"silence_{silence_count}",
                start=cut_start,
                end=cut_end,
                reason="silence",
            )
        )
        silence_count += 1

    new_cuts.sort(key=lambda cut: (cut.start, cut.end))
    return synced_words, new_cuts
