import {
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import type { CaptionStyle, TranscriptWord } from "../types/edl";
import {
  CAPTION_BAND_PAD_Y,
  CAPTION_GUARD_STROKE,
  CAPTION_PILL_ALPHA,
  captionBaselineShift,
  captionBoxColor,
  captionChunkFor,
  captionFitFontSize,
  captionFontMetrics,
  captionFontSize,
  captionHaloIsLight,
  captionLook,
  captionNeedsGuard,
  captionPillLayout,
  captionPreset,
  captionTextShadow,
  captionWordColor,
  captionWordShadow,
  captionWordStates,
  captionWordText,
  roundHalfEven,
  type CaptionLook,
  type CaptionPresetSpec,
} from "../engine/captionStyles";
import {
  captionFontStack,
  useCaptionFontFaces,
  useFontLoads,
} from "../engine/captionFonts";
import type { CaptionChunk } from "../engine/playback";

interface CaptionOverlayProps {
  captions: CaptionStyle;
  /** The video's accent color, which the spoken word takes by default. */
  accent?: string | null;
  words: TranscriptWord[];
  time: number;
  frameWidth: number;
  shortSide: number;
}

interface CaptionLineProps {
  captions: CaptionStyle;
  look: CaptionLook;
  chunk: CaptionChunk;
  frameWidth: number;
  shortSide: number;
}

/** Share of the frame width a caption line may fill, as in renderer.py. */
const MAX_LINE_WIDTH = 0.88;
/** Short side of the 1080p export that caption sizes are worked out for. */
const EXPORT_SHORT_SIDE = 1080;
/** Distance from the frame edge in export pixels, as in renderer.py. */
const EXPORT_MARGIN = Math.max(12, Math.floor(EXPORT_SHORT_SIDE / 44));
/** Font size the pill's words are measured at, large enough to be exact. */
const MEASURE_SIZE = 100;

/**
 * Font properties for a caption line. A chosen font is the bundled bold
 * file with its default letter shapes, which is how the export draws it.
 */
function fontStyle(look: CaptionLook, ownWeight: number): CSSProperties {
  const family = captionFontStack(look.font);
  if (!family) return { fontWeight: ownWeight };
  return {
    fontFamily: family,
    fontWeight: 700,
    letterSpacing: "normal",
    fontFeatureSettings: "normal",
  };
}

/** Draws the caption for the current time in the project's style. */
export default function CaptionOverlay({
  captions,
  accent,
  words,
  time,
  frameWidth,
  shortSide,
}: CaptionOverlayProps) {
  useCaptionFontFaces();
  const spec = captionPreset(captions.preset);
  const look = useMemo(() => captionLook(captions, accent), [captions, accent]);
  const chunk = useMemo(
    () => captionChunkFor(spec.id, time, words),
    [spec.id, time, words],
  );
  if (chunk.words.length === 0) return null;
  if (spec.box === "pill") {
    return (
      <PillCaption
        captions={captions}
        look={look}
        chunk={chunk}
        frameWidth={frameWidth}
        shortSide={shortSide}
      />
    );
  }
  return (
    <StyledCaption
      spec={spec}
      captions={captions}
      look={look}
      chunk={chunk}
      time={time}
      frameWidth={frameWidth}
      shortSide={shortSide}
    />
  );
}

function PillCaption({
  captions,
  look,
  chunk,
  frameWidth,
  shortSide,
}: CaptionLineProps) {
  // Every length is the 1080p export's, scaled to the preview frame, so the
  // pill takes up the same share of the frame as it does in the video.
  const exportUnit = shortSide / EXPORT_SHORT_SIDE;
  const metrics = captionFontMetrics(look.font);
  const baseSize = captionFontSize(
    "pill",
    captions.size,
    EXPORT_SHORT_SIDE,
    14,
    look.scale,
  );
  const texts = chunk.words.map((word) => captionWordText(word.text, look));
  const lineText = texts.join("\n");
  const font = fontStyle(look, 600);

  // The export shrinks a line that is too wide for the frame. Measure the
  // words on a hidden copy so the preview can shrink to the same size.
  const measureRef = useRef<HTMLDivElement | null>(null);
  const [wordsWidth, setWordsWidth] = useState(0);
  const fontLoads = useFontLoads();
  useLayoutEffect(() => {
    let total = 0;
    for (const word of Array.from(measureRef.current?.children ?? [])) {
      total += word.getBoundingClientRect().width;
    }
    setWordsWidth((total * baseSize) / MEASURE_SIZE);
  }, [lineText, baseSize, look.font, fontLoads]);

  const layout = captionPillLayout(
    baseSize,
    wordsWidth,
    texts.length,
    frameWidth / exportUnit,
  );
  const size = layout.fontSize;
  const textHeight = (metrics.capHeight + metrics.descent) * size;
  const pillHeight = textHeight + 2 * layout.padY;
  const radius = Math.max(
    6,
    Math.min(Math.floor(pillHeight / 2), roundHalfEven(pillHeight * 0.32)),
  );
  const highlightPadX = Math.max(4, Math.floor(size / 8));
  const highlightPadY = Math.max(2, Math.floor(size / 12));
  const highlightRadius = Math.max(4, Math.floor(size / 4));
  // The hairline fades out with a box more see-through than the default.
  const hairline =
    Math.min(34, roundHalfEven((34 * look.boxAlpha) / CAPTION_PILL_ALPHA)) / 255;
  const guardShadow = look.recolored
    ? captionTextShadow(
        captionPreset("pill"),
        captionHaloIsLight(look.text),
        CAPTION_GUARD_STROKE,
      )
    : undefined;
  const atTop = captions.position === "top";
  const margin = EXPORT_MARGIN * exportUnit;
  return (
    <div
      className="pointer-events-none absolute inset-x-0 z-20 flex justify-center"
      style={{
        top: atTop ? margin : undefined,
        bottom: atTop ? undefined : margin,
      }}
    >
      <div
        ref={measureRef}
        aria-hidden="true"
        className="invisible absolute left-0 top-0 inline-flex whitespace-nowrap tracking-tight"
        style={{ ...font, fontSize: MEASURE_SIZE }}
      >
        {chunk.words.map((word, index) => (
          <span key={word.id}>{texts[index]}</span>
        ))}
      </div>
      <div
        className="inline-flex whitespace-nowrap tracking-tight"
        style={{
          ...font,
          fontSize: size * exportUnit,
          lineHeight: metrics.capHeight,
          padding: `${layout.padY * exportUnit}px ${layout.padX * exportUnit}px`,
          gap: layout.gap * exportUnit,
          borderRadius: radius * exportUnit,
          background: captionBoxColor(look),
          boxShadow: `inset 0 0 0 ${exportUnit}px rgba(255, 255, 255, ${hairline})`,
          color: look.text,
        }}
      >
        {chunk.words.map((word, index) => {
          const isActive =
            captions.highlightActiveWord && word.id === chunk.activeWordId;
          // A word too close in color to what is behind it gets a thin outline.
          const guarded =
            look.recolored &&
            (isActive
              ? captionNeedsGuard(look.text, look.accent, 1)
              : captionNeedsGuard(look.text, look.box, look.boxAlpha));
          return (
            <span
              key={word.id}
              className="relative"
              style={{ paddingBottom: `${metrics.descent}em` }}
            >
              {isActive && (
                <span
                  aria-hidden="true"
                  className="absolute"
                  style={{
                    inset: `${-highlightPadY * exportUnit}px ${-highlightPadX * exportUnit}px`,
                    borderRadius: highlightRadius * exportUnit,
                    background: look.accent,
                  }}
                />
              )}
              <span
                className="relative"
                style={{
                  top: `${captionBaselineShift(metrics)}em`,
                  textShadow: guarded ? guardShadow : undefined,
                }}
              >
                {texts[index]}
              </span>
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
  look,
  chunk,
  time,
  frameWidth,
  shortSide,
}: CaptionLineProps & {
  spec: CaptionPresetSpec;
  time: number;
}) {
  // Every length is the 1080p export's, scaled to the preview frame, so the
  // two match at any preview size.
  const exportUnit = shortSide / EXPORT_SHORT_SIDE;
  const metrics = captionFontMetrics(look.font);
  const exportFontSize = captionFontSize(
    spec.id,
    captions.size,
    EXPORT_SHORT_SIDE,
    14,
    look.scale,
  );
  const fontSize = exportFontSize * exportUnit;
  const margin = EXPORT_MARGIN * exportUnit;
  const maxWidth = frameWidth * MAX_LINE_WIDTH;
  const texts = chunk.words.map((word) => captionWordText(word.text, look));
  const lineText = texts.join("\n");
  const font = fontStyle(look, 700);

  // The export shrinks a line that is too wide for the frame. Measure a hidden
  // copy at full size so the preview can shrink to the same size.
  const measureRef = useRef<HTMLDivElement | null>(null);
  const [fit, setFit] = useState(1);
  const fontLoads = useFontLoads();
  useLayoutEffect(() => {
    const lineWidth = measureRef.current?.getBoundingClientRect().width ?? 0;
    setFit(
      captionFitFontSize(exportFontSize, lineWidth, maxWidth) / exportFontSize,
    );
  }, [lineText, fontSize, exportFontSize, maxWidth, spec.id, look.font, fontLoads]);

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
      className="pointer-events-none absolute inset-x-0 z-20 flex justify-center"
      style={{
        ...font,
        top: atTop ? edge : undefined,
        bottom: atTop ? undefined : edge,
        fontSize: fontSize * fit,
        lineHeight: metrics.capHeight,
        // The export draws the font's default letter shapes.
        fontFeatureSettings: "normal",
        background: isBand ? captionBoxColor(look) : undefined,
        padding: isBand ? `${CAPTION_BAND_PAD_Y}em 0` : undefined,
      }}
    >
      <div
        ref={measureRef}
        aria-hidden="true"
        className="invisible absolute left-0 top-0 inline-flex whitespace-nowrap"
        style={{ fontSize, gap: `${spec.gap}em` }}
      >
        {chunk.words.map((word, index) => (
          <span key={word.id}>{texts[index]}</span>
        ))}
      </div>
      <div
        className="relative inline-flex whitespace-nowrap"
        style={{
          gap: `${spec.gap}em`,
          paddingBottom: `${metrics.descent}em`,
          top: `${captionBaselineShift(metrics)}em`,
        }}
      >
        {chunk.words.map((word, index) => (
          <span
            key={word.id}
            style={{
              color: captionWordColor(spec, states[index], look),
              textShadow: captionWordShadow(spec, states[index], look),
            }}
          >
            {texts[index]}
          </span>
        ))}
      </div>
    </div>
  );
}
