import { useId, useState } from "react";
import { Check, ChevronDown, ChevronUp } from "lucide-react";
import {
  CAPTION_LOOK_DEFAULTS,
  type CaptionFont,
  type CaptionStyle,
} from "../types/edl";
import {
  CAPTION_FONTS,
  CAPTION_SIZE_FACTORS,
  captionFont,
  captionLook,
  captionPreset,
} from "../engine/captionStyles";
import { captionFontStack, useCaptionFontFaces } from "../engine/captionFonts";
import { Glide } from "./motion/Glide";
import HoldToConfirm from "./motion/HoldToConfirm";
import IconSwap from "./motion/IconSwap";
import { PillGlide } from "./motion/PillTabs";
import ToggleSwitch from "./ToggleSwitch";

interface CaptionStyleControlsProps {
  captions: CaptionStyle;
  /** The video's accent color, which the spoken word takes by default. */
  accent?: string | null;
  disabled: boolean;
  onChange: (patch: Partial<CaptionStyle>) => void;
}

interface Swatch {
  hex: string;
  name: string;
}

const SIZES: Array<{ value: CaptionStyle["size"]; label: string }> = [
  { value: "small", label: "S" },
  { value: "medium", label: "M" },
  { value: "large", label: "L" },
];
const SIZE_MIN = 50;
const SIZE_MAX = 250;

const TEXT_SWATCHES: Swatch[] = [
  { hex: "#ffffff", name: "White" },
  { hex: "#fde047", name: "Yellow" },
  { hex: "#7dd3fc", name: "Sky blue" },
  { hex: "#86efac", name: "Mint" },
  { hex: "#fda4af", name: "Rose" },
  { hex: "#0a0a10", name: "Ink" },
];
const ACCENT_SWATCHES: Swatch[] = [
  { hex: "#facc15", name: "Yellow" },
  { hex: "#4ade80", name: "Green" },
  { hex: "#22d3ee", name: "Cyan" },
  { hex: "#818cf8", name: "Indigo" },
  { hex: "#f472b6", name: "Pink" },
  { hex: "#fb923c", name: "Orange" },
];
const BOX_SWATCHES: Swatch[] = [
  { hex: "#000000", name: "Black" },
  { hex: "#ffffff", name: "White" },
  { hex: "#1e3a8a", name: "Navy" },
  { hex: "#166534", name: "Green" },
  { hex: "#991b1b", name: "Red" },
  { hex: "#facc15", name: "Yellow" },
];

const ROW_LABEL = "text-[10.5px] text-zinc-500";
// Small on a desktop, 40px tall under a finger.
const TEXT_BUTTON =
  "studio-btn rounded-md px-1.5 text-[10px] font-medium outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 disabled:cursor-not-allowed h-6 pointer-coarse:h-10 pointer-coarse:px-2.5";

function pressed(active: boolean): string {
  return active
    ? "bg-zinc-800 text-zinc-100"
    : "text-zinc-500 hover:text-zinc-200";
}

