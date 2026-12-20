import { describe, expect, it } from "vitest";
import {
  CALM_SPRING,
  SNAPPY_SPRING,
  projectRelease,
  rubberBand,
  sampleVelocity,
  snapAfterRelease,
  springAtRest,
  stepSpring,
  tiltFromVelocity,
} from "../motion/spring";
import { flipDelta, flipIsStill, flipTransform, planFlip } from "../motion/flip";
import { originCss, originWithin, pickSide } from "../motion/origin";
import {
  ARMED_MS,
  HOLD_MS,
  holdIsComplete,
  holdProgress,
  shortPressResult,
} from "../motion/hold";
import { dropLeft, mergeLeaving, type PresenceEntry } from "../motion/presence";
import { CARD_SPREAD, clampIndex, depthPose, landingIndex } from "../motion/carousel";
import {
  SHEET_FLICK_SPEED,
  SHEET_STRIP_PX,
  settleSheetWithVelocity,
  sheetPixels,
} from "../inspectorSheet";

function settle(config = SNAPPY_SPRING, from = 0, to = 100, velocity = 0) {
  let state = { value: from, velocity };
  let peak = from;
  let frames = 0;
  while (!springAtRest(state, to) && frames < 600) {
    state = stepSpring(state, to, config, 1 / 60);
    peak = Math.max(peak, state.value);
    frames += 1;
  }
  return { state, peak, seconds: frames / 60 };
}

describe("spring", () => {
  it("comes to rest on its target in well under a second", () => {
    const { state, seconds } = settle();
    expect(state.value).toBeCloseTo(100, 0);
    expect(seconds).toBeLessThan(0.6);
  });

  it("overshoots a little when snappy and not at all when calm", () => {
    expect(settle(SNAPPY_SPRING).peak).toBeGreaterThan(100);
    expect(settle(SNAPPY_SPRING).peak).toBeLessThan(108);
    expect(settle(CALM_SPRING).peak).toBeLessThanOrEqual(100.5);
  });

  it("carries the speed of the release into the settle", () => {
    const flung = settle(SNAPPY_SPRING, 0, 100, 2000);
    expect(flung.peak).toBeGreaterThan(settle(SNAPPY_SPRING).peak);
    expect(flung.state.value).toBeCloseTo(100, 0);
  });

  it("stays stable across a long dropped frame", () => {
    const state = stepSpring({ value: 0, velocity: 0 }, 100, SNAPPY_SPRING, 5);
    expect(Number.isFinite(state.value)).toBe(true);
    expect(Math.abs(state.value)).toBeLessThan(400);
  });

  it("does not move a spring that is already resting on the target", () => {
    const state = stepSpring({ value: 40, velocity: 0 }, 40, SNAPPY_SPRING, 1 / 60);
    expect(state).toEqual({ value: 40, velocity: 0 });
  });
});

describe("rubberBand", () => {
  it("leaves values inside the range alone", () => {
    expect(rubberBand(50, 0, 100)).toBe(50);
    expect(rubberBand(0, 0, 100)).toBe(0);
    expect(rubberBand(100, 0, 100)).toBe(100);
  });

  it("gives less for each extra pixel past a limit", () => {
    const near = rubberBand(120, 0, 100) - 100;
    const far = rubberBand(140, 0, 100) - rubberBand(120, 0, 100);
    expect(near).toBeGreaterThan(0);
    expect(near).toBeLessThan(20);
    expect(far).toBeLessThan(near);
  });

  it("never passes its reach, on either side", () => {
    expect(rubberBand(100_000, 0, 100, 80)).toBeLessThan(180);
    expect(rubberBand(-100_000, 0, 100, 80)).toBeGreaterThan(-80);
    expect(rubberBand(-30, 0, 100)).toBeCloseTo(-(rubberBand(130, 0, 100) - 100), 6);
  });
});

describe("release", () => {
  it("reads speed from the most recent samples only", () => {
    const samples = [
      { t: 0, x: 0 },
      { t: 400, x: 400 },
      { t: 450, x: 400 },
      { t: 500, x: 450 },
    ];
    expect(sampleVelocity(samples, 100)).toBeCloseTo(500, 6);
    expect(sampleVelocity(samples, 50)).toBeCloseTo(1000, 6);
    expect(sampleVelocity([{ t: 0, x: 5 }])).toBe(0);
    expect(sampleVelocity([])).toBe(0);
  });

  it("coasts further the faster it was moving", () => {
    expect(projectRelease(100, 0)).toBe(100);
    expect(projectRelease(100, 1000)).toBeGreaterThan(projectRelease(100, 500));
    expect(projectRelease(100, -1000)).toBeLessThan(100);
  });

  it("snaps to the stop the throw is heading for", () => {
    const stops = [76, 400, 700];
    expect(snapAfterRelease(390, 0, stops)).toBe(400);
    expect(snapAfterRelease(390, 1500, stops)).toBe(700);
    expect(snapAfterRelease(390, -1500, stops)).toBe(76);
    expect(snapAfterRelease(230, 0, stops)).toBe(76);
  });
});

