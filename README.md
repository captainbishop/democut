<p align="center">
  <img src="docs/banner.svg" alt="DemoCut, local screen-recording studio with transcript editing, OpenCV auto-zoom, and deterministic MP4/GIF export" width="100%">
</p>

<p align="center">
  <a href="#workspaces"><img src="https://img.shields.io/badge/Studio-React%2018%20%2B%20FastAPI-394149?style=flat-square" alt="React 18 and FastAPI studio"></a>
  <a href="#how-it-works"><img src="https://img.shields.io/badge/Speech-faster--whisper%20%2B%20Fireworks-593d8c?style=flat-square" alt="faster-whisper and Fireworks Whisper"></a>
  <a href="#how-it-works"><img src="https://img.shields.io/badge/Auto--Zoom-OpenCV%20Smoothstep-246047?style=flat-square" alt="OpenCV smoothstep auto-zoom"></a>
  <a href="#what-you-can-do-today"><img src="https://img.shields.io/badge/Export-1080p%20MP4%20%2B%20720p%20%2B%20GIF-394149?style=flat-square" alt="1080p MP4, 720p MP4, and Animated GIF export"></a>
  <a href="#buildathon-setup-and-ai-disclosure"><img src="https://img.shields.io/badge/Built%20With-Fireworks%20Nexus%20Auto-593d8c?style=flat-square" alt="Built with Fireworks Nexus Auto open-weight routing"></a>
  <a href="#test-and-verify"><img src="https://img.shields.io/badge/Tests-102%20passing-246047?style=flat-square" alt="102 passing tests (95 pytest + 7 Vitest)"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-394149?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#try-democut">Quick tour</a> ·
  <a href="#workspaces">Workspaces</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#what-you-can-do-today">Capabilities</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#technology-stack">Stack</a> ·
  <a href="#run-locally">Run locally</a> ·
  <a href="#test-and-verify">Testing</a> ·
  <a href="#scope-and-limits">Scope</a> ·
  <a href="#repo-layout">Repo layout</a>
</p>

# DemoCut

Recording a short product or engineering demo usually takes far longer than expected. Raw screen captures accumulate long pauses, filler words, botched takes, and small unreadable code panels, while existing tools split the workflow across macOS-only screen recorders and cloud subscription editors.

