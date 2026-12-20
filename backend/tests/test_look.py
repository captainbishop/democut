from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from app.models import ProjectEDL, SourceMedia, VideoLook, VideoStyle
from app.services import look as look_module
from app.services import renderer
from app.services.ffmpeg_utils import resolve_ffmpeg
from app.services.look import (
    LOOK_FIELDS,
    LOOK_PRESET_IDS,
    LOOK_PRESETS,
    FrameLook,
    grade_pixel,
    look_factors,
    look_is_neutral,
    look_preset,
    vignette_alpha,
)
from app.services.renderer import render_project

ENGINE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "engine"
LOOK_JSON = ENGINE / "look.json"
VECTORS = json.loads((ENGINE / "__tests__" / "parity_vectors.json").read_text("utf-8"))
EPS = 1e-6


def test_look_table_matches_frontend() -> None:
    frontend = json.loads(LOOK_JSON.read_text(encoding="utf-8"))
    backend = {
        "fields": list(LOOK_FIELDS),
        "brightnessGain": look_module.BRIGHTNESS_GAIN,
        "contrastGain": look_module.CONTRAST_GAIN,
        "saturationGain": look_module.SATURATION_GAIN,
        "luma": list(look_module.LUMA),
        "warmDrop": list(look_module.WARM_DROP),
        "coolDrop": list(look_module.COOL_DROP),
        "vignetteMax": look_module.VIGNETTE_MAX,
        "vignetteStops": [list(stop) for stop in look_module.VIGNETTE_STOPS],
        "step": look_module.LOOK_STEP,
        "presets": LOOK_PRESETS,
    }
    assert backend == frontend


def test_one_tap_looks_are_the_six_named_ones() -> None:
    assert LOOK_PRESET_IDS == ("natural", "vivid", "soft", "warm", "cool", "black-and-white")
    for preset in LOOK_PRESETS:
        assert tuple(preset["look"]) == LOOK_FIELDS
        assert VideoLook(**preset["look"]).model_dump() == preset["look"]
    assert look_is_neutral(VideoLook(**look_preset("natural")))
    assert look_preset("black-and-white")["saturation"] == -1
    assert look_preset("sepia") is None


def test_model_defaults_to_an_untouched_look() -> None:
    assert look_is_neutral(VideoLook())
    assert look_is_neutral(VideoStyle().look)
    assert not look_is_neutral(VideoLook(vignette=0.1))


def test_edl_saved_before_the_look_loads_untouched() -> None:
    edl = ProjectEDL(
        projectId="old_project",
        source=SourceMedia(filename="a.mp4", width=1280, height=720, fps=30.0, duration=5.0),
    )
    saved = json.loads(edl.model_dump_json())
    del saved["style"]["look"]
    assert ProjectEDL.model_validate(saved) == edl
    saved["style"]["look"] = {"warmth": 0.3}
    assert ProjectEDL.model_validate(saved).style.look == VideoLook(warmth=0.3)


def test_model_pulls_look_values_into_range() -> None:
    look = VideoLook(brightness=4, contrast=-9, saturation="lots", warmth=None, vignette=-0.5)
    assert look.model_dump() == {
        "brightness": 1.0,
        "contrast": -1.0,
        "saturation": 0.0,
        "warmth": 0.0,
        "vignette": 0.0,
    }
    assert VideoStyle(look="sepia").look == VideoLook()
    assert VideoStyle(look=None).look == VideoLook()


def test_factors_at_the_ends_of_each_range() -> None:
    assert look_factors(VideoLook()) == look_module.LookFactors(1.0, 1.0, 1.0, (1.0, 1.0, 1.0), 0.0)
    assert look_factors(VideoLook(brightness=1)).brightness == pytest.approx(1.4)
    assert look_factors(VideoLook(brightness=-1)).brightness == pytest.approx(0.6)
    assert look_factors(VideoLook(contrast=1)).contrast == pytest.approx(1.5)
    assert look_factors(VideoLook(saturation=-1)).saturation == 0.0
    warm = look_factors(VideoLook(warmth=1)).tint
    cool = look_factors(VideoLook(warmth=-1)).tint
    assert warm[0] == 1.0 and warm[2] < warm[1] < 1.0
    assert cool[2] == 1.0 and cool[0] < cool[1] < 1.0


