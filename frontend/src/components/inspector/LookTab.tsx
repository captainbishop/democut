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
      <div className="space-y-1.5">
        <div className="flex min-h-6 items-center justify-between gap-2">
          <span className={FIELD_LABEL}>Looks</span>
          {!lookIsNeutral(look) && (
            <button
              type="button"
              onClick={() => setLook({ ...NEUTRAL_LOOK })}
              className="studio-btn flex min-h-6 items-center gap-1 rounded-md border border-zinc-800 bg-zinc-900/50 px-1.5 text-[10.5px] font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800 pointer-coarse:min-h-10 pointer-coarse:px-3"
            >
              <RotateCcw className="h-3 w-3" />
              Reset look
            </button>
          )}
        </div>
        <div
          role="group"
          aria-label="Looks"
          className="grid grid-cols-3 gap-1.5 sm:max-lg:grid-cols-6"
        >
          {LOOK_PRESETS.map((preset) => {
            const selected = matched?.id === preset.id;
            const tint = lookTintCss(preset.look);
            const vignette = lookVignetteCss(preset.look);
            return (
              <button
                key={preset.id}
                type="button"
                title={preset.hint}
                aria-label={`${preset.label} look`}
                aria-pressed={selected}
                onClick={() => setLook({ ...preset.look })}
                className="studio-btn group flex min-w-0 flex-col items-center gap-1 rounded-lg outline-none"
              >
                <span
                  aria-hidden="true"
                  className={`relative block h-9 w-full overflow-hidden rounded-lg border transition-colors [isolation:isolate] group-focus-visible:ring-2 group-focus-visible:ring-zinc-300 pointer-coarse:h-10 ${
                    selected
                      ? "border-zinc-300 ring-1 ring-zinc-300/50"
                      : "border-zinc-800 group-hover:border-zinc-600"
                  }`}
                >
                  <span
                    className="absolute inset-0"
                    style={{
                      background: SWATCH_SCENE,
                      filter: lookFilterCss(preset.look),
                    }}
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
                <span
                  className={`max-w-full truncate text-[9.5px] leading-none ${
                    selected ? "text-zinc-200" : "text-zinc-500"
                  }`}
                >
                  {preset.label}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      <div className="space-y-3">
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

      <p className="text-[10.5px] leading-relaxed text-zinc-500">
        The look changes the recording and leaves the backdrop as it is.
      </p>
    </section>
  );
}
