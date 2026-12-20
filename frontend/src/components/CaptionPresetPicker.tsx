import type { CaptionPreset } from "../types/edl";
import {
  CAPTION_BAND_PAD_Y,
  CAPTION_PILL_ACCENT,
  CAPTION_PRESETS,
  captionBoxColor,
  captionLook,
  captionTextShadow,
  captionWordColor,
  captionWordStates,
  type CaptionPresetSpec,
} from "../engine/captionStyles";
import PickerDeck from "./motion/DepthCarousel";

interface CaptionPresetPickerProps {
  value: CaptionPreset;
  disabled?: boolean;
  onChange: (preset: CaptionPreset) => void;
}

const HINTS: Record<CaptionPreset, string> = {
  pill: "Dark rounded box",
  minimal: "White text with a soft shadow",
  outline: "Bold text with a dark stroke",
  band: "Bar across the full width",
  karaoke: "Words fill in as they are spoken",
  pop: "One or two large words at a time",
};

// Two sample words, the first one being spoken.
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
const SAMPLE_TIME = 0.5;

function Miniature({ spec }: { spec: CaptionPresetSpec }) {
  const fontSize = 9 * Math.min(spec.scale, 1.45);
  if (spec.box === "pill") {
    return (
      <span
        className="mb-1.5 inline-flex items-center rounded-[5px] border border-white/12 bg-black/80 font-semibold leading-none tracking-tight"
        style={{ fontSize, padding: "0.34em 0.7em", gap: "0.35em" }}
      >
        <span
          className="rounded-[3px] text-white"
          style={{
            background: CAPTION_PILL_ACCENT,
            margin: "-0.12em -0.14em",
            padding: "0.12em 0.14em",
          }}
        >
          Say
        </span>
        <span className="text-white">it</span>
      </span>
    );
  }
  const states = captionWordStates(spec.id, SAMPLE_CHUNK, SAMPLE_TIME, true);
  const isBand = spec.box === "band";
  return (
    <span
      className={`flex justify-center font-bold leading-none ${
        isBand ? "w-full" : "mb-2"
      }`}
      style={{
        fontSize,
        background: isBand
          ? captionBoxColor(captionLook({ preset: spec.id }))
          : undefined,
        padding: isBand ? `${CAPTION_BAND_PAD_Y}em 0` : undefined,
      }}
    >
      <span
        className="inline-flex whitespace-nowrap"
        style={{ gap: `${spec.gap}em`, textShadow: captionTextShadow(spec) }}
      >
        {SAMPLE.map((word, index) => (
          <span
            key={word.id}
            style={{ color: captionWordColor(spec, states[index]) }}
          >
            {word.text}
          </span>
        ))}
      </span>
    </span>
  );
}

/** Swatches for the caption style presets, each drawn in its own style. */
export default function CaptionPresetPicker({
  value,
  disabled = false,
  onChange,
}: CaptionPresetPickerProps) {
  return (
    <PickerDeck
      id="captions"
      label="Caption style"
      disabled={disabled}
      gridClassName="grid grid-cols-3 gap-1.5"
      cardWidth="w-[38%] sm:max-lg:w-[22%]"
      heading={<span className="text-[11px] text-zinc-400">Style</span>}
      items={CAPTION_PRESETS.map((spec) => ({
        key: spec.id,
        ariaLabel: `${spec.label} captions`,
        title: HINTS[spec.id],
        caption: spec.label,
        selected: value === spec.id,
        card: (
          <span className="keep-dark flex h-11 items-end justify-center bg-gradient-to-br from-zinc-600 to-zinc-800">
            <Miniature spec={spec} />
          </span>
        ),
      }))}
      onPick={(id) => {
        const spec = CAPTION_PRESETS.find((item) => item.id === id);
        if (spec) onChange(spec.id);
      }}
    />
  );
}
