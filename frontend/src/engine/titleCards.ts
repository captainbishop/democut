import TABLE from "./title-cards.json";
import { BACKDROP_PRESETS } from "./backdrops";
import { CAPTION_FONTS, relativeLuminance, type CaptionFontSpec } from "./captionStyles";
import { sourceToEditedTime, type PlaybackSpan } from "./playback";
import type { VideoStyle } from "../types/edl";

/**
 * Title cards: where they sit in time, how the type is laid out and how it
 * moves. The table is `title-cards.json` and the functions mirror
 * `backend/app/services/title_cards.py` (a parity test keeps them in sync),
 * so a card comes out the same in the preview and the export.
 */

export const TITLE_CARD_KINDS = ["title", "section", "end"] as const;
export const TITLE_CARD_ANIMATIONS = ["words", "rise", "fade", "type"] as const;
export const TITLE_CARD_GROUNDS = ["auto", "light", "dark", "blur"] as const;
export const TITLE_CARD_ALIGNS = ["center", "left"] as const;

export type TitleCardKind = (typeof TITLE_CARD_KINDS)[number];
export type TitleCardAnimation = (typeof TITLE_CARD_ANIMATIONS)[number];
export type TitleCardGround = (typeof TITLE_CARD_GROUNDS)[number];
export type TitleCardAlign = (typeof TITLE_CARD_ALIGNS)[number];

/** A title that fills the whole frame for a moment, anchored to source time. */
export interface TitleCard {
  id: string;
  start: number;
  /** Seconds, 1 to 10. */
  duration: number;
  /** Up to three lines. */
  lines: string[];
  kind: TitleCardKind;
  /** A short label drawn in a rounded chip after the last line. */
  chip: string | null;
  /** A product name, set larger than the lines. */
  wordmark: string | null;
  animation: TitleCardAnimation;
  ground: TitleCardGround;
  /** `#rrggbb`, or null for the project's accent color. */
  accent: string | null;
  align: TitleCardAlign;
  enabled: boolean;
}

export const TITLE_CARDS = TABLE;
export const TITLE_CARD_MIN_SEC = TABLE.minDuration;
export const TITLE_CARD_MAX_SEC = TABLE.maxDuration;

const round3 = (value: number): number => Math.round(value * 1000) / 1000;
const clamp01 = (value: number): number => Math.max(0, Math.min(1, value));
const HEX = /^#[0-9a-fA-F]{6}$/;

function shortText(value: unknown, limit: number): string | null {
  if (typeof value !== "string") return null;
  return value.split(/\s+/).filter(Boolean).join(" ").slice(0, limit).trim() || null;
}

function oneOf<T extends string>(value: unknown, known: readonly T[], fallback: T): T {
  return known.includes(value as T) ? (value as T) : fallback;
}

/** Up to three clean lines from typed text or a saved list. */
export function cleanCardLines(value: unknown): string[] {
  const raw = typeof value === "string" ? value.split(/\r?\n/) : value;
  if (!Array.isArray(raw)) return [];
  return raw
    .map((line) => shortText(line, TABLE.maxLineChars))
    .filter((line): line is string => line !== null)
    .slice(0, TABLE.maxLines);
}

export function cleanCardDuration(value: unknown): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return TABLE.kinds.title.duration;
  return Math.min(TABLE.maxDuration, Math.max(TABLE.minDuration, value));
}

/**
 * The cards of a loaded project, with missing fields filled in and values
 * this version does not know replaced by their defaults.
 */
