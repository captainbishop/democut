from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
from app.services.ffmpeg_utils import probe_video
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
        json={"repoUrl": str(REPO_ROOT), "backdrop": "midnight-indigo"},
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
