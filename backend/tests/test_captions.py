from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from app.models import CaptionStyle, ProjectEDL, SourceMedia, TranscriptWord
from app.services import caption_styles
from app.services.caption_styles import CAPTION_PRESET_IDS, CAPTION_PRESETS
from app.services.renderer import CAPTION_SIZE_FACTORS, _CaptionRenderer
from app.services.subtitles import export_subtitles

PRESETS_JSON = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "engine"
    / "caption-presets.json"
)

STYLED = [preset for preset in CAPTION_PRESET_IDS if preset != "pill"]
FRAMES = {"16:9": (1280, 720), "1:1": (720, 720), "9:16": (720, 1280)}
BACKGROUND = (70, 110, 60)


def _words(text: str = "Here is the live code editor. Click run to ship it") -> list[TranscriptWord]:
    return [
        TranscriptWord(id=f"w_{index}", text=word, start=index * 0.5, end=index * 0.5 + 0.4)
        for index, word in enumerate(text.split())
    ]


def _draw(
    preset: str,
    t: float = 1.7,
    *,
    frame: tuple[int, int] = (1280, 720),
    position: str = "bottom",
    size: str = "medium",
    highlight: bool = True,
    words: list[TranscriptWord] | None = None,
) -> np.ndarray:
    width, height = frame
    canvas = np.empty((height, width, 3), dtype=np.uint8)
    canvas[:] = BACKGROUND
    renderer = _CaptionRenderer(
        words if words is not None else _words(),
        width,
        height,
        position,
        highlight,
        size_factor=CAPTION_SIZE_FACTORS[size],
        preset=preset,
    )
    renderer.apply(canvas, t)
    return canvas


def _changed_box(canvas: np.ndarray) -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) of the pixels the caption touched."""
    changed = np.any(canvas != np.array(BACKGROUND, dtype=np.uint8), axis=2)
    ys, xs = np.nonzero(changed)
    assert ys.size > 0, "caption drew nothing"
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _normalize(table: dict) -> dict:
    presets = [
        {**preset, "shadows": [list(map(float, shadow)) for shadow in preset["shadows"]]}
        for preset in table["presets"]
    ]
    return {**table, "presets": presets}


def test_preset_table_matches_frontend() -> None:
    frontend = json.loads(PRESETS_JSON.read_text(encoding="utf-8"))
    backend = {
        "text": caption_styles.CAPTION_TEXT,
        "accent": caption_styles.CAPTION_ACCENT,
        "ink": caption_styles.CAPTION_INK,
        "bandAlpha": caption_styles.BAND_ALPHA,
        "bandPadY": caption_styles.BAND_PAD_Y,
        "popPairMaxGapSec": caption_styles.POP_PAIR_MAX_GAP_SEC,
        "presets": CAPTION_PRESETS,
    }
    assert _normalize(backend) == _normalize(frontend)


def test_model_accepts_the_six_presets_and_defaults_to_pill() -> None:
    assert CAPTION_PRESET_IDS == ("pill", "minimal", "outline", "band", "karaoke", "pop")
    assert CaptionStyle().preset == "pill"
    for preset in CAPTION_PRESET_IDS:
        assert CaptionStyle(preset=preset).preset == preset
    with pytest.raises(ValidationError):
        CaptionStyle(preset="neon")


def test_edl_saved_without_a_preset_loads_as_pill() -> None:
    edl = ProjectEDL(
        projectId="old_project",
        source=SourceMedia(filename="a.mp4", width=1280, height=720, fps=30.0, duration=5.0),
    )
    saved = json.loads(edl.model_dump_json())
    del saved["style"]["captions"]["preset"]
    loaded = ProjectEDL.model_validate(saved)
    assert loaded.style.captions.preset == "pill"
    assert loaded == edl


def test_pill_is_what_the_renderer_draws_by_default() -> None:
    width, height = 1280, 720
    default = np.empty((height, width, 3), dtype=np.uint8)
    default[:] = BACKGROUND
    _CaptionRenderer(_words(), width, height, "bottom", True).apply(default, 1.7)
    assert np.array_equal(default, _draw("pill"))


@pytest.mark.parametrize("preset", STYLED)
def test_each_preset_draws_its_own_look(preset: str) -> None:
    canvas = _draw(preset)
    assert not np.array_equal(canvas, _draw("pill"))
    for other in STYLED:
        if other != preset:
            assert not np.array_equal(canvas, _draw(other)), f"{preset} looks like {other}"


def _text_box(canvas: np.ndarray) -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) of the white caption text."""
    ys, xs = np.nonzero(np.all(canvas > 200, axis=2))
    assert ys.size > 0, "no caption text found"
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


