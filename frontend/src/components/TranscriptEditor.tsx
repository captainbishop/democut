import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type MouseEvent as ReactMouseEvent,
  type ReactNode,
} from "react";
import {
  MicOff,
  RotateCcw,
  Scissors,
  Sparkles,
  VolumeX,
  Zap,
} from "lucide-react";
import type { CutSegment, ProjectEDL, TranscriptWord } from "../types/edl";
import {
  syncWordsWithCuts,
  tightenCuts,
  toggleCutsByReason,
  toggleWordRangeCut,
} from "../engine/playback";

interface TranscriptEditorProps {
  project: ProjectEDL;
  currentTime: number;
  onSeek: (t: number) => void;
  onUpdate: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
}

type CutReason = CutSegment["reason"];

const CHIPS: Array<{
  reason: Extract<CutReason, "silence" | "filler" | "retake">;
  label: string;
  activeClass: string;
  icon: typeof VolumeX;
}> = [
  {
    reason: "silence",
    label: "Silences",
    activeClass: "border-sky-400/40 bg-sky-500/15 text-sky-200",
    icon: VolumeX,
  },
  {
    reason: "filler",
    label: "Fillers",
    activeClass: "border-amber-400/40 bg-amber-500/15 text-amber-200",
    icon: Sparkles,
  },
  {
    reason: "retake",
    label: "Retakes",
    activeClass: "border-rose-400/40 bg-rose-500/15 text-rose-200",
    icon: RotateCcw,
  },
];

