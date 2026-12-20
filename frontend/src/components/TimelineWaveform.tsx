import { memo } from "react";
import { clamp } from "../lib/format";

interface TimelineWaveformProps {
  peaks: number[];
}

function TimelineWaveform({ peaks }: TimelineWaveformProps) {
  if (peaks.length === 0) {
    return (
      <div className="absolute inset-0 flex items-center justify-center text-[10px] text-zinc-600 pointer-events-none">
        No audio waveform
      </div>
    );
  }
  const barWidth = Math.max(0.15, (1000 / peaks.length) * 0.62);
  return (
    <svg
      viewBox="0 0 1000 100"
      preserveAspectRatio="none"
      className="absolute inset-0 h-full w-full pointer-events-none"
      aria-hidden="true"
    >
      {peaks.map((peak, index) => {
        const height = Math.max(2, clamp(peak, 0, 1) * 88);
        return (
          <rect
            key={index}
            x={(index / peaks.length) * 1000}
            y={(100 - height) / 2}
            width={barWidth}
            height={height}
            rx={barWidth / 2}
            fill="rgba(161, 161, 170, 0.55)"
          />
        );
      })}
    </svg>
  );
}

export default memo(TimelineWaveform);
