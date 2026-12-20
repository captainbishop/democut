import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from "react";
import { CARD_SPREAD, clampIndex, depthPose, landingIndex } from "../../lib/motion/carousel";
import { rubberBand, sampleVelocity, type MotionSample } from "../../lib/motion/spring";
import { useFlip, tiltRelease, tiltTrack } from "./hooks";

export interface DeckItem {
  key: string;
  /** Read out for the card: "Midnight theme". */
  ariaLabel: string;
  /** The short name under the card. */
  caption: ReactNode;
  title?: string;
  selected: boolean;
  /** A note beside the caption, such as "Modified". */
  note?: ReactNode;
  card: ReactNode;
}

interface DepthCarouselProps {
  label: string;
  items: readonly DeckItem[];
  onPick: (key: string) => void;
  disabled?: boolean;
  /** Width of the centre card, as a class: "w-[56%]". */
  cardWidth?: string;
  frameClassName?: (selected: boolean) => string;
}

const DRAG_START_PX = 5;

const FRAME = (selected: boolean) =>
  `block w-full overflow-hidden rounded-lg border transition-colors group-focus-visible:ring-2 group-focus-visible:ring-zinc-300 ${
    selected
      ? "border-zinc-300 ring-1 ring-zinc-300/50"
      : "border-zinc-800 group-hover:border-zinc-600"
  }`;

function Caption({ item }: { item: DeckItem }) {
  return (
    <span className="flex w-full items-center justify-center gap-1 px-0.5">
      <span
        className={`truncate text-[10.5px] leading-tight ${
          item.selected ? "text-zinc-100" : "text-zinc-400"
        }`}
      >
        {item.caption}
      </span>
      {item.note}
    </span>
  );
}

/**
 * A row of cards in depth: the centre one full size, its neighbours
 * smaller, dimmer and behind. Drag, swipe sideways, or use the arrow keys
 * to move along it. A click on a card brings it to the centre and picks it.
 */
