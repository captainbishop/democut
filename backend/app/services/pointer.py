"""The recorded pointer: its path, its timing curves and how the cursor is drawn.

``CURSOR_LOOK`` mirrors ``frontend/src/engine/cursor-look.json`` exactly (a
parity test keeps them in sync), so the export draws the cursor the preview
shows. Lengths in the table are multiples of the cursor height. Every value
here is a function of source time, so cuts and sped-up pauses cannot move
the cursor off the footage.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from typing import Any, Callable, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from ..models import CursorStyle, PointerEvent, PointerTrack, ProjectEDL
from .caption_styles import hex_to_rgb, relative_luminance

Sample = tuple[float, float, float]

CURSOR_LOOK: dict[str, Any] = {
    "baseHeight": 48,
    "referenceSide": 1000,
    "sizeMin": 0.5,
    "sizeMax": 3,
    "zoomGrowth": 0.5,
    "defaults": {
        "visible": True,
        "shape": "arrow",
        "size": 1,
        "color": None,
        "clickEffect": "ripple",
        "clickColor": None,
        "smoothing": 0.5,
        "hideWhenIdle": False,
    },
    "clickColor": "#ffffff",
    "outline": {"dark": "#0b0b0f", "light": "#ffffff", "width": 0.05},
    "shadow": {"offsetY": 0.05, "blur": 0.045, "opacity": 0.4},
    "smoothing": {"windowSec": 0.3, "taps": 9},
    "idle": {"delaySec": 2, "fadeOutSec": 0.35, "fadeInSec": 0.18, "moveEpsilon": 0.0002},
    "press": {"leadSec": 0.07, "releaseSec": 0.2, "depth": 0.2},
    "click": {"durationSec": 0.45, "guardOpacity": 0.45, "guardWidth": 0.03, "guardFill": 0.12},
    "effects": {
        "ripple": {"startRadius": 0.2, "endRadius": 1.15, "fill": 0.3, "stroke": 0.8, "startWidth": 0.045, "endWidth": 0.02},
        "ring": {"startRadius": 0.3, "endRadius": 1.2, "fill": 0, "stroke": 0.95, "startWidth": 0.11, "endWidth": 0.035},
    },
    "box": {"left": -0.8, "top": -0.6, "width": 1.8, "height": 2.1},
    "shapes": [
        {
            "id": "arrow",
            "label": "Arrow",
            "color": "#0b0b0f",
            "parts": [
                {"type": "poly", "points": [[0, 0], [0, 0.74], [0.17, 0.585], [0.305, 0.9], [0.415, 0.855], [0.285, 0.545], [0.535, 0.545]]},
            ],
        },
        {
            "id": "hand",
            "label": "Hand",
            "color": "#ffffff",
            "parts": [
                {"type": "line", "x1": -0.25, "y1": 0.52, "x2": -0.06, "y2": 0.74, "width": 0.17},
                {"type": "rect", "x": -0.085, "y": 0.46, "w": 0.7, "h": 0.5, "r": 0.17},
                {"type": "line", "x1": 0, "y1": 0.085, "x2": 0, "y2": 0.6, "width": 0.17},
                {"type": "line", "x1": 0.195, "y1": 0.4, "x2": 0.195, "y2": 0.6, "width": 0.17},
                {"type": "line", "x1": 0.385, "y1": 0.43, "x2": 0.385, "y2": 0.6, "width": 0.16},
                {"type": "line", "x1": 0.54, "y1": 0.48, "x2": 0.54, "y2": 0.62, "width": 0.15},
            ],
        },
        {
            "id": "dot",
            "label": "Dot",
            "color": "#ffffff",
            "parts": [{"type": "disc", "cx": 0, "cy": 0, "r": 0.27}],
        },
        {
            "id": "ring",
            "label": "Ring",
            "color": "#ffffff",
            "parts": [{"type": "ring", "cx": 0, "cy": 0, "r": 0.34, "width": 0.11}],
        },
    ],
}

CURSOR_SHAPE_IDS: tuple[str, ...] = tuple(shape["id"] for shape in CURSOR_LOOK["shapes"])
CLICK_EFFECT_IDS: tuple[str, ...] = (*CURSOR_LOOK["effects"], "none")
_SHAPES_BY_ID = {shape["id"]: shape for shape in CURSOR_LOOK["shapes"]}

# A fill brighter than this gets the dark outline, a darker one the light outline.
_LIGHT_FILL = 0.35
# Samples within this share of the frame of a straight run are dropped.
THIN_TOLERANCE = 0.0012
# How long before a click the cursor counts as active, so it has faded in by then.
_CLICK_LEAD_SEC = 0.3


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


# --- Path and timing curves, shared with the preview ---------------------------


def _linear_at(times: Sequence[float], samples: Sequence[Sample], t: float) -> tuple[float, float]:
    if t <= times[0]:
        return samples[0][1], samples[0][2]
    if t >= times[-1]:
        return samples[-1][1], samples[-1][2]
    index = bisect_right(times, t)
    t0, x0, y0 = samples[index - 1]
    t1, x1, y1 = samples[index]
    span = t1 - t0
    u = (t - t0) / span if span > 0 else 0.0
    return x0 + (x1 - x0) * u, y0 + (y1 - y0) * u


def pointer_position(
    samples: Sequence[Sample],
    t: float,
    smoothing: float,
    times: Sequence[float] | None = None,
) -> tuple[float, float]:
    """Where the pointer is at source time ``t``, as a share of the source frame.

    With smoothing the position is a weighted average of the recorded path
    around ``t``, which rounds corners and softens starts and stops.
    """
    if not samples:
        return 0.5, 0.5
    if times is None:
        times = [sample[0] for sample in samples]
    spec = CURSOR_LOOK["smoothing"]
    half = _clamp(smoothing, 0.0, 1.0) * spec["windowSec"] / 2
    if half <= 0:
        return _linear_at(times, samples, t)
    taps = int(spec["taps"])
    sum_x = sum_y = total = 0.0
    for k in range(taps):
        u = (k + 0.5) / taps * 2 - 1
        weight = 1 - abs(u)
        x, y = _linear_at(times, samples, t + u * half)
        sum_x += x * weight
        sum_y += y * weight
        total += weight
    return sum_x / total, sum_y / total


def pointer_activity(
    samples: Sequence[Sample], click_times: Sequence[float]
) -> list[tuple[float, float]]:
    """The stretches of source time in which the pointer moves or clicks."""
    eps = CURSOR_LOOK["idle"]["moveEpsilon"]
    runs: list[tuple[float, float]] = []
    for before, after in zip(samples, samples[1:]):
        if abs(after[1] - before[1]) > eps or abs(after[2] - before[2]) > eps:
            runs.append((before[0], after[0]))
    runs.extend((max(0.0, t - _CLICK_LEAD_SEC), t) for t in click_times)
    runs.sort()
    merged: list[tuple[float, float]] = []
    for start, end in runs:
        if merged and start <= merged[-1][1] + 1e-9:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def idle_opacity(runs: Sequence[tuple[float, float]], origin: float, t: float) -> float:
    """Opacity of a cursor that hides when idle.

    It fades out after a rest and comes back as the next move starts.
    """
    spec = CURSOR_LOOK["idle"]
    delay, fade_out, fade_in = spec["delaySec"], spec["fadeOutSec"], spec["fadeInSec"]

    def rested(idle: float) -> float:
        return 1 - _clamp((idle - delay) / fade_out, 0.0, 1.0)

    index = bisect_right([run[0] for run in runs], t) - 1
    if index < 0:
        return rested(t - origin)
    start, end = runs[index]
    previous_end = runs[index - 1][1] if index > 0 else origin
    before = rested(start - previous_end)
    fade = before + (1 - before) * _clamp((t - start) / fade_in, 0.0, 1.0)
    return min(fade, rested(max(0.0, t - end)))


def press_scale(click_times: Sequence[float], t: float) -> float:
    """Scale of the cursor around a click: it dips just before and springs back after."""
    spec = CURSOR_LOOK["press"]
    lead, release = spec["leadSec"], spec["releaseSec"]
    dip = 0.0
    for click in click_times:
        dt = t - click
        if dt < -lead or dt > release:
            continue
        if dt <= 0:
            q = (dt + lead) / lead
            amount = 1 - (1 - q) * (1 - q)
        else:
            q = dt / release
            amount = 1 - q * q * (3 - 2 * q)
        dip = max(dip, amount)
    return 1 - spec["depth"] * dip


def effect_geometry(effect: str, progress: float) -> dict[str, float]:
    """Radius, stroke width and opacities of a click effect, ``progress`` running 0 to 1."""
    spec = CURSOR_LOOK["effects"][effect]
    p = _clamp(progress, 0.0, 1.0)
    eased = 1 - (1 - p) * (1 - p) * (1 - p)
    fade = 1 - p * p
    click = CURSOR_LOOK["click"]
    return {
        "radius": spec["startRadius"] + (spec["endRadius"] - spec["startRadius"]) * eased,
        "width": spec["startWidth"] + (spec["endWidth"] - spec["startWidth"]) * p,
        "fill": spec["fill"] * fade,
        "stroke": spec["stroke"] * fade,
        # The guard is the contrasting edge and tint that keep the effect
        # visible on footage of its own color.
        "guard": click["guardOpacity"] * fade,
        "guardFill": (click["guardFill"] if spec["fill"] > 0 else 0) * fade,
    }


def cursor_height(inner_w: float, inner_h: float, size: float, zoom: float) -> float:
    """Cursor height in pixels for a recording drawn ``inner_w`` by ``inner_h``.

    The cursor grows with the camera zoom, but more slowly than the footage,
    so it stays attached to the scene without covering its target at 3x.
    """
    unit = min(inner_w, inner_h) / CURSOR_LOOK["referenceSide"]
    scaled = _clamp(size, CURSOR_LOOK["sizeMin"], CURSOR_LOOK["sizeMax"])
    return CURSOR_LOOK["baseHeight"] * unit * scaled * max(1.0, zoom) ** CURSOR_LOOK["zoomGrowth"]


def view_point(
    x: float, y: float, center_x: float, center_y: float, zoom: float
) -> tuple[float, float]:
    """A source point as a share of the visible frame under the camera."""
    return (x - center_x) * zoom + 0.5, (y - center_y) * zoom + 0.5


# --- Style ---------------------------------------------------------------------


@dataclass(frozen=True)
class CursorLook:
    """A cursor style with every default filled in."""

    visible: bool
    shape: str
    size: float
    color: str
    outline: str
    click_effect: str
    click_color: str
    click_guard: str
    smoothing: float
    hide_when_idle: bool


def _contrast(color: str) -> str:
    outline = CURSOR_LOOK["outline"]
    return outline["dark"] if relative_luminance(color) > _LIGHT_FILL else outline["light"]


def cursor_look(style: Any) -> CursorLook:
    """Resolve ``style.cursor`` against the table. ``style`` is the project's video style."""
    cursor: CursorStyle = getattr(style, "cursor", None) or CursorStyle()
    shape = cursor.shape if cursor.shape in _SHAPES_BY_ID else "arrow"
    color = cursor.color or _SHAPES_BY_ID[shape]["color"]
    click_color = (
        cursor.clickColor or getattr(style, "accentColor", None) or CURSOR_LOOK["clickColor"]
    )
    return CursorLook(
        visible=cursor.visible,
        shape=shape,
        size=cursor.size,
        color=color,
        outline=_contrast(color),
        click_effect=cursor.clickEffect,
        click_color=click_color,
        click_guard=_contrast(click_color),
        smoothing=cursor.smoothing,
        hide_when_idle=cursor.hideWhenIdle,
    )


