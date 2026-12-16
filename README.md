![DemoCut](assets/banner.png)

# DemoCut

DemoCut is a local screen-recording editor built for software demos. You drop in a raw recording, cut dead air and retakes by editing the transcript like text, let OpenCV track and zoom onto active screen regions, and export a framed 1080p MP4.

## What it does

Audio is transcribed word by word using local `faster-whisper` on CPU (or Fireworks `whisper-v3-turbo` if you provide an API key). You can upload an existing `.mp4`, `.mov`, or `.webm` file, or record your screen and microphone directly in the browser while clicking the live preview to pin exact zoom markers. Clicking any word seeks the video there; selecting words and pressing Delete or Backspace cuts that span from playback and export. All transcript, framing, and timeline edits support Undo and Redo (`Ctrl+Z` / `Ctrl+Shift+Z`).

An analyzer pass flags single-word fillers (`um`, `uh`, `erm`), isolated discourse fillers (`you know`, `i mean`), silences longer than the threshold while keeping breath padding around speech, and repeated false-start takes such as `"click deploy, wait, click build and run"`. You can toggle silences, fillers, and retakes individually or apply them together with Tighten Pacing.

For zoom framing, OpenCV computes frame-difference activity maps across sampled frames, ignores static screens and full-screen switches, and emits dwell-filtered zoom keyframes smoothed with cubic easing (`3u^2 - 2u^3`). Recorded click markers take priority over overlapping automatic detections. You can also drag or resize zoom pills directly on the timeline, or enable Click-to-Zoom on the preview to drop manual focus points anywhere.

Both the 60fps browser preview and the final renderer read the same `edl.json` state and share the same camera (`autozoom.py` and `camera.ts`) and kept-range math (`analyzer.py` and `playback.ts`). During export, OpenCV performs sub-pixel affine crops, composites onto a gradient backdrop with a drop shadow and 2x-supersampled rounded corners, draws word-highlighted captions, and pipes frames to FFmpeg. You can export as Studio 1080p MP4 (`libx264`, `yuv420p`, `+faststart`, 15ms crossfaded and loudness-normalized AAC audio), compact Social 720p MP4, or a 12fps two-pass palette Animated GIF for READMEs and pull requests.

To test the workflow without recording a file first, click Load Sample Demo on the landing page to generate a short IDE recording with pauses, fillers, a retake, and moving code/terminal regions.

## Architecture

- `backend/`: FastAPI server, FFmpeg CFR ingest and waveform peak extraction, `faster-whisper` and Fireworks Whisper transcription, silence/filler/retake analyzer, OpenCV auto-zoom tracker with click-marker priority merge, sub-pixel compositor and multi-preset FFmpeg exporter, and a 42-test `pytest` suite.
- `frontend/`: React 18, TypeScript, Vite, and Tailwind CSS studio with a built-in screen/mic recorder, transcript editor, live preview stage, Undo/Redo history, draggable timeline zoom handles, framing controls, and multi-format export modal.
- `scripts/`: Dev startup launchers for Windows (`dev.ps1`) and macOS/Linux (`dev.sh`).

## Prerequisites

- Python 3.12+ (recommended for prebuilt ML and OpenCV wheels)
- Node.js 20+
- FFmpeg on `PATH`, or nothing extra (DemoCut falls back automatically to the `imageio-ffmpeg` binary installed with `requirements.txt`)

## Quick start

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

### 3. Run DemoCut
Windows (PowerShell):
```powershell
.\scripts\dev.ps1
```

macOS / Linux:
```bash
./scripts/dev.sh
```

Or start both services in separate terminals:
```bash
# Terminal 1 (backend/)
uvicorn app.main:app --reload --port 8000

# Terminal 2 (frontend/)
npm run dev
```

Open `http://localhost:5173` and click Load Sample Demo, or drop an `.mp4`, `.mov`, or `.webm` file onto the page.

## Running tests
```bash
# Backend unit and end-to-end tests (ingest, analyzer, auto-zoom, sample demo, MP4 export)
cd backend
pytest -v

# Frontend typecheck and production bundle
cd frontend
npm run build
```

## Fireworks Whisper acceleration

By default, transcription runs locally on CPU with `faster-whisper` (`base.en`, `int8`). If you want faster cloud transcription, set `FIREWORKS_API_KEY` in the backend environment and enable the Fireworks Whisper Turbo checkbox before uploading. If the API request fails for any reason, DemoCut falls back to local `faster-whisper`.

## Buildathon disclosure

Built during the Fireworks Ultra-fast Buildathon (Dec 14 to 20, 2026) for the Indie track using Nexus Auto (Open weights only, configured with `nexus auto --providers fireworks`).

Core backend services, CV auto-zoom, React studio components, the sub-pixel MP4 renderer, and tests were implemented using Claude Code routed through Fireworks Nexus (`Provider: Fireworks`, `Model: auto`, `providers: fireworks` across all model tiers), with Antigravity assisting with planning, code review, and browser QA.

Third-party software used: FastAPI, React, Vite, Tailwind CSS, Lucide Icons, OpenCV, Pillow, NumPy, faster-whisper, imageio-ffmpeg, and FFmpeg.
