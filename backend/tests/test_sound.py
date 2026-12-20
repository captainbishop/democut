from __future__ import annotations

import io
import json
import shutil
import subprocess
import uuid
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import DATA_DIR, app
from app.models import (
    ChapterMarker,
    CutSegment,
    ProjectEDL,
    SourceMedia,
    TranscriptWord,
    ZoomKeyframe,
)
from app.services import renderer, sound_design, sound_mix
from app.services.analyzer import PlaybackSpan, compute_playback_spans
from app.services.ffmpeg_utils import resolve_ffmpeg
from app.services.renderer import render_project
from app.services.sound_design import (
    BED_IDS,
    BED_RMS,
    LIMITER_CEILING,
    PACK_IDS,
    SAMPLE_RATE,
    bed_sound_id,
    effect_sound_id,
    load_sound,
    sound_ids,
    sound_path,
    synthesize,
)
from app.services.sound_mix import (
    build_sound_events,
    duck_envelope,
    duck_envelope_at,
    limit,
    loop_to_length,
    mix_export_audio,
    mix_tracks,
    music_gain_at,
    music_gain_curve,
    soften_seam,
    sound_changes_export,
    sound_events_for,
    source_to_output,
    speech_intervals,
)
from app.sound_models import SoundDesign

ENGINE_DIR = Path(__file__).resolve().parents[2] / "frontend" / "src" / "engine"
TABLE = json.loads((ENGINE_DIR / "sound-design.json").read_text(encoding="utf-8"))
VECTORS = json.loads(
    (ENGINE_DIR / "__tests__" / "sound_vectors.json").read_text(encoding="utf-8")
)
EPS = 1e-6
SR = SAMPLE_RATE


def _source(duration: float = 12.0, has_audio: bool = True) -> SourceMedia:
    return SourceMedia(
        filename="demo.mp4",
        width=320,
        height=180,
        fps=30.0,
        duration=duration,
        hasAudio=has_audio,
    )


def _spans(raw: list[dict]) -> list[PlaybackSpan]:
    return [PlaybackSpan(**span) for span in raw]


def _rms(samples: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))


