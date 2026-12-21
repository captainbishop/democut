from __future__ import annotations

import json
import os
import shutil
import logging
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


def _load_dotenv() -> None:
    """Populate os.environ from .env files (repo root, then backend/) without
    overriding variables that are already set. Zero-dependency."""
    app_dir = Path(__file__).resolve().parent
    for candidate in (app_dir.parents[1] / ".env", app_dir.parent / ".env"):
        if not candidate.is_file():
            continue
        try:
            lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


_load_dotenv()

from .models import (  # noqa: E402  (imports must follow .env loading)
    ClickMarker,
    CommandAction,
    CommandRequest,
    CommandResponse,
    CommandUnapplied,
    ElevenLabsVoiceoverRequest,
    ExportJobStatus,
    ExportPreset,
    ExportRequest,
    ProjectEDL,
    ProjectSummary,
    RepoDemoJob,
    RepoDemoRequest,
    SourceMedia,
    WaveformData,
)
from .services.analyzer import (
    analyze_transcript,
    compute_playback_spans,
    rebuild_silence_cuts,
)
from .services.auth import (
    AuthStore,
    AuthUser,
    LoginRequest,
    RegisterRequest,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SEC,
    UserPreferencesRequest,
    cookie_secure_flag,
    is_multiuser_required,
)
from .services.autozoom import detect_auto_zoom, merge_click_markers
from .services.caption_styles import CAPTION_FONT_FILES, FONT_DIR
from .services.director_agent import UnappliedPart, command_message, run_director_command
from .services.ffmpeg_utils import (
    compute_waveform_peaks,
    extract_mono_wav,
    normalize_to_cfr,
    project_media_paths,
    resolve_ffmpeg,
    resolve_ffprobe,
)
from .errors import (
    FriendlyError,
    describe_error,
    describe_validation_error,
    friendly_job_error,
    logger as error_logger,
)
from .services.narration_rewrite import (
    NarrationRewriteError,
    NarrationVoice,
    rewrite_project_narration,
)
from .services.rate_limit import enforce_rate_limit, rate_limiter
from .services.renderer import ExportNotPossible, plan_export, render_project
from .services.repo_demo import create_repo_demo_project
from .services.sample_demo import create_sample_project, create_sample_walkthrough
from .services.sound_design import sound_ids, sound_path
from .services.sound_mix import (
    MUSIC_UPLOAD_EXTENSIONS,
    MUSIC_UPLOAD_MAX_BYTES,
    store_uploaded_music,
)
from .services.subtitles import export_subtitles
from .services.transcribe import transcribe_audio
from .services.voiceover import (
    ALLOWED_AUDIO_EXTENSIONS,
    CURATED_ELEVENLABS_VOICES,
    ELEVENLABS_DEFAULT_VOICE_ID,
    clone_elevenlabs_voice,
    delete_elevenlabs_voice,
    list_elevenlabs_voices,
    normalize_uploaded_audio,
    place_voiceover_on_project,
    synthesize_elevenlabs_audio,
)

BASE_DIR = Path(__file__).resolve().parents[1]
DATA_ROOT = Path(
    (os.environ.get("DEMOCUT_DATA_DIR") or "").strip() or (BASE_DIR / "data")
).resolve()
DATA_DIR = DATA_ROOT / "projects"
DATA_DIR.mkdir(parents=True, exist_ok=True)
AUTH_DB_PATH = DATA_ROOT / "democut.db"
auth_store = AuthStore(AUTH_DB_PATH)
FRONTEND_DIST = Path(
    (os.environ.get("DEMOCUT_FRONTEND_DIST") or "").strip()
    or (BASE_DIR.parent / "frontend" / "dist")
).resolve()

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
MAX_VOICEOVER_BYTES = 150 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 1024 * 1024


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def _max_upload_bytes() -> int:
    return _env_int("DEMOCUT_MAX_UPLOAD_MB", 250, minimum=1) * 1024 * 1024


def _max_projects_per_user() -> int:
    return _env_int("DEMOCUT_MAX_PROJECTS_PER_USER", 25, minimum=1)


def _stream_upload_with_limit(
    upload: UploadFile, target: Path, max_bytes: int, label: str = "Upload"
) -> int:
    written = 0
    with target.open("wb") as buffer:
        while True:
            chunk = upload.file.read(UPLOAD_CHUNK_BYTES)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                limit_mb = max(1, max_bytes // (1024 * 1024))
                raise HTTPException(
                    status_code=413,
                    detail=f"{label} exceeds the {limit_mb}MB upload limit",
                )
            buffer.write(chunk)
    return written


def _enforce_project_quota(user: AuthUser | None) -> None:
    if user is None:
        return
    limit = _max_projects_per_user()
    existing = auth_store.list_user_project_ids(user.id)
    if len(existing) >= limit:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Workspace limit reached ({limit} saved projects). "
                "Delete an older project before creating a new one."
            ),
        )

app = FastAPI(
    title="DemoCut API",
    version="0.1.0",
    description="Local-first screen-recording studio: transcript editing, CV auto-zoom, and deterministic MP4 export.",
)

