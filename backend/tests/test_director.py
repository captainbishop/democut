from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
from app.models import (
    CaptionStyle,
    ChapterMarker,
    CutSegment,
    ProjectEDL,
    SourceMedia,
    TranscriptWord,
    ZoomKeyframe,
)
from app.services import director_agent
from app.services.director_agent import (
    parse_local_commands,
    run_director_command,
)
from app.services.director_tools import execute_tool_calls


def _sample_edl(project_id: str = "testproj") -> ProjectEDL:
    raw_words = [
        ("um", 0.4, 0.7),
        ("hello", 0.9, 1.3),
        ("world", 1.4, 1.8),
        ("you", 3.0, 3.2),
        ("know", 3.3, 3.6),
        ("click", 5.0, 5.4),
        ("build", 5.5, 5.9),
        ("ship", 6.5, 7.0),
    ]
    words = [
        TranscriptWord(id=f"w_{idx}", text=text, start=start, end=end)
        for idx, (text, start, end) in enumerate(raw_words)
    ]
    cuts = [
        CutSegment(id="cut_0", start=2.0, end=2.8, reason="silence", enabled=True),
        CutSegment(id="cut_1", start=0.35, end=0.75, reason="filler", enabled=True),
        CutSegment(id="cut_2", start=8.0, end=8.5, reason="manual", enabled=False),
    ]
    return ProjectEDL(
        projectId=project_id,
        source=SourceMedia(
            filename="demo.mp4",
            width=1280,
            height=720,
            fps=30.0,
            duration=20.0,
            hasAudio=True,
            mediaUrl=f"/media/{project_id}/normalized.mp4",
        ),
        words=words,
        cuts=cuts,
        zoomKeyframes=[
            ZoomKeyframe(id="zoom_0", start=10.0, end=12.0, scale=1.6, source="auto")
        ],
        chapters=[
            ChapterMarker(id="chapter_0", time=1.0, title="Intro"),
            ChapterMarker(id="chapter_1", time=6.0, title="Demo"),
        ],
        status="ready",
    )


def test_compound_six_tool_prompt() -> None:
    edl = _sample_edl()
    instruction = (
        "set backdrop to emerald dusk, set aspect ratio to 4:3, "
        "disable captions, fast-forward pauses at 3x, "
        "add a zoom from 2s to 5s at 1.8x, and fit under 15 seconds"
    )
    calls = parse_local_commands(edl, instruction)
    assert [call["name"] for call in calls] == [
        "set_backdrop",
        "set_aspect_ratio",
        "set_captions",
        "set_pauses_mode",
        "add_zoom",
        "fit_to_duration",
    ]

    new_edl, actions = execute_tool_calls(edl, calls)
    assert len(actions) == 6
    assert new_edl.style.backdrop == "emerald-dusk"
    assert new_edl.style.aspectRatio == "4:3"
    assert new_edl.style.captions.enabled is False
    assert new_edl.style.silenceMode == "speedup"
    assert new_edl.style.silenceSpeed == 3.0
    assert any(
        zoom.source == "manual"
        and zoom.start == 2.0
        and zoom.end == 5.0
        and zoom.scale == 1.8
        for zoom in new_edl.zoomKeyframes
    )
    assert new_edl.style.targetDurationSec == 15


@pytest.mark.parametrize(
    ("instruction", "expected_tool"),
    [
        ("tighten the pacing", "tighten_pacing"),
        ("restore all cuts", "restore_all_cuts"),
        ("cut the phrase 'you know'", "cut_words_matching"),
        ("cut from 2s to 4s", "cut_time_range"),
        ("fast-forward pauses at 3x", "set_pauses_mode"),
        ("set silence threshold to 0.4 seconds", "set_silence_threshold"),
        ("set backdrop to ember slate", "set_backdrop"),
        ("set aspect ratio to 16:10", "set_aspect_ratio"),
        ("set padding to 40 with corner radius 12", "set_framing"),
        ("enable captions at the top", "set_captions"),
        ("add a zoom from 2s to 5s at 1.8x", "add_zoom"),
        ("set zoom scale to 1.5x", "set_zoom_scale"),
        ("clear all zooms", "clear_zooms"),
        ("add chapter at 5s titled Intro", "add_chapter"),
        ("remove chapter 2", "remove_chapter"),
        ("fit under 30 seconds", "fit_to_duration"),
    ],
)
def test_all_sixteen_tools(instruction: str, expected_tool: str) -> None:
    edl = _sample_edl()
    calls = parse_local_commands(edl, instruction)
    assert len(calls) == 1, f"expected 1 call for {instruction!r}, got {calls}"
    assert calls[0]["name"] == expected_tool

    new_edl, actions = execute_tool_calls(edl, calls)
    assert len(actions) == 1
    assert actions[0].tool == expected_tool


