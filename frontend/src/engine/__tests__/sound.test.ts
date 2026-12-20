import { describe, expect, it } from "vitest";
import type { ProjectEDL } from "../../types/edl";
import { normalizeProjectEdl } from "../../types/edl";
import type { PlaybackSpan } from "../playback";
import {
  EFFECT_PACK_IDS,
  MUSIC_BED_IDS,
  SOUND_DEFAULTS,
  SOUND_TABLE,
  bedSoundId,
  buildSoundEvents,
  duckEnvelopeAt,
  effectSoundId,
  effectsAreOn,
  firstEventFrom,
  isSeek,
  loopDrift,
  musicGainAt,
  musicIsOn,
  musicUrl,
  normalizeSound,
  nudgedRate,
  outputDuration,
  soundEventsFor,
  soundUrl,
  sourceToOutput,
  speechIntervals,
  type Interval,
  type SoundDesign,
  type SoundEvent,
} from "../sound";
import vectors from "./sound_vectors.json";

const EPS = 1e-6;

function sound(patch: {
  voice?: Partial<SoundDesign["voice"]>;
  music?: Partial<SoundDesign["music"]>;
  effects?: Partial<SoundDesign["effects"]>;
}): SoundDesign {
  return normalizeSound({
    voice: { ...SOUND_DEFAULTS.voice, ...patch.voice },
    music: { ...SOUND_DEFAULTS.music, ...patch.music },
    effects: { ...SOUND_DEFAULTS.effects, ...patch.effects },
  });
}

const SPED: PlaybackSpan[] = [
  { start: 0, end: 4, speed: 1, muted: false },
  { start: 4, end: 9, speed: 2.5, muted: true },
  { start: 9, end: 12, speed: 1, muted: false },
  { start: 14, end: 20, speed: 1, muted: false },
];

describe("sound settings", () => {
  it("fills in defaults for a project saved before sound existed", () => {
    expect(normalizeSound(undefined)).toEqual(SOUND_DEFAULTS);
    expect(normalizeSound(null)).toEqual(SOUND_DEFAULTS);
    const edl = normalizeProjectEdl({
      projectId: "p",
      style: {},
    } as unknown as ProjectEDL);
    expect(edl.sound).toEqual(SOUND_DEFAULTS);
  });

  it("drops values this version does not know", () => {
    const loaded = normalizeSound({
      voice: { volume: 9, muted: "yes" },
      music: { track: "polka", file: "../../edl.json", volume: Number.NaN, duck: -1 },
      effects: "everything",
    });
    expect(loaded.voice).toEqual({ volume: 1.5, muted: false });
    expect(loaded.music).toEqual({ ...SOUND_DEFAULTS.music, duck: 0 });
    expect(loaded.effects).toEqual(SOUND_DEFAULTS.effects);
  });

  it("keeps a valid upload and every known bed and pack", () => {
    const file = "music-0123abcd.m4a";
    expect(normalizeSound({ music: { track: "upload", file } }).music.file).toBe(file);
    for (const track of MUSIC_BED_IDS) {
      expect(normalizeSound({ music: { track } }).music.track).toBe(track);
    }
    for (const pack of EFFECT_PACK_IDS) {
      expect(normalizeSound({ effects: { pack } }).effects.pack).toBe(pack);
    }
    expect(SOUND_TABLE.beds.map((bed) => bed.id)).toEqual([...MUSIC_BED_IDS]);
    expect(SOUND_TABLE.packs.map((pack) => pack.id)).toEqual([...EFFECT_PACK_IDS]);
  });

  it("knows when music and effects can be heard", () => {
    expect(musicIsOn(sound({}))).toBe(false);
    expect(musicIsOn(sound({ music: { track: "calm" } }))).toBe(true);
    expect(musicIsOn(sound({ music: { track: "calm", muted: true } }))).toBe(false);
    expect(musicIsOn(sound({ music: { track: "calm", volume: 0 } }))).toBe(false);
    expect(musicIsOn(sound({ music: { track: "upload" } }))).toBe(false);
    expect(effectsAreOn(sound({ effects: { enabled: true } }))).toBe(true);
    expect(
      effectsAreOn(
        sound({
          effects: { enabled: true, clicks: false, typing: false, whoosh: false, pop: false },
        }),
      ),
    ).toBe(false);
  });

  it("names the files the export mixes", () => {
    expect(soundUrl(bedSoundId("deep"))).toBe("/api/sounds/bed-deep.wav");
    expect(effectSoundId("crisp", "whoosh")).toBe("fx-crisp-whoosh");
    expect([0, 1, 2, 3].map((v) => effectSoundId("soft", "key", v))).toEqual([
      "fx-soft-key-1",
      "fx-soft-key-2",
      "fx-soft-key-3",
      "fx-soft-key-1",
    ]);
    expect(musicUrl(sound({}), "p 1")).toBeNull();
    expect(musicUrl(sound({ music: { track: "pulse" } }), "p 1")).toBe(
      "/api/sounds/bed-pulse.wav",
    );
    expect(
      musicUrl(sound({ music: { track: "upload", file: "music-0123abcd.m4a" } }), "p 1"),
    ).toBe("/media/p%201/music-0123abcd.m4a");
  });
});

