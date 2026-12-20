import { describe, expect, it } from "vitest";
import {
  CLICK_EFFECT_IDS,
  CURSOR_DEFAULTS,
  CURSOR_SHAPE_IDS,
  CURSOR_SIZE_MAX,
  CURSOR_SIZE_MIN,
  normalizeCursorStyle,
  normalizeProjectEdl,
  type CursorStyle,
  type PointerSample,
  type ProjectEDL,
  type RecordedPointerEvent,
  type VideoStyle,
} from "../../types/edl";
import {
  CURSOR_LOOK,
  CURSOR_SHAPES,
  clickEvents,
  cursorFrame,
  cursorHeight,
  cursorLook,
  effectGeometry,
  hasPointer,
  idleOpacity,
  pointerActivity,
  pointerModel,
  pointerPosition,
  pressScale,
  viewPoint,
} from "../pointer";
import vectors from "./pointer_vectors.json";

const samples = vectors.samples as PointerSample[];
const events = vectors.events as RecordedPointerEvent[];
const clickTimes = events
  .filter((event) => event.kind === "click")
  .map((event) => event.t);

function styleWith(cursor?: Partial<CursorStyle>): VideoStyle {
  return { cursor } as unknown as VideoStyle;
}

function project(extra: Partial<ProjectEDL> = {}): ProjectEDL {
  return normalizeProjectEdl({
    projectId: "p",
    source: {
      filename: "demo.mp4",
      width: 1280,
      height: 720,
      fps: 30,
      duration: 20,
      hasAudio: true,
      mediaUrl: "/media/p/normalized.mp4",
    },
    words: [],
    cuts: [],
    zoomKeyframes: [],
    chapters: [],
    waveform: { samplesPerSecond: 20, peaks: [] },
    style: {} as VideoStyle,
    status: "ready",
    errorMessage: null,
    ...extra,
  });
}

describe("pointer parity with the export", () => {
  it("places the pointer where the export does", () => {
    for (const vector of vectors.positions) {
      const at = pointerPosition(samples, vector.t, vector.smoothing);
      const label = `t=${vector.t} smoothing=${vector.smoothing}`;
      expect(at.x, label).toBeCloseTo(vector.x, 8);
      expect(at.y, label).toBeCloseTo(vector.y, 8);
    }
  });

  it("finds the same stretches of movement", () => {
    const runs = pointerActivity(samples, clickTimes);
    expect(runs.length).toBe(vectors.activity.length);
    runs.forEach(([start, end], index) => {
      expect(start).toBeCloseTo(vectors.activity[index][0], 8);
      expect(end).toBeCloseTo(vectors.activity[index][1], 8);
    });
  });

  it("fades an idle cursor on the same curve", () => {
    const runs = pointerActivity(samples, clickTimes);
    for (const vector of vectors.idleOpacity) {
      expect(idleOpacity(runs, samples[0][0], vector.t), `t=${vector.t}`).toBeCloseTo(
        vector.value,
        8,
      );
    }
  });

  it("dips on a click on the same curve", () => {
    for (const vector of vectors.pressScale) {
      expect(pressScale(clickTimes, vector.t), `t=${vector.t}`).toBeCloseTo(
        vector.value,
        8,
      );
    }
  });

  it("grows the click effect on the same curve", () => {
    for (const vector of vectors.effects) {
      const geometry = effectGeometry(
        vector.effect as "ripple" | "ring",
        vector.progress,
      );
      const label = `${vector.effect} at ${vector.progress}`;
      expect(geometry.radius, label).toBeCloseTo(vector.radius, 8);
      expect(geometry.width, label).toBeCloseTo(vector.width, 8);
      expect(geometry.fill, label).toBeCloseTo(vector.fill, 8);
      expect(geometry.stroke, label).toBeCloseTo(vector.stroke, 8);
      expect(geometry.guard, label).toBeCloseTo(vector.guard, 8);
      expect(geometry.guardFill, label).toBeCloseTo(vector.guardFill, 8);
    }
  });

  it("sizes the cursor the same under every zoom", () => {
    for (const vector of vectors.heights) {
      expect(
        cursorHeight(vector.innerW, vector.innerH, vector.size, vector.zoom),
        JSON.stringify(vector),
      ).toBeCloseTo(vector.value, 7);
    }
  });

  it("maps a source point through the camera the same way", () => {
    for (const vector of vectors.viewPoints) {
      const at = viewPoint(vector.x, vector.y, vector.camera);
      expect(at.x).toBeCloseTo(vector.viewX, 8);
      expect(at.y).toBeCloseTo(vector.viewY, 8);
    }
  });

  it("resolves a cursor style to the same colors", () => {
    for (const vector of vectors.looks) {
      expect(cursorLook(styleWith(vector.cursor as Partial<CursorStyle>))).toEqual(
        vector.expected,
      );
    }
  });
});

