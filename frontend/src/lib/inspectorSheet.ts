/**
 * Heights of the inspector on a narrow screen, where it is a sheet that
 * rises from the bottom. Collapsed shows the tab strip alone.
 */
export const SHEET_HEIGHTS = ["collapsed", "half", "tall"] as const;

export type SheetHeight = (typeof SHEET_HEIGHTS)[number];

/** Share of the screen the sheet covers when open. */
export const SHEET_SHARE: Record<Exclude<SheetHeight, "collapsed">, number> = {
  half: 0.5,
  tall: 0.85,
};

/** Height of the handle and the tab strip, which is all a collapsed sheet shows. */
export const SHEET_STRIP_PX = 76;

/** A drag shorter than this is a tap on the handle. */
export const SHEET_TAP_PX = 6;

/** A drag at least this long moves the sheet a step even if it lands near where it began. */
export const SHEET_FLICK_PX = 36;

export function sheetPixels(height: SheetHeight, viewport: number): number {
  if (height === "collapsed") return SHEET_STRIP_PX;
  return Math.max(SHEET_STRIP_PX, Math.round(viewport * SHEET_SHARE[height]));
}

/** The CSS length for a height, which follows the screen without a resize listener. */
export function sheetCss(height: SheetHeight): string {
  if (height === "collapsed") return `${SHEET_STRIP_PX}px`;
  return `${SHEET_SHARE[height] * 100}dvh`;
}

/** What a tap on the handle does: open, open further, then close. */
export function nextSheetHeight(height: SheetHeight): SheetHeight {
  const index = SHEET_HEIGHTS.indexOf(height);
  return SHEET_HEIGHTS[(index + 1) % SHEET_HEIGHTS.length];
}

/** One step taller (1) or shorter (-1), stopping at the ends. */
export function stepSheetHeight(height: SheetHeight, direction: 1 | -1): SheetHeight {
  const index = SHEET_HEIGHTS.indexOf(height) + direction;
  return SHEET_HEIGHTS[Math.min(SHEET_HEIGHTS.length - 1, Math.max(0, index))];
}

export function nearestSheetHeight(pixels: number, viewport: number): SheetHeight {
  let best: SheetHeight = "collapsed";
  let distance = Number.POSITIVE_INFINITY;
  for (const height of SHEET_HEIGHTS) {
    const gap = Math.abs(sheetPixels(height, viewport) - pixels);
    if (gap < distance) {
      best = height;
      distance = gap;
    }
  }
  return best;
}

/**
 * Where the sheet rests after a drag that began at `from` and ended
 * `pixels` tall. A short, deliberate drag still moves it one step.
 */
export function settleSheetHeight(
  from: SheetHeight,
  pixels: number,
  viewport: number,
): SheetHeight {
  const nearest = nearestSheetHeight(pixels, viewport);
  if (nearest !== from) return nearest;
  const moved = pixels - sheetPixels(from, viewport);
  if (Math.abs(moved) < SHEET_FLICK_PX) return from;
  return stepSheetHeight(from, moved > 0 ? 1 : -1);
}

/** Speed, in pixels per second, above which letting go counts as a flick. */
export const SHEET_FLICK_SPEED = 450;

/**
 * Where the sheet rests after a drag, taking the speed of the release into
 * account. `velocity` is in pixels per second and positive when the sheet
 * was growing. A flick sends it to the next height that way. A slow release
 * settles as `settleSheetHeight` does.
 */
export function settleSheetWithVelocity(
  from: SheetHeight,
  pixels: number,
  velocity: number,
  viewport: number,
): SheetHeight {
  if (Math.abs(velocity) < SHEET_FLICK_SPEED) {
    return settleSheetHeight(from, pixels, viewport);
  }
  const stops = SHEET_HEIGHTS.map((height) => sheetPixels(height, viewport));
  if (velocity > 0) {
    const above = stops.findIndex((stop) => stop > pixels + 1);
    return SHEET_HEIGHTS[above === -1 ? SHEET_HEIGHTS.length - 1 : above];
  }
  let below = 0;
  stops.forEach((stop, index) => {
    if (stop < pixels - 1) below = index;
  });
  return SHEET_HEIGHTS[below];
}

/** The height to show after a tab is picked: a closed sheet opens. */
export function sheetAfterTabPick(height: SheetHeight): SheetHeight {
  return height === "collapsed" ? "half" : height;
}

/** Limits a dragged height to the range the sheet can take. */
export function clampSheetPixels(pixels: number, viewport: number): number {
  return Math.min(sheetPixels("tall", viewport), Math.max(SHEET_STRIP_PX, pixels));
}

/** The tab the arrow, Home and End keys move to, or null for any other key. */
export function tabForKey<T extends string>(
  key: string,
  ids: readonly T[],
  current: T,
): T | null {
  const index = ids.indexOf(current);
  if (index < 0 || ids.length === 0) return null;
  switch (key) {
    case "ArrowRight":
    case "ArrowDown":
      return ids[(index + 1) % ids.length];
    case "ArrowLeft":
    case "ArrowUp":
      return ids[(index - 1 + ids.length) % ids.length];
    case "Home":
      return ids[0];
    case "End":
      return ids[ids.length - 1];
    default:
      return null;
  }
}
