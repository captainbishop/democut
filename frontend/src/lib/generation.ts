import type { GenerationReceipt } from "../types/edl";
import {
  formatClock,
  formatLatency,
  formatWalkthroughLength,
  shortModelName,
} from "./format";

/** Who directed the walkthrough, as shown on the Studio receipt pill. */
export function generationLabel(generation: GenerationReceipt): string {
  return generation.engine === "nexus"
    ? "Directed by Nexus Auto"
    : "Directed locally";
}

/**
 * Detail lines behind the receipt pill. A line is left out when the take has
 * nothing to report for it.
 */
export function generationDetails(
  generation: GenerationReceipt,
  recordedDurationSec: number,
): string[] {
  const lines: string[] = [];
  const style = generation.style?.trim();
  if (style) lines.push(`Style: ${style}`);

  const model =
    generation.engine === "nexus" ? shortModelName(generation.model) : null;
  if (model) {
    lines.push(
      typeof generation.latencyMs === "number"
        ? `Model: ${model} · ${formatLatency(generation.latencyMs)}`
        : `Model: ${model}`,
    );
  }

  if (typeof generation.targetDurationSec === "number") {
    lines.push(
      `Length: aimed for ${formatWalkthroughLength(generation.targetDurationSec)}, recorded ${formatClock(recordedDurationSec)}`,
    );
  }

  if (
    typeof generation.recordedSteps === "number" &&
    typeof generation.plannedSteps === "number"
  ) {
    lines.push(
      `Steps: ${generation.recordedSteps} of ${generation.plannedSteps} recorded`,
    );
  }
  for (const note of [...(generation.notes ?? []), ...(generation.fallbacks ?? [])]) {
    const text = note.trim();
    if (text) lines.push(text);
  }
  return lines;
}
