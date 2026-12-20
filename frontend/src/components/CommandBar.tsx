import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { CircleAlert, Loader2, Sparkles, X } from "lucide-react";
import type { CommandResponse } from "../types/edl";
import {
  hasAppliedEdit,
  nothingUnderstood,
  receiptChips,
  type ReceiptChipKind,
} from "../lib/commandReceipt";
import { errorText } from "../lib/errors";
import { shortModelName } from "../lib/format";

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

interface Receipt {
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
  const inputRef = useRef<HTMLInputElement | null>(null);
  const isMac =
    typeof navigator !== "undefined" &&
    /Mac|iPhone|iPad|iPod/i.test(navigator.userAgent);
  const shortcutLabel = isMac ? "⌘K" : "Ctrl K";

  // Global Ctrl+K / Cmd+K focuses the command bar from anywhere in Studio.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (shortcutsDisabled) return;
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      if (event.key.toLowerCase() !== "k") return;
      event.preventDefault();
      const input = inputRef.current;
      if (!input) return;
      input.focus();
      input.select();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [shortcutsDisabled]);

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
        setReceipt({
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
      setReceipt({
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
  const applied = receipt ? hasAppliedEdit(receipt.actions) : false;

  return (
    <div className="relative shrink-0 border-t border-zinc-900 bg-background px-4 py-2">
      {showQuick && (
        <div className="popover-in-up absolute bottom-[calc(100%+6px)] left-4 z-30 flex flex-wrap items-center gap-1.5 rounded-lg border border-zinc-800 bg-card p-1.5 shadow-xl shadow-black/60">
          {QUICK_COMMANDS.map((command) => (
            <button
              key={command}
              type="button"
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => {
                setInstruction(command);
                void execute(command);
              }}
              className="studio-btn rounded-md border border-zinc-800 bg-zinc-900/60 px-2 py-1 text-[11px] text-zinc-300 hover:border-zinc-700 hover:bg-zinc-800 hover:text-zinc-100"
            >
              {command}
            </button>
          ))}
        </div>
      )}

      {running && (
        <div
          role="status"
          data-receipt="working"
          className="mb-1.5 flex items-center gap-1.5 text-[11px] text-zinc-400"
        >
          <Loader2 className="h-3 w-3 shrink-0 animate-spin" />
          {slow
            ? "Still working. New narration takes a few seconds to voice."
            : "Working on it…"}
        </div>
      )}

      {receipt && (
        <div className="mb-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
          {!messageOnly &&
            receiptChips(receipt.actions, receipt.unapplied).map((chip, index) => (
              <span
                key={`${chip.kind}-${index}`}
                data-receipt={chip.kind}
                className={`inline-flex max-w-[calc(100%-1.75rem)] items-center gap-1.5 rounded-xl border px-2 py-0.5 ${CHIP_STYLES[chip.kind].chip}`}
              >
                <span
                  className={`h-1.5 w-1.5 shrink-0 rounded-full ${CHIP_STYLES[chip.kind].dot}`}
                />
                {chip.text}
              </span>
            ))}
          {messageOnly && (
            <span
              data-receipt="message"
              className="inline-flex max-w-[calc(100%-1.75rem)] items-center gap-1.5 rounded-xl border border-amber-400/20 bg-amber-500/10 px-2 py-0.5 text-amber-300/90"
            >
              <CircleAlert className="h-3 w-3 shrink-0 opacity-60" />
              {receipt.message.replace("\n", " ")}
            </span>
          )}
          {applied && (
            <>
              <span className="inline-flex items-center rounded-full border border-zinc-800 bg-zinc-900/60 px-2 py-0.5 text-[10px] font-medium tracking-[0.04em] text-zinc-400">
                {formatEngineLabel(receipt)}
              </span>
              <button
                type="button"
                onClick={() => {
                  onUndo();
                  setReceipt(null);
                }}
                className="studio-btn rounded-full px-1.5 py-0.5 text-[11px] font-medium text-zinc-400 underline decoration-zinc-700 underline-offset-2 hover:text-zinc-100"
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
      )}

      <form
        onSubmit={handleSubmit}
        className="flex items-center gap-2 rounded-lg border border-zinc-900 bg-card px-2.5 py-1.5 transition-colors focus-within:border-zinc-700"
      >
        <Sparkles className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
        <input
          ref={inputRef}
          type="text"
          value={instruction}
          disabled={running}
          onChange={(event) => setInstruction(event.target.value)}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          onKeyDown={handleInputKeyDown}
          placeholder="Edit with text… e.g. Switch to emerald, fast-forward pauses at 2.5x, auto-generate chapters, one-click demo polish"
          aria-label="Edit with text"
          className="min-w-0 flex-1 bg-transparent text-[12.5px] text-zinc-100 placeholder:text-zinc-600 outline-none disabled:opacity-50"
        />
        <kbd className="hidden shrink-0 rounded border border-zinc-800 bg-zinc-900 px-1.5 py-0.5 text-[10px] font-medium text-zinc-500 sm:inline">
          {shortcutLabel}
        </kbd>
        <button
          type="button"
          onClick={() => onToggleFireworks(!useFireworks)}
          aria-pressed={useFireworks}
          title={
            useFireworks && fireworksConfigured
              ? "Fireworks Nexus Auto enabled — click for local"
              : useFireworks
                ? "Nexus enabled without an API key — using local fallback"
                : "Local engine — click to enable Nexus Auto"
          }
          className="studio-btn inline-flex shrink-0 items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/60 px-2 py-0.5 text-[10px] font-medium text-zinc-300 hover:border-zinc-700 hover:text-zinc-100"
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
          {useFireworks
            ? fireworksConfigured
              ? "Nexus Auto"
              : "Nexus (Local)"
            : "Local"}
        </button>
        <button
          type="submit"
          disabled={instruction.trim().length === 0 || running}
          className="studio-btn flex shrink-0 items-center gap-1.5 rounded-md bg-zinc-100 px-2.5 py-1 text-[11.5px] font-semibold text-zinc-950 hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {running && <Loader2 className="h-3 w-3 animate-spin" />}
          Apply
        </button>
      </form>
    </div>
  );
}
