from __future__ import annotations

import math
import re
from typing import Any, Literal, Optional, get_args

from pydantic import BaseModel, Field, field_validator

from .sound_models import SoundDesign

BackdropPreset = Literal[
    "midnight-indigo",
    "ember-slate",
    "emerald-dusk",
    "aurora",
    "orchid",
    "sunset",
    "ocean",
    "lagoon",
    "peach",
    "mist",
    "clean-dark",
    "steel",
    "solid-black",
    "solid-charcoal",
    "solid-navy",
    "solid-forest",
    "solid-sand",
    "solid-white",
]
Backdrop = Literal[
    BackdropPreset,
    "custom-color",
    "custom-gradient",
    "custom-image",
]
HEX_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"
CaptionPreset = Literal["pill", "minimal", "outline", "band", "karaoke", "pop"]
CaptionFont = Literal[
    "default",
    "inter",
    "montserrat",
    "roboto-slab",
    "jetbrains-mono",
    "bebas-neue",
    "comfortaa",
]
ThemeId = Literal[
    "midnight",
    "clean-light",
    "paper",
    "graphite",
    "aurora",
    "sunset",
    "ocean",
    "terminal",
    "blueprint",
    "mono",
]
CAPTION_SCALE_MIN = 0.5
CAPTION_SCALE_MAX = 2.5
# The strength that draws the drop shadow as it was before it had one.
DEFAULT_SHADOW_STRENGTH = 0.5
_HEX_COLOR = re.compile(HEX_COLOR_PATTERN)


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


class SourceMedia(BaseModel):
    filename: str
    width: int
    height: int
    fps: float
    duration: float
    hasAudio: bool = True
    mediaUrl: str = ""


class TranscriptWord(BaseModel):
    id: str
    text: str
    start: float
    end: float
    confidence: float = 1.0
    kind: Literal["word", "filler", "retake"] = "word"
    cut: bool = False
    cutReason: Optional[Literal["manual", "filler", "retake", "silence"]] = None


class CutSegment(BaseModel):
    id: str
    start: float
    end: float
    reason: Literal["silence", "filler", "retake", "manual"]
    enabled: bool = True


class ZoomKeyframe(BaseModel):
    id: str
    start: float
    end: float
    targetX: float = Field(ge=0.0, le=1.0, default=0.5)
    targetY: float = Field(ge=0.0, le=1.0, default=0.5)
    scale: float = Field(ge=1.0, le=3.0, default=1.65)
    easeIn: float = Field(ge=0.05, le=2.0, default=0.45)
    easeOut: float = Field(ge=0.05, le=2.0, default=0.45)
    source: Literal["auto", "manual"] = "auto"
    enabled: bool = True


class ClickMarker(BaseModel):
    """A zoom marker pinned by clicking on the live recording preview."""

    t: float = Field(ge=0.0)
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    scale: float = Field(ge=1.0, le=3.0, default=1.75)
    holdSec: float = Field(ge=0.5, le=10.0, default=2.4)


class CaptionStyle(BaseModel):
    enabled: bool = True
    position: Literal["bottom", "top"] = "bottom"
    highlightActiveWord: bool = True
    size: Literal["small", "medium", "large"] = "medium"
    preset: CaptionPreset = "pill"
    font: CaptionFont = "default"
    # Multiplies the small, medium or large size.
    scale: float = Field(default=1.0, ge=CAPTION_SCALE_MIN, le=CAPTION_SCALE_MAX)
    # None keeps the preset's own color.
    textColor: Optional[str] = Field(default=None, pattern=HEX_COLOR_PATTERN)
    accentColor: Optional[str] = Field(default=None, pattern=HEX_COLOR_PATTERN)
    boxColor: Optional[str] = Field(default=None, pattern=HEX_COLOR_PATTERN)
    boxOpacity: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    uppercase: bool = False

    # A saved project must still open when one of these values is one this
    # version does not know, so each falls back instead of failing the load.
    @field_validator("font", mode="before")
    @classmethod
    def _known_font(cls, value: Any) -> Any:
        return value if value in get_args(CaptionFont) else "default"

    @field_validator("scale", mode="before")
    @classmethod
    def _scale_in_range(cls, value: Any) -> Any:
        if not _is_number(value):
            return 1.0
        return min(CAPTION_SCALE_MAX, max(CAPTION_SCALE_MIN, float(value)))

    @field_validator("textColor", "accentColor", "boxColor", mode="before")
    @classmethod
    def _hex_or_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and _HEX_COLOR.match(value):
            return value.lower()
        return None

    @field_validator("boxOpacity", mode="before")
    @classmethod
    def _opacity_in_range(cls, value: Any) -> Any:
        if not _is_number(value):
            return None
        return min(1.0, max(0.0, float(value)))


