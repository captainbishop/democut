from __future__ import annotations

from fastapi.testclient import TestClient

from app.errors import describe_error, describe_validation_error
from app.main import app


def test_server_errors_never_expose_raw_exception_text() -> None:
    friendly = describe_error(
        500,
        "Failed to generate repo demo: [Errno 2] No such file: '/tmp/x/normalized.mp4'",
        "/api/projects/from-repo",
    )
    assert friendly.code == "server_error"
    assert "Errno" not in friendly.detail
    assert "/tmp" not in friendly.detail
    assert "public" in friendly.hint.lower()


def test_client_error_keeps_readable_detail_and_adds_fix() -> None:
    friendly = describe_error(
        400,
        "Workspace limit reached (25 saved projects). Delete an older project before creating a new one.",
        "/api/projects/upload",
    )
    assert friendly.code == "project_limit"
    assert "limit reached" in friendly.detail.lower()
    assert "Recent Projects" in friendly.hint


def test_technical_client_detail_is_replaced() -> None:
    friendly = describe_error(
        400,
        "Failed to clone repository 'https://github.com/a/b': fatal: Command '['git', 'clone']' returned non-zero",
        "/api/projects/from-repo",
    )
    assert friendly.code == "repo_clone_failed"
    assert "git" not in friendly.detail.lower()
    assert "public" in friendly.hint.lower()


def test_auth_errors_get_specific_fixes() -> None:
    taken = describe_error(400, "An account with this email already exists", "/api/auth/register")
    assert taken.code == "email_taken"
    assert "sign in" in taken.hint.lower()

    wrong = describe_error(401, "Invalid email or password", "/api/auth/login")
    assert wrong.code == "bad_credentials"

    signed_out = describe_error(401, "Authentication required", "/api/projects")
    assert signed_out.code == "sign_in_required"
    assert "create a free account" in signed_out.hint.lower()


def test_validation_error_names_fields_in_plain_words() -> None:
    friendly = describe_validation_error(
        [{"loc": ("body", "repoUrl"), "msg": "Field required", "type": "missing"}]
    )
    assert friendly.code == "invalid_input"
    assert "repo url" in friendly.detail.lower()
    assert "body" not in friendly.detail.lower()


def test_api_responses_carry_detail_hint_and_code() -> None:
    client = TestClient(app)

    missing = client.get("/api/projects/doesnotexist0/edl")
    assert missing.status_code == 404
    body = missing.json()
    assert set(body) >= {"detail", "hint", "code"}
    assert body["code"] == "not_found"

    invalid = client.post("/api/projects/from-repo", json={})
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "invalid_input"
    assert isinstance(invalid.json()["detail"], str)