def has_pointer(edl: ProjectEDL) -> bool:
    return edl.pointer is not None and len(edl.pointer.samples) > 0


# --- Capture -------------------------------------------------------------------


def thin_samples(samples: Sequence[Sample], tolerance: float = THIN_TOLERANCE) -> list[Sample]:
    """Drop samples that a straight line between their neighbours already describes.

    The first and last sample of a rest are always kept, so a pointer at rest
    stays exactly still.
    """
    count = len(samples)
    if count <= 2:
        return list(samples)

    def rests(index: int) -> bool:
        a, b = samples[index], samples[index + 1]
        return a[1] == b[1] and a[2] == b[2]

    kept = [samples[0]]
    anchor = 0
    for index in range(2, count):
        split = rests(index - 2) != rests(index - 1)
        if not split:
            t0, x0, y0 = samples[anchor]
            t1, x1, y1 = samples[index]
            span = t1 - t0
            for middle in samples[anchor + 1 : index]:
                u = (middle[0] - t0) / span if span > 0 else 0.0
                if (
                    abs(x0 + (x1 - x0) * u - middle[1]) > tolerance
                    or abs(y0 + (y1 - y0) * u - middle[2]) > tolerance
                ):
                    split = True
                    break
        if split:
            anchor = index - 1
            kept.append(samples[anchor])
    kept.append(samples[-1])
    return kept


