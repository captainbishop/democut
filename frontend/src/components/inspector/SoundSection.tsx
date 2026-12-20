import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  AudioLines,
  Loader2,
  Mic,
  Music,
  Play,
  RotateCcw,
  Square,
  Trash2,
  Upload,
  Volume2,
  VolumeX,
} from "lucide-react";
import type { ProjectEDL } from "../../types/edl";
import {
  EFFECT_PACKS,
  MUSIC_BEDS,
  SOUND_DEFAULTS,
  SOUND_LIMITS,
  bedSoundId,
  effectSoundId,
  musicUrl,
  projectSound,
  soundEngine,
  soundUrl,
  type EffectKind,
  type EffectSwitch,
  type EffectsSound,
  type MusicSound,
  type SoundDesign,
  type VoiceSound,
} from "../../engine/sound";
import { removeMusic, uploadMusic } from "../../api/client";
import { errorText } from "../../lib/errors";
import ErrorText from "../ErrorText";
import ToggleSwitch from "../ToggleSwitch";

interface SoundSectionProps {
  project: ProjectEDL;
  onUpdate: (updater: (edl: ProjectEDL) => ProjectEDL) => void;
}

const EFFECT_ROWS: Array<{
  key: EffectSwitch;
  kind: EffectKind;
  label: string;
  hint: string;
}> = [
  { key: "clicks", kind: "click", label: "Clicks", hint: "On each mouse click" },
  { key: "typing", kind: "key", label: "Typing", hint: "On each typed key" },
  { key: "whoosh", kind: "whoosh", label: "Whoosh", hint: "Zoom-ins and title cards" },
  { key: "pop", kind: "pop", label: "Pop", hint: "Chapter titles" },
];

// 32px with a mouse, 40px under a finger.
const ICON_BUTTON =
  "studio-btn flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border pointer-coarse:h-10 pointer-coarse:w-10";

function percent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

function ListenButton({
  id,
  url,
  label,
  playing,
  gain = 0.8,
}: {
  id: string;
  url: string;
  label: string;
  playing: boolean;
  gain?: number;
}) {
  return (
    <button
      type="button"
      onClick={() => soundEngine.listen(id, url, gain)}
      aria-label={playing ? `Stop ${label}` : `Listen to ${label}`}
      title={playing ? "Stop" : "Listen"}
      aria-pressed={playing}
      className={`${ICON_BUTTON} ${
        playing
          ? "border-zinc-600 bg-zinc-800 text-zinc-50"
          : "border-transparent text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
      }`}
    >
      {playing ? <Square size={11} fill="currentColor" /> : <Play size={12} />}
    </button>
  );
}

function ChannelStrip({
  icon,
  name,
  muted,
  muteDisabled = false,
  onToggleMute,
  value,
  max,
  onChange,
}: {
  icon: ReactNode;
  name: string;
  muted: boolean;
  muteDisabled?: boolean;
  onToggleMute: () => void;
  value: number;
  max: number;
  onChange: (value: number) => void;
}) {
  return (
    <div className="flex items-center gap-2">
      <button
        type="button"
        onClick={onToggleMute}
        disabled={muteDisabled}
        aria-pressed={muted}
        aria-label={muted ? `Unmute ${name.toLowerCase()}` : `Mute ${name.toLowerCase()}`}
        title={muted ? "Unmute" : "Mute"}
        className={`${ICON_BUTTON} disabled:cursor-not-allowed disabled:opacity-40 ${
          muted
            ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
            : "border-zinc-800/80 text-zinc-300 hover:border-zinc-700 hover:bg-zinc-800"
        }`}
      >
        {muted ? <VolumeX size={14} /> : <Volume2 size={14} />}
      </button>
      <label className="min-w-0 flex-1 space-y-1">
        <span className="flex items-center justify-between gap-2 text-[11px] text-zinc-300">
          <span className="flex min-w-0 items-center gap-1.5 font-medium">
            <span className="shrink-0 text-zinc-500">{icon}</span>
            {name}
          </span>
          <span className="tabular-nums text-zinc-500">
            {muted ? "Muted" : percent(value)}
          </span>
        </span>
        <input
          type="range"
          min={0}
          max={max}
          step={0.05}
          value={value}
          aria-label={`${name} volume`}
          onChange={(event) => onChange(Number(event.target.value))}
          className="touch-range w-full"
        />
      </label>
    </div>
  );
}

