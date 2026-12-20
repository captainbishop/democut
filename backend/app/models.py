from __future__ import annotations

import math
import re
from typing import Any, Literal, Optional, get_args

from pydantic import BaseModel, Field, field_validator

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
CAPTION_SCALE_MIN = 0.5
CAPTION_SCALE_MAX = 2.5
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


class VideoStyle(BaseModel):
    aspectRatio: Literal["16:9", "16:10", "4:3", "1:1", "9:16"] = "16:9"
    padding: int = Field(ge=0, le=160, default=48)
    cornerRadius: int = Field(ge=0, le=48, default=18)
    shadow: bool = True
    backdrop: Backdrop = "midnight-indigo"
    backdropColor: str = Field(default="#1f1f23", pattern=HEX_COLOR_PATTERN)
    backdropColor2: str = Field(default="#0a0a0a", pattern=HEX_COLOR_PATTERN)
    backdropAngle: int = Field(ge=0, le=360, default=135)
    backdropImage: Optional[str] = Field(default=None, pattern=r"^backdrop-[0-9a-f]{8}\.jpg$")
    backdropBlur: int = Field(ge=0, le=40, default=0)
    captions: CaptionStyle = Field(default_factory=CaptionStyle)
    targetDurationSec: int = Field(ge=15, le=600, default=120)
    silenceMode: Literal["cut", "speedup"] = "cut"
    silenceSpeed: float = Field(ge=1.5, le=4.0, default=2.5)
    silenceThreshold: float = Field(ge=0.25, le=2.0, default=0.6)


class ChapterMarker(BaseModel):
    """A minimalist lower-third chapter title card anchored to source time."""

    id: str
    time: float = Field(ge=0.0)
    title: str = Field(min_length=1, max_length=60)
    durationSec: float = Field(ge=1.0, le=6.0, default=2.6)
    enabled: bool = True


class WaveformData(BaseModel):
    samplesPerSecond: int = 20
    peaks: list[float] = Field(default_factory=list)


class GenerationReceipt(BaseModel):
    """Who directed a generated walkthrough, and how."""

    engine: Literal["nexus", "local"]
    model: Optional[str] = None
    latencyMs: Optional[int] = None
    style: str = ""
    targetDurationSec: int = 60
    plannedSteps: int = 0
    recordedSteps: int = 0


class ProjectEDL(BaseModel):
    projectId: str
    source: SourceMedia
    words: list[TranscriptWord] = Field(default_factory=list)
    cuts: list[CutSegment] = Field(default_factory=list)
    zoomKeyframes: list[ZoomKeyframe] = Field(default_factory=list)
    chapters: list[ChapterMarker] = Field(default_factory=list)
    waveform: WaveformData = Field(default_factory=WaveformData)
    style: VideoStyle = Field(default_factory=VideoStyle)
    status: Literal["ingested", "analyzing", "ready", "error"] = "ingested"
    errorMessage: Optional[str] = None
    generation: Optional[GenerationReceipt] = None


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
