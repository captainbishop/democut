import type { CaptionStyle } from "../../types/edl";
import CaptionPresetPicker from "../CaptionPresetPicker";
import CaptionStyleControls from "../CaptionStyleControls";
import ToggleSwitch from "../ToggleSwitch";
import { Panel, Segmented } from "./controls";
import { patchCaptions, type InspectorTabProps } from "./types";

const POSITIONS: Array<{ value: CaptionStyle["position"]; label: string }> = [
  { value: "bottom", label: "Bottom" },
  { value: "top", label: "Top" },
];

/** Whether captions show, their style and where they sit. */
export default function CaptionsTab({ project, onUpdate }: InspectorTabProps) {
  const captions = project.style.captions;
  const update = (patch: Partial<CaptionStyle>) => patchCaptions(onUpdate, patch);
  const faded = captions.enabled ? "opacity-100" : "opacity-40";

  return (
    <section className="space-y-4">
      <Panel
        title="Captions"
        action={
          <ToggleSwitch
            checked={captions.enabled}
            onChange={(enabled) => update({ enabled })}
            label="Captions"
          />
        }
      >
        <div className={`transition-opacity ${faded}`}>
          <CaptionPresetPicker
            value={captions.preset ?? "pill"}
            disabled={!captions.enabled}
            onChange={(preset) => update({ preset })}
          />
        </div>
        <div className={`transition-opacity ${faded}`}>
          <Segmented
            label="Caption position"
            options={POSITIONS}
            value={captions.position}
            disabled={!captions.enabled}
            onChange={(position) => update({ position })}
          />
        </div>
        <CaptionStyleControls
          captions={captions}
          accent={project.style.accentColor}
          disabled={!captions.enabled}
          onChange={update}
        />
      </Panel>
    </section>
  );
}
