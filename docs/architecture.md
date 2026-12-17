# DemoCut technical architecture

DemoCut splits screen-recording editing, repo-to-demo generation, and voiceover production into deterministic stages connected by a single shared Edit Decision List (`edl.json`).

## 1. Ingest, repo generation, and normalization (`ffmpeg_utils.py`, `repo_demo.py`, `product_demo.py`)

Uploaded recordings (`.mp4`, `.mov`, `.webm`, `.mkv`, `.m4v`) and browser recordings often use variable frame rates or odd pixel dimensions that cause A/V drift during seeking and rendering. On ingest, DemoCut:

- Resolves `ffmpeg` on `PATH` and falls back automatically to the static binary bundled by `imageio-ffmpeg`.
- Normalizes video to constant 30fps H.264 (`yuv420p`, `+faststart`, even dimensions capped at 1920px wide) and 48kHz stereo AAC audio.
- Extracts a 16kHz mono PCM WAV for transcription and computes 20 buckets/sec normalized peak amplitudes for the timeline waveform.
- In Repo-to-Demo mode (`POST /api/projects/from-repo`), builds either a 5-beat **Product Demo** (extracting real README/docs UI screenshots, proof metrics, and capabilities) or a 4-scene **Code Tour**, scripted via Fireworks Nexus Auto (`model: auto`, open-weight providers) or the local deterministic scriptwriter, and narrated locally or via ElevenLabs (including any user-cloned voice).

## 2. Speech transcription and cut analysis (`transcribe.py`, `analyzer.py`)

- Local mode runs `faster-whisper` (`base.en`, CPU `int8`) with `word_timestamps=True` and `vad_filter=True`, cached thread-safely per model size.
- Optional Fireworks mode posts the WAV to `https://api.fireworks.ai/inference/v1/audio/transcriptions` (`whisper-v3-turbo`) when `FIREWORKS_API_KEY` is configured, falling back transparently to local `faster-whisper` on any error or plan restriction.
- `analyze_transcript()` flags single-word fillers (`um`, `uh`, `uhm`, `erm`, `hmm`, `ah`), isolated discourse bigrams (`you know`, `i mean`), silences longer than the threshold while preserving 80ms breath padding at speech boundaries, and false-start retakes (repeated 2+ word opening phrases within 2.5s or correction cues such as `wait`, `sorry`, `actually`, `let me redo`).
- `compute_playback_spans()` / `compute_kept_ranges()` merges overlapping enabled cuts, supports both hard-cut and fast-forward (`2x`–`3x`) silence spans, clamps bounds to `[0, duration]`, and drops micro-fragments under 50ms.

## 3. Computer-vision auto-zoom and click-marker priority (`autozoom.py`)

- `detect_auto_zoom()` samples frames sequentially via OpenCV `grab()` / `retrieve()`, downscales to 320px grayscale, computes `cv2.absdiff`, and ignores static frames (< 0.15% changed) and full-screen switches (> 45% changed).
- Dilated connected components yield a diff-weighted centroid and normalized bounding box per detection. Consecutive detections within 0.18 normalized distance group into activity windows filtered by minimum dwell duration (`1.4s`) and merged across brief pauses (`1.2s`).
- `merge_click_markers()` converts click coordinates captured by the browser recorder into manual keyframes and drops overlapping automatic detections so explicit focus cues always win.
- `evaluate_camera(t, keyframes)` evaluates cubic smoothstep easing (`3u^2 - 2u^3`) across `easeIn`, hold, and `easeOut`, clamping centers to `[0.5 / scale, 1 - 0.5 / scale]` so zoomed crops never leave the frame.

## 4. Text-Edit Director & Voiceover Studio (`director_agent.py`, `director_tools.py`, `voiceover.py`)

- **18-Tool Director (`POST /api/projects/{id}/command`):** Executes compound natural-language edits via Fireworks Nexus Auto (`model: auto`, `providers: fireworks`) open-weight tool calling, with a deterministic local parser fallback and live served-model + latency telemetry receipts.
- **Voiceover Studio (`POST /api/projects/{id}/voiceover/record`, `POST /api/projects/{id}/voiceover/elevenlabs`):** Supports browser mic narration with a chapter-synced teleprompter and smart placement (`auto` aligned to chapters on pauses, `replace` full track, or `at` chapter/playhead with 20ms crossfades), plus ElevenLabs TTS (`eleven_turbo_v2_5`).
- **Instant Voice Cloning (`POST /api/voiceover/voices/clone`, `DELETE /api/voiceover/voices/{voice_id}`):** Normalizes a recorded or uploaded audio sample (`.webm`/`.wav`/`.mp3`/`.m4a`/`.ogg`) to 16kHz mono PCM WAV, creates a custom ElevenLabs voice via `POST /v1/voices/add`, sorts cloned voices to the top of `GET /api/voiceover/voices`, and lets users select or delete cloned voices directly in the UI without persisting session API keys to disk.

## 5. Shared EDL and 60fps browser studio (`frontend/src/`)

`frontend/src/types/edl.ts` mirrors `backend/app/models.py`, while `camera.ts` and `playback.ts` port `evaluate_camera()` and `compute_playback_spans()` 1:1.

- `useEdlHistory.ts` maintains a 50-step Undo/Redo stack (`Ctrl+Z` / `Ctrl+Shift+Z`) with live preview coalescing so dragging timeline zoom handles commits as a single undo step.
- `PreviewStage.tsx` updates CSS transforms on `requestAnimationFrame`, skips cut ranges and speeds up fast-forward spans during playback, renders chapter cards and word-highlighted captions, and maps clicks on the zoomed frame back to source coordinates for Click-to-Zoom.
- `RecordModal.tsx` captures screen video via `getDisplayMedia`, mixes microphone audio through Web Audio `AudioContext` + `AnalyserNode`, and records normalized click coordinates on the live preview.
- `VoiceoverModal.tsx` pairs a chapter-synced teleprompter and mic recorder with ElevenLabs TTS, inline Instant Voice Cloning (mic sample, file upload, or promote-from-take), and cloned voice management.

## 6. Sub-pixel compositor, subtitles, and multi-preset exporter (`renderer.py`, `subtitles.py`)

To avoid integer-pixel jitter from FFmpeg `zoompan` expressions, DemoCut composites frames directly in Python and pipes raw BGR24 frames into FFmpeg:

- Pre-renders the backdrop canvas, Gaussian-blurred drop shadow, and 2x-supersampled anti-aliased rounded-corner alpha mask once per export job.
- Evaluates `evaluate_camera()` per kept frame and applies floating-point sub-pixel crops via `cv2.warpAffine`.
- Draws lower-third chapter title cards and word-highlighted caption pills via Pillow, scaled proportionally for 1080p, 720p, and 540p presets.
- Splices kept audio ranges with 15ms `acrossfade` transitions and `loudnorm=I=-16:TP=-1.5:LRA=11` for MP4 presets (`studio-1080p`, `social-720p`), pipes 12fps frames through a two-pass FFmpeg palette filter (`palettegen` / `paletteuse`) for `preview-gif`, and exports time-remapped `.SRT` and `.VTT` subtitles (`GET /api/projects/{id}/subtitles`).
