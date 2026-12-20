import type { CaptionPreset, CaptionStyle, TranscriptWord } from "../types/edl";
import SPEC from "./caption-presets.json";
import {
  getCaptionChunk,
  getPopCaptionChunk,
  type CaptionChunk,
} from "./playback";

/** Offset down, blur and opacity, in ems, as in CSS `text-shadow`. */
type Shadow = [number, number, number];

export interface CaptionPresetSpec {
  id: CaptionPreset;
  label: string;
  box: "pill" | "band" | "none";
  chunk: "window" | "pairs";
  scale: number;
  gap: number;
  stroke: number;
  shadows: Shadow[];
  dim: number;
  fill: boolean;
}

/** Shared with backend/app/services/caption_styles.py (parity-tested). */
export const CAPTION_PRESETS = SPEC.presets as CaptionPresetSpec[];
export const CAPTION_TEXT = SPEC.text;
export const CAPTION_ACCENT = SPEC.accent;
export const CAPTION_INK = SPEC.ink;
export const CAPTION_BAND_ALPHA = SPEC.bandAlpha;
export const CAPTION_BAND_PAD_Y = SPEC.bandPadY;

/** Mirrors backend/app/services/renderer.py::CAPTION_SIZE_FACTORS. */
export const CAPTION_SIZE_FACTORS: Record<CaptionStyle["size"], number> = {
  small: 0.8,
  medium: 1,
  large: 1.3,
};

/**
 * Inter's capital height and descender depth in ems. The export measures a
 * line from the top of the capitals to the bottom of the descenders, so the
 * preview gives its line a box of the same height.
 */
export const CAPTION_CAP_HEIGHT = 0.728;
export const CAPTION_DESCENT = 0.216;

const BY_ID = new Map(CAPTION_PRESETS.map((preset) => [preset.id, preset]));

/** Look up a preset, falling back to the default look. */
export function captionPreset(id: CaptionPreset | undefined): CaptionPresetSpec {
  return BY_ID.get(id ?? "pill") ?? CAPTION_PRESETS[0];
}

/**
 * Caption font size in pixels for a frame whose short side is `shortSide`.
 * Mirrors backend/app/services/renderer.py::_caption_font_size.
 */
export function captionFontSize(
  preset: CaptionPreset | undefined,
  size: CaptionStyle["size"] | undefined,
  shortSide: number,
  minSize: number,
): number {
  const factor = CAPTION_SIZE_FACTORS[size ?? "medium"] ?? 1;
  return Math.max(
    minSize,
    Math.round(shortSide * 0.026 * factor * captionPreset(preset).scale),
  );
}

/**
 * The font size a line ends up at when it is too wide for the frame. The
 * export steps the size down two pixels at a time until the line fits, and
 * stops at 12.
 */
export function captionFitFontSize(
  fontSize: number,
  lineWidth: number,
  maxWidth: number,
): number {
  let size = fontSize;
  while ((lineWidth * size) / fontSize > maxWidth && size > 12) size -= 2;
  return size;
}

/** The words on screen at `t` for a preset, and which one is being spoken. */
export function captionChunkFor(
  preset: CaptionPreset | undefined,
  t: number,
  words: TranscriptWord[],
): CaptionChunk {
  return captionPreset(preset).chunk === "pairs"
    ? getPopCaptionChunk(t, words, SPEC.popPairMaxGapSec)
    : getCaptionChunk(t, words);
}

export type CaptionWordState = "plain" | "accent" | "dim";

/**
 * How each word in a chunk is colored at `t`.
 * Mirrors backend/app/services/renderer.py::_caption_word_states.
 */
export function captionWordStates(
  preset: CaptionPreset | undefined,
  chunk: CaptionChunk,
  t: number,
  highlight: boolean,
): CaptionWordState[] {
  if (!highlight) return chunk.words.map(() => "plain");
  if (captionPreset(preset).fill) {
    return chunk.words.map((word) => (word.start <= t ? "accent" : "dim"));
  }
  return chunk.words.map((word) =>
    word.id === chunk.activeWordId ? "accent" : "plain",
  );
}

function rgba(hex: string, alpha: number): string {
  const value = hex.replace("#", "");
  const channel = (at: number) => parseInt(value.slice(at, at + 2), 16);
  return `rgba(${channel(0)}, ${channel(2)}, ${channel(4)}, ${alpha})`;
}

export function captionBandColor(): string {
  return rgba(CAPTION_INK, CAPTION_BAND_ALPHA);
}

export function captionWordColor(
  spec: CaptionPresetSpec,
  state: CaptionWordState,
): string {
  if (state === "accent") return CAPTION_ACCENT;
  if (state === "dim") return rgba(CAPTION_TEXT, spec.dim);
  return CAPTION_TEXT;
}

// The stroke is a ring of hard shadows. Unlike `-webkit-text-stroke` it sits
// outside the letters and rounds the corners, which is how the export draws it.
const STROKE_STEPS = 24;

/** CSS `text-shadow` for a preset's stroke and shadows, in ems. */
export function captionTextShadow(spec: CaptionPresetSpec): string {
  const parts: string[] = [];
  if (spec.stroke > 0) {
    for (let step = 0; step < STROKE_STEPS; step += 1) {
      const angle = (step / STROKE_STEPS) * Math.PI * 2;
      const x = (Math.cos(angle) * spec.stroke).toFixed(4);
      const y = (Math.sin(angle) * spec.stroke).toFixed(4);
      parts.push(`${x}em ${y}em 0 ${CAPTION_INK}`);
    }
  }
  for (const [offset, blur, alpha] of spec.shadows) {
    parts.push(`0 ${offset}em ${blur}em rgba(0, 0, 0, ${alpha})`);
  }
  return parts.length > 0 ? parts.join(", ") : "none";
}
