import { describe, expect, it } from "vitest";
import {
  normalizeProjectEdl,
  type ProjectEDL,
  type TranscriptWord,
  type VideoStyle,
  type ZoomKeyframe,
} from "../../types/edl";
import { applyTheme, themeMatches, THEMES } from "../../engine/themes";
import { cutTimeRange, restoreCut } from "../../engine/playback";
import { CONTROL_TABS, diffEdl, diffIsEmpty, themeDifferences } from "../edlDiff";
import { receiptTarget } from "../receiptTargets";

function word(id: string, start: number): TranscriptWord {
  return {
    id,
    text: id,
    start,
    end: start + 0.4,
    confidence: 0.95,
    kind: "word",
    cut: false,
    cutReason: null,
  };
}

function zoom(id: string, start: number, end: number): ZoomKeyframe {
  return {
    id,
    start,
    end,
    targetX: 0.5,
    targetY: 0.5,
    scale: 1.8,
    easeIn: 0.45,
    easeOut: 0.45,
    source: "manual",
    enabled: true,
  };
}

function makeEdl(overrides: Partial<ProjectEDL> = {}): ProjectEDL {
  return normalizeProjectEdl({
    projectId: "p",
    source: {
      filename: "test.mp4",
      width: 1920,
      height: 1080,
      fps: 30,
      duration: 20,
      hasAudio: true,
      mediaUrl: "/media/test.mp4",
    },
    words: [word("w0", 1), word("w1", 2), word("w2", 5)],
    cuts: [],
    zoomKeyframes: [],
    chapters: [],
    waveform: { samplesPerSecond: 1, peaks: [] },
    style: { targetDurationSec: 60 } as ProjectEDL["style"],
    status: "ready",
    errorMessage: null,
    ...overrides,
  });
}

function withStyle(edl: ProjectEDL, patch: Partial<VideoStyle>): ProjectEDL {
  return { ...edl, style: { ...edl.style, ...patch } };
}

describe("diffEdl", () => {
  it("finds nothing between a project and itself, or a deep copy of it", () => {
    const edl = makeEdl();
    expect(diffIsEmpty(diffEdl(edl, edl))).toBe(true);
    expect(diffIsEmpty(diffEdl(edl, JSON.parse(JSON.stringify(edl))))).toBe(true);
  });

  it("names the changed controls and the tabs that hold them", () => {
    const before = makeEdl();
    const after = withStyle(before, {
      aspectRatio: "16:10",
      captions: { ...before.style.captions, position: "top" },
    });
    const diff = diffEdl(before, after);
    expect(diff.controls).toEqual(["aspectRatio", "captions.position"]);
    expect(diff.tabs).toEqual(["frame", "captions"]);
    expect(diff.regions).toEqual([]);
    expect(diff.wordIds).toEqual([]);
  });

  it("groups the backdrop fields, the shadow fields and the caption look", () => {
    const before = makeEdl();
    const after = withStyle(before, {
      backdropColor: "#123456",
      backdropAngle: 90,
      shadowStrength: 0.9,
      captions: { ...before.style.captions, uppercase: true, textColor: "#fde047" },
    });
    expect(diffEdl(before, after).controls).toEqual(["backdrop", "shadow", "captions.style"]);
  });

  it("reads a missing value and null as the same", () => {
    const before = makeEdl();
    const after = withStyle(before, { accentColor: null });
    expect(diffIsEmpty(diffEdl(before, after))).toBe(true);
  });

  it("marks the theme tab and every tab a theme reaches into", () => {
    const before = makeEdl();
    const theme = THEMES.find((item) => item.style.padding !== before.style.padding) ?? THEMES[0];
    const diff = diffEdl(before, { ...before, style: applyTheme(before.style, theme) });
    expect(diff.controls).toContain("theme");
    expect(diff.tabs).toContain("theme");
    expect(diff.tabs).toContain("frame");
  });

  it("marks a new cut and the words under it", () => {
    const before = makeEdl();
    const after = cutTimeRange(before, 0.8, 2.6);
    const diff = diffEdl(before, after);
    expect(diff.regions).toEqual([{ start: 0.8, end: 2.6, kind: "cut" }]);
    expect(diff.wordIds).toEqual(["w0", "w1"]);
    expect(diff.controls).toEqual([]);
  });

  it("marks a restored cut as restored", () => {
    const cut = cutTimeRange(makeEdl(), 0.8, 2.6);
    const diff = diffEdl(cut, restoreCut(cut, cut.cuts[0].id));
    expect(diff.regions).toHaveLength(1);
    expect(diff.regions[0].kind).toBe("restored");
    expect(diff.wordIds).toEqual(["w0", "w1"]);
  });

  it("ignores cuts that were off before and after", () => {
    const off = { id: "c", start: 1, end: 2, reason: "silence" as const, enabled: false };
    const before = makeEdl({ cuts: [off] });
    const after = { ...before, cuts: [{ ...off, end: 2.5 }] };
    expect(diffEdl(before, after).regions).toEqual([]);
  });

  it("marks zooms and chapters that were added, changed or removed, in time order", () => {
    const before = makeEdl({
      zoomKeyframes: [zoom("z1", 8, 10), zoom("z2", 12, 14)],
      chapters: [{ id: "c1", time: 3, title: "Intro", durationSec: 2, enabled: true }],
    });
    const after: ProjectEDL = {
      ...before,
      zoomKeyframes: [{ ...zoom("z1", 8, 10), scale: 2 }, zoom("z3", 1, 2)],
      chapters: [],
    };
    const diff = diffEdl(before, after);
    expect(diff.regions).toEqual([
      { start: 1, end: 2, kind: "zoom" },
      { start: 3, end: 5, kind: "chapter" },
      { start: 8, end: 10, kind: "zoom" },
      { start: 12, end: 14, kind: "zoom" },
    ]);
    expect(diff.controls).toEqual(["zooms", "chapters"]);
    expect(diff.tabs).toEqual(["camera", "chapters"]);
  });

  it("marks rewritten and new words", () => {
    const before = makeEdl();
    const after: ProjectEDL = {
      ...before,
      words: [before.words[0], { ...before.words[1], text: "changed" }, word("w9", 7)],
    };
    expect(diffEdl(before, after).wordIds).toEqual(["w1", "w9"]);
  });

  it("maps every control it can report to a tab", () => {
    const before = makeEdl();
    const everything = diffEdl(before, {
      ...before,
      zoomKeyframes: [zoom("z", 1, 2)],
      chapters: [{ id: "c", time: 1, title: "A", durationSec: 2, enabled: true }],
      style: {
        ...applyTheme(before.style, THEMES[THEMES.length - 1]),
        aspectRatio: "1:1",
        padding: before.style.padding + 2,
        cornerRadius: before.style.cornerRadius + 1,
        shadow: !before.style.shadow,
        look: { brightness: 0.1, contrast: 0, saturation: 0, warmth: 0, vignette: 0 },
        targetDurationSec: 180,
        silenceMode: "speedup",
        silenceThreshold: 1.1,
        accentColor: "#010203",
        headingFont: "mono" as VideoStyle["headingFont"],
      },
    });
    for (const key of everything.controls) {
      expect(CONTROL_TABS[key], key).toBeTruthy();
    }
  });
});