def test_key_tool_semantics() -> None:
    edl = _sample_edl()

    # tighten enables all cuts and tightens threshold
    tightened, _ = execute_tool_calls(edl, parse_local_commands(edl, "tighten"))
    assert all(cut.enabled for cut in tightened.cuts)
    assert tightened.style.silenceThreshold <= 0.45

    # restore disables all cuts
    restored, _ = execute_tool_calls(edl, parse_local_commands(edl, "restore all cuts"))
    assert not any(cut.enabled for cut in restored.cuts)

    # cut words marks matching words cut
    cut_words, _ = execute_tool_calls(
        edl, parse_local_commands(edl, "cut the phrase 'you know'")
    )
    marked = {w.text for w in cut_words.words if w.cut}
    assert {"you", "know"} <= marked
    assert any(c.reason == "manual" for c in cut_words.cuts)

    # cut time range adds manual cut
    cut_range, _ = execute_tool_calls(edl, parse_local_commands(edl, "cut from 2s to 4s"))
    assert any(
        c.reason == "manual" and c.start == 2.0 and c.end == 4.0
        for c in cut_range.cuts
    )

    # silence threshold rebuilds silence cuts
    thresholded, _ = execute_tool_calls(
        edl, parse_local_commands(edl, "set silence threshold to 0.4 seconds")
    )
    assert thresholded.style.silenceThreshold == 0.4

    # framing params
    framed, _ = execute_tool_calls(
        edl, parse_local_commands(edl, "set padding to 40 with corner radius 12")
    )
    assert framed.style.padding == 40
    assert framed.style.cornerRadius == 12

    # captions position + enabled
    captioned, _ = execute_tool_calls(
        edl, parse_local_commands(edl, "enable captions at the top")
    )
    assert captioned.style.captions.enabled is True
    assert captioned.style.captions.position == "top"

    # zoom scale
    scaled, _ = execute_tool_calls(edl, parse_local_commands(edl, "set zoom scale to 1.5x"))
    assert all(z.scale == 1.5 for z in scaled.zoomKeyframes)

    # clear zooms
    cleared, _ = execute_tool_calls(edl, parse_local_commands(edl, "clear all zooms"))
    assert cleared.zoomKeyframes == []

    # chapters
    added, _ = execute_tool_calls(
        edl, parse_local_commands(edl, "add chapter at 5s titled Intro")
    )
    assert any(ch.title == "Intro" and ch.time == 5.0 for ch in added.chapters)
    removed, _ = execute_tool_calls(edl, parse_local_commands(edl, "remove chapter 2"))
    assert [ch.title for ch in removed.chapters] == ["Intro"]

    # fit to duration
    fitted, _ = execute_tool_calls(edl, parse_local_commands(edl, "fit under 15 seconds"))
    assert fitted.style.targetDurationSec == 15


def test_standalone_zoom_scale_and_caption_top_compound() -> None:
    edl = _sample_edl()
    instruction = (
        "Switch to emerald, fast-forward pauses at 2.5x, "
        "zoom 2x, and move captions to top"
    )
    calls = parse_local_commands(edl, instruction)
    assert [call["name"] for call in calls] == [
        "set_backdrop",
        "set_pauses_mode",
        "set_zoom_scale",
        "set_captions",
    ]

    new_edl, actions = execute_tool_calls(edl, calls)
    assert [action.tool for action in actions] == [
        "set_backdrop",
        "set_pauses_mode",
        "set_zoom_scale",
        "set_captions",
    ]
    assert new_edl.style.backdrop == "emerald-dusk"
    assert new_edl.style.silenceMode == "speedup"
    assert abs(new_edl.style.silenceSpeed - 2.5) < 0.01
    assert all(zoom.scale == 2.0 for zoom in new_edl.zoomKeyframes)
    assert new_edl.style.captions.position == "top"


