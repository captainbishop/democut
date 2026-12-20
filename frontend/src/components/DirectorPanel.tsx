import { Eye, EyeOff, Plus, Trash2, ZoomIn } from "lucide-react";
import type {
  CaptionStyle,
  ChapterMarker,
  ProjectEDL,
  VideoStyle,
} from "../types/edl";
import BackdropPicker from "./BackdropPicker";
import CaptionPresetPicker from "./CaptionPresetPicker";
import { clamp, formatPrecise } from "../lib/format";
import ToggleSwitch from "./ToggleSwitch";

export type DirectorTab = "frame" | "camera" | "chapters";

interface DirectorPanelProps {
  project: ProjectEDL;
  activeTab: DirectorTab;
  onTabChange: (tab: DirectorTab) => void;
  selectedZoomId: string | null;
  onSelectZoom: (id: string) => void;
  onSeek: (t: number) => void;
  onUpdate: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
  onSilenceThresholdChange: (silenceThreshold: number) => void;
  onAddZoomAtPlayhead: () => void;
  onAddChapterAtPlayhead: () => void;
}

const ASPECT_RATIOS: Array<{
  value: VideoStyle["aspectRatio"];
  hint: string;
}> = [
  { value: "16:9", hint: "Widescreen (YouTube, docs)" },
  { value: "16:10", hint: "Laptop screen" },
  { value: "4:3", hint: "Classic" },
  { value: "1:1", hint: "Square (feeds, LinkedIn)" },
  { value: "9:16", hint: "Vertical (Reels, Shorts, TikTok)" },
];
const CAPTION_SIZES: Array<{ value: CaptionStyle["size"]; label: string }> = [
  { value: "small", label: "S" },
  { value: "medium", label: "M" },
  { value: "large", label: "L" },
];
const TARGET_PRESETS = [60, 120, 180];
const SILENCE_SPEEDS = [2, 2.5, 3];
const SILENCE_MODES: Array<{ key: VideoStyle["silenceMode"]; label: string }> = [
  { key: "cut", label: "Cut" },
  { key: "speedup", label: "Fast-Forward" },
];
const CHAPTER_DURATIONS = [1.2, 1.8, 2.4, 3.0, 4.0];

