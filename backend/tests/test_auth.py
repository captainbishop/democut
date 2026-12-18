from __future__ import annotations

import shutil
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.main import DATA_DIR, app
from app.services import voiceover
from app.services.auth import AuthStore


class _FakeResponse:
    def __init__(self, status_code: int, json_data=None, content: bytes = b"") -> None:
        self.status_code = status_code
        self._json_data = json_data
        self.content = content

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._json_data


def _write_sample_wav(target: Path, seconds: float = 1.6) -> Path:
    rate = 16000
    t = np.arange(int(rate * seconds), dtype=np.float32) / rate
    samples = (0.4 * np.sin(2.0 * np.pi * 240.0 * t)).astype(np.float32)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(target), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm.tobytes())
    return target


@pytest.fixture
def isolated_auth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AuthStore:
    store = AuthStore(tmp_path / "auth_test.db")
    monkeypatch.setattr(main_module, "auth_store", store)
    monkeypatch.delenv("DEMOCUT_REQUIRE_AUTH", raising=False)
    return store


def test_register_login_me_preferences_and_logout(isolated_auth: AuthStore) -> None:
    client = TestClient(app)

    me_before = client.get("/api/auth/me").json()
    assert me_before["user"] is None

    reg = client.post(
        "/api/auth/register",
        json={
            "email": "alice@example.com",
            "password": "password123",
            "name": "Alice",
        },
    )
    assert reg.status_code == 200, reg.text
    user = reg.json()["user"]
    assert user["email"] == "alice@example.com"
    assert user["name"] == "Alice"
    assert user["defaultVoiceId"] is None

    # Duplicate email rejected cleanly.
    dup = client.post(
        "/api/auth/register",
        json={"email": "ALICE@example.com", "password": "password123"},
    )
    assert dup.status_code == 400

    # Session cookie authenticates /api/auth/me.
    me = client.get("/api/auth/me").json()
    assert me["user"]["id"] == user["id"]

    # Save default voice preference.
    pref = client.put(
        "/api/auth/preferences",
        json={"defaultVoiceId": "21m00Tcm4TlvDq8ikWAM"},
    )
    assert pref.status_code == 200, pref.text
    assert pref.json()["user"]["defaultVoiceId"] == "21m00Tcm4TlvDq8ikWAM"

    # Logout clears session.
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").json()["user"] is None

    # Wrong password rejected, right password restores session + preferences.
    bad = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "wrong-password"},
    )
    assert bad.status_code == 401

    ok = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "password123"},
    )
    assert ok.status_code == 200
    assert ok.json()["user"]["defaultVoiceId"] == "21m00Tcm4TlvDq8ikWAM"


def test_projects_and_media_are_isolated_per_owner(isolated_auth: AuthStore) -> None:
    alice = TestClient(app)
    bob = TestClient(app)
    guest = TestClient(app)

    assert alice.post(
        "/api/auth/register",
        json={"email": "alice@example.com", "password": "password123", "name": "Alice"},
    ).status_code == 200
    assert bob.post(
        "/api/auth/register",
        json={"email": "bob@example.com", "password": "password123", "name": "Bob"},
    ).status_code == 200

    proj = alice.post("/api/projects/sample")
    assert proj.status_code == 200, proj.text
    pid = proj.json()["projectId"]
    try:
        # Alice sees her project.
        alice_list = [p["projectId"] for p in alice.get("/api/projects").json()]
        assert pid in alice_list

        # Bob and guest do NOT see Alice's project in listings.
        assert pid not in [p["projectId"] for p in bob.get("/api/projects").json()]
        assert pid not in [p["projectId"] for p in guest.get("/api/projects").json()]

        # Bob and guest cannot open, edit, delete, or fetch media for Alice's project.
        assert bob.get(f"/api/projects/{pid}/edl").status_code == 403
        assert guest.get(f"/api/projects/{pid}/edl").status_code == 403
        assert bob.delete(f"/api/projects/{pid}").status_code == 403
        assert bob.get(f"/media/{pid}/normalized.mp4").status_code == 403
        assert guest.get(f"/media/{pid}/normalized.mp4").status_code == 403

        # Alice can fetch her own EDL and media.
        assert alice.get(f"/api/projects/{pid}/edl").status_code == 200
        assert alice.get(f"/media/{pid}/normalized.mp4").status_code == 200

        # Deleting removes ownership cleanly.
        assert alice.delete(f"/api/projects/{pid}").status_code == 200
        assert isolated_auth.get_project_owner(pid) is None
    finally:
        shutil.rmtree(DATA_DIR / pid, ignore_errors=True)


