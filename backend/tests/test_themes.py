from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

import numpy as np
import pytest
from PIL import ImageFont

from app.models import (
    DEFAULT_SHADOW_STRENGTH,
    CaptionStyle,
    ChapterMarker,
    ProjectEDL,
    SourceMedia,
    ThemeId,
    TranscriptWord,
    VideoStyle,
)
from app.services import themes
from app.services.backdrops import ALL_IDS, build_backdrop
from app.services.caption_styles import (
    CAPTION_ACCENT,
    CAPTION_FONT_IDS,
    CAPTION_PRESET_IDS,
    PILL_ACCENT,
    caption_look,
    contrast_ratio,
    hex_to_rgb,
)
from app.services.renderer import (
    CAPTION_SIZE_FACTORS,
    _apply_drop_shadow,
    _CaptionRenderer,
    _ChapterRenderer,
    _load_caption_font,
)
from app.services.themes import (
    DEFAULT_ACCENT,
    THEME_CAPTION_FIELDS,
    THEME_IDS,
    THEME_STYLE_FIELDS,
    THEMES,
    apply_theme,
    shadow_opacity,
    theme_matches,
)

ENGINE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "engine"
THEMES_JSON = ENGINE / "themes.json"
VECTORS = json.loads((ENGINE / "__tests__" / "parity_vectors.json").read_text("utf-8"))


def _edl(**style: object) -> ProjectEDL:
    return ProjectEDL(
        projectId="themed",
        source=SourceMedia(filename="a.mp4", width=1280, height=720, fps=30.0, duration=5.0),
        style=VideoStyle(**style),
    )


def _themed(theme_id: str) -> VideoStyle:
    style = VideoStyle()
    apply_theme(style, theme_id)
    return style


def test_theme_table_matches_frontend() -> None:
    frontend = json.loads(THEMES_JSON.read_text(encoding="utf-8"))
    assert THEMES == frontend["themes"]
    assert frontend["shadow"] == {
        "defaultStrength": themes.SHADOW_DEFAULT_STRENGTH,
        "defaultOpacity": themes.SHADOW_DEFAULT_OPACITY,
        "maxOpacity": themes.SHADOW_MAX_OPACITY,
        "drop": themes.SHADOW_DROP,
        "blur": themes.SHADOW_BLUR,
    }
    assert frontend["defaultAccent"] == DEFAULT_ACCENT
    assert themes.SHADOW_DEFAULT_STRENGTH == DEFAULT_SHADOW_STRENGTH


def test_there_are_ten_themes_with_names_of_their_own() -> None:
    assert THEME_IDS == get_args(ThemeId)
    assert len(THEME_IDS) == len(set(THEME_IDS)) == 10
    assert len({item["label"] for item in THEMES}) == 10
    for item in THEMES:
        assert tuple(item["style"]) == THEME_STYLE_FIELDS
        assert tuple(item["captions"]) == THEME_CAPTION_FIELDS
        assert 10 <= len(item["hint"]) <= 70


def test_no_two_themes_share_a_stage_or_an_accent() -> None:
    stages = [
        (item["style"]["backdrop"], item["style"]["backdropColor"], item["style"]["backdropColor2"])
        for item in THEMES
    ]
    assert len(set(stages)) == len(THEMES)
    accents = [item["style"]["accentColor"] for item in THEMES]
    assert len(set(accents)) == len(THEMES)


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_theme_values_are_ones_the_model_accepts(theme_id: str) -> None:
    spec = themes.theme(theme_id)
    assert spec is not None
    assert spec["style"]["backdrop"] in ALL_IDS
    assert spec["style"]["headingFont"] in ("default", *CAPTION_FONT_IDS)
    assert spec["captions"]["preset"] in CAPTION_PRESET_IDS
    assert spec["captions"]["font"] in ("default", *CAPTION_FONT_IDS)
    style = _themed(theme_id)
    # Validation pulls a value it does not accept back to a default, so a
    # style that comes through unchanged holds only values the model takes.
    assert VideoStyle.model_validate(style.model_dump()) == style
    assert style.theme == theme_id