describe("tiltFromVelocity", () => {
  it("leans with the direction of travel and stops at the limit", () => {
    expect(tiltFromVelocity(0)).toBe(0);
    expect(tiltFromVelocity(200)).toBeGreaterThan(0);
    expect(tiltFromVelocity(-200)).toBeLessThan(0);
    expect(tiltFromVelocity(50_000)).toBe(7);
    expect(tiltFromVelocity(-50_000, 5)).toBe(-5);
  });
});

describe("flip", () => {
  const box = (left: number, top: number, width = 100, height = 40) => ({
    left,
    top,
    width,
    height,
  });

  it("inverts a move and a resize", () => {
    const delta = flipDelta(box(10, 20, 100, 40), box(110, 60, 200, 80));
    expect(delta).toEqual({ dx: -100, dy: -40, sx: 0.5, sy: 0.5 });
    expect(flipTransform(delta)).toBe("translate(-100px, -40px) scale(0.5, 0.5)");
  });

  it("treats a box with no size as unscaled", () => {
    expect(flipDelta(box(0, 0), box(0, 0, 0, 0))).toMatchObject({ sx: 1, sy: 1 });
  });

  it("ignores moves too small to see", () => {
    expect(flipIsStill(flipDelta(box(0, 0), box(0.2, 0.3)))).toBe(true);
    expect(flipIsStill(flipDelta(box(0, 0), box(4, 0)))).toBe(false);
  });

  it("sorts boxes into moved, entered and left", () => {
    const first = new Map([
      ["a", box(0, 0)],
      ["b", box(0, 50)],
      ["c", box(0, 100)],
    ]);
    const last = new Map([
      ["a", box(0, 0)],
      ["c", box(0, 50)],
      ["d", box(0, 100)],
    ]);
    const plan = planFlip(first, last);
    expect(plan.moved).toEqual([{ key: "c", delta: { dx: 0, dy: 50, sx: 1, sy: 1 } }]);
    expect(plan.entered).toEqual(["d"]);
    expect(plan.left).toEqual(["b"]);
  });
});

describe("popover origin", () => {
  const anchor = { left: 300, top: 10, width: 40, height: 40 };

  it("grows from the anchor's centre inside the popover", () => {
    const popover = { left: 120, top: 58, width: 320, height: 200 };
    expect(originWithin(anchor, popover)).toEqual({ x: 62.5, y: 0 });
    expect(originCss(anchor, popover)).toBe("62.5% 0.0%");
  });

  it("holds the origin inside the popover when the anchor is beside it", () => {
    const popover = { left: 400, top: 300, width: 100, height: 100 };
    expect(originWithin(anchor, popover)).toEqual({ x: 0, y: 0 });
    expect(originWithin(anchor, { left: 0, top: 0, width: 0, height: 0 })).toEqual({
      x: 50,
      y: 50,
    });
  });

  it("flips to the side with room", () => {
    expect(pickSide(anchor, 200, 800)).toBe("below");
    const low = { ...anchor, top: 700 };
    expect(pickSide(low, 200, 800)).toBe("above");
    expect(pickSide(low, 200, 800, "above")).toBe("above");
    expect(pickSide(anchor, 200, 800, "above")).toBe("below");
    // Neither side fits: keep the roomier one.
    expect(pickSide({ ...anchor, top: 300 }, 900, 800)).toBe("below");
  });
});

describe("hold to confirm", () => {
  it("fills over the hold time and stops at full", () => {
    expect(holdProgress(0)).toBe(0);
    expect(holdProgress(HOLD_MS / 2)).toBeCloseTo(0.5, 6);
    expect(holdProgress(HOLD_MS * 3)).toBe(1);
    expect(holdProgress(-50)).toBe(0);
    expect(holdProgress(10, 0)).toBe(1);
  });

  it("acts only once the full time has passed", () => {
    expect(holdIsComplete(HOLD_MS - 1)).toBe(false);
    expect(holdIsComplete(HOLD_MS)).toBe(true);
  });

  it("needs a second short press while armed", () => {
    expect(shortPressResult(null, 1000)).toBe("arm");
    expect(shortPressResult(1000, 1000 + ARMED_MS)).toBe("confirm");
    expect(shortPressResult(1000, 1001 + ARMED_MS)).toBe("arm");
  });
});