DemoCut puts GitHub repo-to-demo generation, natural-language text editing, transcript-based cuts, computer-vision auto-zoom, and studio framing into a single local application that runs on Windows, macOS, and Linux. Paste any public GitHub repository URL or local folder path to generate a voiced 5-beat Product Demo (using the repo's real UI screenshots, value proposition, proof metrics, and launch CTA) or switch to Code Tour mode for a 4-scene source walkthrough. You can also drop in an existing recording or record your screen and microphone directly in the browser, edit by typing plain English commands in the studio Command Bar (`Ctrl+K`) or manipulating the transcript, timeline, and inspector directly, and export a 1080p MP4, compact 720p MP4, looping palette GIF, and time-remapped `.SRT`/`.VTT` subtitles.

Both the 60fps browser preview and the final renderer read one shared `edl.json` state using matching camera smoothstep math (`autozoom.py` and `camera.ts`) and kept-range math (`analyzer.py` and `playback.ts`). You do not need to install cloud plugins or configure FFmpeg by hand to get a reproducible result. [Technical architecture](docs/architecture.md)

## Try DemoCut

Start the backend and frontend locally (see [Run locally](#run-locally)), open `http://localhost:5173`, and walk through these four flows:

1. Paste any public GitHub repo (for example `captainbishop/democut`) or a local repo path into the **Generate Demo** bar on the landing page, pick **Product Demo** (default) or **Code Tour**, and click **Generate Demo**. Product Demo mode discovers the repo's real product screenshots, extracts proof metrics and capabilities, writes a 5-beat narration (using optional Fireworks DeepSeek v3.1 or the built-in deterministic scriptwriter), renders animated Ken Burns UI showcases with aligned chapters and auto-zooms, and opens the result straight in the studio.
2. Or click **Load Sample Demo** for an instant 12-second IDE recording, or **Record Screen + Mic** to capture your screen while clicking the live preview to pin exact zoom markers.
3. In the studio, press `Ctrl+K` (or use the **Edit with text** bar above the timeline) to run compound natural-language edits across 16 studio tools (for example: `"Switch to emerald, fast-forward pauses at 2.5x, zoom 2x, and move captions to top"`), review the inline tool-call receipt pills, or refine manually by clicking transcript words, dragging timeline zoom handles, and undoing/redoing with `Ctrl+Z` / `Ctrl+Shift+Z`.
4. Click **Export**, choose **Studio 1080p MP4**, **Social 720p MP4**, or **Animated GIF**, watch live frame-by-frame progress, preview the finished file inline with its byte size, and download the video plus time-remapped `.SRT` or `.VTT` subtitles.

## Workspaces

The **Landing** screen keeps file upload, built-in screen recording, the 1-click sample demo, and the optional Fireworks Whisper Turbo toggle in one view with live backend health status.

![DemoCut landing screen with file dropzone, Record Screen, and Load Sample Demo](docs/landing.png)

The **Studio** places the doc-style transcript editor, 60fps virtual-camera preview stage, Director framing controls, and bottom waveform timeline together. Active words sync across the transcript and captions while red timeline blocks and draggable zoom pills reflect every cut and camera move immediately.

![DemoCut studio workspace showing transcript cuts, 1.75x auto-zoom preview, Director controls, and waveform timeline](docs/studio.png)

The **Export** modal lets you pick a target format (1080p MP4, 720p MP4, or 12fps palette GIF), tracks rendering progress live, displays the finished file inline with its byte size, and lets you switch formats without re-editing.

![DemoCut export format selector showing 1080p MP4, 720p MP4, and Animated GIF presets](docs/export.png)

## How it works

### Speech transcription and cut analysis

Uploaded files are normalized to constant 30fps H.264 and 16kHz mono PCM WAV so seeking and rendering stay frame-accurate. Word-level transcription runs locally on CPU with `faster-whisper` (`base.en`, `int8`, `vad_filter=True`). If `FIREWORKS_API_KEY` is set and the user enables Fireworks Whisper Turbo, DemoCut posts the WAV to Fireworks' `whisper-v3-turbo` endpoint and falls back to local `faster-whisper` on any error.

The deterministic analyzer (`backend/app/services/analyzer.py`) flags single-word fillers (`um`, `uh`, `erm`, `hmm`), isolated discourse fillers (`you know`, `i mean`), silences longer than the configured threshold while keeping 80ms breath padding around speech, and repeated false-start takes (`"click deploy, wait, click build and run"`). [transcribe.py](backend/app/services/transcribe.py) · [analyzer.py](backend/app/services/analyzer.py)

### OpenCV auto-zoom and click-marker priority

`detect_auto_zoom()` samples frames sequentially via OpenCV, downscales to 320px grayscale, computes frame differences, and ignores static frames (< 0.15% changed) and full-screen transitions (> 45% changed). Connected components yield diff-weighted centroids grouped into stable dwell windows (`>= 1.4s`), then merged across short pauses.

When a recording comes from the built-in browser recorder, `merge_click_markers()` converts pinned clicks into manual zoom keyframes and drops overlapping automatic detections so explicit focus cues always take priority. `evaluate_camera()` evaluates cubic smoothstep easing (`3u^2 - 2u^3`) and clamps the viewport to `[0.5 / scale, 1 - 0.5 / scale]` so zoomed crops never pan past frame edges. [autozoom.py](backend/app/services/autozoom.py) · [camera.ts](frontend/src/engine/camera.ts)

### Sub-pixel compositor and multi-preset export

Rather than relying on integer-snapped FFmpeg `zoompan` expressions, `renderer.py` pre-renders the backdrop canvas, Gaussian-blurred drop shadow, and 2x-supersampled rounded-corner mask once per job, applies floating-point sub-pixel crops with `cv2.warpAffine`, draws word-highlighted caption pills via Pillow, and pipes raw BGR24 frames straight to FFmpeg.

For MP4 presets (`studio-1080p` and `social-720p`), kept audio segments are spliced with 15ms `acrossfade` transitions and normalized with EBU R128 `loudnorm` so cuts stay free of clicks or pops. For `preview-gif`, frames render at 12fps through a two-pass FFmpeg palette filter (`palettegen` and `paletteuse`). [renderer.py](backend/app/services/renderer.py)

### Buildathon setup and AI disclosure

Built during the Fireworks Ultra-fast Buildathon (Dec 14 to 20, 2026) for the Indie track using Nexus Auto (Open weights only, configured via `nexus auto --providers fireworks`).

Core backend services, CV auto-zoom, React studio components, Undo/Redo history, the browser recorder, the sub-pixel multi-preset renderer, and tests were implemented using Claude Code routed through Fireworks Nexus (`Provider: Fireworks`, `Model: auto`, `providers: fireworks` across all tiers), with Antigravity assisting with planning, code review, and live browser QA.

Third-party software used: FastAPI, React, Vite, Tailwind CSS, Lucide Icons, OpenCV, Pillow, NumPy, faster-whisper, imageio-ffmpeg, and FFmpeg.

## What you can do today

| Area | Available in DemoCut |
| --- | --- |
| GitHub Repo-to-Demo generator | Paste any public GitHub URL (`owner/repo`) or local path in **Product Demo** mode (5-beat launch video with real README/docs UI screenshots, Ken Burns motion, metric bento, and CTA) or **Code Tour** mode (4-scene source and terminal walkthrough), opening straight into the studio for editing. |
| Natural-language Edit with Text (`Ctrl+K`) | Run compound plain-English commands across 16 deterministic studio tools (cuts, phrase cuts, fast-forward pauses, silence threshold, aspect ratio, backdrops, framing, captions, zooms, chapters, fit-to-duration) via optional Fireworks open-weight tool calling or the built-in offline local parser, complete with inline action receipts and 1-click Undo. |
| Built-in screen and mic recorder | Record screen video and mixed Web Audio microphone input directly in the browser, monitor live mic levels, and click the live preview to pin exact zoom markers. |
| Transcript-as-editor | Transcribe recordings word by word, click words to seek, select and delete spans like text, toggle inline silence pills, and apply one-click Tighten Pacing. |
| Automatic cleanup and fast-forward | Flag silences with breath padding, single-word and isolated multi-word fillers, and repeated false-start retakes deterministically. Choose to hard-cut pauses or fast-forward them smoothly at `2x`, `2.5x`, or `3x`, and tune the silence threshold live without re-running Whisper. |
| OpenCV auto-zoom and Click-to-Zoom | Detect active typing and terminal regions automatically, prioritize recorded click markers, drag or resize zoom pills directly on the timeline, or click the preview stage to add manual focus points. |
| Studio framing, chapters, and live captions | Switch aspect ratios (`16:9`, `16:10`, `4:3`), backdrop palettes, padding, corner radius, drop shadow, caption position, and target duration (`60s`, `120s`, `180s`). Drop chapter title cards (`C`) rendered in both preview and export, and undo/redo up to 50 steps (`Ctrl+Z` / `Ctrl+Shift+Z`). |
| Multi-platform export and subtitles | Render deterministic Studio 1080p MP4, compact Social 720p MP4, or 12fps two-pass palette Animated GIF with live progress, exact file size, inline playback preview, time-remapped `.SRT`/`.VTT` subtitle downloads, and one-click clean transcript copy. |
| Reproducible 1-click sample demo | Generate a synthetic developer IDE recording with speech cadence, pauses, fillers, a retake, and moving code/terminal panes to test the entire pipeline without supplying a file. |

## Architecture

[![DemoCut architecture showing capture, FFmpeg ingest, Whisper and OpenCV analysis, shared edl.json contract, React 18 studio, and deterministic sub-pixel renderer.](docs/architecture.svg)](docs/architecture.svg)

[Full-size SVG](docs/architecture.svg) · [Technical documentation](docs/architecture.md) · [Mermaid overview](docs/architecture.mmd)

The FastAPI server (`backend/app/main.py`) runs on `127.0.0.1:8000` alongside the Vite React frontend (`frontend/`) on `localhost:5173`. Project media, `edl.json` snapshots, and rendered exports stay on local disk under `backend/data/projects/` (gitignored).

## Technology stack

| Layer | Technology | Location |
| --- | --- | --- |
| Studio UI | React 18, TypeScript, Vite 6, Tailwind CSS v4, Lucide Icons | [frontend/src/](frontend/src/) |
| Preview and EDL engines | Shared cubic smoothstep camera, kept-range playback mapper, 50-step Undo/Redo hook | [frontend/src/engine/](frontend/src/engine/) · [frontend/src/hooks/](frontend/src/hooks/) |
| Local API and media services | Python 3.12+, FastAPI, Uvicorn, Pydantic v2, FFmpeg (`imageio-ffmpeg` fallback) | [backend/app/](backend/app/) |
| Speech, CV, and compositing | `faster-whisper`, Fireworks Whisper API (optional), OpenCV, Pillow, NumPy | [backend/app/services/](backend/app/services/) |

## Run locally

Use Python 3.12+ (recommended for prebuilt ML and OpenCV wheels) and Node.js 20+. System `ffmpeg` is used when available; otherwise DemoCut falls back automatically to the `imageio-ffmpeg` binary installed with `requirements.txt`.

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

Open `http://localhost:5173` and click **Load Sample Demo**, **Record Screen**, or drop an `.mp4`, `.mov`, or `.webm` file.

### Optional `.env` settings

Copy [`.env.example`](.env.example) to `.env` if you want to enable optional Fireworks Whisper cloud transcription (`FIREWORKS_API_KEY`). Leave it unset to run 100% locally on CPU.

## Test and verify

Run the full verification script (backend `pytest`, frontend `Vitest`, cross-language Python/TypeScript math parity vectors, and frontend production bundle):

```powershell
# Windows (PowerShell)
.\scripts\verify.ps1
```

```bash
# macOS / Linux
./scripts/verify.sh
```

Or run each stage individually:

```powershell
# Backend unit, parity, director, repo-demo, and end-to-end tests (95 tests)
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# Frontend engine & parity tests (7 tests) + TypeScript/Vite build
cd frontend
npm test
npm run build
```

## Scope and limits

- First-time local transcription on a fresh machine downloads the `faster-whisper` `base.en` model weights (~140 MB) once into the local Hugging Face cache; subsequent runs reuse the cached model.
- Browser screen capture (`getDisplayMedia`) requires a Chromium-based browser or Firefox with `MediaRecorder` support and runs over `localhost` or HTTPS.
- Click-to-pin zoom markers during browser recording capture clicks made on the live recorder preview; external recordings use the OpenCV frame-difference ROI tracker automatically.
- Sub-pixel video rendering runs on CPU via OpenCV and FFmpeg (`libx264`); longer 1080p recordings render proportionally to kept frame count, while `social-720p` and `preview-gif` export significantly faster.

## Repo layout

| Path | Contents |
| --- | --- |
| [backend/](backend/) | FastAPI server, FFmpeg ingest, Product Demo and Code Tour generators, 16-tool Text-Edit Director, transcription, analyzer, OpenCV auto-zoom, sub-pixel renderer, SRT/VTT subtitle exporter, and 95 `pytest` tests |
| [frontend/](frontend/) | React 18 studio UI, screen recorder modal, transcript editor, virtual-camera preview, chapters, waveform timeline, export modal, and 7 `Vitest` tests |
| [scripts/](scripts/) | One-command development launchers (`dev.ps1` / `dev.sh`) and full-stack verification scripts (`verify.ps1` / `verify.sh`) |
| [docs/](docs/) | Vector banner (`banner.svg`), architecture diagram (`architecture.svg` / `.mmd`), technical spec (`architecture.md`), and live UI screenshots |

## License

DemoCut is available under the [MIT License](LICENSE).
