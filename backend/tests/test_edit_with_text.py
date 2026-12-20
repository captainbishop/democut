from __future__ import annotations

import copy
import json
import re
import shutil
import uuid
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
from app.models import (
    CaptionStyle,
    ChapterMarker,
    CursorStyle,
    CutSegment,
    PointerTrack,
    ProjectEDL,
    SourceMedia,
    TitleCard,
    TranscriptWord,
    VideoStyle,
    ZoomKeyframe,
)
from app.services import director_agent
from app.services.caption_styles import CAPTION_FONT_IDS
from app.services.look import LOOK_PRESET_IDS
from app.services.themes import (
    THEME_CAPTION_FIELDS,
    THEME_IDS,
    THEME_STYLE_FIELDS,
    theme_matches,
)
from app.services.director_agent import (
    _system_prompt,
    command_message,
    run_director_command,
)
from app.services.director_tools import (
    NO_POINTER_NOTE,
    TOOL_FUNCS,
    TOOL_SCHEMAS,
    _sync_words,
    adjust_zoom_scales,
    cannot_apply,
    clear_chapters,
    cut_fillers,
    cut_words_matching,
    execute_tool_calls,
    remove_zoom,
    restore_cut,
    set_captions,
    set_framing,
    set_look,
    set_theme,
    update_chapter,
    update_zoom,
    zoom_on_words,
)

Check = Callable[[ProjectEDL, ProjectEDL], None]

_WORDS = [
    ("um", 0.4, 0.7),
    ("hello", 0.9, 1.3),
    ("world", 1.4, 1.8),
    ("you", 3.0, 3.2),
    ("know", 3.3, 3.6),
    ("edit", 4.0, 4.4),
    ("with", 4.5, 4.8),
    ("it", 4.9, 5.1),
    ("um", 7.0, 7.3),
    ("click", 8.0, 8.4),
    ("deploy", 8.5, 9.0),
    ("dashboard", 14.0, 14.6),
    ("ship", 16.0, 16.5),
]


def _project(project_id: str = "ewt", **style: Any) -> ProjectEDL:
    """A 20 s project: 13 words, two cuts, two zooms, two chapters."""
    words = [
        TranscriptWord(id=f"w_{idx}", text=text, start=start, end=end)
        for idx, (text, start, end) in enumerate(_WORDS)
    ]
    cuts = [
        CutSegment(id="cut_0", start=0.35, end=0.75, reason="filler"),
        CutSegment(id="cut_1", start=2.0, end=2.8, reason="silence"),
    ]
    return ProjectEDL(
        projectId=project_id,
        source=SourceMedia(
            filename="demo.mp4",
            width=1280,
            height=720,
            fps=30.0,
            duration=20.0,
            mediaUrl=f"/media/{project_id}/normalized.mp4",
        ),
        words=_sync_words(words, cuts),
        cuts=cuts,
        zoomKeyframes=[
            ZoomKeyframe(id="zoom_0", start=4.8, end=6.0, scale=1.6),
            ZoomKeyframe(id="zoom_1", start=11.5, end=13.0, scale=1.8),
        ],
        chapters=[
            ChapterMarker(id="chapter_0", time=0.0, title="Intro"),
            ChapterMarker(id="chapter_1", time=5.0, title="Build"),
        ],
        style=VideoStyle(**style),
        status="ready",
    )


def _at(dump: dict[str, Any], path: str) -> Any:
    value: Any = dump
    for key in path.split("."):
        value = value[key]
    return value


def _without(dump: dict[str, Any], paths: tuple[str, ...]) -> str:
    """The EDL as JSON text with the named paths taken out."""
    pruned = copy.deepcopy(dump)
    for path in paths:
        *parents, leaf = path.split(".")
        holder = pruned
        for key in parents:
            holder = holder[key]
        del holder[leaf]
    return json.dumps(pruned, sort_keys=True)


def _assert_only_changed(
    before: ProjectEDL, after: ProjectEDL, paths: tuple[str, ...]
) -> None:
    old, new = before.model_dump(), after.model_dump()
    assert _without(new, paths) == _without(old, paths)
    for path in paths:
        assert _at(new, path) != _at(old, path), f"{path} did not change"


def _run(phrase: str, edl: ProjectEDL) -> director_agent.DirectorResult:
    return run_director_command(edl, phrase, use_fireworks=False)


# --- What a case expects ------------------------------------------------------


def style(**expected: Any) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        for key, value in expected.items():
            assert getattr(after.style, key) == value

    return check


def captions(**expected: Any) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        for key, value in expected.items():
            assert getattr(after.style.captions, key) == value

    return check


def added_cuts(*spans: tuple[float, float, str], cut_words: list[str]) -> Check:
    """The old cuts are intact and exactly these new ones were added."""

    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        old = [cut.model_dump() for cut in before.cuts]
        new = [cut.model_dump() for cut in after.cuts]
        assert all(cut in new for cut in old)
        added = [cut for cut in new if cut not in old]
        assert [(c["start"], c["end"], c["reason"], c["enabled"]) for c in added] == [
            (start, end, reason, True) for start, end, reason in spans
        ]
        assert [word.text for word in after.words if word.cut] == cut_words

    return check


def cuts_enabled(*flags: bool, cut_words: list[str]) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        assert [cut.enabled for cut in after.cuts] == list(flags)
        assert [(c.id, c.start, c.end) for c in after.cuts] == [
            (c.id, c.start, c.end) for c in before.cuts
        ]
        assert [word.text for word in after.words if word.cut] == cut_words

    return check


def zooms(*expected: tuple[float, float, float]) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        assert [(z.start, z.end, z.scale) for z in after.zoomKeyframes] == list(expected)

    return check


def chapters(*expected: tuple[float, str]) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        assert [(c.time, c.title) for c in after.chapters] == list(expected)

    return check


def look(**expected: float) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        for key, value in expected.items():
            assert getattr(after.style.look, key) == pytest.approx(value)

    return check


def both(*checks: Check) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        for one in checks:
            one(before, after)

    return check


def auto_chapters(before: ProjectEDL, after: ProjectEDL) -> None:
    assert len(after.chapters) >= 2
    assert all(chapter.id.startswith("ch_auto_") for chapter in after.chapters)


def tightened(before: ProjectEDL, after: ProjectEDL) -> None:
    assert after.style.silenceMode == "cut"
    assert after.style.silenceThreshold <= 0.45
    assert all(cut.enabled for cut in after.cuts)
    assert any(c.reason == "filler" and c.start == 0.35 for c in after.cuts)


def fitted(target: int) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        assert after.style.targetDurationSec == target
        assert any(c.reason == "filler" and c.start == 0.35 for c in after.cuts)

    return check


def threshold(seconds: float) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        assert after.style.silenceThreshold == seconds
        kept = [c for c in after.cuts if c.reason != "silence"]
        assert [c.model_dump() for c in kept] == [
            c.model_dump() for c in before.cuts if c.reason != "silence"
        ]

    return check


_INTRO, _BUILD = (0.0, "Intro"), (5.0, "Build")
_ZOOM_1, _ZOOM_2 = (4.8, 6.0, 1.6), (11.5, 13.0, 1.8)
_FIT_PATHS = ("style.targetDurationSec", "style.silenceThreshold", "cuts")


def case(
    phrase: str, paths: tuple[str, ...], check: Check, **setup: Any
) -> Any:
    return pytest.param(phrase, paths, check, setup, id=phrase)


_LOOK_FIELDS = (
    "font",
    "size",
    "scale",
    "textColor",
    "accentColor",
    "boxColor",
    "boxOpacity",
    "uppercase",
)
# Captions with every look field, and the fields a reset keeps, off their defaults.
_STYLED_CAPTIONS = CaptionStyle(
    preset="band",
    position="top",
    highlightActiveWord=False,
    font="montserrat",
    size="large",
    scale=1.4,
    textColor="#ffff00",
    accentColor="#008000",
    boxColor="#0000ff",
    boxOpacity=0.5,
    uppercase=True,
)

