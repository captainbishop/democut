from __future__ import annotations

import math
import re
from typing import Any, Literal, Optional, get_args

from pydantic import BaseModel, Field, field_validator, model_validator

MusicTrack = Literal["none", "calm", "pulse", "bright", "deep", "upload"]
EffectPack = Literal["soft", "crisp", "retro"]
MUSIC_FILE_PATTERN = r"^music-[0-9a-f]{8}\.m4a$"

_MUSIC_FILE = re.compile(MUSIC_FILE_PATTERN)

VOICE_VOLUME_MAX = 1.5
FADE_MAX_SEC = 10.0


def _level(value: Any, default: float, high: float = 1.0) -> float:
    """A saved level clamped into range, or the default when it is not a number."""
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
    ):
        return default
    return min(high, max(0.0, float(value)))


class VoiceSound(BaseModel):
    volume: float = Field(default=1.0, ge=0.0, le=VOICE_VOLUME_MAX)
    # A muted voice is left out of the export as well as the preview.
    muted: bool = False

    @field_validator("volume", mode="before")
    @classmethod
    def _volume_in_range(cls, value: Any) -> Any:
        return _level(value, 1.0, VOICE_VOLUME_MAX)


class MusicSound(BaseModel):
    track: MusicTrack = "none"
    # The uploaded file's name inside the project folder.
    file: Optional[str] = Field(default=None, pattern=MUSIC_FILE_PATTERN)
    volume: float = Field(default=0.25, ge=0.0, le=1.0)
    muted: bool = False
    # How far the music drops under speech: 0 leaves it alone, 1 silences it.
    duck: float = Field(default=0.6, ge=0.0, le=1.0)
    fadeIn: float = Field(default=1.0, ge=0.0, le=FADE_MAX_SEC)
    fadeOut: float = Field(default=2.0, ge=0.0, le=FADE_MAX_SEC)

    # A saved project must still open when a value is one this version does
    # not know, so each falls back instead of failing the load.
    @field_validator("track", mode="before")
    @classmethod
    def _known_track(cls, value: Any) -> Any:
        return value if value in get_args(MusicTrack) else "none"

    @field_validator("file", mode="before")
    @classmethod
    def _file_or_unset(cls, value: Any) -> Any:
        return value if isinstance(value, str) and _MUSIC_FILE.match(value) else None

    @field_validator("volume", mode="before")
    @classmethod
    def _volume_in_range(cls, value: Any) -> Any:
        return _level(value, 0.25)

    @field_validator("duck", mode="before")
    @classmethod
    def _duck_in_range(cls, value: Any) -> Any:
        return _level(value, 0.6)

    @field_validator("fadeIn", mode="before")
    @classmethod
    def _fade_in_range(cls, value: Any) -> Any:
        return _level(value, 1.0, FADE_MAX_SEC)

    @field_validator("fadeOut", mode="before")
    @classmethod
    def _fade_out_range(cls, value: Any) -> Any:
        return _level(value, 2.0, FADE_MAX_SEC)


class EffectsSound(BaseModel):
    enabled: bool = False
    volume: float = Field(default=0.6, ge=0.0, le=1.0)
    pack: EffectPack = "soft"
    clicks: bool = True
    typing: bool = True
    # Camera zoom-ins and title cards.
    whoosh: bool = True
    # Chapter titles.
    pop: bool = True

    @field_validator("pack", mode="before")
    @classmethod
    def _known_pack(cls, value: Any) -> Any:
        return value if value in get_args(EffectPack) else "soft"

    @field_validator("volume", mode="before")
    @classmethod
    def _volume_in_range(cls, value: Any) -> Any:
        return _level(value, 0.6)


class SoundDesign(BaseModel):
    """Voice level, music bed and sound effects for one project."""

    voice: VoiceSound = Field(default_factory=VoiceSound)
    music: MusicSound = Field(default_factory=MusicSound)
    effects: EffectsSound = Field(default_factory=EffectsSound)

    @model_validator(mode="before")
    @classmethod
    def _sections_or_defaults(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return {} if value is None else value
        return {
            key: section if isinstance(section, (dict, BaseModel)) else {}
            for key, section in value.items()
        }
