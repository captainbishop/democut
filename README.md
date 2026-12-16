# DemoCut

Local-first, cross-platform, open-source screen-recording studio for developers and indie makers. Drop in a raw screen recording, edit video like a text document, auto-remove dead air, filler words, and false-start retakes, apply smooth computer-vision auto-zoom with studio framing, and export crisp 1080p MP4s.

## Features
- **Transcript-as-Editor:** Word-level timestamps (`faster-whisper` locally on CPU by default, with optional Fireworks `whisper-v3-turbo` acceleration). Click any word to seek, highlight/delete sentences or bad takes, toggle inline silence pills, or click **Tighten Pacing** for one-click cleanup.
- **Deterministic Retake & Silence Analysis:** Flags single-word fillers (`um`, `uh`, `erm`), isolated discourse fillers (`you know`, `i mean`), silences above threshold (preserving breath padding), and repeated false-start takes (`"click deploy — wait — click build and run"`).
- **CV Auto-Zoom & Studio Framing:** OpenCV frame-difference activity tracking detects localized typing/clicking regions, filters out static frames and full-screen transitions, and emits dwell-filtered keyframes evaluated with cubic smoothstep easing (`3u² − 2u³`). Override or add zooms anywhere via **Click-to-Zoom**.
- **Single-Source EDL (`edl.json`):** Identical camera math (`autozoom.py` / `camera.ts`) and kept-range timeline math (`analyzer.py` / `playback.ts`) drive both the 60fps browser preview and deterministic MP4 export.
- **Sub-Pixel MP4 Export:** OpenCV affine sub-pixel zoom + 2×-supersampled anti-aliased rounded corners + drop shadow + gradient backdrop + word-highlighted captions piped to FFmpeg (`libx264`, `yuv420p`, `+faststart`), muxed with 15ms crossfaded and loudness-normalized AAC audio.
- **1-Click Sample Demo:** Built-in reproducible developer demo (`Load Sample Demo`) lets anyone test transcript cuts, CV auto-zoom, framing, and 1080p MP4 export in under 30 seconds without supplying a recording.

## Architecture
- `backend/` — FastAPI server, FFmpeg CFR ingest & waveform extraction, `faster-whisper` / Fireworks Whisper transcription, silence/filler/retake analyzer, OpenCV auto-zoom tracker, sub-pixel compositor & FFmpeg renderer, and `pytest` test suite (33 tests).
- `frontend/` — React 18 + TypeScript + Vite + Tailwind CSS studio UI (doc-style transcript editor, 60fps virtual camera preview stage, director framing panel, waveform timeline bar, and export modal).
- `scripts/` — One-command dev launchers for Windows (`dev.ps1`) and macOS/Linux (`dev.sh`).

## Prerequisites
- **Python 3.12+** (recommended for prebuilt ML/CV wheels)
- **Node.js 20+**
- **FFmpeg:** Uses `ffmpeg` on `PATH` automatically, or falls back to pip-bundled `imageio-ffmpeg` out of the box.

## Quick Start

### 1. Install Backend Dependencies
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
*(macOS/Linux: `source .venv/bin/activate`)*

### 2. Install Frontend Dependencies
```powershell
cd frontend
npm install
```

### 3. Run DemoCut Studio
**Windows (PowerShell):**
```powershell
.\scripts\dev.ps1
```
**macOS / Linux:**
```bash
./scripts/dev.sh
```
Or run both manually in two terminals:
```bash
# Terminal 1 (backend/)
uvicorn app.main:app --reload --port 8000

# Terminal 2 (frontend/)
npm run dev
```

Open **`http://localhost:5173`** and click **Load Sample Demo** (or drop any `.mp4`, `.mov`, or `.webm` screen recording).

## Running Tests
```bash
# Backend unit & end-to-end tests (ingest, analyzer, auto-zoom, sample demo, MP4 export)
cd backend
pytest -v

# Frontend TypeScript & production bundle check
cd frontend
npm run build
```

## Optional Fireworks Whisper Acceleration
DemoCut runs 100% locally on CPU by default (`faster-whisper` `base.en`, `int8`). To enable optional Fireworks open-weight `whisper-v3-turbo` transcription, set `FIREWORKS_API_KEY` in the backend environment and check **Use Fireworks Whisper Turbo** before uploading; any API failure falls back cleanly to local `faster-whisper`.

## Buildathon Setup & AI Disclosure
- **Event:** Fireworks Ultra-fast Buildathon (Dec 14–20, 2026)
- **Track & Model Option:** Indie Track · `Nexus Auto — Open weights only` (`nexus auto --providers fireworks`)
- **Coding Agent & Model Settings:** Built using **Claude Code** routed through **Fireworks Nexus** (`Provider: Fireworks`, `Model: auto`, `providers: fireworks` open-weight-only routing across all tiers) for core backend services, CV auto-zoom, React studio UI, sub-pixel renderer, and tests, with Antigravity assisting in architecture planning, review, and live QA verification.
- **Third-Party Credits:** Built with FastAPI, React, Vite, Tailwind CSS, Lucide Icons, OpenCV, Pillow, NumPy, faster-whisper, imageio-ffmpeg, and FFmpeg.
