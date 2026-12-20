import { describe, expect, it } from "vitest";
import {
  GIF_LARGE_DURATION_SEC,
  GIF_MAX_DURATION_SEC,
  exportFailureText,
  gifLengthNote,
  isGifPreset,
  previewBoxStyle,
} from "../exportPresets";

describe("gifLengthNote", () => {
  it("says nothing for a short edit", () => {
    expect(gifLengthNote(8.2)).toBeNull();
    expect(gifLengthNote(GIF_LARGE_DURATION_SEC)).toBeNull();
  });

  it("warns about size past a minute without blocking", () => {
    const note = gifLengthNote(GIF_LARGE_DURATION_SEC + 1);
    expect(note?.blocked).toBe(false);
    expect(note?.text).toMatch(/large/);
  });

  it("allows an edit that rounds to the limit", () => {
    expect(gifLengthNote(GIF_MAX_DURATION_SEC + 0.4)?.blocked).toBe(false);
  });

  it("blocks an edit past the limit and names the limit", () => {
    const note = gifLengthNote(GIF_MAX_DURATION_SEC + 20);
    expect(note?.blocked).toBe(true);
    expect(note?.text).toContain("3:00");
  });

  it("treats a missing duration as a short edit", () => {
    expect(gifLengthNote(Number.NaN)).toBeNull();
  });
});

describe("exportFailureText", () => {
  it("never suggests 720p as the smaller option for a GIF or for 720p itself", () => {
    expect(exportFailureText("preview-gif")).not.toMatch(/720p/);
    expect(exportFailureText("preview-gif")).toMatch(/MP4/);
    expect(exportFailureText("social-720p")).not.toMatch(/720p/);
    expect(exportFailureText("studio-1080p")).toMatch(/720p/);
  });

  it("keeps the fix on a second line", () => {
    for (const preset of ["studio-1080p", "social-720p", "preview-gif"] as const) {
      expect(exportFailureText(preset).split("\n")).toHaveLength(2);
    }
  });
});

describe("isGifPreset", () => {
  it("is true only for the GIF preset", () => {
    expect(isGifPreset("preview-gif")).toBe(true);
    expect(isGifPreset("studio-1080p")).toBe(false);
    expect(isGifPreset("social-720p")).toBe(false);
  });
});

describe("previewBoxStyle", () => {
  it("keeps the export's aspect ratio", () => {
    expect(previewBoxStyle("16:9").aspectRatio).toBe("16 / 9");
    expect(previewBoxStyle("9:16").aspectRatio).toBe("9 / 16");
  });

  it("caps the width from the height limit so tall exports stay on screen", () => {
    expect(previewBoxStyle("9:16").width).toBe("min(100%, calc(50vh * 9 / 16))");
    expect(previewBoxStyle("1:1").width).toBe("min(100%, calc(50vh * 1 / 1))");
  });
});
