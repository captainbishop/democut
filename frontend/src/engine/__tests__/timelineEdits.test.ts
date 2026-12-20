import { describe, expect, it } from "vitest";
import type {
  ChapterMarker,
  CutSegment,
  ProjectEDL,
  TranscriptWord,
} from "../../types/edl";
import { normalizeProjectEdl } from "../../types/edl";
import { removeChapter, renameChapter, retimeChapter } from "../chapters";
import {
  MIN_CUT_LENGTH,
  computeEditedDuration,
  cutTimeRange,
  resizeCut,
  restoreCut,
} from "../playback";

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

function makeCut(
  id: string,
  start: number,
  end: number,
  reason: CutSegment["reason"],
  enabled = true,
): CutSegment {
  return { id, start, end, reason, enabled };
}

function makeChapter(id: string, time: number, title: string): ChapterMarker {
  return { id, time, title, durationSec: 2.4, enabled: true };
}

function makeEdl(overrides: Partial<ProjectEDL> = {}): ProjectEDL {
  return normalizeProjectEdl({
    projectId: "test_project",
    source: {
      filename: "test.mp4",
      width: 1920,
      height: 1080,
      fps: 30,
      duration: 10,
      hasAudio: true,
      mediaUrl: "/media/test.mp4",
    },
    words: [],
    cuts: [],
    zoomKeyframes: [],
    chapters: [],
    waveform: { samplesPerSecond: 1, peaks: [] },
    style: { targetDurationSec: 10 } as ProjectEDL["style"],
    status: "ready",
    errorMessage: null,
    ...overrides,
  });
}

function editedDuration(edl: ProjectEDL): number {
  return computeEditedDuration(
    edl.source.duration,
    edl.cuts,
    edl.style.silenceMode,
    edl.style.silenceSpeed,
  );
}