CursorShape = Literal["arrow", "hand", "dot", "ring"]
ClickEffect = Literal["ripple", "ring", "none"]
CURSOR_SIZE_MIN = 0.5
CURSOR_SIZE_MAX = 3.0


class CursorStyle(BaseModel):
    """How the recorded pointer is drawn over the footage."""

    visible: bool = True
    shape: CursorShape = "arrow"
    # Multiplies the base size.
    size: float = Field(default=1.0, ge=CURSOR_SIZE_MIN, le=CURSOR_SIZE_MAX)
    # None keeps the shape's own color.
    color: Optional[str] = Field(default=None, pattern=HEX_COLOR_PATTERN)
    clickEffect: ClickEffect = "ripple"
    clickColor: Optional[str] = Field(default=None, pattern=HEX_COLOR_PATTERN)
    # 0 follows the recorded path exactly, 1 eases it the most.
    smoothing: float = Field(default=0.5, ge=0.0, le=1.0)
    hideWhenIdle: bool = False

    # As with captions, an unknown value falls back instead of failing the load.
    @field_validator("shape", mode="before")
    @classmethod
    def _known_shape(cls, value: Any) -> Any:
        return value if value in get_args(CursorShape) else "arrow"

    @field_validator("clickEffect", mode="before")
    @classmethod
    def _known_effect(cls, value: Any) -> Any:
        return value if value in get_args(ClickEffect) else "ripple"

    @field_validator("size", mode="before")
    @classmethod
    def _size_in_range(cls, value: Any) -> Any:
        if not _is_number(value):
            return 1.0
        return min(CURSOR_SIZE_MAX, max(CURSOR_SIZE_MIN, float(value)))

    @field_validator("smoothing", mode="before")
    @classmethod
    def _smoothing_in_range(cls, value: Any) -> Any:
        if not _is_number(value):
            return 0.5
        return min(1.0, max(0.0, float(value)))

    @field_validator("color", "clickColor", mode="before")
    @classmethod
    def _hex_or_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and _HEX_COLOR.match(value):
            return value.lower()
        return None


class VideoLook(BaseModel):
    """Picture adjustments for the recording. Every value is 0 when untouched."""

    brightness: float = Field(default=0.0, ge=-1.0, le=1.0)
    contrast: float = Field(default=0.0, ge=-1.0, le=1.0)
    saturation: float = Field(default=0.0, ge=-1.0, le=1.0)
    warmth: float = Field(default=0.0, ge=-1.0, le=1.0)
    vignette: float = Field(default=0.0, ge=0.0, le=1.0)

    @field_validator("brightness", "contrast", "saturation", "warmth", mode="before")
    @classmethod
    def _signed_amount(cls, value: Any) -> Any:
        return min(1.0, max(-1.0, float(value))) if _is_number(value) else 0.0

    @field_validator("vignette", mode="before")
    @classmethod
    def _amount(cls, value: Any) -> Any:
        return min(1.0, max(0.0, float(value))) if _is_number(value) else 0.0


