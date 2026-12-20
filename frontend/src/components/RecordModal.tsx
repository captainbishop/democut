import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type MouseEvent as ReactMouseEvent,
} from "react";
import {
  AlertCircle,
  Crosshair,
  Info,
  Loader2,
  Mic,
  MicOff,
  Monitor,
  Square,
  X,
} from "lucide-react";
import type { ClickMarker } from "../types/edl";
import { formatClock } from "../lib/format";
import ToggleSwitch from "./ToggleSwitch";
import ErrorText from "./ErrorText";

interface RecordModalProps {
  open: boolean;
  onClose: () => void;
  onRecorded: (file: File, clickMarkers: ClickMarker[]) => void;
}

interface Ripple {
  id: number;
  x: number;
  y: number;
}

const MIME_CANDIDATES = [
  "video/webm;codecs=vp9,opus",
  "video/webm;codecs=vp8,opus",
  "video/webm",
];

const DEFAULT_MARKER_SCALE = 1.75;
const DEFAULT_MARKER_HOLD_SEC = 2.4;

function isScreenCaptureSupported(): boolean {
  return (
    typeof MediaRecorder !== "undefined" &&
    typeof navigator !== "undefined" &&
    typeof navigator.mediaDevices?.getDisplayMedia === "function"
  );
}

function pickMimeType(): string | null {
  if (typeof MediaRecorder === "undefined") return null;
  for (const type of MIME_CANDIDATES) {
    if (MediaRecorder.isTypeSupported(type)) return type;
  }
  return null;
}

