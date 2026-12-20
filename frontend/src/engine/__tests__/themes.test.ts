import { describe, expect, it } from "vitest";
import {
  CAPTION_FONT_IDS,
  CAPTION_PRESET_IDS,
  DEFAULT_SHADOW_STRENGTH,
  normalizeProjectEdl,
  type ProjectEDL,
  type VideoStyle,
} from "../../types/edl";
import { BACKDROP_PRESETS } from "../backdrops";
import { captionLook } from "../captionStyles";
import {
  applyTheme,
  DEFAULT_ACCENT,
  shadowCss,
  shadowOpacity,
  themeById,
  themeMatches,
  themePreviewStyle,
  THEMES,
  THEME_SHADOW,
  themeState,
} from "../themes";
import parityVectors from "./parity_vectors.json";

function freshStyle(): VideoStyle {
  const edl = {
    projectId: "p",
    source: {},
    words: [],
    cuts: [],
    zoomKeyframes: [],
    waveform: { samplesPerSecond: 20, peaks: [] },
    style: {
      aspectRatio: "16:9",
      padding: 48,
      cornerRadius: 18,
      shadow: true,
      backdrop: "midnight-indigo",
      targetDurationSec: 120,
    },
    status: "ready",
    errorMessage: null,
  } as unknown as ProjectEDL;
  return normalizeProjectEdl(edl).style;
}

const theme = (id: string) => themeById(id)!;

describe("themes", () => {
  it("has ten themes with ids, labels and hints of their own", () => {
    expect(THEMES.map((item) => item.id)).toEqual([
      "midnight",
      "clean-light",
      "paper",
      "graphite",
      "aurora",
      "sunset",
      "ocean",
      "terminal",
      "blueprint",
      "mono",
    ]);
    expect(new Set(THEMES.map((item) => item.label)).size).toBe(10);
    for (const item of THEMES) expect(item.hint.length).toBeGreaterThan(10);
    expect(themeById("neon")).toBeNull();
    expect(themeById(null)).toBeNull();
  });

  it("uses only backdrops, fonts and caption styles that exist", () => {
    const backdrops = new Set<string>([
      ...BACKDROP_PRESETS.map((preset) => preset.id),
      "custom-color",
      "custom-gradient",
    ]);
    const fonts = new Set<string>(["default", ...CAPTION_FONT_IDS]);
    for (const item of THEMES) {
      expect(backdrops.has(item.style.backdrop), item.id).toBe(true);
      expect(fonts.has(item.style.headingFont), item.id).toBe(true);
      expect(fonts.has(item.captions.font), item.id).toBe(true);
      expect(CAPTION_PRESET_IDS).toContain(item.captions.preset);
      for (const color of [item.style.backdropColor, item.style.backdropColor2]) {
        expect(color).toMatch(/^#[0-9a-f]{6}$/);
      }
      expect(item.style.accentColor ?? "#000000").toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  it("treats a project from before themes as the Midnight look with no theme chosen", () => {
    const style = freshStyle();
    expect(style.theme).toBeNull();
    expect(style.accentColor).toBeNull();
    expect(style.headingFont).toBe("default");
    expect(style.shadowStrength).toBe(DEFAULT_SHADOW_STRENGTH);
    expect(themeMatches(style, theme("midnight"))).toBe(true);
    for (const item of THEMES) expect(themeState(style, item)).toBe("none");
  });

  it("drops theme values it does not know when a project loads", () => {
    const style = normalizeProjectEdl({
      style: {
        ...freshStyle(),
        shadowStrength: 9,
        accentColor: "orange",
        headingFont: "papyrus",
        theme: 4,
      },
    } as unknown as ProjectEDL).style;
    expect(style.shadowStrength).toBe(1);
    expect(style.accentColor).toBeNull();
    expect(style.headingFont).toBe("default");
    expect(style.theme).toBeNull();
  });

  it("copies a theme's values in and leaves the rest of the style alone", () => {
    const before: VideoStyle = {
      ...freshStyle(),
      aspectRatio: "9:16",
      targetDurationSec: 60,
      look: { brightness: 0, contrast: 0.2, saturation: 0, warmth: 0.3, vignette: 0 },
    };
    before.captions = { ...before.captions, enabled: false, position: "top", size: "large" };
    for (const item of THEMES) {
      const after = applyTheme(before, item);
      expect(after.theme).toBe(item.id);
      expect(after).toMatchObject(item.style);
      expect(after.captions).toMatchObject(item.captions);
      expect(after.aspectRatio).toBe("9:16");
      expect(after.targetDurationSec).toBe(60);
      expect(after.look).toEqual(before.look);
      expect(after.captions).toMatchObject({
        enabled: false,
        position: "top",
        size: "large",
      });
      expect(themeState(after, item)).toBe("applied");
    }
    // The style passed in is not changed.
    expect(before.theme).toBeNull();
  });

  it("says a theme is modified once one of its values changes, until it is reapplied", () => {
    const clean = theme("clean-light");
    const applied = applyTheme(freshStyle(), clean);
    const edited = { ...applied, padding: applied.padding + 8 };
    expect(themeState(edited, clean)).toBe("modified");
    expect(themeState(edited, theme("paper"))).toBe("none");
    const recolored = {
      ...applied,
      captions: { ...applied.captions, textColor: "#000000" },
    };
    expect(themeState(recolored, clean)).toBe("modified");
    expect(themeState(applyTheme(edited, clean), clean)).toBe("applied");
    // Values a theme does not set leave it applied.
    const reshaped: VideoStyle = {
      ...applied,
      aspectRatio: "1:1",
      look: { brightness: 0.2, contrast: 0, saturation: 0, warmth: 0, vignette: 0.3 },
    };
    expect(themeState(reshaped, clean)).toBe("applied");
  });

  it("makes the shadow as dark as the export does", () => {
    for (const vector of parityVectors.shadowOpacity) {
      expect(shadowOpacity(vector.strength), `${vector.strength}`).toBeCloseTo(
        vector.opacity,
        6,
      );
    }
    expect(shadowOpacity(undefined)).toBe(THEME_SHADOW.defaultOpacity);
    expect(shadowOpacity(DEFAULT_SHADOW_STRENGTH)).toBe(0.55);
  });

  it("draws the shadow in shares of the frame height", () => {
    const style = { shadow: true, shadowStrength: 0.5 };
    expect(shadowCss(style, 1000)).toBe("0 12.00px 44.00px rgba(0, 0, 0, 0.550)");
    expect(shadowCss(style, 500)).toBe("0 6.00px 22.00px rgba(0, 0, 0, 0.550)");
    expect(shadowCss({ shadow: false, shadowStrength: 1 }, 1000)).toBe("none");
    expect(shadowCss({ shadow: true, shadowStrength: 0 }, 1000)).toBe("none");
    expect(shadowCss({ shadow: true }, 1000)).toBe(shadowCss(style, 1000));
  });

  it("gives captions the video's accent unless they have their own", () => {
    for (const vector of parityVectors.captionAccents) {
      const look = captionLook(vector.captions as never, vector.accent);
      expect({ accent: look.accent, recolored: look.recolored }).toEqual(
        vector.expected,
      );
    }
    expect(captionLook({ preset: "pill" }, null)).toEqual(captionLook({ preset: "pill" }));
  });

  it("builds a whole style to draw a thumbnail with", () => {
    for (const item of THEMES) {
      const style = themePreviewStyle(item);
      expect(style.theme).toBe(item.id);
      expect(themeMatches(style, item)).toBe(true);
      expect(style.captions.enabled).toBe(true);
    }
    expect(DEFAULT_ACCENT).toBe("#818cf8");
  });
});
