import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { CircleAlert, Sparkles, X } from "lucide-react";
import type { CommandResponse } from "../types/edl";
import {
  hasAppliedEdit,
  nothingUnderstood,
  receiptChips,
  type ReceiptChipKind,
} from "../lib/commandReceipt";
import { errorText } from "../lib/errors";
import { shortModelName } from "../lib/format";
import { receiptTarget } from "../lib/receiptTargets";
import { replayEdlDiff, requestStudio, useStudioRequest } from "../lib/studioBus";
import { GlideRow, usePresence } from "./motion/Glide";
import OriginPop from "./motion/OriginPop";
import PopBadge from "./motion/PopBadge";
import ProgressButton from "./motion/ProgressButton";
import { shakeElement } from "./motion/shake";
import useMagnetic from "./motion/useMagnetic";

interface CommandBarProps {
  onRun: (instruction: string) => Promise<CommandResponse | null>;
  onUndo: () => void;
  useFireworks: boolean;
  fireworksConfigured: boolean;
  onToggleFireworks: (enabled: boolean) => void;
  shortcutsDisabled?: boolean;
}

const QUICK_COMMANDS = [
  "Fast-forward pauses at 2.5x",
  "Switch to emerald, 16:10, captions top",
  "Tighten pacing & zoom 2x",
  "Auto-generate chapters",
  "One-click demo polish",
] as const;

/** How many quick commands show before "More". */
const QUICK_SHOWN = 4;

interface Receipt {
  id: number;
  actions: CommandResponse["actions"];
  unapplied: NonNullable<CommandResponse["unapplied"]>;
  engine: CommandResponse["engine"];
  message: string;
  model?: string | null;
  latencyMs?: number | null;
  error?: boolean;
}

const CHIP_STYLES: Record<ReceiptChipKind, { chip: string; dot: string }> = {
  applied: {
    chip: "border-zinc-800 bg-zinc-900/60 text-zinc-300",
    dot: "bg-emerald-400",
  },
  unchanged: {
    chip: "border-zinc-800 bg-transparent text-zinc-400",
    dot: "border border-zinc-600",
  },
  kept: {
    chip: "border-zinc-800 bg-transparent text-zinc-400",
    dot: "border border-zinc-600",
  },
  "not-understood": {
    chip: "border-amber-400/20 bg-amber-500/10 text-amber-300/90",
    dot: "bg-amber-400",
  },
  blocked: {
    chip: "border-amber-400/20 bg-amber-500/10 text-amber-300/90",
    dot: "bg-amber-400",
  },
};

/** How long a command runs before the bar says it is still working. */
const SLOW_COMMAND_MS = 2500;

function formatEngineLabel(receipt: Receipt): string {
  if (receipt.engine === "fireworks") {
    const parts = ["Nexus Auto"];
    const model = shortModelName(receipt.model);
    if (model) parts.push(model);
    if (typeof receipt.latencyMs === "number") {
      parts.push(`${receipt.latencyMs}ms`);
    }
    return parts.join(" · ");
  }
  return typeof receipt.latencyMs === "number"
    ? `Local · ${receipt.latencyMs}ms`
    : "Local";
}