EDITING_TERMS = [
    # Framing and backdrop
    case("add a drop shadow", ("style.shadow",), style(shadow=True), shadow=False),
    case("remove the shadow", ("style.shadow",), style(shadow=False)),
    case("padding 80", ("style.padding",), style(padding=80)),
    case("increase padding to 100px", ("style.padding",), style(padding=100)),
    case("more padding", ("style.padding",), style(padding=64)),
    case("less padding", ("style.padding",), style(padding=32)),
    case("corner radius 24", ("style.cornerRadius",), style(cornerRadius=24)),
    case("round the corners more", ("style.cornerRadius",), style(cornerRadius=26)),
    case("sharp corners", ("style.cornerRadius",), style(cornerRadius=0)),
    case("square corners", ("style.cornerRadius",), style(cornerRadius=0)),
    case("switch to emerald", ("style.backdrop",), style(backdrop="emerald-dusk")),
    case("use a darker background", ("style.backdrop",), style(backdrop="clean-dark")),
    case(
        "use a darker background",
        ("style.backdrop",),
        style(backdrop="solid-black"),
        backdrop="clean-dark",
    ),
    case("make it vertical", ("style.aspectRatio",), style(aspectRatio="9:16")),
    case("make it square for instagram", ("style.aspectRatio",), style(aspectRatio="1:1")),
    # Cuts
    case(
        "cut from 0:02 to 0:04",
        ("cuts", "words"),
        added_cuts((2.0, 4.0, "manual"), cut_words=["um", "you", "know"]),
    ),
    case(
        "remove 3s to 5s",
        ("cuts", "words"),
        added_cuts(
            (3.0, 5.0, "manual"), cut_words=["um", "you", "know", "edit", "with", "it"]
        ),
    ),
    case(
        "trim the first 2 seconds",
        ("cuts", "words"),
        added_cuts((0.0, 2.0, "manual"), cut_words=["um", "hello", "world"]),
    ),
    case(
        "cut the last 3 seconds",
        ("cuts",),
        added_cuts((17.0, 20.0, "manual"), cut_words=["um"]),
    ),
    case(
        "cut everything after 0:15",
        ("cuts", "words"),
        added_cuts((15.0, 20.0, "manual"), cut_words=["um", "ship"]),
    ),
    case(
        "cut everything before 0:03",
        ("cuts", "words"),
        added_cuts((0.0, 3.0, "manual"), cut_words=["um", "hello", "world"]),
    ),
    case(
        "delete the part between 5 and 7 seconds",
        ("cuts", "words"),
        added_cuts((5.0, 7.0, "manual"), cut_words=["um", "it"]),
    ),
    case(
        "cut the word hello",
        ("cuts", "words"),
        added_cuts((0.9, 1.3, "manual"), cut_words=["um", "hello"]),
    ),
    case(
        "cut the word it",
        ("cuts", "words"),
        added_cuts((4.9, 5.1, "manual"), cut_words=["um", "it"]),
    ),
    case(
        'remove "you know"',
        ("cuts", "words"),
        added_cuts((3.0, 3.6, "manual"), cut_words=["um", "you", "know"]),
    ),
    case(
        "remove all the ums",
        ("cuts", "words"),
        added_cuts((7.0, 7.3, "manual"), cut_words=["um", "um"]),
    ),
    case(
        "remove filler words",
        ("cuts", "words"),
        added_cuts(
            (3.0, 3.6, "filler"),
            (7.0, 7.3, "filler"),
            cut_words=["um", "you", "know", "um"],
        ),
    ),
    case(
        "restore the cut at 2 seconds",
        ("cuts",),
        cuts_enabled(True, False, cut_words=["um"]),
    ),
    case("restore all cuts", ("cuts", "words"), cuts_enabled(False, False, cut_words=[])),
    case("undo all the cuts", ("cuts", "words"), cuts_enabled(False, False, cut_words=[])),
    # Pauses and length
    case("fast-forward pauses at 2.5x", ("style.silenceMode",), style(silenceMode="speedup")),
    case(
        "play pauses at 3x",
        ("style.silenceMode", "style.silenceSpeed"),
        style(silenceMode="speedup", silenceSpeed=3.0),
    ),
    case(
        "treat pauses longer than 0.5s as silence",
        ("style.silenceThreshold", "cuts"),
        threshold(0.5),
    ),
    case("make it 15 seconds long", _FIT_PATHS, fitted(15)),
    # Zooms
    case("set the first zoom to 1.5x", ("zoomKeyframes",), zooms((4.8, 6.0, 1.5), _ZOOM_2)),
    case("delete the zoom at 5 seconds", ("zoomKeyframes",), zooms(_ZOOM_2)),
    case("remove the second zoom", ("zoomKeyframes",), zooms(_ZOOM_1)),
    case("remove all zooms", ("zoomKeyframes",), zooms()),
    case("zoom 2x", ("zoomKeyframes",), zooms((4.8, 6.0, 2.0), (11.5, 13.0, 2.0))),
    case(
        "zoom in from 3 to 6 seconds",
        ("zoomKeyframes",),
        zooms((3.0, 6.0, 1.75), _ZOOM_1, _ZOOM_2),
    ),
    case(
        "add a 2x zoom from 0:03 to 0:06",
        ("zoomKeyframes",),
        zooms((3.0, 6.0, 2.0), _ZOOM_1, _ZOOM_2),
    ),
    case(
        "make the zooms subtler",
        ("zoomKeyframes",),
        zooms((4.8, 6.0, 1.35), (11.5, 13.0, 1.55)),
    ),
    case(
        "make the zooms stronger",
        ("zoomKeyframes",),
        zooms((4.8, 6.0, 1.85), (11.5, 13.0, 2.05)),
    ),
    case(
        "zoom in on the click",
        ("zoomKeyframes",),
        zooms(_ZOOM_1, (7.7, 9.7, 1.75), _ZOOM_2),
    ),
    # Chapters
    case(
        "add a chapter at 0:05 called Setup",
        ("chapters",),
        chapters(_INTRO, _BUILD, (5.0, "Setup")),
    ),
    case(
        'add chapter "Deploy" at 7s',
        ("chapters",),
        chapters(_INTRO, _BUILD, (7.0, "Deploy")),
    ),
    case("move the Build chapter to 0:06", ("chapters",), chapters(_INTRO, (6.0, "Build"))),
    case(
        "rename chapter Intro to Welcome",
        ("chapters",),
        chapters((0.0, "Welcome"), _BUILD),
    ),
    case(
        "rename the second chapter to Shipping",
        ("chapters",),
        chapters(_INTRO, (5.0, "Shipping")),
    ),
    case("remove the chapter Intro", ("chapters",), chapters(_BUILD)),
    case("delete chapter 2", ("chapters",), chapters(_INTRO)),
    case("remove all chapters", ("chapters",), chapters()),
    case("auto-generate chapters", ("chapters",), auto_chapters),
    # Caption font, size, color and capitals
    case(
        "make the captions yellow",
        ("style.captions.textColor",),
        captions(textColor="#ffff00"),
    ),
    case(
        "make the caption box navy",
        ("style.captions.boxColor",),
        captions(boxColor="#000080"),
    ),
    case(
        "make the caption background red",
        ("style.captions.boxColor",),
        both(captions(boxColor="#ff0000"), style(backdrop="midnight-indigo")),
    ),
    case(
        "caption box 50% opacity",
        ("style.captions.boxOpacity",),
        captions(boxOpacity=0.5),
    ),
    case(
        "captions in #1e90ff",
        ("style.captions.textColor",),
        captions(textColor="#1e90ff"),
    ),
    case(
        "use Montserrat for the captions",
        ("style.captions.font",),
        captions(font="montserrat"),
    ),
    case(
        "captions in a code font",
        ("style.captions.font",),
        captions(font="jetbrains-mono"),
    ),
    case("serif captions", ("style.captions.font",), captions(font="roboto-slab")),
    case(
        "use the default font for the captions",
        ("style.captions.font",),
        captions(font="default"),
        captions=CaptionStyle(font="comfortaa"),
    ),
    case(
        "make the captions 20% bigger",
        ("style.captions.scale",),
        captions(scale=1.2, size="medium"),
    ),
    case(
        "make the captions 20% bigger",
        ("style.captions.scale",),
        captions(scale=1.8),
        captions=CaptionStyle(scale=1.5),
    ),
    case("caption size 150%", ("style.captions.scale",), captions(scale=1.5)),
    case(
        "make the captions bigger",
        ("style.captions.scale",),
        captions(scale=1.2, size="large"),
        captions=CaptionStyle(size="large"),
    ),
    case("all caps captions", ("style.captions.uppercase",), captions(uppercase=True)),
    case(
        "lowercase captions",
        ("style.captions.uppercase",),
        captions(uppercase=False),
        captions=CaptionStyle(uppercase=True),
    ),
    case(
        "no caps on the captions",
        ("style.captions.uppercase",),
        captions(uppercase=False, enabled=True),
        captions=CaptionStyle(uppercase=True),
    ),
    case(
        "reset the caption style",
        tuple(f"style.captions.{field}" for field in _LOOK_FIELDS),
        captions(
            **CaptionStyle().model_dump(include=set(_LOOK_FIELDS)),
            preset="band",
            position="top",
            enabled=True,
            highlightActiveWord=False,
        ),
        captions=_STYLED_CAPTIONS,
    ),
    case(
        "reset the caption colors",
        ("style.captions.textColor", "style.captions.accentColor", "style.captions.boxColor"),
        captions(textColor=None, accentColor=None, boxColor=None, font="montserrat", scale=1.4),
        captions=_STYLED_CAPTIONS,
    ),
    case(
        "karaoke captions with a yellow fill",
        ("style.captions.preset", "style.captions.accentColor"),
        captions(preset="karaoke", accentColor="#ffff00"),
    ),
    case(
        "make the captions yellow and the spoken word green",
        ("style.captions.textColor", "style.captions.accentColor"),
        captions(textColor="#ffff00", accentColor="#008000"),
    ),
    case(
        "use Bebas for the captions, all caps, 130% size",
        ("style.captions.font", "style.captions.uppercase", "style.captions.scale"),
        captions(font="bebas-neue", uppercase=True, scale=1.3),
    ),
    # Compounds
    case(
        "switch to emerald and padding 60",
        ("style.backdrop", "style.padding"),
        style(backdrop="emerald-dusk", padding=60),
    ),
    case(
        "cut from 2 to 4 and zoom 2x from 5 to 7",
        ("cuts", "words", "zoomKeyframes"),
        both(
            added_cuts((2.0, 4.0, "manual"), cut_words=["um", "you", "know"]),
            zooms(_ZOOM_1, (5.0, 7.0, 2.0), _ZOOM_2),
        ),
    ),
    case(
        "remove the shadow but don't touch the zooms",
        ("style.shadow",),
        style(shadow=False),
    ),
    # Accent, heading font and shadow strength
    case("make the accent orange", ("style.accentColor",), style(accentColor="#ffa500")),
    case("set the accent color to #22C55E", ("style.accentColor",), style(accentColor="#22c55e")),
    case(
        "remove the accent color",
        ("style.accentColor",),
        style(accentColor=None),
        accentColor="#f26a1b",
    ),
    case("softer shadow", ("style.shadowStrength",), style(shadowStrength=0.35)),
    case("stronger shadow", ("style.shadowStrength",), style(shadowStrength=0.65)),
    case("make the shadow a bit softer", ("style.shadowStrength",), style(shadowStrength=0.43)),
    case("shadow strength 80", ("style.shadowStrength",), style(shadowStrength=0.8)),
    case(
        "softer shadow",
        ("style.shadowStrength", "style.shadow"),
        style(shadowStrength=0.35, shadow=True),
        shadow=False,
    ),
    case(
        "use Montserrat for the chapter font",
        ("style.headingFont",),
        style(headingFont="montserrat"),
    ),
    case("heading font roboto slab", ("style.headingFont",), style(headingFont="roboto-slab")),
    # Look
    case("more contrast", ("style.look.contrast",), look(contrast=0.2)),
    case("a bit more contrast", ("style.look.contrast",), look(contrast=0.1)),
    case("lower the contrast", ("style.look.contrast",), look(contrast=-0.2)),
    case("less saturated", ("style.look.saturation",), look(saturation=-0.2)),
    case("boost the saturation", ("style.look.saturation",), look(saturation=0.2)),
    case("add a vignette", ("style.look.vignette",), look(vignette=0.4)),
    case(
        "add a vignette",
        ("style.look.vignette",),
        look(vignette=0.6),
        look={"vignette": 0.4},
    ),
    case("add a subtle vignette", ("style.look.vignette",), look(vignette=0.2)),
    case(
        "remove the vignette",
        ("style.look.vignette",),
        look(vignette=0.0),
        look={"vignette": 0.4},
    ),
    case(
        "reset the look",
        ("style.look.warmth", "style.look.vignette", "style.look.contrast"),
        look(brightness=0, contrast=0, saturation=0, warmth=0, vignette=0),
        look={"warmth": 0.3, "vignette": 0.4, "contrast": -0.2},
    ),
    case(
        "use the vivid look",
        ("style.look.contrast", "style.look.saturation"),
        look(contrast=0.2, saturation=0.3),
    ),
    case(
        "use the vivid look",
        ("style.look.contrast", "style.look.saturation", "style.look.warmth"),
        look(contrast=0.2, saturation=0.3, warmth=0),
        look={"warmth": 0.5},
    ),
]

