import type { ProjectEDL, TranscriptWord } from "../types/edl";
import type { PlaybackSpan } from "./playback";
import table from "./sound-design.json";

/**
 * Sound for the preview. The schedule and gain curves here match
 * backend/app/services/sound_mix.py (parity-tested), and the engine plays
 * the files the export mixes, so the preview sounds like the export.
 */

export const MUSIC_BED_IDS = ["calm", "pulse", "bright", "deep"] as const;
export type MusicBedId = (typeof MUSIC_BED_IDS)[number];
export type MusicTrack = "none" | MusicBedId | "upload";
export const EFFECT_PACK_IDS = ["soft", "crisp", "retro"] as const;
export type EffectPack = (typeof EFFECT_PACK_IDS)[number];
export const EFFECT_SWITCHES = ["clicks", "typing", "whoosh", "pop"] as const;
export type EffectSwitch = (typeof EFFECT_SWITCHES)[number];
export type EffectKind = "click" | "key" | "whoosh" | "pop";

export interface VoiceSound {
  volume: number;
  /** A muted voice is left out of the export as well as the preview. */
  muted: boolean;
}

export interface MusicSound {
  track: MusicTrack;
  /** The uploaded file's name inside the project folder. */
  file: string | null;
  volume: number;
  muted: boolean;
  /** How far the music drops under speech: 0 leaves it alone, 1 silences it. */
  duck: number;
  fadeIn: number;
  fadeOut: number;
}

export interface EffectsSound {
  enabled: boolean;
  volume: number;
  pack: EffectPack;
  clicks: boolean;
  typing: boolean;
  whoosh: boolean;
  pop: boolean;
}

export interface SoundDesign {
  voice: VoiceSound;
  music: MusicSound;
  effects: EffectsSound;
}

export interface SoundEvent {
  /** Seconds on the finished video's clock. */
  t: number;
  kind: EffectKind;
  variant: number;
}

export type Interval = [number, number];

export const SOUND_TABLE = table;
export const SOUND_DEFAULTS = table.defaults as unknown as SoundDesign;
export const SOUND_LIMITS = table.limits;
export const MUSIC_BEDS = table.beds as Array<{
  id: MusicBedId;
  label: string;
  hint: string;
}>;
export const EFFECT_PACKS = table.packs as Array<{
  id: EffectPack;
  label: string;
  hint: string;
}>;

const MUSIC_FILE = /^music-[0-9a-f]{8}\.m4a$/;
const KIND_ORDER: Record<EffectKind, number> = { click: 0, key: 1, whoosh: 2, pop: 3 };

function level(value: unknown, fallback: number, high: number): number {
  return typeof value === "number" && Number.isFinite(value)
    ? Math.min(high, Math.max(0, value))
    : fallback;
}

function flag(value: unknown, fallback: boolean): boolean {
  return typeof value === "boolean" ? value : fallback;
}

function section(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object"
    ? (value as Record<string, unknown>)
    : {};
}

/**
 * The sound settings of a project, with defaults for anything an older or
 * damaged EDL is missing and for values this version does not know.
 */
