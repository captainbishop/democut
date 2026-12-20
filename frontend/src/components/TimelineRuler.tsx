import { memo } from "react";
import { clamp, formatClock, formatPrecise } from "../lib/format";

interface TimelineRulerProps {
  ticks: number[];
  step: number;
  duration: number;
}

function TimelineRuler({ ticks, step, duration }: TimelineRulerProps) {
  return (
    <div className="relative mb-1 h-3.5 mx-0.5 select-none touch-pan-x">
      {ticks.map((tick) => {
        const pct = clamp(tick / duration, 0, 1) * 100;
        const transform =
          pct <= 0.01
            ? "none"
            : pct >= 99.99
              ? "translateX(-100%)"
              : "translateX(-50%)";
        return (
          <div
            key={tick}
            className="absolute top-0"
            style={{ left: `${pct}%`, transform }}
          >
            <span className="text-[9.5px] leading-none tabular-nums text-zinc-600">
              {step < 1 ? formatPrecise(tick) : formatClock(tick)}
            </span>
          </div>
        );
      })}
    </div>
  );
}

export default memo(TimelineRuler);
