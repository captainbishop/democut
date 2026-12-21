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


@pytest.fixture(autouse=True)
def _forget_the_answering_model(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import walkthrough_director as wd

    monkeypatch.setattr(wd, "_answering_model", [])


class _Refused(Exception):
    """What httpx raises for a 4xx, as far as the director looks at it."""

    def __init__(self, status: int, text: str) -> None:
        super().__init__(f"HTTP {status}")
        self.response = type("Response", (), {"status_code": status, "text": text})()


def test_the_director_finds_the_name_this_key_may_call_and_keeps_it(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    from app.services import walkthrough_director as wd

    monkeypatch.delenv("FIREWORKS_NEXUS_PROVIDERS", raising=False)
    monkeypatch.delenv("FIREWORKS_WALKTHROUGH_MODEL", raising=False)
    us_router = "accounts/fireworks/routers/kimi-k3p1-pro-us"
    asked: list[str] = []
    fake = _FakeNexus(rounds=[], script_lines=[])

    def post(url, headers=None, json=None, timeout=None):  # noqa: A002
        asked.append(json["model"])
        if json["model"] != us_router:
            raise _Refused(404, '{"error": "Model not found, inaccessible, and/or not deployed"}')
        return fake.post(url, headers=headers, json=json, timeout=timeout)

    monkeypatch.setattr(wd.httpx, "post", post)
    screen = {"targets": [{"id": "t0", "kind": "control", "label": "Run"}], "scroll_h": 720, "viewport_h": 720}
    assert wd.walkthrough_models() == list(wd.WALKTHROUGH_DIRECTOR_MODELS)
    with caplog.at_level(logging.WARNING, logger=wd.__name__):
        session = wd.open_session("fw_test", wd.walkthrough_models())
        session.choose_treatment({"display_name": "Acme"}, screen, 60)

    # Each refused name is tried once, in order, and the one that answers directs the take.
    assert asked == ["kimi-k3p1-pro", "accounts/fireworks/models/kimi-k3p1-pro", us_router]
    refusals = [r.getMessage() for r in caplog.records if "did not answer" in r.getMessage()]
    assert len(refusals) == 2 and all("HTTP 404 " in line and "Model not found" in line for line in refusals)
    assert not any("fw_test" in line for line in refusals)

    # The next take starts on the name that worked.
    assert wd.walkthrough_models() == [us_router]
    # A model named in the environment is the only one tried.
    monkeypatch.setenv("FIREWORKS_WALKTHROUGH_MODEL", "auto")
    assert wd.walkthrough_models() == ["auto"]


def test_walkthroughs_are_directed_by_the_named_open_model(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import walkthrough_director as wd

    monkeypatch.delenv("FIREWORKS_NEXUS_PROVIDERS", raising=False)
    monkeypatch.delenv("FIREWORKS_WALKTHROUGH_MODEL", raising=False)
    assert wd.walkthrough_model() == "accounts/fireworks/models/kimi-k3p1-pro"
    monkeypatch.setenv("FIREWORKS_WALKTHROUGH_MODEL", "auto")
    assert wd.walkthrough_model() == "auto"
    monkeypatch.delenv("FIREWORKS_WALKTHROUGH_MODEL")

    asked: list[tuple[str, str | None, int]] = []
    fake = _FakeNexus(rounds=[], script_lines=[])

    def post(url, headers=None, json=None, timeout=None):  # noqa: A002
        asked.append((json["model"], (headers or {}).get("x-nexus-providers"), json["max_tokens"]))
        return fake.post(url, headers=headers, json=json, timeout=timeout)

    monkeypatch.setattr(wd.httpx, "post", post)
    session = wd.open_session("fw_test", wd.walkthrough_model())
    screen = {"targets": [{"id": "t0", "kind": "control", "label": "Run"}], "scroll_h": 720, "viewport_h": 720}
    session.choose_treatment({"display_name": "Acme"}, screen, 60)

    # A named model is asked directly, with room to reason before it calls the tool.
    assert asked == [("accounts/fireworks/models/kimi-k3p1-pro", None, asked[0][2])]
    assert asked[0][2] >= wd.PINNED_MIN_TOKENS


def test_a_named_model_that_does_not_answer_hands_the_take_to_nexus_auto(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    from app.services import walkthrough_director as wd

    monkeypatch.delenv("FIREWORKS_NEXUS_PROVIDERS", raising=False)
    asked: list[tuple[str, str | None]] = []
    fake = _FakeNexus(rounds=[], script_lines=[])

    def post(url, headers=None, json=None, timeout=None):  # noqa: A002
        asked.append((json["model"], (headers or {}).get("x-nexus-providers")))
        if json["model"] != "auto":
            return _FakeNexus._Resp(404)
        return fake.post(url, headers=headers, json=json, timeout=timeout)

    monkeypatch.setattr(wd.httpx, "post", post)
    session = wd.open_session("fw_test", "accounts/fireworks/models/kimi-k3p1-pro")
    screen = {"targets": [{"id": "t0", "kind": "control", "label": "Run"}], "scroll_h": 720, "viewport_h": 720}
    with caplog.at_level(logging.WARNING, logger=wd.__name__):
        treatment = session.choose_treatment({"display_name": "Acme"}, screen, 60)
        session.next_actions(treatment, {}, screen, [], 3)

    # One failed try on the named model, then the router answers that call and every later one.
    assert asked == [
        ("accounts/fireworks/models/kimi-k3p1-pro", None),
        ("auto", "fireworks"),
        ("auto", "fireworks"),
    ]
    assert session.active.engine == "nexus" and not session.fallbacks
    assert sum("Trying Nexus Auto for the rest" in r.getMessage() for r in caplog.records) == 1
    assert not any("fw_test" in r.getMessage() for r in caplog.records)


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

    # After Nexus has answered, one failed call is answered locally and Nexus keeps the take.
    def broken(url, headers=None, json=None, timeout=None):  # noqa: A002
        return _FakeNexus._Resp(500)

    monkeypatch.setattr(wd.httpx, "post", broken)
    proposals = session.next_actions(treatment, {}, screen, [], 3)
    assert session.degraded is False
    assert session.active.engine == "nexus"
    assert len(session.fallbacks) == 1 and session.fallbacks[0].startswith("next_actions")
    assert proposals and proposals[0]["action"] in ("click", "hover")

    # Several failures in a row hand the rest of the take to the local director.
    session.next_actions(treatment, {}, screen, [], 3)
    session.next_actions(treatment, {}, screen, [], 3)
    assert session.degraded is True
    assert session.active.engine == "local"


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
        # A request without a style or voice-over choice gets a film with the voice muted.
        assert (edl["generation"]["format"], edl["generation"]["narration"]) == ("film", False)
    finally:
        if pid:
            shutil.rmtree(DATA_DIR / pid, ignore_errors=True)

    assert client.get("/api/projects/from-repo/jobs/nope").status_code == 404


# ---------------------------------------------------------------------------
# Cut-off director answers, length on thin pages, zoom framing, sound
# ---------------------------------------------------------------------------


def _tool_reply(tool: str, arguments: str, finish: str = "tool_calls") -> "_FakeNexus._Resp":
    call = {"function": {"name": tool, "arguments": arguments}}
    return _FakeNexus._Resp(
        200,
        {"model": "open-weight-test", "choices": [{"finish_reason": finish, "message": {"tool_calls": [call]}}]},
    )


def test_a_cut_off_nexus_answer_is_asked_again_with_more_room(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    from app.services import walkthrough_director as wd

    ceilings: list[int] = []
    replies = [
        _tool_reply("next_actions", '{"actions": [{"action": "click", "target_id": "t0", "text": "Ru', "length"),
        _tool_reply("next_actions", '{"actions": [{"action": "click", "target_id": "t0"}], "done": false}'),
    ]

    def post(url, headers=None, json=None, timeout=None):  # noqa: A002
        ceilings.append(json["max_tokens"])
        return replies.pop(0)

    monkeypatch.setattr(wd.httpx, "post", post)
    director = wd.NexusDirector("fw_test", "auto")
    screen = {"targets": [{"id": "t0", "kind": "control", "label": "Run"}], "scroll_h": 720, "viewport_h": 720}
    with caplog.at_level(logging.INFO, logger=wd.__name__):
        proposals = director.next_actions(wd.Treatment(style="x"), {}, screen, [], 3)

    assert proposals == [{"action": "click", "target_id": "t0"}]
    assert ceilings[0] >= 3000 and ceilings[1] > ceilings[0]
    calls = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Director call")]
    assert calls == [
        "Director call next_actions attempt 1: unusable answer, finish reason length",
        "Director call next_actions attempt 2: ok, finish reason tool_calls",
    ]
    assert not any("fw_test" in r.getMessage() for r in caplog.records)


def test_one_bad_nexus_call_falls_back_for_that_call_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import walkthrough_director as wd

    treatment_args = '{"style": "Show the tool doing its job.", "tone": "plain", "pace": "steady", "framing": "medium"}'
    replies = [
        _tool_reply("set_treatment", treatment_args),
        # Both tries at the next call come back unusable.
        _tool_reply("next_actions", '{"actions": [{"action": "cli', "length"),
        _FakeNexus._Resp(200, {"choices": [{"finish_reason": "length", "message": {"content": ""}}]}),
        _tool_reply("next_actions", '{"actions": [{"action": "hover", "target_id": "t0"}], "done": false}'),
        _tool_reply("write_script", '{"opening_line": "Run it.", "lines": [{"step": 1, "chapter": "Run", "narration": "This runs the job."}], "closing_line": "That is all."}'),
    ]
    monkeypatch.setattr(wd.httpx, "post", lambda url, headers=None, json=None, timeout=None: replies.pop(0))
    session = wd.open_session("fw_test", "auto")
    screen = {"targets": [{"id": "t0", "kind": "control", "label": "Run"}], "scroll_h": 720, "viewport_h": 720}

    treatment = session.choose_treatment({}, screen, 60)
    local_answer = session.next_actions(treatment, {}, screen, [], 3)
    assert local_answer and session.degraded is False
    assert session.fallbacks == ["next_actions: no usable answer"]

    assert session.next_actions(treatment, {}, screen, [], 3) == [{"action": "hover", "target_id": "t0"}]
    plan = session.write_plan(treatment, {}, [wd.Action("click", "Run", "control")], 30)
    assert plan.engine == "nexus" and plan.model == "open-weight-test"
    assert plan.fallbacks == ["next_actions: no usable answer"]
    assert plan.lines[0].narration == "This runs the job."


def test_local_script_fills_its_budget_in_whole_sentences_without_repeats() -> None:
    import re

    from app.services.walkthrough_director import Action, LocalDirector, Treatment, word_budget

    brief = {
        "display_name": "Ledgerly",
        "page_description": "Ledgerly keeps shared expenses in one place.",
        "page_sections": [
            {"heading": "Groups", "blurb": "Every trip or household gets its own group. Members see the same balance."},
            {"heading": "Settle up", "blurb": "One tap shows who owes whom."},
        ],
        "page_controls": ["See an example", "Monthly view"],
    }
    actions = [
        Action("click", "See an example", "control", note="updates what the page shows"),
        Action("scroll", "Groups", "heading", note="Every trip or household gets its own group."),
        Action("scroll", "Settle up", "heading", note="One tap shows who owes whom."),
        Action("hover", "Monthly view", "control"),
        Action("scroll", "Groups", "heading", note="Every trip or household gets its own group."),
    ]
    treatment = Treatment(style="x")
    script = LocalDirector().write_script(treatment, brief, actions, 60)
    _, step_words, _ = word_budget(60, len(actions), treatment)

    lines = [item["narration"] for item in script["lines"]]
    for line in lines:
        assert line.endswith((".", "!", "?"))
        assert len(line.split()) >= step_words * 0.6, line
    sentences = [
        s for text in [script["opening_line"], *lines] for s in re.split(r"(?<=[.!?])\s+", text) if s
    ]
    assert len(sentences) == len(set(sentences)), sentences


def test_zoom_frames_the_element_and_spots_blank_areas() -> None:
    import numpy as np

    from app.services.live_capture import _zoom_frame, zoom_region_is_blank

    # A button in the top left corner: the frame is pushed inside the page.
    x, y, scale = _zoom_frame({"cx": 60, "cy": 40, "w": 120, "h": 40}, "click", 1.7)
    assert scale == 1.7
    assert (x, y) == (round(0.5 / 1.7, 4), round(0.5 / 1.7, 4))
    # A wide block gets a gentler zoom so all of it fits, or none at all.
    _, _, gentle = _zoom_frame({"cx": 640, "cy": 360, "w": 800, "h": 60}, "click", 1.7)
    assert 1.1 <= gentle < 1.3
    assert _zoom_frame({"cx": 640, "cy": 360, "w": 1200, "h": 300}, "click", 1.7) is None

    frame = np.full((180, 320), 12, dtype=np.uint8)
    frame[20:30, 20:90] = 230  # a line of text near the top left
    assert zoom_region_is_blank(frame, 0.8, 0.8, 2.0)
    assert not zoom_region_is_blank(frame, 0.2, 0.15, 2.0)
    gradient = np.tile(np.linspace(10, 40, 320, dtype=np.float32), (180, 1)).astype(np.uint8)
    assert zoom_region_is_blank(gradient, 0.5, 0.5, 1.5)


_TWO_BUTTON_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Ledgerly</title>
<meta name="description" content="Ledgerly keeps shared expenses in one place.">
<style>
  body { margin: 0; font-family: sans-serif; background: #0b0b0f; color: #eee; }
  section { min-height: 700px; padding: 64px; }
  button { padding: 12px 20px; border-radius: 8px; border: 0; background: #fafafa; color: #111; font-weight: 600; }
</style></head><body>
<section><h1>Ledgerly</h1><p>Split bills with friends without the spreadsheet.</p>
<button onclick="document.getElementById('s').textContent='Example group loaded'">See an example</button>
<button onclick="document.getElementById('s').textContent='Monthly view'">Monthly view</button>
<p id="s">Ready</p></section>
<section><h2>Groups</h2><p>Every trip or household gets its own group. Members see the same balance at the same time.</p></section>
<section><h2>Settle up</h2><p>One tap shows who owes whom. The smallest number of payments clears every debt.</p></section>
</body></html>
"""


@pytest.mark.skipif(
    resolve_chromium_executable() is None,
    reason="No Chromium/Chrome/Edge executable available for live walkthrough test",
)
def test_a_page_with_two_buttons_still_fills_the_length_asked_for(tmp_path: Path) -> None:
    import re

    from app.services.live_capture import _frame_gray, zoom_region_is_blank

    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "index.html").write_text(_TWO_BUTTON_HTML, encoding="utf-8")

    with _LocalStaticServer(site_dir) as server:
        for target in (60, 30):
            proj = tmp_path / f"proj_{target}"
            edl = build_live_walkthrough_project(
                proj,
                f"walk_thin_{target}",
                server.url,
                display_name="Ledgerly",
                use_fireworks=False,
                allow_local=True,
                target_duration_sec=target,
            )
            duration = edl.source.duration
            assert abs(duration - target) <= target * 0.15, (target, duration)
            assert edl.generation is not None
            assert edl.generation.targetDurationSec == target
            assert edl.generation.recordedDurationSec == pytest.approx(duration, abs=0.05)
            # The pauses are part of the timing, so nothing shortens the export by default.
            assert not any(cut.enabled for cut in edl.cuts)

            spoken = " ".join(word.text for word in edl.words)
            sentences = [s for s in re.split(r"(?<=[.!?])\s+", spoken) if s]
            assert len(sentences) == len(set(sentences)), sentences

            assert edl.zoomKeyframes
            for zoom in edl.zoomKeyframes:
                gray = _frame_gray(proj / "normalized.mp4", zoom.start + 0.55)
                assert gray is not None
                assert not zoom_region_is_blank(gray, zoom.targetX, zoom.targetY, zoom.scale), zoom

            assert edl.sound.effects.enabled is True
            assert (edl.sound.effects.clicks, edl.sound.effects.typing, edl.sound.effects.whoosh) == (True, True, True)
            assert edl.sound.music.track == "calm"
            assert 0.0 < edl.sound.music.volume <= 0.2 and edl.sound.music.duck >= 0.6
            assert edl.sound.voice.volume == 1.0 and edl.sound.voice.muted is False


_SIGN_IN_SITE = {
    "index.html": """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Tally</title>
<meta name="description" content="Tally tracks team goals without the spreadsheet.">
<style>
  body { margin: 0; font-family: sans-serif; background: #0b0b0f; color: #eee; }
  nav { display: flex; gap: 24px; padding: 16px 64px; }
  nav a { color: #eee; padding: 8px 12px; }
  section { min-height: 700px; padding: 64px; }
  button { padding: 12px 20px; border: 0; border-radius: 8px; background: #fafafa; color: #111; }
</style></head><body>
<nav><a href="pricing.html">Pricing</a><button onclick="location.href='signin.html'">Sign in</button></nav>
<section><h1>Tally</h1><p>Goals your whole team can see.</p></section>
<section><h2>Shared goals</h2><p>Every goal has one owner and a date. The whole team sees progress as it happens.</p></section>
<section><h2>Weekly check-ins</h2><p>Each Friday Tally asks for a one-line update. Answers land in one digest.</p></section>
<section><h2>Progress reports</h2><p>Reports group goals by team. Leaders see what is slipping before it is late.</p></section>
</body></html>
""",
    "pricing.html": """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Tally pricing</title>
<style>body { margin: 0; font-family: sans-serif; background: #0b0b0f; color: #eee; } section { min-height: 700px; padding: 64px; }</style>
</head><body>
<section><h1>Plans for every team</h1><p>Start free with up to five people. Paid plans add reports and single sign-on.</p></section>
<section><h2>Questions about billing</h2><p>Plans are billed monthly. You can change plans at any time.</p></section>
</body></html>
""",
    "signin.html": """<!doctype html>
<html><head><title>Welcome back</title></head><body><h1>Welcome back</h1>
<input type="password" placeholder="Password"></body></html>
""",
}


@pytest.mark.skipif(
    resolve_chromium_executable() is None,
    reason="No Chromium/Chrome/Edge executable available for live walkthrough test",
)
def test_a_site_behind_sign_in_gets_a_full_tour_of_its_public_pages(tmp_path: Path) -> None:
    from app.services.live_capture import SIGN_IN_NOTE

    site_dir = tmp_path / "site"
    site_dir.mkdir()
    for name, html in _SIGN_IN_SITE.items():
        (site_dir / name).write_text(html, encoding="utf-8")

    target = 60
    with _LocalStaticServer(site_dir) as server:
        edl = build_live_walkthrough_project(
            tmp_path / "proj",
            "walk_public",
            server.url,
            display_name="Tally",
            use_fireworks=False,
            allow_local=True,
            target_duration_sec=target,
        )

    assert abs(edl.source.duration - target) <= target * 0.15, edl.source.duration
    assert edl.generation is not None
    assert edl.generation.notes == [SIGN_IN_NOTE]

    spoken = " ".join(word.text for word in edl.words)
    titles = " ".join(chapter.title for chapter in edl.chapters)
    for heading in ("Shared goals", "Weekly check-ins", "Progress reports", "Plans for every team"):
        assert heading in spoken or heading in titles, heading
    assert "Pricing" in spoken
    assert "Welcome back" not in spoken and "Sign in" not in spoken
    # The sign-in button is never clicked: every click lands on the pricing link.
    clicks = [event for event in edl.pointer.events if event.kind == "click"]
    assert clicks and all(event.x < 0.2 and event.y < 0.12 for event in clicks), clicks


# ---------------------------------------------------------------------------
# The designed finish: look, title cards and the holds under them
# ---------------------------------------------------------------------------

_BRAND_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Brightdesk | Support inbox for small teams</title>
<meta name="description" content="Brightdesk turns customer email into one shared inbox your whole team can answer from.">
<style>
  body { margin: 0; font-family: sans-serif; background: #ffffff; color: #111827; }
  section { min-height: 720px; padding: 64px 48px; box-sizing: border-box; }
  .btn { padding: 12px 20px; border-radius: 8px; background: #2563eb; color: #fff; border: 0; font-weight: 600; }
  .card { padding: 16px; border: 1px solid #e5e7eb; border-radius: 8px; margin-top: 12px; max-width: 520px; }
</style></head><body>
<section>
  <h1>One inbox for every customer</h1>
  <p>Brightdesk turns customer email into one shared inbox your whole team can answer from.</p>
  <button class="btn" onclick="document.getElementById('inbox').textContent='3 open conversations'">Open inbox</button>
  <button class="btn" onclick="document.getElementById('inbox').textContent='Reply drafted'">Draft a reply</button>
  <div class="card" id="inbox">No conversation selected</div>
</section>
<section><h2>Shared replies</h2><p>Save the answers your team gives most often. Anyone can send them in two clicks.</p></section>
<section><h2>Assignment rules</h2><p>New messages go to the right person by topic. Nobody answers the same customer twice.</p></section>
</body></html>
"""


def _assert_card_limits(edl: ProjectEDL) -> None:
    from app.services.walkthrough_look import INTRO_MAX_WORDS, SECTION_MAX_WORDS, SECTION_MIN_WORDS

    kinds = [card.kind for card in edl.cards]
    assert kinds[0] == "title" and kinds[-1] == "end" and "section" in kinds, kinds
    assert kinds.count("section") <= 4
    for card in edl.cards:
        assert card.start + card.duration <= edl.source.duration + 1e-3
        words = " ".join(card.lines).split()
        if card.kind == "title":
            assert 1 <= len(words) <= INTRO_MAX_WORDS and card.animation == "words"
        elif card.kind == "section":
            assert SECTION_MIN_WORDS <= len(words) <= SECTION_MAX_WORDS, card.lines
        else:
            assert card.wordmark and len(card.lines) == 1


def _assert_nothing_under_cards(edl: ProjectEDL) -> None:
    spans = [(card.start, card.start + card.duration) for card in edl.cards]
    assert edl.pointer is not None and edl.pointer.events
    for event in edl.pointer.events:
        assert not any(start <= event.t <= end for start, end in spans), (event, spans)
    for word in edl.words:
        assert not any(start < word.end and word.start < end for start, end in spans), (word, spans)


@pytest.mark.skipif(
    resolve_chromium_executable() is None,
    reason="No Chromium/Chrome/Edge executable available for live walkthrough test",
)
def test_a_film_carries_its_story_on_cards_over_still_footage(tmp_path: Path) -> None:
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "index.html").write_text(_BRAND_HTML, encoding="utf-8")

    target = 30
    with _LocalStaticServer(site_dir) as server:
        edl = build_live_walkthrough_project(
            tmp_path / "proj", "walk_film", server.url, display_name="Brightdesk",
            use_fireworks=False, allow_local=True, target_duration_sec=target, format="film",
        )

    assert abs(edl.source.duration - target) <= target * 0.15, edl.source.duration
    _assert_card_limits(edl)
    _assert_nothing_under_cards(edl)
    assert edl.cards[-1].wordmark == "Brightdesk"
    assert edl.cards[0].lines == ["One inbox for every customer"]

    assert edl.sound.voice.muted is True
    assert edl.words, "the narration is kept so unmuting brings it back"
    assert edl.style.captions.enabled is False
    assert edl.sound.music.track == "calm" and edl.sound.music.volume >= 0.25
    assert edl.sound.effects.enabled is True
    assert not any(chapter.enabled for chapter in edl.chapters)

    assert (edl.style.theme, edl.style.accentColor) == ("clean-light", "#2563eb")
    assert edl.style.cursor.size > 1.0 and edl.style.cursor.clickEffect == "ripple"
    assert edl.style.cursor.clickColor == "#2563eb"
    receipt = edl.generation
    assert receipt is not None
    assert (receipt.format, receipt.narration, receipt.theme, receipt.accentColor) == ("film", False, "clean-light", "#2563eb")
    assert "#2563eb" in receipt.look and "\u2014" not in receipt.look


@pytest.mark.skipif(
    resolve_chromium_executable() is None,
    reason="No Chromium/Chrome/Edge executable available for live walkthrough test",
)
def test_a_tour_is_narrated_on_a_stage_that_matches_a_dark_page(tmp_path: Path) -> None:
    from app.services.walkthrough_look import is_orange

    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "index.html").write_text(_SAMPLE_APP_HTML, encoding="utf-8")

    target = 30
    with _LocalStaticServer(site_dir) as server:
        edl = build_live_walkthrough_project(
            tmp_path / "proj", "walk_tour", server.url, display_name="Acme Studio",
            use_fireworks=False, allow_local=True, target_duration_sec=target, format="tour",
        )

    assert abs(edl.source.duration - target) <= target * 0.15, edl.source.duration
    _assert_card_limits(edl)
    _assert_nothing_under_cards(edl)
    assert edl.sound.voice.muted is False
    assert edl.style.captions.enabled is True
    # The page is dark and has no brand colour: a dark stage, never orange.
    assert edl.style.theme == "graphite"
    assert edl.style.accentColor and not is_orange(edl.style.accentColor)
    assert edl.generation is not None and edl.generation.format == "tour"


def test_the_look_comes_from_the_page_colours() -> None:
    from app.services.caption_styles import contrast_ratio
    from app.services.walkthrough_look import (
        ACCENT_MIN_CONTRAST,
        fit_accent,
        is_orange,
        offered_themes,
        read_look,
        stage_ground,
    )

    light = read_look({"body": "#ffffff", "fills": {"#2563eb": 4, "#ffffff": 9}})
    assert (light.theme, light.accent, light.brand) == ("clean-light", "#2563eb", "#2563eb")
    dark = read_look({"body": "#0a0a0a", "main": "#111111", "fills": {"#fafafa": 3}})
    assert dark.theme != light.theme and dark.brand is None
    assert not is_orange(dark.accent)
    assert all(item["id"] != "sunset" for item in offered_themes(dark))

    # A meta theme-color is used when no button carries the brand.
    assert read_look({"body": "rgb(255, 255, 255)", "themeColor": "#16a34a", "fills": {}}).accent == "#16a34a"
    # An orange brand stays orange, and only then.
    orange = read_look({"body": "#ffffff", "fills": {"#f97316": 2}})
    assert is_orange(orange.brand) and any(item["id"] == "sunset" for item in offered_themes(orange))

    # A pale brand on a light stage is darkened just enough to read.
    ground = stage_ground("clean-light")
    fitted, moved = fit_accent("#a5f3fc", ground)
    assert moved and contrast_ratio(fitted, ground) >= ACCENT_MIN_CONTRAST
    assert contrast_ratio(fitted, ground) < ACCENT_MIN_CONTRAST + 0.6


def test_card_text_respects_the_card_limits() -> None:
    from app.services.walkthrough_director import Action, ScriptLine, fit_cards

    actions = [Action("click", "Open inbox", "control"), Action("scroll", "Assignment", "heading"),
               Action("hover", "A very long label that keeps on going past five words", "control")]
    lines = [ScriptLine("Inbox", "a"), ScriptLine("Rules", "b"), ScriptLine("Rules", "c")]
    brief = {"display_name": "Brightdesk", "headline": "The support inbox your whole team will actually enjoy using"}

    intro, sections = fit_cards({"intro_card": "Shared support inbox for small teams, made simple"}, {}, actions, lines, brief, 4)
    assert intro == "Shared support inbox for small teams"
    assert sections == {0: "Open inbox", 1: "Inside Assignment"}

    raw = {"section_cards": [{"step": 3, "text": "Hover over every single control today"}, {"step": 9, "text": "Out of range"},
                             {"step": 1, "text": "One"}]}
    _, chosen = fit_cards(raw, {}, actions, lines, {"headline": "One inbox"}, 4)
    assert chosen == {2: "Hover over every single control"}
    _, capped = fit_cards({}, {}, actions, [ScriptLine(str(i), "x") for i in range(3)], brief, 1)
    assert list(capped) == [0]


def test_a_model_directed_take_has_cards_even_when_the_model_writes_none(directed_walkthrough) -> None:
    edl, _fake = directed_walkthrough
    kinds = [card.kind for card in edl.cards]
    assert kinds and kinds[0] == "title" and kinds[-1] == "end", kinds
    assert edl.cards[0].start < 1.0
    assert edl.cards[-1].start + edl.cards[-1].duration <= edl.source.duration + 0.05
    # Nothing plays after the end card.
    assert edl.cards[-1].start + edl.cards[-1].duration >= edl.source.duration - 0.05
    _assert_nothing_under_cards(edl)


def test_the_camera_lets_go_of_a_button_whose_click_opens_a_dialog(tmp_path: Path) -> None:
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "index.html").write_text(
        """<!doctype html><html><head><title>Taskline</title>
        <style>
          body { font-family: sans-serif; margin: 0; padding: 48px; background: #101114; color: #f4f4f5; }
          .bar { display: flex; justify-content: flex-end; margin-top: 40px; }
          button { font-size: 18px; padding: 12px 20px; }
          #sheet { display: none; position: fixed; z-index: 50; left: 50%; top: 50%; width: 420px;
                   transform: translate(-50%, -50%); background: #26221f; padding: 28px; border-radius: 16px; }
          #sheet.open { display: block; }
        </style></head><body>
        <h1>What should your agent deliver?</h1>
        <p>Describe a task, approve the plan, and see what was delivered.</p>
        <div class="bar"><button id="assign">Assign to agent</button></div>
        <div id="sheet" role="dialog" aria-label="Connect your agent">
          <h2>Connect your agent</h2><p>Connect an agent to start assigning tasks from here.</p>
        </div>
        <script>
          document.getElementById('assign').addEventListener('click', () =>
            document.getElementById('sheet').classList.add('open'));
        </script></body></html>""",
        encoding="utf-8",
    )
    with _LocalStaticServer(site_dir) as server:
        edl = build_live_walkthrough_project(
            tmp_path / "proj",
            "walk_dialog_01",
            server.url,
            display_name="Taskline",
            use_fireworks=False,
            use_elevenlabs=False,
            allow_local=True,
            target_duration_sec=30,
        )
    assert edl.pointer is not None
    clicks = [event for event in edl.pointer.events if event.kind == "click" and event.x > 0.6]
    assert clicks, "the Assign button was never clicked"
    clicked_at = clicks[0].t
    on_button = [
        zoom
        for zoom in edl.zoomKeyframes
        if zoom.start <= clicked_at <= zoom.end and zoom.targetX > 0.55
    ]
    # The zoom on the button ends soon after the click instead of cropping the dialog.
    assert all(zoom.end - clicked_at < 1.5 for zoom in on_button), [
        (zoom.start, zoom.end) for zoom in on_button
    ]
    # Whatever frames the next two seconds is centred on the dialog, or is the full frame.
    after = [zoom for zoom in edl.zoomKeyframes if zoom.start < clicked_at + 2.5 and zoom.end > clicked_at + 1.6]
    assert all(abs(zoom.targetX - 0.5) < 0.12 for zoom in after), [
        (zoom.start, zoom.end, zoom.targetX) for zoom in after
    ]


def test_a_slow_site_keeps_a_short_intro_card_and_loses_its_loading(tmp_path: Path) -> None:
    import http.server
    import socketserver
    import threading
    import time

    # A page that takes three seconds to arrive and then polls, so the network never goes quiet.
    html = _BRAND_HTML.replace(
        "</body>",
        "<script>setInterval(() => fetch('/ping?' + Date.now()).catch(() => {}), 250);</script></body>",
    ).encode("utf-8")

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            polling = self.path.startswith("/ping")
            time.sleep(0.2 if polling else 3.0)
            body = b"ok" if polling else html
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/plain" if polling else "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                return

    class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True

        def handle_error(self, request: object, client_address: object) -> None:
            return

    server = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        edl = build_live_walkthrough_project(
            tmp_path / "proj", "walk_slow", f"http://127.0.0.1:{server.server_address[1]}/",
            display_name="Brightdesk", use_fireworks=False, allow_local=True,
            target_duration_sec=30, format="film",
        )
    finally:
        server.shutdown()

    intro = edl.cards[0]
    assert intro.kind == "title"
    # The card keeps the length it was given instead of stretching over the wait.
    assert intro.start > 3.0 and intro.duration <= 5.0, (intro.start, intro.duration)
    # Everything before it is cut, so the finished video opens on the card.
    head = edl.cuts[0]
    assert (head.start, head.enabled) == (0.0, True) and abs(head.end - intro.start) < 0.01
    assert all(zoom.start >= intro.start + intro.duration - 0.2 for zoom in edl.zoomKeyframes)