class PointerRecorder:
    """Collects the pointer path and events of a take on the take's own clock."""

    def __init__(self, clock: Callable[[], float], width: float, height: float) -> None:
        self._clock = clock
        self._width = float(width)
        self._height = float(height)
        self._samples: list[Sample] = []
        self._events: list[PointerEvent] = []
        self._at = (0.5, 0.5)

    def move(self, x: float, y: float) -> None:
        """Note that the pointer is at page pixel ``(x, y)`` now."""
        self._at = (_clamp(x / self._width, 0.0, 1.0), _clamp(y / self._height, 0.0, 1.0))
        self._samples.append((self._clock(), *self._at))

    def hold(self) -> None:
        """Note that the pointer is still where it was.

        Called as a move starts, so the rest before it ends at this moment
        and the pointer does not creep towards the first step of the move.
        """
        self._samples.append((self._clock(), *self._at))

    def event(self, kind: str) -> None:
        self._events.append(
            PointerEvent(t=self._clock(), kind=kind, x=self._at[0], y=self._at[1])
        )

    def forget_events(self, since: float) -> None:
        """Drop the events noted from ``since`` on, for a step that did not go through."""
        self._events = [event for event in self._events if event.t < since]

    def track(self, duration: float | None = None) -> PointerTrack | None:
        """The thinned track, with every time kept inside a video ``duration`` seconds long."""
        if not self._samples:
            return None
        last = duration if duration is not None else float("inf")

        def at(t: float) -> float:
            return round(_clamp(t, 0.0, last), 3)

        samples: list[Sample] = []
        for t, x, y in sorted(self._samples, key=lambda sample: sample[0]):
            sample = (at(t), round(x, 4), round(y, 4))
            if not samples or sample != samples[-1]:
                samples.append(sample)
        events = [
            event.model_copy(
                update={"t": at(event.t), "x": round(event.x, 4), "y": round(event.y, 4)}
            )
            for event in self._events
        ]
        return PointerTrack(samples=thin_samples(samples), events=events)


