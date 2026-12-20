from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest

from app.models import CutSegment, TranscriptWord
from app.services import transcribe as transcribe_module
from app.services.analyzer import (
    analyze_transcript,
    compute_kept_ranges,
    compute_playback_spans,
    rebuild_silence_cuts,
)
from app.services.transcribe import transcribe_audio


def _words(specs: list[tuple[str, float, float]]) -> list[TranscriptWord]:
    return [
        TranscriptWord(id=f"w_{i}", text=text, start=start, end=end, confidence=0.95)
        for i, (text, start, end) in enumerate(specs)
    ]


def _cut(start: float, end: float, reason: str = "manual", enabled: bool = True) -> CutSegment:
    return CutSegment(id=f"c_{start}_{end}", start=start, end=end, reason=reason, enabled=enabled)


# ---------------------------------------------------------------------------
# Filler detection
# ---------------------------------------------------------------------------


def test_single_word_fillers_marked_and_cut() -> None:
    words = _words(
        [
            ("So", 0.0, 0.2),
            ("um", 0.25, 0.45),
            ("we", 0.5, 0.7),
            ("uh", 0.75, 0.9),
            ("build", 1.0, 1.3),
            ("it", 1.35, 1.5),
        ]
    )
    analyzed, cuts = analyze_transcript(words, duration=1.6)

    assert analyzed[1].kind == "filler"
    assert analyzed[1].cut is True
    assert analyzed[1].cutReason == "filler"
    assert analyzed[3].kind == "filler"
    assert analyzed[3].cut is True
    assert analyzed[3].cutReason == "filler"
    assert analyzed[0].kind == "word"
    assert analyzed[0].cut is False

    filler_cuts = [c for c in cuts if c.reason == "filler"]
    assert [(c.start, c.end) for c in filler_cuts] == [(0.25, 0.45), (0.75, 0.9)]


def test_multiword_filler_detected_when_isolated() -> None:
    words = _words(
        [
            ("You", 0.0, 0.2),
            ("know,", 0.25, 0.45),
            ("we", 0.5, 0.7),
            ("can", 0.75, 0.95),
            ("do", 1.0, 1.2),
            ("it", 1.25, 1.4),
        ]
    )
    analyzed, cuts = analyze_transcript(words, duration=1.5)

    for idx in (0, 1):
        assert analyzed[idx].kind == "filler"
        assert analyzed[idx].cut is True
        assert analyzed[idx].cutReason == "filler"
    assert analyzed[2].kind == "word"
    assert [(c.start, c.end, c.reason) for c in cuts] == [(0.0, 0.45, "filler")]


def test_multiword_phrase_not_isolated_is_not_filler() -> None:
    words = _words(
        [
            ("Do", 0.0, 0.2),
            ("you", 0.25, 0.4),
            ("know", 0.45, 0.6),
            ("this", 0.65, 0.8),
        ]
    )
    analyzed, cuts = analyze_transcript(words, duration=0.9)

    assert all(w.kind == "word" and not w.cut for w in analyzed)
    assert cuts == []


# ---------------------------------------------------------------------------
# Silence detection
# ---------------------------------------------------------------------------


def test_silence_detection_with_breath_padding() -> None:
    words = _words(
        [
            ("Hello", 0.9, 1.3),
            ("world", 2.5, 2.9),
        ]
    )
    analyzed, cuts = analyze_transcript(
        words,
        duration=3.7,
        silence_threshold=0.6,
        pad_sec=0.08,
    )

    silence_cuts = [c for c in cuts if c.reason == "silence"]
    # leading: [0, 0.9 - 0.08] = [0, 0.82]
    # inter-word: [1.3 + 0.08, 2.5 - 0.08] = [1.38, 2.42]
    # trailing: [2.9 + 0.08, 3.7] = [2.98, 3.7]
    assert [(c.start, c.end) for c in silence_cuts] == [
        (0.0, 0.82),
        (1.38, 2.42),
        (2.98, 3.7),
    ]
    assert all(w.kind == "word" for w in analyzed)


def test_short_silence_not_cut() -> None:
    words = _words(
        [
            ("Hello", 0.0, 0.5),
            ("world", 0.9, 1.4),
        ]
    )
    _analyzed, cuts = analyze_transcript(words, duration=1.5, silence_threshold=0.6)
    assert cuts == []


def test_empty_transcript_marks_full_silence() -> None:
    _analyzed, cuts = analyze_transcript([], duration=2.0, silence_threshold=0.6)
    assert len(cuts) == 1
    assert cuts[0].reason == "silence"
    assert (cuts[0].start, cuts[0].end) == (0.0, 2.0)