export function normalizeSound(raw: unknown): SoundDesign {
  const sound = section(raw);
  const voice = section(sound.voice);
  const music = section(sound.music);
  const effects = section(sound.effects);
  const defaults = SOUND_DEFAULTS;
  const track = music.track;
  return {
    voice: {
      volume: level(voice.volume, defaults.voice.volume, SOUND_LIMITS.voiceVolume[1]),
      muted: flag(voice.muted, defaults.voice.muted),
    },
    music: {
      track:
        track === "upload" || (MUSIC_BED_IDS as readonly unknown[]).includes(track)
          ? (track as MusicTrack)
          : "none",
      file:
        typeof music.file === "string" && MUSIC_FILE.test(music.file)
          ? music.file
          : null,
      volume: level(music.volume, defaults.music.volume, SOUND_LIMITS.musicVolume[1]),
      muted: flag(music.muted, defaults.music.muted),
      duck: level(music.duck, defaults.music.duck, SOUND_LIMITS.duck[1]),
      fadeIn: level(music.fadeIn, defaults.music.fadeIn, SOUND_LIMITS.fade[1]),
      fadeOut: level(music.fadeOut, defaults.music.fadeOut, SOUND_LIMITS.fade[1]),
    },
    effects: {
      enabled: flag(effects.enabled, defaults.effects.enabled),
      volume: level(effects.volume, defaults.effects.volume, SOUND_LIMITS.effectsVolume[1]),
      pack: (EFFECT_PACK_IDS as readonly unknown[]).includes(effects.pack)
        ? (effects.pack as EffectPack)
        : defaults.effects.pack,
      clicks: flag(effects.clicks, defaults.effects.clicks),
      typing: flag(effects.typing, defaults.effects.typing),
      whoosh: flag(effects.whoosh, defaults.effects.whoosh),
      pop: flag(effects.pop, defaults.effects.pop),
    },
  };
}

export function projectSound(edl: ProjectEDL): SoundDesign {
  return normalizeSound(edl.sound);
}

// --- What plays ---------------------------------------------------------------

export function voiceIsHeard(sound: SoundDesign): boolean {
  return !sound.voice.muted && sound.voice.volume > 0;
}

export function musicIsOn(sound: SoundDesign): boolean {
  const music = sound.music;
  if (music.muted || music.volume <= 0) return false;
  if (music.track === "upload") return Boolean(music.file);
  return music.track !== "none";
}

export function effectsAreOn(sound: SoundDesign): boolean {
  const effects = sound.effects;
  return (
    effects.enabled &&
    effects.volume > 0 &&
    (effects.clicks || effects.typing || effects.whoosh || effects.pop)
  );
}

export function bedSoundId(track: MusicBedId): string {
  return `bed-${track}`;
}

export function effectSoundId(pack: EffectPack, kind: EffectKind, variant = 0): string {
  if (kind === "key") return `fx-${pack}-key-${(variant % table.keyVariants) + 1}`;
  return `fx-${pack}-${kind}`;
}

export function soundUrl(soundId: string): string {
  return `/api/sounds/${soundId}.wav`;
}

/** Where the preview fetches the project's music from, or null with none. */
export function musicUrl(sound: SoundDesign, projectId: string): string | null {
  const music = sound.music;
  if (music.track === "none") return null;
  if (music.track === "upload") {
    return music.file
      ? `/media/${encodeURIComponent(projectId)}/${encodeURIComponent(music.file)}`
      : null;
  }
  return soundUrl(bedSoundId(music.track));
}

// --- Timeline -----------------------------------------------------------------

function spanLength(span: PlaybackSpan): number {
  return Math.max(0, span.end - span.start) / Math.max(1, span.speed);
}

export function outputDuration(spans: PlaybackSpan[]): number {
  return spans.reduce((total, span) => total + spanLength(span), 0);
}

/**
 * Where a source moment lands in the finished video, or null for a moment
 * inside a cut or a sped-up pause. With `snap`, it moves to the start of the
 * next normal stretch when that is close enough.
 */
export function sourceToOutput(
  time: number,
  spans: PlaybackSpan[],
  snap = 0,
): number | null {
  let elapsed = 0;
  for (const span of spans) {
    if (!span.muted) {
      if (span.start <= time && time < span.end) {
        return elapsed + (time - span.start) / Math.max(1, span.speed);
      }
      if (time < span.start) return span.start - time <= snap ? elapsed : null;
    } else if (time < span.start) {
      return null;
    }
    elapsed += spanLength(span);
  }
  return null;
}

