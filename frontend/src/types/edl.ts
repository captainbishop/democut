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

export interface CaptionStyle {
  enabled: boolean;
  position: "bottom" | "top";
  highlightActiveWord: boolean;
}

export interface VideoStyle {
  aspectRatio: "16:9" | "16:10" | "4:3";
  padding: number;
  cornerRadius: number;
  shadow: boolean;
  backdrop: "midnight-indigo" | "ember-slate" | "emerald-dusk" | "clean-dark";
  captions: CaptionStyle;
  targetDurationSec: number;
}

export interface WaveformData {
  samplesPerSecond: number;
  peaks: number[];
}

export interface ProjectEDL {
  projectId: string;
  source: SourceMedia;
  words: TranscriptWord[];
  cuts: CutSegment[];
  zoomKeyframes: ZoomKeyframe[];
  waveform: WaveformData;
  style: VideoStyle;
  status: "ingested" | "analyzing" | "ready" | "error";
  errorMessage: string | null;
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
