"""The ``set_sound`` tool: voice level, music bed and sound effects by text."""

from __future__ import annotations

from typing import Any

from ..models import ProjectEDL
from ..sound_models import FADE_MAX_SEC, VOICE_VOLUME_MAX, SoundDesign
from .sound_design import BED_IDS, EFFECT_PACKS, MUSIC_BEDS, PACK_IDS

MUSIC_CHOICES = ("none", *BED_IDS, "upload")
EFFECT_SWITCHES = ("clicks", "typing", "whoosh", "pop")
_SWITCH_NAMES = {
    "clicks": "click sounds",
    "typing": "typing sounds",
    "whoosh": "whooshes",
    "pop": "chapter pops",
}
_BED_LABELS = {bed["id"]: bed["label"] for bed in MUSIC_BEDS}

NO_MUSIC_YET = 'There is no music yet. Say "add background music" first.'
NO_UPLOAD_YET = "No music file is uploaded yet. Add one in the Sound section."


def _clamp(value: Any, low: float, high: float) -> float:
    return round(max(low, min(high, float(value))), 2)


def _percent(value: float) -> str:
    return f"{round(value * 100)}%"


def _seconds(value: float) -> str:
    return f"{value:g}s"


def _track_name(track: str) -> str:
    return "your uploaded track" if track == "upload" else _BED_LABELS.get(track, track)


