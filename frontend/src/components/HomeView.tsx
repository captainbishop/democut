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
  Loader2,
  Settings,
  Trash2,
  Upload,
} from "lucide-react";
import {
  deleteProject,
  listElevenLabsVoices,
  listProjects,
  type ElevenLabsVoice,
  type HealthStatus,
  type ProjectSummary,
} from "../api/client";
import type { RepoDemoMode } from "../types/edl";
import { formatClock } from "../lib/format";
import ToggleSwitch from "./ToggleSwitch";

interface HomeViewProps {
  health: HealthStatus | null;
  busy: boolean;
  pipeline: string | null;
  error: string | null;
  useFireworks: boolean;
  onToggleFireworks: (enabled: boolean) => void;
  useElevenLabs: boolean;
  onToggleElevenLabs: (enabled: boolean) => void;
  elevenlabsVoiceId: string;
  onChangeElevenLabsVoice: (voiceId: string) => void;
  onFileSelect: (file: File) => void;
  onOpenRecorder: () => void;
  onLoadSample: () => void;
  onGenerateRepo: (repoUrl: string, mode: RepoDemoMode) => void;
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
        stroke="#d4d4d8"
        strokeWidth="1.5"
      />
      <path
        d="M4.75 12.75 L15.25 7.25"
        stroke="#fafafa"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

export default function HomeView({
  health,
  busy,
  pipeline,
  error,
  useFireworks,
  onToggleFireworks,
  useElevenLabs,
  onToggleElevenLabs,
  elevenlabsVoiceId,
  onChangeElevenLabsVoice,
  onFileSelect,
  onOpenRecorder,
  onLoadSample,
  onGenerateRepo,
  onOpenProject,
  onError,
}: HomeViewProps) {
  const [repoUrl, setRepoUrl] = useState("");
  const [repoMode, setRepoMode] = useState<RepoDemoMode>("product");
  const [dragActive, setDragActive] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [voices, setVoices] = useState<ElevenLabsVoice[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!health?.elevenlabsConfigured) return;
    let cancelled = false;
    listElevenLabsVoices()
      .then((res) => {
        if (cancelled) return;
        setVoices(res.voices);
        if (!elevenlabsVoiceId) {
          const preferred =
            res.voices.find((v) => v.category === "cloned")?.id ??
            res.voices.find((v) => v.id === res.defaultVoiceId)?.id ??
            res.voices[0]?.id ??
            "";
          if (preferred) onChangeElevenLabsVoice(preferred);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [health?.elevenlabsConfigured, settingsOpen, elevenlabsVoiceId, onChangeElevenLabsVoice]);

  const refreshProjects = useCallback(async () => {
    try {
      setProjects(await listProjects());
    } catch {
      // The shelf is quiet by design; keep the last known list on failure.
    }
  }, []);

  // Refresh the shelf whenever the app returns to idle (mount included),
  // so returning home always shows the latest projects.
  useEffect(() => {
    if (pipeline === null) void refreshProjects();
  }, [pipeline, refreshProjects]);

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
          err instanceof Error ? err.message : "Failed to delete project",
        );
      }
    },
    [onError],
  );

  const healthy = health?.status === "ok";
  const statusText = healthy
    ? "Engine ready"
    : health
      ? "Backend offline (start uvicorn :8000)"
      : "Checking engine…";

  return (
    <div className="flex h-full flex-col overflow-hidden bg-zinc-950 text-zinc-100">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-zinc-800/80 px-6">
        <div className="flex items-center gap-2.5">
          <DemoMark />
          <span className="text-sm font-semibold tracking-tight text-zinc-100">
            DemoCut
          </span>
        </div>

        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1.5 text-[11px] text-zinc-400">
            <span
              className={`h-[7px] w-[7px] rounded-full ${
                healthy ? "bg-emerald-400" : "bg-amber-400"
              }`}
            />
            <span className="hidden sm:inline">{statusText}</span>
          </div>

          {health?.fireworksConfigured && useFireworks && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/60 px-2 py-0.5 text-[10px] font-medium tracking-[0.04em] text-zinc-300">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
              Nexus Auto
            </span>
          )}

          {health?.elevenlabsConfigured && useElevenLabs && (
            <span className="hidden sm:inline-flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/60 px-2 py-0.5 text-[10px] font-medium tracking-[0.04em] text-zinc-300">
              <span className="h-1.5 w-1.5 rounded-full bg-indigo-400" />
              ElevenLabs
            </span>
          )}

          <div className="relative">
            <button
              type="button"
              aria-label="Settings"
              aria-expanded={settingsOpen}
              onClick={() => setSettingsOpen((open) => !open)}
              className="studio-btn flex h-8 w-8 items-center justify-center rounded-lg text-zinc-500 hover:bg-zinc-900 hover:text-zinc-200"
            >
              <Settings className="h-4 w-4" />
            </button>

            {settingsOpen && (
              <>
                <div
                  className="fixed inset-0 z-10"
                  onClick={() => setSettingsOpen(false)}
                />
                <div className="popover-in absolute right-0 top-[calc(100%+8px)] z-20 w-80 rounded-xl border border-zinc-800 bg-[#0c0c0f] p-3.5 shadow-xl shadow-black/60">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">
                      AI engine
                    </div>
                    <span
                      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                        health?.fireworksConfigured
                          ? "border-emerald-400/20 bg-emerald-500/10 text-emerald-300"
                          : "border-zinc-800 bg-zinc-900/60 text-zinc-400"
                      }`}
                    >
                      {health?.fireworksConfigured
                        ? "API key detected"
                        : "No API key — local fallback"}
                    </span>
                  </div>
                  <div className="mt-3 flex items-center justify-between gap-3">
                    <span className="text-[13px] font-medium text-zinc-100">
                      Fireworks Nexus Auto
                    </span>
                    <ToggleSwitch
                      checked={useFireworks}
                      onChange={onToggleFireworks}
                      label="Fireworks Nexus Auto"
                      disabled={busy}
                    />
                  </div>
                  <p className="mt-2 text-[11px] leading-relaxed text-zinc-500">
                    Powers Director command parsing, Product Demo scriptwriting,
                    and Whisper Turbo transcription. Off uses on-device models.
                  </p>

                  <div className="my-3 border-t border-zinc-800/80" />

                  <div className="flex items-center justify-between gap-2">
                    <div className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">
                      Voice narration
                    </div>
                    <span
                      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                        health?.elevenlabsConfigured
                          ? "border-indigo-400/20 bg-indigo-500/10 text-indigo-300"
                          : "border-zinc-800 bg-zinc-900/60 text-zinc-400"
                      }`}
                    >
                      {health?.elevenlabsConfigured
                        ? "ElevenLabs ready"
                        : "Not configured"}
                    </span>
                  </div>
                  <div className="mt-3 flex items-center justify-between gap-3">
                    <span className="text-[13px] font-medium text-zinc-100">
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
                    <select
                      value={elevenlabsVoiceId}
                      disabled={busy}
                      onChange={(event) => onChangeElevenLabsVoice(event.target.value)}
                      aria-label="ElevenLabs narration voice"
                      className="mt-2.5 w-full rounded-lg border border-zinc-800 bg-zinc-950/70 px-2.5 py-1.5 text-[11.5px] text-zinc-200 outline-none focus:border-zinc-600 disabled:opacity-50"
                    >
                      {voices.map((voice) => (
                        <option key={voice.id} value={voice.id}>
                          {voice.category === "cloned" ? "★ [Cloned] " : ""}
                          {voice.name}
                        </option>
                      ))}
                    </select>
                  )}
                  <p className="mt-2 text-[11px] leading-relaxed text-zinc-500">
                    Uses your ElevenLabs or cloned voice when generating Repo
                    Demos. Clone voices anytime inside Studio Voiceover (V).
                  </p>
                </div>
              </>
            )}
          </div>
        </div>
      </header>

      <main className="scrollbar-thin min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl space-y-8 px-6 py-14 sm:py-16">
          <div className="space-y-3 text-center">
            <h1 className="text-3xl leading-[1.1] font-semibold tracking-[-0.03em] text-zinc-50 sm:text-[40px]">
              Edit screen demos like text.
            </h1>
            <p className="mx-auto max-w-xl text-[15px] leading-relaxed text-zinc-400">
              Drop a recording, record your screen, or paste a GitHub repo.
              Edit by text, auto-zoom active regions, and export locally.
            </p>
          </div>

          <div className="space-y-3 rounded-2xl border border-zinc-800/90 bg-[#0c0c0f] p-4">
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
                if (file) onFileSelect(file);
              }}
              className={`rounded-xl border border-dashed px-6 py-7 text-center transition-colors duration-150 ${
                dragActive
                  ? "border-zinc-500 bg-zinc-900/60"
                  : "border-zinc-800 hover:border-zinc-600 hover:bg-zinc-900/40"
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
                onClick={() => fileInputRef.current?.click()}
                className={`w-full ${
                  busy ? "cursor-not-allowed opacity-50" : "cursor-pointer"
                }`}
              >
                <Upload className="mx-auto mb-2.5 h-4 w-4 text-zinc-600" />
                <div className="text-[13px] font-medium text-zinc-200">
                  Drop a recording or browse
                </div>
                <div className="mt-1 text-[11px] text-zinc-500">
                  MP4, MOV, WebM, MKV · Normalized to 30fps locally
                </div>
              </button>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <button
                type="button"
                disabled={busy}
                onClick={onOpenRecorder}
                className="studio-btn flex items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-sm font-semibold text-zinc-950 hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-red-500" />
                Record Screen + Mic
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={onLoadSample}
                className="studio-btn flex items-center justify-center gap-2 rounded-xl border border-zinc-800 bg-zinc-900/90 px-4 py-2.5 text-sm font-medium text-zinc-100 hover:border-zinc-700 hover:bg-zinc-800/90 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Load Sample Demo
                <span className="text-[11px] font-normal text-zinc-500">
                  12s IDE clip
                </span>
              </button>
            </div>

            <div className="border-t border-zinc-800/80 pt-3">
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  const trimmed = repoUrl.trim();
                  if (!trimmed || busy) return;
                  onGenerateRepo(trimmed, repoMode);
                }}
                className="flex flex-col gap-2 sm:flex-row sm:items-center"
              >
                <div className="flex min-w-0 flex-1 items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-950/60 px-3 py-2 transition-colors focus-within:border-zinc-600">
                  <GitBranch className="h-4 w-4 shrink-0 text-zinc-500" />
                  <input
                    type="text"
                    value={repoUrl}
                    disabled={busy}
                    onChange={(event) => setRepoUrl(event.target.value)}
                    placeholder="GitHub repo (owner/repo) or local path…"
                    aria-label="GitHub repo URL or local path"
                    className="min-w-0 flex-1 bg-transparent text-[13px] text-zinc-100 placeholder:text-zinc-600 outline-none disabled:opacity-50"
                  />
                </div>
                <div
                  role="group"
                  aria-label="Demo mode"
                  className="flex shrink-0 items-center gap-0.5 rounded-xl border border-zinc-800 bg-zinc-900 p-0.5"
                >
                  {(
                    [
                      { value: "product", label: "Product Demo" },
                      { value: "technical", label: "Code Tour" },
                    ] as const
                  ).map(({ value, label }) => {
                    const active = repoMode === value;
                    return (
                      <button
                        key={value}
                        type="button"
                        disabled={busy}
                        aria-pressed={active}
                        onClick={() => setRepoMode(value)}
                        className={`studio-btn rounded-lg px-2.5 py-1.5 text-[12px] whitespace-nowrap transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${
                          active
                            ? "bg-zinc-100 font-medium text-zinc-950"
                            : "text-zinc-400 hover:text-zinc-200"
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
                  className="studio-btn shrink-0 rounded-xl bg-zinc-100 px-4 py-2 text-[13px] font-semibold text-zinc-950 hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Generate Demo
                </button>
              </form>
            </div>

            {pipeline && (
              <div className="flex items-center gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/50 px-3.5 py-3 text-xs text-zinc-300">
                <Loader2 className="h-4 w-4 shrink-0 animate-spin text-zinc-500" />
                <span>{pipeline}</span>
              </div>
            )}

            {error && (
              <div className="flex items-start gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/50 px-3.5 py-3 text-xs text-zinc-300">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                <span className="leading-relaxed break-words">{error}</span>
              </div>
            )}
          </div>

          {projects !== null && projects.length > 0 && (
            <section className="space-y-2.5">
              <div className="text-[10px] font-medium tracking-[0.14em] text-zinc-500">
                RECENT PROJECTS
              </div>
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {projects.slice(0, 6).map((project) => (
                  <div key={project.projectId} className="group relative">
                    <button
                      type="button"
                      onClick={() => onOpenProject(project.projectId)}
                      className="studio-btn w-full rounded-xl border border-zinc-800/80 bg-zinc-900/40 px-3.5 py-3 text-left hover:border-zinc-700 hover:bg-zinc-900/70"
                    >
                      <div className="truncate pr-6 text-[13px] font-medium text-zinc-200">
                        {project.filename}
                      </div>
                      <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-zinc-500 tabular-nums whitespace-nowrap">
                        <span className="text-zinc-300">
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
                      className="studio-btn absolute right-2 top-2 flex h-6 w-6 items-center justify-center rounded-md text-zinc-500 opacity-0 transition-opacity duration-150 hover:bg-zinc-800 hover:text-rose-300 focus-visible:opacity-100 group-hover:opacity-100"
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

      <footer className="flex h-10 shrink-0 items-center justify-center border-t border-zinc-800/80 text-[11px] text-zinc-600">
        Local faster-whisper · OpenCV smoothstep zoom · 1080p MP4 / 720p / GIF
      </footer>
    </div>
  );
}
