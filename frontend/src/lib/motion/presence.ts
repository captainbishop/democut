export interface PresenceEntry<T> {
  key: string;
  item: T;
  /** True once the item has left the list and is playing its exit. */
  leaving: boolean;
}

/**
 * Merge the items being drawn with the list as it is now. Items that are
 * gone stay where they were, marked as leaving, so they can animate out.
 * An item that comes back while leaving is kept and stops leaving.
 */
export function mergeLeaving<T>(
  drawn: ReadonlyArray<PresenceEntry<T>>,
  next: readonly T[],
  keyOf: (item: T) => string,
): Array<PresenceEntry<T>> {
  const nextKeys = new Set(next.map(keyOf));
  const merged: Array<PresenceEntry<T>> = next.map((item) => ({
    key: keyOf(item),
    item,
    leaving: false,
  }));
  drawn.forEach((entry, index) => {
    if (nextKeys.has(entry.key)) return;
    // Put it back after the nearest earlier neighbour that is still drawn.
    let at = 0;
    for (let i = index - 1; i >= 0; i -= 1) {
      const found = merged.findIndex((item) => item.key === drawn[i].key);
      if (found !== -1) {
        at = found + 1;
        break;
      }
    }
    merged.splice(at, 0, { ...entry, leaving: true });
  });
  return merged;
}

/** Drop the entries whose exit has finished. */
export function dropLeft<T>(
  drawn: ReadonlyArray<PresenceEntry<T>>,
  finishedKeys: ReadonlySet<string>,
): Array<PresenceEntry<T>> {
  return drawn.filter((entry) => !(entry.leaving && finishedKeys.has(entry.key)));
}
