<p align="center">
  <img src="docs/banner.svg" alt="DemoCut turns a repo or live app into a finished demo video, then lets you edit it by text, transcript, timeline and inspector" width="100%">
</p>

<p align="center">
  <a href="https://democut.up.railway.app"><img src="https://img.shields.io/badge/Live%20Demo-democut.up.railway.app-4f46e5?style=flat-square" alt="Live Demo at democut.up.railway.app"></a>
  <a href="https://github.com/captainbishop/democut/actions/workflows/ci.yml"><img src="https://github.com/captainbishop/democut/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="#workspaces"><img src="https://img.shields.io/badge/Studio-React%2018%20%2B%20FastAPI-394149?style=flat-square" alt="React 18 and FastAPI studio"></a>
  <a href="#how-it-works"><img src="https://img.shields.io/badge/Voice-ElevenLabs%20%2B%20Cloning-593d8c?style=flat-square" alt="ElevenLabs TTS and Instant Voice Cloning"></a>
  <a href="#how-it-works"><img src="https://img.shields.io/badge/Auto--Zoom-OpenCV%20Smoothstep-246047?style=flat-square" alt="OpenCV smoothstep auto-zoom"></a>
  <a href="#buildathon-setup-and-ai-disclosure"><img src="https://img.shields.io/badge/Built%20With-Fireworks%20Nexus%20Auto-593d8c?style=flat-square" alt="Built with Fireworks Nexus Auto open-weight routing"></a>
  <a href="#test-and-verify"><img src="https://img.shields.io/badge/Tests-1945%20passing-246047?style=flat-square" alt="1945 passing tests (1560 pytest + 385 Vitest)"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-394149?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <a href="https://democut.up.railway.app"><strong>Live App</strong></a> ·
  <a href="#try-democut">Quick tour</a> ·
  <a href="#workspaces">Workspaces</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#what-you-can-do-today">Capabilities</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#run-locally">Run locally</a> ·
  <a href="#deploy-railway--docker">Deploy</a> ·
  <a href="#test-and-verify">Testing</a> ·
  <a href="#repo-layout">Repo layout</a>
</p>

# DemoCut

