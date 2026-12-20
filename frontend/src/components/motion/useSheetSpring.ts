import { useCallback, useEffect, useRef } from "react";
import { prefersReducedMotion } from "../../lib/motion/env";
import {
  SNAPPY_SPRING,
  springAtRest,
  stepSpring,
  type SpringConfig,
  type SpringState,
} from "../../lib/motion/spring";

/**
 * Animate a number with a spring, one frame at a time. `run` starts from a
 * value and speed, calls `onFrame` with each new value and `onRest` once it
 * has settled. A new run, or `stop`, ends the one before.
 */
export default function useSheetSpring(config: SpringConfig = SNAPPY_SPRING) {
  const frame = useRef<number | null>(null);

  const stop = useCallback(() => {
    if (frame.current !== null) cancelAnimationFrame(frame.current);
    frame.current = null;
  }, []);

  useEffect(() => stop, [stop]);

  const run = useCallback(
    (
      from: number,
      to: number,
      velocity: number,
      onFrame: (value: number) => void,
      onRest: () => void,
    ) => {
      stop();
      if (prefersReducedMotion()) {
        onRest();
        return;
      }
      let state: SpringState = { value: from, velocity };
      let last = 0;
      const tick = (now: number) => {
        const dt = last ? (now - last) / 1000 : 1 / 60;
        last = now;
        state = stepSpring(state, to, config, dt);
        if (springAtRest(state, to)) {
          frame.current = null;
          onRest();
          return;
        }
        onFrame(state.value);
        frame.current = requestAnimationFrame(tick);
      };
      frame.current = requestAnimationFrame(tick);
    },
    [config, stop],
  );

  return { run, stop };
}