export function normalizeTitleCards(cards: unknown): TitleCard[] {
  if (!Array.isArray(cards)) return [];
  const out: TitleCard[] = [];
  for (const item of cards) {
    if (typeof item !== "object" || item === null) continue;
    const raw = item as Partial<Record<keyof TitleCard, unknown>>;
    if (typeof raw.id !== "string" || raw.id === "") continue;
    out.push({
      id: raw.id,
      start:
        typeof raw.start === "number" && Number.isFinite(raw.start)
          ? Math.max(0, raw.start)
          : 0,
      duration: cleanCardDuration(raw.duration),
      lines: cleanCardLines(raw.lines),
      kind: oneOf(raw.kind, TITLE_CARD_KINDS, "title"),
      chip: shortText(raw.chip, TABLE.maxChipChars),
      wordmark: shortText(raw.wordmark, TABLE.maxWordmarkChars),
      animation: oneOf(raw.animation, TITLE_CARD_ANIMATIONS, "words"),
      ground: oneOf(raw.ground, TITLE_CARD_GROUNDS, "auto"),
      accent:
        typeof raw.accent === "string" && HEX.test(raw.accent)
          ? raw.accent.toLowerCase()
          : null,
      align: raw.align === "left" ? "left" : "center",
      enabled: raw.enabled !== false,
    });
  }
  return out;
}

/** Cubic ease out: fast at first, then settling. */
export function easeOut(value: number): number {
  const rest = 1 - clamp01(value);
  return 1 - rest * rest * rest;
}

export type Rgb = [number, number, number];

export function hexToRgb(hex: string): Rgb {
  const value = hex.replace("#", "");
  return [
    parseInt(value.slice(0, 2), 16),
    parseInt(value.slice(2, 4), 16),
    parseInt(value.slice(4, 6), 16),
  ];
}

/** Blend two colors, `share` 0 giving the first and 1 the second. */
export function mixRgb(first: Rgb, second: Rgb, share: number): Rgb {
  const amount = clamp01(share);
  return first.map((a, index) =>
    Math.floor(a + (second[index] - a) * amount + 0.5),
  ) as Rgb;
}

/* ------------------------------------------------------------------ */
/* Where a card sits in time                                           */
/* ------------------------------------------------------------------ */

/** A card placed on the edited timeline, where cuts take no time. */
export interface ResolvedCard {
  card: TitleCard;
  start: number;
  end: number;
  /** True when the card opens or closes the video, so that side does not fade. */
  opens: boolean;
  closes: boolean;
}

/**
 * Place the enabled cards on the edited timeline, in order. A card that a cut
 * leaves with almost no screen time is dropped, so it does not flash. A card
 * that runs into the next one ends where that starts.
 */
export function resolveCards(
  cards: TitleCard[] | undefined,
  spans: PlaybackSpan[],
  sourceDuration: number,
): ResolvedCard[] {
  const total = sourceToEditedTime(sourceDuration, spans);
  const placed: Array<[TitleCard, number, number]> = [];
  const ordered = (cards ?? [])
    .filter((card) => card.enabled && (card.lines.length > 0 || card.wordmark))
    .slice()
    .sort((a, b) => a.start - b.start);
  for (const card of ordered) {
    const start = sourceToEditedTime(card.start, spans);
    const end = sourceToEditedTime(
      Math.min(sourceDuration, card.start + card.duration),
      spans,
    );
    const previous = placed[placed.length - 1];
    if (previous && start < previous[2]) previous[2] = start;
    placed.push([card, start, end]);
  }
  return placed
    .filter(([, start, end]) => end - start >= TABLE.minVisibleSec)
    .map(([card, start, end]) => ({
      card,
      start,
      end,
      opens: start <= 1e-3,
      closes: end >= total - 1e-3,
    }));
}

/** The card on screen at an edited time, with the time since it started. */
export function cardAt(
  resolved: ResolvedCard[],
  editedT: number,
): { item: ResolvedCard; local: number } | null {
  for (const item of resolved) {
    if (
      (item.start <= editedT && editedT < item.end) ||
      (item.closes && editedT >= item.start)
    ) {
      return { item, local: editedT - item.start };
    }
  }
  return null;
}

/** The card on screen at a source time. */
export function cardAtSourceTime(
  resolved: ResolvedCard[],
  spans: PlaybackSpan[],
  sourceT: number,
): { item: ResolvedCard; local: number } | null {
  if (resolved.length === 0) return null;
  return cardAt(resolved, sourceToEditedTime(sourceT, spans));
}

