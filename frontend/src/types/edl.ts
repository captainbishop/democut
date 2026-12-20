import type { BackdropId } from "../engine/backdrops";
import { normalizeTitleCards, type TitleCard } from "../engine/titleCards";
import { normalizeSound, type SoundDesign } from "../engine/sound";

export interface SourceMedia {
  filename: string;
  width: number;
  height: number;
  fps: number;
  duration: number;
  hasAudio: boolean;
  mediaUrl: string;
}

export interface TranscriptWord {
  id: string;
  text: string;
  start: number;
  end: number;
  confidence: number;
  kind: "word" | "filler" | "retake";
  cut: boolean;
  cutReason: "manual" | "filler" | "retake" | "silence" | null;
}

export interface CutSegment {
  id: string;
  start: number;
  end: number;
  reason: "silence" | "filler" | "retake" | "manual";
  enabled: boolean;
}

export interface ZoomKeyframe {
  id: string;
  start: number;
  end: number;
  targetX: number;
  targetY: number;
  scale: number;
  easeIn: number;
  easeOut: number;
  source: "auto" | "manual";
  enabled: boolean;
}

export interface ClickMarker {
  t: number;
  x: number;
  y: number;
  scale: number;
  holdSec: number;
}

export interface ChapterMarker {
  id: string;
  time: number;
  title: string;
  durationSec: number;
  enabled: boolean;
}

export const CAPTION_PRESET_IDS = [
  "pill",
  "minimal",
  "outline",
  "band",
  "karaoke",
  "pop",
] as const;

export type CaptionPreset = (typeof CAPTION_PRESET_IDS)[number];

function isCaptionPreset(value: unknown): value is CaptionPreset {
  return CAPTION_PRESET_IDS.includes(value as CaptionPreset);
}

export const CAPTION_FONT_IDS = [
  "inter",
  "montserrat",
  "roboto-slab",
  "jetbrains-mono",
  "bebas-neue",
  "comfortaa",
] as const;

/** `default` is the face the chosen preset comes with. */
export type CaptionFont = "default" | (typeof CAPTION_FONT_IDS)[number];

export const CAPTION_SCALE_MIN = 0.5;
export const CAPTION_SCALE_MAX = 2.5;

export interface CaptionStyle {
  enabled: boolean;
  position: "bottom" | "top";
  highlightActiveWord: boolean;
  size: "small" | "medium" | "large";
  preset: CaptionPreset;
  // The fields below are absent in projects saved before they existed.
  // Absent means the default: the preset's own font and colors, scale 1.
  font?: CaptionFont;
  /** Multiplies the small, medium or large size, 0.5 to 2.5. */
  scale?: number;
  /** `#rrggbb`, or null for the preset's own color. */
  textColor?: string | null;
  accentColor?: string | null;
  boxColor?: string | null;
  /** 0 to 1, or null for the preset's own opacity. */
  boxOpacity?: number | null;
  uppercase?: boolean;
}

/** The fields "Reset caption style" puts back, at their defaults. */
export const CAPTION_LOOK_DEFAULTS = {
  font: "default",
  size: "medium",
  scale: 1,
  textColor: null,
  accentColor: null,
  boxColor: null,
  boxOpacity: null,
  uppercase: false,
} as const satisfies Partial<CaptionStyle>;

/** A valid color, null for a value that is not one, undefined when absent. */
function hexOrNull(value: unknown): string | null | undefined {
  if (value === undefined) return undefined;
  return typeof value === "string" && /^#[0-9a-fA-F]{6}$/.test(value)
    ? value.toLowerCase()
    : null;
}

function clampNumber(
  value: unknown,
  low: number,
  high: number,
): number | undefined {
  return typeof value === "number" && Number.isFinite(value)
    ? Math.min(high, Math.max(low, value))
    : undefined;
}

/**
 * Fill in caption fields an older EDL is missing and drop values this
 * version does not know. The newer look fields stay absent when the EDL has
 * none, which means their defaults.
 */
