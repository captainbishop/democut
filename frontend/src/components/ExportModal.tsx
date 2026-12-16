import { useEffect, useState } from "react";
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
import type { ExportJobStatus, ExportPreset } from "../types/edl";
import { getExportStatus } from "../api/client";

interface ExportModalProps {
  open: boolean;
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
    description: "Demos, HackerSquad & YouTube · 1080p · 30fps · H.264 + AAC",
    icon: Monitor,
  },
  {
    id: "social-720p",
    title: "Social 720p MP4",
    description: "Compact for X, Discord & web · 720p · 30fps · lightweight",
    icon: Smartphone,
  },
  {
    id: "preview-gif",
    title: "Animated GIF",
    description: "Looping preview for READMEs & PRs · 540p · 12fps · palette GIF",
    icon: ImageIcon,
  },
];

type Phase = "select" | "rendering" | "completed" | "error";

function formatFileSize(bytes: number | null | undefined): string | null {
  if (bytes === null || bytes === undefined || bytes <= 0) return null;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function ExportModal({
  open,
  onClose,
  onStartExport,
}: ExportModalProps) {
  const [preset, setPreset] = useState<ExportPreset>("studio-1080p");
  const [phase, setPhase] = useState<Phase>("select");
  const [job, setJob] = useState<ExportJobStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  // Reset to the preset selector whenever the modal opens.
  useEffect(() => {
    if (!open) return;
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
            setError(status.error || status.message || "Export failed");
            setPhase("error");
            return;
          }
          poll();
        } catch (err) {
          if (!cancelled) {
            setError(err instanceof Error ? err.message : "Export failed");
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
  }, [open, phase, activeJobId]);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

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
        setError(started.error || started.message || "Export failed");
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
      setError(err instanceof Error ? err.message : "Export failed");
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
  const isGif = (job?.preset ?? preset) === "preview-gif";
  const message =
    job?.message || (starting ? "Saving project & queueing render…" : "Preparing export…");
  const fileSize = formatFileSize(job?.fileSizeBytes);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl shadow-black/70 overflow-hidden">
        <div className="flex items-center justify-between border-b border-zinc-800/80 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold tracking-tight text-zinc-100">
              {phase === "select" ? "Choose export format" : "Export"}
            </h2>
            <p className="text-[11px] text-zinc-500 mt-0.5">
              Deterministic render with framing, captions &amp; camera motion
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="h-7 w-7 rounded-lg flex items-center justify-center text-zinc-400 hover:bg-zinc-800 hover:text-white transition"
            title="Close"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-5 space-y-4">
          {phase === "select" ? (
            <div className="space-y-4">
              <div className="space-y-2">
                {PRESET_OPTIONS.map((option) => {
                  const Icon = option.icon;
                  const selected = preset === option.id;
                  return (
                    <button
                      key={option.id}
                      type="button"
                      onClick={() => setPreset(option.id)}
                      aria-pressed={selected}
                      className={`w-full flex items-center gap-3 rounded-xl border px-3.5 py-3 text-left transition ${
                        selected
                          ? "border-indigo-400/70 bg-indigo-500/10 ring-1 ring-indigo-400/40"
                          : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700 hover:bg-zinc-900"
                      }`}
                    >
                      <span
                        className={`h-9 w-9 shrink-0 rounded-lg flex items-center justify-center border ${
                          selected
                            ? "border-indigo-400/50 bg-indigo-500/20 text-indigo-200"
                            : "border-zinc-800 bg-zinc-900 text-zinc-400"
                        }`}
                      >
                        <Icon className="h-4 w-4" />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-xs font-semibold text-zinc-100">
                          {option.title}
                        </span>
                        <span className="block text-[11px] text-zinc-400 mt-0.5 leading-relaxed">
                          {option.description}
                        </span>
                      </span>
                      <span
                        className={`h-4 w-4 shrink-0 rounded-full border flex items-center justify-center ${
                          selected
                            ? "border-indigo-400 bg-indigo-500"
                            : "border-zinc-600"
                        }`}
                      >
                        {selected && (
                          <span className="h-1.5 w-1.5 rounded-full bg-white" />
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
                  className="rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 transition"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => void handleStart()}
                  className="flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-400 transition"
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
                <div className="space-y-1">
                  <div className="font-medium">Export failed</div>
                  <div className="text-rose-300/80 leading-relaxed break-words">
                    {error}
                  </div>
                </div>
              </div>
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={handleExportAnother}
                  className="rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 transition"
                >
                  Export Another Format
                </button>
                <button
                  type="button"
                  onClick={() => void handleStart()}
                  className="flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-400 transition"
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
                  Export complete — ready to download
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
                  alt="Animated GIF preview"
                  className="w-full rounded-xl border border-zinc-800 bg-black"
                />
              ) : (
                <video
                  src={job.outputUrl}
                  controls
                  className="w-full aspect-video rounded-xl border border-zinc-800 bg-black"
                />
              )}
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={handleExportAnother}
                  className="rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 transition"
                >
                  Export Another Format
                </button>
                <a
                  href={job.outputUrl}
                  download
                  className="flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-400 transition"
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
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-300" />
                    {message}
                  </span>
                  <span className="tabular-nums text-zinc-400">{progress}%</span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-900 border border-zinc-800">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-cyan-400 transition-[width] duration-500"
                    style={{ width: `${Math.max(progress, starting ? 4 : 0)}%` }}
                  />
                </div>
              </div>
              <div className="flex items-center justify-end">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 transition"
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
