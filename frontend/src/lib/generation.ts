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

  if (generation.format) {
    const voice =
      typeof generation.narration === "boolean"
        ? `, voice-over ${generation.narration ? "on" : "off"}`
        : "";
    lines.push(
      `Format: ${generation.format === "film" ? "Film" : "Tour"}${voice}`,
    );
  }
  const look = generation.look?.trim();
  if (look) {
    lines.push(`Look: ${look}`);
  } else if (generation.theme) {
    lines.push(
      `Look: ${generation.theme}${generation.accentColor ? `, accent ${generation.accentColor}` : ""}`,
    );
  }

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
