/**
 * Score how well `query` matches `text`: every letter of the query must
 * appear in order. Runs of letters and matches at the start of a word score
 * higher. Returns null when it does not match.
 */
export function fuzzyScore(query: string, text: string): number | null {
  const needle = query.trim().toLowerCase();
  if (!needle) return 0;
  const hay = text.toLowerCase();
  const direct = hay.indexOf(needle);
  if (direct !== -1) {
    const atWordStart = direct === 0 || /[\s/:·-]/.test(hay[direct - 1]);
    return 1000 - direct + (atWordStart ? 200 : 0) + (direct === 0 ? 100 : 0);
  }
  let score = 0;
  let from = 0;
  let previous = -2;
  for (const letter of needle) {
    if (letter === " ") continue;
    const at = hay.indexOf(letter, from);
    if (at === -1) return null;
    score += 10;
    if (at === previous + 1) score += 15;
    if (at === 0 || /[\s/:·-]/.test(hay[at - 1])) score += 20;
    score -= Math.min(8, at - from);
    previous = at;
    from = at + 1;
  }
  return score;
}

export interface Ranked<T> {
  item: T;
  score: number;
}

/**
 * The items that match, best first. Items that score the same keep the
 * order they came in. `textOf` may return several strings to match against.
 */
export function rankFuzzy<T>(
  items: readonly T[],
  query: string,
  textOf: (item: T) => string | string[],
): Array<Ranked<T>> {
  const ranked: Array<Ranked<T> & { index: number }> = [];
  items.forEach((item, index) => {
    const texts = textOf(item);
    let best: number | null = null;
    (Array.isArray(texts) ? texts : [texts]).forEach((text, order) => {
      const score = fuzzyScore(query, text);
      if (score === null) return;
      // Scattered letters only count in the title. Keywords must contain the query.
      if (order > 0 && score < 500) return;
      // The first string is the title. Keywords count for a little less.
      const weighed = score - order * 5;
      if (best === null || weighed > best) best = weighed;
    });
    if (best !== null) ranked.push({ item, score: best, index });
  });
  ranked.sort((a, b) => b.score - a.score || a.index - b.index);
  return ranked.map(({ item, score }) => ({ item, score }));
}

/** Put `id` first in a list of recent ids, without repeats, keeping at most `limit`. */
export function pushRecent(recent: readonly string[], id: string, limit = 5): string[] {
  return [id, ...recent.filter((item) => item !== id)].slice(0, limit);
}
