"""Plain-language API errors.

Every error response carries three fields the UI can show as-is:

* ``detail`` - one short sentence saying what went wrong
* ``hint``   - what the user can do about it
* ``code``   - a stable machine-readable label

Server-side failures (5xx) never expose exception text, file paths or stack
details to the browser; the raw cause is logged instead.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("democut.errors")


@dataclass(frozen=True)
class FriendlyError:
    code: str
    detail: str
    hint: str

    def as_dict(self) -> dict[str, str]:
        return {"detail": self.detail, "hint": self.hint, "code": self.code}


_TECHNICAL_RE = re.compile(
    r"Traceback|Errno|returned non-zero|Command '\[|stderr|exit status|"
    r"[A-Za-z]:\\|/(?:tmp|usr|home|sessions|app|data)/|\bNone\b|\{.*\}|"
    r"object has no attribute|KeyError|TypeError|IndexError|ffmpeg|ffprobe|"
    r"httpx|HTTPStatusError|playwright|Timeout \d+ms",
    re.I,
)

_HINT_TRY_AGAIN = "Try again in a moment. If it keeps happening, refresh the page."


def _route(path: str) -> str:
    """Collapse a request path into a coarse route family."""
    p = path.rstrip("/")
    if p.startswith("/api/auth"):
        return "auth"
    if p.endswith("/upload"):
        return "upload"
    if p.endswith("/analyze") or p.endswith("/reanalyze-silences"):
        return "analyze"
    if p.endswith("/from-repo"):
        return "repo"
    if p.endswith("/sample"):
        return "sample"
    if p.endswith("/backdrop-image"):
        return "backdrop"
    if "/voiceover" in p:
        return "voiceover"
    if p.endswith("/export") or p.startswith("/api/exports"):
        return "export"
    if p.endswith("/command"):
        return "command"
    if p.startswith("/api/projects"):
        return "project"
    return "other"


# Messages for failures that happen on our side, keyed by route family.
_SERVER_ERRORS: dict[str, tuple[str, str]] = {
    "upload": (
        "We couldn't process that recording.",
        "Check that the file plays in a normal video player, then upload it again.",
    ),
    "analyze": (
        "We couldn't finish analyzing this recording.",
        "Try again. If the recording has no sound, captions and cuts will be empty, which is fine.",
    ),
    "repo": (
        "We couldn't build a demo from that link.",
        "Make sure the repo is public or the site opens in a normal browser, then try again. "
        "Slides mode works even when the live site can't be recorded.",
    ),
    "sample": ("The sample demo couldn't be loaded.", _HINT_TRY_AGAIN),
    "backdrop": (
        "We couldn't use that image as a backdrop.",
        "Try a PNG, JPG or WebP image under 8MB.",
    ),
    "voiceover": (
        "The voiceover couldn't be placed.",
        "Try recording again. If you used ElevenLabs, check that your key is still active.",
    ),
    "export": (
        "The export didn't finish.",
        "Try a smaller preset like 720p. If it fails again, refresh the page and export once more.",
    ),
    "command": (
        "That edit command couldn't be applied.",
        "Try simpler wording, like \"remove all pauses\" or \"zoom in at 0:12\".",
    ),
    "project": ("Something went wrong with this project.", _HINT_TRY_AGAIN),
    "auth": ("We couldn't sign you in right now.", _HINT_TRY_AGAIN),
    "other": ("Something went wrong on our side.", _HINT_TRY_AGAIN),
}

# (route or None for any, pattern on the raw detail) -> (code, replacement detail or None, hint)
_CLIENT_RULES: list[tuple[str | None, re.Pattern[str], str, str | None, str]] = [
    ("auth", re.compile(r"already exists", re.I), "email_taken", None,
     "Sign in with that email instead, or use a different one."),
    ("auth", re.compile(r"invalid email or password", re.I), "bad_credentials", None,
     "Check your email and password and try again."),
    ("auth", re.compile(r"valid email", re.I), "bad_email", None,
     "Use a full email address like name@company.com."),
    ("auth", re.compile(r"password must", re.I), "weak_password", None,
     "Pick a password with at least 8 characters."),
    (None, re.compile(r"workspace limit|limit reached", re.I), "project_limit", None,
     "Delete an older project from Recent Projects on the home screen, then try again."),
    (None, re.compile(r"upload limit|too large|exceeds", re.I), "file_too_large", None,
     "Trim the recording or export it at a lower resolution, then upload again."),
    (None, re.compile(r"hosted", re.I), "local_path_blocked", None,
     "Paste a public GitHub repo (owner/repo) or a live https:// link instead of a folder path."),
    (None, re.compile(r"blocked|non-public|internal hostname", re.I), "url_blocked",
     "That address is blocked because it isn't public.",
     "Use a public https:// address. Local, private and internal addresses can't be recorded."),
    (None, re.compile(r"could not resolve|no ip addresses", re.I), "url_unreachable", None,
     "Check the address for typos and make sure the site is online."),
    (None, re.compile(r"must start with http|missing a hostname", re.I), "bad_url", None,
     "Paste the full address, starting with https://."),
    ("repo", re.compile(r"does not exist|not a directory", re.I), "repo_not_found",
     "That repository or folder does not exist.",
     "Check the spelling. For GitHub use owner/repo or the full github.com link."),
    ("repo", re.compile(r"timed out cloning", re.I), "repo_timeout",
     "That repository took too long to download.",
     "Try a smaller repo, or paste the project's live site link instead."),
    ("repo", re.compile(r"failed to clone|failed to run git clone|git is required", re.I), "repo_clone_failed",
     "We couldn't download that repository.",
     "Make sure the repo is public and the owner/repo name is spelled correctly."),
    ("repo", re.compile(r"source is empty", re.I), "repo_missing", None,
     "Paste a GitHub repo (owner/repo) or a live https:// link."),
    (None, re.compile(r"elevenlabs|api key|\bkey\b", re.I), "elevenlabs_key", None,
     "Add your ElevenLabs API key in Voiceover > ElevenLabs, or use Record Voice instead."),
    (None, re.compile(r"unsupported|file type|extension", re.I), "unsupported_file", None,
     "Videos: MP4, MOV, WebM or MKV. Audio: WAV, MP3, M4A, OGG or WebM. Images: PNG, JPG or WebP."),
    (None, re.compile(r"no audio|audio is empty|recording contains no", re.I), "empty_audio", None,
     "Check your microphone is selected and not muted, then record again."),
    (None, re.compile(r"script is empty", re.I), "empty_script", None,
     "Type or paste the words you want spoken, then generate again."),
    (None, re.compile(r"voice name", re.I), "voice_name", None,
     "Give the voice a short name (up to 80 characters)."),
    (None, re.compile(r"does not match url", re.I), "project_mismatch", None,
     "Refresh the page to reload the project, then try again."),
]

_STATUS_DEFAULTS: dict[int, tuple[str, str, str | None]] = {
    401: ("sign_in_required", "Sign in or create a free account, then try again.",
          "Please sign in to continue."),
    403: ("no_access", "Open one of your own projects, or sign in with the account that created it.",
          None),
    404: ("not_found", "It may have been deleted. Go back to the home screen and open another project.",
          None),
    409: ("conflict", "Refresh the page and try again.", None),
    413: ("file_too_large", "Trim the recording or export it at a lower resolution, then upload again.",
          None),
    429: ("too_many_requests", "Wait a minute, then try again.", None),
}


def _first_sentence(text: str, limit: int = 180) -> str:
    clean = re.sub(r"\s+", " ", text or "").strip()
    if len(clean) <= limit:
        return clean
    cut = clean[:limit].rsplit(" ", 1)[0].rstrip(",;:")
    return f"{cut}."


def describe_error(status: int, detail: Any, path: str) -> FriendlyError:
    """Translate an HTTP status + raw detail into a user-facing message and fix."""
    route = _route(path)
    raw = detail if isinstance(detail, str) else ""

    if status >= 500:
        message, hint = _SERVER_ERRORS.get(route, _SERVER_ERRORS["other"])
        return FriendlyError(code="server_error", detail=message, hint=hint)

    for rule_route, pattern, code, replacement, hint in _CLIENT_RULES:
        if rule_route is not None and rule_route != route:
            continue
        if raw and pattern.search(raw):
            text = replacement or raw
            if _TECHNICAL_RE.search(text):
                text = _SERVER_ERRORS.get(route, _SERVER_ERRORS["other"])[0]
            return FriendlyError(code=code, detail=_first_sentence(text), hint=hint)

    code, hint, fallback = _STATUS_DEFAULTS.get(
        status, ("invalid_request", "Check the details and try again.", None)
    )
    if status == 404 and route == "export":
        fallback = "That export is no longer available."
        hint = "Start a new export from the Export button."
    text = raw
    if not text or _TECHNICAL_RE.search(text):
        text = fallback or _SERVER_ERRORS.get(route, _SERVER_ERRORS["other"])[0]
    if status == 404 and route == "project" and "not found" in text.lower():
        text = "We couldn't find that project."
    return FriendlyError(code=code, detail=_first_sentence(text), hint=hint)


def describe_validation_error(errors: list[dict[str, Any]]) -> FriendlyError:
    """Summarise a request validation failure without leaking schema internals."""
    fields: list[str] = []
    for err in errors:
        loc = [str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path")]
        if loc:
            name = re.sub(r"(?<!^)([A-Z])", r" \1", loc[-1]).lower()
            if name not in fields:
                fields.append(name)
    if fields:
        listed = ", ".join(fields[:3])
        detail = f"Some details aren't valid: {listed}."
    else:
        detail = "Some details in that request aren't valid."
    return FriendlyError(
        code="invalid_input",
        detail=detail,
        hint="Check those fields and try again. Refreshing the page can also help if the app was updated.",
    )


def friendly_job_error(raw: str, route: str = "export") -> str:
    """User-facing text for a background job failure (raw cause is logged)."""
    logger.warning("Background %s job failed: %s", route, raw)
    message, hint = _SERVER_ERRORS.get(route, _SERVER_ERRORS["other"])
    return f"{message}\n{hint}"
