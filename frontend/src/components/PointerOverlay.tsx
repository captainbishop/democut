import { useEffect, useMemo, useRef, type RefObject } from "react";
import type { ProjectEDL } from "../types/edl";
import { evaluateCamera } from "../engine/camera";
import {
  CURSOR_LOOK,
  cursorFrame,
  cursorLook,
  pointerModel,
} from "../engine/pointer";
import CursorGlyph from "./CursorGlyph";

interface PointerOverlayProps {
  project: ProjectEDL;
  videoRef: RefObject<HTMLVideoElement>;
  bypassEdits: boolean;
}

// Two clicks closer together than the effect lasts are rare. Three is spare.
const EFFECT_SLOTS = [0, 1, 2];
const NEUTRAL_CAMERA = { centerX: 0.5, centerY: 0.5, scale: 1 };

/**
 * The recorded pointer, drawn over the recording and moved with the camera.
 * It fills the recording's box, which clips it the way the export does.
 */
export default function PointerOverlay({
  project,
  videoRef,
  bypassEdits,
}: PointerOverlayProps) {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const cursorRef = useRef<SVGSVGElement | null>(null);
  const effectRefs = useRef<Array<SVGGElement | null>>([]);

  const track = project.pointer;
  const model = useMemo(
    () => (track && track.samples.length > 0 ? pointerModel(track) : null),
    [track],
  );
  const look = useMemo(() => cursorLook(project.style), [project.style]);
  const shown = model !== null && look.visible;

  // Latest values for the frame loop.
  const keyframesRef = useRef(project.zoomKeyframes);
  const bypassRef = useRef(bypassEdits);
  keyframesRef.current = project.zoomKeyframes;
  bypassRef.current = bypassEdits;

  useEffect(() => {
    const root = rootRef.current;
    if (!shown || !model || !root) return;
    const size = { w: root.clientWidth, h: root.clientHeight };
    const observer = new ResizeObserver(() => {
      size.w = root.clientWidth;
      size.h = root.clientHeight;
    });
    observer.observe(root);

    const box = CURSOR_LOOK.box;
    const shadow = CURSOR_LOOK.shadow;
    let lastHeight = -1;
    let raf = 0;
    const tick = () => {
      const video = videoRef.current;
      const cursor = cursorRef.current;
      if (video && cursor && size.w > 0 && size.h > 0) {
        const t = video.currentTime;
        const camera = bypassRef.current
          ? NEUTRAL_CAMERA
          : evaluateCamera(t, keyframesRef.current);
        const frame = cursorFrame(model, look, t, camera, size.w, size.h);

        // The size is set in pixels, not scaled, so the shape stays sharp.
        if (Math.abs(frame.height - lastHeight) > 0.02) {
          lastHeight = frame.height;
          cursor.style.width = `${box.width * frame.height}px`;
          cursor.style.height = `${box.height * frame.height}px`;
          cursor.style.filter = `drop-shadow(0 ${(
            shadow.offsetY * frame.height
          ).toFixed(2)}px ${(shadow.blur * frame.height).toFixed(2)}px rgba(0,0,0,${shadow.opacity}))`;
        }
        cursor.style.transform = `translate3d(${(
          frame.x +
          box.left * frame.height
        ).toFixed(2)}px, ${(frame.y + box.top * frame.height).toFixed(2)}px, 0)`;
        cursor.style.opacity = String(frame.opacity);

        EFFECT_SLOTS.forEach((slot) => {
          const group = effectRefs.current[slot];
          if (!group) return;
          const effect = frame.effects[slot];
          if (!effect) {
            group.style.display = "none";
            return;
          }
          const { geometry, unit } = effect;
          const guardWidth = CURSOR_LOOK.click.guardWidth;
          const [guard, fill, stroke] = Array.from(group.children);
          group.style.display = "";
          for (const circle of [guard, fill, stroke]) {
            circle.setAttribute("cx", effect.x.toFixed(2));
            circle.setAttribute("cy", effect.y.toFixed(2));
            circle.setAttribute("r", (geometry.radius * unit).toFixed(2));
          }
          guard.setAttribute(
            "stroke-width",
            ((geometry.width + 2 * guardWidth) * unit).toFixed(2),
          );
          guard.setAttribute("stroke-opacity", geometry.guard.toFixed(3));
          guard.setAttribute("fill-opacity", geometry.guardFill.toFixed(3));
          fill.setAttribute("fill-opacity", geometry.fill.toFixed(3));
          stroke.setAttribute("stroke-width", (geometry.width * unit).toFixed(2));
          stroke.setAttribute("stroke-opacity", geometry.stroke.toFixed(3));
        });
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
    };
  }, [shown, model, look, videoRef]);

  if (!shown) return null;
  const box = CURSOR_LOOK.box;
  return (
    <div
      ref={rootRef}
      aria-hidden="true"
      data-pointer-overlay
      className="pointer-events-none absolute inset-0 z-10 overflow-hidden"
    >
      <svg className="absolute inset-0 h-full w-full">
        {EFFECT_SLOTS.map((slot) => (
          <g
            key={slot}
            ref={(element) => {
              effectRefs.current[slot] = element;
            }}
            style={{ display: "none" }}
          >
            <circle fill={look.clickGuard} stroke={look.clickGuard} />
            <circle fill={look.clickColor} />
            <circle fill="none" stroke={look.clickColor} />
          </g>
        ))}
      </svg>
      <svg
        ref={cursorRef}
        data-cursor-shape={look.shape}
        viewBox={`${box.left} ${box.top} ${box.width} ${box.height}`}
        className="absolute left-0 top-0 will-change-transform"
        style={{ width: 0, height: 0, overflow: "visible" }}
      >
        <CursorGlyph shape={look.shape} color={look.color} outline={look.outline} />
      </svg>
    </div>
  );
}