@pytest.mark.parametrize(
    "vector", VECTORS["looks"], ids=[json.dumps(vector["look"]) for vector in VECTORS["looks"]]
)
def test_look_maths_parity_with_frontend(vector: dict) -> None:
    look = VideoLook(**vector["look"])
    factors = look_factors(look)
    expected = vector["factors"]
    assert abs(factors.brightness - expected["brightness"]) <= EPS
    assert abs(factors.contrast - expected["contrast"]) <= EPS
    assert abs(factors.saturation - expected["saturation"]) <= EPS
    assert abs(factors.vignette - expected["vignette"]) <= EPS
    for actual, wanted in zip(factors.tint, expected["tint"]):
        assert abs(actual - wanted) <= EPS
    for pixel, wanted_pixel in zip(VECTORS["lookPixels"], vector["expected"]):
        graded = grade_pixel(tuple(pixel), look)
        for actual, wanted in zip(graded, wanted_pixel):
            assert abs(actual - wanted) <= EPS, f"{pixel} -> {graded}"


@pytest.mark.parametrize(
    "vector", VECTORS["looks"], ids=[json.dumps(vector["look"]) for vector in VECTORS["looks"]]
)
def test_export_grades_frames_the_way_the_maths_says(vector: dict) -> None:
    look = VideoLook(**vector["look"])
    pixels = VECTORS["lookPixels"]
    # One row of sample pixels, as the blue, green, red bytes of a frame.
    frame = np.array(
        [[[round(channel * 255) for channel in reversed(pixel)] for pixel in pixels]],
        dtype=np.uint8,
    )
    graded = FrameLook(look, 0, 0).grade(frame)
    assert graded.dtype == np.uint8 and graded.shape == frame.shape
    for index in range(len(pixels)):
        blue, green, red = (int(value) / 255.0 for value in frame[0, index])
        wanted = grade_pixel((red, green, blue), look)
        actual = [int(value) for value in graded[0, index][::-1]]
        for got, want in zip(actual, wanted):
            # Each step rounds to a whole level, so a level or two can go astray.
            assert abs(got - want * 255.0) <= 2.0, f"{pixels[index]}: {actual} vs {wanted}"


def test_vignette_parity_with_frontend() -> None:
    for vector in VECTORS["vignette"]:
        alpha = vignette_alpha(vector["distance"], vector["amount"])
        assert abs(alpha - vector["alpha"]) <= EPS, vector


def test_vignette_darkens_the_corners_and_leaves_the_middle() -> None:
    picture = np.full((90, 160, 3), 200, dtype=np.uint8)
    shaded = FrameLook(VideoLook(vignette=1), 160, 90).vignette(picture)
    assert shaded[45, 80].tolist() == [200, 200, 200]
    corner = int(shaded[0, 0, 0])
    assert abs(corner - 200 * (1 - vignette_alpha(1.0, 1.0))) <= 4
    edge = int(shaded[45, 0, 0])
    assert corner < edge < 200
    # The same share of every channel, so the color does not shift.
    tinted = np.empty((90, 160, 3), dtype=np.uint8)
    tinted[:] = (40, 120, 240)
    dark = FrameLook(VideoLook(vignette=0.6), 160, 90).vignette(tinted)[0, 0]
    assert abs(dark[0] / 40 - dark[2] / 240) < 0.03


def test_untouched_look_returns_the_frame_it_was_given() -> None:
    frame = np.random.default_rng(7).integers(0, 256, (36, 64, 3), dtype=np.uint8)
    look = FrameLook(VideoLook(), 64, 36)
    assert look.neutral
    assert look.grade(frame) is frame
    assert look.vignette(frame) is frame
    # A look that is only a vignette leaves the colors alone.
    only_vignette = FrameLook(VideoLook(vignette=0.5), 64, 36)
    assert only_vignette.grade(frame) is frame


def test_grading_does_not_write_into_the_source_frame() -> None:
    frame = np.full((8, 8, 3), 120, dtype=np.uint8)
    original = frame.copy()
    graded = FrameLook(VideoLook(brightness=0.5, saturation=0.4, warmth=0.5), 8, 8).grade(frame)
    assert np.array_equal(frame, original)
    assert not np.array_equal(graded, original)