export function normalizeCaptionStyle(
  captions: Partial<CaptionStyle> | undefined,
): CaptionStyle {
  return {
    enabled: captions?.enabled ?? true,
    position: captions?.position === "top" ? "top" : "bottom",
    highlightActiveWord: captions?.highlightActiveWord ?? true,
    size: captions?.size ?? "medium",
    preset: isCaptionPreset(captions?.preset) ? captions.preset : "pill",
    font:
      captions?.font === "default" ||
      (CAPTION_FONT_IDS as readonly unknown[]).includes(captions?.font)
        ? captions?.font
        : undefined,
    scale: clampNumber(captions?.scale, CAPTION_SCALE_MIN, CAPTION_SCALE_MAX),
    textColor: hexOrNull(captions?.textColor),
    accentColor: hexOrNull(captions?.accentColor),
    boxColor: hexOrNull(captions?.boxColor),
    boxOpacity:
      captions?.boxOpacity === undefined
        ? undefined
        : (clampNumber(captions.boxOpacity, 0, 1) ?? null),
    uppercase:
      typeof captions?.uppercase === "boolean" ? captions.uppercase : undefined,
  };
}

export const CURSOR_SHAPE_IDS = ["arrow", "hand", "dot", "ring"] as const;
export type CursorShape = (typeof CURSOR_SHAPE_IDS)[number];

export const CLICK_EFFECT_IDS = ["ripple", "ring", "none"] as const;
export type ClickEffect = (typeof CLICK_EFFECT_IDS)[number];

export const CURSOR_SIZE_MIN = 0.5;
export const CURSOR_SIZE_MAX = 3;

/** How the recorded pointer is drawn over the footage. */
export interface CursorStyle {
  visible: boolean;
  shape: CursorShape;
  /** Multiplies the base size, 0.5 to 3. */
  size: number;
  /** `#rrggbb`, or null for the shape's own color. */
  color: string | null;
  clickEffect: ClickEffect;
  clickColor: string | null;
  /** 0 follows the recorded path exactly, 1 eases it the most. */
  smoothing: number;
  hideWhenIdle: boolean;
}

/** What "Reset cursor" puts back. */
export const CURSOR_DEFAULTS: CursorStyle = {
  visible: true,
  shape: "arrow",
  size: 1,
  color: null,
  clickEffect: "ripple",
  clickColor: null,
  smoothing: 0.5,
  hideWhenIdle: false,
};

/** Fill in a cursor style an older EDL lacks and drop values this version does not know. */
export function normalizeCursorStyle(
  cursor: Partial<CursorStyle> | null | undefined,
): CursorStyle {
  return {
    visible:
      typeof cursor?.visible === "boolean"
        ? cursor.visible
        : CURSOR_DEFAULTS.visible,
    shape: (CURSOR_SHAPE_IDS as readonly unknown[]).includes(cursor?.shape)
      ? (cursor?.shape as CursorShape)
      : CURSOR_DEFAULTS.shape,
    size:
      clampNumber(cursor?.size, CURSOR_SIZE_MIN, CURSOR_SIZE_MAX) ??
      CURSOR_DEFAULTS.size,
    color: hexOrNull(cursor?.color) ?? null,
    clickEffect: (CLICK_EFFECT_IDS as readonly unknown[]).includes(
      cursor?.clickEffect,
    )
      ? (cursor?.clickEffect as ClickEffect)
      : CURSOR_DEFAULTS.clickEffect,
    clickColor: hexOrNull(cursor?.clickColor) ?? null,
    smoothing: clampNumber(cursor?.smoothing, 0, 1) ?? CURSOR_DEFAULTS.smoothing,
    hideWhenIdle:
      typeof cursor?.hideWhenIdle === "boolean"
        ? cursor.hideWhenIdle
        : CURSOR_DEFAULTS.hideWhenIdle,
  };
}

/** `[t, x, y]`: source time in seconds, then the position as a share of the source frame. */
export type PointerSample = [number, number, number];

/** Something the pointer or keyboard did, in source time. */
export interface RecordedPointerEvent {
  t: number;
  kind: "click" | "key" | "scroll";
  x: number;
  y: number;
}

/** Where the pointer was during the recording, and what it did. */
export interface PointerTrack {
  samples: PointerSample[];
  events: RecordedPointerEvent[];
}

