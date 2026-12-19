import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type MouseEvent as ReactMouseEvent,
  type RefObject,
} from "react";
import {
  Crosshair,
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
import {
  computePlaybackSpans,
  findActiveSpan,
  findNextKeptTime,
  getCaptionChunk,
  sourceToEditedTime,
} from "../engine/playback";
import { clamp, formatPrecise } from "../lib/format";

const ASPECT_VALUES: Record<VideoStyle["aspectRatio"], number> = {
  "16:9": 16 / 9,
  "16:10": 16 / 10,
  "4:3": 4 / 3,
  "1:1": 1,
  "9:16": 9 / 16,
};

/** Mirrors backend/app/services/renderer.py::CAPTION_SIZE_FACTORS. */
const CAPTION_SIZE_FACTORS: Record<VideoStyle["captions"]["size"], number> = {
  small: 0.8,
  medium: 1,
  large: 1.3,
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
  onAddManualZoom: (targetX: number, targetY: number) => void;
}

const PLAYBACK_SPEEDS = [1, 1.25, 1.5, 2] as const;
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
  onAddManualZoom,
}: PreviewStageProps) {
  const stageRef = useRef<HTMLDivElement | null>(null);
  const innerRef = useRef<HTMLDivElement | null>(null);
  const [stageSize, setStageSize] = useState({ w: 0, h: 0 });
  const [zoomScale, setZoomScale] = useState(1);
  const [clickToZoom, setClickToZoom] = useState(false);
  const [muted, setMuted] = useState(false);
  const [speedIndex, setSpeedIndex] = useState(0);
  const [flash, setFlash] = useState<{ x: number; y: number; id: number } | null>(
    null,
  );
  const flashSeq = useRef(0);
  const lastReportedTimeRef = useRef(-1);
  const lastScaleRef = useRef(1);

  const style = project.style;
  const captionSize = style.captions.size ?? "medium";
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

  const captionChunk = useMemo(
    () => getCaptionChunk(currentTime, project.words),
    [currentTime, project.words],
  );

  const activeSpan = useMemo(
    () => (bypassEdits ? null : findActiveSpan(currentTime, spans)),
    [bypassEdits, currentTime, spans],
  );
  const fastForwarding =
    !bypassEdits && activeSpan !== null && activeSpan.speed > 1;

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
  mutedRef.current = muted;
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
  const availH = Math.max(140, stageSize.h - 48 - 64);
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

  // Caption pill metrics scaled proportionally to frame height (renderer.py parity)
  // so subtitles stay compact and never obscure the screen recording.
  const captionFontSize = Math.max(
    9,
    Math.round(shortSide * 0.026 * (CAPTION_SIZE_FACTORS[captionSize] ?? 1)),
  );
  const captionPadX = Math.max(8, Math.round(captionFontSize * 0.7));
  const captionPadY = Math.max(3, Math.round(captionFontSize * 0.34));
  const captionGapX = Math.max(4, Math.round(captionFontSize * 0.35));
  const captionRadius = Math.max(6, Math.round(captionFontSize * 0.55));
  const captionMargin = Math.max(6, Math.round(shortSide / 44));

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

  const captionAtTop = style.captions.position === "top";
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
      className="relative min-h-[360px] lg:min-h-0 flex items-center justify-center overflow-hidden bg-zinc-950 p-6 pb-16"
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
              boxShadow: style.shadow
                ? "0 30px 80px -20px rgba(0,0,0,0.8), 0 12px 28px -12px rgba(0,0,0,0.55)"
                : "none",
            }}
          >
            <video
              ref={videoRef}
              src={project.source.mediaUrl}
              playsInline
              preload="auto"
              className="absolute inset-0 h-full w-full object-cover will-change-transform"
              style={{ transformOrigin: "center center" }}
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

            {activeChapter && (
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
                  style={{ fontSize: chapterTitleSize }}
                >
                  {activeChapter.chapter.title}
                </span>
              </div>
            )}

            {flash && (
              <div
                className="absolute pointer-events-none z-10 h-9 w-9 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-indigo-300 bg-indigo-400/20 animate-ping"
                style={{ left: `${flash.x}%`, top: `${flash.y}%` }}
              />
            )}
          </div>

          {!bypassEdits &&
            style.captions.enabled &&
            !(activeSpan !== null && activeSpan.speed > 1 && activeSpan.muted) &&
            captionChunk.words.length > 0 && (
              <div
                className="pointer-events-none absolute inset-x-0 z-20 flex justify-center px-3"
                style={{
                  top: captionAtTop ? captionMargin : undefined,
                  bottom: captionAtTop ? undefined : captionMargin,
                }}
              >
                <div
                  className="inline-flex max-w-[90%] items-center justify-center overflow-hidden whitespace-nowrap border border-white/12 bg-black/80 shadow-lg backdrop-blur-sm"
                  style={{
                    padding: `${captionPadY}px ${captionPadX}px`,
                    gap: `${captionGapX}px`,
                    borderRadius: captionRadius,
                  }}
                >
                  {captionChunk.words.map((word) => {
                    const isActive =
                      style.captions.highlightActiveWord &&
                      word.id === captionChunk.activeWordId;
                    return (
                      <span
                        key={word.id}
                        className={`font-semibold tracking-tight leading-none ${
                          isActive ? "text-indigo-300" : "text-white"
                        }`}
                        style={{ fontSize: captionFontSize }}
                      >
                        {word.text}
                      </span>
                    );
                  })}
                </div>
              </div>
            )}
        </div>
      </div>

      {clickToZoom && (
        <div className="absolute top-3 right-3 z-20 flex items-center gap-1.5 rounded-full border border-zinc-700 bg-zinc-900/90 px-2.5 py-1 text-[11px] font-medium text-zinc-200 backdrop-blur pointer-events-none">
          <Crosshair className="h-3.5 w-3.5" />
          Click video to add zoom keyframe
        </div>
      )}

      <div className="absolute bottom-3 left-1/2 z-20 max-w-[calc(100%-24px)] -translate-x-1/2 flex flex-nowrap items-center gap-1.5 whitespace-nowrap rounded-2xl border border-zinc-800/90 bg-zinc-900/90 px-2.5 py-1.5 shadow-xl shadow-black/50 backdrop-blur">
        <button
          type="button"
          onClick={() => onSeek(currentTime - 5)}
          title="Back 5s (←)"
          className="studio-btn h-8 w-8 shrink-0 rounded-lg flex items-center justify-center text-zinc-300 hover:bg-zinc-800 hover:text-zinc-50"
        >
          <RotateCcw className="h-4 w-4" />
        </button>

        <button
          type="button"
          onClick={onTogglePlay}
          title={isPlaying ? "Pause (Space)" : "Play (Space)"}
          className="studio-btn h-9 w-9 shrink-0 rounded-xl bg-zinc-100 hover:bg-zinc-50 text-zinc-950 flex items-center justify-center"
        >
          {isPlaying ? (
            <Pause className="h-4 w-4" />
          ) : (
            <Play className="h-4 w-4 translate-x-px" />
          )}
        </button>

        <button
          type="button"
          onClick={() => onSeek(currentTime + 5)}
          title="Forward 5s (→)"
          className="studio-btn h-8 w-8 shrink-0 rounded-lg flex items-center justify-center text-zinc-300 hover:bg-zinc-800 hover:text-zinc-50"
        >
          <RotateCw className="h-4 w-4" />
        </button>

        <button
          type="button"
          onClick={toggleMute}
          title={muted ? "Unmute" : "Mute"}
          className="studio-btn h-8 w-8 shrink-0 rounded-lg flex items-center justify-center text-zinc-300 hover:bg-zinc-800 hover:text-zinc-50"
        >
          {muted ? (
            <VolumeX className="h-4 w-4" />
          ) : (
            <Volume2 className="h-4 w-4" />
          )}
        </button>

        <div className="mx-1 h-5 w-px shrink-0 bg-zinc-800" />

        <div className="px-1 shrink-0 whitespace-nowrap text-[11px] font-medium tabular-nums text-zinc-300">
          {formatPrecise(displayTime)}
          <span className="text-zinc-600"> / </span>
          {formatPrecise(displayTotal)}
        </div>

        <div className="mx-1 h-5 w-px shrink-0 bg-zinc-800" />

        {/* Original / Edited A/B toggle */}
        <div className="flex shrink-0 items-center gap-0.5 rounded-lg border border-zinc-800 bg-zinc-950/60 p-0.5">
          <button
            type="button"
            onClick={() => {
              if (bypassEdits) onToggleBypass();
            }}
            aria-pressed={!bypassEdits}
            title="Edited playback (B to toggle)"
            className={`studio-btn rounded-md px-2 py-1 text-[10.5px] font-medium transition-colors ${
              !bypassEdits
                ? "bg-zinc-800 text-zinc-50"
                : "text-zinc-500 hover:text-zinc-300"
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
            className={`studio-btn rounded-md px-2 py-1 text-[10.5px] font-medium transition-colors ${
              bypassEdits
                ? "bg-zinc-800 text-zinc-50"
                : "text-zinc-500 hover:text-zinc-300"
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
          className="studio-btn shrink-0 whitespace-nowrap rounded-lg px-2 py-1.5 text-[11px] font-medium tabular-nums text-zinc-300 hover:bg-zinc-800 hover:text-zinc-50"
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
          title="Click-to-Zoom: click the preview to add a zoom keyframe"
          className={`studio-btn flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-2 py-1.5 text-[11px] font-medium transition-colors ${
            clickToZoom
              ? "bg-zinc-800 text-zinc-100"
              : "text-zinc-300 hover:bg-zinc-800 hover:text-zinc-50"
          }`}
        >
          <MousePointerClick className="h-3.5 w-3.5" />
          <span className="hidden xl:inline">Click-to-Zoom</span>
        </button>
      </div>
    </section>
  );
}
