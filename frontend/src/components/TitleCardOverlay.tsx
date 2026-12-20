import { useEffect, useRef, useState, type RefObject } from "react";
import type { ProjectEDL } from "../types/edl";
import {
  captionFontFamily,
  useCaptionFontFaces,
  useFontLoads,
} from "../engine/captionFonts";
import type { PlaybackSpan } from "../engine/playback";
import {
  TITLE_CARDS,
  cardAccent,
  cardAtSourceTime,
  cardEnvelope,
  cardGround,
  caretOn,
  chipState,
  headingFont,
  hexToRgb,
  layoutCard,
  layoutWordmark,
  linesEnd,
  linesExit,
  mixRgb,
  tokenState,
  typedChars,
  wordmarkState,
  type CardLayout,
  type ResolvedCard,
  type Rgb,
  type TitleCard,
  type WordmarkLayout,
} from "../engine/titleCards";
import { setPlayheadReader } from "../lib/cardSession";

interface TitleCardOverlayProps {
  project: ProjectEDL;
  cards: ResolvedCard[];
  spans: PlaybackSpan[];
  videoRef: RefObject<HTMLVideoElement>;
  frameWidth: number;
  frameHeight: number;
  /** True in Original playback, which shows the recording with no edits. */
  hidden: boolean;
}

/** Text is measured at this size and scaled, as the export does. */
const MEASURE_SIZE = 1000;
/** Mirrors title_card_render.py::CARET_OVERSHOOT. */
const CARET_OVERSHOOT = 0.12;

interface Prepared {
  key: string;
  ground: "light" | "dark" | "blur";
  groundColor: string;
  text: Rgb;
  accent: Rgb;
  layout: CardLayout | null;
  /** Where each character of each token starts, from the token's left edge. */
  starts: number[][];
  wordmark: WordmarkLayout | null;
  wordmarkStarts: number[];
}

const css = (rgb: Rgb): string => `rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]})`;

function roundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  width: number,
  height: number,
  radius: number,
): void {
  const r = Math.max(0, Math.min(radius, width / 2, height / 2));
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + width, y, x + width, y + height, r);
  ctx.arcTo(x + width, y + height, x, y + height, r);
  ctx.arcTo(x, y + height, x, y, r);
  ctx.arcTo(x, y, x + width, y, r);
  ctx.closePath();
}

/**
 * Draws the title card that is up over the whole preview frame. It reads the
 * video's own clock on every frame, so the type moves smoothly between the
 * time updates the rest of the Studio gets.
 */
