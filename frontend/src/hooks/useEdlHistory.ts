import { useCallback, useState } from "react";
import type { ProjectEDL } from "../types/edl";

export const MAX_HISTORY = 50;

interface EdlHistoryState {
  past: ProjectEDL[];
  present: ProjectEDL | null;
  future: ProjectEDL[];
}

/**
 * Undo/redo history for the project EDL.
 *
 * `commitEdl` pushes the previous state onto the past stack; `previewEdl`
 * mutates the present without touching history so live drags stay buttery
 * (one state update per pointer-move, no history churn); `commitSnapshot`
 * then collapses a finished drag into a single undo step.
 */
export default function useEdlHistory(maxHistory = MAX_HISTORY) {
  const [history, setHistory] = useState<EdlHistoryState>({
    past: [],
    present: null,
    future: [],
  });

  /** Replace the project and wipe history (new project, upload, sample load). */
  const resetHistory = useCallback((next: ProjectEDL | null) => {
    setHistory({ past: [], present: next, future: [] });
  }, []);

  const commitEdl = useCallback(
    (updater: ProjectEDL | ((prev: ProjectEDL) => ProjectEDL)) => {
      setHistory((h) => {
        if (!h.present) return h;
        const next =
          typeof updater === "function" ? updater(h.present) : updater;
        if (next === h.present) return h;
        return {
          past: [...h.past, h.present].slice(-maxHistory),
          present: next,
          future: [],
        };
      });
    },
    [maxHistory],
  );

  /** Update present in place (live slider/pill scrubbing) — no history entry. */
  const previewEdl = useCallback(
    (updater: (prev: ProjectEDL) => ProjectEDL) => {
      setHistory((h) => (h.present ? { ...h, present: updater(h.present) } : h));
    },
    [],
  );

  /** Push `beforeDrag` onto the past stack once and adopt `afterDrag`. */
  const commitSnapshot = useCallback(
    (beforeDrag: ProjectEDL, afterDrag: ProjectEDL) => {
      setHistory((h) => ({
        past: [...h.past, beforeDrag].slice(-maxHistory),
        present: afterDrag,
        future: [],
      }));
    },
    [maxHistory],
  );

  const undo = useCallback(() => {
    setHistory((h) => {
      if (h.past.length === 0 || !h.present) return h;
      return {
        past: h.past.slice(0, -1),
        present: h.past[h.past.length - 1],
        future: [h.present, ...h.future],
      };
    });
  }, []);

  const redo = useCallback(() => {
    setHistory((h) => {
      if (h.future.length === 0 || !h.present) return h;
      return {
        past: [...h.past, h.present].slice(-maxHistory),
        present: h.future[0],
        future: h.future.slice(1),
      };
    });
  }, [maxHistory]);

  return {
    edl: history.present,
    canUndo: history.past.length > 0,
    canRedo: history.future.length > 0,
    resetHistory,
    commitEdl,
    previewEdl,
    commitSnapshot,
    undo,
    redo,
  };
}
