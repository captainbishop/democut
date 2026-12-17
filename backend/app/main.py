from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, Header, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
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
    ElevenLabsVoiceoverRequest,
    ExportJobStatus,
    ExportPreset,
    ExportRequest,
    ProjectEDL,
    ProjectSummary,
    RepoDemoRequest,
    SourceMedia,
    WaveformData,
)
from .services.analyzer import (
    analyze_transcript,
    compute_playback_spans,
    rebuild_silence_cuts,
)
from .services.autozoom import detect_auto_zoom, merge_click_markers
from .services.director_agent import run_director_command
from .services.ffmpeg_utils import (
    compute_waveform_peaks,
    extract_mono_wav,
    normalize_to_cfr,
    resolve_ffmpeg,
    resolve_ffprobe,
)
from .services.renderer import render_project
from .services.repo_demo import create_repo_demo_project
from .services.sample_demo import create_sample_project
from .services.subtitles import export_subtitles
from .services.transcribe import transcribe_audio
from .services.voiceover import (
    ALLOWED_AUDIO_EXTENSIONS,
    ELEVENLABS_DEFAULT_VOICE_ID,
    clone_elevenlabs_voice,
    delete_elevenlabs_voice,
    list_elevenlabs_voices,
    normalize_uploaded_audio,
    place_voiceover_on_project,
    synthesize_elevenlabs_audio,
)

BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data" / "projects"
DATA_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
MAX_VOICEOVER_BYTES = 150 * 1024 * 1024

app = FastAPI(
    title="DemoCut API",
    version="0.1.0",
    description="Local-first screen-recording studio: transcript editing, CV auto-zoom, and deterministic MP4 export.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/media", StaticFiles(directory=str(DATA_DIR)), name="media")


def _project_dir(project_id: str) -> Path:
    path = DATA_DIR / project_id
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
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
    }


@app.post("/api/projects/upload", response_model=ProjectEDL)
async def upload_project(file: UploadFile = File(...)) -> ProjectEDL:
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
        with raw_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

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
        return edl
    except HTTPException:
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
    project_id: str, request: AnalyzeRequest | None = None
) -> ProjectEDL:
    proj_dir = _project_dir(project_id)
    edl = _load_edl(proj_dir)
    options = request or AnalyzeRequest()

    try:
        words = list(edl.words)
        wav_path = proj_dir / "audio.wav"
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
        zoom_keyframes = detect_auto_zoom(proj_dir / "normalized.mp4")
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
        edl.errorMessage = str(exc)
        try:
            _save_edl(proj_dir, edl)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Analysis failed: {exc}") from exc


class ReanalyzeSilencesRequest(BaseModel):
    silenceThreshold: float = Field(ge=0.25, le=2.0, default=0.6)


@app.post("/api/projects/{project_id}/reanalyze-silences", response_model=ProjectEDL)
def reanalyze_silences(
    project_id: str, request: ReanalyzeSilencesRequest | None = None
) -> ProjectEDL:
    proj_dir = _project_dir(project_id)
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


@app.post("/api/projects/{project_id}/command", response_model=CommandResponse)
def run_command(project_id: str, request: CommandRequest) -> CommandResponse:
    proj_dir = _project_dir(project_id)
    edl = _load_edl(proj_dir)
    result = run_director_command(
        edl,
        request.instruction,
        use_fireworks=request.useFireworks,
    )
    actions = [
        CommandAction(tool=action.tool, summary=action.summary)
        for action in result.actions
    ]
    if actions:
        _save_edl(proj_dir, result.edl)
    message = (
        "; ".join(action.summary for action in actions)
        if actions
        else "No recognized commands in instruction; project unchanged."
    )
    return CommandResponse(
        edl=result.edl,
        actions=actions,
        engine=result.engine,
        message=message,
        model=result.model,
        latencyMs=result.latency_ms,
    )


@app.get("/api/projects", response_model=list[ProjectSummary])
def list_projects() -> list[ProjectSummary]:
    summaries: list[ProjectSummary] = []
    for entry in DATA_DIR.iterdir():
        if not entry.is_dir():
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
def delete_project(project_id: str) -> dict:
    proj_dir = _project_dir(project_id)
    resolved = proj_dir.resolve()
    if resolved.parent != DATA_DIR.resolve():
        raise HTTPException(status_code=400, detail="Invalid project id")
    try:
        shutil.rmtree(proj_dir)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to delete project: {exc}"
        ) from exc
    return {"deleted": project_id}