function SliderRow({
  label,
  value,
  shown,
  max,
  step,
  disabled,
  onChange,
}: {
  label: string;
  value: number;
  shown: string;
  max: number;
  step: number;
  disabled?: boolean;
  onChange: (value: number) => void;
}) {
  return (
    <label className={`block min-w-0 space-y-1 ${disabled ? "opacity-50" : ""}`}>
      <span className="flex items-center justify-between gap-2 text-[11px] text-zinc-400">
        {label}
        <span className="tabular-nums text-zinc-500">{shown}</span>
      </span>
      <input
        type="range"
        min={0}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(Number(event.target.value))}
        className="touch-range w-full"
      />
    </label>
  );
}

/** Voice, music and sound effects: levels, choices and a listen button for each. */
export function SoundSection({ project, onUpdate }: SoundSectionProps) {
  const sound = projectSound(project);
  const { voice, music, effects } = sound;
  const [listening, setListening] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => soundEngine.onAudition(setListening), []);
  useEffect(() => () => soundEngine.stopAudition(), []);

  function update(change: (current: SoundDesign) => SoundDesign) {
    onUpdate((edl) => ({ ...edl, sound: change(projectSound(edl)) }));
  }
  const setVoice = (patch: Partial<VoiceSound>) =>
    update((current) => ({ ...current, voice: { ...current.voice, ...patch } }));
  const setMusic = (patch: Partial<MusicSound>) =>
    update((current) => ({ ...current, music: { ...current.music, ...patch } }));
  const setEffects = (patch: Partial<EffectsSound>) =>
    update((current) => ({ ...current, effects: { ...current.effects, ...patch } }));

  async function handleUpload(file: File) {
    setError(null);
    setUploading(true);
    try {
      const saved = await uploadMusic(project.projectId, file);
      setMusic({ track: "upload", file: saved.sound?.music.file ?? null, muted: false });
    } catch (err) {
      setError(
        errorText(
          err,
          "That file couldn't be used.\nTry a WAV, MP3, M4A or OGG file under 30MB.",
        ),
      );
    } finally {
      setUploading(false);
    }
  }

  async function handleRemoveUpload() {
    setError(null);
    soundEngine.stopAudition();
    try {
      await removeMusic(project.projectId);
      setMusic({ file: null, track: music.track === "upload" ? "none" : music.track });
    } catch (err) {
      setError(errorText(err, "The track couldn't be removed.\nTry again in a moment."));
    }
  }

  const hasMusic = music.track !== "none";
  const uploadUrl = music.file
    ? musicUrl({ ...sound, music: { ...music, track: "upload" } }, project.projectId)
    : null;
  const isDefault = JSON.stringify(sound) === JSON.stringify({
    ...SOUND_DEFAULTS,
    music: { ...SOUND_DEFAULTS.music, file: music.file },
  });

  return (
    <div className="space-y-3 border-t border-zinc-800/80 pt-4">
      <div className="flex items-center justify-between">
        <span className="text-[11px] font-medium text-zinc-300">Sound</span>
        <button
          type="button"
          disabled={isDefault}
          onClick={() => {
            soundEngine.stopAudition();
            // The uploaded file stays so it can be picked again.
            update((current) => ({
              ...SOUND_DEFAULTS,
              music: { ...SOUND_DEFAULTS.music, file: current.music.file },
            }));
          }}
          className="studio-btn flex items-center gap-1 rounded-md px-1.5 py-1 text-[10.5px] text-zinc-500 hover:text-zinc-200 disabled:cursor-default disabled:opacity-40 disabled:hover:text-zinc-500 pointer-coarse:py-2.5"
        >
          <RotateCcw size={11} />
          Reset sound
        </button>
      </div>

      <div className="space-y-2 rounded-lg border border-zinc-800/80 bg-zinc-900/30 p-2.5">
        <ChannelStrip
          icon={<Mic size={12} />}
          name="Voice"
          muted={voice.muted}
          onToggleMute={() => setVoice({ muted: !voice.muted })}
          value={voice.volume}
          max={SOUND_LIMITS.voiceVolume[1]}
          onChange={(volume) => setVoice({ volume })}
        />
        {voice.muted ? (
          <p className="text-[10.5px] leading-relaxed text-zinc-500">
            The export will have no voice either.
          </p>
        ) : null}
      </div>

      <div className="space-y-3 rounded-lg border border-zinc-800/80 bg-zinc-900/30 p-2.5">
        <ChannelStrip
          icon={<Music size={12} />}
          name="Music"
          muted={hasMusic && music.muted}
          muteDisabled={!hasMusic}
          onToggleMute={() => setMusic({ muted: !music.muted })}
          value={music.volume}
          max={SOUND_LIMITS.musicVolume[1]}
          onChange={(volume) => setMusic({ volume })}
        />

        <div className="grid grid-cols-2 gap-1.5" role="group" aria-label="Music bed">
          {MUSIC_BEDS.map((bed) => {
            const active = music.track === bed.id;
            const id = bedSoundId(bed.id);
            return (
              <div
                key={bed.id}
                className={`flex min-w-0 items-center rounded-lg border transition-colors ${
                  active
                    ? "border-zinc-600 bg-zinc-800"
                    : "border-zinc-800/80 bg-zinc-900/30 hover:border-zinc-700"
                }`}
              >
                <button
                  type="button"
                  onClick={() => setMusic({ track: bed.id, muted: false })}
                  aria-pressed={active}
                  className="studio-btn min-w-0 flex-1 rounded-lg py-1.5 pl-2.5 text-left pointer-coarse:py-2"
                >
                  <span
                    className={`block text-[11px] font-medium ${
                      active ? "text-zinc-50" : "text-zinc-300"
                    }`}
                  >
                    {bed.label}
                  </span>
                  <span className="block truncate text-[10px] text-zinc-500">
                    {bed.hint}
                  </span>
                </button>
                <ListenButton
                  id={id}
                  url={soundUrl(id)}
                  label={`${bed.label} music`}
                  playing={listening === id}
                  gain={0.7}
                />
              </div>
            );
          })}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setMusic({ track: "none" })}
            aria-pressed={!hasMusic}
            className={`studio-btn rounded-lg border px-2.5 py-1.5 text-[11px] font-medium pointer-coarse:py-2.5 ${
              hasMusic
                ? "border-zinc-800/80 bg-zinc-900/30 text-zinc-500 hover:border-zinc-700 hover:text-zinc-200"
                : "border-zinc-600 bg-zinc-800 text-zinc-50"
            }`}
          >
            No music
          </button>
          <input
            ref={fileRef}
            type="file"
            accept=".wav,.mp3,.m4a,.ogg,audio/*"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) void handleUpload(file);
            }}
          />
          {music.file && uploadUrl ? (
            <div
              className={`flex min-w-0 flex-1 items-center rounded-lg border ${
                music.track === "upload"
                  ? "border-zinc-600 bg-zinc-800"
                  : "border-zinc-800/80 bg-zinc-900/30 hover:border-zinc-700"
              }`}
            >
              <button
                type="button"
                onClick={() => setMusic({ track: "upload", muted: false })}
                aria-pressed={music.track === "upload"}
                className={`studio-btn min-w-0 flex-1 truncate rounded-lg py-1.5 pl-2.5 text-left text-[11px] font-medium pointer-coarse:py-2.5 ${
                  music.track === "upload" ? "text-zinc-50" : "text-zinc-300"
                }`}
              >
                Your track
              </button>
              <ListenButton
                id="upload"
                url={uploadUrl}
                label="your track"
                playing={listening === "upload"}
                gain={0.7}
              />
              <button
                type="button"
                onClick={() => void handleRemoveUpload()}
                aria-label="Remove your track"
                title="Remove your track"
                className={`${ICON_BUTTON} border-transparent text-zinc-500 hover:bg-rose-500/15 hover:text-rose-300`}
              >
                <Trash2 size={12} />
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              disabled={uploading}
              className="studio-btn flex min-w-0 flex-1 items-center justify-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/50 px-2.5 py-1.5 text-[11px] font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800 disabled:opacity-50 pointer-coarse:py-2.5"
            >
              {uploading ? (
                <Loader2 size={12} className="animate-spin" />
              ) : (
                <Upload size={12} />
              )}
              {uploading ? "Adding your track" : "Use your own"}
            </button>
          )}
        </div>
        {error ? (
          <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-2 text-[11px] text-rose-200">
            <ErrorText text={error} />
          </div>
        ) : null}

        <SliderRow
          label="Lower under speech"
          value={music.duck}
          shown={music.duck === 0 ? "Off" : percent(music.duck)}
          max={SOUND_LIMITS.duck[1]}
          step={0.05}
          disabled={!hasMusic}
          onChange={(duck) => setMusic({ duck })}
        />
        <div className="grid grid-cols-2 gap-3">
          <SliderRow
            label="Fade in"
            value={music.fadeIn}
            shown={`${music.fadeIn.toFixed(1)}s`}
            max={SOUND_LIMITS.fade[1]}
            step={0.5}
            disabled={!hasMusic}
            onChange={(fadeIn) => setMusic({ fadeIn })}
          />
          <SliderRow
            label="Fade out"
            value={music.fadeOut}
            shown={`${music.fadeOut.toFixed(1)}s`}
            max={SOUND_LIMITS.fade[1]}
            step={0.5}
            disabled={!hasMusic}
            onChange={(fadeOut) => setMusic({ fadeOut })}
          />
        </div>
      </div>

      <div className="space-y-3 rounded-lg border border-zinc-800/80 bg-zinc-900/30 p-2.5">
        <ChannelStrip
          icon={<AudioLines size={12} />}
          name="Effects"
          muted={!effects.enabled}
          onToggleMute={() => setEffects({ enabled: !effects.enabled })}
          value={effects.volume}
          max={SOUND_LIMITS.effectsVolume[1]}
          onChange={(volume) => setEffects({ volume })}
        />

        <div
          className="grid grid-cols-3 gap-0.5 rounded-lg border border-zinc-800/80 bg-zinc-900/40 p-0.5"
          role="group"
          aria-label="Effect pack"
        >
          {EFFECT_PACKS.map((pack) => {
            const active = effects.pack === pack.id;
            return (
              <button
                key={pack.id}
                type="button"
                title={pack.hint}
                onClick={() => setEffects({ pack: pack.id })}
                aria-pressed={active}
                className={`studio-btn rounded-md py-1.5 text-[11px] font-medium transition-colors pointer-coarse:py-2.5 ${
                  active ? "bg-zinc-800 text-zinc-50" : "text-zinc-500 hover:text-zinc-200"
                }`}
              >
                {pack.label}
              </button>
            );
          })}
        </div>

        <ul className={`space-y-0.5 ${effects.enabled ? "" : "opacity-60"}`}>
          {EFFECT_ROWS.map((row) => {
            const id = effectSoundId(effects.pack, row.kind);
            return (
              <li key={row.key} className="flex items-center gap-2 py-0.5">
                <span className="min-w-0 flex-1">
                  <span className="block text-[11px] font-medium text-zinc-300">
                    {row.label}
                  </span>
                  <span className="block truncate text-[10px] text-zinc-500">
                    {row.hint}
                  </span>
                </span>
                <ListenButton
                  id={id}
                  url={soundUrl(id)}
                  label={`the ${row.label.toLowerCase()} sound`}
                  playing={listening === id}
                />
                <ToggleSwitch
                  checked={effects[row.key]}
                  onChange={(value) =>
                    setEffects(
                      // Switching one on while effects are muted unmutes them.
                      value && !effects.enabled
                        ? { [row.key]: value, enabled: true }
                        : { [row.key]: value },
                    )
                  }
                  label={`${row.label} sound`}
                />
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

export default SoundSection;
