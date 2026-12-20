import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle, X } from "lucide-react";
import type {
  ChapterMarker,
  ClickMarker,
  CommandResponse,
  ExportJobStatus,
  ExportPreset,
  ProjectEDL,
  RepoDemoJob,
  RepoDemoMode,
  WalkthroughFormat,
  ZoomKeyframe,
} from "./types/edl";
import {
  analyzeProject,
  checkHealth,
  getAuthMe,
  getRepoDemoJob,
  loadSampleProject,
  logoutUser,
  openProject,
  reanalyzeSilences,
  runDirectorCommand,
  saveEdl,
  startExport,
  startRepoDemo,
  updateUserPreferences,
  uploadRecording,
  type AuthUser,
  type HealthStatus,
} from "./api/client";
import {
  computeEditedDuration,
  computePlaybackSpans,
  findNextKeptTime,
} from "./engine/playback";
import useEdlHistory from "./hooks/useEdlHistory";
import HomeView from "./components/HomeView";
import TopBar, { type SaveState } from "./components/TopBar";
import TranscriptEditor from "./components/TranscriptEditor";
import PreviewStage from "./components/PreviewStage";
import DirectorPanel, { type DirectorTab } from "./components/DirectorPanel";
import type { SheetHeight } from "./lib/inspectorSheet";
import CommandBar from "./components/CommandBar";
import TimelineBar from "./components/TimelineBar";
import ExportModal from "./components/ExportModal";
import ShortcutsModal from "./components/ShortcutsModal";
import AuthModal from "./components/AuthModal";
import AuthGate from "./components/AuthGate";
import StudioTooltip from "./components/StudioTooltip";
import { useTheme } from "./lib/theme";
import { ApiError, errorText, isSignInError } from "./lib/errors";
import { hasAppliedEdit } from "./lib/commandReceipt";
import { formatWalkthroughLength } from "./lib/format";
import ErrorText from "./components/ErrorText";
import MobileActionBar from "./components/MobileActionBar";
import CommandPalette from "./components/motion/CommandPalette";
import { homeCommands, studioCommands } from "./components/motion/paletteCommands";
import { applyTheme, themeById } from "./engine/themes";
import { ANALYZING_SAMPLE, LOADING_SAMPLE, OPENING_PROJECT } from "./lib/pipelineStages";
import { requestStudio, showEdlDiff } from "./lib/studioBus";

// The two largest dialogs load on their own, after the page is up.
const RecordModal = lazy(() => import("./components/RecordModal"));
const VoiceoverModal = lazy(() => import("./components/VoiceoverModal"));

const REPO_JOB_POLL_MS = 1500;
const REPO_JOB_MAX_RETRIES = 5;
const REPO_JOB_STARTING = "Starting…";
const REPO_DEMO_FAILED =
  "We couldn't build a demo from that link.\nMake sure the repo is public or the site opens in a normal browser, then try again.";

