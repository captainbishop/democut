from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.models import (
    CutSegment,
    ProjectEDL,
    SourceMedia,
    TitleCard,
    TranscriptWord,
    VideoStyle,
)
from app.services import title_cards as tc
from app.services.analyzer import compute_playback_spans
from app.services.caption_styles import hex_to_rgb
from app.services.card_tools import add_title_card, remove_title_card, update_title_card
from app.services.director_tools import TOOL_FUNCS, TOOL_SCHEMAS, execute_tool_calls
from app.services.title_card_render import TitleCardRenderer

ENGINE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "engine"
TABLE = json.loads((ENGINE / "title-cards.json").read_text(encoding="utf-8"))
VECTORS = json.loads(
    (ENGINE / "__tests__" / "title_card_vectors.json").read_text(encoding="utf-8")
)
EPS = 1e-5


def _edl(duration: float = 20.0, **fields: Any) -> ProjectEDL:
    return ProjectEDL(
        projectId="cards",
        source=SourceMedia(
            filename="demo.mp4", width=1280, height=720, fps=30.0, duration=duration
        ),
        **fields,
    )


def _measure(text: str, size: float) -> float:
    widths = VECTORS["measure"]
    total = 0.0
    for char in text:
        if char == " ":
            total += widths["space"]
        else:
            total += widths["upper"] if char.isupper() else widths["other"]
    return total * size


def _close(actual: Any, expected: Any, where: str = "") -> None:
    """Compare nested numbers one by one, within a tolerance."""
    if isinstance(expected, dict):
        assert isinstance(actual, dict) and set(actual) == set(expected), where
        for key, value in expected.items():
            _close(actual[key], value, f"{where}.{key}")
    elif isinstance(expected, list):
        assert len(actual) == len(expected), where
        for index, value in enumerate(expected):
            _close(actual[index], value, f"{where}[{index}]")
    elif isinstance(expected, float) or (
        isinstance(expected, int) and not isinstance(expected, bool)
    ):
        assert abs(float(actual) - float(expected)) <= EPS, f"{where}: {actual} vs {expected}"
    else:
        assert actual == expected, where


# --- The model ----------------------------------------------------------------


def test_project_saved_before_title_cards_loads_with_none() -> None:
    saved = _edl().model_dump()
    del saved["cards"]
    assert ProjectEDL.model_validate(saved).cards == []


def test_card_values_this_version_does_not_know_fall_back() -> None:
    edl = _edl(
        cards=[
            {
                "id": "card_0",
                "start": -3,
                "duration": 40,
                "lines": "  Cloud   agents. \n\n second \n third \n fourth",
                "kind": "poster",
                "animation": "spin",
                "ground": "plaid",
                "align": "right",
                "accent": "#FFAA00",
                "chip": "   ",
                "wordmark": 7,
            },
            {"start": 2},
            "not a card",
        ]
    )
    assert len(edl.cards) == 1
    card = edl.cards[0]
    assert (card.start, card.duration) == (0.0, 10.0)
    assert card.lines == ["Cloud agents.", "second", "third"]
    assert (card.kind, card.animation, card.ground, card.align) == (
        "title",
        "words",
        "auto",
        "center",
    )
    assert card.accent == "#ffaa00"
    assert card.chip is None and card.wordmark is None


def test_a_card_list_that_is_not_a_list_loads_as_none() -> None:
    assert _edl(cards="oops").cards == []


# --- The shared table and its vectors -----------------------------------------


def test_table_matches_the_frontend_json() -> None:
    assert tc.TITLE_CARDS == TABLE


def test_model_limits_match_the_table() -> None:
    from app import models

    assert models.TITLE_CARD_MIN_SEC == TABLE["minDuration"]
    assert models.TITLE_CARD_MAX_SEC == TABLE["maxDuration"]
    assert models.TITLE_CARD_MAX_LINES == TABLE["maxLines"]
    assert models.TITLE_CARD_LINE_CHARS == TABLE["maxLineChars"]
    assert models.TITLE_CARD_CHIP_CHARS == TABLE["maxChipChars"]
    assert models.TITLE_CARD_WORDMARK_CHARS == TABLE["maxWordmarkChars"]


