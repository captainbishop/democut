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
import type { ProjectEDL } from "../types/edl";
import { BACKDROP_GRADIENTS, evaluateCamera } from "../engine/camera";
import {
  computeKeptRanges,
  findNextKeptTime,
  getCaptionChunk,
  sourceToEditedTime,
} from "../engine/playback";
import { clamp, formatPrecise } from "../lib/format";

interface PreviewStageProps {
  project: ProjectEDL;
  videoRef: RefObject<HTMLVideoElement>;
  currentTime: number;
  isPlaying: boolean;
  onTimeUpdate: (t: number) => void;
  onPlayingChange: (playing: boolean) => void;
  onSeek: (t: number) => void;
  onTogglePlay: () => void;
  onAddManualZoom: (targetX: number, targetY: number) => void;
}

export default function PreviewStage({
  project,
  videoRef,
  currentTime,
  isPlaying,
  onTimeUpdate,
  onPlayingChange,
  onSeek,
  onTogglePlay,
  onAddManualZoom,
}: PreviewStageProps) {
  const stageRef = useRef<HTMLDivElement | null>(null);
  const innerRef = useRef<HTMLDivElement | null>(null);
  const [stageSize, setStageSize] = useState({ w: 0, h: 0 });
  const [zoomScale, setZoomScale] = useState(1);
  const [clickToZoom, setClickToZoom] = useState(false);
  const [muted, setMuted] = useState(false);
  const [flash, setFlash] = useState<{ x: number; y: number; id: number } | null>(
    null,
  );
  const flashSeq = useRef(0);
  const lastReportedTimeRef = useRef(-1);
  const lastScaleRef = useRef(1);

  const keptRanges = useMemo(
    () => computeKeptRanges(project.source.duration, project.cuts),
    [project.source.duration, project.cuts],
  );
  const editedDuration = useMemo(
    () => keptRanges.reduce((total, [start, end]) => total + (end - start), 0),
    [keptRanges],
  );

  const captionChunk = useMemo(
    () => getCaptionChunk(currentTime, project.words),
    [currentTime, project.words],
  );

  // Latest-value refs for the 60fps loop.
  const projectRef = useRef(project);
  const keptRangesRef = useRef(keptRanges);
  const onTimeUpdateRef = useRef(onTimeUpdate);
  const onPlayingChangeRef = useRef(onPlayingChange);
  projectRef.current = project;
  keptRangesRef.current = keptRanges;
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
    const handleEnded = () => onPlayingChangeRef.current(false);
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
        const kept = keptRangesRef.current;
        let t = video.currentTime;

        if (proj && !video.paused && !video.ended && kept.length > 0) {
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

        const camera = proj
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

  const style = project.style;
  const ratio =
    style.aspectRatio === "16:9"
      ? 16 / 9
      : style.aspectRatio === "16:10"
        ? 16 / 10
        : 4 / 3;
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
  const referenceWidth = hasSize ? frameW : 640;
  const previewPadding = Math.max(0, (style.padding / 1000) * referenceWidth);
  const previewRadius = Math.max(0, (style.cornerRadius / 1000) * referenceWidth);

  function handlePreviewClick(event: ReactMouseEvent<HTMLDivElement>) {
    if (!clickToZoom) return;
    const video = videoRef.current;
    const wrapper = innerRef.current;
    if (!video || !wrapper) return;
    const rect = wrapper.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;

    const viewX = clamp((event.clientX - rect.left) / rect.width, 0, 1);
    const viewY = clamp((event.clientY - rect.top) / rect.height, 0, 1);
    const camera = evaluateCamera(
      video.currentTime,
      projectRef.current.zoomKeyframes,
    );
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

  const captionPositionClass =
    style.captions.position === "top" ? "top-3" : "bottom-3";
  const displayTime = clamp(
    sourceToEditedTime(currentTime, keptRanges),
    0,
    editedDuration,
  );

  return (
    <section
      ref={stageRef}
      className="relative min-h-[360px] lg:min-h-0 flex items-center justify-center overflow-hidden bg-[#08080c] p-6 pb-16"
    >
      <div
        className="absolute inset-0 opacity-40 pointer-events-none"
        style={{
          background:
            "radial-gradient(60% 50% at 50% 0%, rgba(99,102,241,0.18), transparent 70%)",
        }}
      />

      <div
        className="relative flex items-center justify-center max-w-full max-h-full"
        style={frameStyle}
      >
        <div
          className="relative flex w-full h-full overflow-hidden shadow-2xl shadow-black/60"
          style={{
            background: BACKDROP_GRADIENTS[style.backdrop],
            padding: previewPadding,
          }}
        >
          <div
            ref={innerRef}
            onClick={handlePreviewClick}
            className={`relative w-full h-full overflow-hidden bg-black ${
              clickToZoom ? "cursor-crosshair" : ""
            }`}
            style={{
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

            {flash && (
              <div
                className="absolute pointer-events-none z-10 h-9 w-9 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-indigo-300 bg-indigo-400/20 animate-ping"
                style={{ left: `${flash.x}%`, top: `${flash.y}%` }}
              />
            )}

            {style.captions.enabled && captionChunk.words.length > 0 && (
              <div
                className={`absolute inset-x-0 z-10 flex justify-center px-3 pointer-events-none ${captionPositionClass}`}
              >
                <div className="flex flex-wrap items-center justify-center gap-x-1.5 gap-y-0.5 max-w-[88%] rounded-xl bg-black/70 px-3 py-1.5 backdrop-blur-sm border border-white/10 shadow-lg">
                  {captionChunk.words.map((word) => {
                    const isActive =
                      style.captions.highlightActiveWord &&
                      word.id === captionChunk.activeWordId;
                    return (
                      <span
                        key={word.id}
                        className={`text-sm sm:text-base font-semibold tracking-tight leading-tight ${
                          isActive ? "text-indigo-300" : "text-white"
                        }`}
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
      </div>

      {clickToZoom && (
        <div className="absolute top-3 right-3 z-20 flex items-center gap-1.5 rounded-full border border-indigo-400/40 bg-indigo-500/20 px-2.5 py-1 text-[11px] font-medium text-indigo-200 backdrop-blur pointer-events-none">
          <Crosshair className="h-3.5 w-3.5" />
          Click video to add zoom keyframe
        </div>
      )}

      <div className="absolute bottom-3 left-1/2 z-20 -translate-x-1/2 flex flex-nowrap items-center gap-1 whitespace-nowrap rounded-2xl border border-zinc-800/90 bg-zinc-900/90 px-3 py-1.5 shadow-xl shadow-black/50 backdrop-blur">
        <button
          type="button"
          onClick={() => onSeek(currentTime - 5)}
          title="Back 5s"
          className="h-8 w-8 rounded-lg flex items-center justify-center text-zinc-300 hover:bg-zinc-800 hover:text-white transition"
        >
          <RotateCcw className="h-4 w-4" />
        </button>

        <button
          type="button"
          onClick={onTogglePlay}
          title={isPlaying ? "Pause (Space)" : "Play (Space)"}
          className="h-9 w-9 rounded-xl bg-indigo-500 hover:bg-indigo-400 text-white flex items-center justify-center shadow-lg shadow-indigo-950/50 transition"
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
          title="Forward 5s"
          className="h-8 w-8 rounded-lg flex items-center justify-center text-zinc-300 hover:bg-zinc-800 hover:text-white transition"
        >
          <RotateCw className="h-4 w-4" />
        </button>

        <button
          type="button"
          onClick={toggleMute}
          title={muted ? "Unmute" : "Mute"}
          className="h-8 w-8 rounded-lg flex items-center justify-center text-zinc-300 hover:bg-zinc-800 hover:text-white transition"
        >
          {muted ? (
            <VolumeX className="h-4 w-4" />
          ) : (
            <Volume2 className="h-4 w-4" />
          )}
        </button>

        <div className="mx-1 h-5 w-px bg-zinc-800" />

        <div className="px-1 shrink-0 whitespace-nowrap text-[11px] font-medium tabular-nums text-zinc-300">
          {formatPrecise(displayTime)}
          <span className="text-zinc-600"> / </span>
          {formatPrecise(editedDuration)}
        </div>

        <div className="mx-1 h-5 w-px bg-zinc-800" />

        <div
          className="flex shrink-0 items-center gap-1 whitespace-nowrap rounded-lg bg-zinc-800/80 px-2 py-1 text-[11px] font-medium text-zinc-200 tabular-nums"
          title="Current camera zoom"
        >
          <ZoomIn className="h-3.5 w-3.5 text-indigo-300" />
          {zoomScale.toFixed(2)}×
        </div>

        <button
          type="button"
          onClick={() => setClickToZoom((prev) => !prev)}
          title="Click-to-Zoom: click the preview to add a zoom keyframe"
          className={`flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-2 py-1.5 text-[11px] font-medium transition ${
            clickToZoom
              ? "bg-indigo-500/25 border border-indigo-400/50 text-indigo-200"
              : "border border-transparent text-zinc-300 hover:bg-zinc-800 hover:text-white"
          }`}
        >
          <MousePointerClick className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">Click-to-Zoom</span>
        </button>
      </div>
    </section>
  );
}