function ColorRow({
  label,
  value,
  shown,
  isDefault,
  swatches,
  disabled,
  onPick,
  onDefault,
}: {
  label: string;
  /** The chosen color, or null for the preset's own. */
  value: string | null;
  /** The color the captions are drawn in right now. */
  shown: string;
  isDefault: boolean;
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
          aria-pressed={isDefault}
          aria-label={`${label}: use the style's own`}
          title="Use the color this style comes with"
          onClick={onDefault}
          className={`${TEXT_BUTTON} sweep-host ${pressed(isDefault)}`}
        >
          <span className="link-sweep">Default</span>
        </button>
      </div>
      <div
        role="group"
        aria-label={label}
        // The chips sit inside larger tap areas. The negative margin lines
        // the first chip up with the label above it.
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

/** Font, size, color and capitals for the captions, on top of a style preset. */
export default function CaptionStyleControls({
  captions,
  accent,
  disabled,
  onChange,
}: CaptionStyleControlsProps) {
  useCaptionFontFaces();
  const [fontsOpen, setFontsOpen] = useState(false);
  const fontListId = useId();
  const spec = captionPreset(captions.preset);
  const look = captionLook(captions, accent);
  const hasBox = spec.box !== "none";
  const chosenFont = captionFont(captions.font);

  // One size for the user: the S, M or L factor times the scale.
  const size = captions.size ?? "medium";
  const scale = captions.scale ?? 1;
  const percent = Math.round(CAPTION_SIZE_FACTORS[size] * scale * 100);
  const opacityPercent = Math.round(look.boxAlpha * 100);

  const isCustom = (Object.keys(CAPTION_LOOK_DEFAULTS) as Array<
    keyof typeof CAPTION_LOOK_DEFAULTS
  >).some((key) => (captions[key] ?? CAPTION_LOOK_DEFAULTS[key]) !== CAPTION_LOOK_DEFAULTS[key]);

  const fontOptions: Array<{
    id: CaptionFont;
    label: string;
    hint: string;
  }> = [
    { id: "default", label: "Default", hint: "The font this style comes with" },
    ...CAPTION_FONTS,
  ];

  return (
    <div
      className={`space-y-2.5 transition-opacity ${
        disabled ? "opacity-40" : "opacity-100"
      }`}
    >
      <div>
        <button
          type="button"
          disabled={disabled}
          aria-expanded={fontsOpen}
          aria-controls={fontListId}
          onClick={() => setFontsOpen((open) => !open)}
          className="studio-btn flex h-8 w-full items-center justify-between gap-2 rounded-lg bg-zinc-950/60 px-2.5 outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 disabled:cursor-not-allowed pointer-coarse:h-10"
        >
          <span className={ROW_LABEL}>Font</span>
          <span className="flex min-w-0 items-center gap-1.5 text-zinc-200">
            <span
              className="truncate text-[12px]"
              style={{
                fontFamily: captionFontStack(captions.font),
                fontWeight: chosenFont ? 700 : 500,
              }}
            >
              {chosenFont?.label ?? "Default"}
            </span>
            <IconSwap
              shown={fontsOpen ? "up" : "down"}
              icons={{
                down: <ChevronDown className="h-3.5 w-3.5" />,
                up: <ChevronUp className="h-3.5 w-3.5" />,
              }}
              className="shrink-0 text-zinc-500"
            />
          </span>
        </button>
        <Glide open={fontsOpen} id={fontListId}>
          <div
            role="group"
            aria-label="Caption font"
            className="relative isolate mt-1 grid gap-0.5 rounded-lg bg-zinc-950/60 p-0.5"
          >
            <PillGlide className="-z-10 rounded-md bg-zinc-800" />
            {fontOptions.map((option) => {
              const selected = (captions.font ?? "default") === option.id;
              return (
                <button
                  key={option.id}
                  type="button"
                  disabled={disabled}
                  aria-pressed={selected}
                  aria-label={`${option.label} font`}
                  title={option.hint}
                  onClick={() => onChange({ font: option.id })}
                  className={`studio-btn flex h-8 items-center justify-between gap-2 rounded-md px-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 disabled:cursor-not-allowed pointer-coarse:h-10 ${
                    selected ? "text-zinc-100" : "text-zinc-500 hover:text-zinc-200"
                  }`}
                >
                  <span
                    className="truncate text-[13px] leading-none"
                    style={{
                      fontFamily: captionFontStack(option.id),
                      fontWeight: option.id === "default" ? 500 : 700,
                    }}
                  >
                    {option.label}
                  </span>
                  {selected && (
                    <Check aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
                  )}
                </button>
              );
            })}
          </div>
        </Glide>
      </div>

      <div className="space-y-1">
        <div className="flex items-center justify-between gap-2">
          <span className={ROW_LABEL}>
            Text size
            <span className="ml-1.5 tabular-nums text-zinc-400">{percent}%</span>
          </span>
          <div className="relative isolate flex gap-0.5 rounded-lg bg-zinc-950/60 p-0.5">
            <PillGlide className="-z-10 rounded-md bg-zinc-800" />
            {SIZES.map((item) => {
              const active = size === item.value && scale === 1;
              return (
                <button
                  key={item.value}
                  type="button"
                  disabled={disabled}
                  aria-pressed={active}
                  aria-label={`${item.value} captions`}
                  onClick={() => onChange({ size: item.value, scale: 1 })}
                  className={`${TEXT_BUTTON} w-7 text-[10.5px] pointer-coarse:w-10 ${
                    active ? "text-zinc-100" : "text-zinc-500 hover:text-zinc-200"
                  }`}
                >
                  {item.label}
                </button>
              );
            })}
          </div>
        </div>
        <input
          type="range"
          min={SIZE_MIN}
          max={SIZE_MAX}
          step={5}
          disabled={disabled}
          value={Math.min(SIZE_MAX, Math.max(SIZE_MIN, percent))}
          aria-label="Caption text size"
          aria-valuetext={`${percent}%`}
          onChange={(event) =>
            onChange({ size: "medium", scale: Number(event.target.value) / 100 })
          }
          className="touch-range w-full"
        />
      </div>

      <ColorRow
        label="Text color"
        value={captions.textColor ?? null}
        shown={look.text}
        isDefault={(captions.textColor ?? null) === null}
        swatches={TEXT_SWATCHES}
        disabled={disabled}
        onPick={(hex) => onChange({ textColor: hex })}
        onDefault={() => onChange({ textColor: null })}
      />
      <div className="flex items-center justify-between gap-2">
        <span className={ROW_LABEL}>Highlight spoken word</span>
        <ToggleSwitch
          checked={captions.highlightActiveWord}
          disabled={disabled}
          onChange={(value) => onChange({ highlightActiveWord: value })}
          label="Highlight spoken word"
        />
      </div>
      {captions.highlightActiveWord && (
        <ColorRow
          label="Spoken word color"
          value={captions.accentColor ?? null}
          shown={look.accent}
          isDefault={(captions.accentColor ?? null) === null}
          swatches={ACCENT_SWATCHES}
          disabled={disabled}
          onPick={(hex) => onChange({ accentColor: hex })}
          onDefault={() => onChange({ accentColor: null })}
        />
      )}
      {hasBox && (
        <>
          <ColorRow
            label="Box color"
            value={captions.boxColor ?? null}
            shown={look.box}
            isDefault={
              (captions.boxColor ?? null) === null &&
              (captions.boxOpacity ?? null) === null
            }
            swatches={BOX_SWATCHES}
            disabled={disabled}
            onPick={(hex) => onChange({ boxColor: hex })}
            onDefault={() => onChange({ boxColor: null, boxOpacity: null })}
          />
          <label className="block space-y-1">
            <span className={`flex items-center justify-between ${ROW_LABEL}`}>
              Box opacity
              <span className="tabular-nums text-zinc-400">{opacityPercent}%</span>
            </span>
            <input
              type="range"
              min={0}
              max={100}
              step={5}
              disabled={disabled}
              value={opacityPercent}
              aria-valuetext={`${opacityPercent}%`}
              onChange={(event) =>
                onChange({ boxOpacity: Number(event.target.value) / 100 })
              }
              className="touch-range w-full"
            />
          </label>
        </>
      )}

      <div className="flex items-center justify-between gap-2">
        <span className={ROW_LABEL}>Uppercase</span>
        <ToggleSwitch
          checked={captions.uppercase === true}
          disabled={disabled}
          onChange={(value) => onChange({ uppercase: value })}
          label="Uppercase captions"
        />
      </div>

      <HoldToConfirm
        label="Reset caption style"
        armedLabel="Press again to reset"
        disabled={disabled || !isCustom}
        title="Hold to put font, size, colors and capitals back. The style, position and on/off stay."
        onConfirm={() => onChange({ ...CAPTION_LOOK_DEFAULTS })}
        className="studio-btn h-7 w-full rounded-lg border border-zinc-800/80 text-[10.5px] font-medium text-zinc-400 outline-none hover:border-zinc-700 hover:text-zinc-200 focus-visible:ring-2 focus-visible:ring-zinc-300 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:border-zinc-800/80 disabled:hover:text-zinc-400 data-[armed]:border-rose-400/50 data-[armed]:text-rose-200 pointer-coarse:h-10"
      >
        Reset caption style
      </HoldToConfirm>
    </div>
  );
}
