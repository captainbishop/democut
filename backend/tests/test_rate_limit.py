from __future__ import annotations

import io
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.main import DATA_DIR, app
from app.services.auth import AuthStore
from app.services.rate_limit import rate_limiter


@pytest.fixture(autouse=True)
def reset_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rate_limiter.reset()
    store = AuthStore(tmp_path / "limits_auth.db")
    monkeypatch.setattr(main_module, "auth_store", store)
    monkeypatch.delenv("DEMOCUT_DISABLE_RATE_LIMIT", raising=False)
    monkeypatch.delenv("DEMOCUT_REQUIRE_AUTH", raising=False)
    yield
    rate_limiter.reset()


def test_auth_login_rate_limit_returns_429_with_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMOCUT_RATE_LIMIT_AUTH", "3")
    client = TestClient(app)

    for _ in range(3):
        r = client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "bad-password"},
        )
        assert r.status_code == 401

    blocked = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "bad-password"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_command_rate_limit_isolated_per_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMOCUT_RATE_LIMIT_COMMAND", "2")
    client = TestClient(app)
    proj = client.post("/api/projects/sample").json()
    pid = proj["projectId"]
    try:
        for _ in range(2):
            r = client.post(
                f"/api/projects/{pid}/command",
                json={"instruction": "set backdrop to emerald", "useFireworks": False},
            )
            assert r.status_code == 200

        blocked = client.post(
            f"/api/projects/{pid}/command",
            json={"instruction": "set backdrop to ember", "useFireworks": False},
        )
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
    finally:
        shutil.rmtree(DATA_DIR / pid, ignore_errors=True)


def test_upload_exceeding_max_size_returns_413_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMOCUT_MAX_UPLOAD_MB", "1")
    client = TestClient(app)
    before = {p.name for p in DATA_DIR.iterdir() if p.is_dir()}

    oversized = io.BytesIO(b"\x00" * (1024 * 1024 + 4096))
    resp = client.post(
        "/api/projects/upload",
        files={"file": ("huge.mp4", oversized, "video/mp4")},
    )
    assert resp.status_code == 413
    assert "upload limit" in resp.json()["detail"].lower()

    after = {p.name for p in DATA_DIR.iterdir() if p.is_dir()}
    assert after == before


def test_per_user_project_quota_enforced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMOCUT_MAX_PROJECTS_PER_USER", "1")
    client = TestClient(app)
    assert client.post(
        "/api/auth/register",
        json={"email": "quota@example.com", "password": "password123", "name": "Quota"},
    ).status_code == 200

    first = client.post("/api/projects/sample")
    assert first.status_code == 200, first.text
    pid = first.json()["projectId"]
    try:
        second = client.post("/api/projects/sample")
        assert second.status_code == 400
        assert "limit reached" in second.json()["detail"].lower()
    finally:
        shutil.rmtree(DATA_DIR / pid, ignore_errors=True)
