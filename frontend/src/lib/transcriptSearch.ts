interface SearchableWord {
  id: string;
  text: string;
  start: number;
}

/** Ids of the words that contain the query, in the order given. Case is ignored. */
export function matchingWordIds(words: readonly SearchableWord[], query: string): string[] {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  return words
    .filter((word) => word.text.toLowerCase().includes(needle))
    .map((word) => word.id);
}

/** The next (1) or previous (-1) match, going round at the ends. -1 when there are none. */
export function stepMatch(current: number, count: number, direction: 1 | -1): number {
  if (count <= 0) return -1;
  if (current < 0) return direction === 1 ? 0 : count - 1;
  return (current + direction + count) % count;
}

/** The first match at or after `time`, or the first of all when none follows. */
export function firstMatchFrom(
  words: readonly SearchableWord[],
  matchIds: readonly string[],
  time: number,
): number {
  if (matchIds.length === 0) return -1;
  const startOf = new Map(words.map((word) => [word.id, word.start]));
  const index = matchIds.findIndex((id) => (startOf.get(id) ?? 0) >= time - 0.01);
  return index === -1 ? 0 : index;
}

/** "3 of 12", "No matches", or nothing while the field is empty. */
export function matchCountLabel(query: string, current: number, count: number): string {
  if (!query.trim()) return "";
  if (count === 0) return "No matches";
  return current >= 0 ? `${current + 1} of ${count}` : `${count}`;
}
