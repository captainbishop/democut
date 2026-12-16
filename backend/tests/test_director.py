from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
from app.models import (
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
        "add a zoom from 2s to 5s at 1.8x, and fit under 30 seconds"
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
    assert new_edl.style.targetDurationSec == 30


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
    fitted, _ = execute_tool_calls(edl, parse_local_commands(edl, "fit under 30 seconds"))
    assert fitted.style.targetDurationSec == 30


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

    new_edl, actions, engine = run_director_command(
        edl, "make it pop with extra sparkle", use_fireworks=False
    )
    assert engine == "local"
    assert actions == []
    assert new_edl.model_dump() == edl.model_dump()


def test_fireworks_fallback_to_local(monkeypatch: pytest.MonkeyPatch) -> None:
    edl = _sample_edl()

    def _boom(*_args, **_kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(director_agent.httpx, "post", _boom)
    new_edl, actions, engine = run_director_command(
        edl,
        "set backdrop to clean dark",
        use_fireworks=True,
        fireworks_api_key="test-key",
    )
    assert engine == "local"
    assert [a.tool for a in actions] == ["set_backdrop"]
    assert new_edl.style.backdrop == "clean-dark"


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
