import {
  useRef,
  type PointerEvent as ReactPointerEvent,
  type RefObject,
} from "react";

interface TimelineScrollbarProps {
  viewportRef: RefObject<HTMLDivElement | null>;
  scrollLeft: number;
  viewportWidth: number;
  /** How many times wider than the viewport the timeline is. */
  zoom: number;
}

/**
 * Scroll position of the zoomed timeline. Drawn by hand so it looks the same
 * on every platform, and hidden while the whole video fits.
 */
export default function TimelineScrollbar({
  viewportRef,
  scrollLeft,
  viewportWidth,
  zoom,
}: TimelineScrollbarProps) {
  const grabRef = useRef<{ pointerX: number; scrollLeft: number } | null>(null);
  const thumbWidth = viewportWidth / zoom;
  const thumbLeft = scrollLeft / zoom;

  function handlePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    const viewport = viewportRef.current;
    if (event.button !== 0 || !viewport || zoom <= 1) return;
    const x = event.clientX - event.currentTarget.getBoundingClientRect().left;
    // A press outside the thumb centres the view there first.
    if (x < thumbLeft || x > thumbLeft + thumbWidth) {
      viewport.scrollLeft = (x - thumbWidth / 2) * zoom;
    }
    grabRef.current = {
      pointerX: event.clientX,
      scrollLeft: viewport.scrollLeft,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const grab = grabRef.current;
    const viewport = viewportRef.current;
    if (!grab || !viewport) return;
    viewport.scrollLeft =
      grab.scrollLeft + (event.clientX - grab.pointerX) * zoom;
  }

  function handlePointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    grabRef.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  }

  return (
    <div
      aria-hidden="true"
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
      className={`relative h-2 touch-none ${zoom > 1 ? "cursor-pointer" : "invisible"}`}
    >
      <div
        className="absolute top-[3px] h-[3px] rounded-full bg-zinc-600 transition-colors hover:bg-zinc-400"
        style={{ left: thumbLeft, width: thumbWidth }}
      />
    </div>
  );
}