@pytest.mark.parametrize(
    "vector",
    VECTORS["timing"],
    ids=[f"{v['fn']}-{index}" for index, v in enumerate(VECTORS["timing"])],
)
def test_timing_matches_the_frontend(vector: dict[str, Any]) -> None:
    args = vector["args"]
    actual: list[Any] = []
    for moment in vector["times"]:
        if vector["fn"] == "token":
            animation, order, count, line, lines, phase = args
            actual.append(
                list(tc.token_state(animation, order, count, line, lines, moment, phase))
            )
        elif vector["fn"] == "chip":
            animation, order, count, line, lines, chars, phase = args
            actual.append(
                tc.chip_state(animation, order, count, line, lines, chars, moment, phase)
            )
        elif vector["fn"] == "typed":
            chars, phase = args
            actual.append(
                [
                    tc.typed_chars(moment, chars, phase),
                    1.0 if tc.caret_on(moment, chars, phase) else 0.0,
                ]
            )
        elif vector["fn"] == "envelope":
            length, opens, closes = args
            actual.append(tc.card_envelope(moment, length, opens, closes))
        else:
            animation, length, has_lines = args
            actual.append(
                [
                    *tc.wordmark_state(animation, moment, length, has_lines),
                    tc.lines_exit(moment, length, has_lines, True),
                ]
            )
    _close(actual, vector["expected"], vector["fn"])


@pytest.mark.parametrize("vector", VECTORS["layout"], ids=[v["name"] for v in VECTORS["layout"]])
def test_layout_matches_the_frontend(vector: dict[str, Any]) -> None:
    layout = tc.layout_card(
        vector["lines"],
        vector["chip"],
        vector["kind"],
        vector["align"],
        vector["width"],
        vector["height"],
        vector["capHeight"],
        _measure,
    )
    _close(layout, vector["expected"], vector["name"])


@pytest.mark.parametrize(
    "vector",
    VECTORS["wordmark"],
    ids=[f"{v['text']} {v['width']}x{v['height']}" for v in VECTORS["wordmark"]],
)
def test_wordmark_layout_matches_the_frontend(vector: dict[str, Any]) -> None:
    layout = tc.layout_wordmark(
        vector["text"], vector["width"], vector["height"], vector["capHeight"], _measure
    )
    _close(layout, vector["expected"], vector["text"])


@pytest.mark.parametrize("vector", VECTORS["resolve"], ids=[v["name"] for v in VECTORS["resolve"]])
def test_cards_through_cuts_match_the_frontend(vector: dict[str, Any]) -> None:
    spans = compute_playback_spans(
        vector["duration"],
        [CutSegment(**cut) for cut in vector["cuts"]],
        vector["silenceMode"],
        vector["silenceSpeed"],
    )
    resolved = tc.resolve_cards(
        [TitleCard(**card) for card in vector["cards"]], spans, vector["duration"]
    )
    _close(
        [
            {
                "id": item.card.id,
                "start": item.start,
                "end": item.end,
                "opens": item.opens,
                "closes": item.closes,
            }
            for item in resolved
        ],
        vector["expected"],
        vector["name"],
    )
    for source_t, card_id, local in vector["at"]:
        hit = tc.card_at(resolved, tc.source_to_edited(source_t, spans))
        assert (hit[0].card.id if hit else None) == card_id, source_t
        if hit:
            assert abs(hit[1] - local) <= EPS


# --- Layout -------------------------------------------------------------------


@pytest.mark.parametrize(("width", "height"), [(1920, 1080), (1080, 1080), (1080, 1920)])
def test_three_long_lines_stay_inside_the_frame(width: int, height: int) -> None:
    lines = [
        "The fastest way to take a product from an idea",
        "to a film that people want to watch twice",
        "without opening a video editor at all",
    ]
    layout = tc.layout_card(lines, "macOS", "title", "center", width, height, 0.728, _measure)
    limit = tc.TITLE_CARDS["type"]["maxWidth"] * width
    for row in layout["rows"]:
        assert row["x"] >= (width - limit) / 2 - 1e-6
        assert row["x"] + row["width"] <= (width + limit) / 2 + 1e-6
    first, last = layout["rows"][0], layout["rows"][-1]
    assert first["baseline"] - 0.728 * layout["size"] >= 0.1 * height
    assert last["baseline"] <= 0.9 * height
    assert [token["text"] for token in layout["tokens"] if not token["chip"]] == " ".join(
        lines
    ).split()