/** The five picture adjustments, in the order the controls list them. */
export const LOOK_FIELDS = [
  "brightness",
  "contrast",
  "saturation",
  "warmth",
  "vignette",
] as const;

export type LookField = (typeof LOOK_FIELDS)[number];

/**
 * Picture adjustments for the recording. Each is 0 when untouched. The
 * vignette runs from 0 to 1 and the rest from -1 to 1.
 */
export type VideoLook = Record<LookField, number>;

export const NEUTRAL_LOOK: VideoLook = {
  brightness: 0,
  contrast: 0,
  saturation: 0,
  warmth: 0,
  vignette: 0,
};

export const DEFAULT_SHADOW_STRENGTH = 0.5;

/** Fill in missing look values and pull the rest into range. */
export function normalizeLook(look: Partial<VideoLook> | null | undefined): VideoLook {
  const result = { ...NEUTRAL_LOOK };
  for (const field of LOOK_FIELDS) {
    const low = field === "vignette" ? 0 : -1;
    result[field] = clampNumber(look?.[field], low, 1) ?? 0;
  }
  return result;
}

export interface VideoStyle {
  aspectRatio: "16:9" | "16:10" | "4:3" | "1:1" | "9:16";
  padding: number;
  cornerRadius: number;
  shadow: boolean;
  // The fields from here to `look` are absent in projects saved before they
  // existed. Absent means the default.
  /** How dark the drop shadow is, 0 to 1. 0.5 is the shadow's own strength. */
  shadowStrength?: number;
  /** The theme applied last. Its values are copied into the style. */
  theme?: string | null;
  /** `#rrggbb`, the one highlight color of the video, or null for none. */
  accentColor?: string | null;
  /** The font of chapter and title cards. */
  headingFont?: CaptionFont;
  look?: VideoLook;
  backdrop: BackdropId;
  backdropColor: string;
  backdropColor2: string;
  backdropAngle: number;
  backdropImage: string | null;
  backdropBlur: number;
  captions: CaptionStyle;
  /** Absent in projects saved before the cursor could be styled. */
  cursor?: CursorStyle;
  targetDurationSec: number;
  silenceMode: "cut" | "speedup";
  silenceSpeed: number;
  silenceThreshold: number;
}

export const DEFAULT_SILENCE_MODE: VideoStyle["silenceMode"] = "cut";
export const DEFAULT_SILENCE_SPEED = 2.5;
export const DEFAULT_SILENCE_THRESHOLD = 0.6;

/**
 * Fill in newer style fields with safe defaults for EDLs saved by older
 * backend versions that predate Smart Fast-Forward.
 */
export function normalizeProjectEdl(edl: ProjectEDL): ProjectEDL {
  const style = edl.style ?? ({} as Partial<VideoStyle>);
  return {
    ...edl,
    chapters: edl.chapters ?? [],
    cards: normalizeTitleCards(edl.cards),
    sound: normalizeSound(edl.sound),
    style: {
      ...(style as VideoStyle),
      silenceMode:
        style.silenceMode === "speedup" ? "speedup" : DEFAULT_SILENCE_MODE,
      silenceSpeed:
        typeof style.silenceSpeed === "number"
          ? style.silenceSpeed
          : DEFAULT_SILENCE_SPEED,
      silenceThreshold:
        typeof style.silenceThreshold === "number"
          ? style.silenceThreshold
          : DEFAULT_SILENCE_THRESHOLD,
      captions: normalizeCaptionStyle(style.captions),
      cursor: normalizeCursorStyle(style.cursor),
      backdropColor: style.backdropColor ?? "#1f1f23",
      backdropColor2: style.backdropColor2 ?? "#0a0a0a",
      backdropAngle:
        typeof style.backdropAngle === "number" ? style.backdropAngle : 135,
      backdropImage: style.backdropImage ?? null,
      backdropBlur: typeof style.backdropBlur === "number" ? style.backdropBlur : 0,
      shadowStrength:
        clampNumber(style.shadowStrength, 0, 1) ?? DEFAULT_SHADOW_STRENGTH,
      theme: typeof style.theme === "string" ? style.theme : null,
      accentColor: hexOrNull(style.accentColor) ?? null,
      headingFont: (CAPTION_FONT_IDS as readonly unknown[]).includes(
        style.headingFont,
      )
        ? style.headingFont
        : "default",
      look: normalizeLook(style.look),
    },
  };
}

