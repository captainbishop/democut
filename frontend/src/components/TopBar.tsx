import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Check,
  Clapperboard,
  Download,
  Ellipsis,
  Keyboard,
  Loader2,
  LogOut,
  Mic,
  Moon,
  Redo2,
  Sun,
  Undo2,
  User as UserIcon,
} from "lucide-react";
import type { AuthUser, ProjectEDL } from "../types/edl";
import { formatClock } from "../lib/format";
import { generationDetails, generationLabel } from "../lib/generation";
import type { Theme } from "../lib/theme";
import ThemeToggle, { toggleThemeFrom } from "./ThemeToggle";
import OriginPop from "./motion/OriginPop";
import PopBadge from "./motion/PopBadge";
import useMagnetic from "./motion/useMagnetic";

const MENU_ITEM =
  "studio-btn flex min-h-11 w-full items-center gap-2.5 rounded-lg px-3 text-left text-[14px] text-foreground outline-none hover:bg-secondary focus-visible:bg-secondary";

export type SaveState = "saved" | "dirty" | "saving" | "error";

interface TopBarProps {
  project: ProjectEDL;
  user: AuthUser | null;
  theme: Theme;
  onToggleTheme: () => void;
  editedDuration: number;
  saveState: SaveState;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
  onHome: () => void;
  onOpenAuth: () => void;
  onLogout: () => void;
  onShowShortcuts: () => void;
  onOpenVoiceover: () => void;
  onExport: () => void;
}