export function DepthCarousel({
  label,
  items,
  onPick,
  disabled = false,
  cardWidth = "w-[56%]",
  frameClassName = FRAME,
}: DepthCarouselProps) {
  const selectedIndex = Math.max(
    0,
    items.findIndex((item) => item.selected),
  );
  const [index, setIndex] = useState(selectedIndex);
  // While a drag is on, the fractional position of the centre.
  const [dragPos, setDragPos] = useState<number | null>(null);
  const trackRef = useRef<HTMLDivElement | null>(null);
  const drag = useRef<{
    startX: number;
    startPos: number;
    width: number;
    moved: boolean;
    samples: MotionSample[];
  } | null>(null);
  // A drag ends in a click on whatever card is under the pointer.
  const swallowClick = useRef(false);
  const selectedKey = items[selectedIndex]?.key;

  // Follow a pick made elsewhere, such as a text command.
  useEffect(() => {
    setIndex(selectedIndex);
    // Only the picked card matters, not where it sits on each render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedKey]);

  // Sideways scrolling moves along the row. Up and down is left to the page.
  useEffect(() => {
    const track = trackRef.current;
    if (!track) return;
    let carried = 0;
    const onWheel = (event: WheelEvent) => {
      if (Math.abs(event.deltaX) <= Math.abs(event.deltaY)) return;
      event.preventDefault();
      carried += event.deltaX;
      if (Math.abs(carried) < 48) return;
      const step = carried > 0 ? 1 : -1;
      carried = 0;
      setIndex((current) => clampIndex(current + step, items.length));
    };
    track.addEventListener("wheel", onWheel, { passive: false });
    return () => track.removeEventListener("wheel", onWheel);
  }, [items.length]);

  const position = dragPos ?? index;

  function cardStep(): number {
    const first = trackRef.current?.querySelector<HTMLElement>("[data-depth-card]");
    return Math.max(1, (first?.offsetWidth ?? 120) * CARD_SPREAD);
  }

  function handlePointerDown(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || disabled) return;
    drag.current = {
      startX: event.clientX,
      startPos: index,
      width: cardStep(),
      moved: false,
      samples: [{ t: event.timeStamp, x: event.clientX }],
    };
  }

  function handlePointerMove(event: PointerEvent<HTMLDivElement>) {
    const state = drag.current;
    if (!state) return;
    const dx = event.clientX - state.startX;
    if (!state.moved) {
      if (Math.abs(dx) < DRAG_START_PX) return;
      state.moved = true;
      event.currentTarget.setPointerCapture(event.pointerId);
    }
    state.samples.push({ t: event.timeStamp, x: event.clientX });
    if (state.samples.length > 8) state.samples.shift();
    setDragPos(rubberBand(state.startPos - dx / state.width, 0, items.length - 1, 0.5));
    tiltTrack(trackRef.current?.querySelector<HTMLElement>("[data-depth-lean]") ?? null, event.clientX);
  }

  function handlePointerUp(event: PointerEvent<HTMLDivElement>) {
    const state = drag.current;
    drag.current = null;
    if (!state) return;
    tiltRelease(trackRef.current?.querySelector<HTMLElement>("[data-depth-lean]") ?? null);
    if (!state.moved) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    swallowClick.current = true;
    window.setTimeout(() => {
      swallowClick.current = false;
    }, 0);
    const velocity = -sampleVelocity(state.samples) / state.width;
    setIndex(landingIndex(dragPos ?? index, velocity, items.length));
    setDragPos(null);
  }

  function focusCard(next: number) {
    setIndex(next);
    requestAnimationFrame(() => {
      trackRef.current
        ?.querySelector<HTMLElement>(`[data-depth-card="${next}"]`)
        ?.focus({ preventScroll: true });
    });
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    let next: number;
    if (event.key === "ArrowRight") next = clampIndex(index + 1, items.length);
    else if (event.key === "ArrowLeft") next = clampIndex(index - 1, items.length);
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = items.length - 1;
    else return;
    event.preventDefault();
    focusCard(next);
  }

  return (
    <div role="group" aria-roledescription="carousel" aria-label={label}>
      <div
        ref={trackRef}
        data-dragging={dragPos !== null ? "" : undefined}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onKeyDown={handleKeyDown}
        className="depth-track relative touch-pan-y select-none overflow-hidden [perspective:700px]"
      >
        {/* An unseen card in normal flow gives the row its height. */}
        {items[0] && (
          <span aria-hidden="true" className={`invisible mx-auto flex flex-col gap-1 ${cardWidth}`}>
            <span className={frameClassName(false)}>{items[0].card}</span>
            <Caption item={items[0]} />
          </span>
        )}
        <div data-depth-lean className="depth-lean absolute inset-0 origin-bottom">
          {items.map((item, itemIndex) => {
            const pose = depthPose(itemIndex - position);
            const centre = itemIndex === index;
            const style: CSSProperties = {
              transform: `translateX(calc(-50% + ${(pose.shift * 100).toFixed(2)}%)) rotateY(${pose.turn.toFixed(2)}deg) scale(${pose.scale.toFixed(3)})`,
              opacity: pose.opacity,
              zIndex: pose.layer,
              visibility: pose.visible ? "visible" : "hidden",
            };
            return (
              <button
                key={item.key}
                type="button"
                data-depth-card={itemIndex}
                title={item.title}
                aria-label={item.ariaLabel}
                aria-pressed={item.selected}
                tabIndex={centre ? 0 : -1}
                disabled={disabled}
                onClick={() => {
                  if (swallowClick.current) return;
                  setIndex(itemIndex);
                  onPick(item.key);
                }}
                onFocus={() => {
                  if (drag.current === null) setIndex(itemIndex);
                }}
                style={style}
                className={`depth-card group absolute left-1/2 top-0 flex flex-col gap-1 rounded-lg outline-none disabled:cursor-not-allowed ${cardWidth}`}
              >
                <span data-flip-key={item.key} className={frameClassName(item.selected)}>
                  {item.card}
                </span>
                <Caption item={item} />
              </button>
            );
          })}
        </div>
      </div>
      <div className="mt-1.5 flex items-center justify-center">
        {items.map((item, itemIndex) => (
          <button
            key={item.key}
            type="button"
            tabIndex={-1}
            aria-hidden="true"
            disabled={disabled}
            onClick={() => setIndex(itemIndex)}
            className="group/dot flex h-4 w-3.5 items-center justify-center pointer-coarse:h-7 pointer-coarse:w-5"
          >
            <span
              className={`h-1 rounded-full transition-all duration-200 ${
                itemIndex === index
                  ? "w-3 bg-zinc-200"
                  : "w-1 bg-zinc-700 group-hover/dot:bg-zinc-500"
              }`}
            />
          </button>
        ))}
      </div>
    </div>
  );
}

function readMode(id: string): "deck" | "grid" {
  try {
    return window.localStorage.getItem(`democut-picker-${id}`) === "grid" ? "grid" : "deck";
  } catch {
    return "deck";
  }
}

interface PickerDeckProps extends DepthCarouselProps {
  /** Names the stored choice between the carousel and the grid. */
  id: string;
  /** Classes of the grid shown by "Show all". */
  gridClassName: string;
  /** Sits at the start of the row that holds the "Show all" button. */
  heading?: ReactNode;
}

/**
 * A picker that shows its options as a depth carousel, with a "Show all"
 * button that lays them out as a grid. The cards slide between the two.
 */
export default function PickerDeck({
  id,
  gridClassName,
  heading,
  ...carousel
}: PickerDeckProps) {
  const [mode, setMode] = useState<"deck" | "grid">(() => readMode(id));
  const hostRef = useRef<HTMLDivElement | null>(null);
  useFlip(hostRef, mode);
  const frame = carousel.frameClassName ?? FRAME;

  function toggle() {
    const next = mode === "deck" ? "grid" : "deck";
    setMode(next);
    try {
      window.localStorage.setItem(`democut-picker-${id}`, next);
    } catch {
      // The choice lasts for this visit.
    }
  }

  return (
    <div ref={hostRef} className="space-y-2">
      <div className="flex min-h-6 items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-1.5">{heading}</span>
        <button
          type="button"
          aria-pressed={mode === "grid"}
          aria-label={`Show all: ${carousel.label}`}
          onClick={toggle}
          className="studio-btn link-sweep shrink-0 text-[10.5px] font-medium text-zinc-400 outline-none hover:text-zinc-100 focus-visible:text-zinc-100 pointer-coarse:min-h-10 pointer-coarse:px-1"
        >
          {mode === "grid" ? "Show less" : "Show all"}
        </button>
      </div>
      {mode === "deck" ? (
        <DepthCarousel {...carousel} />
      ) : (
        <div role="group" aria-label={carousel.label} className={gridClassName}>
          {carousel.items.map((item) => (
            <button
              key={item.key}
              type="button"
              title={item.title}
              aria-label={item.ariaLabel}
              aria-pressed={item.selected}
              disabled={carousel.disabled}
              onClick={() => carousel.onPick(item.key)}
              className="studio-btn group flex min-w-0 flex-col gap-1 rounded-lg text-left outline-none disabled:cursor-not-allowed"
            >
              <span data-flip-key={item.key} className={frame(item.selected)}>
                {item.card}
              </span>
              <Caption item={item} />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