/** How opaque the whole card is, 0 to 1. */
export function cardEnvelope(
  local: number,
  length: number,
  opens: boolean,
  closes: boolean,
): number {
  const rise = opens ? 1 : clamp01(local / TABLE.fadeSec);
  const fall = closes ? 1 : clamp01((length - local) / TABLE.fadeSec);
  return Math.min(rise, fall);
}

/** When the lines give way to the wordmark. The card's length with no wordmark. */
export function linesEnd(length: number, hasLines: boolean, hasWordmark: boolean): number {
  if (!hasWordmark) return length;
  if (!hasLines) return 0;
  return length * TABLE.wordmark.at;
}

/* ------------------------------------------------------------------ */
/* How the type moves                                                  */
/* ------------------------------------------------------------------ */

/** The delay between items, shortened so the reveal fits its share of the card. */
function stagger(
  base: number,
  leadIn: number,
  count: number,
  phase: number,
  budget: number,
): number {
  if (count <= 1) return 0;
  const room = Math.max(0, phase * budget - TABLE.leadSec - leadIn);
  return Math.min(base, room / (count - 1));
}

export interface TokenState {
  /** Opacity, 0 to 1. */
  alpha: number;
  /** How far below its resting place the token sits, in ems. */
  drop: number;
  /** 0 is the accent color and 1 the text color. */
  mix: number;
}

/**
 * One word at one moment. `phase` is how long the lines stay up. Typed cards
 * use `typedChars` instead.
 */
export function tokenState(
  animation: TitleCardAnimation,
  order: number,
  count: number,
  line: number,
  lineCount: number,
  local: number,
  phase: number,
): TokenState {
  const lead = TABLE.leadSec;
  if (animation === "words") {
    const spec = TABLE.words;
    const gap = stagger(spec.stagger, spec.in, count, phase, spec.budget);
    const since = local - lead - order * gap;
    const shown = easeOut(since / spec.in);
    const settled = easeOut((since - spec.in - spec.hold) / spec.settle);
    return { alpha: shown, drop: (1 - shown) * spec.distance, mix: settled };
  }
  if (animation === "rise") {
    const spec = TABLE.rise;
    const gap = stagger(spec.stagger, spec.in, lineCount, phase, spec.budget);
    const shown = easeOut((local - lead - line * gap) / spec.in);
    return { alpha: shown, drop: (1 - shown) * spec.distance, mix: 1 };
  }
  if (animation === "fade") {
    return { alpha: easeOut((local - lead) / TABLE.fade.in), drop: 0, mix: 1 };
  }
  return { alpha: 1, drop: 0, mix: 1 };
}

function typedRate(chars: number, phase: number): number {
  const room = Math.max(0.2, phase * TABLE.typed.budget - TABLE.leadSec);
  return Math.max(TABLE.typed.charsPerSec, chars / room);
}

/** How many characters a typed card has written out, as a fraction. */
export function typedChars(local: number, chars: number, phase: number): number {
  return Math.max(
    0,
    Math.min(chars, (local - TABLE.leadSec) * typedRate(chars, phase)),
  );
}

/** When a typed card finishes writing. */
export function typedDoneAt(chars: number, phase: number): number {
  return TABLE.leadSec + chars / typedRate(chars, phase);
}

/** The caret is solid while typing and blinks once the text is written. */
export function caretOn(local: number, chars: number, phase: number): boolean {
  const since = local - typedDoneAt(chars, phase);
  if (since <= 0) return local >= 0;
  const blink = TABLE.typed.caretBlink;
  return since % blink < blink / 2;
}

/** Opacity of the chip, which arrives as the last word of the card. */
export function chipState(
  animation: TitleCardAnimation,
  order: number,
  count: number,
  line: number,
  lineCount: number,
  chars: number,
  local: number,
  phase: number,
): number {
  if (animation === "type") {
    return easeOut((local - typedDoneAt(chars, phase)) / TABLE.chip.in);
  }
  return tokenState(animation, order, count, line, lineCount, local, phase).alpha;
}

