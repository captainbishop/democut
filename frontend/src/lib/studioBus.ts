import { useEffect, useSyncExternalStore } from "react";
import { EMPTY_DIFF, diffEdl, diffIsEmpty, type EdlDiff } from "./edlDiff";
import type { ProjectEDL } from "../types/edl";

/*
 * Small shared state for things several Studio panels react to: what the
 * last text edit changed, which stretch of the timeline is in focus, and
 * requests to show an inspector tab or run a command.
 */

type Listener = () => void;

function createStore<T>(initial: T) {
  let value = initial;
  const listeners = new Set<Listener>();
  return {
    get: () => value,
    set(next: T) {
      if (next === value) return;
      value = next;
      listeners.forEach((listener) => listener());
    },
    subscribe(listener: Listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

/** How long the marks from an edit stay up. */
export const DIFF_SHOWN_MS = 2600;

const diffStore = createStore<EdlDiff>(EMPTY_DIFF);
let diffTimer: number | undefined;
let lastDiff: EdlDiff = EMPTY_DIFF;

function publishDiff(diff: EdlDiff): void {
  window.clearTimeout(diffTimer);
  // A fresh object each time, so marks that are still up pulse again.
  diffStore.set({ ...diff });
  diffTimer = window.setTimeout(() => diffStore.set(EMPTY_DIFF), DIFF_SHOWN_MS);
}

/** Show the marks of the last text edit once more. */
export function replayEdlDiff(): void {
  if (!diffIsEmpty(lastDiff)) publishDiff(lastDiff);
}

export function showEdlDiff(before: ProjectEDL, after: ProjectEDL): void {
  const diff = diffEdl(before, after);
  lastDiff = diff;
  if (diffIsEmpty(diff)) {
    window.clearTimeout(diffTimer);
    diffStore.set(EMPTY_DIFF);
    return;
  }
  publishDiff(diff);
}

export function clearEdlDiff(): void {
  window.clearTimeout(diffTimer);
  lastDiff = EMPTY_DIFF;
  diffStore.set(EMPTY_DIFF);
}

export function useEdlDiff(): EdlDiff {
  return useSyncExternalStore(diffStore.subscribe, diffStore.get, diffStore.get);
}

export interface FocusSpan {
  start: number;
  end: number;
  /** Where on the recording the eye should go, 0 to 1, when there is one. */
  point?: { x: number; y: number };
  /** A span that fades by itself after a moment, such as a picked zoom. */
  brief?: boolean;
}

const focusStore = createStore<FocusSpan | null>(null);
let focusTimer: number | undefined;

export function setStageFocus(span: FocusSpan | null): void {
  window.clearTimeout(focusTimer);
  focusStore.set(span);
  if (span?.brief) {
    focusTimer = window.setTimeout(() => focusStore.set(null), 2400);
  }
}

export function useStageFocus(): FocusSpan | null {
  return useSyncExternalStore(focusStore.subscribe, focusStore.get, focusStore.get);
}

const loadingStore = createStore<string | null>(null);

/**
 * Shows the Studio skeleton that covers the page while a project opens,
 * with a line saying what is happening. Null hides it.
 */
export function setStudioLoading(message: string | null): void {
  loadingStore.set(message);
}

export function useStudioLoading(): string | null {
  return useSyncExternalStore(loadingStore.subscribe, loadingStore.get, loadingStore.get);
}

export interface StudioRequests {
  "inspector-tab": { tab: string; control?: string };
  "run-command": { text: string };
  "focus-command": undefined;
  "open-projects": undefined;
  "open-palette": { anchor?: HTMLElement | null };
}

const PREFIX = "democut:";

export function requestStudio<K extends keyof StudioRequests>(
  name: K,
  ...detail: StudioRequests[K] extends undefined ? [] : [StudioRequests[K]]
): void {
  window.dispatchEvent(new CustomEvent(PREFIX + name, { detail: detail[0] }));
}

export function useStudioRequest<K extends keyof StudioRequests>(
  name: K,
  handler: (detail: StudioRequests[K]) => void,
): void {
  useEffect(() => {
    const listener = (event: Event) =>
      handler((event as CustomEvent<StudioRequests[K]>).detail);
    window.addEventListener(PREFIX + name, listener);
    return () => window.removeEventListener(PREFIX + name, listener);
  });
}
