import { describe, expect, it } from "vitest";
import {
  CAPTION_FONT_IDS,
  CAPTION_LOOK_DEFAULTS,
  CAPTION_SCALE_MAX,
  CAPTION_SCALE_MIN,
  normalizeCaptionStyle,
  normalizeProjectEdl,
  type CaptionFont,
  type CaptionPreset,
  type CaptionStyle,
  type ProjectEDL,
} from "../../types/edl";
import {
  CAPTION_FONTS,
  CAPTION_GUARD_STROKE,
  captionBaselineShift,
  captionBoxColor,
  captionFont,
  captionFontMetrics,
  captionFontSize,
  captionHaloIsLight,
  captionLook,
  captionNeedsGuard,
  captionPillLayout,
  captionPillMetrics,
  captionPreset,
  captionTextShadow,
  captionWordColor,
  captionWordShadow,
  captionWordText,
  contrastRatio,
  relativeLuminance,
} from "../captionStyles";
import {
  captionFontFaceCss,
  captionFontFamily,
  captionFontStack,
  captionFontUrl,
} from "../captionFonts";
import look from "../caption-look.json";
import parityVectors from "./parity_vectors.json";

const SIZES = ["small", "medium", "large"] as const;

describe("caption look parity", () => {
  it("scales font sizes the way the export does", () => {
    for (const vector of parityVectors.captionScaledFontSizes) {
      for (const size of SIZES) {
        const actual = vector.shortSides.map((shortSide) =>
          captionFontSize(
            vector.preset as CaptionPreset,
            size,
            shortSide,
            vector.minSize,
            vector.scale,
          ),
        );
        expect(actual, `${vector.preset} ${size} x${vector.scale}`).toEqual(
          vector.expected[size],
        );
      }
    }
  });

  it("leaves font sizes alone at scale 1", () => {
    for (const vector of parityVectors.captionFontSizes) {
      for (const size of SIZES) {
        for (const shortSide of vector.shortSides) {
          expect(
            captionFontSize(
              vector.preset as CaptionPreset,
              size,
              shortSide,
              vector.minSize,
              1,
            ),
          ).toBe(
            captionFontSize(
              vector.preset as CaptionPreset,
              size,
              shortSide,
              vector.minSize,
            ),
          );
        }
      }
    }
  });

  it("fills in a caption style the way the export does", () => {
    for (const vector of parityVectors.captionLooks) {
      const actual = captionLook(vector.captions as Partial<CaptionStyle>);
      expect(actual, JSON.stringify(vector.captions)).toEqual(vector.expected);
    }
  });

  it("picks outline tones and guards the way the export does", () => {
    for (const vector of parityVectors.captionHalos) {
      expect(captionHaloIsLight(vector.fill), vector.fill).toBe(vector.light);
      expect(
        captionNeedsGuard(vector.fill, vector.box, vector.boxAlpha),
        `${vector.fill} on ${vector.box}`,
      ).toBe(vector.guard);
    }
  });

  it("pads the pill the way the export does", () => {
    for (const vector of parityVectors.captionPillMetrics) {
      const { gap, padX, padY } = captionPillMetrics(
        vector.fontSize,
        vector.shrunk,
      );
      expect([gap, padX, padY], `${vector.fontSize}px`).toEqual(vector.expected);
    }
  });
});