def test_short_title_is_set_large_and_sits_just_above_the_middle() -> None:
    layout = tc.layout_card(
        ["Cloud agents."], None, "title", "center", 1920, 1080, 0.728, _measure
    )
    assert layout["size"] == pytest.approx(0.124 * 1080)
    row = layout["rows"][0]
    assert row["x"] + row["width"] / 2 == pytest.approx(960)
    middle = row["baseline"] - 0.728 * layout["size"] / 2
    assert 0 < 540 - middle < 0.03 * 1080


def test_chip_follows_the_last_word_on_its_baseline_row() -> None:
    layout = tc.layout_card(
        ["Now in beta on"], "macOS", "title", "center", 1920, 1080, 0.728, _measure
    )
    chip = layout["chip"]
    last_word = [token for token in layout["tokens"] if not token["chip"]][-1]
    assert chip["x"] > last_word["x"] + last_word["width"]
    assert chip["size"] < layout["size"]
    cap_middle = layout["rows"][0]["baseline"] - 0.728 * layout["size"] / 2
    assert chip["y"] + chip["height"] / 2 == pytest.approx(cap_middle)


# --- Timing -------------------------------------------------------------------


def test_words_arrive_in_the_accent_one_after_another_and_settle() -> None:
    first = [tc.token_state("words", 0, 3, 0, 1, t, 2.8) for t in (0.0, 0.4, 2.0)]
    third = [tc.token_state("words", 2, 3, 0, 1, t, 2.8) for t in (0.0, 0.4, 2.0)]
    assert first[0][0] == 0.0 and third[0][0] == 0.0
    assert first[1][0] > third[1][0] > 0.0
    assert first[1][2] == 0.0
    assert first[2] == (1.0, 0.0, 1.0) and third[2] == (1.0, 0.0, 1.0)


def test_a_long_typed_card_still_finishes_within_its_time() -> None:
    assert tc.typed_done_at(200, 2.0) < 2.0 * 0.61
    assert tc.typed_chars(2.0, 200, 2.0) == 200.0
    assert tc.typed_chars(0.0, 200, 2.0) == 0.0


def test_card_fades_except_where_it_opens_or_closes_the_video() -> None:
    assert tc.card_envelope(0.0, 3.0, False, False) == 0.0
    assert tc.card_envelope(0.1, 3.0, False, False) == pytest.approx(0.5)
    assert tc.card_envelope(2.9, 3.0, False, False) == pytest.approx(0.5)
    assert tc.card_envelope(0.0, 3.0, True, False) == 1.0
    assert tc.card_envelope(3.0, 3.0, False, True) == 1.0


# --- Colors -------------------------------------------------------------------


def test_auto_ground_follows_the_backdrop() -> None:
    card = TitleCard(id="c", start=0, lines=["A"])
    assert tc.card_ground(card, VideoStyle(backdrop="midnight-indigo")) == "dark"
    assert tc.card_ground(card, VideoStyle(backdrop="solid-white")) == "light"
    assert tc.card_ground(card, VideoStyle(backdrop="mist")) == "light"
    assert (
        tc.card_ground(card, VideoStyle(backdrop="custom-color", backdropColor="#fafafa"))
        == "light"
    )
    blurred = card.model_copy(update={"ground": "blur"})
    assert tc.card_ground(blurred, VideoStyle(backdrop="solid-white")) == "blur"


def test_accent_and_font_fall_back_when_the_project_has_none() -> None:
    style = VideoStyle()
    card = TitleCard(id="c", start=0, lines=["A"])
    assert tc.card_accent(card, style) == "#818cf8"
    assert tc.card_accent(card.model_copy(update={"accent": "#22c55e"}), style) == "#22c55e"
    assert tc.heading_font(style)["id"] == "inter"

    class Themed:
        accentColor = "#0EA5E9"
        headingFont = "montserrat"

    assert tc.card_accent(card, Themed()) == "#0ea5e9"
    assert tc.heading_font(Themed())["id"] == "montserrat"