describe("sound schedule parity with the export", () => {
  for (const vector of vectors.events) {
    it(`events: ${vector.name}`, () => {
      const events = buildSoundEvents(
        normalizeSound(vector.sound),
        vector.spans,
        {
          zooms: vector.zooms,
          chapters: vector.chapters,
          pointerEvents: vector.pointerEvents,
          cards: vector.cards,
        },
      );
      expect(events.map((e) => [e.kind, e.variant])).toEqual(
        vector.expected.map((e) => [e.kind, e.variant]),
      );
      events.forEach((event, index) => {
        expect(Math.abs(event.t - vector.expected[index].t)).toBeLessThanOrEqual(EPS);
      });
    });
  }

  for (const vector of vectors.speech) {
    it(`speech: ${vector.name}`, () => {
      const words = vector.words.map((word, index) => ({
        id: `w${index}`,
        text: "word",
        confidence: 1,
        kind: "word" as const,
        cutReason: null,
        ...word,
      }));
      const got = speechIntervals(words, vector.spans);
      expect(got.length).toBe(vector.expected.length);
      got.forEach(([start, end], index) => {
        expect(Math.abs(start - vector.expected[index][0])).toBeLessThanOrEqual(EPS);
        expect(Math.abs(end - vector.expected[index][1])).toBeLessThanOrEqual(EPS);
      });
    });
  }

  for (const vector of vectors.duck) {
    it(`ducking: ${vector.name}`, () => {
      vector.timestamps.forEach((t, index) => {
        const got = duckEnvelopeAt(t, vector.intervals as Interval[]);
        expect(Math.abs(got - vector.expected[index])).toBeLessThanOrEqual(EPS);
      });
    });
  }

  for (const vector of vectors.gain) {
    it(`music gain: ${vector.name}`, () => {
      const design = normalizeSound(vector.sound);
      vector.timestamps.forEach((t, index) => {
        const got = musicGainAt(t, design, vector.total, vector.intervals as Interval[]);
        expect(Math.abs(got - vector.expected[index])).toBeLessThanOrEqual(EPS);
      });
    });
  }
});

