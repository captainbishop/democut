import { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  Loader2,
  RotateCcw,
  X,
} from "lucide-react";
import type { ExportJobStatus } from "../types/edl";
import { getExportStatus, startExport } from "../api/client";

interface ExportModalProps {
  open: boolean;
  projectId: string;
  onClose: () => void;
}

export default function ExportModal({
  open,
  projectId,
  onClose,
}: ExportModalProps) {
  const [job, setJob] = useState<ExportJobStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    let timer: number | undefined;

    setJob(null);
    setError(null);
    setStarting(true);

    const poll = (jobId: string) => {
      timer = window.setTimeout(async () => {
        try {
          const status = await getExportStatus(jobId);
          if (cancelled) return;
          setJob(status);
          if (status.status === "completed") return;
          if (status.status === "failed") {
            setError(status.error || status.message || "Export failed");
            return;
          }
          poll(jobId);
        } catch (err) {
          if (!cancelled) {
            setError(err instanceof Error ? err.message : "Export failed");
          }
        }
      }, 900);
    };

    const run = async () => {
      try {
        const started = await startExport(projectId);
        if (cancelled) return;
        setJob(started);
        setStarting(false);
        if (started.status === "failed") {
          setError(started.error || started.message || "Export failed");
          return;
        }
        if (started.status === "completed") return;
        poll(started.jobId);
      } catch (err) {
        if (!cancelled) {
          setStarting(false);
          setError(err instanceof Error ? err.message : "Export failed");
        }
      }
    };

    void run();

    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [open, projectId, attempt]);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const progress = Math.round((job?.progress ?? 0) * 100);
  const completed = job?.status === "completed" && !!job.outputUrl;
  const rendering =
    !error && !completed && (starting || job?.status !== "completed");
  const message =
    job?.message ||
    (starting ? "Queueing render job…" : "Preparing export…");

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
              Export MP4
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
          {error ? (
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
                  onClick={onClose}
                  className="rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 transition"
                >
                  Close
                </button>
                <button
                  type="button"
                  onClick={() => setAttempt((value) => value + 1)}
                  className="flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-400 transition"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Retry
                </button>
              </div>
            </div>
          ) : completed ? (
            <div className="space-y-3">
              <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-950/30 px-3.5 py-2.5 text-xs text-emerald-200">
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                Export complete — ready to download
              </div>
              <video
                src={job.outputUrl ?? undefined}
                controls
                className="w-full aspect-video rounded-xl border border-zinc-800 bg-black"
              />
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 transition"
                >
                  Close
                </button>
                <a
                  href={job.outputUrl ?? "#"}
                  download
                  className="flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-400 transition"
                >
                  <Download className="h-3.5 w-3.5" />
                  Download MP4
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
                  <span className="tabular-nums text-zinc-400">
                    {rendering ? `${progress}%` : ""}
                  </span>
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
