import { Play, Scissors, X, ZoomIn } from "lucide-react";
import { formatPrecise } from "../lib/format";
import type { TimeRange } from "../lib/timeline";
import TimelineFloat, { FLOAT_BUTTON_CLASS } from "./TimelineFloat";

interface TimelineRangeBarProps {
  range: TimeRange;
  x: number;
  viewportWidth: number;
  onCut: () => void;
  onZoom: () => void;
  onPlay: () => void;
  onClear: () => void;
}

/** Actions for the selected range: cut it, zoom over it, play it or clear it. */
export default function TimelineRangeBar({
  range,
  x,
  viewportWidth,
  onCut,
  onZoom,
  onPlay,
  onClear,
}: TimelineRangeBarProps) {
  return (
    <TimelineFloat
      x={x}
      viewportWidth={viewportWidth}
      role="toolbar"
      label="Selected range"
      className="origin-pop pointer-events-auto bottom-1.5 flex [--origin:50%_100%] items-center gap-0.5 rounded-lg border border-zinc-700 bg-zinc-950 py-0.5 pl-2 pr-0.5 text-[10.5px] tabular-nums text-zinc-300 shadow-lg"
    >
      <span className="mr-1 hidden whitespace-nowrap sm:inline">
        {formatPrecise(range.start)} – {formatPrecise(range.end)}
      </span>
      <button
        type="button"
        onClick={onCut}
        title="Cut this range out of the video"
        className={FLOAT_BUTTON_CLASS}
      >
        <Scissors className="h-3 w-3" />
        Cut
      </button>
      <button
        type="button"
        onClick={onZoom}
        title="Add a zoom keyframe over this range"
        className={FLOAT_BUTTON_CLASS}
      >
        <ZoomIn className="h-3 w-3" />
        Zoom
      </button>
      <button
        type="button"
        onClick={onPlay}
        title="Play this range once"
        className={FLOAT_BUTTON_CLASS}
      >
        <Play className="h-3 w-3" />
        Play
      </button>
      <button
        type="button"
        onClick={onClear}
        aria-label="Clear range"
        title="Clear range (Esc)"
        className={FLOAT_BUTTON_CLASS}
      >
        <X className="h-3 w-3" />
      </button>
    </TimelineFloat>
  );
}
