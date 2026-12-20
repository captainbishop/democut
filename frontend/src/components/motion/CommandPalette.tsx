import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { CornerDownLeft, Search, Sparkles, type LucideIcon } from "lucide-react";
import { pushRecent, rankFuzzy } from "../../lib/fuzzy";
import { useStudioRequest } from "../../lib/studioBus";
import { useOrigin } from "./OriginPop";

export interface PaletteCommand {
  id: string;
  title: string;
  group: string;
  /** Other words that should find this command. */
  keywords?: string;
  /** Its key, as shown in the shortcuts list: "Ctrl+Z". */
  shortcut?: string;
  icon?: LucideIcon;
  disabled?: boolean;
  run: () => void;
}

interface CommandPaletteProps {
  commands: readonly PaletteCommand[];
  /**
   * Sends free text to Edit with Text. With it, the first entry of the
   * list is always that, so the old meaning of the shortcut is one Enter away.
   */
  onEditWithText?: (text: string) => void;
  /** True while another dialog has the keyboard. */
  disabled?: boolean;
}

const RECENT_KEY = "democut-palette-recent";
const EDIT_ID = "edit-with-text";
const CLOSE_MS = 110;

function readRecent(): string[] {
  try {
    const stored = JSON.parse(window.localStorage.getItem(RECENT_KEY) ?? "[]");
    return Array.isArray(stored) ? stored.filter((id) => typeof id === "string") : [];
  } catch {
    return [];
  }
}

interface Row {
  command: PaletteCommand;
  group: string;
}

/**
 * The command palette. Ctrl or Cmd+K opens it from anywhere. Type to
 * search, move with the arrow keys, run with Enter, leave with Escape.
 */