class VideoStyle(BaseModel):
    aspectRatio: Literal["16:9", "16:10", "4:3", "1:1", "9:16"] = "16:9"
    padding: int = Field(ge=0, le=160, default=48)
    cornerRadius: int = Field(ge=0, le=48, default=18)
    shadow: bool = True
    shadowStrength: float = Field(default=DEFAULT_SHADOW_STRENGTH, ge=0.0, le=1.0)
    # The theme applied last. Its values are copied into the style, so this
    # only says where they came from.
    theme: Optional[ThemeId] = None
    # The one highlight color of the video. None keeps each part's own color.
    accentColor: Optional[str] = Field(default=None, pattern=HEX_COLOR_PATTERN)
    headingFont: CaptionFont = "default"
    look: VideoLook = Field(default_factory=VideoLook)
    backdrop: Backdrop = "midnight-indigo"
    backdropColor: str = Field(default="#1f1f23", pattern=HEX_COLOR_PATTERN)
    backdropColor2: str = Field(default="#0a0a0a", pattern=HEX_COLOR_PATTERN)
    backdropAngle: int = Field(ge=0, le=360, default=135)
    backdropImage: Optional[str] = Field(default=None, pattern=r"^backdrop-[0-9a-f]{8}\.jpg$")
    backdropBlur: int = Field(ge=0, le=40, default=0)
    captions: CaptionStyle = Field(default_factory=CaptionStyle)
    cursor: CursorStyle = Field(default_factory=CursorStyle)
    targetDurationSec: int = Field(ge=15, le=600, default=120)
    silenceMode: Literal["cut", "speedup"] = "cut"
    silenceSpeed: float = Field(ge=1.5, le=4.0, default=2.5)
    silenceThreshold: float = Field(ge=0.25, le=2.0, default=0.6)

    # As with captions, a value this version does not know falls back
    # instead of failing the load.
    @field_validator("shadowStrength", mode="before")
    @classmethod
    def _strength_in_range(cls, value: Any) -> Any:
        if not _is_number(value):
            return DEFAULT_SHADOW_STRENGTH
        return min(1.0, max(0.0, float(value)))

    @field_validator("theme", mode="before")
    @classmethod
    def _known_theme(cls, value: Any) -> Any:
        return value if value in get_args(ThemeId) else None

    @field_validator("accentColor", mode="before")
    @classmethod
    def _accent_or_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and _HEX_COLOR.match(value):
            return value.lower()
        return None

    @field_validator("headingFont", mode="before")
    @classmethod
    def _known_heading_font(cls, value: Any) -> Any:
        return value if value in get_args(CaptionFont) else "default"

    @field_validator("look", mode="before")
    @classmethod
    def _look_or_untouched(cls, value: Any) -> Any:
        return value if isinstance(value, (dict, VideoLook)) else {}


class ChapterMarker(BaseModel):
    """A minimalist lower-third chapter title card anchored to source time."""

    id: str
    time: float = Field(ge=0.0)
    title: str = Field(min_length=1, max_length=60)
    durationSec: float = Field(ge=1.0, le=6.0, default=2.6)
    enabled: bool = True


TitleCardKind = Literal["title", "section", "end"]
TitleCardAnimation = Literal["words", "rise", "fade", "type"]
TitleCardGround = Literal["auto", "light", "dark", "blur"]
TITLE_CARD_MIN_SEC = 1.0
TITLE_CARD_MAX_SEC = 10.0
TITLE_CARD_MAX_LINES = 3
TITLE_CARD_LINE_CHARS = 80
TITLE_CARD_CHIP_CHARS = 24
TITLE_CARD_WORDMARK_CHARS = 40


def _short_text(value: Any, limit: int) -> Optional[str]:
    if not isinstance(value, str):
        return None
    return " ".join(value.split())[:limit].strip() or None


