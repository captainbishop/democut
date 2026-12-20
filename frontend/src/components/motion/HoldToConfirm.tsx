import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from "react";
import { HOLD_MS, ARMED_MS, holdIsComplete, holdProgress, shortPressResult } from "../../lib/motion/hold";
import { prefersReducedMotion } from "../../lib/motion/env";

interface HoldToConfirmProps {
  /** What the button does, as a verb phrase: "Reset look". */
  label: string;
  onConfirm: () => void;
  /**
   * What a press without a hold does. Left out, the first short press arms
   * the button and a second one confirms.
   */
  onShortPress?: () => void;
  /** Shown in place of the children while the button waits for the second press. */
  armedLabel?: ReactNode;
  children: ReactNode;
  className?: string;
  disabled?: boolean;
  title?: string;
}

/**
 * A button for an action that removes something. Holding it for about a
 * second fills it and then acts, and letting go early cancels. A plain
 * press, a screen reader's click, or any press under reduced motion takes
 * two steps instead.
 */
export default function HoldToConfirm({
  label,
  onConfirm,
  onShortPress,
  armedLabel,
  children,
  className = "",
  disabled = false,
  title,
}: HoldToConfirmProps) {
  const fillRef = useRef<HTMLSpanElement | null>(null);
  const frameRef = useRef<number | null>(null);
  const startedRef = useRef<number | null>(null);
  // A hold ends in a click as well. The hold already acted, or was handled.
  const handledRef = useRef(false);
  const armedAtRef = useRef<number | null>(null);
  const armedTimerRef = useRef<number | undefined>(undefined);
  const [armed, setArmed] = useState(false);
  const [status, setStatus] = useState("");

  const setFill = useCallback((progress: number, releasing: boolean) => {
    const fill = fillRef.current;
    if (!fill) return;
    if (releasing) fill.setAttribute("data-releasing", "");
    else fill.removeAttribute("data-releasing");
    fill.style.setProperty("--hold", String(progress));
  }, []);

  const disarm = useCallback(() => {
    window.clearTimeout(armedTimerRef.current);
    armedAtRef.current = null;
    setArmed(false);
  }, []);

  const stopHold = useCallback(() => {
    if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
    frameRef.current = null;
    startedRef.current = null;
    setFill(0, true);
  }, [setFill]);

  useEffect(
    () => () => {
      if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
      window.clearTimeout(armedTimerRef.current);
    },
    [],
  );

  const confirm = useCallback(() => {
    disarm();
    setStatus("");
    onConfirm();
  }, [disarm, onConfirm]);

  function startHold() {
    if (disabled || startedRef.current !== null || prefersReducedMotion()) return;
    handledRef.current = false;
    startedRef.current = performance.now();
    const tick = (now: number) => {
      const started = startedRef.current;
      if (started === null) return;
      const elapsed = now - started;
      setFill(holdProgress(elapsed), false);
      if (holdIsComplete(elapsed)) {
        handledRef.current = true;
        stopHold();
        confirm();
        return;
      }
      frameRef.current = requestAnimationFrame(tick);
    };
    frameRef.current = requestAnimationFrame(tick);
  }

  function shortPress() {
    if (disabled) return;
    if (onShortPress) {
      onShortPress();
      return;
    }
    if (shortPressResult(armedAtRef.current, performance.now()) === "confirm") {
      confirm();
      return;
    }
    armedAtRef.current = performance.now();
    setArmed(true);
    setStatus(`${label}? Press again to confirm, or hold the button.`);
    window.clearTimeout(armedTimerRef.current);
    armedTimerRef.current = window.setTimeout(() => {
      disarm();
      setStatus("");
    }, ARMED_MS);
  }

  function handlePointerDown(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0) return;
    startHold();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key !== "Enter" && event.key !== " ") return;
    // Enter would click at once and Space on release. Both are handled here.
    event.preventDefault();
    if (event.repeat) return;
    if (prefersReducedMotion()) return;
    startHold();
  }

  function handleKeyUp(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    const acted = handledRef.current;
    handledRef.current = false;
    stopHold();
    if (!acted) shortPress();
  }

  function handleClick() {
    // Reached by a pointer release, or with no press at all from assistive tech.
    const acted = handledRef.current;
    handledRef.current = false;
    stopHold();
    if (!acted) shortPress();
  }

  const hint = title ?? `Hold to ${label.charAt(0).toLowerCase()}${label.slice(1)}`;

  return (
    <button
      type="button"
      disabled={disabled}
      title={hint}
      aria-label={armed ? `${label}: press again to confirm` : label}
      data-armed={armed || undefined}
      onPointerDown={handlePointerDown}
      onPointerLeave={stopHold}
      onPointerCancel={stopHold}
      onKeyDown={handleKeyDown}
      onKeyUp={handleKeyUp}
      onBlur={() => {
        stopHold();
        disarm();
      }}
      onClick={handleClick}
      onContextMenu={(event) => event.preventDefault()}
      className={`relative select-none overflow-hidden [-webkit-touch-callout:none] ${className}`}
    >
      <span ref={fillRef} className="hold-fill" />
      <span className="relative inline-grid place-items-center">
        <span
          className={`col-start-1 row-start-1 inline-flex items-center gap-1 transition-opacity duration-150 ${
            armed && armedLabel ? "opacity-0" : "opacity-100"
          }`}
        >
          {children}
        </span>
        {armedLabel && (
          <span
            aria-hidden="true"
            className={`col-start-1 row-start-1 inline-flex items-center gap-1 whitespace-nowrap transition-opacity duration-150 ${
              armed ? "opacity-100" : "opacity-0"
            }`}
          >
            {armedLabel}
          </span>
        )}
      </span>
      <span role="status" className="sr-only">
        {status}
      </span>
    </button>
  );
}

export { HOLD_MS };