**Live hosted app:** [https://democut.up.railway.app](https://democut.up.railway.app)

Recording a short product or engineering demo usually takes far longer than expected. Raw screen captures accumulate long pauses, filler words, botched takes, and small unreadable code panels, while existing tools split the workflow across macOS-only screen recorders and expensive cloud subscription editors.

DemoCut turns a GitHub repo or a live app into a finished demo video, then lets you change anything about it. Paste a link and it opens the product in a real browser, works out what is worth showing, records the take with a pointer, clicks and zooms, and adds a theme in the product's own colors, title cards, music and sound effects. From there you edit in plain English, or by hand in the transcript, timeline and inspector. It runs **hosted multi-user** (private SQLite accounts, project history, and owner-scoped cloned voices) and **100% locally** on Windows, macOS, and Linux. A repo with no live site gets a 5-beat Slides demo built from its screenshots and README, or a 4-scene Code Tour. You can also drop in an existing recording or record your screen and microphone in the browser, edit with plain-English commands in the Command Bar (`Ctrl+K`) or directly through the transcript, timeline, and inspector, clone your own voice to narrate any script, and export 1080p MP4, 720p MP4, looping palette GIF, and time-remapped `.SRT`/`.VTT` subtitles.

Both the 60fps browser preview and the final renderer read one shared `edl.json` state using matching camera smoothstep math (`autozoom.py` and `camera.ts`) and kept-range/fast-forward math (`analyzer.py` and `playback.ts`). [Technical architecture](docs/architecture.md)

## Try DemoCut

Open the live deployment at **[https://democut.up.railway.app](https://democut.up.railway.app)** (create a private workspace account so your projects and cloned voices stay scoped to you) or start DemoCut locally (see [Run locally](#run-locally)), then try these five flows:

1. **Record a Live Walkthrough from any URL or GitHub Repo:** Paste any public web app URL (`https://…`) or GitHub repo (`owner/repo`) into the Generate Demo bar, choose **Walkthrough** (default), **Slides**, or **Code Tour**, and for a walkthrough pick a length from 30 seconds to 3 minutes. Walkthrough mode finds the repo's live homepage (or a static HTML preview) and makes the demo in three passes. A director decides how this product should be shown, scouts the app off camera across its screens, and writes one script sized to the length you picked. Headless Chromium then replays the scouted steps on camera with an animated pointer, typing, clicks and scrolling, and stays on each step for as long as its line takes to read. The director is Fireworks Nexus Auto (`model: auto`) whenever the server has a key, and an on-device director otherwise. A tool gets a hands-on task and a long page gets a guided read. Destructive buttons, account controls, links that leave the site and password fields are never used, and the only text it types comes from the README or the page. Progress is reported stage by stage while it works, narration runs locally or through ElevenLabs / your cloned voice, and the result opens in the studio with click-aligned zoom keyframes, chapters, and a receipt showing who directed the take, the style chosen, and the length aimed for and recorded. (If a repo has no live site, Walkthrough falls back to **Slides** mode.)
2. **Record or Load a Sample:** Click **Load Sample Demo** for a 12-second IDE clip, drop any `.mp4`/`.mov`/`.webm`/`.mkv` recording, or click **Record Screen + Mic** to capture your screen while clicking the live preview to pin exact zoom markers.
3. **Edit with Plain English (`Ctrl+K`):** Run compound commands across 36 studio tools (for example: `"Switch to emerald, fast-forward pauses at 2.5x, zoom 2x, and move captions to top"` or `"Auto-generate chapters, one-click demo polish"`). Inspect the inline action receipt pills showing the live served model and latency on Nexus Auto runs, toggle `Nexus Auto` / `Local` anytime, or edit directly in the transcript, timeline, and inspector with 50-step Undo/Redo (`Ctrl+Z` / `Ctrl+Shift+Z`).
4. **Record or Clone Your Voice (`V`):** Open **Voiceover Studio** to record human narration against a chapter-synced teleprompter (with `Auto-Place`, `Replace Full`, or `At Chapter / Playhead` 20ms crossfade placement), or switch to **ElevenLabs AI** → **Clone My Voice** to clone your voice from a short mic sample, an uploaded clip, or a recorded take. Your cloned voice is saved privately to your account (`★ [Cloned]`), automatically selected for future Studio voiceovers and Repo Demos, and can be deleted inline anytime.
5. **Export & Download Subtitles (`E`):** Choose Studio 1080p MP4, Social 720p MP4, or 12fps palette GIF, watch frame-by-frame progress, preview the finished render inline with exact byte size, and download the video plus time-remapped `.SRT` or `.VTT` subtitles.

## Workspaces

The Landing screen brings together private account sign-in, file upload, browser screen recording, the 1-click sample demo, live URL / GitHub repo generation (`Walkthrough` / `Slides` / `Code Tour`), and the Settings popover (Fireworks Nexus Auto toggle + ElevenLabs narration voice selector), alongside live backend status, `Nexus Auto` / `ElevenLabs` pills, and a Projects button in the header that opens your saved projects in a side panel.

![DemoCut landing screen with the file dropzone, Record Screen, Load Sample Demo, and the demo generator with Type, Length, Style and Voice-over choices](docs/landing.png)

The Studio puts the transcript editor, 60fps virtual-camera preview stage, tabbed inspector (`Theme`, `Sound`, `Captions`, `Cards`, `Look`, `Frame`, `Cursor`, `Camera`, `Pacing`, `Chapters`), and bottom waveform timeline in one workspace. Active words stay synced across the transcript and proportional captions while cut blocks, amber fast-forward spans, and draggable zoom pills update immediately. You can also edit on the timeline itself: click a cut to select it, drag its edges to trim it, hold `Shift` and drag to mark a range and then cut, zoom or play it, and drag chapter markers to retime them. The bottom command bar shows inline receipt pills with the engine, served model, and latency (`Local · 5ms` or `Nexus Auto · <model> · <n>ms`), quick-command presets, and a `Nexus Auto` / `Local` toggle.

![DemoCut Studio on a generated walkthrough: transcript, zoomed preview with the recorded pointer and captions, tabbed inspector, Edit with Text bar, and a timeline with zoom pills and title cards](docs/studio.png)

A generated walkthrough opens with its title cards already in place. Each one is ordinary project state: edit it in the Cards tab, drag it on the timeline, or change it by text.

![A title card filling the DemoCut preview, with the card track under the waveform](docs/cards.png)

Voiceover Studio (`V`) lets you record narration against a chapter-synced teleprompter (`Auto-Place`, `Replace Full`, or `At Chapter / Playhead`) or switch to **ElevenLabs AI** to clone your voice from a short sample, upload an audio file, or promote a recorded take into a private cloned voice (`[CLONED]`) saved to your account.

![DemoCut Voiceover Studio showing ElevenLabs AI voice selector, Instant Voice Cloning panel, sample prompt, and script editor](docs/voiceover.png)

The Export modal lets you choose 1080p MP4, 720p MP4, or 12fps palette GIF with per-aspect-ratio dimensions and edited duration, tracks render progress live, previews the rendered file inline with its byte size, and lets you export another format without re-editing.

![DemoCut export format selector showing 1080p MP4, 720p MP4, and Animated GIF presets](docs/export.png)

## How it works

### Speech transcription and cut analysis

Uploaded files are normalized to constant 30fps H.264 and 16kHz mono PCM WAV so seeking and rendering stay frame accurate. Word-level transcription runs locally on CPU with `faster-whisper` (`base.en`, `int8`, `vad_filter=True`). If `FIREWORKS_API_KEY` is set and Fireworks audio transcription is enabled on the plan, DemoCut posts the WAV to `whisper-v3-turbo` and falls back transparently to local `faster-whisper` on any error or plan restriction.

The deterministic analyzer (`backend/app/services/analyzer.py`) flags single-word fillers (`um`, `uh`, `erm`, `hmm`), isolated discourse fillers (`you know`, `i mean`), silences longer than the configured threshold while keeping 80ms breath padding around speech, and repeated false-start takes (`"click deploy, wait, click build and run"`). [transcribe.py](backend/app/services/transcribe.py) · [analyzer.py](backend/app/services/analyzer.py)

### OpenCV auto-zoom and click-marker priority

`detect_auto_zoom()` samples frames sequentially through OpenCV, downscales to 320px grayscale, computes frame differences, and skips static frames (< 0.15% changed) and full-screen transitions (> 45% changed). Connected components produce diff-weighted centroids grouped into stable dwell windows (`>= 1.4s`), then merged across short pauses.

When a recording comes from the browser recorder, `merge_click_markers()` turns pinned clicks into manual zoom keyframes and drops overlapping automatic detections so explicit focus cues win. `evaluate_camera()` applies cubic smoothstep easing (`3u^2 - 2u^3`) and clamps the viewport to `[0.5 / scale, 1 - 0.5 / scale]` so zoomed crops stay inside the frame. [autozoom.py](backend/app/services/autozoom.py) · [camera.ts](frontend/src/engine/camera.ts)

### Multi-user accounts and cloned voice ownership

For hosted deployments (`DEMOCUT_REQUIRE_AUTH=true`), `backend/app/services/auth.py` maintains a SQLite database (`democut.db`) with PBKDF2-SHA256 password hashes, HttpOnly `SameSite=Lax` session cookies, project ownership mappings, cloned-voice ownership mappings, and per-user `defaultVoiceId` preferences.

- Every project endpoint and `/media/{project_id}/*` stream checks ownership so users only see and edit their own projects and recordings.
- Cloned ElevenLabs voices are bound to the account that created them: `GET /api/voiceover/voices` filters server-key clones strictly to their owner, saves newly cloned voices as the owner's default voice, and rejects cross-user synthesis or deletion with `403`.
- Leaving `DEMOCUT_REQUIRE_AUTH=false` locally keeps single-user development frictionless while still allowing optional sign-in. [auth.py](backend/app/services/auth.py)

### Sub-pixel compositor and multi-preset export

To avoid integer-snapped FFmpeg `zoompan` jitter, `renderer.py` pre-renders the backdrop canvas, Gaussian-blurred drop shadow, and 2x-supersampled rounded-corner mask once per job, applies floating-point sub-pixel crops with `cv2.warpAffine`, draws chapter cards and word-highlighted caption pills with Pillow, and pipes raw BGR24 frames into FFmpeg.

For MP4 presets (`studio-1080p` and `social-720p`), kept audio segments are spliced with 15ms `acrossfade` transitions and normalized with EBU R128 `loudnorm` to prevent clicks or pops at cut boundaries. For `preview-gif`, frames render at 12fps to a lossless intermediate file, then FFmpeg builds one palette from every frame (`palettegen`) and applies it in a second pass (`paletteuse`), so memory stays flat however long the edit is. GIF export stops at 3:00 of edited time. [renderer.py](backend/app/services/renderer.py)

### Buildathon setup and AI disclosure

Built for the Fireworks Ultra-fast Buildathon (Dec 14 to 20, 2026), Indie track, open weights only.

I designed DemoCut and decided what it does, from the text-first editing model and the shared `edl.json` file that keeps preview and export in sync to which features ship. Coding agents helped write parts of the code and tests. I reviewed and tested that work before merging it. The agent runs recorded in my Nexus account used Fireworks Nexus Auto (`nexus auto --providers fireworks`, `Model: auto`).

Every AI feature inside the app (the Edit with Text director, demo scriptwriting and cloud transcription) calls Fireworks Nexus Auto with `providers: fireworks`, which keeps it on open-weight models. The one exception is the director of a generated walkthrough. That job goes to Kimi K3.1 Pro on Fireworks, also open-weight, and falls back to Nexus Auto if the model does not answer.

Third-party software used: FastAPI, React, Vite, Tailwind CSS v4, Lucide Icons, OpenCV, Pillow, NumPy, faster-whisper, imageio-ffmpeg, FFmpeg, Fireworks AI, and ElevenLabs.

## What you can do today

| Area | Available in DemoCut |
| --- | --- |
| Multi-user accounts & private workspaces | Built-in SQLite email/password accounts with HttpOnly session cookies, private project history, `/media` access control, persisted default voice preferences, and owner-scoped cloned voices (optional locally, enforced via `DEMOCUT_REQUIRE_AUTH=true` in production). |
| Live Walkthrough & Repo-to-Demo generator | Paste any live web app URL (`https://…`) or public GitHub repo (`owner/repo`) in **Walkthrough** mode (a director picks a treatment for the product, scouts the app off camera, and scripts it to a length you choose from 30 seconds to 3 minutes; headless Chromium records the take with an animated pointer, typing, safe clicks, smooth scrolling, click-aligned zoom keyframes, and narration timed to each step), **Slides** mode (5-beat showcase from repo screenshots and proof metrics), or **Code Tour** mode (4-scene source walkthrough). |
| Natural-language Edit with Text (`Ctrl+K`) | Run compound plain-English commands across 36 deterministic studio tools (cuts, phrase cuts, fast-forward pauses, silence threshold, aspect ratio, backdrops, framing, captions, zooms, chapters, auto-generated semantic chapters, one-click demo polish, fit-to-duration) via Fireworks Nexus Auto (`model: auto`) open-weight tool calling or the local parser, with live served-model + latency receipt pills and 1-click Undo. It reads plain English (`skip the first two seconds`, `get rid of the ums and ahs`, `make it fit a phone screen`), changes only what you name, can target one cut, zoom or chapter by number or time, and the receipt lists anything it did not understand or was told to leave alone. It can also change what the narrator says: type the new wording for a line, or ask for the script to be rewritten, and DemoCut re-voices those lines in place and keeps the earlier narration so Undo brings it back. |
| Voiceover Studio & Instant Voice Cloning (`V`) | Record your own human voiceover with a chapter-synced script teleprompter, audition playback, and three placement modes (`Auto-Place`, `Replace Full`, or `At Chapter / Playhead` with 20ms crossfades). Use ElevenLabs AI for narration and **Instant Voice Cloning**: record a short sample, upload an audio file, or clone directly from a recorded take, pick your cloned voice (`★ [Cloned]`) for studio voiceovers or Repo Demos, or delete clones inline. |
| Built-in screen and mic recorder | Record screen video and mixed Web Audio microphone input in the browser, watch live mic levels, and click the live preview to pin exact zoom markers. |
| Transcript-as-editor & automatic cleanup | Transcribe word by word, click words to seek, select and delete spans like text, flag silences (with 80ms breath padding), single/multi-word fillers, and false-start retakes, hard-cut or fast-forward pauses (`2x`–`3x`), and adjust silence threshold live. |
| Editable timeline | Select a cut and drag its edges to trim or extend it, or press `Delete` to restore it. Mark a range with `Shift`+drag, the Select range button, or `I` / `O` at the playhead, then cut it, add a zoom over it, or play it once. Drag chapter markers to retime them and double-click to rename. Edges snap to word boundaries, cut edges, chapters and the playhead (hold `Alt` to turn snapping off). Zoom the timeline with the buttons or `Ctrl`/`⌘` + scroll; a label under the pointer shows the timecode and the word spoken there. |
| OpenCV auto-zoom & Click-to-Zoom | Detect active typing and terminal regions automatically, prioritize recorded click markers, drag or resize zoom pills on the timeline, or click the preview stage to add manual focus points. |
| Studio framing, chapters & captions | Light and dark studio themes, aspect ratios (`16:9`, `16:10`, `4:3`, square `1:1`, and vertical `9:16` for Reels, Shorts and TikTok), 18 gradient and solid backdrops plus custom colors, two-color blends and uploaded images with blur, padding, corner radius, drop shadow, caption position, size (S/M/L) and spoken-word highlight, lower-third chapter cards (`C`), and 50-step Undo/Redo (`Ctrl+Z` / `Ctrl+Shift+Z`). |
| Themes and look | Pick one of ten themes (Midnight, Clean Light, Paper, Graphite, Aurora, Sunset, Ocean, Terminal, Blueprint, Mono), then change any value by hand or by text. Look adjusts brightness, contrast, saturation, warmth and vignette on the recording; preview and export match. The inspector is tabbed (Theme, Look, Frame, Captions, Cursor, Sound, Pacing, Camera, Cards, Chapters) and becomes a bottom sheet on phones. |
| Designed walkthroughs | A generated walkthrough comes out finished: a theme and accent color taken from the product's own colors, an intro card, section cards and an end card with the product name, a larger pointer with a ripple in the accent, music and sound effects. Choose Film (cards carry the story, no narrator) or Tour (narrated, captions on), and switch the voice-over on or off. Everything it sets is ordinary Studio state you can change by hand or by text. |
| Title cards | Title cards fill the frame with a few words while the recording plays underneath: an intro, section titles and an end card with your product name. Pick an animation (words, rise, fade, typed) and a ground (auto, light, dark, blur), then edit them in the Cards tab, on the timeline, or by typing `add an intro card that says ...`. They use the theme's accent color and heading font. |
| Command palette, motion and phone layout | Press `Ctrl` or `Cmd+K` for the command palette; its first entry sends free text to Edit with Text. Hold a delete or reset button to confirm it. After a text edit, the controls, timeline regions and transcript words that changed are highlighted. On a phone the Studio keeps the preview on top, with the timeline, transcript, inspector and Edit with Text one tap away, and dialogs open as bottom sheets. |
| Sound | Add a music bed (four built in, or upload your own), click and typing sounds, and whooshes on zooms and title cards from the Sound tab or by text. The mixer sets voice, music and effects levels, how far the music drops under speech, and fades. Mute the voice for a film with music only. The preview plays the same files the export mixes. |
| Caption styles | Captions come in six styles: Pill, Minimal, Outline, Band, Karaoke and Pop. Pick one in the Captions section or ask in Edit with Text (`use karaoke captions`, `back to the default captions`). The preview and the export draw each style the same way. On top of a style you can pick a font, set the size (50% to 250%), choose text, spoken-word and box colors, use capitals, and reset it all. The CC button under the preview, or `S`, turns captions on and off. Edit with Text takes the same changes (`make the captions yellow`). |
| Recorded pointer | Generated walkthroughs record the pointer's path, clicks, keystrokes and scrolls. The cursor is drawn over the footage in preview and export, so it stays sharp through zooms and can be restyled after the take: shape, size, color, click effect, smoothing and hide when idle, in the Cursor section or by text (`make the pointer bigger`, `no click effect`). Ticks on the timeline mark each click. Uploaded recordings have no pointer data. |
| Multi-platform export & subtitles | Render deterministic Studio 1080p MP4, compact Social 720p MP4, or 12fps two-pass palette Animated GIF with live progress, exact file size, inline playback preview, time-remapped `.SRT`/`.VTT` subtitle downloads, and one-click clean transcript copy. |

## Architecture

[![DemoCut architecture showing capture, FFmpeg ingest, Whisper and OpenCV analysis, 36-tool Director, Voiceover and ElevenLabs cloning, SQLite multi-user auth, shared edl.json contract, React 18 Studio, and deterministic sub-pixel renderer.](docs/architecture.svg)](docs/architecture.svg)

[Full-size SVG](docs/architecture.svg) · [Technical documentation](docs/architecture.md) · [Mermaid overview](docs/architecture.mmd)

In local dev, the FastAPI server (`backend/app/main.py`) runs on `127.0.0.1:8000` alongside Vite (`frontend/`) on `localhost:5173`. In production (Railway / Docker), FastAPI serves both the API and the compiled React SPA (`frontend/dist`) on a single origin with `/data` storing `democut.db`, project media, exports, and cached Whisper weights.

## Technology stack

| Layer | Technology | Location |
| --- | --- | --- |
| Studio UI & theme | React 18, TypeScript, Vite 6, Tailwind CSS v4, Lucide Icons | [frontend/src/](frontend/src/) |
| Preview and EDL engines | Shared cubic smoothstep camera, kept-range/speedup playback mapper, 50-step Undo/Redo hook | [frontend/src/engine/](frontend/src/engine/) · [frontend/src/hooks/](frontend/src/hooks/) |
| API, auth & persistence | Python 3.12+, FastAPI, Uvicorn, Pydantic v2, SQLite (`AuthStore`), FFmpeg (`imageio-ffmpeg` fallback) | [backend/app/](backend/app/) |
| Speech, AI & compositing | `faster-whisper`, Fireworks Nexus Auto (`model: auto`), ElevenLabs TTS & Instant Voice Cloning, OpenCV, Pillow, NumPy | [backend/app/services/](backend/app/services/) |
| Deployment | Multi-stage `Dockerfile`, `railway.toml`, `docker-compose.yml` | [Dockerfile](Dockerfile) · [railway.toml](railway.toml) |

## Run locally

Use Python 3.12+ (recommended for prebuilt ML and OpenCV wheels) and Node.js 20+. DemoCut uses system `ffmpeg` when available and falls back to the `imageio-ffmpeg` binary installed with `requirements.txt`.

### 1. Install backend dependencies
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
On macOS or Linux, activate with `source .venv/bin/activate`.

### 2. Install frontend dependencies
```powershell
cd frontend
npm install
```

### 3. Start DemoCut
Windows (PowerShell):
```powershell
.\scripts\dev.ps1
```

macOS / Linux:
```bash
./scripts/dev.sh
```

Or run both services in separate terminals:
```bash
# Terminal 1 (backend/)
uvicorn app.main:app --reload --port 8000

# Terminal 2 (frontend/)
npm run dev
```

Open `http://localhost:5173` and click Load Sample Demo, Record Screen + Mic, paste a GitHub repo, or drop an `.mp4`, `.mov`, or `.webm` file.

### Optional `.env` settings

Copy [`.env.example`](.env.example) to `.env` to configure optional integrations:

- **Fireworks Nexus Auto:** `FIREWORKS_API_KEY` (`FIREWORKS_DIRECTOR_MODEL=auto`, `FIREWORKS_NEXUS_PROVIDERS=fireworks`) for 36-tool Director commands, Product Demo scriptwriting, and optional cloud transcription. `FIREWORKS_WALKTHROUGH_MODEL` names the model that directs generated walkthroughs (Kimi K3.1 Pro by default, `auto` to let the router choose).
- **ElevenLabs TTS & Instant Voice Cloning:** `ELEVENLABS_API_KEY` (with `voices_write` + `text_to_speech` permissions) and optional `ELEVENLABS_VOICE_ID`.
- **Hosted Multi-User Auth:** `DEMOCUT_REQUIRE_AUTH=true`, `DEMOCUT_AUTH_SECRET`, `DEMOCUT_COOKIE_SECURE=true`, `DEMOCUT_DATA_DIR=/data`, `DEMOCUT_CORS_ORIGINS`.

Leave keys unset to record your own voice and run 100% locally on CPU.

## Deploy (Railway & Docker)

DemoCut ships as a single-container full-stack image (`Dockerfile`) where FastAPI serves the compiled React SPA, `/api/*`, and `/media/*` on the same origin.

### Local Docker test
```bash
docker compose up --build
```
Open `http://localhost:8000` (uses a named Docker volume `democut_data` mounted at `/data`).

### Railway deployment
1. Create a Railway service from this repository (`railway.toml` configures the `Dockerfile` builder and `/api/health` check automatically).
2. Attach a persistent **Volume** mounted at **`/data`** (stores `democut.db`, user projects/media, and the `faster-whisper` cache).
3. Configure service variables: `FIREWORKS_API_KEY`, `ELEVENLABS_API_KEY`, `DEMOCUT_AUTH_SECRET`, and `DEMOCUT_CORS_ORIGINS` (your Railway domain). `Dockerfile` defaults `DEMOCUT_REQUIRE_AUTH=true`, `DEMOCUT_COOKIE_SECURE=true`, `DEMOCUT_DATA_DIR=/data`, and `PORT=8000`.

## Test and verify

Run the verification script to execute backend `pytest`, frontend `Vitest`, cross-language Python/TypeScript math parity vectors, and the frontend production build:

```powershell
# Windows (PowerShell)
.\scripts\verify.ps1
```

```bash
# macOS / Linux
./scripts/verify.sh
```

Or run each stage on its own:

```powershell
# Backend unit, auth/isolation, rate-limit, live walkthrough, parity, director, voiceover/cloning, repo-demo, and E2E tests (1560 tests)
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# Frontend engine & parity tests (385 tests) + TypeScript/Vite build
cd frontend
npm test
npm run build
```

## Scope and limits

- First-time local transcription downloads the `faster-whisper` `base.en` weights (~140 MB) once into `HF_HOME` (cached on the `/data` volume in Docker/Railway); later runs reuse the cached model.
- Browser screen capture (`getDisplayMedia`) requires a Chromium-based browser or Firefox with `MediaRecorder` support and runs over `localhost` or HTTPS.
- Hosted multi-user mode (`DEMOCUT_REQUIRE_AUTH=true`) disables local filesystem paths in Repo-to-Demo so users only supply public GitHub repositories.
- Sub-pixel video rendering runs on CPU via OpenCV and FFmpeg (`libx264`). Longer 1080p recordings scale with kept frame count, while `social-720p` and `preview-gif` export faster.

## Repo layout

| Path | Contents |
| --- | --- |
| [backend/](backend/) | FastAPI server (including same-origin SPA serving), SQLite multi-user auth & ownership (`auth.py`), rate limiting (`rate_limit.py`), walkthrough director (`walkthrough_director.py`) and headless Chromium recorder (`live_capture.py`), FFmpeg ingest, Product Slides & Code Tour generators, 36-tool Text-Edit Director, themes, title cards, recorded pointer and sound mix, Voiceover Studio + ElevenLabs Instant Voice Cloning, transcription, analyzer, OpenCV auto-zoom, sub-pixel renderer, SRT/VTT subtitles, and 1560 `pytest` tests |
| [frontend/](frontend/) | React 18 studio UI, account auth modal (`AuthModal.tsx`), screen recorder modal, Voiceover & Voice Cloning modal (`VoiceoverModal.tsx`), transcript editor, virtual-camera preview, tabbed inspector, title cards, command palette, waveform timeline, export modal, and 385 `Vitest` tests |
| [Dockerfile](Dockerfile) · [railway.toml](railway.toml) · [docker-compose.yml](docker-compose.yml) | Single-container production build, Railway deployment config, and local Docker Compose setup |
| [scripts/](scripts/) | Development launchers (`dev.ps1` / `dev.sh`) and full-stack verification scripts (`verify.ps1` / `verify.sh`) |
| [docs/](docs/) | Banner (`banner.svg`), architecture diagram (`architecture.svg` / `.mmd`), technical spec (`architecture.md`), and UI screenshots |

## License

DemoCut is available under the [MIT License](LICENSE).
