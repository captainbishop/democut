import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type MouseEvent as ReactMouseEvent,
  type ReactNode,
} from "react";
import { Check, ChevronDown, ChevronUp, Copy, MicOff, RotateCcw, Scissors, Zap } from "lucide-react";
import type { CutSegment, ProjectEDL, TranscriptWord } from "../types/edl";
import {
  syncWordsWithCuts,
  tightenCuts,
  toggleCutsByReason,
  toggleWordRangeCut,
} from "../engine/playback";
import { useEdlDiff } from "../lib/studioBus";
import {
  firstMatchFrom,
  matchCountLabel,
  matchingWordIds,
  stepMatch,
} from "../lib/transcriptSearch";
import HoldToConfirm from "./motion/HoldToConfirm";
import { useScrollMemory } from "./motion/hooks";
import IconSwap from "./motion/IconSwap";
import PopBadge from "./motion/PopBadge";
import SearchExpand, { type SearchExpandHandle } from "./motion/SearchExpand";

interface TranscriptEditorProps {
  project: ProjectEDL;
  currentTime: number;
  onSeek: (t: number) => void;
  onUpdate: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
  shortcutsDisabled?: boolean;
}

type CutReason = CutSegment["reason"];

const CHIPS: Array<{
  reason: Extract<CutReason, "silence" | "filler" | "retake">;
  label: string;
  dotClass: string;
  activeClass: string;
}> = [
  {
    reason: "silence",
    label: "Silences",
    dotClass: "bg-sky-400",
    activeClass: "border-sky-400/30 bg-sky-500/10 text-sky-200",
  },
  {
    reason: "filler",
    label: "Fillers",
    dotClass: "bg-amber-400",
    activeClass: "border-amber-400/30 bg-amber-500/10 text-amber-200",
  },
  {
    reason: "retake",
    label: "Retakes",
    dotClass: "bg-rose-400",
    activeClass: "border-rose-400/30 bg-rose-500/10 text-rose-200",
  },
];

