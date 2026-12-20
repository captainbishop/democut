"""Everyday wording for sound, read into ``set_sound`` calls without a model."""

from __future__ import annotations

import re
from typing import Any

from ..models import ProjectEDL
from .director_phrases import strip_lead_in
from .sound_design import BED_IDS

_MUSIC = re.compile(
    r"\b(?:music|soundtrack|backing\s+track|background\s+(?:track|tune)|song|tune)\b", re.I
)
_VOICE = re.compile(
    r"\b(?:voice[\s-]?overs?|narration|narrator|commentary|voice)\b", re.I
)
_EFFECTS = re.compile(
    r"\b(?:sound\s+effects?|sound\s+fx|sfx|effects|sounds|noises|whoosh(?:es)?|swoosh(?:es)?)\b",
    re.I,
)
# Words that point at a place in the video, where "cut the music section"
# is about the footage and not the soundtrack.
_ABOUT_FOOTAGE = re.compile(
    r"\b(?:section|part|chapter|scene|clip|segment|title|called|named|zooms?"
    r"|captions?|subtitles?|the\s+word|where|when\s+(?:i|we|he|she|they)\s+"
    r"(?:say|said|says|mention|mentioned))\b"
    r"|\d+\s*:\s*\d+",
    re.I,
)
_CUT_VERB = re.compile(r"^(?:cut|trim|delete|remove|erase|take\s+out)\b", re.I)

_OFF = (
    r"(?:no|without|remove|delete|drop|kill|stop|cut|trim|erase|lose|disable|strip"
    r"|take\s+out|get\s+rid\s+of|(?:turn|switch)\s+off)"
)
_OFF_BEFORE = re.compile(rf"\b{_OFF}\b", re.I)
_OFF_AFTER = re.compile(r"\b(?:off|out|gone|away)\s*$", re.I)
_ON = re.compile(
    r"\b(?:add|use|play|put|give|include|enable|want|need|with|have|(?:turn|switch)\s+on)\b"
    r"|\bon\s*$",
    re.I,
)
_MUTE = re.compile(r"\b(?:mute|silence|silent)\b", re.I)
_UNMUTE = re.compile(
    r"\bunmute\b|\b(?:bring|put|turn|switch|add|want|get)\b.*\b(?:back|on)\b"
    r"|\brestore\b|\bback\s+on\b|\bon\s+again\b",
    re.I,
)
_MUSIC_ONLY = re.compile(r"^(?:just|only)\s+(?:the\s+)?music$|^music\s+only$", re.I)

_UP = re.compile(
    r"\b(?:louder|raise|increase|boost|turn(?:ed)?\s+(?:\w+\s+){0,3}up|up|more|too\s+(?:quiet|soft|low))\b",
    re.I,
)
_DOWN = re.compile(
    r"\b(?:quieter|softer|lower|reduce|decrease|turn(?:ed)?\s+(?:\w+\s+){0,3}down|down|less"
    r"|too\s+loud|not\s+so\s+loud)\b",
    re.I,
)
_A_BIT = re.compile(r"\b(?:a\s+(?:bit|little|touch|tad|hair)|slightly|somewhat)\b", re.I)
_A_LOT = re.compile(r"\b(?:a\s+lot|lots|much|way|far|really)\b", re.I)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent)", re.I)
_SECONDS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:seconds?|secs?|s)\b", re.I)

_UNDER_SPEECH = re.compile(
    r"\b(?:when|while|whenever|as|under|during|behind|beneath)\b.*"
    r"\b(?:talk(?:ing)?|speak(?:ing)?|speech|voice|narrat\w+|say\s+something|words)\b"
    r"|\bduck(?:ing|ed|s)?\b",
    re.I,
)
_KEEP_LEVEL = re.compile(r"\b(?:stop|no|without)\s+duck|\b(?:level|steady|constant|same)\b", re.I)
_FADE = re.compile(r"\bfad(?:e|es|ed|ing)\b", re.I)
_FADE_IN = re.compile(r"\bfad\w+\b.*\bin\b|\b(?:at|from)\s+the\s+(?:start|beginning)\b", re.I)
_FADE_OUT = re.compile(r"\bfad\w+\b.*\b(?:out|away)\b|\b(?:at|to(?:wards?)?)\s+the\s+end\b", re.I)
_NO_FADE = re.compile(rf"\b(?:{_OFF}|hard|sudden|abrupt)\b.*\bfad\w+|\bfad\w+\b.*\boff\b", re.I)

