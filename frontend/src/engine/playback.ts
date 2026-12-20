import type {
  CutSegment,
  ProjectEDL,
  TranscriptWord,
} from "../types/edl";

const round3 = (value: number): number => Math.round(value * 1000) / 1000;

/**
 * Compute sorted kept (start, end) ranges after removing enabled cuts.
 * Mirrors backend/app/services/analyzer.py::compute_kept_ranges.
 */
export function computeKeptRanges(
  duration: number,
  cuts: CutSegment[],
  minSegmentSec = 0.05,
): Array<[number, number]> {
  if (duration <= 0) return [];

  const spans: Array<[number, number]> = [];
  for (const cut of cuts) {
    if (!cut.enabled) continue;
    const start = Math.max(0, Math.min(cut.start, duration));
    const end = Math.max(0, Math.min(cut.end, duration));
    if (end <= start) continue;
    spans.push([start, end]);
  }

  spans.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const merged: Array<[number, number]> = [];
  for (const [start, end] of spans) {
    if (merged.length > 0 && start <= merged[merged.length - 1][1]) {
      const last = merged[merged.length - 1];
      merged[merged.length - 1] = [last[0], Math.max(last[1], end)];
    } else {
      merged.push([start, end]);
    }
  }

  const kept: Array<[number, number]> = [];
  let cursor = 0;
  for (const [start, end] of merged) {
    if (start > cursor) kept.push([cursor, start]);
    cursor = Math.max(cursor, end);
  }
  if (cursor < duration) kept.push([cursor, duration]);

  return kept
    .map(([start, end]) => [round3(start), round3(end)] as [number, number])
    .filter(([start, end]) => end - start >= minSegmentSec);
}

export interface PlaybackSpan {
  start: number;
  end: number;
  speed: number;
  muted: boolean;
}

function mergeIntervals(
  intervals: Array<[number, number]>,
): Array<[number, number]> {
  const merged: Array<[number, number]> = [];
  for (const [start, end] of intervals.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1])) {
    if (merged.length > 0 && start <= merged[merged.length - 1][1]) {
      const last = merged[merged.length - 1];
      merged[merged.length - 1] = [last[0], Math.max(last[1], end)];
    } else {
      merged.push([start, end]);
    }
  }
  return merged;
}

/**
 * Compute playback spans honoring the silence handling mode.
 * Mirrors backend/app/services/analyzer.py::compute_playback_spans 1:1.
 *
 * In `cut` mode every enabled cut is removed. In `speedup` mode silence cuts
 * are kept as muted spans played at `silenceSpeed`, while all other cuts
 * remain hard cuts. Hard cuts take precedence where they overlap silence.
 */