export default function TranscriptEditor({
  project,
  currentTime,
  onSeek,
  onUpdate,
}: TranscriptEditorProps) {
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [anchorId, setAnchorId] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const sortedWords = useMemo(
    () => project.words.slice().sort((a, b) => a.start - b.start),
    [project.words],
  );

  const silenceCuts = useMemo(
    () =>
      project.cuts
        .filter(
          (cut) => cut.reason === "silence" && cut.enabled && cut.end > cut.start,
        )
        .slice()
        .sort((a, b) => a.start - b.start),
    [project.cuts],
  );

  const activeWordId = useMemo(() => {
    const active = sortedWords.find(
      (word) => currentTime >= word.start && currentTime <= word.end,
    );
    return active ? active.id : null;
  }, [sortedWords, currentTime]);

  const selectedWords = useMemo(() => {
    if (selectedIds.length === 0) return [];
    const set = new Set(selectedIds);
    return sortedWords.filter((word) => set.has(word.id));
  }, [sortedWords, selectedIds]);
  const allSelectedCut =
    selectedWords.length > 0 && selectedWords.every((word) => word.cut);

  // Keep selection valid if the word list changes.
  useEffect(() => {
    if (selectedIds.length === 0) return;
    const valid = new Set(project.words.map((word) => word.id));
    if (selectedIds.some((id) => !valid.has(id))) {
      setSelectedIds((prev) => prev.filter((id) => valid.has(id)));
    }
  }, [project.words, selectedIds]);

  // Auto-scroll the active word into view.
  useEffect(() => {
    if (!activeWordId) return;
    const container = scrollRef.current;
    if (!container) return;
    const el = container.querySelector<HTMLElement>(
      `[data-word-id="${activeWordId}"]`,
    );
    if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [activeWordId]);

  // Backspace / Delete toggles manual cut on selected word range.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setSelectedIds([]);
        setAnchorId(null);
        return;
      }
      if (event.key !== "Backspace" && event.key !== "Delete") return;
      const target = event.target as HTMLElement | null;
      if (target) {
        const tag = target.tagName;
        if (
          tag === "INPUT" ||
          tag === "TEXTAREA" ||
          tag === "SELECT" ||
          target.isContentEditable
        ) {
          return;
        }
      }
      if (selectedIds.length === 0) return;
      event.preventDefault();
      onUpdate((edl) => toggleWordRangeCut(edl, selectedIds));
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [selectedIds, onUpdate]);

  function handleWordClick(
    event: ReactMouseEvent<HTMLButtonElement>,
    word: TranscriptWord,
    index: number,
  ) {
    event.preventDefault();
    if (event.shiftKey && anchorId) {
      const anchorIndex = sortedWords.findIndex((item) => item.id === anchorId);
      if (anchorIndex !== -1) {
        const lo = Math.min(anchorIndex, index);
        const hi = Math.max(anchorIndex, index);
        const ids = sortedWords.slice(lo, hi + 1).map((item) => item.id);
        setSelectedIds(ids);
        onUpdate((edl) => toggleWordRangeCut(edl, ids));
        return;
      }
    }
    setAnchorId(word.id);
    setSelectedIds([word.id]);
    onSeek(word.start);
  }

  function toggleSingleCut(cut: CutSegment) {
    onUpdate((edl) => {
      const cuts = edl.cuts.map((item) =>
        item.id === cut.id ? { ...item, enabled: false } : item,
      );
      return { ...edl, cuts, words: syncWordsWithCuts(edl.words, cuts) };
    });
  }

  function renderSilencePill(cut: CutSegment) {
    const duration = Math.max(0, cut.end - cut.start);
    return (
      <button
        key={cut.id}
        type="button"
        onClick={() => toggleSingleCut(cut)}
        title="Click to restore this pause"
        className="inline-flex items-center gap-1 mx-1 mb-1 px-1.5 py-0.5 rounded-md border border-sky-400/30 bg-sky-500/10 text-sky-200/90 text-[11px] font-medium hover:bg-sky-500/20 hover:border-sky-400/60 transition align-middle"
      >
        [{duration.toFixed(1)}s pause]
      </button>
    );
  }

  const items: ReactNode[] = [];
  let silenceIdx = 0;
  for (let i = 0; i < sortedWords.length; i += 1) {
    const word = sortedWords[i];
    while (
      silenceIdx < silenceCuts.length &&
      silenceCuts[silenceIdx].end <= word.start + 0.05
    ) {
      items.push(renderSilencePill(silenceCuts[silenceIdx]));
      silenceIdx += 1;
    }

    const isActive = word.id === activeWordId;
    const isSelected = selectedIds.includes(word.id);
    const kindClass =
      word.kind === "filler"
        ? "text-amber-300 decoration-amber-400/70"
        : word.kind === "retake"
          ? "text-rose-300 decoration-rose-400/70"
          : "text-zinc-200";

    items.push(
      <button
        key={word.id}
        type="button"
        data-word-id={word.id}
        onClick={(event) => handleWordClick(event, word, i)}
        title={`${word.start.toFixed(2)}s – ${word.end.toFixed(2)}s${
          word.cut ? ` · cut (${word.cutReason ?? "manual"})` : ""
        }`}
        className={[
          "inline-block mr-1 mb-0.5 px-1 py-0.5 rounded-md text-left text-[13px] leading-snug transition-colors cursor-pointer align-baseline",
          isActive
            ? "bg-indigo-500 text-white shadow-[0_0_0_1px_rgba(129,140,248,0.65)]"
            : kindClass,
          word.cut && !isActive ? "line-through opacity-45" : "",
          isSelected && !isActive
            ? "ring-2 ring-indigo-400/70 bg-indigo-500/10"
            : "",
          !isActive && !isSelected ? "hover:bg-zinc-800/80" : "",
        ]
          .filter(Boolean)
          .join(" ")}
      >
        {word.text}
      </button>,
    );
  }
  while (silenceIdx < silenceCuts.length) {
    items.push(renderSilencePill(silenceCuts[silenceIdx]));
    silenceIdx += 1;
  }

  const isEmpty = sortedWords.length === 0;

  return (
    <aside className="flex flex-col min-h-0 border-b lg:border-b-0 lg:border-r border-zinc-800/80 bg-zinc-950">
      <div className="shrink-0 px-3.5 pt-3 pb-2.5 border-b border-zinc-800/70 space-y-2.5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
              Transcript
            </h2>
            <span className="text-[10px] text-zinc-500">
              {sortedWords.length} words
            </span>
          </div>
          <span className="text-[10px] text-zinc-600 hidden xl:inline">
            click seek · shift-click cut
          </span>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            onClick={() => onUpdate(tightenCuts)}
            disabled={isEmpty}
            className="flex items-center gap-1.5 rounded-lg border border-indigo-400/40 bg-indigo-500/15 px-2.5 py-1.5 text-[11px] font-semibold text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-40 disabled:cursor-not-allowed transition"
          >
            <Zap className="h-3.5 w-3.5" />
            Tighten Pacing
          </button>

          {CHIPS.map((chip) => {
            const matching = project.cuts.filter(
              (cut) => cut.reason === chip.reason,
            );
            const count = matching.length;
            const allEnabled =
              count > 0 && matching.every((cut) => cut.enabled);
            const someEnabled = matching.some((cut) => cut.enabled);
            const Icon = chip.icon;
            return (
              <button
                key={chip.reason}
                type="button"
                disabled={count === 0}
                onClick={() =>
                  onUpdate((edl) =>
                    toggleCutsByReason(edl, chip.reason, !allEnabled),
                  )
                }
                className={`flex items-center gap-1 rounded-full border px-2 py-1 text-[10.5px] font-medium transition disabled:opacity-40 disabled:cursor-not-allowed ${
                  allEnabled
                    ? chip.activeClass
                    : someEnabled
                      ? "border-zinc-700 bg-zinc-900 text-zinc-300"
                      : "border-zinc-800 bg-zinc-950 text-zinc-500 hover:text-zinc-300"
                }`}
              >
                <Icon className="h-3 w-3" />
                {chip.label}
                <span className="tabular-nums opacity-70">{count}</span>
              </button>
            );
          })}
        </div>

        {selectedWords.length > 0 && (
          <div className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-900/70 px-2.5 py-1.5">
            <span className="text-[11px] text-zinc-400">
              {selectedWords.length} word{selectedWords.length === 1 ? "" : "s"}{" "}
              selected
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() =>
                  onUpdate((edl) =>
                    toggleWordRangeCut(
                      edl,
                      selectedIds,
                      !allSelectedCut,
                    ),
                  )
                }
                className="flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-800 px-2 py-0.5 text-[11px] font-medium text-zinc-200 hover:bg-zinc-700 transition"
              >
                {allSelectedCut ? (
                  <>
                    <RotateCcw className="h-3 w-3" />
                    Restore
                  </>
                ) : (
                  <>
                    <Scissors className="h-3 w-3" />
                    Cut
                  </>
                )}
              </button>
              <button
                type="button"
                onClick={() => {
                  setSelectedIds([]);
                  setAnchorId(null);
                }}
                className="text-[11px] text-zinc-500 hover:text-zinc-300 px-1"
              >
                Clear
              </button>
            </div>
          </div>
        )}
      </div>

      <div
        ref={scrollRef}
        className="flex-1 min-h-0 overflow-y-auto px-3.5 py-3 scrollbar-thin"
      >
        {isEmpty ? (
          <div className="h-full min-h-[180px] flex flex-col items-center justify-center text-center gap-2 text-zinc-500 px-4">
            <MicOff className="h-5 w-5" />
            <p className="text-xs leading-relaxed">
              No speech detected — use timeline &amp; auto-zoom tools
            </p>
          </div>
        ) : (
          <div className="leading-relaxed">{items}</div>
        )}
      </div>
    </aside>
  );
}
