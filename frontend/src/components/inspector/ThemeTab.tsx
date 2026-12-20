import { useEffect, useRef, useState } from "react";
import { Layers, RotateCcw } from "lucide-react";
import type { CaptionFont, VideoStyle } from "../../types/edl";
import { captionFontStack, useCaptionFontFaces } from "../../engine/captionFonts";
import { CAPTION_FONTS } from "../../engine/captionStyles";
import {
  applyTheme,
  DEFAULT_ACCENT,
  themeById,
  THEMES,
  themeState,
  type Theme,
} from "../../engine/themes";
import { themeDifferences } from "../../lib/edlDiff";
import { Glide } from "../motion/Glide";
import PickerDeck from "../motion/DepthCarousel";
import { FIELD_LABEL } from "./controls";
import ThemeLayers from "./ThemeLayers";
import ThemeThumb from "./ThemeThumb";
import { patchStyle, type InspectorTabProps } from "./types";

const ACCENT_SWATCHES: Array<{ hex: string; name: string }> = [
  { hex: "#f26a1b", name: "Orange" },
  { hex: "#e5b567", name: "Amber" },
  { hex: "#22c55e", name: "Green" },
  { hex: "#5eead4", name: "Teal" },
  { hex: "#1d8fe1", name: "Azure" },
  { hex: "#818cf8", name: "Indigo" },
  { hex: "#f472b6", name: "Pink" },
  { hex: "#ffffff", name: "White" },
];

const HEADING_FONTS: Array<{ id: CaptionFont; label: string; hint: string }> = [
  { id: "default", label: "Default", hint: "The font chapter cards come with" },
  ...CAPTION_FONTS,
];

const SWATCH =
  "studio-btn relative h-6 w-6 shrink-0 rounded-full border outline-none after:absolute after:content-[''] focus-visible:ring-2 focus-visible:ring-zinc-300 pointer-coarse:h-8 pointer-coarse:w-8 pointer-coarse:after:-inset-[5px]";

