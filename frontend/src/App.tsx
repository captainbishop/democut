import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
} from "react";
import {
  AlertCircle,
  Clapperboard,
  Loader2,
  Monitor,
  Sparkles,
  Upload,
} from "lucide-react";
import type {
  ClickMarker,
  ExportJobStatus,
  ExportPreset,
  ProjectEDL,
  ZoomKeyframe,
} from "./types/edl";
import {
  analyzeProject,
  checkHealth,
  loadSampleProject,
  saveEdl,
  startExport,
  uploadRecording,
  type HealthStatus,
} from "./api/client";
import {
  computeEditedDuration,
  computeKeptRanges,
  findNextKeptTime,
} from "./engine/playback";
import useEdlHistory from "./hooks/useEdlHistory";
import TopBar, { type SaveState } from "./components/TopBar";
import TranscriptEditor from "./components/TranscriptEditor";
import PreviewStage from "./components/PreviewStage";
import DirectorPanel from "./components/DirectorPanel";
import TimelineBar from "./components/TimelineBar";
import ExportModal from "./components/ExportModal";
import RecordModal from "./components/RecordModal";

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const {
    edl: project,
    canUndo,
    canRedo,
    resetHistory,
    commitEdl,
    previewEdl,
    commitSnapshot,
    undo,
    redo,
  } = useEdlHistory();
  const [pipeline, setPipeline] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [useFireworks, setUseFireworks] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [exportOpen, setExportOpen] = useState(false);
  const [recordOpen, setRecordOpen] = useState(false);
  const [selectedZoomId, setSelectedZoomId] = useState<string | null>(null);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const dirtyRef = useRef(false);
  const projectRef = useRef<ProjectEDL | null>(null);
  projectRef.current = project;

  useEffect(() => {
    checkHealth()
      .then(setHealth)
      .catch(() => setHealth({ status: "offline", ffmpeg: null }));
  }, []);

  const updateProject = useCallback(
    (updater: (edl: ProjectEDL) => ProjectEDL) => {
      dirtyRef.current = true;
      setSaveState("dirty");
      commitEdl(updater);
    },
    [commitEdl],
  );

  // Debounced auto-save on EDL changes.
  useEffect(() => {
    if (!project || !dirtyRef.current) return;
    const snapshot = project;
    const handle = window.setTimeout(async () => {
      setSaveState("saving");
      try {
        await saveEdl(snapshot.projectId, snapshot);
        if (projectRef.current === snapshot) {
          dirtyRef.current = false;
          setSaveState("saved");
        }
      } catch {
        if (projectRef.current === snapshot) setSaveState("error");
      }
    }, 700);
    return () => window.clearTimeout(handle);
  }, [project]);

  const seekTo = useCallback((t: number) => {
    const video = videoRef.current;
    const proj = projectRef.current;
    if (!video || !proj) return;
    const duration = proj.source.duration;
    let target = Math.max(0, Math.min(duration, t));
    const kept = computeKeptRanges(duration, proj.cuts);
    if (kept.length > 0) {
      const next = findNextKeptTime(target, kept);
      target = next === null ? kept[kept.length - 1][1] : next;
    }
    try {
      video.currentTime = target;
    } catch {
      // Ignore seek errors before metadata is ready.
    }
    setCurrentTime(target);
  }, []);

  const togglePlay = useCallback(() => {
    const video = videoRef.current;
    const proj = projectRef.current;
    if (!video || !proj) return;
    if (!video.paused) {
      video.pause();
      return;
    }
    const kept = computeKeptRanges(proj.source.duration, proj.cuts);
    if (kept.length > 0) {
      const lastEnd = kept[kept.length - 1][1];
      const t = video.currentTime;
      if (t >= lastEnd - 0.03) {
        seekTo(kept[0][0]);
      } else {
        const next = findNextKeptTime(t, kept);
        if (next === null) seekTo(kept[0][0]);
        else if (next > t + 0.002) seekTo(next);
      }
    }
    void video.play().catch(() => {
      // Autoplay may be blocked until user interaction; ignore.
    });
  }, [seekTo]);

  // Spacebar play/pause shortcut (ignored while typing in inputs).
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.code !== "Space") return;
      const target = event.target as HTMLElement | null;
      if (target) {
        const tag = target.tagName;
        if (
          tag === "INPUT" ||
          tag === "TEXTAREA" ||
          tag === "SELECT" ||
          target.isContentEditable
        ) {
          return;
        }
      }
      if (!projectRef.current) return;
      event.preventDefault();
      togglePlay();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [togglePlay]);

  const markDirty = useCallback(() => {
    dirtyRef.current = true;
    setSaveState("dirty");
  }, []);

  const handleUndo = useCallback(() => {
    if (!canUndo) return;
    markDirty();
    undo();
  }, [canUndo, markDirty, undo]);

  const handleRedo = useCallback(() => {
    if (!canRedo) return;
    markDirty();
    redo();
  }, [canRedo, markDirty, redo]);

  // Ctrl/Cmd+Z undo, Ctrl/Cmd+Shift+Z or Ctrl+Y redo (ignored while typing).
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const key = event.key.toLowerCase();
      if (key !== "z" && key !== "y") return;
      const target = event.target as HTMLElement | null;
      if (target) {
        const tag = target.tagName;
        if (
          tag === "INPUT" ||
          tag === "TEXTAREA" ||
          tag === "SELECT" ||
          target.isContentEditable
        ) {
          return;
        }
      }
      if (!projectRef.current) return;
      const isUndo = key === "z" && !event.shiftKey;
      const isRedo = (key === "z" && event.shiftKey) || key === "y";
      if (!isUndo && !isRedo) return;
      event.preventDefault();
      if (isUndo) handleUndo();
      else handleRedo();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [handleUndo, handleRedo]);

  const handlePreviewZoom = useCallback(
    (id: string, start: number, end: number) => {
      markDirty();
      previewEdl((edl) => ({
        ...edl,
        zoomKeyframes: edl.zoomKeyframes.map((kf) =>
          kf.id === id ? { ...kf, start, end } : kf,
        ),
      }));
    },
    [markDirty, previewEdl],
  );

  const handleCommitZoom = useCallback(
    (beforeDrag: ProjectEDL, id: string, start: number, end: number) => {
      const afterDrag: ProjectEDL = {
        ...beforeDrag,
        zoomKeyframes: beforeDrag.zoomKeyframes
          .map((kf) => (kf.id === id ? { ...kf, start, end } : kf))
          .sort((a, b) => a.start - b.start),
      };
      markDirty();
      commitSnapshot(beforeDrag, afterDrag);
    },
    [commitSnapshot, markDirty],
  );

  const handleTimeUpdate = useCallback((t: number) => {
    setCurrentTime(t);
  }, []);

  const handlePlayingChange = useCallback((playing: boolean) => {
    setIsPlaying(playing);
  }, []);

  const handleAddManualZoom = useCallback(
    (targetX: number, targetY: number) => {
      const proj = projectRef.current;
      if (!proj) return;
      const videoTime = videoRef.current?.currentTime ?? 0;
      const duration = proj.source.duration;
      const start =
        Math.round(Math.min(videoTime, Math.max(0, duration - 0.5)) * 1000) /
        1000;
      const end = Math.round(Math.min(duration, start + 3) * 1000) / 1000;
      const used = new Set(proj.zoomKeyframes.map((kf) => kf.id));
      let index = 0;
      let id = `z_m_${index}`;
      while (used.has(id)) {
        index += 1;
        id = `z_m_${index}`;
      }
      const keyframe: ZoomKeyframe = {
        id,
        start,
        end,
        targetX: Math.round(Math.min(1, Math.max(0, targetX)) * 10000) / 10000,
        targetY: Math.round(Math.min(1, Math.max(0, targetY)) * 10000) / 10000,
        scale: 1.8,
        easeIn: 0.45,
        easeOut: 0.45,
        source: "manual",
        enabled: true,
      };
      updateProject((edl) => ({
        ...edl,
        zoomKeyframes: [...edl.zoomKeyframes, keyframe].sort(
          (a, b) => a.start - b.start,
        ),
      }));
    },
    [updateProject],
  );

  const handleFileSelect = useCallback(
    async (file: File, clickMarkers: ClickMarker[] = []) => {
      setError(null);
      dirtyRef.current = false;
      setSaveState("saved");
      try {
        setPipeline("Uploading & normalizing video…");
        const ingested = await uploadRecording(file);
        setPipeline(
          clickMarkers.length > 0
            ? "Transcribing audio, applying zoom markers & detecting cuts…"
            : "Transcribing audio, detecting cuts & auto-zoom…",
        );
        const analyzed = await analyzeProject(ingested.projectId, {
          useFireworks,
          ...(clickMarkers.length > 0 ? { clickMarkers } : {}),
        });
        if (analyzed.status === "error") {
          throw new Error(analyzed.errorMessage || "Analysis failed");
        }
        setCurrentTime(0);
        setIsPlaying(false);
        setSelectedZoomId(null);
        resetHistory(analyzed);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Processing failed");
      } finally {
        setPipeline(null);
      }
    },
    [resetHistory, useFireworks],
  );

  const handleRecorded = useCallback(
    (file: File, clickMarkers: ClickMarker[]) => {
      setRecordOpen(false);
      void handleFileSelect(file, clickMarkers);
    },
    [handleFileSelect],
  );

  const handleLoadSample = useCallback(async () => {
    setError(null);
    dirtyRef.current = false;
    setSaveState("saved");
    try {
      setPipeline("Loading sample demo…");
      const loaded = await loadSampleProject();
      let edl = loaded;
      if (loaded.status !== "ready") {
        setPipeline("Analyzing sample recording…");
        edl = await analyzeProject(loaded.projectId, { useFireworks });
      }
      if (edl.status === "error") {
        throw new Error(edl.errorMessage || "Analysis failed");
      }
      setCurrentTime(0);
      setIsPlaying(false);
      setSelectedZoomId(null);
      resetHistory(edl);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sample");
    } finally {
      setPipeline(null);
    }
  }, [resetHistory, useFireworks]);

  const handleNewProject = useCallback(() => {
    videoRef.current?.pause();
    dirtyRef.current = false;
    setSaveState("saved");
    setExportOpen(false);
    setCurrentTime(0);
    setIsPlaying(false);
    setSelectedZoomId(null);
    setError(null);
    resetHistory(null);
  }, [resetHistory]);

  const handleExport = useCallback(() => {
    setExportOpen(true);
  }, []);

  const handleStartExport = useCallback(
    async (preset: ExportPreset): Promise<ExportJobStatus> => {
      const proj = projectRef.current;
      if (!proj) throw new Error("No project loaded");
      try {
        await saveEdl(proj.projectId, proj);
        dirtyRef.current = false;
        setSaveState("saved");
      } catch (err) {
        throw new Error(
          err instanceof Error
            ? `Failed to save project before export: ${err.message}`
            : "Failed to save project before export",
        );
      }
      return startExport(proj.projectId, preset);
    },
    [],
  );

  const editedDuration = useMemo(
    () =>
      project
        ? computeEditedDuration(project.source.duration, project.cuts)
        : 0,
    [project],
  );

  const busy = pipeline !== null;

  if (!project) {
    return (
      <div className="relative min-h-screen overflow-hidden bg-zinc-950 text-zinc-100 flex flex-col">
        <div
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              "radial-gradient(60% 50% at 50% -10%, rgba(99,102,241,0.22), transparent 65%), radial-gradient(40% 40% at 85% 100%, rgba(6,182,212,0.12), transparent 70%)",
          }}
        />

        <header className="relative z-10 h-14 px-6 flex items-center justify-between">
          <div className="flex items-center gap-2.5 font-semibold tracking-tight">
            <div className="h-7 w-7 rounded-lg bg-indigo-500/20 border border-indigo-400/40 flex items-center justify-center text-indigo-300">
              <Clapperboard className="h-4 w-4" />
            </div>
            <span>DemoCut</span>
            <span className="text-[10px] font-normal text-zinc-400 bg-zinc-900 border border-zinc-800 rounded-full px-2 py-0.5">
              Local Studio
            </span>
          </div>
          <div className="flex items-center gap-2 text-[11px] text-zinc-400">
            <span
              className={`h-2 w-2 rounded-full ${
                health?.status === "ok" ? "bg-emerald-400" : "bg-amber-400"
              }`}
            />
            <span className="hidden sm:inline">
              {health?.status === "ok"
                ? "Engine ready"
                : health
                  ? "Backend offline (start uvicorn :8000)"
                  : "Checking engine…"}
            </span>
          </div>
        </header>

        <main className="relative z-10 flex-1 flex items-center justify-center p-6">
          <div className="w-full max-w-2xl space-y-7">
            <div className="text-center space-y-3">
              <div className="inline-flex items-center gap-1.5 rounded-full border border-indigo-400/30 bg-indigo-500/10 px-3 py-1 text-[11px] text-indigo-200">
                <Sparkles className="h-3 w-3" />
                Local-first · Transcript cuts · Auto-zoom · Deterministic export
              </div>
              <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight">
                Turn raw screen recordings into crisp demos
              </h1>
              <p className="text-sm text-zinc-400 max-w-lg mx-auto leading-relaxed">
                Drop a recording to normalize to 30fps, transcribe word-by-word,
                strip dead air &amp; fillers, auto-zoom onto active regions, and
                frame it in a polished studio backdrop.
              </p>
            </div>

            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 backdrop-blur p-5 space-y-4 shadow-2xl shadow-black/40">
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
                  if (file) void handleFileSelect(file);
                }}
                className={`relative rounded-xl border border-dashed p-8 text-center transition ${
                  dragActive
                    ? "border-indigo-400 bg-indigo-500/10"
                    : "border-zinc-700 hover:border-indigo-400/70 hover:bg-zinc-900/80"
                }`}
              >
                <input
                  id="democut-file-input"
                  type="file"
                  accept=".mp4,.mov,.webm,.mkv,.m4v"
                  className="hidden"
                  disabled={busy}
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    event.target.value = "";
                    if (file) void handleFileSelect(file);
                  }}
                />
                <label
                  htmlFor="democut-file-input"
                  className={`block cursor-pointer ${busy ? "pointer-events-none opacity-50" : ""}`}
                >
                  <div className="mx-auto mb-3 h-11 w-11 rounded-xl bg-indigo-500/15 border border-indigo-400/30 flex items-center justify-center text-indigo-300">
                    <Upload className="h-5 w-5" />
                  </div>
                  <div className="text-sm font-medium">
                    Drop a recording here, or click to browse
                  </div>
                  <div className="text-xs text-zinc-500 mt-1">
                    MP4, MOV, WebM, MKV, M4V · 100% local processing
                  </div>
                </label>
              </div>

              <div className="flex items-center gap-3 text-[10px] uppercase tracking-wider text-zinc-600">
                <div className="h-px flex-1 bg-zinc-800" />
                or
                <div className="h-px flex-1 bg-zinc-800" />
              </div>

              <div className="flex flex-col sm:flex-row gap-2.5">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setRecordOpen(true)}
                  className="flex-1 flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-indigo-500 to-cyan-500 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-indigo-950/40 hover:from-indigo-400 hover:to-cyan-400 disabled:opacity-50 disabled:cursor-not-allowed transition"
                >
                  <Monitor className="h-4 w-4" />
                  Record Screen
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleLoadSample()}
                  className="flex-1 flex items-center justify-center gap-2 rounded-xl border border-zinc-700 bg-zinc-900 px-4 py-2.5 text-sm font-medium text-zinc-100 hover:border-indigo-400/60 hover:bg-zinc-800 disabled:opacity-50 disabled:cursor-not-allowed transition"
                >
                  <Sparkles className="h-4 w-4 text-indigo-300" />
                  Load Sample Demo
                </button>
              </div>

              <label className="flex items-start gap-2.5 rounded-lg border border-zinc-800/80 bg-zinc-950/60 px-3 py-2.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={useFireworks}
                  disabled={busy}
                  onChange={(event) => setUseFireworks(event.target.checked)}
                  className="mt-0.5 h-4 w-4 accent-indigo-500"
                />
                <span className="space-y-0.5">
                  <span className="block text-xs font-medium text-zinc-200">
                    Use Fireworks Whisper Turbo
                  </span>
                  <span className="block text-[11px] text-zinc-500">
                    Off by default — local faster-whisper runs on-device.
                  </span>
                </span>
              </label>

              {pipeline && (
                <div className="flex items-center gap-2.5 rounded-xl border border-indigo-400/30 bg-indigo-500/10 px-3.5 py-3 text-xs text-indigo-200">
                  <Loader2 className="h-4 w-4 animate-spin shrink-0" />
                  <span>{pipeline}</span>
                </div>
              )}

              {error && (
                <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-950/40 px-3.5 py-3 text-xs text-rose-200">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-400" />
                  <span className="leading-relaxed break-words">{error}</span>
                </div>
              )}
            </div>

            <p className="text-center text-[11px] text-zinc-600">
              Everything stays on your machine. Uploads are normalized,
              transcribed, analyzed, and rendered locally.
            </p>
          </div>
        </main>

        <RecordModal
          open={recordOpen}
          onClose={() => setRecordOpen(false)}
          onRecorded={handleRecorded}
        />
      </div>
    );
  }

  return (
    <div className="h-screen w-screen overflow-hidden flex flex-col bg-zinc-950 text-zinc-100">
      <TopBar
        project={project}
        editedDuration={editedDuration}
        saveState={saveState}
        canUndo={canUndo}
        canRedo={canRedo}
        onUndo={handleUndo}
        onRedo={handleRedo}
        onNewProject={handleNewProject}
        onExport={handleExport}
      />

      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[340px_minmax(0,1fr)_300px] xl:grid-cols-[380px_minmax(0,1fr)_320px] overflow-y-auto lg:overflow-hidden">
        <TranscriptEditor
          project={project}
          currentTime={currentTime}
          onSeek={seekTo}
          onUpdate={updateProject}
        />
        <PreviewStage
          project={project}
          videoRef={videoRef}
          currentTime={currentTime}
          isPlaying={isPlaying}
          onTimeUpdate={handleTimeUpdate}
          onPlayingChange={handlePlayingChange}
          onSeek={seekTo}
          onTogglePlay={togglePlay}
          onAddManualZoom={handleAddManualZoom}
        />
        <DirectorPanel
          project={project}
          onSeek={seekTo}
          onUpdate={updateProject}
        />
      </div>

      <TimelineBar
        project={project}
        currentTime={currentTime}
        selectedZoomId={selectedZoomId}
        onSeek={seekTo}
        onSelectZoom={setSelectedZoomId}
        onPreviewZoom={handlePreviewZoom}
        onCommitZoom={handleCommitZoom}
      />

      <ExportModal
        open={exportOpen}
        onClose={() => setExportOpen(false)}
        onStartExport={handleStartExport}
      />
    </div>
  );
}
