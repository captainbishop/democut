import { useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { Clock, Plus } from "lucide-react";
import type { ProjectEDL, ZoomKeyframe } from "../types/edl";
import { computeEditedDuration } from "../engine/playback";
import { clamp, formatClock, formatPrecise } from "../lib/format";

interface TimelineBarProps {
  project: ProjectEDL;
  currentTime: number;
  selectedZoomId: string | null;
  onSeek: (t: number) => void;
  onSelectZoom: (id: string) => void;
  onSelectChapter: (id: string) => void;
  onPreviewZoom: (id: string, start: number, end: number) => void;
  onCommitZoom: (
    beforeDrag: ProjectEDL,
    id: string,
    start: number,
    end: number,
  ) => void;
  onAddZoomAtPlayhead: () => void;
}

const MAX_BUCKETS = 420;
/** Minimum zoom window length in seconds. */
const MIN_ZOOM_WINDOW = 0.4;
/** Pointer travel (in timeline seconds) before a press counts as a drag. */
const DRAG_THRESHOLD_S = 0.02;
const RULER_STEPS = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300];

type ZoomDragMode = "start" | "end" | "move";

interface ZoomDragInfo {
  id: string;
  mode: ZoomDragMode;
  windowLength: number;
  grabOffset: number;
  originTime: number;
  moved: boolean;
  lastStart: number;
  lastEnd: number;
  before: ProjectEDL;
}

const round3 = (value: number) => Math.round(value * 1000) / 1000;

