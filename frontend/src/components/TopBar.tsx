import {
  AlertCircle,
  Check,
  Clapperboard,
  Download,
  Loader2,
  Plus,
  Redo2,
  Undo2,
} from "lucide-react";
import type { ProjectEDL } from "../types/edl";
import { formatClock } from "../lib/format";

export type SaveState = "saved" | "dirty" | "saving" | "error";

interface TopBarProps {
  project: ProjectEDL;
  editedDuration: number;
  saveState: SaveState;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
  onNewProject: () => void;
  onExport: () => void;
}

export default function TopBar({
  project,
  editedDuration,
  saveState,
  canUndo,
  canRedo,
  onUndo,
  onRedo,
  onNewProject,
  onExport,
}: TopBarProps) {
  const rawDuration = project.source.duration;
  const deltaPct =
    rawDuration > 0 ? ((editedDuration - rawDuration) / rawDuration) * 100 : 0;
  const deltaLabel = `${deltaPct > 0 ? "+" : ""}${Math.round(deltaPct)}%`;
  const target = project.style.targetDurationSec;
  const onTarget = editedDuration <= target;

  return (
    <header className="h-14 shrink-0 min-w-0 border-b border-zinc-800/80 bg-zinc-950/95 px-4 flex items-center gap-4">
      <div className="flex items-center gap-2.5 font-semibold tracking-tight shrink-0">
        <div className="h-7 w-7 rounded-lg bg-indigo-500/20 border border-indigo-400/40 flex items-center justify-center text-indigo-300">
          <Clapperboard className="h-4 w-4" />
        </div>
        <span>DemoCut</span>
        <span className="hidden sm:inline text-[10px] font-normal text-zinc-400 bg-zinc-900 border border-zinc-800 rounded-full px-2 py-0.5">
          Studio
        </span>
      </div>

      <div className="hidden md:block h-5 w-px bg-zinc-800" />

      <div
        className="min-w-0 flex-1 text-xs text-zinc-300 truncate"
        title={project.source.filename}
      >
        {project.source.filename}
      </div>

      <div className="flex items-center gap-2 shrink-0">
        <div
          className={`flex shrink-0 items-center gap-2 rounded-full border px-3 py-1 text-[11px] font-medium tabular-nums ${
            onTarget
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              : "border-amber-500/30 bg-amber-500/10 text-amber-300"
          }`}
          title={`Target duration ${formatClock(target)}`}
        >
          <span className="hidden sm:inline text-[10px] uppercase tracking-wider opacity-70">
            Pacing
          </span>
          <span>
            Raw {formatClock(rawDuration)} <span className="opacity-60">→</span> Edited{" "}
            {formatClock(editedDuration)}
          </span>
          <span
            className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
              onTarget
                ? "bg-emerald-400/20 text-emerald-200"
                : "bg-amber-400/20 text-amber-200"
            }`}
          >
            {deltaLabel}
          </span>
        </div>

        <div className="hidden lg:flex items-center gap-1.5 text-[11px] text-zinc-500 min-w-[68px] justify-end">
          {saveState === "saving" && (
            <>
              <Loader2 className="h-3 w-3 animate-spin" />
              <span>Saving…</span>
            </>
          )}
          {saveState === "dirty" && (
            <>
              <span className="h-1.5 w-1.5 rounded-full bg-amber-400" />
              <span>Unsaved</span>
            </>
          )}
          {saveState === "saved" && (
            <>
              <Check className="h-3 w-3 text-emerald-400" />
              <span>Saved</span>
            </>
          )}
          {saveState === "error" && (
            <>
              <AlertCircle className="h-3 w-3 text-rose-400" />
              <span className="text-rose-400">Save failed</span>
            </>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-0.5 rounded-lg border border-zinc-800 bg-zinc-900/60 p-0.5">
          <button
            type="button"
            onClick={onUndo}
            disabled={!canUndo}
            title="Undo (Ctrl+Z)"
            aria-label="Undo"
            className="h-7 w-7 rounded-md flex items-center justify-center text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 disabled:opacity-35 disabled:cursor-not-allowed transition"
          >
            <Undo2 className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={onRedo}
            disabled={!canRedo}
            title="Redo (Ctrl+Shift+Z)"
            aria-label="Redo"
            className="h-7 w-7 rounded-md flex items-center justify-center text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 disabled:opacity-35 disabled:cursor-not-allowed transition"
          >
            <Redo2 className="h-3.5 w-3.5" />
          </button>
        </div>

        <button
          type="button"
          onClick={onNewProject}
          className="flex shrink-0 items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/60 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 hover:text-zinc-100 transition"
        >
          <Plus className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">New Project</span>
        </button>

        <button
          type="button"
          onClick={onExport}
          className="flex shrink-0 items-center gap-1.5 rounded-lg bg-indigo-500 hover:bg-indigo-400 px-3 py-1.5 text-xs font-semibold text-white shadow-lg shadow-indigo-950/50 transition"
        >
          <Download className="h-3.5 w-3.5" />
          Export MP4
        </button>
      </div>
    </header>
  );
}
