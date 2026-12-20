# Stage 1: Build the React 18 + Vite + Tailwind v4 frontend
FROM node:20-slim AS frontend-builder

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build


# Stage 2: Python 3.12 + FFmpeg + OpenCV + faster-whisper runtime serving API + SPA
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    DEMOCUT_DATA_DIR=/data \
    DEMOCUT_FRONTEND_DIST=/app/frontend/dist \
    HF_HOME=/data/.cache/huggingface \
    DEMOCUT_REQUIRE_AUTH=true \
    DEMOCUT_COOKIE_SECURE=true \
    FIREWORKS_DIRECTOR_MODEL=auto \
    FIREWORKS_NEXUS_PROVIDERS=fireworks \
    PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium

RUN apt-get update && apt-get install -y --no-install-recommends \
        chromium \
        ffmpeg \
        git \
        espeak-ng \
        fonts-dejavu-core \
        fonts-inter \
        libglib2.0-0 \
        curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt \
    && playwright install ffmpeg

COPY backend/app ./backend/app
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

RUN mkdir -p /data/projects /data/.cache/huggingface

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=25s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT:-8000}/api/health" || exit 1

CMD ["sh", "-c", "mkdir -p \"${DEMOCUT_DATA_DIR:-/data}/projects\" \"${HF_HOME:-/data/.cache/huggingface}\" && exec uvicorn app.main:app --app-dir /app/backend --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