# --- Drawing ------------------------------------------------------------------

_W, _H = 640, 360


def _frame() -> np.ndarray:
    rng = np.random.default_rng(7)
    return rng.integers(0, 255, size=(_H, _W, 3), dtype=np.uint8)


def _renderer(cards: list[TitleCard], cuts: list[CutSegment] | None = None,
              style: VideoStyle | None = None) -> TitleCardRenderer:
    spans = compute_playback_spans(20.0, cuts or [], "cut", 2.5)
    return TitleCardRenderer(cards, spans, style or VideoStyle(), 20.0, _W, _H)


def _text_box(renderer: TitleCardRenderer, card: TitleCard) -> tuple[int, int, int, int]:
    layout = tc.layout_card(
        card.lines, card.chip, card.kind, card.align, _W, _H,
        renderer.cap_height, renderer.measure,
    )
    row = layout["rows"][0]
    return (
        int(row["x"]),
        int(row["baseline"] - renderer.cap_height * layout["size"]),
        int(row["x"] + row["width"]) + 1,
        int(row["baseline"]) + 1,
    )


def _has_color(region: np.ndarray, rgb: tuple[int, int, int], within: int = 40) -> bool:
    target = np.array(rgb[::-1], dtype=np.int16)
    return bool((np.abs(region.astype(np.int16) - target).max(axis=2) <= within).any())


def test_no_cards_leaves_every_frame_untouched() -> None:
    for cards in ([], [TitleCard(id="c", start=0, lines=["Hidden"], enabled=False)]):
        renderer = _renderer(cards)
        assert not renderer
        frame = _frame()
        before = frame.copy()
        assert renderer.apply(frame, 1.0) is False
        assert np.array_equal(frame, before)


def test_settled_card_fills_the_frame_and_draws_its_text_in_place() -> None:
    card = TitleCard(id="c", start=2.0, duration=3.0, lines=["Cloud agents."], ground="dark")
    renderer = _renderer([card])
    frame = _frame()
    assert renderer.apply(frame, 4.0) is True
    ground = hex_to_rgb(tc.TITLE_CARDS["grounds"]["dark"]["ground"])[::-1]
    text = hex_to_rgb(tc.TITLE_CARDS["grounds"]["dark"]["text"])
    x0, y0, x1, y1 = _text_box(renderer, card)
    assert _has_color(frame[y0:y1, x0:x1], text, within=12)
    outside = np.ones((_H, _W), dtype=bool)
    outside[max(0, y0 - 12) : y1 + 12, max(0, x0 - 12) : x1 + 12] = False
    assert (frame[outside] == np.array(ground, dtype=np.uint8)).all()


def test_words_show_the_accent_while_they_arrive() -> None:
    card = TitleCard(id="c", start=2.0, duration=3.0, lines=["Cloud agents."], ground="dark")
    renderer = _renderer([card])
    accent = hex_to_rgb("#818cf8")
    x0, y0, x1, y1 = _text_box(renderer, card)
    arriving, settled = _frame(), _frame()
    renderer.apply(arriving, 2.55)
    renderer.apply(settled, 4.2)
    assert _has_color(arriving[y0:y1, x0:x1], accent)
    assert not _has_color(settled[y0:y1, x0:x1], accent)


def test_card_is_absent_outside_its_time_and_half_there_mid_fade() -> None:
    card = TitleCard(id="c", start=2.0, duration=3.0, lines=["Cloud agents."], ground="light")
    renderer = _renderer([card])
    before = _frame()
    for moment in (1.9, 5.05):
        frame = before.copy()
        assert renderer.apply(frame, moment) is False
        assert np.array_equal(frame, before)
    frame = before.copy()
    assert renderer.apply(frame, 2.1) is True
    ground = np.array(hex_to_rgb(tc.TITLE_CARDS["grounds"]["light"]["ground"])[::-1], dtype=np.float32)
    corner = frame[:20, :20].astype(np.float32)
    expected = (before[:20, :20].astype(np.float32) + ground) / 2.0
    assert np.abs(corner - expected).max() <= 2.0


