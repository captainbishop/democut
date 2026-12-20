/** How long a destructive button is held before it acts. */
export const HOLD_MS = 900;
/** How long a button stays armed after a short press, waiting for the second one. */
export const ARMED_MS = 3200;

/** 0 to 1: how far a hold has come. */
export function holdProgress(elapsedMs: number, durationMs = HOLD_MS): number {
  if (durationMs <= 0) return 1;
  return Math.max(0, Math.min(1, elapsedMs / durationMs));
}

export function holdIsComplete(elapsedMs: number, durationMs = HOLD_MS): boolean {
  return elapsedMs >= durationMs;
}

export type PressResult = "confirm" | "arm";

/**
 * What a press without a full hold does. The first one arms the button, and
 * a second one while it is still armed confirms.
 */
export function shortPressResult(armedAtMs: number | null, nowMs: number): PressResult {
  return armedAtMs !== null && nowMs - armedAtMs <= ARMED_MS ? "confirm" : "arm";
}
