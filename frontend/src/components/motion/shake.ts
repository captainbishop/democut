import { useCallback, useRef, type RefObject } from "react";

/** Shake an element once to say its input was refused. Reduced motion gets a flash of outline. */
export function shakeElement(el: HTMLElement | null): void {
  if (!el) return;
  el.removeAttribute("data-shake");
  void el.offsetWidth;
  el.setAttribute("data-shake", "");
  const done = () => {
    el.removeAttribute("data-shake");
    el.removeEventListener("animationend", done);
  };
  el.addEventListener("animationend", done);
}

export function useShake<T extends HTMLElement>(): [RefObject<T>, () => void] {
  const ref = useRef<T>(null);
  const shake = useCallback(() => shakeElement(ref.current), []);
  return [ref, shake];
}
