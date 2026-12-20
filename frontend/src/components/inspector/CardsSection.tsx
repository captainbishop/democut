import { useEffect, useRef, useState } from "react";
import { ChevronDown, Eye, EyeOff, Minus, Plus, Trash2 } from "lucide-react";
import type { ProjectEDL } from "../../types/edl";
import {
  TITLE_CARDS,
  TITLE_CARD_MAX_SEC,
  TITLE_CARD_MIN_SEC,
  addTitleCard,
  cardText,
  cleanCardLines,
  projectAccent,
  removeTitleCard,
  starterCard,
  updateTitleCard,
  type TitleCard,
  type TitleCardAlign,
  type TitleCardAnimation,
  type TitleCardGround,
  type TitleCardKind,
} from "../../engine/titleCards";
import { playheadTime, selectCard, useSelectedCard } from "../../lib/cardSession";
import { formatPrecise } from "../../lib/format";

interface CardsSectionProps {
  project: ProjectEDL;
  onSeek: (t: number) => void;
  onUpdate: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
}

const STARTERS: Array<{ kind: TitleCardKind; label: string; hint: string }> = [
  { kind: "title", label: "Intro", hint: "A title at the start of the video" },
  { kind: "section", label: "Section", hint: "A title at the playhead" },
  { kind: "end", label: "End", hint: "A closing card at the end of the video" },
];
const KINDS: Array<{ value: TitleCardKind; label: string }> = [
  { value: "title", label: "Title" },
  { value: "section", label: "Section" },
  { value: "end", label: "End" },
];
const ANIMATIONS: Array<{ value: TitleCardAnimation; label: string; hint: string }> = [
  { value: "words", label: "Words", hint: "Each word arrives in the accent color" },
  { value: "rise", label: "Rise", hint: "Lines rise and fade in" },
  { value: "fade", label: "Fade", hint: "The text fades in" },
  { value: "type", label: "Typed", hint: "The text is typed out with a caret" },
];
const GROUNDS: Array<{ value: TitleCardGround; label: string; hint: string }> = [
  { value: "auto", label: "Auto", hint: "Light or dark, to suit the backdrop" },
  { value: "light", label: "Light", hint: "Dark text on a light ground" },
  { value: "dark", label: "Dark", hint: "Light text on a dark ground" },
  { value: "blur", label: "Blur", hint: "The video, blurred and dimmed" },
];
const ALIGNS: Array<{ value: TitleCardAlign; label: string }> = [
  { value: "center", label: "Center" },
  { value: "left", label: "Left" },
];
const KIND_LABELS: Record<TitleCardKind, string> = {
  title: "Title",
  section: "Section",
  end: "End",
};
const DURATION_STEP = 0.5;
const COMMIT_DELAY_MS = 350;

const FIELD =
  "w-full rounded-md border border-zinc-800/80 bg-zinc-950/50 px-2 py-1.5 text-[12px] text-zinc-100 placeholder:text-zinc-600 outline-none transition-colors focus:border-zinc-600 pointer-coarse:py-2 pointer-coarse:text-[16px]";
const ICON_BUTTON =
  "studio-btn flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 pointer-coarse:h-10 pointer-coarse:w-10";

/**
 * A text field that keeps what is being typed and saves it after a short
 * pause, so typing a line is one undo step instead of one for each letter.
 */