def test_typed_card_writes_from_the_left() -> None:
    card = TitleCard(
        id="c", start=2.0, duration=4.0, lines=["Typed out slowly"], ground="dark",
        animation="type",
    )
    renderer = _renderer([card])
    text = hex_to_rgb(tc.TITLE_CARDS["grounds"]["dark"]["text"])
    x0, y0, x1, y1 = _text_box(renderer, card)
    middle = (x0 + x1) // 2
    early, late = _frame(), _frame()
    renderer.apply(early, 2.3)
    renderer.apply(late, 5.0)
    assert _has_color(early[y0:y1, x0:middle], text)
    assert not _has_color(early[y0:y1, middle + 20 : x1], text)
    assert _has_color(late[y0:y1, middle + 20 : x1], text)


def test_wordmark_takes_over_from_the_lines() -> None:
    card = TitleCard(
        id="c", start=2.0, duration=4.0, lines=["Verified."], wordmark="Grok Build",
        kind="end", ground="dark", animation="fade",
    )
    renderer = _renderer([card])
    mark = tc.layout_wordmark("Grok Build", _W, _H, renderer.cap_height, renderer.measure)
    line_size = tc.layout_card(
        card.lines, None, "end", "center", _W, _H, renderer.cap_height, renderer.measure
    )["size"]
    assert mark["size"] > line_size
    text = hex_to_rgb(tc.TITLE_CARDS["grounds"]["dark"]["text"])
    left = slice(int(mark["x"]), int(mark["x"]) + 30)
    rows = slice(int(mark["baseline"] - renderer.cap_height * mark["size"]), int(mark["baseline"]))
    early, late = _frame(), _frame()
    renderer.apply(early, 3.2)
    renderer.apply(late, 5.6)
    assert not _has_color(early[rows, left], text, within=12)
    assert _has_color(late[rows, left], text, within=12)


def test_blur_ground_keeps_a_dimmed_picture_of_the_footage() -> None:
    card = TitleCard(id="c", start=2.0, duration=3.0, lines=["Soft"], ground="blur")
    renderer = _renderer([card])
    frame = np.zeros((_H, _W, 3), dtype=np.uint8)
    frame[:, : _W // 2] = 240
    renderer.apply(frame, 4.0)
    assert 60 < int(frame[20, 20].mean()) < 200
    assert int(frame[20, _W - 20].mean()) < 30
    assert int(frame[20, 20].mean()) > int(frame[20, _W - 20].mean()) + 40


def test_card_that_starts_inside_a_cut_begins_fresh_after_it() -> None:
    card = TitleCard(id="c", start=4.2, duration=3.0, lines=["After the cut"], ground="dark")
    cuts = [CutSegment(id="cut_0", start=4.0, end=6.0, reason="manual")]
    renderer = _renderer([card], cuts)
    (item,) = renderer.resolved
    assert item.start == pytest.approx(4.0) and item.end == pytest.approx(5.2)
    spans = renderer.spans
    assert tc.card_at(renderer.resolved, tc.source_to_edited(6.0, spans))[1] == pytest.approx(0.0)
    # The first frame after the cut is the start of the fade, not the middle of the card.
    frame = _frame()
    before = frame.copy()
    renderer.apply(frame, 6.0)
    assert np.array_equal(frame, before)


def test_card_a_cut_swallows_never_shows() -> None:
    card = TitleCard(id="c", start=4.1, duration=2.0, lines=["Gone"])
    cuts = [CutSegment(id="cut_0", start=4.0, end=6.0, reason="manual")]
    renderer = _renderer([card], cuts)
    assert not renderer
    assert renderer.covers(6.05) is False


def test_export_hides_captions_and_chapters_under_a_card(tmp_path: Path) -> None:
    import cv2

    from app.services.renderer import render_project

    project_dir = tmp_path / "project"
    project_dir.mkdir()
    source = project_dir / "normalized.mp4"
    writer = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (320, 180))
    for _ in range(90):
        writer.write(np.full((180, 320, 3), 90, dtype=np.uint8))
    writer.release()

    def render(cards: list[TitleCard], name: str) -> np.ndarray:
        edl = ProjectEDL(
            projectId="cards",
            source=SourceMedia(
                filename="demo.mp4", width=320, height=180, fps=30.0, duration=3.0,
                hasAudio=False, mediaUrl="/media/cards/normalized.mp4",
            ),
            words=[TranscriptWord(id="w_0", text="hello", start=0.2, end=2.8)],
            cards=cards,
            style=VideoStyle(padding=0, cornerRadius=0, shadow=False, backdrop="solid-black"),
        )
        output = render_project(project_dir, edl, tmp_path / name, preset="preview-gif")
        capture = cv2.VideoCapture(str(output))
        capture.set(cv2.CAP_PROP_POS_FRAMES, 18)
        ok, frame = capture.read()
        capture.release()
        assert ok
        return frame

    plain = render([], "plain.gif")
    card = TitleCard(id="c", start=0.0, duration=3.0, lines=["Hi"], ground="light")
    covered = render([card], "covered.gif")
    # The caption sits in the bottom band of the frame.
    band = slice(int(plain.shape[0] * 0.72), plain.shape[0])
    assert int(plain[band].max()) - int(plain[band].min()) > 60
    assert int(covered[band].max()) - int(covered[band].min()) < 24
    assert covered[band].mean() > 220


