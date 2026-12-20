export interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface FlipDelta {
  dx: number;
  dy: number;
  sx: number;
  sy: number;
}

/**
 * The transform that makes an element drawn at `last` look as if it were
 * still at `first`, with the top left corner as the origin.
 */
export function flipDelta(first: Box, last: Box): FlipDelta {
  return {
    dx: first.left - last.left,
    dy: first.top - last.top,
    sx: last.width > 0 ? first.width / last.width : 1,
    sy: last.height > 0 ? first.height / last.height : 1,
  };
}

/** True when the move is too small to see, so no animation is needed. */
export function flipIsStill(delta: FlipDelta, pixels = 0.5, scale = 0.005): boolean {
  return (
    Math.abs(delta.dx) < pixels &&
    Math.abs(delta.dy) < pixels &&
    Math.abs(delta.sx - 1) < scale &&
    Math.abs(delta.sy - 1) < scale
  );
}

export function flipTransform(delta: FlipDelta): string {
  const round = (value: number) => Math.round(value * 1000) / 1000;
  return `translate(${round(delta.dx)}px, ${round(delta.dy)}px) scale(${round(delta.sx)}, ${round(delta.sy)})`;
}

export interface FlipPlan {
  moved: Array<{ key: string; delta: FlipDelta }>;
  entered: string[];
  left: string[];
}

/** Sort keyed boxes measured before and after a change into what moved, came and went. */
export function planFlip(
  first: ReadonlyMap<string, Box>,
  last: ReadonlyMap<string, Box>,
): FlipPlan {
  const plan: FlipPlan = { moved: [], entered: [], left: [] };
  for (const [key, box] of last) {
    const before = first.get(key);
    if (!before) {
      plan.entered.push(key);
      continue;
    }
    const delta = flipDelta(before, box);
    if (!flipIsStill(delta)) plan.moved.push({ key, delta });
  }
  for (const key of first.keys()) {
    if (!last.has(key)) plan.left.push(key);
  }
  return plan;
}
