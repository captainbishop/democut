import {
  useImperativeHandle,
  useRef,
  useState,
  forwardRef,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { Search, X } from "lucide-react";

interface SearchExpandProps {
  value: string;
  onChange: (value: string) => void;
  /** What the field searches, for a screen reader: "Search transcript". */
  label: string;
  placeholder?: string;
  /** Keys the field does not use itself, such as Enter to step through matches. */
  onKeyDown?: (event: KeyboardEvent<HTMLInputElement>) => void;
  /** Shown at the end of the open field, such as a match count. */
  trailing?: ReactNode;
  /** How wide the open field is, as a CSS length. */
  openWidth?: string;
  className?: string;
  title?: string;
  onOpenChange?: (open: boolean) => void;
}

export interface SearchExpandHandle {
  focus: () => void;
}

/**
 * A search icon that widens into a field when used and shrinks back once it
 * is empty and focus has left. Escape clears it, then closes it.
 */
const SearchExpand = forwardRef<SearchExpandHandle, SearchExpandProps>(function SearchExpand(
  {
    value,
    onChange,
    label,
    placeholder,
    onKeyDown,
    trailing,
    openWidth = "100%",
    className = "",
    title,
    onOpenChange,
  },
  handle,
) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [focused, setFocused] = useState(false);
  const open = focused || value.length > 0;
  const wasOpen = useRef(open);
  if (wasOpen.current !== open) {
    wasOpen.current = open;
    // Told during render so the owner can lay out for the new state in the same pass.
    queueMicrotask(() => onOpenChange?.(open));
  }

  useImperativeHandle(handle, () => ({
    focus: () => {
      inputRef.current?.focus();
      inputRef.current?.select();
    },
  }));

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      if (value) onChange("");
      else inputRef.current?.blur();
      return;
    }
    onKeyDown?.(event);
  }

  return (
    <div
      role="search"
      data-open={open}
      style={{ width: open ? openWidth : undefined }}
      className={`search-expand flex h-7 w-7 shrink-0 items-center overflow-hidden rounded-lg border pointer-coarse:h-10 pointer-coarse:w-10 ${
        open ? "border-border bg-background" : "border-transparent"
      } ${className}`}
    >
      <button
        type="button"
        tabIndex={open ? -1 : 0}
        aria-label={label}
        aria-expanded={open}
        title={title ?? label}
        onClick={() => inputRef.current?.focus()}
        className="studio-btn flex h-full w-7 shrink-0 items-center justify-center rounded-lg text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring pointer-coarse:w-10"
      >
        <Search className="h-3.5 w-3.5" />
      </button>
      <input
        ref={inputRef}
        type="text"
        value={value}
        tabIndex={open ? 0 : -1}
        aria-label={label}
        placeholder={placeholder}
        autoComplete="off"
        spellCheck={false}
        onChange={(event) => onChange(event.target.value)}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        onKeyDown={handleKeyDown}
        className="h-full min-w-0 flex-1 bg-transparent text-xs text-foreground outline-none placeholder:text-muted-foreground/60 pointer-coarse:text-base"
      />
      {open && trailing}
      {value.length > 0 && (
        <button
          type="button"
          aria-label="Clear search"
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => {
            onChange("");
            inputRef.current?.focus();
          }}
          className="studio-btn flex h-full w-7 shrink-0 items-center justify-center rounded-lg text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring pointer-coarse:w-10"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
});

export default SearchExpand;
