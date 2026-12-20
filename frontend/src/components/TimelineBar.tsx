import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { BoxSelect, Clock, Plus, ZoomIn, ZoomOut } from "lucide-react";
import type {
  ChapterMarker,
  CutSegment,
  ProjectEDL,
  ZoomKeyframe,
} from "../types/edl";
import {
  MIN_CUT_LENGTH,
  computeEditedDuration,
  cutTimeRange,
  resizeCut,
  restoreCut,
} from "../engine/playback";
import {
  removeChapter,
  renameChapter,
  retimeChapter,
} from "../engine/chapters";
import { clamp, formatClock, formatPrecise } from "../lib/format";
import {
  MIN_RANGE_LENGTH,
  SNAP_DISTANCE_PX,
  ZOOM_STEP,
  bucketPeaks,
  clampZoom,
  collectSnapPoints,
  moveEdge,
  normalizeRange,
  pickTickStep,
  setRangeEdge,
  snapSpan,
  snapTime,
  ticksInWindow,
  timeToPx,
  wordAtTime,
  type RangeEdge,
  type TimeRange,
} from "../lib/timeline";
import useTimelineView from "../hooks/useTimelineView";
import TimelineClickTicks from "./TimelineClickTicks";
import TimelineCardLane from "./TimelineCardLane";
import TimelineCutPopover from "./TimelineCutPopover";
import TimelineEdgeHandle from "./TimelineEdgeHandle";
import TimelineFloat from "./TimelineFloat";
import TimelineMarks from "./TimelineMarks";
import { tiltRelease, tiltTrack } from "./motion/hooks";
import TimelineRangeBar from "./TimelineRangeBar";
import TimelineRuler from "./TimelineRuler";
import TimelineScrollbar from "./TimelineScrollbar";
import TimelineWaveform from "./TimelineWaveform";

interface TimelineBarProps {
  project: ProjectEDL;
  currentTime: number;
  selectedZoomId: string | null;
  shortcutsDisabled?: boolean;
  onSeek: (t: number) => void;
  onSelectZoom: (id: string) => void;
  onSelectChapter: (id: string) => void;
  onUpdate: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
  /** Show an edit while a drag is in progress, without an undo step. */
  onPreviewEdit: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
  /** Record a finished drag as one undo step. */
  onCommitEdit: (beforeDrag: ProjectEDL, afterDrag: ProjectEDL) => void;
  onPreviewZoom: (id: string, start: number, end: number) => void;
  onCommitZoom: (
    beforeDrag: ProjectEDL,
    id: string,
    start: number,
    end: number,
  ) => void;
  onAddZoomAtPlayhead: () => void;
  onZoomRange: (start: number, end: number) => void;
  onPlayRange: (start: number, end: number) => void;
}

const BASE_BUCKETS = 420;
const MAX_BUCKETS = 4000;
/** Minimum zoom window length in seconds. */
const MIN_ZOOM_WINDOW = 0.4;
/** Pointer travel (in timeline seconds) before a press counts as a drag. */
const DRAG_THRESHOLD_S = 0.02;
/** Pointer travel in pixels before a press on a cut or chapter counts as a drag. */
const DRAG_THRESHOLD_PX = 4;
const CHAPTER_NUDGE = 0.1;
const CHAPTER_NUDGE_LARGE = 1;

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
  snapPoints: number[];
}

type TrackGesture =
  | { kind: "scrub" }
  | { kind: "cut-press"; cutId: string; originX: number }
  | {
      kind: "range";
      anchor: number;
      originX: number;
      moved: boolean;
      painted: TimeRange | null;
      snapPoints: number[];
    };

interface CutEdgeDrag {
  cutId: string;
  edge: RangeEdge;
  before: ProjectEDL;
  span: TimeRange;
  moved: boolean;
  snapPoints: number[];
}

interface ChapterDrag {
  id: string;
  before: ProjectEDL;
  originX: number;
  time: number;
  moved: boolean;
  snapPoints: number[];
}

interface DragReadout {
  time: number;
  text: string;
}

const round3 = (value: number) => Math.round(value * 1000) / 1000;

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    target.isContentEditable
  );
}

function describeRange(range: TimeRange): string {
  return `${formatPrecise(range.start)} to ${formatPrecise(range.end)}`;
}