/** Opacity the lines keep while they give way to the wordmark. */
export function linesExit(
  local: number,
  length: number,
  hasLines: boolean,
  hasWordmark: boolean,
): number {
  if (!(hasLines && hasWordmark)) return 1;
  const end = linesEnd(length, hasLines, hasWordmark);
  return clamp01((end - local) / TABLE.wordmark.cross);
}

/** The wordmark at one moment. */
export function wordmarkState(
  animation: TitleCardAnimation,
  local: number,
  length: number,
  hasLines: boolean,
): TokenState {
  const spec = TABLE.wordmark;
  const start = linesEnd(length, hasLines, true);
  const since = local - start - (hasLines ? 0 : TABLE.leadSec);
  const shown = easeOut(since / spec.in);
  const drop = animation === "fade" ? 0 : (1 - shown) * spec.distance;
  if (animation !== "words") return { alpha: shown, drop, mix: 1 };
  const settled = easeOut((since - spec.in - TABLE.words.hold) / TABLE.words.settle);
  return { alpha: shown, drop, mix: settled };
}

/* ------------------------------------------------------------------ */
/* How the type is laid out                                            */
/* ------------------------------------------------------------------ */

/** Width of a run of text at a font size, with no letter spacing. */
export type Measure = (text: string, size: number) => number;

export interface CardToken {
  text: string;
  x: number;
  width: number;
  baseline: number;
  row: number;
  source: number;
  /** Position among the card's words, for the stagger. */
  order: number;
  /** Characters typed before this token. */
  chars: number;
  chip: boolean;
}

export interface CardRow {
  x: number;
  width: number;
  baseline: number;
  source: number;
}

export interface CardChipBox {
  x: number;
  y: number;
  width: number;
  height: number;
  radius: number;
  size: number;
  textX: number;
  baseline: number;
}

export interface CardLayout {
  size: number;
  lineHeight: number;
  tracking: number;
  rows: CardRow[];
  tokens: CardToken[];
  chip: CardChipBox | null;
  count: number;
  chars: number;
}

export interface WordmarkLayout {
  text: string;
  size: number;
  tracking: number;
  x: number;
  width: number;
  baseline: number;
}

const codePoints = (text: string): number => Array.from(text).length;
const splitWords = (text: string): string[] => text.split(/\s+/).filter(Boolean);

/** Greedy line breaking. `leads` is the gap before each token mid-line. */
function wrap(widths: number[], leads: number[], limit: number): number[][] {
  const rows: number[][] = [];
  let row: number[] = [];
  let used = 0;
  widths.forEach((width, index) => {
    const extra = row.length === 0 ? width : leads[index] + width;
    if (row.length > 0 && used + extra > limit + 1e-6) {
      rows.push(row);
      row = [index];
      used = width;
    } else {
      row.push(index);
      used += extra;
    }
  });
  if (row.length > 0) rows.push(row);
  return rows;
}

function rowWidth(row: number[], widths: number[], leads: number[]): number {
  let total = 0;
  for (const index of row) total += widths[index];
  for (const index of row.slice(1)) total += leads[index];
  return total;
}

/** Break a line into as few rows as fit, then even the rows out. */
function balanced(widths: number[], leads: number[], limit: number): number[][] {
  const rows = wrap(widths, leads, limit);
  if (rows.length <= 1) return rows;
  let low = Math.max(...widths);
  let high = limit;
  for (let step = 0; step < 16; step += 1) {
    const middle = (low + high) / 2;
    if (wrap(widths, leads, middle).length <= rows.length) high = middle;
    else low = middle;
  }
  return wrap(widths, leads, high);
}

/** Width of a run with letter spacing between its characters. */
function spaced(text: string, size: number, tracking: number, measure: Measure): number {
  return measure(text, size) + tracking * size * Math.max(0, codePoints(text) - 1);
}

