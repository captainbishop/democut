from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
from app.services.ffmpeg_utils import probe_video
from app.services import product_demo
from app.services.product_demo import _plan_product_script, extract_product_brief
from app.services.repo_demo import inspect_repo

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_inspect_local_democut_repo(tmp_path: Path) -> None:
    snapshot = inspect_repo(str(REPO_ROOT), tmp_path / "clone")

    assert snapshot.name.lower() == "democut"
    assert snapshot.tagline
    assert len(snapshot.tagline) >= 20

    languages = {lang: pct for lang, pct in snapshot.languages}
    assert "TypeScript" in languages
    assert "Python" in languages
    assert sum(languages.values()) > 90.0

    assert snapshot.code_path
    assert (REPO_ROOT / snapshot.code_path).is_file()
    assert 4 <= len(snapshot.code_lines) <= 12

    assert len(snapshot.quickstart_lines) >= 1
    assert len(snapshot.quickstart_lines) <= 4

    assert len(snapshot.top_entries) >= 2
    assert snapshot.file_count > 0


def test_from_repo_end_to_end_and_command_chain() -> None:
    client = TestClient(app)
    resp = client.post(
        "/api/projects/from-repo",
        json={"repoUrl": str(REPO_ROOT), "backdrop": "midnight-indigo", "mode": "technical"},
    )
    assert resp.status_code == 200, resp.text
    edl = resp.json()
    project_id = edl["projectId"]
    try:
        assert edl["status"] == "ready"
        assert len(edl["chapters"]) == 4
        assert len(edl["zoomKeyframes"]) >= 2
        assert len(edl["words"]) >= 20
        assert len(edl["waveform"]["peaks"]) >= 20
        assert max(edl["waveform"]["peaks"]) > 0.01
        assert edl["source"]["hasAudio"] is True

        video_path = DATA_DIR / project_id / "normalized.mp4"
        assert video_path.is_file()
        probe = probe_video(video_path)
        assert probe.width == 1280
        assert probe.height == 720
        assert abs(probe.fps - 30.0) < 0.5
        assert probe.has_audio is True
        assert probe.duration > 5.0

        command = client.post(
            f"/api/projects/{project_id}/command",
            json={
                "instruction": "Switch to emerald, fast-forward pauses at 2.5x",
                "useFireworks": False,
            },
        )
        assert command.status_code == 200, command.text
        payload = command.json()
        assert payload["engine"] == "local"
        style = payload["edl"]["style"]
        assert style["backdrop"] == "emerald-dusk"
        assert style["silenceMode"] == "speedup"
        assert abs(style["silenceSpeed"] - 2.5) < 0.01
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_from_repo_invalid_path_returns_400(tmp_path: Path) -> None:
    client = TestClient(app)
    missing = str(tmp_path / "does-not-exist-repo")
    resp = client.post("/api/projects/from-repo", json={"repoUrl": missing})
    assert resp.status_code == 400
    assert "does not exist" in resp.json()["detail"].lower()


def test_extract_product_brief_local_democut(tmp_path: Path) -> None:
    snapshot = inspect_repo(str(REPO_ROOT), tmp_path / "clone")
    brief = extract_product_brief(REPO_ROOT, snapshot, str(REPO_ROOT))

    assert brief.display_name == "DemoCut"
    assert brief.repo_slug == "captainbishop/democut"
    assert brief.problem_hook
    assert not brief.problem_hook.lower().startswith(("repo is", "this repo is"))

    screenshot_names = [shot.path.name for shot in brief.screenshots]
    for expected in ("landing.png", "studio.png", "export.png"):
        assert expected in screenshot_names
    assert "banner.svg" not in screenshot_names
    assert "architecture.svg" not in screenshot_names
    assert all(shot.width >= 400 and shot.height >= 250 for shot in brief.screenshots)
    assert all(shot.caption for shot in brief.screenshots)
    assert all(
        not shot.caption.endswith("…")
        and shot.caption.split()[-1].lower() not in {"and", "or", "with"}
        for shot in brief.screenshots
    )

    assert 1 <= len(brief.features) <= 4
    assert any("GitHub" in title or "Studio" in title for title, _ in brief.features)
    assert 1 <= len(brief.proof_stats) <= 4
    assert any(
        value.isdigit() and int(value) >= 90 and "test" in label.lower()
        for value, label in brief.proof_stats
    )
    assert any(value == "MIT" for value, _ in brief.proof_stats)
    assert brief.quickstart_cmd


