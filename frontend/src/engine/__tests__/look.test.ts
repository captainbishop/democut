import { describe, expect, it } from "vitest";
import {
  LOOK_FIELDS,
  NEUTRAL_LOOK,
  normalizeLook,
  normalizeProjectEdl,
  type ProjectEDL,
  type VideoLook,
} from "../../types/edl";
import {
  formatLookValue,
  gradePixel,
  LOOK,
  lookFactors,
  lookFilterCss,
  lookIsNeutral,
  LOOK_PRESETS,
  lookRange,
  lookTintCss,
  lookVignetteCss,
  matchLookPreset,
  vignetteAlpha,
  type Rgb,
} from "../look";
import parityVectors from "./parity_vectors.json";

const look = (patch: Partial<VideoLook>): VideoLook => ({ ...NEUTRAL_LOOK, ...patch });

describe("look", () => {
  it("lists the same five fields as the shared table", () => {
    expect([...LOOK_FIELDS]).toEqual(LOOK.fields);
    expect(LOOK_PRESETS.map((preset) => preset.id)).toEqual([
      "natural",
      "vivid",
      "soft",
      "warm",
      "cool",
      "black-and-white",
    ]);
    for (const preset of LOOK_PRESETS) {
      expect(Object.keys(preset.look)).toEqual(LOOK.fields);
    }
  });

  it("is neutral only when every value is 0", () => {
    expect(lookIsNeutral(NEUTRAL_LOOK)).toBe(true);
    expect(lookIsNeutral(undefined)).toBe(true);
    expect(lookIsNeutral({})).toBe(true);
    expect(lookIsNeutral(look({ vignette: 0.05 }))).toBe(false);
    expect(lookIsNeutral(LOOK_PRESETS[0].look)).toBe(true);
  });

  it("fills in and clamps a look when a project loads", () => {
    expect(normalizeLook(undefined)).toEqual(NEUTRAL_LOOK);
    expect(
      normalizeLook({ brightness: 4, contrast: -3, vignette: -1, warmth: Number.NaN }),
    ).toEqual({ brightness: 1, contrast: -1, saturation: 0, warmth: 0, vignette: 0 });
    const edl = normalizeProjectEdl({ style: {} } as unknown as ProjectEDL);
    expect(edl.style.look).toEqual(NEUTRAL_LOOK);
  });

  it("grades sample pixels the way the export does", () => {
    for (const vector of parityVectors.looks) {
      const factors = lookFactors(vector.look);
      expect(factors.brightness).toBeCloseTo(vector.factors.brightness, 6);
      expect(factors.contrast).toBeCloseTo(vector.factors.contrast, 6);
      expect(factors.saturation).toBeCloseTo(vector.factors.saturation, 6);
      expect(factors.vignette).toBeCloseTo(vector.factors.vignette, 6);
      factors.tint.forEach((share, index) =>
        expect(share).toBeCloseTo(vector.factors.tint[index], 6),
      );
      parityVectors.lookPixels.forEach((pixel, index) => {
        const graded = gradePixel(pixel as Rgb, vector.look);
        graded.forEach((channel, at) =>
          expect(channel, `${JSON.stringify(vector.look)} ${pixel}`).toBeCloseTo(
            vector.expected[index][at],
            6,
          ),
        );
      });
    }
  });

  it("leaves a pixel alone when the look is neutral", () => {
    for (const pixel of parityVectors.lookPixels) {
      gradePixel(pixel as Rgb, NEUTRAL_LOOK).forEach((channel, index) =>
        expect(channel).toBeCloseTo(pixel[index], 9),
      );
    }
  });

  it("shades the vignette the way the export does", () => {
    for (const vector of parityVectors.vignette) {
      expect(vignetteAlpha(vector.distance, vector.amount), JSON.stringify(vector)).toBeCloseTo(
        vector.alpha,
        6,
      );
    }
    expect(vignetteAlpha(0, 1)).toBe(0);
    expect(vignetteAlpha(1, 1)).toBeCloseTo(LOOK.vignetteMax, 9);
    expect(vignetteAlpha(2, 1)).toBeCloseTo(LOOK.vignetteMax, 9);
  });

  it("writes the CSS filter from the same factors", () => {
    expect(lookFilterCss(NEUTRAL_LOOK)).toBeUndefined();
    expect(lookFilterCss(undefined)).toBeUndefined();
    expect(lookFilterCss(look({ warmth: 0.5, vignette: 0.5 }))).toBeUndefined();
    expect(lookFilterCss(look({ brightness: 0.5 }))).toBe("brightness(1.2)");
    expect(
      lookFilterCss(look({ brightness: -0.25, contrast: 0.2, saturation: -1 })),
    ).toBe("brightness(0.9) contrast(1.1) saturate(0)");
  });

  it("tints with a color that only takes light away", () => {
    expect(lookTintCss(NEUTRAL_LOOK)).toBeNull();
    expect(lookTintCss(look({ warmth: 1 }))).toBe("rgb(255, 240, 199)");
    expect(lookTintCss(look({ warmth: -1 }))).toBe("rgb(204, 237, 255)");
    expect(lookTintCss(look({ warmth: 0.5 }))).toBe("rgb(255, 247, 227)");
  });

  it("draws the vignette as a gradient through the shared stops", () => {
    expect(lookVignetteCss(NEUTRAL_LOOK)).toBeNull();
    expect(lookVignetteCss(look({ vignette: 1 }))).toBe(
      "radial-gradient(ellipse farthest-corner at center, rgba(0, 0, 0, 0) 40%, " +
        "rgba(0, 0, 0, 0.09) 65%, rgba(0, 0, 0, 0.375) 85%, rgba(0, 0, 0, 0.75) 100%)",
    );
  });

  it("names the one-tap look a set of values belongs to", () => {
    for (const preset of LOOK_PRESETS) {
      expect(matchLookPreset(preset.look)?.id).toBe(preset.id);
    }
    expect(matchLookPreset(undefined)?.id).toBe("natural");
    expect(matchLookPreset(look({ warmth: 0.41 }))).toBeNull();
  });

  it("shows slider values as signed whole numbers", () => {
    expect(formatLookValue("warmth", 0.2)).toBe("+20");
    expect(formatLookValue("warmth", -0.35)).toBe("-35");
    expect(formatLookValue("contrast", 0)).toBe("0");
    expect(formatLookValue("vignette", 0.4)).toBe("40");
    expect(lookRange("vignette")).toEqual([0, 1]);
    expect(lookRange("brightness")).toEqual([-1, 1]);
  });
});
