from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import ImageFont
from pydantic import ValidationError

from app.main import app
from app.models import CaptionStyle, ProjectEDL, SourceMedia, TranscriptWord
from app.services import caption_styles
from app.services.caption_styles import (
    CAPTION_FONT_IDS,
    CAPTION_FONTS,
    CAPTION_PRESET_IDS,
    CAPTION_PRESETS,
    FONT_DIR,
    caption_look,
)
from app.services.renderer import CAPTION_SIZE_FACTORS, _CaptionRenderer
from app.services.subtitles import export_subtitles

PRESETS_JSON = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "engine"
    / "caption-presets.json"
)

LOOK_JSON = PRESETS_JSON.with_name("caption-look.json")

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
    **look: object,
) -> np.ndarray:
    """Draw one caption. Extra keywords are the font, scale, color and capitals fields."""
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
        look=caption_look(CaptionStyle(preset=preset, **look)) if look else None,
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


# --- Font, size, color and capitals -------------------------------------------


def _near(canvas: np.ndarray, color: str, tolerance: int = 6) -> int:
    """How many pixels are within tolerance of a hex color."""
    target = np.array(caption_styles.hex_to_rgb(color)[::-1])
    return int(np.all(np.abs(canvas.astype(int) - target) <= tolerance, axis=2).sum())


def test_look_table_matches_frontend() -> None:
    frontend = json.loads(LOOK_JSON.read_text(encoding="utf-8"))
    backend = {
        "pillAccent": caption_styles.PILL_ACCENT,
        "pillAlpha": caption_styles.PILL_ALPHA,
        "scaleMin": caption_styles.CAPTION_SCALE_MIN,
        "scaleMax": caption_styles.CAPTION_SCALE_MAX,
        "darkFill": caption_styles.DARK_FILL,
        "lowContrast": caption_styles.LOW_CONTRAST,
        "guardStroke": caption_styles.GUARD_STROKE,
        "fonts": CAPTION_FONTS,
    }
    assert backend == frontend


@pytest.mark.parametrize("font", CAPTION_FONTS, ids=CAPTION_FONT_IDS)
def test_font_table_holds_the_metrics_of_the_bundled_file(font: dict) -> None:
    path = FONT_DIR / font["file"]
    assert path.is_file()
    assert (FONT_DIR / f"LICENSE-{font['id']}.txt").is_file()
    size = 1000
    loaded = ImageFont.truetype(str(path), size)
    ascent, descent = loaded.getmetrics()
    _, top, _, bottom = loaded.getbbox("Ag")
    measured = [
        (ascent - top) / size,
        (bottom - ascent) / size,
        ascent / size,
        descent / size,
    ]
    listed = [font["capHeight"], font["descent"], font["lineAscent"], font["lineDescent"]]
    assert measured == pytest.approx(listed, abs=0.002)


def test_model_defaults_leave_the_preset_look_alone() -> None:
    style = CaptionStyle()
    assert (style.font, style.scale, style.uppercase) == ("default", 1.0, False)
    assert (style.textColor, style.accentColor, style.boxColor, style.boxOpacity) == (
        None,
        None,
        None,
        None,
    )
    for font in ("default", *CAPTION_FONT_IDS):
        assert CaptionStyle(font=font).font == font


def test_edl_saved_before_the_look_fields_loads_with_defaults() -> None:
    edl = ProjectEDL(
        projectId="old_project",
        source=SourceMedia(filename="a.mp4", width=1280, height=720, fps=30.0, duration=5.0),
    )
    saved = json.loads(edl.model_dump_json())
    for field in (
        "font",
        "scale",
        "textColor",
        "accentColor",
        "boxColor",
        "boxOpacity",
        "uppercase",
    ):
        del saved["style"]["captions"][field]
    assert ProjectEDL.model_validate(saved) == edl


def test_model_falls_back_on_look_values_it_does_not_know() -> None:
    style = CaptionStyle(
        font="papyrus",
        scale=9,
        textColor="yellow",
        accentColor="#FFAA00",
        boxColor=12,
        boxOpacity=3,
    )
    assert style.font == "default"
    assert style.scale == 2.5
    assert style.textColor is None
    assert style.accentColor == "#ffaa00"
    assert style.boxColor is None
    assert style.boxOpacity == 1.0
    assert CaptionStyle(scale=0.1).scale == 0.5
    assert CaptionStyle(scale="big", boxOpacity="half").model_dump()["scale"] == 1.0
    assert CaptionStyle(boxOpacity="half").boxOpacity is None


