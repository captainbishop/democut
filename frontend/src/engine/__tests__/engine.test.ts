import { describe, expect, it } from "vitest";
import type {
  CutSegment,
  ProjectEDL,
  TranscriptWord,
  ZoomKeyframe,
} from "../../types/edl";
import { evaluateCamera } from "../camera";
import {
  computeEditedDuration,
  computePlaybackSpans,
  findActiveSpan,
  findNextSpanStart,
  sourceToEditedTime,
  syncWordsWithCuts,
  tightenCuts,
  toggleWordRangeCut,
} from "../playback";
import parityVectors from "./parity_vectors.json";

const EPS = 1e-6;

function expectClose(actual: number, expected: number, label: string): void {
  expect(Math.abs(actual - expected), `${label}: ${actual} vs ${expected}`).toBeLessThanOrEqual(EPS);
}

function makeWord(
  id: string,
  start: number,
  end: number,
  overrides: Partial<TranscriptWord> = {},
): TranscriptWord {
  return {
    id,
    text: id,
    start,
    end,
    confidence: 0.95,
    kind: "word",
    cut: false,
    cutReason: null,
    ...overrides,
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

function makeEdl(overrides: Partial<ProjectEDL> = {}): ProjectEDL {
  return {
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
    style: {
      aspectRatio: "16:9",
      padding: 4,
      cornerRadius: 12,
      shadow: true,
      backdrop: "midnight-indigo",
      backdropColor: "#1f1f23",
      backdropColor2: "#0a0a0a",
      backdropAngle: 135,
      backdropImage: null,
      backdropBlur: 0,
      captions: {
        enabled: true,
        position: "bottom",
        highlightActiveWord: true,
        size: "medium",
        preset: "pill",
      },
      targetDurationSec: 10,
      silenceMode: "cut",
      silenceSpeed: 2.5,
      silenceThreshold: 0.6,
    },
    status: "ready",
    errorMessage: null,
    ...overrides,
  };
}

describe("cross-language camera parity", () => {
  for (const vector of parityVectors.camera) {
    it(vector.name, () => {
      const keyframes = vector.keyframes as ZoomKeyframe[];
      vector.timestamps.forEach((t, index) => {
        const state = evaluateCamera(t, keyframes);
        const [cx, cy, scale] = vector.expected[index];
        expectClose(state.centerX, cx, `t=${t} centerX`);
        expectClose(state.centerY, cy, `t=${t} centerY`);
        expectClose(state.scale, scale, `t=${t} scale`);
      });
    });
  }
});

describe("cross-language playback parity", () => {
  for (const vector of parityVectors.playback) {
    it(vector.name, () => {
      const cuts = vector.cuts as CutSegment[];
      const spans = computePlaybackSpans(
        vector.duration,
        cuts,
        vector.silenceMode as "cut" | "speedup",
        vector.silenceSpeed,
      );

      expect(spans.length).toBe(vector.expectedSpans.length);
      spans.forEach((span, index) => {
        const expected = vector.expectedSpans[index];
        expectClose(span.start, expected.start, `span[${index}].start`);
        expectClose(span.end, expected.end, `span[${index}].end`);
        expectClose(span.speed, expected.speed, `span[${index}].speed`);
        expect(span.muted).toBe(expected.muted);
      });

      expectClose(
        computeEditedDuration(
          vector.duration,
          cuts,
          vector.silenceMode as "cut" | "speedup",
          vector.silenceSpeed,
        ),
        vector.expectedEditedDuration,
        "editedDuration",
      );

      for (const probe of vector.probes) {
        expectClose(
          sourceToEditedTime(probe.sourceT, spans),
          probe.editedTime,
          `sourceToEditedTime(${probe.sourceT})`,
        );

        const active = findActiveSpan(probe.sourceT, spans);
        if (probe.activeSpanIndex === null) {
          expect(active).toBeNull();
        } else {
          expect(active).not.toBeNull();
          expectClose(
            active!.start,
            spans[probe.activeSpanIndex].start,
            `findActiveSpan(${probe.sourceT}).start`,
          );
          expectClose(
            active!.end,
            spans[probe.activeSpanIndex].end,
            `findActiveSpan(${probe.sourceT}).end`,
          );
        }

        expect(findNextSpanStart(probe.sourceT, spans)).toBe(probe.nextSpanStart);
      }
    });
  }
});

describe("EDL editing helpers", () => {
  it("toggleWordRangeCut adds a manual cut and marks words", () => {
    const edl = makeEdl({
      words: [makeWord("w0", 1.0, 1.4), makeWord("w1", 1.5, 1.9)],
    });
    const next = toggleWordRangeCut(edl, ["w0", "w1"], true);
    expect(next.cuts).toHaveLength(1);
    expect(next.cuts[0]).toMatchObject({
      start: 1.0,
      end: 1.9,
      reason: "manual",
      enabled: true,
    });
    expect(next.words.every((word) => word.cut && word.cutReason === "manual")).toBe(true);

    // Toggling without an explicit flag cuts when any selected word is uncut.
    const toggled = toggleWordRangeCut(edl, ["w0"]);
    expect(toggled.cuts).toHaveLength(1);
    expect(toggled.words[0].cut).toBe(true);
  });

  it("toggleWordRangeCut restoring middle word splits existing cut", () => {
    const edl = makeEdl({
      words: [
        makeWord("w0", 1.0, 1.4, { cut: true, cutReason: "manual" }),
        makeWord("w1", 1.5, 1.9, { cut: true, cutReason: "manual" }),
        makeWord("w2", 2.0, 2.4, { cut: true, cutReason: "manual" }),
      ],
      cuts: [makeCut("cut_m_0", 1.0, 2.4, "manual")],
    });
    const restored = toggleWordRangeCut(edl, ["w1"], false);
    expect(restored.cuts).toHaveLength(2);
    const sorted = restored.cuts.slice().sort((a, b) => a.start - b.start);
    expect(sorted[0].start).toBeCloseTo(1.0, 6);
    expect(sorted[0].end).toBeCloseTo(1.5, 6);
    expect(sorted[1].start).toBeCloseTo(1.9, 6);
    expect(sorted[1].end).toBeCloseTo(2.4, 6);
    expect(restored.words[1].cut).toBe(false);
    expect(restored.words[1].cutReason).toBeNull();
    expect(restored.words[0].cut).toBe(true);
    expect(restored.words[2].cut).toBe(true);
  });

  it("syncWordsWithCuts recomputes cut flags from enabled cuts", () => {
    const words = [
      makeWord("w0", 1.0, 1.4),
      makeWord("w1", 2.0, 2.4),
      makeWord("w2", 3.0, 3.4),
    ];
    const synced = syncWordsWithCuts(words, [
      makeCut("c0", 0.9, 1.5, "filler"),
      makeCut("c1", 2.9, 3.5, "manual", false),
    ]);
    expect(synced[0]).toMatchObject({ cut: true, cutReason: "filler" });
    expect(synced[1]).toMatchObject({ cut: false, cutReason: null });
    expect(synced[2]).toMatchObject({ cut: false, cutReason: null });
  });

  it("tightenCuts enables detected cuts and trims pauses to hit target", () => {
    const edl = makeEdl({
      source: {
        filename: "test.mp4",
        width: 1920,
        height: 1080,
        fps: 30,
        duration: 10,
        hasAudio: true,
        mediaUrl: "/media/test.mp4",
      },
      words: [makeWord("w0", 1.0, 1.5), makeWord("w1", 4.0, 4.5), makeWord("w2", 8.0, 8.5)],
      cuts: [makeCut("c0", 2.0, 2.5, "filler", false)],
      style: {
        ...makeEdl().style,
        targetDurationSec: 5,
      },
    });
    const tightened = tightenCuts(edl);
    expect(tightened.cuts.every((cut) => cut.enabled)).toBe(true);
    const duration = computeEditedDuration(
      tightened.source.duration,
      tightened.cuts,
      tightened.style.silenceMode,
      tightened.style.silenceSpeed,
    );
    expect(duration).toBeLessThanOrEqual(5 + 1e-6);
    expect(tightened.cuts.length).toBeGreaterThan(1);
    expect(tightened.words.every((word) => !word.cut)).toBe(true);
  });
});

describe("backdrops", () => {
  it("renders every preset to a CSS background", async () => {
    const { BACKDROP_PRESETS, presetCss } = await import("../backdrops");
    expect(BACKDROP_PRESETS).toHaveLength(18);
    for (const preset of BACKDROP_PRESETS) {
      const css = presetCss(preset);
      if (preset.kind === "solid") expect(css).toMatch(/^#[0-9a-f]{6}$/);
      else expect(css).toMatch(/gradient\(/);
    }
  });

  it("builds custom color, blend and image backdrops", async () => {
    const { backdropCss, backdropImageUrl } = await import("../backdrops");
    const base = {
      aspectRatio: "16:9",
      padding: 0,
      cornerRadius: 0,
      shadow: false,
      backdrop: "custom-gradient",
      backdropColor: "#111111",
      backdropColor2: "#222222",
      backdropAngle: 90,
      backdropImage: "backdrop-abcdef12.jpg",
      backdropBlur: 0,
      captions: {
        enabled: false,
        position: "bottom",
        highlightActiveWord: false,
        size: "medium",
        preset: "pill",
      },
      targetDurationSec: 60,
      silenceMode: "cut",
      silenceSpeed: 2,
      silenceThreshold: 0.6,
    } as const;
    expect(backdropCss({ ...base })).toBe(
      "linear-gradient(90deg, #111111 0%, #222222 100%)",
    );
    expect(backdropCss({ ...base, backdrop: "custom-color" })).toBe("#111111");
    expect(backdropImageUrl({ ...base }, "p1")).toBeNull();
    expect(backdropImageUrl({ ...base, backdrop: "custom-image" }, "p1")).toBe(
      "/media/p1/backdrop-abcdef12.jpg",
    );
  });
});
