import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type DragEvent,
  type MouseEvent as ReactMouseEvent,
} from "react";
import {
  AlertCircle,
  GitBranch,
  Globe,
  Loader2,
  LogOut,
  Settings,
  Sparkles,
  Trash2,
  Upload,
  User as UserIcon,
} from "lucide-react";
import {
  deleteProject,
  listElevenLabsVoices,
  listProjects,
  type AuthUser,
  type ElevenLabsVoice,
  type HealthStatus,
  type ProjectSummary,
} from "../api/client";
import type { RepoDemoMode } from "../types/edl";
import { clamp, formatClock, type WalkthroughLength } from "../lib/format";
import {
  readStoredWalkthroughLength,
  storeWalkthroughLength,
} from "../lib/walkthroughLength";
import ToggleSwitch from "./ToggleSwitch";
import ThemeToggle from "./ThemeToggle";
import type { Theme } from "../lib/theme";
import VoiceSelect from "./VoiceSelect";
import WalkthroughLengthPicker from "./WalkthroughLengthPicker";
import { errorText } from "../lib/errors";
import ErrorText from "./ErrorText";

interface HomeViewProps {
  health: HealthStatus | null;
  user: AuthUser | null;
  theme: Theme;
  onToggleTheme: () => void;
  busy: boolean;
  pipeline: string | null;
  /** 0 to 1 while the running step reports real progress, otherwise null. */
  pipelineProgress: number | null;
  /** What to expect from the running step, shown under its progress. */
  pipelineHint: string | null;
  error: string | null;
  useFireworks: boolean;
  onToggleFireworks: (enabled: boolean) => void;
  useElevenLabs: boolean;
  onToggleElevenLabs: (enabled: boolean) => void;
  elevenlabsVoiceId: string;
  onChangeElevenLabsVoice: (voiceId: string) => void;
  /** True while a hosted instance waits for this visitor to sign in. */
  guest: boolean;
  requireAccount: (reason: string, action?: () => void) => boolean;
  onOpenAuth: (mode: "login" | "register") => void;
  onLogout: () => void;
  onFileSelect: (file: File) => void;
  onOpenRecorder: () => void;
  onLoadSample: () => void;
  onGenerateRepo: (
    repoUrl: string,
    mode: RepoDemoMode,
    liveUrl?: string,
    targetDurationSec?: number,
  ) => void;
  onOpenProject: (projectId: string) => void;
  onError: (message: string) => void;
}

