import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, Loader2, Sparkles } from "lucide-react";
import { Skeleton } from "./motion/Skeleton";
import { useOrigin } from "./motion/OriginPop";
import type { ElevenLabsVoice } from "../types/edl";

interface VoiceSelectProps {
  voices: ElevenLabsVoice[];
  value: string;
  onChange: (voiceId: string) => void;
  disabled?: boolean;
  loading?: boolean;
  placeholder?: string;
  ariaLabel?: string;
  compact?: boolean;
  showDescription?: boolean;
}

interface MenuPosition {
  left: number;
  width: number;
  top?: number;
  bottom?: number;
  maxHeight: number;
}

export default function VoiceSelect({
  voices,
  value,
  onChange,
  disabled = false,
  loading = false,
  placeholder = "Default voice",
  ariaLabel = "ElevenLabs voice",
  compact = false,
  showDescription = true,
}: VoiceSelectProps) {
  const [open, setOpen] = useState(false);
  const [highlightIndex, setHighlightIndex] = useState(0);
  const [pos, setPos] = useState<MenuPosition | null>(null);

  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const selectedIndex = voices.findIndex((v) => v.id === value);
  const selectedVoice = selectedIndex >= 0 ? voices[selectedIndex] : null;

  const updatePosition = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const gap = 6;
    const edgePad = 10;
    const spaceBelow = window.innerHeight - rect.bottom - gap - edgePad;
    const spaceAbove = rect.top - gap - edgePad;
    const openUp = spaceBelow < 180 && spaceAbove > spaceBelow;
    const width = Math.max(rect.width, 220);
    const left = Math.max(
      edgePad,
      Math.min(rect.left, window.innerWidth - width - edgePad),
    );
    const maxHeight = Math.max(
      120,
      Math.min(260, openUp ? spaceAbove : spaceBelow),
    );
    setPos(
      openUp
        ? {
            left,
            width,
            bottom: window.innerHeight - rect.top + gap,
            maxHeight,
          }
        : {
            left,
            width,
            top: rect.bottom + gap,
            maxHeight,
          },
    );
  }, []);

  useLayoutEffect(() => {
    if (!open) return;
    updatePosition();
    setHighlightIndex(selectedIndex >= 0 ? selectedIndex : 0);
  }, [open, selectedIndex, updatePosition]);

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (
        triggerRef.current?.contains(target) ||
        menuRef.current?.contains(target)
      ) {
        return;
      }
      setOpen(false);
    };
    const handleResize = () => updatePosition();
    const handleScroll = (event: Event) => {
      if (menuRef.current?.contains(event.target as Node | null)) return;
      setOpen(false);
    };
    window.addEventListener("mousedown", handlePointerDown);
    window.addEventListener("resize", handleResize);
    window.addEventListener("scroll", handleScroll, true);
    return () => {
      window.removeEventListener("mousedown", handlePointerDown);
      window.removeEventListener("resize", handleResize);
      window.removeEventListener("scroll", handleScroll, true);
    };
  }, [open, updatePosition]);

  useEffect(() => {
    if (!open || !menuRef.current) return;
    const item = menuRef.current.querySelector<HTMLElement>(
      `[data-voice-index="${highlightIndex}"]`,
    );
    item?.scrollIntoView({ block: "nearest" });
  }, [open, highlightIndex]);

  const handleTriggerKeyDown = (
    event: ReactKeyboardEvent<HTMLButtonElement>,
  ) => {
    if (disabled || loading) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!open) {
        setOpen(true);
      } else if (voices.length > 0) {
        setHighlightIndex((i) => (i + 1) % voices.length);
      }
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) {
        setOpen(true);
      } else if (voices.length > 0) {
        setHighlightIndex((i) => (i - 1 + voices.length) % voices.length);
      }
    } else if (event.key === "Enter" || event.key === " ") {
      if (open && voices[highlightIndex]) {
        event.preventDefault();
        onChange(voices[highlightIndex].id);
        setOpen(false);
      }
    } else if (event.key === "Escape" && open) {
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
    }
  };

  useOrigin(menuRef, triggerRef, open && pos !== null);

  return (
    <div className="relative">
      <button
        ref={triggerRef}
        type="button"
        role="combobox"
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-haspopup="listbox"
        disabled={disabled || loading}
        onClick={() => setOpen((prev) => !prev)}
        onKeyDown={handleTriggerKeyDown}
        className={`studio-btn flex w-full items-center justify-between gap-2 border border-border bg-background/85 text-left text-foreground outline-none transition-colors hover:border-foreground/25 focus-visible:border-foreground/40 disabled:cursor-not-allowed disabled:opacity-50 ${
          compact
            ? "rounded-lg px-2.5 py-1.5 text-[11.5px]"
            : "rounded-xl px-3.5 py-2.5 text-[13px]"
        }`}
      >
        {/* While the voices load, a bar the size of a name holds the place. */}
        <span className="handoff min-w-0 flex-1 items-center">
        <span data-shown={loading} aria-hidden="true" className="flex items-center">
          <Skeleton className="h-3.5 w-36" />
        </span>
        <span
          data-shown={!loading}
          className="flex min-w-0 flex-1 items-center gap-1.5 truncate"
        >
          {selectedVoice?.category === "cloned" && (
            <span className="inline-flex shrink-0 items-center gap-1 rounded border border-border bg-secondary px-1.5 py-0.5 text-[9.5px] font-medium uppercase tracking-wider text-foreground">
              <Sparkles className="h-2.5 w-2.5" />
              Cloned
            </span>
          )}
          <span className="truncate font-medium">
            {selectedVoice ? selectedVoice.name : placeholder}
          </span>
          {showDescription && selectedVoice?.description && !compact && (
            <span className="truncate text-[11.5px] font-normal text-muted-foreground">
              · {selectedVoice.description}
            </span>
          )}
        </span>
        </span>
        {loading ? (
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-muted-foreground" />
        ) : (
          <ChevronDown
            className={`h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform duration-150 ${
              open ? "rotate-180" : ""
            }`}
          />
        )}
      </button>

      {open &&
        pos &&
        createPortal(
          <div
            ref={menuRef}
            role="listbox"
            aria-label={ariaLabel}
            style={{
              position: "fixed",
              left: pos.left,
              width: pos.width,
              top: pos.top,
              bottom: pos.bottom,
              maxHeight: pos.maxHeight,
            }}
            className="origin-pop scrollbar-thin z-[70] overflow-y-auto rounded-xl border border-border bg-popover p-1 text-foreground shadow-2xl shadow-black/80"
          >
            {voices.length === 0 ? (
              <div className="px-3 py-2.5 text-xs text-muted-foreground">
                No voices available
              </div>
            ) : (
              voices.map((voice, index) => {
                const isSelected = voice.id === value;
                const isHighlighted = index === highlightIndex;
                const isCloned = voice.category === "cloned";
                return (
                  <button
                    key={voice.id}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    data-voice-index={index}
                    onMouseEnter={() => setHighlightIndex(index)}
                    onClick={() => {
                      onChange(voice.id);
                      setOpen(false);
                      triggerRef.current?.focus();
                    }}
                    className={`flex w-full items-start justify-between gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors ${
                      isHighlighted
                        ? "bg-secondary text-foreground"
                        : "text-foreground/90 hover:bg-secondary/70"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        {isCloned && (
                          <span className="inline-flex shrink-0 items-center gap-0.5 rounded border border-border bg-background px-1.5 py-0.5 text-[9px] font-medium uppercase tracking-wider text-foreground">
                            <Sparkles className="h-2.5 w-2.5" />
                            Cloned
                          </span>
                        )}
                        <span className="truncate text-[12px] font-medium">
                          {voice.name}
                        </span>
                      </div>
                      {showDescription && voice.description && (
                        <div className="mt-0.5 truncate text-[10.5px] text-muted-foreground">
                          {voice.description}
                        </div>
                      )}
                    </div>
                    {isSelected && (
                      <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-foreground" />
                    )}
                  </button>
                );
              })
            )}
          </div>,
          document.body,
        )}
    </div>
  );
}
