import type { VideoStyle } from "../../types/edl";
import { clamp } from "../../lib/format";
import { Glide } from "../motion/Glide";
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
      <div className="space-y-1.5" data-diff="targetDurationSec">
        <span className={FIELD_LABEL}>Target duration</span>
        <Segmented
          label="Target duration"
          options={TARGET_PRESETS}
          value={style.targetDurationSec}
          onChange={(targetDurationSec) => update({ targetDurationSec })}
        />
      </div>

      <div className="space-y-1.5" data-diff="silenceMode">
        <span className={FIELD_LABEL}>Pauses</span>
        <Segmented
          label="Pauses"
          options={SILENCE_MODES}
          value={silenceMode}
          onChange={(mode) => update({ silenceMode: mode })}
        />
        <Glide open={silenceMode === "speedup"}>
          <div className="pt-1">
            <Segmented
              label="Fast-forward speed"
              options={SILENCE_SPEEDS.map((speed) => ({ value: speed, label: `${speed}×` }))}
              value={SILENCE_SPEEDS.find((speed) => Math.abs(silenceSpeed - speed) < 0.01) ?? -1}
              onChange={(speed) => update({ silenceSpeed: speed })}
            />
          </div>
        </Glide>
      </div>

      <SliderRow
        mark="silenceThreshold"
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
