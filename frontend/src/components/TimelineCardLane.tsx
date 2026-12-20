import {
  useRef,
  type KeyboardEvent as ReactKeyboardEvent,
  type MutableRefObject,
  type PointerEvent as ReactPointerEvent,
} from "react";
import type { ProjectEDL } from "../types/edl";
import {
  cardText,
  moveTitleCard,
  removeTitleCard,
  resizeTitleCard,
  type TitleCard,
} from "../engine/titleCards";
import { selectCard, useSelectedCard } from "../lib/cardSession";
import { clamp, formatPrecise } from "../lib/format";
import {
  SNAP_DISTANCE_PX,
  collectSnapPoints,
  snapSpan,
  snapTime,
} from "../lib/timeline";

interface TimelineCardLaneProps {
  project: ProjectEDL;
  duration: number;
  pxPerSec: number;
  currentTime: number;
  /** True while a card is being dragged, so the timeline does not scroll itself. */
  draggingRef: MutableRefObject<boolean>;
  onSeek: (t: number) => void;
  /** Bring the Cards section into view. */
  onOpen: (id: string) => void;
  onUpdate: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
  onPreviewEdit: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
  onCommitEdit: (beforeDrag: ProjectEDL, afterDrag: ProjectEDL) => void;
  onSnapGuide: (time: number | null) => void;
  onReadout: (readout: { time: number; text: string } | null) => void;
  onAnnounce: (text: string) => void;
}

type DragMode = "move" | "start" | "end";

interface CardDrag {
  id: string;
  mode: DragMode;
  before: ProjectEDL;
  after: ProjectEDL;
  originX: number;
  grabOffset: number;
  moved: boolean;
  snapPoints: number[];
}

const DRAG_THRESHOLD_PX = 4;
const NUDGE = 0.1;
const NUDGE_LARGE = 1;

function describe(card: TitleCard): string {
  return `${formatPrecise(card.start)} to ${formatPrecise(card.start + card.duration)}`;
}

