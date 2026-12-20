import type { ExportPreset, VideoStyle } from "../types/edl";
import { formatClock } from "./format";

/** Longest edit the server will render as a GIF. Mirrors GIF_MAX_DURATION_SEC in renderer.py. */
export const GIF_MAX_DURATION_SEC = 180;

/** Past this length a GIF is usually too large to attach anywhere. */
export const GIF_LARGE_DURATION_SEC = 60;

/** Tallest the finished render may be drawn inside the Export dialog. */
export const PREVIEW_MAX_HEIGHT = "50vh";

export interface GifLengthNote {
  /** True when the edit is too long to export as a GIF at all. */
  blocked: boolean;
  text: string;
}

/** What to tell the user about GIF export for an edit of this length, if anything. */
export function gifLengthNote(editedDuration: number): GifLengthNote | null {
  const duration = Number.isFinite(editedDuration) ? editedDuration : 0;
  // The server allows the same half second, so an edit shown as 3:00 exports.
  if (duration > GIF_MAX_DURATION_SEC + 0.5) {
    return {
      blocked: true,
      text: `GIF export stops at ${formatClock(GIF_MAX_DURATION_SEC)}. Cut this edit down or pick an MP4.`,
    };
  }
  if (duration > GIF_LARGE_DURATION_SEC) {
    return {
      blocked: false,
      text: "GIFs over a minute get large, often too large to attach to a PR. An MP4 stays small and keeps the sound.",
    };
  }
  return null;
}

/** Shown when an export fails without a message from the server. */
export function exportFailureText(preset: ExportPreset): string {
  if (preset === "preview-gif") {
    return "The GIF export didn't finish.\nTry again, or export an MP4 instead.";
  }
  if (preset === "social-720p") {
    return "The export didn't finish.\nTry again in a moment.";
  }
  return "The export didn't finish.\nTry again, or pick a smaller preset like 720p.";
}

export function isGifPreset(preset: ExportPreset): boolean {
  return preset === "preview-gif";
}

/**
 * Size for the finished render inside the dialog. The width is capped so a
 * square or vertical export never grows taller than PREVIEW_MAX_HEIGHT and
 * pushes the download buttons off screen.
 */
export function previewBoxStyle(aspectRatio: VideoStyle["aspectRatio"]): {
  aspectRatio: string;
  width: string;
} {
  const [width, height] = aspectRatio.split(":").map(Number);
  return {
    aspectRatio: `${width} / ${height}`,
    width: `min(100%, calc(${PREVIEW_MAX_HEIGHT} * ${width} / ${height}))`,
  };
}
