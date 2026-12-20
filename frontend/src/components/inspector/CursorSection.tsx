import {
  CLICK_EFFECT_IDS,
  CURSOR_DEFAULTS,
  CURSOR_SIZE_MAX,
  CURSOR_SIZE_MIN,
  normalizeCursorStyle,
  type ClickEffect,
  type CursorStyle,
  type ProjectEDL,
} from "../../types/edl";
import {
  CURSOR_LOOK,
  CURSOR_SHAPES,
  cursorLook,
  hasPointer,
  type CursorPart,
} from "../../engine/pointer";
import CursorGlyph from "../CursorGlyph";
import HoldToConfirm from "../motion/HoldToConfirm";
import { PillGlide } from "../motion/PillTabs";
import ToggleSwitch from "../ToggleSwitch";

interface CursorSectionProps {
  project: ProjectEDL;
  onUpdate: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
}

interface Swatch {
  hex: string;
  name: string;
}

const CURSOR_SWATCHES: Swatch[] = [
  { hex: "#0b0b0f", name: "Black" },
  { hex: "#ffffff", name: "White" },
  { hex: "#fde047", name: "Yellow" },
  { hex: "#38bdf8", name: "Sky blue" },
  { hex: "#f472b6", name: "Pink" },
  { hex: "#fb923c", name: "Orange" },
];
const CLICK_SWATCHES: Swatch[] = [
  { hex: "#ffffff", name: "White" },
  { hex: "#facc15", name: "Yellow" },
  { hex: "#4ade80", name: "Green" },
  { hex: "#22d3ee", name: "Cyan" },
  { hex: "#818cf8", name: "Indigo" },
  { hex: "#fb923c", name: "Orange" },
];
const EFFECT_LABELS: Record<ClickEffect, string> = {
  ripple: "Ripple",
  ring: "Ring",
  none: "None",
};

const ROW_LABEL = "text-[10.5px] text-zinc-500";
// Small on a desktop, 40px tall under a finger.
const TEXT_BUTTON =
  "studio-btn rounded-md px-1.5 text-[10px] font-medium outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 disabled:cursor-not-allowed h-6 pointer-coarse:h-10 pointer-coarse:px-2.5";

function pressed(active: boolean): string {
  return active
    ? "bg-zinc-800 text-zinc-100"
    : "text-zinc-500 hover:text-zinc-200";
}

/** The box a shape's parts fill, outline included, as an SVG viewBox. */
export function glyphViewBox(parts: CursorPart[]): string {
  let left = Infinity;
  let top = Infinity;
  let right = -Infinity;
  let bottom = -Infinity;
  const reach = (x: number, y: number, radius: number) => {
    left = Math.min(left, x - radius);
    top = Math.min(top, y - radius);
    right = Math.max(right, x + radius);
    bottom = Math.max(bottom, y + radius);
  };
  for (const part of parts) {
    if (part.type === "poly") {
      part.points.forEach(([x, y]) => reach(x, y, 0));
    } else if (part.type === "line") {
      reach(part.x1, part.y1, part.width / 2);
      reach(part.x2, part.y2, part.width / 2);
    } else if (part.type === "rect") {
      reach(part.x, part.y, 0);
      reach(part.x + part.w, part.y + part.h, 0);
    } else if (part.type === "disc") {
      reach(part.cx, part.cy, part.r);
    } else {
      reach(part.cx, part.cy, part.r + part.width / 2);
    }
  }
  // Every shape is shown at the same scale, in a square a little over one
  // cursor height across.
  const side = 1.15;
  const centerX = (left + right) / 2;
  const centerY = (top + bottom) / 2;
  return `${centerX - side / 2} ${centerY - side / 2} ${side} ${side}`;
}