class TitleCard(BaseModel):
    """A title that fills the whole frame for a moment, anchored to source time."""

    id: str
    start: float = Field(ge=0.0)
    duration: float = Field(ge=TITLE_CARD_MIN_SEC, le=TITLE_CARD_MAX_SEC, default=2.8)
    lines: list[str] = Field(default_factory=list, max_length=TITLE_CARD_MAX_LINES)
    kind: TitleCardKind = "title"
    # A short label drawn in a rounded chip after the last line.
    chip: Optional[str] = Field(default=None, max_length=TITLE_CARD_CHIP_CHARS)
    # A product name, set larger than the lines.
    wordmark: Optional[str] = Field(default=None, max_length=TITLE_CARD_WORDMARK_CHARS)
    animation: TitleCardAnimation = "words"
    ground: TitleCardGround = "auto"
    # None uses the project's accent color.
    accent: Optional[str] = Field(default=None, pattern=HEX_COLOR_PATTERN)
    align: Literal["center", "left"] = "center"
    enabled: bool = True

    # As with captions, a value this version does not know falls back
    # instead of failing the load.
    @field_validator("start", mode="before")
    @classmethod
    def _start_in_range(cls, value: Any) -> Any:
        return max(0.0, float(value)) if _is_number(value) else 0.0

    @field_validator("duration", mode="before")
    @classmethod
    def _duration_in_range(cls, value: Any) -> Any:
        if not _is_number(value):
            return 2.8
        return min(TITLE_CARD_MAX_SEC, max(TITLE_CARD_MIN_SEC, float(value)))

    @field_validator("lines", mode="before")
    @classmethod
    def _clean_lines(cls, value: Any) -> Any:
        if isinstance(value, str):
            value = value.splitlines()
        if not isinstance(value, (list, tuple)):
            return []
        lines = [_short_text(line, TITLE_CARD_LINE_CHARS) for line in value]
        return [line for line in lines if line][:TITLE_CARD_MAX_LINES]

    @field_validator("chip", mode="before")
    @classmethod
    def _clean_chip(cls, value: Any) -> Any:
        return _short_text(value, TITLE_CARD_CHIP_CHARS)

    @field_validator("wordmark", mode="before")
    @classmethod
    def _clean_wordmark(cls, value: Any) -> Any:
        return _short_text(value, TITLE_CARD_WORDMARK_CHARS)

    @field_validator("kind", mode="before")
    @classmethod
    def _known_kind(cls, value: Any) -> Any:
        return value if value in get_args(TitleCardKind) else "title"

    @field_validator("animation", mode="before")
    @classmethod
    def _known_animation(cls, value: Any) -> Any:
        return value if value in get_args(TitleCardAnimation) else "words"

    @field_validator("ground", mode="before")
    @classmethod
    def _known_ground(cls, value: Any) -> Any:
        return value if value in get_args(TitleCardGround) else "auto"

    @field_validator("align", mode="before")
    @classmethod
    def _known_align(cls, value: Any) -> Any:
        return "left" if value == "left" else "center"

    @field_validator("accent", mode="before")
    @classmethod
    def _hex_or_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and _HEX_COLOR.match(value):
            return value.lower()
        return None


class WaveformData(BaseModel):
    samplesPerSecond: int = 20
    peaks: list[float] = Field(default_factory=list)


WalkthroughFormat = Literal["film", "tour"]


class GenerationReceipt(BaseModel):
    """Who directed a generated walkthrough, and how."""

    engine: Literal["nexus", "local"]
    model: Optional[str] = None
    latencyMs: Optional[int] = None
    style: str = ""
    targetDurationSec: int = 60
    plannedSteps: int = 0
    recordedSteps: int = 0
    # Length of the finished take, next to the length that was asked for.
    recordedDurationSec: Optional[float] = None
    # Director calls the local director answered in place of Nexus, and why.
    fallbacks: list[str] = Field(default_factory=list)
    # Plain sentences about what the walkthrough could and could not show.
    notes: list[str] = Field(default_factory=list)
    format: Optional[WalkthroughFormat] = None
    narration: Optional[bool] = None
    theme: Optional[str] = None
    accentColor: Optional[str] = None
    # One sentence on why the theme and accent were chosen.
    look: str = ""


class PointerEvent(BaseModel):
    """Something the pointer or keyboard did, in source time."""

    t: float = Field(ge=0.0)
    kind: Literal["click", "key", "scroll"]
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)


class PointerTrack(BaseModel):
    """Where the pointer was during the recording, and what it did.

    Each sample is ``[t, x, y]``: source time in seconds, then the position
    as a share of the source frame's width and height.
    """

    samples: list[tuple[float, float, float]] = Field(default_factory=list)
    events: list[PointerEvent] = Field(default_factory=list)

    @field_validator("samples", mode="before")
    @classmethod
    def _usable_samples(cls, value: Any) -> Any:
        if not isinstance(value, (list, tuple)):
            return []
        kept = [
            (max(0.0, float(item[0])), *(min(1.0, max(0.0, float(v))) for v in item[1:]))
            for item in value
            if isinstance(item, (list, tuple))
            and len(item) == 3
            and all(_is_number(v) for v in item)
        ]
        return sorted(kept, key=lambda item: item[0])

    @field_validator("events", mode="after")
    @classmethod
    def _events_in_order(cls, value: list[PointerEvent]) -> list[PointerEvent]:
        return sorted(value, key=lambda event: event.t)

    def within(self, duration: float) -> "PointerTrack":
        """The track with every time held inside a video ``duration`` seconds long."""
        last = max(0.0, float(duration))
        return PointerTrack(
            samples=[(min(t, last), x, y) for t, x, y in self.samples],
            events=[event.model_copy(update={"t": min(event.t, last)}) for event in self.events],
        )