/** Stretches of the finished video where someone is speaking. */
export function speechIntervals(
  words: TranscriptWord[],
  spans: PlaybackSpan[],
): Interval[] {
  const pieces: Interval[] = [];
  const kept = words.filter((word) => !word.cut && word.end > word.start);
  let elapsed = 0;
  for (const span of spans) {
    if (!span.muted) {
      for (const word of kept) {
        const start = Math.max(word.start, span.start);
        const end = Math.min(word.end, span.end);
        if (end > start) {
          pieces.push([elapsed + (start - span.start), elapsed + (end - span.start)]);
        }
      }
    }
    elapsed += spanLength(span);
  }
  pieces.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const merged: Interval[] = [];
  for (const [start, end] of pieces) {
    const last = merged[merged.length - 1];
    if (last && start - last[1] <= table.duck.mergeGapSec) {
      last[1] = Math.max(last[1], end);
    } else {
      merged.push([start, end]);
    }
  }
  return merged;
}

// --- Curves -------------------------------------------------------------------

function ease(x: number): number {
  return 0.5 - 0.5 * Math.cos(Math.PI * Math.min(1, Math.max(0, x)));
}

/** How fully the music is ducked at one moment: 0 not at all, 1 fully. */
export function duckEnvelopeAt(time: number, intervals: Interval[]): number {
  const { attackSec, holdSec, releaseSec } = table.duck;
  let value = 0;
  for (const [start, end] of intervals) {
    if (time < start - attackSec || time > end + holdSec + releaseSec) continue;
    let here: number;
    if (time < start) here = ease((time - (start - attackSec)) / attackSec);
    else if (time <= end + holdSec) here = 1;
    else here = ease((end + holdSec + releaseSec - time) / releaseSec);
    value = Math.max(value, here);
  }
  return value;
}

export function fadeAt(
  time: number,
  total: number,
  fadeIn: number,
  fadeOut: number,
): number {
  let value = 1;
  if (fadeIn > 0) value *= ease(time / fadeIn);
  if (fadeOut > 0) value *= ease((total - time) / fadeOut);
  return value;
}

/** The music's gain at one moment: volume, fades and ducking together. */
export function musicGainAt(
  time: number,
  sound: SoundDesign,
  total: number,
  intervals: Interval[],
): number {
  const music = sound.music;
  const duck = voiceIsHeard(sound) ? music.duck * duckEnvelopeAt(time, intervals) : 0;
  return music.volume * fadeAt(time, total, music.fadeIn, music.fadeOut) * (1 - duck);
}

// --- Effects ------------------------------------------------------------------

interface EventSources {
  zooms?: Array<{ start: number; enabled?: boolean }>;
  chapters?: Array<{ time: number; enabled?: boolean }>;
  pointerEvents?: Array<{ t?: unknown; kind?: unknown }>;
  cards?: Array<{ start?: unknown; enabled?: unknown }>;
}

/** Every effect the video plays, in output time, in the order they sound. */
export function buildSoundEvents(
  sound: SoundDesign,
  spans: PlaybackSpan[],
  sources: EventSources,
): SoundEvent[] {
  if (!effectsAreOn(sound)) return [];
  const effects = sound.effects;
  const wanted: Array<[number, EffectKind, number]> = [];
  for (const event of sources.pointerEvents ?? []) {
    if (typeof event?.t !== "number") continue;
    if (event.kind === "click" && effects.clicks) wanted.push([event.t, "click", 0]);
    else if (event.kind === "key" && effects.typing) wanted.push([event.t, "key", 0]);
  }
  if (effects.whoosh) {
    for (const zoom of sources.zooms ?? []) {
      if (zoom.enabled !== false) wanted.push([zoom.start, "whoosh", table.snapSec]);
    }
    for (const card of sources.cards ?? []) {
      if (typeof card?.start === "number" && card.enabled !== false) {
        wanted.push([card.start, "whoosh", table.snapSec]);
      }
    }
  }
  if (effects.pop) {
    for (const chapter of sources.chapters ?? []) {
      if (chapter.enabled !== false) wanted.push([chapter.time, "pop", table.snapSec]);
    }
  }

  const placed: Array<{ t: number; kind: EffectKind }> = [];
  for (const [time, kind, snap] of wanted) {
    const at = sourceToOutput(time, spans, snap);
    if (at !== null) placed.push({ t: at, kind });
  }
  placed.sort((a, b) => a.t - b.t || KIND_ORDER[a.kind] - KIND_ORDER[b.kind]);

  const events: SoundEvent[] = [];
  const last: Partial<Record<EffectKind, number>> = {};
  let keys = 0;
  for (const { t, kind } of placed) {
    const previous = last[kind];
    // Two sounds of one kind on top of each other read as a glitch.
    if (previous !== undefined && t - previous < table.minGapSec[kind]) continue;
    last[kind] = t;
    let variant = 0;
    if (kind === "key") {
      variant = table.keyPattern[keys % table.keyPattern.length];
      keys += 1;
    }
    events.push({ t, kind, variant });
  }
  return events;
}

