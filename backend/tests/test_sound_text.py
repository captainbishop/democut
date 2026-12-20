from __future__ import annotations

from typing import Any

import pytest

from app.models import ProjectEDL, TranscriptWord
from app.services.director_agent import _system_prompt
from app.services.director_tools import TOOL_SCHEMAS, execute_tool_calls, set_sound
from app.services.sound_tool import NO_MUSIC_YET, NO_UPLOAD_YET
from app.sound_models import SoundDesign

from tests.test_edit_with_text import _assert_only_changed, _project, _run

_UPLOAD = "music-0123abcd.m4a"


def _with_sound(**sound: Any) -> ProjectEDL:
    edl = _project()
    edl.sound = SoundDesign(**sound)
    return edl


def case(phrase: str, paths: tuple[str, ...], expected: dict[str, Any], **sound: Any) -> Any:
    return pytest.param(phrase, paths, expected, sound, id=phrase)


_CALM = {"music": {"track": "calm"}}
_FX = {"effects": {"enabled": True}}

SOUND_PHRASES = [
    # Music
    case("add background music", ("sound.music",), {"music.track": "calm"}),
    case("put some music on", ("sound.music",), {"music.track": "calm"}),
    case("use the calm music", ("sound.music",), {"music.track": "calm"}),
    case("cinematic music please", ("sound.music",), {"music.track": "deep"}),
    case("switch the music to bright", ("sound.music",), {"music.track": "bright"}, **_CALM),
    case("something more upbeat", ("sound.music",), {"music.track": "pulse"}, **_CALM),
    case(
        "something more upbeat",
        ("sound.music",),
        {"music.track": "bright"},
        music={"track": "pulse"},
    ),
    case("something calmer", ("sound.music",), {"music.track": "calm"}, music={"track": "pulse"}),
    case("turn the music down", ("sound.music",), {"music.volume": 0.15}, **_CALM),
    case("music a bit louder", ("sound.music",), {"music.volume": 0.3}, **_CALM),
    case("the music is way too loud", ("sound.music",), {"music.volume": 0.05}, **_CALM),
    case("set the music to 40%", ("sound.music",), {"music.volume": 0.4}, **_CALM),
    case("no music", ("sound.music",), {"music.track": "none"}, **_CALM),
    case("remove the music", ("sound.music",), {"music.track": "none"}, **_CALM),
    case("turn the music off", ("sound.music",), {"music.track": "none"}, **_CALM),
    case("mute the music", ("sound.music",), {"music.muted": True, "music.track": "calm"}, **_CALM),
    case(
        "bring the music back",
        ("sound.music",),
        {"music.muted": False},
        music={"track": "calm", "muted": True},
    ),
    case("lower the music when I talk", ("sound.music",), {"music.duck": 0.8}, **_CALM),
    case("duck the music less", ("sound.music",), {"music.duck": 0.4}, **_CALM),
    case("stop ducking the music", ("sound.music",), {"music.duck": 0.0}, **_CALM),
    case("fade the music out at the end", ("sound.music",), {"music.fadeOut": 4.0}, **_CALM),
    case("fade the music in over 3 seconds", ("sound.music",), {"music.fadeIn": 3.0}, **_CALM),
    case(
        "use my own track",
        ("sound.music",),
        {"music.track": "upload"},
        music={"track": "calm", "file": _UPLOAD},
    ),
    # Voice
    case("mute the voice", ("sound.voice",), {"voice.muted": True}),
    case("remove the voice-over", ("sound.voice",), {"voice.muted": True}),
    case("no narration", ("sound.voice",), {"voice.muted": True}),
    case("music only", ("sound.voice",), {"voice.muted": True}, **_CALM),
    case("bring the voice back", ("sound.voice",), {"voice.muted": False}, voice={"muted": True}),
    case("turn the voice-over back on", ("sound.voice",), {"voice.muted": False}, voice={"muted": True}),
    case("make my voice louder", ("sound.voice",), {"voice.volume": 1.2}),
    case("voice a little quieter", ("sound.voice",), {"voice.volume": 0.9}),
    # Effects
    case(
        "add click sounds",
        ("sound.effects",),
        {
            "effects.enabled": True,
            "effects.clicks": True,
            "effects.typing": False,
            "effects.whoosh": False,
            "effects.pop": False,
        },
    ),
    case(
        "typing sounds",
        ("sound.effects",),
        {"effects.enabled": True, "effects.typing": True, "effects.clicks": False},
    ),
    case(
        "add sound effects",
        ("sound.effects",),
        {
            "effects.enabled": True,
            "effects.clicks": True,
            "effects.typing": True,
            "effects.whoosh": True,
            "effects.pop": True,
        },
    ),
    case("no sound effects", ("sound.effects",), {"effects.enabled": False}, **_FX),
    case("turn off the sfx", ("sound.effects",), {"effects.enabled": False}, **_FX),
    case(
        "no typing sounds",
        ("sound.effects",),
        {"effects.typing": False, "effects.clicks": True, "effects.enabled": True},
        **_FX,
    ),
    case("drop the whooshes", ("sound.effects",), {"effects.whoosh": False}, **_FX),
    case("quieter effects", ("sound.effects",), {"effects.volume": 0.4}, **_FX),
    case("sound effects a bit louder", ("sound.effects",), {"effects.volume": 0.7}, **_FX),
    case(
        "use the crisp sounds",
        ("sound.effects",),
        {"effects.pack": "crisp", "effects.enabled": True},
    ),
    case("retro sound effects", ("sound.effects",), {"effects.pack": "retro"}, **_FX),
    # Everything
    case(
        "reset the sound",
        ("sound",),
        {"music.track": "none", "voice.muted": False, "effects.enabled": False},
        voice={"muted": True},
        music={"track": "deep", "volume": 0.7},
        effects={"enabled": True, "pack": "retro"},
    ),
]


