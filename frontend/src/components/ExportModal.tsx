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

  const progress = Math.round((job?.progress ?? 0) * 100);
  const isGif = isGifPreset(job?.preset ?? preset);
  const gifNote = gifLengthNote(editedDuration);
  const isRendering = phase === "rendering";
  const message =
    job?.message || (starting ? "Saving project & queueing render…" : "Preparing export…");
  const fileSize = formatFileSize(job?.fileSizeBytes);
  const previewStyle = previewBoxStyle(aspectRatio);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !isRendering) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Export"
        className="studio-card flex max-h-full w-full max-w-lg flex-col overflow-hidden rounded-2xl"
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
              className="studio-btn h-7 w-7 rounded-lg flex items-center justify-center text-zinc-400 hover:bg-zinc-800 hover:text-zinc-50 disabled:cursor-not-allowed disabled:opacity-35 disabled:hover:bg-transparent disabled:hover:text-zinc-400"
              title={isRendering ? "Wait for the render to finish" : "Close"}
              aria-label={isRendering ? "Wait for the render to finish" : "Close"}
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="min-h-0 overflow-y-auto p-5 space-y-4">
          {phase === "select" ? (
            <div className="space-y-4">
              <div className="space-y-2">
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
                          ? "border-zinc-600 bg-zinc-900/80 ring-1 ring-zinc-400/30"
                          : blocked
                            ? "border-zinc-800 bg-zinc-900/30"
                            : "border-zinc-800 bg-zinc-900/30 hover:border-zinc-700 hover:bg-zinc-900/60"
                      }`}
                    >
                      <span
                        className={`h-9 w-9 shrink-0 rounded-lg flex items-center justify-center border ${
                          selected
                            ? "border-zinc-600 bg-zinc-800 text-zinc-100"
                            : "border-zinc-800 bg-zinc-900 text-zinc-400"
                        }`}
                      >
                        <Icon className="h-4 w-4" />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span
                          className={`flex items-center gap-2 text-xs font-semibold ${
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
                        className={`h-4 w-4 shrink-0 rounded-full border flex items-center justify-center ${
                          selected
                            ? "border-zinc-200 bg-zinc-100"
                            : "border-zinc-600"
                        }`}
                      >
                        {selected && (
                          <span className="h-1.5 w-1.5 rounded-full bg-zinc-950" />
                        )}
                      </span>
                    </button>
                  );
                })}
              </div>
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="studio-btn rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => void handleStart()}
                  className="studio-btn flex items-center gap-1.5 rounded-lg bg-zinc-100 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-zinc-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  Start Export
                </button>
              </div>
            </div>
          ) : phase === "error" ? (
            <div className="space-y-3">
              <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-950/40 px-3.5 py-3 text-xs text-rose-200">
                <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-400" />
                <ErrorText text={error ?? ""} />
              </div>
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={handleExportAnother}
                  className="studio-btn rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
                >
                  Export Another Format
                </button>
                <button
                  type="button"
                  onClick={() => void handleStart()}
                  className="studio-btn flex items-center gap-1.5 rounded-lg bg-zinc-100 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-zinc-50"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Retry
                </button>
              </div>
            </div>
          ) : phase === "completed" && job?.outputUrl ? (
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-500/30 bg-emerald-950/30 px-3.5 py-2.5 text-xs text-emerald-200">
                <span className="flex items-center gap-2">
                  <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                  Export complete. Ready to download.
                </span>
                {fileSize && (
                  <span className="shrink-0 rounded-full border border-emerald-400/30 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-emerald-100">
                    {fileSize}
                  </span>
                )}
              </div>
              {isGif ? (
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
                  className="mx-auto block rounded-xl border border-zinc-800 bg-black object-contain"
                  style={previewStyle}
                />
              )}
              <div className="flex flex-wrap items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={handleExportAnother}
                  className="studio-btn rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
                >
                  Export Another Format
                </button>
                {!isGif && (
                  <>
                    <a
                      href={`/api/projects/${projectId}/subtitles?format=srt`}
                      download
                      title="Download time-remapped SRT subtitles"
                      className="studio-btn rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
                    >
                      SRT
                    </a>
                    <a
                      href={`/api/projects/${projectId}/subtitles?format=vtt`}
                      download
                      title="Download time-remapped WebVTT subtitles"
                      className="studio-btn rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
                    >
                      VTT
                    </a>
                  </>
                )}
                <a
                  href={job.outputUrl}
                  download
                  className="studio-btn flex items-center gap-1.5 rounded-lg bg-zinc-100 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-zinc-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  {isGif ? "Download GIF" : "Download MP4"}
                </a>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="flex items-center gap-2 text-zinc-300">
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-zinc-400" />
                    {message}
                  </span>
                  <span className="tabular-nums text-zinc-400">{progress}%</span>
                </div>
                <div
                  role="progressbar"
                  aria-label="Export progress"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={progress}
                  className="h-2 w-full overflow-hidden rounded-full bg-zinc-900 border border-zinc-800"
                >
                  <div
                    className="h-full rounded-full bg-zinc-100 transition-[width] duration-500"
                    style={{ width: `${Math.max(progress, starting ? 4 : 0)}%` }}
                  />
                </div>
              </div>
              <div className="flex items-center justify-end">
                <button
                  type="button"
                  onClick={onClose}
                  className="studio-btn rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
                >
                  Hide
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
