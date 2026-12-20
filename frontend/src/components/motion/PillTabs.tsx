import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { tabForKey } from "../../lib/inspectorSheet";

const ACTIVE =
  ':scope > [aria-selected="true"], :scope > [aria-pressed="true"], :scope > [aria-checked="true"], :scope > [data-active="true"]';

interface PillBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

function sameBox(a: PillBox | null, b: PillBox | null): boolean {
  return (
    a === b ||
    (a !== null && b !== null && a.x === b.x && a.y === b.y && a.w === b.w && a.h === b.h)
  );
}

/**
 * The highlight behind the chosen option of a segmented control. Put it
 * first inside a positioned container whose options are direct children.
 * It finds the one marked as chosen and slides to it.
 */
export function PillGlide({ className = "" }: { className?: string }) {
  const ref = useRef<HTMLSpanElement | null>(null);
  const [box, setBox] = useState<PillBox | null>(null);
  // The first position is set without a transition, so the pill does not fly in.
  const [moving, setMoving] = useState(false);

  const measure = useCallback(() => {
    const host = ref.current?.parentElement;
    if (!host) return;
    const active = host.querySelector<HTMLElement>(ACTIVE);
    let next: PillBox | null = null;
    if (active) {
      // Offsets ignore transforms, so a pressed, scaled option measures true.
      let x = active.offsetLeft;
      let y = active.offsetTop;
      let parent = active.offsetParent as HTMLElement | null;
      while (parent && parent !== host && host.contains(parent)) {
        x += parent.offsetLeft;
        y += parent.offsetTop;
        parent = parent.offsetParent as HTMLElement | null;
      }
      next = { x, y, w: active.offsetWidth, h: active.offsetHeight };
    }
    setBox((prev) => (sameBox(prev, next) ? prev : next));
  }, []);

  useLayoutEffect(measure);

  useEffect(() => {
    const host = ref.current?.parentElement;
    if (!host || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(host);
    Array.from(host.children).forEach((child) => observer.observe(child));
    return () => observer.disconnect();
  }, [measure]);

  useEffect(() => {
    if (box === null || moving) return;
    const frame = requestAnimationFrame(() => setMoving(true));
    return () => cancelAnimationFrame(frame);
  }, [box, moving]);

  return (
    <span
      ref={ref}
      aria-hidden="true"
      data-still={moving ? undefined : ""}
      className={`pill-glide ${className}`}
      style={{
        opacity: box ? 1 : 0,
        width: box?.w ?? 0,
        height: box?.h ?? 0,
        transform: `translate(${box?.x ?? 0}px, ${box?.y ?? 0}px)`,
      }}
    />
  );
}

export interface PillOption<T extends string | number> {
  value: T;
  label: ReactNode;
  hint?: string;
  ariaLabel?: string;
  disabled?: boolean;
}

const TONES = {
  /** A light pill on a quiet track, for the main choice of a form. */
  solid: {
    track: "rounded-xl border border-border bg-secondary/70 p-0.5",
    pill: "rounded-lg bg-foreground",
    on: "font-medium text-background",
    off: "text-muted-foreground hover:text-foreground",
  },
  /** A soft pill, for the many small choices in the inspector. */
  soft: {
    track: "rounded-lg border border-zinc-800/80 bg-zinc-900/40 p-0.5",
    pill: "rounded-md bg-zinc-800",
    on: "text-zinc-50",
    off: "text-zinc-500 hover:text-zinc-200",
  },
  /** The soft pill without a border, for a control inside a panel. */
  inset: {
    track: "rounded-lg bg-zinc-950/60 p-0.5",
    pill: "rounded-md bg-zinc-800",
    on: "text-zinc-100",
    off: "text-zinc-500 hover:text-zinc-200",
  },
} as const;

interface PillTabsProps<T extends string | number> {
  label: string;
  options: ReadonlyArray<PillOption<T>>;
  value: T;
  onChange: (value: T) => void;
  /**
   * `toggle` is a group of pressed buttons, `radio` a radio group where the
   * arrow keys move the choice, `tabs` a tab list.
   */
  kind?: "toggle" | "radio" | "tabs";
  tone?: keyof typeof TONES;
  disabled?: boolean;
  /** Lay the options out on a grid this many columns wide. */
  columns?: number;
  /** Options share the width evenly. */
  stretch?: boolean;
  className?: string;
  optionClassName?: string;
  title?: string;
  /** The element a tab shows, for `tabs`. */
  controls?: string;
}

/** A segmented control whose highlight slides and resizes between options. */
export default function PillTabs<T extends string | number>({
  label,
  options,
  value,
  onChange,
  kind = "toggle",
  tone = "soft",
  disabled = false,
  columns,
  stretch = false,
  className = "",
  optionClassName = "",
  title,
  controls,
}: PillTabsProps<T>) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const look = TONES[tone];
  const roving = kind !== "toggle";

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (!roving || disabled) return;
    const values = options.filter((option) => !option.disabled).map((option) => String(option.value));
    const next = tabForKey(event.key, values, String(value));
    if (next === null) return;
    event.preventDefault();
    const option = options.find((item) => String(item.value) === next);
    if (!option) return;
    onChange(option.value);
    hostRef.current
      ?.querySelector<HTMLElement>(`[data-value="${CSS.escape(next)}"]`)
      ?.focus();
  }

  return (
    <div
      ref={hostRef}
      role={kind === "tabs" ? "tablist" : kind === "radio" ? "radiogroup" : "group"}
      aria-label={label}
      aria-disabled={roving && disabled ? true : undefined}
      title={title}
      onKeyDown={handleKeyDown}
      className={`relative isolate ${columns ? "grid gap-0.5" : "flex items-center gap-0.5"} ${look.track} ${className}`}
      style={
        columns
          ? { gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }
          : undefined
      }
    >
      <PillGlide className={`-z-10 ${look.pill}`} />
      {options.map((option) => {
        const active = option.value === value;
        const state =
          kind === "tabs"
            ? { role: "tab", "aria-selected": active, "aria-controls": controls }
            : kind === "radio"
              ? { role: "radio", "aria-checked": active }
              : { "aria-pressed": active };
        return (
          <button
            key={String(option.value)}
            type="button"
            {...state}
            data-value={String(option.value)}
            title={option.hint}
            aria-label={option.ariaLabel}
            tabIndex={roving ? (active ? 0 : -1) : undefined}
            disabled={disabled || option.disabled}
            onClick={() => onChange(option.value)}
            className={`studio-btn rounded-md outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50 ${
              stretch ? "min-w-0 flex-1" : ""
            } ${active ? look.on : look.off} ${optionClassName}`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
