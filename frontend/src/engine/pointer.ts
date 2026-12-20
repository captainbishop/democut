import {
  normalizeCursorStyle,
  type ClickEffect,
  type CursorShape,
  type PointerSample,
  type PointerTrack,
  type ProjectEDL,
  type RecordedPointerEvent,
  type VideoStyle,
} from "../types/edl";
import type { CameraState } from "./camera";
import { relativeLuminance } from "./captionStyles";
import look from "./cursor-look.json";

/**
 * The cursor table, shared with backend/app/services/pointer.py (parity
 * tested). Lengths are multiples of the cursor height. Everything below is a
 * function of source time, so cuts and sped-up pauses cannot move the cursor
 * off the footage.
 */
export const CURSOR_LOOK = look;

export type CursorPart =
  | { type: "poly"; points: number[][] }
  | { type: "line"; x1: number; y1: number; x2: number; y2: number; width: number }
  | { type: "rect"; x: number; y: number; w: number; h: number; r: number }
  | { type: "disc"; cx: number; cy: number; r: number }
  | { type: "ring"; cx: number; cy: number; r: number; width: number };

export interface CursorShapeSpec {
  id: CursorShape;
  label: string;
  color: string;
  parts: CursorPart[];
}

export const CURSOR_SHAPES = look.shapes as CursorShapeSpec[];

export function cursorShape(id: CursorShape): CursorShapeSpec {
  return CURSOR_SHAPES.find((shape) => shape.id === id) ?? CURSOR_SHAPES[0];
}

type DrawnEffect = Exclude<ClickEffect, "none">;

// A fill brighter than this gets the dark outline, a darker one the light outline.
const LIGHT_FILL = 0.35;
// How long before a click the cursor counts as active, so it has faded in by then.
const CLICK_LEAD_SEC = 0.3;

function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(high, value));
}

/* ------------------------------------------------------------------ */
/* Path and timing curves                                              */
/* ------------------------------------------------------------------ */

function linearAt(samples: PointerSample[], t: number): [number, number] {
  const last = samples.length - 1;
  if (t <= samples[0][0]) return [samples[0][1], samples[0][2]];
  if (t >= samples[last][0]) return [samples[last][1], samples[last][2]];
  // The first sample later than t.
  let low = 0;
  let high = last;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (samples[middle][0] <= t) low = middle + 1;
    else high = middle;
  }
  const [t0, x0, y0] = samples[low - 1];
  const [t1, x1, y1] = samples[low];
  const span = t1 - t0;
  const u = span > 0 ? (t - t0) / span : 0;
  return [x0 + (x1 - x0) * u, y0 + (y1 - y0) * u];
}

/**
 * Where the pointer is at source time `t`, as a share of the source frame.
 * With smoothing the position is a weighted average of the recorded path
 * around `t`, which rounds corners and softens starts and stops.
 */
export function pointerPosition(
  samples: PointerSample[],
  t: number,
  smoothing: number,
): { x: number; y: number } {
  if (samples.length === 0) return { x: 0.5, y: 0.5 };
  const half = (clamp(smoothing, 0, 1) * look.smoothing.windowSec) / 2;
  if (half <= 0) {
    const [x, y] = linearAt(samples, t);
    return { x, y };
  }
  const taps = look.smoothing.taps;
  let sumX = 0;
  let sumY = 0;
  let total = 0;
  for (let k = 0; k < taps; k += 1) {
    const u = ((k + 0.5) / taps) * 2 - 1;
    const weight = 1 - Math.abs(u);
    const [x, y] = linearAt(samples, t + u * half);
    sumX += x * weight;
    sumY += y * weight;
    total += weight;
  }
  return { x: sumX / total, y: sumY / total };
}

