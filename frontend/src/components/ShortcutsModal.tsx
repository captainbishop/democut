import { useEffect } from "react";
import { X } from "lucide-react";
import { requestStudio } from "../lib/studioBus";
import { Disclosure } from "./motion/Glide";

interface ShortcutsModalProps {
  open: boolean;
  onClose: () => void;
}

interface Shortcut {
  keys: string[];
  label: string;
}

const GROUPS: Array<{ id: string; title: string; items: Shortcut[] }> = [
  {
    id: "playback",
    title: "Playback",
    items: [
      { keys: ["Space"], label: "Play / Pause" },
      { keys: ["←", "→"], label: "Skip ±5s" },
      { keys: ["B"], label: "Toggle Original / Edited" },
      { keys: ["S"], label: "Show / hide captions" },
    ],
  },
  {
    id: "editing",
    title: "Editing",
    items: [
      { keys: ["Ctrl+K", "⌘K"], label: "Command palette" },
      { keys: ["Ctrl+K", "Enter"], label: "Edit with Text: type, then Enter" },
      { keys: ["Z"], label: "Add zoom at playhead" },
      { keys: ["C"], label: "Add chapter at playhead" },
      { keys: ["V"], label: "Voiceover studio" },
      { keys: ["Backspace", "Delete"], label: "Cut selected words" },
      { keys: ["Ctrl+Z", "Ctrl+Shift+Z"], label: "Undo / Redo" },
    ],
  },
  {
    id: "transcript",
    title: "Transcript",
    items: [
      { keys: ["/", "Ctrl+F"], label: "Search the transcript" },
      { keys: ["Enter", "Shift+Enter"], label: "Next / previous match" },
    ],
  },
  {
    id: "timeline",
    title: "Timeline",
    items: [
      { keys: ["Shift+Drag"], label: "Select a range on the timeline" },
      { keys: ["I", "O"], label: "Set range start / end at playhead" },
      { keys: ["Esc"], label: "Clear range or timeline selection" },
      { keys: ["Delete"], label: "Restore focused cut / remove chapter" },
      { keys: ["←", "→"], label: "Nudge focused edge or chapter (Shift: 1s)" },
      { keys: ["F2"], label: "Rename focused chapter" },
      { keys: ["Ctrl+Scroll", "⌘Scroll"], label: "Zoom timeline" },
    ],
  },
  {
    id: "app",
    title: "App",
    items: [
      { keys: ["E"], label: "Export" },
      { keys: ["?"], label: "Shortcuts" },
      { keys: ["Hold"], label: "Hold a delete or reset button to confirm it" },
    ],
  },
];

export default function ShortcutsModal({ open, onClose }: ShortcutsModalProps) {
  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="modal-backdrop fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Keyboard shortcuts"
        className="modal-sheet studio-card flex max-h-[min(100%,44rem)] w-full max-w-sm flex-col overflow-hidden rounded-2xl"
      >
        <div className="flex shrink-0 items-center justify-between border-b border-zinc-800/80 px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold tracking-tight text-zinc-100">
              Keyboard shortcuts
            </h2>
            <p className="mt-0.5 text-[11px] text-zinc-500">
              Work at desktop speed
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            title="Close"
            aria-label="Close shortcuts"
            className="studio-btn flex h-7 w-7 items-center justify-center rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-zinc-50 max-sm:h-11 max-sm:w-11"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-4 py-2">
          {GROUPS.map((group) => (
            <Disclosure
              key={group.id}
              defaultOpen
              storageKey={`shortcuts-${group.id}`}
              label={group.title}
              summary={`${group.items.length} shortcuts`}
              buttonClassName="py-1 text-[10.5px] font-medium uppercase tracking-[0.12em] text-zinc-400"
              className="border-b border-zinc-900 py-1 last:border-b-0"
            >
              <div className="divide-y divide-zinc-900/70 pb-1">
                {group.items.map((item) => (
                  <div
                    key={item.label}
                    className="flex items-center justify-between gap-3 py-2"
                  >
                    <span className="text-[12.5px] text-zinc-300">{item.label}</span>
                    <span className="flex shrink-0 items-center gap-1">
                      {item.keys.map((key, index) => (
                        <span key={key} className="flex items-center gap-1">
                          {index > 0 && (
                            <span className="text-[10px] text-zinc-600">/</span>
                          )}
                          <kbd className="rounded-md border border-zinc-800 bg-zinc-900 px-1.5 py-0.5 text-[10.5px] font-medium tabular-nums text-zinc-300">
                            {key}
                          </kbd>
                        </span>
                      ))}
                    </span>
                  </div>
                ))}
              </div>
            </Disclosure>
          ))}
        </div>

        <div className="modal-footer flex shrink-0 items-center justify-end gap-2 border-t border-zinc-800/80 px-4 py-3">
          <button
            type="button"
            onClick={(event) => {
              const anchor = event.currentTarget;
              onClose();
              window.setTimeout(() => requestStudio("open-palette", { anchor }), 0);
            }}
            className="studio-btn rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 max-sm:min-h-12 max-sm:px-4 max-sm:text-[14px]"
          >
            Command palette
          </button>
          <button
            type="button"
            autoFocus
            onClick={onClose}
            className="studio-btn rounded-lg bg-zinc-100 px-4 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-zinc-50 max-sm:min-h-12 max-sm:flex-1 max-sm:text-[15px]"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
}
