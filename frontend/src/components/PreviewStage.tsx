import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type MouseEvent as ReactMouseEvent,
  type RefObject,
} from "react";
import {
  Crosshair,
  Ellipsis,
  MousePointerClick,
  Pause,
  Play,
  RotateCcw,
  RotateCw,
  Volume2,
  VolumeX,
  ZoomIn,
} from "lucide-react";
import type { ProjectEDL, VideoStyle } from "../types/edl";
import { evaluateCamera } from "../engine/camera";
import { backdropCss, backdropImageUrl } from "../engine/backdrops";
import { captionFontStack, useCaptionFontFaces } from "../engine/captionFonts";
import { lookFilterCss } from "../engine/look";
import { shadowCss } from "../engine/themes";
import {
  computePlaybackSpans,
  findActiveSpan,
  findNextKeptTime,
  sourceToEditedTime,
} from "../engine/playback";
import { cardAtSourceTime, resolveCards } from "../engine/titleCards";
import { clamp, formatPrecise } from "../lib/format";
import { useSoundPreview } from "../hooks/useSoundPreview";
import CaptionOverlay from "./CaptionOverlay";
import IconSwap from "./motion/IconSwap";
import { PillGlide } from "./motion/PillTabs";
import PreviewFocus from "./PreviewFocus";
import LookOverlay from "./LookOverlay";
import PointerOverlay from "./PointerOverlay";
import TitleCardOverlay from "./TitleCardOverlay";

const ASPECT_VALUES: Record<VideoStyle["aspectRatio"], number> = {
  "16:9": 16 / 9,
  "16:10": 16 / 10,
  "4:3": 4 / 3,
  "1:1": 1,
  "9:16": 9 / 16,
};

interface PreviewStageProps {
  project: ProjectEDL;
  videoRef: RefObject<HTMLVideoElement>;
  currentTime: number;
  isPlaying: boolean;
  bypassEdits: boolean;
  onTimeUpdate: (t: number) => void;
  onPlayingChange: (playing: boolean) => void;
  onSeek: (t: number) => void;
  onTogglePlay: () => void;
  onToggleBypass: () => void;
  onToggleCaptions: () => void;
  onAddManualZoom: (targetX: number, targetY: number) => void;
}

const PLAYBACK_SPEEDS = [1, 1.25, 1.5, 2] as const;
/** Height of the player bar on one row, which the stage always leaves room for. */
const BAR_HEIGHT = 50;
// 40px under a finger, the bar's own compact size with a mouse.
const BAR_ICON_BUTTON =
  "studio-btn h-8 w-8 shrink-0 rounded-lg flex items-center justify-center text-zinc-300 hover:bg-zinc-800 hover:text-zinc-50 pointer-coarse:h-10 pointer-coarse:w-10";
/** Must match renderer.py _CHAPTER_FADE_SEC (1:1 parity). */
const CHAPTER_FADE_SEC = 0.25;

