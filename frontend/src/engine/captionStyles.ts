import {
  type CaptionFont,
  type CaptionPreset,
  type CaptionStyle,
  type TranscriptWord,
} from "../types/edl";
import LOOK from "./caption-look.json";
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

/**
 * A caption face. `capHeight` and `descent` are the ink of "Ag" above and
 * below the baseline, and `lineAscent` and `lineDescent` are the font's own
 * line metrics, all in ems.
 */
export interface CaptionFontSpec {
  id: Exclude<CaptionFont, "default">;
  label: string;
  file: string;
  hint: string;
  capHeight: number;
  descent: number;
  lineAscent: number;
  lineDescent: number;
}

/** Both shared with backend/app/services/caption_styles.py (parity-tested). */
export const CAPTION_PRESETS = SPEC.presets as CaptionPresetSpec[];
export const CAPTION_FONTS = LOOK.fonts as CaptionFontSpec[];
export const CAPTION_PILL_ACCENT = LOOK.pillAccent;
export const CAPTION_PILL_ALPHA = LOOK.pillAlpha;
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

const BY_ID = new Map(CAPTION_PRESETS.map((preset) => [preset.id, preset]));
const FONTS_BY_ID = new Map(CAPTION_FONTS.map((font) => [font.id, font]));

/** The bundled face for a font id, or null for the preset's own face. */
export function captionFont(id: CaptionFont | undefined): CaptionFontSpec | null {
  return FONTS_BY_ID.get(id as CaptionFontSpec["id"]) ?? null;
}

/**
 * The metrics a line is laid out with. The export measures a line from the
 * top of the capitals to the bottom of the descenders, so the preview gives
 * its line a box of the same height. The presets' own face is Inter.
 */
export function captionFontMetrics(id: CaptionFont | undefined): CaptionFontSpec {
  return captionFont(id) ?? CAPTION_FONTS[0];
}

/**
 * How far down to move the letters, in ems, so the top of the capitals sits
 * at the top of a line box that is `capHeight` tall.
 */
export function captionBaselineShift(font: CaptionFontSpec): number {
  return (font.capHeight - font.lineAscent + font.lineDescent) / 2;
}

/** Look up a preset, falling back to the default look. */
export function captionPreset(id: CaptionPreset | undefined): CaptionPresetSpec {
  return BY_ID.get(id ?? "pill") ?? CAPTION_PRESETS[0];
}

/**
 * Rounds the way Python's `round()` does, a half going to the even neighbor,
 * so a size that lands on a half pixel comes out the same as in the export.
 */
export function roundHalfEven(value: number): number {
  const below = Math.floor(value);
  if (value - below !== 0.5) return Math.round(value);
  return below % 2 === 0 ? below : below + 1;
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
  scale = 1,
): number {
  const factor = CAPTION_SIZE_FACTORS[size ?? "medium"] ?? 1;
  // The floor follows a scale under 1 so the smallest sizes still differ.
  const floor = roundHalfEven(minSize * Math.min(1, scale));
  return Math.max(
    floor,
    roundHalfEven(
      shortSide * 0.026 * factor * captionPreset(preset).scale * scale,
    ),
  );
}

export interface CaptionPillMetrics {
  gap: number;
  padX: number;
  padY: number;
}

/**
 * Gap, side padding and top padding of the pill at a font size.
 * Mirrors backend/app/services/renderer.py::_pill_metrics.
 */
export function captionPillMetrics(
  fontSize: number,
  shrunk: boolean,
): CaptionPillMetrics {
  if (shrunk) {
    return {
      gap: Math.max(4, roundHalfEven(fontSize * 0.35)),
      padX: Math.max(10, roundHalfEven(fontSize * 0.75)),
      padY: Math.max(6, roundHalfEven(fontSize * 0.42)),
    };
  }
  return {
    gap: Math.max(5, roundHalfEven(fontSize * 0.35)),
    padX: Math.max(10, roundHalfEven(fontSize * 0.7)),
    padY: Math.max(6, roundHalfEven(fontSize * 0.36)),
  };
}

/**
 * The size the pill's text ends up at. `wordsWidth` is the summed width of
 * the words at `fontSize`, without the gaps. The export steps the size down
 * two pixels at a time until the words and their padding fit, and stops at 12.
 */