/** The effect schedule for a project, reading the optional pointer track and cards. */
export function soundEventsFor(edl: ProjectEDL, spans: PlaybackSpan[]): SoundEvent[] {
  const extra = edl as unknown as {
    pointer?: { events?: EventSources["pointerEvents"] } | null;
    cards?: EventSources["cards"] | null;
  };
  return buildSoundEvents(projectSound(edl), spans, {
    zooms: edl.zoomKeyframes,
    chapters: edl.chapters,
    pointerEvents: extra.pointer?.events ?? [],
    cards: extra.cards ?? [],
  });
}

/** Index of the first event at or after a time, where playback resumes from. */
export function firstEventFrom(events: SoundEvent[], time: number): number {
  let low = 0;
  let high = events.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (events[mid].t < time) low = mid + 1;
    else high = mid;
  }
  return low;
}

/** True when the playhead moved in a way normal playback never does. */
export function isSeek(previous: number | null, time: number): boolean {
  return previous === null || time < previous - 0.05 || time > previous + 0.5;
}

/** Shortest distance between two positions in a loop of the given length. */
export function loopDrift(expected: number, actual: number, length: number): number {
  if (length <= 0) return 0;
  const diff = (((actual - expected) % length) + length) % length;
  return diff > length / 2 ? diff - length : diff;
}

// --- Engine -------------------------------------------------------------------

const LOOKAHEAD_SEC = 0.06;
// The video stalls for a moment at every cut it skips, so the music runs
// ahead a little each time. Small drift is pulled back by playing the music
// up to 2% slower or faster, which is not heard as a pitch change. Past the
// limit the music restarts at the right place.
const DRIFT_IGNORED_SEC = 0.012;
const DRIFT_LIMIT_SEC = 0.35;
const DRIFT_CATCH_UP_SEC = 5;
const MAX_NUDGE = 0.02;
const SWAP_FADE_SEC = 0.03;
const GAIN_SMOOTHING_SEC = 0.015;

export interface SoundPlan {
  sound: SoundDesign;
  musicUrl: string | null;
  /** True for an uploaded track, whose ends are faded so it can repeat. */
  musicIsUpload: boolean;
  events: SoundEvent[];
  /** Speech stretches the music ducks under; empty when there is no voice. */
  intervals: Interval[];
  total: number;
}

interface PlayingMusic {
  url: string;
  source: AudioBufferSourceNode;
  gain: GainNode;
  /** Where the music is in its loop, as of `at` on the audio clock. */
  position: number;
  at: number;
  rate: number;
  length: number;
}

/**
 * The speed to play the music at so it closes a small drift from the
 * playhead: 1 when in step, a touch slower when ahead, faster when behind.
 */
export function nudgedRate(drift: number): number {
  if (Math.abs(drift) <= DRIFT_IGNORED_SEC) return 1;
  const nudge = Math.min(MAX_NUDGE, Math.max(-MAX_NUDGE, drift / DRIFT_CATCH_UP_SEC));
  return 1 - nudge;
}

type ContextClass = typeof AudioContext;

function contextClass(): ContextClass | null {
  if (typeof window === "undefined") return null;
  const scope = window as unknown as {
    AudioContext?: ContextClass;
    webkitAudioContext?: ContextClass;
  };
  return scope.AudioContext ?? scope.webkitAudioContext ?? null;
}