# ---------------------------------------------------------------------------
# Retake detection
# ---------------------------------------------------------------------------


def test_retake_repeated_opening_phrase() -> None:
    words = _words(
        [
            ("Today", 0.0, 0.25),
            ("we", 0.3, 0.45),
            ("build", 0.5, 0.8),
            ("a", 0.85, 0.9),
            ("demo", 0.95, 1.3),
            ("Today", 1.7, 1.95),
            ("we", 2.0, 2.15),
            ("build", 2.2, 2.5),
            ("the", 2.55, 2.65),
            ("app", 2.7, 3.0),
        ]
    )
    analyzed, cuts = analyze_transcript(words, duration=3.1)

    for idx in range(5):
        assert analyzed[idx].kind == "retake"
        assert analyzed[idx].cut is True
        assert analyzed[idx].cutReason == "retake"
    for idx in range(5, 10):
        assert analyzed[idx].kind == "word"
        assert analyzed[idx].cut is False

    retake_cuts = [c for c in cuts if c.reason == "retake"]
    assert [(c.start, c.end) for c in retake_cuts] == [(0.0, 1.7)]


def test_retake_repeat_outside_window_not_detected() -> None:
    words = _words(
        [
            ("Today", 0.0, 0.25),
            ("we", 0.3, 0.45),
            ("build", 0.5, 0.8),
            ("Today", 4.0, 4.25),
            ("we", 4.3, 4.45),
            ("build", 4.5, 4.8),
        ]
    )
    analyzed, cuts = analyze_transcript(words, duration=4.9)

    assert all(w.kind == "word" and not w.cut for w in analyzed)
    assert not [c for c in cuts if c.reason == "retake"]


def test_retake_correction_cue_sorry() -> None:
    words = _words(
        [
            ("So", 0.0, 0.2),
            ("the", 0.25, 0.35),
            ("intro", 0.4, 0.7),
            ("is", 0.75, 0.85),
            ("broken", 0.9, 1.2),
            ("sorry", 1.25, 1.5),
            ("we", 1.55, 1.65),
            ("begin", 1.7, 2.0),
            ("again", 2.05, 2.35),
        ]
    )
    analyzed, cuts = analyze_transcript(words, duration=2.4)

    for idx in range(6):
        assert analyzed[idx].kind == "retake"
        assert analyzed[idx].cut is True
        assert analyzed[idx].cutReason == "retake"
    for idx in range(6, 9):
        assert analyzed[idx].kind == "word"
        assert analyzed[idx].cut is False

    retake_cuts = [c for c in cuts if c.reason == "retake"]
    assert [(c.start, c.end) for c in retake_cuts] == [(0.0, 1.55)]


def test_retake_correction_cue_let_me_redo() -> None:
    words = _words(
        [
            ("First", 0.0, 0.3),
            ("attempt", 0.35, 0.75),
            ("let", 0.8, 0.9),
            ("me", 0.95, 1.05),
            ("redo", 1.1, 1.4),
            ("clean", 1.45, 1.7),
            ("take", 1.75, 2.0),
        ]
    )
    analyzed, cuts = analyze_transcript(words, duration=2.1)

    for idx in range(5):
        assert analyzed[idx].kind == "retake"
        assert analyzed[idx].cutReason == "retake"
    assert all(w.kind == "word" for w in analyzed[5:])
    retake_cuts = [c for c in cuts if c.reason == "retake"]
    assert [(c.start, c.end) for c in retake_cuts] == [(0.0, 1.45)]


def test_retake_paused_period_correction_with_consecutive_cues_and_lookback() -> None:
    words = _words(
        [
            ("First,", 6.74, 6.96),
            ("click", 7.56, 7.82),
            ("deploy.", 7.82, 8.14),
            ("Wait,", 8.94, 9.34),
            ("actually,", 9.76, 10.16),
            ("click", 10.92, 11.12),
            ("build", 11.12, 11.34),
        ]
    )
    analyzed, cuts = analyze_transcript(words, duration=11.5)

    # "First," stays; "click deploy. Wait, actually," is cut as one retake;
    # the restarted "click build" stays.
    assert analyzed[0].cut is False
    assert analyzed[0].kind == "word"
    for idx in (1, 2, 3, 4):
        assert analyzed[idx].kind == "retake"
        assert analyzed[idx].cut is True
        assert analyzed[idx].cutReason == "retake"
    for idx in (5, 6):
        assert analyzed[idx].kind == "word"
        assert analyzed[idx].cut is False

    retake_cuts = [c for c in cuts if c.reason == "retake"]
    assert [(c.start, c.end) for c in retake_cuts] == [(7.56, 10.92)]


