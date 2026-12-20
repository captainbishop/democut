import { memo, useMemo } from "react";
import type { PointerTrack } from "../types/edl";
import { clickEvents } from "../engine/pointer";
import { clamp, formatPrecise } from "../lib/format";

interface TimelineClickTicksProps {
  track: PointerTrack | null | undefined;
  duration: number;
  onSeek: (t: number) => void;
}

/** A tick along the bottom of the track for each recorded click. Clicking one jumps there. */
function TimelineClickTicks({ track, duration, onSeek }: TimelineClickTicksProps) {
  const clicks = useMemo(() => clickEvents(track), [track]);
  if (clicks.length === 0 || duration <= 0) return null;
  return (
    <>
      {clicks.map((click, index) => {
        const label = `Click at ${formatPrecise(click.t)}`;
        return (
          <button
            key={`${click.t}-${index}`}
            type="button"
            data-click-tick
            title={label}
            aria-label={label}
            // The track scrubs on a press, so the press stops here.
            onPointerDown={(event) => event.stopPropagation()}
            onMouseDown={(event) => event.preventDefault()}
            onClick={(event) => {
              event.stopPropagation();
              onSeek(click.t);
            }}
            className="group absolute bottom-0 z-[11] flex h-4 w-3 -translate-x-1/2 after:absolute after:-inset-x-1 after:-top-1.5 after:bottom-0 after:content-[''] pointer-coarse:after:-inset-x-2.5 pointer-coarse:after:-top-6 cursor-pointer items-end justify-center rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-50"
            style={{ left: `${clamp(click.t / duration, 0, 1) * 100}%` }}
          >
            <span className="pointer-events-none h-1.5 w-0.5 rounded-full bg-zinc-300/70 transition-[height,background-color] group-hover:h-3 group-hover:bg-zinc-50" />
          </button>
        );
      })}
    </>
  );
}

export default memo(TimelineClickTicks);
