import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  clampZoom,
  maxZoom,
  scrollForZoom,
  scrollToFollow,
  timeToPx,
} from "../lib/timeline";

const WHEEL_ZOOM_RATE = 0.0022;
const WHEEL_LINE_PX = 16;

/**
 * Zoom and scroll state for the timeline.
 *
 * The timeline is `zoom` times as wide as its viewport and scrolls sideways
 * inside it. Zooming keeps the time under an anchor point in place, and the
 * view follows the playhead whenever it moves out of sight.
 */
export default function useTimelineView(
  duration: number,
  currentTime: number,
  /** True while a drag is in progress, when the view should stay put. */
  isDragging: () => boolean,
) {
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const pendingScrollRef = useRef<number | null>(null);
  const followedTimeRef = useRef(currentTime);
  const isDraggingRef = useRef(isDragging);
  isDraggingRef.current = isDragging;

  const [zoom, setZoom] = useState(1);
  const [viewportWidth, setViewportWidth] = useState(0);
  const [scrollLeft, setScrollLeft] = useState(0);

  const zoomLevel = clampZoom(zoom, duration, viewportWidth);
  const contentWidth = viewportWidth * zoomLevel;
  const zoomRef = useRef(zoomLevel);
  zoomRef.current = zoomLevel;

  useLayoutEffect(() => {
    const viewport = viewportRef.current;
    if (!viewport) return;
    const measure = () => setViewportWidth(viewport.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(viewport);
    return () => observer.disconnect();
  }, []);

  // Apply the scroll offset worked out for a zoom change once the new width
  // is in the DOM.
  useLayoutEffect(() => {
    const viewport = viewportRef.current;
    const pending = pendingScrollRef.current;
    if (!viewport || pending === null) return;
    pendingScrollRef.current = null;
    viewport.scrollLeft = pending;
    setScrollLeft(viewport.scrollLeft);
  }, [zoomLevel]);

  /** Zoom to `nextZoom`, keeping the time at `anchorX` pixels where it is. */
  const zoomTo = useCallback(
    (nextZoom: number, anchorX: number) => {
      const viewport = viewportRef.current;
      if (!viewport || viewportWidth <= 0) return;
      const next = clampZoom(nextZoom, duration, viewportWidth);
      if (Math.abs(next - zoomRef.current) < 1e-4) return;
      pendingScrollRef.current = scrollForZoom(
        pendingScrollRef.current ?? viewport.scrollLeft,
        anchorX,
        zoomRef.current,
        next,
        viewportWidth,
      );
      zoomRef.current = next;
      setZoom(next);
    },
    [duration, viewportWidth],
  );
  const zoomToRef = useRef(zoomTo);
  zoomToRef.current = zoomTo;

  // Ctrl or Cmd + wheel zooms around the pointer. A plain vertical wheel
  // scrolls sideways once the timeline is wider than its viewport.
  useEffect(() => {
    const viewport = viewportRef.current;
    if (!viewport) return;
    function handleWheel(event: WheelEvent) {
      if (!viewport) return;
      const unit = event.deltaMode === 1 ? WHEEL_LINE_PX : 1;
      if (event.ctrlKey || event.metaKey) {
        event.preventDefault();
        const anchorX = event.clientX - viewport.getBoundingClientRect().left;
        zoomToRef.current(
          zoomRef.current * Math.exp(-event.deltaY * unit * WHEEL_ZOOM_RATE),
          anchorX,
        );
        return;
      }
      if (
        zoomRef.current > 1 &&
        !event.shiftKey &&
        Math.abs(event.deltaY) > Math.abs(event.deltaX)
      ) {
        event.preventDefault();
        viewport.scrollLeft += event.deltaY * unit;
      }
    }
    viewport.addEventListener("wheel", handleWheel, { passive: false });
    return () => viewport.removeEventListener("wheel", handleWheel);
  }, []);

  // Keep the playhead in view when it moves, unless a drag is in progress.
  useEffect(() => {
    if (followedTimeRef.current === currentTime) return;
    followedTimeRef.current = currentTime;
    const viewport = viewportRef.current;
    if (!viewport || contentWidth <= viewportWidth) return;
    if (isDraggingRef.current()) return;
    const next = scrollToFollow(
      timeToPx(currentTime, duration, contentWidth),
      viewport.scrollLeft,
      viewportWidth,
      contentWidth,
    );
    if (Math.abs(next - viewport.scrollLeft) > 0.5) viewport.scrollLeft = next;
  }, [currentTime, duration, contentWidth, viewportWidth]);

  const handleScroll = useCallback(() => {
    const viewport = viewportRef.current;
    if (viewport) setScrollLeft(viewport.scrollLeft);
  }, []);

  return {
    viewportRef,
    viewportWidth,
    scrollLeft,
    handleScroll,
    zoomLevel,
    zoomLimit: maxZoom(duration, viewportWidth),
    contentWidth,
    pxPerSec: duration > 0 ? contentWidth / duration : 0,
    zoomTo,
  };
}
