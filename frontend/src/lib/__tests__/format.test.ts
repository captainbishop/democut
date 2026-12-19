import { describe, expect, it } from "vitest";
import {
  normalizeProjectEdl,
  type GenerationReceipt,
  type ProjectEDL,
} from "../../types/edl";
import {
  DEFAULT_WALKTHROUGH_LENGTH,
  WALKTHROUGH_LENGTHS,
  formatLatency,
  formatWalkthroughLength,
  parseWalkthroughLength,
  shortModelName,
} from "../format";
import { generationDetails, generationLabel } from "../generation";

function makeReceipt(
  overrides: Partial<GenerationReceipt> = {},
): GenerationReceipt {
  return {
    engine: "nexus",
    model: "accounts/fireworks/models/nexus-auto",
    latencyMs: 3421,
    style: "Calm guided tour of the dashboard",
    targetDurationSec: 60,
    plannedSteps: 9,
    recordedSteps: 8,
    ...overrides,
  };
}

describe("walkthrough length", () => {
  it("labels every offered length", () => {
    expect(WALKTHROUGH_LENGTHS.map(formatWalkthroughLength)).toEqual([
      "30s",
      "1 min",
      "90s",
      "2 min",
      "3 min",
    ]);
  });

  it("labels lengths outside the offered set", () => {
    expect(formatWalkthroughLength(20)).toBe("20s");
    expect(formatWalkthroughLength(45)).toBe("45s");
    expect(formatWalkthroughLength(150)).toBe("150s");
    expect(formatWalkthroughLength(59.6)).toBe("1 min");
    expect(formatWalkthroughLength(0)).toBe("0s");
    expect(formatWalkthroughLength(-5)).toBe("0s");
    expect(formatWalkthroughLength(Number.NaN)).toBe("0s");
  });

  it("restores a saved length only when it is one of the options", () => {
    expect(DEFAULT_WALKTHROUGH_LENGTH).toBe(60);
    expect(parseWalkthroughLength("30")).toBe(30);
    expect(parseWalkthroughLength("180")).toBe(180);
    expect(parseWalkthroughLength(" 90 ")).toBe(90);
    for (const raw of [null, "", "  ", "45", "0", "-60", "60s", "abc", "1e2", "Infinity"]) {
      expect(parseWalkthroughLength(raw), String(raw)).toBe(60);
    }
  });
});

describe("receipt formatting", () => {
  it("formats latency as seconds with one decimal", () => {
    expect(formatLatency(3421)).toBe("3.4s");
    expect(formatLatency(950)).toBe("0.9s");
    expect(formatLatency(12000)).toBe("12.0s");
    expect(formatLatency(0)).toBe("0.0s");
    expect(formatLatency(-40)).toBe("0.0s");
    expect(formatLatency(Number.NaN)).toBe("0.0s");
  });

  it("drops the Fireworks account path from model names", () => {
    expect(shortModelName("accounts/fireworks/models/nexus-auto")).toBe("nexus-auto");
    expect(shortModelName("nexus-auto")).toBe("nexus-auto");
    expect(shortModelName("")).toBeNull();
    expect(shortModelName(null)).toBeNull();
    expect(shortModelName(undefined)).toBeNull();
  });

  it("names the director on the pill", () => {
    expect(generationLabel(makeReceipt())).toBe("Directed by Nexus Auto");
    expect(generationLabel(makeReceipt({ engine: "local" }))).toBe("Directed locally");
  });

  it("lists every detail of a Nexus take", () => {
    expect(generationDetails(makeReceipt(), 57.8)).toEqual([
      "Style: Calm guided tour of the dashboard",
      "Model: nexus-auto · 3.4s",
      "Length: aimed for 1 min, recorded 0:57",
      "Steps: 8 of 9 recorded",
    ]);
  });

  it("leaves out lines with nothing to report", () => {
    expect(
      generationDetails(makeReceipt({ latencyMs: null, style: "  " }), 92),
    ).toEqual([
      "Model: nexus-auto",
      "Length: aimed for 1 min, recorded 1:32",
      "Steps: 8 of 9 recorded",
    ]);
    expect(
      generationDetails(
        makeReceipt({
          engine: "local",
          model: null,
          latencyMs: null,
          targetDurationSec: 90,
          plannedSteps: 6,
          recordedSteps: 6,
        }),
        88,
      ),
    ).toEqual([
      "Style: Calm guided tour of the dashboard",
      "Length: aimed for 90s, recorded 1:28",
      "Steps: 6 of 6 recorded",
    ]);
  });

  it("keeps the model line off local takes", () => {
    const lines = generationDetails(
      makeReceipt({ engine: "local", model: "nexus-auto", latencyMs: 1200 }),
      60,
    );
    expect(lines.some((line) => line.startsWith("Model:"))).toBe(false);
  });
});

describe("normalizeProjectEdl", () => {
  const base = {
    projectId: "p1",
    source: {
      filename: "demo.mp4",
      width: 1920,
      height: 1080,
      fps: 30,
      duration: 60,
      hasAudio: true,
      mediaUrl: "/media/p1/source.mp4",
    },
    words: [],
    cuts: [],
    zoomKeyframes: [],
    waveform: { samplesPerSecond: 50, peaks: [] },
    style: {},
    status: "ready",
    errorMessage: null,
  } as unknown as ProjectEDL;

  it("keeps the generation receipt so saving sends it back", () => {
    const generation = makeReceipt();
    const normalized = normalizeProjectEdl({ ...base, generation });
    expect(normalized.generation).toEqual(generation);
    expect(JSON.parse(JSON.stringify(normalized)).generation).toEqual(generation);
  });

  it("leaves projects without a receipt untouched", () => {
    expect("generation" in normalizeProjectEdl(base)).toBe(false);
    expect(normalizeProjectEdl({ ...base, generation: null }).generation).toBeNull();
  });
});
