import {
  Eye,
  EyeOff,
  SlidersHorizontal,
  Trash2,
  ZoomIn,
} from "lucide-react";
import type {
  CaptionStyle,
  ProjectEDL,
  VideoStyle,
} from "../types/edl";
import { BACKDROP_GRADIENTS } from "../engine/camera";
import { clamp, formatPrecise } from "../lib/format";

interface DirectorPanelProps {
  project: ProjectEDL;
  onSeek: (t: number) => void;
  onUpdate: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
}

const BACKDROPS: Array<{
  key: VideoStyle["backdrop"];
  label: string;
}> = [
  { key: "midnight-indigo", label: "Midnight" },
  { key: "ember-slate", label: "Ember" },
  { key: "emerald-dusk", label: "Emerald" },
  { key: "clean-dark", label: "Clean" },
];

const TARGET_PRESETS = [60, 120, 180];

function ToggleSwitch({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative h-5 w-9 shrink-0 rounded-full transition-colors ${
        checked ? "bg-indigo-500" : "bg-zinc-700"
      }`}
    >
      <span
        className={`absolute top-0.5 left-0 h-4 w-4 rounded-full bg-white shadow transition-transform ${
          checked ? "translate-x-[18px]" : "translate-x-0.5"
        }`}
      />
    </button>
  );
}

export default function DirectorPanel({
  project,
  onSeek,
  onUpdate,
}: DirectorPanelProps) {
  const style = project.style;
  const captions = style.captions;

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

  return (
    <aside className="flex flex-col min-h-0 border-t lg:border-t-0 lg:border-l border-zinc-800/80 bg-zinc-950 overflow-y-auto scrollbar-thin">
      <div className="p-3.5 space-y-5">
        <div className="flex items-center gap-2">
          <SlidersHorizontal className="h-3.5 w-3.5 text-zinc-400" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
            Director
          </h2>
        </div>

        {/* Studio Framing */}
        <section className="space-y-3">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
            Studio Framing
          </h3>

          <div className="grid grid-cols-4 gap-1.5">
            {BACKDROPS.map((item) => {
              const selected = style.backdrop === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  title={item.label}
                  onClick={() => updateStyle({ backdrop: item.key })}
                  className="group flex flex-col items-center gap-1"
                >
                  <span
                    className={`h-9 w-full rounded-lg border transition ${
                      selected
                        ? "border-indigo-400 ring-2 ring-indigo-400/50"
                        : "border-zinc-700/80 group-hover:border-zinc-500"
                    }`}
                    style={{ background: BACKDROP_GRADIENTS[item.key] }}
                  />
                  <span
                    className={`text-[9px] leading-none ${
                      selected ? "text-indigo-300" : "text-zinc-500"
                    }`}
                  >
                    {item.label}
                  </span>
                </button>
              );
            })}
          </div>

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
              className="w-full accent-indigo-500 cursor-pointer"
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
              className="w-full accent-indigo-500 cursor-pointer"
            />
          </label>

          <div className="flex items-center justify-between">
            <span className="text-[11px] text-zinc-400">Drop shadow</span>
            <ToggleSwitch
              checked={style.shadow}
              onChange={(value) => updateStyle({ shadow: value })}
              label="Drop shadow"
            />
          </div>

          <div className="space-y-2 rounded-xl border border-zinc-800/80 bg-zinc-900/40 p-2.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] text-zinc-300 font-medium">
                Captions
              </span>
              <ToggleSwitch
                checked={captions.enabled}
                onChange={(value) => updateCaptions({ enabled: value })}
                label="Captions"
              />
            </div>
            <div
              className={`grid grid-cols-2 gap-1 rounded-lg bg-zinc-950/70 p-1 transition-opacity ${
                captions.enabled ? "opacity-100" : "opacity-40"
              }`}
            >
              {(["bottom", "top"] as const).map((position) => (
                <button
                  key={position}
                  type="button"
                  disabled={!captions.enabled}
                  onClick={() => updateCaptions({ position })}
                  className={`rounded-md py-1 text-[10.5px] font-medium capitalize transition ${
                    captions.position === position
                      ? "bg-indigo-500/25 text-indigo-200 border border-indigo-400/40"
                      : "text-zinc-400 border border-transparent hover:text-zinc-200"
                  }`}
                >
                  {position}
                </button>
              ))}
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
                    className={`rounded-lg border py-1.5 text-[11px] font-medium tabular-nums transition ${
                      active
                        ? "border-indigo-400/50 bg-indigo-500/20 text-indigo-200"
                        : "border-zinc-800 bg-zinc-900/50 text-zinc-400 hover:text-zinc-200 hover:border-zinc-700"
                    }`}
                  >
                    {seconds}s
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        <div className="h-px bg-zinc-800/70" />

        {/* Zoom Keyframes */}
        <section className="space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
              Zoom Keyframes
            </h3>
            <span className="text-[10px] tabular-nums text-zinc-500 rounded-full bg-zinc-900 border border-zinc-800 px-1.5 py-0.5">
              {project.zoomKeyframes.length}
            </span>
          </div>

          {project.zoomKeyframes.length === 0 ? (
            <div className="rounded-xl border border-dashed border-zinc-800 p-3 text-[11px] leading-relaxed text-zinc-500">
              No zoom keyframes yet. Turn on{" "}
              <span className="text-zinc-300">Click-to-Zoom</span> on the preview
              and click anywhere to add one.
            </div>
          ) : (
            <div className="space-y-2">
              {project.zoomKeyframes.map((kf) => (
                <div
                  key={kf.id}
                  className={`rounded-xl border border-zinc-800/90 bg-zinc-900/50 p-2.5 space-y-2 transition ${
                    kf.enabled ? "" : "opacity-50"
                  }`}
                >
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => onSeek(kf.start)}
                      title="Jump to keyframe"
                      className="flex-1 min-w-0 flex items-center gap-1.5 text-left group"
                    >
                      <ZoomIn
                        className={`h-3.5 w-3.5 shrink-0 ${
                          kf.source === "manual"
                            ? "text-cyan-300"
                            : "text-indigo-300"
                        }`}
                      />
                      <span className="text-[11px] font-medium tabular-nums text-zinc-200 group-hover:text-indigo-200 transition truncate">
                        {formatPrecise(kf.start)}
                        <span className="text-zinc-600"> – </span>
                        {formatPrecise(kf.end)}
                      </span>
                      <span
                        className={`shrink-0 rounded px-1 py-px text-[9px] font-semibold uppercase tracking-wide ${
                          kf.source === "manual"
                            ? "bg-cyan-500/15 text-cyan-300"
                            : "bg-indigo-500/15 text-indigo-300"
                        }`}
                      >
                        {kf.source}
                      </span>
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        updateKeyframe(kf.id, { enabled: !kf.enabled })
                      }
                      title={kf.enabled ? "Disable keyframe" : "Enable keyframe"}
                      className="h-6 w-6 rounded-md flex items-center justify-center text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 transition"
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
                      className="h-6 w-6 rounded-md flex items-center justify-center text-zinc-500 hover:bg-rose-500/15 hover:text-rose-300 transition"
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
                      className="flex-1 accent-indigo-500 cursor-pointer"
                    />
                    <span className="w-10 text-right text-[10.5px] tabular-nums text-zinc-300">
                      {kf.scale.toFixed(2)}×
                    </span>
                  </div>
                  <div className="text-[9.5px] text-zinc-600 tabular-nums">
                    Focus {Math.round(kf.targetX * 100)}% /{" "}
                    {Math.round(kf.targetY * 100)}%
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </aside>
  );
}
