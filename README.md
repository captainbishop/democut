# DemoCut

Local-first, cross-platform, open-source screen-recording studio for developer and product demos. Edit video like a document, strip dead pauses and filler words automatically, apply smooth computer-vision auto-zoom with polished framing, and export crisp 1080p MP4s.

## Core Capabilities
- **Transcript-as-Editor:** Word-level transcription with click-to-seek, text deletion cuts, automatic silence/filler cleanup, and false-start retake detection.
- **CV Auto-Zoom & Studio Framing:** Frame-difference activity tracking with spring-damped virtual camera motion, rounded window corners, gradient backdrop, and word-synced captions.
- **Single-Source EDL (`edl.json`):** Identical edit and camera math drives both the real-time browser preview and deterministic MP4 export.
- **Zero-Friction Local Setup:** Uses system `ffmpeg` or falls back automatically to pip-bundled `imageio-ffmpeg`; runs CPU-friendly local `faster-whisper` by default with optional Fireworks open-weight Whisper acceleration.

## Architecture
- `backend/`: FastAPI service, FFmpeg ingest/CFR normalization, transcription, silence/retake analyzer, OpenCV auto-zoom detector, and deterministic sub-pixel MP4 renderer.
- `frontend/`: React + TypeScript + Vite studio interface (transcript editor, live preview stage, waveform timeline, and export controls).
- `samples/`: Reproducible sample demo asset for 1-click evaluation.

## Quick Start

### 1. Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.