def test_from_repo_default_product_mode_end_to_end() -> None:
    client = TestClient(app)
    resp = client.post(
        "/api/projects/from-repo",
        json={"repoUrl": str(REPO_ROOT), "backdrop": "midnight-indigo"},
    )
    assert resp.status_code == 200, resp.text
    edl = resp.json()
    project_id = edl["projectId"]
    try:
        assert edl["status"] == "ready"
        assert edl["source"]["filename"] == "democut-product-demo.mp4"
        chapter_titles = [chapter["title"] for chapter in edl["chapters"]]
        assert "The Problem" in chapter_titles
        assert "Product Tour" in chapter_titles
        assert len(chapter_titles) == 5
        assert len(edl["zoomKeyframes"]) >= 2
        assert len(edl["words"]) >= 20
        assert len(edl["waveform"]["peaks"]) >= 20
        assert max(edl["waveform"]["peaks"]) > 0.01
        assert edl["source"]["hasAudio"] is True

        video_path = DATA_DIR / project_id / "normalized.mp4"
        assert video_path.is_file()
        probe = probe_video(video_path)
        assert probe.width == 1280
        assert probe.height == 720
        assert abs(probe.fps - 30.0) < 0.5
        assert probe.has_audio is True
        assert probe.duration > 5.0
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_from_repo_technical_mode_end_to_end() -> None:
    client = TestClient(app)
    resp = client.post(
        "/api/projects/from-repo",
        json={"repoUrl": str(REPO_ROOT), "mode": "technical"},
    )
    assert resp.status_code == 200, resp.text
    edl = resp.json()
    project_id = edl["projectId"]
    try:
        assert edl["status"] == "ready"
        assert edl["source"]["filename"] == "democut-demo.mp4"
        chapter_titles = [chapter["title"] for chapter in edl["chapters"]]
        assert chapter_titles == ["Overview", "Architecture", "Code Walkthrough", "Quick Start"]
        video_path = DATA_DIR / project_id / "normalized.mp4"
        assert video_path.is_file()
        probe = probe_video(video_path)
        assert probe.width == 1280
        assert probe.height == 720
        assert abs(probe.fps - 30.0) < 0.5
        assert probe.has_audio is True
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_plan_product_script_use_fireworks_toggle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = inspect_repo(str(REPO_ROOT), tmp_path / "clone")
    brief = extract_product_brief(REPO_ROOT, snapshot, str(REPO_ROOT))
    monkeypatch.setenv("FIREWORKS_API_KEY", "test-key")

    seen_keys: list[str] = []

    def _record_beats(_brief, api_key):
        seen_keys.append(api_key)
        return None  # force the local fallback script

    monkeypatch.setattr(product_demo, "_fireworks_beats", _record_beats)

    local = _plan_product_script(brief, use_fireworks=False)
    assert seen_keys == []
    assert len(local) == 5
    assert all(beat.narration for beat in local)

    _plan_product_script(brief, use_fireworks=True)
    assert seen_keys == ["test-key"]


def test_from_repo_use_fireworks_honored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FIREWORKS_API_KEY", "test-key")

    def _unexpected_beats(*_args, **_kwargs):
        raise AssertionError("Fireworks must not be called when useFireworks=false")

    monkeypatch.setattr(product_demo, "_fireworks_beats", _unexpected_beats)

    client = TestClient(app)
    resp = client.post(
        "/api/projects/from-repo",
        json={"repoUrl": str(REPO_ROOT), "useFireworks": False},
    )
    assert resp.status_code == 200, resp.text
    edl = resp.json()
    project_id = edl["projectId"]
    try:
        assert edl["status"] == "ready"
        assert len(edl["chapters"]) == 5
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)


def test_problem_hook_skips_a_bare_link_line() -> None:
    from types import SimpleNamespace

    from app.services.product_demo import _extract_problem_hook

    readme = (
        "# Acme\n\n"
        "**Live hosted app:** [https://acme.example.com](https://acme.example.com)\n\n"
        "Recording a short product demo usually takes far longer than expected.\n"
    )
    hook = _extract_problem_hook(readme, SimpleNamespace(tagline=""), "Acme")
    assert hook == "Recording a short product demo usually takes far longer than expected."
