export interface SpringConfig {
  stiffness: number;
  damping: number;
  mass?: number;
}

export interface SpringState {
  value: number;
  velocity: number;
}

/** Settles in about a quarter of a second with one small overshoot. */
export const SNAPPY_SPRING: SpringConfig = { stiffness: 380, damping: 30 };
/** Critically damped, for things that should arrive without a bounce. */
export const CALM_SPRING: SpringConfig = { stiffness: 260, damping: 32 };

const MAX_STEP = 1 / 120;

/**
 * Advance a damped spring by `dt` seconds toward `target`. Long frames are
 * split into short steps so a dropped frame cannot make the spring explode.
 */
export function stepSpring(
  state: SpringState,
  target: number,
  config: SpringConfig,
  dt: number,
): SpringState {
  const mass = config.mass ?? 1;
  let { value, velocity } = state;
  let remaining = Math.max(0, Math.min(dt, 0.1));
  while (remaining > 1e-6) {
    const step = Math.min(MAX_STEP, remaining);
    const force = -config.stiffness * (value - target) - config.damping * velocity;
    velocity += (force / mass) * step;
    value += velocity * step;
    remaining -= step;
  }
  return { value, velocity };
}

export function springAtRest(
  state: SpringState,
  target: number,
  distance = 0.5,
  speed = 5,
): boolean {
  return Math.abs(state.value - target) < distance && Math.abs(state.velocity) < speed;
}

/**
 * Resist a value dragged past `min` or `max`. Inside the range it is
 * returned as it is. Outside, each extra pixel of drag moves it less, and
 * it never travels further than `reach` past the limit.
 */
export function rubberBand(
  value: number,
  min: number,
  max: number,
  reach = 80,
  resistance = 0.55,
): number {
  if (value >= min && value <= max) return value;
  const limit = value < min ? min : max;
  const over = Math.abs(value - limit);
  const eased = (1 - 1 / ((over * resistance) / reach + 1)) * reach;
  return value < min ? limit - eased : limit + eased;
}

export interface MotionSample {
  /** Milliseconds. */
  t: number;
  x: number;
}

/** Speed in units per second over the last `windowMs` of samples. */
export function sampleVelocity(samples: readonly MotionSample[], windowMs = 100): number {
  if (samples.length < 2) return 0;
  const last = samples[samples.length - 1];
  let first = last;
  for (let i = samples.length - 2; i >= 0; i -= 1) {
    if (last.t - samples[i].t > windowMs) break;
    first = samples[i];
  }
  const elapsed = last.t - first.t;
  if (elapsed <= 0) return 0;
  return ((last.x - first.x) / elapsed) * 1000;
}

/** Where a released drag would coast to, given its speed in units per second. */
export function projectRelease(position: number, velocity: number, glide = 0.18): number {
  return position + velocity * glide;
}

/** The stop nearest to where a released drag would coast to. */
export function snapAfterRelease(
  position: number,
  velocity: number,
  stops: readonly number[],
): number {
  const landing = projectRelease(position, velocity);
  let best = stops[0] ?? position;
  for (const stop of stops) {
    if (Math.abs(stop - landing) < Math.abs(best - landing)) best = stop;
  }
  return best;
}

/** Degrees a dragged thing leans at a speed in pixels per second. */
export function tiltFromVelocity(velocity: number, maxDegrees = 7, perPixel = 0.012): number {
  const angle = velocity * perPixel;
  return Math.max(-maxDegrees, Math.min(maxDegrees, angle));
}
