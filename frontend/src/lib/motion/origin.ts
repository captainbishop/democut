import type { Box } from "./flip";

/**
 * Where inside `popover` its opening animation should grow from so it
 * appears to come out of `anchor`: the anchor's centre, held inside the
 * popover's own box. Both boxes share one coordinate space.
 */
export function originWithin(anchor: Box, popover: Box): { x: number; y: number } {
  const centreX = anchor.left + anchor.width / 2;
  const centreY = anchor.top + anchor.height / 2;
  const clamp = (value: number) => Math.max(0, Math.min(100, value));
  return {
    x: popover.width > 0 ? clamp(((centreX - popover.left) / popover.width) * 100) : 50,
    y: popover.height > 0 ? clamp(((centreY - popover.top) / popover.height) * 100) : 50,
  };
}

export function originCss(anchor: Box, popover: Box): string {
  const { x, y } = originWithin(anchor, popover);
  return `${x.toFixed(1)}% ${y.toFixed(1)}%`;
}

export type Side = "above" | "below";

/**
 * The side of the anchor a popover of `height` opens on. It keeps the
 * preferred side unless that would run off the screen and the other fits better.
 */
export function pickSide(
  anchor: Box,
  height: number,
  viewportHeight: number,
  preferred: Side = "below",
  gap = 8,
): Side {
  const roomBelow = viewportHeight - (anchor.top + anchor.height) - gap;
  const roomAbove = anchor.top - gap;
  if (preferred === "below") {
    return roomBelow >= height || roomBelow >= roomAbove ? "below" : "above";
  }
  return roomAbove >= height || roomAbove >= roomBelow ? "above" : "below";
}
