import {
  useRef,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { tiltRelease, tiltTrack } from "./motion/hooks";
import { formatPrecise } from "../lib/format";
import type { RangeEdge } from "../lib/timeline";

interface TimelineEdgeHandleProps {
  edge: RangeEdge;
  label: string;
  value: number;
  min: number;
  max: number;
  /** Sit just outside the edge, for spans too narrow to hold both handles. */
  outside: boolean;
  active: boolean;
  gripClass: string;
  onDragStart: () => void;
  onDrag: (clientX: number, altKey: boolean) => void;
  onDragEnd: () => void;
  onNudge: (delta: number) => void;
}

const NUDGE_STEP = 0.1;
const NUDGE_STEP_LARGE = 1;

/** Draggable edge of a cut or range. Arrow keys move it when focused. */
export default function TimelineEdgeHandle({
  edge,
  label,
  value,
  min,
  max,
  outside,
  active,
  gripClass,
  onDragStart,
  onDrag,
  onDragEnd,
  onNudge,
}: TimelineEdgeHandleProps) {
  const gripRef = useRef<HTMLDivElement | null>(null);

  function handlePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    onDragStart();
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
    event.stopPropagation();
    tiltTrack(gripRef.current, event.clientX);
    onDrag(event.clientX, event.altKey);
  }

  function handlePointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
    event.stopPropagation();
    event.currentTarget.releasePointerCapture(event.pointerId);
    tiltRelease(gripRef.current);
    onDragEnd();
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    event.preventDefault();
    event.stopPropagation();
    const step = event.shiftKey ? NUDGE_STEP_LARGE : NUDGE_STEP;
    onNudge(event.key === "ArrowLeft" ? -step : step);
  }

  const position =
    edge === "start"
      ? outside
        ? "right-full rounded-l-md"
        : "left-0"
      : outside
        ? "left-full rounded-r-md"
        : "right-0";

  return (
    <div
      role="slider"
      tabIndex={0}
      aria-label={label}
      aria-orientation="horizontal"
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
      aria-valuetext={formatPrecise(value)}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
      onKeyDown={handleKeyDown}
      // Wider than it looks, so it can be caught without pixel hunting.
      className={`group/edge pointer-events-auto absolute top-0 bottom-0 z-[9] flex w-3 cursor-ew-resize touch-none items-center justify-center outline-none after:absolute after:-inset-x-1.5 after:inset-y-0 after:content-[''] focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-50 pointer-coarse:after:-inset-x-4 ${position} ${
        active ? "bg-zinc-50/20" : "hover:bg-zinc-50/10"
      }`}
    >
      <div
        ref={gripRef}
        className={`h-6 w-[3px] origin-top rounded-full transition-transform group-hover/edge:scale-y-110 pointer-coarse:h-9 pointer-coarse:w-1 ${gripClass}`}
      />
    </div>
  );
}
