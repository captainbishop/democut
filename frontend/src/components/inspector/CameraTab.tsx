import { Eye, EyeOff, Plus, Trash2, ZoomIn } from "lucide-react";
import type { ProjectEDL } from "../../types/edl";
import { clamp, formatPrecise } from "../../lib/format";
import { GlideRow, usePresence } from "../motion/Glide";
import HoldToConfirm from "../motion/HoldToConfirm";
import IconSwap from "../motion/IconSwap";
import type { InspectorTabProps } from "./types";

const ICON_BUTTON =
  "studio-btn flex h-6 w-6 shrink-0 items-center justify-center rounded-md pointer-coarse:h-10 pointer-coarse:w-10";

/** The zoom keyframes, each with its strength and an on and off switch. */
export default function CameraTab({
  project,
  onUpdate,
  selectedZoomId,
  onSelectZoom,
  onSeek,
  onAddZoomAtPlayhead,
}: InspectorTabProps) {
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

  const rows = usePresence(project.zoomKeyframes, (kf) => kf.id);

  return (
    <section className="space-y-3">
      <button
        type="button"
        onClick={onAddZoomAtPlayhead}
        className="studio-btn flex min-h-9 w-full items-center justify-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/50 px-3 text-[11.5px] font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800 pointer-coarse:min-h-10"
      >
        <Plus className="h-3.5 w-3.5" />
        Add zoom at playhead
      </button>

      {rows.length === 0 ? (
        <div className="rounded-xl border border-dashed border-zinc-800 p-3 text-[11px] leading-relaxed text-zinc-500">
          No zoom keyframes yet. Add one at the playhead or turn on{" "}
          <span className="text-zinc-300">Click-to-Zoom</span> on the preview
          and click anywhere.
        </div>
      ) : (
        <div data-diff="zooms">
          {rows.map(({ item: kf, leaving, entering }) => {
            const selected = kf.id === selectedZoomId;
            return (
              <GlideRow key={kf.id} leaving={leaving} entering={entering}>
              <div
                className={`mb-2 space-y-2 rounded-xl border p-2.5 transition ${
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
                    className="group flex min-w-0 flex-1 items-center gap-1.5 text-left pointer-coarse:min-h-10"
                  >
                    <ZoomIn
                      className={`h-3.5 w-3.5 shrink-0 ${
                        kf.source === "manual" ? "text-cyan-300/80" : "text-zinc-400"
                      }`}
                    />
                    <span className="truncate text-[11px] font-medium tabular-nums text-zinc-200 transition group-hover:text-zinc-50">
                      {formatPrecise(kf.start)}
                      <span className="text-zinc-600"> – </span>
                      {formatPrecise(kf.end)}
                    </span>
                    <span className="shrink-0 rounded border border-zinc-800 bg-zinc-900 px-1 py-px text-[9px] font-semibold uppercase tracking-wide text-zinc-500">
                      {kf.source}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => updateKeyframe(kf.id, { enabled: !kf.enabled })}
                    title={kf.enabled ? "Disable keyframe" : "Enable keyframe"}
                    className={`${ICON_BUTTON} text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100`}
                  >
                    <IconSwap
                      shown={kf.enabled ? "on" : "off"}
                      icons={{
                        on: <Eye className="h-3.5 w-3.5" />,
                        off: <EyeOff className="h-3.5 w-3.5" />,
                      }}
                    />
                  </button>
                  <button
                    type="button"
                    onClick={() => deleteKeyframe(kf.id)}
                    title="Delete keyframe"
                    className={`${ICON_BUTTON} text-zinc-500 hover:bg-rose-500/15 hover:text-rose-300`}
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
                    aria-label="Zoom strength"
                    onChange={(event) =>
                      updateKeyframe(kf.id, { scale: Number(event.target.value) })
                    }
                    className="touch-range flex-1"
                  />
                  <span className="w-10 text-right text-[10.5px] tabular-nums text-zinc-300">
                    {kf.scale.toFixed(2)}×
                  </span>
                </div>
                <div className="text-[9.5px] tabular-nums text-zinc-500">
                  Focus {Math.round(kf.targetX * 100)}% / {Math.round(kf.targetY * 100)}%
                </div>
              </div>
              </GlideRow>
            );
          })}
          {project.zoomKeyframes.length > 1 && (
            <HoldToConfirm
              label="Remove all zooms"
              armedLabel="Press again to remove all"
              onConfirm={() => onUpdate((edl) => ({ ...edl, zoomKeyframes: [] }))}
              className="studio-btn h-7 w-full rounded-lg border border-zinc-800/80 text-[10.5px] font-medium text-zinc-400 outline-none hover:border-zinc-700 hover:text-zinc-200 focus-visible:ring-2 focus-visible:ring-zinc-300 data-[armed]:border-rose-400/50 data-[armed]:text-rose-200 pointer-coarse:h-10"
            >
              Remove all zooms
            </HoldToConfirm>
          )}
        </div>
      )}
    </section>
  );
}