@pytest.mark.parametrize(
    ("instruction", "expected_scale"),
    [
        ("zoom 2x", 2.0),
        ("zoom to 2x", 2.0),
        ("zoom 1.8x", 1.8),
        ("zoom in 2x", 2.0),
    ],
)
def test_bare_zoom_scale_phrasings(instruction: str, expected_scale: float) -> None:
    edl = _sample_edl()
    calls = parse_local_commands(edl, instruction)
    assert calls == [
        {"name": "set_zoom_scale", "arguments": {"scale": expected_scale}}
    ]

    new_edl, actions = execute_tool_calls(edl, calls)
    assert [action.tool for action in actions] == ["set_zoom_scale"]
    assert all(zoom.scale == expected_scale for zoom in new_edl.zoomKeyframes)


def test_unrecognized_prompt_is_noop() -> None:
    edl = _sample_edl()
    calls = parse_local_commands(edl, "make it pop with extra sparkle")
    assert calls == []

    result = run_director_command(
        edl, "make it pop with extra sparkle", use_fireworks=False
    )
    assert result.engine == "local"
    assert result.actions == []
    assert result.edl.model_dump() == edl.model_dump()
    assert result.model is None
    assert isinstance(result.latency_ms, int)


def test_fireworks_fallback_to_local(monkeypatch: pytest.MonkeyPatch) -> None:
    edl = _sample_edl()

    def _boom(*_args, **_kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(director_agent.httpx, "post", _boom)
    result = run_director_command(
        edl,
        "set backdrop to clean dark",
        use_fireworks=True,
        fireworks_api_key="test-key",
    )
    assert result.engine == "local"
    assert [a.tool for a in result.actions] == ["set_backdrop"]
    assert result.edl.style.backdrop == "clean-dark"
    assert result.model is None
    assert isinstance(result.latency_ms, int)


class _FakeFireworksResponse:
    def __init__(self, data: dict):
        self._data = data

    def raise_for_status(self) -> None:
        pass

    def json(self) -> dict:
        return self._data


def test_fireworks_nexus_auto_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
    edl = _sample_edl()
    monkeypatch.setattr(director_agent, "FIREWORKS_DIRECTOR_MODEL", "auto")
    monkeypatch.delenv("FIREWORKS_NEXUS_PROVIDERS", raising=False)
    captured: dict = {}

    def _fake_post(url, headers=None, json=None, timeout=None):
        captured.update({"url": url, "headers": headers, "payload": json})
        return _FakeFireworksResponse(
            {
                "model": "accounts/fireworks/models/deepseek-v3p1",
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "set_backdrop",
                                        "arguments": '{"backdrop": "clean-dark"}',
                                    }
                                }
                            ]
                        }
                    }
                ],
            }
        )

    monkeypatch.setattr(director_agent.httpx, "post", _fake_post)
    result = run_director_command(
        edl,
        "set backdrop to clean dark",
        use_fireworks=True,
        fireworks_api_key="test-key",
    )

    assert result.engine == "fireworks"
    assert result.actions and result.actions[0].tool == "set_backdrop"
    assert result.edl.style.backdrop == "clean-dark"
    assert result.model == "accounts/fireworks/models/deepseek-v3p1"
    assert isinstance(result.latency_ms, int)
    assert result.latency_ms >= 0

    assert captured["url"] == director_agent.FIREWORKS_CHAT_URL
    assert captured["payload"]["model"] == "auto"
    assert captured["headers"]["x-nexus-providers"] == "fireworks"


