"""Picture adjustments for the recording: brightness, contrast, saturation,
warmth and a vignette.

The constants and the one-tap looks mirror ``frontend/src/engine/look.json``
exactly (a parity test keeps them in sync). The steps run in the order the
preview's CSS applies them, each clamped to the 0 to 1 range before the next:

1. brightness multiplies every channel
2. contrast scales every channel around mid grey
3. saturation mixes each channel with the pixel's luma
4. warmth multiplies the channels by a tint
5. the vignette darkens toward the corners of the recording
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

LOOK_FIELDS: tuple[str, ...] = ("brightness", "contrast", "saturation", "warmth", "vignette")
BRIGHTNESS_GAIN = 0.4
CONTRAST_GAIN = 0.5
SATURATION_GAIN = 1.0
# Red, green and blue weights of luma, as in the CSS ``saturate()`` filter.
LUMA = (0.213, 0.715, 0.072)
# How much of red, green and blue a full warm or cool tint takes away.
WARM_DROP = (0.0, 0.06, 0.22)
COOL_DROP = (0.2, 0.07, 0.0)
# Darkening at the corners at full strength, and how it builds up from the
# center (0) to the corners (1).
VIGNETTE_MAX = 0.75
VIGNETTE_STOPS: tuple[tuple[float, float], ...] = ((0.4, 0.0), (0.65, 0.12), (0.85, 0.5), (1.0, 1.0))
# The size of one worded nudge, such as "warmer" or "more contrast".
LOOK_STEP = 0.2

LOOK_PRESETS: list[dict[str, Any]] = [
    {"id": "natural", "label": "Natural", "hint": "The recording as it is", "look": {"brightness": 0, "contrast": 0, "saturation": 0, "warmth": 0, "vignette": 0}},
    {"id": "vivid", "label": "Vivid", "hint": "Richer colors and more contrast", "look": {"brightness": 0, "contrast": 0.2, "saturation": 0.3, "warmth": 0, "vignette": 0}},
    {"id": "soft", "label": "Soft", "hint": "Lower contrast, slightly muted", "look": {"brightness": 0.1, "contrast": -0.25, "saturation": -0.15, "warmth": 0, "vignette": 0}},
    {"id": "warm", "label": "Warm", "hint": "A warm, sunlit tint", "look": {"brightness": 0, "contrast": 0, "saturation": 0, "warmth": 0.4, "vignette": 0}},
    {"id": "cool", "label": "Cool", "hint": "A cool, blue tint", "look": {"brightness": 0, "contrast": 0, "saturation": 0, "warmth": -0.4, "vignette": 0}},
    {"id": "black-and-white", "label": "Black and white", "hint": "No color, a little more contrast", "look": {"brightness": 0, "contrast": 0.15, "saturation": -1, "warmth": 0, "vignette": 0}},
]
LOOK_PRESET_IDS: tuple[str, ...] = tuple(item["id"] for item in LOOK_PRESETS)

_PRESETS_BY_ID = {item["id"]: item for item in LOOK_PRESETS}


def look_preset(preset_id: str | None) -> dict[str, float] | None:
    """The five values of a one-tap look, or None for an id that is not one."""
    preset = _PRESETS_BY_ID.get(preset_id or "")
    return dict(preset["look"]) if preset else None


def _value(look: Any, field: str) -> float:
    return float(getattr(look, field, 0.0) or 0.0)


def look_is_neutral(look: Any) -> bool:
    """True when every value is 0, so the recording is drawn untouched."""
    return all(_value(look, field) == 0.0 for field in LOOK_FIELDS)


@dataclass(frozen=True)
class LookFactors:
    """The look as the numbers each step works with."""

    brightness: float
    contrast: float
    saturation: float
    tint: tuple[float, float, float]
    vignette: float


def look_factors(look: Any) -> LookFactors:
    """Mirrors frontend/src/engine/look.ts::lookFactors."""
    warmth = _value(look, "warmth")
    drop = WARM_DROP if warmth >= 0 else COOL_DROP
    return LookFactors(
        brightness=1.0 + BRIGHTNESS_GAIN * _value(look, "brightness"),
        contrast=1.0 + CONTRAST_GAIN * _value(look, "contrast"),
        saturation=max(0.0, 1.0 + SATURATION_GAIN * _value(look, "saturation")),
        tint=tuple(1.0 - share * abs(warmth) for share in drop),  # type: ignore[arg-type]
        vignette=VIGNETTE_MAX * max(0.0, _value(look, "vignette")),
    )


def saturation_matrix(saturation: float) -> list[list[float]]:
    """Rows for red, green and blue, as in the CSS ``saturate()`` filter."""
    return [
        [
            LUMA[column] * (1.0 - saturation) + (saturation if row == column else 0.0)
            for column in range(3)
        ]
        for row in range(3)
    ]


def _unit(value: float) -> float:
    return min(1.0, max(0.0, value))


def grade_pixel(rgb: tuple[float, float, float], look: Any) -> tuple[float, float, float]:
    """Steps 1 to 4 on one pixel, channels from 0 to 1.

    Mirrors frontend/src/engine/look.ts::gradePixel.
    """
    factors = look_factors(look)
    lit = [_unit(channel * factors.brightness) for channel in rgb]
    contrasted = [_unit((channel - 0.5) * factors.contrast + 0.5) for channel in lit]
    matrix = saturation_matrix(factors.saturation)
    saturated = [
        _unit(sum(weight * channel for weight, channel in zip(row, contrasted)))
        for row in matrix
    ]
    return tuple(  # type: ignore[return-value]
        channel * share for channel, share in zip(saturated, factors.tint)
    )


def vignette_alpha(distance: float, amount: float) -> float:
    """How much black covers a point of the recording.

    ``distance`` is 0 at the center and 1 at the corners. Mirrors
    frontend/src/engine/look.ts::vignetteAlpha.
    """
    xs = [stop[0] for stop in VIGNETTE_STOPS]
    ys = [stop[1] for stop in VIGNETTE_STOPS]
    return float(np.interp(distance, xs, ys)) * VIGNETTE_MAX * max(0.0, amount)


class FrameLook:
    """The look, prepared once for an export and applied to each frame."""

    def __init__(self, look: Any, width: int, height: int) -> None:
        self.neutral = look_is_neutral(look)
        self._levels: np.ndarray | None = None
        self._matrix: np.ndarray | None = None
        self._tint: np.ndarray | None = None
        self._shade: np.ndarray | None = None
        if self.neutral:
            return
        factors = look_factors(look)
        if factors.brightness != 1.0 or factors.contrast != 1.0:
            values = np.arange(256, dtype=np.float64) / 255.0
            values = np.clip(values * factors.brightness, 0.0, 1.0)
            values = np.clip((values - 0.5) * factors.contrast + 0.5, 0.0, 1.0)
            self._levels = np.rint(values * 255.0).astype(np.uint8)
        if factors.saturation != 1.0:
            # Frames are blue, green, red, so the rows and columns are reversed.
            rgb = np.array(saturation_matrix(factors.saturation), dtype=np.float32)
            self._matrix = np.ascontiguousarray(rgb[::-1, ::-1])
        if factors.tint != (1.0, 1.0, 1.0):
            values = np.arange(256, dtype=np.float64)
            table = np.empty((256, 1, 3), dtype=np.uint8)
            for channel, share in enumerate(reversed(factors.tint)):
                table[:, 0, channel] = np.rint(values * share).astype(np.uint8)
            self._tint = table
        if factors.vignette > 0.0 and width > 0 and height > 0:
            self._shade = _vignette_shade(width, height, _value(look, "vignette"))

    def grade(self, frame: np.ndarray) -> np.ndarray:
        """Steps 1 to 4 on a source frame. Returns the frame itself when neutral."""
        if self._levels is not None:
            frame = cv2.LUT(frame, self._levels)
        if self._matrix is not None:
            frame = cv2.transform(frame, self._matrix)
        if self._tint is not None:
            frame = cv2.LUT(frame, self._tint)
        return frame

    def vignette(self, picture: np.ndarray) -> np.ndarray:
        """Step 5 on the recording as it sits in the frame, after any zoom."""
        if self._shade is None:
            return picture
        return cv2.multiply(picture, self._shade, scale=1.0 / 255.0)


def _vignette_shade(width: int, height: int, amount: float) -> np.ndarray:
    """What is left of each pixel under the vignette, from 0 to 255."""
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = (xs + 0.5) / width * 2.0 - 1.0
    ny = (ys + 0.5) / height * 2.0 - 1.0
    distance = np.sqrt(nx * nx + ny * ny) / math.sqrt(2.0)
    stops_x = [stop[0] for stop in VIGNETTE_STOPS]
    stops_y = [stop[1] for stop in VIGNETTE_STOPS]
    alpha = np.interp(distance, stops_x, stops_y) * VIGNETTE_MAX * amount
    shade = np.rint((1.0 - alpha) * 255.0).astype(np.uint8)
    return np.ascontiguousarray(np.repeat(shade[..., None], 3, axis=2))


__all__ = [
    "FrameLook",
    "LOOK_FIELDS",
    "LOOK_PRESETS",
    "LOOK_PRESET_IDS",
    "LOOK_STEP",
    "grade_pixel",
    "look_factors",
    "look_is_neutral",
    "look_preset",
    "saturation_matrix",
    "vignette_alpha",
]