describe("presence", () => {
  const entries = (keys: string[]): Array<PresenceEntry<string>> =>
    keys.map((key) => ({ key, item: key, leaving: false }));
  const keys = (list: Array<PresenceEntry<string>>) =>
    list.map((entry) => (entry.leaving ? `${entry.key}!` : entry.key));
  const same = (item: string) => item;

  it("keeps a removed item in its place, marked as leaving", () => {
    expect(keys(mergeLeaving(entries(["a", "b", "c"]), ["a", "c"], same))).toEqual([
      "a",
      "b!",
      "c",
    ]);
    expect(keys(mergeLeaving(entries(["a", "b"]), ["b"], same))).toEqual(["a!", "b"]);
    expect(keys(mergeLeaving(entries(["a", "b"]), [], same))).toEqual(["a!", "b!"]);
  });

  it("adds new items and brings back one that returns mid-exit", () => {
    const leaving = mergeLeaving(entries(["a", "b"]), ["a"], same);
    expect(keys(mergeLeaving(leaving, ["a", "b", "c"], same))).toEqual(["a", "b", "c"]);
  });

  it("drops only the exits that have finished", () => {
    const leaving = mergeLeaving(entries(["a", "b", "c"]), ["b"], same);
    expect(keys(dropLeft(leaving, new Set(["a"])))).toEqual(["b", "c!"]);
    expect(keys(dropLeft(leaving, new Set(["b"])))).toEqual(["a!", "b", "c!"]);
  });
});

describe("depth carousel", () => {
  it("draws the centre card full size and its neighbours smaller, dimmer and behind", () => {
    const centre = depthPose(0);
    const next = depthPose(1);
    const far = depthPose(2);
    expect(centre).toMatchObject({ scale: 1, opacity: 1, turn: 0 });
    expect(centre.shift).toBeCloseTo(0, 9);
    expect(next.shift).toBeCloseTo(CARD_SPREAD, 6);
    expect(next.scale).toBeLessThan(centre.scale);
    expect(next.opacity).toBeLessThan(centre.opacity);
    expect(next.layer).toBeLessThan(centre.layer);
    expect(far.scale).toBeLessThan(next.scale);
    expect(far.shift).toBeGreaterThan(next.shift);
  });

  it("mirrors the two sides and hides cards far from the centre", () => {
    expect(depthPose(-1).shift).toBeCloseTo(-depthPose(1).shift, 9);
    expect(depthPose(-1).turn).toBeCloseTo(-depthPose(1).turn, 9);
    expect(depthPose(2).visible).toBe(true);
    expect(depthPose(4).visible).toBe(false);
  });

  it("lands on the card the drag was heading for, inside the list", () => {
    expect(landingIndex(1.4, 0, 6)).toBe(1);
    expect(landingIndex(1.4, 3, 6)).toBe(2);
    expect(landingIndex(0.2, -9, 6)).toBe(0);
    expect(landingIndex(5.3, 20, 6)).toBe(5);
    expect(clampIndex(3, 0)).toBe(0);
  });
});

describe("settleSheetWithVelocity", () => {
  const viewport = 800;
  const half = sheetPixels("half", viewport);
  const tall = sheetPixels("tall", viewport);

  it("settles a slow release by where the sheet is", () => {
    expect(settleSheetWithVelocity("half", half + 4, 0, viewport)).toBe("half");
    expect(settleSheetWithVelocity("half", tall - 10, 100, viewport)).toBe("tall");
    expect(settleSheetWithVelocity("half", SHEET_STRIP_PX + 20, -100, viewport)).toBe(
      "collapsed",
    );
  });

  it("sends a flick to the next height in its direction", () => {
    expect(settleSheetWithVelocity("collapsed", 120, SHEET_FLICK_SPEED + 1, viewport)).toBe(
      "half",
    );
    expect(settleSheetWithVelocity("half", half + 30, 900, viewport)).toBe("tall");
    expect(settleSheetWithVelocity("tall", tall - 30, -900, viewport)).toBe("half");
    expect(settleSheetWithVelocity("half", half - 30, -900, viewport)).toBe("collapsed");
  });

  it("stops at the ends", () => {
    expect(settleSheetWithVelocity("tall", tall + 20, 2000, viewport)).toBe("tall");
    expect(settleSheetWithVelocity("collapsed", SHEET_STRIP_PX - 10, -2000, viewport)).toBe(
      "collapsed",
    );
  });
});
