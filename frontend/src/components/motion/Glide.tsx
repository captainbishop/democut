import {
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { mergeLeaving, type PresenceEntry } from "../../lib/motion/presence";
import { prefersReducedMotion } from "../../lib/motion/env";
import IconSwap from "./IconSwap";

interface GlideProps {
  open: boolean;
  id?: string;
  className?: string;
  children: ReactNode;
}

/** A block whose height glides open and shut. Closed, it cannot be reached by Tab. */
export function Glide({ open, id, className = "", children }: GlideProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (ref.current) ref.current.inert = !open;
  }, [open]);
  return (
    <div ref={ref} id={id} data-open={open} className={`glide ${className}`}>
      <div>{children}</div>
    </div>
  );
}

function readStored(key: string | undefined, fallback: boolean): boolean {
  if (!key) return fallback;
  try {
    const stored = window.localStorage.getItem(`democut-open-${key}`);
    return stored === null ? fallback : stored === "1";
  } catch {
    return fallback;
  }
}

interface DisclosureProps {
  label: ReactNode;
  /** Shown beside the label while closed, such as what is set inside. */
  summary?: ReactNode;
  defaultOpen?: boolean;
  /** Remember whether it was left open, under this name. */
  storageKey?: string;
  className?: string;
  buttonClassName?: string;
  children: ReactNode;
}

/** A heading that folds the controls under it away. */
export function Disclosure({
  label,
  summary,
  defaultOpen = false,
  storageKey,
  className = "",
  buttonClassName = "",
  children,
}: DisclosureProps) {
  const id = useId();
  const [open, setOpen] = useState(() => readStored(storageKey, defaultOpen));

  function toggle() {
    setOpen((prev) => {
      const next = !prev;
      if (storageKey) {
        try {
          window.localStorage.setItem(`democut-open-${storageKey}`, next ? "1" : "0");
        } catch {
          // Without storage it still opens and closes.
        }
      }
      return next;
    });
  }

  return (
    <div className={className}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={toggle}
        className={`studio-btn sweep-host flex min-h-7 w-full items-center justify-between gap-2 rounded-md text-left outline-none focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:min-h-10 ${buttonClassName}`}
      >
        <span className="link-sweep">{label}</span>
        <span className="flex min-w-0 items-center gap-1.5">
          {summary && !open && (
            <span className="min-w-0 truncate text-[10.5px] text-zinc-500">{summary}</span>
          )}
          <IconSwap
            shown={open ? "up" : "down"}
            icons={{
              down: <ChevronDown className="h-3.5 w-3.5" />,
              up: <ChevronUp className="h-3.5 w-3.5" />,
            }}
            className="shrink-0 text-zinc-500"
          />
        </span>
      </button>
      <Glide open={open} id={id}>
        {children}
      </Glide>
    </div>
  );
}

export interface PresenceItem<T> extends PresenceEntry<T> {
  /** True for an item that joined after the list was first drawn. */
  entering: boolean;
}

/**
 * A list that keeps removed items around long enough to animate out. Wrap
 * each returned item in `GlideRow`.
 */
export function usePresence<T>(
  items: readonly T[],
  keyOf: (item: T) => string,
  exitMs = 260,
): Array<PresenceItem<T>> {
  const [drawn, setDrawn] = useState<Array<PresenceEntry<T>>>(() =>
    items.map((item) => ({ key: keyOf(item), item, leaving: false })),
  );
  const seen = useRef<Set<string> | null>(null);
  if (seen.current === null) seen.current = new Set(drawn.map((entry) => entry.key));
  const entering = useRef(new Set<string>());

  const merged = prefersReducedMotion()
    ? items.map((item) => ({ key: keyOf(item), item, leaving: false }))
    : mergeLeaving(drawn, items, keyOf);
  const signature = merged.map((entry) => `${entry.key}${entry.leaving ? "!" : ""}`).join("|");
  const drawnSignature = drawn
    .map((entry) => `${entry.key}${entry.leaving ? "!" : ""}`)
    .join("|");

  for (const entry of merged) {
    if (!seen.current.has(entry.key)) {
      seen.current.add(entry.key);
      entering.current.add(entry.key);
    }
  }

  useEffect(() => {
    if (signature !== drawnSignature) setDrawn(merged);
    const leaving = merged.filter((entry) => entry.leaving).map((entry) => entry.key);
    if (leaving.length === 0) return;
    const timer = window.setTimeout(() => {
      setDrawn((current) => current.filter((entry) => !entry.leaving));
      leaving.forEach((key) => seen.current?.delete(key));
    }, exitMs);
    return () => window.clearTimeout(timer);
    // The signature stands for `merged`, which is rebuilt on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature, drawnSignature, exitMs]);

  useEffect(() => {
    if (entering.current.size === 0) return;
    const timer = window.setTimeout(() => entering.current.clear(), 300);
    return () => window.clearTimeout(timer);
  });

  return merged.map((entry) => ({
    ...entry,
    // The freshest copy of an item that is still in the list.
    item: entry.item,
    entering: entering.current.has(entry.key),
  }));
}

interface GlideRowProps {
  leaving?: boolean;
  entering?: boolean;
  as?: "div" | "li";
  className?: string;
  children: ReactNode;
}

/** A list row that shrinks to nothing and fades when it is removed. */
export function GlideRow({
  leaving = false,
  entering = false,
  as: Tag = "div",
  className = "",
  children,
}: GlideRowProps) {
  const ref = useRef<HTMLDivElement & HTMLLIElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.inert = leaving;
  }, [leaving]);
  return (
    <Tag
      ref={ref}
      data-leaving={leaving ? "" : undefined}
      data-entering={entering && !leaving ? "" : undefined}
      aria-hidden={leaving || undefined}
      className={`glide ${className}`}
    >
      <div>{children}</div>
    </Tag>
  );
}