def _listed(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def sound_values(edl: ProjectEDL) -> str:
    """The sound settings that differ from the defaults, named as the tool's arguments.

    Empty for the default sound, which the tool's schema already describes,
    so a project without sound design adds nothing to the model's prompt.
    """
    default = SoundDesign()
    voice, music, effects = edl.sound.voice, edl.sound.music, edl.sound.effects
    current = {
        "voiceVolume": (voice.volume, default.voice.volume),
        "voiceMuted": (voice.muted, default.voice.muted),
        "music": (music.track, default.music.track),
        "musicVolume": (music.volume, default.music.volume),
        "musicMuted": (music.muted, default.music.muted),
        "duck": (music.duck, default.music.duck),
        "fadeIn": (music.fadeIn, default.music.fadeIn),
        "fadeOut": (music.fadeOut, default.music.fadeOut),
        "effects": (effects.enabled, default.effects.enabled),
        "effectsVolume": (effects.volume, default.effects.volume),
        "pack": (effects.pack, default.effects.pack),
        **{
            name: (getattr(effects, name), getattr(default.effects, name))
            for name in EFFECT_SWITCHES
        },
    }
    changed = [
        f"{name}={value:g}" if isinstance(value, float) else f"{name}={value}"
        for name, (value, usual) in current.items()
        if value != usual
    ]
    if not changed:
        return ""
    return f"Sound now (the rest is at its default): {', '.join(changed)}.\n"


def _voice_summary(before: SoundDesign, after: SoundDesign) -> list[str]:
    old, new = before.voice, after.voice
    parts: list[str] = []
    if new.muted != old.muted:
        parts.append(
            "Voice muted. The export will have no voice either."
            if new.muted
            else "Voice back on."
        )
    if new.volume != old.volume:
        parts.append(f"Voice volume set to {_percent(new.volume)}.")
    return parts


def _music_summary(before: SoundDesign, after: SoundDesign) -> list[str]:
    old, new = before.music, after.music
    parts: list[str] = []
    if new.track != old.track:
        if new.track == "none":
            parts.append("Music removed.")
        else:
            parts.append(
                f"Music set to {_track_name(new.track)} at {_percent(new.volume)}."
            )
    elif new.volume != old.volume:
        parts.append(f"Music volume set to {_percent(new.volume)}.")
    if new.muted != old.muted:
        parts.append("Music muted." if new.muted else "Music back on.")
    if new.duck != old.duck:
        parts.append(
            "The music stays level under speech."
            if new.duck == 0
            else f"The music drops {_percent(new.duck)} under speech."
        )
    if new.fadeIn != old.fadeIn:
        parts.append(f"Music fades in over {_seconds(new.fadeIn)}.")
    if new.fadeOut != old.fadeOut:
        parts.append(f"Music fades out over {_seconds(new.fadeOut)}.")
    return parts


def _effects_summary(before: SoundDesign, after: SoundDesign) -> list[str]:
    old, new = before.effects, after.effects
    parts: list[str] = []
    on = [_SWITCH_NAMES[name] for name in EFFECT_SWITCHES if getattr(new, name)]
    if new.enabled != old.enabled:
        if new.enabled:
            parts.append(f"Sound effects on: {_listed(on)} ({new.pack} pack).")
        else:
            parts.append("Sound effects off.")
    elif new.enabled:
        added = [
            _SWITCH_NAMES[name]
            for name in EFFECT_SWITCHES
            if getattr(new, name) and not getattr(old, name)
        ]
        dropped = [
            _SWITCH_NAMES[name]
            for name in EFFECT_SWITCHES
            if getattr(old, name) and not getattr(new, name)
        ]
        if added:
            parts.append(f"Added {_listed(added)}.")
        if dropped:
            parts.append(f"Removed {_listed(dropped)}.")
    if new.pack != old.pack and (new.enabled == old.enabled or not new.enabled):
        parts.append(f"Sound effects use the {new.pack} pack.")
    if new.volume != old.volume:
        parts.append(f"Sound effects volume set to {_percent(new.volume)}.")
    return parts


def apply_sound_change(
    edl: ProjectEDL,
    *,
    voiceVolume: float | None = None,
    voiceMuted: bool | None = None,
    music: str | None = None,
    musicVolume: float | None = None,
    musicMuted: bool | None = None,
    duck: float | None = None,
    fadeIn: float | None = None,
    fadeOut: float | None = None,
    effects: bool | None = None,
    effectsVolume: float | None = None,
    pack: str | None = None,
    clicks: bool | None = None,
    typing: bool | None = None,
    whoosh: bool | None = None,
    pop: bool | None = None,
    reset: bool = False,
) -> tuple[ProjectEDL, str, dict[str, Any], bool]:
    """Apply the named sound settings. Returns (edl, summary, args, changed)."""
    if music is not None and music not in MUSIC_CHOICES:
        raise ValueError(f"Unsupported music '{music}'")
    if pack is not None and pack not in PACK_IDS:
        raise ValueError(f"Unsupported effect pack '{pack}'")
    switches = {"clicks": clicks, "typing": typing, "whoosh": whoosh, "pop": pop}
    named = {name: value for name, value in switches.items() if value is not None}
    args: dict[str, Any] = {
        key: value
        for key, value in {
            "voiceVolume": voiceVolume,
            "voiceMuted": voiceMuted,
            "music": music,
            "musicVolume": musicVolume,
            "musicMuted": musicMuted,
            "duck": duck,
            "fadeIn": fadeIn,
            "fadeOut": fadeOut,
            "effects": effects,
            "effectsVolume": effectsVolume,
            "pack": pack,
            **named,
        }.items()
        if value is not None
    }
    if reset:
        args["reset"] = True

    before = edl.sound
    after = SoundDesign() if reset else before.model_copy(deep=True)
    if reset:
        # The uploaded file stays with the project so it can be picked again.
        after.music.file = before.music.file

    if music == "upload" and not after.music.file:
        return edl, NO_UPLOAD_YET, args, False
    music_detail = any(
        value is not None for value in (musicVolume, musicMuted, duck, fadeIn, fadeOut)
    )
    if music is None and music_detail and after.music.track == "none":
        return edl, NO_MUSIC_YET, args, False

    if voiceVolume is not None:
        after.voice.volume = _clamp(voiceVolume, 0.0, VOICE_VOLUME_MAX)
    if voiceMuted is not None:
        after.voice.muted = bool(voiceMuted)

    if music is not None:
        after.music.track = music  # type: ignore[assignment]
        if music != "none" and musicMuted is None:
            after.music.muted = False
    if musicVolume is not None:
        after.music.volume = _clamp(musicVolume, 0.0, 1.0)
    if musicMuted is not None:
        after.music.muted = bool(musicMuted)
    if duck is not None:
        after.music.duck = _clamp(duck, 0.0, 1.0)
    if fadeIn is not None:
        after.music.fadeIn = _clamp(fadeIn, 0.0, FADE_MAX_SEC)
    if fadeOut is not None:
        after.music.fadeOut = _clamp(fadeOut, 0.0, FADE_MAX_SEC)

    turning_on = [name for name, value in named.items() if value]
    if not after.effects.enabled and effects is None and turning_on:
        # Asking for one sound while effects are off means that sound alone.
        after.effects.enabled = True
        for name in EFFECT_SWITCHES:
            setattr(after.effects, name, name in turning_on)
    else:
        for name, value in named.items():
            setattr(after.effects, name, bool(value))
    if effects is not None:
        after.effects.enabled = bool(effects)
        if effects and not any(getattr(after.effects, name) for name in EFFECT_SWITCHES):
            for name in EFFECT_SWITCHES:
                setattr(after.effects, name, True)
    if pack is not None:
        after.effects.pack = pack  # type: ignore[assignment]
    if effectsVolume is not None:
        after.effects.volume = _clamp(effectsVolume, 0.0, 1.0)

    if after == before:
        return edl, _already(before, args), args, False

    parts = (
        ["Sound settings back to their defaults."]
        if reset
        else [
            *_voice_summary(before, after),
            *_music_summary(before, after),
            *_effects_summary(before, after),
        ]
    )
    new_edl = edl.model_copy(deep=True)
    new_edl.sound = after
    return new_edl, " ".join(parts) or "Sound updated.", args, True


def _already(sound: SoundDesign, args: dict[str, Any]) -> str:
    """Say what is already so, for a request that changed nothing."""
    if args.get("reset"):
        return "The sound settings are already at their defaults."
    if args.get("music") == "none":
        return "There is no music to remove."
    if "music" in args:
        return f"The music is already {_track_name(sound.music.track)}."
    if "voiceMuted" in args:
        return "The voice is already muted." if sound.voice.muted else "The voice is already on."
    if args.get("effects") is False:
        return "Sound effects are already off."
    if "effects" in args or any(name in args for name in EFFECT_SWITCHES):
        return "Those sound effects are already set that way."
    if "pack" in args:
        return f"Sound effects already use the {sound.effects.pack} pack."
    return "The sound is already set that way."


_BED_GUIDE = " ".join(f"{bed['id']}: {bed['hint'].lower()}." for bed in MUSIC_BEDS)
_PACK_GUIDE = " ".join(f"{pack['id']}: {pack['hint'].lower()}." for pack in EFFECT_PACKS)

SET_SOUND_DESCRIPTION = (
    "Change the sound: the voice, background music and sound effects. Pass "
    "only what the user asked to change. Use for 'add background music', "
    "'turn the music down', 'no music', 'mute the voice', 'remove the "
    "voice-over', 'add click sounds', 'no sound effects'. Volumes are 0 to 1 "
    "(the voice goes to 1.5); for 'a bit louder' or 'quieter' step the "
    "current value by about 0.1. The project context lists the sound "
    "settings that differ from their defaults."
)
SET_SOUND_PROPERTIES: dict[str, Any] = {
    "voiceVolume": {
        "type": "number",
        "description": "Voice volume, 0 to 1.5. 1 is as recorded and the default.",
    },
    "voiceMuted": {
        "type": "boolean",
        "description": (
            "True removes the voice from the preview and the export, for a "
            "video with music only. False brings it back."
        ),
    },
    "music": {
        "type": "string",
        "enum": list(MUSIC_CHOICES),
        "description": (
            "Background music. none: no music. "
            f"{_BED_GUIDE} upload: the user's own uploaded track. "
            "For 'add music' with no style named, use calm."
        ),
    },
    "musicVolume": {"type": "number", "description": "Music volume, 0 to 1. 0.25 is the default."},
    "musicMuted": {"type": "boolean", "description": "Silence the music but keep the choice."},
    "duck": {
        "type": "number",
        "description": (
            "How far the music drops while someone is speaking, 0 to 1. "
            "0 keeps it level, 0.6 is the default, 1 silences it under speech."
        ),
    },
    "fadeIn": {
        "type": "number",
        "description": "Seconds the music takes to fade in at the start, 0 to 10. Default 1.",
    },
    "fadeOut": {
        "type": "number",
        "description": "Seconds the music takes to fade out at the end, 0 to 10. Default 2.",
    },
    "effects": {"type": "boolean", "description": "Turn all sound effects on or off. Off by default."},
    "effectsVolume": {"type": "number", "description": "Sound effects volume, 0 to 1. Default 0.6."},
    "pack": {
        "type": "string",
        "enum": list(PACK_IDS),
        "description": f"How the effects sound. {_PACK_GUIDE} Default soft.",
    },
    "clicks": {"type": "boolean", "description": "A click sound on each mouse click."},
    "typing": {"type": "boolean", "description": "A tick on each typed key."},
    "whoosh": {
        "type": "boolean",
        "description": "A whoosh when the camera zooms in or a title card starts.",
    },
    "pop": {
        "type": "boolean",
        "description": (
            "A pop when a chapter title appears. Naming one of these four "
            "while effects are off turns effects on with only the ones named."
        ),
    },
    "reset": {"type": "boolean", "description": "True puts every sound setting back to its default."},
}
