from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import get_args

import cv2
import numpy as np
import pytest

from app.models import (
    ClickEffect,
    CursorShape,
    CursorStyle,
    PointerEvent,
    PointerTrack,
    ProjectEDL,
    SourceMedia,
    VideoStyle,
    ZoomKeyframe,
)
from app.services.director_tools import (
    NO_POINTER_NOTE,
    TOOL_SCHEMAS,
    execute_tool_calls,
    set_cursor,
)
from app.services.ffmpeg_utils import resolve_ffmpeg
from app.services.pointer import (
    CLICK_EFFECT_IDS,
    CURSOR_LOOK,
    CURSOR_SHAPE_IDS,
    THIN_TOLERANCE,
    CursorRenderer,
    PointerRecorder,
    cursor_height,
    cursor_look,
    cursor_renderer,
    effect_geometry,
    has_pointer,
    idle_opacity,
    pointer_activity,
    pointer_position,
    press_scale,
    render_click_effect,
    render_cursor,
    thin_samples,
    view_point,
)
from app.services.renderer import _compute_inner_rect, render_project

_ENGINE_DIR = Path(__file__).resolve().parents[2] / "frontend" / "src" / "engine"
with (_ENGINE_DIR / "__tests__" / "pointer_vectors.json").open(encoding="utf-8") as handle:
    VECTORS = json.load(handle)

SAMPLES = [tuple(sample) for sample in VECTORS["samples"]]
CLICK_TIMES = [event["t"] for event in VECTORS["events"] if event["kind"] == "click"]
TOLERANCE = 1e-8


def _edl(pointer: PointerTrack | None = None, **style: object) -> ProjectEDL:
    return ProjectEDL(
        projectId="ptr",
        source=SourceMedia(
            filename="take.mp4",
            width=640,
            height=360,
            fps=30.0,
            duration=2.0,
            hasAudio=False,
            mediaUrl="/media/ptr/normalized.mp4",
        ),
        style=VideoStyle(**style),
        pointer=pointer,
        status="ready",
    )


def _track() -> PointerTrack:
    return PointerTrack(
        samples=[(0.0, 0.25, 0.25), (0.4, 0.25, 0.25), (1.0, 0.75, 0.5), (2.0, 0.75, 0.5)],
        events=[PointerEvent(t=1.3, kind="click", x=0.75, y=0.5)],
    )


# --- The shared table and its curves ------------------------------------------


def test_cursor_table_matches_the_preview() -> None:
    with (_ENGINE_DIR / "cursor-look.json").open(encoding="utf-8") as handle:
        assert CURSOR_LOOK == json.load(handle)
    assert CURSOR_SHAPE_IDS == get_args(CursorShape)
    assert CLICK_EFFECT_IDS == get_args(ClickEffect)
    assert CURSOR_LOOK["defaults"] == CursorStyle().model_dump()


def test_pointer_position_parity_with_frontend() -> None:
    for vector in VECTORS["positions"]:
        x, y = pointer_position(SAMPLES, vector["t"], vector["smoothing"])
        assert abs(x - vector["x"]) < TOLERANCE, vector
        assert abs(y - vector["y"]) < TOLERANCE, vector


def test_idle_fade_parity_with_frontend() -> None:
    runs = pointer_activity(SAMPLES, CLICK_TIMES)
    assert len(runs) == len(VECTORS["activity"])
    for (start, end), expected in zip(runs, VECTORS["activity"]):
        assert abs(start - expected[0]) < TOLERANCE
        assert abs(end - expected[1]) < TOLERANCE
    for vector in VECTORS["idleOpacity"]:
        value = idle_opacity(runs, SAMPLES[0][0], vector["t"])
        assert abs(value - vector["value"]) < TOLERANCE, vector


def test_press_and_click_effect_parity_with_frontend() -> None:
    for vector in VECTORS["pressScale"]:
        assert abs(press_scale(CLICK_TIMES, vector["t"]) - vector["value"]) < TOLERANCE, vector
    for vector in VECTORS["effects"]:
        geometry = effect_geometry(vector["effect"], vector["progress"])
        for key in ("radius", "width", "fill", "stroke", "guard", "guardFill"):
            assert abs(geometry[key] - vector[key]) < TOLERANCE, (vector, key)


