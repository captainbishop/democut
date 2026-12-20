import { AudioLines, Pause, Play, Redo2, Sparkles, TextSelect, Undo2 } from "lucide-react";
import IconSwap from "./motion/IconSwap";
import PillTabs from "./motion/PillTabs";

interface MobileActionBarProps {
  isPlaying: boolean;
  onTogglePlay: () => void;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
  captionsOn: boolean;
  onToggleCaptions: () => void;
  /** Which panel sits under the preview. */
  view: "timeline" | "transcript";
  onView: (view: "timeline" | "transcript") => void;
  /** Opens Edit with Text. */
  onCommand: () => void;
}

const VIEWS = [
  {
    value: "timeline",
    ariaLabel: "Timeline",
    label: <AudioLines className="h-[18px] w-[18px]" />,
  },
  {
    value: "transcript",
    ariaLabel: "Transcript",
    label: <TextSelect className="h-[18px] w-[18px]" />,
  },
] as const;

const ICON_BUTTON =
  "studio-btn flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-zinc-300 outline-none hover:bg-zinc-800 hover:text-zinc-50 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-35";

/**
 * On a phone, the actions used most stay in reach of a thumb: a bar that
 * sits on top of the inspector sheet and moves with it. It also switches
 * the panel under the preview and opens Edit with Text. Export stays in
 * the top bar, where it is on every screen size.
 */
export default function MobileActionBar({
  isPlaying,
  onTogglePlay,
  canUndo,
  canRedo,
  onUndo,
  onRedo,
  captionsOn,
  onToggleCaptions,
  view,
  onView,
  onCommand,
}: MobileActionBarProps) {
  return (
    <div
      role="toolbar"
      aria-label="Quick actions"
      style={{ bottom: "calc(var(--inspector-sheet, 76px) + env(safe-area-inset-bottom))" }}
      className="mobile-action-bar fixed inset-x-0 z-[31] flex h-[52px] items-center justify-between gap-0.5 border-t border-zinc-800/80 bg-zinc-950/95 px-1.5 backdrop-blur lg:hidden"
    >
      <button
        type="button"
        onClick={onTogglePlay}
        aria-label={isPlaying ? "Pause" : "Play"}
        className="studio-btn flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-zinc-100 text-zinc-950 outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <IconSwap
          shown={isPlaying ? "pause" : "play"}
          icons={{
            play: <Play className="h-[18px] w-[18px] translate-x-px" />,
            pause: <Pause className="h-[18px] w-[18px]" />,
          }}
        />
      </button>
      <button
        type="button"
        onClick={onUndo}
        disabled={!canUndo}
        aria-label="Undo"
        className={ICON_BUTTON}
      >
        <Undo2 className="h-[18px] w-[18px]" />
      </button>
      <button
        type="button"
        onClick={onRedo}
        disabled={!canRedo}
        aria-label="Redo"
        className={ICON_BUTTON}
      >
        <Redo2 className="h-[18px] w-[18px]" />
      </button>
      <button
        type="button"
        onClick={onToggleCaptions}
        aria-pressed={captionsOn}
        aria-label="Captions"
        className={ICON_BUTTON}
      >
        <IconSwap
          shown={captionsOn ? "on" : "off"}
          icons={{
            on: (
              <span className="rounded-[4px] border border-zinc-100 bg-zinc-100 px-1 py-0.5 text-[10.5px] font-semibold leading-none tracking-wide text-zinc-950">
                CC
              </span>
            ),
            off: (
              <span className="rounded-[4px] border border-current px-1 py-0.5 text-[10.5px] font-semibold leading-none tracking-wide text-zinc-500">
                CC
              </span>
            ),
          }}
        />
      </button>
      <PillTabs
        kind="radio"
        tone="inset"
        label="Panel under the preview"
        options={VIEWS}
        value={view}
        onChange={onView}
        className="shrink-0"
        optionClassName="flex h-10 w-11 items-center justify-center"
      />
      <button
        type="button"
        onClick={onCommand}
        aria-label="Edit with text"
        className={`${ICON_BUTTON} border border-zinc-800 bg-zinc-900/60`}
      >
        <Sparkles className="h-[18px] w-[18px]" />
      </button>
    </div>
  );
}