export default function CommandPalette({
  commands,
  onEditWithText,
  disabled = false,
}: CommandPaletteProps) {
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [closing, setClosing] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [recent, setRecent] = useState<string[]>(readRecent);
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const returnFocus = useRef<HTMLElement | null>(null);

  const show = useCallback((from?: HTMLElement | null) => {
    returnFocus.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setAnchor(from ?? null);
    setQuery("");
    setActive(0);
    setClosing(false);
    setOpen(true);
  }, []);

  const hide = useCallback((restoreFocus = true) => {
    setClosing(true);
    window.setTimeout(() => {
      setOpen(false);
      setClosing(false);
    }, CLOSE_MS);
    if (restoreFocus) returnFocus.current?.focus();
  }, []);

  useStudioRequest("open-palette", (detail) => {
    if (!disabled) show(detail?.anchor ?? null);
  });

  useEffect(() => {
    function handleKeyDown(event: globalThis.KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
      if (event.key.toLowerCase() !== "k") return;
      if (disabled && !open) return;
      event.preventDefault();
      if (open) hide();
      else show();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [disabled, open, show, hide]);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  useOrigin(dialogRef, anchor, open);

  const editCommand = useMemo<PaletteCommand | null>(() => {
    if (!onEditWithText) return null;
    const text = query.trim();
    return {
      id: EDIT_ID,
      group: "Edit with Text",
      title: text ? `Edit with text: “${text}”` : "Edit with text…",
      icon: Sparkles,
      run: () => onEditWithText(text),
    };
  }, [onEditWithText, query]);

  const rows = useMemo<Row[]>(() => {
    const usable = commands.filter((command) => !command.disabled);
    const list: Row[] = [];
    if (editCommand) list.push({ command: editCommand, group: editCommand.group });
    if (query.trim()) {
      for (const { item } of rankFuzzy(usable, query, (command) => [
        command.title,
        `${command.group} ${command.keywords ?? ""}`,
      ])) {
        list.push({ command: item, group: "Results" });
      }
      return list;
    }
    const byId = new Map(usable.map((command) => [command.id, command]));
    for (const id of recent) {
      const command = byId.get(id);
      if (command) list.push({ command, group: "Recent" });
    }
    for (const command of usable) list.push({ command, group: command.group });
    return list;
  }, [commands, editCommand, query, recent]);

  const activeIndex = Math.min(active, Math.max(0, rows.length - 1));

  useEffect(() => {
    listRef.current
      ?.querySelector<HTMLElement>(`[data-row="${activeIndex}"]`)
      ?.scrollIntoView({ block: "nearest" });
  }, [activeIndex, rows.length]);

  if (!open) return null;

  function run(row: Row) {
    if (row.command.id !== EDIT_ID) {
      const next = pushRecent(recent, row.command.id);
      setRecent(next);
      try {
        window.localStorage.setItem(RECENT_KEY, JSON.stringify(next));
      } catch {
        // Recent items last for this visit.
      }
    }
    hide();
    // Runs after focus is back where it was, so a command may move it again.
    window.setTimeout(row.command.run, 0);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((activeIndex + 1) % Math.max(1, rows.length));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((activeIndex - 1 + rows.length) % Math.max(1, rows.length));
    } else if (event.key === "Home") {
      event.preventDefault();
      setActive(0);
    } else if (event.key === "End") {
      event.preventDefault();
      setActive(rows.length - 1);
    } else if (event.key === "Enter") {
      event.preventDefault();
      const row = rows[activeIndex];
      if (row) run(row);
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      hide();
    } else if (event.key === "Tab") {
      // The field is the only stop, so focus stays inside the palette.
      event.preventDefault();
      inputRef.current?.focus();
    }
  }

  let lastGroup = "";

  return (
    <div
      data-closing={closing || undefined}
      className="sheet-backdrop fixed inset-0 z-[70] flex items-start justify-center bg-black/55 px-3 pt-[12vh] backdrop-blur-[3px] max-sm:pt-16"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) hide();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        data-closing={closing || undefined}
        onKeyDown={handleKeyDown}
        className="origin-pop studio-card flex max-h-[min(70vh,520px)] w-full max-w-[560px] flex-col overflow-hidden rounded-2xl"
      >
        <div className="flex shrink-0 items-center gap-2.5 border-b border-border/80 px-4">
          <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
          <input
            ref={inputRef}
            type="text"
            role="combobox"
            aria-expanded="true"
            aria-controls={listId}
            aria-activedescendant={rows.length > 0 ? `${listId}-${activeIndex}` : undefined}
            aria-autocomplete="list"
            aria-label="Search actions, or type an edit"
            autoComplete="off"
            spellCheck={false}
            value={query}
            placeholder={
              onEditWithText ? "Search actions, or type an edit…" : "Search actions…"
            }
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
            }}
            className="h-12 min-w-0 flex-1 bg-transparent text-[14px] text-foreground outline-none placeholder:text-muted-foreground/60 pointer-coarse:text-base"
          />
          <kbd className="shrink-0 rounded border border-border bg-secondary/70 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
            Esc
          </kbd>
        </div>

        <div
          ref={listRef}
          id={listId}
          role="listbox"
          aria-label="Actions"
          className="scrollbar-thin min-h-0 flex-1 overflow-y-auto overscroll-contain p-1.5"
        >
          {rows.map((row, index) => {
            const Icon = row.command.icon;
            const selected = index === activeIndex;
            const heading = row.group !== lastGroup ? row.group : null;
            lastGroup = row.group;
            return (
              <div key={`${row.group}:${row.command.id}`}>
                {heading && (
                  <div
                    aria-hidden="true"
                    className="px-2.5 pb-1 pt-2 text-[10px] font-medium uppercase tracking-[0.12em] text-muted-foreground/80"
                  >
                    {heading}
                  </div>
                )}
                <div
                  id={`${listId}-${index}`}
                  role="option"
                  aria-selected={selected}
                  data-row={index}
                  onMouseMove={() => {
                    if (!selected) setActive(index);
                  }}
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => run(row)}
                  className={`flex min-h-9 cursor-pointer items-center gap-2.5 rounded-lg px-2.5 text-[13px] pointer-coarse:min-h-11 ${
                    selected ? "bg-secondary text-foreground" : "text-foreground/80"
                  }`}
                >
                  <span className="flex h-4 w-4 shrink-0 items-center justify-center text-muted-foreground">
                    {Icon && <Icon className="h-4 w-4" />}
                  </span>
                  <span className="min-w-0 flex-1 truncate">{row.command.title}</span>
                  {row.command.id === EDIT_ID ? (
                    <CornerDownLeft
                      aria-hidden="true"
                      className={`h-3.5 w-3.5 shrink-0 ${
                        selected ? "text-muted-foreground" : "text-transparent"
                      }`}
                    />
                  ) : (
                    row.command.shortcut && (
                      <kbd className="shrink-0 rounded border border-border bg-background/60 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-muted-foreground">
                        {row.command.shortcut}
                      </kbd>
                    )
                  )}
                </div>
              </div>
            );
          })}
          {rows.length === 0 && (
            <p role="status" className="px-3 py-6 text-center text-[12.5px] text-muted-foreground">
              No action matches “{query.trim()}”.
            </p>
          )}
        </div>

        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-border/80 px-4 py-2 text-[10.5px] text-muted-foreground max-sm:hidden">
          <span>
            <kbd className="font-sans">↑</kbd> <kbd className="font-sans">↓</kbd> to move ·{" "}
            <kbd className="font-sans">Enter</kbd> to run
          </span>
          <span aria-live="polite" className="tabular-nums">
            {rows.length} {rows.length === 1 ? "action" : "actions"}
          </span>
        </div>
      </div>
    </div>
  );
}
