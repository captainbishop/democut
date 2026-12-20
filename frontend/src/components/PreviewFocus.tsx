import { useEffect, useState, type RefObject } from "react";
import type { ProjectEDL } from "../types/edl";
import { evaluateCamera } from "../engine/camera";
import { useStageFocus } from "../lib/studioBus";

interface PreviewFocusProps {
  project: ProjectEDL;
  videoRef: RefObject<HTMLVideoElement>;
  bypassEdits: boolean;
}

/**
 * While a zoom is picked, rings the spot it looks at on the preview and
 * dims the rest a little. It goes again after a moment.
 */
export default function PreviewFocus({ project, videoRef, bypassEdits }: PreviewFocusProps) {
  const focus = useStageFocus();
  const point = focus?.point ?? null;
  const [at, setAt] = useState<{ x: number; y: number } | null>(null);

  useEffect(() => {
    if (!point) {
      setAt(null);
      return;
    }
    // Where the point sits in the frame depends on how far the camera is zoomed in.
    const place = () => {
      const time = videoRef.current?.currentTime ?? 0;
      const camera = bypassEdits
        ? { centerX: 0.5, centerY: 0.5, scale: 1 }
        : evaluateCamera(time, project.zoomKeyframes);
      setAt({
        x: (0.5 + (point.x - camera.centerX) * camera.scale) * 100,
        y: (0.5 + (point.y - camera.centerY) * camera.scale) * 100,
      });
    };
    place();
    const timer = window.setInterval(place, 120);
    return () => window.clearInterval(timer);
  }, [point, project.zoomKeyframes, videoRef, bypassEdits]);

  if (!at) return null;
  const inFrame = at.x >= 0 && at.x <= 100 && at.y >= 0 && at.y <= 100;

  return (
    <div aria-hidden="true" className="stage-scrim pointer-events-none absolute inset-0 z-10">
      <div
        className="absolute inset-0"
        style={{
          background: `radial-gradient(circle at ${at.x}% ${at.y}%, transparent 0, transparent 16%, rgb(0 0 0 / 0.32) 58%)`,
        }}
      />
      {inFrame && (
        <div
          className="focus-ring-in absolute h-11 w-11 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white/90 shadow-[0_0_0_1px_rgb(0_0_0_/_0.35)]"
          style={{ left: `${at.x}%`, top: `${at.y}%` }}
        />
      )}
    </div>
  );
}