_BED_WORDS = {
    "calm": r"calm|relax(?:ed|ing)?|chill(?:ed)?|mellow|gentle|soft|warm|ambient|peaceful|slow",
    "pulse": r"puls(?:e|ing)|rhythm(?:ic)?|steady|driving|beat|energetic",
    "bright": r"bright|happy|cheerful|light|playful|pluck(?:ed|y)?|sparkl(?:y|ing)|uplifting|positive|fun",
    "deep": r"deep|dark|cinematic|dramatic|moody|epic|serious|bass|movie",
}
_BED = {bed: re.compile(rf"\b(?:{words})\b", re.I) for bed, words in _BED_WORDS.items()}
_OWN_TRACK = re.compile(
    r"\b(?:my|our|uploaded|own)\s+(?:own\s+)?(?:uploaded\s+)?(?:music|track|song|tune|file|upload)\b",
    re.I,
)
_UPBEAT = re.compile(r"\b(?:upbeat|livel(?:y|ier)|more\s+energy|peppier|more\s+energetic)\b", re.I)
_CALMER = re.compile(r"\b(?:calmer|more\s+(?:relaxed|chill|mellow|gentle)|slower|less\s+busy)\b", re.I)
_DIFFERENT = re.compile(
    r"\b(?:different|another|other|change|switch|swap|next)\b", re.I
)
# From the least to the most lively bed.
_ENERGY = ("deep", "calm", "pulse", "bright")

_KIND_WORDS = {
    "clicks": r"click(?:s|ing)?|mouse",
    "typing": r"typ(?:e|ing)|key(?:s|board|stroke|strokes|press|presses)?|typewriter",
    "whoosh": r"whoosh(?:es|ing)?|swoosh(?:es|ing)?|swish|transition",
    "pop": r"pop(?:s|ping)?",
}
_KIND = {
    kind: re.compile(rf"\b(?:{words})\s+(?:sounds?|noises?|sfx|effects?)\b", re.I)
    for kind, words in _KIND_WORDS.items()
}
_KIND["whoosh"] = re.compile(
    r"\b(?:whoosh(?:es|ing)?|swoosh(?:es|ing)?)\b|\b(?:swish|transition)\s+(?:sounds?|noises?|sfx|effects?)\b",
    re.I,
)
_PACK_WORDS = {
    "soft": r"soft|softer|muted|gentle|subtle",
    "crisp": r"crisp|crisper|sharp|mechanical|clicky|snappy",
    "retro": r"retro|arcade|8[\s-]?bit|chiptune|game(?:y)?",
}
_PACK = {pack: re.compile(rf"\b(?:{words})\b", re.I) for pack, words in _PACK_WORDS.items()}
_EFFECTS_NOUN = re.compile(r"\b(?:sound\s+effects?|sound\s+fx|sfx|effects)\b", re.I)
_RESET = re.compile(
    r"\b(?:reset|default)\b.*\b(?:sound|audio)\b|\b(?:sound|audio)\b.*\b(?:reset|defaults?)\b",
    re.I,
)

_STEPS = {"voice": (0.1, 0.2, 0.4), "music": (0.05, 0.1, 0.2), "effects": (0.1, 0.2, 0.3)}
_LIMITS = {"voice": 1.5, "music": 1.0, "effects": 1.0}


def _call(**arguments: Any) -> dict[str, Any]:
    return {"name": "set_sound", "arguments": arguments}


def _spoken(edl: ProjectEDL, text: str, pattern: re.Pattern[str]) -> bool:
    """True when the subject named in the clause is also a word in the transcript."""
    match = pattern.search(text)
    if match is None:
        return False
    named = match.group(0).lower()
    return any(word.text.lower().strip(".,!?;:\"'") == named for word in edl.words)


def _volume(text: str, current: float, channel: str) -> float | None:
    """The level a clause asks for, as a number, a percentage or a step."""
    high = _LIMITS[channel]
    percent = _PERCENT.search(text)
    up, down = _UP.search(text), _DOWN.search(text)
    if percent:
        amount = float(percent.group(1)) / 100.0
        if re.search(r"\bby\b", text) and (up or down):
            amount = current + amount if up and not down else current - amount
        return round(max(0.0, min(high, amount)), 2)
    if re.search(r"\bhalf\b", text):
        return round(min(high, 0.5), 2)
    if not up and not down:
        return None
    small, normal, large = _STEPS[channel]
    step = small if _A_BIT.search(text) else large if _A_LOT.search(text) else normal
    # "Turn the music down" and "too loud" both have a down word, so down wins.
    return round(max(0.0, min(high, current - step if down else current + step)), 2)


def _named_bed(text: str) -> str | None:
    for bed in BED_IDS:
        if _BED[bed].search(text):
            return bed
    return None


def _livelier(track: str, step: int) -> str:
    if track not in _ENERGY:
        return "pulse" if step > 0 else "calm"
    index = max(0, min(len(_ENERGY) - 1, _ENERGY.index(track) + step))
    return _ENERGY[index]


