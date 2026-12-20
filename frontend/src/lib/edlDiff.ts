import { DEFAULT_SHADOW_STRENGTH, type ProjectEDL, type VideoStyle } from "../types/edl";
import type { Theme, ThemeCaptions, ThemeStyle } from "../engine/themes";

export type DiffRegionKind = "cut" | "restored" | "zoom" | "chapter";

export interface DiffRegion {
  start: number;
  end: number;
  kind: DiffRegionKind;
}

export interface EdlDiff {
  /** Keys of the inspector controls whose value changed, such as "aspectRatio". */
  controls: string[];
  /** Ids of the inspector tabs that hold a changed control. */
  tabs: string[];
  /** Stretches of the timeline that changed. */
  regions: DiffRegion[];
  /** Words whose text or cut state changed. */
  wordIds: string[];
}

export const EMPTY_DIFF: EdlDiff = { controls: [], tabs: [], regions: [], wordIds: [] };

export function diffIsEmpty(diff: EdlDiff): boolean {
  return (
    diff.controls.length === 0 &&
    diff.tabs.length === 0 &&
    diff.regions.length === 0 &&
    diff.wordIds.length === 0
  );
}

/** Which inspector tab shows each control. */
export const CONTROL_TABS: Record<string, string> = {
  theme: "theme",
  accentColor: "theme",
  headingFont: "theme",
  look: "look",
  aspectRatio: "frame",
  backdrop: "frame",
  padding: "frame",
  cornerRadius: "frame",
  shadow: "frame",
  "captions.enabled": "captions",
  "captions.preset": "captions",
  "captions.position": "captions",
  "captions.style": "captions",
  cursor: "cursor",
  targetDurationSec: "pacing",
  silenceMode: "pacing",
  silenceThreshold: "pacing",
  zooms: "camera",
  chapters: "chapters",
};

function same(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (typeof a === "number" && typeof b === "number") return Math.abs(a - b) < 1e-9;
  if (a && b && typeof a === "object" && typeof b === "object") {
    return JSON.stringify(a) === JSON.stringify(b);
  }
  // A missing value and null both mean "the default".
  return (a ?? null) === (b ?? null);
}

function styleControls(before: VideoStyle, after: VideoStyle): string[] {
  const changed: string[] = [];
  const check = (key: string, fields: Array<keyof VideoStyle>) => {
    if (fields.some((field) => !same(before[field], after[field]))) changed.push(key);
  };
  check("theme", ["theme"]);
  check("accentColor", ["accentColor"]);
  check("headingFont", ["headingFont"]);
  check("look", ["look"]);
  check("aspectRatio", ["aspectRatio"]);
  check("backdrop", [
    "backdrop",
    "backdropColor",
    "backdropColor2",
    "backdropAngle",
    "backdropImage",
    "backdropBlur",
  ]);
  check("padding", ["padding"]);
  check("cornerRadius", ["cornerRadius"]);
  check("shadow", ["shadow", "shadowStrength"]);
  check("cursor", ["cursor"]);
  check("targetDurationSec", ["targetDurationSec"]);
  check("silenceMode", ["silenceMode", "silenceSpeed"]);
  check("silenceThreshold", ["silenceThreshold"]);

  const a = before.captions;
  const b = after.captions;
  if (!same(a.enabled, b.enabled)) changed.push("captions.enabled");
  if (!same(a.preset, b.preset)) changed.push("captions.preset");
  if (!same(a.position, b.position)) changed.push("captions.position");
  const { enabled: _e1, preset: _p1, position: _o1, ...restA } = a;
  const { enabled: _e2, preset: _p2, position: _o2, ...restB } = b;
  if (!same(restA, restB)) changed.push("captions.style");
  return changed;
}

interface Keyed {
  id: string;
}

function changedById<T extends Keyed>(
  before: readonly T[],
  after: readonly T[],
): { added: T[]; removed: T[]; changed: Array<{ before: T; after: T }> } {
  const old = new Map(before.map((item) => [item.id, item]));
  const now = new Map(after.map((item) => [item.id, item]));
  const result = {
    added: [] as T[],
    removed: [] as T[],
    changed: [] as Array<{ before: T; after: T }>,
  };
  for (const item of after) {
    const previous = old.get(item.id);
    if (!previous) result.added.push(item);
    else if (!same(previous, item)) result.changed.push({ before: previous, after: item });
  }
  for (const item of before) {
    if (!now.has(item.id)) result.removed.push(item);
  }
  return result;
}

