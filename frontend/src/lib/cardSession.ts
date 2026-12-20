import { useSyncExternalStore } from "react";

/**
 * Which title card is selected, shared by the timeline and the Cards section,
 * and a way to read the playhead without a render on every frame.
 */
let selectedId: string | null = null;
let readPlayhead: () => number = () => 0;
const listeners = new Set<() => void>();

export function selectCard(id: string | null): void {
  if (id === selectedId) return;
  selectedId = id;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useSelectedCard(): string | null {
  return useSyncExternalStore(subscribe, () => selectedId);
}

/** The preview registers how to read the video's current time. */
export function setPlayheadReader(reader: () => number): void {
  readPlayhead = reader;
}

export function playheadTime(): number {
  const time = readPlayhead();
  return Number.isFinite(time) ? Math.max(0, time) : 0;
}
