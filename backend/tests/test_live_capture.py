from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
from app.models import ProjectEDL
from app.services.ffmpeg_utils import probe_video
from app.services.live_capture import (
    _LocalStaticServer,
    build_live_walkthrough_project,
    find_static_site_dir,
    is_direct_web_url,
    resolve_chromium_executable,
    validate_public_url,
)

_SAMPLE_APP_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Acme Studio — Fast Demo App</title>
  <meta name="description" content="Interactive product workspace for crisp demos." />
  <style>
    body { margin: 0; font-family: sans-serif; background: #0a0a0a; color: #fafafa; }
    section { min-height: 760px; padding: 64px; box-sizing: border-box; border-bottom: 1px solid #222; }
    button { padding: 12px 20px; border-radius: 8px; background: #fafafa; color: #0a0a0a; border: 0; font-weight: 600; cursor: pointer; }
  </style>
</head>
<body>
  <section id="hero">
    <h1>Acme Studio</h1>
    <p>Build interactive workflows directly in the browser.</p>
    <button role="tab" onclick="document.getElementById('status').textContent='Preview active'">Interactive Demo</button>
    <p id="status">Ready</p>
  </section>
  <section id="features">
    <h2>Real-Time Collaboration</h2>
    <p>Keep every team edit synchronized.</p>
  </section>
  <section id="cta">
    <h2>Launch in Minutes</h2>
    <p>Deploy anywhere with one command.</p>
  </section>
</body>
</html>
"""


def test_is_direct_web_url() -> None:
    assert is_direct_web_url("https://democut.up.railway.app") is True
    assert is_direct_web_url("http://example.com/demo") is True
    assert is_direct_web_url("https://github.com/captainbishop/democut") is False
    assert is_direct_web_url("captainbishop/democut") is False
    assert is_direct_web_url("/tmp/local-repo") is False


def test_validate_public_url_blocks_ssrf_targets() -> None:
    for bad in (
        "http://localhost:8000",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/",
        "http://192.168.1.5/",
        "file:///etc/passwd",
        "ftp://example.com",
    ):
        with pytest.raises(ValueError):
            validate_public_url(bad, allow_local=False)

    assert validate_public_url("http://127.0.0.1:8080/", allow_local=True) == "http://127.0.0.1:8080/"


def test_find_static_site_dir_skips_bundler_templates(tmp_path: Path) -> None:
    vite_repo = tmp_path / "vite_app"
    vite_repo.mkdir()
    (vite_repo / "index.html").write_text(
        '<script type="module" src="/src/main.tsx"></script>', encoding="utf-8"
    )
    assert find_static_site_dir(vite_repo) is None

    static_repo = tmp_path / "static_app"
    (static_repo / "public").mkdir(parents=True)
    (static_repo / "public" / "index.html").write_text(_SAMPLE_APP_HTML, encoding="utf-8")
    assert find_static_site_dir(static_repo) == (static_repo / "public").resolve()


@pytest.mark.skipif(
    resolve_chromium_executable() is None,
    reason="No Chromium/Chrome/Edge executable available for live walkthrough test",
)
def test_build_live_walkthrough_end_to_end(tmp_path: Path) -> None:
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "index.html").write_text(_SAMPLE_APP_HTML, encoding="utf-8")

    proj_dir = tmp_path / "proj"
    with _LocalStaticServer(site_dir) as server:
        edl = build_live_walkthrough_project(
            proj_dir,
            "walk_test_01",
            server.url,
            display_name="Acme Studio",
            use_fireworks=False,
            use_elevenlabs=False,
            allow_local=True,
            target_duration_sec=30,
        )

    assert edl.status == "ready"
    assert edl.source.filename == "acme-studio-walkthrough.mp4"
    assert edl.source.hasAudio is True
    assert len(edl.chapters) >= 2
    assert len({chapter.title for chapter in edl.chapters}) == len(edl.chapters)
    assert len(edl.zoomKeyframes) >= 2
    assert len(edl.words) >= 15
    assert edl.generation is not None
    assert edl.generation.engine == "local"
    assert edl.generation.model is None
    assert edl.generation.targetDurationSec == 30
    assert edl.generation.recordedSteps >= 2
    assert edl.generation.style
    assert len(edl.waveform.peaks) >= 20
    assert edl.pointer is not None and len(edl.pointer.samples) >= 10
    saved = ProjectEDL.model_validate_json((proj_dir / "edl.json").read_text(encoding="utf-8"))
    assert saved.pointer == edl.pointer

    video_path = proj_dir / "normalized.mp4"
    assert video_path.is_file()
    probe = probe_video(video_path)
    assert probe.width == 1280
    assert probe.height == 720
    assert abs(probe.fps - 30.0) < 0.5
    assert probe.has_audio is True
    assert probe.duration >= 8.0


def test_from_repo_direct_ssrf_url_rejected_with_400() -> None:
    client = TestClient(app)
    resp = client.post(
        "/api/projects/from-repo",
        json={"repoUrl": "http://169.254.169.254/latest/meta-data/", "mode": "walkthrough"},
    )
    assert resp.status_code == 400
    assert "blocked" in resp.json()["detail"].lower()


@pytest.mark.skipif(
    resolve_chromium_executable() is None,
    reason="No Chromium/Chrome/Edge executable available",
)
def test_from_repo_static_repo_walkthrough_api(tmp_path: Path) -> None:
    static_repo = tmp_path / "demo_site"
    static_repo.mkdir()
    (static_repo / "README.md").write_text("# Demo Site\n\nA crisp interactive app.", encoding="utf-8")
    (static_repo / "index.html").write_text(_SAMPLE_APP_HTML, encoding="utf-8")

    client = TestClient(app)
    resp = client.post(
        "/api/projects/from-repo",
        json={"repoUrl": str(static_repo), "mode": "walkthrough", "useFireworks": False},
    )
    assert resp.status_code == 200, resp.text
    edl = resp.json()
    pid = edl["projectId"]
    try:
        assert edl["source"]["filename"].endswith("-walkthrough.mp4")
        assert len(edl["chapters"]) >= 2
        assert len(edl["zoomKeyframes"]) >= 2
        assert edl["generation"]["engine"] == "local"
        assert (DATA_DIR / pid / "normalized.mp4").is_file()
    finally:
        shutil.rmtree(DATA_DIR / pid, ignore_errors=True)


def test_static_preview_server_refuses_symlinks_outside_the_site(tmp_path: Path) -> None:
    import os
    import urllib.error
    import urllib.request

    from app.services.live_capture import _LocalStaticServer

    secret = tmp_path / "secret.txt"
    secret.write_text("FIREWORKS_API_KEY=fw_should_not_leak", encoding="utf-8")
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<h1>ok</h1>", encoding="utf-8")
    try:
        os.symlink(secret, site / "leak.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this platform")

    with _LocalStaticServer(site) as server:
        ok = urllib.request.urlopen(server.url + "index.html", timeout=5).read()
        assert b"ok" in ok
        with pytest.raises(urllib.error.HTTPError) as blocked:
            urllib.request.urlopen(server.url + "leak.txt", timeout=5)
        assert blocked.value.code == 404


# ---------------------------------------------------------------------------
# Director: what it may do, how it sizes a take, and how it picks a treatment
# ---------------------------------------------------------------------------

_TOOL_APP_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Acme Studio</title>
  <meta name="description" content="Name a project and preview it in the browser." />
  <style>
    body { margin: 0; font-family: sans-serif; background: #0a0a0a; color: #fafafa; }
    section { min-height: 760px; padding: 64px; box-sizing: border-box; }
    button, input { padding: 12px 20px; border-radius: 8px; border: 0; font-size: 16px; }
    input { width: 320px; }
  </style>
</head>
<body>
  <section id="hero">
    <h1>Acme Studio</h1>
    <input id="name" type="text" placeholder="Project name" />
    <input type="password" placeholder="Password" />
    <button role="tab" onclick="document.getElementById('status').innerHTML='<button>Preview running</button>'">Interactive Demo</button>
    <button onclick="document.body.dataset.deleted='yes'">Delete project</button>
    <a href="https://example.com/pricing">Pricing</a>
    <p id="status">Ready</p>
  </section>
  <section id="cta">
    <h2>Launch in Minutes</h2>
    <p>Deploy anywhere with one command.</p>
  </section>
</body>
</html>
"""


def _targets() -> list[dict]:
    return [
        {"id": "t0", "kind": "control", "label": "Interactive Demo", "role": "tab"},
        {"id": "t1", "kind": "control", "label": "Delete project", "role": "button"},
        {"id": "t2", "kind": "control", "label": "Pricing", "role": "a", "href": "https://example.com/pricing"},
        {"id": "t3", "kind": "input", "label": "Project name", "input_type": "text", "name": "name"},
        {"id": "t4", "kind": "input", "label": "Password", "input_type": "password", "name": "password"},
        {"id": "t5", "kind": "heading", "label": "Launch in Minutes"},
    ]


def test_vet_action_keeps_only_what_the_recorder_may_run() -> None:
    from app.services.walkthrough_director import vet_action

    source = "Product: Acme Studio"

    def vet(**raw):
        return vet_action(raw, _targets(), source)

    typed = vet(action="type", target_id="t3", text="Acme Studio", submit=True)
    assert typed is not None and (typed.kind, typed.label, typed.text, typed.submit) == (
        "type",
        "Project name",
        "Acme Studio",
        True,
    )
    assert vet(action="click", target_id="t0") is not None
    assert vet(action="scroll", target_id="t5") is not None
    assert vet(action="hover", target_id="t3") is not None
    assert vet(action="press", text="escape") is not None

    assert vet(action="click", target_id="t1") is None  # destructive label
    assert vet(action="click", target_id="t2") is None  # link that leaves the page
    assert vet(action="type", target_id="t4", text="Acme Studio") is None  # password field
    assert vet(action="type", target_id="t3", text="made up by the model") is None
    assert vet(action="click", target_id="t9") is None  # not on screen
    assert vet(action="scroll", target_id="t0") is None  # only headings scroll
    assert vet(action="press", text="Enter") is None  # only Escape may be pressed
    assert vet(action="drag", target_id="t0") is None


def test_account_controls_are_never_offered_to_a_director() -> None:
    from app.services.walkthrough_director import list_targets

    dom = {
        "controls": [
            {"text": "Sign in", "role": "button"},
            {"text": "Create account", "role": "button"},
            {"text": "Open the demo", "role": "button"},
            {"text": "Greyed out", "role": "button", "disabled": True},
        ],
        "inputs": [],
        "headings": [{"text": "Above the fold", "absY": 100}, {"text": "Further down", "absY": 1400}],
        "scrollY": 0,
    }
    labels = [(t["kind"], t["label"]) for t in list_targets(dom, 720)]
    assert labels == [("control", "Open the demo"), ("heading", "Further down")]


def test_a_longer_target_gets_more_steps_and_more_words() -> None:
    from app.services.walkthrough_director import Treatment, steps_for_target, word_budget

    treatment = Treatment(style="x")
    assert [steps_for_target(sec) for sec in (30, 60, 120, 180)] == [3, 6, 13, 19]

    def spoken_seconds(target: int) -> float:
        steps = steps_for_target(target)
        opening, per_step, closing = word_budget(target, steps, treatment)
        return (opening + closing + per_step * steps) / treatment.words_per_sec

    short, long = spoken_seconds(30), spoken_seconds(180)
    assert long > short * 4
    # Narration plus per-step travel should land near the length that was asked for.
    for target in (30, 60, 120, 180):
        total = spoken_seconds(target) + steps_for_target(target) * 1.4
        assert abs(total - target) <= target * 0.15


def test_local_director_reads_the_page_before_choosing_a_treatment() -> None:
    from app.services.walkthrough_director import LocalDirector

    director = LocalDirector()
    tool_screen = {
        "targets": [
            {"id": "t0", "kind": "input", "label": "Project name"},
            {"id": "t1", "kind": "control", "label": "Run", "role": "button"},
        ],
        "scroll_h": 720,
        "viewport_h": 720,
    }
    article_screen = {
        "targets": [
            {"id": "t0", "kind": "heading", "label": "How it works"},
            {"id": "t1", "kind": "heading", "label": "Pricing"},
            {"id": "t2", "kind": "heading", "label": "FAQ"},
        ],
        "scroll_h": 4200,
        "viewport_h": 720,
    }
    tool = director.choose_treatment({}, tool_screen, 60)
    article = director.choose_treatment({}, article_screen, 120)

    assert tool.style != article.style
    assert tool.framing == "close" and article.framing == "medium"
    assert article.pace == "calm"


def test_fit_script_fills_gaps_and_holds_the_word_budget() -> None:
    from app.services.walkthrough_director import Action, LocalDirector, Treatment, fit_script, word_budget

    treatment = Treatment(style="x")
    actions = [
        Action("click", "Interactive Demo", "control", note="brings up Preview running"),
        Action("scroll", "Launch in Minutes", "heading", note="comes into view"),
        Action("hover", "Project name", "input"),
    ]
    filler = LocalDirector().write_script(treatment, {"display_name": "Acme"}, actions, 30)
    rambling = " ".join(["word"] * 200)
    raw = {
        "opening_line": "Demos take too long.",
        "lines": [
            {"step": 1, "chapter": "Open the demo", "narration": rambling},
            {"step": 3, "chapter": "", "narration": "Name the project here."},
        ],
        "closing_line": "",
    }
    opening, lines, closing = fit_script(raw, filler, actions, treatment, 30)

    assert opening == "Demos take too long."
    assert closing  # taken from the local script
    assert [line.chapter for line in lines][0] == "Open the demo"
    assert lines[1].narration  # step 2 was missing and got a local line
    assert lines[2].narration == "Name the project here."
    opening_words, step_words, closing_words = word_budget(30, len(actions), treatment)
    budget = opening_words + closing_words + step_words * len(actions)
    spoken = len(opening.split()) + len(closing.split()) + sum(len(l.narration.split()) for l in lines)
    assert spoken <= budget * 1.2


# ---------------------------------------------------------------------------
# Nexus Auto director, with Fireworks stood in for
# ---------------------------------------------------------------------------


class _FakeNexus:
    """Answers the three director calls the way a tool-calling model would."""

    def __init__(self, rounds: list[list[dict]], script_lines: list[dict]) -> None:
        self.rounds = list(rounds)
        self.script_lines = script_lines
        self.headers: dict = {}
        self.tools_called: list[str] = []
        self.offered: list[str] = []
        self.script_request: dict = {}

    class _Resp:
        def __init__(self, status_code: int, body: dict | None = None) -> None:
            self.status_code = status_code
            self._body = body or {}

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self) -> dict:
            return self._body

    def post(self, url, headers=None, json=None, timeout=None):  # noqa: A002
        import json as jsonlib

        self.headers = dict(headers or {})
        tool = json["tools"][0]["function"]["name"]
        self.tools_called.append(tool)
        payload = jsonlib.loads(json["messages"][1]["content"])
        if tool == "set_treatment":
            arguments = {
                "style": "Do one real task from start to finish, because this is a tool people operate.",
                "tone": "practical",
                "pace": "brisk",
                "framing": "close",
            }
        elif tool == "next_actions":
            ids = {target["label"]: target["id"] for target in payload["screen"]["targets"]}
            self.offered.extend(ids)
            proposals = self.rounds.pop(0) if self.rounds else []
            arguments = {
                "actions": [{**item, "target_id": ids.get(item.get("target_id", ""), "missing")} for item in proposals],
                "done": not proposals,
            }
        else:
            self.script_request = payload
            arguments = {
                "opening_line": "Naming and previewing a project should take seconds.",
                "lines": self.script_lines,
                "closing_line": "Open Acme Studio and try it yourself.",
            }
        call = {"function": {"name": tool, "arguments": jsonlib.dumps(arguments)}}
        return self._Resp(200, {"model": "open-weight-test", "choices": [{"message": {"tool_calls": [call]}}]})


def test_nexus_director_stays_on_nexus_and_hands_over_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import walkthrough_director as wd

    monkeypatch.delenv("FIREWORKS_NEXUS_PROVIDERS", raising=False)
    fake = _FakeNexus(rounds=[], script_lines=[])
    monkeypatch.setattr(wd.httpx, "post", fake.post)
    session = wd.open_session("fw_test", "auto")
    screen = {"targets": [{"id": "t0", "kind": "control", "label": "Run"}], "scroll_h": 720, "viewport_h": 720}

    treatment = session.choose_treatment({"display_name": "Acme"}, screen, 60)

    assert fake.headers.get("x-nexus-providers") == "fireworks"
    assert fake.tools_called == ["set_treatment"]
    assert (treatment.pace, treatment.framing) == ("brisk", "close")
    assert session.active.engine == "nexus"

    # One failed call hands the rest of the take to the local director.
    def broken(url, headers=None, json=None, timeout=None):  # noqa: A002
        return _FakeNexus._Resp(500)

    monkeypatch.setattr(wd.httpx, "post", broken)
    proposals = session.next_actions(treatment, {}, screen, [], 3)
    assert session.degraded is True
    assert session.active.engine == "local"
    assert proposals and proposals[0]["action"] in ("click", "hover")


@pytest.fixture(scope="module")
def directed_walkthrough(tmp_path_factory: pytest.TempPathFactory):
    """One walkthrough directed by the stand-in Nexus, shared by the tests below."""
    if resolve_chromium_executable() is None:
        pytest.skip("No Chromium/Chrome/Edge executable available for live walkthrough test")
    from app.services import walkthrough_director as wd

    tmp_path = tmp_path_factory.mktemp("directed")
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "index.html").write_text(_TOOL_APP_HTML, encoding="utf-8")

    fake = _FakeNexus(
        rounds=[
            [
                {"action": "type", "target_id": "Project name", "text": "Acme Studio"},
                {"action": "click", "target_id": "Delete project"},
                {"action": "click", "target_id": "Interactive Demo"},
            ],
            [{"action": "scroll", "target_id": "Launch in Minutes"}],
            [],
        ],
        script_lines=[
            {"step": 1, "chapter": "Start a project", "narration": "Give the project a name."},
            {"step": 2, "chapter": "Start a project", "narration": "One click starts the live preview."},
            {"step": 3, "chapter": "Ship it", "narration": "Further down, the page shows how to launch."},
        ],
    )
    patch = pytest.MonkeyPatch()
    patch.setenv("FIREWORKS_API_KEY", "fw_test")
    patch.setattr(wd.httpx, "post", fake.post)
    try:
        with _LocalStaticServer(site_dir) as server:
            edl = build_live_walkthrough_project(
                tmp_path / "proj",
                "walk_test_02",
                server.url,
                display_name="Acme Studio",
                use_fireworks=True,
                use_elevenlabs=False,
                allow_local=True,
                target_duration_sec=30,
            )
    finally:
        patch.undo()
    return edl, fake


def test_walkthrough_follows_the_nexus_director(directed_walkthrough) -> None:
    edl, fake = directed_walkthrough

    # The director was shown the delete button, but never the password field.
    assert "Delete project" in fake.offered
    assert "Password" not in fake.offered
    # The delete click was vetted out, so three steps were scouted and scripted.
    scripted = [(step["action"], step["target"]) for step in fake.script_request["steps"]]
    assert scripted == [
        ("type", "Project name"),
        ("click", "Interactive Demo"),
        ("scroll", "Launch in Minutes"),
    ]
    assert fake.script_request["steps"][1]["result"] == "brings up Preview running"
    assert fake.script_request["steps"][2]["result"] == "Deploy anywhere with one command."

    assert edl.generation is not None
    assert edl.generation.engine == "nexus"
    assert edl.generation.model == "open-weight-test"
    assert edl.generation.style.startswith("Do one real task")
    assert (edl.generation.plannedSteps, edl.generation.recordedSteps) == (3, 3)
    # Steps that share a chapter title produce one chapter.
    assert [chapter.title for chapter in edl.chapters] == ["Start a project", "Ship it"]
    spoken = " ".join(word.text for word in edl.words)
    assert spoken.startswith("Naming and previewing a project")
    assert spoken.rstrip().endswith("try it yourself.")
    assert len(edl.zoomKeyframes) >= 3
    # A written script arrives with nothing cut out of it.
    assert not any(word.cut for word in edl.words)
    assert all(cut.reason == "silence" for cut in edl.cuts)


def test_edit_with_text_changes_exactly_what_it_names(directed_walkthrough) -> None:
    from app.services.director_agent import run_director_command

    edl, _ = directed_walkthrough
    phrase = "One click starts the live preview."
    spoken = [word.text for word in edl.words]
    first = next(i for i in range(len(spoken)) if spoken[i : i + 6] == phrase.split())
    line_words = edl.words[first : first + 6]

    cut = run_director_command(edl, f'cut the phrase "{phrase}"', use_fireworks=False).edl
    assert [w.text for w in cut.words if w.cut] == phrase.split()
    added = [c for c in cut.cuts if c.reason == "manual"]
    assert len(added) == 1
    # The cut covers that line of the video and stops short of the lines around it.
    assert added[0].start <= line_words[0].start + 0.05
    assert added[0].end >= line_words[-1].end - 0.05
    assert added[0].start >= edl.words[first - 1].end - 0.05
    assert added[0].end <= edl.words[first + 6].start + 0.05
    assert [c.title for c in cut.chapters] == [c.title for c in edl.chapters]
    assert cut.zoomKeyframes == edl.zoomKeyframes

    fewer = run_director_command(edl, "remove chapter Ship it", use_fireworks=False).edl
    assert [c.title for c in fewer.chapters] == ["Start a project"]
    assert fewer.words == edl.words and fewer.cuts == edl.cuts

    zoomed = run_director_command(edl, "zoom 2x", use_fireworks=False).edl
    assert len(zoomed.zoomKeyframes) == len(edl.zoomKeyframes)
    assert all(z.scale == 2.0 for z in zoomed.zoomKeyframes)
    assert zoomed.words == edl.words and zoomed.chapters == edl.chapters

    both = run_director_command(
        edl, "move captions to top and switch to emerald", use_fireworks=False
    ).edl
    assert both.style.captions.position == "top"
    assert both.style.backdrop.startswith("emerald")
    assert both.words == edl.words and both.cuts == edl.cuts

    # Edits never lose the record of how the walkthrough was made.
    for edited in (cut, fewer, zoomed, both):
        assert edited.generation == edl.generation


def test_edit_with_text_restyles_captions_and_nothing_else(directed_walkthrough) -> None:
    from app.services.director_agent import run_director_command

    edl, _ = directed_walkthrough
    assert edl.style.captions.preset == "pill"

    phrases = {
        "use karaoke captions": "karaoke",
        "make the captions minimal": "minimal",
        "outline captions": "outline",
        "caption style band": "band",
        "switch captions to pop": "pop",
        "bold captions that pop": "pop",
    }
    for phrase, preset in phrases.items():
        styled = run_director_command(edl, phrase, use_fireworks=False).edl
        expected = edl.model_copy(deep=True)
        expected.style.captions.preset = preset
        assert styled == expected, phrase

        # Both ways of asking for the default look undo it.
        for undo in ("back to the default captions", "normal captions"):
            assert run_director_command(styled, undo, use_fireworks=False).edl == edl

    combined = run_director_command(
        edl, "karaoke captions at the top, large", use_fireworks=False
    ).edl
    expected = edl.model_copy(deep=True)
    expected.style.captions.preset = "karaoke"
    expected.style.captions.position = "top"
    expected.style.captions.size = "large"
    assert combined == expected

    # A style word in an edit that is not about captions leaves them alone.
    for phrase in ("add a chapter titled Outline at 3s", "set padding to 40, minimal"):
        edited = run_director_command(combined, phrase, use_fireworks=False).edl
        assert edited != combined
        assert edited.style.captions == combined.style.captions


def test_walkthrough_records_the_pointer_and_what_it_did(directed_walkthrough) -> None:
    from app.services.pointer import pointer_position

    edl, _ = directed_walkthrough
    track = edl.pointer
    assert track is not None
    duration = edl.source.duration

    times = [sample[0] for sample in track.samples]
    assert times == sorted(times)
    assert 0.0 <= times[0] and times[-1] <= duration
    assert all(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 for _, x, y in track.samples)
    # The whole path of a short take fits in a few kilobytes.
    assert 20 <= len(track.samples) <= 300
    assert len(track.model_dump_json()) < 9000

    # Typing is a click into the field and one key per character. Then comes
    # the click on the button, and the scroll down the page.
    typed = "Acme Studio"
    assert [event.kind for event in track.events] == [
        "click",
        *["key"] * len(typed),
        "click",
        "scroll",
    ]
    event_times = [event.t for event in track.events]
    assert event_times == sorted(event_times)
    assert event_times[-1] <= duration
    keys = [event.t for event in track.events if event.kind == "key"]
    assert all(0.03 < later - earlier < 0.5 for earlier, later in zip(keys, keys[1:]))

    clicks = [event for event in track.events if event.kind == "click"]
    for click in clicks:
        # The pointer has come to rest on the target by the time it clicks,
        x, y = pointer_position(track.samples, click.t, 0.0)
        assert (x, y) == (click.x, click.y)
        assert pointer_position(track.samples, click.t - 0.2, 0.0) == (click.x, click.y)
        # and the zoom made for that step is on screen.
        assert any(zoom.start - 0.5 <= click.t <= zoom.end for zoom in edl.zoomKeyframes)
    # The name field is left of the button on the page.
    assert clicks[0].x < clicks[1].x
    assert abs(clicks[0].y - clicks[1].y) < 0.02


# ---------------------------------------------------------------------------
# Length control and the background job API
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    resolve_chromium_executable() is None,
    reason="No Chromium/Chrome/Edge executable available for live walkthrough test",
)
def test_target_length_sets_the_length_of_the_take(tmp_path: Path) -> None:
    sections = "".join(
        f"<section><h2>{title}</h2><p>{title} keeps the whole team working from one shared view, "
        "so changes show up for everyone the moment they are made and nothing has to be sent around by hand.</p></section>"
        for title in ("Shared Boards", "Live Comments", "Version History", "Access Control", "Usage Reports", "Exports")
    )
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "index.html").write_text(
        _SAMPLE_APP_HTML.replace('<section id="features">', sections + '<section id="features">'),
        encoding="utf-8",
    )

    durations = {}
    with _LocalStaticServer(site_dir) as server:
        for target in (20, 45):
            edl = build_live_walkthrough_project(
                tmp_path / f"proj_{target}",
                f"walk_len_{target}",
                server.url,
                display_name="Acme Studio",
                use_fireworks=False,
                allow_local=True,
                target_duration_sec=target,
            )
            durations[target] = edl.source.duration
            assert edl.generation is not None and edl.generation.targetDurationSec == target

    assert durations[45] > durations[20] + 12
    for target, duration in durations.items():
        assert abs(duration - target) <= target * 0.3, durations


