from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

SESSION_COOKIE_NAME = "democut_session"
SESSION_TTL_SEC = 30 * 24 * 3600  # 30 days
PBKDF2_ITERATIONS = 200_000
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthUser(BaseModel):
    id: str
    email: str
    name: str
    defaultVoiceId: Optional[str] = None
    createdAt: float


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(default="", max_length=80)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class UserPreferencesRequest(BaseModel):
    defaultVoiceId: Optional[str] = Field(default=None, max_length=128)


class AuthStore:
    """Thread-safe SQLite store for users, sessions, project ownership, and cloned voices."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    default_voice_id TEXT,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS project_owners (
                    project_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS user_cloned_voices (
                    voice_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
                CREATE INDEX IF NOT EXISTS idx_project_owners_user ON project_owners(user_id);
                CREATE INDEX IF NOT EXISTS idx_cloned_voices_user ON user_cloned_voices(user_id);
                """
            )

    @staticmethod
    def _normalize_email(email: str) -> str:
        clean = (email or "").strip().lower()
        if not clean or not _EMAIL_RE.match(clean):
            raise ValueError("Please enter a valid email address")
        return clean

    @staticmethod
    def _hash_password(password: str) -> str:
        if len(password or "") < 8:
            raise ValueError("Password must be at least 8 characters")
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
        )
        return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"

    @staticmethod
    def _verify_password(password: str, stored: str) -> bool:
        try:
            scheme, iters_s, salt_hex, digest_hex = stored.split("$", 3)
            if scheme != "pbkdf2_sha256":
                return False
            iters = int(iters_s)
            salt = bytes.fromhex(salt_hex)
            expected = bytes.fromhex(digest_hex)
        except Exception:
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256", (password or "").encode("utf-8"), salt, iters
        )
        return hmac.compare_digest(actual, expected)

    @staticmethod
    def _hash_token(token: str) -> str:
        secret = (os.environ.get("DEMOCUT_AUTH_SECRET") or "").encode("utf-8")
        if secret:
            return hmac.new(secret, token.encode("utf-8"), hashlib.sha256).hexdigest()
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> AuthUser:
        return AuthUser(
            id=str(row["id"]),
            email=str(row["email"]),
            name=str(row["name"]),
            defaultVoiceId=row["default_voice_id"],
            createdAt=float(row["created_at"]),
        )

    # ---- Users & sessions ----

    def register(self, email: str, password: str, name: str = "") -> tuple[AuthUser, str]:
        norm_email = self._normalize_email(email)
        pw_hash = self._hash_password(password)
        display_name = (name or "").strip() or norm_email.split("@", 1)[0]
        user_id = f"usr_{uuid.uuid4().hex[:12]}"
        now = time.time()

        with self._lock, self._connect() as conn:
            try:
                conn.execute(
                    "INSERT INTO users (id, email, name, password_hash, default_voice_id, created_at) "
                    "VALUES (?, ?, ?, ?, NULL, ?)",
                    (user_id, norm_email, display_name, pw_hash, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("An account with this email already exists") from exc
            token = self._create_session_locked(conn, user_id, now)

        return (
            AuthUser(
                id=user_id,
                email=norm_email,
                name=display_name,
                defaultVoiceId=None,
                createdAt=now,
            ),
            token,
        )

    def login(self, email: str, password: str) -> tuple[AuthUser, str]:
        norm_email = self._normalize_email(email)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE email = ?", (norm_email,)
            ).fetchone()
            if row is None or not self._verify_password(password, str(row["password_hash"])):
                raise ValueError("Invalid email or password")
            user = self._row_to_user(row)
            token = self._create_session_locked(conn, user.id, time.time())
        return user, token

    def _create_session_locked(
        self, conn: sqlite3.Connection, user_id: str, now: float
    ) -> str:
        token = secrets.token_urlsafe(32)
        token_hash = self._hash_token(token)
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash, user_id, now, now + SESSION_TTL_SEC),
        )
        return token

    def get_user_by_session(self, token: str | None) -> Optional[AuthUser]:
        if not token:
            return None
        token_hash = self._hash_token(token)
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.* FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ? AND s.expires_at > ?
                """,
                (token_hash, now),
            ).fetchone()
            if row is None:
                return None
            return self._row_to_user(row)

    def logout(self, token: str | None) -> None:
        if not token:
            return
        token_hash = self._hash_token(token)
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def update_preferences(
        self, user_id: str, default_voice_id: str | None
    ) -> AuthUser:
        clean_voice = (default_voice_id or "").strip() or None
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE users SET default_voice_id = ? WHERE id = ?",
                (clean_voice, user_id),
            )
            row = conn.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise ValueError("User not found")
            return self._row_to_user(row)

    # ---- Project ownership ----

    def assign_project_owner(self, project_id: str, user_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO project_owners (project_id, user_id, created_at) "
                "VALUES (?, ?, ?)",
                (project_id, user_id, time.time()),
            )

    def get_project_owner(self, project_id: str) -> Optional[str]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT user_id FROM project_owners WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            return str(row["user_id"]) if row else None

    def list_user_project_ids(self, user_id: str) -> set[str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT project_id FROM project_owners WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            return {str(r["project_id"]) for r in rows}

    def list_all_owned_project_ids(self) -> set[str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT project_id FROM project_owners").fetchall()
            return {str(r["project_id"]) for r in rows}

    def delete_project_owner(self, project_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM project_owners WHERE project_id = ?",
                (project_id,),
            )

    def can_access_project(
        self, project_id: str, user: Optional[AuthUser]
    ) -> bool:
        """Signed-in users see their own projects; unowned (guest/local) projects
        remain accessible to local/guest callers without exposing owned projects."""
        owner = self.get_project_owner(project_id)
        if owner is None:
            return True
        return user is not None and user.id == owner

    # ---- Cloned voice ownership ----

    def record_cloned_voice(
        self,
        voice_id: str,
        user_id: str,
        name: str,
        description: str = "",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO user_cloned_voices "
                "(voice_id, user_id, name, description, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (voice_id, user_id, name, description, time.time()),
            )

    def get_cloned_voice_owner(self, voice_id: str) -> Optional[str]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT user_id FROM user_cloned_voices WHERE voice_id = ?",
                (voice_id,),
            ).fetchone()
            return str(row["user_id"]) if row else None

    def get_cloned_voice_name(self, voice_id: str) -> Optional[str]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT name FROM user_cloned_voices WHERE voice_id = ?",
                (voice_id,),
            ).fetchone()
            return str(row["name"]) if row and row["name"] else None

    def list_user_cloned_voice_ids(self, user_id: str) -> set[str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT voice_id FROM user_cloned_voices WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            return {str(r["voice_id"]) for r in rows}

    def list_all_owned_cloned_voice_ids(self) -> set[str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT voice_id FROM user_cloned_voices").fetchall()
            return {str(r["voice_id"]) for r in rows}

    def delete_cloned_voice(self, voice_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM user_cloned_voices WHERE voice_id = ?",
                (voice_id,),
            )
            conn.execute(
                "UPDATE users SET default_voice_id = NULL WHERE default_voice_id = ?",
                (voice_id,),
            )


def is_multiuser_required() -> bool:
    """When DEMOCUT_REQUIRE_AUTH=1/true, guests cannot access shared resources."""
    return (os.environ.get("DEMOCUT_REQUIRE_AUTH") or "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def cookie_secure_flag() -> bool:
    return (os.environ.get("DEMOCUT_COOKIE_SECURE") or "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
