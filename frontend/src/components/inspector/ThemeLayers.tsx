import { useState, type CSSProperties } from "react";
import type { VideoStyle } from "../../types/edl";
import { backdropCss } from "../../engine/backdrops";
import { cursorLook, cursorShape } from "../../engine/pointer";
import { shadowOpacity } from "../../engine/themes";
import { requestStudio } from "../../lib/studioBus";
import CursorGlyph from "../CursorGlyph";
import { glyphViewBox } from "./CursorSection";
import { CaptionSample } from "./ThemeThumb";

interface Layer {
  id: "stage" | "window" | "captions" | "pointer";
  label: string;
  /** The inspector tab that controls this layer. */
  tab: string;
  control?: string;
}

// Back to front, as the export stacks them.
const LAYERS: Layer[] = [
  { id: "stage", label: "Backdrop", tab: "frame", control: "backdrop" },
  { id: "window", label: "Window and shadow", tab: "frame", control: "padding" },
  { id: "captions", label: "Captions", tab: "captions", control: "captions.preset" },
  { id: "pointer", label: "Cursor", tab: "cursor", control: "cursor" },
];

const LIFT = 30;

/**
 * The frame of the video pulled apart into the layers it is built from,
 * each with its name. Choosing a layer opens the tab that controls it.
 */
export default function ThemeLayers({
  style,
  exploded,
}: {
  style: VideoStyle;
  exploded: boolean;
}) {
  const [hot, setHot] = useState<Layer["id"] | null>(null);
  const look = cursorLook(style);
  const shadow = style.shadow ? shadowOpacity(style.shadowStrength) : 0;
  const inset = `${Math.min(14, (style.padding / 1080) * 100 * 1.4).toFixed(2)}%`;

  function sheet(layer: Layer, index: number): CSSProperties {
    return {
      transform: exploded ? `translateZ(${index * LIFT}px)` : "translateZ(0)",
      outlineColor:
        hot === layer.id
          ? "rgb(255 255 255 / 0.9)"
          : exploded
            ? "rgb(255 255 255 / 0.22)"
            : "transparent",
      opacity: exploded && hot !== null && hot !== layer.id ? 0.55 : 1,
    };
  }

  const jump = (layer: Layer) =>
    requestStudio("inspector-tab", { tab: layer.tab, control: layer.control });

  return (
    <div className="flex items-stretch gap-2 pt-1">
      <div className="keep-dark relative min-w-0 flex-1 [perspective:900px]">
        <div
          className="layer-stack relative aspect-video w-full"
          style={{
            containerType: "inline-size",
            transform: exploded
              ? "rotateX(54deg) rotateZ(-32deg) scale(0.74) translateY(8%)"
              : "none",
          }}
        >
          {LAYERS.map((layer, index) => (
            <button
              key={layer.id}
              type="button"
              tabIndex={exploded ? 0 : -1}
              aria-label={`${layer.label}: open its controls`}
              onClick={() => jump(layer)}
              onPointerEnter={() => setHot(layer.id)}
              onPointerLeave={() => setHot(null)}
              onFocus={() => setHot(layer.id)}
              onBlur={() => setHot(null)}
              className="layer-sheet absolute inset-0 block overflow-hidden rounded-md outline outline-1 focus-visible:outline-2"
              style={sheet(layer, index)}
            >
              {layer.id === "stage" && (
                <span className="absolute inset-0" style={{ background: backdropCss(style) }} />
              )}
              {layer.id === "window" && (
                <span
                  className="absolute flex flex-col overflow-hidden bg-[#fbfbfc]"
                  style={{
                    inset,
                    borderRadius: `${Math.min(8, style.cornerRadius / 4)}px`,
                    boxShadow:
                      shadow > 0 ? `0 6px 16px rgba(0, 0, 0, ${shadow.toFixed(3)})` : "none",
                  }}
                >
                  <span className="flex h-[9%] shrink-0 items-center gap-[2%] bg-[#eeeef1] pl-[3%]">
                    {[0, 1, 2].map((dot) => (
                      <span key={dot} className="h-[38%] w-[2.6%] rounded-full bg-[#c9c9d1]" />
                    ))}
                  </span>
                  <span className="flex min-h-0 flex-1">
                    <span className="w-[22%] shrink-0 bg-[#f1f1f4]" />
                    <span className="flex flex-1 flex-col gap-[7%] p-[6%]">
                      <span className="h-[7%] w-[70%] rounded-full bg-[#dcdce2]" />
                      <span className="h-[7%] w-[52%] rounded-full bg-[#e6e6eb]" />
                      <span className="h-[7%] w-[61%] rounded-full bg-[#e6e6eb]" />
                    </span>
                  </span>
                </span>
              )}
              {layer.id === "captions" && style.captions.enabled && (
                <span
                  className="absolute inset-0"
                  style={
                    style.captions.position === "top"
                      ? { transform: "translateY(-74%)" }
                      : undefined
                  }
                >
                  <CaptionSample style={style} />
                </span>
              )}
              {layer.id === "pointer" && (
                <svg
                  aria-hidden="true"
                  viewBox={glyphViewBox(cursorShape(look.shape).parts)}
                  className="absolute left-[56%] top-[38%] h-[30%] w-[17%]"
                  style={{ filter: "drop-shadow(0 1px 2px rgba(0,0,0,0.45))" }}
                >
                  <CursorGlyph shape={look.shape} color={look.color} outline={look.outline} />
                </svg>
              )}
            </button>
          ))}
        </div>
      </div>
      <ul className="flex w-[43%] shrink-0 flex-col-reverse justify-center gap-1">
        {LAYERS.map((layer, index) => (
          <li
            key={layer.id}
            className="layer-tag"
            style={{
              opacity: exploded ? 1 : 0,
              translate: exploded ? "0 0" : "-8px 0",
              transitionDelay: exploded ? `${80 + index * 50}ms` : "0ms",
            }}
          >
            <button
              type="button"
              tabIndex={exploded ? 0 : -1}
              onClick={() => jump(layer)}
              onPointerEnter={() => setHot(layer.id)}
              onPointerLeave={() => setHot(null)}
              onFocus={() => setHot(layer.id)}
              onBlur={() => setHot(null)}
              className={`studio-btn flex min-h-6 w-full items-center gap-1.5 rounded-md px-1.5 text-left text-[10.5px] leading-tight outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 pointer-coarse:min-h-9 ${
                hot === layer.id ? "bg-zinc-800 text-zinc-50" : "text-zinc-400"
              }`}
            >
              <span className="w-3 shrink-0 text-center font-mono text-[9px] text-zinc-500">
                {index + 1}
              </span>
              {layer.label}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