/**
 * Plays music and effects beside the video element.
 *
 * The video's clock is the only clock: every frame the hook reports where
 * the playhead is on the output timeline and the engine follows, restarting
 * the music when it has drifted. Nothing is created before `unlock`, which
 * runs from a click or key press.
 */
export class SoundEngine {
  private ctx: AudioContext | null = null;
  private master: GainNode | null = null;
  private musicBus: GainNode | null = null;
  private effectsBus: GainNode | null = null;
  private files = new Map<string, Promise<ArrayBuffer>>();
  private buffers = new Map<string, AudioBuffer>();
  private decoding = new Set<string>();
  private routed = new WeakMap<HTMLMediaElement, GainNode>();
  private plan: SoundPlan | null = null;
  private music: PlayingMusic | null = null;
  private ringing = new Set<AudioBufferSourceNode>();
  private audition: { id: string; source: AudioBufferSourceNode; gain: GainNode } | null =
    null;
  private auditionListeners = new Set<(id: string | null) => void>();
  private lastTime: number | null = null;
  private nextEvent = 0;
  private silenced = false;

  /** Create or resume the audio context. Call from a user gesture. */
  unlock(): boolean {
    if (!this.ctx) {
      const Context = contextClass();
      if (!Context) return false;
      this.ctx = new Context();
      this.master = this.ctx.createGain();
      this.master.connect(this.ctx.destination);
      this.musicBus = this.ctx.createGain();
      this.musicBus.gain.value = 0;
      this.musicBus.connect(this.master);
      this.effectsBus = this.ctx.createGain();
      this.effectsBus.connect(this.master);
    }
    if (this.ctx.state === "suspended") void this.ctx.resume().catch(() => undefined);
    return true;
  }

  /** Download a sound ahead of time. Starts no audio. */
  prefetch(url: string): void {
    if (this.files.has(url)) return;
    const request = fetch(url, { credentials: "include" }).then((response) => {
      if (!response.ok) throw new Error(`sound ${response.status}`);
      return response.arrayBuffer();
    });
    // A failed download is retried the next time the sound is wanted.
    request.catch(() => this.files.delete(url));
    this.files.set(url, request);
  }

  private buffer(url: string, upload = false): AudioBuffer | null {
    const ready = this.buffers.get(url);
    if (ready) return ready;
    const ctx = this.ctx;
    if (!ctx || this.decoding.has(url)) return null;
    this.prefetch(url);
    this.decoding.add(url);
    void this.files
      .get(url)
      ?.then((bytes) => ctx.decodeAudioData(bytes.slice(0)))
      .then((decoded) => {
        if (upload) softenSeam(decoded);
        this.buffers.set(url, decoded);
      })
      .catch(() => undefined)
      .finally(() => this.decoding.delete(url));
    return null;
  }

  setPlan(plan: SoundPlan | null): void {
    const previous = this.plan;
    this.plan = plan;
    if (!plan) {
      this.stop();
      return;
    }
    if (plan.musicUrl && musicIsOn(plan.sound)) this.prefetch(plan.musicUrl);
    for (const event of plan.events) {
      this.prefetch(soundUrl(effectSoundId(plan.sound.effects.pack, event.kind, event.variant)));
    }
    if (previous?.events !== plan.events && this.lastTime !== null) {
      this.nextEvent = firstEventFrom(plan.events, this.lastTime);
    }
  }

  /** Silence music and effects without touching the plan (the player's mute). */
  setSilenced(silenced: boolean): void {
    this.silenced = silenced;
    if (this.master && this.ctx) {
      this.master.gain.setTargetAtTime(silenced ? 0 : 1, this.ctx.currentTime, 0.01);
    }
  }

