import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type DragEvent,
} from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronUp,
  Folder,
  GitBranch,
  Globe,
  Loader2,
  LogOut,
  Settings,
  Sparkles,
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
import type { RepoDemoMode, WalkthroughFormat } from "../types/edl";
import { clamp, formatWalkthroughLength, type WalkthroughLength } from "../lib/format";
import {
  readStoredWalkthroughLength,
  storeWalkthroughLength,
  readStoredVoiceOver,
  readStoredWalkthroughStyle,
  storeVoiceOver,
  storeWalkthroughStyle,
} from "../lib/walkthroughLength";
import ToggleSwitch from "./ToggleSwitch";
import { motionForced, setMotionForced } from "../lib/motion/env";
import ThemeToggle from "./ThemeToggle";
import type { Theme } from "../lib/theme";
import VoiceSelect from "./VoiceSelect";
import ChipChoice from "./ChipChoice";
import WalkthroughLengthPicker from "./WalkthroughLengthPicker";
import { errorText } from "../lib/errors";
import ErrorText from "./ErrorText";
import ProjectsPanel from "./ProjectsPanel";
import { liveUrlProblem, repoInputProblem } from "../lib/repoInput";
import { isOpeningStudio } from "../lib/pipelineStages";
import { setStudioLoading, useStudioRequest } from "../lib/studioBus";
import { FloatingField } from "./motion/FloatingField";
import { Glide } from "./motion/Glide";
import { useReveal, useScrollMemory } from "./motion/hooks";
import IconSwap from "./motion/IconSwap";
import OriginPop from "./motion/OriginPop";
import PillTabs from "./motion/PillTabs";
import PopBadge from "./motion/PopBadge";
import ProgressButton from "./motion/ProgressButton";
import { shakeElement } from "./motion/shake";
import useMagnetic from "./motion/useMagnetic";

const WALKTHROUGH_STYLES = [
  {
    value: "film",
    label: "Film",
    hint: "Title cards carry the story over music, like a launch film",
  },
  {
    value: "tour",
    label: "Tour",
    hint: "A narrated walkthrough with captions",
  },
] as const satisfies ReadonlyArray<{
  value: WalkthroughFormat;
  label: string;
  hint: string;
}>;

const DEMO_MODES = [
  {
    value: "walkthrough",
    label: "Walkthrough",
    hint: "Scouts your live app, writes a script that suits the product, then records the take with cursor, typing and zoom",
  },
  {
    value: "product",
    label: "Slides",
    hint: "5-beat product showcase from repo screenshots and proof metrics",
  },
  {
    value: "technical",
    label: "Code Tour",
    hint: "4-scene architecture, source code, and quickstart walkthrough",
  },
] as const;

const WAYS_IN = [
  { value: "generate", label: "Generate" },
  { value: "upload", label: "Upload" },
  { value: "record", label: "Record" },
] as const;

type WayIn = (typeof WAYS_IN)[number]["value"];

