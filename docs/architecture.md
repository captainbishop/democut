# DemoCut Technical Architecture

DemoCut combines screen-recording capture, GitHub repo-to-demo generation, transcript-based editing, natural-language AI directing, voiceover recording with ElevenLabs Instant Voice Cloning, and multi-user hosted persistence around a single deterministic Edit Decision List (`edl.json`).

## 1. Ingest, Repo-to-Demo Generation, and Normalization

Files: `backend/app/services/ffmpeg_utils.py`, `backend/app/services/live_capture.py`, `backend/app/services/repo_demo.py`, `backend/app/services/product_demo.py`, `backend/app/services/sample_demo.py`

Uploaded screen recordings (`.mp4`, `.mov`, `.webm`, `.mkv`, `.m4v`) and browser captures frequently contain variable frame rates or odd dimensions that cause A/V drift during seeking and compositing.

- **FFmpeg resolution:** Uses system `ffmpeg` / `ffprobe` on `PATH` and falls back automatically to the static binary bundled by `imageio-ffmpeg`.
- **CFR normalization:** Transcodes uploads to constant 30fps H.264 (`yuv420p`, `+faststart`, even dimensions capped at 1920px wide) with 48kHz stereo AAC audio, extracts a 16kHz mono PCM WAV for speech processing, and computes 20 buckets/sec normalized waveform peaks.
- **Live Walkthrough & GitHub Repo-to-Demo (`POST /api/projects/from-repo`):** Accepts a direct web app URL (`https://…`) or a public GitHub repository (`owner/repo` or URL; local paths are disabled when `DEMOCUT_REQUIRE_AUTH=true`):
  - **Walkthrough mode (`walkthrough_director.py`, `live_capture.py`):** Resolves a live URL (direct input, optional `liveUrl`, GitHub `homepage` API, README link, or read-only static HTML preview inside the repo), validates public IPs to prevent SSRF (blocking loopback, private, and link-local addresses on both top-level and subresource routes), and launches headless Chromium via Playwright. The take is made in three passes. First, off camera, a director picks a treatment for the product (approach, tone, pace, camera framing) and scouts the app: each round it sees the current screen and proposes up to three actions (`click`, `type`, `hover`, `scroll`, `press Escape`), and an action is kept only if it ran and changed something on screen. Second, it writes one script for the whole take against a word budget derived from `targetDurationSec` (20 to 180 seconds). Third, a recorded 1280×720 context replays the scouted actions with an animated cursor and holds each step for the time its line takes to read, producing click-pinned zoom keyframes and chapters. `NexusDirector` makes the three decisions through Fireworks Nexus Auto tool calls; `LocalDirector` makes them from the page itself, and takes over for the rest of a take if a Nexus call fails. `vet_action()` drops any proposal that is destructive, touches an account control, follows a link off the site, uses a private field, or types text that is not in the product brief or on the page. Generated narration is analyzed as scripted, so only silences are flagged and a repeated phrase is never cut as a retake. The project stores a `generation` receipt (engine, served model, latency, style, target length, steps planned and recorded). `POST /api/projects/from-repo/start` runs generation as a background job and `GET /api/projects/from-repo/jobs/{jobId}` reports its stage, message and progress.
  - **Slides mode (`product_demo.py`):** Extracts real README/docs UI screenshots, proof metrics, and capabilities; scripts a 5-beat showcase via Fireworks Nexus Auto with deterministic local fallback; renders Ken Burns views with aligned chapters and auto-zooms.
  - **Code Tour mode (`repo_demo.py`):** Builds a 4-scene source, architecture, and terminal walkthrough.
  - **Narration:** Uses local TTS by default, or ElevenLabs TTS (including any user-cloned voice selected in settings or saved as the user's `defaultVoiceId`) when enabled.

## 2. Speech Transcription and Deterministic Cut Analysis

Files: `backend/app/services/transcribe.py`, `backend/app/services/analyzer.py`

- **Local transcription:** Runs `faster-whisper` (`base.en`, CPU `int8`, `word_timestamps=True`, `vad_filter=True`), thread-safely cached per model size (weights persisted under `HF_HOME`).
- **Optional cloud transcription:** When `useFireworks` is enabled and `FIREWORKS_API_KEY` is present, attempts Fireworks `whisper-v3-turbo` and falls back transparently to local `faster-whisper` on any error or plan restriction.
- **Cut detection (`analyze_transcript()`):** Flags single-word fillers (`um`, `uh`, `uhm`, `erm`, `hmm`, `ah`), isolated discourse bigrams (`you know`, `i mean`), silences longer than `silenceThreshold` while keeping 80ms breath padding around speech, and repeated false-start retakes (repeated 2+ word opening phrases within 2.5s or correction cues like `wait`, `sorry`, `actually`, `let me redo`).
- **Playback span math (`compute_playback_spans()` / `compute_kept_ranges()`):** Merges overlapping enabled cuts, supports both hard-cut (`cut`) and muted fast-forward (`speedup` at `1.5x`–`4.0x`) silence handling, clamps bounds to `[0, duration]`, and drops micro-fragments under 50ms.

## 3. Computer-Vision Auto-Zoom and Click-Marker Priority

Files: `backend/app/services/autozoom.py`, `frontend/src/engine/camera.ts`

- **Frame-difference ROI tracking (`detect_auto_zoom()`):** Samples frames sequentially via OpenCV `grab()` / `retrieve()`, downscales to 320px grayscale, computes `cv2.absdiff`, and ignores static frames (< 0.15% changed) and full-screen switches (> 45% changed). Dilated connected components yield diff-weighted centroids grouped into dwell windows (`>= 1.4s`) and merged across brief pauses (`1.2s`).
- **Click-marker priority (`merge_click_markers()`):** Converts click coordinates captured during browser recording into manual zoom keyframes and drops overlapping automatic detections so explicit focus cues always win.
- **Camera math (`evaluate_camera()`):** Evaluates cubic smoothstep easing (`3u^2 - 2u^3`) across `easeIn`, hold, and `easeOut`, clamping centers to `[0.5 / scale, 1 - 0.5 / scale]` so zoomed crops never leave the frame. Cross-language parity tests (`test_parity.py` + `engine.test.ts`) verify bit-accurate agreement between Python and TypeScript.

## 4. 36-Tool Text-Edit Director & Voiceover Studio

Files: `backend/app/services/director_agent.py`, `backend/app/services/director_tools.py`, `backend/app/services/voiceover.py`

- **36-Tool Natural-Language Director (`POST /api/projects/{id}/command`):** Accepts compound plain-English instructions (cuts, phrase cuts, fast-forward pauses, silence threshold, aspect ratio, backdrops, framing, captions, zooms, chapters, semantic auto-chapters, one-click demo polish, fit-to-duration). Routes through Fireworks Nexus Auto (`model: auto`, open-weight `fireworks` providers) with live served-model and latency telemetry receipts, falling back to a deterministic local parser when offline or disabled.
- **Human Voiceover Placement (`POST /api/projects/{id}/voiceover/record`):** Normalizes uploaded browser recordings (`.webm`/`.wav`/`.mp3`/`.m4a`/`.ogg`) to 16kHz mono PCM WAV with conservative dead-air trimming, supports three placement modes (`auto` splitting on natural pauses onto chapter beats, `replace` full track, or `at` chapter/playhead with 20ms linear crossfades), remuxes 48kHz stereo AAC (`tpad` frame-cloning if audio extends video), recomputes waveform peaks, and rebuilds transcript/cuts.
- **ElevenLabs TTS & Instant Voice Cloning (`GET /api/voiceover/voices`, `POST /api/voiceover/voices/clone`, `DELETE /api/voiceover/voices/{voice_id}`, `POST /api/projects/{id}/voiceover/elevenlabs`):**
  - Lists live voices (with curated fallback when unconfigured) and sorts custom cloned voices (`category: "cloned"`) to the top.
  - Clones a user's voice from a recorded mic sample, uploaded audio clip, or recorded voiceover take via ElevenLabs `POST /v1/voices/add` (normalized to 16kHz mono WAV first), and supports inline deletion of cloned voices.
  - Supports either the server `.env` `ELEVENLABS_API_KEY` or an ephemeral per-request `X-ElevenLabs-Api-Key` header (never persisted to disk or echoed in responses).

## 5. Multi-User Authentication, Ownership Isolation, and Persistence

Files: `backend/app/services/auth.py`, `backend/app/main.py`

DemoCut runs smoothly in both frictionless local mode (`DEMOCUT_REQUIRE_AUTH=false`) and hosted multi-user mode (`DEMOCUT_REQUIRE_AUTH=true`):

- **SQLite metadata store (`<DEMOCUT_DATA_DIR>/democut.db`):** Thread-safe schema with four tables:
  - `users`: `id`, normalized unique `email`, display `name`, PBKDF2-SHA256 password hash (200,000 iterations + 16-byte salt), and persisted `default_voice_id`.
  - `sessions`: HMAC/SHA-256 hashed 32-byte URL-safe tokens with 30-day TTL, delivered via `HttpOnly`, `SameSite=Lax`, optionally `Secure` cookies (`democut_session`).
  - `project_owners`: Maps each `project_id` to its owning `user_id`.
  - `user_cloned_voices`: Maps each ElevenLabs cloned `voice_id` to its owning `user_id`.
- **Strict per-owner isolation:**
  - `GET /api/projects` returns only projects owned by the authenticated user (and hides owned projects from guests).
  - Every project route (`/edl`, `/analyze`, `/command`, `/voiceover/*`, `/export`, `/subtitles`, `DELETE`) and an HTTP middleware guarding `/media/{project_id}/*` verify project ownership (`403` across users, `401` for guests when `DEMOCUT_REQUIRE_AUTH=true`).
  - When sharing a server `ELEVENLABS_API_KEY`, `GET /api/voiceover/voices` returns premade voices plus only the signed-in user's own cloned voices. Creating a clone records ownership and saves it as the user's `defaultVoiceId`; using or deleting another user's cloned voice returns `403`.
- **Hosted safety guards (`rate_limit.py`, `main.py`):**
  - Sliding-window rate limiting on authentication (`15/min`), Director commands (`30/min`), ElevenLabs TTS & cloning (`12/min`), and Repo/Walkthrough generation (`12/5min`), returning `429` with `Retry-After`.
  - Streaming upload size caps (`DEMOCUT_MAX_UPLOAD_MB`, default `250MB`; voiceovers `150MB`) returning `413` with immediate cleanup, plus per-user project quotas (`DEMOCUT_MAX_PROJECTS_PER_USER`, default `25`).
  - When `DEMOCUT_REQUIRE_AUTH=true`, local filesystem paths are rejected on `/api/projects/from-repo` unless explicitly opted in via `DEMOCUT_ALLOW_LOCAL_REPOS=true`.

## 6. Shared EDL, Dark Studio Theme, and 60fps Browser Studio

Files: `frontend/src/`

- **Design system (`frontend/src/index.css`, `frontend/index.html`):** Tailwind CSS v4 `@theme inline` OKLCH design tokens (`#0a0a0a` matte dark canvas, `#171717` elevated cards, crisp hairline borders, solid off-white primary actions, custom dark selects and tooltips, and `Inter` + `JetBrains Mono` typography).
- **Contract & engines:** `frontend/src/types/edl.ts` mirrors `backend/app/models.py`; `camera.ts` and `playback.ts` port `evaluate_camera()` and `compute_playback_spans()` 1:1; `useEdlHistory.ts` provides a 50-step Undo/Redo stack (`Ctrl+Z` / `Ctrl+Shift+Z`) with live drag coalescing.
- **Studio workspaces:**
  - `HomeView.tsx` & `AuthModal.tsx`: Account sign-in/registration, private recent projects shelf, file dropzone, screen recorder launcher, Repo-to-Demo generator, and Settings popover (Fireworks Nexus Auto + ElevenLabs Repo Narration voice selector persisted to user preferences).
  - `PreviewStage.tsx`, `TranscriptEditor.tsx`, `DirectorPanel.tsx`, `CommandBar.tsx`, `TimelineBar.tsx`: 60fps `requestAnimationFrame` virtual-camera preview, Click-to-Zoom coordinate inversion, transcript-as-editor, draggable zoom handles, chapters, and 18-tool Command Bar with live Nexus Auto receipts.
  - `RecordModal.tsx`, `VoiceoverModal.tsx`, `ExportModal.tsx`: Browser `getDisplayMedia` + mic mixer with click-pinning, chapter-synced teleprompter + Instant Voice Cloning studio, and live multi-preset exporter.

## 7. Sub-Pixel Compositor, Subtitles, and Production Deployment

Files: `backend/app/services/renderer.py`, `backend/app/services/subtitles.py`, `Dockerfile`, `railway.toml`, `docker-compose.yml`

- **Deterministic sub-pixel renderer (`renderer.py`):** Pre-renders the backdrop canvas, Gaussian-blurred drop shadow, and 2x-supersampled rounded-corner alpha mask once per export job; evaluates `evaluate_camera()` per kept frame; applies floating-point sub-pixel crops via `cv2.warpAffine`; draws chapter cards and word-highlighted caption pills via Pillow; pipes raw BGR24 frames into FFmpeg.
- **Title cards, pointer and sound (`title_card_render.py`, `pointer.py`, `sound_mix.py`):** Title cards, the recorded pointer with its click effect, the theme and the look are drawn from the same tables the browser preview reads (`frontend/src/engine/*.json`, mirrored in `backend/app/services/`), with parity tests on both sides. The sound mix lays the voice, a music bed that drops under speech, and click, typing and whoosh effects into one track.
- **Audio & formats:** Splices kept audio segments with 15ms `acrossfade` transitions and EBU R128 `loudnorm` (`I=-16:TP=-1.5:LRA=11`) for `studio-1080p` and `social-720p` MP4s; renders 12fps two-pass palette (`palettegen` / `paletteuse`) for `preview-gif`; exports time-remapped `.SRT` and `.VTT` subtitles via `subtitles.py`.
- **Single-container hosted deployment (`Dockerfile`, `railway.toml`, `docker-compose.yml`):**
  - Multi-stage Docker image builds `frontend/dist` in `node:20-slim` and copies it into `python:3.12-slim` with `ffmpeg`, `git`, `espeak-ng`, `fonts-dejavu-core`, OpenCV, and `faster-whisper`.
  - FastAPI serves `/assets/*` and the React SPA fallback on the same origin as `/api/*` and `/media/*`, keeping HttpOnly session cookies strictly same-origin.
  - A single persistent volume mounted at `/data` (`DEMOCUT_DATA_DIR=/data`, `HF_HOME=/data/.cache/huggingface`) preserves `democut.db`, user projects/media, and cached Whisper model weights across redeploys.

## API Overview

| Method & Path | Purpose |
| --- | --- |
| `GET /api/health` | Runtime health (`ffmpeg`, `fireworksConfigured`, `elevenlabsConfigured`, `nexusModel`, `authRequired`) |
| `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout` | Cookie-backed multi-user account creation, sign-in, and sign-out |
| `GET /api/auth/me`, `PUT /api/auth/preferences` | Current user profile and persisted `defaultVoiceId` preference |
| `GET /api/projects`, `POST /api/projects/upload`, `POST /api/projects/sample`, `POST /api/projects/from-repo` | Owner-scoped project listing, upload ingest, sample generation, and Repo-to-Demo creation |
| `GET /api/projects/{id}/edl`, `PUT /api/projects/{id}/edl`, `DELETE /api/projects/{id}` | Read, save, or delete a project |
| `POST /api/projects/{id}/analyze`, `POST /api/projects/{id}/reanalyze-silences` | Transcription, cut analysis, CV auto-zoom, click-marker merge, and live silence threshold updates |
| `POST /api/projects/{id}/command` | 36-tool Text-Edit Director (Fireworks Nexus Auto or local fallback) |
| `POST /api/projects/{id}/backdrop-image`, `DELETE /api/projects/{id}/backdrop-image` | Upload (re-encoded to JPEG, max 2560px) or remove a custom frame backdrop image |
| `GET /api/voiceover/voices`, `POST /api/voiceover/voices/clone`, `DELETE /api/voiceover/voices/{voice_id}` | Owner-scoped ElevenLabs voice listing, Instant Voice Cloning, and clone deletion |
| `POST /api/projects/{id}/voiceover/record`, `POST /api/projects/{id}/voiceover/elevenlabs` | Human mic recording or ElevenLabs TTS placement (`auto`, `replace`, `at`) |
| `POST /api/projects/{id}/export`, `GET /api/exports/{job_id}`, `GET /api/projects/{id}/subtitles` | Async MP4/GIF export jobs, progress polling, and time-remapped `.SRT`/`.VTT` downloads |
