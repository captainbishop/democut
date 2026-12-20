import { prefersReducedMotion } from "./motion/env";
import { useCallback, useEffect, useRef, useState } from "react";

export type Theme = "dark" | "light";

const STORAGE_KEY = "democut-theme";
const THEME_COLORS: Record<Theme, string> = {
  dark: "#0a0a0a",
  light: "#fafafa",
};

export function readStoredTheme(): Theme {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "light"
      ? "light"
      : "dark";
  } catch {
    return "dark";
  }
}

export function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  root.classList.toggle("light", theme === "light");
  root.classList.toggle("dark", theme === "dark");
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", THEME_COLORS[theme]);
}

let wipeOrigin: { x: number; y: number } | null = null;

/** Where on the screen the next theme switch opens from: the control that was pressed. */
export function setThemeWipeOrigin(x: number, y: number): void {
  wipeOrigin = { x, y };
}

type ViewTransitionDocument = Document & {
  startViewTransition?: (update: () => void) => { finished: Promise<void> };
};

/**
 * Switch the theme on screen. Where the browser can, the new theme opens
 * as a circle growing from the control that was pressed. Elsewhere the
 * colors fade across. With reduced motion it switches at once.
 */
export function switchThemeOnScreen(theme: Theme): void {
  const root = document.documentElement;
  const reduced = prefersReducedMotion();
  const doc = document as ViewTransitionDocument;
  const origin = wipeOrigin ??
    (() => {
      const toggle = document.querySelector("[data-theme-toggle]")?.getBoundingClientRect();
      return toggle && toggle.width > 0
        ? { x: toggle.left + toggle.width / 2, y: toggle.top + toggle.height / 2 }
        : { x: window.innerWidth / 2, y: 0 };
    })();
  wipeOrigin = null;
  if (reduced) {
    // No fade either: the colors change in one step.
    root.setAttribute("data-theme-wipe", "");
    applyTheme(theme);
    window.setTimeout(() => root.removeAttribute("data-theme-wipe"), 60);
    return;
  }
  if (typeof doc.startViewTransition === "function") {
    const radius = Math.hypot(
      Math.max(origin.x, window.innerWidth - origin.x),
      Math.max(origin.y, window.innerHeight - origin.y),
    );
    root.style.setProperty("--wipe-x", `${origin.x}px`);
    root.style.setProperty("--wipe-y", `${origin.y}px`);
    root.style.setProperty("--wipe-r", `${Math.ceil(radius)}px`);
    // Each element's own color fade is held, so the new theme is whole inside the circle.
    root.setAttribute("data-theme-wipe", "");
    const transition = doc.startViewTransition(() => applyTheme(theme));
    const done = () => root.removeAttribute("data-theme-wipe");
    transition.finished.then(done, done);
    return;
  }
  root.setAttribute("data-theme-fade", "");
  applyTheme(theme);
  window.setTimeout(() => root.removeAttribute("data-theme-fade"), 260);
}

/** App-wide light/dark preference, remembered per browser. */
export function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(() => readStoredTheme());
  const current = useRef(theme);
  current.current = theme;

  useEffect(() => {
    applyTheme(theme);
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // Storage can be unavailable (private mode); the toggle still works.
    }
  }, [theme]);

  const toggle = useCallback(() => {
    const next = current.current === "dark" ? "light" : "dark";
    // The screen changes inside the transition. The state follows.
    switchThemeOnScreen(next);
    setTheme(next);
  }, []);

  return [theme, toggle];
}
