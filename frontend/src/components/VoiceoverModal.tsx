import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Check,
  ChevronDown,
  Loader2,
  Mic,
  RotateCcw,
  Sparkles,
  Square,
  Trash2,
  Upload,
  UserPlus,
  Wand2,
  X,
} from "lucide-react";
import type { ProjectEDL, VoiceoverMode } from "../types/edl";
import {
  cloneElevenLabsVoice,
  deleteElevenLabsVoice,
  generateElevenLabsVoiceover,
  listElevenLabsVoices,
  uploadRecordedVoiceover,
  type VoicesResponse,
} from "../api/client";
import { formatPrecise } from "../lib/format";
import ToggleSwitch from "./ToggleSwitch";

interface VoiceoverModalProps {
  open: boolean;
  project: ProjectEDL;
  currentTime: number;
  useFireworks: boolean;
  elevenlabsConfigured: boolean;
  onClose: () => void;
  onPlaced: (edl: ProjectEDL) => void;
}

type SourceTab = "record" | "elevenlabs";
type Placement = "auto" | "replace" | "at";
type AtTarget = string | "playhead";

interface RecordedTake {
  file: File;
  url: string;
  seconds: number;
}

interface TeleprompterBeat {
  id: string;
  index: number;
  title: string;
  startTime: number;
  endTime: number;
  script: string;
  isChapter: boolean;
}

const AUDIO_MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/webm"];

const SCRIPT_PREFILL_CHAR_LIMIT = 15000;

function isMicRecordingSupported(): boolean {
  return (
    typeof MediaRecorder !== "undefined" &&
    typeof navigator !== "undefined" &&
    typeof navigator.mediaDevices?.getUserMedia === "function"
  );
}

function pickAudioMimeType(): string | null {
  if (typeof MediaRecorder === "undefined") return null;
  for (const type of AUDIO_MIME_CANDIDATES) {
    if (MediaRecorder.isTypeSupported(type)) return type;
  }
  return null;
}

