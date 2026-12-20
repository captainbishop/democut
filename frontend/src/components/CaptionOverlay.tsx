import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { CaptionStyle, TranscriptWord } from "../types/edl";
import {
  CAPTION_BAND_PAD_Y,
  CAPTION_CAP_HEIGHT,
  CAPTION_DESCENT,
  captionBandColor,
  captionChunkFor,
  captionFitFontSize,
  captionFontSize,
  captionPreset,
  captionTextShadow,
  captionWordColor,
  captionWordStates,
  type CaptionPresetSpec,
} from "../engine/captionStyles";
import type { CaptionChunk } from "../engine/playback";

interface CaptionOverlayProps {
  captions: CaptionStyle;
  words: TranscriptWord[];
  time: number;
  frameWidth: number;
  shortSide: number;
}

interface CaptionLineProps {
  captions: CaptionStyle;
  chunk: CaptionChunk;
  shortSide: number;
}

/** Share of the frame width a caption line may fill, as in renderer.py. */
const MAX_LINE_WIDTH = 0.88;
/** Short side of the 1080p export that caption sizes are worked out for. */
const EXPORT_SHORT_SIDE = 1080;

/** Draws the caption for the current time in the project's style preset. */
export default function CaptionOverlay({
  captions,
  words,
  time,
  frameWidth,
  shortSide,
}: CaptionOverlayProps) {
  const spec = captionPreset(captions.preset);
  const chunk = useMemo(
    () => captionChunkFor(spec.id, time, words),
    [spec.id, time, words],
  );
  if (chunk.words.length === 0) return null;
  if (spec.box === "pill") {
    return (
      <PillCaption captions={captions} chunk={chunk} shortSide={shortSide} />
    );
  }
  return (
    <StyledCaption
      spec={spec}
      captions={captions}
      chunk={chunk}
      time={time}
      frameWidth={frameWidth}
      shortSide={shortSide}
    />
  );
}

function PillCaption({ captions, chunk, shortSide }: CaptionLineProps) {
  // Sizes keep a readable minimum so the pill stays legible in a small preview.
  const fontSize = captionFontSize("pill", captions.size, shortSide, 9);
  const padX = Math.max(8, Math.round(fontSize * 0.7));
  const padY = Math.max(3, Math.round(fontSize * 0.34));
  const gapX = Math.max(4, Math.round(fontSize * 0.35));
  const radius = Math.max(6, Math.round(fontSize * 0.55));
  const margin = Math.max(6, Math.round(shortSide / 44));
  const atTop = captions.position === "top";
  return (
    <div
      className="pointer-events-none absolute inset-x-0 z-20 flex justify-center px-3"
      style={{
        top: atTop ? margin : undefined,
        bottom: atTop ? undefined : margin,
      }}
    >
      <div
        className="inline-flex max-w-[90%] items-center justify-center overflow-hidden whitespace-nowrap border border-white/12 bg-black/80 shadow-lg backdrop-blur-sm"
        style={{
          padding: `${padY}px ${padX}px`,
          gap: `${gapX}px`,
          borderRadius: radius,
        }}
      >
        {chunk.words.map((word) => {
          const isActive =
            captions.highlightActiveWord && word.id === chunk.activeWordId;
          return (
            <span
              key={word.id}
              className={`font-semibold tracking-tight leading-none ${
                isActive ? "text-indigo-300" : "text-white"
              }`}
              style={{ fontSize }}
            >
              {word.text}
            </span>
          );
        })}
      </div>
    </div>
  );
}

function StyledCaption({
  spec,
  captions,
  chunk,
  time,
  frameWidth,
  shortSide,
}: CaptionLineProps & {
  spec: CaptionPresetSpec;
  time: number;
  frameWidth: number;
}) {
  // Every length is the 1080p export's, scaled to the preview frame, so the
  // two match at any preview size.
  const exportUnit = shortSide / EXPORT_SHORT_SIDE;
  const exportFontSize = captionFontSize(
    spec.id,
    captions.size,
    EXPORT_SHORT_SIDE,
    14,
  );
  const fontSize = exportFontSize * exportUnit;
  const margin = Math.floor(EXPORT_SHORT_SIDE / 44) * exportUnit;
  const maxWidth = frameWidth * MAX_LINE_WIDTH;
  const lineText = chunk.words.map((word) => word.text).join("\n");
  const textShadow = useMemo(() => captionTextShadow(spec), [spec]);

  // The export shrinks a line that is too wide for the frame. Measure a hidden
  // copy at full size so the preview can shrink to the same size.
  const measureRef = useRef<HTMLDivElement | null>(null);
  const [fit, setFit] = useState(1);
  const [fontLoads, setFontLoads] = useState(0);
  useEffect(() => {
    const fonts = document.fonts;
    if (!fonts) return;
    const remeasure = () => setFontLoads((count) => count + 1);
    fonts.addEventListener("loadingdone", remeasure);
    return () => fonts.removeEventListener("loadingdone", remeasure);
  }, []);
  useLayoutEffect(() => {
    const lineWidth = measureRef.current?.getBoundingClientRect().width ?? 0;
    setFit(
      captionFitFontSize(exportFontSize, lineWidth, maxWidth) / exportFontSize,
    );
  }, [lineText, fontSize, exportFontSize, maxWidth, spec.id, fontLoads]);

  const states = captionWordStates(
    spec.id,
    chunk,
    time,
    captions.highlightActiveWord,
  );
  const atTop = captions.position === "top";
  const isBand = spec.box === "band";
  const edge = isBand ? 0 : margin;
  return (
    <div
      className="pointer-events-none absolute inset-x-0 z-20 flex justify-center font-bold"
      style={{
        top: atTop ? edge : undefined,
        bottom: atTop ? undefined : edge,
        fontSize: fontSize * fit,
        lineHeight: CAPTION_CAP_HEIGHT,
        // The export draws the font's default letter shapes.
        fontFeatureSettings: "normal",
        background: isBand ? captionBandColor() : undefined,
        padding: isBand ? `${CAPTION_BAND_PAD_Y}em 0` : undefined,
      }}
    >
      <div
        ref={measureRef}
        aria-hidden="true"
        className="invisible absolute left-0 top-0 inline-flex whitespace-nowrap"
        style={{ fontSize, gap: `${spec.gap}em` }}
      >
        {chunk.words.map((word) => (
          <span key={word.id}>{word.text}</span>
        ))}
      </div>
      <div
        className="inline-flex whitespace-nowrap"
        style={{
          gap: `${spec.gap}em`,
          paddingBottom: `${CAPTION_DESCENT}em`,
          textShadow,
        }}
      >
        {chunk.words.map((word, index) => (
          <span
            key={word.id}
            style={{ color: captionWordColor(spec, states[index]) }}
          >
            {word.text}
          </span>
        ))}
      </div>
    </div>
  );
}