describe("themeDifferences", () => {
  const base = makeEdl().style;

  it("is empty exactly when the theme still matches", () => {
    for (const theme of THEMES) {
      const applied = applyTheme(base, theme);
      expect(themeDifferences(applied, theme)).toEqual([]);
      expect(themeMatches(applied, theme)).toBe(true);

      const padded = { ...applied, padding: applied.padding + 6 };
      expect(themeMatches(padded, theme)).toBe(false);
      expect(themeDifferences(padded, theme)).toEqual(["Padding"]);
    }
  });

  it("names each changed setting once, in the order the theme lists them", () => {
    const theme = THEMES[0];
    const applied = applyTheme(base, theme);
    const changed: VideoStyle = {
      ...applied,
      backdropColor: "#010203",
      backdropAngle: (applied.backdropAngle + 45) % 360,
      shadow: !applied.shadow,
      captions: {
        ...applied.captions,
        boxColor: "#040506",
        boxOpacity: 0.33,
        preset: applied.captions.preset === "pop" ? "pill" : "pop",
      },
    };
    expect(themeDifferences(changed, theme)).toEqual([
      "Backdrop",
      "Drop shadow",
      "Caption style",
      "Caption box",
    ]);
  });

  it("agrees with themeMatches when fields are absent", () => {
    for (const theme of THEMES) {
      const applied = applyTheme(base, theme);
      const { shadowStrength: _s, headingFont: _h, ...bare } = applied;
      expect(themeDifferences(bare as VideoStyle, theme).length === 0).toBe(
        themeMatches(bare as VideoStyle, theme),
      );
    }
  });
});

describe("receiptTarget", () => {
  it("sends each tool to the tab and control that show its result", () => {
    expect(receiptTarget("set_captions")).toEqual({ tab: "captions", control: "captions.style" });
    expect(receiptTarget("set_aspect_ratio")).toMatchObject({ tab: "frame", control: "aspectRatio" });
    expect(receiptTarget("set_backdrop_color")).toMatchObject({ tab: "frame", control: "backdrop" });
    expect(receiptTarget("set_framing")).toMatchObject({ tab: "frame" });
    expect(receiptTarget("set_theme")).toMatchObject({ tab: "theme" });
    expect(receiptTarget("set_look")).toMatchObject({ tab: "look" });
    expect(receiptTarget("set_cursor")).toMatchObject({ tab: "cursor" });
    expect(receiptTarget("set_pauses_mode")).toMatchObject({ control: "silenceMode" });
    expect(receiptTarget("set_silence_threshold")).toMatchObject({ control: "silenceThreshold" });
  });

  it("sends edits to the recording to the timeline", () => {
    for (const tool of ["cut_words_matching", "cut_time_range", "restore_all_cuts", "tighten_pacing"]) {
      expect(receiptTarget(tool)).toEqual({ timeline: true });
    }
    expect(receiptTarget("add_zoom")).toMatchObject({ tab: "camera", timeline: true });
    expect(receiptTarget("generate_chapters")).toMatchObject({ tab: "chapters", timeline: true });
  });

  it("names controls the inspector knows, and nothing for an unknown tool", () => {
    for (const tool of ["set_captions", "set_look", "set_framing", "add_zoom", "set_cursor"]) {
      const control = receiptTarget(tool)?.control;
      expect(control && CONTROL_TABS[control]).toBe(receiptTarget(tool)?.tab);
    }
    expect(receiptTarget("do_something_else")).toBeNull();
  });
});
