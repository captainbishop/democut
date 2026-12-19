export function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

/** m:ss clock formatting. */
export function formatClock(seconds: number): string {
  const safe = Math.max(0, Number.isFinite(seconds) ? seconds : 0);
  const total = Math.floor(safe);
  const minutes = Math.floor(total / 60);
  const secs = total % 60;
  return `${minutes}:${String(secs).padStart(2, "0")}`;
}

/** m:ss.t precise clock formatting. */
export function formatPrecise(seconds: number): string {
  const safe = Math.max(0, Number.isFinite(seconds) ? seconds : 0);
  const minutes = Math.floor(safe / 60);
  const secs = safe - minutes * 60;
  return `${minutes}:${secs.toFixed(1).padStart(4, "0")}`;
}

/** Seconds with one decimal for a duration measured in milliseconds, e.g. 3.4s. */
export function formatLatency(ms: number): string {
  const safe = Math.max(0, Number.isFinite(ms) ? ms : 0);
  return `${(safe / 1000).toFixed(1)}s`;
}

const FIREWORKS_MODEL_PREFIX = "accounts/fireworks/models/";

/** Model name without the Fireworks account path in front of it. */
export function shortModelName(model: string | null | undefined): string | null {
  if (!model) return null;
  return model.startsWith(FIREWORKS_MODEL_PREFIX)
    ? model.slice(FIREWORKS_MODEL_PREFIX.length)
    : model;
}

/** Walkthrough lengths offered on the Generate bar, in seconds. */
export const WALKTHROUGH_LENGTHS = [30, 60, 90, 120, 180] as const;

export type WalkthroughLength = (typeof WALKTHROUGH_LENGTHS)[number];

export const DEFAULT_WALKTHROUGH_LENGTH: WalkthroughLength = 60;

/** Whole minutes read as "2 min"; anything else stays in seconds, like "90s". */
export function formatWalkthroughLength(sec: number): string {
  const total = Math.round(Math.max(0, Number.isFinite(sec) ? sec : 0));
  return total > 0 && total % 60 === 0 ? `${total / 60} min` : `${total}s`;
}

/** Reads a saved length, falling back to the default for anything not offered. */
export function parseWalkthroughLength(raw: string | null): WalkthroughLength {
  const value = raw === null || raw.trim() === "" ? NaN : Number(raw);
  return (
    WALKTHROUGH_LENGTHS.find((option) => option === value) ??
    DEFAULT_WALKTHROUGH_LENGTH
  );
}
