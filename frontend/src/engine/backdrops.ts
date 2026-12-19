import type { VideoStyle } from "../types/edl";
import PRESETS from "./backdrop-presets.json";

export type BackdropPresetId =
  | "midnight-indigo"
  | "ember-slate"
  | "emerald-dusk"
  | "aurora"
  | "orchid"
  | "sunset"
  | "ocean"
  | "lagoon"
  | "peach"
  | "mist"
  | "clean-dark"
  | "steel"
  | "solid-black"
  | "solid-charcoal"
  | "solid-navy"
  | "solid-forest"
  | "solid-sand"
  | "solid-white";

export type BackdropId =
  | BackdropPresetId
  | "custom-color"
  | "custom-gradient"
  | "custom-image";

type Stop = [number, string];

export interface BackdropPreset {
  id: BackdropPresetId;
  label: string;
  group: "gradient" | "solid";
  kind: "radial" | "linear" | "solid";
  at?: [number, number];
  angle?: number;
  stops?: Stop[];
  color?: string;
}

/** Shared with backend/app/services/backdrops.py (parity-tested). */
export const BACKDROP_PRESETS = PRESETS as BackdropPreset[];

const BY_ID = new Map(BACKDROP_PRESETS.map((preset) => [preset.id, preset]));

function stopList(stops: Stop[]): string {
  return stops
    .map(([pos, color]) => `${color} ${Math.round(pos * 1000) / 10}%`)
    .join(", ");
}

export function presetCss(preset: BackdropPreset): string {
  if (preset.kind === "solid") return preset.color ?? "#0a0a0a";
  if (preset.kind === "radial") {
    const [x, y] = preset.at ?? [0.5, 0.5];
    return `radial-gradient(130% 130% at ${x * 100}% ${y * 100}%, ${stopList(preset.stops ?? [])})`;
  }
  return `linear-gradient(${preset.angle ?? 180}deg, ${stopList(preset.stops ?? [])})`;
}

/** CSS `background` value for the frame backdrop (images are layered separately). */
export function backdropCss(style: VideoStyle): string {
  switch (style.backdrop) {
    case "custom-color":
    case "custom-image":
      return style.backdropColor;
    case "custom-gradient":
      return `linear-gradient(${style.backdropAngle}deg, ${style.backdropColor} 0%, ${style.backdropColor2} 100%)`;
    default: {
      const preset = BY_ID.get(style.backdrop) ?? BY_ID.get("midnight-indigo")!;
      return presetCss(preset);
    }
  }
}

export function backdropImageUrl(style: VideoStyle, projectId: string): string | null {
  if (style.backdrop !== "custom-image" || !style.backdropImage) return null;
  return `/media/${encodeURIComponent(projectId)}/${encodeURIComponent(style.backdropImage)}`;
}

export function isPresetId(value: string): value is BackdropPresetId {
  return BY_ID.has(value as BackdropPresetId);
}
