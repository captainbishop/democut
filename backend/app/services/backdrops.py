"""Studio backdrops: gradient and solid presets plus custom colors and images.

The preset table mirrors ``frontend/src/engine/backdrop-presets.json`` exactly
(a parity test keeps them in sync) so the export matches the live preview.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np

BACKDROP_PRESETS: list[dict[str, Any]] = [
    {"id": "midnight-indigo", "label": "Midnight", "group": "gradient", "kind": "radial", "at": (0.18, 0.08), "stops": [(0.0, "#3730a3"), (0.4, "#1e1b4b"), (1.0, "#09090f")]},
    {"id": "ember-slate", "label": "Ember", "group": "gradient", "kind": "radial", "at": (0.82, 0.12), "stops": [(0.0, "#c2410c"), (0.42, "#3b2320"), (1.0, "#0b0d12")]},
    {"id": "emerald-dusk", "label": "Emerald", "group": "gradient", "kind": "radial", "at": (0.2, 0.85), "stops": [(0.0, "#059669"), (0.38, "#134e4a"), (1.0, "#141126")]},
    {"id": "aurora", "label": "Aurora", "group": "gradient", "kind": "radial", "at": (0.85, 0.2), "stops": [(0.0, "#0e7490"), (0.45, "#312e81"), (1.0, "#0a0a14")]},
    {"id": "orchid", "label": "Orchid", "group": "gradient", "kind": "radial", "at": (0.25, 0.2), "stops": [(0.0, "#a21caf"), (0.45, "#3b0764"), (1.0, "#0c0a12")]},
    {"id": "sunset", "label": "Sunset", "group": "gradient", "kind": "linear", "angle": 135, "stops": [(0.0, "#f97316"), (0.5, "#db2777"), (1.0, "#4c1d95")]},
    {"id": "ocean", "label": "Ocean", "group": "gradient", "kind": "linear", "angle": 160, "stops": [(0.0, "#38bdf8"), (0.45, "#1d4ed8"), (1.0, "#0b1533")]},
    {"id": "lagoon", "label": "Lagoon", "group": "gradient", "kind": "linear", "angle": 135, "stops": [(0.0, "#5eead4"), (0.55, "#0d9488"), (1.0, "#064e3b")]},
    {"id": "peach", "label": "Peach", "group": "gradient", "kind": "linear", "angle": 135, "stops": [(0.0, "#fde2c8"), (0.55, "#f9b8b0"), (1.0, "#e7a1c4")]},
    {"id": "mist", "label": "Mist", "group": "gradient", "kind": "linear", "angle": 160, "stops": [(0.0, "#f1f5f9"), (0.5, "#dbe4ef"), (1.0, "#b9c6d8")]},
    {"id": "clean-dark", "label": "Graphite", "group": "gradient", "kind": "linear", "angle": 160, "stops": [(0.0, "#27272a"), (0.45, "#18181b"), (1.0, "#09090b")]},
    {"id": "steel", "label": "Steel", "group": "gradient", "kind": "linear", "angle": 160, "stops": [(0.0, "#71717a"), (0.5, "#3f3f46"), (1.0, "#18181b")]},
    {"id": "solid-black", "label": "Black", "group": "solid", "kind": "solid", "color": "#0a0a0a"},
    {"id": "solid-charcoal", "label": "Charcoal", "group": "solid", "kind": "solid", "color": "#1f1f23"},
    {"id": "solid-navy", "label": "Navy", "group": "solid", "kind": "solid", "color": "#0f1b33"},
    {"id": "solid-forest", "label": "Forest", "group": "solid", "kind": "solid", "color": "#10291f"},
    {"id": "solid-sand", "label": "Sand", "group": "solid", "kind": "solid", "color": "#e8e1d4"},
    {"id": "solid-white", "label": "White", "group": "solid", "kind": "solid", "color": "#f4f4f5"},
]

PRESET_IDS: tuple[str, ...] = tuple(item["id"] for item in BACKDROP_PRESETS)
CUSTOM_IDS: tuple[str, ...] = ("custom-color", "custom-gradient", "custom-image")
ALL_IDS: tuple[str, ...] = PRESET_IDS + CUSTOM_IDS

_PRESETS_BY_ID = {item["id"]: item for item in BACKDROP_PRESETS}
_FALLBACK_ID = "midnight-indigo"

# Radial presets use CSS ``radial-gradient(130% 130% at X Y, ...)``.
_RADIAL_EXTENT = 1.3


def _hex_to_bgr(color: str) -> tuple[int, int, int]:
    h = color.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b, g, r)


def _interpolate_stops(
    t: np.ndarray, stops: list[tuple[float, tuple[int, int, int]]]
) -> np.ndarray:
    """Piecewise-linear color lookup; returns float32 (H, W, 3) BGR."""
    out = np.empty(t.shape + (3,), dtype=np.float32)
    xs = [stop[0] for stop in stops]
    for channel in range(3):
        ys = [float(stop[1][channel]) for stop in stops]
        out[..., channel] = np.interp(t, xs, ys)
    return out


def _solid(width: int, height: int, color: str) -> np.ndarray:
    canvas = np.empty((height, width, 3), dtype=np.uint8)
    canvas[:] = _hex_to_bgr(color)
    return canvas


def _radial(width: int, height: int, at: tuple[float, float], stops: list) -> np.ndarray:
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = (xx + 0.5) / float(width)
    ny = (yy + 0.5) / float(height)
    cx, cy = at
    dist = np.sqrt(((nx - cx) / _RADIAL_EXTENT) ** 2 + ((ny - cy) / _RADIAL_EXTENT) ** 2)
    bgr_stops = [(float(pos), _hex_to_bgr(color)) for pos, color in stops]
    return np.clip(_interpolate_stops(dist, bgr_stops), 0, 255).round().astype(np.uint8)


def _linear(width: int, height: int, angle_deg: float, stops: list) -> np.ndarray:
    """CSS ``linear-gradient(<angle>deg, ...)`` over the full canvas."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    angle = math.radians(angle_deg)
    dx, dy = math.sin(angle), -math.cos(angle)
    line_length = abs(width * dx) + abs(height * dy)
    projection = (
        (xx + 0.5 - width / 2.0) * dx + (yy + 0.5 - height / 2.0) * dy
    ) / max(line_length, 1e-6)
    bgr_stops = [(float(pos), _hex_to_bgr(color)) for pos, color in stops]
    rgb = _interpolate_stops(projection + 0.5, bgr_stops)
    return np.clip(rgb, 0, 255).round().astype(np.uint8)