# --- Drawing -------------------------------------------------------------------

_SUPERSAMPLE = 4
_MAX_SPRITES = 256


def _rgba(color: str, opacity: float = 1.0) -> tuple[int, int, int, int]:
    return (*hex_to_rgb(color), int(round(255 * _clamp(opacity, 0.0, 1.0))))


def _draw_parts(
    draw: ImageDraw.ImageDraw,
    parts: list[dict[str, Any]],
    scale: float,
    origin: tuple[float, float],
    grow: float,
    fill: tuple[int, int, int, int],
) -> None:
    """Draw a shape's parts, each one widened by ``grow`` pixels on every side."""

    def px(x: float, y: float) -> tuple[float, float]:
        return origin[0] + x * scale, origin[1] + y * scale

    def dot(center: tuple[float, float], radius: float) -> None:
        draw.ellipse(
            [center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius],
            fill=fill,
        )

    for part in parts:
        kind = part["type"]
        if kind == "poly":
            points = [px(x, y) for x, y in part["points"]]
            draw.polygon(points, fill=fill)
            if grow > 0:
                draw.line([*points, points[0]], fill=fill, width=max(1, round(2 * grow)))
                for point in points:
                    dot(point, grow)
        elif kind == "line":
            start, end = px(part["x1"], part["y1"]), px(part["x2"], part["y2"])
            radius = part["width"] * scale / 2 + grow
            draw.line([start, end], fill=fill, width=max(1, round(2 * radius)))
            dot(start, radius)
            dot(end, radius)
        elif kind == "rect":
            x0, y0 = px(part["x"], part["y"])
            x1, y1 = px(part["x"] + part["w"], part["y"] + part["h"])
            draw.rounded_rectangle(
                [x0 - grow, y0 - grow, x1 + grow, y1 + grow],
                radius=part["r"] * scale + grow,
                fill=fill,
            )
        elif kind == "disc":
            dot(px(part["cx"], part["cy"]), part["r"] * scale + grow)
        elif kind == "ring":
            center = px(part["cx"], part["cy"])
            outer = (part["r"] + part["width"] / 2) * scale + grow
            draw.ellipse(
                [center[0] - outer, center[1] - outer, center[0] + outer, center[1] + outer],
                outline=fill,
                width=max(1, round(part["width"] * scale + 2 * grow)),
            )