@pytest.mark.parametrize("preset", CAPTION_PRESET_IDS)
def test_default_look_draws_what_the_preset_drew_before(preset: str) -> None:
    for ratio in FRAMES:
        for position in ("top", "bottom"):
            plain = _draw(preset, frame=FRAMES[ratio], position=position)
            with_defaults = _draw(
                preset, frame=FRAMES[ratio], position=position, font="default", scale=1.0
            )
            assert np.array_equal(plain, with_defaults), f"{preset} {ratio} {position}"


@pytest.mark.parametrize("preset", CAPTION_PRESET_IDS)
def test_each_font_draws_its_own_letters(preset: str) -> None:
    drawn = {font: _draw(preset, highlight=False, font=font) for font in CAPTION_FONT_IDS}
    fonts = list(drawn)
    for index, font in enumerate(fonts):
        for other in fonts[index + 1 :]:
            assert not np.array_equal(drawn[font], drawn[other]), f"{font} looks like {other}"


@pytest.mark.parametrize("ratio", list(FRAMES))
@pytest.mark.parametrize("position", ["top", "bottom"])
@pytest.mark.parametrize("font", CAPTION_FONT_IDS)
@pytest.mark.parametrize("preset", CAPTION_PRESET_IDS)
def test_largest_scale_stays_inside_the_frame(
    preset: str, font: str, position: str, ratio: str
) -> None:
    width, height = FRAMES[ratio]
    canvas = _draw(
        preset,
        frame=FRAMES[ratio],
        position=position,
        size="large",
        highlight=False,
        font=font,
        scale=2.5,
        uppercase=True,
        textColor="#ff00ff",
    )
    ys, xs = np.nonzero(np.all(np.abs(canvas.astype(int) - (255, 0, 255)) <= 40, axis=2))
    assert ys.size > 0, "no caption text found"
    left, right = int(xs.min()), int(xs.max()) + 1
    top, bottom = int(ys.min()), int(ys.max()) + 1
    assert right - left <= width * 0.88
    assert abs((left + right) / 2 - width / 2) <= 4
    assert 0 <= top and bottom <= height
    # The text keeps a gap to the edge it sits on.
    assert (top if position == "top" else height - bottom) > 0


@pytest.mark.parametrize("preset", CAPTION_PRESET_IDS)
def test_scale_makes_the_text_smaller_and_larger(preset: str) -> None:
    def height_at(scale: float) -> int:
        canvas = _draw(preset, highlight=False, font="inter", scale=scale, textColor="#ff00ff")
        ys, _ = np.nonzero(np.all(np.abs(canvas.astype(int) - (255, 0, 255)) <= 40, axis=2))
        return int(ys.max() - ys.min())

    small, normal, large = height_at(0.5), height_at(1.0), height_at(1.8)
    assert small < normal < large
    assert large == pytest.approx(normal * 1.8, rel=0.12)


@pytest.mark.parametrize("preset", CAPTION_PRESET_IDS)
def test_text_and_accent_colors_are_the_ones_chosen(preset: str) -> None:
    chosen = {"font": "inter", "scale": 1.8, "textColor": "#ff00ff", "accentColor": "#00e5ff"}
    preset_colors = _draw(preset, font="inter", scale=1.8)
    assert _near(preset_colors, "#ff00ff") == 0 and _near(preset_colors, "#00e5ff") == 0

    # With the highlight off every word is plain text.
    plain = _draw(preset, highlight=False, **chosen)
    assert _near(plain, "#ff00ff") > 50
    assert _near(plain, "#ffffff") == 0 and _near(plain, "#00e5ff") == 0
    assert _near(_draw(preset, **chosen), "#00e5ff") > 50


def test_band_takes_the_box_color_and_opacity() -> None:
    solid = _draw("band", boxColor="#ff0000", boxOpacity=1.0, highlight=False)
    assert tuple(int(v) for v in solid[-2, 4]) == (0, 0, 255)
    clear = _draw("band", boxColor="#ff0000", boxOpacity=0.0, highlight=False)
    assert tuple(int(v) for v in clear[-2, 4]) == BACKGROUND
    half = _draw("band", boxColor="#ff0000", boxOpacity=0.5, highlight=False)
    blue, green, red = (int(v) for v in half[-2, 4])
    assert red > 150 and blue < 50