export default function CommandBar({
  onRun,
  onUndo,
  useFireworks,
  fireworksConfigured,
  onToggleFireworks,
  shortcutsDisabled = false,
}: CommandBarProps) {
  const [instruction, setInstruction] = useState("");
  const [focused, setFocused] = useState(false);
  const [running, setRunning] = useState(false);
  const [slow, setSlow] = useState(false);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [moreQuick, setMoreQuick] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const formRef = useRef<HTMLFormElement | null>(null);
  const applyRef = useRef<HTMLButtonElement | null>(null);
  const receiptSeq = useRef(0);
  const typingTimer = useRef<number | undefined>(undefined);
  useMagnetic(applyRef);
  const isMac =
    typeof navigator !== "undefined" &&
    /Mac|iPhone|iPad|iPod/i.test(navigator.userAgent);
  const shortcutLabel = isMac ? "⌘K" : "Ctrl K";

  // Ctrl or Cmd+K opens the command palette, whose first entry leads here.
  useStudioRequest("focus-command", () => {
    if (shortcutsDisabled) return;
    inputRef.current?.focus();
    inputRef.current?.select();
  });
  useStudioRequest("run-command", ({ text }) => {
    if (shortcutsDisabled) return;
    setInstruction(text);
    void execute(text);
  });

  // On a phone the bar rises above the keyboard while it is typed in.
  useEffect(() => {
    if (!focused) return;
    const root = document.documentElement;
    window.clearTimeout(typingTimer.current);
    root.setAttribute("data-typing", "");
    const viewport = window.visualViewport;
    const place = () => {
      const inset = viewport
        ? Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop)
        : 0;
      root.style.setProperty("--keyboard-inset", `${Math.round(inset)}px`);
    };
    place();
    viewport?.addEventListener("resize", place);
    viewport?.addEventListener("scroll", place);
    return () => {
      viewport?.removeEventListener("resize", place);
      viewport?.removeEventListener("scroll", place);
      // The layout comes back a moment later, so a tap that took focus still lands.
      typingTimer.current = window.setTimeout(() => {
        root.removeAttribute("data-typing");
        root.style.removeProperty("--keyboard-inset");
      }, 160);
    };
  }, [focused]);

  // Voicing new narration takes several seconds, so a long run says why.
  useEffect(() => {
    if (!running) {
      setSlow(false);
      return;
    }
    const timer = window.setTimeout(() => setSlow(true), SLOW_COMMAND_MS);
    return () => window.clearTimeout(timer);
  }, [running]);

  async function execute(text: string) {
    const trimmed = text.trim();
    if (!trimmed || running) return;
    setRunning(true);
    setReceipt(null);
    try {
      const response = await onRun(trimmed);
      if (response) {
        receiptSeq.current += 1;
        if (nothingUnderstood(response.actions, response.unapplied ?? [])) {
          // One nudge says the command was read and not understood.
          shakeElement(formRef.current);
        }
        setReceipt({
          id: receiptSeq.current,
          actions: response.actions,
          unapplied: response.unapplied ?? [],
          engine: response.engine,
          message: response.message,
          model: response.model,
          latencyMs: response.latencyMs,
        });
        setInstruction("");
      }
    } catch (err) {
      receiptSeq.current += 1;
      shakeElement(formRef.current);
      setReceipt({
        id: receiptSeq.current,
        actions: [],
        unapplied: [],
        engine: "local",
        message: errorText(err, "That edit command couldn't be applied.\nTry simpler wording, like \"remove all pauses\"."),
        error: true,
      });
    } finally {
      setRunning(false);
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void execute(instruction);
  }

  function handleInputKeyDown(event: ReactKeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      setInstruction("");
      event.currentTarget.blur();
    }
  }

  const showQuick = focused && instruction.length === 0 && !running && !receipt;
  const messageOnly =
    !receipt || receipt.error || nothingUnderstood(receipt.actions, receipt.unapplied);
  const receipts = usePresence(receipt ? [receipt] : [], (item) => String(item.id));
  const quick = moreQuick ? QUICK_COMMANDS : QUICK_COMMANDS.slice(0, QUICK_SHOWN);

  /** Show where a change went: its tab and control, and the marks on the timeline. */
  function pointAt(tool: string) {
    const target = receiptTarget(tool);
    replayEdlDiff();
    if (target?.tab) requestStudio("inspector-tab", { tab: target.tab, control: target.control });
  }

  return (
    <div className="studio-command relative z-[26] shrink-0 border-t border-zinc-900 bg-background px-4 py-2">
      {focused && (
        // The rest of the Studio steps back a little while a command is typed.
        <div
          aria-hidden="true"
          className="stage-scrim pointer-events-none fixed inset-0 -z-10 bg-black/20 max-lg:hidden"
        />
      )}

      {showQuick && (
        <OriginPop
          anchor={inputRef}
          role="group"
          aria-label="Quick commands"
          className="absolute bottom-[calc(100%+6px)] left-4 right-4 z-30 flex w-fit max-w-[calc(100%-2rem)] flex-wrap items-center gap-1.5 rounded-lg border border-zinc-800 bg-card p-1.5 shadow-xl shadow-black/60"
        >
          {quick.map((command) => (
            <button
              key={command}
              type="button"
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => {
                setInstruction(command);
                void execute(command);
              }}
              className="studio-btn rounded-md border border-zinc-800 bg-zinc-900/60 px-2 py-1 text-[11px] text-zinc-300 hover:border-zinc-700 hover:bg-zinc-800 hover:text-zinc-100 pointer-coarse:min-h-10 pointer-coarse:px-3"
            >
              {command}
            </button>
          ))}
          {QUICK_COMMANDS.length > QUICK_SHOWN && (
            <button
              type="button"
              aria-expanded={moreQuick}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => setMoreQuick((more) => !more)}
              className="studio-btn link-sweep px-1.5 py-1 text-[11px] font-medium text-zinc-400 hover:text-zinc-100 pointer-coarse:min-h-10"
            >
              {moreQuick ? "Fewer" : "More"}
            </button>
          )}
        </OriginPop>
      )}

      <div
        role="status"
        data-receipt={running ? "working" : undefined}
        className={`flex items-center gap-1.5 overflow-hidden text-[11px] text-zinc-400 transition-[height,margin,opacity] duration-200 motion-reduce:transition-none ${
          running && slow ? "mb-1.5 h-4 opacity-100" : "h-0 opacity-0"
        }`}
      >
        {running && slow && "Still working. New narration takes a few seconds to voice."}
      </div>

      {receipts.map(({ item, leaving, entering }) => {
        const itemMessageOnly =
          item.error || nothingUnderstood(item.actions, item.unapplied);
        const itemApplied = hasAppliedEdit(item.actions);
        const chips = itemMessageOnly ? [] : receiptChips(item.actions, item.unapplied);
        return (
          <GlideRow key={item.id} leaving={leaving} entering={entering}>
            <div
              role={itemMessageOnly ? "alert" : "status"}
              className="flex flex-wrap items-center gap-1.5 pb-1.5 text-[11px]"
            >
              {chips.map((chip, index) => {
                const action = index < item.actions.length ? item.actions[index] : null;
                const target = action && chip.kind === "applied" ? receiptTarget(action.tool) : null;
                const look = `inline-flex max-w-[calc(100%-1.75rem)] items-center gap-1.5 rounded-xl border px-2 py-0.5 text-left ${CHIP_STYLES[chip.kind].chip}`;
                const body = (
                  <>
                    <span
                      className={`h-1.5 w-1.5 shrink-0 rounded-full ${CHIP_STYLES[chip.kind].dot}`}
                    />
                    {chip.text}
                  </>
                );
                return target && action ? (
                  <button
                    key={`${chip.kind}-${index}`}
                    type="button"
                    data-receipt={chip.kind}
                    title="Show where this changed"
                    onClick={() => pointAt(action.tool)}
                    className={`studio-btn hover:border-zinc-600 hover:text-zinc-50 ${look}`}
                  >
                    {body}
                  </button>
                ) : (
                  <span key={`${chip.kind}-${index}`} data-receipt={chip.kind} className={look}>
                    {body}
                  </span>
                );
              })}
              {itemMessageOnly && (
                <span
                  data-receipt="message"
                  className="inline-flex max-w-[calc(100%-1.75rem)] items-center gap-1.5 rounded-xl border border-amber-400/20 bg-amber-500/10 px-2 py-0.5 text-amber-300/90"
                >
                  <CircleAlert className="h-3 w-3 shrink-0 opacity-60" />
                  {item.message.replace("\n", " ")}
                </span>
              )}
              {!itemMessageOnly && item.unapplied.length > 0 && (
                <span
                  title="Parts of the instruction that changed nothing"
                  className="inline-flex items-center gap-1 text-[10px] font-medium text-amber-300/90"
                >
                  <PopBadge
                    value={item.unapplied.length}
                    className="min-w-4 rounded-full bg-amber-500/15 px-1 text-center tabular-nums"
                  />
                  not applied
                </span>
              )}
              {itemApplied && (
                <>
                  <span className="inline-flex items-center rounded-full border border-zinc-800 bg-zinc-900/60 px-2 py-0.5 text-[10px] font-medium tracking-[0.04em] text-zinc-400">
                    {formatEngineLabel(item)}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      onUndo();
                      setReceipt(null);
                    }}
                    className="studio-btn link-sweep px-1 py-0.5 text-[11px] font-medium text-zinc-400 hover:text-zinc-100"
                  >
                    Undo
                  </button>
                </>
              )}
              <button
                type="button"
                aria-label="Dismiss action receipt"
                onClick={() => setReceipt(null)}
                className="studio-btn ml-auto flex h-5 w-5 items-center justify-center rounded-md text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          </GlideRow>
        );
      })}

      <form
        ref={formRef}
        onSubmit={handleSubmit}
        className="flex items-center gap-2 rounded-lg border border-zinc-900 bg-card px-2.5 py-1.5 transition-colors focus-within:border-zinc-700"
      >
        <Sparkles className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
        <input
          ref={inputRef}
          type="text"
          value={instruction}
          disabled={running}
          enterKeyHint="send"
          onChange={(event) => setInstruction(event.target.value)}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          onKeyDown={handleInputKeyDown}
          placeholder="Edit with text… e.g. Switch to emerald, fast-forward pauses at 2.5x, auto-generate chapters, one-click demo polish"
          aria-label="Edit with text"
          className="min-w-0 flex-1 bg-transparent text-[12.5px] text-zinc-100 placeholder:text-zinc-600 outline-none disabled:opacity-50"
        />
        <button
          type="button"
          title="Open the command palette"
          aria-label={`Command palette (${shortcutLabel})`}
          onClick={(event) => requestStudio("open-palette", { anchor: event.currentTarget })}
          className="studio-btn hidden shrink-0 rounded border border-zinc-800 bg-zinc-900 px-1.5 py-0.5 text-[10px] font-medium text-zinc-500 hover:border-zinc-700 hover:text-zinc-200 sm:inline pointer-coarse:hidden"
        >
          {shortcutLabel}
        </button>
        <button
          type="button"
          onClick={() => onToggleFireworks(!useFireworks)}
          aria-pressed={useFireworks}
          title={
            useFireworks && fireworksConfigured
              ? "Fireworks Nexus Auto enabled. Click for local"
              : useFireworks
                ? "Nexus enabled without an API key. Using local fallback"
                : "Local engine. Click to enable Nexus Auto"
          }
          className="studio-btn inline-flex shrink-0 items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/60 px-2 py-0.5 text-[10px] font-medium text-zinc-300 hover:border-zinc-700 hover:text-zinc-100 max-sm:px-1.5"
        >
          <span
            className={`h-1.5 w-1.5 shrink-0 rounded-full ${
              useFireworks && fireworksConfigured
                ? "bg-emerald-400"
                : useFireworks
                  ? "bg-amber-400"
                  : "bg-zinc-600"
            }`}
          />
          <span className="max-[400px]:sr-only">
            {useFireworks
              ? fireworksConfigured
                ? "Nexus Auto"
                : "Nexus (Local)"
              : "Local"}
          </span>
        </button>
        <ProgressButton
          ref={applyRef}
          type="submit"
          label="Apply"
          busyLabel="Applying"
          progressLabel="Applying the edit"
          busy={running}
          disabled={instruction.trim().length === 0}
          onMouseDown={(event) => event.preventDefault()}
          className="magnetic studio-btn flex shrink-0 items-center rounded-md bg-zinc-100 px-2.5 py-1 text-[11.5px] font-semibold text-zinc-950 hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-40 pointer-coarse:min-h-10 pointer-coarse:px-3.5"
        />
      </form>
    </div>
  );
}
