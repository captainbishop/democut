import type { ProjectEDL, TranscriptWord } from "../types/edl";
import { clamp } from "./format";

/** Widest the timeline gets, in pixels per second of source video. */
export const MAX_PX_PER_SEC = 320;
/** Multiplier applied by the zoom in and zoom out buttons. */
export const ZOOM_STEP = 1.6;
/** Pointer distance, in pixels, within which a dragged edge snaps. */
export const SNAP_DISTANCE_PX = 8;
/** Shortest range the timeline keeps, in seconds. */
export const MIN_RANGE_LENGTH = 0.05;

const TICK_STEPS = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600];
const MIN_TICK_SPACING_PX = 64;

const round3 = (value: number): number => Math.round(value * 1000) / 1000;

export interface TimeRange {
  start: number;
  end: number;
}

export type RangeEdge = "start" | "end";

/** Pixel offset of `time` on a timeline `contentWidth` pixels wide. */
export function timeToPx(
  time: number,
  duration: number,
  contentWidth: number,
): number {
  if (duration <= 0) return 0;
  return clamp(time / duration, 0, 1) * contentWidth;
}

/** Source time under a pixel offset, clamped to the timeline. */
export function pxToTime(
  px: number,
  duration: number,
  contentWidth: number,
): number {
  if (contentWidth <= 0) return 0;
  return clamp(px / contentWidth, 0, 1) * duration;
}

/** Highest zoom factor for this viewport. A factor of 1 fits the whole video. */
export function maxZoom(duration: number, viewportWidth: number): number {
  if (duration <= 0 || viewportWidth <= 0) return 1;
  return Math.max(1, (duration * MAX_PX_PER_SEC) / viewportWidth);
}

export function clampZoom(
  zoom: number,
  duration: number,
  viewportWidth: number,
): number {
  return clamp(zoom, 1, maxZoom(duration, viewportWidth));
}

/** Keeps a scroll offset inside the scrollable width. */
export function clampScroll(
  scrollLeft: number,
  contentWidth: number,
  viewportWidth: number,
): number {
  return clamp(scrollLeft, 0, Math.max(0, contentWidth - viewportWidth));
}

/**
 * Scroll offset after a zoom change that keeps the time under `anchorX`
 * (pixels from the left of the viewport) where it was.
 */
export function scrollForZoom(
  scrollLeft: number,
  anchorX: number,
  zoom: number,
  nextZoom: number,
  viewportWidth: number,
): number {
  if (zoom <= 0) return 0;
  const next = ((scrollLeft + anchorX) * nextZoom) / zoom - anchorX;
  return clampScroll(next, viewportWidth * nextZoom, viewportWidth);
}

/**
 * Scroll offset that brings the playhead back into view. Returns the current
 * offset while the playhead is still comfortably visible.
 */
export function scrollToFollow(
  playheadPx: number,
  scrollLeft: number,
  viewportWidth: number,
  contentWidth: number,
): number {
  if (contentWidth <= viewportWidth) return 0;
  const margin = Math.min(32, viewportWidth / 4);
  const visible =
    playheadPx >= scrollLeft && playheadPx <= scrollLeft + viewportWidth - margin;
  if (visible) return scrollLeft;
  return clampScroll(
    playheadPx - viewportWidth * 0.12,
    contentWidth,
    viewportWidth,
  );
}

/** Smallest tick interval whose labels stay readable at this scale. */
export function pickTickStep(pxPerSec: number): number {
  if (pxPerSec <= 0) return TICK_STEPS[TICK_STEPS.length - 1];
  return (
    TICK_STEPS.find((step) => step * pxPerSec >= MIN_TICK_SPACING_PX) ??
    TICK_STEPS[TICK_STEPS.length - 1]
  );
}

/** Tick times between `from` and `to`, with one extra on each side. */
export function ticksInWindow(
  step: number,
  duration: number,
  from: number,
  to: number,
): number[] {
  if (step <= 0 || duration <= 0) return [];
  const last = Math.floor(duration / step + 1e-6);
  const first = clamp(Math.floor(from / step) - 1, 0, last);
  const final = clamp(Math.ceil(to / step) + 1, 0, last);
  const ticks: number[] = [];
  for (let i = first; i <= final; i += 1) ticks.push(round3(i * step));
  return ticks;
}

/** Orders two times into a range inside the timeline. */
export function normalizeRange(a: number, b: number, duration: number): TimeRange {
  const start = clamp(Math.min(a, b), 0, duration);
  const end = clamp(Math.max(a, b), 0, duration);
  return { start: round3(start), end: round3(end) };
}

/**
 * Moves one edge of a span to `time`, keeping the span at least `minLength`
 * long and inside the timeline.
 */
export function moveEdge(
  span: TimeRange,
  edge: RangeEdge,
  time: number,
  minLength: number,
  duration: number,
): TimeRange {
  if (edge === "start") {
    const start = clamp(time, 0, Math.max(0, span.end - minLength));
    return { start: round3(start), end: span.end };
  }
  const end = clamp(time, Math.min(duration, span.start + minLength), duration);
  return { start: span.start, end: round3(end) };
}

