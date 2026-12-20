import {
  DEFAULT_SHADOW_STRENGTH,
  type CaptionFont,
  type CaptionPreset,
  type CaptionStyle,
  type VideoStyle,
} from "../types/edl";
import type { BackdropId } from "./backdrops";
import TABLE from "./themes.json";

/** The style values a theme sets. */
export interface ThemeStyle {
  backdrop: BackdropId;
  backdropColor: string;
  backdropColor2: string;
  backdropAngle: number;
  padding: number;
  cornerRadius: number;
  shadow: boolean;
  shadowStrength: number;
  accentColor: string | null;
  headingFont: CaptionFont;
}

/** The caption values a theme sets. */
export interface ThemeCaptions {
  preset: CaptionPreset;
  font: CaptionFont;
  textColor: string | null;
  accentColor: string | null;
  boxColor: string | null;
  boxOpacity: number | null;
}

export interface Theme {
  id: string;
  label: string;
  hint: string;
  style: ThemeStyle;
  captions: ThemeCaptions;
}

/** Shared with backend/app/services/themes.py (parity-tested). */
export const THEMES = TABLE.themes as Theme[];
export const THEME_SHADOW = TABLE.shadow;
/** The accent of chapter cards while the style has no accent of its own. */
export const DEFAULT_ACCENT = TABLE.defaultAccent;

const BY_ID = new Map(THEMES.map((theme) => [theme.id, theme]));

export function themeById(id: string | null | undefined): Theme | null {
  return BY_ID.get(id ?? "") ?? null;
}

/**
 * How dark the drop shadow is at a strength from 0 to 1.
 * Mirrors backend/app/services/themes.py::shadow_opacity.
 */
export function shadowOpacity(strength: number | undefined): number {
  const { defaultStrength, defaultOpacity, maxOpacity } = THEME_SHADOW;
  const value = Math.min(1, Math.max(0, strength ?? defaultStrength));
  if (value <= defaultStrength) return defaultOpacity * (value / defaultStrength);
  const over = (value - defaultStrength) / (1 - defaultStrength);
  return defaultOpacity + (maxOpacity - defaultOpacity) * over;
}

/**
 * CSS `box-shadow` for the recording in a frame `frameHeight` pixels tall.
 * The export draws the same shape: a copy of the window moved down by
 * `drop` and blurred by a Gaussian of standard deviation `blur`, both
 * shares of the frame height. A CSS blur radius is twice that deviation.
 */
export function shadowCss(
  style: Pick<VideoStyle, "shadow" | "shadowStrength">,
  frameHeight: number,
): string {
  const opacity = style.shadow ? shadowOpacity(style.shadowStrength) : 0;
  if (opacity <= 0) return "none";
  const drop = THEME_SHADOW.drop * frameHeight;
  const blur = 2 * THEME_SHADOW.blur * frameHeight;
  return `0 ${drop.toFixed(2)}px ${blur.toFixed(2)}px rgba(0, 0, 0, ${opacity.toFixed(3)})`;
}

/** The style with a theme's values copied in. Everything else is kept. */
export function applyTheme(style: VideoStyle, theme: Theme): VideoStyle {
  return {
    ...style,
    ...theme.style,
    captions: { ...style.captions, ...theme.captions },
    theme: theme.id,
  };
}

function sameValue(actual: unknown, expected: unknown): boolean {
  if (typeof expected === "number" && typeof actual === "number") {
    return Math.abs(actual - expected) < 1e-9;
  }
  return actual === expected;
}

const CAPTION_DEFAULTS: ThemeCaptions = {
  preset: "pill",
  font: "default",
  textColor: null,
  accentColor: null,
  boxColor: null,
  boxOpacity: null,
};

const STYLE_DEFAULTS: Pick<ThemeStyle, "shadowStrength" | "accentColor" | "headingFont"> = {
  shadowStrength: DEFAULT_SHADOW_STRENGTH,
  accentColor: null,
  headingFont: "default",
};

/**
 * True while the style still has every value the theme set.
 * Mirrors backend/app/services/themes.py::theme_matches.
 */
export function themeMatches(style: VideoStyle, theme: Theme): boolean {
  const styleValues = { ...STYLE_DEFAULTS, ...definedOnly(style) };
  const captionValues = { ...CAPTION_DEFAULTS, ...definedOnly(style.captions) };
  return (
    (Object.keys(theme.style) as Array<keyof ThemeStyle>).every((key) =>
      sameValue(styleValues[key], theme.style[key]),
    ) &&
    (Object.keys(theme.captions) as Array<keyof ThemeCaptions>).every((key) =>
      sameValue(captionValues[key], theme.captions[key]),
    )
  );
}

/** A copy without the keys that are undefined, so defaults can fill them. */
function definedOnly<T extends object>(value: T): T {
  return Object.fromEntries(
    Object.entries(value).filter(([, entry]) => entry !== undefined),
  ) as T;
}

export type ThemeState = "applied" | "modified" | "none";

/** Whether a theme is `applied` as it came, was `modified` since, or not chosen. */
export function themeState(style: VideoStyle, theme: Theme): ThemeState {
  if (style.theme !== theme.id) return "none";
  return themeMatches(style, theme) ? "applied" : "modified";
}

/** A style to draw a theme's thumbnail with, on top of neutral defaults. */
export function themePreviewStyle(theme: Theme): VideoStyle {
  const captions: CaptionStyle = {
    enabled: true,
    position: "bottom",
    highlightActiveWord: true,
    size: "medium",
    ...theme.captions,
  };
  return {
    aspectRatio: "16:9",
    backdropImage: null,
    backdropBlur: 0,
    targetDurationSec: 120,
    silenceMode: "cut",
    silenceSpeed: 2.5,
    silenceThreshold: 0.6,
    ...theme.style,
    captions,
    theme: theme.id,
  };
}