def test_midnight_is_the_look_a_new_project_has() -> None:
    assert theme_matches(VideoStyle(), "midnight")
    themed = _themed("midnight")
    assert themed.model_dump(exclude={"theme"}) == VideoStyle().model_dump(exclude={"theme"})


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_applying_a_theme_touches_only_the_fields_it_sets(theme_id: str) -> None:
    before = VideoStyle(
        aspectRatio="9:16",
        backdropBlur=12,
        targetDurationSec=60,
        silenceMode="speedup",
        look={"warmth": 0.3},
        captions=CaptionStyle(
            enabled=False, position="top", size="large", scale=1.4, uppercase=True
        ),
    )
    after = before.model_copy(deep=True)
    apply_theme(after, theme_id)
    kept_style = {"theme", *THEME_STYLE_FIELDS, "captions"}
    assert after.model_dump(exclude=kept_style) == before.model_dump(exclude=kept_style)
    kept_captions = set(THEME_CAPTION_FIELDS)
    assert after.captions.model_dump(exclude=kept_captions) == before.captions.model_dump(
        exclude=kept_captions
    )
    assert theme_matches(after, theme_id)


def test_a_theme_stops_matching_once_one_of_its_values_changes() -> None:
    style = _themed("clean-light")
    assert theme_matches(style, "clean-light")
    assert not theme_matches(style, "paper")
    assert not theme_matches(style, None)
    style.padding += 2
    assert not theme_matches(style, "clean-light")
    restored = _themed("clean-light")
    restored.captions.textColor = "#000000"
    assert not theme_matches(restored, "clean-light")
    # A value the theme does not set leaves it matching.
    untouched = _themed("clean-light")
    untouched.aspectRatio = "1:1"
    untouched.look.contrast = 0.2
    assert theme_matches(untouched, "clean-light")


def test_edl_saved_before_themes_loads_with_nothing_changed() -> None:
    edl = _edl()
    saved = json.loads(edl.model_dump_json())
    for field in ("theme", "accentColor", "headingFont", "shadowStrength", "look"):
        del saved["style"][field]
    loaded = ProjectEDL.model_validate(saved)
    assert loaded == edl
    assert loaded.style.theme is None
    assert loaded.style.accentColor is None
    assert loaded.style.headingFont == "default"
    assert loaded.style.shadowStrength == DEFAULT_SHADOW_STRENGTH


def test_model_falls_back_on_theme_values_it_does_not_know() -> None:
    style = VideoStyle(
        theme="neon", accentColor="orange", headingFont="papyrus", shadowStrength=7
    )
    assert style.theme is None
    assert style.accentColor is None
    assert style.headingFont == "default"
    assert style.shadowStrength == 1.0
    assert VideoStyle(shadowStrength="dark").shadowStrength == DEFAULT_SHADOW_STRENGTH
    assert VideoStyle(accentColor="#F26A1B").accentColor == "#f26a1b"


def test_shadow_strength_keeps_the_shadow_projects_had() -> None:
    assert shadow_opacity(DEFAULT_SHADOW_STRENGTH) == 0.55
    assert shadow_opacity(0) == 0.0
    assert shadow_opacity(1) == pytest.approx(0.9)
    steps = [shadow_opacity(value / 20) for value in range(21)]
    assert steps == sorted(steps)
    for vector in VECTORS["shadowOpacity"]:
        assert shadow_opacity(vector["strength"]) == pytest.approx(vector["opacity"], abs=1e-6)