/** Title cards as blocks on their own lane: drag to move, drag an edge to resize. */
export default function TimelineCardLane({
  project,
  duration,
  pxPerSec,
  currentTime,
  draggingRef,
  onSeek,
  onOpen,
  onUpdate,
  onPreviewEdit,
  onCommitEdit,
  onSnapGuide,
  onReadout,
  onAnnounce,
}: TimelineCardLaneProps) {
  const laneRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<CardDrag | null>(null);
  const selectedId = useSelectedCard();
  const cards = project.cards ?? [];

  function timeFromClientX(clientX: number): number {
    const rect = laneRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return 0;
    return clamp((clientX - rect.left) / rect.width, 0, 1) * duration;
  }

  function snapPointsFor(cardId: string): number[] {
    const points = new Set(collectSnapPoints(project));
    for (const card of cards) {
      if (card.id === cardId || !card.enabled) continue;
      points.add(card.start);
      points.add(card.start + card.duration);
    }
    return [...points].sort((a, b) => a - b);
  }

  function activate(card: TitleCard) {
    selectCard(card.id);
    onOpen(card.id);
    // Land where the words have arrived, not on the first empty frame.
    onSeek(card.start + Math.min(1.2, card.duration * 0.4));
  }

  function handlePointerDown(
    event: ReactPointerEvent<HTMLButtonElement>,
    card: TitleCard,
  ) {
    if (event.button !== 0) return;
    event.stopPropagation();
    const handle = (event.target as HTMLElement).closest<HTMLElement>(
      "[data-card-handle]",
    )?.dataset.cardHandle;
    dragRef.current = {
      id: card.id,
      mode: handle === "start" ? "start" : handle === "end" ? "end" : "move",
      before: project,
      after: project,
      originX: event.clientX,
      grabOffset: timeFromClientX(event.clientX) - card.start,
      moved: false,
      snapPoints: snapPointsFor(card.id),
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function handlePointerMove(
    event: ReactPointerEvent<HTMLButtonElement>,
    card: TitleCard,
  ) {
    const drag = dragRef.current;
    if (!drag || drag.id !== card.id) return;
    event.stopPropagation();
    if (!drag.moved) {
      if (Math.abs(event.clientX - drag.originX) <= DRAG_THRESHOLD_PX) return;
      drag.moved = true;
      draggingRef.current = true;
      selectCard(card.id);
    }
    const origin = drag.before.cards?.find((item) => item.id === drag.id);
    if (!origin) return;
    // Holding Alt turns snapping off, as it does for cuts and chapters.
    const tolerance = event.altKey || pxPerSec <= 0 ? 0 : SNAP_DISTANCE_PX / pxPerSec;
    const pointer = timeFromClientX(event.clientX);
    let guide: number | null = null;
    let after: ProjectEDL;
    if (drag.mode === "move") {
      const snapped = snapSpan(
        pointer - drag.grabOffset,
        origin.duration,
        drag.snapPoints,
        tolerance,
        [currentTime],
      );
      guide = snapped.guide;
      after = moveTitleCard(drag.before, drag.id, snapped.start, false);
    } else {
      const snapped = snapTime(pointer, drag.snapPoints, tolerance, [currentTime]);
      guide = snapped.snapped ? snapped.time : null;
      after = resizeTitleCard(drag.before, drag.id, drag.mode, snapped.time);
    }
    drag.after = after;
    const now = after.cards?.find((item) => item.id === drag.id) ?? origin;
    onSnapGuide(guide);
    onReadout({
      time: drag.mode === "end" ? now.start + now.duration : now.start,
      text:
        drag.mode === "move"
          ? formatPrecise(now.start)
          : `${describe(now)} · ${now.duration.toFixed(1)}s`,
    });
    const nextCards = after.cards;
    onPreviewEdit((edl) => ({ ...edl, cards: nextCards }));
  }

  function handlePointerUp(
    event: ReactPointerEvent<HTMLButtonElement>,
    card: TitleCard,
  ) {
    const drag = dragRef.current;
    if (!drag || drag.id !== card.id) return;
    event.stopPropagation();
    dragRef.current = null;
    draggingRef.current = false;
    onSnapGuide(null);
    onReadout(null);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    if (drag.moved) {
      const sorted = [...(drag.after.cards ?? [])].sort((a, b) => a.start - b.start);
      onCommitEdit(drag.before, { ...drag.before, cards: sorted });
      const now = sorted.find((item) => item.id === drag.id);
      if (now) onAnnounce(`Title card now runs ${describe(now)}.`);
    } else if (event.type !== "pointercancel") {
      activate(card);
    }
    event.currentTarget.focus();
  }

  function handleKeyDown(
    event: ReactKeyboardEvent<HTMLButtonElement>,
    card: TitleCard,
  ) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      event.stopPropagation();
      onUpdate((edl) => removeTitleCard(edl, card.id));
      if (selectedId === card.id) selectCard(null);
      onAnnounce("Title card removed.");
    } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      event.stopPropagation();
      const step = event.shiftKey ? NUDGE_LARGE : NUDGE;
      const start = card.start + (event.key === "ArrowLeft" ? -step : step);
      onUpdate((edl) => moveTitleCard(edl, card.id, start));
    }
  }

  return (
    <div
      ref={laneRef}
      role="group"
      aria-label="Title cards"
      className="relative mt-1 h-6 w-full select-none overflow-hidden rounded-lg border border-zinc-800/80 bg-zinc-900/40 touch-none pointer-coarse:h-9"
    >
      {cards.map((card) => {
        const left = clamp(card.start / duration, 0, 1) * 100;
        const width = clamp(card.duration / duration, 0, 1) * 100;
        const isSelected = selectedId === card.id;
        const label = cardText(card) || "Title card";
        return (
          <button
            key={card.id}
            type="button"
            data-timeline-card={card.id}
            title={`${label} · ${describe(card)}`}
            aria-label={`Title card: ${label}, ${describe(card)}`}
            aria-pressed={isSelected}
            onMouseDown={(event) => event.preventDefault()}
            onPointerDown={(event) => handlePointerDown(event, card)}
            onPointerMove={(event) => handlePointerMove(event, card)}
            onPointerUp={(event) => handlePointerUp(event, card)}
            onPointerCancel={(event) => handlePointerUp(event, card)}
            onClick={(event) => {
              event.stopPropagation();
              // Pointer presses are handled on release, so a click only gets
              // this far when it comes from the keyboard.
              if (event.detail === 0) activate(card);
            }}
            onKeyDown={(event) => handleKeyDown(event, card)}
            className={`group absolute top-0.5 bottom-0.5 flex min-w-4 cursor-grab touch-none items-center overflow-hidden rounded-md border px-2.5 text-left text-[10px] font-medium leading-none outline-none active:cursor-grabbing focus-visible:ring-2 focus-visible:ring-zinc-50 ${
              isSelected
                ? "z-[2] border-violet-300 bg-violet-500/45 text-zinc-50"
                : "border-violet-400/40 bg-violet-500/20 text-zinc-200 hover:bg-violet-500/30"
            } ${card.enabled ? "" : "opacity-40"}`}
            style={{ left: `${left}%`, width: `${width}%` }}
          >
            <span
              data-card-handle="start"
              className="absolute inset-y-0 left-0 w-2 cursor-ew-resize pointer-coarse:w-3.5"
            >
              <span className="absolute inset-y-1 left-0.5 w-0.5 rounded-full bg-violet-200/0 group-hover:bg-violet-200/70" />
            </span>
            <span className="pointer-events-none truncate">{label}</span>
            <span
              data-card-handle="end"
              className="absolute inset-y-0 right-0 w-2 cursor-ew-resize pointer-coarse:w-3.5"
            >
              <span className="absolute inset-y-1 right-0.5 w-0.5 rounded-full bg-violet-200/0 group-hover:bg-violet-200/70" />
            </span>
          </button>
        );
      })}
      <div
        className="pointer-events-none absolute inset-y-0 z-[3] w-px bg-zinc-50/70"
        style={{ left: `${clamp(currentTime / duration, 0, 1) * 100}%` }}
      />
    </div>
  );
}