/** Dropped connections and server hiccups are worth another try; a refused request is not. */
function isTransientError(err: unknown): boolean {
  return !(err instanceof ApiError) || err.status === 0 || err.status >= 500;
}

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [theme, toggleTheme] = useTheme();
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
  const [pipelineProgress, setPipelineProgress] = useState<number | null>(null);
  const [pipelineHint, setPipelineHint] = useState<string | null>(null);
  const [repoJobId, setRepoJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [useFireworks, setUseFireworks] = useState(false);
  const [useElevenLabs, setUseElevenLabs] = useState(false);
  const [elevenlabsVoiceId, setElevenlabsVoiceId] = useState("");
  const [user, setUser] = useState<AuthUser | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [authLoaded, setAuthLoaded] = useState(false);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<"login" | "register">("login");
  const [gateReason, setGateReason] = useState<string | null>(null);
  const pendingActionRef = useRef<(() => void) | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [exportOpen, setExportOpen] = useState(false);
  const [recordOpen, setRecordOpen] = useState(false);
  const [voiceoverOpen, setVoiceoverOpen] = useState(false);
  const [selectedZoomId, setSelectedZoomId] = useState<string | null>(null);
  const [bypassEdits, setBypassEdits] = useState(false);
  const [directorTab, setDirectorTab] = useState<DirectorTab>("frame");
  // On a narrow screen the inspector is a bottom sheet. Open, it covers the
  // command bar and the timeline, and the preview takes the room above it.
  const [inspectorSheet, setInspectorSheet] = useState<SheetHeight>("collapsed");
  const sheetOpen = inspectorSheet !== "collapsed";
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  // On a phone the space under the preview shows the timeline or the transcript.
  const [mobileView, setMobileView] = useState<"timeline" | "transcript">("timeline");

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const dirtyRef = useRef(false);
  const projectRef = useRef<ProjectEDL | null>(null);
  const bypassRef = useRef(false);
  const fireworksTouchedRef = useRef(false);
  const elevenlabsTouchedRef = useRef(false);
  const reanalyzeTimerRef = useRef<number | null>(null);
  const reanalyzeSeqRef = useRef(0);
  const silenceBeforeRef = useRef<ProjectEDL | null>(null);
  const playRangeEndRef = useRef<number | null>(null);
  const playRangeFrameRef = useRef<number | null>(null);
  projectRef.current = project;
  bypassRef.current = bypassEdits;

  useEffect(() => {
    return () => {
      if (reanalyzeTimerRef.current !== null) {
        window.clearTimeout(reanalyzeTimerRef.current);
      }
      if (playRangeFrameRef.current !== null) {
        window.cancelAnimationFrame(playRangeFrameRef.current);
      }
    };
  }, []);

  useEffect(() => {
    checkHealth()
      .then((result) => {
        setHealth(result);
        if (result.fireworksConfigured && !fireworksTouchedRef.current) {
          setUseFireworks(true);
        }
        if (result.elevenlabsConfigured && !elevenlabsTouchedRef.current) {
          setUseElevenLabs(true);
        }
        if (result.authRequired) {
          setAuthRequired(true);
        }
      })
      .catch(() => setHealth({ status: "offline", ffmpeg: null }));

    getAuthMe()
      .then((me) => {
        setUser(me.user);
        setAuthRequired(me.authRequired);
        if (me.user?.defaultVoiceId) {
          setElevenlabsVoiceId(me.user.defaultVoiceId);
        }
      })
      .catch(() => {})
      .finally(() => setAuthLoaded(true));
  }, []);

  // Keep checking while the engine is unreachable so the badge recovers on its own.
  useEffect(() => {
    if (health === null || health.status === "ok") return;
    const handle = window.setInterval(() => {
      checkHealth()
        .then((result) => setHealth(result))
        .catch(() => {});
    }, 8000);
    return () => window.clearInterval(handle);
  }, [health]);

  const handleToggleFireworks = useCallback((enabled: boolean) => {
    fireworksTouchedRef.current = true;
    setUseFireworks(enabled);
  }, []);

  const handleToggleElevenLabs = useCallback((enabled: boolean) => {
    elevenlabsTouchedRef.current = true;
    setUseElevenLabs(enabled);
  }, []);

  const handleChangeElevenLabsVoice = useCallback(
    (voiceId: string) => {
      setElevenlabsVoiceId(voiceId);
      if (user) {
        void updateUserPreferences({ defaultVoiceId: voiceId || null })
          .then((res) => setUser(res.user))
          .catch(() => {});
      }
    },
    [user],
  );

  const needsAccount = authLoaded && authRequired && !user;

  /**
   * Run `action` now if the visitor may, otherwise ask them to create an
   * account first and resume the action once they're signed in.
   */
  const requireAccount = useCallback(
    (reason: string, action?: () => void): boolean => {
      if (needsAccount) {
        pendingActionRef.current = action ?? null;
        setGateReason(reason);
        return false;
      }
      action?.();
      return true;
    },
    [needsAccount],
  );

  const openAuthFromGate = useCallback((mode: "login" | "register") => {
    setGateReason(null);
    setAuthModalMode(mode);
    setAuthModalOpen(true);
  }, []);

  const closeGate = useCallback(() => {
    pendingActionRef.current = null;
    setGateReason(null);
  }, []);

  const closeAuthModal = useCallback(() => {
    pendingActionRef.current = null;
    setAuthModalOpen(false);
  }, []);

  const promptSignIn = useCallback(() => {
    setUser(null);
    setAuthRequired(true);
    setError(null);
    pendingActionRef.current = null;
    setGateReason("continue");
  }, []);

  const handleAuthenticated = useCallback(
    (authedUser: AuthUser) => {
      setUser(authedUser);
      setAuthModalOpen(false);
      setGateReason(null);
      setError(null);
      if (authedUser.defaultVoiceId) {
        setElevenlabsVoiceId(authedUser.defaultVoiceId);
      }
      resetHistory(null);
      const pending = pendingActionRef.current;
      pendingActionRef.current = null;
      if (pending) window.setTimeout(pending, 0);
    },
    [resetHistory],
  );

  const handleLogout = useCallback(async () => {
    try {
      await logoutUser();
    } catch {
      // Clear local session state even if network fails.
    }
    videoRef.current?.pause();
    setUser(null);
    setElevenlabsVoiceId("");
    setExportOpen(false);
    setVoiceoverOpen(false);
    setShortcutsOpen(false);
    resetHistory(null);
  }, [resetHistory]);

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
    playRangeEndRef.current = null;
    const duration = proj.source.duration;
    let target = Math.max(0, Math.min(duration, t));
    if (!bypassRef.current) {
      const spans = computePlaybackSpans(
        duration,
        proj.cuts,
        proj.style.silenceMode ?? "cut",
        proj.style.silenceSpeed ?? 2.5,
      );
      const ranges = spans.map(
        (span) => [span.start, span.end] as [number, number],
      );
      if (ranges.length > 0) {
        const next = findNextKeptTime(target, ranges);
        target = next === null ? ranges[ranges.length - 1][1] : next;
      }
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
    if (bypassRef.current) {
      if (video.ended || video.currentTime >= proj.source.duration - 0.03) {
        seekTo(0);
      }
    } else {
      const spans = computePlaybackSpans(
        proj.source.duration,
        proj.cuts,
        proj.style.silenceMode ?? "cut",
        proj.style.silenceSpeed ?? 2.5,
      );
      const ranges = spans.map(
        (span) => [span.start, span.end] as [number, number],
      );
      if (ranges.length > 0) {
        const lastEnd = ranges[ranges.length - 1][1];
        const t = video.currentTime;
        if (t >= lastEnd - 0.03) {
          seekTo(ranges[0][0]);
        } else {
          const next = findNextKeptTime(t, ranges);
          if (next === null) seekTo(ranges[0][0]);
          else if (next > t + 0.002) seekTo(next);
        }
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
      if (exportOpen || shortcutsOpen || voiceoverOpen) return;
      event.preventDefault();
      togglePlay();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [togglePlay, exportOpen, shortcutsOpen, voiceoverOpen]);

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
      if (exportOpen || shortcutsOpen || voiceoverOpen) return;
      const isUndo = key === "z" && !event.shiftKey;
      const isRedo = (key === "z" && event.shiftKey) || key === "y";
      if (!isUndo && !isRedo) return;
      event.preventDefault();
      if (isUndo) handleUndo();
      else handleRedo();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [handleUndo, handleRedo, exportOpen, shortcutsOpen, voiceoverOpen]);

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

  const handlePreviewEdit = useCallback(
    (updater: (edl: ProjectEDL) => ProjectEDL) => {
      markDirty();
      previewEdl(updater);
    },
    [markDirty, previewEdl],
  );

  const handleCommitEdit = useCallback(
    (beforeDrag: ProjectEDL, afterDrag: ProjectEDL) => {
      markDirty();
      commitSnapshot(beforeDrag, afterDrag);
    },
    [commitSnapshot, markDirty],
  );

  const handleTimeUpdate = useCallback((t: number) => {
    setCurrentTime(t);
  }, []);

  const handlePlayingChange = useCallback((playing: boolean) => {
    if (!playing) playRangeEndRef.current = null;
    setIsPlaying(playing);
  }, []);

  /** Play from `start` and pause at `end`. Seeking or pausing calls it off. */
  const handlePlayRange = useCallback(
    (start: number, end: number) => {
      const video = videoRef.current;
      if (!video) return;
      seekTo(start);
      playRangeEndRef.current = end;
      if (playRangeFrameRef.current !== null) {
        window.cancelAnimationFrame(playRangeFrameRef.current);
      }
      const watch = () => {
        playRangeFrameRef.current = null;
        const stopAt = playRangeEndRef.current;
        if (stopAt === null) return;
        if (video.currentTime >= stopAt) {
          playRangeEndRef.current = null;
          video.pause();
          // Playback runs a frame or two past the mark before the pause lands.
          video.currentTime = stopAt;
          return;
        }
        playRangeFrameRef.current = window.requestAnimationFrame(watch);
      };
      playRangeFrameRef.current = window.requestAnimationFrame(watch);
      void video.play().catch(() => {
        playRangeEndRef.current = null;
      });
    },
    [seekTo],
  );

  const handleAddManualZoom = useCallback(
    (
      targetX: number,
      targetY: number,
      span?: { start: number; end: number },
    ) => {
      const proj = projectRef.current;
      if (!proj) return;
      const videoTime = videoRef.current?.currentTime ?? 0;
      const duration = proj.source.duration;
      const start =
        Math.round(
          Math.min(span ? span.start : videoTime, Math.max(0, duration - 0.5)) *
            1000,
        ) / 1000;
      const end =
        Math.round(
          Math.min(duration, span ? Math.max(span.end, start + 0.4) : start + 3) *
            1000,
        ) / 1000;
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
      setSelectedZoomId(id);
      setDirectorTab("camera");
    },
    [updateProject],
  );

  const handleAddZoomAtPlayhead = useCallback(() => {
    handleAddManualZoom(0.5, 0.5);
  }, [handleAddManualZoom]);

  const handleAddZoomOverRange = useCallback(
    (start: number, end: number) => {
      handleAddManualZoom(0.5, 0.5, { start, end });
    },
    [handleAddManualZoom],
  );

  const handleAddChapterAtPlayhead = useCallback(() => {
    const proj = projectRef.current;
    if (!proj) return;
    const videoTime = videoRef.current?.currentTime ?? 0;
    const time = Math.round(Math.max(0, videoTime) * 1000) / 1000;
    const used = new Set(proj.chapters.map((ch) => ch.id));
    let index = 0;
    let id = `ch_m_${index}`;
    while (used.has(id)) {
      index += 1;
      id = `ch_m_${index}`;
    }
    const chapter: ChapterMarker = {
      id,
      time,
      title: `Chapter ${proj.chapters.length + 1}`,
      durationSec: 2.4,
      enabled: true,
    };
    updateProject((edl) => ({
      ...edl,
      chapters: [...edl.chapters, chapter].sort((a, b) => a.time - b.time),
    }));
    setDirectorTab("chapters");
  }, [updateProject]);

  const handleSelectZoom = useCallback((id: string) => {
    setSelectedZoomId(id);
    setDirectorTab("camera");
  }, []);

  const handleSelectChapter = useCallback((_id: string) => {
    setDirectorTab("chapters");
  }, []);

  // The player bar's CC button and the S key flip the same switch as the panel.
  const handleToggleCaptions = useCallback(() => {
    updateProject((edl) => ({
      ...edl,
      style: {
        ...edl.style,
        captions: {
          ...edl.style.captions,
          enabled: !edl.style.captions.enabled,
        },
      },
    }));
  }, [updateProject]);

  // Studio shortcuts: B / Z / S / E / ? / ← / → (ignored while typing or in modals).
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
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
      if (exportOpen || voiceoverOpen) return;
      if (shortcutsOpen) {
        if (event.key === "?") {
          event.preventDefault();
          setShortcutsOpen(false);
        }
        return;
      }
      if (event.ctrlKey || event.metaKey || event.altKey) return;

      if (event.key === "ArrowLeft") {
        event.preventDefault();
        seekTo((videoRef.current?.currentTime ?? 0) - 5);
        return;
      }
      if (event.key === "ArrowRight") {
        event.preventDefault();
        seekTo((videoRef.current?.currentTime ?? 0) + 5);
        return;
      }

      const key = event.key.toLowerCase();
      if (key === "b") {
        event.preventDefault();
        setBypassEdits((prev) => !prev);
      } else if (key === "z") {
        event.preventDefault();
        handleAddZoomAtPlayhead();
      } else if (key === "c") {
        event.preventDefault();
        handleAddChapterAtPlayhead();
      } else if (key === "v") {
        event.preventDefault();
        setVoiceoverOpen(true);
      } else if (key === "s") {
        event.preventDefault();
        handleToggleCaptions();
      } else if (key === "e") {
        event.preventDefault();
        setExportOpen(true);
      } else if (event.key === "?") {
        event.preventDefault();
        setShortcutsOpen(true);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [
    seekTo,
    handleAddZoomAtPlayhead,
    handleAddChapterAtPlayhead,
    handleToggleCaptions,
    exportOpen,
    shortcutsOpen,
    voiceoverOpen,
  ]);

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
        setBypassEdits(false);
        setDirectorTab("frame");
        resetHistory(analyzed);
      } catch (err) {
        if (isSignInError(err)) {
          promptSignIn();
          return;
        }
        setError(errorText(err, "We couldn't process that recording.\nCheck that the file plays in a normal video player, then try again."));
      } finally {
        setPipeline(null);
      }
    },
    [promptSignIn, resetHistory, useFireworks],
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
      setPipeline(LOADING_SAMPLE);
      const loaded = await loadSampleProject();
      let edl = loaded;
      if (loaded.status !== "ready") {
        setPipeline(ANALYZING_SAMPLE);
        edl = await analyzeProject(loaded.projectId, { useFireworks });
      }
      if (edl.status === "error") {
        throw new Error(edl.errorMessage || "Analysis failed");
      }
      setCurrentTime(0);
      setIsPlaying(false);
      setSelectedZoomId(null);
      setBypassEdits(false);
      setDirectorTab("frame");
      resetHistory(edl);
    } catch (err) {
      if (isSignInError(err)) {
        promptSignIn();
        return;
      }
      setError(errorText(err, "The sample demo couldn't be loaded.\nTry again in a moment."));
    } finally {
      setPipeline(null);
    }
  }, [promptSignIn, resetHistory, useFireworks]);

  const showRepoJob = useCallback((job: RepoDemoJob) => {
    setPipeline(job.message || REPO_JOB_STARTING);
    setPipelineProgress(job.progress);
  }, []);

  const clearRepoJob = useCallback(() => {
    setRepoJobId(null);
    setPipeline(null);
    setPipelineProgress(null);
    setPipelineHint(null);
  }, []);

  const failRepoJob = useCallback(
    (err: unknown, fallback: string = REPO_DEMO_FAILED) => {
      clearRepoJob();
      if (isSignInError(err)) {
        promptSignIn();
        return;
      }
      setError(errorText(err, fallback));
    },
    [clearRepoJob, promptSignIn],
  );

  /** Close out a job that has stopped: open its project, or report why it failed. */
  const settleRepoJob = useCallback(
    async (job: RepoDemoJob, isStale: () => boolean = () => false) => {
      if (job.status === "failed" || !job.projectId) {
        clearRepoJob();
        setError(job.error || REPO_DEMO_FAILED);
        return;
      }
      showRepoJob(job);
      try {
        const edl = await openProject(job.projectId);
        if (isStale()) return;
        if (edl.status === "error") {
          throw new Error(edl.errorMessage || "Repo demo generation failed");
        }
        setCurrentTime(0);
        setIsPlaying(false);
        setSelectedZoomId(null);
        setBypassEdits(false);
        setDirectorTab("frame");
        resetHistory(edl);
        clearRepoJob();
      } catch (err) {
        if (isStale()) return;
        failRepoJob(
          err,
          "Your demo is ready, but it couldn't be opened.\nOpen it from your projects list below.",
        );
      }
    },
    [clearRepoJob, failRepoJob, resetHistory, showRepoJob],
  );

  const handleGenerateRepo = useCallback(
    async (
      repoUrl: string,
      mode: RepoDemoMode = "walkthrough",
      liveUrl?: string,
      targetDurationSec?: number,
      walkthrough?: { format: WalkthroughFormat; narration: boolean },
    ) => {
      const walkthroughLength =
        mode === "walkthrough" ? targetDurationSec : undefined;
      const look = mode === "walkthrough" ? walkthrough : undefined;
      setError(null);
      dirtyRef.current = false;
      setSaveState("saved");
      setPipeline(REPO_JOB_STARTING);
      setPipelineProgress(0);
      setPipelineHint(
        walkthroughLength !== undefined
          ? `A ${formatWalkthroughLength(walkthroughLength)} walkthrough usually takes a few minutes to scout, script and record.`
          : null,
      );
      try {
        const job = await startRepoDemo({
          repoUrl,
          mode,
          liveUrl,
          useFireworks,
          useElevenLabs,
          elevenlabsVoiceId: elevenlabsVoiceId || undefined,
          targetDurationSec: walkthroughLength,
          format: look?.format,
          narration: look?.narration,
        });
        if (job.status === "completed" || job.status === "failed") {
          await settleRepoJob(job);
          return;
        }
        showRepoJob(job);
        // The polling effect takes over once the job id is in state.
        setRepoJobId(job.jobId);
      } catch (err) {
        failRepoJob(err);
      }
    },
    [
      elevenlabsVoiceId,
      failRepoJob,
      settleRepoJob,
      showRepoJob,
      useElevenLabs,
      useFireworks,
    ],
  );

  // Follow the running job until it finishes. One timer chain per job id, torn
  // down on unmount or when the job changes.
  useEffect(() => {
    if (!repoJobId) return;
    let cancelled = false;
    let timer: number | undefined;
    let failures = 0;

    const poll = () => {
      timer = window.setTimeout(async () => {
        let job: RepoDemoJob;
        try {
          job = await getRepoDemoJob(repoJobId);
        } catch (err) {
          if (cancelled) return;
          failures += 1;
          if (isTransientError(err) && failures <= REPO_JOB_MAX_RETRIES) {
            poll();
            return;
          }
          failRepoJob(
            err,
            "We lost track of your demo while it was being built.\nCheck your projects list in a minute, or try again.",
          );
          return;
        }
        if (cancelled) return;
        failures = 0;
        if (job.status === "completed" || job.status === "failed") {
          void settleRepoJob(job, () => cancelled);
          return;
        }
        showRepoJob(job);
        poll();
      }, REPO_JOB_POLL_MS);
    };

    poll();
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [repoJobId, failRepoJob, settleRepoJob, showRepoJob]);

  const handleRunCommand = useCallback(
    async (instruction: string): Promise<CommandResponse | null> => {
      const proj = projectRef.current;
      if (!proj) return null;
      const response = await runDirectorCommand(
        proj.projectId,
        instruction,
        useFireworks,
      );
      if (hasAppliedEdit(response.actions)) {
        markDirty();
        commitEdl(response.edl);
        showEdlDiff(proj, response.edl);
      }
      return response;
    },
    [commitEdl, markDirty, useFireworks],
  );

  const handleOpenProject = useCallback(
    async (projectId: string) => {
      setError(null);
      dirtyRef.current = false;
      setSaveState("saved");
      try {
        setPipeline(OPENING_PROJECT);
        const edl = await openProject(projectId);
        if (edl.status === "error") {
          throw new Error(edl.errorMessage || "Project failed to open");
        }
        setCurrentTime(0);
        setIsPlaying(false);
        setSelectedZoomId(null);
        setBypassEdits(false);
        setDirectorTab("frame");
        resetHistory(edl);
      } catch (err) {
        if (isSignInError(err)) {
          promptSignIn();
          return;
        }
        setError(errorText(err, "That project couldn't be opened.\nGo back to the home screen and try opening it again."));
      } finally {
        setPipeline(null);
      }
    },
    [promptSignIn, resetHistory],
  );

  const handleNewProject = useCallback(() => {
    videoRef.current?.pause();
    dirtyRef.current = false;
    setSaveState("saved");
    setExportOpen(false);
    setVoiceoverOpen(false);
    setCurrentTime(0);
    setIsPlaying(false);
    setSelectedZoomId(null);
    setBypassEdits(false);
    setDirectorTab("frame");
    setShortcutsOpen(false);
    setError(null);
    resetHistory(null);
  }, [resetHistory]);

  const handleExport = useCallback(() => {
    setExportOpen(true);
  }, []);

  const handleVoiceoverPlaced = useCallback(
    (placed: ProjectEDL) => {
      setVoiceoverOpen(false);
      // The backend already persisted the remuxed project; commit it into
      // history so undo can revert the placement and autosave stays in sync.
      updateProject(() => placed);
    },
    [updateProject],
  );

  const handleStartExport = useCallback(
    async (preset: ExportPreset): Promise<ExportJobStatus> => {
      const proj = projectRef.current;
      if (!proj) throw new Error("No project loaded");
      try {
        await saveEdl(proj.projectId, proj);
        dirtyRef.current = false;
        setSaveState("saved");
      } catch (err) {
        throw new ApiError(
          "Your latest edits couldn't be saved, so the export didn't start.",
          err instanceof ApiError && err.hint
            ? err.hint
            : "Check your connection, wait for \"Saved\" in the top bar, then export again.",
        );
      }
      return startExport(proj.projectId, preset);
    },
    [],
  );

  const handleSilenceThresholdChange = useCallback(
    (silenceThreshold: number) => {
      // Capture the pre-drag EDL once so the settled reanalysis collapses into
      // a single undo step instead of committing the previewed state.
      if (silenceBeforeRef.current === null) {
        silenceBeforeRef.current = projectRef.current;
      }
      // Optimistically reflect the slider value for instant feedback.
      previewEdl((edl) => ({
        ...edl,
        style: { ...edl.style, silenceThreshold },
      }));
      if (reanalyzeTimerRef.current !== null) {
        window.clearTimeout(reanalyzeTimerRef.current);
      }
      reanalyzeTimerRef.current = window.setTimeout(async () => {
        reanalyzeTimerRef.current = null;
        const proj = projectRef.current;
        if (!proj) return;
        const seq = (reanalyzeSeqRef.current += 1);
        try {
          const updated = await reanalyzeSilences(
            proj.projectId,
            silenceThreshold,
          );
          if (seq !== reanalyzeSeqRef.current) return;
          const before = silenceBeforeRef.current ?? proj;
          silenceBeforeRef.current = null;
          markDirty();
          commitSnapshot(before, {
            ...before,
            words: updated.words,
            cuts: updated.cuts,
            style: {
              ...before.style,
              silenceThreshold: updated.style.silenceThreshold,
            },
          });
        } catch (err) {
          silenceBeforeRef.current = null;
          setError(
            errorText(err, "Pause detection couldn't update.\nMove the slider again to retry."),
          );
        }
      }, 250);
    },
    [previewEdl, markDirty, commitSnapshot],
  );

  const editedDuration = useMemo(
    () =>
      project
        ? computeEditedDuration(
            project.source.duration,
            project.cuts,
            project.style.silenceMode ?? "cut",
            project.style.silenceSpeed ?? 2.5,
          )
        : 0,
    [project],
  );

  const busy = pipeline !== null;
  const anyModalOpen =
    exportOpen || shortcutsOpen || voiceoverOpen || authModalOpen || gateReason !== null;

  const paletteCommands = useMemo(
    () =>
      project
        ? studioCommands({
            isPlaying,
            canUndo,
            canRedo,
            captionsOn: project.style.captions.enabled,
            appTheme: theme,
            currentThemeId: project.style.theme,
            aspectRatio: project.style.aspectRatio,
            onTogglePlay: togglePlay,
            onUndo: handleUndo,
            onRedo: handleRedo,
            onExport: handleExport,
            onToggleCaptions: handleToggleCaptions,
            onShowTab: (tab) => requestStudio("inspector-tab", { tab }),
            onApplyTheme: (id) => {
              const picked = themeById(id);
              if (picked) {
                updateProject((edl) => ({ ...edl, style: applyTheme(edl.style, picked) }));
              }
            },
            onSetAspectRatio: (aspectRatio) =>
              updateProject((edl) => ({ ...edl, style: { ...edl.style, aspectRatio } })),
            onAddChapter: handleAddChapterAtPlayhead,
            onAddZoom: handleAddZoomAtPlayhead,
            onVoiceover: () => setVoiceoverOpen(true),
            onHome: handleNewProject,
            onToggleAppTheme: toggleTheme,
            onShowShortcuts: () => setShortcutsOpen(true),
          })
        : homeCommands({
            appTheme: theme,
            onToggleAppTheme: toggleTheme,
            hasProjects: true,
            onOpenProjects: () => requestStudio("open-projects"),
            onLoadSample: () => requireAccount("open the sample demo", () => void handleLoadSample()),
          }),
    [
      project,
      isPlaying,
      canUndo,
      canRedo,
      theme,
      togglePlay,
      handleUndo,
      handleRedo,
      handleExport,
      handleToggleCaptions,
      updateProject,
      handleAddChapterAtPlayhead,
      handleAddZoomAtPlayhead,
      handleNewProject,
      toggleTheme,
      requireAccount,
      handleLoadSample,
    ],
  );

  if (!project) {
    return (
      <div className="h-screen w-screen overflow-hidden bg-background text-foreground">
        <HomeView
          health={health}
          user={user}
          theme={theme}
          onToggleTheme={toggleTheme}
          busy={busy}
          pipeline={pipeline}
          pipelineProgress={pipelineProgress}
          pipelineHint={pipelineHint}
          error={error}
          useFireworks={useFireworks}
          onToggleFireworks={handleToggleFireworks}
          useElevenLabs={useElevenLabs}
          onToggleElevenLabs={handleToggleElevenLabs}
          elevenlabsVoiceId={elevenlabsVoiceId}
          onChangeElevenLabsVoice={handleChangeElevenLabsVoice}
          guest={!authLoaded || needsAccount}
          requireAccount={requireAccount}
          onOpenAuth={(mode) => {
            pendingActionRef.current = null;
            setAuthModalMode(mode);
            setAuthModalOpen(true);
          }}
          onLogout={() => void handleLogout()}
          onFileSelect={(file) => void handleFileSelect(file)}
          onOpenRecorder={() => setRecordOpen(true)}
          onLoadSample={() => void handleLoadSample()}
          onGenerateRepo={(repoUrl, mode, liveUrl, targetDurationSec, walkthrough) =>
            void handleGenerateRepo(
              repoUrl,
              mode,
              liveUrl,
              targetDurationSec,
              walkthrough,
            )
          }
          onOpenProject={(projectId) => void handleOpenProject(projectId)}
          onError={setError}
        />

        <Suspense fallback={null}>
          <RecordModal
            open={recordOpen}
            onClose={() => setRecordOpen(false)}
            onRecorded={handleRecorded}
          />
        </Suspense>

        <AuthGate
          open={gateReason !== null}
          reason={gateReason ?? ""}
          onCreateAccount={() => openAuthFromGate("register")}
          onSignIn={() => openAuthFromGate("login")}
          onClose={closeGate}
        />

        <AuthModal
          open={authModalOpen}
          initialMode={authModalMode}
          onClose={closeAuthModal}
          onAuthenticated={handleAuthenticated}
        />

        <CommandPalette
          commands={paletteCommands}
          disabled={busy || recordOpen || authModalOpen || gateReason !== null}
        />

        <StudioTooltip />
      </div>
    );
  }

  return (
    <div
      data-mobile-view={mobileView}
      className={`studio-root h-screen w-screen overflow-hidden flex flex-col bg-background text-foreground max-lg:relative max-lg:h-dvh ${
        sheetOpen
          ? "max-lg:pb-[calc(50dvh+52px)]"
          : "max-lg:pb-[calc(128px+env(safe-area-inset-bottom))]"
      }`}
    >
      <TopBar
        project={project}
        user={user}
        theme={theme}
        onToggleTheme={toggleTheme}
        editedDuration={editedDuration}
        saveState={saveState}
        canUndo={canUndo}
        canRedo={canRedo}
        onUndo={handleUndo}
        onRedo={handleRedo}
        onHome={handleNewProject}
        onOpenAuth={() => {
          setAuthModalMode("login");
          setAuthModalOpen(true);
        }}
        onLogout={() => void handleLogout()}
        onShowShortcuts={() => setShortcutsOpen(true)}
        onOpenVoiceover={() => setVoiceoverOpen(true)}
        onExport={handleExport}
      />

      {error && (
        <div className="flex items-center justify-between gap-2 border-b border-rose-500/20 bg-rose-950/30 px-4 py-1.5 text-xs text-rose-200">
          <span className="flex min-w-0 items-start gap-2">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <ErrorText text={error} className="[&>span:first-child]:inline [&>span:last-child]:inline [&>span:last-child]:ml-1.5" />
          </span>
          <button
            type="button"
            aria-label="Dismiss error"
            onClick={() => setError(null)}
            className="studio-btn flex h-5 w-5 shrink-0 items-center justify-center rounded-md text-rose-300/70 hover:bg-rose-500/15 hover:text-rose-100"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      )}

      <div
        className={`studio-grid flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[260px_minmax(0,1fr)_272px] xl:grid-cols-[310px_minmax(0,1fr)_310px] overflow-y-auto lg:overflow-hidden ${
          sheetOpen ? "max-lg:[&>section]:min-h-0" : ""
        }`}
      >
        <div className={sheetOpen ? "contents max-lg:hidden" : "contents"}>
          <TranscriptEditor
            project={project}
            currentTime={currentTime}
            onSeek={seekTo}
            onUpdate={updateProject}
            shortcutsDisabled={anyModalOpen}
          />
        </div>
        <PreviewStage
          project={project}
          videoRef={videoRef}
          currentTime={currentTime}
          isPlaying={isPlaying}
          bypassEdits={bypassEdits}
          onTimeUpdate={handleTimeUpdate}
          onPlayingChange={handlePlayingChange}
          onSeek={seekTo}
          onTogglePlay={togglePlay}
          onToggleBypass={() => setBypassEdits((prev) => !prev)}
          onToggleCaptions={handleToggleCaptions}
          onAddManualZoom={handleAddManualZoom}
        />
        <DirectorPanel
          project={project}
          activeTab={directorTab}
          onTabChange={setDirectorTab}
          sheet={inspectorSheet}
          onSheetChange={setInspectorSheet}
          selectedZoomId={selectedZoomId}
          onSelectZoom={handleSelectZoom}
          onSeek={seekTo}
          onUpdate={updateProject}
          onSilenceThresholdChange={handleSilenceThresholdChange}
          onAddZoomAtPlayhead={handleAddZoomAtPlayhead}
          onAddChapterAtPlayhead={handleAddChapterAtPlayhead}
        />
      </div>

      {/* An open sheet covers these, so they leave the layout and keep their size. */}
      <div
        className={`studio-lower contents ${
          sheetOpen
            ? "max-lg:invisible max-lg:absolute max-lg:inset-x-0 max-lg:bottom-0 max-lg:block"
            : ""
        }`}
      >
        <CommandBar
          onRun={handleRunCommand}
          onUndo={handleUndo}
          useFireworks={useFireworks}
          fireworksConfigured={Boolean(health?.fireworksConfigured)}
          onToggleFireworks={handleToggleFireworks}
          shortcutsDisabled={exportOpen || shortcutsOpen || voiceoverOpen}
        />

        <TimelineBar
          project={project}
          currentTime={currentTime}
          selectedZoomId={selectedZoomId}
          shortcutsDisabled={anyModalOpen}
          onSeek={seekTo}
          onSelectZoom={handleSelectZoom}
          onSelectChapter={handleSelectChapter}
          onUpdate={updateProject}
          onPreviewEdit={handlePreviewEdit}
          onCommitEdit={handleCommitEdit}
          onPreviewZoom={handlePreviewZoom}
          onCommitZoom={handleCommitZoom}
          onAddZoomAtPlayhead={handleAddZoomAtPlayhead}
          onZoomRange={handleAddZoomOverRange}
          onPlayRange={handlePlayRange}
        />
      </div>

      <MobileActionBar
        isPlaying={isPlaying}
        onTogglePlay={togglePlay}
        canUndo={canUndo}
        canRedo={canRedo}
        onUndo={handleUndo}
        onRedo={handleRedo}
        captionsOn={project.style.captions.enabled}
        onToggleCaptions={handleToggleCaptions}
        view={mobileView}
        onView={(view) => {
          setMobileView(view);
          setInspectorSheet("collapsed");
        }}
        onCommand={() => {
          setMobileView("timeline");
          setInspectorSheet("collapsed");
          requestStudio("focus-command");
        }}
      />

      <CommandPalette
        commands={paletteCommands}
        disabled={anyModalOpen}
        onEditWithText={(text) =>
          text ? requestStudio("run-command", { text }) : requestStudio("focus-command")
        }
      />

      <ExportModal
        open={exportOpen}
        projectId={project.projectId}
        aspectRatio={project.style.aspectRatio}
        editedDuration={editedDuration}
        onClose={() => setExportOpen(false)}
        onStartExport={handleStartExport}
      />

      <ShortcutsModal
        open={shortcutsOpen}
        onClose={() => setShortcutsOpen(false)}
      />

      <Suspense fallback={null}>
        <VoiceoverModal
          open={voiceoverOpen}
          project={project}
          currentTime={currentTime}
          useFireworks={useFireworks}
          elevenlabsConfigured={Boolean(health?.elevenlabsConfigured)}
          preferredVoiceId={elevenlabsVoiceId}
          onVoiceChange={handleChangeElevenLabsVoice}
          onClose={() => setVoiceoverOpen(false)}
          onPlaced={handleVoiceoverPlaced}
        />
      </Suspense>

      <AuthGate
        open={gateReason !== null}
        reason={gateReason ?? ""}
        onCreateAccount={() => openAuthFromGate("register")}
        onSignIn={() => openAuthFromGate("login")}
        onClose={closeGate}
      />

      <AuthModal
        open={authModalOpen}
        initialMode={authModalMode}
        onClose={closeAuthModal}
        onAuthenticated={handleAuthenticated}
      />

      <StudioTooltip />
    </div>
  );
}