export default function PreviewStage({
  project,
  videoRef,
  currentTime,
  isPlaying,
  bypassEdits,
  onTimeUpdate,
  onPlayingChange,
  onSeek,
  onTogglePlay,
  onToggleBypass,
  onToggleCaptions,
  onAddManualZoom,
}: PreviewStageProps) {
  const stageRef = useRef<HTMLDivElement | null>(null);
  const barRef = useRef<HTMLDivElement | null>(null);
  const [barHeight, setBarHeight] = useState(BAR_HEIGHT);
  const innerRef = useRef<HTMLDivElement | null>(null);
  const [stageSize, setStageSize] = useState({ w: 0, h: 0 });
  const [zoomScale, setZoomScale] = useState(1);
  const [clickToZoom, setClickToZoom] = useState(false);
  const [muted, setMuted] = useState(false);
  // On a phone the less used controls of the bar sit in a small menu.
  const [moreOpen, setMoreOpen] = useState(false);
  const [speedIndex, setSpeedIndex] = useState(0);
  const [flash, setFlash] = useState<{ x: number; y: number; id: number } | null>(
    null,
  );
  const flashSeq = useRef(0);
  const lastReportedTimeRef = useRef(-1);
  const lastScaleRef = useRef(1);

  useCaptionFontFaces();
  const style = project.style;
  const headingFont = captionFontStack(style.headingFont);
  const silenceMode = style.silenceMode ?? "cut";
  const silenceSpeed = style.silenceSpeed ?? 2.5;
  const spans = useMemo(
    () =>
      computePlaybackSpans(
        project.source.duration,
        project.cuts,
        silenceMode,
        silenceSpeed,
      ),
    [project.source.duration, project.cuts, silenceMode, silenceSpeed],
  );
  const spanRanges = useMemo(
    () => spans.map((span) => [span.start, span.end] as [number, number]),
    [spans],
  );
  const editedDuration = useMemo(
    () =>
      spans.reduce(
        (total, span) =>
          total + (span.end - span.start) / Math.max(1, span.speed),
        0,
      ),
    [spans],
  );

  const activeSpan = useMemo(
    () => (bypassEdits ? null : findActiveSpan(currentTime, spans)),
    [bypassEdits, currentTime, spans],
  );
  const fastForwarding =
    !bypassEdits && activeSpan !== null && activeSpan.speed > 1;

  // A title card covers the frame, captions and chapter titles included.
  const titleCards = useMemo(
    () => resolveCards(project.cards, spans, project.source.duration),
    [project.cards, spans, project.source.duration],
  );
  const cardUp =
    !bypassEdits && cardAtSourceTime(titleCards, spans, currentTime) !== null;

  // Active chapter title card (1:1 with renderer.py _ChapterRenderer.apply).
  const activeChapter = useMemo(() => {
    if (bypassEdits) return null;
    if (activeSpan !== null && activeSpan.muted) return null;
    const chapters = project.chapters ?? [];
    for (let index = 0; index < chapters.length; index += 1) {
      const chapter = chapters[index];
      if (!chapter.enabled) continue;
      const end = chapter.time + chapter.durationSec;
      if (chapter.time <= currentTime && currentTime <= end) {
        const fade = Math.min(
          1,
          (currentTime - chapter.time) / CHAPTER_FADE_SEC,
          (end - currentTime) / CHAPTER_FADE_SEC,
        );
        if (fade > 0) return { index, chapter, fade };
      }
    }
    return null;
  }, [bypassEdits, activeSpan, currentTime, project.chapters]);

  const { voiceMuted } = useSoundPreview({
    project,
    videoRef,
    spans,
    isPlaying,
    bypassEdits,
    muted,
    speed: PLAYBACK_SPEEDS[speedIndex],
  });

  // Latest-value refs for the 60fps loop.
  const projectRef = useRef(project);
  const spanRangesRef = useRef(spanRanges);
  const spansRef = useRef(spans);
  const bypassRef = useRef(bypassEdits);
  const mutedRef = useRef(muted);
  const baseSpeedRef = useRef(PLAYBACK_SPEEDS[speedIndex]);
  const onTimeUpdateRef = useRef(onTimeUpdate);
  const onPlayingChangeRef = useRef(onPlayingChange);
  projectRef.current = project;
  spanRangesRef.current = spanRanges;
  spansRef.current = spans;
  bypassRef.current = bypassEdits;
  mutedRef.current = muted || voiceMuted;
  baseSpeedRef.current = PLAYBACK_SPEEDS[speedIndex];
  onTimeUpdateRef.current = onTimeUpdate;
  onPlayingChangeRef.current = onPlayingChange;

  // Measure available stage area.
  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const measure = () => {
      const rect = el.getBoundingClientRect();
      setStageSize({ w: rect.width, h: rect.height });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // The bar wraps onto a second row when the stage is narrow, so the frame
  // has to leave room for whatever height the bar ends up at.
  useEffect(() => {
    const el = barRef.current;
    if (!el) return;
    const measure = () => setBarHeight(el.getBoundingClientRect().height);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // Video play/pause event listeners.
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    const handlePlay = () => onPlayingChangeRef.current(true);
    const handlePause = () => onPlayingChangeRef.current(false);
    const handleEnded = () => {
      video.pause();
      onPlayingChangeRef.current(false);
    };
    video.addEventListener("play", handlePlay);
    video.addEventListener("pause", handlePause);
    video.addEventListener("ended", handleEnded);
    return () => {
      video.removeEventListener("play", handlePlay);
      video.removeEventListener("pause", handlePause);
      video.removeEventListener("ended", handleEnded);
    };
  }, [videoRef]);

  // Reset reported time when project changes.
  useEffect(() => {
    lastReportedTimeRef.current = -1;
    lastScaleRef.current = 1;
    setZoomScale(1);
  }, [project.projectId]);

  // A narration rewrite, or undoing one, points the same project at another
  // media file. The browser restarts a video whose source changes, so put
  // the playhead back where it was. A layout effect reads the old time
  // before the next frame reports the restarted one.
  const mediaRef = useRef({ projectId: project.projectId, url: project.source.mediaUrl });
  useLayoutEffect(() => {
    const previous = mediaRef.current;
    mediaRef.current = { projectId: project.projectId, url: project.source.mediaUrl };
    const video = videoRef.current;
    const resumeAt = lastReportedTimeRef.current;
    if (
      !video ||
      previous.projectId !== project.projectId ||
      previous.url === project.source.mediaUrl ||
      resumeAt <= 0
    ) {
      return;
    }
    const restore = () => {
      try {
        video.currentTime = resumeAt;
      } catch {
        // The new file may be shorter than the old playhead position.
      }
    };
    video.addEventListener("loadedmetadata", restore, { once: true });
    return () => video.removeEventListener("loadedmetadata", restore);
  }, [project.projectId, project.source.mediaUrl, videoRef]);

  // 60fps camera + cut-skipping loop.
  useEffect(() => {
    let raf = 0;
    let lastReport = -1;
    const tick = (now: number) => {
      const video = videoRef.current;
      if (video) {
        const proj = projectRef.current;
        const kept = spanRangesRef.current;
        const bypass = bypassRef.current;
        let t = video.currentTime;

        // Apply fast-forward rate + mute for the active span (Edited mode only).
        const active = bypass ? null : findActiveSpan(t, spansRef.current);
        const isFastForward = active !== null && active.speed > 1;
        const desiredRate = isFastForward
          ? baseSpeedRef.current * active.speed
          : baseSpeedRef.current;
        const desiredMuted =
          mutedRef.current || (isFastForward && active.muted);
        if (Math.abs(video.playbackRate - desiredRate) > 0.001) {
          try {
            video.playbackRate = desiredRate;
          } catch {
            // Ignore unsupported playbackRate values.
          }
        }
        if (video.muted !== desiredMuted) video.muted = desiredMuted;

        if (!bypass && proj && !video.paused && !video.ended && kept.length > 0) {
          const lastEnd = kept[kept.length - 1][1];
          const next = findNextKeptTime(t, kept);
          if (next === null || t >= lastEnd - 0.004) {
            if (t > lastEnd + 0.001) {
              try {
                video.currentTime = lastEnd;
              } catch {
                // Ignore seek errors while metadata is loading.
              }
            }
            video.pause();
            onPlayingChangeRef.current(false);
            t = lastEnd;
          } else if (next > t + 0.002) {
            try {
              video.currentTime = next;
            } catch {
              // Ignore transient seek errors.
            }
            t = next;
          }
        }

        const camera =
          !bypass && proj
            ? evaluateCamera(t, proj.zoomKeyframes)
            : { centerX: 0.5, centerY: 0.5, scale: 1 };
        video.style.transform = `scale(${camera.scale}) translate(${(
          (0.5 - camera.centerX) *
          100
        ).toFixed(3)}%, ${((0.5 - camera.centerY) * 100).toFixed(3)}%)`;

        if (lastReport < 0 || now - lastReport > 50) {
          lastReport = now;
          if (Math.abs(t - lastReportedTimeRef.current) > 0.0005) {
            lastReportedTimeRef.current = t;
            onTimeUpdateRef.current(t);
          }
          if (Math.abs(camera.scale - lastScaleRef.current) > 0.004) {
            lastScaleRef.current = camera.scale;
            setZoomScale(camera.scale);
          }
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [videoRef]);

  const ratio = ASPECT_VALUES[style.aspectRatio] ?? 16 / 9;
  const availW = Math.max(180, stageSize.w - 48);
  const barRoom = Math.max(BAR_HEIGHT, barHeight) + 14;
  const barWrapped = barHeight > BAR_HEIGHT * 1.4;
  const availH = Math.max(140, stageSize.h - 48 - barRoom);
  let frameW = availW;
  let frameH = frameW / ratio;
  if (frameH > availH) {
    frameH = availH;
    frameW = frameH * ratio;
  }
  const hasSize = stageSize.w > 0;
  const frameStyle: CSSProperties = hasSize
    ? { width: frameW, height: frameH }
    : { width: "100%", aspectRatio: String(ratio) };
  // Style values are tuned on the export's 1080px short side (renderer.py
  // visual_scale), so scale everything from the frame's short side here too.
  const shortSide = hasSize ? Math.min(frameW, frameH) : 360;
  const exportUnit = shortSide / 1080;
  // Mirrors renderer.py::_compute_inner_rect: padding is clamped, then the
  // recording keeps its own aspect ratio inside the padded area.
  const previewPadding = Math.max(
    0,
    Math.min(style.padding * exportUnit, shortSide / 2 - 8 * exportUnit),
  );
  const sourceAspect =
    project.source.width > 0 && project.source.height > 0
      ? project.source.width / project.source.height
      : 16 / 9;
  let innerW = Math.max(2, frameW - 2 * previewPadding);
  let innerH = Math.max(2, frameH - 2 * previewPadding);
  if (innerW / innerH > sourceAspect) innerW = innerH * sourceAspect;
  else innerH = innerW / sourceAspect;
  const previewRadius = Math.max(0, style.cornerRadius * exportUnit);
  const backdropImage = backdropImageUrl(style, project.projectId);
  // Blur is authored against the 1080p export, like the renderer's visual scale.
  const backdropBlurPx = (style.backdropBlur ?? 0) * exportUnit;

  // Chapter card metrics scaled from the 1080p reference (renderer.py parity).
  const chapterUnit = exportUnit;
  const chapterMargin = Math.max(10, Math.round(26 * chapterUnit));
  const chapterPadX = Math.max(10, Math.round(18 * chapterUnit));
  const chapterPadY = Math.max(7, Math.round(13 * chapterUnit));
  const chapterAccentW = Math.max(2, Math.round(2 * chapterUnit));
  const chapterAccentGap = Math.max(8, Math.round(12 * chapterUnit));
  const chapterNumberGap = Math.max(8, Math.round(12 * chapterUnit));
  const chapterRadius = Math.max(6, Math.round(11 * chapterUnit));
  const chapterTitleSize = Math.max(13, Math.round(28 * chapterUnit));
  const chapterNumberSize = Math.max(11, Math.round(21 * chapterUnit));

  function handlePreviewClick(event: ReactMouseEvent<HTMLDivElement>) {
    if (!clickToZoom) return;
    const video = videoRef.current;
    const wrapper = innerRef.current;
    if (!video || !wrapper) return;
    const rect = wrapper.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;

    const viewX = clamp((event.clientX - rect.left) / rect.width, 0, 1);
    const viewY = clamp((event.clientY - rect.top) / rect.height, 0, 1);
    const camera = bypassRef.current
      ? { centerX: 0.5, centerY: 0.5, scale: 1 }
      : evaluateCamera(video.currentTime, projectRef.current.zoomKeyframes);
    const sourceX = clamp(
      camera.centerX + (viewX - 0.5) / camera.scale,
      0,
      1,
    );
    const sourceY = clamp(
      camera.centerY + (viewY - 0.5) / camera.scale,
      0,
      1,
    );

    onAddManualZoom(sourceX, sourceY);
    const id = (flashSeq.current += 1);
    setFlash({ x: viewX * 100, y: viewY * 100, id });
    window.setTimeout(() => {
      setFlash((prev) => (prev && prev.id === id ? null : prev));
    }, 650);
  }

  function toggleMute() {
    const video = videoRef.current;
    const next = !muted;
    setMuted(next);
    if (video) video.muted = next;
  }

  const chapterAtBottom =
    style.captions.enabled && style.captions.position === "top";
  const displayTime = bypassEdits
    ? clamp(currentTime, 0, project.source.duration)
    : clamp(sourceToEditedTime(currentTime, spans), 0, editedDuration);
  const displayTotal = bypassEdits ? project.source.duration : editedDuration;
  const speed = PLAYBACK_SPEEDS[speedIndex];

  return (
    <section
      ref={stageRef}
      className="studio-preview relative min-h-[360px] lg:min-h-0 flex items-center justify-center overflow-hidden bg-zinc-950 p-6"
      style={{ paddingBottom: barRoom }}
    >
      <div
        className="relative flex items-center justify-center max-w-full max-h-full"
        style={frameStyle}
      >
        <div
          className="keep-dark relative flex w-full h-full items-center justify-center overflow-hidden shadow-2xl shadow-black/60"
          style={{
            background: backdropCss(style),
            padding: previewPadding,
          }}
        >
          {backdropImage && (
            <div
              aria-hidden="true"
              className="pointer-events-none absolute"
              style={{
                inset: backdropBlurPx > 0 ? -backdropBlurPx * 2 : 0,
                backgroundImage: `url("${backdropImage}")`,
                backgroundSize: "cover",
                backgroundPosition: "center",
                filter: backdropBlurPx > 0 ? `blur(${backdropBlurPx}px)` : undefined,
              }}
            />
          )}
          <div
            ref={innerRef}
            onClick={handlePreviewClick}
            className={`relative shrink-0 overflow-hidden bg-black ${
              hasSize ? "" : "w-full h-full"
            } ${clickToZoom ? "cursor-crosshair" : ""}`}
            style={{
              ...(hasSize ? { width: innerW, height: innerH } : {}),
              borderRadius: previewRadius,
              boxShadow: hasSize ? shadowCss(style, frameH) : "none",
              isolation: "isolate",
            }}
          >
            <video
              ref={videoRef}
              src={project.source.mediaUrl}
              playsInline
              preload="auto"
              className="absolute inset-0 h-full w-full object-cover will-change-transform"
              style={{
                transformOrigin: "center center",
                filter: lookFilterCss(style.look),
              }}
            />
            <LookOverlay look={style.look} />
            <PointerOverlay
              project={project}
              videoRef={videoRef}
              bypassEdits={bypassEdits}
            />

            {bypassEdits && (
              <div className="pointer-events-none absolute top-2.5 left-2.5 z-20 flex items-center gap-1.5 rounded-md border border-white/15 bg-black/60 px-2 py-0.5 text-[10px] font-medium uppercase tracking-[0.12em] text-zinc-200 backdrop-blur-sm">
                <span className="h-1.5 w-1.5 rounded-full bg-zinc-400" />
                Original (Raw)
              </div>
            )}

            {fastForwarding && (
              <div className="pointer-events-none absolute top-2.5 left-2.5 z-20 flex items-center gap-1.5 rounded-md border border-amber-400/30 bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium uppercase tracking-[0.12em] text-amber-200 backdrop-blur-sm">
                <span className="h-1.5 w-1.5 rounded-full bg-amber-400" />
                {silenceSpeed}× Fast-Forward
              </div>
            )}

            {activeChapter && !cardUp && (
              <div
                className="pointer-events-none absolute z-20 flex items-center border border-white/15 bg-zinc-950/90"
                style={{
                  top: chapterAtBottom ? undefined : chapterMargin,
                  bottom: chapterAtBottom ? chapterMargin : undefined,
                  left: chapterMargin,
                  padding: `${chapterPadY}px ${chapterPadX}px`,
                  borderRadius: chapterRadius,
                  opacity: activeChapter.fade,
                  maxWidth: `calc(100% - ${chapterMargin * 2}px)`,
                }}
              >
                <span
                  className="shrink-0 self-stretch rounded-full bg-indigo-400"
                  style={{
                    width: chapterAccentW,
                    marginRight: chapterAccentGap,
                    backgroundColor: style.accentColor ?? undefined,
                  }}
                />
                <span
                  className="shrink-0 font-mono leading-none tabular-nums text-zinc-400"
                  style={{
                    fontSize: chapterNumberSize,
                    marginRight: chapterNumberGap,
                  }}
                >
                  {String(activeChapter.index + 1).padStart(2, "0")}
                </span>
                <span
                  className="min-w-0 truncate font-semibold leading-none tracking-tight text-zinc-50"
                  style={{
                    fontSize: chapterTitleSize,
                    // A chosen heading font is the bundled bold file, as in the export.
                    ...(headingFont
                      ? { fontFamily: headingFont, fontWeight: 700, letterSpacing: "normal" }
                      : {}),
                  }}
                >
                  {activeChapter.chapter.title}
                </span>
              </div>
            )}

            <PreviewFocus project={project} videoRef={videoRef} bypassEdits={bypassEdits} />

            {flash && (
              <div
                className="absolute pointer-events-none z-10 h-9 w-9 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-indigo-300 bg-indigo-400/20 animate-ping"
                style={{ left: `${flash.x}%`, top: `${flash.y}%` }}
              />
            )}
          </div>

          {!bypassEdits &&
            !cardUp &&
            style.captions.enabled &&
            !(
              activeSpan !== null &&
              activeSpan.speed > 1 &&
              activeSpan.muted
            ) && (
              <CaptionOverlay
                captions={style.captions}
                accent={style.accentColor}
                words={project.words}
                time={currentTime}
                frameWidth={frameW}
                shortSide={shortSide}
              />
            )}
          <TitleCardOverlay
            project={project}
            cards={titleCards}
            spans={spans}
            videoRef={videoRef}
            frameWidth={frameW}
            frameHeight={frameH}
            hidden={bypassEdits}
          />
        </div>
      </div>

      {clickToZoom && (
        <div className="absolute top-3 right-3 z-20 flex items-center gap-1.5 rounded-full border border-zinc-700 bg-zinc-900/90 px-2.5 py-1 text-[11px] font-medium text-zinc-200 backdrop-blur pointer-events-none">
          <Crosshair className="h-3.5 w-3.5" />
          Click video to add zoom keyframe
        </div>
      )}

      <div
        ref={barRef}
        className="absolute bottom-3 left-1/2 z-20 flex w-max max-w-[calc(100%-24px)] -translate-x-1/2 flex-wrap items-center justify-center gap-x-1.5 gap-y-1 rounded-2xl border border-zinc-800/90 bg-zinc-900/90 px-2.5 py-1.5 shadow-xl shadow-black/50 backdrop-blur"
      >
        <div className="flex items-center gap-1.5 whitespace-nowrap">
          <button
            type="button"
            onClick={() => onSeek(currentTime - 5)}
            title="Back 5s (←)"
            className={BAR_ICON_BUTTON}
          >
            <RotateCcw className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={onTogglePlay}
            title={isPlaying ? "Pause (Space)" : "Play (Space)"}
            aria-label={isPlaying ? "Pause" : "Play"}
            // The control used most is the largest on the bar.
            className="studio-btn h-10 w-10 shrink-0 rounded-xl bg-zinc-100 hover:bg-zinc-50 text-zinc-950 flex items-center justify-center pointer-coarse:h-11 pointer-coarse:w-11"
          >
            <IconSwap
              shown={isPlaying ? "pause" : "play"}
              icons={{
                play: <Play className="h-[18px] w-[18px] translate-x-px" />,
                pause: <Pause className="h-[18px] w-[18px]" />,
              }}
            />
          </button>

          <button
            type="button"
            onClick={() => onSeek(currentTime + 5)}
            title="Forward 5s (→)"
            className={BAR_ICON_BUTTON}
          >
            <RotateCw className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={toggleMute}
            title={muted ? "Unmute" : "Mute"}
            aria-label={muted ? "Unmute" : "Mute"}
            className={`${BAR_ICON_BUTTON} max-lg:hidden`}
          >
            <IconSwap
              shown={muted ? "off" : "on"}
              icons={{
                on: <Volume2 className="h-4 w-4" />,
                off: <VolumeX className="h-4 w-4" />,
              }}
            />
          </button>

          <button
            type="button"
            onClick={onToggleCaptions}
            aria-pressed={style.captions.enabled}
            aria-label="Captions"
            title={
              style.captions.enabled ? "Hide captions (S)" : "Show captions (S)"
            }
            className={`${BAR_ICON_BUTTON} max-lg:hidden ${
              style.captions.enabled ? "" : "text-zinc-500"
            }`}
          >
            <IconSwap
              shown={style.captions.enabled ? "on" : "off"}
              icons={{
                on: (
                  <span className="rounded-[4px] border border-zinc-100 bg-zinc-100 px-[3px] py-px text-[9.5px] font-semibold leading-none tracking-wide text-zinc-950">
                    CC
                  </span>
                ),
                off: (
                  <span className="rounded-[4px] border border-current px-[3px] py-px text-[9.5px] font-semibold leading-none tracking-wide">
                    CC
                  </span>
                ),
              }}
            />
          </button>

          <div className="mx-1 h-5 w-px shrink-0 bg-zinc-800 max-lg:hidden" />

          <div className="px-1 shrink-0 whitespace-nowrap text-[11px] font-medium tabular-nums text-zinc-300">
            {formatPrecise(displayTime)}
            <span className="text-zinc-600"> / </span>
            {formatPrecise(displayTotal)}
          </div>

          <button
            type="button"
            onClick={() => setMoreOpen((open) => !open)}
            aria-expanded={moreOpen}
            aria-label="More playback controls"
            className={`${BAR_ICON_BUTTON} lg:hidden ${moreOpen ? "bg-zinc-800 text-zinc-50" : ""}`}
          >
            <Ellipsis className="h-4 w-4" />
          </button>
        </div>

        {/* On a second row the divider keeps its space on both sides, so the
            row stays centered and the bar does not flip between layouts. */}
        <div
          className={`flex items-center gap-1.5 whitespace-nowrap max-lg:absolute max-lg:bottom-[calc(100%+8px)] max-lg:right-0 max-lg:max-w-[calc(100vw-20px)] max-lg:flex-wrap max-lg:justify-end max-lg:rounded-2xl max-lg:border max-lg:border-zinc-800 max-lg:bg-zinc-900 max-lg:p-1.5 max-lg:shadow-xl max-lg:shadow-black/50 ${
            moreOpen ? "origin-pop [--origin:100%_100%]" : "max-lg:hidden"
          } ${barWrapped ? "lg:pr-[15px]" : ""}`}
        >
          <button
            type="button"
            onClick={toggleMute}
            aria-label={muted ? "Unmute" : "Mute"}
            className={`${BAR_ICON_BUTTON} lg:hidden`}
          >
            <IconSwap
              shown={muted ? "off" : "on"}
              icons={{
                on: <Volume2 className="h-4 w-4" />,
                off: <VolumeX className="h-4 w-4" />,
              }}
            />
          </button>
          <div
            className={`mx-1 h-5 w-px shrink-0 bg-zinc-800 max-lg:hidden ${
              barWrapped ? "invisible" : ""
            }`}
          />

          {/* Original / Edited A/B toggle */}
          <div className="relative isolate flex shrink-0 items-center gap-0.5 rounded-lg border border-zinc-800 bg-zinc-950/60 p-0.5 pointer-coarse:border-0 pointer-coarse:p-0">
            <PillGlide className="-z-10 rounded-md bg-zinc-800" />
            <button
              type="button"
              onClick={() => {
                if (bypassEdits) onToggleBypass();
              }}
              aria-pressed={!bypassEdits}
              title="Edited playback (B to toggle)"
              className={`studio-btn rounded-md px-2 py-1 text-[10.5px] font-medium transition-colors pointer-coarse:h-10 pointer-coarse:px-2.5 ${
                !bypassEdits ? "text-zinc-50" : "text-zinc-500 hover:text-zinc-300"
              }`}
            >
              Edited
            </button>
            <button
              type="button"
              onClick={() => {
                if (!bypassEdits) onToggleBypass();
              }}
              aria-pressed={bypassEdits}
              title="Original raw playback (B to toggle)"
              className={`studio-btn rounded-md px-2 py-1 text-[10.5px] font-medium transition-colors pointer-coarse:h-10 pointer-coarse:px-2.5 ${
                bypassEdits ? "text-zinc-50" : "text-zinc-500 hover:text-zinc-300"
              }`}
            >
              Original
            </button>
          </div>

          <button
            type="button"
            onClick={() =>
              setSpeedIndex((prev) => (prev + 1) % PLAYBACK_SPEEDS.length)
            }
            title="Playback speed"
            className="studio-btn shrink-0 whitespace-nowrap rounded-lg px-2 py-1.5 text-[11px] font-medium tabular-nums text-zinc-300 hover:bg-zinc-800 hover:text-zinc-50 pointer-coarse:h-10 pointer-coarse:min-w-10"
          >
            {speed}×
          </button>

          <div
            className="flex shrink-0 items-center gap-1 whitespace-nowrap rounded-lg bg-zinc-800/80 px-2 py-1 text-[11px] font-medium text-zinc-200 tabular-nums"
            title="Current camera zoom"
          >
            <ZoomIn className="h-3.5 w-3.5 text-zinc-400" />
            {zoomScale.toFixed(2)}×
          </div>

          <button
            type="button"
            onClick={() => setClickToZoom((prev) => !prev)}
            aria-pressed={clickToZoom}
            title="Click-to-Zoom: click the preview to add a zoom keyframe"
            className={`studio-btn flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg px-2 py-1.5 text-[11px] font-medium transition-colors pointer-coarse:h-10 pointer-coarse:min-w-10 ${
              clickToZoom
                ? "bg-zinc-800 text-zinc-100"
                : "text-zinc-300 hover:bg-zinc-800 hover:text-zinc-50"
            }`}
          >
            <MousePointerClick className="h-3.5 w-3.5" />
            {/* The label shows once the bar has room for it on one row. */}
            <span className="hidden max-lg:inline min-[1340px]:inline">Click-to-Zoom</span>
          </button>
        </div>
      </div>
    </section>
  );
}