def test_command_endpoint_reports_nexus_auto_telemetry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id = f"cmd{uuid.uuid4().hex[:8]}"
    proj_dir = DATA_DIR / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    edl = _sample_edl(project_id)
    (proj_dir / "edl.json").write_text(edl.model_dump_json(indent=2), encoding="utf-8")

    monkeypatch.setenv("FIREWORKS_API_KEY", "test-key")
    monkeypatch.setattr(director_agent, "FIREWORKS_DIRECTOR_MODEL", "auto")

    def _fake_post(url, headers=None, json=None, timeout=None):
        return _FakeFireworksResponse(
            {
                "model": "accounts/fireworks/models/qwen3-30b-a3b",
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "set_backdrop",
                                        "arguments": '{"backdrop": "emerald-dusk"}',
                                    }
                                }
                            ]
                        }
                    }
                ],
            }
        )

    monkeypatch.setattr(director_agent.httpx, "post", _fake_post)

    client = TestClient(app)
    try:
        resp = client.post(
            f"/api/projects/{project_id}/command",
            json={
                "instruction": "set backdrop to emerald dusk",
                "useFireworks": True,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["engine"] == "fireworks"
        assert body["model"] == "accounts/fireworks/models/qwen3-30b-a3b"
        assert isinstance(body["latencyMs"], int)
        assert body["latencyMs"] >= 0
        assert [a["tool"] for a in body["actions"]] == ["set_backdrop"]
        assert body["edl"]["style"]["backdrop"] == "emerald-dusk"
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def test_command_endpoint_saves_edl() -> None:
    project_id = f"cmd{uuid.uuid4().hex[:8]}"
    proj_dir = DATA_DIR / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    edl = _sample_edl(project_id)
    (proj_dir / "edl.json").write_text(edl.model_dump_json(indent=2), encoding="utf-8")

    client = TestClient(app)
    try:
        resp = client.post(
            f"/api/projects/{project_id}/command",
            json={
                "instruction": "set backdrop to clean dark, set aspect ratio to 16:10, "
                "and add chapter at 6s titled Demo",
                "useFireworks": False,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["engine"] == "local"
        assert [a["tool"] for a in body["actions"]] == [
            "set_backdrop",
            "set_aspect_ratio",
            "add_chapter",
        ]
        assert body["message"]
        assert body["edl"]["style"]["backdrop"] == "clean-dark"
        assert body["edl"]["style"]["aspectRatio"] == "16:10"
        assert len(body["edl"]["chapters"]) == 3

        saved = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
        assert saved["style"]["backdrop"] == "clean-dark"
        assert saved["style"]["aspectRatio"] == "16:10"
        assert len(saved["chapters"]) == 3

        noop = client.post(
            f"/api/projects/{project_id}/command",
            json={"instruction": "make it pop", "useFireworks": False},
        )
        assert noop.status_code == 200
        assert noop.json()["actions"] == []
        after = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
        assert after == saved
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def test_director_exposes_thirty_six_tools() -> None:
    from app.services.director_tools import TOOL_FUNCS, TOOL_SCHEMAS

    names = [schema["function"]["name"] for schema in TOOL_SCHEMAS]
    assert len(names) == 36
    assert "set_backdrop_color" in names
    assert {"set_theme", "set_look"} <= set(names)
    assert {"auto_chapters", "polish_demo"} <= set(names)
    assert set(names) == set(TOOL_FUNCS)


@pytest.mark.parametrize(
    "instruction",
    [
        "auto chapters",
        "auto-generate chapters",
        "generate chapters",
        "create chapter markers",
        "add chapters automatically",
        "chapterize this video",
    ],
)
def test_auto_chapter_phrasings(instruction: str) -> None:
    edl = _sample_edl()
    calls = parse_local_commands(edl, instruction)
    assert len(calls) == 1, f"expected 1 call for {instruction!r}, got {calls}"
    assert calls[0]["name"] == "auto_chapters"

    new_edl, actions = execute_tool_calls(edl, calls)
    assert [action.tool for action in actions] == ["auto_chapters"]
    assert new_edl.chapters
    assert all(chapter.id.startswith("ch_auto_") for chapter in new_edl.chapters)
    assert all(
        chapter.durationSec == 2.4 and chapter.enabled for chapter in new_edl.chapters
    )
    assert [c.time for c in new_edl.chapters] == sorted(c.time for c in new_edl.chapters)


def test_auto_chapters_from_transcript() -> None:
    edl = _sample_edl()
    calls = parse_local_commands(edl, "auto-generate chapters")
    assert calls == [{"name": "auto_chapters", "arguments": {}}]

    new_edl, actions = execute_tool_calls(edl, calls)
    assert actions[0].tool == "auto_chapters"
    assert actions[0].args["source"] == "transcript"
    # Sample transcript has 3 pause-separated non-cut utterances.
    assert len(new_edl.chapters) == 3
    assert new_edl.chapters[0].time == 0.9
    assert new_edl.chapters[0].title == "Hello World"
    assert new_edl.chapters[1].title == "You Know"
    assert new_edl.chapters[2].title == "Click Build Ship"
    assert all(
        2 <= len(chapter.title.split()) <= 4 for chapter in new_edl.chapters
    )


def test_auto_chapters_explicit_and_clamped() -> None:
    edl = _sample_edl()
    new_edl, actions = execute_tool_calls(
        edl,
        [
            {
                "name": "auto_chapters",
                "arguments": {
                    "maxChapters": 99,
                    "chapters": [
                        {"time": 12.0, "title": "Ship Faster"},
                        {"time": 1.5, "title": "  Live   Demo  "},
                        {"time": 99.0, "title": "Outro"},
                    ],
                },
            }
        ],
    )
    assert actions[0].tool == "auto_chapters"
    assert actions[0].args["maxChapters"] == 8
    assert actions[0].args["source"] == "explicit"
    assert [chapter.title for chapter in new_edl.chapters] == [
        "Live Demo",
        "Ship Faster",
        "Outro",
    ]
    assert [chapter.time for chapter in new_edl.chapters] == [1.5, 12.0, 20.0]
    assert [chapter.id for chapter in new_edl.chapters] == [
        "ch_auto_0",
        "ch_auto_1",
        "ch_auto_2",
    ]


def test_auto_chapters_empty_transcript_beats() -> None:
    edl = _sample_edl()
    edl.words = []
    new_edl, actions = execute_tool_calls(
        edl, [{"name": "auto_chapters", "arguments": {"maxChapters": 4}}]
    )
    assert actions[0].args["source"] == "beats"
    assert [chapter.time for chapter in new_edl.chapters] == [0.0, 5.0, 10.0, 15.0]
    assert [chapter.title for chapter in new_edl.chapters] == [
        "Chapter 1",
        "Chapter 2",
        "Chapter 3",
        "Chapter 4",
    ]


@pytest.mark.parametrize(
    "instruction",
    [
        "polish demo",
        "polish this demo",
        "one-click demo polish",
        "demo polish",
        "make it demo-ready",
        "polish for demo",
    ],
)
def test_polish_demo_phrasings(instruction: str) -> None:
    edl = _sample_edl()
    calls = parse_local_commands(edl, instruction)
    assert len(calls) == 1, f"expected 1 call for {instruction!r}, got {calls}"
    assert calls[0]["name"] == "polish_demo"

    new_edl, actions = execute_tool_calls(edl, calls)
    assert [action.tool for action in actions] == ["polish_demo"]
    assert new_edl.style.backdrop == "clean-dark"
    assert new_edl.style.aspectRatio == "16:9"
    assert new_edl.style.captions.enabled is True
    assert new_edl.style.captions.position == "bottom"
    assert new_edl.style.silenceMode == "cut"
    assert new_edl.style.silenceThreshold <= 0.4
    assert all(cut.enabled for cut in new_edl.cuts)
    assert new_edl.chapters
    assert all(chapter.id.startswith("ch_auto_") for chapter in new_edl.chapters)


def test_system_prompt_includes_transcript_excerpt() -> None:
    edl = _sample_edl()
    prompt = director_agent._system_prompt(edl)
    assert "Transcript excerpt" in prompt
    assert "0.9s:hello" in prompt
    assert "auto_chapters" in prompt
    assert "polish_demo" in prompt


def test_local_parser_sets_new_backdrop_presets_and_custom_colors() -> None:
    from app.services.director_agent import parse_local_commands

    edl = _sample_edl()
    calls = parse_local_commands(edl, "switch backdrop to sunset")
    assert calls == [{"name": "set_backdrop", "arguments": {"backdrop": "sunset"}}]

    calls = parse_local_commands(edl, "solid white background")
    assert calls == [{"name": "set_backdrop", "arguments": {"backdrop": "solid-white"}}]

    calls = parse_local_commands(edl, "background from #0f172a to #7c3aed")
    assert calls == [
        {"name": "set_backdrop_color", "arguments": {"color": "#0f172a", "color2": "#7c3aed"}}
    ]


def test_set_backdrop_color_tool_validates_and_applies() -> None:
    from app.services.director_tools import set_backdrop_color

    edl = _sample_edl()
    solid, action = set_backdrop_color(edl, "#ABC")
    assert solid.style.backdrop == "custom-color"
    assert solid.style.backdropColor == "#aabbcc"
    assert action.tool == "set_backdrop_color"

    grad, _ = set_backdrop_color(edl, "#111111", "#222222", angle=90)
    assert grad.style.backdrop == "custom-gradient"
    assert grad.style.backdropColor2 == "#222222"
    assert grad.style.backdropAngle == 90

    with pytest.raises(ValueError):
        set_backdrop_color(edl, "blue-ish")


def test_local_parser_handles_formats_and_caption_styles() -> None:
    from app.services.director_agent import parse_local_commands

    edl = _sample_edl()
    assert parse_local_commands(edl, "switch to vertical") == [
        {"name": "set_aspect_ratio", "arguments": {"ratio": "9:16"}}
    ]
    assert parse_local_commands(edl, "set aspect ratio to 1:1") == [
        {"name": "set_aspect_ratio", "arguments": {"ratio": "1:1"}}
    ]
    assert parse_local_commands(edl, "small captions at the top") == [
        {"name": "set_captions", "arguments": {"position": "top", "size": "small"}}
    ]
    assert parse_local_commands(edl, "turn off word highlight on captions") == [
        {"name": "set_captions", "arguments": {"highlight": False}}
    ]


def test_set_captions_size_and_highlight() -> None:
    from app.services.director_tools import set_captions

    new_edl, action = set_captions(_sample_edl(), size="large", highlight=False)
    assert new_edl.style.captions.size == "large"
    assert new_edl.style.captions.highlightActiveWord is False
    assert "large" in action.summary
    with pytest.raises(ValueError):
        set_captions(_sample_edl(), size="huge")  # type: ignore[arg-type]


def _restyled_edl(preset: str = "band") -> ProjectEDL:
    """A project whose caption settings are all away from their defaults."""
    edl = _sample_edl()
    edl.style.captions = CaptionStyle(
        enabled=False,
        position="top",
        highlightActiveWord=False,
        size="large",
        preset=preset,
    )
    return edl


@pytest.mark.parametrize(
    ("instruction", "preset"),
    [
        ("use karaoke captions", "karaoke"),
        ("make the captions minimal", "minimal"),
        ("outline captions", "outline"),
        ("caption style band", "band"),
        ("switch captions to pop", "pop"),
        ("bold captions that pop", "pop"),
        ("back to the default captions", "pill"),
        ("normal captions", "pill"),
        ("switch captions from minimal to pop", "pop"),
        ("pop captions instead of karaoke", "pop"),
        ("restore the default captions", "pill"),
        ("remove the outline from the captions", "pill"),
    ],
)
def test_caption_style_command_changes_only_the_preset(
    instruction: str, preset: str
) -> None:
    edl = _restyled_edl("outline" if preset == "band" else "band")
    calls = parse_local_commands(edl, instruction)
    assert calls == [{"name": "set_captions", "arguments": {"preset": preset}}]

    new_edl, actions = execute_tool_calls(edl, calls)
    assert [action.tool for action in actions] == ["set_captions"]
    assert f"{preset} style" in actions[0].summary
    # Position, size, on/off, highlight, cuts, zooms, chapters and backdrop
    # all stay as they were.
    expected = edl.model_copy(deep=True)
    expected.style.captions.preset = preset
    assert new_edl == expected


def test_caption_style_combines_with_position_and_size() -> None:
    edl = _sample_edl()
    calls = parse_local_commands(edl, "karaoke captions at the top, large")
    assert calls == [
        {
            "name": "set_captions",
            "arguments": {"preset": "karaoke", "position": "top", "size": "large"},
        }
    ]
    new_edl, _ = execute_tool_calls(edl, calls)
    expected = edl.model_copy(deep=True)
    expected.style.captions.preset = "karaoke"
    expected.style.captions.position = "top"
    expected.style.captions.size = "large"
    assert new_edl == expected

    # A style can share a command with other edits.
    calls = parse_local_commands(edl, "switch to emerald, pop captions, zoom 2x")
    assert [call["name"] for call in calls] == [
        "set_backdrop",
        "set_captions",
        "set_zoom_scale",
    ]
    assert calls[1]["arguments"] == {"preset": "pop"}


@pytest.mark.parametrize(
    "instruction",
    [
        "minimal padding 20",
        "set padding to 40, minimal",
        "make the backdrop minimal",
        "make it pop",
        "zoom 2x and pop",
        "tighten, outline",
        "add chapter at 5s titled Outline",
        "add a chapter titled Karaoke Night at 3s",
        "cut the word pop",
        "cut the phrase 'outline captions'",
        "remove chapter Band",
        "karaoke night",
        "small captions at the top",
        "turn off word highlight on captions",
        "remove the karaoke captions",
        "normal size captions",
    ],
)
def test_style_words_elsewhere_leave_the_caption_preset_alone(
    instruction: str,
) -> None:
    edl = _restyled_edl("band")
    calls = parse_local_commands(edl, instruction)
    assert all("preset" not in call["arguments"] for call in calls), calls
    new_edl, _ = execute_tool_calls(edl, calls)
    assert new_edl.style.captions.preset == "band"


def test_caption_tool_schema_describes_every_preset() -> None:
    from app.services.director_tools import TOOL_SCHEMAS, set_captions

    schema = next(
        item["function"]
        for item in TOOL_SCHEMAS
        if item["function"]["name"] == "set_captions"
    )
    preset = schema["parameters"]["properties"]["preset"]
    assert preset["enum"] == ["pill", "minimal", "outline", "band", "karaoke", "pop"]
    for name in preset["enum"]:
        assert f"{name}:" in preset["description"]

    new_edl, action = set_captions(_sample_edl(), preset="karaoke")
    assert new_edl.style.captions.preset == "karaoke"
    assert action.args == {"preset": "karaoke"}
    with pytest.raises(ValueError):
        set_captions(_sample_edl(), preset="neon")
    assert "captions.preset=pill" in director_agent._system_prompt(_sample_edl())


def test_command_endpoint_saves_caption_preset() -> None:
    project_id = f"cmd{uuid.uuid4().hex[:8]}"
    proj_dir = DATA_DIR / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    edl = _sample_edl(project_id)
    # A project saved before presets existed has no preset on disk.
    on_disk = json.loads(edl.model_dump_json())
    del on_disk["style"]["captions"]["preset"]
    (proj_dir / "edl.json").write_text(json.dumps(on_disk), encoding="utf-8")

    client = TestClient(app)
    try:
        loaded = client.get(f"/api/projects/{project_id}/edl")
        assert loaded.status_code == 200
        assert loaded.json()["style"]["captions"]["preset"] == "pill"

        resp = client.post(
            f"/api/projects/{project_id}/command",
            json={"instruction": "use karaoke captions", "useFireworks": False},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert [a["tool"] for a in body["actions"]] == ["set_captions"]
        expected = json.loads(edl.model_dump_json())
        expected["style"]["captions"]["preset"] = "karaoke"
        assert body["edl"] == expected
        saved = json.loads((proj_dir / "edl.json").read_text(encoding="utf-8"))
        assert saved == expected
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def test_asking_for_longer_than_the_recording_changes_nothing_and_says_why() -> None:
    edl = _sample_edl()
    for instruction in (
        "make it up to a 1 min video",
        "extend it to 60 seconds",
        "make the video 2 minutes long",
    ):
        result = run_director_command(edl, instruction, use_fireworks=False)
        assert result.edl.model_dump() == edl.model_dump(), instruction
        assert len(result.actions) == 1, instruction
        summary = result.actions[0].summary
        assert "cannot lengthen" in summary and "generate it again" in summary
        assert result.actions[0].changed is False
