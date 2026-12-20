import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
  type WheelEvent,
} from "react";
import {
  clampSheetPixels,
  nextSheetHeight,
  settleSheetWithVelocity,
  sheetAfterTabPick,
  sheetCss,
  sheetPixels,
  SHEET_STRIP_PX,
  SHEET_TAP_PX,
  stepSheetHeight,
  tabForKey,
  type SheetHeight,
} from "../lib/inspectorSheet";
import { rubberBand, sampleVelocity, type MotionSample } from "../lib/motion/spring";
import { useScrollMemory } from "./motion/hooks";
import { useInspectorMarks } from "./motion/marks";
import { PillGlide } from "./motion/PillTabs";
import PopBadge from "./motion/PopBadge";
import useSheetSpring from "./motion/useSheetSpring";
import {
  INSPECTOR_TAB_IDS,
  INSPECTOR_TABS,
  type InspectorTabId,
  type InspectorTabSpec,
} from "./inspector/tabs";
import type { InspectorTabProps } from "./inspector/types";

export type DirectorTab = InspectorTabId;

interface DirectorPanelProps extends InspectorTabProps {
  activeTab: DirectorTab;
  onTabChange: (tab: DirectorTab) => void;
  /** How tall the panel stands on a narrow screen, where it is a bottom sheet. */
  sheet: SheetHeight;
  onSheetChange: (sheet: SheetHeight) => void;
}

const SHEET_LABELS: Record<SheetHeight, string> = {
  collapsed: "Open the inspector",
  half: "Make the inspector taller",
  tall: "Close the inspector",
};

/**
 * The inspector: a column beside the preview on a wide screen and a sheet
 * that rises from the bottom on a narrow one.
 */