/** The stretches of source time in which the pointer moves or clicks. */
export function pointerActivity(
  samples: PointerSample[],
  clickTimes: number[],
): Array<[number, number]> {
  const eps = look.idle.moveEpsilon;
  const runs: Array<[number, number]> = [];
  for (let index = 1; index < samples.length; index += 1) {
    const before = samples[index - 1];
    const after = samples[index];
    if (
      Math.abs(after[1] - before[1]) > eps ||
      Math.abs(after[2] - before[2]) > eps
    ) {
      runs.push([before[0], after[0]]);
    }
  }
  for (const t of clickTimes) runs.push([Math.max(0, t - CLICK_LEAD_SEC), t]);
  runs.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const merged: Array<[number, number]> = [];
  for (const [start, end] of runs) {
    const previous = merged[merged.length - 1];
    if (previous && start <= previous[1] + 1e-9) {
      previous[1] = Math.max(previous[1], end);
    } else {
      merged.push([start, end]);
    }
  }
  return merged;
}

/** Opacity of a cursor that hides when idle: it fades out after a rest and back in on a move. */
export function idleOpacity(
  runs: Array<[number, number]>,
  origin: number,
  t: number,
): number {
  const { delaySec, fadeOutSec, fadeInSec } = look.idle;
  const rested = (idle: number) =>
    1 - clamp((idle - delaySec) / fadeOutSec, 0, 1);

  // The latest run that has started by t.
  let index = -1;
  for (let i = 0; i < runs.length && runs[i][0] <= t; i += 1) index = i;
  if (index < 0) return rested(t - origin);
  const [start, end] = runs[index];
  const previousEnd = index > 0 ? runs[index - 1][1] : origin;
  const before = rested(start - previousEnd);
  const fade = before + (1 - before) * clamp((t - start) / fadeInSec, 0, 1);
  return Math.min(fade, rested(Math.max(0, t - end)));
}

/** Scale of the cursor around a click: it dips just before and springs back after. */
export function pressScale(clickTimes: number[], t: number): number {
  const { leadSec, releaseSec, depth } = look.press;
  let dip = 0;
  for (const click of clickTimes) {
    const dt = t - click;
    if (dt < -leadSec || dt > releaseSec) continue;
    let amount: number;
    if (dt <= 0) {
      const q = (dt + leadSec) / leadSec;
      amount = 1 - (1 - q) * (1 - q);
    } else {
      const q = dt / releaseSec;
      amount = 1 - q * q * (3 - 2 * q);
    }
    dip = Math.max(dip, amount);
  }
  return 1 - depth * dip;
}

export interface EffectGeometry {
  radius: number;
  width: number;
  fill: number;
  stroke: number;
  /** The contrasting edge and tint that keep the effect visible on footage of its own color. */
  guard: number;
  guardFill: number;
}

/** Radius, stroke width and opacities of a click effect, `progress` running 0 to 1. */
export function effectGeometry(
  effect: DrawnEffect,
  progress: number,
): EffectGeometry {
  const spec = look.effects[effect];
  const p = clamp(progress, 0, 1);
  const eased = 1 - (1 - p) * (1 - p) * (1 - p);
  const fade = 1 - p * p;
  return {
    radius: spec.startRadius + (spec.endRadius - spec.startRadius) * eased,
    width: spec.startWidth + (spec.endWidth - spec.startWidth) * p,
    fill: spec.fill * fade,
    stroke: spec.stroke * fade,
    guard: look.click.guardOpacity * fade,
    guardFill: (spec.fill > 0 ? look.click.guardFill : 0) * fade,
  };
}

/**
 * Cursor height in pixels for a recording drawn `innerW` by `innerH`. The
 * cursor grows with the camera zoom, but more slowly than the footage, so it
 * stays attached to the scene without covering its target at 3x.
 */
export function cursorHeight(
  innerW: number,
  innerH: number,
  size: number,
  zoom: number,
): number {
  const unit = Math.min(innerW, innerH) / look.referenceSide;
  const scaled = clamp(size, look.sizeMin, look.sizeMax);
  return (
    look.baseHeight * unit * scaled * Math.pow(Math.max(1, zoom), look.zoomGrowth)
  );
}