PLAIN_ENGLISH = [
    case(
        "skip the first two seconds",
        ("cuts", "words"),
        added_cuts((0.0, 2.0, "manual"), cut_words=["um", "hello", "world"]),
    ),
    case(
        "take out the bit where I say you know",
        ("cuts", "words"),
        added_cuts((3.0, 3.6, "manual"), cut_words=["um", "you", "know"]),
    ),
    case(
        "remove every time I say hello",
        ("cuts", "words"),
        added_cuts((0.9, 1.3, "manual"), cut_words=["um", "hello"]),
    ),
    case(
        "lose the ending after 0:15",
        ("cuts", "words"),
        added_cuts((15.0, 20.0, "manual"), cut_words=["um", "ship"]),
    ),
    case(
        "drop the last three seconds",
        ("cuts",),
        added_cuts((17.0, 20.0, "manual"), cut_words=["um"]),
    ),
    case(
        "take out the part between 5 and 7 seconds",
        ("cuts", "words"),
        added_cuts((5.0, 7.0, "manual"), cut_words=["um", "it"]),
    ),
    case(
        "take out the part between five and seven seconds",
        ("cuts", "words"),
        added_cuts((5.0, 7.0, "manual"), cut_words=["um", "it"]),
    ),
    case(
        "chop the first 5 seconds off",
        ("cuts", "words"),
        added_cuts(
            (0.0, 5.0, "manual"),
            cut_words=["um", "hello", "world", "you", "know", "edit", "with", "it"],
        ),
    ),
    case(
        "end the video at 0:15",
        ("cuts", "words"),
        added_cuts((15.0, 20.0, "manual"), cut_words=["um", "ship"]),
    ),
    case(
        "start the video at 0:03",
        ("cuts", "words"),
        added_cuts((0.0, 3.0, "manual"), cut_words=["um", "hello", "world"]),
    ),
    case(
        "keep only the first 10 seconds",
        ("cuts", "words"),
        added_cuts((10.0, 20.0, "manual"), cut_words=["um", "dashboard", "ship"]),
    ),
    case(
        "get rid of the ums and ahs",
        ("cuts", "words"),
        added_cuts(
            (3.0, 3.6, "filler"),
            (7.0, 7.3, "filler"),
            cut_words=["um", "you", "know", "um"],
        ),
    ),
    case(
        "put back what you removed at 2 seconds",
        ("cuts",),
        cuts_enabled(True, False, cut_words=["um"]),
    ),
    case(
        "bring back the first thing you removed",
        ("cuts", "words"),
        cuts_enabled(False, True, cut_words=[]),
    ),
    case("put everything back", ("cuts", "words"), cuts_enabled(False, False, cut_words=[])),
    case(
        "get rid of the awkward silences",
        ("style.silenceMode",),
        style(silenceMode="cut"),
        silenceMode="speedup",
    ),
    case(
        "speed through the quiet bits at 3x",
        ("style.silenceMode", "style.silenceSpeed"),
        style(silenceMode="speedup", silenceSpeed=3.0),
    ),
    case(
        "play the gaps at double speed",
        ("style.silenceMode", "style.silenceSpeed"),
        style(silenceMode="speedup", silenceSpeed=2.0),
    ),
    case(
        "treat gaps longer than half a second as dead air",
        ("style.silenceThreshold", "cuts"),
        threshold(0.5),
    ),
    case("it drags, make it snappier", ("style.silenceThreshold", "cuts"), tightened),
    case("make it shorter", ("style.silenceThreshold", "cuts"), tightened),
    case("too slow", ("style.silenceThreshold", "cuts"), tightened),
    case("make it 15 seconds", _FIT_PATHS, fitted(15)),
    case("get it under 15 seconds", _FIT_PATHS, fitted(15)),
    case("make it fit a phone screen", ("style.aspectRatio",), style(aspectRatio="9:16")),
    case("make it square", ("style.aspectRatio",), style(aspectRatio="1:1")),
    case(
        "make it wide for youtube",
        ("style.aspectRatio",),
        style(aspectRatio="16:9"),
        aspectRatio="9:16",
    ),
    case("give the video more breathing room", ("style.padding",), style(padding=64)),
    case("less space around the video", ("style.padding",), style(padding=32)),
    case("no border around the video", ("style.padding",), style(padding=0)),
    case("make the corners rounder", ("style.cornerRadius",), style(cornerRadius=26)),
    case("make the corners sharp", ("style.cornerRadius",), style(cornerRadius=0)),
    case("make the corners square", ("style.cornerRadius",), style(cornerRadius=0)),
    case("lose the shadow", ("style.shadow",), style(shadow=False)),
    case(
        "remove the shadow and the section titles",
        ("style.shadow", "chapters"),
        both(style(shadow=False), chapters()),
    ),
    case(
        "put a green background behind it",
        ("style.backdrop",),
        style(backdrop="solid-forest"),
    ),
    case("put a blue background behind it", ("style.backdrop",), style(backdrop="ocean")),
    case(
        "make what's behind the video white",
        ("style.backdrop",),
        style(backdrop="solid-white"),
    ),
    case(
        "get a closer look when I say dashboard",
        ("zoomKeyframes",),
        zooms(_ZOOM_1, _ZOOM_2, (13.7, 15.7, 1.75)),
    ),
    case(
        "focus on the moment I say click",
        ("zoomKeyframes",),
        zooms(_ZOOM_1, (7.7, 9.7, 1.75), _ZOOM_2),
    ),
    case(
        "get closer when I click deploy",
        ("zoomKeyframes",),
        zooms(_ZOOM_1, (7.7, 10.0, 1.75), _ZOOM_2),
    ),
    case(
        "show the dashboard up close",
        ("zoomKeyframes",),
        zooms(_ZOOM_1, _ZOOM_2, (13.7, 15.7, 1.75)),
    ),
    case(
        "get closer from 0:08 to 0:10",
        ("zoomKeyframes",),
        zooms(_ZOOM_1, (8.0, 10.0, 1.75), _ZOOM_2),
    ),
    case(
        "make the close-ups gentler",
        ("zoomKeyframes",),
        zooms((4.8, 6.0, 1.35), (11.5, 13.0, 1.55)),
    ),
    case("get rid of the second close-up", ("zoomKeyframes",), zooms(_ZOOM_1)),
    case("split it into sections with titles", ("chapters",), auto_chapters),
    case(
        "call the first section Welcome",
        ("chapters",),
        chapters((0.0, "Welcome"), _BUILD),
    ),
    case(
        "name the second part Shipping",
        ("chapters",),
        chapters(_INTRO, (5.0, "Shipping")),
    ),
    case(
        "put a title at 0:08 that says Setup",
        ("chapters",),
        chapters(_INTRO, _BUILD, (8.0, "Setup")),
    ),
    case(
        "add a heading called Setup at 0:08",
        ("chapters",),
        chapters(_INTRO, _BUILD, (8.0, "Setup")),
    ),
    case("get rid of all the section titles", ("chapters",), chapters()),
    case("I don't want the shadow", ("style.shadow",), style(shadow=False)),
    case("we don't need the section titles", ("chapters",), chapters()),
    case("no more close-ups", ("zoomKeyframes",), zooms()),
    case(
        "hide the words at the bottom",
        ("style.captions.enabled",),
        captions(enabled=False),
    ),
    case("no subtitles", ("style.captions.enabled",), captions(enabled=False)),
    case(
        "don't show the subtitles",
        ("style.captions.enabled",),
        captions(enabled=False),
    ),
    case(
        "make the words on screen bigger",
        ("style.captions.size",),
        captions(size="large"),
    ),
    case(
        "move the text to the top",
        ("style.captions.position",),
        captions(position="top"),
    ),
    case(
        "don't highlight the word being spoken",
        ("style.captions.highlightActiveWord",),
        captions(highlightActiveWord=False),
    ),
    case(
        "make the words on screen yellow",
        ("style.captions.textColor",),
        captions(textColor="#ffff00"),
    ),
    case("make the words yellow", ("style.captions.textColor",), captions(textColor="#ffff00")),
    case(
        "white text on a blue box",
        ("style.captions.textColor", "style.captions.boxColor"),
        captions(textColor="#ffffff", boxColor="#0000ff"),
    ),
    case(
        "make the spoken word green",
        ("style.captions.accentColor",),
        captions(accentColor="#008000"),
    ),
    case(
        "a rounded font for the subtitles",
        ("style.captions.font",),
        captions(font="comfortaa"),
    ),
    case(
        "use Montserrat for the subtitles",
        ("style.captions.font",),
        captions(font="montserrat"),
    ),
    case(
        "put the subtitles in a code font",
        ("style.captions.font",),
        captions(font="jetbrains-mono"),
    ),
    case(
        "shrink the words on screen a little",
        ("style.captions.scale",),
        captions(scale=0.9, size="medium"),
    ),
    case(
        "make the text at the bottom 20% bigger",
        ("style.captions.scale",),
        captions(scale=1.2, position="bottom"),
    ),
    case(
        "bigger words at the bottom",
        ("style.captions.size",),
        captions(size="large", scale=1.0, position="bottom"),
    ),
    case("uppercase subtitles", ("style.captions.uppercase",), captions(uppercase=True)),
    case(
        "make the subtitles stop shouting",
        ("style.captions.uppercase",),
        captions(uppercase=False),
        captions=CaptionStyle(uppercase=True),
    ),
    case("blue background", ("style.backdrop",), style(backdrop="ocean")),
    # The picture itself
    case("make it warmer", ("style.look.warmth",), look(warmth=0.2)),
    case("cooler", ("style.look.warmth",), look(warmth=-0.2)),
    case("brighter", ("style.look.brightness",), look(brightness=0.2)),
    case("a little darker", ("style.look.brightness",), look(brightness=-0.1)),
    case("make the video a lot warmer", ("style.look.warmth",), look(warmth=0.4)),
    case(
        "warmer",
        ("style.look.warmth",),
        look(warmth=1.0),
        look={"warmth": 0.9},
    ),
    case(
        "black and white",
        ("style.look.saturation", "style.look.contrast"),
        look(saturation=-1.0, contrast=0.15, brightness=0, warmth=0, vignette=0),
    ),
    case(
        "make it black and white",
        ("style.look.saturation", "style.look.contrast", "style.look.warmth"),
        look(saturation=-1.0, contrast=0.15, warmth=0),
        look={"warmth": 0.4},
    ),
    case(
        "make it brighter and a little warmer",
        ("style.look.brightness", "style.look.warmth"),
        look(brightness=0.2, warmth=0.1),
    ),
]


_EDITING_TERM = re.compile(
    r"cut|zoom|caption|padding|backdrop|aspect|chapter|trim|keyframe", re.I
)


@pytest.mark.parametrize(("phrase", "paths", "check", "setup"), EDITING_TERMS)
def test_instruction_changes_only_what_it_names(
    phrase: str, paths: tuple[str, ...], check: Check, setup: dict[str, Any]
) -> None:
    before = _project(**setup)
    result = _run(phrase, before)
    check(before, result.edl)
    _assert_only_changed(before, result.edl, paths)
    assert all(action.changed for action in result.actions)
    assert not [p for p in result.unapplied if p.reason == "not_understood"]


@pytest.mark.parametrize(("phrase", "paths", "check", "setup"), PLAIN_ENGLISH)
def test_plain_english_changes_only_what_it_means(
    phrase: str, paths: tuple[str, ...], check: Check, setup: dict[str, Any]
) -> None:
    before = _project(**setup)
    result = _run(phrase, before)
    check(before, result.edl)
    _assert_only_changed(before, result.edl, paths)
    assert all(action.changed for action in result.actions)
    assert result.unapplied == ()


def test_plain_english_table_uses_no_editing_terms() -> None:
    phrases = [param.values[0] for param in PLAIN_ENGLISH]
    assert len(phrases) >= 30
    assert [phrase for phrase in phrases if _EDITING_TERM.search(phrase)] == []


# --- The pointer --------------------------------------------------------------


def cursor(**expected: Any) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        for key, value in expected.items():
            assert getattr(after.style.cursor, key) == value

    return check


_STYLED_CURSOR = CursorStyle(
    shape="hand",
    size=2.0,
    color="#ff0000",
    clickEffect="ring",
    clickColor="#00ff00",
    smoothing=0.2,
    hideWhenIdle=True,
)

POINTER_WORDING = [
    case("make the pointer bigger", ("style.cursor.size",), cursor(size=1.25)),
    case("smaller cursor", ("style.cursor.size",), cursor(size=0.75)),
    case("make the mouse pointer 20% bigger", ("style.cursor.size",), cursor(size=1.2)),
    case("make the cursor twice as big", ("style.cursor.size",), cursor(size=2.0)),
    case("the cursor is too small", ("style.cursor.size",), cursor(size=1.25)),
    case(
        "could you make the pointer a little smaller, thanks",
        ("style.cursor.size",),
        cursor(size=0.9),
    ),
    case("hide the mouse", ("style.cursor.visible",), cursor(visible=False)),
    case("I don't want the cursor", ("style.cursor.visible",), cursor(visible=False)),
    case(
        "show the cursor",
        ("style.cursor.visible",),
        cursor(visible=True),
        cursor=CursorStyle(visible=False),
    ),
    case("use a hand pointer", ("style.cursor.shape",), cursor(shape="hand")),
    case("make the pointer a dot", ("style.cursor.shape",), cursor(shape="dot")),
    case("make the pointer a ring", ("style.cursor.shape",), cursor(shape="ring", clickEffect="ripple")),
    case(
        "use the arrow pointer",
        ("style.cursor.shape",),
        cursor(shape="arrow"),
        cursor=CursorStyle(shape="dot"),
    ),
    case("white cursor", ("style.cursor.color",), cursor(color="#ffffff")),
    case("no click effect", ("style.cursor.clickEffect",), cursor(clickEffect="none")),
    case("turn off the click animation", ("style.cursor.clickEffect",), cursor(clickEffect="none")),
    case(
        "show a ripple when I click",
        ("style.cursor.clickEffect",),
        cursor(clickEffect="ripple"),
        cursor=CursorStyle(clickEffect="none"),
    ),
    case("use a ring when I click", ("style.cursor.clickEffect",), cursor(clickEffect="ring", shape="arrow")),
    case(
        "make the click ring orange",
        ("style.cursor.clickColor",),
        cursor(clickColor="#ffa500", clickEffect="ripple", color=None),
    ),
    case(
        "make the click ring orange",
        ("style.cursor.clickColor", "style.cursor.clickEffect"),
        cursor(clickColor="#ffa500", clickEffect="ring"),
        cursor=CursorStyle(clickEffect="none"),
    ),
    case("smoother pointer", ("style.cursor.smoothing",), cursor(smoothing=0.75)),
    case("no smoothing on the pointer", ("style.cursor.smoothing",), cursor(smoothing=0.0)),
    case(
        "hide the pointer when it is not moving",
        ("style.cursor.hideWhenIdle",),
        cursor(hideWhenIdle=True, visible=True),
    ),
    case(
        "always show the pointer",
        ("style.cursor.hideWhenIdle",),
        cursor(hideWhenIdle=False, visible=True),
        cursor=CursorStyle(hideWhenIdle=True),
    ),
    case(
        "reset the cursor",
        tuple(f"style.cursor.{name}" for name in _STYLED_CURSOR.model_fields_set),
        cursor(**CursorStyle().model_dump()),
        cursor=_STYLED_CURSOR,
    ),
    # Compounds
    case(
        "make the pointer bigger and orange",
        ("style.cursor.size", "style.cursor.color"),
        cursor(size=1.25, color="#ffa500"),
    ),
    case(
        "use a hand pointer, a lot bigger",
        ("style.cursor.shape", "style.cursor.size"),
        cursor(shape="hand", size=1.5),
    ),
    case(
        "hide the mouse and remove the shadow",
        ("style.cursor.visible", "style.shadow"),
        both(cursor(visible=False), style(shadow=False)),
    ),
]


