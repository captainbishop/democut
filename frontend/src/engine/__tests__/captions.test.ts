import { describe, expect, it } from "vitest";
import {
  CAPTION_PRESET_IDS,
  normalizeProjectEdl,
  type CaptionPreset,
  type CaptionStyle,
  type ProjectEDL,
  type TranscriptWord,
} from "../../types/edl";
import {
  CAPTION_PRESETS,
  captionChunkFor,
  captionFitFontSize,
  captionFontSize,
  captionPreset,
  captionTextShadow,
  captionWordColor,
  captionWordStates,
} from "../captionStyles";
import { getCaptionChunk } from "../playback";
import parityVectors from "./parity_vectors.json";

const vectors = parityVectors.captions;
const words: TranscriptWord[] = vectors.words.map((word) => ({
  ...word,
  confidence: 1,
  kind: "word",
  cutReason: null,
}));

describe("cross-language caption parity", () => {
  for (const vector of vectors.cases) {
    it(vector.name, () => {
      const preset = vector.preset as CaptionPreset;
      vectors.timestamps.forEach((t, index) => {
        const expected = vector.expected[index];
        const chunk = captionChunkFor(preset, t, words);
        expect(
          chunk.words.map((word) => word.id),
          `t=${t} words`,
        ).toEqual(expected.wordIds);
        expect(chunk.activeWordId, `t=${t} active word`).toBe(
          expected.activeWordId,
        );
        expect(
          captionWordStates(preset, chunk, t, vector.highlight),
          `t=${t} states`,
        ).toEqual(expected.states);
      });
    });
  }

  it("font sizes match the export", () => {
    for (const vector of parityVectors.captionFontSizes) {
      for (const [size, expected] of Object.entries(vector.expected)) {
        vector.shortSides.forEach((shortSide, index) => {
          expect(
            captionFontSize(
              vector.preset as CaptionPreset,
              size as CaptionStyle["size"],
              shortSide,
              vector.minSize,
            ),
            `${vector.preset} ${size} at ${shortSide}px`,
          ).toBe(expected[index]);
        });
      }
    }
  });
});

describe("caption style presets", () => {
  it("has one table row per preset id, pill first", () => {
    expect(CAPTION_PRESETS.map((preset) => preset.id)).toEqual([
      ...CAPTION_PRESET_IDS,
    ]);
    expect(captionPreset(undefined).id).toBe("pill");
    expect(captionPreset("neon" as CaptionPreset).id).toBe("pill");
  });

  it("only pop changes which words are on screen", () => {
    for (const t of vectors.timestamps) {
      const pill = getCaptionChunk(t, words);
      for (const id of CAPTION_PRESET_IDS) {
        const chunk = captionChunkFor(id, t, words);
        if (id === "pop") {
          expect(chunk.words.length).toBeLessThanOrEqual(2);
          expect(chunk.activeWordId).toBe(pill.activeWordId);
        } else {
          expect(chunk).toEqual(pill);
        }
      }
    }
  });

  it("shrinks a wide line in the export's two pixel steps", () => {
    expect(captionFitFontSize(37, 900, 950)).toBe(37);
    // 37px is 1100 wide, 33px is 981 and 31px is 922.
    expect(captionFitFontSize(37, 1100, 950)).toBe(31);
    expect(captionFitFontSize(22, 4000, 950)).toBe(12);
  });

  it("draws a stroke only for the stroked styles", () => {
    const hardShadows = (id: CaptionPreset) =>
      captionTextShadow(captionPreset(id))
        .split(", ")
        .filter((part) => part.includes("em 0 #")).length;
    expect(hardShadows("outline")).toBeGreaterThan(8);
    expect(hardShadows("pop")).toBeGreaterThan(8);
    expect(hardShadows("minimal")).toBe(0);
    expect(hardShadows("karaoke")).toBe(0);
    expect(captionTextShadow(captionPreset("band"))).toBe("none");
  });

  it("dims the words karaoke has not reached", () => {
    const karaoke = captionPreset("karaoke");
    expect(captionWordColor(karaoke, "plain")).toBe("#ffffff");
    expect(captionWordColor(karaoke, "accent")).toBe("#a5b4fc");
    expect(captionWordColor(karaoke, "dim")).toBe("rgba(255, 255, 255, 0.5)");
  });
});

describe("normalizeProjectEdl caption preset", () => {
  function edlWithCaptions(captions: Partial<CaptionStyle>): ProjectEDL {
    return {
      projectId: "p1",
      style: { captions },
    } as unknown as ProjectEDL;
  }

  it("loads projects saved without a preset as pill", () => {
    const edl = normalizeProjectEdl(
      edlWithCaptions({ enabled: true, position: "top", size: "large" }),
    );
    expect(edl.style.captions).toEqual({
      enabled: true,
      position: "top",
      highlightActiveWord: true,
      size: "large",
      preset: "pill",
    });
  });

  it("keeps a saved preset and replaces one it does not know", () => {
    for (const preset of CAPTION_PRESET_IDS) {
      expect(
        normalizeProjectEdl(edlWithCaptions({ preset })).style.captions.preset,
      ).toBe(preset);
    }
    expect(
      normalizeProjectEdl(
        edlWithCaptions({ preset: "neon" as CaptionPreset }),
      ).style.captions.preset,
    ).toBe("pill");
  });
});