/** A source point as a share of the visible frame under the camera. */
export function viewPoint(
  x: number,
  y: number,
  camera: CameraState,
): { x: number; y: number } {
  return {
    x: (x - camera.centerX) * camera.scale + 0.5,
    y: (y - camera.centerY) * camera.scale + 0.5,
  };
}

/* ------------------------------------------------------------------ */
/* Style                                                               */
/* ------------------------------------------------------------------ */

/** A cursor style with every default filled in. */
export interface CursorLook {
  visible: boolean;
  shape: CursorShape;
  size: number;
  color: string;
  outline: string;
  clickEffect: ClickEffect;
  clickColor: string;
  clickGuard: string;
  smoothing: number;
  hideWhenIdle: boolean;
}

function contrast(color: string): string {
  return relativeLuminance(color) > LIGHT_FILL
    ? look.outline.dark
    : look.outline.light;
}

export function cursorLook(style: VideoStyle): CursorLook {
  const cursor = normalizeCursorStyle(style.cursor);
  const color = cursor.color ?? cursorShape(cursor.shape).color;
  const accent = (style as { accentColor?: unknown }).accentColor;
  const clickColor =
    cursor.clickColor ??
    (typeof accent === "string" && /^#[0-9a-fA-F]{6}$/.test(accent)
      ? accent.toLowerCase()
      : look.clickColor);
  return {
    visible: cursor.visible,
    shape: cursor.shape,
    size: cursor.size,
    color,
    outline: contrast(color),
    clickEffect: cursor.clickEffect,
    clickColor,
    clickGuard: contrast(clickColor),
    smoothing: cursor.smoothing,
    hideWhenIdle: cursor.hideWhenIdle,
  };
}

export function hasPointer(project: ProjectEDL): boolean {
  return (project.pointer?.samples.length ?? 0) > 0;
}

export function clickEvents(
  track: PointerTrack | null | undefined,
): RecordedPointerEvent[] {
  return (track?.events ?? []).filter((event) => event.kind === "click");
}

/* ------------------------------------------------------------------ */
/* One frame                                                           */
/* ------------------------------------------------------------------ */

export interface PointerModel {
  samples: PointerSample[];
  clicks: RecordedPointerEvent[];
  clickTimes: number[];
  runs: Array<[number, number]>;
}

/** The parts of a track that every frame needs, worked out once. */
export function pointerModel(track: PointerTrack): PointerModel {
  const clicks = clickEvents(track);
  const clickTimes = clicks.map((event) => event.t);
  return {
    samples: track.samples,
    clicks,
    clickTimes,
    runs: pointerActivity(track.samples, clickTimes),
  };
}

export interface CursorFrame {
  /** Hotspot position in pixels inside the recording as drawn. */
  x: number;
  y: number;
  /** Cursor height in pixels, with the press applied. */
  height: number;
  opacity: number;
  effects: Array<{ x: number; y: number; geometry: EffectGeometry; unit: number }>;
}

/** Everything needed to draw the cursor at source time `t` under `camera`. */
export function cursorFrame(
  model: PointerModel,
  cursor: CursorLook,
  t: number,
  camera: CameraState,
  innerW: number,
  innerH: number,
): CursorFrame {
  const base = cursorHeight(innerW, innerH, cursor.size, camera.scale);
  const effects: CursorFrame["effects"] = [];
  if (cursor.clickEffect !== "none") {
    const duration = look.click.durationSec;
    for (const click of model.clicks) {
      const age = t - click.t;
      if (age < 0 || age >= duration) continue;
      const at = viewPoint(click.x, click.y, camera);
      effects.push({
        x: at.x * innerW,
        y: at.y * innerH,
        geometry: effectGeometry(cursor.clickEffect, age / duration),
        unit: base,
      });
    }
  }
  const position = pointerPosition(model.samples, t, cursor.smoothing);
  const at = viewPoint(position.x, position.y, camera);
  return {
    x: at.x * innerW,
    y: at.y * innerH,
    height: base * pressScale(model.clickTimes, t),
    opacity: cursor.hideWhenIdle
      ? idleOpacity(model.runs, model.samples[0][0], t)
      : 1,
    effects,
  };
}
