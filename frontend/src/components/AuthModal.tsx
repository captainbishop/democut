import { useEffect, useRef, useState, type FormEvent } from "react";
import { AlertCircle, Lock, Mail, User, X } from "lucide-react";
import { loginUser, registerUser, type AuthUser } from "../api/client";
import { errorText } from "../lib/errors";
import ErrorText from "./ErrorText";
import { FloatingField } from "./motion/FloatingField";
import { Glide } from "./motion/Glide";
import PillTabs from "./motion/PillTabs";
import ProgressButton from "./motion/ProgressButton";
import { shakeElement } from "./motion/shake";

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
  const cardRef = useRef<HTMLDivElement | null>(null);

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
      shakeElement(cardRef.current);
    }
  }

  return (
    <div
      className="modal-backdrop fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-md"
      onMouseDown={(event) => {
        if (!required && !submitting && event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        ref={cardRef}
        role="dialog"
        aria-modal="true"
        aria-label={mode === "login" ? "Sign in to DemoCut" : "Create DemoCut account"}
        className="modal-sheet studio-card flex max-h-full w-full max-w-md flex-col overflow-hidden rounded-2xl"
      >
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-border/80 px-5 py-4">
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
              className="studio-btn flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-foreground disabled:opacity-40 max-sm:h-11 max-sm:w-11"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        <form
          onSubmit={(event) => void handleSubmit(event)}
          className="flex min-h-0 flex-1 flex-col"
        >
          <div className="scrollbar-thin min-h-0 flex-1 space-y-3.5 overflow-y-auto p-5">
            <PillTabs
              tone="solid"
              label="Account mode"
              stretch
              disabled={submitting}
              options={[
                { value: "login", label: "Sign In" },
                { value: "register", label: "Create Account" },
              ]}
              value={mode}
              onChange={(value) => {
                setMode(value);
                setError(null);
              }}
              optionClassName="rounded-lg px-3 py-1.5 text-xs font-medium max-sm:min-h-10 max-sm:text-[14px]"
            />

            <Glide open={mode === "register"}>
              <div className="pb-0.5">
                <FloatingField
                  type="text"
                  label="Name"
                  autoComplete="name"
                  value={name}
                  disabled={submitting}
                  maxLength={80}
                  onChange={(event) => setName(event.target.value)}
                  icon={<User className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                />
              </div>
            </Glide>

            <FloatingField
              type="email"
              required
              label="Email"
              hint="you@company.com"
              autoComplete="email"
              value={email}
              disabled={submitting}
              invalid={error !== null}
              describedBy={error ? "auth-error" : undefined}
              onChange={(event) => setEmail(event.target.value)}
              icon={<Mail className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
            />

            <FloatingField
              type="password"
              required
              label={mode === "register" ? "Password, at least 8 characters" : "Password"}
              minLength={mode === "register" ? 8 : 1}
              autoComplete={mode === "register" ? "new-password" : "current-password"}
              value={password}
              disabled={submitting}
              invalid={error !== null}
              describedBy={error ? "auth-error" : undefined}
              onChange={(event) => setPassword(event.target.value)}
              icon={<Lock className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
            />

            <div id="auth-error" role="alert">
              {error && (
                <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-950/40 px-3 py-2.5 text-xs text-rose-200">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <ErrorText text={error} />
                </div>
              )}
            </div>
          </div>

          <div className="modal-footer flex shrink-0 items-center justify-end gap-2 border-t border-border/80 px-5 py-3">
            {!required && (
              <button
                type="button"
                onClick={onClose}
                disabled={submitting}
                className="studio-btn rounded-xl border border-border bg-secondary/70 px-4 py-2 text-[13px] font-medium text-foreground hover:bg-secondary disabled:opacity-50 max-sm:min-h-12"
              >
                Cancel
              </button>
            )}
            <ProgressButton
              type="submit"
              busy={submitting}
              busyLabel={mode === "login" ? "Signing in" : "Creating account"}
              progressLabel="Signing in"
              label={mode === "login" ? "Sign In" : "Create Account"}
              disabled={!email.trim() || !password}
              className="studio-btn studio-primary-btn min-w-32 rounded-xl px-4 py-2 text-[13px] font-semibold disabled:cursor-not-allowed disabled:opacity-50 max-sm:min-h-12 max-sm:flex-1 max-sm:text-[15px]"
            />
          </div>
        </form>
      </div>
    </div>
  );
}
