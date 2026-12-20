import { describe, expect, it } from "vitest";
import type { TranscriptWord } from "../../types/edl";
import {
  MAX_PX_PER_SEC,
  bucketPeaks,
  clampScroll,
  clampZoom,
  collectSnapPoints,
  maxZoom,
  moveEdge,
  normalizeRange,
  pickTickStep,
  pxToTime,
  scrollForZoom,
  scrollToFollow,
  setRangeEdge,
  snapSpan,
  snapTime,
  ticksInWindow,
  timeToPx,
  wordAtTime,
} from "../timeline";

function makeWord(id: string, start: number, end: number): TranscriptWord {
  return {
    id,
    text: id,
    start,
    end,
    confidence: 0.95,
    kind: "word",
    cut: false,
    cutReason: null,
  };
}

describe("time and pixel mapping", () => {
  it("maps times to pixels and back", () => {
    expect(timeToPx(30, 120, 2400)).toBe(600);
    expect(pxToTime(600, 120, 2400)).toBe(30);
    expect(pxToTime(timeToPx(47.25, 180, 5400), 180, 5400)).toBeCloseTo(47.25, 9);
  });

  it("clamps to the ends of the timeline", () => {
    expect(timeToPx(-5, 60, 1000)).toBe(0);
    expect(timeToPx(90, 60, 1000)).toBe(1000);
    expect(pxToTime(-40, 60, 1000)).toBe(0);
    expect(pxToTime(1400, 60, 1000)).toBe(60);
  });

  it("returns zero before the timeline has a size", () => {
    expect(timeToPx(10, 0, 1000)).toBe(0);
    expect(pxToTime(10, 60, 0)).toBe(0);
  });
});

describe("timeline zoom", () => {
  it("limits zoom to the densest scale", () => {
    expect(maxZoom(180, 1200)).toBeCloseTo((180 * MAX_PX_PER_SEC) / 1200, 9);
    expect(clampZoom(500, 180, 1200)).toBe(maxZoom(180, 1200));
    expect(clampZoom(0.2, 180, 1200)).toBe(1);
  });

  it("never zooms a short clip below the fitted view", () => {
    expect(maxZoom(2, 1200)).toBe(1);
    expect(maxZoom(60, 0)).toBe(1);
  });

  it("keeps the time under the pointer in place when zooming", () => {
    const viewport = 1000;
    const duration = 100;
    const anchorX = 400;
    const before = pxToTime(250 + anchorX, duration, viewport * 2);
    const scroll = scrollForZoom(250, anchorX, 2, 5, viewport);
    const after = pxToTime(scroll + anchorX, duration, viewport * 5);
    expect(after).toBeCloseTo(before, 9);
  });

  it("returns to the start when zooming back out to fit", () => {
    expect(scrollForZoom(900, 300, 4, 1, 1000)).toBe(0);
  });

  it("keeps scroll offsets inside the content", () => {
    expect(clampScroll(-20, 3000, 1000)).toBe(0);
    expect(clampScroll(5000, 3000, 1000)).toBe(2000);
    expect(clampScroll(40, 800, 1000)).toBe(0);
  });
});

describe("following the playhead", () => {
  it("leaves the view alone while the playhead is visible", () => {
    expect(scrollToFollow(700, 500, 1000, 4000)).toBe(500);
  });

  it("pages forward when the playhead reaches the right edge", () => {
    const next = scrollToFollow(1490, 500, 1000, 4000);
    expect(next).toBe(1490 - 120);
  });

  it("jumps back when the playhead is left of the view", () => {
    expect(scrollToFollow(300, 500, 1000, 4000)).toBe(180);
    expect(scrollToFollow(50, 500, 1000, 4000)).toBe(0);
  });

  it("does not scroll a fitted timeline", () => {
    expect(scrollToFollow(900, 0, 1000, 1000)).toBe(0);
  });
});

describe("ruler ticks", () => {
  it("picks wider steps as the timeline gets denser", () => {
    expect(pickTickStep(200)).toBe(0.5);
    expect(pickTickStep(64)).toBe(1);
    expect(pickTickStep(8)).toBe(10);
    expect(pickTickStep(0.5)).toBe(300);
    expect(pickTickStep(0)).toBe(600);
  });

  it("lists only the ticks near the visible window", () => {
    expect(ticksInWindow(5, 180, 42, 71)).toEqual([35, 40, 45, 50, 55, 60, 65, 70, 75, 80]);
    expect(ticksInWindow(10, 35, 0, 35)).toEqual([0, 10, 20, 30]);
    expect(ticksInWindow(0.5, 2, 0, 2)).toEqual([0, 0.5, 1, 1.5, 2]);
  });
});

