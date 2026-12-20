import { RotateCcw } from "lucide-react";
import {
  LOOK_FIELDS,
  NEUTRAL_LOOK,
  type LookField,
  type VideoLook,
} from "../../types/edl";
import {
  formatLookValue,
  lookFilterCss,
  lookIsNeutral,
  LOOK_PRESETS,
  lookRange,
  lookTintCss,
  lookVignetteCss,
  matchLookPreset,
} from "../../engine/look";
import PickerDeck from "../motion/DepthCarousel";
import { Disclosure } from "../motion/Glide";
import HoldToConfirm from "../motion/HoldToConfirm";
import { FIELD_LABEL, SliderRow } from "./controls";
import type { InspectorTabProps } from "./types";

const LABELS: Record<LookField, string> = {
  brightness: "Brightness",
  contrast: "Contrast",
  saturation: "Saturation",
  warmth: "Warmth",
  vignette: "Vignette",
};

// A small scene with skin, sky, foliage and a white card, to show a look on.
const SWATCH_SCENE =
  "linear-gradient(135deg, #f4f4f5 0%, #f4f4f5 22%, #e8a87c 22%, #e8a87c 46%, #4f9d69 46%, #4f9d69 70%, #3b82c4 70%, #3b82c4 100%)";

/** Brightness, contrast, saturation, warmth and vignette for the recording. */
export default function LookTab({ project, onUpdate }: InspectorTabProps) {
  const look: VideoLook = { ...NEUTRAL_LOOK, ...project.style.look };
  const matched = matchLookPreset(look);

  const setLook = (next: VideoLook) =>
    onUpdate((edl) => ({ ...edl, style: { ...edl.style, look: next } }));
  const setField = (field: LookField, value: number) =>
    onUpdate((edl) => ({
      ...edl,
      style: {
        ...edl.style,
        look: { ...NEUTRAL_LOOK, ...edl.style.look, [field]: value },
      },
    }));

  return (
    <section className="space-y-4">
      <div className="space-y-1.5" data-diff="look">
        <PickerDeck
          id="looks"
          label="Looks"
          gridClassName="grid grid-cols-3 gap-1.5 sm:max-lg:grid-cols-6"
          cardWidth="w-[36%] sm:max-lg:w-[22%]"
          heading={
            <>
              <span className={FIELD_LABEL}>Looks</span>
              {!lookIsNeutral(look) && (
                <HoldToConfirm
                  label="Reset look"
                  armedLabel="Again to reset"
                  onConfirm={() => setLook({ ...NEUTRAL_LOOK })}
                  className="studio-btn flex min-h-6 items-center gap-1 rounded-md border border-zinc-800 bg-zinc-900/50 px-1.5 text-[10.5px] font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800 data-[armed]:border-rose-400/50 data-[armed]:text-rose-200 pointer-coarse:min-h-10 pointer-coarse:px-3"
                >
                  <RotateCcw className="h-3 w-3" />
                  Reset look
                </HoldToConfirm>
              )}
            </>
          }
          items={LOOK_PRESETS.map((preset) => {
            const tint = lookTintCss(preset.look);
            const vignette = lookVignetteCss(preset.look);
            return {
              key: preset.id,
              ariaLabel: `${preset.label} look`,
              title: preset.hint,
              caption: preset.label,
              selected: matched?.id === preset.id,
              card: (
                <span
                  aria-hidden="true"
                  className="relative block h-11 w-full [isolation:isolate]"
                >
                  <span
                    className="absolute inset-0"
                    style={{ background: SWATCH_SCENE, filter: lookFilterCss(preset.look) }}
                  />
                  {tint && (
                    <span
                      className="absolute inset-0 mix-blend-multiply"
                      style={{ background: tint }}
                    />
                  )}
                  {vignette && (
                    <span className="absolute inset-0" style={{ background: vignette }} />
                  )}
                </span>
              ),
            };
          })}
          onPick={(id) => {
            const preset = LOOK_PRESETS.find((item) => item.id === id);
            if (preset) setLook({ ...preset.look });
          }}
        />
      </div>

      {/* The presets cover most needs. The sliders fold away under them. */}
      <Disclosure
        label="Adjust by hand"
        storageKey="look-adjust"
        defaultOpen={matched === null}
        buttonClassName="text-[11px] font-medium text-zinc-300"
      >
      <div className="space-y-3 pt-2">
        {LOOK_FIELDS.map((field) => {
          const [low, high] = lookRange(field);
          const percent = Math.round(look[field] * 100);
          return (
            <SliderRow
              key={field}
              label={LABELS[field]}
              value={percent}
              readout={formatLookValue(field, look[field])}
              min={low * 100}
              max={high * 100}
              step={5}
              resetTo={0}
              onChange={(value) => setField(field, value / 100)}
            />
          );
        })}
      </div>
      </Disclosure>

      <p className="text-[10.5px] leading-relaxed text-zinc-500">
        The look changes the recording and leaves the backdrop as it is.
      </p>
    </section>
  );
}