export function computePlaybackSpans(
  duration: number,
  cuts: CutSegment[],
  silenceMode: "cut" | "speedup" = "cut",
  silenceSpeed = 2.5,
  minSegmentSec = 0.05,
): PlaybackSpan[] {
  if (duration <= 0) return [];

  if (silenceMode !== "speedup") {
    return computeKeptRanges(duration, cuts, minSegmentSec).map(
      ([start, end]) => ({ start, end, speed: 1, muted: false }),
    );
  }

  const speed = Math.max(1, silenceSpeed);
  const hardIntervals: Array<[number, number]> = [];
  const silenceIntervals: Array<[number, number]> = [];
  for (const cut of cuts) {
    if (!cut.enabled) continue;
    const start = Math.max(0, Math.min(cut.start, duration));
    const end = Math.max(0, Math.min(cut.end, duration));
    if (end <= start) continue;
    if (cut.reason === "silence") silenceIntervals.push([start, end]);
    else hardIntervals.push([start, end]);
  }

  const hardMerged = mergeIntervals(hardIntervals);
  const silenceMerged = mergeIntervals(silenceIntervals);

  const kept: Array<[number, number]> = [];
  let cursor = 0;
  for (const [start, end] of hardMerged) {
    if (start > cursor) kept.push([cursor, start]);
    cursor = Math.max(cursor, end);
  }
  if (cursor < duration) kept.push([cursor, duration]);
  const filteredKept = kept
    .map(([start, end]) => [round3(start), round3(end)] as [number, number])
    .filter(([start, end]) => end - start >= minSegmentSec);

  const spans: PlaybackSpan[] = [];
  for (const [keepStart, keepEnd] of filteredKept) {
    let spanCursor = keepStart;
    for (const [silStart, silEnd] of silenceMerged) {
      if (silEnd <= spanCursor || silStart >= keepEnd) continue;
      const overlapStart = Math.max(silStart, spanCursor);
      const overlapEnd = Math.min(silEnd, keepEnd);
      if (overlapStart - spanCursor >= minSegmentSec) {
        spans.push({
          start: round3(spanCursor),
          end: round3(overlapStart),
          speed: 1,
          muted: false,
        });
      }
      if (overlapEnd - overlapStart >= minSegmentSec) {
        spans.push({
          start: round3(overlapStart),
          end: round3(overlapEnd),
          speed,
          muted: true,
        });
      }
      spanCursor = Math.max(spanCursor, overlapEnd);
    }
    if (keepEnd - spanCursor >= minSegmentSec) {
      spans.push({
        start: round3(spanCursor),
        end: round3(keepEnd),
        speed: 1,
        muted: false,
      });
    }
  }
  return spans;
}

/** Return the span covering source time `t`, if any. */
export function findActiveSpan(
  t: number,
  spans: PlaybackSpan[],
): PlaybackSpan | null {
  for (const span of spans) {
    if (t >= span.start && t < span.end) return span;
  }
  const last = spans[spans.length - 1];
  if (last && t === last.end) return last;
  return null;
}

/** Return the start of the next span strictly after `t`, if any. */
export function findNextSpanStart(
  t: number,
  spans: PlaybackSpan[],
): number | null {
  for (const span of spans) {
    if (span.start > t) return span.start;
  }
  return null;
}

/** Total duration of the edit, honoring cut vs. fast-forward silence modes. */
export function computeEditedDuration(
  duration: number,
  cuts: CutSegment[],
  silenceMode: "cut" | "speedup" = "cut",
  silenceSpeed = 2.5,
): number {
  return computePlaybackSpans(duration, cuts, silenceMode, silenceSpeed).reduce(
    (total, span) => total + (span.end - span.start) / Math.max(1, span.speed),
    0,
  );
}

/**
 * If `t` falls inside a cut, return the start of the next kept range.
 * Returns `t` when it is already inside a kept range, and `null` once past
 * the last kept range.
 */
export function findNextKeptTime(
  t: number,
  keptRanges: Array<[number, number]>,
): number | null {
  for (const [start, end] of keptRanges) {
    if (t < start) return start;
    if (t < end) return t;
  }
  return null;
}

/**
 * Map a raw source timestamp to its position in the edited timeline.
 * Accepts either `PlaybackSpan[]` (speed-aware) or legacy kept ranges.
 */
export function sourceToEditedTime(
  sourceT: number,
  spans: PlaybackSpan[] | Array<[number, number]>,
): number {
  let edited = 0;
  for (const span of spans) {
    const isTuple = Array.isArray(span);
    const start = isTuple ? span[0] : span.start;
    const end = isTuple ? span[1] : span.end;
    const speed = isTuple ? 1 : Math.max(1, span.speed);
    if (sourceT <= start) break;
    if (sourceT >= end) {
      edited += (end - start) / speed;
    } else {
      edited += (sourceT - start) / speed;
      break;
    }
  }
  return edited;
}

export interface CaptionChunk {
  words: TranscriptWord[];
  activeWordId: string | null;
}

/**
 * Return a clean ~`maxWords` caption window around `t`, excluding cut words,
 * plus the id of the word currently being spoken (if any).
 */