@pytest.mark.parametrize(("phrase", "paths", "check", "setup"), POINTER_WORDING)
def test_pointer_wording_changes_only_the_cursor(
    phrase: str, paths: tuple[str, ...], check: Check, setup: dict[str, Any]
) -> None:
    before = _project(**setup)
    result = _run(phrase, before)
    check(before, result.edl)
    _assert_only_changed(before, result.edl, paths)
    assert all(action.changed for action in result.actions)
    assert result.unapplied == ()


@pytest.mark.parametrize(
    "phrase",
    [
        "zoom in on the click",
        "zoom in when I click deploy",
        "cut the word click",
        "remove every time I say click",
        "add a chapter at 0:05 called Hand Pointer",
        "rename chapter Intro to Big Cursor",
        "make the subtitles bigger",
        "round the corners more",
        "blue background",
    ],
)
def test_pointer_words_in_other_commands_keep_their_meaning(phrase: str) -> None:
    before = _project(cursor=_STYLED_CURSOR)
    result = _run(phrase, before)
    assert result.edl.style.cursor == before.style.cursor
    assert [action.tool for action in result.actions if action.changed] != []
    assert "set_cursor" not in [action.tool for action in result.actions]


@pytest.mark.parametrize(
    ("phrase", "reason"),
    [
        ("don't hide the cursor", "negated"),
        ("leave the pointer alone", "negated"),
        ("pointer", "not_understood"),
        ("click", "not_understood"),
        ("what does the cursor do?", "not_understood"),
        ("make it a dot", "not_understood"),
    ],
)
def test_pointer_text_that_is_not_an_edit_changes_nothing(phrase: str, reason: str) -> None:
    before = _project(cursor=_STYLED_CURSOR)
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert result.actions == []
    assert [(part.text, part.reason) for part in result.unapplied] == [(phrase, reason)]


def test_cursor_command_on_a_project_without_a_pointer_is_saved_with_a_note() -> None:
    before = _project()
    result = _run("make the pointer bigger", before)
    assert result.edl.style.cursor.size == 1.25
    assert result.actions[0].summary == f"Cursor size 125%. {NO_POINTER_NOTE}"
    assert "walkthroughs that recorded a pointer" in command_message(
        result.actions, result.unapplied
    )

    recorded = before.model_copy(
        update={"pointer": PointerTrack(samples=[(0.0, 0.5, 0.5), (1.0, 0.6, 0.5)])}
    )
    result = _run("make the pointer bigger", recorded)
    assert result.actions[0].summary == "Cursor size 125%."

    again = _run("show the cursor", recorded)
    assert again.edl.model_dump() == recorded.model_dump()
    assert [action.changed for action in again.actions] == [False]
    assert again.actions[0].summary == "The cursor was already set this way (shown)."


# --- Instructions that must change nothing ------------------------------------


@pytest.mark.parametrize(
    "phrase",
    [
        "don't remove the shadow",
        "do not add chapters",
        "don't cut anything",
        "never restore the cuts",
        "keep the shadow",
        "keep the chapters as they are",
        "leave the zooms alone",
        "please don't take anything out",
    ],
)
def test_forbidden_or_kept_changes_nothing(phrase: str) -> None:
    before = _project()
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert result.actions == []
    assert [(part.text, part.reason) for part in result.unapplied] == [(phrase, "negated")]


@pytest.mark.parametrize(
    "phrase",
    [
        "hello",
        "what can you do?",
        "how do I add chapters?",
        "make it pop with extra sparkle",
        "tell me a story",
        "remove the first section",
        "skip the intro",
        "bring back the chapters",
        "speed up the intro",
    ],
)
def test_text_that_is_not_an_edit_changes_nothing(phrase: str) -> None:
    before = _project()
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert result.actions == []
    assert [(part.text, part.reason) for part in result.unapplied] == [
        (phrase, "not_understood")
    ]


@pytest.mark.parametrize(
    "phrase",
    [
        "blue background",
        "switch to emerald",
        "use a darker background",
        "put a green background behind it",
        "yellow captions on a blue background",
        "add a chapter at 0:05 called White Text",
        "rename chapter Intro to Yellow Words",
        "cut the word hello",
        "zoom in on the click",
        "make it vertical",
        "round the corners more",
    ],
)
def test_color_and_font_words_outside_captions_leave_them_alone(phrase: str) -> None:
    before = _project(captions=_STYLED_CAPTIONS)
    result = _run(phrase, before)
    assert result.edl.style.captions == before.style.captions
    assert [action.tool for action in result.actions if action.changed] != []
    assert "set_captions" not in [action.tool for action in result.actions]


@pytest.mark.parametrize(
    "phrase",
    [
        "stop shouting",
        "make it all caps",
        "make it yellow",
        "use a darker shade of green",
        "add a chapter called Blue Text",
    ],
)
def test_look_words_with_nothing_to_apply_them_to_change_nothing(phrase: str) -> None:
    before = _project(captions=_STYLED_CAPTIONS)
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert result.actions == []
    assert [(part.text, part.reason) for part in result.unapplied] == [
        (phrase, "not_understood")
    ]


@pytest.mark.parametrize(
    ("phrase", "summary"),
    [
        ("remove the third zoom", "There is no third zoom."),
        ("set the fourth zoom to 2x", "There is no fourth zoom."),
        ("delete the zoom at 9 seconds", "No zoom covers 0:09."),
        ("remove the zoom", "There are 2 zooms. Say which one by its number or time."),
        ("restore the third cut", "There is no third cut."),
        ("restore the cut at 9 seconds", "No cut covers 0:09."),
        ("put it back", "There are 2 cuts. Say which one by its number or time."),
        ("rename chapter Outro to End", "There is no chapter called 'Outro'."),
        ("rename the fifth chapter to End", "There is no fifth chapter."),
        ("zoom in on the banana", "'banana' is not in the transcript."),
        ("cut the word banana", "No words matched 'banana'."),
        ("add a drop shadow", "Framing is already shadow on."),
        ("switch to midnight", "The backdrop is already midnight-indigo."),
        ("make it wide for youtube", "The aspect ratio is already 16:9."),
        ("get rid of the awkward silences", None),
        ("add chapter Deploy at 1:02", None),
    ],
)
def test_edit_with_nothing_to_change_says_so(phrase: str, summary: str | None) -> None:
    before = _project()
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert [action.changed for action in result.actions] == [False]
    assert result.unapplied == ()
    if summary is not None:
        assert result.actions[0].summary == summary


def test_cut_already_made_is_not_made_twice() -> None:
    before = _project()
    once = _run("cut the word hello", before).edl
    again = _run("cut the word hello", once)
    assert again.edl.model_dump() == once.model_dump()
    assert again.actions[0].summary == "'hello' is already cut."
    assert _run("cut from 2.1 to 2.7", before).actions[0].summary == (
        "0:02.1 to 0:02.7 is already cut."
    )
    assert _run("cut the word it", before).actions[0].summary == "Cut 1 word matching 'it'."


def test_compound_reports_the_part_it_could_not_read() -> None:
    before = _project()
    result = _run("cut from 2 to 4, make it sparkle and don't remove the shadow", before)
    _assert_only_changed(before, result.edl, ("cuts", "words"))
    assert [action.tool for action in result.actions] == ["cut_time_range"]
    assert [(part.text, part.reason) for part in result.unapplied] == [
        ("make it sparkle", "not_understood"),
        ("don't remove the shadow", "negated"),
    ]
    assert command_message(result.actions, result.unapplied) == (
        'Cut 0:02 to 0:04. Not understood: "make it sparkle". '
        'Left unchanged: "don\'t remove the shadow".'
    )


def test_message_for_text_nobody_understood_suggests_two_phrasings() -> None:
    result = _run("hello", _project())
    assert command_message(result.actions, result.unapplied) == (
        'Didn\'t understand "hello", so nothing changed. '
        'Try "skip the first two seconds" or "make it fit a phone screen".'
    )


def test_relative_steps_build_on_each_other() -> None:
    result = _run("more padding and more padding", _project())
    assert result.edl.style.padding == 80
    result = _run("it drags, make it snappier", _project())
    assert [action.tool for action in result.actions] == ["tighten_pacing"]


def test_courtesy_is_not_reported_as_unread() -> None:
    before = _project()
    result = _run("could you please take out the first 2 seconds, thanks", before)
    assert [action.tool for action in result.actions] == ["cut_time_range"]
    assert result.unapplied == ()


def test_chapter_titles_are_kept_as_typed() -> None:
    result = _run("add a chapter called Skip The Dead Air at 0:09", _project())
    assert [(c.time, c.title) for c in result.edl.chapters][-1] == (9.0, "Skip The Dead Air")
    result = _run("rename chapter Build to Take Out The Trash", _project())
    assert result.edl.chapters[1].title == "Take Out The Trash"


# --- The command endpoint -----------------------------------------------------