def test_cloned_voices_are_strictly_owned_and_isolated(
    tmp_path: Path, isolated_auth: AuthStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ELEVENLABS_API_KEY", "shared-server-key")

    alice = TestClient(app)
    bob = TestClient(app)
    guest = TestClient(app)

    assert alice.post(
        "/api/auth/register",
        json={"email": "alice@example.com", "password": "password123", "name": "Alice"},
    ).status_code == 200
    assert bob.post(
        "/api/auth/register",
        json={"email": "bob@example.com", "password": "password123", "name": "Bob"},
    ).status_code == 200

    sample = _write_sample_wav(tmp_path / "alice.wav")

    def _fake_post(url, headers=None, data=None, files=None, json=None, timeout=None):
        if url.endswith("/voices/add"):
            return _FakeResponse(200, json_data={"voice_id": "v_alice_clone"})
        return _FakeResponse(200, content=b"")

    def _fake_get(url, headers=None, timeout=None):
        return _FakeResponse(
            200,
            json_data={
                "voices": [
                    {"voice_id": "v_premade", "name": "Rachel", "category": "premade"},
                    {"voice_id": "v_alice_clone", "name": "Alice Voice", "category": "cloned"},
                ]
            },
        )

    def _fake_delete(url, headers=None, timeout=None):
        return _FakeResponse(200, json_data={"status": "ok"})

    monkeypatch.setattr(voiceover.httpx, "post", _fake_post)
    monkeypatch.setattr(voiceover.httpx, "get", _fake_get)
    monkeypatch.setattr(voiceover.httpx, "delete", _fake_delete)

    # Alice clones her voice -> becomes owned by Alice & saved as her defaultVoiceId.
    with sample.open("rb") as fh:
        res = alice.post(
            "/api/voiceover/voices/clone",
            data={"name": "Alice Voice"},
            files={"file": ("alice.wav", fh, "audio/wav")},
        )
    assert res.status_code == 200, res.text
    assert res.json()["voice"]["id"] == "v_alice_clone"

    # Alice sees her cloned voice & it is saved as her defaultVoiceId.
    alice_voices = alice.get("/api/voiceover/voices").json()
    assert alice_voices["defaultVoiceId"] == "v_alice_clone"
    assert [v["id"] for v in alice_voices["voices"]] == ["v_alice_clone", "v_premade"]

    # Bob and guest only see premade voices — NOT Alice's cloned voice.
    bob_voices = bob.get("/api/voiceover/voices").json()
    assert [v["id"] for v in bob_voices["voices"]] == ["v_premade"]
    guest_voices = guest.get("/api/voiceover/voices").json()
    assert [v["id"] for v in guest_voices["voices"]] == ["v_premade"]

    # Bob cannot delete Alice's voice or set it as his default.
    assert bob.delete("/api/voiceover/voices/v_alice_clone").status_code == 403
    assert (
        bob.put("/api/auth/preferences", json={"defaultVoiceId": "v_alice_clone"}).status_code
        == 403
    )

    # Alice can delete her own cloned voice, which clears her defaultVoiceId.
    assert alice.delete("/api/voiceover/voices/v_alice_clone").status_code == 200
    assert alice.get("/api/auth/me").json()["user"]["defaultVoiceId"] is None


def test_require_auth_mode_blocks_guests(
    isolated_auth: AuthStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMOCUT_REQUIRE_AUTH", "true")
    guest = TestClient(app)

    assert guest.get("/api/health").json()["authRequired"] is True
    assert guest.get("/api/projects").status_code == 401
    assert guest.get("/api/voiceover/voices").status_code == 401


def test_hosted_mode_disables_local_repo_paths_and_serves_spa(
    tmp_path: Path, isolated_auth: AuthStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMOCUT_REQUIRE_AUTH", "true")
    monkeypatch.delenv("DEMOCUT_ALLOW_LOCAL_REPOS", raising=False)

    # Set up a fake built frontend dist directory.
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><div id='root'>DemoCut</div>", encoding="utf-8")
    (dist / "favicon.svg").write_text("<svg></svg>", encoding="utf-8")
    monkeypatch.setattr(main_module, "FRONTEND_DIST", dist.resolve())

    client = TestClient(app)
    assert client.post(
        "/api/auth/register",
        json={"email": "host@example.com", "password": "password123", "name": "Host"},
    ).status_code == 200

    # Local filesystem paths are blocked in hosted mode.
    blocked = client.post(
        "/api/projects/from-repo",
        json={"repoUrl": str(tmp_path), "mode": "technical"},
    )
    assert blocked.status_code == 400
    assert "hosted" in blocked.json()["detail"].lower()

    # SPA serving works on root and client routes, while unknown /api paths return 404 JSON.
    root = client.get("/")
    assert root.status_code == 200
    assert "DemoCut" in root.text

    icon = client.get("/favicon.svg")
    assert icon.status_code == 200
    assert "<svg>" in icon.text

    missing_api = client.get("/api/does-not-exist")
    assert missing_api.status_code == 404