SOURCE_COLOR = (200, 120, 60)  # red, green, blue


def _solid_project(tmp_path: Path, **style: object) -> ProjectEDL:
    """A half-second recording of one flat color, 320 by 180."""
    red, green, blue = SOURCE_COLOR
    subprocess.run(
        [
            resolve_ffmpeg(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x{red:02x}{green:02x}{blue:02x}:s=320x180:r=30:d=0.5",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(tmp_path / "normalized.mp4"),
        ],
        check=True,
        capture_output=True,
    )
    return ProjectEDL(
        projectId="flat",
        source=SourceMedia(
            filename="flat.mp4",
            width=320,
            height=180,
            fps=30.0,
            duration=0.5,
            hasAudio=False,
            mediaUrl="/media/flat/normalized.mp4",
        ),
        style=VideoStyle(captions={"enabled": False}, **style),
        status="ready",
    )


def _first_frame(path: Path) -> np.ndarray:
    capture = cv2.VideoCapture(str(path))
    try:
        ok, frame = capture.read()
    finally:
        capture.release()
    assert ok
    return frame


def _render(tmp_path: Path, edl: ProjectEDL, name: str) -> np.ndarray:
    output = tmp_path / f"{name}.mp4"
    render_project(tmp_path, edl, output, preset="social-720p")
    return _first_frame(output)


def test_export_with_an_untouched_look_never_runs_the_look(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edl = _solid_project(tmp_path)

    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("the look ran on an untouched project")

    monkeypatch.setattr(renderer.FrameLook, "grade", fail)
    monkeypatch.setattr(renderer.FrameLook, "vignette", fail)
    frame = _render(tmp_path, edl, "plain")
    assert frame.shape[:2] == (720, 1280)


def test_export_applies_the_look_to_the_recording_and_not_the_backdrop(
    tmp_path: Path,
) -> None:
    plain = _render(tmp_path, _solid_project(tmp_path), "plain")
    look = VideoLook(brightness=-0.4, contrast=0.3, saturation=-0.6, warmth=-0.5)
    graded = _render(tmp_path, _solid_project(tmp_path, look=look), "graded")

    middle = (slice(340, 380), slice(620, 660))
    source = plain[middle].reshape(-1, 3).mean(axis=0)[::-1] / 255.0
    wanted = np.array(grade_pixel(tuple(source), look)) * 255.0
    actual = graded[middle].reshape(-1, 3).mean(axis=0)[::-1]
    assert np.abs(actual - wanted).max() <= 6, f"{actual} vs {wanted}"
    assert np.abs(actual - source * 255.0).max() > 20

    # The top-left corner of the frame is backdrop in both.
    backdrop = (slice(4, 24), slice(4, 24))
    assert (
        np.abs(plain[backdrop].astype(int) - graded[backdrop].astype(int)).max() <= 3
    )


def test_export_draws_the_vignette_over_the_recording(tmp_path: Path) -> None:
    plain = _render(tmp_path, _solid_project(tmp_path), "plain")
    shaded = _render(
        tmp_path, _solid_project(tmp_path, look=VideoLook(vignette=1), cornerRadius=0), "shaded"
    )
    middle = (slice(350, 370), slice(630, 650))
    assert np.abs(plain[middle].astype(int) - shaded[middle].astype(int)).max() <= 4
    pad = round(VideoStyle().padding * 720 / 1080)
    _, _, left, top = renderer._compute_inner_rect(1280, 720, pad, 320, 180)
    # Just inside the top-left corner of the recording.
    inside = (slice(top + 4, top + 10), slice(left + 4, left + 10))
    ratio = shaded[inside].mean() / plain[inside].mean()
    assert ratio == pytest.approx(1 - vignette_alpha(0.98, 1.0), abs=0.08)
    # The backdrop beside the recording is not darkened.
    beside = (slice(350, 370), slice(4, left - 30))
    assert np.abs(plain[beside].astype(int) - shaded[beside].astype(int)).max() <= 3


def test_look_reads_any_object_with_the_five_fields() -> None:
    loose = SimpleNamespace(brightness=0.2, contrast=0, saturation=0, warmth=0, vignette=0)
    assert not look_is_neutral(loose)
    assert look_factors(loose).brightness == pytest.approx(1.08)
    assert look_is_neutral(SimpleNamespace())