describe("sound timeline", () => {
  it("maps source time through cuts and sped-up pauses", () => {
    expect(outputDuration(SPED)).toBeCloseTo(15, 9);
    expect(sourceToOutput(1, SPED)).toBeCloseTo(1, 9);
    expect(sourceToOutput(6, SPED)).toBeNull();
    expect(sourceToOutput(10, SPED)).toBeCloseTo(7, 9);
    expect(sourceToOutput(13, SPED, 0.4)).toBeNull();
    expect(sourceToOutput(13.7, SPED, 0.4)).toBeCloseTo(9, 9);
    expect(sourceToOutput(20, SPED)).toBeNull();
  });

  it("reads the pointer track and cards only when the project has them", () => {
    const base = {
      projectId: "p",
      zoomKeyframes: [{ start: 2, enabled: true }],
      chapters: [{ time: 5, enabled: true }],
      sound: sound({ effects: { enabled: true } }),
    } as unknown as ProjectEDL;
    const spans: PlaybackSpan[] = [{ start: 0, end: 12, speed: 1, muted: false }];
    expect(soundEventsFor(base, spans).map((e) => [e.t, e.kind])).toEqual([
      [2, "whoosh"],
      [5, "pop"],
    ]);
    const extended = {
      ...base,
      zoomKeyframes: [],
      chapters: [],
      pointer: { samples: [[0, 0.5, 0.5]], events: [{ t: 1, kind: "click", x: 0, y: 0 }] },
      cards: [
        { start: 3, duration: 2, enabled: true },
        { start: 8, duration: 2, enabled: false },
      ],
    } as unknown as ProjectEDL;
    expect(soundEventsFor(extended, spans).map((e) => [e.t, e.kind])).toEqual([
      [1, "click"],
      [3, "whoosh"],
    ]);
    expect(soundEventsFor({ ...extended, pointer: null, cards: null } as unknown as ProjectEDL, spans)).toEqual([]);
  });
});

describe("following the playhead", () => {
  const events: SoundEvent[] = [1, 2, 2, 3.5, 7].map((t) => ({
    t,
    kind: "click",
    variant: 0,
  }));

  it("resumes from the first event at or after the playhead", () => {
    expect(firstEventFrom(events, 0)).toBe(0);
    expect(firstEventFrom(events, 1)).toBe(0);
    expect(firstEventFrom(events, 1.01)).toBe(1);
    expect(firstEventFrom(events, 2)).toBe(1);
    expect(firstEventFrom(events, 3.6)).toBe(4);
    expect(firstEventFrom(events, 9)).toBe(5);
    expect(firstEventFrom([], 3)).toBe(0);
  });

  it("tells a seek from a frame of normal playback", () => {
    expect(isSeek(null, 3)).toBe(true);
    expect(isSeek(3, 3.016)).toBe(false);
    expect(isSeek(3, 3.2)).toBe(false);
    expect(isSeek(3, 2.99)).toBe(false);
    expect(isSeek(3, 2.5)).toBe(true);
    expect(isSeek(3, 4)).toBe(true);
  });

  it("measures music drift around the loop seam", () => {
    expect(loopDrift(5, 5.03, 24)).toBeCloseTo(0.03, 9);
    expect(loopDrift(5, 4.9, 24)).toBeCloseTo(-0.1, 9);
    expect(loopDrift(23.98, 24.01, 24)).toBeCloseTo(0.03, 9);
    expect(loopDrift(0.02, 23.99, 24)).toBeCloseTo(-0.03, 9);
    // An hour in, the position is still compared inside one loop.
    expect(loopDrift(3600 % 24, 3600.02, 24)).toBeCloseTo(0.02, 6);
    expect(loopDrift(1, 2, 0)).toBe(0);
  });

  it("closes a small drift with a speed change too small to hear", () => {
    expect(nudgedRate(0)).toBe(1);
    expect(nudgedRate(0.01)).toBe(1);
    expect(nudgedRate(-0.01)).toBe(1);
    // Ahead of the picture: slow down. Behind: speed up.
    expect(nudgedRate(0.05)).toBeCloseTo(0.99, 9);
    expect(nudgedRate(-0.05)).toBeCloseTo(1.01, 9);
    expect(nudgedRate(0.3)).toBeCloseTo(0.98, 9);
    expect(nudgedRate(-0.3)).toBeCloseTo(1.02, 9);
    // A stall of a tenth of a second at a cut is made up within a few seconds.
    let drift = 0.1;
    for (let frame = 0; frame < 60 * 8; frame += 1) drift += (nudgedRate(drift) - 1) / 60;
    expect(Math.abs(drift)).toBeLessThan(0.03);
  });
});