export default function DirectorPanel({
  activeTab,
  onTabChange,
  sheet,
  onSheetChange,
  ...tabProps
}: DirectorPanelProps) {
  const tabs: readonly InspectorTabSpec[] = INSPECTOR_TABS;
  const active = tabs.find((tab) => tab.id === activeTab) ?? tabs[0];
  const stripRef = useRef<HTMLDivElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const drag = useRef<{
    startY: number;
    startHeight: number;
    moved: boolean;
    samples: MotionSample[];
  } | null>(null);
  const spring = useSheetSpring();
  // A press on the handle ends in a click as well. The press already acted.
  const pressed = useRef(false);
  // While a finger drags the handle the sheet follows it, in pixels.
  const [dragHeight, setDragHeight] = useState<number | null>(null);

  // Which sides of the strip have tabs out of view, to fade that edge.
  const [hidden, setHidden] = useState({ left: false, right: false });

  function measureStrip() {
    const strip = stripRef.current;
    if (!strip) return;
    const left = strip.scrollLeft > 1;
    const right = strip.scrollLeft + strip.clientWidth < strip.scrollWidth - 1;
    setHidden((prev) =>
      prev.left === left && prev.right === right ? prev : { left, right },
    );
  }

  useEffect(() => {
    const strip = stripRef.current;
    if (!strip) return;
    measureStrip();
    const observer = new ResizeObserver(measureStrip);
    observer.observe(strip);
    return () => observer.disconnect();
  }, []);

  // Each tab opens where it was last left.
  useScrollMemory(panelRef, `inspector:${tabProps.project.projectId}:${active.id}`);

  // The bar of actions above the sheet rides on its height.
  useEffect(() => {
    document.documentElement.style.setProperty(
      "--inspector-sheet",
      dragHeight !== null ? `${dragHeight}px` : sheetCss(sheet),
    );
  }, [dragHeight, sheet]);

  // Keep the chosen tab in view when the strip is wider than its room.
  useEffect(() => {
    const strip = stripRef.current;
    const tab = strip?.querySelector<HTMLElement>(`[data-tab="${active.id}"]`);
    if (!strip || !tab) return;
    const room = strip.getBoundingClientRect();
    const box = tab.getBoundingClientRect();
    const margin = 28;
    if (box.left < room.left + margin) {
      strip.scrollLeft += box.left - room.left - margin;
    } else if (box.right > room.right - margin) {
      strip.scrollLeft += box.right - room.right + margin;
    }
    measureStrip();
  }, [active.id]);

  function pickTab(id: InspectorTabId) {
    onTabChange(id);
    onSheetChange(sheetAfterTabPick(sheet));
  }

  const diff = useInspectorMarks(panelRef, active.id, (tab) => {
    if (INSPECTOR_TAB_IDS.some((id) => id === tab)) pickTab(tab as InspectorTabId);
  });

  function handleTabKey(event: KeyboardEvent<HTMLDivElement>) {
    const next = tabForKey(event.key, INSPECTOR_TAB_IDS, active.id as InspectorTabId);
    if (next === null) return;
    event.preventDefault();
    onTabChange(next);
    stripRef.current?.querySelector<HTMLElement>(`[data-tab="${next}"]`)?.focus();
  }

  // A mouse wheel moves the strip sideways, since it has no other scrollbar.
  function handleStripWheel(event: WheelEvent<HTMLDivElement>) {
    if (Math.abs(event.deltaY) > Math.abs(event.deltaX)) {
      event.currentTarget.scrollLeft += event.deltaY;
    }
  }

  function handleHandleDown(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    spring.stop();
    drag.current = {
      startY: event.clientY,
      startHeight: dragHeight ?? sheetPixels(sheet, window.innerHeight),
      moved: false,
      samples: [],
    };
  }

  function handleHandleMove(event: PointerEvent<HTMLButtonElement>) {
    const state = drag.current;
    if (!state) return;
    const delta = state.startY - event.clientY;
    if (!state.moved && Math.abs(delta) < SHEET_TAP_PX) return;
    state.moved = true;
    state.samples.push({ t: event.timeStamp, x: event.clientY });
    if (state.samples.length > 8) state.samples.shift();
    // Past its shortest and tallest the sheet still follows, with growing resistance.
    setDragHeight(
      rubberBand(
        state.startHeight + delta,
        SHEET_STRIP_PX,
        sheetPixels("tall", window.innerHeight),
        56,
      ),
    );
  }

  function handleHandleUp(event: PointerEvent<HTMLButtonElement>) {
    const state = drag.current;
    drag.current = null;
    if (!state) return;
    pressed.current = true;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    if (!state.moved) {
      onSheetChange(nextSheetHeight(sheet));
      return;
    }
    const height = clampSheetPixels(
      state.startHeight + state.startY - event.clientY,
      window.innerHeight,
    );
    // Upward movement makes the sheet taller, so the speed is turned round.
    const velocity = -sampleVelocity(state.samples);
    const target = settleSheetWithVelocity(sheet, height, velocity, window.innerHeight);
    onSheetChange(target);
    spring.run(
      dragHeight ?? height,
      sheetPixels(target, window.innerHeight),
      velocity,
      setDragHeight,
      () => setDragHeight(null),
    );
  }

  // Reached without a press when a screen reader activates the handle.
  function handleHandleClick() {
    if (pressed.current) {
      pressed.current = false;
      return;
    }
    onSheetChange(nextSheetHeight(sheet));
  }

  function handleHandleKey(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onSheetChange(nextSheetHeight(sheet));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      onSheetChange(stepSheetHeight(sheet, 1));
    } else if (event.key === "ArrowDown" || event.key === "Escape") {
      event.preventDefault();
      onSheetChange(stepSheetHeight(sheet, -1));
    }
  }

  const sheetStyle = {
    "--sheet-height": dragHeight !== null ? `${dragHeight}px` : sheetCss(sheet),
  } as CSSProperties;
  const open = sheet !== "collapsed" || dragHeight !== null;
  const Body = active.Body;

  return (
    <aside
      aria-label="Inspector"
      data-sheet={sheet}
      style={sheetStyle}
      className={`flex min-h-0 flex-col bg-zinc-950 max-lg:fixed max-lg:inset-x-0 max-lg:bottom-0 max-lg:z-30 max-lg:h-[var(--sheet-height)] max-lg:rounded-t-2xl max-lg:border-t max-lg:border-zinc-800 max-lg:pb-[env(safe-area-inset-bottom)] max-lg:shadow-[0_-12px_32px_-12px_rgba(0,0,0,0.6)] lg:border-l lg:border-zinc-800/80 ${
        dragHeight === null
          ? "max-lg:transition-[height] max-lg:duration-200 max-lg:ease-out motion-reduce:transition-none"
          : ""
      }`}
    >
      <button
        type="button"
        aria-label={SHEET_LABELS[sheet]}
        aria-expanded={sheet !== "collapsed"}
        onPointerDown={handleHandleDown}
        onPointerMove={handleHandleMove}
        onPointerUp={handleHandleUp}
        onPointerCancel={() => {
          drag.current = null;
          spring.stop();
          setDragHeight(null);
        }}
        onClick={handleHandleClick}
        onKeyDown={handleHandleKey}
        // The ::after box reaches above the sheet, so the handle is 40px to a finger.
        className="group relative flex h-6 w-full shrink-0 cursor-grab touch-none items-center justify-center outline-none after:absolute after:inset-x-0 after:-top-4 after:bottom-0 after:content-[''] active:cursor-grabbing lg:hidden"
      >
        <span className="h-1 w-9 rounded-full bg-zinc-700 transition-colors group-hover:bg-zinc-500 group-focus-visible:bg-zinc-200" />
      </button>

      <div
        ref={stripRef}
        role="tablist"
        aria-label="Inspector sections"
        aria-orientation="horizontal"
        onKeyDown={handleTabKey}
        onWheel={handleStripWheel}
        onScroll={measureStrip}
        style={{
          maskImage: `linear-gradient(to right, ${
            hidden.left ? "transparent, #000 28px" : "#000, #000"
          }, ${hidden.right ? "#000 calc(100% - 28px), transparent" : "#000, #000"})`,
        }}
        className="relative isolate flex shrink-0 gap-0.5 overflow-x-auto overscroll-x-contain px-2 pb-1.5 [scrollbar-width:none] lg:border-b lg:border-zinc-800/80 lg:px-2.5 lg:pt-2.5 lg:pb-2 [&::-webkit-scrollbar]:hidden"
      >
        <PillGlide className="-z-10 rounded-lg bg-zinc-800" />
        {tabs.map((tab) => {
          const selected = tab.id === active.id;
          const changed = !selected && diff.tabs.includes(tab.id);
          const count = tab.count?.(tabProps.project);
          const Icon = tab.icon;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              id={`inspector-tab-${tab.id}`}
              data-tab={tab.id}
              aria-selected={selected}
              aria-controls="inspector-panel"
              tabIndex={selected ? 0 : -1}
              onClick={() => pickTab(tab.id as InspectorTabId)}
              className={`studio-btn relative flex h-11 min-w-[3.4rem] shrink-0 flex-col items-center justify-center gap-0.5 rounded-lg px-1.5 text-[10px] font-medium leading-none outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300 max-lg:min-w-[4.1rem] ${
                selected ? "text-zinc-50" : "text-zinc-500 hover:text-zinc-200"
              }`}
            >
              <Icon aria-hidden="true" className="h-4 w-4" />
              <span>{tab.label}</span>
              {count !== undefined && count > 0 && (
                <PopBadge
                  value={count}
                  className={`absolute right-1 top-0.5 min-w-3.5 rounded-full px-1 py-px text-center text-[8.5px] font-semibold tabular-nums leading-tight ${
                    selected ? "bg-zinc-100 text-zinc-900" : "bg-zinc-800 text-zinc-300"
                  }`}
                />
              )}
              {changed && (
                <span className="diff-dot absolute left-1.5 top-1.5">
                  <span className="sr-only">Changed by the last edit</span>
                </span>
              )}
            </button>
          );
        })}
      </div>

      <div
        ref={panelRef}
        role="tabpanel"
        id="inspector-panel"
        aria-labelledby={`inspector-tab-${active.id}`}
        tabIndex={-1}
        className={`stagger-deep scrollbar-thin min-h-0 flex-1 overflow-y-auto overscroll-contain p-3.5 ${
          open ? "" : "max-lg:hidden"
        }`}
      >
        <Body {...tabProps} />
      </div>
    </aside>
  );
}