/**
 * Size, wrap and place a card's lines in a frame. Returns pixel positions:
 * each token's left edge and baseline, each row's extent, and the chip's box.
 */
export function layoutCard(
  lines: string[],
  chip: string | null,
  kind: TitleCardKind,
  align: TitleCardAlign,
  width: number,
  height: number,
  capHeight: number,
  measure: Measure,
): CardLayout {
  const spec = TABLE.type;
  const chipSpec = TABLE.chip;
  const short = Math.min(width, height);
  const base = (TABLE.kinds[kind] ?? TABLE.kinds.title).size * short;
  const least = spec.minSize * short;
  const limit = spec.maxWidth * width;
  const tallest = spec.maxHeight * height;
  const tracking = spec.tracking;
  let words = lines.map(splitWords).filter((row) => row.length > 0);
  const chipText = chip ? splitWords(chip).join(" ") : "";
  if (chipText && words.length === 0) words = [[]];

  function attempt(size: number, wraps: number, most = 99): CardLayout | null {
    const gap = measure(" ", size) + 2 * tracking * size;
    const chipSize = chipSpec.size * size;
    const rows: CardRow[] = [];
    const tokens: CardToken[] = [];
    let order = 0;
    let chars = 0;
    let fits = true;
    words.forEach((lineWords, source) => {
      const texts = [...lineWords];
      const widths = texts.map((text) => spaced(text, size, tracking, measure));
      const leads = texts.map(() => gap);
      const hasChip = chipText !== "" && source === words.length - 1;
      if (hasChip) {
        texts.push(chipText);
        widths.push(
          spaced(chipText, chipSize, tracking, measure) + 2 * chipSpec.padX * chipSize,
        );
        leads.push(chipSpec.gap * size);
      }
      if (Math.max(...widths) > limit + 1e-6) fits = false;
      const broken = balanced(widths, leads, limit);
      if (broken.length > wraps) fits = false;
      for (const row of broken) {
        let offset = 0;
        row.forEach((index, position) => {
          if (position > 0) offset += leads[index];
          const isChip = hasChip && index === texts.length - 1;
          tokens.push({
            text: texts[index],
            x: offset,
            width: widths[index],
            baseline: 0,
            row: rows.length,
            source,
            order,
            chars,
            chip: isChip,
          });
          order += 1;
          if (!isChip) chars += codePoints(texts[index]);
          offset += widths[index];
        });
        rows.push({ x: 0, width: rowWidth(row, widths, leads), baseline: 0, source });
      }
    });
    const lineHeight = spec.leading * size;
    const cap = capHeight * size;
    const block = cap + lineHeight * Math.max(0, rows.length - 1);
    if (block > tallest + 1e-6 || rows.length > most) fits = false;
    if (!fits && wraps < 99) return null;
    const top = (height - block) / 2 - spec.opticalLift * height;
    const left = (width - limit) / 2;
    rows.forEach((row, position) => {
      row.x = align === "left" ? left : (width - row.width) / 2;
      row.baseline = top + cap + position * lineHeight;
    });
    let chipBox: CardChipBox | null = null;
    for (const token of tokens) {
      const row = rows[token.row];
      token.x += row.x;
      token.baseline = row.baseline;
      if (token.chip) {
        const chipCap = capHeight * chipSize;
        const boxHeight = chipCap + 2 * chipSpec.padY * chipSize;
        const middle = row.baseline - cap / 2;
        chipBox = {
          x: token.x,
          y: middle - boxHeight / 2,
          width: token.width,
          height: boxHeight,
          radius: chipSpec.radius * boxHeight,
          size: chipSize,
          textX: token.x + chipSpec.padX * chipSize,
          baseline: middle + chipCap / 2,
        };
        token.baseline = chipBox.baseline;
      }
    }
    return {
      size,
      lineHeight,
      tracking,
      rows,
      tokens,
      chip: chipBox,
      count: order,
      chars,
    };
  }

  const wide = width > height;
  const wraps = wide ? spec.wrapsLandscape : spec.wrapsPortrait;
  const most = wide ? spec.rowsLandscape : spec.rowsPortrait;
  const keep = wide ? spec.keepSingleLandscape : spec.keepSinglePortrait;
  let size = base;
  // A line that nearly fits is set smaller before it is broken. A wide frame
  // has less height to spare, so it shrinks further first.
  while (size >= base * keep - 1e-9) {
    const found = attempt(size, 1);
    if (found) return found;
    size *= spec.shrink;
  }
  size = base;
  while (size > least) {
    const found = attempt(size, wraps, most);
    if (found) return found;
    size *= spec.shrink;
  }
  return attempt(least, 99)!;
}