/**
 * Sets the start or end of the selected range at `time`. With no range yet,
 * the other edge falls on the start or end of the video. An edge dropped past
 * its opposite pushes the opposite out to the same place.
 */
export function setRangeEdge(
  range: TimeRange | null,
  edge: RangeEdge,
  time: number,
  duration: number,
): TimeRange | null {
  const t = round3(clamp(time, 0, duration));
  let next: TimeRange;
  if (edge === "start") {
    const end = range && range.end > t ? range.end : duration;
    next = { start: t, end: round3(end) };
  } else {
    const start = range && range.start < t ? range.start : 0;
    next = { start: round3(start), end: t };
  }
  return next.end - next.start >= MIN_RANGE_LENGTH ? next : null;
}

/**
 * Times a dragged edge can snap to: word boundaries, the edges of enabled
 * cuts and enabled chapter markers, sorted. The item being dragged is left
 * out so it does not snap to itself.
 */
export function collectSnapPoints(
  edl: Pick<ProjectEDL, "words" | "cuts" | "chapters">,
  exclude: { cutId?: string; chapterId?: string } = {},
): number[] {
  const points = new Set<number>();
  for (const word of edl.words) {
    if (word.end <= word.start) continue;
    points.add(round3(word.start));
    points.add(round3(word.end));
  }
  for (const cut of edl.cuts) {
    if (!cut.enabled || cut.end <= cut.start || cut.id === exclude.cutId) continue;
    points.add(round3(cut.start));
    points.add(round3(cut.end));
  }
  for (const chapter of edl.chapters ?? []) {
    if (!chapter.enabled || chapter.id === exclude.chapterId) continue;
    points.add(round3(chapter.time));
  }
  return [...points].sort((a, b) => a - b);
}

/** Nearest value to `time` in a sorted list, or null when the list is empty. */
function nearestSorted(points: number[], time: number): number | null {
  if (points.length === 0) return null;
  let lo = 0;
  let hi = points.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (points[mid] < time) lo = mid + 1;
    else hi = mid;
  }
  const after = points[lo];
  const before = lo > 0 ? points[lo - 1] : after;
  return Math.abs(before - time) <= Math.abs(after - time) ? before : after;
}

export interface SnapResult {
  time: number;
  snapped: boolean;
}

/**
 * Pulls `time` onto the nearest snap point within `tolerance` seconds.
 * `points` must be sorted; `extra` takes loose times such as the playhead.
 */
export function snapTime(
  time: number,
  points: number[],
  tolerance: number,
  extra: number[] = [],
): SnapResult {
  let best: number | null = nearestSorted(points, time);
  for (const candidate of extra) {
    if (best === null || Math.abs(candidate - time) < Math.abs(best - time)) {
      best = candidate;
    }
  }
  if (best !== null && tolerance > 0 && Math.abs(best - time) <= tolerance) {
    return { time: best, snapped: true };
  }
  return { time, snapped: false };
}

export interface SpanSnapResult {
  start: number;
  /** The snap point one of the edges landed on, or null when nothing snapped. */
  guide: number | null;
}

/**
 * Snaps a span that moves as a whole, by whichever of its edges is closer to
 * a snap point. The length stays the same.
 */
export function snapSpan(
  start: number,
  length: number,
  points: number[],
  tolerance: number,
  extra: number[] = [],
): SpanSnapResult {
  const byStart = snapTime(start, points, tolerance, extra);
  const byEnd = snapTime(start + length, points, tolerance, extra);
  const startShift = byStart.snapped ? Math.abs(byStart.time - start) : Infinity;
  const endShift = byEnd.snapped
    ? Math.abs(byEnd.time - (start + length))
    : Infinity;
  if (startShift === Infinity && endShift === Infinity) {
    return { start, guide: null };
  }
  if (startShift <= endShift) {
    return { start: byStart.time, guide: byStart.time };
  }
  return { start: byEnd.time - length, guide: byEnd.time };
}

/** The word being spoken at `time`. `words` must be sorted by start. */
export function wordAtTime(
  words: TranscriptWord[],
  time: number,
): TranscriptWord | null {
  let lo = 0;
  let hi = words.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (words[mid].start <= time) {
      found = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  if (found === -1) return null;
  const word = words[found];
  return time <= word.end ? word : null;
}

/** Reduces waveform peaks to `buckets` bars, keeping the loudest peak in each. */
export function bucketPeaks(peaks: number[], buckets: number): number[] {
  if (peaks.length === 0 || buckets <= 0) return [];
  if (peaks.length <= buckets) return peaks;
  const result = new Array<number>(buckets).fill(0);
  for (let i = 0; i < peaks.length; i += 1) {
    const bucket = Math.floor((i / peaks.length) * buckets);
    if (peaks[i] > result[bucket]) result[bucket] = peaks[i];
  }
  return result;
}
