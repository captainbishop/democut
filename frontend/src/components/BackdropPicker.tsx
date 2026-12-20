import { useRef, useState } from "react";
import { ImagePlus, Loader2, Trash2 } from "lucide-react";
import type { VideoStyle } from "../types/edl";
import {
  BACKDROP_PRESETS,
  backdropCss,
  backdropImageUrl,
  isPresetId,
  presetCss,
  type BackdropPreset,
} from "../engine/backdrops";
import { removeBackdropImage, uploadBackdropImage } from "../api/client";
import { errorText } from "../lib/errors";
import ErrorText from "./ErrorText";
import HoldToConfirm from "./motion/HoldToConfirm";
import { PillGlide } from "./motion/PillTabs";
import { shakeElement } from "./motion/shake";

type Tab = "gradient" | "solid" | "custom";
type CustomKind = "custom-color" | "custom-gradient" | "custom-image";

interface BackdropPickerProps {
  projectId: string;
  style: VideoStyle;
  onChange: (patch: Partial<VideoStyle>) => void;
}

const TABS: Array<{ key: Tab; label: string }> = [
  { key: "gradient", label: "Gradients" },
  { key: "solid", label: "Solid" },
  { key: "custom", label: "Custom" },
];

const CUSTOM_KINDS: Array<{ key: CustomKind; label: string }> = [
  { key: "custom-color", label: "Color" },
  { key: "custom-gradient", label: "Blend" },
  { key: "custom-image", label: "Image" },
];

function tabFor(backdrop: VideoStyle["backdrop"]): Tab {
  if (!isPresetId(backdrop)) return "custom";
  return BACKDROP_PRESETS.find((p) => p.id === backdrop)?.group ?? "gradient";
}