/** Themes, the accent color and the heading font. */
export default function ThemeTab({ project, onUpdate }: InspectorTabProps) {
  useCaptionFontFaces();
  const style = project.style;
  const current = themeById(style.theme);
  const modified = current !== null && themeState(style, current) === "modified";
  const accent = style.accentColor ?? null;
  const headingFont = style.headingFont ?? "default";
  const [draft, setDraft] = useState<string | null>(null);
  const differences = current && modified ? themeDifferences(style, current) : [];
  // The panel opens flat, then pulls apart. Closing runs the two in reverse.
  const [layersOpen, setLayersOpen] = useState(false);
  const [exploded, setExploded] = useState(false);
  const layerTimer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(layerTimer.current), []);

  function toggleLayers() {
    window.clearTimeout(layerTimer.current);
    if (layersOpen) {
      setExploded(false);
      layerTimer.current = window.setTimeout(() => setLayersOpen(false), 320);
    } else {
      setLayersOpen(true);
      layerTimer.current = window.setTimeout(() => setExploded(true), 140);
    }
  }

  const update = (patch: Partial<VideoStyle>) => patchStyle(onUpdate, patch);
  const pick = (theme: Theme) =>
    onUpdate((edl) => ({ ...edl, style: applyTheme(edl.style, theme) }));

  return (
    <section className="space-y-4">
      <div className="space-y-2" data-diff="theme">
        <PickerDeck
          id="themes"
          label="Theme"
          gridClassName="grid grid-cols-2 gap-2 sm:max-lg:grid-cols-4"
          cardWidth="w-[58%] sm:max-lg:w-[34%]"
          heading={
            <span className={FIELD_LABEL}>
              {current ? (
                <>
                  Theme <span className="text-zinc-200">{current.label}</span>
                </>
              ) : (
                "Theme"
              )}
            </span>
          }
          items={THEMES.map((theme) => {
            const state = themeState(style, theme);
            return {
              key: theme.id,
              ariaLabel: `${theme.label} theme`,
              title: theme.hint,
              caption: theme.label,
              selected: state !== "none",
              note:
                state === "modified" ? (
                  <span className="shrink-0 text-[9px] leading-tight text-amber-300/90">
                    Modified
                  </span>
                ) : undefined,
              card: <ThemeThumb theme={theme} />,
            };
          })}
          onPick={(id) => {
            const theme = themeById(id);
            if (theme) pick(theme);
          }}
        />

        <div className="flex min-h-6 items-center justify-between gap-2">
          <button
            type="button"
            aria-expanded={layersOpen}
            aria-controls="theme-layers"
            onClick={toggleLayers}
            className="studio-btn sweep-host flex items-center gap-1 rounded-md text-[10.5px] font-medium text-zinc-400 outline-none hover:text-zinc-100 focus-visible:ring-2 focus-visible:ring-zinc-300 pointer-coarse:min-h-10"
          >
            <Layers className="h-3 w-3" />
            <span className="link-sweep">{layersOpen ? "Hide layers" : "See layers"}</span>
          </button>
          {modified && current && (
            <span className="flex items-center gap-1.5">
              <span className="rounded-full border border-amber-400/30 bg-amber-500/10 px-1.5 py-0.5 text-[9.5px] font-medium leading-none text-amber-200">
                Modified
              </span>
              <button
                type="button"
                onClick={() => pick(current)}
                title={`Put back every value of ${current.label}`}
                className="studio-btn sweep-host flex min-h-6 items-center gap-1 rounded-md border border-zinc-800 bg-zinc-900/50 px-1.5 text-[10.5px] font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800 pointer-coarse:min-h-10 pointer-coarse:px-3"
              >
                <RotateCcw className="h-3 w-3" />
                <span className="link-sweep">Reapply</span>
              </button>
            </span>
          )}
        </div>

        {modified && current && differences.length > 0 && (
          <p className="text-[10.5px] leading-relaxed text-zinc-500">
            Changed since {current.label}:{" "}
            <span className="text-zinc-300">{differences.join(", ")}</span>
          </p>
        )}

        <Glide open={layersOpen} id="theme-layers">
          <ThemeLayers style={style} exploded={exploded} />
          <p className="pt-1.5 text-[10.5px] leading-relaxed text-zinc-500">
            The frame is built from these layers. Pick one to open its controls.
          </p>
        </Glide>
      </div>

      <div className="space-y-1.5" data-diff="accentColor">
        <div className="flex items-center justify-between">
          <span className={FIELD_LABEL}>Accent color</span>
          <span className="text-[11px] tabular-nums text-zinc-500">
            {accent ?? "None"}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 pointer-coarse:gap-2.5">
          <button
            type="button"
            aria-label="No accent color"
            aria-pressed={accent === null}
            title="No accent: each part keeps its own color"
            onClick={() => update({ accentColor: null })}
            className={`${SWATCH} overflow-hidden bg-zinc-900 ${
              accent === null ? "border-zinc-200" : "border-zinc-700"
            }`}
          >
            <span className="absolute left-1/2 top-1/2 h-px w-[130%] -translate-x-1/2 -translate-y-1/2 rotate-45 bg-zinc-500" />
          </button>
          {ACCENT_SWATCHES.map((swatch) => (
            <button
              key={swatch.hex}
              type="button"
              aria-label={`${swatch.name} accent`}
              aria-pressed={accent === swatch.hex}
              title={swatch.name}
              onClick={() => update({ accentColor: swatch.hex })}
              className={`${SWATCH} ${
                accent === swatch.hex
                  ? "border-zinc-100 ring-1 ring-zinc-100/60"
                  : "border-zinc-700"
              }`}
              style={{ background: swatch.hex }}
            />
          ))}
          <label
            className={`${SWATCH} cursor-pointer overflow-hidden border-zinc-700`}
            title="Pick any color"
            style={{
              background:
                "conic-gradient(#f43f5e, #f59e0b, #22c55e, #06b6d4, #6366f1, #d946ef, #f43f5e)",
            }}
          >
            <input
              type="color"
              aria-label="Custom accent color"
              value={draft ?? accent ?? DEFAULT_ACCENT}
              onChange={(event) => {
                setDraft(event.target.value);
                update({ accentColor: event.target.value.toLowerCase() });
              }}
              onBlur={() => setDraft(null)}
              className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
            />
          </label>
        </div>
      </div>

      <div className="space-y-1.5" data-diff="headingFont">
        <span className={FIELD_LABEL}>Heading font</span>
        <div
          role="group"
          aria-label="Heading font"
          className="grid grid-cols-2 gap-1 sm:max-lg:grid-cols-4"
        >
          {HEADING_FONTS.map((font) => {
            const selected = headingFont === font.id;
            return (
              <button
                key={font.id}
                type="button"
                title={font.hint}
                aria-label={`${font.label} heading font`}
                aria-pressed={selected}
                onClick={() => update({ headingFont: font.id })}
                className={`studio-btn min-h-8 truncate rounded-lg border px-2 text-[12px] transition-colors pointer-coarse:min-h-10 ${
                  selected
                    ? "border-zinc-600 bg-zinc-800 text-zinc-50"
                    : "border-zinc-800/80 bg-zinc-900/30 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                }`}
                style={{
                  fontFamily: captionFontStack(font.id),
                  fontWeight: font.id === "default" ? 500 : 700,
                }}
              >
                {font.label}
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