def _read(sound: SoundDesign, path: str) -> Any:
    value: Any = sound
    for key in path.split("."):
        value = getattr(value, key)
    return value


@pytest.mark.parametrize(("phrase", "paths", "expected", "sound"), SOUND_PHRASES)
def test_sound_wording_changes_only_the_sound_it_names(
    phrase: str, paths: tuple[str, ...], expected: dict[str, Any], sound: dict[str, Any]
) -> None:
    before = _with_sound(**sound)
    result = _run(phrase, before)
    for path, value in expected.items():
        assert _read(result.edl.sound, path) == value, path
    _assert_only_changed(before, result.edl, paths)
    assert [action.tool for action in result.actions] == ["set_sound"]
    assert all(action.changed for action in result.actions)
    assert result.unapplied == ()


@pytest.mark.parametrize(
    "phrase",
    [
        "turn the captions down",
        "cut the music section",
        "remove the part with the music",
        "cut where I say music",
        "make it pop with extra sparkle",
        "louder",
        "turn it down",
        "sounds good",
        "trim the voice-over chapter",
    ],
)
def test_wording_that_is_not_clearly_about_sound_leaves_it_alone(phrase: str) -> None:
    before = _with_sound(music={"track": "calm"}, effects={"enabled": True})
    result = _run(phrase, before)
    assert result.edl.sound == before.sound
    assert "set_sound" not in [action.tool for action in result.actions]


def test_cutting_a_word_that_is_also_a_sound_is_not_read_as_sound() -> None:
    before = _with_sound(music={"track": "calm"})
    before.words.append(TranscriptWord(id="w_x", text="music", start=17.0, end=17.4))
    result = _run("cut the music", before)
    assert result.edl.sound == before.sound
    assert "set_sound" not in [action.tool for action in result.actions]
    # With no such word spoken, the same wording can only mean the soundtrack.
    plain = _with_sound(music={"track": "calm"})
    assert _run("cut the music", plain).edl.sound.music.track == "none"


@pytest.mark.parametrize(
    "phrase",
    ["don't add music", "do not mute the voice", "keep the music", "leave the sound effects alone"],
)
def test_forbidden_sound_changes_are_not_made(phrase: str) -> None:
    before = _with_sound(music={"track": "calm"}, effects={"enabled": True})
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert result.actions == []
    assert [(part.text, part.reason) for part in result.unapplied] == [(phrase, "negated")]