function ColorField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (hex: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  const [focused, setFocused] = useState(false);
  const shown = focused ? draft : value;
  return (
    <label className="flex min-w-0 flex-1 items-center gap-2 rounded-lg border border-zinc-800/80 bg-zinc-900/40 px-2 py-1.5 pointer-coarse:min-h-10">
      <input
        type="color"
        value={value}
        aria-label={label}
        onChange={(event) => onChange(event.target.value)}
        className="h-5 w-5 shrink-0 cursor-pointer appearance-none rounded border-0 bg-transparent p-0 pointer-coarse:h-7 pointer-coarse:w-7 [&::-webkit-color-swatch-wrapper]:p-0 [&::-webkit-color-swatch]:rounded [&::-webkit-color-swatch]:border [&::-webkit-color-swatch]:border-zinc-700"
      />
      <input
        type="text"
        value={shown}
        spellCheck={false}
        maxLength={7}
        aria-label={`${label} hex`}
        onFocus={() => {
          setDraft(value);
          setFocused(true);
        }}
        onBlur={() => setFocused(false)}
        onChange={(event) => {
          const next = event.target.value.trim();
          setDraft(next);
          const hex = next.startsWith("#") ? next : `#${next}`;
          if (/^#[0-9a-fA-F]{6}$/.test(hex)) onChange(hex.toLowerCase());
        }}
        className="min-w-0 flex-1 bg-transparent font-mono text-[11px] uppercase text-zinc-200 outline-none"
      />
    </label>
  );
}

export default function BackdropPicker({
  projectId,
  style,
  onChange,
}: BackdropPickerProps) {
  const [tab, setTab] = useState<Tab>(() => tabFor(style.backdrop));
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const uploadRowRef = useRef<HTMLDivElement | null>(null);
  const imageUrl = style.backdropImage
    ? backdropImageUrl({ ...style, backdrop: "custom-image" }, projectId)
    : null;
  const customKind: CustomKind = isPresetId(style.backdrop)
    ? "custom-color"
    : (style.backdrop as CustomKind);

  async function handleImage(file: File) {
    setError(null);
    setUploading(true);
    try {
      const saved = await uploadBackdropImage(projectId, file);
      onChange({ backdrop: "custom-image", backdropImage: saved.style.backdropImage });
    } catch (err) {
      setError(
        errorText(
          err,
          "That image couldn't be used.\nTry a PNG, JPG or WebP image under 8MB.",
        ),
      );
      shakeElement(uploadRowRef.current);
    } finally {
      setUploading(false);
    }
  }

  async function handleRemoveImage() {
    setError(null);
    try {
      await removeBackdropImage(projectId);
      onChange({
        backdrop: style.backdrop === "custom-image" ? "custom-color" : style.backdrop,
        backdropImage: null,
      });
    } catch (err) {
      setError(errorText(err, "The image couldn't be removed.\nTry again in a moment."));
    }
  }

  /** Start custom colors from the preset the user was looking at. */
  function seedCustom(kind: CustomKind): Partial<VideoStyle> {
    const preset = BACKDROP_PRESETS.find((p) => p.id === style.backdrop);
    if (!preset || kind === "custom-image") return { backdrop: kind };
    const first = preset.color ?? preset.stops?.[0]?.[1] ?? style.backdropColor;
    const last =
      preset.color ?? preset.stops?.[preset.stops.length - 1]?.[1] ?? style.backdropColor2;
    return {
      backdrop: kind,
      backdropColor: first,
      backdropColor2: last,
      backdropAngle: preset.angle ?? style.backdropAngle,
    };
  }

  function swatch(preset: BackdropPreset) {
    const selected = style.backdrop === preset.id;
    return (
      <button
        key={preset.id}
        type="button"
        title={preset.label}
        aria-label={`${preset.label} backdrop`}
        aria-pressed={selected}
        onClick={() => onChange({ backdrop: preset.id })}
        className="studio-btn group flex flex-col items-center gap-1"
      >
        <span
          className={`keep-dark h-8 w-full rounded-lg border transition-colors pointer-coarse:h-10 ${
            selected
              ? "border-zinc-300 ring-1 ring-zinc-300/50"
              : "border-zinc-800 group-hover:border-zinc-600"
          }`}
          style={{ background: presetCss(preset) }}
        />
        <span
          className={`text-[9px] leading-none ${
            selected ? "text-zinc-200" : "text-zinc-500"
          }`}
        >
          {preset.label}
        </span>
      </button>
    );
  }

  return (
    <div className="space-y-2" data-diff="backdrop">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] text-zinc-400">Backdrop</span>
        <div
          role="group"
          aria-label="Backdrop type"
          className="relative isolate flex items-center gap-0.5 rounded-md border border-zinc-800/80 bg-zinc-900/40 p-0.5"
        >
          <PillGlide className="-z-10 rounded bg-zinc-800" />
          {TABS.map((item) => (
            <button
              key={item.key}
              type="button"
              aria-pressed={tab === item.key}
              onClick={() => setTab(item.key)}
              className={`studio-btn rounded px-1.5 py-0.5 text-[10px] font-medium pointer-coarse:min-h-10 pointer-coarse:px-3 ${
                tab === item.key ? "text-zinc-50" : "text-zinc-500 hover:text-zinc-200"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {tab !== "custom" ? (
        <div className="grid grid-cols-4 gap-1.5">
          {BACKDROP_PRESETS.filter((preset) => preset.group === tab).map(swatch)}
        </div>
      ) : (
        <div className="space-y-2.5 rounded-xl border border-zinc-800/80 bg-zinc-900/30 p-2.5">
          <div className="relative isolate grid grid-cols-3 gap-0.5 rounded-lg bg-zinc-950/60 p-0.5">
            <PillGlide className="-z-10 rounded-md bg-zinc-800" />
            {CUSTOM_KINDS.map((kind) => {
              const active = style.backdrop === kind.key;
              const disabled = kind.key === "custom-image" && !style.backdropImage;
              return (
                <button
                  key={kind.key}
                  type="button"
                  aria-pressed={active}
                  onClick={() => {
                    if (disabled) {
                      fileRef.current?.click();
                      return;
                    }
                    onChange(seedCustom(kind.key));
                  }}
                  className={`studio-btn rounded-md py-1 text-[10.5px] font-medium pointer-coarse:min-h-10 ${
                    active ? "text-zinc-100" : "text-zinc-500 hover:text-zinc-200"
                  }`}
                >
                  {kind.label}
                </button>
              );
            })}
          </div>

          <div
            className="keep-dark h-10 w-full overflow-hidden rounded-lg border border-zinc-800"
            style={{
              background:
                style.backdrop === "custom-image" && imageUrl
                  ? `url("${imageUrl}") center / cover no-repeat, ${style.backdropColor}`
                  : backdropCss(
                      isPresetId(style.backdrop)
                        ? { ...style, backdrop: customKind }
                        : style,
                    ),
            }}
            aria-hidden="true"
          />

          {(style.backdrop === "custom-color" || isPresetId(style.backdrop)) && (
            <ColorField
              label="Backdrop color"
              value={style.backdropColor}
              onChange={(hex) => onChange({ backdrop: "custom-color", backdropColor: hex })}
            />
          )}

          {style.backdrop === "custom-gradient" && (
            <>
              <div className="flex gap-1.5">
                <ColorField
                  label="Start color"
                  value={style.backdropColor}
                  onChange={(hex) => onChange({ backdropColor: hex })}
                />
                <ColorField
                  label="End color"
                  value={style.backdropColor2}
                  onChange={(hex) => onChange({ backdropColor2: hex })}
                />
              </div>
              <label className="block space-y-1">
                <span className="flex items-center justify-between text-[10.5px] text-zinc-500">
                  Angle
                  <span className="tabular-nums">{style.backdropAngle}°</span>
                </span>
                <input
                  type="range"
                  min={0}
                  max={360}
                  step={5}
                  value={style.backdropAngle}
                  onChange={(event) =>
                    onChange({ backdropAngle: Number(event.target.value) })
                  }
                  className="touch-range"
                />
              </label>
            </>
          )}

          {style.backdrop === "custom-image" && (
            <label className="block space-y-1">
              <span className="flex items-center justify-between text-[10.5px] text-zinc-500">
                Blur
                <span className="tabular-nums">{style.backdropBlur}px</span>
              </span>
              <input
                type="range"
                min={0}
                max={40}
                step={1}
                value={style.backdropBlur}
                onChange={(event) =>
                  onChange({ backdropBlur: Number(event.target.value) })
                }
                className="touch-range"
              />
            </label>
          )}

          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) void handleImage(file);
            }}
          />
          <div ref={uploadRowRef} className="flex gap-1.5 rounded-lg">
            <button
              type="button"
              disabled={uploading}
              onClick={() => fileRef.current?.click()}
              className="studio-btn flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/50 px-2.5 py-1.5 text-[11px] font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800 disabled:opacity-50 pointer-coarse:min-h-10"
            >
              {uploading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <ImagePlus className="h-3.5 w-3.5" />
              )}
              {style.backdropImage ? "Replace image" : "Upload image"}
            </button>
            {style.backdropImage && (
              <HoldToConfirm
                label="Remove backdrop image"
                onConfirm={() => void handleRemoveImage()}
                className="studio-btn flex h-[30px] w-[30px] items-center justify-center rounded-lg border border-zinc-800 text-zinc-500 hover:bg-rose-500/15 hover:text-rose-300 data-[armed]:border-rose-400/60 data-[armed]:bg-rose-500/15 data-[armed]:text-rose-200 pointer-coarse:h-10 pointer-coarse:w-10"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </HoldToConfirm>
            )}
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-lg border border-rose-500/30 bg-rose-950/40 px-2.5 py-2 text-[11px] text-rose-200"
            >
              <ErrorText text={error} />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