export default function TimelineBar({
  project,
  currentTime,
  selectedZoomId,
  onSeek,
  onSelectZoom,
  onSelectChapter,
  onPreviewZoom,
  onCommitZoom,
  onAddZoomAtPlayhead,
}: TimelineBarProps) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const draggingRef = useRef(false);
  const [scrubbing, setScrubbing] = useState(false);
  const [hoverTime, setHoverTime] = useState<number | null>(null);

  const zoomDragRef = useRef<ZoomDragInfo | null>(null);
  const [zoomDragView, setZoomDragView] = useState<{
    id: string;
    mode: ZoomDragMode;
  } | null>(null);

  const duration = Math.max(0.001, project.source.duration);
  const silenceMode = project.style.silenceMode ?? "cut";
  const silenceSpeed = project.style.silenceSpeed ?? 2.5;
  const editedDuration = useMemo(
    () =>
      computeEditedDuration(
        project.source.duration,
        project.cuts,
        silenceMode,
        silenceSpeed,
      ),
    [project.source.duration, project.cuts, silenceMode, silenceSpeed],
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

  const rulerStep = useMemo(() => {
    const target = duration / 10;
    return RULER_STEPS.find((step) => step >= target) ?? 600;
  }, [duration]);

  const rulerTicks = useMemo(() => {
    const ticks: number[] = [];
    const count = Math.floor(duration / rulerStep + 1e-6);
    for (let i = 0; i <= count; i += 1) ticks.push(round3(i * rulerStep));
    return ticks;
  }, [duration, rulerStep]);

  const chaptersSorted = useMemo(
    () => [...(project.chapters ?? [])].sort((a, b) => a.time - b.time),
    [project.chapters],
  );

  function timeFromClientX(clientX: number): number {
    const el = trackRef.current;
    if (!el) return 0;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0) return 0;
    const ratio = clamp((clientX - rect.left) / rect.width, 0, 1);
    return ratio * duration;
  }

  function timeFromPointer(event: ReactPointerEvent<HTMLElement>): number {
    return timeFromClientX(event.clientX);
  }

  function handlePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    draggingRef.current = true;
    setScrubbing(true);
    event.currentTarget.setPointerCapture(event.pointerId);
    onSeek(timeFromPointer(event));
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const t = timeFromPointer(event);
    setHoverTime(t);
    if (!draggingRef.current) return;
    onSeek(t);
  }

  function handlePointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    draggingRef.current = false;
    setScrubbing(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  }

  function handleZoomPointerDown(
    event: ReactPointerEvent<HTMLDivElement>,
    kf: ZoomKeyframe,
  ) {
    if (event.button !== 0) return;
    event.stopPropagation();
    setHoverTime(null);
    const handleEl = (event.target as HTMLElement).closest<HTMLElement>(
      "[data-zoom-handle]",
    );
    const handleKind = handleEl?.dataset.zoomHandle;
    const mode: ZoomDragMode =
      handleKind === "start" ? "start" : handleKind === "end" ? "end" : "move";
    const t = timeFromPointer(event);
    zoomDragRef.current = {
      id: kf.id,
      mode,
      windowLength: kf.end - kf.start,
      grabOffset: mode === "move" ? t - kf.start : 0,
      originTime: t,
      moved: false,
      lastStart: kf.start,
      lastEnd: kf.end,
      before: project,
    };
    setZoomDragView({ id: kf.id, mode });
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function handleZoomPointerMove(
    event: ReactPointerEvent<HTMLDivElement>,
    kf: ZoomKeyframe,
  ) {
    const drag = zoomDragRef.current;
    if (!drag || drag.id !== kf.id) return;
    event.stopPropagation();
    const t = timeFromPointer(event);
    if (!drag.moved) {
      if (Math.abs(t - drag.originTime) <= DRAG_THRESHOLD_S) return;
      drag.moved = true;
    }
    let start = kf.start;
    let end = kf.end;
    if (drag.mode === "start") {
      start = clamp(t, 0, kf.end - MIN_ZOOM_WINDOW);
    } else if (drag.mode === "end") {
      end = clamp(t, kf.start + MIN_ZOOM_WINDOW, duration);
    } else {
      start = clamp(t - drag.grabOffset, 0, duration - drag.windowLength);
      end = start + drag.windowLength;
    }
    drag.lastStart = round3(start);
    drag.lastEnd = round3(end);
    onPreviewZoom(kf.id, drag.lastStart, drag.lastEnd);
  }

  function handleZoomPointerUp(
    event: ReactPointerEvent<HTMLDivElement>,
    kf: ZoomKeyframe,
  ) {
    const drag = zoomDragRef.current;
    if (!drag || drag.id !== kf.id) return;
    event.stopPropagation();
    zoomDragRef.current = null;
    setZoomDragView(null);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    if (drag.moved) {
      // Collapse the whole drag into a single undo step.
      onCommitZoom(drag.before, kf.id, drag.lastStart, drag.lastEnd);
    } else {
      onSeek(kf.start);
      onSelectZoom(kf.id);
    }
  }

  function handleZoomKeyDown(
    event: React.KeyboardEvent<HTMLDivElement>,
    kf: ZoomKeyframe,
  ) {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    event.stopPropagation();
    onSeek(kf.start);
    onSelectZoom(kf.id);
  }

  const playheadPct = clamp(currentTime / duration, 0, 1) * 100;
  const hoverPct =
    hoverTime !== null ? clamp(hoverTime / duration, 0, 1) * 100 : 0;
  const showHover =
    hoverTime !== null && zoomDragView === null && !scrubbing;

  return (
    <footer className="shrink-0 border-t border-zinc-800/80 bg-zinc-950/95 px-4 pt-2 pb-3">
      <div className="flex items-center justify-between px-1 mb-1.5 text-[10px] text-zinc-500">
        <span className="flex items-center gap-1.5">
          <Clock className="h-3 w-3" />
          Timeline
        </span>
        <div className="flex items-center gap-2">
          <span className="tabular-nums">
            Raw {formatClock(project.source.duration)} · Edited{" "}
            {formatClock(editedDuration)}
          </span>
          <button
            type="button"
            onClick={onAddZoomAtPlayhead}
            title="Add zoom keyframe at playhead (Z)"
            className="studio-btn flex items-center gap-1 rounded-md border border-zinc-800 bg-zinc-900/50 px-2 py-1 text-[10px] font-medium text-zinc-300 hover:border-zinc-700 hover:bg-zinc-800 hover:text-zinc-100 transition-colors"
          >
            <Plus className="h-3 w-3" />
            Zoom
          </button>
        </div>
      </div>

      {/* Time ruler */}
      <div className="relative mb-1 h-3.5 mx-0.5 select-none pointer-events-none">
        {rulerTicks.map((tick) => {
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
                {rulerStep < 1 ? formatPrecise(tick) : formatClock(tick)}
              </span>
            </div>
          );
        })}
      </div>

      <div
        ref={trackRef}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onPointerLeave={() => setHoverTime(null)}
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
                  fill="rgba(161, 161, 170, 0.55)"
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
            const fastForward =
              silenceMode === "speedup" && cut.reason === "silence";
            return (
              <div
                key={cut.id}
                title={
                  fastForward
                    ? `${cut.reason} ${silenceSpeed}× · ${(cut.end - cut.start).toFixed(1)}s`
                    : `${cut.reason} cut · ${(cut.end - cut.start).toFixed(1)}s`
                }
                className={`absolute top-0 bottom-0 pointer-events-none border-x ${
                  fastForward
                    ? "bg-amber-400/20 border-amber-400/40"
                    : "bg-rose-500/20 border-rose-400/30"
                }`}
                style={{ left: `${left}%`, width: `${Math.max(width, 0.15)}%` }}
              />
            );
          })}

        {/* Hover scrub hairline */}
        {showHover && (
          <div
            className="pointer-events-none absolute top-0 bottom-0 z-[8] w-px bg-zinc-50/35"
            style={{ left: `${hoverPct}%` }}
          >
            <div className="absolute top-1 left-0 -translate-x-1/2 whitespace-nowrap rounded-md border border-zinc-600 bg-zinc-900 px-1.5 py-0.5 text-[9.5px] font-medium tabular-nums text-zinc-100 shadow-md">
              {formatPrecise(hoverTime ?? 0)}
            </div>
          </div>
        )}

        {/* Zoom keyframe pills — draggable edges & body */}
        {project.zoomKeyframes.map((kf) => {
          const left = clamp(kf.start / duration, 0, 1) * 100;
          const width =
            clamp((kf.end - kf.start) / duration, 0, 1) * 100;
          const isManual = kf.source === "manual";
          const isSelected = selectedZoomId === kf.id;
          const dragView =
            zoomDragView !== null && zoomDragView.id === kf.id
              ? zoomDragView
              : null;
          const isDragging = dragView !== null;
          const dragMode = dragView !== null ? dragView.mode : null;
          return (
            <div
              key={kf.id}
              role="button"
              tabIndex={0}
              aria-label={`${isManual ? "Manual" : "Auto"} zoom ${formatPrecise(kf.start)} to ${formatPrecise(kf.end)}`}
              onPointerDown={(event) => handleZoomPointerDown(event, kf)}
              onPointerMove={(event) => handleZoomPointerMove(event, kf)}
              onPointerUp={(event) => handleZoomPointerUp(event, kf)}
              onPointerCancel={(event) => handleZoomPointerUp(event, kf)}
              onKeyDown={(event) => handleZoomKeyDown(event, kf)}
              className={`group absolute top-1.5 z-10 h-4 rounded-full border px-2.5 text-[9px] font-semibold leading-none text-white shadow transition touch-none cursor-grab active:cursor-grabbing ${
                isManual
                  ? "bg-cyan-500/70 border-cyan-300/50"
                  : "bg-zinc-500/90 border-zinc-400/50"
              } ${kf.enabled ? "" : "opacity-35"} ${
                isSelected ? "ring-2 ring-white/70 ring-offset-1 ring-offset-zinc-900" : ""
              } ${isDragging ? "brightness-125 z-20" : "hover:brightness-125"}`}
              style={{
                left: `${left}%`,
                width: `${Math.max(width, 1.6)}%`,
              }}
            >
              {/* Left edge handle */}
              <div
                data-zoom-handle="start"
                className={`absolute left-0 top-0 bottom-0 w-2 flex items-center justify-center rounded-l-full cursor-ew-resize ${
                  dragMode === "start" ? "bg-white/25" : ""
                }`}
              >
                <div
                  className={`h-2 w-0.5 rounded-full transition-colors ${
                    dragMode === "start"
                      ? "bg-white/80"
                      : "bg-white/0 group-hover:bg-zinc-50/60"
                  }`}
                />
              </div>
              {/* Right edge handle */}
              <div
                data-zoom-handle="end"
                className={`absolute right-0 top-0 bottom-0 w-2 flex items-center justify-center rounded-r-full cursor-ew-resize ${
                  dragMode === "end" ? "bg-white/25" : ""
                }`}
              >
                <div
                  className={`h-2 w-0.5 rounded-full transition-colors ${
                    dragMode === "end"
                      ? "bg-white/80"
                      : "bg-white/0 group-hover:bg-zinc-50/60"
                  }`}
                />
              </div>
              {/* Body label */}
              <span className="pointer-events-none absolute inset-0 flex items-center justify-center overflow-hidden tabular-nums">
                {kf.scale.toFixed(1)}×
              </span>
              {/* Live time tooltip while dragging */}
              {isDragging && (
                <div className="pointer-events-none absolute -top-6 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-md border border-zinc-700 bg-zinc-950 px-1.5 py-0.5 text-[9px] font-medium tabular-nums text-zinc-200 shadow-lg z-30">
                  {formatPrecise(kf.start)} – {formatPrecise(kf.end)}
                </div>
              )}
            </div>
          );
        })}

        {/* Chapter markers — clickable diamonds along the top edge */}
        {chaptersSorted.map((ch, index) => {
          if (!ch.enabled) return null;
          const pct = clamp(ch.time / duration, 0, 1) * 100;
          return (
            <button
              key={ch.id}
              type="button"
              title={`${String(index + 1).padStart(2, "0")} · ${ch.title} · ${formatPrecise(ch.time)}`}
              onPointerDown={(event) => event.stopPropagation()}
              onClick={(event) => {
                event.stopPropagation();
                onSeek(
                  Math.min(ch.time + 0.25, ch.time + ch.durationSec / 2),
                );
                onSelectChapter(ch.id);
              }}
              aria-label={`Chapter ${index + 1}: ${ch.title}`}
              className="group absolute top-0 z-[12] flex h-5 w-4 -translate-x-1/2 cursor-pointer touch-none items-start justify-center"
              style={{ left: `${pct}%` }}
            >
              <span className="absolute top-2 bottom-0 w-px bg-indigo-300/25 group-hover:bg-indigo-300/50" />
              <span className="absolute top-0.5 h-1.5 w-1.5 rotate-45 rounded-[1px] bg-zinc-50 shadow-[0_0_5px_rgba(129,140,248,0.9)] group-hover:bg-indigo-200" />
            </button>
          );
        })}

        {/* Playhead */}
        <div
          className="absolute top-0 bottom-0 z-20 w-px bg-zinc-50 pointer-events-none shadow-[0_0_8px_rgba(127,127,127,0.5)]"
          style={{ left: `${playheadPct}%` }}
        >
          <div className="absolute -top-0.5 left-1/2 -translate-x-1/2 h-2.5 w-2.5 rounded-full bg-zinc-50 shadow" />
        </div>
      </div>
    </footer>
  );
}
