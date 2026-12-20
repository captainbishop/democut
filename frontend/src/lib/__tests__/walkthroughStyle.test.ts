import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { repoDemoBody } from "../../api/client";
import type { GenerationReceipt } from "../../types/edl";
import { generationDetails } from "../generation";
import {
  parseWalkthroughStyle,
  readStoredVoiceOver,
  readStoredWalkthroughStyle,
  storeVoiceOver,
  storeWalkthroughStyle,
  voiceOverDefault,
} from "../walkthroughLength";

function memoryStorage() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => void values.set(key, value),
    removeItem: (key: string) => void values.delete(key),
  };
}

describe("walkthrough style and voice-over", () => {
  beforeEach(() => {
    vi.stubGlobal("window", { localStorage: memoryStorage() });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("starts as a film without a voice-over", () => {
    expect(readStoredWalkthroughStyle()).toBe("film");
    expect(readStoredVoiceOver("film")).toBe(false);
    expect(readStoredVoiceOver("tour")).toBe(true);
    expect(voiceOverDefault("tour")).toBe(true);
    expect(parseWalkthroughStyle("anything")).toBe("film");
  });

  it("remembers the style and the voice-over choice for each style", () => {
    storeWalkthroughStyle("tour");
    storeVoiceOver("film", true);
    storeVoiceOver("tour", false);
    expect(readStoredWalkthroughStyle()).toBe("tour");
    expect(readStoredVoiceOver("film")).toBe(true);
    expect(readStoredVoiceOver("tour")).toBe(false);
  });

  it("falls back to the defaults when storage is unavailable", () => {
    vi.stubGlobal("window", {});
    expect(readStoredWalkthroughStyle()).toBe("film");
    expect(readStoredVoiceOver("tour")).toBe(true);
  });
});

describe("walkthrough request and receipt", () => {
  it("sends the style and voice-over only when they are set", () => {
    const body = JSON.parse(
      repoDemoBody({ repoUrl: "https://acme.dev", format: "film", narration: false }),
    );
    expect(body).toMatchObject({ format: "film", narration: false });
    const plain = JSON.parse(repoDemoBody({ repoUrl: "owner/repo", mode: "product" }));
    expect("format" in plain || "narration" in plain).toBe(false);
  });

  it("shows the format and the look on the receipt", () => {
    const receipt: GenerationReceipt = {
      engine: "local",
      model: null,
      latencyMs: null,
      style: "",
      targetDurationSec: 30,
      plannedSteps: 3,
      recordedSteps: 3,
      format: "film",
      narration: false,
      theme: "clean-light",
      accentColor: "#2563eb",
      look: "Clean Light sets off the light page, and the accent is the page's own colour #2563eb.",
    };
    const lines = generationDetails(receipt, 28);
    expect(lines).toContain("Format: Film, voice-over off");
    expect(lines).toContain(
      "Look: Clean Light sets off the light page, and the accent is the page's own colour #2563eb.",
    );
    expect(
      generationDetails({ ...receipt, look: "", format: "tour", narration: true }, 28),
    ).toEqual(
      expect.arrayContaining(["Format: Tour, voice-over on", "Look: clean-light, accent #2563eb"]),
    );
  });
});
