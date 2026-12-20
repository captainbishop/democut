interface ChipOption<T extends string | number> {
  value: T;
  label: string;
  hint?: string;
}

interface ChipChoiceProps<T extends string | number> {
  /** Shown before the chips and used as the group's accessible name. */
  label: string;
  options: ReadonlyArray<ChipOption<T>>;
  value: T;
  onChange: (value: T) => void;
  disabled?: boolean;
  className?: string;
}

/**
 * A labelled row of small outlined chips for a secondary choice. It looks
 * different from the solid switcher on purpose, so the two are not confused.
 */
export default function ChipChoice<T extends string | number>({
  label,
  options,
  value,
  onChange,
  disabled = false,
  className = "",
}: ChipChoiceProps<T>) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={`flex min-w-0 items-center gap-2 ${className}`}
    >
      <span
        aria-hidden="true"
        className="w-12 shrink-0 text-[12px] text-muted-foreground"
      >
        {label}
      </span>
      <div className="flex min-w-0 flex-wrap items-center gap-1.5">
        {options.map((option) => {
          const active = option.value === value;
          return (
            <button
              key={String(option.value)}
              type="button"
              role="radio"
              aria-checked={active}
              title={option.hint}
              disabled={disabled}
              onClick={() => onChange(option.value)}
              className={`studio-btn rounded-full border px-3 py-1 text-[12px] tabular-nums outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 max-sm:min-h-10 max-sm:px-3.5 max-sm:text-[13.5px] ${
                active
                  ? "border-foreground/70 bg-foreground/10 font-medium text-foreground"
                  : "border-border text-muted-foreground hover:border-foreground/30 hover:text-foreground"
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