@pytest.fixture()
def saved_project():
    project_id = f"ewt{uuid.uuid4().hex[:8]}"
    proj_dir = DATA_DIR / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    edl_path = proj_dir / "edl.json"
    edl_path.write_text(_project(project_id).model_dump_json(indent=2), encoding="utf-8")
    try:
        yield project_id, edl_path
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def _post(project_id: str, instruction: str) -> dict[str, Any]:
    response = TestClient(app).post(
        f"/api/projects/{project_id}/command",
        json={"instruction": instruction, "useFireworks": False},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("phrase", ["hello", "what can you do?"])
def test_endpoint_saves_nothing_for_text_that_is_not_an_edit(
    saved_project, phrase: str
) -> None:
    project_id, edl_path = saved_project
    saved = edl_path.read_bytes()
    stamp = edl_path.stat().st_mtime_ns
    body = _post(project_id, phrase)
    assert body["actions"] == []
    assert body["unapplied"] == [
        {"text": phrase, "reason": "not_understood", "detail": "", "suggestion": ""}
    ]
    assert body["message"].startswith(f'Didn\'t understand "{phrase}", so nothing changed.')
    assert body["message"].count('"') == 6
    assert edl_path.read_bytes() == saved
    assert edl_path.stat().st_mtime_ns == stamp


def test_endpoint_saves_nothing_when_the_target_is_missing(saved_project) -> None:
    project_id, edl_path = saved_project
    saved = edl_path.read_bytes()
    stamp = edl_path.stat().st_mtime_ns
    body = _post(project_id, "remove the third zoom and don't remove the shadow")
    assert body["actions"] == [
        {"tool": "remove_zoom", "summary": "There is no third zoom.", "changed": False}
    ]
    assert [part["reason"] for part in body["unapplied"]] == ["negated"]
    assert edl_path.read_bytes() == saved
    assert edl_path.stat().st_mtime_ns == stamp


def test_endpoint_saves_the_applied_part_and_returns_the_rest(saved_project) -> None:
    project_id, edl_path = saved_project
    body = _post(project_id, "restore the cut at 2 seconds and make it sparkle")
    assert body["actions"] == [
        {
            "tool": "restore_cut",
            "summary": "Restored the cut at 0:02 to 0:02.8.",
            "changed": True,
        }
    ]
    assert [(p["text"], p["reason"]) for p in body["unapplied"]] == [
        ("make it sparkle", "not_understood")
    ]
    saved = json.loads(edl_path.read_text(encoding="utf-8"))
    assert [cut["enabled"] for cut in saved["cuts"]] == [True, False]


# --- The tools ----------------------------------------------------------------


def test_restore_cut_restores_one_cut() -> None:
    edl = _project()
    by_time, action = restore_cut(edl, time=2.0)
    assert [cut.enabled for cut in by_time.cuts] == [True, False]
    assert action.summary == "Restored the cut at 0:02 to 0:02.8."
    by_index, action = restore_cut(edl, index=1)
    assert [cut.enabled for cut in by_index.cuts] == [False, True]
    assert not any(word.cut for word in by_index.words)
    assert action.summary == "Restored the cut at 0:00.35 to 0:00.75."
    last, _ = restore_cut(edl, index=-1)
    assert [cut.enabled for cut in last.cuts] == [True, False]
    # A time just outside a cut still finds it; a far one does not.
    near, _ = restore_cut(edl, time=1.8)
    assert [cut.enabled for cut in near.cuts] == [True, False]

    for kwargs, summary in (
        ({"index": 3}, "There is no third cut."),
        ({"time": 9.0}, "No cut covers 0:09."),
        ({}, "There are 2 cuts. Say which one by its number or time."),
    ):
        same, action = restore_cut(edl, **kwargs)
        assert same is edl and action.changed is False
        assert action.summary == summary

    only, _ = restore_cut(by_time)
    assert not any(cut.enabled for cut in only.cuts)
    none, action = restore_cut(only)
    assert action.changed is False and action.summary == "There are no cuts."


def test_remove_zoom_removes_one_zoom() -> None:
    edl = _project()
    first, action = remove_zoom(edl, time=5.0)
    assert [zoom.id for zoom in first.zoomKeyframes] == ["zoom_1"]
    assert action.summary == "Removed the first zoom (0:04.8 to 0:06)."
    second, action = remove_zoom(edl, index=2)
    assert [zoom.id for zoom in second.zoomKeyframes] == ["zoom_0"]
    same, action = remove_zoom(edl, index=3)
    assert same is edl and action.changed is False
    assert action.summary == "There is no third zoom."
    only, _ = remove_zoom(first)
    assert only.zoomKeyframes == []


def test_update_zoom_changes_one_zoom() -> None:
    edl = _project()
    scaled, action = update_zoom(edl, index=1, scale=1.5)
    assert [zoom.scale for zoom in scaled.zoomKeyframes] == [1.5, 1.8]
    assert action.summary == "Changed the first zoom (0:04.8 to 0:06): scale 1.60x to 1.50x."
    moved, action = update_zoom(edl, time=12.0, start=12.0, end=14.5, scale=9)
    assert (moved.zoomKeyframes[1].start, moved.zoomKeyframes[1].end) == (12.0, 14.5)
    assert moved.zoomKeyframes[1].scale == 3.0
    assert moved.zoomKeyframes[0] == edl.zoomKeyframes[0]
    # Moving a zoom ahead of another keeps the list in time order.
    earlier, _ = update_zoom(edl, index=2, start=1.0, end=2.0)
    assert [zoom.id for zoom in earlier.zoomKeyframes] == ["zoom_1", "zoom_0"]

    for kwargs, summary in (
        ({"index": 1, "scale": 1.6}, "The first zoom is already 1.60x from 0:04.8 to 0:06."),
        ({"index": 1}, "No zoom changes supplied."),
        ({"index": 4, "scale": 2.0}, "There is no fourth zoom."),
        (
            {"index": 1, "start": 7.0},
            "A zoom from 0:07 to 0:06 has no length, so the first zoom stays at 0:04.8 to 0:06.",
        ),
    ):
        same, action = update_zoom(edl, **kwargs)
        assert same is edl and action.changed is False
        assert action.summary == summary


def test_adjust_zoom_scales_steps_and_clamps() -> None:
    edl = _project()
    subtler, action = adjust_zoom_scales(edl, "subtler")
    assert [zoom.scale for zoom in subtler.zoomKeyframes] == [1.35, 1.55]
    assert action.summary == "Made 2 zooms subtler, now 1.35x, 1.55x."
    floor = subtler
    for _ in range(4):
        floor, action = adjust_zoom_scales(floor, "subtler")
    assert [zoom.scale for zoom in floor.zoomKeyframes] == [1.1, 1.1]
    assert action.changed is False
    assert action.summary == "The zooms are already as subtle as they go (1.10x)."
    ceiling, _ = adjust_zoom_scales(edl, "stronger", step=5)
    assert [zoom.scale for zoom in ceiling.zoomKeyframes] == [2.6, 2.8]
    with pytest.raises(ValueError):
        adjust_zoom_scales(edl, "sideways")  # type: ignore[arg-type]


def test_zoom_on_words_uses_the_word_timing() -> None:
    edl = _project()
    zoomed, action = zoom_on_words(edl, "click deploy", scale=2.0)
    added = [zoom for zoom in zoomed.zoomKeyframes if zoom.source == "manual"]
    assert [(zoom.start, zoom.end, zoom.scale) for zoom in added] == [(7.7, 10.0, 2.0)]
    assert action.summary == "Added a 2.00x zoom over 'click deploy' from 0:07.7 to 0:10."

    for query, summary in (
        ("banana", "'banana' is not in the transcript."),
        ("it", "A zoom already covers 'it' (0:04.8 to 0:06)."),
    ):
        same, action = zoom_on_words(edl, query)
        assert same is edl and action.changed is False
        assert action.summary == summary
    # The only "um" left out of the first cut is at 7 s; cut it and none is spoken.
    cut_um, _ = cut_words_matching(edl, "um")
    same, action = zoom_on_words(cut_um, "um")
    assert action.summary == "'um' is only said in a part that is cut."


def test_update_chapter_renames_and_moves_one_chapter() -> None:
    edl = _project()
    renamed, action = update_chapter(edl, "intro", title="Welcome")
    assert [(c.time, c.title) for c in renamed.chapters] == [(0.0, "Welcome"), (5.0, "Build")]
    assert action.summary == "Renamed chapter 'Intro' to 'Welcome'."
    moved, action = update_chapter(edl, 2, time=6.0)
    assert [(c.time, c.title) for c in moved.chapters] == [(0.0, "Intro"), (6.0, "Build")]
    assert action.summary == "Moved chapter 'Build' from 0:05 to 0:06."
    swapped, action = update_chapter(edl, "Intro", title="Outro", time=99.0)
    assert [(c.time, c.title) for c in swapped.chapters] == [(5.0, "Build"), (20.0, "Outro")]
    assert action.summary == (
        "Renamed chapter 'Intro' to 'Outro' and moved it from 0:00 to 0:20."
    )

    twins, _ = update_chapter(edl, "Build", title="Intro Two")
    for query, kwargs, summary in (
        ("Outro", {"title": "End"}, "There is no chapter called 'Outro'."),
        (3, {"title": "End"}, "There is no third chapter."),
        ("Intro", {"title": "Intro"}, "The chapter is already called 'Intro'."),
        (2, {"time": 5.0}, "Chapter 'Build' is already at 0:05."),
    ):
        same, action = update_chapter(edl, query, **kwargs)
        assert same is edl and action.changed is False
        assert action.summary == summary
    same, action = update_chapter(twins, "tro", title="End")
    assert same is twins and action.changed is False
    assert action.summary == (
        "2 chapters match 'tro'. Use the full title or the chapter number."
    )
    # A full title wins over a longer one that contains it.
    exact, _ = update_chapter(twins, "Intro", title="End")
    assert [c.title for c in exact.chapters] == ["End", "Intro Two"]


def test_clear_chapters_removes_them_all() -> None:
    edl = _project()
    cleared, action = clear_chapters(edl)
    assert cleared.chapters == []
    assert action.summary == "Removed all 2 chapters."
    same, action = clear_chapters(cleared)
    assert same is cleared and action.changed is False
    assert action.summary == "There are no chapters to remove."


def test_cut_fillers_cuts_only_fillers_still_spoken() -> None:
    edl = _project()
    cut, action = cut_fillers(edl)
    assert [word.text for word in cut.words if word.cut] == ["um", "you", "know", "um"]
    assert action.summary == "Cut 2 fillers: you know, um."
    same, action = cut_fillers(cut)
    assert same is cut and action.changed is False
    assert action.summary == "The filler words are already cut."

    # A filler cut that was restored is switched back on, not duplicated.
    restored, _ = restore_cut(cut, index=1)
    again, _ = cut_fillers(restored)
    assert [c.model_dump() for c in again.cuts] == [c.model_dump() for c in cut.cuts]

    plain = edl.model_copy(update={"words": edl.words[1:3], "cuts": []})
    same, action = cut_fillers(plain)
    assert action.changed is False and action.summary == "No filler words found."


def test_cut_words_matching_matches_whole_words() -> None:
    edl = _project()
    cut, _ = cut_words_matching(edl, "it")
    assert [word.text for word in cut.words if word.cut] == ["um", "it"]
    # A plural with no match of its own falls back to the singular.
    plural, action = cut_words_matching(edl, "ums")
    assert [(c.start, c.end) for c in plural.cuts if c.reason == "manual"] == [(7.0, 7.3)]
    same, action = cut_words_matching(edl, "ello")
    assert same is edl and action.changed is False


def test_tools_have_plain_schemas_a_model_can_pick_from() -> None:
    names = [schema["function"]["name"] for schema in TOOL_SCHEMAS]
    assert set(names) == set(TOOL_FUNCS)
    assert {
        "restore_cut",
        "remove_zoom",
        "update_zoom",
        "adjust_zoom_scales",
        "zoom_on_words",
        "update_chapter",
        "clear_chapters",
        "cut_fillers",
        "cannot_apply",
    } <= set(names)
    for schema in TOOL_SCHEMAS:
        assert len(schema["function"]["description"]) >= 20
    by_name = {schema["function"]["name"]: schema["function"] for schema in TOOL_SCHEMAS}
    # One zoom is addressed through update_zoom, by its number in the listing.
    assert "index" not in by_name["set_zoom_scale"]["parameters"]["properties"]


def test_caption_schema_describes_font_size_color_and_reset() -> None:
    by_name = {schema["function"]["name"]: schema["function"] for schema in TOOL_SCHEMAS}
    properties = by_name["set_captions"]["parameters"]["properties"]
    assert by_name["set_captions"]["parameters"]["required"] == []
    assert {
        "font",
        "scale",
        "textColor",
        "accentColor",
        "boxColor",
        "boxOpacity",
        "uppercase",
        "reset",
    } <= set(properties)
    fonts = properties["font"]["enum"]
    assert fonts == ["default", *CAPTION_FONT_IDS]
    for font in fonts:
        assert f"{font}:" in properties["font"]["description"]
    for color in ("textColor", "accentColor", "boxColor"):
        assert "#rrggbb" in properties[color]["description"]
    assert "0.5" in properties["scale"]["description"]
    assert "2.5" in properties["scale"]["description"]
    assert properties["reset"]["type"] == "boolean"


def test_set_captions_applies_the_look_and_resets_it() -> None:
    edl = _project()
    styled, action = set_captions(
        edl,
        font="comfortaa",
        scale=9,
        textColor="#FACC15",
        accentColor="green",
        boxColor="#00f",
        boxOpacity=-1,
        uppercase=True,
    )
    assert action.changed
    assert styled.style.captions.model_dump(include=set(_LOOK_FIELDS)) == {
        "font": "comfortaa",
        "size": "medium",
        "scale": 2.5,
        "textColor": "#facc15",
        "accentColor": "#008000",
        "boxColor": "#0000ff",
        "boxOpacity": 0.0,
        "uppercase": True,
    }

    plain, _ = set_captions(styled, textColor="default")
    assert plain.style.captions.textColor is None
    assert plain.style.captions.accentColor == "#008000"

    moved, _ = set_captions(styled, position="top", preset="band", enabled=False)
    reset, action = set_captions(moved, reset=True)
    assert action.changed
    assert reset.style.captions == CaptionStyle(preset="band", position="top", enabled=False)

    unchanged, action = set_captions(reset, reset=True)
    assert unchanged is reset and not action.changed

    named, _ = set_captions(edl, font="Roboto Slab", scale=120)
    assert (named.style.captions.font, named.style.captions.scale) == ("roboto-slab", 1.2)

    with pytest.raises(ValueError):
        set_captions(edl, font="papyrus")
    with pytest.raises(ValueError):
        set_captions(edl, textColor="sort of blue")


def test_execute_marks_calls_that_changed_nothing() -> None:
    edl = _project()
    after, actions = execute_tool_calls(
        edl,
        [
            {"name": "set_captions", "arguments": {"position": "bottom"}},
            {"name": "remove_zoom", "arguments": {"index": 2}},
            {"name": "no_such_tool", "arguments": {}},
            {"name": "set_backdrop", "arguments": {"backdrop": "plaid"}},
        ],
    )
    assert [action.changed for action in actions] == [False, True, False, False]
    assert len(after.zoomKeyframes) == 1


# --- The model path -----------------------------------------------------------


def test_system_prompt_lists_what_the_model_must_address() -> None:
    prompt = _system_prompt(_project())
    assert '1. 0.35-0.75s filler "um"' in prompt
    assert "2. 2.00-2.80s silence" in prompt
    assert "1. 4.80-6.00s 1.60x" in prompt
    assert "2. 11.50-13.00s 1.80x" in prompt
    assert '1. 0.00s "Intro"' in prompt
    assert '2. 5.00s "Build"' in prompt
    assert "8.0s:click 8.5s:deploy" in prompt
    assert "padding=48" in prompt
    assert "captions.font=default" in prompt
    assert "captions.scale=1," in prompt
    assert "captions.textColor=default" in prompt
    assert "captions.uppercase=False" in prompt
    assert "cursor." not in prompt
    assert (
        "Caption fonts: default, inter, montserrat, roboto-slab, jetbrains-mono, "
        "bebas-neue, comfortaa."
    ) in prompt
    for rule in (
        "Change only what the instruction names.",
        "Never call a tool for something the user said not to do",
        "call no tool",
        "pick the single most likely reading",
        "cannot_apply",
        '"it drags"',
        '"breathing room"',
    ):
        assert rule in prompt


def test_system_prompt_gives_the_cursor_values_once_there_is_a_cursor_to_change() -> None:
    recorded = _project().model_copy(
        update={"pointer": PointerTrack(samples=[(0.0, 0.5, 0.5), (1.0, 0.6, 0.5)])}
    )
    prompt = _system_prompt(recorded)
    assert (
        "captions.uppercase=False, cursor.visible=True, cursor.shape=arrow, cursor.size=1, "
        "cursor.color=default, cursor.clickEffect=ripple, cursor.clickColor=default, "
        "cursor.smoothing=0.5, cursor.hideWhenIdle=False, pointerRecorded=True, silenceMode=cut"
    ) in prompt

    styled = _system_prompt(_project(cursor=_STYLED_CURSOR))
    assert (
        "cursor.shape=hand, cursor.size=2, cursor.color=#ff0000, cursor.clickEffect=ring, "
        "cursor.clickColor=#00ff00, cursor.smoothing=0.2, cursor.hideWhenIdle=True, "
        "pointerRecorded=False, "
    ) in styled


def test_system_prompt_stays_short_for_a_long_project() -> None:
    edl = _project()
    words = [
        TranscriptWord(id=f"w_{i}", text=f"word{i}", start=i * 0.5, end=i * 0.5 + 0.4)
        for i in range(3000)
    ]
    long_edl = edl.model_copy(
        update={
            "source": edl.source.model_copy(update={"duration": 1600.0}),
            "words": words,
            "cuts": [
                CutSegment(id=f"c_{i}", start=1500 + i, end=1500.2 + i, reason="manual")
                for i in range(70)
            ],
            "zoomKeyframes": [
                ZoomKeyframe(id=f"z_{i}", start=i * 10.0, end=i * 10.0 + 2)
                for i in range(55)
            ],
            "chapters": [
                ChapterMarker(id=f"ch_{i}", time=i * 20.0, title=f"Part {i}")
                for i in range(50)
            ],
        }
    )
    prompt = _system_prompt(long_edl)
    assert len(prompt) < 20000
    assert "40. " in prompt and "\n41. " not in prompt
    assert "and 30 more, not listed; pick those by time" in prompt
    assert "and 15 more, not listed; pick those by time" in prompt
    assert "and 10 more, not listed; pick those by time" in prompt
    # Past the word-by-word part, each phrase still carries its start time.
    assert "200.0s:word400 word401 word402" in prompt
    assert "(transcript stops here, at " in prompt


class _Recorded:
    """A recorded Fireworks chat completion."""

    def __init__(self, calls: list[tuple[str, dict[str, Any]]]):
        self._calls = calls

    def raise_for_status(self) -> None:
        pass

    def json(self) -> dict[str, Any]:
        return {
            "model": "accounts/fireworks/models/qwen3-30b-a3b",
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {"function": {"name": name, "arguments": json.dumps(args)}}
                            for name, args in self._calls
                        ]
                    }
                }
            ],
        }