def _spectrum(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    power = np.abs(np.fft.rfft(samples.mean(axis=1))) ** 2
    return np.fft.rfftfreq(samples.shape[0], 1.0 / SR), power


def _centroid(samples: np.ndarray) -> float:
    freqs, power = _spectrum(samples)
    return float((freqs * power).sum() / power.sum())


# --- Models ---------------------------------------------------------------------


def test_edl_saved_before_sound_existed_loads_with_the_defaults() -> None:
    old = {"projectId": "p", "source": _source().model_dump()}
    edl = ProjectEDL.model_validate(old)
    assert edl.sound == SoundDesign()
    assert edl.sound.model_dump() == TABLE["defaults"]
    assert ProjectEDL.model_validate({**old, "sound": None}).sound == SoundDesign()


def test_sound_values_this_version_does_not_know_fall_back() -> None:
    edl = ProjectEDL.model_validate(
        {
            "projectId": "p",
            "source": _source().model_dump(),
            "sound": {
                "voice": {"volume": 9, "muted": True},
                "music": {
                    "track": "polka",
                    "file": "../../etc/passwd",
                    "volume": "loud",
                    "duck": -3,
                    "fadeIn": 99,
                },
                "effects": "all of them",
            },
        }
    )
    assert edl.sound.voice.volume == 1.5 and edl.sound.voice.muted
    music = edl.sound.music
    assert (music.track, music.file, music.volume, music.duck, music.fadeIn) == (
        "none",
        None,
        0.25,
        0.0,
        10.0,
    )
    assert edl.sound.effects == SoundDesign().effects


def test_default_sound_leaves_the_export_alone() -> None:
    assert not sound_changes_export(SoundDesign())
    # Settings with nothing to play change nothing either.
    assert not sound_changes_export(SoundDesign(music={"volume": 0.9, "duck": 1.0}))
    assert not sound_changes_export(SoundDesign(music={"track": "calm", "muted": True}))
    assert not sound_changes_export(SoundDesign(music={"track": "upload"}))
    assert not sound_changes_export(SoundDesign(effects={"enabled": True, "volume": 0}))


@pytest.mark.parametrize(
    "sound",
    [
        {"voice": {"muted": True}},
        {"voice": {"volume": 0.8}},
        {"music": {"track": "calm"}},
        {"music": {"track": "upload", "file": "music-0123abcd.m4a"}},
        {"effects": {"enabled": True}},
    ],
    ids=["voice muted", "voice level", "music bed", "uploaded music", "effects"],
)
def test_sound_that_can_be_heard_changes_the_export(sound: dict) -> None:
    assert sound_changes_export(SoundDesign(**sound))


def test_sound_table_matches_the_frontend_table() -> None:
    assert sound_design.SOUND_DEFAULTS == TABLE["defaults"]
    assert sound_design.SOUND_LIMITS == TABLE["limits"]
    assert sound_design.MUSIC_BEDS == TABLE["beds"]
    assert sound_design.EFFECT_PACKS == TABLE["packs"]
    assert sound_design.KEY_VARIANTS == TABLE["keyVariants"]
    assert sound_design.KEY_PATTERN == TABLE["keyPattern"]
    assert sound_design.DUCK == TABLE["duck"]
    assert sound_design.MIN_GAP_SEC == TABLE["minGapSec"]
    assert sound_design.SNAP_SEC == TABLE["snapSec"]
    assert sound_design.SEAM_FADE_SEC == TABLE["seamFadeSec"]
    assert sound_design.LIMITER_CEILING == TABLE["limiterCeiling"]
    assert set(TABLE["keyPattern"]) == set(range(TABLE["keyVariants"]))


# --- Synthesis ------------------------------------------------------------------


@pytest.fixture(scope="module")
def beds() -> dict[str, np.ndarray]:
    return {track: synthesize(bed_sound_id(track)) for track in BED_IDS}


def test_every_sound_is_listed_once() -> None:
    ids = sound_ids()
    assert len(ids) == len(set(ids)) == 4 + 3 * 6
    assert ids[:4] == ("bed-calm", "bed-pulse", "bed-bright", "bed-deep")
    with pytest.raises(KeyError):
        synthesize("bed-polka")
    with pytest.raises(KeyError):
        synthesize("fx-soft-key-4")


@pytest.mark.parametrize("track", BED_IDS)
def test_bed_is_the_same_every_time(track: str, beds: dict[str, np.ndarray]) -> None:
    assert np.array_equal(synthesize(bed_sound_id(track)), beds[track])


@pytest.mark.parametrize("track", BED_IDS)
def test_bed_is_level_and_never_clips(track: str, beds: dict[str, np.ndarray]) -> None:
    bed = beds[track]
    assert bed.dtype == np.float32 and bed.ndim == 2 and bed.shape[1] == 2
    assert 16.0 <= bed.shape[0] / SR <= 32.0
    assert float(np.max(np.abs(bed))) < 0.62
    assert abs(20 * np.log10(_rms(bed) / BED_RMS)) < 0.1
    assert abs(float(bed.mean())) < 1e-4
    # No half second is much louder or quieter than the rest.
    half = SR // 2
    windows = [_rms(bed[i : i + half]) for i in range(0, bed.shape[0] - half, half)]
    assert 20 * np.log10(max(windows) / min(windows)) < 8.0


@pytest.mark.parametrize("track", BED_IDS)
def test_bed_loops_without_a_click(track: str, beds: dict[str, np.ndarray]) -> None:
    bed = beds[track].astype(np.float64)
    steps = np.abs(np.diff(bed, axis=0))
    seam = float(np.max(np.abs(bed[0] - bed[-1])))
    assert seam <= float(np.percentile(steps, 99.9))
    # The curve carries on across the seam as smoothly as anywhere else.
    joined = np.concatenate([bed[-3:], bed[:3]])
    bend = float(np.max(np.abs(np.diff(joined, n=2, axis=0))))
    assert bend <= float(np.max(np.abs(np.diff(bed, n=2, axis=0))))


def test_beds_sit_where_they_are_meant_to(beds: dict[str, np.ndarray]) -> None:
    centroid = {track: _centroid(bed) for track, bed in beds.items()}
    assert centroid["deep"] < 200 < centroid["calm"] < 400
    assert 200 < centroid["pulse"] < 400
    assert 500 < centroid["bright"] < 1200
    for bed in beds.values():
        freqs, power = _spectrum(bed)
        # Nothing harsh: under a millionth of the energy sits above 8 kHz.
        assert power[freqs > 8000].sum() / power.sum() < 1e-6


@pytest.mark.parametrize("sound_id", [sid for sid in sound_ids() if sid.startswith("fx-")])
def test_effect_is_short_clean_and_repeatable(sound_id: str) -> None:
    clip = synthesize(sound_id)
    assert clip.dtype == np.float32 and clip.shape[1] == 2
    assert 0.02 <= clip.shape[0] / SR <= 0.6
    assert 0.1 < float(np.max(np.abs(clip))) <= 0.5 + 1e-6
    assert float(np.max(np.abs(clip[0]))) < 1e-3
    assert float(np.max(np.abs(clip[-1]))) < 1e-3
    assert np.array_equal(clip, synthesize(sound_id))
    freqs, power = _spectrum(clip)
    assert power[freqs > 10000].sum() / power.sum() < 0.02


@pytest.mark.parametrize("kind", ["click", "key", "whoosh", "pop"])
def test_packs_differ_audibly(kind: str) -> None:
    centroids = sorted(
        _centroid(synthesize(effect_sound_id(pack, kind))) for pack in PACK_IDS
    )
    assert centroids[1] / centroids[0] > 1.25 or centroids[2] / centroids[1] > 1.25
    assert len({round(c) for c in centroids}) == 3


@pytest.mark.parametrize("pack", PACK_IDS)
def test_key_variants_are_three_different_sounds(pack: str) -> None:
    keys = [synthesize(effect_sound_id(pack, "key", v)) for v in range(3)]
    assert effect_sound_id(pack, "key", 3) == effect_sound_id(pack, "key", 0)
    for a, b in ((0, 1), (0, 2), (1, 2)):
        assert keys[a].shape == keys[b].shape
        assert not np.allclose(keys[a], keys[b], atol=1e-3)
    centroids = [_centroid(key) for key in keys]
    assert max(centroids) / min(centroids) < 1.5


def test_sounds_are_cached_on_disk_and_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMOCUT_SOUND_CACHE_DIR", str(tmp_path))
    sound_id = effect_sound_id("soft", "whoosh")
    path = sound_path(sound_id)
    assert path.parent == tmp_path and path.is_file()
    with wave.open(str(path), "rb") as handle:
        assert (handle.getnchannels(), handle.getsampwidth(), handle.getframerate()) == (
            2,
            2,
            SR,
        )
    written = path.stat().st_mtime_ns
    assert sound_path(sound_id).stat().st_mtime_ns == written
    assert not list(tmp_path.glob("*.tmp"))
    loaded = load_sound(sound_id)
    assert np.allclose(loaded, synthesize(sound_id), atol=1.0 / 32000)
    resampled = load_sound(sound_id, 44100)
    assert resampled.shape[0] == round(loaded.shape[0] * 44100 / SR)
    with pytest.raises(KeyError):
        sound_path("../../edl")


# --- Schedule and curves, shared with the preview --------------------------------


@pytest.mark.parametrize("vector", VECTORS["events"], ids=[v["name"] for v in VECTORS["events"]])
def test_event_schedule_parity_with_frontend(vector: dict) -> None:
    events = build_sound_events(
        SoundDesign(**vector["sound"]),
        _spans(vector["spans"]),
        zooms=vector["zooms"],
        chapters=vector["chapters"],
        pointer_events=vector["pointerEvents"],
        cards=vector["cards"],
    )
    assert [(e["kind"], e["variant"]) for e in events] == [
        (e["kind"], e["variant"]) for e in vector["expected"]
    ]
    for got, expected in zip(events, vector["expected"]):
        assert abs(got["t"] - expected["t"]) <= EPS


@pytest.mark.parametrize("vector", VECTORS["speech"], ids=[v["name"] for v in VECTORS["speech"]])
def test_speech_interval_parity_with_frontend(vector: dict) -> None:
    words = [SimpleNamespace(**word) for word in vector["words"]]
    got = speech_intervals(words, _spans(vector["spans"]))
    assert len(got) == len(vector["expected"])
    for (start, end), (exp_start, exp_end) in zip(got, vector["expected"]):
        assert abs(start - exp_start) <= EPS and abs(end - exp_end) <= EPS


@pytest.mark.parametrize("vector", VECTORS["duck"], ids=[v["name"] for v in VECTORS["duck"]])
def test_duck_envelope_parity_with_frontend(vector: dict) -> None:
    intervals = [tuple(interval) for interval in vector["intervals"]]
    for t, expected in zip(vector["timestamps"], vector["expected"]):
        assert abs(duck_envelope_at(t, intervals) - expected) <= EPS, f"t={t}"


@pytest.mark.parametrize("vector", VECTORS["gain"], ids=[v["name"] for v in VECTORS["gain"]])
def test_music_gain_parity_with_frontend(vector: dict) -> None:
    sound = SoundDesign(**vector["sound"])
    intervals = [tuple(interval) for interval in vector["intervals"]]
    for t, expected in zip(vector["timestamps"], vector["expected"]):
        got = music_gain_at(t, sound, vector["total"], intervals)
        assert abs(got - expected) <= EPS, f"t={t}"


def test_duck_envelope_dips_before_speech_and_recovers_slowly() -> None:
    intervals = [(2.0, 3.0)]
    attack, hold, release = (TABLE["duck"][k] for k in ("attackSec", "holdSec", "releaseSec"))
    assert duck_envelope_at(2.0 - attack - 0.01, intervals) == 0.0
    assert duck_envelope_at(2.0 - attack / 2, intervals) == pytest.approx(0.5)
    assert duck_envelope_at(2.0, intervals) == 1.0
    assert duck_envelope_at(3.0 + hold, intervals) == 1.0
    assert duck_envelope_at(3.0 + hold + release / 2, intervals) == pytest.approx(0.5)
    assert duck_envelope_at(3.0 + hold + release + 0.01, intervals) == 0.0
    assert release > 2 * attack


def test_sampled_curves_match_the_per_moment_ones() -> None:
    sound = SoundDesign(music={"track": "calm", "volume": 0.5, "fadeIn": 1.5, "fadeOut": 2.0})
    intervals = [(1.0, 2.0), (2.9, 3.4), (6.0, 6.2)]
    frames = 8 * 1000
    envelope = duck_envelope(intervals, frames, 1000)
    curve = music_gain_curve(sound, intervals, frames, 1000)
    for index in range(0, frames, 37):
        t = index / 1000
        assert abs(float(envelope[index]) - duck_envelope_at(t, intervals)) < 1e-5
        assert abs(float(curve[index]) - music_gain_at(t, sound, 8.0, intervals)) < 1e-5
    # No step anywhere: the gain never moves more than a little per millisecond.
    assert float(np.max(np.abs(np.diff(curve)))) < 0.01


def test_source_time_maps_through_cuts_and_sped_up_pauses() -> None:
    spans = compute_playback_spans(
        20.0,
        [
            CutSegment(id="a", start=4.0, end=9.0, reason="silence"),
            CutSegment(id="b", start=12.0, end=14.0, reason="manual"),
        ],
        "speedup",
        2.5,
    )
    assert [(s.start, s.end, s.speed, s.muted) for s in spans] == [
        (0.0, 4.0, 1.0, False),
        (4.0, 9.0, 2.5, True),
        (9.0, 12.0, 1.0, False),
        (14.0, 20.0, 1.0, False),
    ]
    assert sound_mix.output_duration(spans) == pytest.approx(15.0)
    assert source_to_output(1.0, spans) == pytest.approx(1.0)
    assert source_to_output(6.0, spans) is None
    assert source_to_output(10.0, spans) == pytest.approx(7.0)
    assert source_to_output(13.0, spans) is None
    assert source_to_output(13.0, spans, snap=0.4) is None
    assert source_to_output(13.7, spans, snap=0.4) == pytest.approx(9.0)
    assert source_to_output(15.0, spans) == pytest.approx(10.0)
    assert source_to_output(20.0, spans) is None


def test_schedule_reads_the_pointer_track_and_cards_only_when_present() -> None:
    edl = ProjectEDL(
        projectId="p",
        source=_source(),
        zoomKeyframes=[ZoomKeyframe(id="z", start=2.0, end=4.0)],
        chapters=[ChapterMarker(id="c", time=5.0, title="Build")],
        sound=SoundDesign(effects={"enabled": True}),
    )
    spans = compute_playback_spans(12.0, [], "cut", 2.5)
    assert [(e["t"], e["kind"]) for e in sound_events_for(edl, spans)] == [
        (2.0, "whoosh"),
        (5.0, "pop"),
    ]
    with_extras = SimpleNamespace(
        sound=edl.sound,
        zoomKeyframes=[],
        chapters=[],
        pointer={"samples": [[0.0, 0.5, 0.5]], "events": [{"t": 1.0, "kind": "click", "x": 0, "y": 0}]},
        cards=[
            {"start": 3.0, "duration": 2.0, "enabled": True},
            {"start": 8.0, "duration": 2.0, "enabled": False},
        ],
    )
    assert [(e["t"], e["kind"]) for e in sound_events_for(with_extras, spans)] == [
        (1.0, "click"),
        (3.0, "whoosh"),
    ]


# --- The mixer ------------------------------------------------------------------


def _first_sound(track: np.ndarray, threshold: float = 1e-4) -> int:
    return int(np.argmax(np.abs(track).max(axis=1) > threshold))


def test_effects_land_at_their_output_times_and_never_in_a_cut() -> None:
    sound = SoundDesign(effects={"enabled": True, "volume": 1.0})
    spans = _spans(
        [
            {"start": 0.0, "end": 2.0, "speed": 1.0, "muted": False},
            {"start": 2.0, "end": 4.5, "speed": 2.5, "muted": True},
            {"start": 6.0, "end": 9.0, "speed": 1.0, "muted": False},
        ]
    )
    events = build_sound_events(
        sound,
        spans,
        pointer_events=[
            {"t": 1.0, "kind": "click"},
            {"t": 3.0, "kind": "click"},
            {"t": 5.0, "kind": "click"},
            {"t": 7.0, "kind": "click"},
        ],
    )
    assert [e["t"] for e in events] == [1.0, 4.0]
    click = synthesize(effect_sound_id("soft", "click"))
    frames = int(6.0 * SR)
    mix = mix_tracks(
        sound, frames, SR, events=events, effects={effect_sound_id("soft", "click"): click}
    )
    lead = _first_sound(click)
    for at in (1.0, 4.0):
        start = int(at * SR)
        assert np.allclose(mix[start : start + click.shape[0]], click, atol=1e-6)
        assert _first_sound(mix[start - 100 : start + click.shape[0]]) == 100 + lead
    silent = np.ones(frames, dtype=bool)
    for at in (1.0, 4.0):
        silent[int(at * SR) : int(at * SR) + click.shape[0]] = False
    assert float(np.max(np.abs(mix[silent]))) == 0.0


def test_music_ducks_under_speech_and_fades_at_both_ends() -> None:
    sound = SoundDesign(music={"track": "calm", "volume": 0.5, "duck": 0.6})
    frames = 12 * SR
    steady = np.ones((SR, 2), dtype=np.float32)
    voice = np.zeros((frames, 2), dtype=np.float32)
    mix = mix_tracks(sound, frames, SR, voice=voice, music=steady, intervals=[(4.0, 6.0)])
    level = mix[:, 0]
    assert level[0] == 0.0 and level[-1] < 1e-3
    assert level[int(0.5 * SR)] == pytest.approx(0.25, abs=1e-3)
    assert level[int(2.5 * SR)] == pytest.approx(0.5, abs=1e-4)
    assert level[int(5.0 * SR)] == pytest.approx(0.5 * (1 - 0.6), abs=1e-4)
    assert level[int(8.5 * SR)] == pytest.approx(0.5, abs=1e-4)
    assert level[int(11.0 * SR)] == pytest.approx(0.25, abs=1e-3)
    assert np.array_equal(mix[:, 0], mix[:, 1])


def test_music_does_not_duck_for_a_voice_nobody_hears() -> None:
    sound = SoundDesign(
        voice={"muted": True}, music={"track": "calm", "volume": 0.5, "fadeIn": 0, "fadeOut": 0}
    )
    steady = np.ones((SR, 2), dtype=np.float32)
    voice = np.full((4 * SR, 2), 0.3, dtype=np.float32)
    mix = mix_tracks(sound, 4 * SR, SR, voice=voice, music=steady, intervals=[(1.0, 3.0)])
    assert np.allclose(mix, 0.5)


def test_voice_volume_and_mute_apply() -> None:
    voice = np.full((SR, 2), 0.2, dtype=np.float32)
    louder = mix_tracks(SoundDesign(voice={"volume": 1.5}), SR, SR, voice=voice)
    assert np.allclose(louder, 0.3)
    muted = mix_tracks(SoundDesign(voice={"muted": True}), SR, SR, voice=voice)
    assert not muted.any()
    # A voice track shorter than the video is padded with silence.
    padded = mix_tracks(SoundDesign(voice={"volume": 0.5}), 2 * SR, SR, voice=voice)
    assert np.allclose(padded[:SR], 0.1) and not padded[SR:].any()


def test_limiter_holds_peaks_under_the_ceiling_without_a_click() -> None:
    t = np.arange(2 * SR) / SR
    tone = 0.3 * np.sin(2 * np.pi * 220 * t)
    tone[SR : SR + 2000] *= 6.0
    loud = np.stack([tone, tone], axis=1).astype(np.float32)
    limited = limit(loud, SR)
    assert float(np.max(np.abs(limited))) <= LIMITER_CEILING + 1e-6
    gain = limited[:, 0] / np.where(np.abs(loud[:, 0]) > 1e-3, loud[:, 0], np.nan)
    gain = gain[~np.isnan(gain)]
    # Far from the burst nothing is touched, and the gain moves gradually.
    assert np.allclose(limited[: SR // 2], loud[: SR // 2])
    assert np.allclose(limited[-SR // 2 :], loud[-SR // 2 :])
    assert float(np.min(gain)) < 0.5
    assert float(np.max(np.abs(np.diff(gain)))) < 0.01
    # The burst keeps its shape: it is turned down, not flattened.
    burst = limited[SR + 200 : SR + 1800, 0]
    assert np.mean(np.abs(burst) > LIMITER_CEILING - 1e-4) < 0.02


def test_limiter_leaves_a_mix_under_the_ceiling_untouched() -> None:
    quiet = np.full((SR, 2), 0.5, dtype=np.float32)
    assert limit(quiet, SR) is quiet


def test_voice_music_and_effects_together_never_clip() -> None:
    sound = SoundDesign(
        voice={"volume": 1.5},
        music={"track": "pulse", "volume": 1.0, "duck": 0.0},
        effects={"enabled": True, "volume": 1.0},
    )
    frames = 6 * SR
    t = np.arange(frames) / SR
    voice = np.repeat((0.8 * np.sin(2 * np.pi * 180 * t))[:, None], 2, axis=1).astype(np.float32)
    events = [{"t": 0.5 * i, "kind": "click", "variant": 0} for i in range(1, 11)]
    mix = mix_tracks(
        sound,
        frames,
        SR,
        voice=voice,
        music=synthesize("bed-pulse"),
        events=events,
        effects={effect_sound_id("soft", "click"): synthesize(effect_sound_id("soft", "click"))},
    )
    assert float(np.max(np.abs(mix))) <= LIMITER_CEILING + 1e-6
    assert _rms(mix) > 0.3


def test_music_repeats_to_fill_the_video_and_an_upload_gets_soft_ends() -> None:
    ramp = np.repeat(np.arange(5, dtype=np.float32)[:, None], 2, axis=1)
    assert loop_to_length(ramp, 12)[:, 0].tolist() == [0, 1, 2, 3, 4, 0, 1, 2, 3, 4, 0, 1]
    assert not loop_to_length(np.zeros((0, 2), dtype=np.float32), 4).any()
    upload = np.ones((SR, 2), dtype=np.float32)
    soft = soften_seam(upload, SR)
    fade = int(TABLE["seamFadeSec"] * SR)
    assert soft[0, 0] == 0.0 and soft[-1, 0] == 0.0
    assert np.all(soft[fade:-fade] == 1.0) and np.all(np.diff(soft[:fade, 0]) >= 0)
    assert upload[0, 0] == 1.0


# --- Files, routes and the export -------------------------------------------------


def _decode(path: Path, rate: int = SR) -> np.ndarray:
    proc = subprocess.run(
        [resolve_ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-f", "f32le",
         "-ac", "2", "-ar", str(rate), "pipe:1"],
        capture_output=True,
        check=True,
    )  # fmt: skip
    return np.frombuffer(proc.stdout, dtype="<f4").reshape(-1, 2)


def _tone_wav(seconds: float, freq: float = 330.0) -> bytes:
    t = np.arange(int(seconds * 44100)) / 44100
    pcm = (0.4 * np.sin(2 * np.pi * freq * t) * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(44100)
        handle.writeframes(pcm.tobytes())
    return buffer.getvalue()


def _voice_file(tmp_path: Path, seconds: float) -> Path:
    path = tmp_path / "voice.m4a"
    subprocess.run(
        [resolve_ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i",
         f"sine=frequency=1000:duration={seconds}", "-af", "volume=4", "-ac", "2",
         "-ar", str(SR), "-c:a", "aac", "-b:a", "128k", str(path)],
        check=True,
    )  # fmt: skip
    return path


def _mix_edl(**sound: dict) -> tuple[ProjectEDL, list[PlaybackSpan]]:
    edl = ProjectEDL(
        projectId="mix",
        source=_source(8.0),
        words=[
            TranscriptWord(id="w0", text="hello", start=3.0, end=3.6),
            TranscriptWord(id="w1", text="there", start=3.7, end=4.4),
        ],
        zoomKeyframes=[ZoomKeyframe(id="z", start=6.0, end=7.5)],
        sound=SoundDesign(**sound),
    )
    return edl, compute_playback_spans(8.0, [], "cut", 2.5)


def test_muted_voice_with_no_music_still_exports_valid_silent_audio(tmp_path: Path) -> None:
    edl, spans = _mix_edl(voice={"muted": True})
    voice = _voice_file(tmp_path, 8.0)
    out = tmp_path / "mixed.m4a"
    assert mix_export_audio(resolve_ffmpeg(), tmp_path, edl, spans, voice, out, SR, "128k") == out
    audio = _decode(out)
    assert abs(audio.shape[0] / SR - 8.0) < 0.1
    assert float(np.max(np.abs(audio))) < 1e-3
    assert not list(tmp_path.glob("mix-*"))


def test_export_mix_has_voice_ducked_music_and_a_whoosh(tmp_path: Path) -> None:
    edl, spans = _mix_edl(
        music={"track": "calm", "volume": 0.6, "duck": 0.8},
        effects={"enabled": True, "volume": 1.0, "pack": "crisp"},
    )
    out = tmp_path / "mixed.m4a"
    mix_export_audio(
        resolve_ffmpeg(), tmp_path, edl, spans, _voice_file(tmp_path, 8.0), out, SR, "192k"
    )
    with_voice = _decode(out)
    # The same mix without the voice shows what the music and effects do.
    edl.sound.voice.muted = True
    mix_export_audio(resolve_ffmpeg(), tmp_path, edl, spans, None, out, SR, "192k")
    bed_only = _decode(out)
    assert float(np.max(np.abs(with_voice))) < 1.0
    assert _rms(with_voice[2 * SR : 3 * SR]) > 0.2 > _rms(bed_only[2 * SR : 3 * SR])

    # Music under speech, measured where the 1 kHz voice is filtered out.
    def music_level(audio: np.ndarray, start: float, end: float) -> float:
        part = audio[int(start * SR) : int(end * SR)].mean(axis=1)
        spectrum = np.fft.rfft(part)
        freqs = np.fft.rfftfreq(part.shape[0], 1.0 / SR)
        spectrum[freqs > 700] = 0
        return _rms(np.fft.irfft(spectrum, n=part.shape[0]))

    edl.sound.voice.muted = False
    level_curve = music_gain_curve(edl.sound, speech_intervals(edl.words, spans), 8 * SR, SR)
    assert float(level_curve[int(4.0 * SR)]) == pytest.approx(0.6 * 0.2, abs=1e-4)
    ducked = music_level(with_voice, 3.2, 4.4) / music_level(bed_only, 3.2, 4.4)
    assert 0.12 < ducked < 0.3
    assert music_level(with_voice, 1.2, 2.4) / music_level(bed_only, 1.2, 2.4) == pytest.approx(
        1.0, abs=0.1
    )
    assert _rms(bed_only[: SR // 20]) < 0.1 * _rms(bed_only[2 * SR : 3 * SR])
    assert _rms(bed_only[-SR // 20 :]) < 0.1 * _rms(bed_only[2 * SR : 3 * SR])

    # The whoosh is the only thing above 2 kHz, and it starts with the zoom.
    high = bed_only.mean(axis=1)
    spectrum = np.fft.rfft(high)
    spectrum[np.fft.rfftfreq(high.shape[0], 1.0 / SR) < 2000] = 0
    high = np.abs(np.fft.irfft(spectrum, n=high.shape[0]))
    assert float(high[: int(5.9 * SR)].max()) < 0.2 * float(high.max())
    assert 6.0 <= np.argmax(high > 0.5 * high.max()) / SR <= 6.3


def test_sound_route_serves_every_sound_with_a_cache_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMOCUT_SOUND_CACHE_DIR", str(tmp_path))
    client = TestClient(app)
    for sound_id in ("bed-deep", "fx-retro-key-3", "fx-crisp-whoosh"):
        response = client.get(f"/api/sounds/{sound_id}.wav")
        assert response.status_code == 200, sound_id
        assert response.headers["content-type"] == "audio/wav"
        assert response.headers["cache-control"] == "public, max-age=2592000"
        assert response.content[:4] == b"RIFF" and response.content[8:12] == b"WAVE"
    assert set(main_module._SOUND_IDS) == set(sound_ids())


@pytest.mark.parametrize(
    "name",
    [
        "bed-polka.wav",
        "bed-calm",
        "bed-calm.mp3",
        "bed-calm.wav.wav",
        "fx-soft-key-4.wav",
        "..%2Fedl.wav",
        "%2e%2e%2f%2e%2e%2fdemocut.db",
        ".wav",
    ],
)
def test_sound_route_serves_nothing_outside_the_list(name: str) -> None:
    assert TestClient(app).get(f"/api/sounds/{name}").status_code == 404


def _create_project() -> tuple[str, Path]:
    project_id = f"test_{uuid.uuid4().hex[:10]}"
    proj_dir = DATA_DIR / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    edl = ProjectEDL(projectId=project_id, source=_source(2.0), status="ready")
    (proj_dir / "edl.json").write_text(edl.model_dump_json(indent=2), encoding="utf-8")
    return project_id, proj_dir


def test_music_upload_replace_and_delete() -> None:
    project_id, proj_dir = _create_project()
    client = TestClient(app)
    try:
        first = client.post(
            f"/api/projects/{project_id}/music",
            files={"file": ("theme.wav", _tone_wav(3.0), "audio/wav")},
        )
        assert first.status_code == 200, first.text
        music = first.json()["sound"]["music"]
        assert music["track"] == "upload"
        first_name = music["file"]
        assert (proj_dir / first_name).is_file()
        stored = _decode(proj_dir / first_name)
        assert abs(stored.shape[0] / SR - 3.0) < 0.1 and float(np.max(np.abs(stored))) < 1.0
        saved = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
        assert saved["sound"]["music"]["file"] == first_name
        assert not (proj_dir / "music-upload.wav").exists()

        second = client.post(
            f"/api/projects/{project_id}/music",
            files={"file": ("other.wav", _tone_wav(2.0, 500.0), "audio/wav")},
        )
        assert second.status_code == 200, second.text
        second_name = second.json()["sound"]["music"]["file"]
        assert second_name != first_name and not (proj_dir / first_name).exists()

        removed = client.delete(f"/api/projects/{project_id}/music")
        assert removed.status_code == 200
        assert removed.json()["sound"]["music"]["file"] is None
        assert removed.json()["sound"]["music"]["track"] == "none"
        assert not list(proj_dir.glob("music-*"))
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def test_music_upload_rejects_what_is_not_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    project_id, proj_dir = _create_project()
    client = TestClient(app)
    url = f"/api/projects/{project_id}/music"
    try:
        wrong_type = client.post(url, files={"file": ("notes.txt", b"la la la", "text/plain")})
        assert wrong_type.status_code == 400
        assert wrong_type.json()["code"] == "unsupported_file"

        fake = client.post(url, files={"file": ("song.mp3", b"not a song at all", "audio/mpeg")})
        assert fake.status_code == 400
        assert fake.json()["code"] == "unsupported_file"

        too_short = client.post(url, files={"file": ("blip.wav", _tone_wav(0.2), "audio/wav")})
        assert too_short.status_code == 400

        monkeypatch.setattr(main_module, "MUSIC_UPLOAD_MAX_BYTES", 1024)
        too_big = client.post(url, files={"file": ("long.wav", _tone_wav(2.0), "audio/wav")})
        assert too_big.status_code == 413

        assert client.post("/api/projects/nope/music", files={"file": ("a.wav", b"", "audio/wav")}).status_code == 404
        saved = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
        assert saved["sound"]["music"] == TABLE["defaults"]["music"]
        assert not list(proj_dir.glob("music-*"))
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


@pytest.fixture()
def tiny_project(tmp_path: Path) -> tuple[Path, ProjectEDL]:
    """Three seconds of test pattern with a tone, as a project folder."""
    subprocess.run(
        [resolve_ffmpeg(), "-y", "-v", "error",
         "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=3",
         "-f", "lavfi", "-i", "sine=frequency=3000:duration=3",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
         str(tmp_path / "normalized.mp4")],
        check=True,
    )  # fmt: skip
    edl = ProjectEDL(
        projectId="tiny",
        source=_source(3.0),
        zoomKeyframes=[ZoomKeyframe(id="z", start=1.0, end=2.0)],
        status="ready",
    )
    edl.style.captions.enabled = False
    return tmp_path, edl


def test_export_with_default_sound_never_reaches_the_mixer(
    tiny_project, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj_dir, edl = tiny_project

    def unexpected(*args, **kwargs):
        raise AssertionError("the mixer ran for a project with default sound")

    monkeypatch.setattr(renderer, "mix_export_audio", unexpected)
    out = render_project(proj_dir, edl, proj_dir / "plain.mp4", preset="social-720p")
    assert _rms(_decode(out, 44100)) > 0.01
    # GIF stays silent whatever the sound settings are.
    edl.sound.music.track = "calm"
    edl.sound.effects.enabled = True
    gif = render_project(proj_dir, edl, proj_dir / "clip.gif", preset="preview-gif")
    assert gif.read_bytes()[:6] in (b"GIF87a", b"GIF89a")


def test_export_carries_the_sound_design(tiny_project) -> None:
    proj_dir, edl = tiny_project
    edl.sound = SoundDesign(
        voice={"muted": True},
        music={"track": "deep", "volume": 0.8, "fadeIn": 0.5, "fadeOut": 0.5},
        effects={"enabled": True, "volume": 1.0},
    )
    out = render_project(proj_dir, edl, proj_dir / "designed.mp4", preset="social-720p")
    audio = _decode(out, 44100)
    assert abs(audio.shape[0] / 44100 - 3.0) < 0.15
    assert 0.02 < _rms(audio) and float(np.max(np.abs(audio))) < 1.0
    # The recording's 3 kHz tone is gone and the low bed is there.
    part = audio[2 * 44100 : int(2.8 * 44100)].mean(axis=1)
    spectrum = np.abs(np.fft.rfft(part))
    freqs = np.fft.rfftfreq(part.shape[0], 1.0 / 44100)
    assert spectrum[(freqs > 2900) & (freqs < 3100)].max() < 0.01 * spectrum.max()
    assert freqs[np.argmax(spectrum)] < 200
    assert not (proj_dir / "rendered_audio.m4a").exists()

    # A recording with no sound of its own still gets the music.
    edl.source.hasAudio = False
    silent_source = render_project(proj_dir, edl, proj_dir / "music-only.mp4", preset="social-720p")
    assert _rms(_decode(silent_source, 44100)) > 0.02
