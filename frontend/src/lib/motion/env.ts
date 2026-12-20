import { useEffect, useState } from "react";

function matches(query: string): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia(query).matches
  );
}

const MOTION_KEY = "democut-motion";
const MOTION_EVENT = "democut:motion";

/** True when the user asked for animations even though the device reduces them. */
export function motionForced(): boolean {
  try {
    return window.localStorage.getItem(MOTION_KEY) === "full";
  } catch {
    return false;
  }
}

function markMotion(): void {
  if (typeof document === "undefined") return;
  if (motionForced()) document.documentElement.setAttribute("data-motion", "full");
  else document.documentElement.removeAttribute("data-motion");
}

/** Play animations regardless of the device setting, or go back to following it. */
export function setMotionForced(forced: boolean): void {
  try {
    if (forced) window.localStorage.setItem(MOTION_KEY, "full");
    else window.localStorage.removeItem(MOTION_KEY);
  } catch {
    // Storage can be unavailable (private mode); the choice lasts for this page.
  }
  markMotion();
  window.dispatchEvent(new Event(MOTION_EVENT));
}

if (typeof window !== "undefined") markMotion();

export function prefersReducedMotion(): boolean {
  return matches("(prefers-reduced-motion: reduce)") && !motionForced();
}

/** True when the main pointer is a mouse or trackpad that can hover. */
export function hasFinePointer(): boolean {
  return matches("(hover: hover) and (pointer: fine)");
}

export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(prefersReducedMotion);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(query.matches && !motionForced());
    update();
    query.addEventListener("change", update);
    window.addEventListener(MOTION_EVENT, update);
    return () => {
      query.removeEventListener("change", update);
      window.removeEventListener(MOTION_EVENT, update);
    };
  }, []);
  return reduced;
}
