import { useMemo, useRef, type PointerEvent as ReactPointerEvent } from "react";
import { Clock } from "lucide-react";
import type { ProjectEDL } from "../types/edl";
import { computeEditedDuration } from "../engine/playback";
import { clamp, formatClock } from "../lib/format";

interface TimelineBarProps {
  project: ProjectEDL;
  currentTime: number;
  onSeek: (t: number) => void;
}

const MAX_BUCKETS = 420;

export default function TimelineBar({
  project,
  currentTime,
  onSeek,
}: TimelineBarProps) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const draggingRef = useRef(false);

  const duration = Math.max(0.001, project.source.duration);
  const editedDuration = useMemo(
    () => computeEditedDuration(project.source.duration, project.cuts),
    [project.source.duration, project.cuts],
  );

  const peaks = useMemo(() => {
    const source = project.waveform.peaks;
    if (source.length === 0) return [] as number[];
    if (source.length <= MAX_BUCKETS) return source;
    const buckets = new Array<number>(MAX_BUCKETS).fill(0);
    for (let i = 0; i < source.length; i += 1) {
      const bucket = Math.floor((i / source.length) * MAX_BUCKETS);
      if (source[i] > buckets[bucket]) buckets[bucket] = source[i];
    }
    return buckets;
  }, [project.waveform.peaks]);

  function timeFromPointer(event: ReactPointerEvent<HTMLDivElement>): number {
    const el = trackRef.current;
    if (!el) return 0;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0) return 0;
    const ratio = clamp((event.clientX - rect.left) / rect.width, 0, 1);
    return ratio * project.source.duration;
  }

  function handlePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    draggingRef.current = true;
    event.currentTarget.setPointerCapture(event.pointerId);
    onSeek(timeFromPointer(event));
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    if (!draggingRef.current) return;
    onSeek(timeFromPointer(event));
  }

  function handlePointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    draggingRef.current = false;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  }

  const playheadPct = clamp(currentTime / duration, 0, 1) * 100;

  return (
    <footer className="shrink-0 border-t border-zinc-800/80 bg-zinc-950/95 px-4 pt-2 pb-3">
      <div className="flex items-center justify-between px-1 mb-1.5 text-[10px] text-zinc-500">
        <span className="flex items-center gap-1.5">
          <Clock className="h-3 w-3" />
          Timeline
        </span>
        <span className="tabular-nums">
          Raw {formatClock(project.source.duration)} · Edited{" "}
          {formatClock(editedDuration)}
        </span>
      </div>

      <div
        ref={trackRef}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        className="relative h-20 w-full rounded-xl border border-zinc-800/80 bg-zinc-900/60 overflow-hidden cursor-ew-resize select-none touch-none"
      >
        {/* Waveform */}
        {peaks.length > 0 ? (
          <svg
            viewBox={`0 0 1000 100`}
            preserveAspectRatio="none"
            className="absolute inset-0 h-full w-full pointer-events-none"
            aria-hidden="true"
          >
            <defs>
              <linearGradient id="waveGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="rgba(129,140,248,0.85)" />
                <stop offset="100%" stopColor="rgba(99,102,241,0.35)" />
              </linearGradient>
            </defs>
            {peaks.map((peak, index) => {
              const normalized = clamp(peak, 0, 1);
              const height = Math.max(2, normalized * 88);
              const barWidth = Math.max(0.6, (1000 / peaks.length) * 0.62);
              const x = (index / peaks.length) * 1000;
              const y = (100 - height) / 2;
              return (
                <rect
                  key={index}
                  x={x}
                  y={y}
                  width={barWidth}
                  height={height}
                  rx={barWidth / 2}
                  fill="url(#waveGrad)"
                />
              );
            })}
          </svg>
        ) : (
          <div className="absolute inset-0 flex items-center justify-center text-[10px] text-zinc-600 pointer-events-none">
            No audio waveform
          </div>
        )}

        {/* Cut overlays */}
        {project.cuts
          .filter((cut) => cut.enabled && cut.end > cut.start)
          .map((cut) => {
            const left = clamp(cut.start / duration, 0, 1) * 100;
            const width = clamp((cut.end - cut.start) / duration, 0, 1) * 100;
            return (
              <div
                key={cut.id}
                title={`${cut.reason} cut · ${(cut.end - cut.start).toFixed(1)}s`}
                className="absolute top-0 bottom-0 bg-rose-500/25 border-x border-rose-400/40 pointer-events-none"
                style={{ left: `${left}%`, width: `${Math.max(width, 0.15)}%` }}
              />
            );
          })}

        {/* Zoom keyframe pills */}
        {project.zoomKeyframes.map((kf) => {
          const left = clamp(kf.start / duration, 0, 1) * 100;
          const width =
            clamp((kf.end - kf.start) / duration, 0, 1) * 100;
          const isManual = kf.source === "manual";
          return (
            <button
              key={kf.id}
              type="button"
              title={`${isManual ? "Manual" : "Auto"} zoom · ${kf.scale.toFixed(2)}× · click to jump`}
              onPointerDown={(event) => event.stopPropagation()}
              onClick={(event) => {
                event.stopPropagation();
                onSeek(kf.start);
              }}
              className={`absolute top-1.5 z-10 h-4 rounded-full border px-1.5 text-[9px] font-semibold leading-none text-white shadow transition hover:brightness-125 ${
                isManual
                  ? "bg-cyan-500/80 border-cyan-300/60"
                  : "bg-indigo-500/80 border-indigo-300/60"
              } ${kf.enabled ? "" : "opacity-35"}`}
              style={{
                left: `${left}%`,
                width: `${Math.max(width, 1.2)}%`,
              }}
            >
              <span className="pointer-events-none">
                {kf.scale.toFixed(1)}×
              </span>
            </button>
          );
        })}

        {/* Playhead */}
        <div
          className="absolute top-0 bottom-0 z-20 w-px bg-white pointer-events-none shadow-[0_0_8px_rgba(255,255,255,0.7)]"
          style={{ left: `${playheadPct}%` }}
        >
          <div className="absolute -top-0.5 left-1/2 -translate-x-1/2 h-2.5 w-2.5 rounded-full bg-white shadow" />
        </div>
      </div>
    </footer>
  );
}