# --- Tools --------------------------------------------------------------------


def test_title_card_tools_are_offered_with_plain_schemas() -> None:
    by_name = {schema["function"]["name"]: schema["function"] for schema in TOOL_SCHEMAS}
    for name in ("add_title_card", "update_title_card", "remove_title_card"):
        assert name in TOOL_FUNCS
        assert len(by_name[name]["description"]) >= 20
    assert [schema["function"]["name"] for schema in TOOL_SCHEMAS][-1] == "cannot_apply"
    look = by_name["add_title_card"]["parameters"]["properties"]
    assert look["animation"]["enum"] == ["words", "rise", "fade", "type"]
    assert look["ground"]["enum"] == ["auto", "light", "dark", "blur"]


def test_add_places_intro_section_and_end_cards() -> None:
    edl, first = add_title_card(_edl(), text="Cloud agents.")
    edl, second = add_title_card(
        edl, text="Build and test iOS apps / with Mac VMs", kind="section", time=14, chip="macOS"
    )
    edl, third = add_title_card(edl, text="Verified. Ready to ship.", kind="end", wordmark="Grok Build")
    assert all(outcome.changed for outcome in (first, second, third))
    assert [(c.kind, c.start, c.duration) for c in edl.cards] == [
        ("title", 0.0, 2.8),
        ("section", 14.0, 2.6),
        ("end", 16.6, 3.4),
    ]
    assert edl.cards[1].lines == ["Build and test iOS apps", "with Mac VMs"]
    assert edl.cards[1].chip == "macOS"
    assert edl.cards[2].wordmark == "Grok Build"
    assert "shorter than asked" in third.summary


def test_add_refuses_a_card_on_top_of_another_and_says_which() -> None:
    edl, _ = add_title_card(_edl(), text="Cloud agents.")
    same, outcome = add_title_card(edl, text="Clash", time=1.0)
    assert same is edl and outcome.changed is False
    assert "'Cloud agents.' already covers 0:01" in outcome.summary
    edl, _ = add_title_card(edl, text="Later", kind="section", time=6.0)
    same, outcome = add_title_card(edl, text="Squeezed", kind="section", time=5.4)
    assert same is edl and "less than a second free" in outcome.summary


def test_add_needs_text_a_place_and_a_real_time() -> None:
    edl = _edl()
    for arguments, words in (
        ({"text": "  "}, "needs some text"),
        ({"text": "Mid", "kind": "section"}, "Say where"),
        ({"text": "Late", "time": 45}, "past the end"),
        ({"text": "Odd", "accent": "plaid"}, "not a color"),
    ):
        same, outcome = add_title_card(edl, **arguments)
        assert same is edl and outcome.changed is False
        assert words in outcome.summary


