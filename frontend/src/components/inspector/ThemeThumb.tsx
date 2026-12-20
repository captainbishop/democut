import { useMemo } from "react";
import type { VideoStyle } from "../../types/edl";
import { backdropCss } from "../../engine/backdrops";
import { captionFontStack } from "../../engine/captionFonts";
import {
  CAPTION_BAND_PAD_Y,
  captionBoxColor,
  captionLook,
  captionPreset,
  captionWordColor,
  captionWordShadow,
  captionWordStates,
} from "../../engine/captionStyles";
import {
  DEFAULT_ACCENT,
  shadowOpacity,
  THEME_SHADOW,
  themePreviewStyle,
  type Theme,
} from "../../engine/themes";

// The thumbnail is a 16:9 frame. Lengths are in `cqw`, a hundredth of its
// width, so it scales with the grid. Padding, corners and the shadow are
// drawn at twice their share of a real frame, or they would not show at
// this size.
const FRAME_HEIGHT = 56.25;
const DETAIL = 2;
const UNIT = (FRAME_HEIGHT / 1080) * DETAIL;

const SAMPLE = [
  { id: "a", text: "Say", start: 0, end: 1 },
  { id: "b", text: "it", start: 1, end: 2 },
].map((word) => ({
  ...word,
  confidence: 1,
  kind: "word" as const,
  cut: false,
  cutReason: null,
}));
const SAMPLE_CHUNK = { words: SAMPLE, activeWordId: "a" };

function cqw(value: number): string {
  return `${Math.round(value * 100) / 100}cqw`;
}

/** A two-word caption drawn the way `style` draws captions, sized to its container. */
export function CaptionSample({ style }: { style: VideoStyle }) {
  const spec = captionPreset(style.captions.preset);
  const look = captionLook(style.captions, style.accentColor);
  const font = captionFontStack(look.font);
  const base = {
    fontFamily: font,
    fontWeight: 700,
    fontSize: cqw(4.6),
    lineHeight: 1,
  };
  if (spec.box === "pill") {
    return (
      <span
        className="absolute left-1/2 inline-flex -translate-x-1/2 items-center whitespace-nowrap"
        style={{
          ...base,
          bottom: cqw(3),
          gap: "0.35em",
          padding: "0.42em 0.75em",
          borderRadius: "0.5em",
          background: captionBoxColor(look),
          color: look.text,
          boxShadow: "0 0 0 0.5px rgba(127, 127, 127, 0.25)",
        }}
      >
        <span
          style={{
            background: look.accent,
            margin: "-0.14em -0.16em",
            padding: "0.14em 0.16em",
            borderRadius: "0.25em",
          }}
        >
          Say
        </span>
        <span>it</span>
      </span>
    );
  }
  const states = captionWordStates(spec.id, SAMPLE_CHUNK, 0.5, true);
  const isBand = spec.box === "band";
  return (
    <span
      className="absolute inset-x-0 flex justify-center whitespace-nowrap"
      style={{
        ...base,
        bottom: isBand ? 0 : cqw(4),
        gap: `${spec.gap}em`,
        background: isBand ? captionBoxColor(look) : undefined,
        padding: isBand ? `${CAPTION_BAND_PAD_Y}em 0` : undefined,
      }}
    >
      {SAMPLE.map((word, index) => (
        <span
          key={word.id}
          style={{
            color: captionWordColor(spec, states[index], look),
            textShadow: captionWordShadow(spec, states[index], look),
          }}
        >
          {word.text}
        </span>
      ))}
    </span>
  );
}

/**
 * A theme drawn small: its stage, the window with its corners and shadow, a
 * chapter card in the heading font with the accent, and a caption.
 */
export default function ThemeThumb({ theme }: { theme: Theme }) {
  const style = useMemo(() => themePreviewStyle(theme), [theme]);
  const accent = style.accentColor ?? DEFAULT_ACCENT;
  const shadow = style.shadow ? shadowOpacity(style.shadowStrength) : 0;
  return (
    <span
      aria-hidden="true"
      className="keep-dark relative block aspect-video w-full overflow-hidden"
      style={{
        containerType: "inline-size",
        background: backdropCss(style),
      }}
    >
      <span
        className="absolute flex flex-col overflow-hidden bg-[#fbfbfc]"
        style={{
          inset: cqw(style.padding * UNIT),
          borderRadius: cqw(style.cornerRadius * UNIT),
          boxShadow:
            shadow > 0
              ? `0 ${cqw(THEME_SHADOW.drop * FRAME_HEIGHT * DETAIL)} ${cqw(
                  2 * THEME_SHADOW.blur * FRAME_HEIGHT * DETAIL,
                )} rgba(0, 0, 0, ${shadow.toFixed(3)})`
              : "none",
        }}
      >
        <span
          className="flex shrink-0 items-center bg-[#eeeef1]"
          style={{ height: cqw(5), gap: cqw(1), paddingLeft: cqw(2) }}
        >
          {[0, 1, 2].map((dot) => (
            <span
              key={dot}
              className="rounded-full bg-[#c9c9d1]"
              style={{ width: cqw(1.4), height: cqw(1.4) }}
            />
          ))}
        </span>
        <span className="flex min-h-0 flex-1">
          <span className="shrink-0 bg-[#f1f1f4]" style={{ width: "22%" }} />
          <span
            className="flex flex-1 flex-col"
            style={{ gap: cqw(1.8), padding: cqw(3), paddingTop: cqw(11) }}
          >
            <span className="rounded-full bg-[#dcdce2]" style={{ height: cqw(1.6), width: "70%" }} />
            <span className="rounded-full bg-[#e6e6eb]" style={{ height: cqw(1.6), width: "52%" }} />
            <span className="rounded-full bg-[#e6e6eb]" style={{ height: cqw(1.6), width: "61%" }} />
          </span>
        </span>
        <span
          className="absolute flex items-center whitespace-nowrap text-white"
          style={{
            top: cqw(7),
            left: cqw(2.4),
            gap: cqw(1.4),
            padding: `${cqw(1.3)} ${cqw(2)}`,
            borderRadius: cqw(1.4),
            background: "rgba(9, 9, 11, 0.88)",
            fontFamily: captionFontStack(style.headingFont),
            fontWeight: 600,
            fontSize: cqw(4),
            lineHeight: 1,
          }}
        >
          <span
            className="self-stretch rounded-full"
            style={{ width: cqw(0.7), background: accent }}
          />
          Intro
        </span>
      </span>
      <CaptionSample style={style} />
    </span>
  );
}
