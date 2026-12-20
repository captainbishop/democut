import {
  forwardRef,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  type CSSProperties,
  type HTMLAttributes,
  type RefObject,
} from "react";
import { originCss, pickSide, type Side } from "../../lib/motion/origin";

type Anchor = RefObject<HTMLElement | null> | HTMLElement | null | undefined;

function resolve(anchor: Anchor): HTMLElement | null {
  if (!anchor) return null;
  return anchor instanceof HTMLElement ? anchor : anchor.current;
}

/**
 * Point an element's opening animation at the control that opened it. The
 * element needs the `origin-pop` class. Without an anchor it uses the
 * element that had focus when it opened.
 */
export function useOrigin(
  popRef: RefObject<HTMLElement | null>,
  anchor: Anchor,
  open = true,
): void {
  useLayoutEffect(() => {
    const pop = popRef.current;
    if (!pop || !open) return;
    const from =
      resolve(anchor) ??
      (document.activeElement instanceof HTMLElement && document.activeElement !== document.body
        ? document.activeElement
        : null);
    if (!from) return;
    const a = from.getBoundingClientRect();
    const p = pop.getBoundingClientRect();
    pop.style.setProperty("--origin", originCss(a, p));
  }, [popRef, anchor, open]);
}

interface OriginPopProps extends HTMLAttributes<HTMLDivElement> {
  anchor?: Anchor;
  /**
   * Open on this side of the anchor when there is room, otherwise on the
   * other. The popover must be absolutely positioned inside a box the size
   * of the anchor. Left out, the popover keeps the place its classes give it.
   */
  side?: Side;
  gap?: number;
  closing?: boolean;
}

/** A popover or menu that scales and fades out of its trigger. */
const OriginPop = forwardRef<HTMLDivElement, OriginPopProps>(function OriginPop(
  { anchor, side, gap = 8, closing = false, className = "", style, children, ...rest },
  forwarded,
) {
  const ref = useRef<HTMLDivElement | null>(null);
  useImperativeHandle(forwarded, () => ref.current as HTMLDivElement);

  useLayoutEffect(() => {
    const pop = ref.current;
    const from = resolve(anchor);
    if (!pop || !from || !side) return;
    const chosen = pickSide(
      from.getBoundingClientRect(),
      pop.offsetHeight,
      window.innerHeight,
      side,
      gap,
    );
    pop.style.top = chosen === "below" ? `calc(100% + ${gap}px)` : "auto";
    pop.style.bottom = chosen === "above" ? `calc(100% + ${gap}px)` : "auto";
    pop.dataset.side = chosen;
  }, [anchor, side, gap]);

  useOrigin(ref, anchor);

  return (
    <div
      ref={ref}
      {...rest}
      data-closing={closing || undefined}
      className={`origin-pop ${className}`}
      style={style as CSSProperties}
    >
      {children}
    </div>
  );
});

export default OriginPop;