def test_cursor_size_and_camera_parity_with_frontend() -> None:
    for vector in VECTORS["heights"]:
        value = cursor_height(vector["innerW"], vector["innerH"], vector["size"], vector["zoom"])
        assert abs(value - vector["value"]) < 1e-7, vector
    for vector in VECTORS["viewPoints"]:
        camera = vector["camera"]
        x, y = view_point(
            vector["x"], vector["y"], camera["centerX"], camera["centerY"], camera["scale"]
        )
        assert abs(x - vector["viewX"]) < TOLERANCE
        assert abs(y - vector["viewY"]) < TOLERANCE


def test_cursor_look_parity_with_frontend() -> None:
    for vector in VECTORS["looks"]:
        look = cursor_look(VideoStyle(cursor=CursorStyle(**vector["cursor"])))
        assert {
            "visible": look.visible,
            "shape": look.shape,
            "size": look.size,
            "color": look.color,
            "outline": look.outline,
            "clickEffect": look.click_effect,
            "clickColor": look.click_color,
            "clickGuard": look.click_guard,
            "smoothing": look.smoothing,
            "hideWhenIdle": look.hide_when_idle,
        } == vector["expected"]


def test_cursor_grows_with_the_zoom_more_slowly_than_the_footage() -> None:
    at_rest = cursor_height(1824, 1026, 1.0, 1.0)
    assert 40 < at_rest < 60
    assert abs(cursor_height(1824, 1026, 1.0, 2.0) / at_rest - 2**0.5) < 1e-9
    assert at_rest < cursor_height(1824, 1026, 1.0, 3.0) < 3 * at_rest
    assert cursor_height(1824, 1026, 3.0, 1.0) == 3 * at_rest


def test_click_color_follows_the_style_accent_when_there_is_one() -> None:
    class Themed:
        cursor = CursorStyle()
        accentColor = "#22d3ee"

    assert cursor_look(Themed()).click_color == "#22d3ee"
    assert cursor_look(VideoStyle()).click_color == CURSOR_LOOK["clickColor"]
    Themed.cursor = CursorStyle(clickColor="#ff0000")
    assert cursor_look(Themed()).click_color == "#ff0000"


# --- The EDL --------------------------------------------------------------------


def test_project_saved_before_the_cursor_existed_still_loads() -> None:
    saved = _edl().model_dump(mode="json")
    del saved["pointer"]
    del saved["style"]["cursor"]
    edl = ProjectEDL.model_validate(saved)
    assert edl.pointer is None
    assert edl.style.cursor == CursorStyle()
    assert has_pointer(edl) is False
    assert cursor_renderer(edl, 1824, 1026) is None


def test_cursor_style_falls_back_on_values_it_does_not_know() -> None:
    cursor = CursorStyle.model_validate(
        {
            "shape": "star",
            "size": 40,
            "color": "red",
            "clickEffect": "boom",
            "clickColor": "#FB923C",
            "smoothing": "lots",
        }
    )
    assert cursor == CursorStyle(size=3.0, clickColor="#fb923c")


def test_pointer_track_keeps_usable_samples_in_time_order() -> None:
    track = PointerTrack.model_validate(
        {
            "samples": [[2.0, 0.5, 0.5], [1.0, 1.4, -0.2], [0.5, 0.1], "bad", [3.0, 0.2, None]],
            "events": [
                {"t": 2.0, "kind": "key", "x": 0.5, "y": 0.5},
                {"t": 1.0, "kind": "click", "x": 0.5, "y": 0.5},
            ],
        }
    )
    assert track.samples == [(1.0, 1.0, 0.0), (2.0, 0.5, 0.5)]
    assert [event.kind for event in track.events] == ["click", "key"]
    held = track.within(1.5)
    assert [sample[0] for sample in held.samples] == [1.0, 1.5]
    assert [event.t for event in held.events] == [1.0, 1.5]
    assert json.loads(track.model_dump_json())["samples"][0] == [1.0, 1.0, 0.0]


# --- Capture --------------------------------------------------------------------