def render_cursor(look: CursorLook, height: float) -> tuple[Image.Image, tuple[float, float]]:
    """Draw the cursor ``height`` pixels tall. Returns the image and its hotspot inside it."""
    box = CURSOR_LOOK["box"]
    width_px = max(2, int(np.ceil(box["width"] * height)))
    height_px = max(2, int(np.ceil(box["height"] * height)))
    scale = height * _SUPERSAMPLE
    origin = (-box["left"] * scale, -box["top"] * scale)
    size = (width_px * _SUPERSAMPLE, height_px * _SUPERSAMPLE)
    parts = _SHAPES_BY_ID[look.shape]["parts"]

    body = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(body)
    outline = CURSOR_LOOK["outline"]["width"] * scale
    _draw_parts(draw, parts, scale, origin, outline, _rgba(look.outline))
    _draw_parts(draw, parts, scale, origin, 0.0, _rgba(look.color))

    shadow_spec = CURSOR_LOOK["shadow"]
    alpha = body.getchannel("A")
    shadow_alpha = Image.new("L", size, 0)
    shadow_alpha.paste(alpha, (0, int(round(shadow_spec["offsetY"] * scale))))
    shadow_alpha = shadow_alpha.filter(ImageFilter.GaussianBlur(shadow_spec["blur"] * scale))
    shadow_alpha = shadow_alpha.point(lambda value: int(value * shadow_spec["opacity"]))
    sprite = Image.new("RGBA", size, (0, 0, 0, 0))
    sprite.putalpha(shadow_alpha)
    sprite.alpha_composite(body)
    return sprite.reduce(_SUPERSAMPLE), (-box["left"] * height, -box["top"] * height)


def render_click_effect(
    look: CursorLook, height: float, progress: float
) -> tuple[Image.Image, tuple[float, float]] | None:
    """Draw one frame of the click effect. Returns the image and its center inside it."""
    if look.click_effect not in CURSOR_LOOK["effects"]:
        return None
    geometry = effect_geometry(look.click_effect, progress)
    guard_width = CURSOR_LOOK["click"]["guardWidth"]
    reach = (geometry["radius"] + geometry["width"] / 2 + guard_width) * height
    half = int(np.ceil(reach)) + 1
    scale = height * _SUPERSAMPLE
    center = half * _SUPERSAMPLE
    size = (2 * center, 2 * center)
    radius = geometry["radius"] * scale

    def disc(color: tuple[int, int, int, int]) -> Image.Image:
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).ellipse(
            [center - radius, center - radius, center + radius, center + radius], fill=color
        )
        return layer

    def ring(band: float, color: tuple[int, int, int, int]) -> Image.Image:
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        outer = radius + band / 2
        ImageDraw.Draw(layer).ellipse(
            [center - outer, center - outer, center + outer, center + outer],
            outline=color,
            width=max(1, round(band)),
        )
        return layer

    patch = Image.new("RGBA", size, (0, 0, 0, 0))
    if geometry["guardFill"] > 0:
        patch.alpha_composite(disc(_rgba(look.click_guard, geometry["guardFill"])))
    patch.alpha_composite(
        ring(
            (geometry["width"] + 2 * guard_width) * scale,
            _rgba(look.click_guard, geometry["guard"]),
        )
    )
    if geometry["fill"] > 0:
        patch.alpha_composite(disc(_rgba(look.click_color, geometry["fill"])))
    patch.alpha_composite(
        ring(geometry["width"] * scale, _rgba(look.click_color, geometry["stroke"]))
    )
    return patch.reduce(_SUPERSAMPLE), (float(half), float(half))