export default function DirectorPanel({
  project,
  activeTab,
  onTabChange,
  selectedZoomId,
  onSelectZoom,
  onSeek,
  onUpdate,
  onSilenceThresholdChange,
  onAddZoomAtPlayhead,
  onAddChapterAtPlayhead,
}: DirectorPanelProps) {
  const style = project.style;
  const captions = style.captions;
  const silenceMode = style.silenceMode ?? "cut";
  const silenceSpeed = style.silenceSpeed ?? 2.5;
  const silenceThreshold = style.silenceThreshold ?? 0.6;

  function updateStyle(patch: Partial<VideoStyle>) {
    onUpdate((edl) => ({ ...edl, style: { ...edl.style, ...patch } }));
  }

  function updateCaptions(patch: Partial<CaptionStyle>) {
    onUpdate((edl) => ({
      ...edl,
      style: {
        ...edl.style,
        captions: { ...edl.style.captions, ...patch },
      },
    }));
  }

  function updateKeyframe(
    id: string,
    patch: Partial<ProjectEDL["zoomKeyframes"][number]>,
  ) {
    onUpdate((edl) => ({
      ...edl,
      zoomKeyframes: edl.zoomKeyframes.map((kf) =>
        kf.id === id ? { ...kf, ...patch } : kf,
      ),
    }));
  }

  function deleteKeyframe(id: string) {
    onUpdate((edl) => ({
      ...edl,
      zoomKeyframes: edl.zoomKeyframes.filter((kf) => kf.id !== id),
    }));
  }

  function updateChapter(id: string, patch: Partial<ChapterMarker>) {
    onUpdate((edl) => ({
      ...edl,
      chapters: edl.chapters.map((ch) =>
        ch.id === id ? { ...ch, ...patch } : ch,
      ),
    }));
  }

  function deleteChapter(id: string) {
    onUpdate((edl) => ({
      ...edl,
      chapters: edl.chapters.filter((ch) => ch.id !== id),
    }));
  }

  function cycleChapterDuration(ch: ChapterMarker) {
    const idx = CHAPTER_DURATIONS.findIndex(
      (value) => Math.abs(value - ch.durationSec) < 0.05,
    );
    const next =
      CHAPTER_DURATIONS[(idx + 1) % CHAPTER_DURATIONS.length];
    updateChapter(ch.id, { durationSec: next });
  }

  return (
    <aside className="flex flex-col min-h-0 border-t lg:border-t-0 lg:border-l border-zinc-800/80 bg-zinc-950 overflow-y-auto scrollbar-thin">
      <div className="p-3.5 space-y-5">
        {/* Segmented Inspector */}
        <div className="grid grid-cols-3 gap-0.5 rounded-lg border border-zinc-800/90 bg-zinc-900/40 p-0.5">
          <button
            type="button"
            onClick={() => onTabChange("frame")}
            aria-pressed={activeTab === "frame"}
            className={`studio-btn flex items-center justify-center gap-1.5 rounded-md py-1.5 text-[11.5px] font-medium transition-colors ${
              activeTab === "frame"
                ? "bg-zinc-800 text-zinc-50"
                : "text-zinc-500 hover:text-zinc-300"
            }`}
          >
            Frame
          </button>
          <button
            type="button"
            onClick={() => onTabChange("camera")}
            aria-pressed={activeTab === "camera"}
            className={`studio-btn flex items-center justify-center gap-1.5 rounded-md py-1.5 text-[11.5px] font-medium transition-colors ${
              activeTab === "camera"
                ? "bg-zinc-800 text-zinc-50"
                : "text-zinc-500 hover:text-zinc-300"
            }`}
          >
            Camera
            <span
              className={`rounded-full px-1.5 py-px text-[10px] tabular-nums ${
                activeTab === "camera"
                  ? "bg-zinc-900 text-zinc-300"
                  : "bg-zinc-900/70 text-zinc-500"
              }`}
            >
              {project.zoomKeyframes.length}
            </span>
          </button>
          <button
            type="button"
            onClick={() => onTabChange("chapters")}
            aria-pressed={activeTab === "chapters"}
            className={`studio-btn flex items-center justify-center gap-1.5 rounded-md py-1.5 text-[11.5px] font-medium transition-colors ${
              activeTab === "chapters"
                ? "bg-zinc-800 text-zinc-50"
                : "text-zinc-500 hover:text-zinc-300"
            }`}
          >
            Chapters
            <span
              className={`rounded-full px-1.5 py-px text-[10px] tabular-nums ${
                activeTab === "chapters"
                  ? "bg-zinc-900 text-zinc-300"
                  : "bg-zinc-900/70 text-zinc-500"
              }`}
            >
              {project.chapters.length}
            </span>
          </button>
        </div>

        {activeTab === "frame" ? (
          <section className="space-y-4">
            <div className="space-y-1.5">
              <span className="text-[11px] text-zinc-400">Aspect ratio</span>
              <div className="grid grid-cols-5 gap-0.5 rounded-lg border border-zinc-800/80 bg-zinc-900/40 p-0.5">
                {ASPECT_RATIOS.map(({ value: ratio, hint }) => {
                  const active = style.aspectRatio === ratio;
                  return (
                    <button
                      key={ratio}
                      type="button"
                      title={hint}
                      onClick={() => updateStyle({ aspectRatio: ratio })}
                      aria-pressed={active}
                      className={`studio-btn rounded-md py-1.5 text-[10.5px] font-medium tabular-nums transition-colors ${
                        active
                          ? "bg-zinc-800 text-zinc-50"
                          : "text-zinc-500 hover:text-zinc-200"
                      }`}
                    >
                      {ratio}
                    </button>
                  );
                })}
              </div>
            </div>

            <BackdropPicker
              projectId={project.projectId}
              style={style}
              onChange={updateStyle}
            />

            <label className="block space-y-1.5">
              <span className="flex items-center justify-between text-[11px] text-zinc-400">
                Padding
                <span className="tabular-nums text-zinc-500">
                  {style.padding}px
                </span>
              </span>
              <input
                type="range"
                min={0}
                max={160}
                step={2}
                value={style.padding}
                onChange={(event) =>
                  updateStyle({ padding: Number(event.target.value) })
                }
                className="w-full"
              />
            </label>

            <label className="block space-y-1.5">
              <span className="flex items-center justify-between text-[11px] text-zinc-400">
                Corner radius
                <span className="tabular-nums text-zinc-500">
                  {style.cornerRadius}px
                </span>
              </span>
              <input
                type="range"
                min={0}
                max={48}
                step={1}
                value={style.cornerRadius}
                onChange={(event) =>
                  updateStyle({ cornerRadius: Number(event.target.value) })
                }
                className="w-full"
              />
            </label>

            <div className="flex items-center justify-between rounded-xl border border-zinc-800/80 bg-zinc-900/30 px-3 py-2.5">
              <span className="text-[11px] font-medium text-zinc-300">
                Drop shadow
              </span>
              <ToggleSwitch
                checked={style.shadow}
                onChange={(value) => updateStyle({ shadow: value })}
                label="Drop shadow"
              />
            </div>

            <div className="space-y-2.5 rounded-xl border border-zinc-800/80 bg-zinc-900/30 p-3">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-medium text-zinc-300">
                  Captions
                </span>
                <ToggleSwitch
                  checked={captions.enabled}
                  onChange={(value) => updateCaptions({ enabled: value })}
                  label="Captions"
                />
              </div>
              <div
                className={`transition-opacity ${
                  captions.enabled ? "opacity-100" : "opacity-40"
                }`}
              >
                <CaptionPresetPicker
                  value={captions.preset ?? "pill"}
                  disabled={!captions.enabled}
                  onChange={(preset) => updateCaptions({ preset })}
                />
              </div>
              <div
                className={`grid grid-cols-2 gap-0.5 rounded-lg bg-zinc-950/60 p-0.5 transition-opacity ${
                  captions.enabled ? "opacity-100" : "opacity-40"
                }`}
              >
                {(["bottom", "top"] as const).map((position) => (
                  <button
                    key={position}
                    type="button"
                    disabled={!captions.enabled}
                    onClick={() => updateCaptions({ position })}
                    className={`studio-btn rounded-md py-1 text-[10.5px] font-medium capitalize transition-colors ${
                      captions.position === position
                        ? "bg-zinc-800 text-zinc-100"
                        : "text-zinc-500 hover:text-zinc-200"
                    }`}
                  >
                    {position}
                  </button>
                ))}
              </div>
              <div
                className={`flex items-center justify-between gap-2 transition-opacity ${
                  captions.enabled ? "opacity-100" : "opacity-40"
                }`}
              >
                <span className="text-[10.5px] text-zinc-500">Text size</span>
                <div className="flex gap-0.5 rounded-lg bg-zinc-950/60 p-0.5">
                  {CAPTION_SIZES.map((item) => (
                    <button
                      key={item.value}
                      type="button"
                      disabled={!captions.enabled}
                      aria-pressed={(captions.size ?? "medium") === item.value}
                      aria-label={`${item.value} captions`}
                      onClick={() => updateCaptions({ size: item.value })}
                      className={`studio-btn h-6 w-7 rounded-md text-[10.5px] font-medium ${
                        (captions.size ?? "medium") === item.value
                          ? "bg-zinc-800 text-zinc-100"
                          : "text-zinc-500 hover:text-zinc-200"
                      }`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              </div>
              <div
                className={`flex items-center justify-between gap-2 transition-opacity ${
                  captions.enabled ? "opacity-100" : "opacity-40"
                }`}
              >
                <span className="text-[10.5px] text-zinc-500">Highlight spoken word</span>
                <ToggleSwitch
                  checked={captions.highlightActiveWord}
                  disabled={!captions.enabled}
                  onChange={(value) => updateCaptions({ highlightActiveWord: value })}
                  label="Highlight spoken word"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <span className="text-[11px] text-zinc-400">Target duration</span>
              <div className="grid grid-cols-3 gap-1.5">
                {TARGET_PRESETS.map((seconds) => {
                  const active = style.targetDurationSec === seconds;
                  return (
                    <button
                      key={seconds}
                      type="button"
                      onClick={() => updateStyle({ targetDurationSec: seconds })}
                      className={`studio-btn rounded-lg border py-1.5 text-[11px] font-medium tabular-nums transition-colors ${
                        active
                          ? "border-zinc-600 bg-zinc-800 text-zinc-100"
                          : "border-zinc-800/80 bg-zinc-900/30 text-zinc-500 hover:border-zinc-700 hover:text-zinc-200"
                      }`}
                    >
                      {seconds}s
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="space-y-1.5">
              <span className="text-[11px] text-zinc-400">Pauses</span>
              <div className="grid grid-cols-2 gap-0.5 rounded-lg border border-zinc-800/80 bg-zinc-900/40 p-0.5">
                {SILENCE_MODES.map((mode) => {
                  const active = silenceMode === mode.key;
                  return (
                    <button
                      key={mode.key}
                      type="button"
                      onClick={() => updateStyle({ silenceMode: mode.key })}
                      aria-pressed={active}
                      className={`studio-btn rounded-md py-1.5 text-[11px] font-medium transition-colors ${
                        active
                          ? "bg-zinc-800 text-zinc-50"
                          : "text-zinc-500 hover:text-zinc-200"
                      }`}
                    >
                      {mode.label}
                    </button>
                  );
                })}
              </div>
              {silenceMode === "speedup" ? (
                <div className="grid grid-cols-3 gap-1.5 pt-1">
                  {SILENCE_SPEEDS.map((speed) => {
                    const active = Math.abs(silenceSpeed - speed) < 0.01;
                    return (
                      <button
                        key={speed}
                        type="button"
                        onClick={() => updateStyle({ silenceSpeed: speed })}
                        aria-pressed={active}
                        className={`studio-btn rounded-lg border py-1.5 text-[11px] font-medium tabular-nums transition-colors ${
                          active
                            ? "border-amber-400/40 bg-amber-500/15 text-amber-200"
                            : "border-zinc-800/80 bg-zinc-900/30 text-zinc-500 hover:border-zinc-700 hover:text-zinc-200"
                        }`}
                      >
                        {speed}×
                      </button>
                    );
                  })}
                </div>
              ) : null}
            </div>

            <label className="block space-y-1.5">
              <span className="flex items-center justify-between text-[11px] text-zinc-400">
                Silence threshold
                <span className="tabular-nums text-zinc-500">
                  {clamp(silenceThreshold, 0.3, 1.5).toFixed(1)}s
                </span>
              </span>
              <input
                type="range"
                min={0.3}
                max={1.5}
                step={0.1}
                value={clamp(silenceThreshold, 0.3, 1.5)}
                onChange={(event) =>
                  onSilenceThresholdChange(Number(event.target.value))
                }
                className="w-full"
              />
            </label>
          </section>
        ) : activeTab === "camera" ? (
          <section className="space-y-3">
            <button
              type="button"
              onClick={onAddZoomAtPlayhead}
              className="studio-btn flex w-full items-center justify-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/50 px-3 py-2 text-[11.5px] font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800"
            >
              <Plus className="h-3.5 w-3.5" />
              Add zoom at playhead
            </button>

            {project.zoomKeyframes.length === 0 ? (
              <div className="rounded-xl border border-dashed border-zinc-800 p-3 text-[11px] leading-relaxed text-zinc-500">
                No zoom keyframes yet. Add one at the playhead or turn on{" "}
                <span className="text-zinc-300">Click-to-Zoom</span> on the
                preview and click anywhere.
              </div>
            ) : (
              <div className="space-y-2">
                {project.zoomKeyframes.map((kf) => {
                  const selected = kf.id === selectedZoomId;
                  return (
                    <div
                      key={kf.id}
                      className={`rounded-xl border p-2.5 space-y-2 transition ${
                        selected
                          ? "border-zinc-600 bg-zinc-900/80 ring-1 ring-zinc-300/60"
                          : "border-zinc-800/90 bg-zinc-900/30"
                      } ${kf.enabled ? "" : "opacity-50"}`}
                    >
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => {
                            onSeek(kf.start);
                            onSelectZoom(kf.id);
                          }}
                          title="Jump to keyframe"
                          className="flex-1 min-w-0 flex items-center gap-1.5 text-left group"
                        >
                          <ZoomIn
                            className={`h-3.5 w-3.5 shrink-0 ${
                              kf.source === "manual"
                                ? "text-cyan-300/80"
                                : "text-zinc-400"
                            }`}
                          />
                          <span className="text-[11px] font-medium tabular-nums text-zinc-200 group-hover:text-zinc-50 transition truncate">
                            {formatPrecise(kf.start)}
                            <span className="text-zinc-600"> – </span>
                            {formatPrecise(kf.end)}
                          </span>
                          <span className="shrink-0 rounded px-1 py-px text-[9px] font-semibold uppercase tracking-wide text-zinc-500 bg-zinc-900 border border-zinc-800">
                            {kf.source}
                          </span>
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            updateKeyframe(kf.id, { enabled: !kf.enabled })
                          }
                          title={
                            kf.enabled ? "Disable keyframe" : "Enable keyframe"
                          }
                          className="studio-btn h-6 w-6 rounded-md flex items-center justify-center text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                        >
                          {kf.enabled ? (
                            <Eye className="h-3.5 w-3.5" />
                          ) : (
                            <EyeOff className="h-3.5 w-3.5" />
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={() => deleteKeyframe(kf.id)}
                          title="Delete keyframe"
                          className="studio-btn h-6 w-6 rounded-md flex items-center justify-center text-zinc-500 hover:bg-rose-500/15 hover:text-rose-300"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>

                      <div className="flex items-center gap-2">
                        <input
                          type="range"
                          min={1.2}
                          max={2.4}
                          step={0.05}
                          value={clamp(kf.scale, 1.2, 2.4)}
                          onChange={(event) =>
                            updateKeyframe(kf.id, {
                              scale: Number(event.target.value),
                            })
                          }
                          className="flex-1"
                        />
                        <span className="w-10 text-right text-[10.5px] tabular-nums text-zinc-300">
                          {kf.scale.toFixed(2)}×
                        </span>
                      </div>
                      <div className="text-[9.5px] text-zinc-500 tabular-nums">
                        Focus {Math.round(kf.targetX * 100)}% /{" "}
                        {Math.round(kf.targetY * 100)}%
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        ) : (
          <section className="space-y-3">
            <button
              type="button"
              onClick={onAddChapterAtPlayhead}
              className="studio-btn flex w-full items-center justify-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/50 px-3 py-2 text-[11.5px] font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800"
            >
              <Plus className="h-3.5 w-3.5" />
              Add chapter at playhead
            </button>

            {project.chapters.length === 0 ? (
              <div className="rounded-xl border border-dashed border-zinc-800 p-3 text-[11px] leading-relaxed text-zinc-500">
                No chapters yet. Add one at the playhead or press{" "}
                <span className="text-zinc-300">C</span> to place a minimalist
                chapter title card.
              </div>
            ) : (
              <div className="space-y-2">
                {[...project.chapters]
                  .sort((a, b) => a.time - b.time)
                  .map((ch, index) => (
                    <div
                      key={ch.id}
                      className={`rounded-xl border border-zinc-800/90 bg-zinc-900/30 p-2.5 space-y-2 transition ${
                        ch.enabled ? "" : "opacity-50"
                      }`}
                    >
                      <div className="flex items-center gap-1.5">
                        <span className="w-5 shrink-0 font-mono text-[10px] font-medium tabular-nums text-indigo-300/80">
                          {String(index + 1).padStart(2, "0")}
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            onSeek(
                              Math.min(
                                ch.time + 0.25,
                                ch.time + ch.durationSec / 2,
                              ),
                            )
                          }
                          title="Jump to chapter"
                          className="shrink-0 text-[11px] font-medium tabular-nums text-zinc-200 hover:text-zinc-50 transition"
                        >
                          {formatPrecise(ch.time)}
                        </button>
                        <span className="flex-1" />
                        <button
                          type="button"
                          onClick={() => cycleChapterDuration(ch)}
                          title="Cycle chapter duration"
                          className="studio-btn shrink-0 rounded-md border border-zinc-800 bg-zinc-950/60 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                        >
                          {ch.durationSec.toFixed(1)}s
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            updateChapter(ch.id, { enabled: !ch.enabled })
                          }
                          title={
                            ch.enabled ? "Disable chapter" : "Enable chapter"
                          }
                          className="studio-btn h-6 w-6 shrink-0 rounded-md flex items-center justify-center text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                        >
                          {ch.enabled ? (
                            <Eye className="h-3.5 w-3.5" />
                          ) : (
                            <EyeOff className="h-3.5 w-3.5" />
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={() => deleteChapter(ch.id)}
                          title="Delete chapter"
                          className="studio-btn h-6 w-6 shrink-0 rounded-md flex items-center justify-center text-zinc-500 hover:bg-rose-500/15 hover:text-rose-300"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>

                      <input
                        type="text"
                        value={ch.title}
                        onChange={(event) =>
                          updateChapter(ch.id, { title: event.target.value })
                        }
                        placeholder="Chapter title"
                        aria-label={`Chapter ${index + 1} title`}
                        className="w-full rounded-md border border-zinc-800/80 bg-zinc-950/50 px-2 py-1 text-[11.5px] text-zinc-100 placeholder:text-zinc-600 outline-none transition-colors focus:border-zinc-600"
                      />
                    </div>
                  ))}
              </div>
            )}
          </section>
        )}
      </div>
    </aside>
  );
}