function ColorRow({
  label,
  value,
  shown,
  swatches,
  disabled,
  onPick,
  onDefault,
}: {
  label: string;
  /** The chosen color, or null for the default. */
  value: string | null;
  /** The color drawn right now. */
  shown: string;
  swatches: Swatch[];
  disabled: boolean;
  onPick: (hex: string) => void;
  onDefault: () => void;
}) {
  const custom = value !== null && !swatches.some((item) => item.hex === value);
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-2">
        <span className={ROW_LABEL}>{label}</span>
        <button
          type="button"
          disabled={disabled}
          aria-pressed={value === null}
          aria-label={`${label}: use the default`}
          onClick={onDefault}
          className={`${TEXT_BUTTON} ${pressed(value === null)}`}
        >
          Default
        </button>
      </div>
      <div
        role="group"
        aria-label={label}
        className="-mx-1 flex flex-wrap gap-0.5 pointer-coarse:-mx-1.5"
      >
        {swatches.map((item) => {
          const selected = value === item.hex;
          return (
            <button
              key={item.hex}
              type="button"
              disabled={disabled}
              aria-pressed={selected}
              aria-label={`${label} ${item.name.toLowerCase()}`}
              title={item.name}
              onClick={() => onPick(item.hex)}
              className="studio-btn group flex h-7 w-7 items-center justify-center rounded-md outline-none disabled:cursor-not-allowed pointer-coarse:h-10 pointer-coarse:w-10"
            >
              <span
                aria-hidden="true"
                className={`block h-5 w-5 rounded-md border group-focus-visible:ring-2 group-focus-visible:ring-zinc-300 pointer-coarse:h-7 pointer-coarse:w-7 ${
                  selected
                    ? "border-zinc-300 ring-1 ring-zinc-300/60"
                    : "border-zinc-700 group-hover:border-zinc-500"
                }`}
                style={{ background: item.hex }}
              />
            </button>
          );
        })}
        <label
          title="Pick any color"
          className={`group relative flex h-7 w-7 items-center justify-center rounded-md pointer-coarse:h-10 pointer-coarse:w-10 ${
            disabled ? "cursor-not-allowed" : "cursor-pointer"
          }`}
        >
          <span
            aria-hidden="true"
            className={`block h-5 w-5 rounded-md border group-focus-within:ring-2 group-focus-within:ring-zinc-300 pointer-coarse:h-7 pointer-coarse:w-7 ${
              custom
                ? "border-zinc-300 ring-1 ring-zinc-300/60"
                : "border-zinc-700 group-hover:border-zinc-500"
            }`}
            style={{
              background: custom
                ? value
                : "conic-gradient(#f87171, #facc15, #4ade80, #22d3ee, #818cf8, #f472b6, #f87171)",
            }}
          />
          <input
            type="color"
            disabled={disabled}
            value={value ?? shown}
            aria-label={`${label}: pick any color`}
            onChange={(event) => onPick(event.target.value.toLowerCase())}
            className="absolute inset-0 h-full w-full cursor-pointer opacity-0 disabled:cursor-not-allowed"
          />
        </label>
      </div>
    </div>
  );
}