_extra_origins = [
    origin.strip()
    for origin in (os.environ.get("DEMOCUT_CORS_ORIGINS") or "").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        *_extra_origins,
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(StarletteHTTPException)
async def _friendly_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if exc.status_code >= 500:
        error_logger.error("%s %s failed: %s", request.method, request.url.path, exc.detail)
    friendly = describe_error(exc.status_code, exc.detail, request.url.path)
    return JSONResponse(
        status_code=exc.status_code,
        content=friendly.as_dict(),
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def _friendly_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    friendly = describe_validation_error(list(exc.errors()))
    return JSONResponse(status_code=422, content=friendly.as_dict())


@app.exception_handler(Exception)
async def _friendly_unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    error_logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    friendly = describe_error(500, None, request.url.path)
    return JSONResponse(status_code=500, content=friendly.as_dict())


@app.middleware("http")
async def _guard_owned_media(request: Request, call_next):
    path = request.url.path
    if path.startswith("/media/"):
        parts = path.split("/")
        if len(parts) >= 3 and parts[2]:
            project_id = parts[2]
            user = _get_optional_user(request)
            if is_multiuser_required() and user is None:
                return JSONResponse(
                    status_code=401,
                    content=describe_error(401, "Please sign in to see this video.", path).as_dict(),
                )
            if not auth_store.can_access_project(project_id, user):
                return JSONResponse(
                    status_code=403,
                    content=describe_error(403, "This video belongs to another account.", path).as_dict(),
                )
    return await call_next(request)


app.mount("/media", StaticFiles(directory=str(DATA_DIR)), name="media")


def _get_optional_user(request: Request) -> AuthUser | None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    return auth_store.get_user_by_session(token)


def _require_user_if_hosted(
    user: AuthUser | None = Depends(_get_optional_user),
) -> AuthUser | None:
    if is_multiuser_required() and user is None:
        raise HTTPException(
            status_code=401,
            detail="Please sign in to access DemoCut.",
        )
    return user


def _require_authenticated_user(
    user: AuthUser | None = Depends(_get_optional_user),
) -> AuthUser:
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SEC,
        httponly=True,
        samesite="lax",
        secure=cookie_secure_flag(),
        path="/",
    )


def _project_dir(project_id: str, user: AuthUser | None = None) -> Path:
    path = DATA_DIR / project_id
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    if not auth_store.can_access_project(project_id, user):
        raise HTTPException(status_code=403, detail="You do not have access to this project")
    return path


def _save_edl(project_dir: Path, edl: ProjectEDL) -> None:
    (project_dir / "edl.json").write_text(edl.model_dump_json(indent=2), encoding="utf-8")


def _load_edl(project_dir: Path) -> ProjectEDL:
    edl_path = project_dir / "edl.json"
    if not edl_path.exists():
        raise HTTPException(status_code=404, detail="Project EDL not found")
    return ProjectEDL.model_validate_json(edl_path.read_text(encoding="utf-8"))


@app.get("/api/health")
def health() -> dict:
    ffmpeg_path = None
    ffmpeg_error = None
    try:
        ffmpeg_path = resolve_ffmpeg()
    except Exception as exc:
        ffmpeg_error = str(exc)

    return {
        "status": "ok" if ffmpeg_path else "degraded",
        "ffmpeg": ffmpeg_path,
        "ffprobe": resolve_ffprobe(),
        "ffmpegError": ffmpeg_error,
        "fireworksConfigured": bool((os.environ.get("FIREWORKS_API_KEY") or "").strip()),
        "elevenlabsConfigured": bool((os.environ.get("ELEVENLABS_API_KEY") or "").strip()),
        "nexusModel": os.environ.get("FIREWORKS_DIRECTOR_MODEL", "auto"),
        "authRequired": is_multiuser_required(),
    }


# The file names the route may serve, taken from the font table and never
# from the request, so a crafted path cannot reach another file.
_FONT_FILES = {name: FONT_DIR / name for name in CAPTION_FONT_FILES}
_FONT_MEDIA_TYPES = {".otf": "font/otf", ".ttf": "font/ttf"}
_FONT_CACHE_CONTROL = "public, max-age=2592000"


@app.get("/api/fonts/{file}")
def get_caption_font(file: str) -> FileResponse:
    """Serve a caption font so the preview draws with the file the export uses."""
    path = _FONT_FILES.get(file)
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Font not found")
    return FileResponse(
        path,
        media_type=_FONT_MEDIA_TYPES[path.suffix],
        headers={"Cache-Control": _FONT_CACHE_CONTROL},
    )


# Checked against the list of built-in sounds, so the name in the request
# never becomes a path.
_SOUND_IDS = frozenset(sound_ids())
_SOUND_CACHE_CONTROL = "public, max-age=2592000"


@app.get("/api/sounds/{name}")
def get_sound(name: str) -> FileResponse:
    """Serve a built-in music bed or effect, the same samples the export mixes."""
    sound_id, dot, ext = name.rpartition(".")
    if not dot or ext != "wav" or sound_id not in _SOUND_IDS:
        raise HTTPException(status_code=404, detail="Sound not found")
    return FileResponse(
        sound_path(sound_id),
        media_type="audio/wav",
        headers={"Cache-Control": _SOUND_CACHE_CONTROL},
    )


@app.post("/api/auth/register")
def auth_register(
    request: RegisterRequest, http_request: Request, response: Response
) -> dict:
    enforce_rate_limit(
        http_request,
        "auth",
        limit=_env_int("DEMOCUT_RATE_LIMIT_AUTH", 15),
        window_sec=60.0,
        detail="Too many authentication attempts. Please wait a minute and try again.",
    )
    try:
        user, token = auth_store.register(
            email=request.email,
            password=request.password,
            name=request.name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _set_session_cookie(response, token)
    return {"user": user}


@app.post("/api/auth/login")
def auth_login(
    request: LoginRequest, http_request: Request, response: Response
) -> dict:
    enforce_rate_limit(
        http_request,
        "auth",
        limit=_env_int("DEMOCUT_RATE_LIMIT_AUTH", 15),
        window_sec=60.0,
        detail="Too many login attempts. Please wait a minute and try again.",
    )
    try:
        user, token = auth_store.login(email=request.email, password=request.password)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    _set_session_cookie(response, token)
    return {"user": user}


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> dict:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    auth_store.logout(token)
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(user: AuthUser | None = Depends(_get_optional_user)) -> dict:
    return {
        "user": user,
        "authRequired": is_multiuser_required(),
    }


@app.put("/api/auth/preferences")
def auth_update_preferences(
    request: UserPreferencesRequest,
    user: AuthUser = Depends(_require_authenticated_user),
) -> dict:
    voice_id = (request.defaultVoiceId or "").strip() or None
    if voice_id:
        owner = auth_store.get_cloned_voice_owner(voice_id)
        if owner is not None and owner != user.id:
            raise HTTPException(
                status_code=403, detail="You do not own this cloned voice"
            )
    updated = auth_store.update_preferences(user.id, voice_id)
    return {"user": updated}


BACKDROP_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
BACKDROP_IMAGE_MAX_BYTES = 8 * 1024 * 1024
BACKDROP_IMAGE_MAX_SIDE = 2560


@app.post("/api/projects/{project_id}/backdrop-image", response_model=ProjectEDL)
async def upload_backdrop_image(
    project_id: str,
    http_request: Request,
    file: UploadFile = File(...),
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    enforce_rate_limit(
        http_request,
        "backdrop",
        limit=_env_int("DEMOCUT_RATE_LIMIT_BACKDROP", 20),
        window_sec=60.0,
        user=user,
    )
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in BACKDROP_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported image type '{ext or 'unknown'}'. Use PNG, JPG or WebP.",
        )

    staging = proj_dir / f"backdrop-upload{ext}"
    try:
        _stream_upload_with_limit(file, staging, BACKDROP_IMAGE_MAX_BYTES, label="Backdrop image")
        from PIL import Image, ImageOps, UnidentifiedImageError

        try:
            with Image.open(staging) as probe:
                probe.verify()
            with Image.open(staging) as opened:
                image = ImageOps.exif_transpose(opened).convert("RGB")
        except (UnidentifiedImageError, OSError) as exc:
            raise HTTPException(
                status_code=400,
                detail="Unsupported image file. Use PNG, JPG or WebP.",
            ) from exc
        image.thumbnail((BACKDROP_IMAGE_MAX_SIDE, BACKDROP_IMAGE_MAX_SIDE))

        name = f"backdrop-{uuid.uuid4().hex[:8]}.jpg"
        image.save(proj_dir / name, format="JPEG", quality=90)
        for old in proj_dir.glob("backdrop-*.jpg"):
            if old.name != name:
                old.unlink(missing_ok=True)

        edl.style.backdrop = "custom-image"
        edl.style.backdropImage = name
        _save_edl(proj_dir, edl)
        return edl
    finally:
        staging.unlink(missing_ok=True)


@app.delete("/api/projects/{project_id}/backdrop-image", response_model=ProjectEDL)
def delete_backdrop_image(
    project_id: str,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)
    for old in proj_dir.glob("backdrop-*.jpg"):
        old.unlink(missing_ok=True)
    edl.style.backdropImage = None
    if edl.style.backdrop == "custom-image":
        edl.style.backdrop = "custom-color"
    _save_edl(proj_dir, edl)
    return edl


_MUSIC_UPLOAD_HELP = "Use a WAV, MP3, M4A or OGG file."


@app.post("/api/projects/{project_id}/music", response_model=ProjectEDL)
async def upload_music(
    project_id: str,
    http_request: Request,
    file: UploadFile = File(...),
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    enforce_rate_limit(
        http_request,
        "music",
        limit=_env_int("DEMOCUT_RATE_LIMIT_MUSIC", 10),
        window_sec=60.0,
        user=user,
    )
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in MUSIC_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported audio type '{ext or 'unknown'}'. {_MUSIC_UPLOAD_HELP}",
        )

    staging = proj_dir / f"music-upload{ext}"
    name = f"music-{uuid.uuid4().hex[:8]}.m4a"
    try:
        _stream_upload_with_limit(file, staging, MUSIC_UPLOAD_MAX_BYTES, label="Music file")
        try:
            store_uploaded_music(resolve_ffmpeg(), staging, proj_dir / name)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported audio file. {_MUSIC_UPLOAD_HELP}",
            ) from exc
        for old in proj_dir.glob("music-*.m4a"):
            if old.name != name:
                old.unlink(missing_ok=True)

        edl.sound.music.track = "upload"
        edl.sound.music.file = name
        _save_edl(proj_dir, edl)
        return edl
    finally:
        staging.unlink(missing_ok=True)


@app.delete("/api/projects/{project_id}/music", response_model=ProjectEDL)
def delete_music(
    project_id: str,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)
    for old in proj_dir.glob("music-*.m4a"):
        old.unlink(missing_ok=True)
    edl.sound.music.file = None
    if edl.sound.music.track == "upload":
        edl.sound.music.track = "none"
    _save_edl(proj_dir, edl)
    return edl


@app.post("/api/projects/upload", response_model=ProjectEDL)
async def upload_project(
    file: UploadFile = File(...),
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    _enforce_project_quota(user)
    filename = file.filename or "recording.mp4"
    ext = Path(filename).suffix.lower() or ".mp4"
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext}'. Supported: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    project_id = uuid.uuid4().hex[:12]
    proj_dir = DATA_DIR / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)

    raw_path = proj_dir / f"raw{ext}"
    normalized_path = proj_dir / "normalized.mp4"
    wav_path = proj_dir / "audio.wav"

    try:
        _stream_upload_with_limit(
            file, raw_path, _max_upload_bytes(), label="Recording"
        )

        probe = normalize_to_cfr(raw_path, normalized_path, target_fps=30)
        peaks: list[float] = []
        if probe.has_audio and extract_mono_wav(normalized_path, wav_path):
            peaks = compute_waveform_peaks(wav_path, samples_per_second=20)

        edl = ProjectEDL(
            projectId=project_id,
            source=SourceMedia(
                filename=filename,
                width=probe.width,
                height=probe.height,
                fps=probe.fps,
                duration=probe.duration,
                hasAudio=probe.has_audio,
                mediaUrl=f"/media/{project_id}/normalized.mp4",
            ),
            waveform=WaveformData(samplesPerSecond=20, peaks=peaks),
            status="ingested",
        )
        _save_edl(proj_dir, edl)
        if user is not None:
            auth_store.assign_project_owner(project_id, user.id)
        return edl
    except HTTPException:
        shutil.rmtree(proj_dir, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(proj_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Failed to ingest recording: {exc}") from exc


class AnalyzeRequest(BaseModel):
    modelSize: str = "base.en"
    silenceThreshold: float = Field(ge=0.0, default=0.6)
    useFireworks: bool = False
    skipTranscription: bool = False
    clickMarkers: list[ClickMarker] = Field(default_factory=list)


@app.post("/api/projects/{project_id}/analyze", response_model=ProjectEDL)
def analyze_project(
    project_id: str,
    request: AnalyzeRequest | None = None,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)
    options = request or AnalyzeRequest()

    try:
        words = list(edl.words)
        video_path, wav_path = project_media_paths(proj_dir, edl.source.mediaUrl)
        if not options.skipTranscription and wav_path.exists():
            words = transcribe_audio(
                wav_path,
                model_size=options.modelSize,
                use_fireworks=options.useFireworks,
            )

        analyzed_words, cuts = analyze_transcript(
            words,
            edl.source.duration,
            silence_threshold=options.silenceThreshold,
        )
        zoom_keyframes = detect_auto_zoom(video_path)
        if options.clickMarkers:
            zoom_keyframes = merge_click_markers(
                zoom_keyframes, options.clickMarkers, edl.source.duration
            )

        edl.words = analyzed_words
        edl.cuts = cuts
        edl.zoomKeyframes = zoom_keyframes
        edl.status = "ready"
        edl.errorMessage = None
        _save_edl(proj_dir, edl)
        return edl
    except Exception as exc:
        edl.status = "error"
        edl.errorMessage = friendly_job_error(str(exc), "analyze")
        try:
            _save_edl(proj_dir, edl)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Analysis failed: {exc}") from exc


class ReanalyzeSilencesRequest(BaseModel):
    silenceThreshold: float = Field(ge=0.25, le=2.0, default=0.6)


@app.post("/api/projects/{project_id}/reanalyze-silences", response_model=ProjectEDL)
def reanalyze_silences(
    project_id: str,
    request: ReanalyzeSilencesRequest | None = None,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)
    options = request or ReanalyzeSilencesRequest()
    try:
        edl.style.silenceThreshold = options.silenceThreshold
        edl.words, edl.cuts = rebuild_silence_cuts(
            edl.words,
            edl.source.duration,
            edl.cuts,
            silence_threshold=options.silenceThreshold,
        )
        _save_edl(proj_dir, edl)
        return edl
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Silence reanalysis failed: {exc}"
        ) from exc


_NARRATION_VOICE_FILE = "narration_voice.json"


def _remember_narration_voice(
    proj_dir: Path, use_elevenlabs: bool, voice_id: str | None
) -> None:
    """Note which voice narrated a generated demo, so a later rewrite matches it."""
    try:
        (proj_dir / _NARRATION_VOICE_FILE).write_text(
            json.dumps({"elevenlabs": bool(use_elevenlabs), "voiceId": voice_id or ""}),
            encoding="utf-8",
        )
    except OSError:
        logger.warning("Could not note the narration voice for %s", proj_dir.name)


def _generated_voice(proj_dir: Path) -> dict[str, Any] | None:
    try:
        noted = json.loads((proj_dir / _NARRATION_VOICE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return noted if isinstance(noted, dict) else None


def _narration_voice(user: AuthUser | None, proj_dir: Path | None = None) -> NarrationVoice:
    """The voice a rewritten narration is spoken in.

    A generated demo is re-voiced in the voice it was narrated with, so a
    changed line does not stand out from the rest. Otherwise it is the user's
    default ElevenLabs voice (or the server's, from ``ELEVENLABS_VOICE_ID``)
    when a key is set and the voice is not someone else's clone, and failing
    that the local voice generated demos use.
    """
    api_key = (os.environ.get("ELEVENLABS_API_KEY") or "").strip()
    noted = _generated_voice(proj_dir) if proj_dir is not None else None
    if noted is not None and not noted.get("elevenlabs"):
        return NarrationVoice()
    voice_id = (
        (str(noted.get("voiceId") or "") if noted is not None else "")
        or (user.defaultVoiceId if user is not None else None)
        or (os.environ.get("ELEVENLABS_VOICE_ID") or "")
    ).strip()
    if not api_key or not voice_id:
        return NarrationVoice()
    owner = auth_store.get_cloned_voice_owner(voice_id)
    if owner is not None and (user is None or owner != user.id):
        return NarrationVoice()
    name = auth_store.get_cloned_voice_name(voice_id) or next(
        (voice["name"] for voice in CURATED_ELEVENLABS_VOICES if voice["id"] == voice_id),
        "your ElevenLabs voice",
    )
    return NarrationVoice(name=name, elevenlabs_voice_id=voice_id, api_key=api_key)


@app.post("/api/projects/{project_id}/command", response_model=CommandResponse)
def run_command(
    project_id: str,
    request: CommandRequest,
    http_request: Request,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> CommandResponse:
    enforce_rate_limit(
        http_request,
        "ai_command",
        limit=_env_int("DEMOCUT_RATE_LIMIT_COMMAND", 30),
        window_sec=60.0,
        user=user,
        detail="Director command rate limit reached. Please wait a moment and try again.",
    )
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)
    result = run_director_command(
        edl,
        request.instruction,
        use_fireworks=request.useFireworks,
    )
    new_edl = result.edl
    done = list(result.actions)
    unapplied = list(result.unapplied)

    # A narration rewrite comes back checked but not carried out, because it
    # voices new audio and writes project files.
    rewrites = [action for action in done if action.pending]
    if rewrites:
        enforce_rate_limit(
            http_request,
            "ai_voice",
            limit=_env_int("DEMOCUT_RATE_LIMIT_VOICE", 12),
            window_sec=60.0,
            user=user,
            detail=(
                "You've re-voiced narration a lot in the last minute, so nothing was "
                "changed. Wait a minute and try again."
            ),
        )
        voice = _narration_voice(user, proj_dir)
        for action in rewrites:
            try:
                outcome = rewrite_project_narration(
                    proj_dir, new_edl, action.args["lines"], voice
                )
            except NarrationRewriteError as exc:
                done.remove(action)
                unapplied.append(
                    UnappliedPart("rewrite the narration", "failed", detail=str(exc))
                )
                continue
            new_edl = outcome.edl
            action.summary = outcome.summary
            action.changed = True
            action.pending = False

    actions = [
        CommandAction(tool=action.tool, summary=action.summary, changed=action.changed)
        for action in done
    ]
    if any(action.changed for action in actions):
        _save_edl(proj_dir, new_edl)
    return CommandResponse(
        edl=new_edl,
        actions=actions,
        engine=result.engine,
        message=command_message(done, tuple(unapplied)),
        model=result.model,
        latencyMs=result.latency_ms,
        unapplied=[
            CommandUnapplied(
                text=part.text,
                reason=part.reason,
                detail=part.detail,
                suggestion=part.suggestion,
            )
            for part in unapplied
        ],
    )


@app.get("/api/projects", response_model=list[ProjectSummary])
def list_projects(
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> list[ProjectSummary]:
    if user is not None:
        allowed_ids = auth_store.list_user_project_ids(user.id)
        owned_ids: set[str] | None = None
    else:
        allowed_ids = None
        owned_ids = auth_store.list_all_owned_project_ids()

    summaries: list[ProjectSummary] = []
    for entry in DATA_DIR.iterdir():
        if not entry.is_dir():
            continue
        if allowed_ids is not None:
            if entry.name not in allowed_ids:
                continue
        elif owned_ids is not None and entry.name in owned_ids:
            continue
        edl_path = entry / "edl.json"
        if not edl_path.is_file():
            continue
        try:
            edl = ProjectEDL.model_validate_json(edl_path.read_text(encoding="utf-8"))
            updated_at = edl_path.stat().st_mtime
            spans = compute_playback_spans(
                edl.source.duration,
                edl.cuts,
                edl.style.silenceMode,
                edl.style.silenceSpeed,
            )
            edited_duration = round(
                sum((span.end - span.start) / span.speed for span in spans), 3
            )
            summaries.append(
                ProjectSummary(
                    projectId=edl.projectId,
                    filename=edl.source.filename,
                    duration=round(edl.source.duration, 3),
                    editedDuration=edited_duration,
                    cutCount=len(edl.cuts),
                    zoomCount=len(edl.zoomKeyframes),
                    status=edl.status,
                    updatedAt=updated_at,
                )
            )
        except Exception:
            # Skip corrupt/unreadable project folders safely.
            continue
    summaries.sort(key=lambda item: item.updatedAt, reverse=True)
    return summaries[:12]


@app.delete("/api/projects/{project_id}")
def delete_project(
    project_id: str,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> dict:
    proj_dir = _project_dir(project_id, user)
    resolved = proj_dir.resolve()
    if resolved.parent != DATA_DIR.resolve():
        raise HTTPException(status_code=400, detail="Invalid project id")
    try:
        shutil.rmtree(proj_dir)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to delete project: {exc}"
        ) from exc
    auth_store.delete_project_owner(project_id)
    return {"deleted": project_id}


@app.get("/api/projects/{project_id}/edl", response_model=ProjectEDL)
def get_edl(
    project_id: str,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    return _load_edl(_project_dir(project_id, user))


@app.put("/api/projects/{project_id}/edl", response_model=ProjectEDL)
def update_edl(
    project_id: str,
    edl: ProjectEDL,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    proj_dir = _project_dir(project_id, user)
    if edl.projectId != project_id:
        raise HTTPException(status_code=400, detail="projectId in payload does not match URL")
    _save_edl(proj_dir, edl)
    return edl


@app.get("/api/projects/{project_id}/subtitles")
def get_subtitles(
    project_id: str,
    format: Literal["srt", "vtt"] = "srt",
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> Response:
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)
    content = export_subtitles(edl, fmt=format)
    media_type = "application/x-subrip" if format == "srt" else "text/vtt"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="democut-subtitles.{format}"'
            )
        },
    )


@app.post("/api/projects/sample", response_model=ProjectEDL)
def create_sample(
    kind: Literal["recording", "film"] = "recording",
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    """Open a sample: a short talking recording to cut, or a finished walkthrough film."""
    _enforce_project_quota(user)
    try:
        edl = None
        if kind == "film":
            try:
                edl = create_sample_walkthrough(DATA_DIR)
            except Exception:
                # The bundled film is missing or unreadable. The recording still makes a sample.
                logger.warning("Sample film could not be opened, using the sample recording", exc_info=True)
        if edl is None:
            edl = create_sample_project(DATA_DIR)
        if user is not None:
            auth_store.assign_project_owner(edl.projectId, user.id)
        return edl
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to create sample project: {exc}"
        ) from exc


logger = logging.getLogger(__name__)
# Without a handler on the root logger, info lines from the app never reach the server log.
logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s: %(message)s")
# One line per outgoing request would bury the lines that say what a generation did.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

REPO_JOBS: dict[str, RepoDemoJob] = {}
_REPO_JOB_OWNERS: dict[str, str | None] = {}
_REPO_JOB_LOCK = threading.Lock()
_REPO_JOB_LIMIT = 200


def _check_repo_demo_allowed(request: RepoDemoRequest, http_request: Request, user: AuthUser | None) -> str | None:
    """Apply the quota, rate limit and voice ownership rules. Returns the voice to narrate with."""
    _enforce_project_quota(user)
    enforce_rate_limit(
        http_request,
        "repo_demo",
        limit=_env_int("DEMOCUT_RATE_LIMIT_REPO_DEMO", 12),
        window_sec=300.0,
        user=user,
        detail="Demo generation rate limit reached. Please wait a few minutes before generating another.",
    )
    voice_id = request.elevenlabsVoiceId
    if not voice_id and user is not None and user.defaultVoiceId:
        voice_id = user.defaultVoiceId
    if voice_id:
        owner = auth_store.get_cloned_voice_owner(voice_id)
        if owner is not None and (user is None or owner != user.id):
            raise HTTPException(
                status_code=403, detail="You do not own this cloned voice"
            )
    return voice_id


def _build_repo_demo(
    request: RepoDemoRequest,
    user: AuthUser | None,
    voice_id: str | None,
    progress: Callable[[str, float, str], None] | None = None,
) -> ProjectEDL:
    edl = create_repo_demo_project(
        DATA_DIR,
        request.repoUrl,
        request.title,
        request.backdrop,
        mode=request.mode,
        use_fireworks=request.useFireworks,
        use_elevenlabs=request.useElevenLabs,
        elevenlabs_voice_id=voice_id,
        live_url=request.liveUrl,
        target_duration_sec=request.targetDurationSec,
        progress=progress,
        format=request.format,
        narration=request.narration,
    )
    if user is not None:
        auth_store.assign_project_owner(edl.projectId, user.id)
    _remember_narration_voice(DATA_DIR / edl.projectId, request.useElevenLabs, voice_id)
    receipt = edl.generation
    logger.info(
        "Demo built: project %s, mode %s, format %s, directed by %s (%s), %.1fs, %d cards (%s), %d cuts on, %d zooms, fallbacks %d",
        edl.projectId,
        request.mode,
        getattr(receipt, "format", None) or "none",
        getattr(receipt, "engine", None) or "none",
        getattr(receipt, "model", None) or "no model",
        edl.source.duration,
        len(edl.cards),
        ", ".join(f"{card.kind} {card.start:.1f}-{card.start + card.duration:.1f}" for card in edl.cards) or "none",
        sum(1 for cut in edl.cuts if cut.enabled),
        len(edl.zoomKeyframes),
        len(getattr(receipt, "fallbacks", None) or []),
    )
    return edl


@app.post("/api/projects/from-repo", response_model=ProjectEDL)
def create_from_repo(
    request: RepoDemoRequest,
    http_request: Request,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    voice_id = _check_repo_demo_allowed(request, http_request, user)
    try:
        return _build_repo_demo(request, user, voice_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to generate repo demo: {exc}"
        ) from exc


def _update_repo_job(job_id: str, **changes: Any) -> None:
    with _REPO_JOB_LOCK:
        job = REPO_JOBS.get(job_id)
        if job is not None:
            REPO_JOBS[job_id] = job.model_copy(update=changes)


def _repo_demo_worker(
    job_id: str,
    request: RepoDemoRequest,
    user: AuthUser | None,
    voice_id: str | None,
) -> None:
    def progress(stage: str, fraction: float, message: str) -> None:
        with _REPO_JOB_LOCK:
            job = REPO_JOBS.get(job_id)
            if job is None:
                return
            # Progress only moves forward, whatever order the stages report in.
            REPO_JOBS[job_id] = job.model_copy(
                update={
                    "status": "running",
                    "stage": stage,
                    "message": message,
                    "progress": max(job.progress, min(0.99, fraction)),
                }
            )

    _update_repo_job(job_id, status="running", stage="starting", message="Starting", progress=0.01)
    try:
        edl = _build_repo_demo(request, user, voice_id, progress)
    except ValueError as exc:
        _update_repo_job(job_id, status="failed", stage="failed", message="Generation failed", error=str(exc))
        return
    except Exception as exc:
        logger.exception("Repo demo job %s failed", job_id)
        _update_repo_job(
            job_id,
            status="failed",
            stage="failed",
            message="Generation failed",
            error=f"Failed to generate repo demo: {exc}",
        )
        return
    _update_repo_job(
        job_id,
        status="completed",
        stage="done",
        message="Opening the studio",
        progress=1.0,
        projectId=edl.projectId,
    )


@app.post("/api/projects/from-repo/start", response_model=RepoDemoJob)
def start_repo_demo(
    request: RepoDemoRequest,
    http_request: Request,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> RepoDemoJob:
    """Start generating a demo in the background and return a job to poll."""
    voice_id = _check_repo_demo_allowed(request, http_request, user)
    job = RepoDemoJob(jobId=uuid.uuid4().hex[:12])
    with _REPO_JOB_LOCK:
        # Finished jobs are only needed until the client has read them once or twice.
        if len(REPO_JOBS) >= _REPO_JOB_LIMIT:
            for old_id in [jid for jid, old in REPO_JOBS.items() if old.status in ("completed", "failed")]:
                REPO_JOBS.pop(old_id, None)
                _REPO_JOB_OWNERS.pop(old_id, None)
        REPO_JOBS[job.jobId] = job
        _REPO_JOB_OWNERS[job.jobId] = user.id if user is not None else None
    threading.Thread(
        target=_repo_demo_worker,
        args=(job.jobId, request, user, voice_id),
        daemon=True,
        name=f"repo-demo-{job.jobId}",
    ).start()
    return job


@app.get("/api/projects/from-repo/jobs/{job_id}", response_model=RepoDemoJob)
def get_repo_demo_job(
    job_id: str,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> RepoDemoJob:
    with _REPO_JOB_LOCK:
        job = REPO_JOBS.get(job_id)
        owner = _REPO_JOB_OWNERS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Demo job '{job_id}' not found")
    if owner is not None and (user is None or user.id != owner):
        raise HTTPException(status_code=403, detail="You do not have access to this demo job")
    return job


@app.get("/api/voiceover/voices")
def get_voiceover_voices(
    x_elevenlabs_api_key: str | None = Header(default=None, alias="X-ElevenLabs-Api-Key"),
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> dict:
    voices, configured = list_elevenlabs_voices(api_key=x_elevenlabs_api_key)
    # Scope cloned voices strictly to their owner when sharing the server key.
    # If the caller supplies their own session key header, they see their own account's voices.
    if not (x_elevenlabs_api_key or "").strip():
        if user is not None:
            owned_by_user = auth_store.list_user_cloned_voice_ids(user.id)
            voices = [
                v
                for v in voices
                if v.get("category") != "cloned" or v.get("id") in owned_by_user
            ]
        else:
            all_owned = auth_store.list_all_owned_cloned_voice_ids()
            voices = [
                v
                for v in voices
                if v.get("category") != "cloned" or v.get("id") not in all_owned
            ]

    default_voice_id = (
        user.defaultVoiceId
        if user is not None and user.defaultVoiceId
        else ELEVENLABS_DEFAULT_VOICE_ID
    )
    return {
        "configured": configured,
        "defaultVoiceId": default_voice_id,
        "voices": voices,
    }


@app.post("/api/voiceover/voices/clone")
async def clone_voiceover_voice(
    http_request: Request,
    file: UploadFile = File(...),
    name: str = Form(...),
    description: str = Form(""),
    removeBackgroundNoise: bool = Form(True),
    x_elevenlabs_api_key: str | None = Header(default=None, alias="X-ElevenLabs-Api-Key"),
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> dict:
    enforce_rate_limit(
        http_request,
        "ai_voice",
        limit=_env_int("DEMOCUT_RATE_LIMIT_VOICE", 12),
        window_sec=60.0,
        user=user,
        detail="Voiceover AI rate limit reached. Please wait a minute and try again.",
    )
    api_key = (x_elevenlabs_api_key or os.environ.get("ELEVENLABS_API_KEY") or "").strip()
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail=(
                "ElevenLabs API key is not configured. Set ELEVENLABS_API_KEY or "
                "send the X-ElevenLabs-Api-Key header."
            ),
        )
    filename = file.filename or "voice_sample.webm"
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported audio format '{ext}'. Supported: "
                f"{', '.join(sorted(ALLOWED_AUDIO_EXTENSIONS))}"
            ),
        )

    tmp_path = DATA_DIR / f".clone_sample_{uuid.uuid4().hex[:10]}{ext}"
    try:
        _stream_upload_with_limit(
            file, tmp_path, MAX_VOICEOVER_BYTES, label="Voice sample"
        )
        voice = clone_elevenlabs_voice(
            name=name,
            sample_audio=tmp_path,
            description=description,
            remove_background_noise=removeBackgroundNoise,
            api_key=api_key,
        )
        if user is not None and not (x_elevenlabs_api_key or "").strip():
            auth_store.record_cloned_voice(
                voice_id=voice["id"],
                user_id=user.id,
                name=voice["name"],
                description=voice.get("description", ""),
            )
            auth_store.update_preferences(user.id, voice["id"])
        return {"voice": voice}
    except HTTPException:
        raise
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to clone ElevenLabs voice: {exc}"
        ) from exc
    finally:
        tmp_path.unlink(missing_ok=True)


@app.delete("/api/voiceover/voices/{voice_id}")
def remove_voiceover_voice(
    voice_id: str,
    x_elevenlabs_api_key: str | None = Header(default=None, alias="X-ElevenLabs-Api-Key"),
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> dict:
    if not (x_elevenlabs_api_key or "").strip():
        owner = auth_store.get_cloned_voice_owner(voice_id)
        if owner is not None and (user is None or owner != user.id):
            raise HTTPException(
                status_code=403, detail="You do not own this cloned voice"
            )
    try:
        delete_elevenlabs_voice(voice_id=voice_id, api_key=x_elevenlabs_api_key)
        auth_store.delete_cloned_voice(voice_id)
        return {"deleted": voice_id}
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to delete ElevenLabs voice: {exc}"
        ) from exc


@app.post("/api/projects/{project_id}/voiceover/record", response_model=ProjectEDL)
async def record_voiceover(
    project_id: str,
    file: UploadFile = File(...),
    mode: Literal["auto", "replace", "at"] = Form("auto"),
    startTime: float = Form(0.0),
    endTime: float | None = Form(None),
    useFireworks: bool = Form(False),
    skipTranscription: bool = Form(False),
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)

    filename = file.filename or "voiceover.webm"
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported audio format '{ext}'. Supported: "
                f"{', '.join(sorted(ALLOWED_AUDIO_EXTENSIONS))}"
            ),
        )

    raw_path = proj_dir / f"voiceover_raw{ext}"
    vo_wav = proj_dir / "voiceover.wav"
    try:
        _stream_upload_with_limit(
            file, raw_path, MAX_VOICEOVER_BYTES, label="Voiceover recording"
        )

        normalize_uploaded_audio(raw_path, vo_wav)
        return place_voiceover_on_project(
            proj_dir,
            edl,
            vo_wav,
            mode=mode,
            start_time=startTime,
            end_time=endTime,
            use_fireworks=useFireworks,
            skip_transcription=skipTranscription,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Voiceover failed: {exc}") from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to place voiceover: {exc}"
        ) from exc
    finally:
        raw_path.unlink(missing_ok=True)


@app.post("/api/projects/{project_id}/voiceover/elevenlabs", response_model=ProjectEDL)
def generate_elevenlabs_voiceover(
    project_id: str,
    request: ElevenLabsVoiceoverRequest,
    http_request: Request,
    x_elevenlabs_api_key: str | None = Header(default=None, alias="X-ElevenLabs-Api-Key"),
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ProjectEDL:
    enforce_rate_limit(
        http_request,
        "ai_voice",
        limit=_env_int("DEMOCUT_RATE_LIMIT_VOICE", 12),
        window_sec=60.0,
        user=user,
        detail="Voiceover AI rate limit reached. Please wait a minute and try again.",
    )
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)

    # Key is accepted from the request header or env only — never written to
    # disk and never echoed in responses or logs.
    api_key = (x_elevenlabs_api_key or os.environ.get("ELEVENLABS_API_KEY") or "").strip()
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail=(
                "ElevenLabs API key is not configured. Set ELEVENLABS_API_KEY or "
                "send the X-ElevenLabs-Api-Key header."
            ),
        )
    if not request.script.strip():
        raise HTTPException(status_code=400, detail="Voiceover script is empty")

    target_voice_id = request.voiceId
    if not target_voice_id and user is not None and user.defaultVoiceId:
        target_voice_id = user.defaultVoiceId
    if target_voice_id and not (x_elevenlabs_api_key or "").strip():
        owner = auth_store.get_cloned_voice_owner(target_voice_id)
        if owner is not None and (user is None or owner != user.id):
            raise HTTPException(
                status_code=403, detail="You do not own this cloned voice"
            )

    vo_wav = proj_dir / "voiceover.wav"
    try:
        synthesize_elevenlabs_audio(
            request.script,
            vo_wav,
            voice_id=target_voice_id,
            model_id=request.modelId,
            api_key=api_key,
        )
        return place_voiceover_on_project(
            proj_dir,
            edl,
            vo_wav,
            mode=request.mode,
            start_time=request.startTime,
            end_time=request.endTime,
            use_fireworks=request.useFireworks,
            skip_transcription=request.skipTranscription,
        )
    except HTTPException:
        raise
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to generate ElevenLabs voiceover: {exc}"
        ) from exc