describe("caption look", () => {
  it("measures contrast as WCAG does", () => {
    expect(relativeLuminance("#000000")).toBe(0);
    expect(relativeLuminance("#ffffff")).toBeCloseTo(1, 6);
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 6);
    expect(contrastRatio("#ffffff", "#000000")).toBeCloseTo(21, 6);
    expect(contrastRatio("#767676", "#ffffff")).toBeCloseTo(4.54, 2);
  });

  it("keeps the preset's colors until one is chosen", () => {
    expect(captionLook({ preset: "pill" })).toMatchObject({
      text: "#ffffff",
      accent: "#4f46e5",
      box: "#0a0a10",
      boxAlpha: 0.784,
      recolored: false,
    });
    expect(captionLook({ preset: "karaoke" }).accent).toBe("#a5b4fc");
    expect(captionLook({ preset: "band" }).boxAlpha).toBe(0.72);
    expect(captionLook({ preset: "band", boxOpacity: 0 })).toMatchObject({
      boxAlpha: 0,
      recolored: true,
    });
    expect(captionBoxColor(captionLook({ preset: "band", boxColor: "#ff0000" }))).toBe(
      "rgba(255, 0, 0, 0.72)",
    );
  });

  it("keeps the scale inside its range", () => {
    expect(captionLook({ scale: 9 }).scale).toBe(CAPTION_SCALE_MAX);
    expect(captionLook({ scale: 0.1 }).scale).toBe(CAPTION_SCALE_MIN);
    expect([CAPTION_SCALE_MIN, CAPTION_SCALE_MAX]).toEqual([
      look.scaleMin,
      look.scaleMax,
    ]);
  });

  it("colors words with the chosen colors", () => {
    const karaoke = captionPreset("karaoke");
    const chosen = captionLook({
      preset: "karaoke",
      textColor: "#fde047",
      accentColor: "#166534",
    });
    expect(captionWordColor(karaoke, "plain", chosen)).toBe("#fde047");
    expect(captionWordColor(karaoke, "accent", chosen)).toBe("#166534");
    expect(captionWordColor(karaoke, "dim", chosen)).toBe(
      "rgba(253, 224, 71, 0.5)",
    );
  });

  it("shows capitals only when asked", () => {
    expect(captionWordText("Straße", captionLook({ uppercase: true }))).toBe(
      "STRASSE",
    );
    expect(captionWordText("it.", captionLook({}))).toBe("it.");
  });

  it("gives every word the preset's shadow until a color is chosen", () => {
    for (const preset of ["minimal", "outline", "band", "karaoke", "pop"] as const) {
      const spec = captionPreset(preset);
      const plain = captionLook({ preset, font: "comfortaa", scale: 2 });
      for (const state of ["plain", "accent", "dim"] as const) {
        expect(captionWordShadow(spec, state, plain)).toBe(captionTextShadow(spec));
      }
    }
  });

  it("gives a dark word a light outline and shadow", () => {
    const minimal = captionPreset("minimal");
    const outline = captionPreset("outline");
    const dark = { textColor: "#0a0a10", accentColor: "#fde047" };
    const shadow = captionWordShadow(
      minimal,
      "plain",
      captionLook({ preset: "minimal", ...dark }),
    );
    expect(shadow).toContain("rgba(255, 255, 255,");
    expect(shadow).not.toContain("rgba(0, 0, 0,");
    const outlined = captionLook({ preset: "outline", ...dark });
    expect(captionWordShadow(outline, "plain", outlined)).toContain("em 0 #ffffff");
    // The spoken word is light, so it keeps the dark outline.
    expect(captionWordShadow(outline, "accent", outlined)).toContain("em 0 #0a0a10");
  });

  it("outlines band text that is too close to the bar", () => {
    const band = captionPreset("band");
    const ring = (shadow: string) =>
      shadow.split(", ").filter((part) => part.includes("em 0 #")).length;
    const readable = captionLook({ preset: "band", textColor: "#fde047" });
    expect(captionWordShadow(band, "plain", readable)).toBe("none");
    const lost = captionLook({ preset: "band", textColor: "#ffffff", boxColor: "#ffffff" });
    const shadow = captionWordShadow(band, "plain", lost);
    expect(ring(shadow)).toBeGreaterThan(8);
    expect(shadow).toContain(`${CAPTION_GUARD_STROKE.toFixed(4)}em 0.0000em 0 #0a0a10`);
    const clear = captionLook({ preset: "band", boxOpacity: 0.2 });
    expect(ring(captionWordShadow(band, "plain", clear))).toBeGreaterThan(8);
  });

  it("shrinks a pill that is too wide in the export's two pixel steps", () => {
    // Six words 400px wide at 28px fit a 1920px frame.
    expect(captionPillLayout(28, 400, 6, 1920)).toEqual({
      fontSize: 28,
      gap: 10,
      padX: 20,
      padY: 10,
    });
    // At 91px they are 1300px wide plus gaps, too wide for a 1080px frame.
    const shrunk = captionPillLayout(91, 1300, 6, 1080);
    expect(shrunk.fontSize).toBeLessThan(91);
    expect((91 - shrunk.fontSize) % 2).toBe(0);
    const { gap, padX } = shrunk;
    expect((1300 * shrunk.fontSize) / 91 + gap * 5).toBeLessThanOrEqual(
      Math.floor(1080 * 0.88) - 2 * padX,
    );
    expect(captionPillLayout(20, 9000, 6, 500).fontSize).toBe(12);
  });
});