export default function TimelineBar({
  project,
  currentTime,
  selectedZoomId,
  shortcutsDisabled = false,
  onSeek,
  onSelectZoom,
  onSelectChapter,
  onUpdate,
  onPreviewEdit,
  onCommitEdit,
  onPreviewZoom,
  onCommitZoom,
  onAddZoomAtPlayhead,
  onZoomRange,
  onPlayRange,
}: TimelineBarProps) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const gestureRef = useRef<TrackGesture | null>(null);
  const cutEdgeDragRef = useRef<CutEdgeDrag | null>(null);
  const chapterDragRef = useRef<ChapterDrag | null>(null);
  const zoomDragRef = useRef<ZoomDragInfo | null>(null);
  const cardDragRef = useRef(false);
  const renameClosedRef = useRef(false);
  const currentTimeRef = useRef(currentTime);
  currentTimeRef.current = currentTime;

  const [scrubbing, setScrubbing] = useState(false);
  const [hoverTime, setHoverTime] = useState<number | null>(null);
  const [zoomDragView, setZoomDragView] = useState<{
    id: string;
    mode: ZoomDragMode;
  } | null>(null);

  const [selectMode, setSelectMode] = useState(false);
  const [range, setRange] = useState<TimeRange | null>(null);
  const [selectedCutId, setSelectedCutId] = useState<string | null>(null);
  const [selectedChapterId, setSelectedChapterId] = useState<string | null>(
    null,
  );
  const [renaming, setRenaming] = useState<{ id: string; draft: string } | null>(
    null,
  );
  const [activeDrag, setActiveDrag] = useState<string | null>(null);
  const [dragReadout, setDragReadout] = useState<DragReadout | null>(null);
  const [snapGuide, setSnapGuide] = useState<number | null>(null);
  const [announcement, setAnnouncement] = useState("");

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

  const {
    viewportRef,
    viewportWidth,
    scrollLeft,
    handleScroll,
    zoomLevel,
    zoomLimit,
    contentWidth,
    pxPerSec,
    zoomTo,
  } = useTimelineView(
    duration,
    currentTime,
    () =>
      gestureRef.current !== null ||
      cutEdgeDragRef.current !== null ||
      chapterDragRef.current !== null ||
      zoomDragRef.current !== null ||
      cardDragRef.current,
  );

  // The bar count doubles each time the timeline doubles in width, so the
  // waveform keeps its detail without a rebuild on every wheel tick.
  const bucketCount = Math.min(
    MAX_BUCKETS,
    BASE_BUCKETS * 2 ** Math.ceil(Math.log2(zoomLevel)),
  );
  const peaks = useMemo(
    () => bucketPeaks(project.waveform.peaks, bucketCount),
    [project.waveform.peaks, bucketCount],
  );

  const tickStep = pickTickStep(pxPerSec);
  const firstTickIndex =
    pxPerSec > 0 ? Math.floor(scrollLeft / pxPerSec / tickStep) : 0;
  const lastTickIndex =
    pxPerSec > 0
      ? Math.ceil((scrollLeft + viewportWidth) / pxPerSec / tickStep)
      : 0;
  const rulerTicks = useMemo(
    () =>
      ticksInWindow(
        tickStep,
        duration,
        firstTickIndex * tickStep,
        lastTickIndex * tickStep,
      ),
    [tickStep, duration, firstTickIndex, lastTickIndex],
  );

  const sortedWords = useMemo(
    () => project.words.slice().sort((a, b) => a.start - b.start),
    [project.words],
  );

  const chapterNumbers = useMemo(() => {
    const numbers = new Map<string, number>();
    [...(project.chapters ?? [])]
      .sort((a, b) => a.time - b.time)
      .forEach((chapter, index) => numbers.set(chapter.id, index + 1));
    return numbers;
  }, [project.chapters]);

  const selectedCut =
    project.cuts.find(
      (cut) => cut.id === selectedCutId && cut.enabled && cut.end > cut.start,
    ) ?? null;
  const renamingChapter =
    renaming !== null
      ? (project.chapters.find((chapter) => chapter.id === renaming.id) ?? null)
      : null;

  const markRange = useCallback(
    (edge: RangeEdge) => {
      const next = setRangeEdge(range, edge, currentTimeRef.current, duration);
      setRange(next);
      setSelectedCutId(null);
      setSelectedChapterId(null);
      setAnnouncement(
        next ? `Range ${describeRange(next)} selected.` : "Range cleared.",
      );
    },
    [duration, range],
  );

  // I and O mark the range at the playhead. Escape clears what is selected.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (shortcutsDisabled || isTypingTarget(event.target)) return;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "Escape") {
        if (range) setAnnouncement("Range cleared.");
        setRange(null);
        setSelectMode(false);
        setSelectedCutId(null);
        setSelectedChapterId(null);
        return;
      }
      const key = event.key.toLowerCase();
      if (key === "i") {
        event.preventDefault();
        markRange("start");
      } else if (key === "o") {
        event.preventDefault();
        markRange("end");
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [markRange, range, shortcutsDisabled]);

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

  /** Snap a dragged time to nearby edit points. Holding Alt turns it off. */
  function snap(time: number, points: number[], altKey: boolean): number {
    if (altKey || pxPerSec <= 0) {
      setSnapGuide(null);
      return time;
    }
    const result = snapTime(time, points, SNAP_DISTANCE_PX / pxPerSec, [
      currentTimeRef.current,
    ]);
    setSnapGuide(result.snapped ? result.time : null);
    return result.time;
  }

  function endDragFeedback() {
    setSnapGuide(null);
    setDragReadout(null);
    setActiveDrag(null);
  }

  /* ---------------------------------------------------------------- */
  /* Track: scrub, range painting, cut selection                       */
  /* ---------------------------------------------------------------- */

  function handlePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    const t = timeFromPointer(event);
    event.currentTarget.setPointerCapture(event.pointerId);

    if (event.shiftKey || selectMode) {
      const snapPoints = collectSnapPoints(project);
      gestureRef.current = {
        kind: "range",
        anchor: snap(t, snapPoints, event.altKey),
        originX: event.clientX,
        moved: false,
        painted: null,
        snapPoints,
      };
      setHoverTime(null);
      return;
    }

    const cutEl = (event.target as HTMLElement).closest<HTMLElement>(
      "[data-cut-id]",
    );
    const cutId = cutEl?.dataset.cutId;
    if (cutId) {
      gestureRef.current = { kind: "cut-press", cutId, originX: event.clientX };
      return;
    }

    gestureRef.current = { kind: "scrub" };
    setScrubbing(true);
    setSelectedCutId(null);
    setSelectedChapterId(null);
    onSeek(t);
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const t = timeFromPointer(event);
    const gesture = gestureRef.current;
    if (!gesture) {
      setHoverTime(event.pointerType === "touch" ? null : t);
      return;
    }
    if (gesture.kind === "scrub") {
      onSeek(t);
      return;
    }
    const travel = Math.abs(event.clientX - gesture.originX);
    if (gesture.kind === "cut-press") {
      if (travel <= DRAG_THRESHOLD_PX) return;
      gestureRef.current = { kind: "scrub" };
      setScrubbing(true);
      onSeek(t);
      return;
    }
    if (!gesture.moved) {
      if (travel <= DRAG_THRESHOLD_PX) return;
      gesture.moved = true;
      setSelectedCutId(null);
      setSelectedChapterId(null);
    }
    const edge = snap(t, gesture.snapPoints, event.altKey);
    gesture.painted = normalizeRange(gesture.anchor, edge, duration);
    setRange(gesture.painted);
    setDragReadout({ time: edge, text: formatPrecise(edge) });
  }

  function handlePointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    const gesture = gestureRef.current;
    gestureRef.current = null;
    setScrubbing(false);
    endDragFeedback();
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    if (!gesture || event.type === "pointercancel") return;

    if (gesture.kind === "cut-press") {
      toggleCutSelection(gesture.cutId);
      return;
    }
    if (gesture.kind !== "range") return;
    if (!gesture.moved) {
      // A press without a drag moves the playhead, as it does outside range mode.
      onSeek(timeFromPointer(event));
      return;
    }
    const { painted } = gesture;
    if (!painted || painted.end - painted.start < MIN_RANGE_LENGTH) {
      setRange(null);
      return;
    }
    setSelectMode(false);
    setAnnouncement(`Range ${describeRange(painted)} selected.`);
  }

  /* ---------------------------------------------------------------- */
  /* Cuts                                                              */
  /* ---------------------------------------------------------------- */

  function focusCut(cutId: string) {
    trackRef.current
      ?.querySelector<HTMLElement>(`[data-cut-body="${cutId}"]`)
      ?.focus();
  }

  function selectCut(cutId: string) {
    setSelectedCutId(cutId);
    setSelectedChapterId(null);
    setRange(null);
  }

  function toggleCutSelection(cutId: string) {
    if (selectedCutId === cutId) {
      setSelectedCutId(null);
      if (document.activeElement instanceof HTMLElement) {
        document.activeElement.blur();
      }
      return;
    }
    selectCut(cutId);
    focusCut(cutId);
  }

  function handleRestoreCut(cut: CutSegment) {
    onUpdate((edl) => restoreCut(edl, cut.id));
    setSelectedCutId(null);
    setAnnouncement(`Cut ${describeRange(cut)} restored.`);
    viewportRef.current?.focus();
  }

  function handleCutKeyDown(
    event: ReactKeyboardEvent<HTMLDivElement>,
    cut: CutSegment,
  ) {
    if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      event.stopPropagation();
      handleRestoreCut(cut);
      return;
    }
    if ((event.target as HTMLElement).dataset.cutBody !== cut.id) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      selectCut(cut.id);
    }
  }

  function startCutEdgeDrag(cut: CutSegment, edge: RangeEdge) {
    cutEdgeDragRef.current = {
      cutId: cut.id,
      edge,
      before: project,
      span: { start: cut.start, end: cut.end },
      moved: false,
      snapPoints: collectSnapPoints(project, { cutId: cut.id }),
    };
    setActiveDrag(`cut-${edge}`);
    setHoverTime(null);
  }

  function dragCutEdge(clientX: number, altKey: boolean) {
    const drag = cutEdgeDragRef.current;
    if (!drag) return;
    const t = snap(timeFromClientX(clientX), drag.snapPoints, altKey);
    const span = moveEdge(drag.span, drag.edge, t, MIN_CUT_LENGTH, duration);
    setDragReadout({ time: span[drag.edge], text: formatPrecise(span[drag.edge]) });
    if (span.start === drag.span.start && span.end === drag.span.end) return;
    drag.span = span;
    drag.moved = true;
    const { cutId } = drag;
    onPreviewEdit((edl) => resizeCut(edl, cutId, span.start, span.end, false));
  }

  function endCutEdgeDrag() {
    const drag = cutEdgeDragRef.current;
    cutEdgeDragRef.current = null;
    endDragFeedback();
    if (!drag || !drag.moved) return;
    onCommitEdit(
      drag.before,
      resizeCut(drag.before, drag.cutId, drag.span.start, drag.span.end),
    );
    setAnnouncement(`Cut now runs ${describeRange(drag.span)}.`);
  }

  function nudgeCutEdge(cut: CutSegment, edge: RangeEdge, delta: number) {
    const span = moveEdge(cut, edge, cut[edge] + delta, MIN_CUT_LENGTH, duration);
    if (span.start === cut.start && span.end === cut.end) return;
    onUpdate((edl) => resizeCut(edl, cut.id, span.start, span.end));
    setAnnouncement(`Cut now runs ${describeRange(span)}.`);
  }

  /* ---------------------------------------------------------------- */
  /* Range                                                             */
  /* ---------------------------------------------------------------- */

  const rangeSnapRef = useRef<number[]>([]);

  function startRangeEdgeDrag(edge: RangeEdge) {
    rangeSnapRef.current = collectSnapPoints(project);
    setActiveDrag(`range-${edge}`);
    setHoverTime(null);
  }

  function dragRangeEdge(edge: RangeEdge, clientX: number, altKey: boolean) {
    if (!range) return;
    const t = snap(timeFromClientX(clientX), rangeSnapRef.current, altKey);
    const next = moveEdge(range, edge, t, MIN_RANGE_LENGTH, duration);
    setRange(next);
    setDragReadout({ time: next[edge], text: formatPrecise(next[edge]) });
  }

  function endRangeEdgeDrag() {
    endDragFeedback();
    if (range) setAnnouncement(`Range ${describeRange(range)} selected.`);
  }

  function nudgeRangeEdge(edge: RangeEdge, delta: number) {
    if (!range) return;
    const next = moveEdge(range, edge, range[edge] + delta, MIN_RANGE_LENGTH, duration);
    setRange(next);
    setAnnouncement(`Range ${describeRange(next)} selected.`);
  }

  function clearRange() {
    setRange(null);
    setAnnouncement("Range cleared.");
  }

  function handleCutRange() {
    if (!range) return;
    const { start, end } = range;
    onUpdate((edl) => cutTimeRange(edl, start, end));
    setRange(null);
    setAnnouncement(`Cut ${describeRange(range)}.`);
  }

  function handleZoomRange() {
    if (!range) return;
    onZoomRange(range.start, range.end);
    setRange(null);
    setAnnouncement(`Zoom added over ${describeRange(range)}.`);
  }

  /* ---------------------------------------------------------------- */
  /* Chapters                                                          */
  /* ---------------------------------------------------------------- */

  function activateChapter(chapter: ChapterMarker) {
    onSeek(Math.min(chapter.time + 0.25, chapter.time + chapter.durationSec / 2));
    onSelectChapter(chapter.id);
    setSelectedChapterId(chapter.id);
    setSelectedCutId(null);
  }

  function handleChapterPointerDown(
    event: ReactPointerEvent<HTMLButtonElement>,
    chapter: ChapterMarker,
  ) {
    if (event.button !== 0) return;
    event.stopPropagation();
    chapterDragRef.current = {
      id: chapter.id,
      before: project,
      originX: event.clientX,
      time: chapter.time,
      moved: false,
      snapPoints: collectSnapPoints(project, { chapterId: chapter.id }),
    };
    setHoverTime(null);
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function handleChapterPointerMove(
    event: ReactPointerEvent<HTMLButtonElement>,
    chapter: ChapterMarker,
  ) {
    const drag = chapterDragRef.current;
    if (!drag || drag.id !== chapter.id) return;
    event.stopPropagation();
    if (!drag.moved) {
      if (Math.abs(event.clientX - drag.originX) <= DRAG_THRESHOLD_PX) return;
      drag.moved = true;
      setSelectedChapterId(chapter.id);
      setSelectedCutId(null);
    }
    const t = round3(snap(timeFromPointer(event), drag.snapPoints, event.altKey));
    drag.time = t;
    tiltTrack(event.currentTarget, event.clientX);
    setDragReadout({ time: t, text: `${chapter.title} · ${formatPrecise(t)}` });
    onPreviewEdit((edl) => retimeChapter(edl, chapter.id, t, false));
  }

  function handleChapterPointerUp(
    event: ReactPointerEvent<HTMLButtonElement>,
    chapter: ChapterMarker,
  ) {
    const drag = chapterDragRef.current;
    if (!drag || drag.id !== chapter.id) return;
    event.stopPropagation();
    chapterDragRef.current = null;
    tiltRelease(event.currentTarget);
    endDragFeedback();
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    if (drag.moved) {
      onCommitEdit(drag.before, retimeChapter(drag.before, drag.id, drag.time));
      setAnnouncement(
        `Chapter ${chapter.title} moved to ${formatPrecise(drag.time)}.`,
      );
    } else if (event.type !== "pointercancel") {
      activateChapter(chapter);
    }
    event.currentTarget.focus();
  }

  function startRename(chapter: ChapterMarker) {
    renameClosedRef.current = false;
    setSelectedChapterId(chapter.id);
    setRenaming({ id: chapter.id, draft: chapter.title });
  }

  function focusChapter(chapterId: string) {
    trackRef.current
      ?.querySelector<HTMLElement>(`[data-chapter-id="${chapterId}"]`)
      ?.focus();
  }

  function finishRename(save: boolean) {
    // Closing the field also blurs it, so only the first call counts.
    if (!renaming || renameClosedRef.current) return;
    renameClosedRef.current = true;
    const { id, draft } = renaming;
    const title = draft.trim();
    setRenaming(null);
    if (save && title && title !== renamingChapter?.title) {
      onUpdate((edl) => renameChapter(edl, id, title));
      setAnnouncement(`Chapter renamed to ${title}.`);
    }
  }

  function handleChapterKeyDown(
    event: ReactKeyboardEvent<HTMLButtonElement>,
    chapter: ChapterMarker,
  ) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      event.stopPropagation();
      onUpdate((edl) => removeChapter(edl, chapter.id));
      setSelectedChapterId(null);
      setAnnouncement(`Chapter ${chapter.title} removed.`);
      viewportRef.current?.focus();
    } else if (event.key === "F2") {
      event.preventDefault();
      event.stopPropagation();
      startRename(chapter);
    } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      event.stopPropagation();
      const step = event.shiftKey ? CHAPTER_NUDGE_LARGE : CHAPTER_NUDGE;
      const time = round3(
        clamp(
          chapter.time + (event.key === "ArrowLeft" ? -step : step),
          0,
          duration,
        ),
      );
      onUpdate((edl) => retimeChapter(edl, chapter.id, time));
      setAnnouncement(`Chapter ${chapter.title} moved to ${formatPrecise(time)}.`);
    }
  }

  /* ---------------------------------------------------------------- */
  /* Zoom keyframe pills                                               */
  /* ---------------------------------------------------------------- */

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
      snapPoints: collectSnapPoints(project),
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
      start = clamp(
        snap(t, drag.snapPoints, event.altKey),
        0,
        kf.end - MIN_ZOOM_WINDOW,
      );
    } else if (drag.mode === "end") {
      end = clamp(
        snap(t, drag.snapPoints, event.altKey),
        kf.start + MIN_ZOOM_WINDOW,
        duration,
      );
    } else {
      const raw = t - drag.grabOffset;
      const snapped =
        event.altKey || pxPerSec <= 0
          ? { start: raw, guide: null }
          : snapSpan(
              raw,
              drag.windowLength,
              drag.snapPoints,
              SNAP_DISTANCE_PX / pxPerSec,
              [currentTimeRef.current],
            );
      start = clamp(snapped.start, 0, duration - drag.windowLength);
      end = start + drag.windowLength;
      setSnapGuide(start === snapped.start ? snapped.guide : null);
    }
    drag.lastStart = round3(start);
    drag.lastEnd = round3(end);
    tiltTrack(event.currentTarget, event.clientX);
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
    tiltRelease(event.currentTarget);
    setZoomDragView(null);
    setSnapGuide(null);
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
    event: ReactKeyboardEvent<HTMLDivElement>,
    kf: ZoomKeyframe,
  ) {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    event.stopPropagation();
    onSeek(kf.start);
    onSelectZoom(kf.id);
  }

  /* ---------------------------------------------------------------- */
  /* Timeline zoom buttons                                             */
  /* ---------------------------------------------------------------- */

  function zoomAnchor(): number {
    const playheadX = timeToPx(currentTime, duration, contentWidth) - scrollLeft;
    return playheadX >= 0 && playheadX <= viewportWidth
      ? playheadX
      : viewportWidth / 2;
  }

  function stepZoom(factor: number) {
    const next = clampZoom(zoomLevel * factor, duration, viewportWidth);
    zoomTo(next, zoomAnchor());
    setAnnouncement(
      next <= 1
        ? "Timeline fits the whole video."
        : `Timeline zoomed to ${next.toFixed(1)}×.`,
    );
  }

  function fitZoom() {
    zoomTo(1, 0);
    setAnnouncement("Timeline fits the whole video.");
  }

  const playheadPct = clamp(currentTime / duration, 0, 1) * 100;
  const dragging =
    scrubbing || zoomDragView !== null || activeDrag !== null || dragReadout !== null;
  const showHover = hoverTime !== null && !dragging;
  const hoverWord = showHover ? wordAtTime(sortedWords, hoverTime ?? 0) : null;
  const readout: DragReadout | null =
    dragReadout ??
    (showHover
      ? {
          time: hoverTime ?? 0,
          text: hoverWord
            ? `${formatPrecise(hoverTime ?? 0)} · ${hoverWord.text.trim()}`
            : formatPrecise(hoverTime ?? 0),
        }
      : null);
  const viewportX = (time: number) =>
    timeToPx(time, duration, contentWidth) - scrollLeft;
  const inView = (span: TimeRange) =>
    viewportX(span.end) >= 0 && viewportX(span.start) <= viewportWidth;
  const toolButtonClass =
    "studio-btn flex h-6 w-6 items-center justify-center rounded-md border border-zinc-800 bg-zinc-900/50 text-zinc-300 hover:border-zinc-700 hover:bg-zinc-800 hover:text-zinc-100 disabled:cursor-not-allowed disabled:opacity-40 transition-colors pointer-coarse:h-9 pointer-coarse:w-9";

  return (
    <footer className="studio-timeline shrink-0 border-t border-zinc-800/80 bg-zinc-950/95 px-4 pt-2 pb-1 max-lg:px-2.5">
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 px-1 mb-1.5 text-[10px] text-zinc-500">
        <span className="flex items-center gap-1.5">
          <Clock className="h-3 w-3" />
          <span className="hidden sm:inline">Timeline</span>
          <span className="tabular-nums sm:ml-1.5">
            Raw {formatClock(project.source.duration)} · Edited{" "}
            {formatClock(editedDuration)}
          </span>
        </span>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setSelectMode((prev) => !prev)}
            aria-pressed={selectMode}
            aria-label="Select range"
            title="Select a range by dragging on the timeline (or hold Shift and drag)"
            className={`studio-btn flex h-6 items-center gap-1 rounded-md border px-1.5 text-[10px] font-medium transition-colors pointer-coarse:h-9 pointer-coarse:px-2.5 ${
              selectMode
                ? "border-sky-400/50 bg-sky-500/15 text-sky-200"
                : "border-zinc-800 bg-zinc-900/50 text-zinc-300 hover:border-zinc-700 hover:bg-zinc-800 hover:text-zinc-100"
            }`}
          >
            <BoxSelect className="h-3 w-3" />
            <span className="hidden sm:inline">Select range</span>
          </button>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => stepZoom(1 / ZOOM_STEP)}
              disabled={zoomLevel <= 1}
              aria-label="Zoom timeline out"
              title="Zoom timeline out"
              className={toolButtonClass}
            >
              <ZoomOut className="h-3 w-3" />
            </button>
            <button
              type="button"
              onClick={() => stepZoom(ZOOM_STEP)}
              disabled={zoomLevel >= zoomLimit - 1e-4}
              aria-label="Zoom timeline in"
              title="Zoom timeline in (Ctrl or ⌘ + scroll)"
              className={toolButtonClass}
            >
              <ZoomIn className="h-3 w-3" />
            </button>
            <button
              type="button"
              onClick={fitZoom}
              disabled={zoomLevel <= 1}
              aria-label="Fit timeline to the whole video"
              title="Fit timeline to the whole video"
              className={`${toolButtonClass} w-auto px-1.5 text-[10px] font-medium`}
            >
              Fit
            </button>
          </div>
          <button
            type="button"
            onClick={onAddZoomAtPlayhead}
            title="Add zoom keyframe at playhead (Z)"
            className="studio-btn flex items-center gap-1 rounded-md border border-zinc-800 bg-zinc-900/50 px-2 py-1 text-[10px] font-medium text-zinc-300 hover:border-zinc-700 hover:bg-zinc-800 hover:text-zinc-100 transition-colors pointer-coarse:h-9 pointer-coarse:px-2.5"
          >
            <Plus className="h-3 w-3" />
            Zoom
          </button>
        </div>
      </div>

      <div className="relative">
        {/* Readouts and action bars sit outside the scrolling area so its
            edges cannot clip them. */}
        <div className="tl-overlay pointer-events-none absolute inset-x-0 top-0 z-30 h-[98px]">
          {readout && (
            <TimelineFloat
              x={viewportX(readout.time)}
              viewportWidth={viewportWidth}
              className="top-0 max-w-[60%] truncate rounded-md border border-zinc-600 bg-zinc-900 px-1.5 py-0.5 text-[9.5px] font-medium leading-none tabular-nums text-zinc-100 shadow-md"
            >
              {readout.text}
            </TimelineFloat>
          )}

          {renaming && renamingChapter && (
            <TimelineFloat
              x={viewportX(renamingChapter.time)}
              viewportWidth={viewportWidth}
              className="pointer-events-auto top-[22px]"
            >
              <input
                type="text"
                autoFocus
                value={renaming.draft}
                maxLength={80}
                aria-label="Chapter title"
                onFocus={(event) => event.currentTarget.select()}
                onChange={(event) =>
                  setRenaming({ id: renaming.id, draft: event.target.value })
                }
                onBlur={() => finishRename(true)}
                onKeyDown={(event) => {
                  event.stopPropagation();
                  if (event.key === "Enter") {
                    event.preventDefault();
                    finishRename(true);
                    focusChapter(renaming.id);
                  } else if (event.key === "Escape") {
                    event.preventDefault();
                    finishRename(false);
                    focusChapter(renaming.id);
                  }
                }}
                className="w-40 rounded-md border border-indigo-400/60 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-100 shadow-lg outline-none placeholder:text-zinc-600"
              />
            </TimelineFloat>
          )}

          {selectedCut && !range && activeDrag === null && inView(selectedCut) && (
            <TimelineCutPopover
              cut={selectedCut}
              x={viewportX((selectedCut.start + selectedCut.end) / 2)}
              viewportWidth={viewportWidth}
              onRestore={() => handleRestoreCut(selectedCut)}
            />
          )}

          {range && activeDrag === null && dragReadout === null && inView(range) && (
            <TimelineRangeBar
              range={range}
              x={viewportX((range.start + range.end) / 2)}
              viewportWidth={viewportWidth}
              onCut={handleCutRange}
              onZoom={handleZoomRange}
              onPlay={() => onPlayRange(range.start, range.end)}
              onClear={clearRange}
            />
          )}
        </div>

        <div
          ref={viewportRef}
          role="group"
          aria-label="Timeline"
          tabIndex={-1}
          onScroll={handleScroll}
          className={`tl-viewport ${
            (project.cards ?? []).length > 0
              ? "tl-viewport--cards h-[126px]"
              : "h-[98px]"
          } overflow-x-auto overflow-y-hidden outline-none [scrollbar-width:none] [&::-webkit-scrollbar]:hidden`}
        >
          <div style={{ width: contentWidth > 0 ? contentWidth : "100%" }}>
            <TimelineRuler ticks={rulerTicks} step={tickStep} duration={duration} />

            <div
              ref={trackRef}
              onPointerDown={handlePointerDown}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              onPointerCancel={handlePointerUp}
              onPointerLeave={() => setHoverTime(null)}
              className={`tl-track relative h-20 w-full rounded-xl border border-zinc-800/80 bg-zinc-900/60 overflow-hidden select-none touch-none ${
                selectMode ? "cursor-crosshair" : "cursor-ew-resize"
              }`}
            >
              <TimelineWaveform peaks={peaks} />

              {/* Cut regions */}
              {project.cuts.map((cut) => {
                if (!cut.enabled || cut.end <= cut.start) return null;
                const left = clamp(cut.start / duration, 0, 1) * 100;
                const width = clamp((cut.end - cut.start) / duration, 0, 1) * 100;
                const widthPx = (cut.end - cut.start) * pxPerSec;
                const fastForward =
                  silenceMode === "speedup" && cut.reason === "silence";
                const isSelected = selectedCut?.id === cut.id;
                const tone = fastForward
                  ? isSelected
                    ? "bg-amber-400/40 border-amber-300"
                    : "bg-amber-400/20 border-amber-400/40 hover:bg-amber-400/30"
                  : isSelected
                    ? "bg-rose-500/40 border-rose-300"
                    : "bg-rose-500/20 border-rose-400/30 hover:bg-rose-500/30";
                const kind = fastForward
                  ? `Pause played at ${silenceSpeed}×`
                  : `${cut.reason.charAt(0).toUpperCase()}${cut.reason.slice(1)} cut`;
                return (
                  <div
                    key={cut.id}
                    data-cut-id={cut.id}
                    onKeyDown={(event) => handleCutKeyDown(event, cut)}
                    className={`absolute top-0 bottom-0 ${isSelected ? "z-[7]" : "z-[5]"}`}
                    style={{
                      left: `${left}%`,
                      width: `${Math.max(width, 0.15 / zoomLevel)}%`,
                    }}
                  >
                    <div
                      role="button"
                      tabIndex={0}
                      data-cut-body={cut.id}
                      aria-pressed={isSelected}
                      aria-label={`${kind}, ${describeRange(cut)}`}
                      onMouseDown={(event) => event.preventDefault()}
                      onFocus={() => selectCut(cut.id)}
                      className={`absolute inset-0 cursor-pointer border-x outline-none transition-colors focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-50 ${tone}`}
                    />
                    {isSelected &&
                      (["start", "end"] as const).map((edge) => (
                        <TimelineEdgeHandle
                          key={edge}
                          edge={edge}
                          label={`Cut ${edge}`}
                          value={cut[edge]}
                          min={0}
                          max={round3(duration)}
                          outside={widthPx < 32}
                          active={activeDrag === `cut-${edge}`}
                          gripClass={fastForward ? "bg-amber-200" : "bg-rose-200"}
                          onDragStart={() => startCutEdgeDrag(cut, edge)}
                          onDrag={dragCutEdge}
                          onDragEnd={endCutEdgeDrag}
                          onNudge={(delta) => nudgeCutEdge(cut, edge, delta)}
                        />
                      ))}
                  </div>
                );
              })}

              {/* Selected range */}
              {range && (
                <div
                  className="pointer-events-none absolute top-0 bottom-0 z-[6] border-x border-sky-400/80 bg-sky-400/20"
                  style={{
                    left: `${(range.start / duration) * 100}%`,
                    width: `${((range.end - range.start) / duration) * 100}%`,
                  }}
                >
                  {(["start", "end"] as const).map((edge) => (
                    <TimelineEdgeHandle
                      key={edge}
                      edge={edge}
                      label={`Range ${edge}`}
                      value={range[edge]}
                      min={0}
                      max={round3(duration)}
                      outside={(range.end - range.start) * pxPerSec < 32}
                      active={activeDrag === `range-${edge}`}
                      gripClass="bg-sky-300"
                      onDragStart={() => startRangeEdgeDrag(edge)}
                      onDrag={(clientX, altKey) =>
                        dragRangeEdge(edge, clientX, altKey)
                      }
                      onDragEnd={endRangeEdgeDrag}
                      onNudge={(delta) => nudgeRangeEdge(edge, delta)}
                    />
                  ))}
                </div>
              )}

              {/* Ghost playhead under the pointer */}
              {showHover && (
                <div
                  className="pointer-events-none absolute top-0 bottom-0 z-[8] w-px bg-zinc-50/35"
                  style={{ left: `${clamp((hoverTime ?? 0) / duration, 0, 1) * 100}%` }}
                />
              )}

              {/* Guide shown while a dragged edge is snapped */}
              {snapGuide !== null && (
                <div
                  className="pointer-events-none absolute top-0 bottom-0 z-[9] w-px bg-sky-300"
                  style={{ left: `${clamp(snapGuide / duration, 0, 1) * 100}%` }}
                />
              )}

              {/* Zoom keyframe pills: draggable edges and body */}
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
                    className={`group absolute top-1.5 z-10 h-4 rounded-full border px-2.5 text-[9px] font-semibold leading-none text-white shadow transition touch-none cursor-grab active:cursor-grabbing pointer-coarse:top-6 pointer-coarse:h-7 ${
                      isManual
                        ? "bg-cyan-500/70 border-cyan-300/50"
                        : "bg-zinc-500/90 border-zinc-400/50"
                    } ${kf.enabled ? "" : "opacity-35"} ${
                      isSelected ? "ring-2 ring-white/70 ring-offset-1 ring-offset-zinc-900" : ""
                    } ${isDragging ? "brightness-125 z-20" : "hover:brightness-125"}`}
                    style={{
                      left: `${left}%`,
                      width: `${Math.max(width, 1.6 / zoomLevel)}%`,
                    }}
                  >
                    {/* Left edge handle */}
                    <div
                      data-zoom-handle="start"
                      className={`absolute left-0 top-0 bottom-0 w-2 flex items-center justify-center rounded-l-full cursor-ew-resize pointer-coarse:w-4 ${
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
                      className={`absolute right-0 top-0 bottom-0 w-2 flex items-center justify-center rounded-r-full cursor-ew-resize pointer-coarse:w-4 ${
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
                      <div className="pointer-events-none absolute top-5 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-md border border-zinc-700 bg-zinc-950 px-1.5 py-0.5 text-[9px] font-medium tabular-nums text-zinc-200 shadow-lg z-30">
                        {formatPrecise(kf.start)} – {formatPrecise(kf.end)}
                      </div>
                    )}
                  </div>
                );
              })}

              {/* Chapter markers along the top edge: click to jump, drag to retime */}
              {(project.chapters ?? []).map((ch) => {
                if (!ch.enabled) return null;
                const pct = clamp(ch.time / duration, 0, 1) * 100;
                const number = chapterNumbers.get(ch.id) ?? 1;
                const isSelected = selectedChapterId === ch.id;
                return (
                  <button
                    key={ch.id}
                    type="button"
                    data-chapter-id={ch.id}
                    title={`${String(number).padStart(2, "0")} · ${ch.title} · ${formatPrecise(ch.time)}`}
                    onMouseDown={(event) => event.preventDefault()}
                    onPointerDown={(event) => handleChapterPointerDown(event, ch)}
                    onPointerMove={(event) => handleChapterPointerMove(event, ch)}
                    onPointerUp={(event) => handleChapterPointerUp(event, ch)}
                    onPointerCancel={(event) => handleChapterPointerUp(event, ch)}
                    onClick={(event) => {
                      event.stopPropagation();
                      // Pointer presses are handled on release, so a click
                      // only gets this far when it comes from the keyboard.
                      if (event.detail === 0) activateChapter(ch);
                    }}
                    onDoubleClick={(event) => {
                      event.stopPropagation();
                      startRename(ch);
                    }}
                    onFocus={() => {
                      setSelectedChapterId(ch.id);
                      setSelectedCutId(null);
                    }}
                    onKeyDown={(event) => handleChapterKeyDown(event, ch)}
                    aria-label={`Chapter ${number}: ${ch.title}, ${formatPrecise(ch.time)}`}
                    // The marker is small. Its hit area reaches further on every side.
                    className="group absolute top-0 z-[12] flex h-5 w-4 -translate-x-1/2 cursor-grab touch-none items-start justify-center rounded-sm outline-none after:absolute after:-inset-x-1.5 after:-bottom-1 after:top-0 after:content-[''] active:cursor-grabbing focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-50 pointer-coarse:after:-inset-x-3.5 pointer-coarse:after:-bottom-4"
                    style={{ left: `${pct}%` }}
                  >
                    <span
                      className={`pointer-events-none absolute top-2 bottom-0 w-px ${
                        isSelected
                          ? "bg-indigo-300/80"
                          : "bg-indigo-300/25 group-hover:bg-indigo-300/50"
                      }`}
                    />
                    <span
                      className={`pointer-events-none absolute top-0.5 h-1.5 w-1.5 rotate-45 rounded-[1px] shadow-[0_0_5px_rgba(129,140,248,0.9)] ${
                        isSelected
                          ? "scale-125 bg-indigo-300"
                          : "bg-zinc-50 group-hover:bg-indigo-200"
                      }`}
                    />
                  </button>
                );
              })}

              <TimelineMarks
                project={project}
                duration={duration}
                selectedZoomId={selectedZoomId}
                selectedCutId={selectedCut?.id ?? null}
                selectedChapterId={selectedChapterId}
              />

              <TimelineClickTicks
                track={project.pointer}
                duration={duration}
                onSeek={onSeek}
              />

              {/* Playhead */}
              <div
                className="absolute top-0 bottom-0 z-20 w-px bg-zinc-50 pointer-events-none shadow-[0_0_8px_rgba(127,127,127,0.5)]"
                style={{ left: `${playheadPct}%` }}
              >
                <div className="absolute -top-0.5 left-1/2 -translate-x-1/2 h-2.5 w-2.5 rounded-full bg-zinc-50 shadow" />
              </div>
            </div>

            {(project.cards ?? []).length > 0 && (
              <TimelineCardLane
                project={project}
                duration={duration}
                pxPerSec={pxPerSec}
                currentTime={currentTime}
                draggingRef={cardDragRef}
                onSeek={onSeek}
                onOpen={onSelectChapter}
                onUpdate={onUpdate}
                onPreviewEdit={onPreviewEdit}
                onCommitEdit={onCommitEdit}
                onSnapGuide={setSnapGuide}
                onReadout={setDragReadout}
                onAnnounce={setAnnouncement}
              />
            )}
          </div>
        </div>

        <TimelineScrollbar
          viewportRef={viewportRef}
          scrollLeft={scrollLeft}
          viewportWidth={viewportWidth}
          zoom={zoomLevel}
        />
      </div>

      <div aria-live="polite" className="sr-only">
        {announcement}
      </div>
    </footer>
  );
}