export default function TitleCardOverlay({
  project,
  cards,
  spans,
  videoRef,
  frameWidth,
  frameHeight,
  hidden,
}: TitleCardOverlayProps) {
  useCaptionFontFaces();
  const fontLoads = useFontLoads();
  const groundRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [fontReady, setFontReady] = useState(0);

  const style = project.style;
  const font = headingFont(style);
  const family = captionFontFamily(font);

  useEffect(() => {
    setPlayheadReader(() => videoRef.current?.currentTime ?? 0);
    return () => setPlayheadReader(() => 0);
  }, [videoRef]);

  // A canvas does not wait for a web font, so ask for the face and draw
  // again once it has arrived.
  useEffect(() => {
    if (cards.length === 0 || !document.fonts?.load) return;
    let live = true;
    void document.fonts
      .load(`700 64px "${family}"`)
      .then(() => {
        if (live) setFontReady((count) => count + 1);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [family, cards.length]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ground = groundRef.current;
    if (!canvas || !ground) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = Math.min(3, window.devicePixelRatio || 1);
    const width = Math.max(1, frameWidth);
    const height = Math.max(1, frameHeight);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    if (cards.length === 0) return;

    const fontAt = (size: number) => `700 ${size}px "${family}", sans-serif`;
    const widths = new Map<string, number>();
    const measure = (text: string, size: number): number => {
      if (text === "") return 0;
      let known = widths.get(text);
      if (known === undefined) {
        ctx.font = fontAt(MEASURE_SIZE);
        known = ctx.measureText(text).width;
        widths.set(text, known);
      }
      return (known * size) / MEASURE_SIZE;
    };
    const startsOf = (text: string, size: number, tracking: number): number[] => {
      const chars = Array.from(text);
      const starts: number[] = [];
      let prefix = "";
      for (let index = 0; index <= chars.length; index += 1) {
        starts.push(measure(prefix, size) + index * tracking * size);
        prefix += chars[index] ?? "";
      }
      return starts;
    };

    const prepared = new Map<string, Prepared>();
    const prepare = (card: TitleCard): Prepared => {
      const key = JSON.stringify(card);
      const cached = prepared.get(card.id);
      if (cached && cached.key === key) return cached;
      const groundKind = cardGround(card, style);
      const colors = TITLE_CARDS.grounds[groundKind];
      const layout =
        card.lines.length > 0 || card.chip
          ? layoutCard(
              card.lines,
              card.chip,
              card.kind,
              card.align,
              width,
              height,
              font.capHeight,
              measure,
            )
          : null;
      const wordmark = card.wordmark
        ? layoutWordmark(card.wordmark, width, height, font.capHeight, measure)
        : null;
      const next: Prepared = {
        key,
        ground: groundKind,
        groundColor: colors.ground,
        text: hexToRgb(colors.text),
        accent: hexToRgb(cardAccent(card, style)),
        layout,
        starts: layout
          ? layout.tokens.map((token) =>
              startsOf(
                token.text,
                token.chip && layout.chip ? layout.chip.size : layout.size,
                layout.tracking,
              ),
            )
          : [],
        wordmark,
        wordmarkStarts: wordmark
          ? startsOf(wordmark.text, wordmark.size, wordmark.tracking)
          : [],
      };
      prepared.set(card.id, next);
      return next;
    };

    const drawRun = (
      text: string,
      starts: number[],
      x: number,
      baseline: number,
      size: number,
      color: Rgb,
      alpha: number,
      upto?: number,
    ) => {
      if (alpha <= 0) return;
      ctx.globalAlpha = alpha;
      ctx.fillStyle = css(color);
      ctx.font = fontAt(size);
      const chars = Array.from(text);
      const count = upto === undefined ? chars.length : Math.min(chars.length, upto);
      for (let index = 0; index < count; index += 1) {
        ctx.fillText(chars[index], x + starts[index], baseline);
      }
    };

    const drawLines = (
      card: TitleCard,
      ready: Prepared,
      local: number,
      length: number,
      envelope: number,
    ) => {
      const layout = ready.layout;
      if (!layout) return;
      const hasMark = Boolean(card.wordmark);
      const phase = linesEnd(length, true, hasMark);
      const keep = envelope * linesExit(local, length, true, hasMark);
      if (keep <= 0) return;
      const size = layout.size;
      const rows = layout.rows.length;
      const typed = card.animation === "type";
      const written = typed ? Math.floor(typedChars(local, layout.chars, phase)) : 0;
      let caret: [number, number] | null = null;
      layout.tokens.forEach((token, index) => {
        const starts = ready.starts[index];
        if (token.chip && layout.chip) {
          const box = layout.chip;
          const shown =
            keep *
            chipState(
              card.animation,
              token.order,
              layout.count,
              token.row,
              rows,
              layout.chars,
              local,
              phase,
            );
          if (shown <= 0) return;
          const border = Math.max(1, TITLE_CARDS.chip.borderWidth * box.size);
          ctx.fillStyle = css(ready.text);
          ctx.globalAlpha = shown * TITLE_CARDS.chip.border;
          ctx.beginPath();
          roundedRect(ctx, box.x, box.y, box.width, box.height, box.radius);
          roundedRect(
            ctx,
            box.x + border,
            box.y + border,
            box.width - 2 * border,
            box.height - 2 * border,
            box.radius - border,
          );
          ctx.fill("evenodd");
          ctx.globalAlpha = shown * TITLE_CARDS.chip.fill;
          ctx.beginPath();
          roundedRect(
            ctx,
            box.x + border,
            box.y + border,
            box.width - 2 * border,
            box.height - 2 * border,
            box.radius - border,
          );
          ctx.fill();
          drawRun(token.text, starts, box.textX, box.baseline, box.size, ready.text, shown);
          return;
        }
        if (typed) {
          const visible = written - token.chars;
          if (caret === null) caret = [token.x, token.baseline];
          if (visible <= 0) return;
          const count = starts.length - 1;
          drawRun(
            token.text,
            starts,
            token.x,
            token.baseline,
            size,
            ready.text,
            keep,
            visible,
          );
          caret = [token.x + starts[Math.min(visible, count)], token.baseline];
          return;
        }
        const state = tokenState(
          card.animation,
          token.order,
          layout.count,
          token.row,
          rows,
          local,
          phase,
        );
        drawRun(
          token.text,
          starts,
          token.x,
          token.baseline + state.drop * size,
          size,
          mixRgb(ready.accent, ready.text, state.mix),
          keep * state.alpha,
        );
      });
      const at = caret as [number, number] | null;
      if (typed && at && caretOn(local, layout.chars, phase)) {
        ctx.globalAlpha = keep;
        ctx.fillStyle = css(ready.accent);
        ctx.fillRect(
          at[0] + TITLE_CARDS.typed.caretGap * size,
          at[1] - (font.capHeight + CARET_OVERSHOOT) * size,
          Math.max(1, TITLE_CARDS.typed.caretWidth * size),
          (font.capHeight + 2 * CARET_OVERSHOOT) * size,
        );
      }
    };

    let raf = 0;
    let lastDrawn = "";
    let groundFor = "";
    const tick = () => {
      raf = requestAnimationFrame(tick);
      const video = videoRef.current;
      const active =
        hidden || !video ? null : cardAtSourceTime(cards, spans, video.currentTime);
      if (!active) {
        if (lastDrawn !== "") {
          lastDrawn = "";
          groundFor = "";
          ground.style.opacity = "0";
          ctx.setTransform(1, 0, 0, 1, 0, 0);
          ctx.clearRect(0, 0, canvas.width, canvas.height);
        }
        return;
      }
      const { item, local } = active;
      const stamp = `${item.card.id}:${local.toFixed(4)}`;
      if (stamp === lastDrawn) return;
      lastDrawn = stamp;
      const ready = prepare(item.card);
      const length = item.end - item.start;
      const envelope = cardEnvelope(local, length, item.opens, item.closes);

      const groundKey = `${ready.key}:${ready.ground}`;
      if (groundFor !== groundKey) {
        groundFor = groundKey;
        if (ready.ground === "blur") {
          const spec = TITLE_CARDS.grounds.blur;
          const radius = (spec.blur * Math.min(width, height)) / 1080;
          ground.style.background = `rgba(0, 0, 0, ${spec.dim})`;
          ground.style.setProperty("backdrop-filter", `blur(${radius}px)`);
          ground.style.setProperty("-webkit-backdrop-filter", `blur(${radius}px)`);
        } else {
          ground.style.background = ready.groundColor;
          ground.style.removeProperty("backdrop-filter");
          ground.style.removeProperty("-webkit-backdrop-filter");
        }
      }
      ground.style.opacity = String(envelope);

      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.textBaseline = "alphabetic";
      ctx.textAlign = "left";
      drawLines(item.card, ready, local, length, envelope);
      if (ready.wordmark) {
        const mark = ready.wordmark;
        const state = wordmarkState(
          item.card.animation,
          local,
          length,
          ready.layout !== null,
        );
        drawRun(
          mark.text,
          ready.wordmarkStarts,
          mark.x,
          mark.baseline + state.drop * mark.size,
          mark.size,
          mixRgb(ready.accent, ready.text, state.mix),
          envelope * state.alpha,
        );
      }
      ctx.globalAlpha = 1;
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      ground.style.opacity = "0";
    };
  }, [
    cards,
    spans,
    style,
    family,
    font.capHeight,
    frameWidth,
    frameHeight,
    hidden,
    videoRef,
    fontLoads,
    fontReady,
  ]);

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 z-30 overflow-hidden"
    >
      <div ref={groundRef} className="absolute inset-0" style={{ opacity: 0 }} />
      <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
    </div>
  );
}