@app.get("/api/projects/{project_id}/edl", response_model=ProjectEDL)
def get_edl(project_id: str) -> ProjectEDL:
    return _load_edl(_project_dir(project_id))


@app.put("/api/projects/{project_id}/edl", response_model=ProjectEDL)
def update_edl(project_id: str, edl: ProjectEDL) -> ProjectEDL:
    proj_dir = _project_dir(project_id)
    if edl.projectId != project_id:
        raise HTTPException(status_code=400, detail="projectId in payload does not match URL")
    _save_edl(proj_dir, edl)
    return edl


@app.get("/api/projects/{project_id}/subtitles")
def get_subtitles(
    project_id: str, format: Literal["srt", "vtt"] = "srt"
) -> Response:
    proj_dir = _project_dir(project_id)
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
def create_sample() -> ProjectEDL:
    try:
        return create_sample_project(DATA_DIR)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to create sample project: {exc}"
        ) from exc


@app.post("/api/projects/from-repo", response_model=ProjectEDL)
def create_from_repo(request: RepoDemoRequest) -> ProjectEDL:
    try:
        return create_repo_demo_project(
            DATA_DIR,
            request.repoUrl,
            request.title,
            request.backdrop,
            mode=request.mode,
            use_fireworks=request.useFireworks,
            use_elevenlabs=request.useElevenLabs,
            elevenlabs_voice_id=request.elevenlabsVoiceId,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to generate repo demo: {exc}"
        ) from exc


@app.get("/api/voiceover/voices")
def get_voiceover_voices(
    x_elevenlabs_api_key: str | None = Header(default=None, alias="X-ElevenLabs-Api-Key"),
) -> dict:
    voices, configured = list_elevenlabs_voices(api_key=x_elevenlabs_api_key)
    return {
        "configured": configured,
        "defaultVoiceId": ELEVENLABS_DEFAULT_VOICE_ID,
        "voices": voices,
    }


@app.post("/api/voiceover/voices/clone")
async def clone_voiceover_voice(
    file: UploadFile = File(...),
    name: str = Form(...),
    description: str = Form(""),
    removeBackgroundNoise: bool = Form(True),
    x_elevenlabs_api_key: str | None = Header(default=None, alias="X-ElevenLabs-Api-Key"),
) -> dict:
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
        with tmp_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        if tmp_path.stat().st_size > MAX_VOICEOVER_BYTES:
            raise HTTPException(
                status_code=400,
                detail="Voice sample exceeds the 150MB upload limit",
            )
        voice = clone_elevenlabs_voice(
            name=name,
            sample_audio=tmp_path,
            description=description,
            remove_background_noise=removeBackgroundNoise,
            api_key=api_key,
        )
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
) -> dict:
    try:
        delete_elevenlabs_voice(voice_id=voice_id, api_key=x_elevenlabs_api_key)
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
) -> ProjectEDL:
    proj_dir = _project_dir(project_id)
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
        with raw_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        if raw_path.stat().st_size > MAX_VOICEOVER_BYTES:
            raise HTTPException(
                status_code=400,
                detail="Voiceover recording exceeds the 150MB upload limit",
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
    x_elevenlabs_api_key: str | None = Header(default=None, alias="X-ElevenLabs-Api-Key"),
) -> ProjectEDL:
    proj_dir = _project_dir(project_id)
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

    vo_wav = proj_dir / "voiceover.wav"
    try:
        synthesize_elevenlabs_audio(
            request.script,
            vo_wav,
            voice_id=request.voiceId,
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
    except Exception as exc:
        _update_export_job(
            job_id,
            status="failed",
            message=str(exc),
            error=str(exc),
        )


@app.post("/api/projects/{project_id}/export", response_model=ExportJobStatus)
def start_export(
    project_id: str, request: ExportRequest | None = None
) -> ExportJobStatus:
    proj_dir = _project_dir(project_id)
    edl = _load_edl(proj_dir)
    options = request or ExportRequest()
    preset = options.preset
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
def get_export_status(job_id: str) -> ExportJobStatus:
    with _EXPORT_LOCK:
        job = EXPORT_JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Export job '{job_id}' not found")
    return job