EXPORT_JOBS: dict[str, ExportJobStatus] = {}
_EXPORT_LOCK = threading.Lock()


def _update_export_job(job_id: str, **updates: object) -> None:
    with _EXPORT_LOCK:
        job = EXPORT_JOBS.get(job_id)
        if job is not None:
            EXPORT_JOBS[job_id] = job.model_copy(update=updates)


# The shared export hint suggests 720p, which is larger than a GIF.
_GIF_FAILURE_TEXT = (
    "The GIF export didn't finish.\n"
    "Try again. If it fails again, shorten the edit or export an MP4 instead."
)


def _export_refusal_text(exc: ExportNotPossible) -> str:
    return f"{exc}\n{exc.hint}" if exc.hint else str(exc)


def _export_worker(
    job_id: str,
    project_id: str,
    proj_dir: Path,
    edl: ProjectEDL,
    output_path: Path,
    preset: ExportPreset,
) -> None:
    def progress_cb(progress: float, message: str) -> None:
        _update_export_job(
            job_id,
            status="rendering",
            progress=max(0.0, min(1.0, float(progress))),
            message=message,
        )

    try:
        _update_export_job(job_id, status="rendering", message="Starting render")
        render_project(
            proj_dir,
            edl,
            output_path,
            progress_cb=progress_cb,
            preset=preset,
        )
        file_size = output_path.stat().st_size if output_path.is_file() else None
        _update_export_job(
            job_id,
            status="completed",
            progress=1.0,
            message="Export complete",
            outputUrl=f"/media/{project_id}/{output_path.name}",
            error=None,
            fileSizeBytes=file_size,
        )
    except ExportNotPossible as exc:
        reason = _export_refusal_text(exc)
        _update_export_job(job_id, status="failed", message=reason, error=reason)
    except Exception as exc:
        friendly = friendly_job_error(str(exc), "export")
        if preset == "preview-gif":
            friendly = _GIF_FAILURE_TEXT
        _update_export_job(
            job_id,
            status="failed",
            message=friendly,
            error=friendly,
        )