@pytest.mark.parametrize("ratio", list(FRAMES))
@pytest.mark.parametrize("size", ["small", "medium", "large"])
@pytest.mark.parametrize("position", ["top", "bottom"])
@pytest.mark.parametrize("preset", STYLED)
def test_caption_is_centered_near_its_edge_and_fits_the_frame(
    preset: str, position: str, size: str, ratio: str
) -> None:
    width, height = FRAMES[ratio]
    canvas = _draw(
        preset, frame=FRAMES[ratio], position=position, size=size, highlight=False
    )
    left, top, right, bottom = _text_box(canvas)

    assert right - left <= width * 0.88
    assert abs((left + right) / 2 - width / 2) <= 3
    # The text sits close to the edge it was asked for.
    gap = top if position == "top" else height - bottom
    assert 0 < gap <= min(width, height) * 0.08

    if preset == "band":
        # The bar runs edge to edge and touches the frame edge.
        bar_left, bar_top, bar_right, bar_bottom = _changed_box(canvas)
        assert (bar_left, bar_right) == (0, width)
        assert bar_top == 0 if position == "top" else bar_bottom == height


@pytest.mark.parametrize("preset", STYLED)
def test_long_line_shrinks_to_fit_a_vertical_frame(preset: str) -> None:
    words = _words("internationalization characteristically misunderstanding uncharacteristically")
    canvas = _draw(
        preset, t=0.2, frame=FRAMES["9:16"], size="large", highlight=False, words=words
    )
    left, _, right, _ = _text_box(canvas)
    assert right - left <= FRAMES["9:16"][0] * 0.88


def test_pop_shows_at_most_two_words_in_larger_type() -> None:
    pop_left, pop_top, pop_right, pop_bottom = _changed_box(_draw("pop"))
    out_left, out_top, out_right, out_bottom = _changed_box(_draw("outline"))
    assert pop_bottom - pop_top > 1.5 * (out_bottom - out_top)
    assert pop_right - pop_left < out_right - out_left


def test_karaoke_fills_words_as_they_are_spoken() -> None:
    accent = np.array(caption_styles.hex_to_rgb(caption_styles.CAPTION_ACCENT)[::-1])

    def accent_pixels(t: float) -> int:
        canvas = _draw("karaoke", t=t)
        return int(np.all(np.abs(canvas.astype(int) - accent) <= 3, axis=2).sum())

    # All three times show the same six words; only the fill moves on.
    start, middle, later = accent_pixels(0.0), accent_pixels(0.6), accent_pixels(1.1)
    assert start < middle < later


@pytest.mark.parametrize("preset", STYLED)
def test_highlight_off_draws_every_word_the_same(preset: str) -> None:
    # 0.1s and 0.6s fall on different words of the same line.
    plain_first = _draw(preset, t=0.1, highlight=False)
    plain_second = _draw(preset, t=0.6, highlight=False)
    assert np.array_equal(plain_first, plain_second)
    assert not np.array_equal(_draw(preset, t=0.1), _draw(preset, t=0.6))

    accent = np.array(caption_styles.hex_to_rgb(caption_styles.CAPTION_ACCENT)[::-1])
    assert not np.all(np.abs(plain_first.astype(int) - accent) <= 3, axis=2).any()


def test_subtitle_files_ignore_the_caption_preset() -> None:
    words = _words()
    outputs = set()
    for preset in CAPTION_PRESET_IDS:
        edl = ProjectEDL(
            projectId="subs",
            source=SourceMedia(filename="a.mp4", width=1280, height=720, fps=30.0, duration=6.0),
            words=words,
        )
        edl.style.captions.preset = preset
        outputs.add((export_subtitles(edl, "srt"), export_subtitles(edl, "vtt")))
    assert len(outputs) == 1