describe("caption fonts", () => {
  it("lists the fonts the model accepts", () => {
    expect(CAPTION_FONTS.map((font) => font.id)).toEqual([...CAPTION_FONT_IDS]);
    expect(captionFont("default")).toBeNull();
    expect(captionFont(undefined)).toBeNull();
    expect(captionFont("comfortaa")?.file).toBe("Comfortaa-Bold.ttf");
  });

  it("lays the default face out with Inter's metrics", () => {
    expect(captionFontMetrics("default")).toBe(captionFont("inter"));
    expect(captionFontMetrics("inter")).toMatchObject({
      capHeight: 0.728,
      descent: 0.216,
    });
    // Inter's capitals already sit at the top of a cap-height line box.
    expect(Math.abs(captionBaselineShift(captionFontMetrics("inter")))).toBeLessThan(0.002);
    expect(captionBaselineShift(captionFontMetrics("bebas-neue"))).toBeCloseTo(0.104, 3);
  });

  it("loads every font from the app's own font route", () => {
    const css = captionFontFaceCss();
    const urls = [...css.matchAll(/url\("([^"]+)"\)/g)].map((match) => match[1]);
    expect(urls).toEqual(CAPTION_FONTS.map((font) => `/api/fonts/${font.file}`));
    expect(css).not.toMatch(/https?:/);
    expect(css.match(/@font-face/g)).toHaveLength(CAPTION_FONTS.length);
    expect(css.match(/font-weight: 700/g)).toHaveLength(CAPTION_FONTS.length);
    for (const font of CAPTION_FONTS) {
      expect(captionFontUrl(font)).toBe(`/api/fonts/${font.file}`);
      expect(css).toContain(`font-family: "${captionFontFamily(font)}"`);
      const format = font.file.endsWith(".ttf") ? "truetype" : "opentype";
      expect(css).toContain(`${font.file}") format("${format}")`);
    }
  });

  it("names a font family only for a chosen font", () => {
    expect(captionFontStack("default")).toBeUndefined();
    expect(captionFontStack(undefined)).toBeUndefined();
    expect(captionFontStack("papyrus" as CaptionFont)).toBeUndefined();
    expect(captionFontStack("roboto-slab")).toBe(
      '"DemoCut Roboto Slab", var(--font-sans)',
    );
  });
});

describe("normalizeCaptionStyle", () => {
  it("leaves the look fields out of a project saved before they existed", () => {
    const captions = normalizeCaptionStyle({ enabled: true, preset: "band" });
    for (const field of Object.keys(CAPTION_LOOK_DEFAULTS)) {
      if (field === "size") continue;
      expect(captions[field as keyof CaptionStyle], field).toBeUndefined();
    }
    // Absent fields draw as the defaults.
    expect(captionLook(captions)).toEqual(captionLook({ preset: "band" }));
  });

  it("keeps valid look values", () => {
    const saved: CaptionStyle = {
      enabled: true,
      position: "top",
      highlightActiveWord: false,
      size: "large",
      preset: "pop",
      font: "jetbrains-mono",
      scale: 1.35,
      textColor: "#FDE047",
      accentColor: null,
      boxColor: "#1e3a8a",
      boxOpacity: 0.4,
      uppercase: true,
    };
    expect(normalizeCaptionStyle(saved)).toEqual({
      ...saved,
      textColor: "#fde047",
    });
  });

  it("drops look values it does not know", () => {
    const captions = normalizeCaptionStyle({
      font: "papyrus",
      scale: 40,
      textColor: "yellow",
      accentColor: 7,
      boxOpacity: -2,
      uppercase: "yes",
    } as unknown as Partial<CaptionStyle>);
    expect(captions.font).toBeUndefined();
    expect(captions.scale).toBe(CAPTION_SCALE_MAX);
    expect(captions.textColor).toBeNull();
    expect(captions.accentColor).toBeNull();
    expect(captions.boxOpacity).toBe(0);
    expect(captions.uppercase).toBeUndefined();
    expect(
      normalizeCaptionStyle({ scale: Number.NaN, boxOpacity: Number.NaN }),
    ).toMatchObject({ scale: undefined, boxOpacity: null });
  });

  it("runs on every project that is opened", () => {
    const edl = normalizeProjectEdl({
      projectId: "p1",
      style: { captions: { preset: "karaoke", font: "comfortaa", scale: 0.2 } },
    } as unknown as ProjectEDL);
    expect(edl.style.captions).toMatchObject({
      preset: "karaoke",
      font: "comfortaa",
      scale: CAPTION_SCALE_MIN,
    });
  });

  it("resets to values that draw the preset's own look", () => {
    const reset = { ...captionLook({ preset: "pill", ...CAPTION_LOOK_DEFAULTS }) };
    expect(reset).toEqual(captionLook({ preset: "pill" }));
  });
});