@app.post("/api/projects/{project_id}/export", response_model=ExportJobStatus)
def start_export(
    project_id: str,
    request: ExportRequest | None = None,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ExportJobStatus | JSONResponse:
    proj_dir = _project_dir(project_id, user)
    edl = _load_edl(proj_dir)
    options = request or ExportRequest()
    preset = options.preset
    try:
        plan_export(edl, preset)
    except ExportNotPossible as exc:
        return JSONResponse(
            status_code=400,
            content=FriendlyError(
                code="export_not_possible", detail=str(exc), hint=exc.hint
            ).as_dict(),
        )
    job_id = uuid.uuid4().hex[:12]
    job = ExportJobStatus(
        jobId=job_id,
        projectId=project_id,
        status="queued",
        progress=0.0,
        message="Queued",
        preset=preset,
    )
    with _EXPORT_LOCK:
        EXPORT_JOBS[job_id] = job
    ext = ".gif" if preset == "preview-gif" else ".mp4"
    output_path = proj_dir / f"export_{job_id}{ext}"
    thread = threading.Thread(
        target=_export_worker,
        args=(job_id, project_id, proj_dir, edl, output_path, preset),
        daemon=True,
        name=f"export-{job_id}",
    )
    thread.start()
    return job


@app.get("/api/exports/{job_id}", response_model=ExportJobStatus)
def get_export_status(
    job_id: str,
    user: AuthUser | None = Depends(_require_user_if_hosted),
) -> ExportJobStatus:
    with _EXPORT_LOCK:
        job = EXPORT_JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Export job '{job_id}' not found")
    if not auth_store.can_access_project(job.projectId, user):
        raise HTTPException(status_code=403, detail="You do not have access to this export")
    return job


# Serve the compiled React SPA on the same origin when frontend/dist exists
# (used in Docker / Railway production deployments so HttpOnly auth cookies stay same-origin).
if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa(full_path: str) -> Response:
    if (
        full_path == "api"
        or full_path.startswith("api/")
        or full_path == "media"
        or full_path.startswith("media/")
    ):
        raise HTTPException(status_code=404, detail="Not found")

    index_html = FRONTEND_DIST / "index.html"
    if not index_html.is_file():
        raise HTTPException(status_code=404, detail="Frontend build not present")

    if full_path:
        candidate = (FRONTEND_DIST / full_path).resolve()
        if candidate.is_relative_to(FRONTEND_DIST) and candidate.is_file():
            return FileResponse(candidate)

    return FileResponse(index_html)