/** Size and center a wordmark on one line. */
export function layoutWordmark(
  text: string,
  width: number,
  height: number,
  capHeight: number,
  measure: Measure,
): WordmarkLayout {
  const spec = TABLE.wordmark;
  const short = Math.min(width, height);
  let size = spec.size * short;
  const limit = TABLE.type.maxWidth * width;
  const clean = splitWords(text).join(" ");
  let run = spaced(clean, size, spec.tracking, measure);
  if (run > limit) {
    size *= limit / run;
    run = spaced(clean, size, spec.tracking, measure);
  }
  const cap = capHeight * size;
  return {
    text: clean,
    size,
    tracking: spec.tracking,
    x: (width - run) / 2,
    width: run,
    baseline: (height - cap) / 2 - TABLE.type.opticalLift * height + cap,
  };
}

/* ------------------------------------------------------------------ */
/* Colors and face                                                     */
/* ------------------------------------------------------------------ */

const PRESETS_BY_ID = new Map(BACKDROP_PRESETS.map((preset) => [preset.id, preset]));
const FONTS_BY_ID = new Map(CAPTION_FONTS.map((font) => [font.id as string, font]));

function backdropColors(style: VideoStyle): string[] {
  if (style.backdrop === "custom-color") return [style.backdropColor];
  if (style.backdrop === "custom-gradient") {
    return [style.backdropColor, style.backdropColor2];
  }
  if (style.backdrop === "custom-image") return [];
  const preset =
    PRESETS_BY_ID.get(style.backdrop) ?? PRESETS_BY_ID.get("midnight-indigo")!;
  if (preset.kind === "solid") return [preset.color ?? "#0a0a0a"];
  return (preset.stops ?? []).map(([, color]) => color);
}

/** Light or dark, whichever the project's backdrop is closer to. */
export function autoGround(style: VideoStyle): "light" | "dark" {
  const colors = backdropColors(style);
  if (colors.length === 0) return "dark";
  const brightness =
    colors.reduce((total, color) => total + relativeLuminance(color), 0) /
    colors.length;
  return brightness > TABLE.luminanceSplit ? "light" : "dark";
}

export function cardGround(
  card: Pick<TitleCard, "ground">,
  style: VideoStyle,
): "light" | "dark" | "blur" {
  return card.ground === "auto" ? autoGround(style) : card.ground;
}

/** Style fields other parts of the Studio add. Absent in older projects. */
type HeadingStyle = { accentColor?: unknown; headingFont?: unknown };

/** The project's accent color, or the default. */
export function projectAccent(style: VideoStyle): string {
  const value = (style as HeadingStyle).accentColor;
  return typeof value === "string" && HEX.test(value)
    ? value.toLowerCase()
    : TABLE.defaultAccent;
}

/** The card's accent, else the project's, else the default. */
export function cardAccent(card: Pick<TitleCard, "accent">, style: VideoStyle): string {
  return card.accent && HEX.test(card.accent)
    ? card.accent.toLowerCase()
    : projectAccent(style);
}