def _smoothstep_move(clock: list[float], recorder: PointerRecorder, start, end, steps=24) -> None:
    recorder.hold()
    for step in range(1, steps + 1):
        u = step / steps
        eased = u * u * (3 - 2 * u)
        clock[0] += 0.028
        recorder.move(
            start[0] + (end[0] - start[0]) * eased, start[1] + (end[1] - start[1]) * eased
        )


def test_recorder_notes_the_path_and_events_on_the_take_clock() -> None:
    clock = [0.0]
    recorder = PointerRecorder(lambda: clock[0], 1280, 720)
    recorder.move(640, 346)
    clock[0] = 1.5
    _smoothstep_move(clock, recorder, (640, 346), (143, 237))
    clock[0] += 0.3
    recorder.event("click")
    for _ in "Acme":
        clock[0] += 0.055
        recorder.event("key")
    clock[0] += 4.0
    recorder.event("scroll")
    _smoothstep_move(clock, recorder, (143, 237), (2000, -50))
    recorder.hold()

    track = recorder.track()
    assert track is not None
    times = [sample[0] for sample in track.samples]
    assert times == sorted(times)
    assert all(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 for _, x, y in track.samples)
    assert track.samples[0] == (0.0, 0.5, 0.4806)
    assert track.samples[-1][1:] == (1.0, 0.0)
    assert [event.kind for event in track.events] == ["click", "key", "key", "key", "key", "scroll"]
    assert [event.t for event in track.events] == sorted(event.t for event in track.events)
    click = track.events[0]
    assert (click.x, click.y) == (round(143 / 1280, 4), round(237 / 720, 4))
    # The pointer rests on the target from the end of the move to the next one.
    resting = [sample for sample in track.samples if sample[1:] == (click.x, click.y)]
    assert len(resting) == 2 and resting[0][0] < click.t < resting[1][0]

    # A step that failed takes its click and keys back out.
    recorder.forget_events(click.t + 0.01)
    assert [event.kind for event in recorder.track().events] == ["click"]

    short = recorder.track(duration=3.0)
    assert short is not None
    assert max(sample[0] for sample in short.samples) == 3.0
    assert [event.t for event in short.events] == [click.t]
    assert PointerRecorder(lambda: 0.0, 1280, 720).track() is None


def test_thinned_path_stays_within_tolerance_and_small() -> None:
    clock = [0.0]
    recorder = PointerRecorder(lambda: clock[0], 1280, 720)
    here = (640.0, 346.0)
    recorder.move(*here)
    spots = [(143, 237), (900, 500), (312, 610), (1100, 120), (640, 360), (700, 380)]
    for index in range(12):
        clock[0] += 4.4
        there = spots[index % len(spots)]
        _smoothstep_move(clock, recorder, here, there)
        here = there
    raw = [(round(t, 3), round(x, 4), round(y, 4)) for t, x, y in recorder._samples]
    track = recorder.track()
    assert track is not None
    # A minute with twelve moves: 300 recorded positions, a few kilobytes saved.
    assert 60 < clock[0] < 62 and len(raw) == 301
    assert len(track.samples) < len(raw) * 0.75
    assert len(track.model_dump_json()) < 6000
    for t, x, y in raw:
        thin_x, thin_y = pointer_position(track.samples, t, 0.0)
        assert abs(thin_x - x) <= THIN_TOLERANCE + 1e-9
        assert abs(thin_y - y) <= THIN_TOLERANCE + 1e-9


def test_thinning_keeps_both_ends_of_a_rest() -> None:
    rest = [(0.0, 0.2, 0.2), (1.0, 0.2, 0.2), (2.0, 0.2, 0.2), (3.0, 0.2, 0.2)]
    creep = [(3.05, 0.2003, 0.2), (3.1, 0.2006, 0.2), (3.15, 0.2009, 0.2)]
    thinned = thin_samples(rest + creep)
    assert thinned[:2] == [(0.0, 0.2, 0.2), (3.0, 0.2, 0.2)]
    assert thinned[-1] == creep[-1]
    assert thin_samples(rest[:2]) == rest[:2]


# --- Drawing --------------------------------------------------------------------


