from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..models import ClickMarker, ZoomKeyframe

# Frame-difference tuning
DOWNSCALE_WIDTH = 320
PIXEL_DIFF_THRESHOLD = 18
FULL_FRAME_CHANGED_RATIO = 0.45
STATIC_CHANGED_RATIO = 0.0015
MIN_COMPONENT_AREA_RATIO = 0.0002
MIN_COMPONENT_AREA_PX = 8
DILATE_KERNEL_SIZE = 5

# Windowing / zoom tuning
CENTROID_CLUSTER_DISTANCE = 0.18
BBOX_PADDING_FACTOR = 1.8
MIN_SCALE = 1.35
DEFAULT_EASE_IN = 0.45
DEFAULT_EASE_OUT = 0.45

# Click-marker tuning
CLICK_MARKER_LEAD_IN_SEC = 0.15


@dataclass
class _Detection:
    t: float
    cx: float
    cy: float
    extent: float  # max(bbox width, bbox height) in normalized frame units


@dataclass
class _Window:
    start: float
    end: float
    cx: float
    cy: float
    extent: float
    weight: float  # detection count, used when merging windows


def _centroid_distance(ax: float, ay: float, bx: float, by: float) -> float:
    return math.hypot(ax - bx, ay - by)


def _prepare_frame(frame: np.ndarray) -> np.ndarray:
    """Downscale a BGR frame to ~320px wide grayscale."""
    height, width = frame.shape[:2]
    target_height = max(1, int(round(height * DOWNSCALE_WIDTH / width)))
    resized = cv2.resize(frame, (DOWNSCALE_WIDTH, target_height), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)


def _detect_region(prev_gray: np.ndarray, gray: np.ndarray, t: float) -> _Detection | None:
    """Return the primary localized activity region between two frames, if any."""
    height, width = gray.shape[:2]
    total_pixels = height * width
    diff = cv2.absdiff(prev_gray, gray)
    mask = (diff > PIXEL_DIFF_THRESHOLD).astype(np.uint8) * 255

    changed_ratio = float(np.count_nonzero(mask)) / total_pixels
    if changed_ratio > FULL_FRAME_CHANGED_RATIO or changed_ratio < STATIC_CHANGED_RATIO:
        return None

    kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT, (DILATE_KERNEL_SIZE, DILATE_KERNEL_SIZE)
    )
    dilated = cv2.dilate(mask, kernel)
    num_labels, labels, stats, _centroids = cv2.connectedComponentsWithStats(dilated, connectivity=8)
    if num_labels <= 1:
        return None

    min_area = max(MIN_COMPONENT_AREA_PX, int(total_pixels * MIN_COMPONENT_AREA_RATIO))
    keep_mask = np.zeros_like(mask, dtype=bool)
    for label in range(1, num_labels):
        if int(stats[label, cv2.CC_STAT_AREA]) >= min_area:
            keep_mask |= labels == label

    ys, xs = np.nonzero(keep_mask & (mask > 0))
    if len(xs) == 0:
        return None

    weights = diff[ys, xs].astype(np.float64)
    weight_sum = float(weights.sum())
    if weight_sum <= 0.0:
        return None

    cx = float((xs * weights).sum() / weight_sum) / width
    cy = float((ys * weights).sum() / weight_sum) / height
    bbox_w = float(xs.max() - xs.min() + 1) / width
    bbox_h = float(ys.max() - ys.min() + 1) / height
    return _Detection(t=t, cx=cx, cy=cy, extent=max(bbox_w, bbox_h))


