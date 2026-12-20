import type { ReactNode } from "react";
import { RotateCcw } from "lucide-react";

export const FIELD_LABEL = "text-[11px] text-zinc-400";

/** Buttons side by side where one is always chosen. */
export function Segmented<T extends string | number>({
  label,
  options,
  value,
  onChange,
  columns,
  disabled = false,
}: {
  label: string;
  options: ReadonlyArray<{ value: T; label: ReactNode; hint?: string }>;
  value: T;
  onChange: (value: T) => void;
  columns?: number;
  disabled?: boolean;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className="grid gap-0.5 rounded-lg border border-zinc-800/80 bg-zinc-900/40 p-0.5"
      style={{
        gridTemplateColumns: `repeat(${columns ?? options.length}, minmax(0, 1fr))`,
      }}
    >
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={String(option.value)}
            type="button"
            title={option.hint}
            aria-pressed={active}
            disabled={disabled}
            onClick={() => onChange(option.value)}
            className={`studio-btn min-h-7 rounded-md px-1 text-[11px] font-medium tabular-nums transition-colors disabled:cursor-not-allowed pointer-coarse:min-h-10 ${
              active ? "bg-zinc-800 text-zinc-50" : "text-zinc-500 hover:text-zinc-200"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

/**
 * A labeled slider with its value beside it. With `resetTo`, a button and a
 * double tap on the slider put that value back.
 */
export function SliderRow({
  label,
  value,
  readout,
  min,
  max,
  step,
  onChange,
  resetTo,
  disabled = false,
}: {
  label: string;
  value: number;
  readout: string;
  min: number;
  max: number;
  step: number;
  onChange: (value: number) => void;
  resetTo?: number;
  disabled?: boolean;
}) {
  const canReset = resetTo !== undefined && value !== resetTo && !disabled;
  return (
    <div className={`space-y-1 ${disabled ? "opacity-40" : ""}`}>
      <div className="flex items-center justify-between gap-2">
        <span className={FIELD_LABEL}>{label}</span>
        <span className="flex items-center gap-1">
          <span className="min-w-9 text-right text-[11px] tabular-nums text-zinc-300">
            {readout}
          </span>
          {resetTo !== undefined && (
            <button
              type="button"
              disabled={!canReset}
              onClick={() => onChange(resetTo)}
              aria-label={`Reset ${label.toLowerCase()}`}
              title={`Reset ${label.toLowerCase()}`}
              className="studio-btn relative flex h-6 w-6 items-center justify-center rounded-md text-zinc-400 after:absolute after:content-[''] hover:bg-zinc-800 hover:text-zinc-100 disabled:pointer-events-none disabled:opacity-0 pointer-coarse:after:-inset-2"
            >
              <RotateCcw className="h-3 w-3" />
            </button>
          )}
        </span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        aria-label={label}
        onChange={(event) => onChange(Number(event.target.value))}
        onDoubleClick={canReset ? () => onChange(resetTo) : undefined}
        className="touch-range w-full"
      />
    </div>
  );
}

/** A bordered group with a title and, on the right, a switch or a button. */
export function Panel({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="space-y-2.5 rounded-xl border border-zinc-800/80 bg-zinc-900/30 p-3">
      <div className="flex min-h-5 items-center justify-between gap-2">
        <span className="text-[11px] font-medium text-zinc-300">{title}</span>
        {action}
      </div>
      {children}
    </div>
  );
}
