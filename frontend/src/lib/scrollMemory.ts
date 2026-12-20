const positions = new Map<string, number>();

export function rememberScroll(key: string, top: number): void {
  positions.set(key, Math.max(0, top));
}

export function recallScroll(key: string): number {
  return positions.get(key) ?? 0;
}

export function forgetScroll(prefix: string): void {
  for (const key of [...positions.keys()]) {
    if (key.startsWith(prefix)) positions.delete(key);
  }
}