describe("cursor table", () => {
  it("lists the shapes and effects the EDL allows", () => {
    expect(CURSOR_SHAPES.map((shape) => shape.id)).toEqual([...CURSOR_SHAPE_IDS]);
    expect([...Object.keys(CURSOR_LOOK.effects), "none"]).toEqual([
      ...CLICK_EFFECT_IDS,
    ]);
    expect(CURSOR_LOOK.defaults).toEqual(CURSOR_DEFAULTS);
    expect([CURSOR_LOOK.sizeMin, CURSOR_LOOK.sizeMax]).toEqual([
      CURSOR_SIZE_MIN,
      CURSOR_SIZE_MAX,
    ]);
  });

  it("keeps every shape inside the box the cursor is drawn in", () => {
    const { left, top, width, height } = CURSOR_LOOK.box;
    const margin = CURSOR_LOOK.outline.width;
    for (const shape of CURSOR_SHAPES) {
      for (const part of shape.parts) {
        const points =
          part.type === "poly"
            ? part.points
            : part.type === "line"
              ? [
                  [part.x1 - part.width / 2, part.y1 - part.width / 2],
                  [part.x2 + part.width / 2, part.y2 + part.width / 2],
                ]
              : part.type === "rect"
                ? [
                    [part.x, part.y],
                    [part.x + part.w, part.y + part.h],
                  ]
                : [
                    [part.cx - part.r - 0.06, part.cy - part.r - 0.06],
                    [part.cx + part.r + 0.06, part.cy + part.r + 0.06],
                  ];
        for (const [x, y] of points) {
          expect(x - margin, shape.id).toBeGreaterThanOrEqual(left);
          expect(y - margin, shape.id).toBeGreaterThanOrEqual(top);
          expect(x + margin, shape.id).toBeLessThanOrEqual(left + width);
          expect(y + margin, shape.id).toBeLessThanOrEqual(top + height);
        }
      }
    }
  });
});

describe("cursor style in the EDL", () => {
  it("gives a project saved without a cursor the defaults and no pointer", () => {
    const edl = project();
    expect(edl.style.cursor).toEqual(CURSOR_DEFAULTS);
    expect(edl.pointer).toBeUndefined();
    expect(hasPointer(edl)).toBe(false);
    expect(hasPointer(project({ pointer: null }))).toBe(false);
    expect(hasPointer(project({ pointer: { samples: [], events: [] } }))).toBe(
      false,
    );
    expect(hasPointer(project({ pointer: { samples, events } }))).toBe(true);
  });

  it("drops values it does not know", () => {
    expect(
      normalizeCursorStyle({
        shape: "star",
        size: 40,
        color: "red",
        clickEffect: "boom",
        clickColor: "#FB923C",
        smoothing: -2,
        visible: "yes",
      } as unknown as Partial<CursorStyle>),
    ).toEqual({
      ...CURSOR_DEFAULTS,
      size: CURSOR_SIZE_MAX,
      clickColor: "#fb923c",
      smoothing: 0,
    });
  });

  it("uses the style's accent color for clicks when it has one", () => {
    const withAccent = {
      ...styleWith(),
      accentColor: "#22D3EE",
    } as unknown as VideoStyle;
    expect(cursorLook(withAccent).clickColor).toBe("#22d3ee");
    expect(cursorLook(styleWith()).clickColor).toBe(CURSOR_LOOK.clickColor);
    expect(
      cursorLook({
        ...withAccent,
        cursor: { ...CURSOR_DEFAULTS, clickColor: "#ff0000" },
      }).clickColor,
    ).toBe("#ff0000");
  });
});

