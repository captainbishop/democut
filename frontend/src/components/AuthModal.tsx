import { useEffect, useState, type FormEvent } from "react";
import { AlertCircle, Loader2, Lock, Mail, User, X } from "lucide-react";
import { loginUser, registerUser, type AuthUser } from "../api/client";
import { errorText } from "../lib/errors";
import ErrorText from "./ErrorText";

interface AuthModalProps {
  open: boolean;
  required?: boolean;
  initialMode?: "login" | "register";
  onClose: () => void;
  onAuthenticated: (user: AuthUser) => void;
}

export default function AuthModal({
  open,
  required = false,
  initialMode = "login",
  onClose,
  onAuthenticated,
}: AuthModalProps) {
  const [mode, setMode] = useState<"login" | "register">(initialMode);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setMode(initialMode);
    setError(null);
    setPassword("");
    setSubmitting(false);
  }, [open, initialMode]);

  useEffect(() => {
    if (!open || required) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !submitting) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, required, submitting, onClose]);

  if (!open) return null;

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (submitting) return;
    setError(null);
    setSubmitting(true);
    try {
      const response =
        mode === "register"
          ? await registerUser({
              email: email.trim(),
              password,
              name: name.trim(),
            })
          : await loginUser({
              email: email.trim(),
              password,
            });
      onAuthenticated(response.user);
    } catch (err) {
      setError(
        errorText(err, "We couldn't sign you in.\nCheck your email and password and try again."),
      );
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-md"
      onMouseDown={(event) => {
        if (!required && !submitting && event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={mode === "login" ? "Sign in to DemoCut" : "Create DemoCut account"}
        className="studio-card w-full max-w-md overflow-hidden rounded-2xl"
      >
        <div className="flex items-center justify-between border-b border-border/80 px-5 py-4">
          <div>
            <h2 className="text-sm font-semibold tracking-tight text-foreground">
              {mode === "login" ? "Sign in to DemoCut" : "Create your workspace"}
            </h2>
            <p className="mt-0.5 text-[11.5px] text-muted-foreground">
              Your projects, history, and cloned voices stay private to your account.
            </p>
          </div>
          {!required && (
            <button
              type="button"
              onClick={onClose}
              disabled={submitting}
              aria-label="Close"
              className="studio-btn flex h-7 w-7 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-foreground disabled:opacity-40"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        <form onSubmit={(event) => void handleSubmit(event)} className="space-y-4 p-5">
          <div
            role="group"
            aria-label="Account mode"
            className="flex items-center gap-0.5 rounded-xl border border-border bg-secondary/60 p-0.5"
          >
            {(
              [
                { value: "login", label: "Sign In" },
                { value: "register", label: "Create Account" },
              ] as const
            ).map(({ value, label }) => {
              const active = mode === value;
              return (
                <button
                  key={value}
                  type="button"
                  disabled={submitting}
                  aria-pressed={active}
                  onClick={() => {
                    setMode(value);
                    setError(null);
                  }}
                  className={`studio-btn flex-1 rounded-lg px-3 py-1.5 text-xs font-medium ${
                    active
                      ? "bg-foreground text-background"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>

          {mode === "register" && (
            <div className="space-y-1.5">
              <label className="text-[10.5px] font-medium uppercase tracking-[0.12em] text-muted-foreground">
                Name
              </label>
              <div className="flex items-center gap-2 rounded-xl border border-border bg-background/80 px-3 py-2 focus-within:border-primary/70">
                <User className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                <input
                  type="text"
                  value={name}
                  disabled={submitting}
                  maxLength={80}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="Your name"
                  className="min-w-0 flex-1 bg-transparent text-[13px] text-foreground placeholder:text-muted-foreground/60 outline-none"
                />
              </div>
            </div>
          )}

          <div className="space-y-1.5">
            <label className="text-[10.5px] font-medium uppercase tracking-[0.12em] text-muted-foreground">
              Email
            </label>
            <div className="flex items-center gap-2 rounded-xl border border-border bg-background/80 px-3 py-2 focus-within:border-primary/70">
              <Mail className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <input
                type="email"
                required
                autoComplete="email"
                value={email}
                disabled={submitting}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="you@company.com"
                className="min-w-0 flex-1 bg-transparent text-[13px] text-foreground placeholder:text-muted-foreground/60 outline-none"
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="text-[10.5px] font-medium uppercase tracking-[0.12em] text-muted-foreground">
              Password
            </label>
            <div className="flex items-center gap-2 rounded-xl border border-border bg-background/80 px-3 py-2 focus-within:border-primary/70">
              <Lock className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <input
                type="password"
                required
                minLength={mode === "register" ? 8 : 1}
                autoComplete={mode === "register" ? "new-password" : "current-password"}
                value={password}
                disabled={submitting}
                onChange={(event) => setPassword(event.target.value)}
                placeholder={
                  mode === "register" ? "At least 8 characters" : "Enter password"
                }
                className="min-w-0 flex-1 bg-transparent text-[13px] text-foreground placeholder:text-muted-foreground/60 outline-none"
              />
            </div>
          </div>

          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-950/40 px-3 py-2.5 text-xs text-rose-200">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
              <ErrorText text={error} />
            </div>
          )}

          <button
            type="submit"
            disabled={submitting || !email.trim() || !password}
            className="studio-btn studio-primary-btn flex w-full items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50"
          >
            {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
            {mode === "login" ? "Sign In" : "Create Account"}
          </button>
        </form>
      </div>
    </div>
  );
}