describe("ranges", () => {
  it("orders and clamps a painted range", () => {
    expect(normalizeRange(8, 3, 10)).toEqual({ start: 3, end: 8 });
    expect(normalizeRange(-2, 14, 10)).toEqual({ start: 0, end: 10 });
  });

  it("moves an edge without crossing the other one", () => {
    const span = { start: 2, end: 5 };
    expect(moveEdge(span, "start", 3.5, 0.1, 10)).toEqual({ start: 3.5, end: 5 });
    expect(moveEdge(span, "start", 7, 0.1, 10)).toEqual({ start: 4.9, end: 5 });
    expect(moveEdge(span, "end", 1, 0.1, 10)).toEqual({ start: 2, end: 2.1 });
    expect(moveEdge(span, "end", 40, 0.1, 10)).toEqual({ start: 2, end: 10 });
    expect(moveEdge(span, "start", -3, 0.1, 10)).toEqual({ start: 0, end: 5 });
  });

  it("starts a range from the playhead when none exists", () => {
    expect(setRangeEdge(null, "start", 4, 10)).toEqual({ start: 4, end: 10 });
    expect(setRangeEdge(null, "end", 4, 10)).toEqual({ start: 0, end: 4 });
  });

  it("updates one edge of an existing range", () => {
    const range = { start: 2, end: 6 };
    expect(setRangeEdge(range, "start", 3, 10)).toEqual({ start: 3, end: 6 });
    expect(setRangeEdge(range, "end", 5, 10)).toEqual({ start: 2, end: 5 });
  });

  it("pushes the other edge out when an edge passes it", () => {
    const range = { start: 2, end: 6 };
    expect(setRangeEdge(range, "start", 8, 10)).toEqual({ start: 8, end: 10 });
    expect(setRangeEdge(range, "end", 1, 10)).toEqual({ start: 0, end: 1 });
  });

  it("drops a range with no length", () => {
    expect(setRangeEdge(null, "start", 10, 10)).toBeNull();
    expect(setRangeEdge(null, "end", 0, 10)).toBeNull();
  });
});

describe("snapping", () => {
  const edl = {
    words: [makeWord("w0", 1, 1.4), makeWord("w1", 1.5, 2.2), makeWord("w2", 3, 3)],
    cuts: [
      { id: "c0", start: 4, end: 5, reason: "silence" as const, enabled: true },
      { id: "c1", start: 6, end: 7, reason: "filler" as const, enabled: false },
      { id: "c2", start: 8, end: 9, reason: "manual" as const, enabled: true },
    ],
    chapters: [
      { id: "ch0", time: 2.5, title: "Intro", durationSec: 2.4, enabled: true },
      { id: "ch1", time: 7.5, title: "Hidden", durationSec: 2.4, enabled: false },
    ],
  };

  it("collects word, cut and chapter times in order", () => {
    expect(collectSnapPoints(edl)).toEqual([1, 1.4, 1.5, 2.2, 2.5, 4, 5, 8, 9]);
  });

  it("leaves out the item being dragged", () => {
    expect(collectSnapPoints(edl, { cutId: "c0" })).toEqual([1, 1.4, 1.5, 2.2, 2.5, 8, 9]);
    expect(collectSnapPoints(edl, { chapterId: "ch0" })).not.toContain(2.5);
  });

  it("snaps to the nearest point inside the tolerance", () => {
    const points = collectSnapPoints(edl);
    expect(snapTime(1.46, points, 0.05)).toEqual({ time: 1.5, snapped: true });
    expect(snapTime(1.44, points, 0.05)).toEqual({ time: 1.4, snapped: true });
    expect(snapTime(3.2, points, 0.05)).toEqual({ time: 3.2, snapped: false });
    expect(snapTime(9.04, points, 0.05)).toEqual({ time: 9, snapped: true });
  });

  it("prefers the playhead when it is closer", () => {
    const points = collectSnapPoints(edl);
    expect(snapTime(3.96, points, 0.05, [3.97])).toEqual({ time: 3.97, snapped: true });
    expect(snapTime(3.99, points, 0.05, [3.9])).toEqual({ time: 4, snapped: true });
  });

  it("does not snap with a zero tolerance or no points", () => {
    expect(snapTime(4, [4], 0)).toEqual({ time: 4, snapped: false });
    expect(snapTime(4.01, [], 0.05)).toEqual({ time: 4.01, snapped: false });
  });

  it("snaps a moving span by its closer edge and keeps its length", () => {
    const points = [2, 5];
    expect(snapSpan(1.97, 1, points, 0.05)).toEqual({ start: 2, guide: 2 });
    expect(snapSpan(3.98, 1, points, 0.05)).toEqual({ start: 4, guide: 5 });
    expect(snapSpan(3, 1, points, 0.05)).toEqual({ start: 3, guide: null });
  });
});

describe("hover and waveform helpers", () => {
  const words = [makeWord("hello", 1, 1.4), makeWord("there", 1.5, 2.2), makeWord("world", 4, 4.6)];

  it("finds the word spoken at a time", () => {
    expect(wordAtTime(words, 1.2)?.id).toBe("hello");
    expect(wordAtTime(words, 1.5)?.id).toBe("there");
    expect(wordAtTime(words, 4.6)?.id).toBe("world");
  });

  it("returns nothing between words or outside the transcript", () => {
    expect(wordAtTime(words, 0.5)).toBeNull();
    expect(wordAtTime(words, 3)).toBeNull();
    expect(wordAtTime(words, 9)).toBeNull();
    expect(wordAtTime([], 1)).toBeNull();
  });

  it("keeps the loudest peak in each bucket", () => {
    expect(bucketPeaks([0.1, 0.9, 0.2, 0.3, 0.8, 0.4], 3)).toEqual([0.9, 0.3, 0.8]);
    expect(bucketPeaks([0.1, 0.2], 8)).toEqual([0.1, 0.2]);
    expect(bucketPeaks([], 8)).toEqual([]);
  });
});