def _pixel(image, at: tuple[float, float]) -> tuple[int, ...]:
    return image.getpixel((int(round(at[0])), int(round(at[1]))))


@pytest.mark.parametrize("shape", CURSOR_SHAPE_IDS)
def test_each_shape_is_drawn_with_an_outline_and_a_shadow(shape: str) -> None:
    look = cursor_look(VideoStyle(cursor=CursorStyle(shape=shape, color="#ff0000")))
    height = 60.0
    image, (hot_x, hot_y) = render_cursor(look, height)
    assert image.mode == "RGBA"
    inside = {
        "arrow": (0.1, 0.4),
        "hand": (0.0, 0.3),
        "dot": (0.0, 0.0),
        "ring": (0.34, 0.0),
    }[shape]
    assert _pixel(image, (hot_x + inside[0] * height, hot_y + inside[1] * height)) == (
        255,
        0,
        0,
        255,
    )
    pixels = np.asarray(image)
    opaque = pixels[pixels[..., 3] == 255][:, :3]
    # Red is a dark fill, so the outline is the light one.
    assert (opaque == (255, 255, 255)).all(axis=1).any()
    # Black and partly see-through: the soft shadow under the shape.
    shadow = (pixels[..., 3] > 20) & (pixels[..., 3] < 110) & (pixels[..., :3].max(axis=2) < 40)
    assert shadow.sum() > 50
    assert pixels[0, 0, 3] == 0


def test_click_effect_spreads_and_fades() -> None:
    look = cursor_look(VideoStyle(cursor=CursorStyle(clickColor="#00ff00")))
    early = render_click_effect(look, 60.0, 0.1)
    late = render_click_effect(look, 60.0, 0.9)
    assert early is not None and late is not None
    assert late[0].size[0] > early[0].size[0]
    assert np.asarray(late[0])[..., 3].max() < np.asarray(early[0])[..., 3].max()
    green = np.asarray(early[0])[int(early[1][1]), int(early[1][0])]
    assert green[1] > 150 and green[0] < 120
    hollow = cursor_look(VideoStyle(cursor=CursorStyle(clickEffect="ring")))
    ring = render_click_effect(hollow, 60.0, 0.5)
    assert ring is not None
    assert np.asarray(ring[0])[int(ring[1][1]), int(ring[1][0]), 3] == 0
    off = cursor_look(VideoStyle(cursor=CursorStyle(clickEffect="none")))
    assert render_click_effect(off, 60.0, 0.5) is None


def _red_dot(**cursor: object) -> VideoStyle:
    return VideoStyle(
        cursor=CursorStyle(shape="dot", color="#ff0000", smoothing=0.0, **cursor)
    )


def test_cursor_is_drawn_on_the_pointer_under_a_zoom() -> None:
    track = _track()
    renderer = CursorRenderer(track, cursor_look(_red_dot()), 1000, 500)

    wide = np.full((500, 1000, 3), 40, np.uint8)
    renderer.apply(wide, 1.6, (0.5, 0.5, 1.0))
    assert tuple(wide[250, 750]) == (0, 0, 255)
    assert tuple(wide[125, 250]) == (40, 40, 40)

    # At 2x on the right half, the same source point sits at the middle of the view.
    close = np.full((500, 1000, 3), 40, np.uint8)
    renderer.apply(close, 1.6, (0.75, 0.5, 2.0))
    assert tuple(close[250, 500]) == (0, 0, 255)
    assert tuple(close[250, 750]) == (40, 40, 40)

    # The dot is larger under the zoom, by less than the footage grew.
    def width(frame: np.ndarray) -> int:
        return int((frame[250] == (0, 0, 255)).all(axis=1).sum())

    assert width(wide) < width(close) < 2 * width(wide)


def test_cursor_follows_source_time_and_not_playback_order() -> None:
    renderer = CursorRenderer(_track(), cursor_look(_red_dot()), 1000, 500)

    def at(t: float) -> np.ndarray:
        frame = np.zeros((500, 1000, 3), np.uint8)
        renderer.apply(frame, t, (0.5, 0.5, 1.0))
        return frame

    first = at(0.7)
    at(1.9)
    at(0.1)
    assert np.array_equal(at(0.7), first)
    # Halfway through the move the dot is halfway along it.
    assert tuple(first[int(round(0.375 * 500)), 500]) == (0, 0, 255)