export function captionPillLayout(
  fontSize: number,
  wordsWidth: number,
  wordCount: number,
  frameWidth: number,
): CaptionPillMetrics & { fontSize: number } {
  const gaps = Math.max(0, wordCount - 1);
  let size = fontSize;
  let metrics = captionPillMetrics(size, false);
  const tooWide = () =>
    (wordsWidth * size) / fontSize + metrics.gap * gaps >
    Math.floor(frameWidth * 0.88) - 2 * metrics.padX;
  while (tooWide() && size > 12) {
    size -= 2;
    metrics = captionPillMetrics(size, true);
  }
  return { fontSize: size, ...metrics };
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

function channels(hex: string): [number, number, number] {
  const value = hex.replace("#", "");
  const channel = (at: number) => parseInt(value.slice(at, at + 2), 16);
  return [channel(0), channel(2), channel(4)];
}

export function rgba(hex: string, alpha: number): string {
  const [red, green, blue] = channels(hex);
  return `rgba(${red}, ${green}, ${blue}, ${alpha})`;
}

/** WCAG relative luminance, 0 for black to 1 for white. */
export function relativeLuminance(hex: string): number {
  const [red, green, blue] = channels(hex).map((value) => {
    const share = value / 255;
    return share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

export function contrastRatio(first: string, second: string): number {
  const a = relativeLuminance(first);
  const b = relativeLuminance(second);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

/**
 * True when a word's fill is dark enough to need a light outline and shadow.
 * Mirrors backend/app/services/caption_styles.py::halo_is_light.
 */
export function captionHaloIsLight(fill: string): boolean {
  return relativeLuminance(fill) < LOOK.darkFill;
}

/**
 * True when text is too close in color to the box behind it, or the box is
 * mostly clear, so the word gets a thin outline.
 * Mirrors backend/app/services/caption_styles.py::needs_guard.
 */
export function captionNeedsGuard(
  fill: string,
  box: string,
  boxAlpha: number,
): boolean {
  return boxAlpha < 0.5 || contrastRatio(fill, box) < LOOK.lowContrast;
}

export const CAPTION_GUARD_STROKE = LOOK.guardStroke;

/** A caption style with every unset value filled in from its preset. */
export interface CaptionLook {
  font: CaptionFont;
  scale: number;
  text: string;
  accent: string;
  box: string;
  boxAlpha: number;
  uppercase: boolean;
  /** False while every color is the preset's own. */
  recolored: boolean;
}

/**
 * Mirrors backend/app/services/caption_styles.py::caption_look. `accent` is
 * the video's accent color. The spoken word takes it while the captions have
 * no accent of their own.
 */
export function captionLook(
  captions: Partial<CaptionStyle>,
  accent?: string | null,
): CaptionLook {
  const isPill = captionPreset(captions.preset).box === "pill";
  const scale = captions.scale ?? 1;
  const ownAccent = captions.accentColor ?? accent ?? null;
  return {
    font: captionFont(captions.font) ? (captions.font as CaptionFont) : "default",
    scale: Math.min(LOOK.scaleMax, Math.max(LOOK.scaleMin, scale)),
    text: captions.textColor ?? CAPTION_TEXT,
    accent: ownAccent ?? (isPill ? CAPTION_PILL_ACCENT : CAPTION_ACCENT),
    box: captions.boxColor ?? CAPTION_INK,
    boxAlpha:
      captions.boxOpacity ?? (isPill ? CAPTION_PILL_ALPHA : CAPTION_BAND_ALPHA),
    uppercase: captions.uppercase === true,
    recolored: [
      captions.textColor,
      ownAccent,
      captions.boxColor,
      captions.boxOpacity,
    ].some((value) => value !== null && value !== undefined),
  };
}

/** The text of a word as the caption shows it. */
export function captionWordText(text: string, look: CaptionLook): string {
  return look.uppercase ? text.toUpperCase() : text;
}

export function captionBoxColor(look: CaptionLook): string {
  return rgba(look.box, look.boxAlpha);
}

/** The opaque color a word is filled with, before any dimming. */
export function captionWordFill(
  state: CaptionWordState,
  look: CaptionLook,
): string {
  return state === "accent" ? look.accent : look.text;
}

export function captionWordColor(
  spec: CaptionPresetSpec,
  state: CaptionWordState,
  look: CaptionLook = captionLook({ preset: spec.id }),
): string {
  if (state === "dim") return rgba(look.text, spec.dim);
  return captionWordFill(state, look);
}

// The stroke is a ring of hard shadows. Unlike `-webkit-text-stroke` it sits
// outside the letters and rounds the corners, which is how the export draws it.
const STROKE_STEPS = 24;

/**
 * CSS `text-shadow` for a word's stroke and shadows, in ems. `light` draws
 * them in white for a dark word. `stroke` defaults to the preset's own.
 */
export function captionTextShadow(
  spec: CaptionPresetSpec,
  light = false,
  stroke = spec.stroke,
): string {
  const parts: string[] = [];
  if (stroke > 0) {
    const color = light ? "#ffffff" : CAPTION_INK;
    for (let step = 0; step < STROKE_STEPS; step += 1) {
      const angle = (step / STROKE_STEPS) * Math.PI * 2;
      const x = (Math.cos(angle) * stroke).toFixed(4);
      const y = (Math.sin(angle) * stroke).toFixed(4);
      parts.push(`${x}em ${y}em 0 ${color}`);
    }
  }
  const tone = light ? "255, 255, 255" : "0, 0, 0";
  for (const [offset, blur, alpha] of spec.shadows) {
    parts.push(`0 ${offset}em ${blur}em rgba(${tone}, ${alpha})`);
  }
  return parts.length > 0 ? parts.join(", ") : "none";
}

/**
 * The outline and shadow of one word. With the preset's own colors every
 * word gets the preset's dark ones. A dark word gets light ones, and on the
 * band a word too close in color to the bar gets a thin outline.
 * Mirrors the halo rules in backend/app/services/renderer.py::_render_styled.
 */
export function captionWordShadow(
  spec: CaptionPresetSpec,
  state: CaptionWordState,
  look: CaptionLook,
): string {
  if (!look.recolored) return captionTextShadow(spec);
  const fill = captionWordFill(state, look);
  const guarded =
    spec.box === "band" && captionNeedsGuard(fill, look.box, look.boxAlpha);
  return captionTextShadow(
    spec,
    captionHaloIsLight(fill),
    spec.stroke > 0 ? spec.stroke : guarded ? CAPTION_GUARD_STROKE : 0,
  );
}
