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

/** Total duration of the edit after removing enabled cuts. */
export function computeEditedDuration(duration: number, cuts: CutSegment[]): number {
  return computeKeptRanges(duration, cuts).reduce(
    (total, [start, end]) => total + (end - start),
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

/** Map a raw source timestamp to its position in the edited timeline. */
export function sourceToEditedTime(
  sourceT: number,
  keptRanges: Array<[number, number]>,
): number {
  let edited = 0;
  for (const [start, end] of keptRanges) {
    if (sourceT <= start) break;
    if (sourceT >= end) {
      edited += end - start;
    } else {
      edited += sourceT - start;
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

  let cuts: CutSegment[];
  if (cut) {
    const alreadyCovered = edl.cuts.some(
      (segment) =>
        segment.enabled &&
        segment.start <= start + 0.001 &&
        segment.end >= end - 0.001,
    );
    if (alreadyCovered) {
      cuts = edl.cuts;
    } else {
      const used = new Set(edl.cuts.map((segment) => segment.id));
      cuts = [
        ...edl.cuts,
        {
          id: nextId("cut_m", used),
          start,
          end,
          reason: "manual" as const,
          enabled: true,
        },
      ].sort((a, b) => a.start - b.start);
    }
  } else {
    cuts = carveCuts(edl.cuts, start, end);
  }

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
  let edited = computeEditedDuration(duration, cuts);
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
    const nextEdited = computeEditedDuration(duration, trial);
    if (nextEdited < edited - 0.01) {
      cuts = trial.sort((a, b) => a.start - b.start);
      edited = nextEdited;
    }
  }

  return { ...edl, cuts, words: syncWordsWithCuts(edl.words, cuts) };
}