/** Padded mm:ss timer formatting (00:00) for live recording clocks. */
function formatTimer(seconds: number): string {
  const safe = Math.max(0, Number.isFinite(seconds) ? seconds : 0);
  const minutes = Math.floor(safe / 60);
  const secs = Math.floor(safe % 60);
  return `${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function padBeatIndex(index: number): string {
  return String(index).padStart(2, "0");
}

export default function VoiceoverModal({
  open,
  project,
  currentTime,
  useFireworks,
  elevenlabsConfigured,
  onClose,
  onPlaced,
}: VoiceoverModalProps) {
  const [tab, setTab] = useState<SourceTab>("record");
  const [placement, setPlacement] = useState<Placement>("replace");
  const [atTarget, setAtTarget] = useState<AtTarget>("playhead");
  const [recorderError, setRecorderError] = useState<string | null>(null);
  const [ttsError, setTtsError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [recorded, setRecorded] = useState<RecordedTake | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [turbo, setTurbo] = useState(useFireworks);
  const [apiKey, setApiKey] = useState("");
  const [voices, setVoices] = useState<VoicesResponse | null>(null);
  const [voicesLoading, setVoicesLoading] = useState(false);
  const [voiceId, setVoiceId] = useState("");
  const [script, setScript] = useState("");
  const [cloneOpen, setCloneOpen] = useState(false);
  const [cloneName, setCloneName] = useState("My DemoCut Voice");
  const [cloneSample, setCloneSample] = useState<RecordedTake | null>(null);
  const [cloning, setCloning] = useState(false);
  const [deletingVoice, setDeletingVoice] = useState(false);
  const [cloneError, setCloneError] = useState<string | null>(null);
  const [cloneSuccess, setCloneSuccess] = useState<string | null>(null);

  const levelBarRef = useRef<HTMLDivElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const startTimeRef = useRef(0);
  const takeUrlRef = useRef<string | null>(null);
  const cloneSampleUrlRef = useRef<string | null>(null);
  const recordingTargetRef = useRef<"take" | "clone">("take");
  const cloneFileInputRef = useRef<HTMLInputElement | null>(null);
  const openRef = useRef(open);
  const submittingRef = useRef(false);
  const fetchedKeyRef = useRef<string | null>(null);
  openRef.current = open;
  submittingRef.current = submitting;

  /**
   * Readable beat cards derived from enabled chapters plus the non-cut
   * transcript words inside each chapter span (or a single full-take beat
   * when the project has no chapters yet).
   */
  const beats = useMemo<TeleprompterBeat[]>(() => {
    const duration = project.source.duration;
    const chapters = project.chapters
      .filter((chapter) => chapter.enabled)
      .sort((a, b) => a.time - b.time);
    const anchors =
      chapters.length > 0
        ? chapters.map((chapter) => ({
            id: chapter.id,
            title: chapter.title,
            time: chapter.time,
            isChapter: true,
          }))
        : [
            {
              id: "full",
              title: "Full take",
              time: 0,
              isChapter: false,
            },
          ];
    const kept = project.words.filter((word) => !word.cut);
    return anchors.map((anchor, index) => {
      const startTime = anchor.time;
      const endTime =
        index + 1 < anchors.length ? anchors[index + 1].time : duration;
      const script = kept
        .filter(
          (word) =>
            word.start >= startTime - 1e-6 && word.start < endTime - 1e-6,
        )
        .map((word) => word.text)
        .join(" ")
        .replace(/\s+/g, " ")
        .trim();
      return {
        id: anchor.id,
        index: index + 1,
        title: anchor.title,
        startTime,
        endTime,
        script,
        isChapter: anchor.isChapter,
      };
    });
  }, [project]);

  const beatsRef = useRef(beats);
  beatsRef.current = beats;

  const hasTranscript = project.words.length > 0;
  const micSupported = isMicRecordingSupported();

  /** Placement options shared by both tabs. */
  const placementOpts = useMemo<{
    mode: VoiceoverMode;
    startTime?: number;
    endTime?: number;
  }>(() => {
    if (placement === "auto") return { mode: "auto" as const };
    if (placement === "replace") return { mode: "replace" as const };
    if (atTarget === "playhead") {
      return { mode: "at" as const, startTime: Math.max(0, currentTime) };
    }
    const beat = beats.find((item) => item.id === atTarget);
    if (!beat) return { mode: "at" as const, startTime: 0 };
    return {
      mode: "at" as const,
      startTime: beat.startTime,
      endTime: beat.endTime,
    };
  }, [placement, atTarget, beats, currentTime]);

  const teardownMedia = useCallback(() => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      recorder.ondataavailable = null;
      recorder.onstop = null;
      recorder.stop();
    }
    recorderRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (audioCtxRef.current) {
      void audioCtxRef.current.close().catch(() => {});
    }
    audioCtxRef.current = null;
    analyserRef.current = null;
  }, []);

  const discardTake = useCallback(() => {
    if (takeUrlRef.current) {
      URL.revokeObjectURL(takeUrlRef.current);
      takeUrlRef.current = null;
    }
    setRecorded(null);
  }, []);

  const discardCloneSample = useCallback(() => {
    if (cloneSampleUrlRef.current) {
      URL.revokeObjectURL(cloneSampleUrlRef.current);
      cloneSampleUrlRef.current = null;
    }
    setCloneSample(null);
  }, []);

  const loadVoices = useCallback(async (key?: string, preferVoiceId?: string) => {
    setVoicesLoading(true);
    try {
      const response = await listElevenLabsVoices(key);
      setVoices(response);
      setVoiceId((prev) => {
        if (preferVoiceId && response.voices.some((voice) => voice.id === preferVoiceId)) {
          return preferVoiceId;
        }
        if (response.voices.some((voice) => voice.id === prev)) {
          return prev;
        }
        return (
          response.voices.find((voice) => voice.category === "cloned")?.id ??
          response.voices.find((voice) => voice.id === response.defaultVoiceId)?.id ??
          response.voices[0]?.id ??
          ""
        );
      });
    } catch (err) {
      setTtsError(
        err instanceof Error ? err.message : "Failed to load ElevenLabs voices",
      );
    } finally {
      setVoicesLoading(false);
    }
  }, []);

  // Reset the studio each time the modal opens; free all media when it closes.
  useEffect(() => {
    if (!open) {
      teardownMedia();
      discardTake();
      discardCloneSample();
      setStarting(false);
      setRecording(false);
      setElapsed(0);
      setSubmitting(false);
      setCloning(false);
      setDeletingVoice(false);
      setCloneOpen(false);
      return;
    }
    setTab("record");
    setPlacement(
      beatsRef.current.filter((beat) => beat.isChapter).length >= 2
        ? "auto"
        : "replace",
    );
    setAtTarget("playhead");
    setRecorderError(null);
    setTtsError(null);
    setCloneError(null);
    setCloneSuccess(null);
    setCloneOpen(false);
    setCloneName("My DemoCut Voice");
    setElapsed(0);
    setStarting(false);
    setRecording(false);
    setSubmitting(false);
    setCloning(false);
    setDeletingVoice(false);
    discardTake();
    discardCloneSample();
    setTurbo(useFireworks);
    setApiKey("");
    setVoices(null);
    setVoiceId("");
    fetchedKeyRef.current = null;
    setScript(
      beatsRef.current
        .map((beat) => beat.script)
        .filter((text) => text.length > 0)
        .join("\n\n")
        .slice(0, SCRIPT_PREFILL_CHAR_LIMIT),
    );
    void loadVoices();
  }, [open, discardTake, discardCloneSample, loadVoices, teardownMedia, useFireworks]);

  // Free media and the audition object URLs on unmount.
  useEffect(
    () => () => {
      teardownMedia();
      if (takeUrlRef.current) URL.revokeObjectURL(takeUrlRef.current);
      if (cloneSampleUrlRef.current) URL.revokeObjectURL(cloneSampleUrlRef.current);
    },
    [teardownMedia],
  );

  // Live elapsed timer while recording.
  useEffect(() => {
    if (!recording) return;
    const handle = window.setInterval(() => {
      setElapsed((Date.now() - startTimeRef.current) / 1000);
    }, 200);
    return () => window.clearInterval(handle);
  }, [recording]);

  // Live Web Audio mic level meter while recording.
  useEffect(() => {
    if (!recording) return;
    const analyser = analyserRef.current;
    const bar = levelBarRef.current;
    if (!analyser || !bar) return;
    const data = new Uint8Array(analyser.fftSize);
    let frame = 0;
    const tick = () => {
      analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i += 1) {
        const value = (data[i] - 128) / 128;
        sum += value * value;
      }
      const rms = Math.sqrt(sum / data.length);
      bar.style.width = `${Math.min(100, rms * 280)}%`;
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [recording]);

  // Re-fetch the voice catalog when a session API key is typed (debounced).
  useEffect(() => {
    const key = apiKey.trim();
    if (!open || !key || key === fetchedKeyRef.current) return;
    const handle = window.setTimeout(() => {
      fetchedKeyRef.current = key;
      void loadVoices(key);
    }, 600);
    return () => window.clearTimeout(handle);
  }, [apiKey, open, loadVoices]);

  const startRecording = useCallback(
    async (target: "take" | "clone" = "take") => {
      if (starting || recording || submitting || cloning) return;
      const setErr = target === "clone" ? setCloneError : setRecorderError;
      if (!micSupported) {
        setErr(
          "Microphone recording is not supported in this browser. Try Chrome or Edge.",
        );
        return;
      }
      const mimeType = pickAudioMimeType();
      if (!mimeType) {
        setErr("This browser cannot record WebM audio (MediaRecorder).");
        return;
      }
      recordingTargetRef.current = target;
      setErr(null);
      if (target === "clone") setCloneSuccess(null);
      setStarting(true);

      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch (err) {
        setStarting(false);
        const denied =
          err instanceof DOMException &&
          (err.name === "NotAllowedError" || err.name === "AbortError");
        setErr(
          denied
            ? "Microphone access was denied. Allow mic access in the browser, then try again."
            : "Could not access the microphone. Please try again.",
        );
        return;
      }

      if (!openRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        setStarting(false);
        return;
      }

      let audioCtx: AudioContext | null = null;
      let analyser: AnalyserNode | null = null;
      try {
        audioCtx = new AudioContext();
        void audioCtx.resume().catch(() => {});
        const source = audioCtx.createMediaStreamSource(stream);
        analyser = audioCtx.createAnalyser();
        analyser.fftSize = 512;
        source.connect(analyser);
      } catch {
        // The level meter is optional — keep recording without it.
        void audioCtx?.close().catch(() => {});
        audioCtx = null;
        analyser = null;
      }

      if (target === "clone") {
        discardCloneSample();
      } else {
        discardTake();
      }
      streamRef.current = stream;
      audioCtxRef.current = audioCtx;
      analyserRef.current = analyser;
      chunksRef.current = [];

      try {
        const recorder = new MediaRecorder(stream, { mimeType });
        recorder.ondataavailable = (event: BlobEvent) => {
          if (event.data.size > 0) chunksRef.current.push(event.data);
        };
        recorder.onstop = () => {
          const chunks = chunksRef.current;
          const type = recorderRef.current?.mimeType || mimeType;
          const seconds = (Date.now() - startTimeRef.current) / 1000;
          const dest = recordingTargetRef.current;
          chunksRef.current = [];
          teardownMedia();
          setRecording(false);
          setElapsed(0);
          if (chunks.length === 0) {
            (dest === "clone" ? setCloneError : setRecorderError)(
              "No audio was captured. Please try again.",
            );
            return;
          }
          const blob = new Blob(chunks, { type });
          const url = URL.createObjectURL(blob);
          if (dest === "clone") {
            cloneSampleUrlRef.current = url;
            setCloneSample({
              file: new File([blob], "voice_sample.webm", { type }),
              url,
              seconds,
            });
          } else {
            takeUrlRef.current = url;
            setRecorded({
              file: new File([blob], "voiceover.webm", { type }),
              url,
              seconds,
            });
          }
        };
        recorder.start(500);
        recorderRef.current = recorder;
      } catch {
        teardownMedia();
        setStarting(false);
        setErr("Failed to start the audio recorder in this browser.");
        return;
      }

      startTimeRef.current = Date.now();
      setStarting(false);
      setRecording(true);
    },
    [
      cloning,
      discardCloneSample,
      discardTake,
      micSupported,
      recording,
      starting,
      submitting,
      teardownMedia,
    ],
  );

  const stopRecording = useCallback(() => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      recorder.stop(); // onstop builds the audition take.
    } else {
      teardownMedia();
      setRecording(false);
    }
  }, [teardownMedia]);

  const requestClose = useCallback(() => {
    if (submittingRef.current || cloning) return;
    if (recording) {
      // Stop the take so nothing is silently discarded; the modal stays open.
      stopRecording();
      return;
    }
    onClose();
  }, [cloning, onClose, recording, stopRecording]);

  // Escape closes (blocked while submitting or mid-take).
  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") requestClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, requestClose]);

  const handlePlaceRecording = useCallback(async () => {
    const take = recorded;
    if (!take || submitting) return;
    setSubmitting(true);
    setRecorderError(null);
    try {
      const edl = await uploadRecordedVoiceover(project.projectId, take.file, {
        ...placementOpts,
        useFireworks: turbo,
      });
      onPlaced(edl);
    } catch (err) {
      setRecorderError(
        err instanceof Error ? err.message : "Failed to place voiceover",
      );
      setSubmitting(false);
    }
  }, [onPlaced, placementOpts, project.projectId, recorded, submitting, turbo]);

  const sessionKey = apiKey.trim();
  const elevenLabsConnected = elevenlabsConfigured || sessionKey.length > 0;

  const handleGenerate = useCallback(async () => {
    const text = script.trim();
    if (!text || submitting || !elevenLabsConnected) return;
    setSubmitting(true);
    setTtsError(null);
    try {
      const edl = await generateElevenLabsVoiceover(
        project.projectId,
        {
          script: text,
          ...(voiceId ? { voiceId } : {}),
          ...placementOpts,
          useFireworks: turbo,
        },
        sessionKey || undefined,
      );
      onPlaced(edl);
    } catch (err) {
      setTtsError(
        err instanceof Error ? err.message : "Failed to generate voiceover",
      );
      setSubmitting(false);
    }
  }, [
    elevenLabsConnected,
    onPlaced,
    placementOpts,
    project.projectId,
    script,
    sessionKey,
    submitting,
    turbo,
    voiceId,
  ]);

  const handleCloneFilePicked = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (!file) return;
      setCloneError(null);
      setCloneSuccess(null);
      discardCloneSample();
      const url = URL.createObjectURL(file);
      cloneSampleUrlRef.current = url;
      setCloneSample({ file, url, seconds: 0 });
    },
    [discardCloneSample],
  );

  const handleCloneVoice = useCallback(async () => {
    const sample = cloneSample;
    const name = cloneName.trim();
    if (!sample || !name || cloning || submitting || !elevenLabsConnected) return;
    setCloning(true);
    setCloneError(null);
    setCloneSuccess(null);
    try {
      const { voice } = await cloneElevenLabsVoice(
        sample.file,
        { name, description: "Cloned in DemoCut Voiceover Studio" },
        sessionKey || undefined,
      );
      await loadVoices(sessionKey || undefined, voice.id);
      setVoiceId(voice.id);
      discardCloneSample();
      setCloneOpen(false);
      setCloneSuccess(`Cloned "${voice.name}" — selected and ready to narrate.`);
    } catch (err) {
      setCloneError(
        err instanceof Error ? err.message : "Failed to clone voice",
      );
    } finally {
      setCloning(false);
    }
  }, [
    cloneName,
    cloneSample,
    cloning,
    discardCloneSample,
    elevenLabsConnected,
    loadVoices,
    sessionKey,
    submitting,
  ]);

  const handleDeleteSelectedVoice = useCallback(async () => {
    const selected = (voices?.voices ?? []).find((v) => v.id === voiceId);
    if (!selected || selected.category !== "cloned" || deletingVoice || submitting) {
      return;
    }
    setDeletingVoice(true);
    setTtsError(null);
    setCloneSuccess(null);
    try {
      await deleteElevenLabsVoice(selected.id, sessionKey || undefined);
      await loadVoices(sessionKey || undefined);
    } catch (err) {
      setTtsError(
        err instanceof Error ? err.message : "Failed to delete cloned voice",
      );
    } finally {
      setDeletingVoice(false);
    }
  }, [deletingVoice, loadVoices, sessionKey, submitting, voiceId, voices]);

  if (!open) return null;

  const chapterBeats = beats.filter((beat) => beat.isChapter);
  const tabsDisabled = recording || submitting || cloning;
  const selectedVoice = (voices?.voices ?? []).find((v) => v.id === voiceId);
  const selectedIsCloned = selectedVoice?.category === "cloned";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) requestClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Voiceover Studio"
        className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-[#0c0c0f] shadow-2xl shadow-black/70"
      >
        <div className="flex items-center justify-between border-b border-zinc-800/80 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-zinc-800 bg-zinc-900 text-zinc-300">
              <Mic className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold tracking-tight text-zinc-100">
                Voiceover Studio
              </h2>
              <p className="mt-0.5 text-[11px] text-zinc-500">
                Record human narration or generate AI audio — placed smartly on
                your timeline
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={requestClose}
            disabled={submitting}
            className="studio-btn flex h-7 w-7 items-center justify-center rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-35 disabled:hover:bg-transparent disabled:hover:text-zinc-400"
            title={submitting ? "Placing voiceover…" : "Close"}
            aria-label={submitting ? "Placing voiceover" : "Close"}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="scrollbar-thin space-y-4 overflow-y-auto p-5">
          {/* Source tabs */}
          <div
            role="group"
            aria-label="Voiceover source"
            className="flex items-center gap-0.5 rounded-xl border border-zinc-800 bg-zinc-900 p-0.5"
          >
            {(
              [
                { value: "record", label: "Record Voice" },
                { value: "elevenlabs", label: "ElevenLabs AI" },
              ] as const
            ).map(({ value, label }) => {
              const active = tab === value;
              return (
                <button
                  key={value}
                  type="button"
                  disabled={tabsDisabled}
                  aria-pressed={active}
                  onClick={() => setTab(value)}
                  className={`studio-btn flex-1 rounded-lg px-3 py-2 text-[12.5px] font-medium transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${
                    active
                      ? "bg-zinc-100 text-zinc-950"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {label}
                  {value === "record" && !active && (
                    <span className="ml-1.5 text-[10px] font-normal text-zinc-600">
                      100% local
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {/* Shared placement selector */}
          <div className="space-y-2">
            <div className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">
              Placement
            </div>
            <div
              role="group"
              aria-label="Voiceover placement"
              className="flex items-center gap-0.5 rounded-xl border border-zinc-800 bg-zinc-900 p-0.5"
            >
              {(
                [
                  { value: "auto", label: "Auto-Place" },
                  { value: "replace", label: "Replace Full" },
                  { value: "at", label: "At Chapter / Playhead" },
                ] as const
              ).map(({ value, label }) => {
                const active = placement === value;
                return (
                  <button
                    key={value}
                    type="button"
                    disabled={submitting}
                    aria-pressed={active}
                    onClick={() => setPlacement(value)}
                    className={`studio-btn flex-1 rounded-lg px-2.5 py-1.5 text-[12px] whitespace-nowrap transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${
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
            {placement === "auto" && (
              <p className="text-[11px] leading-relaxed text-zinc-500">
                Splits your take on natural pauses and aligns spoken beats onto
                chapters. Falls back to replacing from the first beat when
                there aren&apos;t enough chapters.
              </p>
            )}
            {placement === "replace" && (
              <p className="text-[11px] leading-relaxed text-zinc-500">
                Replaces the full audio track from 0:00 — original audio is
                discarded.
              </p>
            )}
            {placement === "at" && (
              <div className="space-y-1.5">
                <p className="text-[11px] leading-relaxed text-zinc-500">
                  Places the take at a chapter (auto-setting its start &amp;
                  end) or exactly at the playhead, ducking the original audio.
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {chapterBeats.map((beat) => {
                    const selected = atTarget === beat.id;
                    return (
                      <button
                        key={beat.id}
                        type="button"
                        disabled={submitting}
                        aria-pressed={selected}
                        onClick={() => setAtTarget(beat.id)}
                        className={`studio-btn rounded-lg border px-2.5 py-1.5 text-[11px] tabular-nums transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${
                          selected
                            ? "border-zinc-600 bg-zinc-900/80 text-zinc-100 ring-1 ring-zinc-400/30"
                            : "border-zinc-800 bg-zinc-900/40 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                        }`}
                      >
                        {padBeatIndex(beat.index)} {beat.title} ·{" "}
                        {formatPrecise(beat.startTime)}
                      </button>
                    );
                  })}
                  <button
                    type="button"
                    disabled={submitting}
                    aria-pressed={atTarget === "playhead"}
                    onClick={() => setAtTarget("playhead")}
                    className={`studio-btn rounded-lg border px-2.5 py-1.5 text-[11px] tabular-nums transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${
                      atTarget === "playhead"
                        ? "border-zinc-600 bg-zinc-900/80 text-zinc-100 ring-1 ring-zinc-400/30"
                        : "border-zinc-800 bg-zinc-900/40 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                    }`}
                  >
                    Current Playhead · {formatPrecise(currentTime)}
                  </button>
                </div>
              </div>
            )}
          </div>

          {tab === "record" ? (
            <div className="space-y-4">
              {/* Script / beat teleprompter */}
              <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/50">
                <div className="flex items-center justify-between border-b border-zinc-800/70 px-3.5 py-2">
                  <span className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">
                    Script teleprompter
                  </span>
                  <span className="text-[10px] text-zinc-600">
                    {hasTranscript
                      ? `${beats.length} ${beats.length === 1 ? "beat" : "beats"} · read naturally while recording`
                      : "No transcript yet"}
                  </span>
                </div>
                {hasTranscript ? (
                  <div className="scrollbar-thin max-h-44 divide-y divide-zinc-900 overflow-y-auto">
                    {beats.map((beat) => {
                      const clickable =
                        placement === "at" && beat.isChapter && !submitting;
                      const selected =
                        placement === "at" && atTarget === beat.id;
                      const card = (
                        <>
                          <div className="flex items-baseline gap-2">
                            <span className="font-mono text-[10px] tabular-nums text-zinc-600">
                              {padBeatIndex(beat.index)}
                            </span>
                            <span className="text-xs font-medium text-zinc-200">
                              {beat.title}
                            </span>
                            <span className="text-[10px] tabular-nums text-zinc-500">
                              {formatPrecise(beat.startTime)}
                            </span>
                            {selected && (
                              <span className="rounded-full border border-zinc-600 bg-zinc-800 px-1.5 py-0.5 text-[9px] font-medium uppercase tracking-wide text-zinc-300">
                                Target
                              </span>
                            )}
                          </div>
                          <p
                            className={`mt-1 text-[12px] leading-relaxed ${
                              selected ? "text-zinc-200" : "text-zinc-400"
                            }`}
                          >
                            {beat.script || (
                              <span className="text-zinc-600 italic">
                                No kept speech in this beat
                              </span>
                            )}
                          </p>
                        </>
                      );
                      if (!clickable) {
                        return (
                          <div key={beat.id} className="px-3.5 py-2.5">
                            {card}
                          </div>
                        );
                      }
                      return (
                        <button
                          key={beat.id}
                          type="button"
                          aria-pressed={selected}
                          onClick={() => setAtTarget(beat.id)}
                          title="Use this beat as the placement slot"
                          className={`studio-btn block w-full px-3.5 py-2.5 text-left transition-colors duration-150 ${
                            selected
                              ? "bg-zinc-800/60 ring-1 ring-inset ring-zinc-400/30"
                              : "hover:bg-zinc-900/70"
                          }`}
                        >
                          {card}
                        </button>
                      );
                    })}
                  </div>
                ) : (
                  <div className="px-3.5 py-3 text-[11px] leading-relaxed text-zinc-500">
                    This project has no transcript yet — analyze the recording
                    first, or simply read your script from notes while
                    recording.
                  </div>
                )}
              </div>

              {!micSupported && (
                <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-950/40 px-3.5 py-3 text-xs text-rose-200">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <span className="leading-relaxed">
                    Microphone recording needs a Chromium-based browser (Chrome
                    or Edge) with MediaRecorder support.
                  </span>
                </div>
              )}

              {recording && recordingTargetRef.current === "take" ? (
                <div className="space-y-3">
                  <div className="flex items-center gap-3 rounded-xl border border-zinc-800 bg-zinc-900/60 px-4 py-2.5">
                    <span className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-rose-300">
                      <span className="h-2 w-2 animate-pulse rounded-full bg-rose-500" />
                      REC
                    </span>
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-zinc-800">
                      <div
                        ref={levelBarRef}
                        className="h-full w-0 rounded-full bg-emerald-500 transition-[width] duration-75"
                      />
                    </div>
                    <span className="w-12 shrink-0 text-right font-mono text-[11px] tabular-nums text-zinc-100">
                      {formatTimer(elapsed)}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={stopRecording}
                    className="studio-btn flex w-full items-center justify-center gap-2 rounded-xl border border-rose-400/40 bg-rose-500/15 px-4 py-2.5 text-sm font-semibold text-rose-100 hover:border-rose-400/70 hover:bg-rose-500/25"
                  >
                    <Square className="h-4 w-4 fill-current" />
                    Stop Recording
                  </button>
                </div>
              ) : recorded ? (
                <div className="space-y-3">
                  <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-900/50 px-3.5 py-3">
                    <div className="flex items-center justify-between text-[11px] text-zinc-500">
                      <span className="font-medium text-zinc-300">
                        Audition your take
                      </span>
                      <span className="tabular-nums">
                        {formatTimer(recorded.seconds)} recorded
                      </span>
                    </div>
                    <audio controls src={recorded.url} className="w-full" />
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => {
                        discardTake();
                        void startRecording("take");
                      }}
                      className="studio-btn flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-zinc-800 bg-zinc-900 px-4 py-2.5 text-xs font-medium text-zinc-300 hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Re-record
                    </button>
                      <button
                        type="button"
                        disabled={submitting || cloning}
                        onClick={() => {
                          if (!recorded) return;
                          setCloneError(null);
                          setCloneSuccess(null);
                          discardCloneSample();
                          const url = URL.createObjectURL(recorded.file);
                          cloneSampleUrlRef.current = url;
                          setCloneSample({
                            file: recorded.file,
                            url,
                            seconds: recorded.seconds,
                          });
                          setTab("elevenlabs");
                          setCloneOpen(true);
                        }}
                        title="Use this recorded take as a sample for ElevenLabs Instant Voice Cloning"
                        className="studio-btn flex items-center justify-center gap-1.5 rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-3 py-2.5 text-xs font-medium text-indigo-200 hover:border-indigo-400/50 hover:bg-indigo-500/20 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <UserPlus className="h-3.5 w-3.5" />
                        Clone Voice
                      </button>
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={() => void handlePlaceRecording()}
                        className="studio-btn flex flex-[2] items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-sm font-semibold text-zinc-950 hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
                      >
                      {submitting ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <Wand2 className="h-4 w-4" />
                      )}
                      {submitting ? "Placing voiceover…" : "Place Voiceover on Timeline"}
                    </button>
                  </div>
                </div>
              ) : (
                  <button
                    type="button"
                    disabled={!micSupported || starting || submitting || cloning}
                    onClick={() => void startRecording("take")}
                    className="studio-btn flex w-full items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-3 text-sm font-semibold text-zinc-950 hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
                  >
                  {starting ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <span className="h-2.5 w-2.5 rounded-full bg-red-500" />
                  )}
                  {starting ? "Waiting for microphone…" : "Start Recording"}
                </button>
              )}

              {recorderError && (
                <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-950/40 px-3.5 py-3 text-xs text-rose-200">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <span className="leading-relaxed break-words">
                    {recorderError}
                  </span>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-4">
              {/* Connection badge + optional in-memory session key */}
              <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-900/50 px-3.5 py-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">
                    ElevenLabs connection
                  </span>
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                      elevenLabsConnected
                        ? "border-emerald-400/20 bg-emerald-500/10 text-emerald-300"
                        : "border-zinc-800 bg-zinc-900/60 text-zinc-400"
                    }`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        elevenLabsConnected ? "bg-emerald-400" : "bg-amber-400"
                      }`}
                    />
                    {elevenlabsConfigured
                      ? "Connected via .env"
                      : sessionKey
                        ? "Session key"
                        : "Not connected"}
                  </span>
                </div>
                {!elevenlabsConfigured && (
                  <div className="space-y-1.5">
                    <input
                      type="password"
                      value={apiKey}
                      disabled={submitting}
                      onChange={(event) => setApiKey(event.target.value)}
                      placeholder="ElevenLabs API key (optional)…"
                      aria-label="ElevenLabs API key"
                      autoComplete="off"
                      spellCheck={false}
                      className="w-full rounded-lg border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-[13px] text-zinc-100 outline-none transition-colors placeholder:text-zinc-600 focus:border-zinc-600 disabled:opacity-50"
                    />
                    <p className="text-[10.5px] leading-relaxed text-zinc-500">
                      Kept in memory only — never written to disk or
                      localStorage. Without a key, a curated voice lineup is
                      shown but synthesis needs one.
                    </p>
                  </div>
                )}
              </div>

              {/* Voice picker + Instant Voice Cloning */}
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">
                    Voice
                  </span>
                  <div className="flex items-center gap-2">
                    {voicesLoading && (
                      <span className="flex items-center gap-1.5 text-[10px] text-zinc-500">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        Loading voices…
                      </span>
                    )}
                    {selectedIsCloned && (
                      <button
                        type="button"
                        disabled={submitting || cloning || deletingVoice}
                        onClick={() => void handleDeleteSelectedVoice()}
                        title="Delete this cloned voice from ElevenLabs"
                        className="studio-btn inline-flex items-center gap-1 rounded-md border border-zinc-800 bg-zinc-900/70 px-2 py-1 text-[10.5px] font-medium text-zinc-400 hover:border-rose-500/40 hover:text-rose-300 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {deletingVoice ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <Trash2 className="h-3 w-3" />
                        )}
                        Delete clone
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={submitting || cloning || !elevenLabsConnected}
                      onClick={() => {
                        setCloneError(null);
                        setCloneSuccess(null);
                        setCloneOpen((prev) => !prev);
                      }}
                      className={`studio-btn inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[10.5px] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
                        cloneOpen
                          ? "border-indigo-400/40 bg-indigo-500/15 text-indigo-200"
                          : "border-zinc-700/80 bg-zinc-900 text-zinc-200 hover:border-zinc-600 hover:bg-zinc-800"
                      }`}
                    >
                      <UserPlus className="h-3 w-3" />
                      {cloneOpen ? "Hide Voice Cloner" : "Clone My Voice"}
                    </button>
                  </div>
                </div>
                <div className="relative">
                  <select
                    value={voiceId}
                    disabled={submitting || voicesLoading || cloning}
                    onChange={(event) => setVoiceId(event.target.value)}
                    aria-label="ElevenLabs voice"
                    className="w-full appearance-none rounded-xl border border-zinc-800 bg-zinc-950/60 px-3.5 py-2.5 pr-9 text-[13px] text-zinc-100 outline-none transition-colors focus:border-zinc-600 disabled:opacity-50"
                  >
                    {(voices?.voices ?? []).map((voice) => (
                      <option key={voice.id} value={voice.id}>
                        {voice.category === "cloned" ? "★ [Cloned] " : ""}
                        {voice.name} · {voice.description}
                      </option>
                    ))}
                    {voiceId === "" && (
                      <option value="">Default voice</option>
                    )}
                  </select>
                  <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-500" />
                </div>

                {cloneSuccess && (
                  <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-950/35 px-3 py-2 text-[11.5px] text-emerald-200">
                    <Check className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                    <span>{cloneSuccess}</span>
                  </div>
                )}

                {cloneOpen && (
                  <div className="space-y-3 rounded-xl border border-indigo-500/25 bg-indigo-950/15 p-3.5">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-xs font-medium text-zinc-100">
                          Instant Voice Clone
                        </div>
                        <p className="mt-0.5 text-[11px] leading-relaxed text-zinc-400">
                          Record 10–30 seconds of clean speech (or upload an
                          audio clip) so ElevenLabs can narrate any script in
                          your voice.
                        </p>
                      </div>
                    </div>

                    <div className="rounded-lg border border-zinc-800/80 bg-zinc-950/60 px-3 py-2 text-[11px] leading-relaxed text-zinc-400">
                      <span className="font-medium text-zinc-300">
                        Sample prompt:{" "}
                      </span>
                      &ldquo;Hi, I&apos;m building fast, clear product demos
                      with DemoCut. Every cut, zoom, and chapter stays synced so
                      viewers can follow along effortlessly.&rdquo;
                    </div>

                    <div className="space-y-1">
                      <label className="text-[10px] font-medium uppercase tracking-[0.12em] text-zinc-500">
                        Voice name
                      </label>
                      <input
                        type="text"
                        value={cloneName}
                        maxLength={80}
                        disabled={cloning || recording}
                        onChange={(event) => setCloneName(event.target.value)}
                        placeholder="e.g. Founder Voice"
                        aria-label="Cloned voice name"
                        className="w-full rounded-lg border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-[12.5px] text-zinc-100 outline-none placeholder:text-zinc-600 focus:border-zinc-600 disabled:opacity-50"
                      />
                    </div>

                    <input
                      ref={cloneFileInputRef}
                      type="file"
                      accept=".wav,.mp3,.webm,.m4a,.ogg,audio/*"
                      onChange={handleCloneFilePicked}
                      className="hidden"
                    />

                    {recording && recordingTargetRef.current === "clone" ? (
                      <div className="space-y-2">
                        <div className="flex items-center gap-3 rounded-lg border border-zinc-800 bg-zinc-900/70 px-3.5 py-2">
                          <span className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-rose-300">
                            <span className="h-2 w-2 animate-pulse rounded-full bg-rose-500" />
                            SAMPLE
                          </span>
                          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-zinc-800">
                            <div
                              ref={levelBarRef}
                              className="h-full w-0 rounded-full bg-emerald-500 transition-[width] duration-75"
                            />
                          </div>
                          <span className="w-12 shrink-0 text-right font-mono text-[11px] tabular-nums text-zinc-100">
                            {formatTimer(elapsed)}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={stopRecording}
                          className="studio-btn flex w-full items-center justify-center gap-2 rounded-lg border border-rose-400/40 bg-rose-500/15 px-3 py-2 text-xs font-semibold text-rose-100 hover:bg-rose-500/25"
                        >
                          <Square className="h-3.5 w-3.5 fill-current" />
                          Stop Sample Recording
                        </button>
                      </div>
                    ) : cloneSample ? (
                      <div className="space-y-2.5">
                        <div className="space-y-1.5 rounded-lg border border-zinc-800 bg-zinc-900/60 px-3 py-2.5">
                          <div className="flex items-center justify-between text-[11px] text-zinc-400">
                            <span className="truncate font-medium text-zinc-200">
                              {cloneSample.file.name}
                            </span>
                            {cloneSample.seconds > 0 && (
                              <span className="shrink-0 tabular-nums text-zinc-500">
                                {formatTimer(cloneSample.seconds)}
                              </span>
                            )}
                          </div>
                          <audio
                            controls
                            src={cloneSample.url}
                            className="h-8 w-full"
                          />
                        </div>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={cloning}
                            onClick={() => discardCloneSample()}
                            className="studio-btn flex items-center justify-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                            Clear
                          </button>
                          <button
                            type="button"
                            disabled={cloning || !cloneName.trim()}
                            onClick={() => void handleCloneVoice()}
                            className="studio-btn flex flex-1 items-center justify-center gap-2 rounded-lg bg-indigo-500 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-400 disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            {cloning ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <UserPlus className="h-3.5 w-3.5" />
                            )}
                            {cloning
                              ? "Cloning voice…"
                              : "Create Cloned Voice"}
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          disabled={!micSupported || starting || cloning}
                          onClick={() => void startRecording("clone")}
                          className="studio-btn flex flex-1 items-center justify-center gap-2 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-100 hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {starting ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <span className="h-2 w-2 rounded-full bg-rose-500" />
                          )}
                          Record Voice Sample
                        </button>
                        <button
                          type="button"
                          disabled={cloning || starting}
                          onClick={() => cloneFileInputRef.current?.click()}
                          className="studio-btn flex items-center justify-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs font-medium text-zinc-300 hover:border-zinc-700 hover:text-zinc-100 disabled:opacity-50"
                        >
                          <Upload className="h-3.5 w-3.5" />
                          Upload Audio
                        </button>
                      </div>
                    )}

                    {cloneError && (
                      <div className="flex items-start gap-2 rounded-lg border border-rose-500/30 bg-rose-950/40 px-3 py-2 text-[11.5px] text-rose-200">
                        <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-400" />
                        <span className="leading-relaxed break-words">
                          {cloneError}
                        </span>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Script */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">
                    Script
                  </span>
                  <span className="text-[10px] tabular-nums text-zinc-600">
                    {script.length.toLocaleString()} chars
                  </span>
                </div>
                <textarea
                  value={script}
                  disabled={submitting}
                  onChange={(event) => setScript(event.target.value)}
                  rows={6}
                  placeholder="What should the AI voice say? Prefilled from your kept transcript beats…"
                  aria-label="Voiceover script"
                  className="scrollbar-thin w-full resize-none rounded-xl border border-zinc-800 bg-zinc-950/60 px-3.5 py-2.5 text-[13px] leading-relaxed text-zinc-100 outline-none transition-colors placeholder:text-zinc-600 focus:border-zinc-600 disabled:opacity-50"
                />
              </div>

              {/* Transcription engine */}
              <div className="flex items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/60 px-4 py-3">
                <div>
                  <div className="text-xs font-medium text-zinc-200">
                    Fireworks Turbo transcription
                  </div>
                  <div className="text-[11px] text-zinc-500">
                    Rebuild the transcript from the new audio in the cloud;
                    off uses the on-device model
                  </div>
                </div>
                <ToggleSwitch
                  checked={turbo}
                  onChange={setTurbo}
                  label="Fireworks Turbo transcription"
                  disabled={submitting}
                />
              </div>

              <button
                type="button"
                disabled={submitting || !script.trim() || !elevenLabsConnected}
                onClick={() => void handleGenerate()}
                className="studio-btn flex w-full items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-3 text-sm font-semibold text-zinc-950 hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
              >
                {submitting ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Sparkles className="h-4 w-4" />
                )}
                {submitting
                  ? "Generating & placing…"
                  : "Generate & Place Voiceover"}
              </button>

              {!elevenlabsConfigured && !sessionKey && (
                <p className="text-center text-[10.5px] leading-relaxed text-zinc-600">
                  Add a session key above or set{" "}
                  <code className="rounded border border-zinc-800 bg-zinc-900 px-1 py-0.5 text-[10px] text-zinc-400">
                    ELEVENLABS_API_KEY
                  </code>{" "}
                  in the backend .env to enable cloud TTS.
                </p>
              )}

              {ttsError && (
                <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-950/40 px-3.5 py-3 text-xs text-rose-200">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <span className="leading-relaxed break-words">{ttsError}</span>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
