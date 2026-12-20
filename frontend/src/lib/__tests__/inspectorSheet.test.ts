import { describe, expect, it } from "vitest";
import { INSPECTOR_TABS, INSPECTOR_TAB_IDS } from "../../components/inspector/tabs";
import {
  clampSheetPixels,
  nearestSheetHeight,
  nextSheetHeight,
  settleSheetHeight,
  sheetAfterTabPick,
  sheetCss,
  sheetPixels,
  SHEET_STRIP_PX,
  stepSheetHeight,
  tabForKey,
} from "../inspectorSheet";

const SCREEN = 844;

describe("inspector sheet", () => {
  it("has three heights: the tab strip, half the screen and most of it", () => {
    expect(sheetPixels("collapsed", SCREEN)).toBe(SHEET_STRIP_PX);
    expect(sheetPixels("half", SCREEN)).toBe(422);
    expect(sheetPixels("tall", SCREEN)).toBe(717);
    expect(sheetCss("collapsed")).toBe("76px");
    expect(sheetCss("half")).toBe("50dvh");
    expect(sheetCss("tall")).toBe("85dvh");
  });

  it("never gets shorter than its tab strip on a very small screen", () => {
    expect(sheetPixels("half", 100)).toBe(SHEET_STRIP_PX);
    expect(clampSheetPixels(10, SCREEN)).toBe(SHEET_STRIP_PX);
    expect(clampSheetPixels(5000, SCREEN)).toBe(717);
    expect(clampSheetPixels(300, SCREEN)).toBe(300);
  });

  it("cycles through the heights when the handle is tapped", () => {
    expect(nextSheetHeight("collapsed")).toBe("half");
    expect(nextSheetHeight("half")).toBe("tall");
    expect(nextSheetHeight("tall")).toBe("collapsed");
  });

  it("steps one height at a time from the keyboard and stops at the ends", () => {
    expect(stepSheetHeight("collapsed", 1)).toBe("half");
    expect(stepSheetHeight("tall", 1)).toBe("tall");
    expect(stepSheetHeight("half", -1)).toBe("collapsed");
    expect(stepSheetHeight("collapsed", -1)).toBe("collapsed");
  });

  it("rests at the height nearest to where a drag ended", () => {
    expect(nearestSheetHeight(100, SCREEN)).toBe("collapsed");
    expect(nearestSheetHeight(380, SCREEN)).toBe("half");
    expect(nearestSheetHeight(600, SCREEN)).toBe("tall");
    expect(settleSheetHeight("collapsed", 400, SCREEN)).toBe("half");
    expect(settleSheetHeight("half", 700, SCREEN)).toBe("tall");
    expect(settleSheetHeight("tall", 90, SCREEN)).toBe("collapsed");
  });

  it("moves a step for a short deliberate drag and stays put for a nudge", () => {
    expect(settleSheetHeight("half", 422 + 50, SCREEN)).toBe("tall");
    expect(settleSheetHeight("half", 422 - 50, SCREEN)).toBe("collapsed");
    expect(settleSheetHeight("half", 422 + 20, SCREEN)).toBe("half");
    expect(settleSheetHeight("collapsed", SHEET_STRIP_PX + 40, SCREEN)).toBe("half");
    expect(settleSheetHeight("tall", 717 - 40, SCREEN)).toBe("half");
  });

  it("opens a closed sheet when a tab is picked and keeps an open one as it is", () => {
    expect(sheetAfterTabPick("collapsed")).toBe("half");
    expect(sheetAfterTabPick("half")).toBe("half");
    expect(sheetAfterTabPick("tall")).toBe("tall");
  });
});

describe("inspector tabs", () => {
  it("lists the tabs in the order the strip shows them", () => {
    expect(INSPECTOR_TAB_IDS).toEqual([
      "theme",
      "sound",
      "captions",
      "cards",
      "look",
      "frame",
      "cursor",
      "camera",
      "pacing",
      "chapters",
    ]);
    expect(new Set(INSPECTOR_TAB_IDS).size).toBe(INSPECTOR_TABS.length);
    for (const tab of INSPECTOR_TABS) {
      expect(tab.label.length).toBeGreaterThan(0);
      expect(tab.icon).toBeTruthy();
      expect(typeof tab.Body).toBe("function");
    }
  });

  it("counts zooms and chapters on their tabs", () => {
    const project = { zoomKeyframes: [{}, {}, {}], chapters: [{}] } as never;
    const counts = Object.fromEntries(
      INSPECTOR_TABS.map((tab) => [
        tab.id,
        "count" in tab ? tab.count(project) : undefined,
      ]),
    );
    expect(counts).toMatchObject({ camera: 3, chapters: 1 });
    expect(counts.theme).toBeUndefined();
  });

  it("moves between tabs with the arrow, Home and End keys", () => {
    const ids = INSPECTOR_TAB_IDS;
    expect(tabForKey("ArrowRight", ids, "theme")).toBe("sound");
    expect(tabForKey("ArrowLeft", ids, "theme")).toBe("chapters");
    expect(tabForKey("ArrowRight", ids, "chapters")).toBe("theme");
    expect(tabForKey("Home", ids, "pacing")).toBe("theme");
    expect(tabForKey("End", ids, "pacing")).toBe("chapters");
    expect(tabForKey("Enter", ids, "pacing")).toBeNull();
    expect(tabForKey("ArrowRight", [], "pacing" as never)).toBeNull();
  });
});