def _music_call(edl: ProjectEDL, text: str) -> dict[str, Any] | None:
    music = edl.sound.music
    if _UNDER_SPEECH.search(text):
        percent = _PERCENT.search(text)
        if percent:
            return _call(duck=round(min(1.0, float(percent.group(1)) / 100.0), 2))
        if _KEEP_LEVEL.search(text):
            return _call(duck=0.0)
        if re.search(r"\bless\b", text):
            return _call(duck=round(max(0.0, music.duck - 0.2), 2))
        return _call(duck=round(min(1.0, music.duck + 0.2), 2))
    if _FADE.search(text):
        seconds = _SECONDS.search(text)
        off = bool(_NO_FADE.search(text))
        fade_in = bool(_FADE_IN.search(text))
        fade_out = bool(_FADE_OUT.search(text)) or not fade_in
        changes: dict[str, Any] = {}
        for wanted, key, current in (
            (fade_in, "fadeIn", music.fadeIn),
            (fade_out, "fadeOut", music.fadeOut),
        ):
            if not wanted:
                continue
            if off:
                changes[key] = 0.0
            elif seconds:
                changes[key] = round(min(10.0, float(seconds.group(1))), 2)
            else:
                # With no length given, make the fade one you can hear.
                changes[key] = 4.0 if current < 4.0 else round(min(10.0, current + 2.0), 2)
        return _call(**changes)
    if _UNMUTE.search(text) and music.muted:
        return _call(musicMuted=False)
    if _MUTE.search(text):
        return _call(musicMuted=True)
    if _OWN_TRACK.search(text):
        return _call(music="upload")
    bed = _named_bed(text)
    removing = bool(_OFF_BEFORE.search(text) or _OFF_AFTER.search(text))
    if bed is not None and not removing:
        return _call(music=bed)
    if _UPBEAT.search(text):
        return _call(music=_livelier(music.track, +1))
    if _CALMER.search(text):
        return _call(music=_livelier(music.track, -1))
    if removing:
        if _CUT_VERB.match(text) and _spoken(edl, text, _MUSIC):
            return None
        return _call(music="none")
    level = _volume(text, music.volume, "music")
    if level is not None:
        return _call(musicVolume=level)
    if _DIFFERENT.search(text) and music.track in BED_IDS:
        return _call(music=BED_IDS[(BED_IDS.index(music.track) + 1) % len(BED_IDS)])
    if _ON.search(text) or _UNMUTE.search(text):
        if music.track != "none" and music.muted:
            return _call(musicMuted=False)
        return _call(music=music.track if music.track != "none" else "calm")
    return None


def _voice_call(edl: ProjectEDL, text: str) -> dict[str, Any] | None:
    voice = edl.sound.voice
    if _UNMUTE.search(text):
        return _call(voiceMuted=False)
    if _MUTE.search(text) or _OFF_BEFORE.search(text) or _OFF_AFTER.search(text):
        if _CUT_VERB.match(text) and _spoken(edl, text, _VOICE):
            return None
        return _call(voiceMuted=True)
    level = _volume(text, voice.volume, "voice")
    if level is not None:
        return _call(voiceVolume=level)
    return None


def _effects_call(edl: ProjectEDL, text: str) -> dict[str, Any] | None:
    effects = edl.sound.effects
    removing = bool(
        _OFF_BEFORE.search(text) or _OFF_AFTER.search(text) or _MUTE.search(text)
    )
    kinds = [kind for kind, pattern in _KIND.items() if pattern.search(text)]
    pack = next((name for name, pattern in _PACK.items() if pattern.search(text)), None)
    changes: dict[str, Any] = {}
    if kinds:
        changes.update({kind: not removing for kind in kinds})
        if pack is not None and not removing:
            changes["pack"] = pack
        return _call(**changes)
    if removing:
        return _call(effects=False)
    if pack is not None:
        changes["pack"] = pack
        if not effects.enabled:
            changes["effects"] = True
        return _call(**changes)
    level = _volume(text, effects.volume, "effects")
    if level is not None:
        return _call(effectsVolume=level)
    if _EFFECTS_NOUN.search(text) and (_ON.search(text) or _UNMUTE.search(text)):
        return _call(effects=True)
    return None


def sound_call(edl: ProjectEDL, clause: str) -> dict[str, Any] | None:
    """Read a clause about the voice, the music or the sound effects.

    Returns None for anything else, and for wording that could as well be
    about the footage, so the clause is reported instead of guessed at.
    """
    if any(mark in clause for mark in "\"“”"):
        return None
    text = strip_lead_in(clause).lower().strip()
    if not text or _ABOUT_FOOTAGE.search(text):
        return None
    if _RESET.search(text):
        return _call(reset=True)
    if _MUSIC_ONLY.match(text):
        return _call(voiceMuted=True)
    if _MUSIC.search(text) or _OWN_TRACK.search(text):
        return _music_call(edl, text)
    if _VOICE.search(text):
        return _voice_call(edl, text)
    if _EFFECTS.search(text) or any(pattern.search(text) for pattern in _KIND.values()):
        return _effects_call(edl, text)
    # "Something more upbeat" names no channel, but only music can be upbeat.
    if _UPBEAT.search(text):
        return _call(music=_livelier(edl.sound.music.track, +1))
    if _CALMER.search(text) and edl.sound.music.track != "none":
        return _call(music=_livelier(edl.sound.music.track, -1))
    return None