# ---------------------------------------------------------------------------
# compute_kept_ranges
# ---------------------------------------------------------------------------


def test_compute_kept_ranges_empty_cuts() -> None:
    assert compute_kept_ranges(10.0, []) == [(0.0, 10.0)]


def test_compute_kept_ranges_full_duration_cut() -> None:
    cuts = [_cut(0.0, 5.0, reason="retake")]
    assert compute_kept_ranges(5.0, cuts) == []


def test_compute_kept_ranges_merges_overlapping_and_ignores_disabled() -> None:
    cuts = [
        _cut(0.0, 1.0, reason="filler"),
        _cut(0.5, 1.5, reason="retake"),
        _cut(2.0, 2.5, reason="silence"),
        _cut(3.0, 4.0, reason="manual", enabled=False),
    ]
    assert compute_kept_ranges(5.0, cuts) == [(1.5, 2.0), (2.5, 5.0)]


def test_compute_kept_ranges_clamps_out_of_bounds_cuts() -> None:
    cuts = [_cut(-1.0, 2.0), _cut(3.0, 9.0)]
    assert compute_kept_ranges(5.0, cuts) == [(2.0, 3.0)]

    assert compute_kept_ranges(5.0, [_cut(-2.0, -1.0)]) == [(0.0, 5.0)]
    assert compute_kept_ranges(5.0, [_cut(6.0, 8.0)]) == [(0.0, 5.0)]


def test_compute_kept_ranges_filters_micro_segments() -> None:
    cuts = [_cut(0.0, 0.97)]
    assert compute_kept_ranges(1.0, cuts, min_segment_sec=0.05) == []
    assert compute_kept_ranges(1.0, cuts, min_segment_sec=0.01) == [(0.97, 1.0)]


def test_compute_kept_ranges_non_positive_duration() -> None:
    assert compute_kept_ranges(0.0, []) == []
    assert compute_kept_ranges(-3.0, []) == []


# ---------------------------------------------------------------------------
# compute_playback_spans
# ---------------------------------------------------------------------------


def test_compute_playback_spans_cut_mode_matches_kept_ranges() -> None:
    cuts = [
        _cut(0.0, 1.0, reason="silence"),
        _cut(2.0, 3.0, reason="filler"),
    ]
    spans = compute_playback_spans(5.0, cuts, silence_mode="cut", silence_speed=2.5)
    assert [(s.start, s.end, s.speed, s.muted) for s in spans] == [
        (1.0, 2.0, 1.0, False),
        (3.0, 5.0, 1.0, False),
    ]
    assert [(s.start, s.end) for s in spans] == compute_kept_ranges(5.0, cuts)


def test_compute_playback_spans_speedup_keeps_silence_muted() -> None:
    cuts = [
        _cut(1.0, 2.0, reason="silence"),
        _cut(3.0, 4.0, reason="filler"),
    ]
    spans = compute_playback_spans(5.0, cuts, silence_mode="speedup", silence_speed=2.5)
    assert [(s.start, s.end, s.speed, s.muted) for s in spans] == [
        (0.0, 1.0, 1.0, False),
        (1.0, 2.0, 2.5, True),
        (2.0, 3.0, 1.0, False),
        (4.0, 5.0, 1.0, False),
    ]


def test_compute_playback_spans_hard_cut_overrides_overlapping_silence() -> None:
    cuts = [
        _cut(2.0, 6.0, reason="silence"),
        _cut(4.0, 8.0, reason="retake"),
    ]
    spans = compute_playback_spans(10.0, cuts, silence_mode="speedup", silence_speed=2.0)
    # [4, 8] is hard-cut; only the [2, 4] silence portion survives as muted speedup.
    assert [(s.start, s.end, s.speed, s.muted) for s in spans] == [
        (0.0, 2.0, 1.0, False),
        (2.0, 4.0, 2.0, True),
        (8.0, 10.0, 1.0, False),
    ]


def test_compute_playback_spans_duration_math() -> None:
    duration = 10.0
    cuts = [
        _cut(2.0, 4.0, reason="silence"),
        _cut(6.0, 7.0, reason="filler"),
    ]
    cut_spans = compute_playback_spans(
        duration, cuts, silence_mode="cut", silence_speed=2.5
    )
    speed_spans = compute_playback_spans(
        duration, cuts, silence_mode="speedup", silence_speed=2.5
    )

    cut_duration = sum(s.end - s.start for s in cut_spans)
    speed_duration = sum((s.end - s.start) / s.speed for s in speed_spans)
    assert cut_duration == pytest.approx(7.0)
    # 10s - 1s filler - 2s silence + 2s/2.5 = 7.8s
    assert speed_duration == pytest.approx(7.8)
    assert speed_duration < duration
    assert speed_duration > cut_duration


