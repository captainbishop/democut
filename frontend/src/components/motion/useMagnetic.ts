import { useEffect, type RefObject } from "react";
import { hasFinePointer, prefersReducedMotion } from "../../lib/motion/env";
import { CALM_SPRING, springAtRest, stepSpring, type SpringState } from "../../lib/motion/spring";

/** How far outside the button the pull begins, and how far it can move, in pixels. */
const REACH = 36;
const MAX_SHIFT = 5;
const PULL = 0.22;

/**
 * Ease a primary button a few pixels toward a mouse that comes near it.
 * Give the button the `magnetic` class, and its text `magnetic-label` to
 * have the label trail a little. Off for touch and for reduced motion.
 */
export default function useMagnetic(
  ref: RefObject<HTMLElement | null>,
  enabled = true,
): void {
  useEffect(() => {
    const el = ref.current;
    if (!el || !enabled || !hasFinePointer() || prefersReducedMotion()) return;
    let x: SpringState = { value: 0, velocity: 0 };
    let y: SpringState = { value: 0, velocity: 0 };
    let targetX = 0;
    let targetY = 0;
    let frame: number | null = null;
    let last = 0;

    const write = () => {
      el.style.setProperty("--mx", `${x.value.toFixed(2)}px`);
      el.style.setProperty("--my", `${y.value.toFixed(2)}px`);
    };

    const tick = (now: number) => {
      const dt = last ? (now - last) / 1000 : 1 / 60;
      last = now;
      x = stepSpring(x, targetX, CALM_SPRING, dt);
      y = stepSpring(y, targetY, CALM_SPRING, dt);
      write();
      if (springAtRest(x, targetX, 0.05, 1) && springAtRest(y, targetY, 0.05, 1)) {
        x = { value: targetX, velocity: 0 };
        y = { value: targetY, velocity: 0 };
        write();
        frame = null;
        last = 0;
        return;
      }
      frame = requestAnimationFrame(tick);
    };

    const aim = (nextX: number, nextY: number) => {
      if (nextX === targetX && nextY === targetY) return;
      targetX = nextX;
      targetY = nextY;
      if (frame === null) frame = requestAnimationFrame(tick);
    };

    const onMove = (event: PointerEvent) => {
      if (event.pointerType !== "mouse" || (el as HTMLButtonElement).disabled) {
        aim(0, 0);
        return;
      }
      const rect = el.getBoundingClientRect();
      // The button's resting box, without the shift it already has.
      const left = rect.left - x.value;
      const top = rect.top - y.value;
      const inside =
        event.clientX >= left - REACH &&
        event.clientX <= left + rect.width + REACH &&
        event.clientY >= top - REACH &&
        event.clientY <= top + rect.height + REACH;
      if (!inside) {
        aim(0, 0);
        return;
      }
      const dx = (event.clientX - (left + rect.width / 2)) * PULL;
      const dy = (event.clientY - (top + rect.height / 2)) * PULL;
      aim(
        Math.max(-MAX_SHIFT, Math.min(MAX_SHIFT, dx)),
        Math.max(-MAX_SHIFT, Math.min(MAX_SHIFT, dy)),
      );
    };
    const onLeave = () => aim(0, 0);

    window.addEventListener("pointermove", onMove, { passive: true });
    document.addEventListener("pointerleave", onLeave);
    window.addEventListener("blur", onLeave);
    return () => {
      window.removeEventListener("pointermove", onMove);
      document.removeEventListener("pointerleave", onLeave);
      window.removeEventListener("blur", onLeave);
      if (frame !== null) cancelAnimationFrame(frame);
      el.style.removeProperty("--mx");
      el.style.removeProperty("--my");
    };
  }, [ref, enabled]);
}