/** The table row of the project's heading font. */
export function headingFont(style: VideoStyle): CaptionFontSpec {
  const chosen = (style as HeadingStyle).headingFont;
  return (
    (typeof chosen === "string" ? FONTS_BY_ID.get(chosen) : undefined) ??
    FONTS_BY_ID.get(TABLE.defaultFont)!
  );
}

/** A card's words on one line, for lists and labels. */
export function cardText(card: TitleCard): string {
  const parts = [...card.lines];
  if (card.chip) parts.push(`[${card.chip}]`);
  if (card.wordmark) parts.push(card.wordmark);
  return parts.join(" / ");
}

/* ------------------------------------------------------------------ */
/* Edits                                                               */
/* ------------------------------------------------------------------ */

type WithCards = { cards?: TitleCard[]; source: { duration: number } };

const sorted = (cards: TitleCard[]): TitleCard[] =>
  cards.slice().sort((a, b) => a.start - b.start);

/**
 * The free stretch around `start` that a card may occupy: from the end of
 * the card before it to the start of the card after it. Null when `start`
 * falls inside another card.
 */
export function freeSlot(
  cards: TitleCard[],
  start: number,
  sourceDuration: number,
  ignoreId?: string,
): { from: number; to: number } | null {
  let from = 0;
  let to = sourceDuration;
  for (const card of cards) {
    if (card.id === ignoreId) continue;
    const end = card.start + card.duration;
    if (card.start <= start && start < end) return null;
    if (end <= start) from = Math.max(from, end);
    else to = Math.min(to, card.start);
  }
  return { from, to };
}

export interface CardPlacement {
  start: number;
  duration: number;
}

/**
 * Fit a card of the wanted length at or near `start` without overlapping
 * another card or running past the end. It moves to the nearest free stretch
 * first and gets shorter only when that stretch is short. Null when no free
 * stretch can hold the shortest card.
 */
export function placeCard(
  cards: TitleCard[],
  start: number,
  duration: number,
  sourceDuration: number,
  ignoreId?: string,
): CardPlacement | null {
  const least = TABLE.minDuration;
  const wanted = Math.min(TABLE.maxDuration, Math.max(least, duration));
  const others = sorted(cards.filter((card) => card.id !== ignoreId));
  const gaps: Array<[number, number]> = [];
  let cursor = 0;
  for (const card of others) {
    if (card.start - cursor >= least - 1e-6) gaps.push([cursor, card.start]);
    cursor = Math.max(cursor, card.start + card.duration);
  }
  if (sourceDuration - cursor >= least - 1e-6) gaps.push([cursor, sourceDuration]);
  let best: (CardPlacement & { shift: number; lost: number }) | null = null;
  for (const [from, to] of gaps) {
    const length = Math.min(wanted, to - from);
    const placed = Math.min(Math.max(start, from), to - length);
    const candidate = {
      start: placed,
      duration: length,
      shift: Math.abs(placed - start),
      lost: wanted - length,
    };
    if (
      best === null ||
      candidate.lost < best.lost - 1e-6 ||
      (Math.abs(candidate.lost - best.lost) <= 1e-6 && candidate.shift < best.shift)
    ) {
      best = candidate;
    }
  }
  if (best === null) return null;
  return { start: round3(best.start), duration: round3(best.duration) };
}

function nextCardId(cards: TitleCard[]): string {
  const used = new Set(cards.map((card) => card.id));
  let index = 0;
  while (used.has(`card_${index}`)) index += 1;
  return `card_${index}`;
}

const STARTER_LINES: Record<TitleCardKind, string[]> = {
  title: ["Your product name."],
  section: ["What happens next"],
  end: ["Ready to ship."],
};

/**
 * A new card with starter text: an intro at the start, a section at the
 * playhead or an end card at the end. Null when there is no room for it.
 */