function readMoreOptions(): boolean {
  try {
    return window.localStorage.getItem("democut-open-home-options") === "1";
  } catch {
    return false;
  }
}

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
    walkthrough?: { format: WalkthroughFormat; narration: boolean },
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
  const [walkthroughStyle, setWalkthroughStyle] = useState<WalkthroughFormat>(
    () => readStoredWalkthroughStyle(),
  );
  const [voiceOver, setVoiceOver] = useState<boolean>(() =>
    readStoredVoiceOver(readStoredWalkthroughStyle()),
  );
  const [dragActive, setDragActive] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [forceMotion, setForceMotion] = useState(() => motionForced());
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [projectsOpen, setProjectsOpen] = useState(false);
  const [voices, setVoices] = useState<ElevenLabsVoice[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const projectsTriggerRef = useRef<HTMLButtonElement | null>(null);
  const browseButtonRef = useRef<HTMLButtonElement | null>(null);
  const settingsButtonRef = useRef<HTMLButtonElement | null>(null);
  const generateRef = useRef<HTMLButtonElement | null>(null);
  const repoFieldRef = useRef<HTMLDivElement | null>(null);
  const liveFieldRef = useRef<HTMLDivElement | null>(null);
  const dropZoneRef = useRef<HTMLDivElement | null>(null);
  const mainRef = useRef<HTMLElement | null>(null);
  const revealRef = useReveal<HTMLDivElement>();
  const lastActionRef = useRef<"generate" | "upload" | null>(null);
  const [moreOpen, setMoreOpen] = useState(readMoreOptions);
  // On a phone one way of starting shows at a time.
  const [way, setWay] = useState<WayIn>("generate");
  const canRecordScreen =
    typeof navigator !== "undefined" &&
    typeof navigator.mediaDevices?.getDisplayMedia === "function";
  const [fieldError, setFieldError] = useState<{
    field: "repo" | "live";
    message: string;
  } | null>(null);

  useMagnetic(generateRef);
  useScrollMemory(mainRef, "home");
  useStudioRequest("open-projects", () => setProjectsOpen(true));

  // The Studio's shape covers the page while a finished project opens.
  useEffect(() => {
    setStudioLoading(isOpeningStudio(pipeline) ? pipeline : null);
    return () => setStudioLoading(null);
  }, [pipeline]);

  // A refusal from the server shakes the thing that was sent.
  useEffect(() => {
    if (!error) return;
    if (lastActionRef.current === "generate") shakeElement(repoFieldRef.current);
    else if (lastActionRef.current === "upload") shakeElement(dropZoneRef.current);
    lastActionRef.current = null;
  }, [error]);

  function toggleMore() {
    setMoreOpen((open) => {
      try {
        window.localStorage.setItem("democut-open-home-options", open ? "0" : "1");
      } catch {
        // Without storage the choice lasts for this visit.
      }
      return !open;
    });
  }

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

  // Refresh the list whenever the app returns to idle or the signed-in user changes.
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
    async (projectId: string): Promise<string | null> => {
      try {
        await deleteProject(projectId);
        setProjects(
          (prev) =>
            prev?.filter((item) => item.projectId !== projectId) ?? prev,
        );
        return null;
      } catch (err) {
        const message = errorText(
          err,
          "That project couldn't be deleted.\nRefresh the page and try again.",
        );
        onError(message);
        return message;
      }
    },
    [onError],
  );

  const closeProjects = useCallback(() => setProjectsOpen(false), []);

  const handleLengthChange = useCallback((length: WalkthroughLength) => {
    setWalkthroughLength(length);
    storeWalkthroughLength(length);
  }, []);

  const handleStyleChange = useCallback((style: WalkthroughFormat) => {
    setWalkthroughStyle(style);
    storeWalkthroughStyle(style);
    setVoiceOver(readStoredVoiceOver(style));
  }, []);

  const handleVoiceOverChange = useCallback(
    (on: boolean) => {
      setVoiceOver(on);
      storeVoiceOver(walkthroughStyle, on);
    },
    [walkthroughStyle],
  );

  const repoIsLiveUrl =
    repoUrl.trim().toLowerCase().startsWith("http") &&
    !repoUrl.toLowerCase().includes("github.com");
  const showLiveUrlField =
    repoMode === "walkthrough" && repoUrl.trim().length > 0 && !repoIsLiveUrl;
  // Only a repo demo reports how far along it is.
  const generating = pipeline !== null && pipelineProgress !== null;
  const progressPercent =
    pipelineProgress === null
      ? null
      : Math.round(clamp(pipelineProgress, 0, 1) * 100);

  const projectCount = projects?.length ?? 0;
  const healthy = health?.status === "ok";
  const statusText = healthy
    ? "Engine ready"
    : health
      ? "Engine offline. Reconnecting…"
      : "Checking engine…";

  return (
    <div className="studio-canvas flex h-full flex-col overflow-hidden text-foreground">
      <header className="relative z-40 flex h-13 shrink-0 items-center justify-between gap-3 border-b border-border/70 bg-background/60 px-4 backdrop-blur-md max-sm:h-[calc(3.25rem+env(safe-area-inset-top))] max-sm:px-3 max-sm:pt-[env(safe-area-inset-top)] sm:px-6">
        <div className="flex shrink-0 items-center gap-2.5">
          <DemoMark />
          <span className="text-sm font-semibold tracking-tight text-foreground">
            DemoCut
          </span>
        </div>

        <div className="flex min-w-0 items-center gap-1.5 sm:gap-2.5">
          <div className="flex shrink-0 items-center gap-1.5 text-[11px] text-muted-foreground">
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

          {(projectCount > 0 || projectsOpen) && (
            <button
              ref={projectsTriggerRef}
              type="button"
              aria-haspopup="dialog"
              aria-expanded={projectsOpen}
              aria-label={`Projects (${projectCount})`}
              onClick={() => setProjectsOpen(true)}
              className="studio-btn flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-2 text-[11.5px] font-medium text-muted-foreground hover:bg-secondary hover:text-foreground pointer-coarse:h-10 pointer-coarse:min-w-10 pointer-coarse:justify-center"
            >
              <Folder className="h-4 w-4" />
              <span className="link-sweep hidden sm:inline">Projects</span>
              <PopBadge value={projectCount} className="tabular-nums text-foreground/85" />
            </button>
          )}

          {user ? (
            <div className="flex min-w-0 items-center gap-1.5 rounded-full border border-border/80 bg-card/80 py-0.5 pl-2.5 pr-1 text-[11px]">
              <UserIcon className="h-3 w-3 shrink-0 text-primary" />
              <span className="min-w-0 max-w-[120px] truncate font-medium text-foreground">
                {user.name}
              </span>
              <button
                type="button"
                onClick={onLogout}
                title={`Sign out (${user.email})`}
                aria-label="Sign out"
                className="studio-btn relative flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-muted-foreground after:absolute after:content-[''] hover:bg-secondary hover:text-foreground pointer-coarse:after:-inset-2.5"
              >
                <LogOut className="h-3 w-3" />
              </button>
            </div>
          ) : (
            <div className="flex shrink-0 items-center gap-1.5">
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

          <div className="relative shrink-0">
            <button
              ref={settingsButtonRef}
              type="button"
              aria-label="Settings"
              aria-expanded={settingsOpen}
              onClick={() => setSettingsOpen((open) => !open)}
              className="studio-btn flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-foreground"
            >
              <Settings className="h-4 w-4" />
            </button>

            {settingsOpen && (
              <>
                <div
                  className="fixed inset-0 z-10"
                  onClick={() => setSettingsOpen(false)}
                />
                <OriginPop
                  anchor={settingsButtonRef}
                  className="studio-card absolute right-0 top-[calc(100%+8px)] z-20 max-h-[calc(100dvh-5rem)] w-80 max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded-xl bg-card p-3.5 shadow-2xl"
                >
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

                  <div className="flex items-center justify-between gap-3">
                    <span className="text-[13px] font-medium text-foreground">
                      Always show animations
                    </span>
                    <ToggleSwitch
                      checked={forceMotion}
                      onChange={() => {
                        setMotionForced(!forceMotion);
                        setForceMotion(!forceMotion);
                      }}
                      label="Always show animations"
                    />
                  </div>
                  <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                    Off follows your device. Turn it on if your phone has
                    animations reduced or removed and you still want them here.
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
                </OriginPop>
              </>
            )}
          </div>
        </div>
      </header>

      <main ref={mainRef} className="scrollbar-thin min-h-0 flex-1 overflow-y-auto">
        <div
          ref={revealRef}
          className="mx-auto w-full max-w-3xl space-y-8 px-6 py-12 max-sm:space-y-6 max-sm:px-4 max-sm:pb-[max(1.5rem,env(safe-area-inset-bottom))] max-sm:pt-7 sm:py-16"
        >
          <div className="space-y-3 text-center">
            <div className="reveal inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1 text-[11px] font-medium text-muted-foreground">
              <Sparkles className="h-3 w-3 text-foreground" />
              Text-driven studio · Auto-zoom
              <span className="max-[400px]:hidden"> · Voice cloning</span>
            </div>
            <h1 style={{ "--i": 1 } as CSSProperties} className="reveal text-[30px] leading-[1.08] font-semibold tracking-[-0.035em] text-foreground sm:text-[44px]">
              Edit screen demos like text.
            </h1>
            <p
              style={{ "--i": 2 } as CSSProperties}
              className="reveal mx-auto max-w-xl text-[15px] leading-relaxed text-muted-foreground"
            >
              Drop a recording, record your screen, or paste a GitHub repo.
              Edit by text, auto-zoom active regions, narrate in your cloned voice, and export crisp MP4s.
            </p>
          </div>

          <div
            style={{ "--i": 3 } as CSSProperties}
            className="reveal studio-card flex flex-col gap-3 rounded-2xl p-4 max-sm:p-3"
          >
            <PillTabs
              kind="radio"
              tone="solid"
              stretch
              label="How to start"
              options={WAYS_IN}
              value={way}
              onChange={setWay}
              disabled={busy}
              className="sm:hidden"
              optionClassName="min-h-11 rounded-lg text-[14px]"
            />
            <div
              ref={dropZoneRef}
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
                  lastActionRef.current = "upload";
                  requireAccount("edit this recording", () => onFileSelect(file));
                }
              }}
              className={`rounded-xl border border-dashed px-6 py-7 text-center transition-colors duration-150 ${
                way === "upload" ? "" : "max-sm:hidden"
              } ${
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
                  if (file) {
                    lastActionRef.current = "upload";
                    onFileSelect(file);
                  }
                }}
              />
              <button
                ref={browseButtonRef}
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
                <div className="text-[13px] font-medium text-foreground max-sm:text-[15px]">
                  <span className="max-sm:hidden">Drop a recording or browse</span>
                  <span className="sm:hidden">Choose a recording</span>
                </div>
                <div className="mt-1 text-[11px] text-muted-foreground">
                  MP4, MOV, WebM, MKV · Normalized to 30fps automatically
                </div>
              </button>
            </div>

            <div className="grid grid-cols-1 gap-3 max-sm:contents sm:grid-cols-2">
              <div className={`flex flex-col gap-2 ${way === "record" ? "" : "max-sm:hidden"}`}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => requireAccount("record your screen", onOpenRecorder)}
                  className="studio-btn studio-primary-btn flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50 max-sm:min-h-12 max-sm:text-[15px]"
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-red-500" />
                  Record Screen + Mic
                </button>
                {!canRecordScreen && (
                  <p className="text-center text-[13px] leading-relaxed text-muted-foreground sm:hidden">
                    This browser cannot record the screen. Record on a computer, or
                    upload a recording made with your phone.
                  </p>
                )}
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() => requireAccount("open the sample demo", onLoadSample)}
                className="studio-btn flex items-center justify-center gap-2 rounded-xl border border-border bg-secondary/75 px-4 py-2.5 text-sm font-medium text-foreground hover:border-primary/40 hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-50 max-sm:order-last max-sm:min-h-12"
              >
                Load Sample Demo
                <span className="text-[11px] font-normal text-muted-foreground">
                  39s walkthrough film
                </span>
              </button>
            </div>

            <div
              className={`border-t border-border/70 pt-3 max-sm:border-t-0 max-sm:pt-0 ${
                way === "generate" ? "" : "max-sm:hidden"
              }`}
            >
              <form
                noValidate
                onSubmit={(event) => {
                  event.preventDefault();
                  const trimmed = repoUrl.trim();
                  if (busy) return;
                  const repoProblem = repoInputProblem(repoUrl);
                  const cleanLive = showLiveUrlField ? liveUrl.trim() : "";
                  const liveProblem = repoProblem ? null : liveUrlProblem(cleanLive);
                  if (repoProblem) {
                    setFieldError({ field: "repo", message: repoProblem });
                    shakeElement(repoFieldRef.current);
                    return;
                  }
                  if (liveProblem) {
                    setFieldError({ field: "live", message: liveProblem });
                    if (!moreOpen) toggleMore();
                    shakeElement(liveFieldRef.current);
                    return;
                  }
                  setFieldError(null);
                  lastActionRef.current = "generate";
                  requireAccount("generate a demo", () =>
                    onGenerateRepo(
                      trimmed,
                      repoMode,
                      cleanLive ? cleanLive : undefined,
                      repoMode === "walkthrough" ? walkthroughLength : undefined,
                      repoMode === "walkthrough"
                        ? { format: walkthroughStyle, narration: voiceOver }
                        : undefined,
                    ),
                  );
                }}
                // A row on a wide screen. On a phone it stacks, with the button
                // last so it can stay at the bottom edge while the form is in view.
                className="flex flex-col gap-2 sm:grid sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center"
              >
                  <div ref={repoFieldRef} className="min-w-0 rounded-xl">
                    <FloatingField
                      type="text"
                      label="Live app URL or GitHub repo"
                      hint="https://… or owner/repo"
                      value={repoUrl}
                      disabled={busy}
                      autoCapitalize="none"
                      autoCorrect="off"
                      spellCheck={false}
                      invalid={fieldError?.field === "repo"}
                      describedBy="home-form-message"
                      onChange={(event) => {
                        setRepoUrl(event.target.value);
                        if (fieldError?.field === "repo") setFieldError(null);
                      }}
                      icon={
                        <IconSwap
                          shown={repoIsLiveUrl ? "live" : "repo"}
                          icons={{
                            repo: <GitBranch className="h-4 w-4" />,
                            live: <Globe className="h-4 w-4" />,
                          }}
                          className="shrink-0 text-muted-foreground"
                        />
                      }
                    />
                  </div>
                  <ProgressButton
                    ref={generateRef}
                    type="submit"
                    label="Generate Demo"
                    busy={generating}
                    progress={pipelineProgress}
                    busyLabel={progressPercent === 100 ? "Opening" : "Generating"}
                    progressLabel="Demo generation"
                    disabled={busy || repoUrl.trim().length === 0}
                    className="magnetic studio-btn h-12 shrink-0 rounded-xl bg-foreground px-4 text-[13px] font-semibold text-background hover:bg-foreground/85 disabled:cursor-not-allowed disabled:bg-muted-foreground max-sm:sticky max-sm:bottom-3 max-sm:z-10 max-sm:order-last max-sm:w-full max-sm:text-[15px] max-sm:shadow-[0_8px_24px_-8px_rgb(0_0_0_/_0.6)] sm:h-10"
                  />

                <div className="flex flex-col gap-2 sm:col-span-2 sm:flex-row sm:items-center sm:justify-between">
                  <ChipChoice
                    label="Type"
                    options={DEMO_MODES}
                    value={repoMode}
                    onChange={setRepoMode}
                    disabled={busy}
                  />
                  {repoMode === "walkthrough" && (
                    <WalkthroughLengthPicker
                      value={walkthroughLength}
                      onChange={handleLengthChange}
                      disabled={busy}
                    />
                  )}
                </div>
                {repoMode === "walkthrough" && (
                  <div className="flex items-center justify-between gap-3 sm:col-span-2">
                    <ChipChoice
                      label="Style"
                      options={WALKTHROUGH_STYLES}
                      value={walkthroughStyle}
                      onChange={handleStyleChange}
                      disabled={busy}
                    />
                    <label className="flex shrink-0 items-center gap-2 text-[12px] text-muted-foreground max-sm:text-[13px]">
                      <span aria-hidden="true">Voice-over</span>
                      <ToggleSwitch
                        checked={voiceOver}
                        onChange={handleVoiceOverChange}
                        label="Voice-over"
                        title={
                          voiceOver
                            ? "The narration plays over the video"
                            : "The narration is kept but muted. Unmute it in the Studio."
                        }
                        disabled={busy}
                      />
                    </label>
                  </div>
                )}

                {/* One row holds the options toggle and any message, so neither moves the form. */}
                <div className="flex min-h-7 items-center justify-between gap-3 max-sm:flex-col max-sm:items-start max-sm:gap-1 sm:col-span-2">
                  {repoMode === "walkthrough" && showLiveUrlField ? (
                    <button
                      type="button"
                      aria-expanded={moreOpen}
                      aria-controls="home-more-options"
                      onClick={toggleMore}
                      className="studio-btn sweep-host flex shrink-0 items-center gap-1 rounded-md py-1 text-[12px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:min-h-10"
                    >
                      <IconSwap
                        shown={moreOpen ? "up" : "down"}
                        icons={{
                          down: <ChevronDown className="h-3.5 w-3.5" />,
                          up: <ChevronUp className="h-3.5 w-3.5" />,
                        }}
                      />
                      <span className="link-sweep">
                        {moreOpen ? "Fewer options" : "More options"}
                      </span>
                    </button>
                  ) : (
                    <span />
                  )}
                  <span
                    id="home-form-message"
                    role="alert"
                    className="min-w-0 text-right text-[11.5px] leading-snug text-rose-300 max-sm:text-left"
                  >
                    {fieldError?.message}
                  </span>
                </div>

                <Glide
                  open={repoMode === "walkthrough" && showLiveUrlField && moreOpen}
                  id="home-more-options"
                  className="sm:col-span-2"
                >
                  <div className="flex flex-col gap-2 pb-0.5 sm:flex-row sm:items-center">
                    {showLiveUrlField && (
                      <div ref={liveFieldRef} className="min-w-0 flex-1 rounded-xl">
                        <FloatingField
                          type="url"
                          label="Live app URL to record (optional)"
                          hint="https://… Left blank, the repo's homepage link is used"
                          value={liveUrl}
                          disabled={busy}
                          invalid={fieldError?.field === "live"}
                          describedBy="home-form-message"
                          onChange={(event) => {
                            setLiveUrl(event.target.value);
                            if (fieldError?.field === "live") setFieldError(null);
                          }}
                          icon={<Globe className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                          className="bg-background/50"
                        />
                      </div>
                    )}
                  </div>
                </Glide>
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
                </div>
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

        </div>
      </main>

      <footer className="flex h-10 shrink-0 items-center justify-center border-t border-border/60 bg-background/40 text-[11px] text-muted-foreground/75 max-sm:hidden">
        Fireworks Nexus Auto · ElevenLabs Voice Cloning · OpenCV Smoothstep Zoom · 1080p MP4 / GIF
      </footer>

      <ProjectsPanel
        open={projectsOpen}
        projects={projects ?? []}
        loading={projects === null}
        ownerName={user?.name ?? null}
        busy={busy}
        onClose={closeProjects}
        onOpenProject={onOpenProject}
        onDeleteProject={handleDelete}
        triggerRef={projectsTriggerRef}
        fallbackFocusRef={browseButtonRef}
      />
    </div>
  );
}
