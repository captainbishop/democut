import {
  forwardRef,
  type ButtonHTMLAttributes,
  type CSSProperties,
  type ReactNode,
} from "react";
import { clamp } from "../../lib/format";

interface ProgressButtonProps
  extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> {
  /** What the button says while it waits to be pressed. */
  label: ReactNode;
  busy: boolean;
  /** 0 to 1, or null while the amount of work left is unknown. */
  progress?: number | null;
  /** What it says while working. A percentage is added when progress is known. */
  busyLabel?: ReactNode;
  /** What the progress measures, for a screen reader. */
  progressLabel?: string;
}

/**
 * A primary button that turns into the progress of what it started. The
 * outline, size and place stay the same, so the eye never has to move.
 */
const ProgressButton = forwardRef<HTMLButtonElement, ProgressButtonProps>(
  function ProgressButton(
    {
      label,
      busy,
      progress = null,
      busyLabel,
      progressLabel = "Progress",
      className = "",
      disabled,
      onClick,
      ...rest
    },
    ref,
  ) {
    const known = busy && progress !== null;
    const percent = known ? Math.round(clamp(progress, 0, 1) * 100) : null;
    return (
      <button
        ref={ref}
        {...rest}
        // It stays focusable while busy, so the keyboard does not lose its place.
        disabled={disabled && !busy}
        aria-disabled={busy || undefined}
        aria-busy={busy || undefined}
        onClick={(event) => {
          if (busy) {
            event.preventDefault();
            return;
          }
          onClick?.(event);
        }}
        className={`relative overflow-hidden ${busy ? "cursor-progress" : ""} ${className}`}
      >
        {busy && (
          <span
            role="progressbar"
            aria-label={progressLabel}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent ?? undefined}
            data-indeterminate={percent === null ? "" : undefined}
            className="progress-fill"
            style={
              percent === null
                ? undefined
                : ({ "--progress": Math.max(percent, 3) / 100 } as CSSProperties)
            }
          />
        )}
        <span className="magnetic-label relative inline-grid place-items-center">
          <span
            aria-hidden={busy || undefined}
            className={`col-start-1 row-start-1 inline-flex items-center gap-1.5 whitespace-nowrap transition-opacity duration-150 ${
              busy ? "opacity-0" : "opacity-100"
            }`}
          >
            {label}
          </span>
          <span
            aria-hidden={!busy || undefined}
            className={`col-start-1 row-start-1 inline-flex items-center gap-1.5 whitespace-nowrap tabular-nums transition-opacity duration-150 ${
              busy ? "opacity-100" : "opacity-0"
            }`}
          >
            {busyLabel ?? label}
            {percent !== null && <span>{percent}%</span>}
          </span>
        </span>
      </button>
    );
  },
);

export default ProgressButton;