export interface WaveformData {
  samplesPerSecond: number;
  peaks: number[];
}

/** How a generated walkthrough was directed and what came out of the take. */
export interface GenerationReceipt {
  engine: "nexus" | "local";
  model: string | null;
  latencyMs: number | null;
  style: string;
  targetDurationSec: number;
  plannedSteps: number;
  recordedSteps: number;
  /** Plain sentences about the take, such as stopping at a sign-in wall. */
  notes?: string[];
  /** Why a planning step fell back to the offline planner, if any did. */
  fallbacks?: string[];
  /** Walkthroughs made after films existed: film or tour. */
  format?: WalkthroughFormat | null;
  narration?: boolean | null;
  theme?: string | null;
  accentColor?: string | null;
  /** One sentence on why the theme and accent were chosen. */
  look?: string;
}

/** A film tells the story with title cards over music. A tour is narrated. */
export type WalkthroughFormat = "film" | "tour";

export interface ProjectEDL {
  projectId: string;
  source: SourceMedia;
  words: TranscriptWord[];
  cuts: CutSegment[];
  zoomKeyframes: ZoomKeyframe[];
  chapters: ChapterMarker[];
  /** Full-frame title cards. Absent in projects saved before they existed. */
  cards?: TitleCard[];
  waveform: WaveformData;
  style: VideoStyle;
  /** Voice level, music and sound effects. Absent in older projects. */
  sound?: SoundDesign;
  status: "ingested" | "analyzing" | "ready" | "error";
  errorMessage: string | null;
  generation?: GenerationReceipt | null;
  /** Recorded for generated walkthroughs. Uploads and older projects have none. */
  pointer?: PointerTrack | null;
}

export interface CommandAction {
  tool: string;
  summary: string;
  /** False when the tool ran but left the project as it was. */
  changed?: boolean;
}

/** A part of an instruction that changed nothing, and why. */
export interface CommandUnapplied {
  text: string;
  /**
   * "needs_model" is a request only the AI model can carry out, made while
   * it was unavailable. "failed" is an edit that started and could not
   * finish. Both come with a `detail` written for the user.
   */
  reason: "not_understood" | "negated" | "needs_model" | "failed";
  detail?: string;
  suggestion?: string;
}

export interface CommandResponse {
  edl: ProjectEDL;
  actions: CommandAction[];
  engine: "fireworks" | "local";
  message: string;
  model?: string | null;
  latencyMs?: number | null;
  unapplied?: CommandUnapplied[];
}

export interface ProjectSummary {
  projectId: string;
  filename: string;
  duration: number;
  editedDuration: number;
  cutCount: number;
  zoomCount: number;
  status: string;
  updatedAt: number;
}

export type ExportPreset = "studio-1080p" | "social-720p" | "preview-gif";

export type RepoDemoMode = "walkthrough" | "product" | "technical";

export interface RepoDemoJob {
  jobId: string;
  status: "queued" | "running" | "completed" | "failed";
  /** Machine name for the current step. Show `message` instead. */
  stage: string;
  message: string;
  progress: number;
  projectId: string | null;
  error: string | null;
}

/** How a voiceover take is placed onto the project's audio track. */
export type VoiceoverMode = "auto" | "replace" | "at";

export interface ElevenLabsVoice {
  id: string;
  name: string;
  description: string;
  category?: string;
}

export interface VoicesResponse {
  configured: boolean;
  defaultVoiceId: string;
  voices: ElevenLabsVoice[];
}

export interface AuthUser {
  id: string;
  email: string;
  name: string;
  defaultVoiceId: string | null;
  createdAt: number;
}

export interface AuthMeResponse {
  user: AuthUser | null;
  authRequired: boolean;
}

export interface ExportJobStatus {
  jobId: string;
  projectId: string;
  status: "queued" | "rendering" | "completed" | "failed";
  progress: number;
  message: string;
  outputUrl: string | null;
  error: string | null;
  preset: ExportPreset;
  fileSizeBytes: number | null;
}
