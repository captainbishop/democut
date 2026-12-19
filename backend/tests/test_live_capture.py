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


def test_walkthrough_narration_uses_nexus_provider_header(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import live_capture

    seen: dict = {}

    class _Resp:
        status_code = 500

    def fake_post(url, headers=None, json=None, timeout=None):  # noqa: A002
        seen.update(headers or {})
        return _Resp()

    monkeypatch.setenv("FIREWORKS_API_KEY", "fw_test")
    monkeypatch.delenv("FIREWORKS_NEXUS_PROVIDERS", raising=False)
    monkeypatch.delenv("FIREWORKS_PRODUCT_MODEL", raising=False)
    monkeypatch.delenv("FIREWORKS_DIRECTOR_MODEL", raising=False)
    monkeypatch.setattr(live_capture.httpx, "post", fake_post)
    capture = live_capture.LiveCaptureResult(
        video_path=Path("x.webm"),
        url="https://example.com",
        page_title="Example",
        page_description="",
        headings=[],
        beats=[live_capture.WalkthroughBeat("Overview", 0.0, 3.0, 0.5, 0.5, 1.2, "hero")],
    )
    lines = live_capture._plan_walkthrough_narration("Example", capture, None)
    assert lines  # falls back to the local script
    assert seen.get("x-nexus-providers") == "fireworks"