export function starterCard(
  edl: WithCards,
  kind: TitleCardKind,
  playhead: number,
): TitleCard | null {
  const cards = edl.cards ?? [];
  const duration = TABLE.kinds[kind].duration;
  const total = edl.source.duration;
  const wanted =
    kind === "title" ? 0 : kind === "end" ? total - duration : playhead;
  const placement = placeCard(cards, Math.max(0, wanted), duration, total);
  if (!placement) return null;
  return {
    id: nextCardId(cards),
    start: placement.start,
    duration: placement.duration,
    lines: STARTER_LINES[kind],
    kind,
    chip: null,
    wordmark: null,
    animation: "words",
    ground: "auto",
    accent: null,
    align: "center",
    enabled: true,
  };
}

export function addTitleCard<T extends WithCards>(edl: T, card: TitleCard): T {
  return { ...edl, cards: sorted([...(edl.cards ?? []), card]) };
}

export function removeTitleCard<T extends WithCards>(edl: T, cardId: string): T {
  const cards = edl.cards ?? [];
  if (!cards.some((card) => card.id === cardId)) return edl;
  return { ...edl, cards: cards.filter((card) => card.id !== cardId) };
}

/**
 * Change a card's text or look. A new length is held to what fits before the
 * next card and the end of the video.
 */
export function updateTitleCard<T extends WithCards>(
  edl: T,
  cardId: string,
  patch: Partial<Omit<TitleCard, "id">>,
): T {
  const cards = edl.cards ?? [];
  const target = cards.find((card) => card.id === cardId);
  if (!target) return edl;
  const next: TitleCard = { ...target, ...patch };
  if (patch.duration !== undefined || patch.start !== undefined) {
    const slot = freeSlot(cards, next.start, edl.source.duration, cardId);
    const room = slot ? slot.to - next.start : next.duration;
    next.duration = round3(
      Math.max(TABLE.minDuration, Math.min(cleanCardDuration(next.duration), room)),
    );
  }
  return {
    ...edl,
    cards: cards.map((card) => (card.id === cardId ? next : card)),
  };
}

/**
 * Move a card, keeping its length. It stops at the cards on either side and
 * at the ends of the video. Pass `sort = false` while a drag is in progress.
 */
export function moveTitleCard<T extends WithCards>(
  edl: T,
  cardId: string,
  start: number,
  sort = true,
): T {
  const cards = edl.cards ?? [];
  const target = cards.find((card) => card.id === cardId);
  if (!target) return edl;
  const slot = freeSlot(cards, target.start, edl.source.duration, cardId) ?? {
    from: 0,
    to: edl.source.duration,
  };
  const latest = Math.max(slot.from, slot.to - target.duration);
  const next = round3(Math.min(latest, Math.max(slot.from, start)));
  if (next === target.start) return edl;
  const moved = cards.map((card) =>
    card.id === cardId ? { ...card, start: next } : card,
  );
  return { ...edl, cards: sort ? sorted(moved) : moved };
}

/**
 * Drag one edge of a card. The other edge stays put, the length stays within
 * 1 to 10 seconds, and the edge stops at the next card and the video's ends.
 */
export function resizeTitleCard<T extends WithCards>(
  edl: T,
  cardId: string,
  edge: "start" | "end",
  time: number,
): T {
  const cards = edl.cards ?? [];
  const target = cards.find((card) => card.id === cardId);
  if (!target) return edl;
  const slot = freeSlot(cards, target.start, edl.source.duration, cardId) ?? {
    from: 0,
    to: edl.source.duration,
  };
  const end = target.start + target.duration;
  let start = target.start;
  let duration = target.duration;
  if (edge === "start") {
    start = Math.min(
      end - TABLE.minDuration,
      Math.max(slot.from, end - TABLE.maxDuration, time),
    );
    duration = end - start;
  } else {
    const stop = Math.max(
      start + TABLE.minDuration,
      Math.min(slot.to, start + TABLE.maxDuration, time),
    );
    duration = stop - start;
  }
  start = round3(start);
  duration = round3(duration);
  if (start === target.start && duration === target.duration) return edl;
  return {
    ...edl,
    cards: cards.map((card) =>
      card.id === cardId ? { ...card, start, duration } : card,
    ),
  };
}