/** Shape, size, color and click effect of the recorded pointer. */
export default function CursorSection({ project, onUpdate }: CursorSectionProps) {
  const cursor = normalizeCursorStyle(project.style.cursor);
  const look = cursorLook(project.style);
  const recorded = hasPointer(project);
  const disabled = !recorded || !cursor.visible;
  const sizePercent = Math.round(cursor.size * 100);
  const smoothingPercent = Math.round(cursor.smoothing * 100);
  const isCustom = (Object.keys(CURSOR_DEFAULTS) as Array<keyof CursorStyle>).some(
    (key) => key !== "visible" && cursor[key] !== CURSOR_DEFAULTS[key],
  );

  function update(patch: Partial<CursorStyle>) {
    onUpdate((edl) => ({
      ...edl,
      style: {
        ...edl.style,
        cursor: { ...normalizeCursorStyle(edl.style.cursor), ...patch },
      },
    }));
  }

  return (
    <div
      data-cursor-section
      data-diff="cursor"
      className="space-y-2.5 rounded-xl border border-zinc-800/80 bg-zinc-900/30 p-3"
    >
      <div className="flex items-center justify-between">
        <span className="text-[11px] font-medium text-zinc-300">Cursor</span>
        <ToggleSwitch
          checked={recorded && cursor.visible}
          disabled={!recorded}
          onChange={(value) => update({ visible: value })}
          label="Cursor"
          title={cursor.visible ? "Hide the cursor" : "Show the cursor"}
        />
      </div>
      {!recorded && (
        <p className="text-[10.5px] leading-snug text-zinc-500">
          This recording has no pointer data. The pointer is recorded on
          generated walkthroughs.
        </p>
      )}

      <div
        className={`space-y-2.5 transition-opacity ${
          disabled ? "opacity-40" : "opacity-100"
        }`}
      >
        <div
          role="group"
          aria-label="Cursor shape"
          className="relative isolate grid grid-cols-4 gap-0.5 rounded-lg bg-zinc-950/60 p-0.5"
        >
          <PillGlide className="-z-10 rounded-md bg-zinc-800" />
          {CURSOR_SHAPES.map((shape) => {
            const selected = cursor.shape === shape.id;
            const preview = cursorLook({
              ...project.style,
              cursor: { ...cursor, shape: shape.id },
            });
            return (
              <button
                key={shape.id}
                type="button"
                disabled={disabled}
                aria-pressed={selected}
                aria-label={`${shape.label} cursor`}
                onClick={() => update({ shape: shape.id })}
                className={`studio-btn flex flex-col items-center gap-0.5 rounded-md pb-1 pt-1.5 text-[10px] font-medium outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 disabled:cursor-not-allowed pointer-coarse:py-2 ${
                  selected ? "text-zinc-100" : "text-zinc-500 hover:text-zinc-200"
                }`}
              >
                <svg
                  aria-hidden="true"
                  viewBox={glyphViewBox(shape.parts)}
                  className="h-7 w-7"
                  style={{
                    filter: `drop-shadow(0 1px ${
                      CURSOR_LOOK.shadow.blur * 28
                    }px rgba(0,0,0,${CURSOR_LOOK.shadow.opacity}))`,
                  }}
                >
                  <CursorGlyph
                    shape={shape.id}
                    color={preview.color}
                    outline={preview.outline}
                  />
                </svg>
                {shape.label}
              </button>
            );
          })}
        </div>

        <label className="block space-y-1">
          <span className={`flex items-center justify-between ${ROW_LABEL}`}>
            Size
            <span className="tabular-nums text-zinc-400">{sizePercent}%</span>
          </span>
          <input
            type="range"
            min={CURSOR_SIZE_MIN * 100}
            max={CURSOR_SIZE_MAX * 100}
            step={5}
            disabled={disabled}
            value={sizePercent}
            aria-label="Cursor size"
            aria-valuetext={`${sizePercent}%`}
            onChange={(event) =>
              update({ size: Number(event.target.value) / 100 })
            }
            className="touch-range w-full"
          />
        </label>

        <ColorRow
          label="Cursor color"
          value={cursor.color}
          shown={look.color}
          swatches={CURSOR_SWATCHES}
          disabled={disabled}
          onPick={(hex) => update({ color: hex })}
          onDefault={() => update({ color: null })}
        />

        <div className="flex items-center justify-between gap-2">
          <span className={ROW_LABEL}>Click effect</span>
          <div
            role="group"
            aria-label="Click effect"
            className="relative isolate flex gap-0.5 rounded-lg bg-zinc-950/60 p-0.5"
          >
            <PillGlide className="-z-10 rounded-md bg-zinc-800" />
            {CLICK_EFFECT_IDS.map((effect) => (
              <button
                key={effect}
                type="button"
                disabled={disabled}
                aria-pressed={cursor.clickEffect === effect}
                onClick={() => update({ clickEffect: effect })}
                className={`${TEXT_BUTTON} px-2 text-[10.5px] ${
                  cursor.clickEffect === effect
                    ? "text-zinc-100"
                    : "text-zinc-500 hover:text-zinc-200"
                }`}
              >
                {EFFECT_LABELS[effect]}
              </button>
            ))}
          </div>
        </div>
        {cursor.clickEffect !== "none" && (
          <ColorRow
            label="Click color"
            value={cursor.clickColor}
            shown={look.clickColor}
            swatches={CLICK_SWATCHES}
            disabled={disabled}
            onPick={(hex) => update({ clickColor: hex })}
            onDefault={() => update({ clickColor: null })}
          />
        )}

        <label className="block space-y-1">
          <span className={`flex items-center justify-between ${ROW_LABEL}`}>
            Smoothing
            <span className="tabular-nums text-zinc-400">
              {smoothingPercent}%
            </span>
          </span>
          <input
            type="range"
            min={0}
            max={100}
            step={5}
            disabled={disabled}
            value={smoothingPercent}
            aria-label="Cursor smoothing"
            aria-valuetext={`${smoothingPercent}%`}
            onChange={(event) =>
              update({ smoothing: Number(event.target.value) / 100 })
            }
            className="touch-range w-full"
          />
        </label>

        <div className="flex items-center justify-between gap-2">
          <span className={ROW_LABEL}>Hide when idle</span>
          <ToggleSwitch
            checked={cursor.hideWhenIdle}
            disabled={disabled}
            onChange={(value) => update({ hideWhenIdle: value })}
            label="Hide the cursor when idle"
            title="Hide the cursor after two seconds without movement"
          />
        </div>

        {isCustom && (
          <HoldToConfirm
            label="Reset cursor"
            armedLabel="Press again to reset"
            disabled={disabled}
            onConfirm={() => update({ ...CURSOR_DEFAULTS, visible: cursor.visible })}
            className={`${TEXT_BUTTON} w-full border border-zinc-800/80 text-zinc-400 hover:border-zinc-700 hover:text-zinc-100 data-[armed]:border-rose-400/50 data-[armed]:text-rose-200`}
          >
            Reset cursor
          </HoldToConfirm>
        )}
      </div>
    </div>
  );
}
