import { useEffect } from "react";
import { X } from "lucide-react";

interface ShortcutsModalProps {
  open: boolean;
  onClose: () => void;
}

const SHORTCUTS: Array<{ keys: string[]; label: string }> = [
  { keys: ["Space"], label: "Play / Pause" },
  { keys: ["Ctrl+K", "⌘K"], label: "Focus Edit with Text bar" },
  { keys: ["←", "→"], label: "Skip ±5s" },
  { keys: ["B"], label: "Toggle Original / Edited" },
  { keys: ["Z"], label: "Add zoom at playhead" },
  { keys: ["C"], label: "Add chapter at playhead" },
  { keys: ["V"], label: "Voiceover studio" },
  { keys: ["S"], label: "Show / hide captions" },
  { keys: ["Backspace", "Delete"], label: "Cut selected words" },
  { keys: ["Shift+Drag"], label: "Select a range on the timeline" },
  { keys: ["I", "O"], label: "Set range start / end at playhead" },
  { keys: ["Esc"], label: "Clear range or timeline selection" },
  { keys: ["Delete"], label: "Restore focused cut / remove chapter" },
  { keys: ["←", "→"], label: "Nudge focused edge or chapter (Shift: 1s)" },
  { keys: ["F2"], label: "Rename focused chapter" },
  { keys: ["Ctrl+Scroll", "⌘Scroll"], label: "Zoom timeline" },
  { keys: ["Ctrl+Z", "Ctrl+Shift+Z"], label: "Undo / Redo" },
  { keys: ["E"], label: "Export" },
  { keys: ["?"], label: "Shortcuts" },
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
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Keyboard shortcuts"
        className="studio-card w-full max-w-sm overflow-hidden rounded-2xl"
      >
        <div className="flex items-center justify-between border-b border-zinc-800/80 px-4 py-3">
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
            className="studio-btn flex h-7 w-7 items-center justify-center rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-zinc-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="scrollbar-thin max-h-[70vh] divide-y divide-zinc-900 overflow-y-auto px-4 py-1">
          {SHORTCUTS.map((item) => (
            <div
              key={item.label}
              className="flex items-center justify-between gap-3 py-2.5"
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
      </div>
    </div>
  );
}