class ProjectEDL(BaseModel):
    projectId: str
    source: SourceMedia
    words: list[TranscriptWord] = Field(default_factory=list)
    cuts: list[CutSegment] = Field(default_factory=list)
    zoomKeyframes: list[ZoomKeyframe] = Field(default_factory=list)
    chapters: list[ChapterMarker] = Field(default_factory=list)
    cards: list[TitleCard] = Field(default_factory=list)
    waveform: WaveformData = Field(default_factory=WaveformData)
    style: VideoStyle = Field(default_factory=VideoStyle)
    sound: SoundDesign = Field(default_factory=SoundDesign)
    status: Literal["ingested", "analyzing", "ready", "error"] = "ingested"
    errorMessage: Optional[str] = None
    generation: Optional[GenerationReceipt] = None
    # Recorded for generated walkthroughs. Uploads and older projects have none.
    pointer: Optional[PointerTrack] = None

    @field_validator("cards", mode="before")
    @classmethod
    def _usable_cards(cls, value: Any) -> Any:
        """Keep the cards that have an id, so one bad entry cannot fail the load."""
        if not isinstance(value, (list, tuple)):
            return []
        return [
            item
            for item in value
            if isinstance(item, TitleCard)
            or (isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"])
        ]


class ProjectSummary(BaseModel):
    projectId: str
    filename: str
    duration: float
    editedDuration: float
    cutCount: int
    zoomCount: int
    status: str
    updatedAt: float


ExportPreset = Literal["studio-1080p", "social-720p", "preview-gif"]


class ExportRequest(BaseModel):
    preset: ExportPreset = "studio-1080p"


class RepoDemoRequest(BaseModel):
    repoUrl: str
    title: Optional[str] = None
    backdrop: BackdropPreset = "midnight-indigo"
    mode: Literal["walkthrough", "product", "technical"] = "product"
    liveUrl: Optional[str] = None
    targetDurationSec: int = Field(default=60, ge=20, le=180)
    # Walkthroughs only. A film tells the story with title cards over music, a tour is narrated.
    format: WalkthroughFormat = "film"
    # None gives the format's own default: off for a film, on for a tour.
    narration: Optional[bool] = None
    useFireworks: bool = True
    useElevenLabs: bool = False
    elevenlabsVoiceId: Optional[str] = None


class RepoDemoJob(BaseModel):
    jobId: str
    status: Literal["queued", "running", "completed", "failed"] = "queued"
    stage: str = "queued"
    message: str = "Queued"
    progress: float = Field(ge=0.0, le=1.0, default=0.0)
    projectId: Optional[str] = None
    error: Optional[str] = None


class ElevenLabsVoiceoverRequest(BaseModel):
    script: str = Field(min_length=1, max_length=20000)
    voiceId: Optional[str] = None
    modelId: Optional[str] = None
    mode: Literal["auto", "replace", "at"] = "replace"
    startTime: float = 0.0
    endTime: Optional[float] = None
    useFireworks: bool = False
    skipTranscription: bool = False


class CommandRequest(BaseModel):
    instruction: str
    useFireworks: bool = True


class CommandAction(BaseModel):
    tool: str
    summary: str
    # False when the tool ran but left the project as it was.
    changed: bool = True


class CommandUnapplied(BaseModel):
    """A part of an instruction that changed nothing, and why."""

    text: str
    reason: Literal["not_understood", "negated", "needs_model", "failed"]
    detail: str = ""
    suggestion: str = ""


class CommandResponse(BaseModel):
    edl: ProjectEDL
    actions: list[CommandAction]
    engine: Literal["fireworks", "local"]
    message: str
    model: Optional[str] = None
    latencyMs: Optional[int] = None
    unapplied: list[CommandUnapplied] = Field(default_factory=list)


class ExportJobStatus(BaseModel):
    jobId: str
    projectId: str
    status: Literal["queued", "rendering", "completed", "failed"]
    progress: float = Field(ge=0.0, le=1.0, default=0.0)
    message: str = ""
    outputUrl: Optional[str] = None
    error: Optional[str] = None
    preset: ExportPreset = "studio-1080p"
    fileSizeBytes: Optional[int] = None