def _three_cards() -> ProjectEDL:
    return _edl(
        cards=[
            TitleCard(id="card_0", start=0.0, duration=2.8, lines=["Cloud agents."]),
            TitleCard(
                id="card_1", start=8.0, duration=2.6, lines=["Build and test"], kind="section"
            ),
            TitleCard(id="card_2", start=16.4, duration=3.6, lines=["Ready to ship."], kind="end"),
        ]
    )


def test_update_picks_a_card_by_number_role_or_text() -> None:
    edl = _three_cards()
    by_number, _ = update_title_card(edl, card=2, animation="type")
    by_role, _ = update_title_card(edl, card="end", ground="blur")
    by_text, _ = update_title_card(edl, card="cloud", text="Ship faster / every day")
    by_last, _ = update_title_card(edl, card=-1, align="left")
    assert [c.animation for c in by_number.cards] == ["words", "type", "words"]
    assert [c.ground for c in by_role.cards] == ["auto", "auto", "blur"]
    assert by_text.cards[0].lines == ["Ship faster", "every day"]
    assert [c.align for c in by_last.cards] == ["center", "center", "left"]


def test_update_all_changes_look_and_length_but_not_text() -> None:
    edl = _three_cards()
    dark, outcome = update_title_card(edl, all=True, ground="dark")
    assert [c.ground for c in dark.cards] == ["dark"] * 3
    assert outcome.summary == "Changed the background of 3 title cards."
    longer, _ = update_title_card(edl, all=True, longerBy=1.0)
    # The end card already runs to the end of the video.
    assert [c.duration for c in longer.cards] == [3.8, 3.6, 3.6]
    same, outcome = update_title_card(edl, all=True, text="Everywhere")
    assert same is edl and "one card at a time" in outcome.summary


def test_update_keeps_cards_apart() -> None:
    edl = _three_cards()
    held, outcome = update_title_card(edl, card=2, duration=10)
    assert held.cards[1].duration == 8.4
    assert "stops where the next card" in outcome.summary
    same, outcome = update_title_card(edl, card=2, time=1.0)
    assert same is edl and "already covers 0:01" in outcome.summary
    moved, _ = update_title_card(edl, card=1, time=12.0)
    assert [c.id for c in moved.cards] == ["card_1", "card_0", "card_2"]


def test_update_and_remove_say_when_there_is_nothing_to_pick() -> None:
    empty = _edl()
    for tool in (update_title_card, remove_title_card):
        arguments = {"ground": "dark"} if tool is update_title_card else {}
        same, outcome = tool(empty, card=1, **arguments)
        assert same is empty and outcome.summary == "There are no title cards."
    edl = _three_cards()
    for which, words in ((7, "no title card 7"), ("pricing", "No title card says"), (None, "Say which one")):
        same, outcome = remove_title_card(edl, card=which)
        assert same is edl and words in outcome.summary
    same, outcome = update_title_card(edl, card=1, ground="auto")
    assert same is edl and "already set that way" in outcome.summary


def test_remove_one_or_all() -> None:
    edl = _three_cards()
    one, outcome = remove_title_card(edl, card="end")
    assert [c.id for c in one.cards] == ["card_0", "card_1"]
    assert outcome.summary == "Removed the title card 'Ready to ship.'."
    none, outcome = remove_title_card(edl, all=True)
    assert none.cards == [] and outcome.summary == "Removed all 3 title cards."
    same, outcome = remove_title_card(none, all=True)
    assert same is none and outcome.changed is False


def test_card_tools_change_only_the_cards() -> None:
    edl = _three_cards()
    after, actions = execute_tool_calls(
        edl,
        [
            {"name": "update_title_card", "arguments": {"card": "intro", "accent": "blue"}},
            {"name": "remove_title_card", "arguments": {"card": 2}},
            {"name": "add_title_card", "arguments": {"text": "Mid", "kind": "section", "time": 5}},
        ],
    )
    assert [action.changed for action in actions] == [True, True, True]
    old, new = edl.model_dump(), after.model_dump()
    assert {key for key in new if new[key] != old[key]} == {"cards"}