describe("timeline cut edits", () => {
  it("cutTimeRange adds a manual cut and flags the words under it", () => {
    const edl = makeEdl({
      words: [makeWord("w0", 1, 1.4), makeWord("w1", 2, 2.4), makeWord("w2", 5, 5.4)],
    });
    const next = cutTimeRange(edl, 2.6, 0.8);
    expect(next.cuts).toHaveLength(1);
    expect(next.cuts[0]).toMatchObject({
      start: 0.8,
      end: 2.6,
      reason: "manual",
      enabled: true,
    });
    expect(next.words.map((word) => word.cut)).toEqual([true, true, false]);
    expect(editedDuration(next)).toBeCloseTo(8.2, 6);
  });

  it("cutTimeRange keeps the cut inside the video", () => {
    const next = cutTimeRange(makeEdl(), 9, 14);
    expect(next.cuts[0]).toMatchObject({ start: 9, end: 10 });
  });

  it("cutTimeRange leaves the project alone when the range is already cut", () => {
    const edl = makeEdl({ cuts: [makeCut("c0", 1, 4, "silence")] });
    expect(cutTimeRange(edl, 2, 3)).toBe(edl);
    expect(cutTimeRange(edl, 5, 5)).toBe(edl);
  });

  it("resizeCut trims a cut and brings its words back", () => {
    const edl = makeEdl({
      words: [
        { ...makeWord("w0", 1, 1.4), cut: true, cutReason: "manual" },
        { ...makeWord("w1", 2, 2.4), cut: true, cutReason: "manual" },
      ],
      cuts: [makeCut("c0", 0.9, 2.5, "manual")],
    });
    const next = resizeCut(edl, "c0", 1.9, 2.5);
    expect(next.cuts[0]).toMatchObject({ id: "c0", start: 1.9, end: 2.5 });
    expect(next.words[0]).toMatchObject({ cut: false, cutReason: null });
    expect(next.words[1]).toMatchObject({ cut: true, cutReason: "manual" });
    expect(editedDuration(next)).toBeCloseTo(9.4, 6);
  });

  it("resizeCut holds the minimum length and the video bounds", () => {
    const edl = makeEdl({ cuts: [makeCut("c0", 4, 6, "silence")] });
    const collapsed = resizeCut(edl, "c0", 5.98, 6);
    expect(collapsed.cuts[0].end - collapsed.cuts[0].start).toBeCloseTo(
      MIN_CUT_LENGTH,
      6,
    );
    const stretched = resizeCut(edl, "c0", -3, 40);
    expect(stretched.cuts[0]).toMatchObject({ start: 0, end: 10 });
  });

  it("resizeCut sorts by start unless told to keep the order", () => {
    const edl = makeEdl({
      cuts: [makeCut("c0", 1, 2, "silence"), makeCut("c1", 3, 4, "silence")],
    });
    expect(resizeCut(edl, "c0", 5, 6).cuts.map((cut) => cut.id)).toEqual(["c1", "c0"]);
    expect(resizeCut(edl, "c0", 5, 6, false).cuts.map((cut) => cut.id)).toEqual([
      "c0",
      "c1",
    ]);
  });

  it("resizeCut ignores unknown ids and unchanged bounds", () => {
    const edl = makeEdl({ cuts: [makeCut("c0", 1, 2, "silence")] });
    expect(resizeCut(edl, "missing", 0, 1)).toBe(edl);
    expect(resizeCut(edl, "c0", 1, 2)).toBe(edl);
  });

  it("restoreCut removes a manual cut and switches off a detected one", () => {
    const edl = makeEdl({
      words: [
        { ...makeWord("w0", 1, 1.4), cut: true, cutReason: "manual" },
        { ...makeWord("w1", 3, 3.4), cut: true, cutReason: "filler" },
      ],
      cuts: [makeCut("c0", 0.9, 1.5, "manual"), makeCut("c1", 2.9, 3.5, "filler")],
    });
    const manual = restoreCut(edl, "c0");
    expect(manual.cuts.map((cut) => cut.id)).toEqual(["c1"]);
    expect(manual.words[0]).toMatchObject({ cut: false, cutReason: null });

    const detected = restoreCut(edl, "c1");
    expect(detected.cuts).toHaveLength(2);
    expect(detected.cuts[1]).toMatchObject({ id: "c1", enabled: false });
    expect(detected.words[1]).toMatchObject({ cut: false, cutReason: null });
    expect(restoreCut(edl, "missing")).toBe(edl);
  });
});

describe("timeline chapter edits", () => {
  const edl = makeEdl({
    chapters: [makeChapter("ch0", 1, "Intro"), makeChapter("ch1", 5, "Setup")],
  });

  it("retimeChapter moves a marker and keeps chapters in time order", () => {
    const next = retimeChapter(edl, "ch0", 7.2504);
    expect(next.chapters.map((chapter) => chapter.id)).toEqual(["ch1", "ch0"]);
    expect(next.chapters[1].time).toBe(7.25);
    expect(retimeChapter(edl, "ch0", 7.25, false).chapters[0].id).toBe("ch0");
  });

  it("retimeChapter clamps to the video and skips no-op moves", () => {
    expect(retimeChapter(edl, "ch1", 40).chapters[1].time).toBe(10);
    expect(retimeChapter(edl, "ch1", -2).chapters[0]).toMatchObject({
      id: "ch1",
      time: 0,
    });
    expect(retimeChapter(edl, "ch0", 1)).toBe(edl);
    expect(retimeChapter(edl, "missing", 3)).toBe(edl);
  });

  it("renameChapter trims the title and keeps the old one when blank", () => {
    expect(renameChapter(edl, "ch0", "  Welcome ").chapters[0].title).toBe("Welcome");
    expect(renameChapter(edl, "ch0", "   ")).toBe(edl);
    expect(renameChapter(edl, "ch0", "Intro")).toBe(edl);
  });

  it("removeChapter deletes one marker", () => {
    expect(removeChapter(edl, "ch0").chapters.map((chapter) => chapter.id)).toEqual([
      "ch1",
    ]);
    expect(removeChapter(edl, "missing")).toBe(edl);
  });
});
