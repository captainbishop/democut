import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  Image as ImageIcon,
  Loader2,
  Monitor,
  RotateCcw,
  Smartphone,
  X,
} from "lucide-react";
import type {
  ExportJobStatus,
  ExportPreset,
  VideoStyle,
} from "../types/edl";
import { getExportStatus } from "../api/client";
import { formatClock } from "../lib/format";
import { errorText } from "../lib/errors";
import {
  exportFailureText,
  gifLengthNote,
  isGifPreset,
  previewBoxStyle,
} from "../lib/exportPresets";
import ErrorText from "./ErrorText";
import IconSwap from "./motion/IconSwap";
import { PillGlide } from "./motion/PillTabs";
import ProgressButton from "./motion/ProgressButton";
import { Handoff, Skeleton } from "./motion/Skeleton";
import useMagnetic from "./motion/useMagnetic";

interface ExportModalProps {
  open: boolean;
  projectId: string;
  aspectRatio: VideoStyle["aspectRatio"];
  editedDuration: number;
  onClose: () => void;
  onStartExport: (preset: ExportPreset) => Promise<ExportJobStatus>;
}

interface PresetOption {
  id: ExportPreset;
  title: string;
  description: string;
  icon: typeof Monitor;
}

const PRESET_OPTIONS: PresetOption[] = [
  {
    id: "studio-1080p",
    title: "Studio 1080p MP4",
    description: "Demos, HackerSquad & YouTube · 30fps · H.264 + AAC",
    icon: Monitor,
  },
  {
    id: "social-720p",
    title: "Social 720p MP4",
    description: "Compact for X, Discord & web · 30fps · lightweight",
    icon: Smartphone,
  },
  {
    id: "preview-gif",
    title: "Animated GIF",
    description: "Looping preview for READMEs & PRs · 12fps · no sound",
    icon: ImageIcon,
  },
];

const RESOLUTIONS: Record<
  ExportPreset,
  Record<VideoStyle["aspectRatio"], string>
> = {
  "studio-1080p": {
    "16:9": "1920×1080",
    "16:10": "1920×1200",
    "4:3": "1440×1080",
    "1:1": "1080×1080",
    "9:16": "1080×1920",
  },
  "social-720p": {
    "16:9": "1280×720",
    "16:10": "1280×800",
    "4:3": "960×720",
    "1:1": "720×720",
    "9:16": "720×1280",
  },
  "preview-gif": {
    "16:9": "960×540",
    "16:10": "960×600",
    "4:3": "720×540",
    "1:1": "540×540",
    "9:16": "540×960",
  },
};

type Phase = "select" | "rendering" | "completed" | "error";

