from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.models import CaptionStyle, CutSegment, TranscriptWord, ZoomKeyframe
from app.services.analyzer import compute_playback_spans
from app.services.autozoom import evaluate_camera
from app.services.caption_styles import (
    caption_look,
    caption_preset,
    halo_is_light,
    needs_guard,
)
from app.services.renderer import (
    CAPTION_SIZE_FACTORS,
    _caption_chunk,
    _caption_font_size,
    _caption_word_states,
    _pill_metrics,
    _pop_caption_chunk,
)

EPS = 1e-6

VECTORS_PATH = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "engine"
    / "__tests__"
    / "parity_vectors.json"
)

with VECTORS_PATH.open("r", encoding="utf-8") as handle:
    PARITY_VECTORS = json.load(handle)


@pytest.mark.parametrize(
    "vector",
    PARITY_VECTORS["camera"],
    ids=[vector["name"] for vector in PARITY_VECTORS["camera"]],
)
def test_camera_parity_with_frontend(vector: dict) -> None:
    keyframes = [ZoomKeyframe(**keyframe) for keyframe in vector["keyframes"]]
    for t, expected in zip(vector["timestamps"], vector["expected"]):
        cx, cy, scale = evaluate_camera(t, keyframes)
        exp_cx, exp_cy, exp_scale = expected
        assert abs(cx - exp_cx) <= EPS, f"t={t} centerX: {cx} vs {exp_cx}"
        assert abs(cy - exp_cy) <= EPS, f"t={t} centerY: {cy} vs {exp_cy}"
        assert abs(scale - exp_scale) <= EPS, f"t={t} scale: {scale} vs {exp_scale}"


@pytest.mark.parametrize(
    "vector",
    PARITY_VECTORS["playback"],
    ids=[vector["name"] for vector in PARITY_VECTORS["playback"]],
)
def test_playback_parity_with_frontend(vector: dict) -> None:
    cuts = [CutSegment(**cut) for cut in vector["cuts"]]
    spans = compute_playback_spans(
        vector["duration"],
        cuts,
        silence_mode=vector["silenceMode"],
        silence_speed=vector["silenceSpeed"],
    )

    expected_spans = vector["expectedSpans"]
    assert len(spans) == len(expected_spans)
    for index, (span, expected) in enumerate(zip(spans, expected_spans)):
        assert abs(span.start - expected["start"]) <= EPS, f"span[{index}].start"
        assert abs(span.end - expected["end"]) <= EPS, f"span[{index}].end"
        assert abs(span.speed - expected["speed"]) <= EPS, f"span[{index}].speed"
        assert span.muted is expected["muted"], f"span[{index}].muted"

    edited_duration = sum(
        (span.end - span.start) / max(1.0, span.speed) for span in spans
    )
    assert abs(edited_duration - vector["expectedEditedDuration"]) <= EPS


CAPTION_VECTORS = PARITY_VECTORS["captions"]


@pytest.mark.parametrize(
    "vector",
    CAPTION_VECTORS["cases"],
    ids=[vector["name"] for vector in CAPTION_VECTORS["cases"]],
)
def test_caption_parity_with_frontend(vector: dict) -> None:
    visible = sorted(
        (
            TranscriptWord(**word)
            for word in CAPTION_VECTORS["words"]
            if not word["cut"] and word["end"] > word["start"]
        ),
        key=lambda word: word.start,
    )
    preset = vector["preset"]
    for t, expected in zip(CAPTION_VECTORS["timestamps"], vector["expected"]):
        if caption_preset(preset)["chunk"] == "pairs":
            chunk, active_id = _pop_caption_chunk(t, visible)
        else:
            chunk, active_id = _caption_chunk(t, visible)
        assert [word.id for word in chunk] == expected["wordIds"], f"t={t} words"
        assert active_id == expected["activeWordId"], f"t={t} active word"
        states = _caption_word_states(preset, chunk, active_id, t, vector["highlight"])
        assert states == expected["states"], f"t={t} states"


def test_caption_font_size_parity_with_frontend() -> None:
    for vector in PARITY_VECTORS["captionFontSizes"]:
        for size, expected in vector["expected"].items():
            for short_side, expected_px in zip(vector["shortSides"], expected):
                actual = _caption_font_size(
                    vector["preset"],
                    CAPTION_SIZE_FACTORS[size],
                    short_side,
                    vector["minSize"],
                )
                assert actual == expected_px, f"{vector['preset']} {size} at {short_side}px"


def test_scaled_caption_font_size_parity_with_frontend() -> None:
    for vector in PARITY_VECTORS["captionScaledFontSizes"]:
        for size, expected in vector["expected"].items():
            for short_side, expected_px in zip(vector["shortSides"], expected):
                actual = _caption_font_size(
                    vector["preset"],
                    CAPTION_SIZE_FACTORS[size],
                    short_side,
                    vector["minSize"],
                    vector["scale"],
                )
                assert actual == expected_px, (
                    f"{vector['preset']} {size} x{vector['scale']} at {short_side}px"
                )


@pytest.mark.parametrize(
    "vector",
    PARITY_VECTORS["captionLooks"],
    ids=[json.dumps(vector["captions"]) for vector in PARITY_VECTORS["captionLooks"]],
)
def test_caption_look_parity_with_frontend(vector: dict) -> None:
    look = caption_look(CaptionStyle(**vector["captions"]))
    expected = vector["expected"]
    assert {
        "font": look.font,
        "text": look.text,
        "accent": look.accent,
        "box": look.box,
        "uppercase": look.uppercase,
        "recolored": look.recolored,
    } == {key: expected[key] for key in ("font", "text", "accent", "box", "uppercase", "recolored")}
    assert abs(look.scale - expected["scale"]) <= EPS
    assert abs(look.box_alpha - expected["boxAlpha"]) <= EPS


def test_caption_halo_parity_with_frontend() -> None:
    for vector in PARITY_VECTORS["captionHalos"]:
        fill, box, alpha = vector["fill"], vector["box"], vector["boxAlpha"]
        assert halo_is_light(fill) is vector["light"], f"halo of {fill}"
        assert needs_guard(fill, box, alpha) is vector["guard"], (
            f"{fill} on {box} at {alpha}"
        )


def test_pill_metrics_parity_with_frontend() -> None:
    for vector in PARITY_VECTORS["captionPillMetrics"]:
        actual = list(_pill_metrics(vector["fontSize"], vector["shrunk"]))
        assert actual == vector["expected"], f"{vector['fontSize']}px shrunk={vector['shrunk']}"
