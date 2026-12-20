import {
  LOOK_FIELDS,
  NEUTRAL_LOOK,
  type LookField,
  type VideoLook,
} from "../types/edl";
import TABLE from "./look.json";

export interface LookPreset {
  id: string;
  label: string;
  hint: string;
  look: VideoLook;
}

/** Shared with backend/app/services/look.py (parity-tested). */
export const LOOK = TABLE;
export const LOOK_PRESETS = TABLE.presets as LookPreset[];
/** The size of one worded nudge, such as "warmer". */
export const LOOK_STEP = TABLE.step;

export type Rgb = [number, number, number];

export function lookRange(field: LookField): [number, number] {
  return field === "vignette" ? [0, 1] : [-1, 1];
}

/** True when every value is 0, so the recording is drawn untouched. */
export function lookIsNeutral(look: Partial<VideoLook> | null | undefined): boolean {
  return LOOK_FIELDS.every((field) => (look?.[field] ?? 0) === 0);
}

export interface LookFactors {
  brightness: number;
  contrast: number;
  saturation: number;
  tint: Rgb;
  vignette: number;
}

/** Mirrors backend/app/services/look.py::look_factors. */
export function lookFactors(look: Partial<VideoLook> | null | undefined): LookFactors {
  const value = { ...NEUTRAL_LOOK, ...look };
  const drop = value.warmth >= 0 ? TABLE.warmDrop : TABLE.coolDrop;
  return {
    brightness: 1 + TABLE.brightnessGain * value.brightness,
    contrast: 1 + TABLE.contrastGain * value.contrast,
    saturation: Math.max(0, 1 + TABLE.saturationGain * value.saturation),
    tint: drop.map((share) => 1 - share * Math.abs(value.warmth)) as Rgb,
    vignette: TABLE.vignetteMax * Math.max(0, value.vignette),
  };
}

/** Rows for red, green and blue, as in the CSS `saturate()` filter. */
export function saturationMatrix(saturation: number): Rgb[] {
  return [0, 1, 2].map(
    (row) =>
      TABLE.luma.map(
        (weight, column) =>
          weight * (1 - saturation) + (row === column ? saturation : 0),
      ) as Rgb,
  );
}

function unit(value: number): number {
  return Math.min(1, Math.max(0, value));
}

/**
 * Brightness, contrast, saturation and warmth on one pixel, channels from 0
 * to 1. Mirrors backend/app/services/look.py::grade_pixel, and is what the
 * CSS from `lookFilterCss` and `lookTintCss` computes in the preview.
 */
export function gradePixel(rgb: Rgb, look: Partial<VideoLook>): Rgb {
  const factors = lookFactors(look);
  const lit = rgb.map((channel) => unit(channel * factors.brightness));
  const contrasted = lit.map((channel) =>
    unit((channel - 0.5) * factors.contrast + 0.5),
  );
  const saturated = saturationMatrix(factors.saturation).map((row) =>
    unit(row.reduce((sum, weight, index) => sum + weight * contrasted[index], 0)),
  );
  return saturated.map((channel, index) => channel * factors.tint[index]) as Rgb;
}

/**
 * How much black covers a point of the recording. `distance` is 0 at the
 * center and 1 at the corners. Mirrors look.py::vignette_alpha.
 */
export function vignetteAlpha(distance: number, amount: number): number {
  const stops = TABLE.vignetteStops;
  const scale = TABLE.vignetteMax * Math.max(0, amount);
  if (distance <= stops[0][0]) return stops[0][1] * scale;
  for (let index = 1; index < stops.length; index += 1) {
    const [x1, y1] = stops[index];
    if (distance <= x1) {
      const [x0, y0] = stops[index - 1];
      return (y0 + ((y1 - y0) * (distance - x0)) / (x1 - x0)) * scale;
    }
  }
  return stops[stops.length - 1][1] * scale;
}

function trimmed(value: number): string {
  return String(Math.round(value * 10000) / 10000);
}

/** CSS `filter` for the video element, or undefined when nothing changes. */
export function lookFilterCss(
  look: Partial<VideoLook> | null | undefined,
): string | undefined {
  const factors = lookFactors(look);
  const parts: string[] = [];
  if (factors.brightness !== 1) parts.push(`brightness(${trimmed(factors.brightness)})`);
  if (factors.contrast !== 1) parts.push(`contrast(${trimmed(factors.contrast)})`);
  if (factors.saturation !== 1) parts.push(`saturate(${trimmed(factors.saturation)})`);
  return parts.length > 0 ? parts.join(" ") : undefined;
}

/**
 * The color a layer over the video multiplies it by to warm or cool it, or
 * null when the warmth is 0.
 */
export function lookTintCss(look: Partial<VideoLook> | null | undefined): string | null {
  const { tint } = lookFactors(look);
  if (tint.every((share) => share === 1)) return null;
  const [red, green, blue] = tint.map((share) => Math.round(share * 255));
  return `rgb(${red}, ${green}, ${blue})`;
}

/**
 * CSS `background` for the vignette layer over the video, or null when the
 * vignette is 0. The ellipse reaches the corners, where `distance` is 1.
 */
export function lookVignetteCss(
  look: Partial<VideoLook> | null | undefined,
): string | null {
  const amount = look?.vignette ?? 0;
  if (amount <= 0) return null;
  const stops = TABLE.vignetteStops.map(
    ([distance]) =>
      `rgba(0, 0, 0, ${trimmed(vignetteAlpha(distance, amount))}) ${trimmed(distance * 100)}%`,
  );
  return `radial-gradient(ellipse farthest-corner at center, ${stops.join(", ")})`;
}

/** The one-tap look whose values these are, or null. */
export function matchLookPreset(
  look: Partial<VideoLook> | null | undefined,
): LookPreset | null {
  return (
    LOOK_PRESETS.find((preset) =>
      LOOK_FIELDS.every(
        (field) => Math.abs((look?.[field] ?? 0) - preset.look[field]) < 1e-9,
      ),
    ) ?? null
  );
}

/** A slider value as the readout shows it: +20, -35, 0. */
export function formatLookValue(field: LookField, value: number): string {
  const percent = Math.round(value * 100);
  if (field === "vignette" || percent <= 0) return String(percent);
  return `+${percent}`;
}