function formatFileSize(bytes: number | null | undefined): string | null {
  if (bytes === null || bytes === undefined || bytes <= 0) return null;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function ExportModal({
  open,
  projectId,
  aspectRatio,
  editedDuration,
  onClose,
  onStartExport,
}: ExportModalProps) {
  const [preset, setPreset] = useState<ExportPreset>("studio-1080p");
  const [phase, setPhase] = useState<Phase>("select");
  const [job, setJob] = useState<ExportJobStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const primaryRef = useRef<HTMLButtonElement | null>(null);
  const downloadRef = useRef<HTMLAnchorElement | null>(null);
  useMagnetic(primaryRef, open);

  // The download takes the place of the progress, and the focus with it.
  useEffect(() => {
    if (phase === "completed") downloadRef.current?.focus();
  }, [phase]);

  // Hide closes the dialog while a render is still running. Reopening it for
  // the same project picks that render back up.
  const resumable = useRef(false);
  resumable.current =
    phase === "rendering" && job !== null && job.projectId === projectId;

  // Otherwise start from the preset selector whenever the modal opens.
  useEffect(() => {
    if (!open || resumable.current) return;
    setPreset("studio-1080p");
    setPhase("select");
    setJob(null);
    setError(null);
    setStarting(false);
  }, [open]);

  const activeJobId = job?.jobId ?? null;

  useEffect(() => {
    if (!open || phase !== "rendering" || !activeJobId) return;
    let cancelled = false;
    let timer: number | undefined;

    const poll = () => {
      timer = window.setTimeout(async () => {
        try {
          const status = await getExportStatus(activeJobId);
          if (cancelled) return;
          setJob(status);
          if (status.status === "completed") {
            setPhase("completed");
            return;
          }
          if (status.status === "failed") {
            setError(status.error || status.message || exportFailureText(status.preset));
            setPhase("error");
            return;
          }
          poll();
        } catch (err) {
          if (!cancelled) {
            setError(errorText(err, exportFailureText(preset)));
            setPhase("error");
          }
        }
      }, 900);
    };

    poll();
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [open, phase, activeJobId, preset]);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && phase !== "rendering") onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose, phase]);

  if (!open) return null;

  const handleStart = async () => {
    setError(null);
    setJob(null);
    setStarting(true);
    setPhase("rendering");
    try {
      const started = await onStartExport(preset);
      setJob(started);
      setStarting(false);
      if (started.status === "failed") {
        setError(started.error || started.message || exportFailureText(preset));
        setPhase("error");
        return;
      }
      if (started.status === "completed") {
        setPhase("completed");
        return;
      }
      // Polling effect picks up the job id once state commits.
    } catch (err) {
      setStarting(false);
      setError(errorText(err, exportFailureText(preset)));
      setPhase("error");
    }
  };

  const handleExportAnother = () => {
    setJob(null);
    setError(null);
    setStarting(false);
    setPhase("select");
  };

  const isGif = isGifPreset(job?.preset ?? preset);
  const gifNote = gifLengthNote(editedDuration);
  const isRendering = phase === "rendering";
  const message =
    job?.message || (starting ? "Saving project & queueing render…" : "Preparing export…");
  const fileSize = formatFileSize(job?.fileSizeBytes);
  const previewStyle = previewBoxStyle(aspectRatio);

  const SECONDARY =
    "studio-btn rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 max-sm:min-h-11 max-sm:px-3.5 max-sm:text-[14px]";
  const PRIMARY =
    "magnetic studio-btn flex items-center justify-center gap-1.5 rounded-lg bg-zinc-100 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-zinc-50 max-sm:min-h-12 max-sm:flex-1 max-sm:px-4 max-sm:text-[15px]";
  const showPreview = phase === "rendering" || (phase === "completed" && Boolean(job?.outputUrl));

  return (
    <div
      className="modal-backdrop fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !isRendering) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Export"
        className="modal-sheet studio-card flex max-h-full w-full max-w-lg flex-col overflow-hidden rounded-2xl"
      >
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-zinc-800/80 px-5 py-3.5">
          <div className="min-w-0">
            <h2 className="text-sm font-semibold tracking-tight text-zinc-100">
              {phase === "select" ? "Choose export format" : "Export"}
            </h2>
            <p className="text-[11px] text-zinc-500 mt-0.5">
              Deterministic render with framing, captions &amp; camera motion
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <span
              className="rounded-md border border-zinc-800 bg-zinc-900/60 px-2 py-1 text-[10.5px] font-medium tabular-nums text-zinc-400"
              title="Edited duration"
            >
              {formatClock(editedDuration)} edited
            </span>
            <button
              type="button"
              onClick={() => {
                if (!isRendering) onClose();
              }}
              disabled={isRendering}
              className="studio-btn h-7 w-7 rounded-lg flex items-center justify-center text-zinc-400 hover:bg-zinc-800 hover:text-zinc-50 disabled:cursor-not-allowed disabled:opacity-35 disabled:hover:bg-transparent disabled:hover:text-zinc-400 max-sm:h-11 max-sm:w-11"
              title={isRendering ? "Wait for the render to finish" : "Close"}
              aria-label={isRendering ? "Wait for the render to finish" : "Close"}
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto p-5 space-y-4">
          {phase === "select" && (
            <div role="group" aria-label="Export format" className="relative isolate space-y-2">
              <PillGlide className="-z-10 rounded-xl bg-zinc-900/80 ring-1 ring-zinc-400/40" />
              {PRESET_OPTIONS.map((option) => {
                const Icon = option.icon;
                const selected = preset === option.id;
                const note = isGifPreset(option.id) ? gifNote : null;
                const blocked = note?.blocked ?? false;
                return (
                  <button
                    key={option.id}
                    type="button"
                    onClick={() => setPreset(option.id)}
                    aria-pressed={selected}
                    disabled={blocked}
                    className={`studio-btn w-full flex items-center gap-3 rounded-xl border px-3.5 py-3 text-left disabled:cursor-not-allowed ${
                      selected
                        ? "border-zinc-600"
                        : blocked
                          ? "border-zinc-800 bg-zinc-900/30"
                          : "border-zinc-800 hover:border-zinc-700"
                    }`}
                  >
                    <span
                      className={`h-9 w-9 shrink-0 rounded-lg flex items-center justify-center border transition-colors ${
                        selected
                          ? "border-zinc-600 bg-zinc-800 text-zinc-100"
                          : "border-zinc-800 bg-zinc-900 text-zinc-400"
                      }`}
                    >
                      <Icon className="h-4 w-4" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span
                        className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-xs font-semibold ${
                          blocked ? "text-zinc-500" : "text-zinc-100"
                        }`}
                      >
                        {option.title}
                        <span className="rounded-md border border-zinc-800 bg-zinc-950/60 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-zinc-400">
                          {RESOLUTIONS[option.id][aspectRatio]}
                        </span>
                      </span>
                      <span
                        className={`block text-[11px] mt-0.5 leading-relaxed ${
                          blocked ? "text-zinc-500" : "text-zinc-400"
                        }`}
                      >
                        {option.description}
                      </span>
                      {note && (
                        <span className="block text-[11px] text-amber-300 mt-1 leading-relaxed">
                          {note.text}
                        </span>
                      )}
                    </span>
                    <span
                      className={`h-4 w-4 shrink-0 rounded-full border flex items-center justify-center transition-colors ${
                        selected ? "border-zinc-200 bg-zinc-100" : "border-zinc-600"
                      }`}
                    >
                      <span
                        className={`h-1.5 w-1.5 rounded-full bg-zinc-950 transition-transform duration-200 ${
                          selected ? "scale-100" : "scale-0"
                        }`}
                      />
                    </span>
                  </button>
                );
              })}
            </div>
          )}

          {phase === "error" && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-950/40 px-3.5 py-3 text-xs text-rose-200"
            >
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-400" />
              <ErrorText text={error ?? ""} />
            </div>
          )}

          {showPreview && (
            <div className="space-y-3">
              <div
                aria-live="polite"
                className={`flex min-h-10 items-center justify-between gap-2 rounded-xl border px-3.5 py-2 text-xs transition-colors ${
                  phase === "completed"
                    ? "border-emerald-500/30 bg-emerald-950/30 text-emerald-200"
                    : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                }`}
              >
                <span className="flex min-w-0 items-center gap-2">
                  <IconSwap
                    shown={phase === "completed" ? "done" : "busy"}
                    icons={{
                      busy: <Loader2 className="h-4 w-4 animate-spin text-zinc-400" />,
                      done: <CheckCircle2 className="h-4 w-4 text-emerald-400" />,
                    }}
                    className="shrink-0"
                  />
                  <span className="min-w-0 break-words">
                    {phase === "completed" ? "Export complete. Ready to download." : message}
                  </span>
                </span>
                {phase === "completed" && fileSize && (
                  <span className="shrink-0 rounded-full border border-emerald-400/30 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-emerald-100">
                    {fileSize}
                  </span>
                )}
              </div>
              {/* The placeholder has the shape of the finished file, which fades in over it. */}
              <Handoff
                ready={phase === "completed"}
                className="justify-items-center"
                skeleton={
                  <div className="relative mx-auto overflow-hidden rounded-xl" style={previewStyle}>
                    <Skeleton className="absolute inset-0 rounded-xl" />
                  </div>
                }
              >
                {job?.outputUrl &&
                  (isGif ? (
                    <img
                      src={job.outputUrl}
                      alt="Preview of the exported GIF"
                      className="mx-auto block rounded-xl border border-zinc-800 bg-black object-contain"
                      style={previewStyle}
                    />
                  ) : (
                    <video
                      src={job.outputUrl}
                      controls
                      playsInline
                      className="mx-auto block rounded-xl border border-zinc-800 bg-black object-contain"
                      style={previewStyle}
                    />
                  ))}
              </Handoff>
            </div>
          )}
        </div>

        {/* The main button keeps one place in every step: bottom right. */}
        <div className="modal-footer flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-zinc-800/80 px-5 py-3">
          {phase === "select" && (
            <button type="button" onClick={onClose} className={SECONDARY}>
              Cancel
            </button>
          )}
          {phase === "rendering" && (
            <button type="button" onClick={onClose} className={SECONDARY}>
              Hide
            </button>
          )}
          {(phase === "error" || phase === "completed") && (
            <button type="button" onClick={handleExportAnother} className={SECONDARY}>
              Export Another Format
            </button>
          )}
          {phase === "completed" && !isGif && (
            <>
              <a
                href={`/api/projects/${projectId}/subtitles?format=srt`}
                download
                title="Download time-remapped SRT subtitles"
                className={`${SECONDARY} inline-flex items-center font-medium`}
              >
                SRT
              </a>
              <a
                href={`/api/projects/${projectId}/subtitles?format=vtt`}
                download
                title="Download time-remapped WebVTT subtitles"
                className={`${SECONDARY} inline-flex items-center font-medium`}
              >
                VTT
              </a>
            </>
          )}
          {phase === "completed" && job?.outputUrl ? (
            <a ref={downloadRef} href={job.outputUrl} download className={PRIMARY}>
              <Download className="h-3.5 w-3.5" />
              {isGif ? "Download GIF" : "Download MP4"}
            </a>
          ) : (
            <ProgressButton
              ref={primaryRef}
              type="button"
              busy={isRendering}
              progress={starting ? null : (job?.progress ?? 0)}
              progressLabel="Export progress"
              busyLabel="Rendering"
              onClick={() => void handleStart()}
              label={
                phase === "error" ? (
                  <>
                    <RotateCcw className="h-3.5 w-3.5" />
                    Retry
                  </>
                ) : (
                  <>
                    <Download className="h-3.5 w-3.5" />
                    Start Export
                  </>
                )
              }
              className={PRIMARY}
            />
          )}
        </div>
      </div>
    </div>
  );
}