  /**
   * Follow the playhead. `time` is on the output timeline and `rate` is the
   * preview speed, 1 for normal playback.
   */
  tick(time: number, rate: number): void {
    const ctx = this.ctx;
    const plan = this.plan;
    if (!ctx || !plan || !this.musicBus || !this.effectsBus) return;
    if (this.audition) this.stopAudition();
    const now = ctx.currentTime;
    const sought = isSeek(this.lastTime, time);
    if (sought) {
      this.stopEffects();
      this.nextEvent = firstEventFrom(plan.events, time);
    }
    this.lastTime = time;

    this.followMusic(plan, time, rate, now, sought);

    this.effectsBus.gain.value = effectsAreOn(plan.sound) ? plan.sound.effects.volume : 0;
    while (
      this.nextEvent < plan.events.length &&
      plan.events[this.nextEvent].t <= time + LOOKAHEAD_SEC * rate
    ) {
      const event = plan.events[this.nextEvent];
      this.nextEvent += 1;
      const clip = this.buffer(
        soundUrl(effectSoundId(plan.sound.effects.pack, event.kind, event.variant)),
      );
      if (!clip) continue;
      const source = ctx.createBufferSource();
      source.buffer = clip;
      source.connect(this.effectsBus);
      source.onended = () => this.ringing.delete(source);
      this.ringing.add(source);
      source.start(now + Math.max(0, (event.t - time) / Math.max(0.1, rate)));
    }
  }

  private followMusic(
    plan: SoundPlan,
    time: number,
    rate: number,
    now: number,
    sought: boolean,
  ): void {
    const ctx = this.ctx;
    const bus = this.musicBus;
    if (!ctx || !bus) return;
    const url = plan.musicUrl;
    if (!url || !musicIsOn(plan.sound)) {
      this.stopMusic();
      return;
    }
    const clip = this.buffer(url, plan.musicIsUpload);
    if (!clip) return;
    const target = musicGainAt(time, plan.sound, plan.total, plan.intervals);
    const expected = time % clip.duration;
    const playing = this.music;
    let restart = !playing || playing.url !== url || sought;
    if (playing && !restart) {
      playing.position += (now - playing.at) * playing.rate;
      playing.at = now;
      // At another preview speed the music plays on at its own pace.
      const inStep = Math.abs(rate - 1) < 0.001;
      const drift = inStep ? loopDrift(expected, playing.position, playing.length) : 0;
      restart = Math.abs(drift) > DRIFT_LIMIT_SEC;
      const wanted = restart ? 1 : nudgedRate(drift);
      if (wanted !== playing.rate) {
        playing.rate = wanted;
        playing.source.playbackRate.setValueAtTime(wanted, now);
      }
    }
    if (restart) {
      this.stopMusic();
      const gain = ctx.createGain();
      gain.gain.setValueAtTime(0, now);
      gain.gain.linearRampToValueAtTime(1, now + SWAP_FADE_SEC);
      gain.connect(bus);
      const source = ctx.createBufferSource();
      source.buffer = clip;
      source.loop = true;
      source.connect(gain);
      source.start(now, expected);
      this.music = {
        url,
        source,
        gain,
        position: expected,
        at: now,
        rate: 1,
        length: clip.duration,
      };
      bus.gain.setValueAtTime(target, now);
    } else {
      bus.gain.setTargetAtTime(target, now, GAIN_SMOOTHING_SEC);
    }
  }

  private stopMusic(): void {
    const playing = this.music;
    const ctx = this.ctx;
    this.music = null;
    if (!playing || !ctx) return;
    const now = ctx.currentTime;
    playing.gain.gain.cancelScheduledValues(now);
    playing.gain.gain.setValueAtTime(playing.gain.gain.value, now);
    playing.gain.gain.linearRampToValueAtTime(0, now + SWAP_FADE_SEC);
    try {
      playing.source.stop(now + SWAP_FADE_SEC + 0.005);
    } catch {
      // Already stopped.
    }
  }

  private stopEffects(): void {
    for (const source of this.ringing) {
      try {
        source.stop();
      } catch {
        // Already stopped.
      }
    }
    this.ringing.clear();
  }

  /** Stop everything that is sounding. The plan and downloads stay. */
  stop(): void {
    this.stopMusic();
    this.stopEffects();
    this.lastTime = null;
  }