/** Minimal DemoCut mark: a screen with a single cut through it. */
function DemoMark() {
  return (
    <svg
      width="20"
      height="20"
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

export default function HomeView({
  health,
  user,
  theme,
  onToggleTheme,
  busy,
  pipeline,
  pipelineProgress,
  pipelineHint,
  error,
  useFireworks,
  onToggleFireworks,
  useElevenLabs,
  onToggleElevenLabs,
  elevenlabsVoiceId,
  onChangeElevenLabsVoice,
  guest,
  requireAccount,
  onOpenAuth,
  onLogout,
  onFileSelect,
  onOpenRecorder,
  onLoadSample,
  onGenerateRepo,
  onOpenProject,
  onError,
}: HomeViewProps) {
  const [repoUrl, setRepoUrl] = useState("");
  const [liveUrl, setLiveUrl] = useState("");
  const [repoMode, setRepoMode] = useState<RepoDemoMode>("walkthrough");
  const [walkthroughLength, setWalkthroughLength] = useState<WalkthroughLength>(
    () => readStoredWalkthroughLength(),
  );
  const [dragActive, setDragActive] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [voices, setVoices] = useState<ElevenLabsVoice[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!health?.elevenlabsConfigured || guest) return;
    let cancelled = false;
    listElevenLabsVoices()
      .then((res) => {
        if (cancelled) return;
        setVoices(res.voices);
        const validCurrent = res.voices.some((v) => v.id === elevenlabsVoiceId);
        if (!validCurrent) {
          const preferred =
            res.voices.find((v) => v.id === res.defaultVoiceId)?.id ??
            res.voices.find((v) => v.category === "cloned")?.id ??
            res.voices[0]?.id ??
            "";
          if (preferred) onChangeElevenLabsVoice(preferred);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [health?.elevenlabsConfigured, guest, settingsOpen, user?.id, elevenlabsVoiceId, onChangeElevenLabsVoice]);

  const refreshProjects = useCallback(async () => {
    if (guest) {
      setProjects([]);
      return;
    }
    try {
      setProjects(await listProjects());
    } catch {
      setProjects([]);
    }
  }, [guest]);

  // Refresh the shelf whenever the app returns to idle or the signed-in user changes.
  useEffect(() => {
    if (pipeline === null) void refreshProjects();
  }, [pipeline, user?.id, refreshProjects]);

  useEffect(() => {
    if (!settingsOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSettingsOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [settingsOpen]);

  const handleDelete = useCallback(
    async (event: ReactMouseEvent, projectId: string) => {
      event.stopPropagation();
      try {
        await deleteProject(projectId);
        setProjects(
          (prev) =>
            prev?.filter((item) => item.projectId !== projectId) ?? prev,
        );
      } catch (err) {
        onError(
          errorText(err, "That project couldn't be deleted.\nRefresh the page and try again."),
        );
      }
    },
    [onError],
  );

  const handleLengthChange = useCallback((length: WalkthroughLength) => {
    setWalkthroughLength(length);
    storeWalkthroughLength(length);
  }, []);

  const repoIsLiveUrl =
    repoUrl.trim().toLowerCase().startsWith("http") &&
    !repoUrl.toLowerCase().includes("github.com");
  const showLiveUrlField =
    repoMode === "walkthrough" && repoUrl.trim().length > 0 && !repoIsLiveUrl;
  const progressPercent =
    pipelineProgress === null
      ? null
      : Math.round(clamp(pipelineProgress, 0, 1) * 100);

  const healthy = health?.status === "ok";
  const statusText = healthy
    ? "Engine ready"
    : health
      ? "Engine offline. Reconnecting…"
      : "Checking engine…";

  return (
    <div className="studio-canvas flex h-full flex-col overflow-hidden text-foreground">
      <header className="flex h-13 shrink-0 items-center justify-between border-b border-border/70 bg-background/60 px-6 backdrop-blur-md">
        <div className="flex items-center gap-2.5">
          <DemoMark />
          <span className="text-sm font-semibold tracking-tight text-foreground">
            DemoCut
          </span>
        </div>

        <div className="flex items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            <span
              className={`h-[7px] w-[7px] rounded-full ${
                healthy ? "bg-emerald-400" : "bg-amber-400"
              }`}
            />
            <span className="hidden sm:inline">{statusText}</span>
          </div>

          {health?.fireworksConfigured && useFireworks && (
            <span className="hidden md:inline-flex items-center gap-1.5 rounded-full border border-border/80 bg-card/80 px-2.5 py-0.5 text-[10px] font-medium tracking-[0.04em] text-foreground/90">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
              Nexus Auto
            </span>
          )}

          {health?.elevenlabsConfigured && useElevenLabs && (
            <span className="hidden md:inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-0.5 text-[10px] font-medium tracking-[0.04em] text-foreground/90">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
              ElevenLabs
            </span>
          )}

          {user ? (
            <div className="flex items-center gap-1.5 rounded-full border border-border/80 bg-card/80 py-0.5 pl-2.5 pr-1 text-[11px]">
              <UserIcon className="h-3 w-3 text-primary" />
              <span className="max-w-[120px] truncate font-medium text-foreground">
                {user.name}
              </span>
              <button
                type="button"
                onClick={onLogout}
                title={`Sign out (${user.email})`}
                aria-label="Sign out"
                className="studio-btn flex h-5 w-5 items-center justify-center rounded-full text-muted-foreground hover:bg-secondary hover:text-foreground"
              >
                <LogOut className="h-3 w-3" />
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={busy}
                onClick={() => onOpenAuth("login")}
                className="studio-btn rounded-lg border border-border/80 bg-card/70 px-2.5 py-1 text-[11.5px] font-medium text-foreground/90 hover:border-primary/50 hover:bg-secondary disabled:opacity-50"
              >
                Sign in
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onOpenAuth("register")}
                className="studio-btn studio-primary-btn hidden sm:inline-flex rounded-lg px-2.5 py-1 text-[11.5px] font-medium disabled:opacity-50"
              >
                Create account
              </button>
            </div>
          )}

          <ThemeToggle theme={theme} onToggle={onToggleTheme} />

          <div className="relative">
            <button
              type="button"
              aria-label="Settings"
              aria-expanded={settingsOpen}
              onClick={() => setSettingsOpen((open) => !open)}
              className="studio-btn flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-foreground"
            >
              <Settings className="h-4 w-4" />
            </button>

            {settingsOpen && (
              <>
                <div
                  className="fixed inset-0 z-10"
                  onClick={() => setSettingsOpen(false)}
                />
                <div className="popover-in studio-card absolute right-0 top-[calc(100%+8px)] z-20 w-80 rounded-xl p-3.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-[10px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
                      AI engine
                    </div>
                    <span
                      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                        health?.fireworksConfigured
                          ? "border-emerald-400/20 bg-emerald-500/10 text-emerald-300"
                          : "border-border bg-secondary/60 text-muted-foreground"
                      }`}
                    >
                      {health?.fireworksConfigured
                        ? "API key detected"
                        : "No API key — local fallback"}
                    </span>
                  </div>
                  <div className="mt-3 flex items-center justify-between gap-3">
                    <span className="text-[13px] font-medium text-foreground">
                      Fireworks Nexus Auto
                    </span>
                    <ToggleSwitch
                      checked={useFireworks}
                      onChange={onToggleFireworks}
                      label="Fireworks Nexus Auto"
                      disabled={busy}
                    />
                  </div>
                  <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                    Directs live walkthroughs, parses Director commands, writes
                    Product Demo scripts and runs Whisper Turbo transcription.
                    Off uses the on-device director and models.
                  </p>

                  <div className="my-3 border-t border-border/80" />

                  <div className="flex items-center justify-between gap-2">
                    <div className="text-[10px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
                      Voice narration
                    </div>
                    <span
                      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                        health?.elevenlabsConfigured
                          ? "border-emerald-400/20 bg-emerald-500/10 text-emerald-300"
                          : "border-border bg-secondary/60 text-muted-foreground"
                      }`}
                    >
                      {health?.elevenlabsConfigured
                        ? "ElevenLabs ready"
                        : "Not configured"}
                    </span>
                  </div>
                  <div className="mt-3 flex items-center justify-between gap-3">
                    <span className="text-[13px] font-medium text-foreground">
                      ElevenLabs Repo Narration
                    </span>
                    <ToggleSwitch
                      checked={useElevenLabs}
                      onChange={onToggleElevenLabs}
                      label="ElevenLabs Repo Narration"
                      disabled={busy || !health?.elevenlabsConfigured}
                    />
                  </div>
                  {health?.elevenlabsConfigured && useElevenLabs && voices.length > 0 && (
                    <div className="mt-2.5">
                      <VoiceSelect
                        voices={voices}
                        value={elevenlabsVoiceId}
                        disabled={busy}
                        onChange={onChangeElevenLabsVoice}
                        ariaLabel="ElevenLabs narration voice"
                        compact
                        showDescription={false}
                      />
                    </div>
                  )}
                  <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                    Uses your ElevenLabs or cloned voice when generating Repo
                    Demos. {user ? "Saved to your account." : "Sign in to save your cloned voices privately."}
                  </p>
                </div>
              </>
            )}
          </div>
        </div>
      </header>

      <main className="scrollbar-thin min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl space-y-8 px-6 py-12 sm:py-16">
          <div className="space-y-3 text-center">
            <div className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1 text-[11px] font-medium text-muted-foreground">
              <Sparkles className="h-3 w-3 text-foreground" />
              Text-driven studio · Auto-zoom · Voice cloning
            </div>
            <h1 className="text-3xl leading-[1.08] font-semibold tracking-[-0.035em] text-foreground sm:text-[44px]">
              Edit screen demos like text.
            </h1>
            <p className="mx-auto max-w-xl text-[15px] leading-relaxed text-muted-foreground">
              Drop a recording, record your screen, or paste a GitHub repo.
              Edit by text, auto-zoom active regions, narrate in your cloned voice, and export crisp MP4s.
            </p>
          </div>

          <div className="studio-card space-y-3 rounded-2xl p-4">
            <div
              onDragOver={(event: DragEvent<HTMLDivElement>) => {
                event.preventDefault();
                if (!busy) setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(event: DragEvent<HTMLDivElement>) => {
                event.preventDefault();
                setDragActive(false);
                if (busy) return;
                const file = event.dataTransfer.files?.[0];
                if (file) {
                  requireAccount("edit this recording", () => onFileSelect(file));
                }
              }}
              className={`rounded-xl border border-dashed px-6 py-7 text-center transition-colors duration-150 ${
                dragActive
                  ? "border-primary/70 bg-primary/10"
                  : "border-border/90 bg-background/40 hover:border-primary/45 hover:bg-secondary/40"
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".mp4,.mov,.webm,.mkv,.m4v"
                className="hidden"
                disabled={busy}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = "";
                  if (file) onFileSelect(file);
                }}
              />
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  if (requireAccount("upload a recording")) {
                    fileInputRef.current?.click();
                  }
                }}
                className={`w-full ${
                  busy ? "cursor-not-allowed opacity-50" : "cursor-pointer"
                }`}
              >
                <Upload className="mx-auto mb-2.5 h-4 w-4 text-primary/80" />
                <div className="text-[13px] font-medium text-foreground">
                  Drop a recording or browse
                </div>
                <div className="mt-1 text-[11px] text-muted-foreground">
                  MP4, MOV, WebM, MKV · Normalized to 30fps automatically
                </div>
              </button>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => requireAccount("record your screen", onOpenRecorder)}
                className="studio-btn studio-primary-btn flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-red-500" />
                Record Screen + Mic
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => requireAccount("open the sample demo", onLoadSample)}
                className="studio-btn flex items-center justify-center gap-2 rounded-xl border border-border bg-secondary/75 px-4 py-2.5 text-sm font-medium text-foreground hover:border-primary/40 hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-50"
              >
                Load Sample Demo
                <span className="text-[11px] font-normal text-muted-foreground">
                  12s IDE clip
                </span>
              </button>
            </div>

            <div className="border-t border-border/70 pt-3">
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  const trimmed = repoUrl.trim();
                  if (!trimmed || busy) return;
                  const cleanLive = liveUrl.trim();
                  requireAccount("generate a demo", () =>
                    onGenerateRepo(
                      trimmed,
                      repoMode,
                      cleanLive ? cleanLive : undefined,
                      repoMode === "walkthrough" ? walkthroughLength : undefined,
                    ),
                  );
                }}
                className="space-y-2"
              >
                <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                  <div className="flex min-w-0 flex-1 items-center gap-2 rounded-xl border border-border bg-background/75 px-3 py-2 transition-colors focus-within:border-foreground/40">
                    {repoIsLiveUrl ? (
                      <Globe className="h-4 w-4 shrink-0 text-muted-foreground" />
                    ) : (
                      <GitBranch className="h-4 w-4 shrink-0 text-muted-foreground" />
                    )}
                    <input
                      type="text"
                      value={repoUrl}
                      disabled={busy}
                      onChange={(event) => setRepoUrl(event.target.value)}
                      placeholder="Live app URL (https://…) or GitHub repo (owner/repo)…"
                      aria-label="Live app URL or GitHub repo"
                      className="min-w-0 flex-1 bg-transparent text-[13px] text-foreground placeholder:text-muted-foreground/60 outline-none disabled:opacity-50"
                    />
                  </div>
                  <div
                    role="group"
                    aria-label="Demo mode"
                    className="flex shrink-0 items-center gap-0.5 rounded-xl border border-border bg-secondary/70 p-0.5"
                  >
                    {(
                      [
                        {
                          value: "walkthrough",
                          label: "Walkthrough",
                          tip: "Scouts your live app, writes a script that suits the product, then records the take with cursor, typing and zoom",
                        },
                        {
                          value: "product",
                          label: "Slides",
                          tip: "5-beat product showcase from repo screenshots and proof metrics",
                        },
                        {
                          value: "technical",
                          label: "Code Tour",
                          tip: "4-scene architecture, source code, and quickstart walkthrough",
                        },
                      ] as const
                    ).map(({ value, label, tip }) => {
                      const active = repoMode === value;
                      return (
                        <button
                          key={value}
                          type="button"
                          disabled={busy}
                          aria-pressed={active}
                          title={tip}
                          onClick={() => setRepoMode(value)}
                          className={`studio-btn rounded-lg px-2.5 py-1.5 text-[12px] whitespace-nowrap transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${
                            active
                              ? "bg-foreground font-medium text-background"
                              : "text-muted-foreground hover:text-foreground"
                          }`}
                        >
                          {label}
                        </button>
                      );
                    })}
                  </div>
                  <button
                    type="submit"
                    disabled={busy || repoUrl.trim().length === 0}
                    className="studio-btn shrink-0 rounded-xl bg-foreground px-4 py-2 text-[13px] font-semibold text-background hover:bg-foreground/85 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    Generate Demo
                  </button>
                </div>

                {repoMode === "walkthrough" && (
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                    {showLiveUrlField && (
                      <div className="flex min-w-0 flex-1 items-center gap-2 rounded-xl border border-border/80 bg-background/50 px-3 py-1.5 transition-colors focus-within:border-foreground/35">
                        <Globe className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                        <input
                          type="url"
                          value={liveUrl}
                          disabled={busy}
                          onChange={(event) => setLiveUrl(event.target.value)}
                          placeholder="Optional live app URL to record (auto-detects GitHub homepage / README link if blank)…"
                          aria-label="Optional live app URL"
                          className="min-w-0 flex-1 bg-transparent text-[12px] text-foreground placeholder:text-muted-foreground/60 outline-none disabled:opacity-50"
                        />
                      </div>
                    )}
                    <WalkthroughLengthPicker
                      value={walkthroughLength}
                      onChange={handleLengthChange}
                      disabled={busy}
                      className="sm:ml-auto sm:shrink-0"
                    />
                  </div>
                )}
              </form>
            </div>

            {pipeline && (
              <div className="rounded-xl border border-border bg-secondary/60 px-3.5 py-3 text-xs text-foreground">
                <div className="flex items-center gap-2.5">
                  <Loader2 className="h-4 w-4 shrink-0 animate-spin text-muted-foreground" />
                  <span
                    id="pipeline-message"
                    aria-live="polite"
                    className="min-w-0 flex-1 break-words"
                  >
                    {pipeline}
                  </span>
                  {progressPercent !== null && (
                    <span
                      aria-hidden="true"
                      className="shrink-0 tabular-nums text-muted-foreground"
                    >
                      {progressPercent}%
                    </span>
                  )}
                </div>
                {progressPercent !== null && (
                  <div
                    role="progressbar"
                    aria-labelledby="pipeline-message"
                    aria-valuenow={progressPercent}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    className="mt-2.5 h-1 w-full overflow-hidden rounded-full bg-foreground/15"
                  >
                    <div
                      className="h-full rounded-full bg-foreground transition-[width] duration-500 motion-reduce:transition-none"
                      style={{ width: `${progressPercent}%` }}
                    />
                  </div>
                )}
                {pipelineHint && (
                  <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                    {pipelineHint}
                  </p>
                )}
              </div>
            )}

            {error && (
              <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-950/35 px-3.5 py-3 text-xs text-rose-200">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                <ErrorText text={error} />
              </div>
            )}
          </div>

          {projects !== null && projects.length > 0 && (
            <section className="space-y-2.5">
              <div className="flex items-center justify-between">
                <div className="text-[10px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
                  {user ? `${user.name}'s Projects` : "Recent Projects"}
                </div>
                <span className="text-[10.5px] text-muted-foreground/70">
                  {projects.length} {projects.length === 1 ? "project" : "projects"}
                </span>
              </div>
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {projects.slice(0, 6).map((project) => (
                  <div key={project.projectId} className="group relative">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onOpenProject(project.projectId)}
                      className="studio-btn w-full rounded-xl border border-border/80 bg-card/70 px-3.5 py-3 text-left shadow-sm hover:border-primary/45 hover:bg-card disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <div className="truncate pr-6 text-[13px] font-medium text-foreground">
                        {project.filename}
                      </div>
                      <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-muted-foreground tabular-nums whitespace-nowrap">
                        <span className="text-foreground/85">
                          {formatClock(project.duration)} →{" "}
                          {formatClock(project.editedDuration)}
                        </span>
                        <span>
                          {project.cutCount}{" "}
                          {project.cutCount === 1 ? "cut" : "cuts"} ·{" "}
                          {project.zoomCount}{" "}
                          {project.zoomCount === 1 ? "zoom" : "zooms"}
                        </span>
                      </div>
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete ${project.filename}`}
                      onClick={(event) =>
                        void handleDelete(event, project.projectId)
                      }
                      className="studio-btn absolute right-2 top-2 flex h-6 w-6 items-center justify-center rounded-md text-muted-foreground opacity-0 transition-opacity duration-150 hover:bg-secondary hover:text-rose-300 focus-visible:opacity-100 group-hover:opacity-100"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      </main>

      <footer className="flex h-10 shrink-0 items-center justify-center border-t border-border/60 bg-background/40 text-[11px] text-muted-foreground/75">
        Fireworks Nexus Auto · ElevenLabs Voice Cloning · OpenCV Smoothstep Zoom · 1080p MP4 / GIF
      </footer>
    </div>
  );
}