export default function RecordModal({
  open,
  onClose,
  onRecorded,
}: RecordModalProps) {
  const [micEnabled, setMicEnabled] = useState(true);
  const [starting, setStarting] = useState(false);
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [markerCount, setMarkerCount] = useState(0);
  const [ripples, setRipples] = useState<Ripple[]>([]);
  const [error, setError] = useState<string | null>(null);

  const previewRef = useRef<HTMLVideoElement | null>(null);
  const levelBarRef = useRef<HTMLDivElement | null>(null);
  const displayStreamRef = useRef<MediaStream | null>(null);
  const micStreamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const markersRef = useRef<ClickMarker[]>([]);
  const startTimeRef = useRef(0);
  const rippleIdRef = useRef(0);
  const openRef = useRef(open);
  openRef.current = open;

  const teardownMedia = useCallback(() => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      recorder.ondataavailable = null;
      recorder.onstop = null;
      recorder.stop();
    }
    recorderRef.current = null;
    displayStreamRef.current?.getTracks().forEach((track) => track.stop());
    displayStreamRef.current = null;
    micStreamRef.current?.getTracks().forEach((track) => track.stop());
    micStreamRef.current = null;
    if (audioCtxRef.current) {
      void audioCtxRef.current.close().catch(() => {});
    }
    audioCtxRef.current = null;
    analyserRef.current = null;
  }, []);

  const finishRecording = useCallback(() => {
    const chunks = chunksRef.current;
    const mimeType = recorderRef.current?.mimeType || "video/webm";
    const markers = markersRef.current.map((marker) => ({ ...marker }));
    chunksRef.current = [];
    markersRef.current = [];
    teardownMedia();
    setRecording(false);
    setElapsed(0);
    if (chunks.length === 0) {
      setError(
        "Nothing was recorded.\nRecord for at least a couple of seconds before you stop.",
      );
      return;
    }
    const blob = new Blob(chunks, { type: mimeType });
    const file = new File([blob], `recording-${Date.now()}.webm`, {
      type: mimeType,
    });
    onRecorded(file, markers);
  }, [onRecorded, teardownMedia]);

  const stopRecording = useCallback(() => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      // onstop -> finishRecording delivers the file to the studio.
      recorder.stop();
    } else {
      teardownMedia();
      onClose();
    }
  }, [onClose, teardownMedia]);

  // Free all media when the modal closes or unmounts.
  useEffect(() => {
    if (!open) {
      teardownMedia();
      setStarting(false);
      setRecording(false);
      setRipples([]);
    } else {
      setError(null);
      setRipples([]);
    }
  }, [open, teardownMedia]);

  useEffect(() => () => teardownMedia(), [teardownMedia]);

  // Attach the captured display stream to the muted live preview.
  useEffect(() => {
    if (!recording) return;
    const video = previewRef.current;
    const stream = displayStreamRef.current;
    if (!video || !stream) return;
    video.srcObject = stream;
    void video.play().catch(() => {});
  }, [recording]);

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

  const requestClose = useCallback(() => {
    if (recording) {
      // Deliver what was captured instead of silently discarding it.
      stopRecording();
    } else {
      onClose();
    }
  }, [onClose, recording, stopRecording]);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") requestClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, requestClose]);

  const startRecording = useCallback(async () => {
    if (starting) return;
    if (!isScreenCaptureSupported()) {
      setError(
        "Screen recording isn't available in this browser.\nOpen DemoCut in Chrome or Edge on a computer, or upload a recording instead.",
      );
      return;
    }
    const mimeType = pickMimeType();
    if (!mimeType) {
      setError(
        "This browser can't record video.\nOpen DemoCut in Chrome or Edge, or upload a recording instead.",
      );
      return;
    }
    setError(null);
    setStarting(true);

    let display: MediaStream;
    try {
      display = await navigator.mediaDevices.getDisplayMedia({
        video: { frameRate: 30 },
        audio: true,
      });
    } catch (err) {
      setStarting(false);
      const denied =
        err instanceof DOMException &&
        (err.name === "NotAllowedError" || err.name === "AbortError");
      setError(
        denied
          ? "Screen sharing was canceled.\nClick Start again and pick a screen, window or tab to share."
          : "Screen capture couldn't start.\nClose other apps that are sharing your screen, then try again.",
      );
      return;
    }

    if (!openRef.current) {
      display.getTracks().forEach((track) => track.stop());
      setStarting(false);
      return;
    }

    let mic: MediaStream | null = null;
    if (micEnabled) {
      try {
        mic = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch {
        // Microphone is optional — continue with system audio only.
      }
    }

    if (!openRef.current) {
      display.getTracks().forEach((track) => track.stop());
      mic?.getTracks().forEach((track) => track.stop());
      setStarting(false);
      return;
    }

    let recordStream: MediaStream = display;
    let audioCtx: AudioContext | null = null;
    let analyser: AnalyserNode | null = null;
    const systemAudio = display.getAudioTracks();
    if (mic || systemAudio.length > 0) {
      try {
        audioCtx = new AudioContext();
        const destination = audioCtx.createMediaStreamDestination();
        if (systemAudio.length > 0) {
          audioCtx
            .createMediaStreamSource(new MediaStream(systemAudio))
            .connect(destination);
        }
        if (mic) {
          const micSource = audioCtx.createMediaStreamSource(mic);
          analyser = audioCtx.createAnalyser();
          analyser.fftSize = 512;
          micSource.connect(analyser);
          analyser.connect(destination);
        }
        recordStream = new MediaStream([
          ...display.getVideoTracks(),
          ...destination.stream.getAudioTracks(),
        ]);
      } catch {
        // Fall back to the raw display stream if audio mixing fails.
        void audioCtx?.close().catch(() => {});
        audioCtx = null;
        analyser = null;
      }
    }

    displayStreamRef.current = display;
    micStreamRef.current = mic;
    audioCtxRef.current = audioCtx;
    analyserRef.current = analyser;
    chunksRef.current = [];
    markersRef.current = [];
    setMarkerCount(0);
    setElapsed(0);

    display.getVideoTracks()[0]?.addEventListener("ended", () => {
      stopRecording();
    });

    try {
      const recorder = new MediaRecorder(recordStream, { mimeType });
      recorder.ondataavailable = (event: BlobEvent) => {
        if (event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onstop = () => finishRecording();
      recorder.start(1000);
      recorderRef.current = recorder;
    } catch {
      teardownMedia();
      setStarting(false);
      setError(
        "Recording couldn't start in this browser.\nTry Chrome or Edge, or upload a recording instead.",
      );
      return;
    }

    startTimeRef.current = Date.now();
    setStarting(false);
    setRecording(true);
  }, [finishRecording, micEnabled, starting, stopRecording, teardownMedia]);

  const handlePreviewClick = useCallback(
    (event: ReactMouseEvent<HTMLDivElement>) => {
      if (!recording) return;
      const rect = event.currentTarget.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const x = Math.min(
        1,
        Math.max(0, (event.clientX - rect.left) / rect.width),
      );
      const y = Math.min(
        1,
        Math.max(0, (event.clientY - rect.top) / rect.height),
      );
      const t = Math.max(0, (Date.now() - startTimeRef.current) / 1000);
      markersRef.current.push({
        t: Math.round(t * 100) / 100,
        x: Math.round(x * 10000) / 10000,
        y: Math.round(y * 10000) / 10000,
        scale: DEFAULT_MARKER_SCALE,
        holdSec: DEFAULT_MARKER_HOLD_SEC,
      });
      setMarkerCount(markersRef.current.length);
      const ripple: Ripple = { id: rippleIdRef.current, x, y };
      rippleIdRef.current += 1;
      setRipples((current) => [...current, ripple]);
      window.setTimeout(() => {
        setRipples((current) => current.filter((item) => item.id !== ripple.id));
      }, 650);
    },
    [recording],
  );

  if (!open) return null;

  const supported = isScreenCaptureSupported();

  return (
    <div
      className="modal-backdrop fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) requestClose();
      }}
    >
      <style>{`
        @keyframes democut-ripple {
          0% { transform: translate(-50%, -50%) scale(0.3); opacity: 0.95; }
          100% { transform: translate(-50%, -50%) scale(1.7); opacity: 0; }
        }
      `}</style>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Record Screen"
        className="modal-sheet studio-card w-full max-w-2xl overflow-y-auto rounded-2xl"
      >
        <div className="flex items-center justify-between border-b border-zinc-800/80 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-zinc-800 bg-zinc-900 text-zinc-300">
              <Monitor className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold tracking-tight text-zinc-100">
                Record Screen
              </h2>
              <p className="mt-0.5 text-[11px] text-zinc-500">
                Capture your screen &amp; mic — click the preview to pin zoom
                markers
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={requestClose}
            className="studio-btn flex h-7 w-7 items-center justify-center rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-zinc-50"
            title={recording ? "Stop recording" : "Close"}
            aria-label={recording ? "Stop recording" : "Close"}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-4 p-5">
          {!recording ? (
            <div className="space-y-4">
              <div className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-900/60 px-4 py-3">
                <div className="flex items-center gap-3">
                  <div
                    className={`flex h-9 w-9 items-center justify-center rounded-lg border ${
                      micEnabled
                        ? "border-zinc-700 bg-zinc-800 text-zinc-100"
                        : "border-zinc-800 bg-zinc-900 text-zinc-500"
                    }`}
                  >
                    {micEnabled ? (
                      <Mic className="h-4 w-4" />
                    ) : (
                      <MicOff className="h-4 w-4" />
                    )}
                  </div>
                  <div>
                    <div className="text-xs font-medium text-zinc-200">
                      Microphone
                    </div>
                    <div className="text-[11px] text-zinc-500">
                      {micEnabled
                        ? "Mixed with system audio"
                        : "Off — capture system audio only"}
                    </div>
                  </div>
                </div>
                <ToggleSwitch
                  checked={micEnabled}
                  onChange={setMicEnabled}
                  label="Microphone"
                  title={micEnabled ? "Turn microphone off" : "Turn microphone on"}
                />
              </div>

              <div className="flex items-start gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/50 px-3.5 py-2.5 text-xs text-zinc-300">
                <Crosshair className="mt-0.5 h-4 w-4 shrink-0 text-zinc-400" />
                <span className="leading-relaxed">
                  Click anywhere on the preview while recording to pin an exact
                  zoom marker.
                </span>
              </div>

              {!supported && (
                <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-950/40 px-3.5 py-3 text-xs text-rose-200">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <span className="leading-relaxed">
                    Screen recording needs a Chromium-based browser (Chrome or
                    Edge) with MediaRecorder support.
                  </span>
                </div>
              )}

              <button
                type="button"
                disabled={!supported || starting}
                onClick={() => void startRecording()}
                className="studio-btn flex w-full items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-3 text-sm font-semibold text-zinc-950 hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {starting ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <span className="h-2.5 w-2.5 rounded-full bg-red-500" />
                )}
                {starting ? "Waiting for screen share…" : "Start Recording"}
              </button>
            </div>
          ) : (
            <div className="space-y-4">
              <div
                onClick={handlePreviewClick}
                className="keep-dark relative aspect-video w-full cursor-crosshair overflow-hidden rounded-xl border border-zinc-800 bg-black select-none"
                title="Click to pin a zoom marker"
              >
                <video
                  ref={previewRef}
                  muted
                  autoPlay
                  playsInline
                  className="h-full w-full object-contain"
                />
                {ripples.map((ripple) => (
                  <span
                    key={ripple.id}
                    className="pointer-events-none absolute h-12 w-12 rounded-full border-2 border-cyan-300 bg-cyan-400/20"
                    style={{
                      left: `${ripple.x * 100}%`,
                      top: `${ripple.y * 100}%`,
                      animation: "democut-ripple 650ms ease-out forwards",
                    }}
                  />
                ))}

                <div className="pointer-events-none absolute left-3 top-3 flex items-center gap-2 rounded-full border border-rose-500/40 bg-black/70 px-2.5 py-1 text-[11px] font-semibold tracking-wide text-rose-200 backdrop-blur">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-rose-500" />
                  REC
                </div>
                <div className="pointer-events-none absolute right-3 top-3 rounded-full border border-zinc-700 bg-black/70 px-2.5 py-1 font-mono text-[11px] tabular-nums text-zinc-100 backdrop-blur">
                  {formatClock(elapsed)}
                </div>
                <div className="pointer-events-none absolute bottom-3 left-3 flex items-center gap-1.5 rounded-full border border-cyan-400/30 bg-black/70 px-2.5 py-1 text-[11px] text-cyan-200 backdrop-blur">
                  <Crosshair className="h-3 w-3" />
                  {markerCount} zoom {markerCount === 1 ? "pin" : "pins"}
                </div>
                <div className="pointer-events-none absolute bottom-3 right-3 flex items-center gap-1.5 rounded-full border border-zinc-700 bg-black/70 px-2.5 py-1 text-[10px] text-zinc-400 backdrop-blur">
                  <Info className="h-3 w-3" />
                  Click preview to pin zoom
                </div>
              </div>

              <div className="flex items-center gap-3 rounded-xl border border-zinc-800 bg-zinc-900/60 px-4 py-2.5">
                <Mic className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-zinc-800">
                  <div
                    ref={levelBarRef}
                    className="h-full w-0 rounded-full bg-emerald-500 transition-[width] duration-75"
                  />
                </div>
                <span className="w-12 shrink-0 text-right text-[10px] uppercase tracking-wider text-zinc-500">
                  {micEnabled ? "Mic" : "Muted"}
                </span>
              </div>

              <button
                type="button"
                onClick={stopRecording}
                className="studio-btn flex w-full items-center justify-center gap-2 rounded-xl border border-rose-400/40 bg-rose-500/15 px-4 py-2.5 text-sm font-semibold text-rose-100 hover:border-rose-400/70 hover:bg-rose-500/25"
              >
                <Square className="h-4 w-4 fill-current" />
                Stop &amp; Open in Studio
              </button>
            </div>
          )}

          {error && (
            <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-950/40 px-3.5 py-3 text-xs text-rose-200">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
              <ErrorText text={error} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