  /**
   * Apply the voice level to the video element. Levels above 1 need a gain
   * node, which is added once the audio context exists; until then the
   * element plays at full volume.
   */
  applyVoice(video: HTMLMediaElement, volume: number): void {
    const routed = this.routed.get(video);
    if (routed && this.ctx) {
      if (Math.abs(routed.gain.value - volume) > 0.001) {
        routed.gain.setValueAtTime(volume, this.ctx.currentTime);
      }
      return;
    }
    if (volume > 1 && this.ctx && this.ctx.state === "running") {
      try {
        const gain = this.ctx.createGain();
        gain.gain.value = volume;
        this.ctx.createMediaElementSource(video).connect(gain);
        gain.connect(this.ctx.destination);
        this.routed.set(video, gain);
        video.volume = 1;
        return;
      } catch {
        // The element stays on its own output at full volume.
      }
    }
    const next = Math.min(1, Math.max(0, volume));
    if (Math.abs(video.volume - next) > 0.001) video.volume = next;
  }

  /** Play one sound for the listen buttons. A second call on the same id stops it. */
  listen(id: string, url: string, gain: number): void {
    if (!this.unlock() || !this.ctx || !this.master) return;
    const same = this.audition?.id === id;
    this.stopAudition();
    if (same) return;
    const ctx = this.ctx;
    const master = this.master;
    this.prefetch(url);
    this.setAudition(id);
    const wanted = id;
    void this.files
      .get(url)
      ?.then((bytes) => this.buffers.get(url) ?? ctx.decodeAudioData(bytes.slice(0)))
      .then((clip) => {
        this.buffers.set(url, clip);
        if (this.auditionId !== wanted || this.audition) return;
        const node = ctx.createGain();
        node.gain.setValueAtTime(0, ctx.currentTime);
        node.gain.linearRampToValueAtTime(gain, ctx.currentTime + SWAP_FADE_SEC);
        node.connect(master);
        const source = ctx.createBufferSource();
        source.buffer = clip;
        source.connect(node);
        source.onended = () => {
          if (this.audition?.source === source) {
            this.audition = null;
            this.setAudition(null);
          }
        };
        this.audition = { id, source, gain: node };
        source.start();
      })
      .catch(() => {
        if (this.auditionId === wanted) this.setAudition(null);
      });
  }

  private auditionId: string | null = null;

  private setAudition(id: string | null): void {
    this.auditionId = id;
    for (const listener of this.auditionListeners) listener(id);
  }

  stopAudition(): void {
    const playing = this.audition;
    this.audition = null;
    if (playing && this.ctx) {
      const now = this.ctx.currentTime;
      playing.gain.gain.cancelScheduledValues(now);
      playing.gain.gain.setValueAtTime(playing.gain.gain.value, now);
      playing.gain.gain.linearRampToValueAtTime(0, now + SWAP_FADE_SEC);
      playing.source.onended = null;
      try {
        playing.source.stop(now + SWAP_FADE_SEC + 0.005);
      } catch {
        // Already stopped.
      }
    }
    if (this.auditionId !== null) this.setAudition(null);
  }

  /** Be told which sound the listen buttons are playing, or null. */
  onAudition(listener: (id: string | null) => void): () => void {
    this.auditionListeners.add(listener);
    return () => this.auditionListeners.delete(listener);
  }
}

/** Fade both ends of an uploaded track so it can repeat without a click. */
function softenSeam(clip: AudioBuffer): void {
  const count = Math.min(
    Math.floor(table.seamFadeSec * clip.sampleRate),
    Math.floor(clip.length / 2),
  );
  for (let channel = 0; channel < clip.numberOfChannels; channel += 1) {
    const data = clip.getChannelData(channel);
    for (let i = 0; i < count; i += 1) {
      const gain = ease(i / count);
      data[i] *= gain;
      data[data.length - 1 - i] *= gain;
    }
  }
}

/** One engine for the app, so a video element is only ever routed once. */
export const soundEngine = new SoundEngine();