describe("one frame of the cursor", () => {
  const model = pointerModel({ samples, events });
  const look = cursorLook(styleWith());
  const neutral = { centerX: 0.5, centerY: 0.5, scale: 1 };

  it("keeps only clicks for the click effect and the timeline", () => {
    expect(clickEvents({ samples, events }).map((event) => event.t)).toEqual([
      3.5, 7.2, 11.2,
    ]);
    expect(clickEvents(null)).toEqual([]);
  });

  it("stays on the clicked point through a zoom", () => {
    const click = events[0];
    const camera = { centerX: 0.25, centerY: 0.46, scale: 2 };
    const frame = cursorFrame(model, look, click.t, camera, 1000, 500);
    expect(frame.x).toBeCloseTo(((click.x - 0.25) * 2 + 0.5) * 1000, 6);
    expect(frame.y).toBeCloseTo(((click.y - 0.46) * 2 + 0.5) * 500, 6);
    expect(frame.effects).toHaveLength(1);
    expect(frame.effects[0].x).toBeCloseTo(frame.x, 6);
    expect(frame.effects[0].y).toBeCloseTo(frame.y, 6);
  });

  it("grows with the zoom, but more slowly than the footage", () => {
    const at = (scale: number) =>
      cursorFrame(model, look, 5, { ...neutral, scale }, 1824, 1026).height;
    expect(at(2) / at(1)).toBeCloseTo(Math.SQRT2, 6);
    expect(at(3) / at(1)).toBeLessThan(3);
    expect(at(3)).toBeGreaterThan(at(2));
  });

  it("is the same at a source time however the playhead got there", () => {
    const first = cursorFrame(model, look, 2.7, neutral, 800, 450);
    cursorFrame(model, look, 11.3, neutral, 800, 450);
    expect(cursorFrame(model, look, 2.7, neutral, 800, 450)).toEqual(first);
  });

  it("shows the effect for its duration and not after", () => {
    const duration = CURSOR_LOOK.click.durationSec;
    const count = (t: number) =>
      cursorFrame(model, look, t, neutral, 800, 450).effects.length;
    expect(count(3.49)).toBe(0);
    expect(count(3.5)).toBe(1);
    expect(count(3.5 + duration - 0.01)).toBe(1);
    expect(count(3.5 + duration)).toBe(0);
    const none = cursorLook(styleWith({ clickEffect: "none" }));
    expect(cursorFrame(model, none, 3.6, neutral, 800, 450).effects).toEqual([]);
  });

  it("hides after two seconds at rest only when asked to", () => {
    const idle = cursorLook(styleWith({ hideWhenIdle: true }));
    expect(cursorFrame(model, look, 6.2, neutral, 800, 450).opacity).toBe(1);
    expect(cursorFrame(model, idle, 6.2, neutral, 800, 450).opacity).toBe(0);
    expect(cursorFrame(model, idle, 5.4, neutral, 800, 450).opacity).toBe(1);
    expect(cursorFrame(model, idle, 6.7, neutral, 800, 450).opacity).toBe(1);
  });

  it("follows the recorded path exactly with smoothing off", () => {
    const raw = cursorLook(styleWith({ smoothing: 0 }));
    const frame = cursorFrame(model, raw, 2.85, neutral, 1000, 1000);
    expect(frame.x).toBeCloseTo(299.2, 6);
    expect(frame.y).toBeCloseTo(425.8, 6);
  });
});