def _blend(frame: np.ndarray, sprite: np.ndarray, left: int, top: int, opacity: float) -> None:
    """Alpha-blend an RGBA sprite onto a BGR frame, clipped to the frame."""
    frame_h, frame_w = frame.shape[:2]
    sprite_h, sprite_w = sprite.shape[:2]
    x0, y0 = max(0, left), max(0, top)
    x1, y1 = min(frame_w, left + sprite_w), min(frame_h, top + sprite_h)
    if x1 <= x0 or y1 <= y0 or opacity <= 0:
        return
    cut = sprite[y0 - top : y1 - top, x0 - left : x1 - left].astype(np.float32)
    alpha = cut[..., 3:4] * (opacity / 255.0)
    region = frame[y0:y1, x0:x1].astype(np.float32)
    blended = region * (1.0 - alpha) + cut[..., 2::-1] * alpha
    frame[y0:y1, x0:x1] = np.clip(blended, 0.0, 255.0).round().astype(np.uint8)


class CursorRenderer:
    """Draws the cursor and its click effects onto the recording, frame by frame."""

    def __init__(self, track: PointerTrack, look: CursorLook, inner_w: int, inner_h: int) -> None:
        self._look = look
        self._inner_w = inner_w
        self._inner_h = inner_h
        self._samples = list(track.samples)
        self._times = [sample[0] for sample in self._samples]
        self._clicks = [event for event in track.events if event.kind == "click"]
        self._click_times = [event.t for event in self._clicks]
        self._runs = pointer_activity(self._samples, self._click_times)
        self._sprites: dict[int, tuple[np.ndarray, tuple[float, float]]] = {}

    def _sprite(self, height: float) -> tuple[np.ndarray, tuple[float, float]]:
        # Quarter-pixel steps keep a press or a camera move smooth and still
        # let frames at rest share one drawing.
        key = max(4, int(round(height * 4)))
        cached = self._sprites.get(key)
        if cached is None:
            if len(self._sprites) >= _MAX_SPRITES:
                self._sprites.clear()
            image, hotspot = render_cursor(self._look, key / 4)
            cached = (np.asarray(image), hotspot)
            self._sprites[key] = cached
        return cached

    def apply(self, frame: np.ndarray, t: float, camera: tuple[float, float, float]) -> None:
        """Draw onto ``frame``, the recording as the camera shows it at source time ``t``."""
        center_x, center_y, zoom = camera
        base = cursor_height(self._inner_w, self._inner_h, self._look.size, zoom)

        duration = CURSOR_LOOK["click"]["durationSec"]
        for click in self._clicks:
            if not 0 <= t - click.t < duration:
                continue
            effect = render_click_effect(self._look, base, (t - click.t) / duration)
            if effect is None:
                break
            image, (hot_x, hot_y) = effect
            view_x, view_y = view_point(click.x, click.y, center_x, center_y, zoom)
            _blend(
                frame,
                np.asarray(image),
                int(round(view_x * self._inner_w - hot_x)),
                int(round(view_y * self._inner_h - hot_y)),
                1.0,
            )

        opacity = (
            idle_opacity(self._runs, self._times[0], t) if self._look.hide_when_idle else 1.0
        )
        if opacity <= 0:
            return
        x, y = pointer_position(self._samples, t, self._look.smoothing, self._times)
        view_x, view_y = view_point(x, y, center_x, center_y, zoom)
        sprite, (hot_x, hot_y) = self._sprite(base * press_scale(self._click_times, t))
        _blend(
            frame,
            sprite,
            int(round(view_x * self._inner_w - hot_x)),
            int(round(view_y * self._inner_h - hot_y)),
            opacity,
        )


def cursor_renderer(edl: ProjectEDL, inner_w: int, inner_h: int) -> CursorRenderer | None:
    """A renderer for the project's cursor, or None when there is nothing to draw."""
    if not has_pointer(edl):
        return None
    look = cursor_look(edl.style)
    if not look.visible:
        return None
    assert edl.pointer is not None
    return CursorRenderer(edl.pointer, look, inner_w, inner_h)


__all__ = [
    "CLICK_EFFECT_IDS",
    "CURSOR_LOOK",
    "CURSOR_SHAPE_IDS",
    "CursorLook",
    "CursorRenderer",
    "PointerRecorder",
    "cursor_height",
    "cursor_look",
    "cursor_renderer",
    "effect_geometry",
    "has_pointer",
    "idle_opacity",
    "pointer_activity",
    "pointer_position",
    "press_scale",
    "render_click_effect",
    "render_cursor",
    "thin_samples",
    "view_point",
]
