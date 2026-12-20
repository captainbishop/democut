import { parseWalkthroughLength, type WalkthroughLength } from "./format";
import type { WalkthroughFormat } from "../types/edl";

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

const STYLE_KEY = "democut.walkthroughStyle";
const VOICE_KEY = "democut.walkthroughVoiceOver";

/** A film has no voice-over unless asked for; a tour is narrated. */
export function voiceOverDefault(style: WalkthroughFormat): boolean {
  return style === "tour";
}

export function parseWalkthroughStyle(value: unknown): WalkthroughFormat {
  return value === "tour" ? "tour" : "film";
}

/** Last walkthrough style picked in this browser, or Film. */
export function readStoredWalkthroughStyle(): WalkthroughFormat {
  try {
    return parseWalkthroughStyle(window.localStorage.getItem(STYLE_KEY));
  } catch {
    return "film";
  }
}

/** The voice-over choice last made for this style, or the style's default. */
export function readStoredVoiceOver(style: WalkthroughFormat): boolean {
  try {
    const stored = window.localStorage.getItem(`${VOICE_KEY}.${style}`);
    if (stored === "1") return true;
    if (stored === "0") return false;
  } catch {
    // Fall through to the default.
  }
  return voiceOverDefault(style);
}

export function storeWalkthroughStyle(style: WalkthroughFormat): void {
  try {
    window.localStorage.setItem(STYLE_KEY, style);
  } catch {
    // Storage can be unavailable (private mode); the choice still applies now.
  }
}

export function storeVoiceOver(style: WalkthroughFormat, on: boolean): void {
  try {
    window.localStorage.setItem(`${VOICE_KEY}.${style}`, on ? "1" : "0");
  } catch {
    // Storage can be unavailable (private mode); the choice still applies now.
  }
}