def test_compute_playback_spans_non_positive_duration() -> None:
    assert compute_playback_spans(0.0, [], "speedup", 2.5) == []
    assert compute_playback_spans(-1.0, [], "cut", 2.5) == []


# ---------------------------------------------------------------------------
# rebuild_silence_cuts
# ---------------------------------------------------------------------------


def test_rebuild_silence_cuts_only_replaces_silence_cuts() -> None:
    words = _words(
        [
            ("Hello", 0.9, 1.3),
            ("um", 1.35, 1.55),
            ("world", 2.5, 2.9),
        ]
    )
    existing = [
        _cut(0.0, 0.5, reason="silence"),
        _cut(1.35, 1.55, reason="filler"),
        _cut(4.0, 5.0, reason="manual", enabled=False),
    ]
    synced, cuts = rebuild_silence_cuts(
        words, 3.7, existing, silence_threshold=0.6
    )

    assert [w.text for w in synced] == ["Hello", "um", "world"]
    non_silence = [c for c in cuts if c.reason != "silence"]
    assert [(c.start, c.end, c.reason, c.enabled) for c in non_silence] == [
        (1.35, 1.55, "filler", True),
        (4.0, 5.0, "manual", False),
    ]
    silence = [c for c in cuts if c.reason == "silence"]
    assert [(c.start, c.end) for c in silence] == [
        (0.0, 0.82),
        (1.63, 2.42),
        (2.98, 3.7),
    ]


def test_rebuild_silence_cuts_respects_threshold() -> None:
    words = _words(
        [
            ("Hello", 0.9, 1.3),
            ("um", 1.35, 1.55),
            ("world", 2.5, 2.9),
        ]
    )
    _synced, cuts = rebuild_silence_cuts(
        words, 3.7, [], silence_threshold=0.85
    )
    # Trailing gap is 0.8s < 0.85s, so it is no longer cut.
    assert [(c.start, c.end) for c in cuts if c.reason == "silence"] == [
        (0.0, 0.82),
        (1.63, 2.42),
    ]


# ---------------------------------------------------------------------------
# Transcription edge cases
# ---------------------------------------------------------------------------


def test_transcribe_audio_missing_and_empty_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.wav"
    assert transcribe_audio(missing) == []

    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")
    assert transcribe_audio(empty) == []


def test_load_wav_float32_reads_16bit_pcm_directly(tmp_path: Path) -> None:
    wav_path = tmp_path / "pcm16.wav"
    samples = np.array([0, 16384, -16384, 32767, -32768, 4096], dtype=np.int16)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(samples.tobytes())

    audio = transcribe_module._load_wav_float32(wav_path)
    assert audio.dtype == np.float32
    assert audio.shape == (len(samples),)
    np.testing.assert_allclose(audio, samples.astype(np.float32) / 32768.0)


def test_transcribe_audio_fireworks_failure_falls_back_to_local(
    tmp_path: Path, monkeypatch
) -> None:
    wav = tmp_path / "audio.wav"
    wav.write_bytes(b"RIFF....WAVE")

    def _boom(*_args, **_kwargs):
        raise RuntimeError("network unavailable")

    fallback_words = _words([("hello", 0.0, 0.4)])
    monkeypatch.setattr(transcribe_module.httpx, "post", _boom)
    monkeypatch.setattr(
        transcribe_module,
        "_transcribe_local",
        lambda path, model_size: fallback_words,
    )

    result = transcribe_audio(wav, use_fireworks=True, fireworks_api_key="test-key")
    assert result == fallback_words


def test_scripted_narration_is_not_searched_for_fillers_or_retakes() -> None:
    # A written line may repeat a phrase on purpose, and may contain "um" as a word.
    spoken = "Settings and Record Screen. Record Screen opens a dialog um with two options."
    specs = []
    clock = 0.2
    for token in spoken.split():
        specs.append((token, clock, clock + 0.3))
        clock += 0.35
    words = _words(specs)

    _, loose_cuts = analyze_transcript(words, clock + 0.2)
    assert {cut.reason for cut in loose_cuts} & {"retake", "filler"}

    analyzed, cuts = analyze_transcript(words, clock + 0.2, scripted=True)
    assert all(cut.reason == "silence" for cut in cuts)
    assert not any(word.cut for word in analyzed)