function DraftField({
  value,
  label,
  placeholder,
  rows,
  maxLength,
  saved,
  onCommit,
}: {
  value: string;
  label: string;
  placeholder: string;
  rows?: number;
  maxLength?: number;
  /** What a draft is saved as, to tell a save of this draft from an outside change. */
  saved: (draft: string) => string;
  onCommit: (value: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  const timer = useRef<number | null>(null);
  const pending = useRef<string | null>(null);
  const draftRef = useRef(draft);
  draftRef.current = draft;
  const commitRef = useRef(onCommit);
  commitRef.current = onCommit;
  const savedRef = useRef(saved);
  savedRef.current = saved;

  // An undo or a text command changes the value from outside the field. A
  // save of what is being typed must not reset it, or a new empty line
  // would vanish mid-thought.
  useEffect(() => {
    if (pending.current === null && savedRef.current(draftRef.current) !== value) {
      setDraft(value);
    }
  }, [value]);

  function flush() {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
    if (pending.current === null) return;
    const next = pending.current;
    pending.current = null;
    commitRef.current(next);
  }

  useEffect(() => flush, []);

  function change(next: string) {
    setDraft(next);
    pending.current = next;
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(flush, COMMIT_DELAY_MS);
  }

  const shared = {
    value: draft,
    placeholder,
    maxLength,
    "aria-label": label,
    onBlur: flush,
    className: FIELD,
  };
  return rows ? (
    <textarea
      {...shared}
      rows={rows}
      onChange={(event) => change(event.target.value)}
      className={`${FIELD} resize-none leading-snug`}
    />
  ) : (
    <input
      {...shared}
      type="text"
      onChange={(event) => change(event.target.value)}
    />
  );
}

function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: Array<{ value: T; label: string; hint?: string }>;
  onChange: (value: T) => void;
}) {
  return (
    <div className="space-y-1">
      <span className="text-[11px] text-zinc-400">{label}</span>
      <div
        role="group"
        aria-label={label}
        className="grid gap-0.5 rounded-lg border border-zinc-800/80 bg-zinc-900/40 p-0.5"
        style={{ gridTemplateColumns: `repeat(${options.length}, minmax(0, 1fr))` }}
      >
        {options.map((option) => {
          const active = option.value === value;
          return (
            <button
              key={option.value}
              type="button"
              title={option.hint}
              aria-pressed={active}
              onClick={() => onChange(option.value)}
              className={`studio-btn rounded-md py-1.5 text-[10.5px] font-medium transition-colors pointer-coarse:py-2.5 pointer-coarse:text-[12px] ${
                active ? "bg-zinc-800 text-zinc-50" : "text-zinc-500 hover:text-zinc-200"
              }`}
            >
              {option.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function AccentField({
  card,
  fallback,
  onChange,
}: {
  card: TitleCard;
  fallback: string;
  onChange: (accent: string | null) => void;
}) {
  const shown = card.accent ?? fallback;
  const [draft, setDraft] = useState(shown);
  const timer = useRef<number | null>(null);
  useEffect(() => setDraft(shown), [shown]);
  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
    },
    [],
  );

  // A color picker reports every step of a drag. Save once it settles.
  function pick(next: string) {
    setDraft(next);
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => onChange(next), COMMIT_DELAY_MS);
  }

  return (
    <div className="space-y-1">
      <span className="text-[11px] text-zinc-400">Accent color</span>
      <div className="flex items-center gap-2">
        <input
          type="color"
          value={draft}
          aria-label="Accent color"
          onChange={(event) => pick(event.target.value)}
          className="h-7 w-9 shrink-0 cursor-pointer rounded-md border border-zinc-800 bg-transparent p-0.5 pointer-coarse:h-10 pointer-coarse:w-12"
        />
        <span className="font-mono text-[11px] tabular-nums text-zinc-400">{draft}</span>
        <span className="flex-1" />
        {card.accent ? (
          <button
            type="button"
            onClick={() => onChange(null)}
            className="studio-btn rounded-md border border-zinc-800 px-2 py-1 text-[10.5px] font-medium text-zinc-300 hover:border-zinc-700 hover:text-zinc-50 pointer-coarse:py-2"
          >
            Use project color
          </button>
        ) : (
          <span className="text-[10.5px] text-zinc-500">Project color</span>
        )}
      </div>
    </div>
  );
}

/** Add, edit and remove the title cards that cover the whole frame. */
export default function CardsSection({ project, onSeek, onUpdate }: CardsSectionProps) {
  const cards = [...(project.cards ?? [])].sort((a, b) => a.start - b.start);
  const selectedId = useSelectedCard();
  const [notice, setNotice] = useState("");
  const selectedRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    selectedRef.current?.scrollIntoView({ block: "nearest" });
  }, [selectedId]);

  function patch(id: string, change: Partial<Omit<TitleCard, "id">>) {
    onUpdate((edl) => updateTitleCard(edl, id, change));
  }

  function jumpTo(card: TitleCard) {
    // Land where the words have arrived, not on the first empty frame.
    onSeek(card.start + Math.min(1.2, card.duration * 0.4));
  }

  function add(kind: TitleCardKind) {
    const card = starterCard(project, kind, playheadTime());
    if (!card) {
      setNotice("There is no room for another card. Shorten or remove one first.");
      return;
    }
    setNotice("");
    onUpdate((edl) => addTitleCard(edl, card));
    selectCard(card.id);
    jumpTo(card);
  }

  function remove(card: TitleCard) {
    onUpdate((edl) => removeTitleCard(edl, card.id));
    if (selectedId === card.id) selectCard(null);
  }

  function changeDuration(card: TitleCard, delta: number) {
    const next = Math.min(
      TITLE_CARD_MAX_SEC,
      Math.max(TITLE_CARD_MIN_SEC, Math.round((card.duration + delta) * 10) / 10),
    );
    const fitted = updateTitleCard(project, card.id, { duration: next }).cards?.find(
      (item) => item.id === card.id,
    );
    onUpdate((edl) => updateTitleCard(edl, card.id, { duration: next }));
    setNotice(
      delta > 0 && fitted && fitted.duration < next
        ? "This card already runs up to the next card or the end of the video."
        : "",
    );
  }

  return (
    <section className="space-y-3 border-t border-zinc-800/80 pt-4" data-cards-section>
      <div className="flex items-baseline justify-between">
        <h3 className="text-[12px] font-semibold text-zinc-100">Title cards</h3>
        <span className="text-[10.5px] tabular-nums text-zinc-500">
          {cards.length === 0 ? "None" : cards.length}
        </span>
      </div>

      <div className="space-y-1">
        <span className="text-[11px] text-zinc-400">Add card</span>
        <div className="grid grid-cols-3 gap-1.5">
          {STARTERS.map((starter) => (
            <button
              key={starter.kind}
              type="button"
              title={starter.hint}
              onClick={() => add(starter.kind)}
              className="studio-btn flex items-center justify-center gap-1 rounded-lg border border-zinc-800 bg-zinc-900/50 px-2 py-2 text-[11.5px] font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800 pointer-coarse:py-3"
            >
              <Plus className="h-3.5 w-3.5 shrink-0" />
              {starter.label}
            </button>
          ))}
        </div>
      </div>

      {notice && (
        <p role="status" className="text-[11px] leading-relaxed text-amber-300">
          {notice}
        </p>
      )}

      {cards.length === 0 ? (
        <div className="rounded-xl border border-dashed border-zinc-800 p-3 text-[11px] leading-relaxed text-zinc-500">
          A title card fills the frame with a few words while the recording
          plays on underneath. Start with an intro, mark a section at the
          playhead, or close with an end card.
        </div>
      ) : (
        <div className="space-y-2">
          {cards.map((card, index) => {
            const open = selectedId === card.id;
            const summary = cardText(card) || "No text yet";
            return (
              <div
                key={card.id}
                ref={open ? selectedRef : undefined}
                data-card-id={card.id}
                className={`rounded-xl border bg-zinc-900/30 transition-colors ${
                  open ? "border-zinc-600" : "border-zinc-800/90"
                } ${card.enabled ? "" : "opacity-60"}`}
              >
                <div className="flex items-center gap-1 p-1.5 pl-2.5">
                  <button
                    type="button"
                    aria-expanded={open}
                    aria-label={`Card ${index + 1}: ${summary}`}
                    onClick={() => selectCard(open ? null : card.id)}
                    className="flex min-w-0 flex-1 items-center gap-2 rounded-md py-1 text-left outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 pointer-coarse:py-2"
                  >
                    <span className="w-4 shrink-0 font-mono text-[10px] font-medium tabular-nums text-zinc-500">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[12px] font-medium text-zinc-100">
                        {summary}
                      </span>
                      <span className="block text-[10.5px] tabular-nums text-zinc-500">
                        {KIND_LABELS[card.kind]} · {formatPrecise(card.start)} ·{" "}
                        {card.duration.toFixed(1)}s
                      </span>
                    </span>
                    <ChevronDown
                      className={`h-3.5 w-3.5 shrink-0 text-zinc-500 transition-transform ${
                        open ? "rotate-180" : ""
                      }`}
                    />
                  </button>
                  <button
                    type="button"
                    onClick={() => patch(card.id, { enabled: !card.enabled })}
                    title={card.enabled ? "Hide card" : "Show card"}
                    aria-label={card.enabled ? "Hide card" : "Show card"}
                    className={ICON_BUTTON}
                  >
                    {card.enabled ? (
                      <Eye className="h-3.5 w-3.5" />
                    ) : (
                      <EyeOff className="h-3.5 w-3.5" />
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => remove(card)}
                    title="Delete card"
                    aria-label="Delete card"
                    className={`${ICON_BUTTON} hover:bg-rose-500/15 hover:text-rose-300`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>

                {open && (
                  <div className="space-y-3 border-t border-zinc-800/80 p-2.5">
                    <div className="space-y-1">
                      <span className="text-[11px] text-zinc-400">
                        Text, up to {TITLE_CARDS.maxLines} lines
                      </span>
                      <DraftField
                        value={card.lines.join("\n")}
                        label="Card text"
                        placeholder="One line of text on each row"
                        rows={3}
                        saved={(text) => cleanCardLines(text).join("\n")}
                        onCommit={(text) => patch(card.id, { lines: cleanCardLines(text) })}
                      />
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div className="space-y-1">
                        <span className="text-[11px] text-zinc-400">Chip</span>
                        <DraftField
                          value={card.chip ?? ""}
                          label="Chip"
                          placeholder="macOS"
                          maxLength={TITLE_CARDS.maxChipChars}
                          saved={(text) => text.trim()}
                          onCommit={(text) => patch(card.id, { chip: text.trim() || null })}
                        />
                      </div>
                      <div className="space-y-1">
                        <span className="text-[11px] text-zinc-400">Wordmark</span>
                        <DraftField
                          value={card.wordmark ?? ""}
                          label="Wordmark"
                          placeholder="Product name"
                          maxLength={TITLE_CARDS.maxWordmarkChars}
                          saved={(text) => text.trim()}
                          onCommit={(text) =>
                            patch(card.id, { wordmark: text.trim() || null })
                          }
                        />
                      </div>
                    </div>

                    <div className="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => jumpTo(card)}
                        title="Jump to card"
                        className="studio-btn rounded-md border border-zinc-800 px-2 py-1.5 text-[11px] font-medium tabular-nums text-zinc-200 hover:border-zinc-700 hover:text-zinc-50 pointer-coarse:py-2.5"
                      >
                        Jump to {formatPrecise(card.start)}
                      </button>
                      <div
                        role="group"
                        aria-label="Duration"
                        className="flex items-center gap-1"
                      >
                        <button
                          type="button"
                          aria-label="Shorter"
                          disabled={card.duration <= TITLE_CARD_MIN_SEC}
                          onClick={() => changeDuration(card, -DURATION_STEP)}
                          className={`${ICON_BUTTON} border border-zinc-800 disabled:opacity-40`}
                        >
                          <Minus className="h-3.5 w-3.5" />
                        </button>
                        <span className="w-10 text-center text-[11.5px] font-medium tabular-nums text-zinc-200">
                          {card.duration.toFixed(1)}s
                        </span>
                        <button
                          type="button"
                          aria-label="Longer"
                          disabled={card.duration >= TITLE_CARD_MAX_SEC}
                          onClick={() => changeDuration(card, DURATION_STEP)}
                          className={`${ICON_BUTTON} border border-zinc-800 disabled:opacity-40`}
                        >
                          <Plus className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    <Choice
                      label="Animation"
                      value={card.animation}
                      options={ANIMATIONS}
                      onChange={(animation) => patch(card.id, { animation })}
                    />
                    <Choice
                      label="Ground"
                      value={card.ground}
                      options={GROUNDS}
                      onChange={(ground) => patch(card.id, { ground })}
                    />
                    <div className="grid grid-cols-[3fr_2fr] gap-2">
                      <Choice
                        label="Kind"
                        value={card.kind}
                        options={KINDS}
                        onChange={(kind) => patch(card.id, { kind })}
                      />
                      <Choice
                        label="Alignment"
                        value={card.align}
                        options={ALIGNS}
                        onChange={(align) => patch(card.id, { align })}
                      />
                    </div>
                    <AccentField
                      card={card}
                      fallback={projectAccent(project.style)}
                      onChange={(accent) => patch(card.id, { accent })}
                    />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