def test_click_shows_a_press_and_an_effect_at_the_click_point() -> None:
    look = cursor_look(_red_dot(clickEffect="ring", clickColor="#00ff00"))
    renderer = CursorRenderer(_track(), look, 1000, 500)

    def frame_at(t: float) -> np.ndarray:
        frame = np.zeros((500, 1000, 3), np.uint8)
        renderer.apply(frame, t, (0.5, 0.5, 1.0))
        return frame

    def dot_width(frame: np.ndarray) -> int:
        return int((frame[250] == (0, 0, 255)).all(axis=1).sum())

    def green(frame: np.ndarray) -> int:
        return int(((frame[..., 1] > 120) & (frame[..., 2] < 90)).sum())

    before, pressed, during, after = frame_at(1.0), frame_at(1.3), frame_at(1.45), frame_at(1.8)
    assert dot_width(pressed) < dot_width(before) == dot_width(after)
    assert green(before) == 0 and green(after) == 0
    assert green(during) > 200
    # The ring is centred on the click point.
    rows, cols = np.nonzero((during[..., 1] > 120) & (during[..., 2] < 90))
    assert abs(cols.mean() - 750) < 2 and abs(rows.mean() - 250) < 2


def test_idle_cursor_fades_out_and_hidden_cursor_draws_nothing() -> None:
    track = PointerTrack(samples=[(0.0, 0.5, 0.5), (1.0, 0.6, 0.5), (9.0, 0.6, 0.5)])
    idle = CursorRenderer(track, cursor_look(_red_dot(hideWhenIdle=True)), 1000, 500)
    shown = np.zeros((500, 1000, 3), np.uint8)
    idle.apply(shown, 2.0, (0.5, 0.5, 1.0))
    gone = np.zeros((500, 1000, 3), np.uint8)
    idle.apply(gone, 5.0, (0.5, 0.5, 1.0))
    assert shown.any() and not gone.any()

    edl = _edl(track, cursor=CursorStyle(visible=False))
    assert cursor_renderer(edl, 1000, 500) is None
    assert cursor_renderer(_edl(PointerTrack()), 1000, 500) is None
    assert cursor_renderer(_edl(track), 1000, 500) is not None


