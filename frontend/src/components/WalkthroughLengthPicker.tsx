import { useRef, type KeyboardEvent } from "react";
import {
  WALKTHROUGH_LENGTHS,
  formatWalkthroughLength,
  type WalkthroughLength,
} from "../lib/format";

interface WalkthroughLengthPickerProps {
  value: WalkthroughLength;
  onChange: (value: WalkthroughLength) => void;
  disabled?: boolean;
  className?: string;
}

/** Segmented radio group for how long the finished walkthrough should run. */
export default function WalkthroughLengthPicker({
  value,
  onChange,
  disabled = false,
  className = "",
}: WalkthroughLengthPickerProps) {
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([]);

  // Arrow keys move the selection and the focus together, as radios do.
  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const last = WALKTHROUGH_LENGTHS.length - 1;
    const current = WALKTHROUGH_LENGTHS.indexOf(value);
    let next: number;
    switch (event.key) {
      case "ArrowRight":
      case "ArrowDown":
        next = current >= last ? 0 : current + 1;
        break;
      case "ArrowLeft":
      case "ArrowUp":
        next = current <= 0 ? last : current - 1;
        break;
      case "Home":
        next = 0;
        break;
      case "End":
        next = last;
        break;
      default:
        return;
    }
    event.preventDefault();
    onChange(WALKTHROUGH_LENGTHS[next]);
    optionRefs.current[next]?.focus();
  };

  return (
    <div
      title="About how long the finished walkthrough should run"
      className={`flex min-w-0 items-center gap-2 ${className}`}
    >
      <span
        aria-hidden="true"
        className="shrink-0 text-[12px] text-muted-foreground"
      >
        Length
      </span>
      <div
        role="radiogroup"
        aria-label="Walkthrough length"
        aria-disabled={disabled}
        onKeyDown={handleKeyDown}
        className="flex min-w-0 flex-1 items-center gap-0.5 rounded-xl border border-border bg-secondary/70 p-0.5 sm:flex-none"
      >
        {WALKTHROUGH_LENGTHS.map((option, index) => {
          const checked = option === value;
          return (
            <button
              key={option}
              ref={(node) => {
                optionRefs.current[index] = node;
              }}
              type="button"
              role="radio"
              aria-checked={checked}
              tabIndex={checked ? 0 : -1}
              disabled={disabled}
              onClick={() => onChange(option)}
              className={`studio-btn flex-1 rounded-lg px-1.5 py-1 text-[12px] whitespace-nowrap tabular-nums transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 sm:flex-none sm:px-2.5 ${
                checked
                  ? "bg-foreground font-medium text-background"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {formatWalkthroughLength(option)}
            </button>
          );
        })}
      </div>
    </div>
  );
}
