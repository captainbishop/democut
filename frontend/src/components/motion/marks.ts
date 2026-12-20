import { useEffect, useRef, useState, type RefObject } from "react";
import { useEdlDiff, useStudioRequest } from "../../lib/studioBus";
import type { EdlDiff } from "../../lib/edlDiff";

/** How long a control stays marked after a receipt chip points at it. */
const POINTED_MS = 2400;

/**
 * Mark the inspector controls that the last text edit changed. Controls
 * carry `data-diff` with their key. A receipt chip can also point at one
 * control, which is scrolled into view and marked on its own.
 *
 * Returns the diff, for the dots on the tab strip.
 */
export function useInspectorMarks(
  panelRef: RefObject<HTMLElement | null>,
  activeTab: string,
  showTab: (tab: string) => void,
): EdlDiff {
  const diff = useEdlDiff();
  const [pointed, setPointed] = useState<{ control: string; seq: number } | null>(null);
  const seq = useRef(0);

  useStudioRequest("inspector-tab", ({ tab, control }) => {
    showTab(tab);
    if (control) {
      seq.current += 1;
      setPointed({ control, seq: seq.current });
    }
  });

  useEffect(() => {
    if (!pointed) return;
    const timer = window.setTimeout(() => setPointed(null), POINTED_MS);
    return () => window.clearTimeout(timer);
  }, [pointed]);

  useEffect(() => {
    const panel = panelRef.current;
    if (!panel) return;
    const keys = new Set(diff.controls);
    if (pointed) keys.add(pointed.control);
    let first: HTMLElement | null = null;
    panel.querySelectorAll<HTMLElement>("[data-diff]").forEach((el) => {
      const on = keys.has(el.dataset.diff ?? "");
      // Taking the mark off and on again restarts its pulse.
      el.removeAttribute("data-marked");
      if (!on) return;
      void el.offsetWidth;
      el.setAttribute("data-marked", "");
      if (!first && pointed && el.dataset.diff === pointed.control) first = el;
    });
    (first as HTMLElement | null)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [panelRef, diff, pointed, activeTab]);

  return diff;
}
