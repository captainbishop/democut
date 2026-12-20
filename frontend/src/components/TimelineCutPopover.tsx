import { RotateCcw } from "lucide-react";
import type { CutSegment } from "../types/edl";
import { formatPrecise } from "../lib/format";
import TimelineFloat, { FLOAT_BUTTON_CLASS } from "./TimelineFloat";

interface TimelineCutPopoverProps {
  cut: CutSegment;
  x: number;
  viewportWidth: number;
  onRestore: () => void;
}

/** Time range and Restore button for the selected cut. */
export default function TimelineCutPopover({
  cut,
  x,
  viewportWidth,
  onRestore,
}: TimelineCutPopoverProps) {
  return (
    <TimelineFloat
      x={x}
      viewportWidth={viewportWidth}
      role="group"
      label="Selected cut"
      className="origin-pop pointer-events-auto bottom-1.5 flex [--origin:50%_100%] items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-950 py-0.5 pl-2 pr-0.5 text-[10.5px] tabular-nums text-zinc-300 shadow-lg"
    >
      <span className="whitespace-nowrap">
        {formatPrecise(cut.start)} – {formatPrecise(cut.end)}
      </span>
      <button
        type="button"
        onClick={onRestore}
        title="Restore this section (Delete)"
        className={FLOAT_BUTTON_CLASS}
      >
        <RotateCcw className="h-3 w-3" />
        Restore
      </button>
    </TimelineFloat>
  );
}
