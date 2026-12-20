import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";
import { prefersReducedMotion } from "../../lib/motion/env";
import { flipTransform, planFlip, type Box } from "../../lib/motion/flip";
import { recallScroll, rememberScroll } from "../../lib/scrollMemory";
import { sampleVelocity, tiltFromVelocity, type MotionSample } from "../../lib/motion/spring";

/**
 * Put a scrolling element back where it was the last time `key` was shown,
 * and remember where it is left. `ready` re-runs the restore once content
 * that loads late is in place.
 */
export function useScrollMemory(
  ref: RefObject<HTMLElement | null>,
  key: string | null,
  ready: unknown = true,
): void {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || key === null) return;
    el.scrollTop = recallScroll(key);
    const onScroll = () => rememberScroll(key, el.scrollTop);
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, [ref, key, ready]);
}

/**
 * Slide the keyed children of `ref` from where they were to where they are
 * whenever `trigger` changes. Children are marked with `data-flip-key`.
 */
export function useFlip(
  ref: RefObject<HTMLElement | null>,
  trigger: unknown,
  duration = 280,
): void {
  const boxes = useRef(new Map<string, Box>());
  const lastTrigger = useRef(trigger);

  useLayoutEffect(() => {
    const host = ref.current;
    if (!host) return;
    const elements = new Map<string, HTMLElement>();
    const now = new Map<string, Box>();
    host.querySelectorAll<HTMLElement>("[data-flip-key]").forEach((el) => {
      const key = el.dataset.flipKey ?? "";
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 && rect.height === 0) return;
      elements.set(key, el);
      now.set(key, { left: rect.left, top: rect.top, width: rect.width, height: rect.height });
    });
    if (lastTrigger.current !== trigger && !prefersReducedMotion()) {
      const plan = planFlip(boxes.current, now);
      for (const { key, delta } of plan.moved) {
        const el = elements.get(key);
        const box = now.get(key);
        if (!el || !box || typeof el.animate !== "function") continue;
        // An ancestor may be scaled. The move is given in the element's own pixels.
        const scale = el.offsetWidth > 0 ? box.width / el.offsetWidth : 1;
        el.animate(
          [
            {
              transformOrigin: "0 0",
              transform: flipTransform({
                ...delta,
                dx: delta.dx / (scale || 1),
                dy: delta.dy / (scale || 1),
              }),
            },
            { transformOrigin: "0 0", transform: "none" },
          ],
          { duration, easing: "cubic-bezier(0.23, 1, 0.32, 1)" },
        );
      }
      for (const key of plan.entered) {
        elements
          .get(key)
          ?.animate?.([{ opacity: 0 }, { opacity: 1 }], { duration: 200, easing: "ease" });
      }
    }
    lastTrigger.current = trigger;
    boxes.current = now;
  });
}

/** Mark an element as revealed the first time it scrolls into view. Pair with the `reveal` class. */
export function useReveal<T extends HTMLElement>(): RefObject<T> {
  const ref = useRef<T>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (typeof IntersectionObserver === "undefined") {
      el.setAttribute("data-revealed", "");
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          entry.target.setAttribute("data-revealed", "");
          observer.unobserve(entry.target);
        }
      },
      { threshold: 0.12 },
    );
    observer.observe(el);
    el.querySelectorAll(".reveal").forEach((child) => observer.observe(child));
    return () => observer.disconnect();
  }, []);
  return ref;
}

const tiltSamples = new WeakMap<HTMLElement, MotionSample[]>();

/** Lean a dragged element with its sideways speed. Call on each move with the pointer's x. */
export function tiltTrack(el: HTMLElement | null, x: number): void {
  if (!el || prefersReducedMotion()) return;
  const samples = tiltSamples.get(el) ?? [];
  samples.push({ t: performance.now(), x });
  if (samples.length > 8) samples.shift();
  tiltSamples.set(el, samples);
  el.classList.remove("tilt-settle");
  const current = Number.parseFloat(el.style.rotate || "0") || 0;
  const target = tiltFromVelocity(sampleVelocity(samples, 80));
  el.style.rotate = `${(current + (target - current) * 0.35).toFixed(2)}deg`;
}

/** Let a leaning element settle upright. */
export function tiltRelease(el: HTMLElement | null): void {
  if (!el) return;
  tiltSamples.delete(el);
  el.classList.add("tilt-settle");
  el.style.rotate = "0deg";
}
