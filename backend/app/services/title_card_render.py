"""Draws title cards onto export frames.

Layout and timing come from ``title_cards``. The preview draws the same
cards in ``frontend/src/components/TitleCardOverlay.tsx``: each character
goes at its measured place, so both come out alike.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .caption_styles import caption_font_path, hex_to_rgb
from .title_cards import (
    TITLE_CARDS,
    ResolvedCard,
    card_accent,
    card_at,
    card_envelope,
    card_ground,
    caret_on,
    chip_state,
    heading_font,
    layout_card,
    layout_wordmark,
    lines_end,
    lines_exit,
    mix_rgb,
    resolve_cards,
    source_to_edited,
    token_state,
    typed_chars,
    wordmark_state,
)

# Text is measured at this size and scaled, so a run takes the same share of
# the frame at every export size.
_MEASURE_SIZE = 1000
_CHIP_OVERSAMPLE = 4
# How far the caret reaches above the capitals and below the baseline, in ems.
CARET_OVERSHOOT = 0.12

Rgb = tuple[int, int, int]


@dataclass
class _Run:
    """A word drawn once as a mask, placed by its left edge and baseline."""

    mask: np.ndarray
    left: int
    ascent: int
    # The mask column the first character starts at.
    origin: float
    # Where each character starts, in pixels from the first one.
    starts: list[float]


@dataclass
class _Prepared:
    ground: str
    ground_rgb: Rgb
    text_rgb: Rgb
    accent_rgb: Rgb
    layout: dict[str, Any] | None
    runs: list[_Run] = field(default_factory=list)
    chip_box: tuple[np.ndarray, int, int] | None = None
    wordmark: dict[str, Any] | None = None
    wordmark_run: _Run | None = None


def _blend(frame: np.ndarray, mask: np.ndarray, x: int, y: int, rgb: Rgb, alpha: float) -> None:
    """Paint a color through a mask onto a BGR frame."""
    if alpha <= 0.0:
        return
    frame_h, frame_w = frame.shape[:2]
    mask_h, mask_w = mask.shape
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(frame_w, x + mask_w), min(frame_h, y + mask_h)
    if x1 <= x0 or y1 <= y0:
        return
    part = mask[y0 - y : y1 - y, x0 - x : x1 - x].astype(np.float32) * (alpha / 255.0)
    region = frame[y0:y1, x0:x1].astype(np.float32)
    color = np.array(rgb[::-1], dtype=np.float32)
    part = part[..., None]
    frame[y0:y1, x0:x1] = np.clip(
        region * (1.0 - part) + color * part + 0.5, 0.0, 255.0
    ).astype(np.uint8)


class TitleCardRenderer:
    """Covers the frame with the title card that is up at a source time."""

    def __init__(
        self,
        cards: Sequence[Any],
        spans: Sequence[Any],
        style: Any,
        source_duration: float,
        width: int,
        height: int,
    ) -> None:
        self.spans = list(spans)
        self.style = style
        self.width = width
        self.height = height
        self.resolved: list[ResolvedCard] = resolve_cards(cards, self.spans, source_duration)
        font = heading_font(style)
        self.cap_height = float(font["capHeight"])
        self._font_path = caption_font_path(font["id"])
        self._fonts: dict[float, Any] = {}
        self._widths: dict[str, float] = {}
        self._prepared: dict[str, _Prepared] = {}
        self._solids: dict[Rgb, np.ndarray] = {}

    def __bool__(self) -> bool:
        return bool(self.resolved)

    def covers(self, source_t: float) -> bool:
        """True while a card is up, fades included."""
        return self._active(source_t) is not None

    def apply(self, frame: np.ndarray, source_t: float) -> bool:
        """Draw the card that is up at a source time. False when none is."""
        active = self._active(source_t)
        if active is None:
            return False
        item, local = active
        length = item.end - item.start
        envelope = card_envelope(local, length, item.opens, item.closes)
        if envelope <= 0.0:
            return True
        prepared = self._prepare(item.card)
        self._draw_ground(frame, prepared, envelope)
        self._draw_lines(frame, item.card, prepared, local, length, envelope)
        self._draw_wordmark(frame, item.card, prepared, local, length, envelope)
        return True

    def _active(self, source_t: float) -> tuple[ResolvedCard, float] | None:
        if not self.resolved:
            return None
        return card_at(self.resolved, source_to_edited(source_t, self.spans))

    # --- Type ---------------------------------------------------------------

    def _font(self, size: float) -> Any:
        key = round(float(size), 2)
        cached = self._fonts.get(key)
        if cached is None:
            cached = None
            if self._font_path is not None and self._font_path.is_file():
                try:
                    cached = ImageFont.truetype(str(self._font_path), key)
                except Exception:
                    cached = None
            if cached is None:
                cached = ImageFont.load_default(size=key)
            self._fonts[key] = cached
        return cached

    def measure(self, text: str, size: float) -> float:
        """Width of a run at a size, with no letter spacing."""
        if not text:
            return 0.0
        width = self._widths.get(text)
        if width is None:
            width = float(self._font(_MEASURE_SIZE).getlength(text))
            self._widths[text] = width
        return width * size / _MEASURE_SIZE

    def _run(self, text: str, x: float, size: float, tracking: float) -> _Run:
        left = math.floor(x)
        pad = int(math.ceil(size * 0.25))
        starts = [
            self.measure(text[:index], size) + index * tracking * size
            for index in range(len(text) + 1)
        ]
        ascent = int(math.ceil(size * 1.15))
        image = Image.new(
            "L",
            (int(math.ceil(starts[-1])) + 2 * pad + 1, ascent + int(math.ceil(size * 0.5))),
            0,
        )
        draw = ImageDraw.Draw(image)
        font = self._font(size)
        for index, char in enumerate(text):
            draw.text(
                (pad + (x - left) + starts[index], ascent), char, font=font, fill=255, anchor="ls"
            )
        return _Run(
            mask=np.asarray(image),
            left=left - pad,
            ascent=ascent,
            origin=pad + (x - left),
            starts=starts,
        )

    def _chip_mask(self, box: dict[str, Any]) -> tuple[np.ndarray, int, int]:
        spec = TITLE_CARDS["chip"]
        scale = _CHIP_OVERSAMPLE
        left, top = math.floor(box["x"]), math.floor(box["y"])
        width = int(math.ceil(box["x"] + box["width"])) - left + 1
        height = int(math.ceil(box["y"] + box["height"])) - top + 1
        image = Image.new("L", (width * scale, height * scale), 0)
        draw = ImageDraw.Draw(image)
        x0, y0 = (box["x"] - left) * scale, (box["y"] - top) * scale
        x1, y1 = x0 + box["width"] * scale, y0 + box["height"] * scale
        radius = box["radius"] * scale
        border = max(1.0, spec["borderWidth"] * box["size"]) * scale
        draw.rounded_rectangle(
            [x0, y0, x1, y1], radius=radius, fill=int(round(255 * spec["border"]))
        )
        draw.rounded_rectangle(
            [x0 + border, y0 + border, x1 - border, y1 - border],
            radius=max(0.0, radius - border),
            fill=int(round(255 * spec["fill"])),
        )
        small = image.resize((width, height), Image.Resampling.BOX)
        return np.asarray(small), left, top

    def _prepare(self, card: Any) -> _Prepared:
        cached = self._prepared.get(card.id)
        if cached is not None:
            return cached
        ground = card_ground(card, self.style)
        colors = TITLE_CARDS["grounds"][ground]
        prepared = _Prepared(
            ground=ground,
            ground_rgb=hex_to_rgb(colors["ground"]),
            text_rgb=hex_to_rgb(colors["text"]),
            accent_rgb=hex_to_rgb(card_accent(card, self.style)),
            layout=None,
        )
        if card.lines or card.chip:
            layout = layout_card(
                card.lines,
                card.chip,
                card.kind,
                card.align,
                self.width,
                self.height,
                self.cap_height,
                self.measure,
            )
            prepared.layout = layout
            for token in layout["tokens"]:
                if token["chip"]:
                    box = layout["chip"]
                    prepared.chip_box = self._chip_mask(box)
                    prepared.runs.append(
                        self._run(token["text"], box["textX"], box["size"], layout["tracking"])
                    )
                else:
                    prepared.runs.append(
                        self._run(token["text"], token["x"], layout["size"], layout["tracking"])
                    )
        if card.wordmark:
            mark = layout_wordmark(
                card.wordmark, self.width, self.height, self.cap_height, self.measure
            )
            prepared.wordmark = mark
            prepared.wordmark_run = self._run(
                mark["text"], mark["x"], mark["size"], mark["tracking"]
            )
        self._prepared[card.id] = prepared
        return prepared

    # --- Drawing ------------------------------------------------------------

    def _draw_ground(self, frame: np.ndarray, prepared: _Prepared, envelope: float) -> None:
        if prepared.ground == "blur":
            spec = TITLE_CARDS["grounds"]["blur"]
            height, width = frame.shape[:2]
            sigma = spec["blur"] * min(width, height) / 1080.0
            # A blur this wide looks the same on a quarter-size copy and costs far less.
            small = cv2.resize(
                frame, (max(1, width // 4), max(1, height // 4)), interpolation=cv2.INTER_AREA
            )
            small = cv2.GaussianBlur(small, (0, 0), max(0.5, sigma / 4.0))
            ground = cv2.resize(small, (width, height), interpolation=cv2.INTER_LINEAR)
            ground = cv2.convertScaleAbs(ground, alpha=1.0 - spec["dim"])
        else:
            ground = self._solids.get(prepared.ground_rgb)
            if ground is None:
                ground = np.empty_like(frame)
                ground[:] = prepared.ground_rgb[::-1]
                self._solids[prepared.ground_rgb] = ground
        if envelope >= 0.999:
            frame[:] = ground
        else:
            cv2.addWeighted(ground, envelope, frame, 1.0 - envelope, 0.0, dst=frame)

    def _paint_run(
        self,
        frame: np.ndarray,
        run: _Run,
        baseline: float,
        drop_px: float,
        rgb: Rgb,
        alpha: float,
        upto: float | None = None,
    ) -> None:
        mask = run.mask
        if upto is not None:
            # Typed text shows up to where the next character starts.
            edge = int(round(run.origin + upto))
            mask = mask[:, : max(0, min(mask.shape[1], edge))]
        _blend(frame, mask, run.left, int(round(baseline + drop_px)) - run.ascent, rgb, alpha)

    def _draw_lines(
        self,
        frame: np.ndarray,
        card: Any,
        prepared: _Prepared,
        local: float,
        length: float,
        envelope: float,
    ) -> None:
        layout = prepared.layout
        if layout is None:
            return
        has_mark = bool(card.wordmark)
        phase = lines_end(length, True, has_mark)
        keep = envelope * lines_exit(local, length, True, has_mark)
        if keep <= 0.0:
            return
        size = layout["size"]
        rows = len(layout["rows"])
        typed = card.animation == "type"
        written = math.floor(typed_chars(local, layout["chars"], phase)) if typed else 0
        caret: tuple[float, float] | None = None
        for token, run in zip(layout["tokens"], prepared.runs):
            if token["chip"]:
                shown = chip_state(
                    card.animation, token["order"], layout["count"], token["row"], rows,
                    layout["chars"], local, phase,
                )
                box_mask, box_x, box_y = prepared.chip_box  # type: ignore[misc]
                _blend(frame, box_mask, box_x, box_y, prepared.text_rgb, keep * shown)
                self._paint_run(frame, run, token["baseline"], 0.0, prepared.text_rgb, keep * shown)
                continue
            if typed:
                visible = written - token["chars"]
                if caret is None:
                    caret = (token["x"], token["baseline"])
                if visible <= 0:
                    continue
                count = len(token["text"])
                upto = None if visible >= count else run.starts[visible]
                self._paint_run(
                    frame, run, token["baseline"], 0.0, prepared.text_rgb, keep, upto
                )
                caret = (
                    token["x"] + run.starts[min(visible, count)],
                    token["baseline"],
                )
                continue
            shown, drop, settled = token_state(
                card.animation, token["order"], layout["count"], token["row"], rows, local, phase
            )
            self._paint_run(
                frame,
                run,
                token["baseline"],
                drop * size,
                mix_rgb(prepared.accent_rgb, prepared.text_rgb, settled),
                keep * shown,
            )
        if typed and caret is not None and caret_on(local, layout["chars"], phase):
            spec = TITLE_CARDS["typed"]
            x0 = int(round(caret[0] + spec["caretGap"] * size))
            x1 = x0 + max(1, int(round(spec["caretWidth"] * size)))
            y0 = int(round(caret[1] - (self.cap_height + CARET_OVERSHOOT) * size))
            y1 = int(round(caret[1] + CARET_OVERSHOOT * size))
            block = np.full((max(1, y1 - y0), x1 - x0), 255, dtype=np.uint8)
            _blend(frame, block, x0, y0, prepared.accent_rgb, keep)

    def _draw_wordmark(
        self,
        frame: np.ndarray,
        card: Any,
        prepared: _Prepared,
        local: float,
        length: float,
        envelope: float,
    ) -> None:
        mark, run = prepared.wordmark, prepared.wordmark_run
        if mark is None or run is None:
            return
        has_lines = prepared.layout is not None
        shown, drop, settled = wordmark_state(card.animation, local, length, has_lines)
        self._paint_run(
            frame,
            run,
            mark["baseline"],
            drop * mark["size"],
            mix_rgb(prepared.accent_rgb, prepared.text_rgb, settled),
            envelope * shown,
        )
