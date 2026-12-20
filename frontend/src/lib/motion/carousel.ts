export interface DepthPose {
  /** Sideways shift, in card widths. */
  shift: number;
  scale: number;
  opacity: number;
  /** Turn toward the centre, in degrees. */
  turn: number;
  /** Stacking order: the centre card is on top. */
  layer: number;
  visible: boolean;
}

/** How far apart neighbouring cards sit, in card widths. */
export const CARD_SPREAD = 0.62;
const MAX_VISIBLE_OFFSET = 2.6;

/** How a card is drawn `offset` places from the centre. Fractions are mid-drag. */
export function depthPose(offset: number): DepthPose {
  const distance = Math.abs(offset);
  const near = Math.min(distance, 1);
  const far = Math.max(0, Math.min(distance - 1, 1.6));
  return {
    shift: distance === 0 ? 0 : Math.sign(offset) * (near * CARD_SPREAD + far * CARD_SPREAD * 0.62),
    scale: 1 - near * 0.2 - far * 0.12,
    opacity: Math.max(0, 1 - near * 0.42 - far * 0.36),
    turn: distance === 0 ? 0 : -Math.sign(offset) * Math.min(distance, 1) * 9,
    layer: 100 - Math.round(distance * 10),
    visible: distance <= MAX_VISIBLE_OFFSET,
  };
}

export function clampIndex(index: number, count: number): number {
  return Math.max(0, Math.min(Math.max(0, count - 1), index));
}

/** The card a released drag lands on. `velocity` is in cards per second. */
export function landingIndex(position: number, velocity: number, count: number): number {
  return clampIndex(Math.round(position + velocity * 0.18), count);
}