def _with_model(
    monkeypatch: pytest.MonkeyPatch, calls: list[tuple[str, dict[str, Any]]]
) -> dict[str, Any]:
    sent: dict[str, Any] = {}

    def _post(url, headers=None, json=None, timeout=None):
        sent.update({"url": url, "headers": headers, "payload": json})
        return _Recorded(calls)

    monkeypatch.setattr(director_agent, "FIREWORKS_DIRECTOR_MODEL", "auto")
    monkeypatch.delenv("FIREWORKS_NEXUS_PROVIDERS", raising=False)
    monkeypatch.setattr(director_agent.httpx, "post", _post)
    return sent


def _ask_model(phrase: str, edl: ProjectEDL) -> director_agent.DirectorResult:
    return run_director_command(
        edl, phrase, use_fireworks=True, fireworks_api_key="test-key"
    )


def test_model_reads_plain_english_from_the_project_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _with_model(monkeypatch, [("cut_time_range", {"start": 8.0, "end": 9.0})])
    before = _project()
    result = _ask_model("skip the bit where I press the big button", before)

    assert result.engine == "fireworks"
    assert result.unapplied == ()
    added_cuts((8.0, 9.0, "manual"), cut_words=["um", "click", "deploy"])(before, result.edl)
    _assert_only_changed(before, result.edl, ("cuts", "words"))

    payload = sent["payload"]
    assert payload["model"] == "auto"
    assert payload["tool_choice"] == "auto"
    assert sent["headers"]["x-nexus-providers"] == "fireworks"
    assert [tool["function"]["name"] for tool in payload["tools"]] == [
        schema["function"]["name"] for schema in TOOL_SCHEMAS
    ]
    system, user = payload["messages"]
    assert user == {"role": "user", "content": "skip the bit where I press the big button"}
    for listed in (
        "8.0s:click 8.5s:deploy 14.0s:dashboard",
        '1. 0.35-0.75s filler "um"',
        "2. 2.00-2.80s silence",
        "1. 4.80-6.00s 1.60x",
        '2. 5.00s "Build"',
    ):
        assert listed in system["content"]


def test_model_addresses_one_item_by_its_listed_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_model(
        monkeypatch,
        [
            ("update_zoom", {"index": 2, "scale": 1.4}),
            ("update_chapter", {"query_or_index": 2, "title": "Shipping"}),
            ("restore_cut", {"index": 2}),
        ],
    )
    before = _project()
    result = _ask_model(
        "ease off the second close-up, name the second part Shipping and put the "
        "second gap back",
        before,
    )
    assert [action.changed for action in result.actions] == [True, True, True]
    zooms(_ZOOM_1, (11.5, 13.0, 1.4))(before, result.edl)
    chapters(_INTRO, (5.0, "Shipping"))(before, result.edl)
    cuts_enabled(True, False, cut_words=["um"])(before, result.edl)
    _assert_only_changed(before, result.edl, ("zoomKeyframes", "chapters", "cuts"))


def test_model_can_say_which_part_it_could_not_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_model(
        monkeypatch,
        [
            ("set_framing", {"padding": 64}),
            (
                "cannot_apply",
                {
                    "part": "make it feel premium",
                    "reason": "No single edit matches that.",
                    "suggestion": "use a darker background",
                },
            ),
        ],
    )
    before = _project()
    result = _ask_model("more room around it and make it feel premium", before)
    _assert_only_changed(before, result.edl, ("style.padding",))
    assert [action.tool for action in result.actions] == ["set_framing"]
    assert [
        (part.text, part.reason, part.detail, part.suggestion) for part in result.unapplied
    ] == [
        (
            "make it feel premium",
            "not_understood",
            "No single edit matches that.",
            "use a darker background",
        )
    ]


def test_model_that_applies_nothing_leaves_the_project_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_model(
        monkeypatch,
        [
            (
                "cannot_apply",
                {
                    "part": "make it feel premium",
                    "reason": "No single edit matches that.",
                    "suggestion": "use a darker background",
                },
            )
        ],
    )
    before = _project()
    result = _ask_model("make it feel premium", before)
    assert result.engine == "fireworks"
    assert result.actions == []
    assert result.edl.model_dump() == before.model_dump()
    assert command_message(result.actions, result.unapplied) == (
        'Didn\'t understand "make it feel premium", so nothing changed. '
        'Try "use a darker background" or "skip the first two seconds".'
    )


def test_model_call_on_a_missing_target_is_not_an_edit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_model(monkeypatch, [("remove_zoom", {"index": 7})])
    before = _project()
    result = _ask_model("drop the seventh close-up", before)
    assert result.edl.model_dump() == before.model_dump()
    assert [(a.summary, a.changed) for a in result.actions] == [
        ("There is no seventh zoom.", False)
    ]


def test_model_with_no_calls_falls_back_to_the_local_reading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_model(monkeypatch, [])
    before = _project()
    greeting = _ask_model("hello", before)
    assert greeting.engine == "local"
    assert greeting.edl.model_dump() == before.model_dump()
    assert [part.reason for part in greeting.unapplied] == ["not_understood"]
    kept = _ask_model("don't remove the shadow", before)
    assert kept.edl.model_dump() == before.model_dump()
    assert [part.reason for part in kept.unapplied] == ["negated"]


def test_cannot_apply_never_touches_the_project() -> None:
    edl = _project()
    same, action = cannot_apply(edl, part=" make it  pop ", reason="Too vague.")
    assert same is edl and action.changed is False
    assert action.args == {"part": "make it pop", "reason": "Too vague.", "suggestion": ""}


# --- Themes, accent and look --------------------------------------------------

