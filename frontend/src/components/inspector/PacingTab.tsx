import type { VideoStyle } from "../../types/edl";
import { clamp } from "../../lib/format";
import { FIELD_LABEL, Segmented, SliderRow } from "./controls";
import { patchStyle, type InspectorTabProps } from "./types";

const TARGET_PRESETS = [60, 120, 180].map((seconds) => ({
  value: seconds,
  label: `${seconds}s`,
}));
const SILENCE_SPEEDS = [2, 2.5, 3];
const SILENCE_MODES: Array<{ value: VideoStyle["silenceMode"]; label: string; hint: string }> = [
  { value: "cut", label: "Cut", hint: "Remove pauses" },
  { value: "speedup", label: "Fast-Forward", hint: "Play pauses fast" },
];

/** How long the video aims to be and what happens to pauses. */
export default function PacingTab({
  project,
  onUpdate,
  onSilenceThresholdChange,
}: InspectorTabProps) {
  const style = project.style;
  const silenceMode = style.silenceMode ?? "cut";
  const silenceSpeed = style.silenceSpeed ?? 2.5;
  const silenceThreshold = clamp(style.silenceThreshold ?? 0.6, 0.3, 1.5);
  const update = (patch: Partial<VideoStyle>) => patchStyle(onUpdate, patch);

  return (
    <section className="space-y-4">
      <div className="space-y-1.5">
        <span className={FIELD_LABEL}>Target duration</span>
        <Segmented
          label="Target duration"
          options={TARGET_PRESETS}
          value={style.targetDurationSec}
          onChange={(targetDurationSec) => update({ targetDurationSec })}
        />
      </div>

      <div className="space-y-1.5">
        <span className={FIELD_LABEL}>Pauses</span>
        <Segmented
          label="Pauses"
          options={SILENCE_MODES}
          value={silenceMode}
          onChange={(mode) => update({ silenceMode: mode })}
        />
        {silenceMode === "speedup" ? (
          <div className="grid grid-cols-3 gap-1.5 pt-1">
            {SILENCE_SPEEDS.map((speed) => {
              const active = Math.abs(silenceSpeed - speed) < 0.01;
              return (
                <button
                  key={speed}
                  type="button"
                  onClick={() => update({ silenceSpeed: speed })}
                  aria-pressed={active}
                  className={`studio-btn min-h-8 rounded-lg border text-[11px] font-medium tabular-nums transition-colors pointer-coarse:min-h-10 ${
                    active
                      ? "border-amber-400/40 bg-amber-500/15 text-amber-200"
                      : "border-zinc-800/80 bg-zinc-900/30 text-zinc-500 hover:border-zinc-700 hover:text-zinc-200"
                  }`}
                >
                  {speed}×
                </button>
              );
            })}
          </div>
        ) : null}
      </div>

      <SliderRow
        label="Silence threshold"
        value={silenceThreshold}
        readout={`${silenceThreshold.toFixed(1)}s`}
        min={0.3}
        max={1.5}
        step={0.1}
        onChange={onSilenceThresholdChange}
      />
    </section>
  );
}
