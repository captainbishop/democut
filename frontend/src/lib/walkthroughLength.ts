import { parseWalkthroughLength, type WalkthroughLength } from "./format";

const STORAGE_KEY = "democut.walkthroughLength";

/** Last walkthrough length picked in this browser, or the default. */
export function readStoredWalkthroughLength(): WalkthroughLength {
  try {
    return parseWalkthroughLength(window.localStorage.getItem(STORAGE_KEY));
  } catch {
    return parseWalkthroughLength(null);
  }
}

export function storeWalkthroughLength(length: WalkthroughLength): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, String(length));
  } catch {
    // Storage can be unavailable (private mode); the choice still applies now.
  }
}