export default function TranscriptEditor({
  project,
  currentTime,
  onSeek,
  onUpdate,
  shortcutsDisabled = false,
}: TranscriptEditorProps) {
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [anchorId, setAnchorId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  // Which match Enter last stepped to, or -1 before the first step.
  const [matchIndex, setMatchIndex] = useState(-1);
  const searchRef = useRef<SearchExpandHandle | null>(null);
  const diff = useEdlDiff();
  const changedWords = useMemo(() => new Set(diff.wordIds), [diff]);
  const [copied, setCopied] = useState(false);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const silenceMode = project.style.silenceMode ?? "cut";
  const silenceSpeed = project.style.silenceSpeed ?? 2.5;

  const sortedWords = useMemo(
    () => project.words.slice().sort((a, b) => a.start - b.start),
    [project.words],
  );

  const cleanTranscript = useMemo(
    () =>
      sortedWords
        .filter((word) => !word.cut)
        .map((word) => word.text.trim())
        .filter(Boolean)
        .join(" "),
    [sortedWords],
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

  const enabledCutCount = useMemo(
    () => project.cuts.filter((cut) => cut.enabled && cut.end > cut.start).length,
    [project.cuts],
  );

  const matchIds = useMemo(() => matchingWordIds(sortedWords, query), [sortedWords, query]);
  const matchSet = useMemo(() => new Set(matchIds), [matchIds]);
  const currentMatchId = matchIndex >= 0 ? (matchIds[matchIndex] ?? null) : null;
  useScrollMemory(scrollRef, `transcript:${project.projectId}`);

  // A new query starts the stepping over.
  useEffect(() => setMatchIndex(-1), [query]);

  /** Go to the next or previous match, show it and move the playhead there. */
  function stepSearch(direction: 1 | -1) {
    if (matchIds.length === 0) return;
    const next =
      matchIndex < 0 && direction === 1
        ? firstMatchFrom(sortedWords, matchIds, currentTime)
        : stepMatch(matchIndex, matchIds.length, direction);
    setMatchIndex(next);
    const word = sortedWords.find((item) => item.id === matchIds[next]);
    if (!word) return;
    onSeek(word.start);
    scrollRef.current
      ?.querySelector<HTMLElement>(`[data-word-id="${CSS.escape(word.id)}"]`)
      ?.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  // "/" and Ctrl or Cmd+F open the search from anywhere in the Studio.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (shortcutsDisabled) return;
      const find = (event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "f";
      const slash = event.key === "/" && !event.ctrlKey && !event.metaKey && !event.altKey;
      if (!find && !slash) return;
      const target = event.target as HTMLElement | null;
      const typing =
        target !== null &&
        (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable);
      if (slash && typing) return;
      event.preventDefault();
      searchRef.current?.focus();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [shortcutsDisabled]);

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

  useEffect(
    () => () => {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    },
    [],
  );

  async function handleCopyTranscript() {
    if (!cleanTranscript) return;
    try {
      await navigator.clipboard.writeText(cleanTranscript);
      setCopied(true);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => {
        setCopied(false);
        copyTimerRef.current = null;
      }, 1500);
    } catch {
      // Clipboard access can fail in insecure contexts; fail quietly.
    }
  }

  // Backspace / Delete toggles manual cut on selected word range.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (shortcutsDisabled) return;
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
  }, [selectedIds, onUpdate, shortcutsDisabled]);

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

  function restoreAllCuts() {
    onUpdate((edl) => {
      const cuts = edl.cuts.map((item) =>
        item.enabled ? { ...item, enabled: false } : item,
      );
      return { ...edl, cuts, words: syncWordsWithCuts(edl.words, cuts) };
    });
  }

  function renderSilencePill(cut: CutSegment) {
    const duration = Math.max(0, cut.end - cut.start);
    const speedup = silenceMode === "speedup";
    return (
      <button
        key={cut.id}
        type="button"
        onClick={() => toggleSingleCut(cut)}
        title={
          speedup
            ? `Click to play this pause at normal speed`
            : "Click to restore this pause"
        }
        className={`studio-btn inline-flex items-center gap-1 mx-1 mb-0.5 px-1.5 py-0.5 rounded-md border text-[11px] font-medium transition-colors align-middle ${
          speedup
            ? "border-amber-400/25 bg-amber-500/10 text-amber-200/80 hover:border-amber-400/50 hover:text-amber-100"
            : "border-zinc-800 bg-zinc-900/70 text-zinc-400 hover:border-zinc-600 hover:text-zinc-200"
        }`}
      >
        <span
          className={`h-1.5 w-1.5 rounded-full ${
            speedup ? "bg-amber-400/80" : "bg-sky-400/80"
          }`}
        />
        {speedup
          ? `[${duration.toFixed(1)}s → ${silenceSpeed}×]`
          : `[${duration.toFixed(1)}s pause]`}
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
    const isSearchHit = matchSet.has(word.id);
    const isCurrentHit = word.id === currentMatchId;
    const kindClass =
      word.kind === "filler"
        ? "text-amber-300/90 decoration-amber-400/60"
        : word.kind === "retake"
          ? "text-rose-300/90 decoration-rose-400/60"
          : "text-zinc-200";

    items.push(
      <button
        key={word.id}
        type="button"
        data-word-id={word.id}
        data-word-marked={changedWords.has(word.id) ? "" : undefined}
        onClick={(event) => handleWordClick(event, word, i)}
        title={`${word.start.toFixed(2)}s – ${word.end.toFixed(2)}s${
          word.cut ? ` · cut (${word.cutReason ?? "manual"})` : ""
        }`}
        className={[
          "inline-block mr-1 mb-0.5 px-1.5 py-0.5 rounded-md text-left text-[13.5px] leading-6 cursor-pointer align-baseline pointer-coarse:mb-1.5 pointer-coarse:px-2 pointer-coarse:py-1.5",
          isActive
            ? "bg-zinc-100 text-zinc-950 font-semibold"
            : isCurrentHit
              ? "bg-amber-400/45 text-amber-50 ring-1 ring-amber-300/80"
              : isSearchHit
                ? "bg-amber-400/20 text-amber-100"
                : kindClass,
          word.cut && !isActive ? "line-through opacity-40" : "",
          isSelected && !isActive
            ? "ring-1 ring-zinc-400/70 bg-zinc-800/80 text-zinc-100"
            : "",
          !isActive && !isSelected && !isSearchHit
            ? "hover:bg-zinc-900"
            : "",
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
    <aside className="studio-transcript flex flex-col min-h-0 border-b lg:border-b-0 lg:border-r border-zinc-800/80 bg-zinc-950">
      <div className="shrink-0 px-3.5 pt-3 pb-2.5 border-b border-zinc-800/70 space-y-2.5">
        <div className="relative flex min-h-7 items-center justify-between gap-2 pointer-coarse:min-h-10">
          <div className="flex items-baseline gap-2 min-w-0">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
              Transcript
            </h2>
            <span
              title={`${sortedWords.length} words`}
              className="shrink-0 whitespace-nowrap text-[10px] text-zinc-500 tabular-nums"
            >
              {sortedWords.length}w
            </span>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {enabledCutCount > 0 && (
              <HoldToConfirm
                label="Restore all cuts"
                onConfirm={restoreAllCuts}
                armedLabel="Again to restore"
                className="studio-btn flex items-center gap-1 rounded-md px-1.5 py-1 text-[10.5px] font-medium text-zinc-500 hover:bg-zinc-900 hover:text-zinc-200 transition-colors data-[armed]:text-rose-300"
              >
                <RotateCcw className="h-3 w-3" />
                Restore all
                <PopBadge value={enabledCutCount} className="tabular-nums opacity-70" />
              </HoldToConfirm>
            )}
            <button
              type="button"
              onClick={() => void handleCopyTranscript()}
              disabled={!cleanTranscript}
              aria-label={copied ? "Clean transcript copied" : "Copy clean transcript"}
              title={copied ? "Copied!" : "Copy clean transcript"}
              className={`studio-btn flex h-6 w-6 items-center justify-center rounded-md transition-colors disabled:opacity-40 disabled:cursor-not-allowed pointer-coarse:h-9 pointer-coarse:w-9 ${
                copied
                  ? "text-emerald-300"
                  : "text-zinc-500 hover:bg-zinc-900 hover:text-zinc-200"
              }`}
            >
              <IconSwap
                shown={copied ? "done" : "copy"}
                icons={{
                  copy: <Copy className="h-3.5 w-3.5" />,
                  done: <Check className="h-3.5 w-3.5" />,
                }}
              />
            </button>
            {/* Keeps the room the closed search icon takes. */}
            <span aria-hidden="true" className="w-7 pointer-coarse:w-10" />
          </div>
          <SearchExpand
            ref={searchRef}
            value={query}
            onChange={setQuery}
            label="Search transcript"
            title="Search transcript (/)"
            placeholder="Search words"
            className="absolute right-0 top-1/2 -translate-y-1/2 bg-zinc-950"
            onKeyDown={(event) => {
              if (event.key !== "Enter") return;
              event.preventDefault();
              stepSearch(event.shiftKey ? -1 : 1);
            }}
            trailing={
              <span className="flex shrink-0 items-center gap-0.5">
                <span
                  aria-live="polite"
                  className="px-1 text-[10px] tabular-nums text-zinc-500"
                >
                  {matchCountLabel(query, matchIndex, matchIds.length)}
                </span>
                {matchIds.length > 1 && (
                  <>
                    <button
                      type="button"
                      aria-label="Previous match"
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => stepSearch(-1)}
                      className="studio-btn flex h-6 w-5 items-center justify-center rounded text-zinc-400 hover:text-zinc-100 pointer-coarse:h-9 pointer-coarse:w-7"
                    >
                      <ChevronUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      aria-label="Next match"
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => stepSearch(1)}
                      className="studio-btn flex h-6 w-5 items-center justify-center rounded text-zinc-400 hover:text-zinc-100 pointer-coarse:h-9 pointer-coarse:w-7"
                    >
                      <ChevronDown className="h-3.5 w-3.5" />
                    </button>
                  </>
                )}
              </span>
            }
          />
        </div>

        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            type="button"
            onClick={() => onUpdate(tightenCuts)}
            disabled={isEmpty}
            className="studio-btn flex items-center gap-1.5 rounded-lg border border-zinc-700/80 bg-zinc-900/60 px-2.5 py-1.5 text-[11px] font-semibold text-zinc-200 hover:border-zinc-600 hover:bg-zinc-800 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            <Zap className="h-3.5 w-3.5 text-zinc-400" />
            Tighten
          </button>

          {CHIPS.map((chip) => {
            const matching = project.cuts.filter(
              (cut) => cut.reason === chip.reason,
            );
            const count = matching.length;
            const allEnabled =
              count > 0 && matching.every((cut) => cut.enabled);
            const someEnabled = matching.some((cut) => cut.enabled);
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
                className={`studio-btn flex items-center gap-1.5 rounded-lg border px-2 py-1 text-[10.5px] font-medium transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                  allEnabled
                    ? chip.activeClass
                    : someEnabled
                      ? "border-zinc-700 bg-zinc-900 text-zinc-300"
                      : "border-zinc-800/80 bg-zinc-900/30 text-zinc-500 hover:border-zinc-700 hover:text-zinc-300"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${chip.dotClass} ${
                    allEnabled ? "" : "opacity-40"
                  }`}
                />
                {chip.label}
                <PopBadge value={count} className="tabular-nums opacity-60" />
              </button>
            );
          })}
        </div>

        {selectedWords.length > 0 && (
          <div className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-900/60 px-2.5 py-1.5">
            <span className="text-[11px] text-zinc-400 tabular-nums">
              {selectedWords.length} word{selectedWords.length === 1 ? "" : "s"}{" "}
              selected
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() =>
                  onUpdate((edl) =>
                    toggleWordRangeCut(edl, selectedIds, !allSelectedCut),
                  )
                }
                className="studio-btn flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-800 px-2 py-0.5 text-[11px] font-medium text-zinc-100 hover:bg-zinc-700 transition-colors"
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
                className="studio-btn rounded px-1 py-0.5 text-[11px] text-zinc-500 hover:text-zinc-200"
              >
                Clear
              </button>
            </div>
          </div>
        )}
      </div>

      <div
        ref={scrollRef}
        className="flex-1 min-h-0 overflow-y-auto px-4 py-4 scrollbar-thin"
      >
        {isEmpty ? (
          <div className="h-full min-h-[180px] flex flex-col items-center justify-center text-center gap-2 text-zinc-500 px-4">
            <MicOff className="h-5 w-5" />
            <p className="text-xs leading-relaxed">
              No speech detected — use timeline &amp; auto-zoom tools
            </p>
          </div>
        ) : (
          <div className="text-[13.5px] leading-8">{items}</div>
        )}
      </div>
    </aside>
  );
}