/** Minimal DemoCut mark: a screen with a single cut through it. */
function DemoMark() {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
      className="shrink-0"
    >
      <rect
        x="1.25"
        y="3.25"
        width="17.5"
        height="13.5"
        rx="3.25"
        stroke="currentColor"
        strokeOpacity="0.8"
        strokeWidth="1.5"
      />
      <path
        d="M4.75 12.75 L15.25 7.25"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

export default function TopBar({
  project,
  user,
  theme,
  onToggleTheme,
  editedDuration,
  saveState,
  canUndo,
  canRedo,
  onUndo,
  onRedo,
  onHome,
  onOpenAuth,
  onLogout,
  onShowShortcuts,
  onOpenVoiceover,
  onExport,
}: TopBarProps) {
  const rawDuration = project.source.duration;
  const deltaPct =
    rawDuration > 0 ? ((editedDuration - rawDuration) / rawDuration) * 100 : 0;
  const deltaLabel = `${deltaPct > 0 ? "+" : ""}${Math.round(deltaPct)}%`;
  const target = project.style.targetDurationSec;
  const onTarget = editedDuration <= target;
  const generation = project.generation ?? null;
  const receiptLabel = generation ? generationLabel(generation) : "";
  const receiptDetails = generation
    ? generationDetails(generation, rawDuration)
    : [];
  const exportRef = useRef<HTMLButtonElement | null>(null);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  useMagnetic(exportRef);

  // The phone menu closes on Escape and hands focus back to its button.
  useEffect(() => {
    if (!menuOpen) return;
    menuRef.current?.querySelector<HTMLElement>("button")?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      setMenuOpen(false);
      menuButtonRef.current?.focus();
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [menuOpen]);

  function pick(action: () => void) {
    setMenuOpen(false);
    action();
  }

  return (
    <header className="relative z-[32] h-12 shrink-0 min-w-0 border-b border-border/80 bg-background/95 px-3.5 flex items-center gap-3 backdrop-blur-sm max-lg:gap-2 max-lg:px-2 max-lg:pt-[env(safe-area-inset-top)] max-lg:h-[calc(3rem+env(safe-area-inset-top))]">
      <button
        type="button"
        onClick={onHome}
        title="Back to home"
        aria-label="Back to home"
        className="studio-btn flex shrink-0 items-center gap-2 rounded-lg px-1.5 py-1 text-sm font-semibold tracking-tight text-foreground hover:bg-secondary max-lg:h-10 max-lg:min-w-10 max-lg:justify-center"
      >
        <DemoMark />
        <span className="max-sm:sr-only">DemoCut</span>
        <span className="hidden sm:inline rounded-md border border-border bg-secondary/70 px-1.5 py-0.5 text-[9.5px] font-medium uppercase tracking-[0.12em] text-muted-foreground">
          Studio
        </span>
      </button>

      <div className="hidden md:block h-5 w-px shrink-0 bg-zinc-800" />

      <div className="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
        <div
          className="min-w-0 truncate text-xs text-zinc-400"
          title={project.source.filename}
        >
          {project.source.filename}
        </div>

        {generation && (
          <span
            role="note"
            tabIndex={0}
            aria-label={receiptLabel}
            aria-describedby={
              receiptDetails.length > 0 ? "generation-receipt-details" : undefined
            }
            title={[receiptLabel, ...receiptDetails].join("\n")}
            className="my-1 mr-1 inline-flex shrink-0 cursor-default items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/60 px-1.5 py-0.5 text-[10px] font-medium tracking-[0.04em] text-zinc-400 lg:px-2"
          >
            <Clapperboard
              aria-hidden="true"
              className={`h-3 w-3 shrink-0 ${
                generation.engine === "nexus" ? "text-emerald-400" : ""
              }`}
            />
            <span className="hidden lg:inline">{receiptLabel}</span>
          </span>
        )}
        {generation && receiptDetails.length > 0 && (
          <span id="generation-receipt-details" className="sr-only">
            {receiptDetails.map((line) => (
              <span key={line} className="block">
                {line}
              </span>
            ))}
          </span>
        )}
      </div>

      <div className="flex items-center gap-2 shrink-0">
        <div
          className="flex shrink-0 items-center gap-1.5 rounded-full border border-zinc-800/80 bg-zinc-900/40 px-2.5 py-1 text-[11px] font-medium tabular-nums text-zinc-400"
          title={`Target duration ${formatClock(target)}`}
        >
          <span className="text-zinc-300 max-sm:hidden">{formatClock(rawDuration)}</span>
          <span className="text-zinc-600 max-sm:hidden">→</span>
          <span className="text-zinc-300">{formatClock(editedDuration)}</span>
          <span className="text-zinc-600">·</span>
          <PopBadge
            value={deltaLabel}
            className={onTarget ? "text-emerald-400" : "text-amber-400"}
          />
        </div>

        <div className="hidden lg:flex items-center gap-1.5 text-[11px] text-zinc-500 min-w-[68px] justify-end">
          {saveState === "saving" && (
            <>
              <Loader2 className="h-3 w-3 animate-spin" />
              <span>Saving…</span>
            </>
          )}
          {saveState === "dirty" && (
            <>
              <span className="h-1.5 w-1.5 rounded-full bg-amber-400" />
              <span>Unsaved</span>
            </>
          )}
          {saveState === "saved" && (
            <>
              <Check className="h-3 w-3 text-emerald-400" />
              <span>Saved</span>
            </>
          )}
          {saveState === "error" && (
            <>
              <AlertCircle className="h-3 w-3 text-rose-400" />
              <span className="text-rose-400">Save failed</span>
            </>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-0.5 rounded-lg border border-zinc-800/80 bg-zinc-900/40 p-0.5 max-lg:hidden">
          <button
            type="button"
            onClick={onUndo}
            disabled={!canUndo}
            title="Undo (Ctrl+Z)"
            aria-label="Undo"
            className="studio-btn h-7 w-7 rounded-md flex items-center justify-center text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 disabled:opacity-35 disabled:cursor-not-allowed"
          >
            <Undo2 className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={onRedo}
            disabled={!canRedo}
            title="Redo (Ctrl+Shift+Z)"
            aria-label="Redo"
            className="studio-btn h-7 w-7 rounded-md flex items-center justify-center text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 disabled:opacity-35 disabled:cursor-not-allowed"
          >
            <Redo2 className="h-3.5 w-3.5" />
          </button>
        </div>

        <span className="flex max-lg:hidden">
          <ThemeToggle theme={theme} onToggle={onToggleTheme} />
        </span>

        <button
          type="button"
          onClick={onShowShortcuts}
          title="Keyboard shortcuts (?)"
          aria-label="Keyboard shortcuts"
          className="studio-btn flex h-8 w-8 shrink-0 max-lg:hidden items-center justify-center rounded-lg border border-zinc-800/80 bg-zinc-900/40 text-xs font-medium text-zinc-400 hover:border-zinc-700 hover:bg-zinc-800 hover:text-zinc-100"
        >
          ?
        </button>

        <button
          type="button"
          onClick={onOpenVoiceover}
          title="Voiceover Studio (V)"
          className="studio-btn flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-border bg-card px-2.5 text-xs font-medium text-foreground/85 hover:bg-secondary hover:text-foreground max-lg:hidden"
        >
          <Mic className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="hidden md:inline">Voiceover</span>
        </button>

        {user ? (
          <button
            type="button"
            onClick={onLogout}
            title={`Signed in as ${user.name} (${user.email}) — click to sign out`}
            className="studio-btn hidden xl:flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-border/80 bg-card/70 px-2.5 text-[11px] font-medium text-muted-foreground hover:border-border hover:text-foreground"
          >
            <UserIcon className="h-3 w-3 text-primary" />
            <span className="max-w-[90px] truncate">{user.name}</span>
            <LogOut className="h-3 w-3 opacity-70" />
          </button>
        ) : (
          <button
            type="button"
            onClick={onOpenAuth}
            title="Sign in to save projects and cloned voices to your account"
            className="studio-btn hidden xl:flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-border/80 bg-card/70 px-2.5 text-[11px] font-medium text-muted-foreground hover:border-primary/45 hover:text-foreground"
          >
            <UserIcon className="h-3 w-3" />
            Sign in
          </button>
        )}

        {/* On a phone the secondary actions fold into one menu. */}
        <div className="relative shrink-0 lg:hidden">
          <button
            ref={menuButtonRef}
            type="button"
            aria-label="More actions"
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
            className="studio-btn flex h-10 w-10 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-foreground"
          >
            <Ellipsis className="h-5 w-5" />
          </button>
          {menuOpen && (
            <>
              <div className="fixed inset-0 z-10" onClick={() => setMenuOpen(false)} />
              <OriginPop
                ref={menuRef}
                anchor={menuButtonRef}
                role="menu"
                aria-label="More actions"
                className="studio-card absolute right-0 top-[calc(100%+6px)] z-20 w-60 rounded-xl p-1.5"
              >
                <button type="button" role="menuitem" className={MENU_ITEM} onClick={() => pick(onOpenVoiceover)}>
                  <Mic className="h-4 w-4 text-muted-foreground" />
                  Voiceover
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className={MENU_ITEM}
                  onClick={(event) => {
                    toggleThemeFrom(event.currentTarget, onToggleTheme);
                    setMenuOpen(false);
                  }}
                >
                  {theme === "dark" ? (
                    <Sun className="h-4 w-4 text-muted-foreground" />
                  ) : (
                    <Moon className="h-4 w-4 text-muted-foreground" />
                  )}
                  {theme === "dark" ? "Light mode" : "Dark mode"}
                </button>
                <button type="button" role="menuitem" className={MENU_ITEM} onClick={() => pick(onShowShortcuts)}>
                  <Keyboard className="h-4 w-4 text-muted-foreground" />
                  Shortcuts
                </button>
                <div className="my-1 border-t border-border/80" />
                {user ? (
                  <button type="button" role="menuitem" className={MENU_ITEM} onClick={() => pick(onLogout)}>
                    <LogOut className="h-4 w-4 text-muted-foreground" />
                    <span className="min-w-0 flex-1 truncate">Sign out {user.name}</span>
                  </button>
                ) : (
                  <button type="button" role="menuitem" className={MENU_ITEM} onClick={() => pick(onOpenAuth)}>
                    <UserIcon className="h-4 w-4 text-muted-foreground" />
                    Sign in
                  </button>
                )}
                <p className="px-3 pb-1.5 pt-1 text-[12px] text-muted-foreground">
                  {saveState === "saved"
                    ? "All changes saved"
                    : saveState === "error"
                      ? "Saving failed. Check your connection."
                      : "Saving…"}
                </p>
              </OriginPop>
            </>
          )}
        </div>

        <button
          ref={exportRef}
          type="button"
          onClick={onExport}
          title="Export (E)"
          className="magnetic studio-btn studio-primary-btn flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold max-lg:h-10 max-lg:px-3.5 max-lg:text-[13px]"
        >
          <span className="magnetic-label inline-flex items-center gap-1.5">
            <Download className="h-3.5 w-3.5" />
            Export
          </span>
        </button>
      </div>
    </header>
  );
}