def _collect_detections(
    video_path: Path, sample_fps: float
) -> tuple[list[_Detection], float, float]:
    """Sample frames and return (detections, sample_interval, duration)."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return [], 0.0, 0.0

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if fps <= 0.0:
            fps = 30.0
        frame_count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        duration = frame_count / fps if frame_count > 0 else 0.0

        step = max(1, int(round(fps / max(sample_fps, 0.1))))
        sample_interval = step / fps

        detections: list[_Detection] = []
        prev_gray: np.ndarray | None = None
        frame_index = 0
        while cap.grab():
            if frame_index % step == 0:
                ok, frame = cap.retrieve()
                if not ok or frame is None:
                    break
                gray = _prepare_frame(frame)
                if prev_gray is not None:
                    t = frame_index / fps
                    detection = _detect_region(prev_gray, gray, t)
                    if detection is not None:
                        detections.append(detection)
                prev_gray = gray
            frame_index += 1

        if duration <= 0.0 and frame_index > 0:
            duration = frame_index / fps
        return detections, sample_interval, duration
    finally:
        cap.release()


def _finalize_window(
    detections: list[_Detection], sample_interval: float, duration: float
) -> _Window:
    count = len(detections)
    end = detections[-1].t + sample_interval
    if duration > 0.0:
        end = min(end, duration)
    return _Window(
        start=detections[0].t,
        end=end,
        cx=sum(d.cx for d in detections) / count,
        cy=sum(d.cy for d in detections) / count,
        extent=sum(d.extent for d in detections) / count,
        weight=float(count),
    )


def _group_windows(
    detections: list[_Detection],
    sample_interval: float,
    duration: float,
    min_dwell_sec: float,
) -> list[_Window]:
    max_gap = max(sample_interval * 2.5, 0.05)
    groups: list[list[_Detection]] = []
    current: list[_Detection] = []
    last_t = 0.0

    for detection in detections:
        if current:
            centroid_x = sum(d.cx for d in current) / len(current)
            centroid_y = sum(d.cy for d in current) / len(current)
            too_far = (
                _centroid_distance(detection.cx, detection.cy, centroid_x, centroid_y)
                > CENTROID_CLUSTER_DISTANCE
            )
            if too_far or detection.t - last_t > max_gap:
                groups.append(current)
                current = []
        current.append(detection)
        last_t = detection.t

    if current:
        groups.append(current)

    windows = [
        _finalize_window(group, sample_interval, duration)
        for group in groups
    ]
    return [w for w in windows if w.end - w.start >= min_dwell_sec]


def _merge_windows(windows: list[_Window], merge_gap_sec: float) -> list[_Window]:
    merged: list[_Window] = []
    for window in sorted(windows, key=lambda w: w.start):
        if merged:
            previous = merged[-1]
            close_in_time = window.start - previous.end <= merge_gap_sec
            close_in_space = (
                _centroid_distance(window.cx, window.cy, previous.cx, previous.cy)
                <= CENTROID_CLUSTER_DISTANCE
            )
            if close_in_time and close_in_space:
                total_weight = previous.weight + window.weight
                merged[-1] = _Window(
                    start=previous.start,
                    end=max(previous.end, window.end),
                    cx=(previous.cx * previous.weight + window.cx * window.weight) / total_weight,
                    cy=(previous.cy * previous.weight + window.cy * window.weight) / total_weight,
                    extent=(
                        previous.extent * previous.weight + window.extent * window.weight
                    )
                    / total_weight,
                    weight=total_weight,
                )
                continue
        merged.append(window)
    return merged


def _scale_for_extent(extent: float, max_scale: float) -> float:
    upper = max(MIN_SCALE, max_scale)
    safe_extent = max(extent, 0.02)
    scale = 1.0 / (safe_extent * BBOX_PADDING_FACTOR)
    return max(MIN_SCALE, min(upper, scale))


def _clamp_center(value: float, scale: float) -> float:
    half = 0.5 / max(scale, 1.0)
    return max(half, min(1.0 - half, value))


def detect_auto_zoom(
    video_path: Path,
    sample_fps: float = 3.0,
    min_dwell_sec: float = 1.4,
    merge_gap_sec: float = 1.2,
    max_scale: float = 1.75,
) -> list[ZoomKeyframe]:
    """Detect localized on-screen activity and emit auto-zoom keyframes.

    Returns an empty list when the video cannot be opened or contains no
    stable localized motion (e.g. static screen or full-frame transitions).
    """
    path = Path(video_path)
    if not path.is_file():
        return []

    detections, sample_interval, duration = _collect_detections(path, sample_fps)
    if not detections:
        return []

    windows = _group_windows(detections, sample_interval, duration, min_dwell_sec)
    if not windows:
        return []
    windows = _merge_windows(windows, merge_gap_sec)

    keyframes: list[ZoomKeyframe] = []
    for window in windows:
        scale = _scale_for_extent(window.extent, max_scale)
        keyframes.append(
            ZoomKeyframe(
                id=f"z_{len(keyframes)}",
                start=round(max(0.0, window.start), 3),
                end=round(max(window.start, window.end), 3),
                targetX=round(_clamp_center(window.cx, scale), 4),
                targetY=round(_clamp_center(window.cy, scale), 4),
                scale=round(scale, 3),
                easeIn=DEFAULT_EASE_IN,
                easeOut=DEFAULT_EASE_OUT,
                source="auto",
                enabled=True,
            )
        )
    return keyframes


def merge_click_markers(
    auto_keyframes: list[ZoomKeyframe],
    markers: list[ClickMarker],
    duration: float,
) -> list[ZoomKeyframe]:
    """Merge explicit click markers with detected CV keyframes.

    Each marker becomes a manual keyframe spanning
    ``[t - CLICK_MARKER_LEAD_IN_SEC, t + holdSec]`` clamped to the media
    duration, with its target clamped so the zoomed viewport stays framed.
    Auto keyframes overlapping a marker window are dropped so explicit clicks
    take priority cleanly; non-overlapping CV detections are preserved.
    """
    manual: list[ZoomKeyframe] = []
    windows: list[tuple[float, float]] = []
    for marker in markers:
        start = round(max(0.0, marker.t - CLICK_MARKER_LEAD_IN_SEC), 3)
        end = round(max(start, min(duration, marker.t + marker.holdSec)), 3)
        windows.append((start, end))
        manual.append(
            ZoomKeyframe(
                id="",
                start=start,
                end=end,
                targetX=round(_clamp_center(marker.x, marker.scale), 4),
                targetY=round(_clamp_center(marker.y, marker.scale), 4),
                scale=round(marker.scale, 3),
                easeIn=DEFAULT_EASE_IN,
                easeOut=DEFAULT_EASE_OUT,
                source="manual",
                enabled=True,
            )
        )

    kept = [
        keyframe
        for keyframe in auto_keyframes
        if not any(
            keyframe.start < window_end and window_start < keyframe.end
            for window_start, window_end in windows
        )
    ]

    merged = sorted(manual + kept, key=lambda kf: kf.start)
    return [
        keyframe.model_copy(update={"id": f"z_{index}"})
        for index, keyframe in enumerate(merged)
    ]


def _smoothstep(u: float) -> float:
    clamped = max(0.0, min(1.0, u))
    return clamped * clamped * (3.0 - 2.0 * clamped)


def evaluate_camera(t: float, keyframes: list[ZoomKeyframe]) -> tuple[float, float, float]:
    """Deterministically evaluate (centerX, centerY, scale) at timestamp ``t``.

    Each enabled keyframe ramps in with cubic smoothstep over ``easeIn`` seconds
    before ``start``, holds its target over ``[start, end]``, and ramps out over
    ``easeOut`` seconds after ``end``. Outside all active windows the camera
    rests at neutral framing ``(0.5, 0.5, 1.0)``.
    """
    best_weight = 0.0
    best_keyframe: ZoomKeyframe | None = None

    for keyframe in keyframes:
        if not keyframe.enabled:
            continue
        ease_in = max(0.0, float(keyframe.easeIn))
        ease_out = max(0.0, float(keyframe.easeOut))
        active_start = keyframe.start - ease_in
        active_end = keyframe.end + ease_out
        if t < active_start or t > active_end:
            continue

        if t < keyframe.start:
            weight = (
                _smoothstep((t - active_start) / ease_in) if ease_in > 0.0 else 1.0
            )
        elif t <= keyframe.end:
            weight = 1.0
        else:
            weight = (
                1.0 - _smoothstep((t - keyframe.end) / ease_out)
                if ease_out > 0.0
                else 0.0
            )

        if best_keyframe is None or weight > best_weight:
            best_weight = weight
            best_keyframe = keyframe

    if best_keyframe is None:
        return (0.5, 0.5, 1.0)

    weight = best_weight
    scale = 1.0 + (best_keyframe.scale - 1.0) * weight
    center_x = 0.5 + (best_keyframe.targetX - 0.5) * weight
    center_y = 0.5 + (best_keyframe.targetY - 0.5) * weight

    half = 0.5 / max(scale, 1.0)
    center_x = max(half, min(1.0 - half, center_x))
    center_y = max(half, min(1.0 - half, center_y))
    return (center_x, center_y, scale)
