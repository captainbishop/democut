import { DEFAULT_SHADOW_STRENGTH, type VideoStyle } from "../../types/edl";
import BackdropPicker from "../BackdropPicker";
import ToggleSwitch from "../ToggleSwitch";
import { FIELD_LABEL, Panel, Segmented, SliderRow } from "./controls";
import { patchStyle, type InspectorTabProps } from "./types";

const ASPECT_RATIOS: Array<{
  value: VideoStyle["aspectRatio"];
  label: string;
  hint: string;
}> = [
  { value: "16:9", label: "16:9", hint: "Widescreen (YouTube, docs)" },
  { value: "16:10", label: "16:10", hint: "Laptop screen" },
  { value: "4:3", label: "4:3", hint: "Classic" },
  { value: "1:1", label: "1:1", hint: "Square (feeds, LinkedIn)" },
  { value: "9:16", label: "9:16", hint: "Vertical (Reels, Shorts, TikTok)" },
];

/** The shape of the video and how the recording sits in it. */
export default function FrameTab({ project, onUpdate }: InspectorTabProps) {
  const style = project.style;
  const strength = style.shadowStrength ?? DEFAULT_SHADOW_STRENGTH;
  const update = (patch: Partial<VideoStyle>) => patchStyle(onUpdate, patch);

  return (
    <section className="space-y-4">
      <div className="space-y-1.5" data-diff="aspectRatio">
        <span className={FIELD_LABEL}>Aspect ratio</span>
        <Segmented
          label="Aspect ratio"
          options={ASPECT_RATIOS}
          value={style.aspectRatio}
          onChange={(aspectRatio) => update({ aspectRatio })}
        />
      </div>

      <BackdropPicker projectId={project.projectId} style={style} onChange={update} />

      <SliderRow
        mark="padding"
        label="Padding"
        value={style.padding}
        readout={`${style.padding}px`}
        min={0}
        max={160}
        step={2}
        onChange={(padding) => update({ padding })}
      />

      <SliderRow
        mark="cornerRadius"
        label="Corner radius"
        value={style.cornerRadius}
        readout={`${style.cornerRadius}px`}
        min={0}
        max={48}
        step={1}
        onChange={(cornerRadius) => update({ cornerRadius })}
      />

      <Panel
        mark="shadow"
        title="Drop shadow"
        action={
          <ToggleSwitch
            checked={style.shadow}
            onChange={(shadow) => update({ shadow })}
            label="Drop shadow"
          />
        }
      >
        <SliderRow
          label="Strength"
          value={Math.round(strength * 100)}
          readout={`${Math.round(strength * 100)}%`}
          min={0}
          max={100}
          step={5}
          resetTo={DEFAULT_SHADOW_STRENGTH * 100}
          disabled={!style.shadow}
          onChange={(percent) => update({ shadowStrength: percent / 100 })}
        />
      </Panel>
    </section>
  );
}
