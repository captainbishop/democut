import type { BackdropId } from "../engine/backdrops";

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

export interface CaptionStyle {
  enabled: boolean;
  position: "bottom" | "top";
  highlightActiveWord: boolean;
  size: "small" | "medium" | "large";
  preset: CaptionPreset;
}

export interface VideoStyle {
  aspectRatio: "16:9" | "16:10" | "4:3" | "1:1" | "9:16";
  padding: number;
  cornerRadius: number;
  shadow: boolean;
  backdrop: BackdropId;
  backdropColor: string;
  backdropColor2: string;
  backdropAngle: number;
  backdropImage: string | null;
  backdropBlur: number;
  captions: CaptionStyle;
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
      captions: {
        enabled: style.captions?.enabled ?? true,
        position: style.captions?.position === "top" ? "top" : "bottom",
        highlightActiveWord: style.captions?.highlightActiveWord ?? true,
        size: style.captions?.size ?? "medium",
        preset: isCaptionPreset(style.captions?.preset)
          ? style.captions.preset
          : "pill",
      },
      backdropColor: style.backdropColor ?? "#1f1f23",
      backdropColor2: style.backdropColor2 ?? "#0a0a0a",
      backdropAngle:
        typeof style.backdropAngle === "number" ? style.backdropAngle : 135,
      backdropImage: style.backdropImage ?? null,
      backdropBlur: typeof style.backdropBlur === "number" ? style.backdropBlur : 0,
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
}

export interface ProjectEDL {
  projectId: string;
  source: SourceMedia;
  words: TranscriptWord[];
  cuts: CutSegment[];
  zoomKeyframes: ZoomKeyframe[];
  chapters: ChapterMarker[];
  waveform: WaveformData;
  style: VideoStyle;
  status: "ingested" | "analyzing" | "ready" | "error";
  errorMessage: string | null;
  generation?: GenerationReceipt | null;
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
