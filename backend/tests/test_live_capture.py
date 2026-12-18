from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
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
        )

    assert edl.status == "ready"
    assert edl.source.filename == "acme-studio-walkthrough.mp4"
    assert edl.source.hasAudio is True
    assert len(edl.chapters) == 4
    assert len(edl.zoomKeyframes) >= 2
    assert len(edl.words) >= 15
    assert len(edl.waveform.peaks) >= 20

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
        assert len(edl["chapters"]) == 4
        assert len(edl["zoomKeyframes"]) >= 2
        assert (DATA_DIR / pid / "normalized.mp4").is_file()
    finally:
        shutil.rmtree(DATA_DIR / pid, ignore_errors=True)