# A style with every field a theme leaves alone off its default.
_OWN_CHOICES: dict[str, Any] = {
    "aspectRatio": "9:16",
    "backdropBlur": 8,
    "targetDurationSec": 60,
    "silenceMode": "speedup",
    "look": {"warmth": 0.3, "vignette": 0.2},
    "captions": CaptionStyle(
        enabled=False,
        position="top",
        highlightActiveWord=False,
        size="large",
        scale=1.4,
        uppercase=True,
    ),
}


def _assert_only_theme_fields_changed(before: ProjectEDL, after: ProjectEDL) -> None:
    kept = {"theme", "captions", *THEME_STYLE_FIELDS}
    assert after.style.model_dump(exclude=kept) == before.style.model_dump(exclude=kept)
    caption_fields = set(THEME_CAPTION_FIELDS)
    assert after.style.captions.model_dump(
        exclude=caption_fields
    ) == before.style.captions.model_dump(exclude=caption_fields)
    assert after.model_dump(exclude={"style"}) == before.model_dump(exclude={"style"})


@pytest.mark.parametrize(
    ("phrase", "theme_id"),
    [
        ("use the clean light theme", "clean-light"),
        ("switch to the terminal theme", "terminal"),
        ("make it look cleaner", "clean-light"),
        ("make it look clean and light", "clean-light"),
        ("something dark and techy", "terminal"),
        ("dark theme", "graphite"),
        ("light theme", "clean-light"),
        ("go with the paper theme", "paper"),
        ("can you apply the Ocean theme please", "ocean"),
        ("sunset theme", "sunset"),
        ("try the aurora theme", "aurora"),
        ("blueprint theme", "blueprint"),
        ("switch to the mono theme", "mono"),
        ("use the black and white theme", "mono"),
        ("back to the default theme", "midnight"),
    ],
)
def test_theme_phrase_changes_only_what_the_theme_sets(phrase: str, theme_id: str) -> None:
    before = _project(**_OWN_CHOICES)
    result = _run(phrase, before)
    assert [(action.tool, action.changed) for action in result.actions] == [("set_theme", True)]
    assert result.unapplied == ()
    assert result.edl.style.theme == theme_id
    assert theme_matches(result.edl.style, theme_id)
    _assert_only_theme_fields_changed(before, result.edl)


@pytest.mark.parametrize(
    ("phrase", "backdrop"),
    [
        ("switch to emerald", "emerald-dusk"),
        ("blue background", "ocean"),
        ("switch to sunset", "sunset"),
        ("use the ocean background", "ocean"),
        ("use a darker background", "clean-dark"),
        ("a light background", "mist"),
        ("black background", "solid-black"),
    ],
)
def test_backdrop_words_still_mean_the_backdrop(phrase: str, backdrop: str) -> None:
    before = _project(**_OWN_CHOICES)
    result = _run(phrase, before)
    assert [action.tool for action in result.actions] == ["set_backdrop"]
    assert result.edl.style.backdrop == backdrop
    _assert_only_changed(before, result.edl, ("style.backdrop",))


@pytest.mark.parametrize(
    "phrase",
    [
        "make the captions brighter",
        "darker captions",
        "make the caption box darker",
        "use a warmer font",
        "make the zooms stronger",
        "more padding",
        "round the corners more",
        "add a chapter at 0:05 called Black And White",
        "rename chapter Intro to Warmer Tones",
        "cut the word brighter",
    ],
)
def test_look_words_about_something_else_leave_the_look_and_theme_alone(phrase: str) -> None:
    before = _project(**_OWN_CHOICES)
    result = _run(phrase, before)
    assert result.edl.style.look == before.style.look
    assert result.edl.style.theme is None
    assert result.edl.style.accentColor is None
    assert {"set_look", "set_theme"} & {action.tool for action in result.actions} == set()


@pytest.mark.parametrize(
    "phrase",
    [
        "don't make it warmer",
        "never go black and white",
        "keep the theme",
        "leave the look alone",
        "don't change the accent",
        "keep the shadow as it is",
    ],
)
def test_forbidden_theme_and_look_changes_nothing(phrase: str) -> None:
    before = _project(**_OWN_CHOICES)
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert result.actions == []
    assert [(part.text, part.reason) for part in result.unapplied] == [(phrase, "negated")]


@pytest.mark.parametrize(
    "phrase",
    [
        "use a darker shade of green",
        "make it look amazing",
        "make it cooler than the last one",
        "warmer colors in the second half",
        "use the pineapple theme",
        "make the accent pop",
    ],
)
def test_loose_look_wording_is_not_guessed_at(phrase: str) -> None:
    before = _project(**_OWN_CHOICES)
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert result.actions == []
    assert [(part.text, part.reason) for part in result.unapplied] == [
        (phrase, "not_understood")
    ]


@pytest.mark.parametrize(
    ("phrase", "summary", "setup"),
    [
        ("use the midnight theme", "The theme is already Midnight.", {"theme": "midnight"}),
        ("reset the look", "The look is already untouched.", {}),
        ("remove the vignette", "The look is already set to vignette 0.", {}),
        ("black and white", "The look is already Black and white.",
         {"look": {"saturation": -1, "contrast": 0.15}}),
        ("warmer", "The look is already set to warmth +100.", {"look": {"warmth": 1}}),
        ("remove the accent color", "Framing is already no accent color.", {}),
        ("shadow strength 50", "Framing is already shadow strength 50%.", {}),
    ],
)
def test_theme_or_look_already_in_place_says_so(
    phrase: str, summary: str, setup: dict[str, Any]
) -> None:
    before = _project(**setup)
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert [(action.summary, action.changed) for action in result.actions] == [(summary, False)]
    assert result.unapplied == ()


def test_theme_then_text_edits_build_on_the_theme() -> None:
    before = _project()
    result = _run(
        "use the clean light theme, more padding, make the accent #0ea5e9 and a little warmer",
        before,
    )
    style_after = result.edl.style
    assert [action.tool for action in result.actions] == [
        "set_theme",
        "set_framing",
        "set_framing",
        "set_look",
    ]
    assert result.unapplied == ()
    assert style_after.theme == "clean-light"
    assert style_after.padding == 88
    assert style_after.accentColor == "#0ea5e9"
    assert style_after.look.warmth == pytest.approx(0.1)
    # The rest is still the theme's.
    assert style_after.backdropColor == "#f7f6f2"
    assert style_after.captions.boxColor == "#ffffff"
    assert not theme_matches(style_after, "clean-light")
    # Asking for the theme again puts its values back and keeps the look.
    again = _run("use the clean light theme", result.edl)
    assert theme_matches(again.edl.style, "clean-light")
    assert again.edl.style.look.warmth == pytest.approx(0.1)


def test_relative_look_steps_build_on_each_other() -> None:
    result = _run("warmer and warmer and a bit more contrast", _project())
    assert result.edl.style.look.warmth == pytest.approx(0.4)
    assert result.edl.style.look.contrast == pytest.approx(0.1)


def test_set_theme_applies_a_theme_by_id_or_name() -> None:
    edl = _project()
    themed, action = set_theme(edl, "Clean Light")
    assert action.summary == "Theme set to Clean Light."
    assert action.args == {"theme": "clean-light"}
    assert themed.style.theme == "clean-light" and edl.style.theme is None
    same, again = set_theme(themed, "clean-light")
    assert same is themed and again.changed is False
    themed.style.cornerRadius = 40
    restored, action = set_theme(themed, "clean-light")
    assert action.changed is True and restored.style.cornerRadius == 14
    with pytest.raises(ValueError, match="Unsupported theme"):
        set_theme(edl, "neon")
    for theme_id in THEME_IDS:
        assert theme_matches(set_theme(edl, theme_id)[0].style, theme_id)


def test_set_look_sets_nudges_clamps_and_resets() -> None:
    edl = _project()
    set_to, action = set_look(edl, warmth=0.3, vignette=40)
    assert (set_to.style.look.warmth, set_to.style.look.vignette) == (0.3, 0.4)
    assert action.summary == "Look updated: warmth +30, vignette +40."
    nudged, action = set_look(set_to, warmthBy=-0.5, brightnessBy=10)
    assert nudged.style.look.warmth == pytest.approx(-0.2)
    assert nudged.style.look.brightness == pytest.approx(0.1)
    assert nudged.style.look.vignette == 0.4
    # A number over 1 is a percentage: 7 is 0.07 and -150 is -1.5.
    clamped, _ = set_look(nudged, contrast=7, saturationBy=-150, vignetteBy=-0.9)
    assert clamped.style.look.contrast == pytest.approx(0.07)
    assert clamped.style.look.saturation == -1.0
    assert clamped.style.look.vignette == 0.0
    named, action = set_look(clamped, preset="Black and White")
    assert action.summary == "Look set to Black and white."
    assert named.style.look.model_dump() == {
        "brightness": 0.0,
        "contrast": 0.15,
        "saturation": -1.0,
        "warmth": 0.0,
        "vignette": 0.0,
    }
    cleared, action = set_look(named, reset=True)
    assert action.summary == "Look reset."
    assert cleared.style.look == edl.style.look
    assert set_look(edl)[1].changed is False
    with pytest.raises(ValueError, match="Unsupported look"):
        set_look(edl, preset="sepia")
    # Nothing but the look moved.
    _assert_only_changed(edl, set_to, ("style.look.warmth", "style.look.vignette"))


def test_set_framing_takes_accent_heading_font_and_shadow_strength() -> None:
    edl = _project(shadow=False)
    framed, action = set_framing(
        edl, accentColor="orange", headingFont="Roboto Slab", shadowStrength=30
    )
    assert framed.style.accentColor == "#ffa500"
    assert framed.style.headingFont == "roboto-slab"
    assert framed.style.shadowStrength == 0.3
    # A shadow given a strength is turned on.
    assert framed.style.shadow is True
    assert action.summary == (
        "Framing updated: shadow on, shadow strength 30%, accent color #ffa500, "
        "Roboto Slab heading font."
    )
    off, _ = set_framing(framed, shadow=False, shadowStrength=0.8)
    assert (off.style.shadow, off.style.shadowStrength) == (False, 0.8)
    cleared, action = set_framing(framed, accentColor="default")
    assert cleared.style.accentColor is None
    assert action.summary == "Framing updated: no accent color."
    with pytest.raises(ValueError, match="Unsupported heading font"):
        set_framing(edl, headingFont="papyrus")
    with pytest.raises(ValueError, match="not an accent color"):
        set_framing(edl, accentColor="shiny")


def test_theme_and_look_schemas_describe_every_choice() -> None:
    by_name = {schema["function"]["name"]: schema["function"] for schema in TOOL_SCHEMAS}
    theme = by_name["set_theme"]["parameters"]
    assert theme["required"] == ["theme"]
    assert theme["properties"]["theme"]["enum"] == list(THEME_IDS)
    for theme_id in THEME_IDS:
        assert f"{theme_id}: " in theme["properties"]["theme"]["description"]
    assert "clean and light" in by_name["set_theme"]["description"]
    assert "dark and techy" in by_name["set_theme"]["description"]

    look_schema = by_name["set_look"]["parameters"]
    assert look_schema["required"] == []
    properties = look_schema["properties"]
    assert properties["preset"]["enum"] == list(LOOK_PRESET_IDS)
    for field in ("brightness", "contrast", "saturation", "warmth", "vignette"):
        assert properties[field]["type"] == "number"
        assert properties[f"{field}By"]["type"] == "number"
    assert properties["reset"]["type"] == "boolean"
    for wording in ("warmer", "black and white", "reset the look", "not the backdrop"):
        assert wording in by_name["set_look"]["description"]

    framing = by_name["set_framing"]["parameters"]["properties"]
    assert "#rrggbb" in framing["accentColor"]["description"]
    assert framing["headingFont"]["enum"] == ["default", *CAPTION_FONT_IDS]
    assert framing["shadowStrength"]["type"] == "number"