/** What an edit changed, in the terms the Studio can point at. */
export function diffEdl(before: ProjectEDL, after: ProjectEDL): EdlDiff {
  const controls = styleControls(before.style, after.style);
  const regions: DiffRegion[] = [];

  const active = (cut: ProjectEDL["cuts"][number]) => cut.enabled && cut.end > cut.start;
  const cuts = changedById(before.cuts, after.cuts);
  for (const cut of cuts.added) {
    if (active(cut)) regions.push({ start: cut.start, end: cut.end, kind: "cut" });
  }
  for (const cut of cuts.removed) {
    if (active(cut)) regions.push({ start: cut.start, end: cut.end, kind: "restored" });
  }
  for (const pair of cuts.changed) {
    if (!active(pair.before) && !active(pair.after)) continue;
    regions.push({
      start: Math.min(pair.before.start, pair.after.start),
      end: Math.max(pair.before.end, pair.after.end),
      kind: active(pair.after) ? "cut" : "restored",
    });
  }

  const zooms = changedById(before.zoomKeyframes, after.zoomKeyframes);
  for (const zoom of [...zooms.added, ...zooms.removed, ...zooms.changed.map((p) => p.after)]) {
    regions.push({ start: zoom.start, end: zoom.end, kind: "zoom" });
  }
  if (zooms.added.length + zooms.removed.length + zooms.changed.length > 0) {
    controls.push("zooms");
  }

  const chapters = changedById(before.chapters ?? [], after.chapters ?? []);
  for (const chapter of [
    ...chapters.added,
    ...chapters.removed,
    ...chapters.changed.map((p) => p.after),
  ]) {
    regions.push({
      start: chapter.time,
      end: chapter.time + chapter.durationSec,
      kind: "chapter",
    });
  }
  if (chapters.added.length + chapters.removed.length + chapters.changed.length > 0) {
    controls.push("chapters");
  }

  const oldWords = new Map(before.words.map((word) => [word.id, word]));
  const wordIds: string[] = [];
  for (const word of after.words) {
    const previous = oldWords.get(word.id);
    if (!previous || previous.text !== word.text || previous.cut !== word.cut) {
      wordIds.push(word.id);
    }
  }

  const tabs = [...new Set(controls.map((key) => CONTROL_TABS[key]).filter(Boolean))];
  regions.sort((a, b) => a.start - b.start);
  return { controls, tabs, regions, wordIds };
}

const STYLE_LABELS: Record<keyof ThemeStyle, string> = {
  backdrop: "Backdrop",
  backdropColor: "Backdrop",
  backdropColor2: "Backdrop",
  backdropAngle: "Backdrop",
  padding: "Padding",
  cornerRadius: "Corner radius",
  shadow: "Drop shadow",
  shadowStrength: "Drop shadow",
  accentColor: "Accent color",
  headingFont: "Heading font",
};

const CAPTION_LABELS: Record<keyof ThemeCaptions, string> = {
  preset: "Caption style",
  font: "Caption font",
  textColor: "Caption text color",
  accentColor: "Spoken word color",
  boxColor: "Caption box",
  boxOpacity: "Caption box",
};

// The values a style has while a field is absent, as in engine/themes.ts.
const STYLE_DEFAULTS = {
  shadowStrength: DEFAULT_SHADOW_STRENGTH,
  accentColor: null,
  headingFont: "default",
};
const CAPTION_DEFAULTS = {
  preset: "pill",
  font: "default",
  textColor: null,
  accentColor: null,
  boxColor: null,
  boxOpacity: null,
};

function defined<T extends object>(value: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(value).filter(([, entry]) => entry !== undefined),
  ) as Partial<T>;
}

function sameThemeValue(actual: unknown, expected: unknown): boolean {
  if (typeof expected === "number" && typeof actual === "number") {
    return Math.abs(actual - expected) < 1e-9;
  }
  return actual === expected;
}

/**
 * The names of the settings that no longer hold the value a theme gave
 * them, each named once. Empty while the theme is applied as it came.
 */
export function themeDifferences(style: VideoStyle, theme: Theme): string[] {
  const styleValues = { ...STYLE_DEFAULTS, ...defined(style) } as Record<string, unknown>;
  const captionValues = { ...CAPTION_DEFAULTS, ...defined(style.captions) } as Record<
    string,
    unknown
  >;
  const names: string[] = [];
  const add = (name: string) => {
    if (!names.includes(name)) names.push(name);
  };
  for (const key of Object.keys(theme.style) as Array<keyof ThemeStyle>) {
    if (!sameThemeValue(styleValues[key], theme.style[key])) add(STYLE_LABELS[key]);
  }
  for (const key of Object.keys(theme.captions) as Array<keyof ThemeCaptions>) {
    if (!sameThemeValue(captionValues[key], theme.captions[key])) add(CAPTION_LABELS[key]);
  }
  return names;
}