def test_default_strength_draws_the_shadow_as_before() -> None:
    backdrop = build_backdrop(640, 360, VideoStyle())
    rect = (480, 270, 80, 45, 12)
    plain = _apply_drop_shadow(backdrop, *rect)
    assert np.array_equal(
        _apply_drop_shadow(backdrop, *rect, shadow_opacity(DEFAULT_SHADOW_STRENGTH)), plain
    )
    soft = _apply_drop_shadow(backdrop, *rect, shadow_opacity(0.2))
    strong = _apply_drop_shadow(backdrop, *rect, shadow_opacity(1.0))
    # Just under the recording, where the shadow falls.
    under = (slice(318, 322), slice(300, 340))
    assert soft[under].mean() > plain[under].mean() > strong[under].mean()


def test_caption_accent_follows_the_video_accent() -> None:
    assert caption_look(CaptionStyle()).accent == PILL_ACCENT
    assert caption_look(CaptionStyle(), None).recolored is False
    assert caption_look(CaptionStyle(preset="karaoke")).accent == CAPTION_ACCENT
    followed = caption_look(CaptionStyle(), "#f26a1b")
    assert (followed.accent, followed.recolored) == ("#f26a1b", True)
    own = caption_look(CaptionStyle(accentColor="#52525b"), "#ffffff")
    assert own.accent == "#52525b"
    for vector in VECTORS["captionAccents"]:
        look = caption_look(CaptionStyle(**vector["captions"]), vector["accent"])
        assert {"accent": look.accent, "recolored": look.recolored} == vector["expected"]


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_theme_captions_can_be_read(theme_id: str) -> None:
    style = _themed(theme_id)
    look = caption_look(style.captions, style.accentColor)
    if style.captions.preset in ("pill", "band"):
        assert contrast_ratio(look.text, look.box) >= 4.5
    if style.captions.preset == "pill":
        # The spoken word sits on a box of the accent color.
        assert contrast_ratio(look.text, look.accent) >= 3.0
    words = [
        TranscriptWord(id=f"w_{index}", text=word, start=index * 0.5, end=index * 0.5 + 0.4)
        for index, word in enumerate("Here is the live code editor".split())
    ]
    canvas = build_backdrop(1280, 720, style)
    before = canvas.copy()
    _CaptionRenderer(
        words,
        1280,
        720,
        style.captions.position,
        True,
        size_factor=CAPTION_SIZE_FACTORS[style.captions.size],
        preset=style.captions.preset,
        look=look,
    ).apply(canvas, 1.2)
    assert not np.array_equal(canvas, before)


def _chapter_card(style: VideoStyle) -> np.ndarray:
    canvas = np.zeros((720, 1280, 3), dtype=np.uint8)
    _ChapterRenderer(
        [ChapterMarker(id="ch_0", time=0.0, title="Setup")],
        1184,
        666,
        48,
        27,
        720,
        accent=style.accentColor,
        heading_font=style.headingFont,
    ).apply(canvas, 1.0)
    return canvas


def _count(canvas: np.ndarray, color: str) -> int:
    target = np.array(hex_to_rgb(color)[::-1])
    return int(np.all(np.abs(canvas.astype(int) - target) <= 4, axis=2).sum())


def test_chapter_card_keeps_its_look_until_an_accent_or_font_is_set() -> None:
    plain = _chapter_card(VideoStyle())
    by_default = np.zeros_like(plain)
    _ChapterRenderer(
        [ChapterMarker(id="ch_0", time=0.0, title="Setup")], 1184, 666, 48, 27, 720
    ).apply(by_default, 1.0)
    assert np.array_equal(plain, by_default)
    assert _count(plain, DEFAULT_ACCENT) > 0

    orange = _chapter_card(VideoStyle(accentColor="#f26a1b"))
    assert _count(orange, "#f26a1b") > 0
    assert _count(orange, DEFAULT_ACCENT) == 0

    if not isinstance(_load_caption_font(28), ImageFont.FreeTypeFont):
        pytest.skip("no TrueType font to compare with")
    slab = _chapter_card(VideoStyle(headingFont="roboto-slab"))
    assert not np.array_equal(slab, plain)
