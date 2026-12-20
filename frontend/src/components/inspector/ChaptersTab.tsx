import { Eye, EyeOff, Plus, Trash2 } from "lucide-react";
import type { ChapterMarker } from "../../types/edl";
import { formatPrecise } from "../../lib/format";
import { FloatingField } from "../motion/FloatingField";
import { GlideRow, usePresence } from "../motion/Glide";
import HoldToConfirm from "../motion/HoldToConfirm";
import IconSwap from "../motion/IconSwap";
import type { InspectorTabProps } from "./types";

const CHAPTER_DURATIONS = [1.2, 1.8, 2.4, 3.0, 4.0];
const ICON_BUTTON =
  "studio-btn flex h-6 w-6 shrink-0 items-center justify-center rounded-md pointer-coarse:h-10 pointer-coarse:w-10";

/** The chapter title cards, in the order they appear. */
export default function ChaptersTab({
  project,
  onUpdate,
  onSeek,
  onAddChapterAtPlayhead,
}: InspectorTabProps) {
  function updateChapter(id: string, patch: Partial<ChapterMarker>) {
    onUpdate((edl) => ({
      ...edl,
      chapters: edl.chapters.map((ch) => (ch.id === id ? { ...ch, ...patch } : ch)),
    }));
  }

  function deleteChapter(id: string) {
    onUpdate((edl) => ({
      ...edl,
      chapters: edl.chapters.filter((ch) => ch.id !== id),
    }));
  }

  function cycleChapterDuration(ch: ChapterMarker) {
    const idx = CHAPTER_DURATIONS.findIndex(
      (value) => Math.abs(value - ch.durationSec) < 0.05,
    );
    const next = CHAPTER_DURATIONS[(idx + 1) % CHAPTER_DURATIONS.length];
    updateChapter(ch.id, { durationSec: next });
  }

  const sorted = [...project.chapters].sort((a, b) => a.time - b.time);
  const numbers = new Map(sorted.map((ch, index) => [ch.id, index]));
  const rows = usePresence(sorted, (ch) => ch.id);

  return (
    <section className="space-y-3">
      <button
        type="button"
        onClick={onAddChapterAtPlayhead}
        className="studio-btn flex min-h-9 w-full items-center justify-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/50 px-3 text-[11.5px] font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800 pointer-coarse:min-h-10"
      >
        <Plus className="h-3.5 w-3.5" />
        Add chapter at playhead
      </button>

      {rows.length === 0 ? (
        <div className="rounded-xl border border-dashed border-zinc-800 p-3 text-[11px] leading-relaxed text-zinc-500">
          No chapters yet. Add one at the playhead or press{" "}
          <span className="text-zinc-300">C</span> to place a minimalist chapter
          title card.
        </div>
      ) : (
        <div data-diff="chapters">
          {rows.map(({ item: ch, leaving, entering }) => {
            const index = Math.max(0, numbers.get(ch.id) ?? 0);
            return (
              <GlideRow key={ch.id} leaving={leaving} entering={entering}>
              <div
                className={`mb-2 space-y-2 rounded-xl border border-zinc-800/90 bg-zinc-900/30 p-2.5 transition ${
                  ch.enabled ? "" : "opacity-50"
                }`}
              >
                <div className="flex items-center gap-1.5">
                  <span className="w-5 shrink-0 font-mono text-[10px] font-medium tabular-nums text-indigo-300/80">
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      onSeek(Math.min(ch.time + 0.25, ch.time + ch.durationSec / 2))
                    }
                    title="Jump to chapter"
                    className="shrink-0 text-[11px] font-medium tabular-nums text-zinc-200 transition hover:text-zinc-50 pointer-coarse:min-h-10 pointer-coarse:px-1"
                  >
                    {formatPrecise(ch.time)}
                  </button>
                  <span className="flex-1" />
                  <button
                    type="button"
                    onClick={() => cycleChapterDuration(ch)}
                    title="Cycle chapter duration"
                    className="studio-btn shrink-0 rounded-md border border-zinc-800 bg-zinc-950/60 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-zinc-400 hover:border-zinc-700 hover:text-zinc-200 pointer-coarse:min-h-10 pointer-coarse:px-2.5"
                  >
                    {ch.durationSec.toFixed(1)}s
                  </button>
                  <button
                    type="button"
                    onClick={() => updateChapter(ch.id, { enabled: !ch.enabled })}
                    title={ch.enabled ? "Disable chapter" : "Enable chapter"}
                    className={`${ICON_BUTTON} text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100`}
                  >
                    <IconSwap
                      shown={ch.enabled ? "on" : "off"}
                      icons={{
                        on: <Eye className="h-3.5 w-3.5" />,
                        off: <EyeOff className="h-3.5 w-3.5" />,
                      }}
                    />
                  </button>
                  <button
                    type="button"
                    onClick={() => deleteChapter(ch.id)}
                    title="Delete chapter"
                    className={`${ICON_BUTTON} text-zinc-500 hover:bg-rose-500/15 hover:text-rose-300`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>

                <FloatingField
                  type="text"
                  label={`Chapter ${index + 1} title`}
                  value={ch.title}
                  onChange={(event) => updateChapter(ch.id, { title: event.target.value })}
                  className="h-10 rounded-md border-zinc-800/80 bg-zinc-950/50 px-2 focus-within:border-zinc-600 pointer-coarse:h-12"
                  inputClassName="text-[11.5px] text-zinc-100"
                />
              </div>
              </GlideRow>
            );
          })}
          {project.chapters.length > 1 && (
            <HoldToConfirm
              label="Clear chapters"
              armedLabel="Press again to clear"
              onConfirm={() => onUpdate((edl) => ({ ...edl, chapters: [] }))}
              className="studio-btn h-7 w-full rounded-lg border border-zinc-800/80 text-[10.5px] font-medium text-zinc-400 outline-none hover:border-zinc-700 hover:text-zinc-200 focus-visible:ring-2 focus-visible:ring-zinc-300 data-[armed]:border-rose-400/50 data-[armed]:text-rose-200 pointer-coarse:h-10"
            >
              Clear chapters
            </HoldToConfirm>
          )}
        </div>
      )}
    </section>
  );
}
