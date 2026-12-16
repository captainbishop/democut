from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.models import CutSegment, ZoomKeyframe
from app.services.analyzer import compute_playback_spans
from app.services.autozoom import evaluate_camera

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