def test_system_prompt_lists_the_theme_accent_font_and_look() -> None:
    prompt = _system_prompt(_project())
    for listed in (
        "shadowStrength=0.5",
        "theme=none",
        "accentColor=default",
        "headingFont=default",
        "look.brightness=0, look.contrast=0, look.saturation=0, look.warmth=0, look.vignette=0",
        "Themes: midnight, clean-light, paper, graphite, aurora, sunset, ocean, terminal, "
        "blueprint, mono.",
        "set_theme",
        "set_look",
    ):
        assert listed in prompt
    styled = _system_prompt(
        _project(
            theme="paper",
            accentColor="#c2603a",
            headingFont="roboto-slab",
            shadowStrength=0.35,
            look={"warmth": 0.3, "vignette": 0.25},
        )
    )
    for listed in (
        "shadowStrength=0.35",
        "theme=paper",
        "accentColor=#c2603a",
        "headingFont=roboto-slab",
        "look.warmth=0.3, look.vignette=0.25",
    ):
        assert listed in styled


def test_model_can_pick_a_theme_and_nudge_the_look(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_model(
        monkeypatch,
        [
            ("set_theme", {"theme": "terminal"}),
            ("set_look", {"contrastBy": 0.1, "vignette": 0.3}),
            ("set_framing", {"accentColor": "#facc15"}),
        ],
    )
    before = _project(**_OWN_CHOICES)
    result = _ask_model("something dark and techy with a yellow accent, a bit moodier", before)
    assert result.engine == "fireworks"
    assert result.unapplied == ()
    after = result.edl.style
    assert after.theme == "terminal"
    assert after.accentColor == "#facc15"
    assert after.captions.font == "jetbrains-mono"
    assert after.look.model_dump() == {
        "brightness": 0.0,
        "contrast": 0.1,
        "saturation": 0.0,
        "warmth": 0.3,
        "vignette": 0.3,
    }
    assert after.aspectRatio == "9:16"
    assert after.captions.enabled is False
    assert result.edl.model_dump(exclude={"style"}) == before.model_dump(exclude={"style"})


# --- Title cards --------------------------------------------------------------


def _carded(**style: Any) -> ProjectEDL:
    """The 20 s project with an intro, a section and an end card."""
    return _project(**style).model_copy(
        update={
            "cards": [
                TitleCard(id="card_0", start=0.0, duration=2.8, lines=["Cloud agents."]),
                TitleCard(
                    id="card_1", start=8.0, duration=2.6, lines=["Build and test"], kind="section"
                ),
                TitleCard(
                    id="card_2", start=16.4, duration=3.6, lines=["Ready to ship."], kind="end"
                ),
            ]
        }
    )


def card_fields(name: str, *expected: Any) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        assert [getattr(card, name) for card in after.cards] == list(expected)

    return check


def card_list(*expected: tuple[str, float, float, list[str]]) -> Check:
    def check(before: ProjectEDL, after: ProjectEDL) -> None:
        assert [(c.kind, c.start, c.duration, c.lines) for c in after.cards] == list(expected)

    return check


_INTRO_CARD = ("title", 0.0, 2.8, ["Cloud agents."])
_SECTION_CARD = ("section", 8.0, 2.6, ["Build and test"])
_END_CARD = ("end", 16.4, 3.6, ["Ready to ship."])

# Each phrase starts from a project with no cards.
ADDS_A_CARD = [
    ("add an intro card that says Cloud agents.", card_list(_INTRO_CARD)),
    ('open with the title "Ship faster"', card_list(("title", 0.0, 2.8, ["Ship faster"]))),
    (
        "add a title at 0:14 saying Build and test iOS apps",
        card_list(("section", 14.0, 2.6, ["Build and test iOS apps"])),
    ),
    (
        "end with our name Grok Build",
        both(card_list(("end", 16.4, 3.6, [])), card_fields("wordmark", "Grok Build")),
    ),
    (
        "add an end card that says Verified. Ready to ship.",
        card_list(("end", 16.4, 3.6, ["Verified. Ready to ship."])),
    ),
    (
        "add a title card that says Build and test iOS apps / with Mac VMs",
        card_list(("title", 0.0, 2.8, ["Build and test iOS apps", "with Mac VMs"])),
    ),
    (
        "could you add an intro card saying Never stop and don't look back, thanks",
        card_list(("title", 0.0, 2.8, ["Never stop and don't look back"])),
    ),
    (
        "add a section card at 0:08 that says Step two for 4 seconds",
        card_list(("section", 8.0, 4.0, ["Step two"])),
    ),
    (
        "start the video with a card that says We rewrote the script",
        card_list(("title", 0.0, 2.8, ["We rewrote the script"])),
    ),
    (
        "add an end card with our name DemoCut",
        both(card_list(("end", 16.4, 3.6, [])), card_fields("wordmark", "DemoCut")),
    ),
]

# Each phrase starts from the project with three cards.
CHANGES_A_CARD = [
    (
        "change the intro text to Ship faster.",
        card_list(("title", 0.0, 2.8, ["Ship faster."]), _SECTION_CARD, _END_CARD),
    ),
    (
        "make the end card say Thanks for watching",
        card_list(_INTRO_CARD, _SECTION_CARD, ("end", 16.4, 3.6, ["Thanks for watching"])),
    ),
    ("make the title cards stay longer", card_fields("duration", 3.8, 3.6, 3.6)),
    ("make the first card 4 seconds", card_fields("duration", 4.0, 2.6, 3.6)),
    ("make the cards a bit shorter", card_fields("duration", 2.3, 2.1, 3.1)),
    ("use the typed animation on the intro", card_fields("animation", "type", "words", "words")),
    ("use the fade animation", card_fields("animation", "fade", "fade", "fade")),
    ("put the titles on a dark background", card_fields("ground", "dark", "dark", "dark")),
    (
        "use a blurred background behind the end card",
        card_fields("ground", "auto", "auto", "blur"),
    ),
    ("add a macOS chip to the second card", card_fields("chip", None, "macOS", None)),
    ("left align the second card", card_fields("align", "center", "left", "center")),
    ("move the second card to 0:11", card_fields("start", 0.0, 11.0, 16.4)),
    (
        "make the title cards' accent blue",
        lambda before, after: len({card.accent for card in after.cards}) == 1
        and after.cards[0].accent is not None
        or pytest.fail("accent not set"),
    ),
    ("hide the end card", card_fields("enabled", True, True, False)),
    ("remove the end card", card_list(_INTRO_CARD, _SECTION_CARD)),
    ("delete the second card", card_list(_INTRO_CARD, _END_CARD)),
    ("remove all title cards", card_list()),
    ("I don't want the title cards", card_list()),
]


@pytest.mark.parametrize(("phrase", "check"), ADDS_A_CARD, ids=[row[0] for row in ADDS_A_CARD])
def test_card_wording_adds_exactly_one_card(phrase: str, check: Check) -> None:
    before = _project()
    result = _run(phrase, before)
    check(before, result.edl)
    _assert_only_changed(before, result.edl, ("cards",))
    assert len(result.edl.cards) == 1
    assert [action.tool for action in result.actions] == ["add_title_card"]
    assert all(action.changed for action in result.actions)
    assert result.unapplied == ()


@pytest.mark.parametrize(
    ("phrase", "check"), CHANGES_A_CARD, ids=[row[0] for row in CHANGES_A_CARD]
)
def test_card_wording_changes_only_the_cards(phrase: str, check: Check) -> None:
    before = _carded()
    result = _run(phrase, before)
    check(before, result.edl)
    _assert_only_changed(before, result.edl, ("cards",))
    assert all(action.changed for action in result.actions)
    assert result.unapplied == ()


@pytest.mark.parametrize(
    ("phrase", "paths"),
    [
        ("add a chapter called Setup at 0:08", ("chapters",)),
        ("put a title at 0:08 that says Setup", ("chapters",)),
        ("add a heading called Setup at 0:08", ("chapters",)),
        ("rename the first chapter to Welcome", ("chapters",)),
        ("get rid of all the section titles", ("chapters",)),
        ("remove the chapters", ("chapters",)),
        ("make the background black", ("style.backdrop",)),
    ],
)
def test_chapter_and_backdrop_wording_leaves_the_cards_alone(
    phrase: str, paths: tuple[str, ...]
) -> None:
    before = _carded()
    result = _run(phrase, before)
    _assert_only_changed(before, result.edl, paths)
    assert result.unapplied == ()


@pytest.mark.parametrize(
    ("phrase", "reason"),
    [
        ("don't remove the title cards", "negated"),
        ("keep the title cards", "negated"),
        ("remove the intro", "not_understood"),
        ("skip the intro", "not_understood"),
        ("make the intro line punchier", "needs_model"),
        ("what is a title card?", "not_understood"),
    ],
)
def test_wording_near_a_card_edit_changes_nothing(phrase: str, reason: str) -> None:
    before = _carded()
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert result.actions == []
    assert [(part.text, part.reason) for part in result.unapplied] == [(phrase, reason)]


@pytest.mark.parametrize(
    ("phrase", "carded", "summary"),
    [
        ("remove all title cards", False, "There are no title cards to remove."),
        ("put the titles on a dark background", False, "There are no title cards."),
        ("remove the end card", False, "There are no title cards."),
        ("make the first card 4 seconds", False, "There are no title cards."),
        ('open with the title "Ship faster"', True, "already covers 0:00"),
        ("add a title at 0:09 saying Too close", True, "already covers 0:09"),
        ("make the fifth card 4 seconds", True, "There is no title card 5."),
        ("put the titles on an automatic background", True, "already set that way"),
        ("add a section card that says Somewhere", True, "Say where the section card goes"),
    ],
)
def test_card_edit_that_cannot_apply_says_why(phrase: str, carded: bool, summary: str) -> None:
    before = _carded() if carded else _project()
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert [action.changed for action in result.actions] == [False]
    assert summary in result.actions[0].summary


def test_loose_card_words_keep_their_old_meaning_until_there_are_cards() -> None:
    for phrase in ("change the intro text to Hello", "use the typed animation on the intro"):
        assert _run(phrase, _project()).edl.cards == []


def test_card_text_is_kept_as_typed_and_quotes_end_it() -> None:
    result = _run(
        'add an intro card that says "Ship it. Then sleep." and remove the shadow', _project()
    )
    assert result.edl.cards[0].lines == ["Ship it. Then sleep."]
    assert result.edl.style.shadow is False
    assert result.unapplied == ()

    result = _run("add an intro card that says Launch day; make it square", _project())
    assert result.edl.cards[0].lines == ["Launch day"]
    assert result.edl.style.aspectRatio == "1:1"

    result = _run("add a title card saying Hello, then make it square", _project())
    assert result.edl.cards[0].lines == ["Hello"]
    assert result.edl.style.aspectRatio == "1:1"


def test_system_prompt_lists_the_title_cards() -> None:
    prompt = _system_prompt(_carded())
    assert "Title cards, full-frame titles (number. start, length, text):" in prompt
    assert '1. 0.00s, 2.8s, title "Cloud agents."' in prompt
    assert '3. 16.40s, 3.6s, end "Ready to ship."' in prompt
    assert "full-frame titles (number. start, length, text):\nnone" in _system_prompt(_project())


def test_model_can_add_and_change_title_cards(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = [
        {"name": "add_title_card", "arguments": {"text": ["Mid point"], "kind": "section", "time": 5}},
        {"name": "update_title_card", "arguments": {"all": True, "animation": "rise"}},
    ]
    monkeypatch.setattr(
        director_agent,
        "_fireworks_tool_calls",
        lambda edl, text, key: (calls, {"model": "test", "latency_ms": 1}),
    )
    before = _carded()
    result = run_director_command(
        before, "add a mid point title and make them all rise", fireworks_api_key="key"
    )
    assert result.engine == "fireworks"
    assert [card.lines for card in result.edl.cards][1] == ["Mid point"]
    assert {card.animation for card in result.edl.cards} == {"rise"}
    _assert_only_changed(before, result.edl, ("cards",))
