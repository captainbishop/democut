import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

interface TooltipState {
  text: string;
  x: number;
  y: number;
  placeAbove: boolean;
}

const HOVER_DELAY_MS = 220;

/**
 * Global custom dark tooltip layer that intercepts native HTML `title` attributes
 * across the app so tooltips match the studio theme consistently.
 */
export default function StudioTooltip() {
  const [tip, setTip] = useState<TooltipState | null>(null);
  const timerRef = useRef<number | null>(null);
  const activeElRef = useRef<HTMLElement | null>(null);
  const tipRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const clearTimer = () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };

    const hide = () => {
      clearTimer();
      activeElRef.current = null;
      setTip(null);
    };

    const findTooltipHost = (node: EventTarget | null): HTMLElement | null => {
      if (!(node instanceof Element)) return null;
      let cur: Element | null = node;
      while (cur) {
        if (
          cur instanceof HTMLElement &&
          (cur.hasAttribute("title") || cur.hasAttribute("data-studio-tip"))
        ) {
          return cur;
        }
        cur = cur.parentElement;
      }
      return null;
    };

    const extractText = (el: HTMLElement): string => {
      const nativeTitle = el.getAttribute("title");
      if (nativeTitle !== null) {
        const trimmed = nativeTitle.trim();
        el.removeAttribute("title");
        if (trimmed) {
          el.setAttribute("data-studio-tip", trimmed);
          if (!el.hasAttribute("aria-label") && el.textContent?.trim() === "") {
            el.setAttribute("aria-label", trimmed);
          }
          return trimmed;
        }
        el.removeAttribute("data-studio-tip");
        return "";
      }
      return (el.getAttribute("data-studio-tip") || "").trim();
    };

    const showFor = (el: HTMLElement, immediate: boolean) => {
      const hadFreshTitle = el.hasAttribute("title");
      const text = extractText(el);
      if (!text) {
        hide();
        return;
      }
      if (activeElRef.current === el && !hadFreshTitle) return;
      clearTimer();
      activeElRef.current = el;

      const renderTip = () => {
        if (activeElRef.current !== el || !el.isConnected) return;
        const rect = el.getBoundingClientRect();
        if (rect.width === 0 && rect.height === 0) return;
        const placeAbove = rect.top > 44;
        setTip({
          text,
          x: rect.left + rect.width / 2,
          y: placeAbove ? rect.top - 8 : rect.bottom + 8,
          placeAbove,
        });
      };

      if (immediate) {
        renderTip();
      } else {
        timerRef.current = window.setTimeout(renderTip, HOVER_DELAY_MS);
      }
    };

    const onPointerOver = (event: PointerEvent) => {
      const host = findTooltipHost(event.target);
      if (!host) {
        hide();
        return;
      }
      showFor(host, false);
    };

    const onPointerOut = (event: PointerEvent) => {
      if (!activeElRef.current) return;
      const related = event.relatedTarget as Node | null;
      if (related && activeElRef.current.contains(related)) return;
      hide();
    };

    const onFocusIn = (event: FocusEvent) => {
      const host = findTooltipHost(event.target);
      if (host) showFor(host, true);
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") hide();
    };

    document.addEventListener("pointerover", onPointerOver, true);
    document.addEventListener("pointerout", onPointerOut, true);
    document.addEventListener("pointerdown", hide, true);
    document.addEventListener("focusin", onFocusIn, true);
    document.addEventListener("focusout", hide, true);
    document.addEventListener("scroll", hide, true);
    document.addEventListener("keydown", onKeyDown, true);

    return () => {
      clearTimer();
      document.removeEventListener("pointerover", onPointerOver, true);
      document.removeEventListener("pointerout", onPointerOut, true);
      document.removeEventListener("pointerdown", hide, true);
      document.removeEventListener("focusin", onFocusIn, true);
      document.removeEventListener("focusout", hide, true);
      document.removeEventListener("scroll", hide, true);
      document.removeEventListener("keydown", onKeyDown, true);
    };
  }, []);

  // Clamp tooltip inside viewport bounds after measuring its actual width.
  useLayoutEffect(() => {
    const el = tipRef.current;
    if (!tip || !el) return;
    const rect = el.getBoundingClientRect();
    const pad = 10;
    let clampedLeft = tip.x - rect.width / 2;
    if (clampedLeft < pad) clampedLeft = pad;
    if (clampedLeft + rect.width > window.innerWidth - pad) {
      clampedLeft = Math.max(pad, window.innerWidth - pad - rect.width);
    }
    el.style.left = `${Math.round(clampedLeft)}px`;
  }, [tip]);

  if (!tip) return null;

  return createPortal(
    <div
      ref={tipRef}
      role="tooltip"
      style={{
        position: "fixed",
        left: tip.x,
        top: tip.y,
        transform: tip.placeAbove ? "translateY(-100%)" : "translateY(0)",
      }}
      className={`pointer-events-none z-[90] max-w-[260px] rounded-lg border border-border bg-popover px-2.5 py-1 text-[11px] font-medium leading-snug whitespace-pre-line text-foreground shadow-xl shadow-black/75 ${
        tip.text.includes("\n") ? "text-left" : "text-center"
      }`}
    >
      {tip.text}
    </div>,
    document.body,
  );
}
