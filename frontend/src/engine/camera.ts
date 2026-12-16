import type { VideoStyle, ZoomKeyframe } from "../types/edl";

export interface CameraState {
  centerX: number;
  centerY: number;
  scale: number;
}

const NEUTRAL_CAMERA: CameraState = { centerX: 0.5, centerY: 0.5, scale: 1.0 };

function smoothstep(u: number): number {
  const clamped = Math.max(0, Math.min(1, u));
  return clamped * clamped * (3 - 2 * clamped);
}

/**
 * Deterministically evaluate (centerX, centerY, scale) at timestamp `t`.
 * Mirrors backend/app/services/autozoom.py::evaluate_camera 1:1.
 */
export function evaluateCamera(t: number, keyframes: ZoomKeyframe[]): CameraState {
  let bestWeight = 0;
  let bestKeyframe: ZoomKeyframe | null = null;

  for (const keyframe of keyframes) {
    if (!keyframe.enabled) continue;

    const easeIn = Math.max(0, Number(keyframe.easeIn));
    const easeOut = Math.max(0, Number(keyframe.easeOut));
    const activeStart = keyframe.start - easeIn;
    const activeEnd = keyframe.end + easeOut;
    if (t < activeStart || t > activeEnd) continue;

    let weight: number;
    if (t < keyframe.start) {
      weight = easeIn > 0 ? smoothstep((t - activeStart) / easeIn) : 1.0;
    } else if (t <= keyframe.end) {
      weight = 1.0;
    } else {
      weight = easeOut > 0 ? 1.0 - smoothstep((t - keyframe.end) / easeOut) : 0.0;
    }

    if (bestKeyframe === null || weight > bestWeight) {
      bestWeight = weight;
      bestKeyframe = keyframe;
    }
  }

  if (bestKeyframe === null) {
    return { ...NEUTRAL_CAMERA };
  }

  const weight = bestWeight;
  const scale = 1.0 + (bestKeyframe.scale - 1.0) * weight;
  let centerX = 0.5 + (bestKeyframe.targetX - 0.5) * weight;
  let centerY = 0.5 + (bestKeyframe.targetY - 0.5) * weight;

  const half = 0.5 / Math.max(scale, 1.0);
  centerX = Math.max(half, Math.min(1.0 - half, centerX));
  centerY = Math.max(half, Math.min(1.0 - half, centerY));
  return { centerX, centerY, scale };
}

export const BACKDROP_GRADIENTS: Record<VideoStyle["backdrop"], string> = {
  "midnight-indigo":
    "radial-gradient(130% 130% at 18% 8%, #3730a3 0%, #1e1b4b 40%, #09090f 100%)",
  "ember-slate":
    "radial-gradient(130% 130% at 82% 12%, #c2410c 0%, #3b2320 42%, #0b0d12 100%)",
  "emerald-dusk":
    "radial-gradient(130% 130% at 20% 85%, #059669 0%, #134e4a 38%, #141126 100%)",
  "clean-dark":
    "linear-gradient(160deg, #27272a 0%, #18181b 45%, #09090b 100%)",
};