@pytest.mark.parametrize(
    ("phrase", "summary", "sound"),
    [
        ("turn the music down", NO_MUSIC_YET, {}),
        ("fade the music out at the end", NO_MUSIC_YET, {}),
        ("no music", "There is no music to remove.", {}),
        ("use my own track", NO_UPLOAD_YET, {}),
        ("bring the voice back", "The voice is already on.", {}),
        ("no sound effects", "Sound effects are already off.", {}),
        ("use the calm music", "The music is already Calm.", _CALM),
        ("reset the sound", "The sound settings are already at their defaults.", {}),
    ],
)
def test_sound_request_with_nothing_to_change_says_so(
    phrase: str, summary: str, sound: dict[str, Any]
) -> None:
    before = _with_sound(**sound)
    result = _run(phrase, before)
    assert result.edl.model_dump() == before.model_dump()
    assert [(action.tool, action.changed) for action in result.actions] == [("set_sound", False)]
    assert result.actions[0].summary == summary


def test_sound_steps_build_on_each_other_in_one_instruction() -> None:
    result = _run("mute the voice and add calm music, add click sounds", _project())
    sound = result.edl.sound
    assert (sound.voice.muted, sound.music.track) == (True, "calm")
    assert sound.effects.enabled and sound.effects.clicks and not sound.effects.typing
    assert result.unapplied == ()
    again = _run("music a bit louder, music a bit louder", _with_sound(**_CALM))
    assert again.edl.sound.music.volume == 0.35


def test_set_sound_clamps_and_reports_what_changed() -> None:
    edl = _project()
    loud, action = set_sound(edl, voiceVolume=4, music="deep", musicVolume=-1, fadeOut=40)
    assert loud.sound.voice.volume == 1.5
    assert (loud.sound.music.track, loud.sound.music.volume, loud.sound.music.fadeOut) == (
        "deep",
        0.0,
        10.0,
    )
    assert action.changed and "Music set to Deep" in action.summary
    assert edl.sound == SoundDesign()

    muted, action = set_sound(edl, voiceMuted=True)
    assert action.summary == "Voice muted. The export will have no voice either."

    # Picking a bed unmutes the music, and a reset keeps the uploaded file.
    quiet = _with_sound(music={"track": "calm", "muted": True, "file": _UPLOAD})
    picked, _ = set_sound(quiet, music="pulse")
    assert not picked.sound.music.muted
    reset, action = set_sound(picked, reset=True)
    assert reset.sound == SoundDesign(music={"file": _UPLOAD})
    assert action.summary == "Sound settings back to their defaults."


def test_set_sound_rejects_names_it_does_not_know() -> None:
    edl = _project()
    after, actions = execute_tool_calls(
        edl,
        [
            {"name": "set_sound", "arguments": {"music": "polka"}},
            {"name": "set_sound", "arguments": {"pack": "loud"}},
            {"name": "set_sound", "arguments": {"tempo": 120}},
        ],
    )
    assert after.model_dump() == edl.model_dump()
    assert [action.changed for action in actions] == [False, False, False]


def test_set_sound_schema_describes_every_setting_in_plain_words() -> None:
    schema = next(s["function"] for s in TOOL_SCHEMAS if s["function"]["name"] == "set_sound")
    properties = schema["parameters"]["properties"]
    assert set(properties) == {
        "voiceVolume", "voiceMuted", "music", "musicVolume", "musicMuted", "duck",
        "fadeIn", "fadeOut", "effects", "effectsVolume", "pack", "clicks", "typing",
        "whoosh", "pop", "reset",
    }  # fmt: skip
    assert schema["parameters"]["required"] == []
    assert properties["music"]["enum"] == ["none", "calm", "pulse", "bright", "deep", "upload"]
    assert properties["pack"]["enum"] == ["soft", "crisp", "retro"]
    for name, spec in properties.items():
        assert len(spec["description"]) >= 20, name
    assert "remove the voice-over" in schema["description"]


def test_system_prompt_lists_sound_only_when_it_differs_from_the_defaults() -> None:
    assert "Sound now" not in _system_prompt(_project())
    prompt = _system_prompt(
        _with_sound(
            voice={"muted": True},
            music={"track": "pulse", "volume": 0.4},
            effects={"enabled": True, "typing": False},
        )
    )
    assert (
        "Sound now (the rest is at its default): voiceMuted=True, music=pulse, "
        "musicVolume=0.4, effects=True, typing=False.\n"
    ) in prompt