def _render_spec(width: int, height: int, spec: dict[str, Any]) -> np.ndarray:
    kind = spec["kind"]
    if kind == "solid":
        return _solid(width, height, spec["color"])
    if kind == "radial":
        return _radial(width, height, tuple(spec["at"]), spec["stops"])
    return _linear(width, height, float(spec["angle"]), spec["stops"])


def _cover_image(path: Path, width: int, height: int, blur_px: float) -> np.ndarray | None:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        return None
    src_h, src_w = image.shape[:2]
    scale = max(width / src_w, height / src_h)
    new_w = max(width, int(math.ceil(src_w * scale)))
    new_h = max(height, int(math.ceil(src_h * scale)))
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
    resized = cv2.resize(image, (new_w, new_h), interpolation=interp)
    x0 = (new_w - width) // 2
    y0 = (new_h - height) // 2
    cropped = np.ascontiguousarray(resized[y0 : y0 + height, x0 : x0 + width])
    if blur_px > 0.5:
        # CSS blur(r) is a Gaussian with standard deviation r.
        cropped = cv2.GaussianBlur(cropped, (0, 0), sigmaX=blur_px, sigmaY=blur_px)
    return cropped


def build_backdrop(
    width: int,
    height: int,
    style: Any,
    project_dir: Path | None = None,
    visual_scale: float = 1.0,
) -> np.ndarray:
    """Render the frame backdrop for ``style`` as a BGR uint8 canvas."""
    backdrop = getattr(style, "backdrop", _FALLBACK_ID)
    color = getattr(style, "backdropColor", "#1f1f23")
    color2 = getattr(style, "backdropColor2", "#0a0a0a")
    angle = float(getattr(style, "backdropAngle", 135))

    if backdrop == "custom-color":
        return _solid(width, height, color)
    if backdrop == "custom-gradient":
        return _linear(width, height, angle, [(0.0, color), (1.0, color2)])
    if backdrop == "custom-image":
        image_name = getattr(style, "backdropImage", None)
        if image_name and project_dir is not None:
            blur = float(getattr(style, "backdropBlur", 0)) * visual_scale
            image = _cover_image(Path(project_dir) / image_name, width, height, blur)
            if image is not None:
                return image
        return _solid(width, height, color)

    spec = _PRESETS_BY_ID.get(backdrop) or _PRESETS_BY_ID[_FALLBACK_ID]
    return _render_spec(width, height, spec)


__all__ = [
    "ALL_IDS",
    "BACKDROP_PRESETS",
    "CUSTOM_IDS",
    "PRESET_IDS",
    "build_backdrop",
]
