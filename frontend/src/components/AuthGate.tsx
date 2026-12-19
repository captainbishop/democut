import { useEffect } from "react";
import { X } from "lucide-react";

interface AuthGateProps {
  open: boolean;
  /** Short verb phrase, e.g. "record your screen". */
  reason: string;
  onCreateAccount: () => void;
  onSignIn: () => void;
  onClose: () => void;
}

/**
 * Soft prompt shown when a guest tries something that needs an account.
 * Guests can look around freely; this only appears on actions.
 */
export default function AuthGate({
  open,
  reason,
  onCreateAccount,
  onSignIn,
  onClose,
}: AuthGateProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="auth-gate-title"
        className="popover-in studio-card relative w-full max-w-sm rounded-2xl p-5"
        style={{ transformOrigin: "center" }}
      >
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="studio-btn absolute right-3 top-3 flex h-7 w-7 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-foreground"
        >
          <X className="h-4 w-4" />
        </button>

        <h2
          id="auth-gate-title"
          className="pr-8 text-[15px] font-semibold tracking-tight text-foreground"
        >
          Create a free account to {reason}
        </h2>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted-foreground">
          It takes a few seconds. Your projects, edits and cloned voices stay
          private to your account, and you can pick up where you left off on
          any device.
        </p>

        <div className="mt-5 space-y-2">
          <button
            type="button"
            autoFocus
            onClick={onCreateAccount}
            className="studio-btn studio-primary-btn flex w-full items-center justify-center rounded-xl px-4 py-2.5 text-sm font-semibold"
          >
            Create account
          </button>
          <button
            type="button"
            onClick={onSignIn}
            className="studio-btn flex w-full items-center justify-center rounded-xl border border-border bg-secondary/70 px-4 py-2.5 text-sm font-medium text-foreground hover:bg-secondary"
          >
            I already have an account
          </button>
        </div>

        <button
          type="button"
          onClick={onClose}
          className="studio-btn mt-3 w-full rounded-lg py-1.5 text-[12px] text-muted-foreground hover:text-foreground"
        >
          Keep browsing
        </button>
      </div>
    </div>
  );
}