def test_from_repo_rejects_a_length_outside_the_allowed_range() -> None:
    client = TestClient(app)
    for bad in (5, 600):
        resp = client.post(
            "/api/projects/from-repo/start",
            json={"repoUrl": "captainbishop/democut", "mode": "walkthrough", "targetDurationSec": bad},
        )
        assert resp.status_code == 422


@pytest.mark.skipif(
    resolve_chromium_executable() is None,
    reason="No Chromium/Chrome/Edge executable available",
)
def test_from_repo_job_reports_progress_and_finishes(tmp_path: Path) -> None:
    import time

    static_repo = tmp_path / "demo_site"
    static_repo.mkdir()
    (static_repo / "README.md").write_text("# Demo Site\n\nA crisp interactive app.", encoding="utf-8")
    (static_repo / "index.html").write_text(_SAMPLE_APP_HTML, encoding="utf-8")

    client = TestClient(app)
    started = client.post(
        "/api/projects/from-repo/start",
        json={
            "repoUrl": str(static_repo),
            "mode": "walkthrough",
            "useFireworks": False,
            "targetDurationSec": 20,
        },
    )
    assert started.status_code == 200, started.text
    job_id = started.json()["jobId"]

    seen_progress: list[float] = []
    seen_messages: set[str] = set()
    job: dict = {}
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        job = client.get(f"/api/projects/from-repo/jobs/{job_id}").json()
        seen_progress.append(job["progress"])
        seen_messages.add(job["message"])
        if job["status"] in ("completed", "failed"):
            break
        time.sleep(0.4)

    pid = job.get("projectId")
    try:
        assert job["status"] == "completed", job
        assert job["progress"] == 1.0
        assert seen_progress == sorted(seen_progress)
        assert any(message.startswith("Recording the take") for message in seen_messages)
        edl = client.get(f"/api/projects/{pid}/edl").json()
        assert edl["generation"]["targetDurationSec"] == 20
    finally:
        if pid:
            shutil.rmtree(DATA_DIR / pid, ignore_errors=True)

    assert client.get("/api/projects/from-repo/jobs/nope").status_code == 404