def _write_gray_video(path: Path) -> None:
    subprocess.run(
        [
            resolve_ffmpeg(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x404040:s=640x360:r=30:d=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def _frames(path: Path) -> list[np.ndarray]:
    capture = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(frame)
    capture.release()
    return frames


def test_export_draws_the_cursor_and_leaves_other_projects_untouched(tmp_path: Path) -> None:
    _write_gray_video(tmp_path / "normalized.mp4")
    zoom = ZoomKeyframe(
        id="z", start=1.2, end=2.0, targetX=0.75, targetY=0.5, scale=2.0, easeIn=0.05
    )

    def export(name: str, edl: ProjectEDL) -> list[np.ndarray]:
        edl.zoomKeyframes = [zoom]
        render_project(tmp_path, edl, tmp_path / name, preset="social-720p")
        return _frames(tmp_path / name)

    plain = export("plain.mp4", _edl())
    hidden = export("hidden.mp4", _edl(_track(), cursor=CursorStyle(visible=False)))
    empty = export("empty.mp4", _edl(PointerTrack()))
    drawn = export("drawn.mp4", _edl(_track(), cursor=_red_dot().cursor))

    assert len(plain) == len(hidden) == len(empty) == len(drawn) == 60
    for index in range(len(plain)):
        assert np.array_equal(plain[index], hidden[index])
        assert np.array_equal(plain[index], empty[index])

    inner_w, inner_h, left, top = _compute_inner_rect(1280, 720, 32, 640, 360)

    def is_red(frame: np.ndarray, x: float, y: float) -> bool:
        blue, green, red = (int(v) for v in frame[int(round(y)), int(round(x))])
        return red > 180 and green < 70 and blue < 70

    # At rest on its first point, before the camera moves.
    assert is_red(drawn[6], left + 0.25 * inner_w, top + 0.25 * inner_h)
    assert not is_red(plain[6], left + 0.25 * inner_w, top + 0.25 * inner_h)
    # Zoomed 2x on the right half: the pointer at (0.75, 0.5) is mid-frame.
    assert is_red(drawn[48], left + 0.5 * inner_w, top + 0.5 * inner_h)
    assert not is_red(drawn[48], left + 0.75 * inner_w, top + 0.5 * inner_h)


# --- Edit with Text -------------------------------------------------------------


def test_set_cursor_changes_only_the_cursor_and_clamps() -> None:
    edl = _edl(_track())
    styled, action = set_cursor(
        edl,
        shape="hand",
        size=150,
        color="orange",
        clickEffect="ring",
        clickColor="#0F0",
        smoothing=80,
        hideWhenIdle=True,
    )
    assert styled.style.cursor == CursorStyle(
        shape="hand",
        size=1.5,
        color="#ffa500",
        clickEffect="ring",
        clickColor="#00ff00",
        smoothing=0.8,
        hideWhenIdle=True,
    )
    assert action.summary == (
        "Cursor hand shape, size 150%, color #ffa500, ring on each click, "
        "click color #00ff00, smoothing 80%, hidden while idle."
    )
    before, after = edl.model_dump(), styled.model_dump()
    before["style"].pop("cursor")
    after["style"].pop("cursor")
    assert before == after

    assert set_cursor(edl, size=9)[0].style.cursor.size == 3.0
    assert set_cursor(edl, size=0.1)[0].style.cursor.size == 0.5
    hidden, action = set_cursor(styled, visible=False)
    assert hidden.style.cursor.visible is False and action.summary == "Cursor hidden."

    reset, action = set_cursor(hidden, reset=True)
    assert reset.style.cursor == CursorStyle(visible=False)
    cleared, _ = set_cursor(styled, color="default", clickColor="default")
    assert (cleared.style.cursor.color, cleared.style.cursor.clickColor) == (None, None)


def test_set_cursor_reports_nothing_to_change_and_bad_values() -> None:
    edl = _edl(_track())
    same, action = set_cursor(edl, shape="arrow", visible=True)
    assert same is edl and action.changed is False
    assert action.summary == "The cursor was already set this way (shown, arrow shape)."
    same, action = set_cursor(edl)
    assert same is edl and action.changed is False

    after, actions = execute_tool_calls(
        edl, [{"name": "set_cursor", "arguments": {"shape": "star"}}]
    )
    assert after is edl
    assert actions[0].changed is False and "Unsupported cursor shape" in actions[0].summary


def test_set_cursor_says_so_when_the_project_has_no_pointer() -> None:
    without, action = set_cursor(_edl(), size=2)
    assert without.style.cursor.size == 2.0 and action.changed is True
    assert action.summary == f"Cursor size 200%. {NO_POINTER_NOTE}"
    assert "walkthroughs that recorded a pointer" in NO_POINTER_NOTE
    _, action = set_cursor(_edl(_track()), size=2)
    assert action.summary == "Cursor size 200%."


def test_cursor_schema_is_plain_enough_to_pick_from() -> None:
    by_name = {schema["function"]["name"]: schema["function"] for schema in TOOL_SCHEMAS}
    tool = by_name["set_cursor"]
    properties = tool["parameters"]["properties"]
    assert tool["parameters"]["required"] == []
    assert set(properties) == {
        "visible",
        "shape",
        "size",
        "color",
        "clickEffect",
        "clickColor",
        "smoothing",
        "hideWhenIdle",
        "reset",
    }
    assert properties["shape"]["enum"] == list(CURSOR_SHAPE_IDS)
    assert properties["clickEffect"]["enum"] == list(CLICK_EFFECT_IDS)
    for shape in CURSOR_SHAPE_IDS:
        assert f"{shape}:" in properties["shape"]["description"]
    assert "0.5-3" in properties["size"]["description"]
    assert "pointer" in tool["description"]
    for name, spec in properties.items():
        assert len(spec["description"]) >= 20, name