def test_pill_takes_the_box_color_and_opacity() -> None:
    solid = _draw("pill", boxColor="#ff0000", boxOpacity=1.0, highlight=False)
    assert _near(solid, "#ff0000", 3) > 500
    # A clear box leaves only the letters and their outline.
    clear = _draw("pill", boxOpacity=0.0, highlight=False)
    default = _draw("pill", highlight=False)
    assert (clear != np.array(BACKGROUND, dtype=np.uint8)).any(axis=2).sum() < (
        default != np.array(BACKGROUND, dtype=np.uint8)
    ).any(axis=2).sum() // 2


@pytest.mark.parametrize("preset", CAPTION_PRESET_IDS)
def test_uppercase_draws_the_words_in_capitals(preset: str) -> None:
    lower = _words("here is the live code editor")
    upper = _words("HERE IS THE LIVE CODE EDITOR")
    assert np.array_equal(
        _draw(preset, words=lower, font="montserrat", uppercase=True),
        _draw(preset, words=upper, font="montserrat"),
    )
    assert not np.array_equal(
        _draw(preset, words=lower, font="montserrat"),
        _draw(preset, words=upper, font="montserrat"),
    )


def test_text_the_color_of_its_box_gets_an_outline() -> None:
    ink = caption_styles.CAPTION_INK
    for preset in ("pill", "band"):
        readable = _draw(
            preset, textColor="#ffffff", boxColor="#0000ff", boxOpacity=1.0, highlight=False
        )
        assert _near(readable, ink) == 0
        same = _draw(
            preset, textColor="#ffffff", boxColor="#ffffff", boxOpacity=1.0, highlight=False
        )
        assert _near(same, ink) > 50, f"{preset} drew white on white with no outline"
        # The text keeps the color that was chosen.
        assert _near(same, "#ffffff", 0) > 500


@pytest.mark.parametrize("preset", ["minimal", "outline", "karaoke", "pop"])
def test_dark_text_gets_a_light_outline_or_shadow(preset: str) -> None:
    def light_pixels(canvas: np.ndarray) -> int:
        return int(np.all(canvas > 150, axis=2).sum())

    dark = _draw(preset, textColor="#0a0a10", accentColor="#0a0a10")
    assert light_pixels(dark) > 50
    assert _near(dark, "#0a0a10", 3) > 50


def test_subtitle_files_ignore_the_look_fields() -> None:
    def subtitles(**captions: object) -> tuple[str, str]:
        edl = ProjectEDL(
            projectId="subs",
            source=SourceMedia(filename="a.mp4", width=1280, height=720, fps=30.0, duration=6.0),
            words=_words(),
        )
        edl.style.captions = CaptionStyle(**captions)
        return export_subtitles(edl, "srt"), export_subtitles(edl, "vtt")

    assert subtitles() == subtitles(
        font="bebas-neue",
        scale=2.0,
        textColor="#fde047",
        accentColor="#166534",
        boxColor="#1e3a8a",
        boxOpacity=0.3,
        uppercase=True,
    )


# --- Font files for the preview ------------------------------------------------


@pytest.mark.parametrize("font", CAPTION_FONTS, ids=CAPTION_FONT_IDS)
def test_font_route_serves_each_caption_font_with_a_cache_header(font: dict) -> None:
    response = TestClient(app).get(f"/api/fonts/{font['file']}")
    assert response.status_code == 200
    assert response.content == (FONT_DIR / font["file"]).read_bytes()
    assert response.headers["content-type"] in ("font/otf", "font/ttf")
    assert "max-age=" in response.headers["cache-control"]
    assert "public" in response.headers["cache-control"]


@pytest.mark.parametrize(
    "name",
    [
        "LICENSE-inter.txt",
        "inter-bold.otf",
        "Arial.ttf",
        "../main.py",
        "..%2Fmain.py",
        "..%2F..%2F..%2Fetc%2Fpasswd",
        "%2e%2e/models.py",
        "Inter-Bold.otf/extra",
        "Inter-Bold.otf%00.txt",
    ],
)
def test_font_route_serves_nothing_outside_the_font_list(name: str) -> None:
    response = TestClient(app).get(f"/api/fonts/{name}")
    assert response.status_code == 404
    assert "cache-control" not in response.headers