export function getCaptionChunk(
  t: number,
  words: TranscriptWord[],
  maxWords = 6,
): CaptionChunk {
  const visible = words
    .filter((word) => !word.cut && word.end > word.start)
    .slice()
    .sort((a, b) => a.start - b.start);
  if (visible.length === 0) return { words: [], activeWordId: null };

  let activeIndex = -1;
  for (let i = 0; i < visible.length; i += 1) {
    const word = visible[i];
    if (t >= word.start && t <= word.end) {
      activeIndex = i;
      break;
    }
  }

  let anchor = activeIndex;
  if (anchor === -1) {
    const upcoming = visible.findIndex((word) => word.start > t);
    anchor = upcoming === -1 ? visible.length - 1 : upcoming;
  }

  const windowSize = Math.max(1, maxWords);
  const startIndex = Math.max(
    0,
    Math.min(anchor - Math.floor((windowSize - 1) / 2), visible.length - windowSize),
  );
  const chunk = visible.slice(startIndex, startIndex + windowSize);
  return {
    words: chunk,
    activeWordId: activeIndex >= 0 ? visible[activeIndex].id : null,
  };
}

const SENTENCE_END = /[.!?]["')\]”’]*$/;

/**
 * Split caption words into groups of one or two for the pop style. A word
 * stands alone when it ends a sentence or a pause follows it.
 * Mirrors backend/app/services/renderer.py::_pop_groups.
 */
export function popCaptionGroups(
  visible: TranscriptWord[],
  maxGapSec: number,
): Array<[number, number]> {
  const groups: Array<[number, number]> = [];
  let index = 0;
  while (index < visible.length) {
    const first = visible[index];
    const next = visible[index + 1];
    const paired =
      next !== undefined &&
      !SENTENCE_END.test(first.text.trim()) &&
      next.start - first.end <= maxGapSec;
    const size = paired ? 2 : 1;
    groups.push([index, index + size]);
    index += size;
  }
  return groups;
}

/**
 * Return the one or two words the pop style shows at `t`, plus the id of the
 * word being spoken. The group on screen is picked the same way
 * `getCaptionChunk` picks its window.
 */
export function getPopCaptionChunk(
  t: number,
  words: TranscriptWord[],
  maxGapSec: number,
): CaptionChunk {
  const visible = words
    .filter((word) => !word.cut && word.end > word.start)
    .slice()
    .sort((a, b) => a.start - b.start);
  if (visible.length === 0) return { words: [], activeWordId: null };

  const activeIndex = visible.findIndex(
    (word) => t >= word.start && t <= word.end,
  );
  let anchor = activeIndex;
  if (anchor === -1) {
    const upcoming = visible.findIndex((word) => word.start > t);
    anchor = upcoming === -1 ? visible.length - 1 : upcoming;
  }

  const groups = popCaptionGroups(visible, maxGapSec);
  const [start, end] = groups.find(
    ([from, to]) => from <= anchor && anchor < to,
  ) ?? [anchor, anchor + 1];
  return {
    words: visible.slice(start, end),
    activeWordId: activeIndex >= 0 ? visible[activeIndex].id : null,
  };
}

/* ------------------------------------------------------------------ */
/* EDL editing helpers                                                 */
/* ------------------------------------------------------------------ */

function nextId(prefix: string, used: Set<string>): string {
  let index = 0;
  let id = `${prefix}_${index}`;
  while (used.has(id)) {
    index += 1;
    id = `${prefix}_${index}`;
  }
  used.add(id);
  return id;
}

/**
 * Recompute word `cut` / `cutReason` flags from the enabled cut segments.
 * Keeps transcript styling consistent whenever cuts change.
 */
export function syncWordsWithCuts(
  words: TranscriptWord[],
  cuts: CutSegment[],
): TranscriptWord[] {
  const active = cuts.filter((cut) => cut.enabled && cut.end > cut.start);
  return words.map((word) => {
    const mid = (word.start + word.end) / 2;
    const covering =
      active.find((cut) => cut.start <= mid && cut.end >= mid) ??
      active.find((cut) => cut.start < word.end && cut.end > word.start);
    if (!covering) {
      if (!word.cut && word.cutReason === null) return word;
      return { ...word, cut: false, cutReason: null };
    }
    if (word.cut && word.cutReason === covering.reason) return word;
    return { ...word, cut: true, cutReason: covering.reason };
  });
}

/** Enable or disable every cut segment of a given reason. */
export function toggleCutsByReason(
  edl: ProjectEDL,
  reason: CutSegment["reason"],
  enabled: boolean,
): ProjectEDL {
  const cuts = edl.cuts.map((cut) =>
    cut.reason === reason ? { ...cut, enabled } : cut,
  );
  return { ...edl, cuts, words: syncWordsWithCuts(edl.words, cuts) };
}

function carveCuts(
  cuts: CutSegment[],
  start: number,
  end: number,
): CutSegment[] {
  const used = new Set(cuts.map((cut) => cut.id));
  const result: CutSegment[] = [];
  for (const cut of cuts) {
    if (cut.end <= start || cut.start >= end) {
      result.push(cut);
      continue;
    }
    if (cut.start < start - 0.0005) {
      result.push({ ...cut, id: nextId("cut_m", used), end: round3(start) });
    }
    if (cut.end > end + 0.0005) {
      result.push({ ...cut, id: nextId("cut_m", used), start: round3(end) });
    }
  }
  return result;
}

/** Shortest cut the timeline lets you trim down to, in seconds. */
export const MIN_CUT_LENGTH = 0.1;

/**
 * Add a manual cut over a time range. Leaves the project alone when an
 * enabled cut already covers the whole range.
 */
export function cutTimeRange(
  edl: ProjectEDL,
  rangeStart: number,
  rangeEnd: number,
): ProjectEDL {
  const duration = edl.source.duration;
  const start = round3(Math.max(0, Math.min(rangeStart, rangeEnd)));
  const end = round3(Math.min(duration, Math.max(rangeStart, rangeEnd)));
  if (end <= start) return edl;

  const alreadyCovered = edl.cuts.some(
    (segment) =>
      segment.enabled &&
      segment.start <= start + 0.001 &&
      segment.end >= end - 0.001,
  );
  if (alreadyCovered) return edl;

  const used = new Set(edl.cuts.map((segment) => segment.id));
  const cuts = [
    ...edl.cuts,
    {
      id: nextId("cut_m", used),
      start,
      end,
      reason: "manual" as const,
      enabled: true,
    },
  ].sort((a, b) => a.start - b.start);
  return { ...edl, cuts, words: syncWordsWithCuts(edl.words, cuts) };
}

/**
 * Move the edges of one cut. The cut stays inside the video and at least
 * `MIN_CUT_LENGTH` long. Pass `sort = false` while a drag is in progress so
 * the list keeps its order until the drag ends.
 */
export function resizeCut(
  edl: ProjectEDL,
  cutId: string,
  nextStart: number,
  nextEnd: number,
  sort = true,
): ProjectEDL {
  const target = edl.cuts.find((cut) => cut.id === cutId);
  if (!target) return edl;
  const duration = edl.source.duration;
  const start = round3(
    Math.max(0, Math.min(nextStart, duration - MIN_CUT_LENGTH)),
  );
  const end = round3(
    Math.min(duration, Math.max(nextEnd, start + MIN_CUT_LENGTH)),
  );
  if (start === target.start && end === target.end) return edl;
  const cuts = edl.cuts.map((cut) =>
    cut.id === cutId ? { ...cut, start, end } : cut,
  );
  if (sort) cuts.sort((a, b) => a.start - b.start);
  return { ...edl, cuts, words: syncWordsWithCuts(edl.words, cuts) };
}

/**
 * Put a cut back in the video. A manual cut is removed. A detected cut is
 * switched off and kept, the same as restoring a pause from the transcript.
 */
export function restoreCut(edl: ProjectEDL, cutId: string): ProjectEDL {
  const target = edl.cuts.find((cut) => cut.id === cutId);
  if (!target) return edl;
  const cuts =
    target.reason === "manual"
      ? edl.cuts.filter((cut) => cut.id !== cutId)
      : edl.cuts.map((cut) =>
          cut.id === cutId ? { ...cut, enabled: false } : cut,
        );
  return { ...edl, cuts, words: syncWordsWithCuts(edl.words, cuts) };
}

/**
 * Toggle manual cuts for a set of words. Cutting adds a manual segment
 * spanning the words; restoring carves that span out of any existing cuts.
 */
export function toggleWordRangeCut(
  edl: ProjectEDL,
  wordIds: string[],
  shouldCut?: boolean,
): ProjectEDL {
  const idSet = new Set(wordIds);
  const selected = edl.words
    .filter((word) => idSet.has(word.id))
    .slice()
    .sort((a, b) => a.start - b.start);
  if (selected.length === 0) return edl;

  const cut = shouldCut ?? selected.some((word) => !word.cut);
  const start = round3(Math.min(...selected.map((word) => word.start)));
  const end = round3(Math.max(...selected.map((word) => word.end)));
  if (end <= start) return edl;

  if (cut) return cutTimeRange(edl, start, end);

  const cuts = carveCuts(edl.cuts, start, end);
  return { ...edl, cuts, words: syncWordsWithCuts(edl.words, cuts) };
}

/**
 * One-click pacing pass: enable all detected cuts, then trim additional
 * pauses between kept words until the edited duration meets the target.
 */
export function tightenCuts(edl: ProjectEDL): ProjectEDL {
  let cuts: CutSegment[] = edl.cuts.map((cut) => ({ ...cut, enabled: true }));
  const words = syncWordsWithCuts(edl.words, cuts);
  const duration = edl.source.duration;
  const target = edl.style.targetDurationSec;
  const silenceMode = edl.style.silenceMode ?? "cut";
  const silenceSpeed = edl.style.silenceSpeed ?? 2.5;
  let edited = computeEditedDuration(duration, cuts, silenceMode, silenceSpeed);
  if (edited <= target) {
    return { ...edl, cuts, words };
  }

  const visible = words.filter((word) => !word.cut);
  const candidates: Array<{ start: number; end: number; size: number }> = [];
  if (visible.length > 0) {
    if (visible[0].start > 0.25) {
      candidates.push({
        start: 0,
        end: round3(Math.max(0, visible[0].start - 0.08)),
        size: visible[0].start,
      });
    }
    for (let i = 1; i < visible.length; i += 1) {
      const gap = visible[i].start - visible[i - 1].end;
      if (gap > 0.25) {
        const start = round3(visible[i - 1].end + 0.08);
        const end = round3(visible[i].start - 0.08);
        if (end > start) candidates.push({ start, end, size: gap });
      }
    }
    const last = visible[visible.length - 1];
    if (duration - last.end > 0.25) {
      candidates.push({
        start: round3(last.end + 0.08),
        end: round3(duration),
        size: duration - last.end,
      });
    }
  }

  candidates.sort((a, b) => b.size - a.size);
  const used = new Set(cuts.map((cut) => cut.id));
  for (const candidate of candidates) {
    if (edited <= target) break;
    const trial: CutSegment[] = [
      ...cuts,
      {
        id: nextId("cut_t", used),
        start: candidate.start,
        end: candidate.end,
        reason: "silence" as const,
        enabled: true,
      },
    ];
    const nextEdited = computeEditedDuration(
      duration,
      trial,
      silenceMode,
      silenceSpeed,
    );
    if (nextEdited < edited - 0.01) {
      cuts = trial.sort((a, b) => a.start - b.start);
      edited = nextEdited;
    }
  }

  return { ...edl, cuts, words: syncWordsWithCuts(edl.words, cuts) };
}
