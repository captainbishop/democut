from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import wave
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Literal, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..models import (
    ChapterMarker,
    ProjectEDL,
    SourceMedia,
    TranscriptWord,
    VideoStyle,
    WaveformData,
    ZoomKeyframe,
)
from .analyzer import analyze_transcript
from .ffmpeg_utils import (
    compute_waveform_peaks,
    probe_video,
    resolve_ffmpeg,
)
from .voiceover import synthesize_elevenlabs_audio

REPO_WIDTH = 1280
REPO_HEIGHT = 720
REPO_FPS = 30
SCENE_PAUSE_SEC = 0.75
AUDIO_SAMPLE_RATE = 16000

IGNORED_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "dist",
        "build",
        "__pycache__",
        ".next",
        "target",
    }
)

EXTENSION_LANGUAGES: dict[str, str] = {
    ".py": "Python",
    ".pyi": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".swift": "Swift",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".c": "C",
    ".h": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".hpp": "C++",
    ".cxx": "C++",
    ".sh": "Shell",
    ".bash": "Shell",
    ".ps1": "PowerShell",
    ".sql": "SQL",
    ".html": "HTML",
    ".htm": "HTML",
    ".css": "CSS",
    ".scss": "CSS",
    ".vue": "Vue",
    ".svelte": "Svelte",
    ".lua": "Lua",
    ".dart": "Dart",
    ".scala": "Scala",
    ".r": "R",
}

PREFERRED_CODE_FILES = (
    "main.py",
    "app.py",
    "server.py",
    "cli.py",
    "App.tsx",
    "App.ts",
    "main.ts",
    "main.tsx",
    "index.ts",
    "index.tsx",
    "index.js",
    "main.js",
    "app.js",
    "main.go",
    "main.rs",
    "lib.rs",
    "Main.java",
    "main.c",
    "main.cpp",
)

DIR_DESCRIPTIONS = {
    "backend": "API server, renderer, and analysis services",
    "frontend": "React studio interface and playback engine",
    "src": "Application source modules",
    "app": "Application source modules",
    "tests": "Automated test suite",
    "test": "Automated test suite",
    "docs": "Documentation, diagrams, and screenshots",
    "scripts": "Development and verification tooling",
    "public": "Static assets",
    "assets": "Static assets",
    "lib": "Shared library modules",
    "components": "Reusable interface components",
    "services": "Core service modules",
}

FILE_DESCRIPTIONS = {
    "readme.md": "Project overview and setup guide",
    "requirements.txt": "Python dependencies",
    "package.json": "Frontend manifest and scripts",
    "pyproject.toml": "Python project configuration",
    "cargo.toml": "Rust crate manifest",
    "go.mod": "Go module definition",
    "makefile": "Build and task automation",
    "dockerfile": "Container build recipe",
    "license": "Project license",
    "license.md": "Project license",
    ".gitignore": "Git ignore rules",
    ".env.example": "Environment variable template",
}

_GITHUB_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)
_SHORT_REPO_RE = re.compile(
    r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?$"
)
_COMMAND_PREFIXES = (
    "pip ",
    "pip3 ",
    "python ",
    "python3 ",
    "npm ",
    "npx ",
    "yarn ",
    "pnpm ",
    "uvicorn ",
    "cargo ",
    "go ",
    "make ",
    "docker ",
    "git ",
    "poetry ",
    "bundle ",
    "rails ",
    "dotnet ",
    "gradle ",
    "mvn ",
    "./",
    ".\\",
    "bash ",
    "sh ",
    "source ",
)


@dataclass
class RepoSnapshot:
    name: str
    tagline: str
    languages: list[tuple[str, float]]
    top_entries: list[tuple[str, str, str]]
    code_path: str
    code_lines: list[str]
    quickstart_lines: list[str]
    file_count: int = 0


@dataclass(frozen=True)
class SceneSpec:
    index: int
    label: str
    title: str
    duration: float
    start: float
    pause_after: float = 0.0


# ---------------------------------------------------------------------------
# Repository inspection
# ---------------------------------------------------------------------------


def _parse_remote_url(source: str) -> str | None:
    match = _GITHUB_URL_RE.match(source.strip())
    if match:
        owner, repo = match.group(1), match.group(2)
        return f"https://github.com/{owner}/{repo}.git"
    match = _SHORT_REPO_RE.match(source.strip())
    if match:
        owner, repo = match.group(1), match.group(2)
        return f"https://github.com/{owner}/{repo}.git"
    return None


def _looks_like_path(source: str) -> bool:
    stripped = source.strip()
    if not stripped:
        return False
    if stripped.startswith(("/", "./", "../", "~", ".\\", "..\\")):
        return True
    if "\\" in stripped:
        return True
    if re.match(r"^[A-Za-z]:[\\/]", stripped):
        return True
    return False


def _clone_repo(url: str, clone_dir: Path) -> Path:
    clone_dir = Path(clone_dir)
    if clone_dir.exists():
        shutil.rmtree(clone_dir, ignore_errors=True)
    clone_dir.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "git",
        "clone",
        "--depth",
        "1",
        "--single-branch",
        url,
        str(clone_dir),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=45,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"Timed out cloning repository '{url}' after 45s") from exc
    except FileNotFoundError as exc:
        raise ValueError("git is required to clone remote repositories") from exc
    except OSError as exc:
        raise ValueError(f"Failed to run git clone: {exc}") from exc
    if proc.returncode != 0 or not clone_dir.is_dir():
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        tail = detail[-1] if detail else f"exit code {proc.returncode}"
        raise ValueError(f"Failed to clone repository '{url}': {tail}")
    return clone_dir


def _iter_repo_files(repo_root: Path) -> list[Path]:
    files: list[Path] = []
    for root, dirs, names in os.walk(repo_root):
        dirs[:] = [
            d
            for d in dirs
            if d not in IGNORED_DIRS and not d.startswith(".git")
        ]
        root_path = Path(root)
        for name in names:
            if name.startswith("."):
                continue
            files.append(root_path / name)
    return files


def _compute_languages(files: list[Path]) -> list[tuple[str, float]]:
    byte_counts: dict[str, int] = {}
    file_counts: dict[str, int] = {}
    for path in files:
        lang = EXTENSION_LANGUAGES.get(path.suffix.lower())
        if not lang:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        byte_counts[lang] = byte_counts.get(lang, 0) + max(1, size)
        file_counts[lang] = file_counts.get(lang, 0) + 1
    if not byte_counts:
        return []
    total = float(sum(byte_counts.values()))
    ranked = sorted(byte_counts.items(), key=lambda item: (-item[1], item[0]))
    languages: list[tuple[str, float]] = []
    for lang, size in ranked[:5]:
        pct = round(size / total * 100.0, 1)
        languages.append((lang, pct))
    if languages:
        drift = round(100.0 - sum(pct for _, pct in languages), 1)
        if abs(drift) >= 0.1:
            top_lang, top_pct = languages[0]
            languages[0] = (top_lang, round(max(0.1, top_pct + drift), 1))
    return languages


def _clean_markdown_line(line: str) -> str:
    text = line.strip()
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = re.sub(r"(?<!\w)[*_]([^*_]+)[*_](?!\w)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _extract_tagline(repo_root: Path, name: str) -> str:
    readme: Path | None = None
    for candidate in ("README.md", "readme.md", "README.MD", "README.rst", "README.txt"):
        path = repo_root / candidate
        if path.is_file():
            readme = path
            break
    if readme is None:
        return f"{name} is an open-source software project."

    try:
        content = readme.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return f"{name} is an open-source software project."

    in_fence = False
    for raw_line in content.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence or not stripped:
            continue
        lower = stripped.lower()
        if lower.startswith(("#", "<", "![", "[![", "---", "===", "|", ">", "- ", "* ", "1.")):
            continue
        if "shields.io" in lower or "badge" in lower or "img src" in lower:
            continue
        if re.match(r"^\[[^\]]+\]\([^)]+\)\s*$", stripped):
            continue
        cleaned = _clean_markdown_line(stripped)
        if len(cleaned) < 20 or len(cleaned.split()) < 4:
            continue
        if not re.search(r"[A-Za-z]{3}", cleaned):
            continue
        sentence = re.split(r"(?<=[.!?])\s+", cleaned)[0].strip()
        if len(sentence) > 170:
            sentence = sentence[:167].rstrip() + "..."
        return sentence
    return f"{name} is an open-source software project."


def _describe_top_entries(repo_root: Path, files: list[Path]) -> list[tuple[str, str, str]]:
    try:
        children = sorted(
            repo_root.iterdir(),
            key=lambda p: (not p.is_dir(), p.name.lower()),
        )
    except OSError:
        return []

    entries: list[tuple[str, str, str]] = []
    for child in children:
        name = child.name
        if name in IGNORED_DIRS or name.startswith("."):
            continue
        if child.is_dir():
            dir_files = [p for p in files if child in p.parents]
            desc = DIR_DESCRIPTIONS.get(
                name.lower(),
                f"{len(dir_files)} files in this module",
            )
            entries.append((name, "directory", desc))
        else:
            lower = name.lower()
            desc = FILE_DESCRIPTIONS.get(lower)
            if desc is None:
                suffix = child.suffix.lower().lstrip(".")
                desc = f"{suffix.upper()} project file" if suffix else "Project file"
            entries.append((name, child.suffix.lower().lstrip(".") or "file", desc))
        if len(entries) >= 8:
            break
    return entries


def _is_readable_code_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if len(stripped) > 110:
        return False
    if stripped.startswith(("#!", "from __future__ import", "<?xml")):
        return False
    return True


def _select_code_preview(
    repo_root: Path, files: list[Path]
) -> tuple[str, list[str]]:
    by_name: dict[str, list[Path]] = {}
    for path in files:
        if path.suffix.lower() not in EXTENSION_LANGUAGES:
            continue
        by_name.setdefault(path.name, []).append(path)

    candidates: list[Path] = []
    for preferred in PREFERRED_CODE_FILES:
        matches = by_name.get(preferred, [])
        matches = sorted(matches, key=lambda p: (len(p.relative_to(repo_root).parts), str(p)))
        candidates.extend(matches)
    if not candidates:
        code_files = [
            p for p in files if p.suffix.lower() in EXTENSION_LANGUAGES
        ]
        code_files.sort(key=lambda p: (len(p.relative_to(repo_root).parts), str(p)))
        candidates.extend(code_files)

    for candidate in candidates:
        try:
            rel = candidate.relative_to(repo_root).as_posix()
            raw_lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        if len(raw_lines) > 4000:
            continue
        readable = [line.rstrip() for line in raw_lines if _is_readable_code_line(line)]
        if len(readable) < 4:
            continue
        # Skip a leading license/comment header block when present.
        start = 0
        while start < len(readable) and readable[start].lstrip().startswith(("#", "//", "/*", "*")):
            start += 1
        selected = readable[start : start + 12]
        if len(selected) < 4:
            selected = readable[:12]
        if selected:
            return rel, selected
    return "", []


def _extract_quickstart(
    repo_root: Path, source: str, name: str
) -> list[str]:
    commands: list[str] = []

    def add(cmd: str) -> None:
        cleaned = cmd.strip()
        if not cleaned or cleaned.startswith("#"):
            return
        if len(cleaned) > 96:
            return
        if cleaned.lower().startswith("cd "):
            return
        if cleaned in commands:
            return
        commands.append(cleaned)

    readme: Path | None = None
    for candidate in ("README.md", "readme.md", "README.MD", "README.rst", "README.txt"):
        path = repo_root / candidate
        if path.is_file():
            readme = path
            break
    if readme is not None:
        try:
            lines = readme.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        in_fence = False
        for raw in lines:
            stripped = raw.strip()
            if stripped.startswith("```") or stripped.startswith("~~~"):
                in_fence = not in_fence
                continue
            if not in_fence or not stripped:
                continue
            if stripped.startswith(("#", "//", "echo ")):
                continue
            lower = stripped.lower()
            if lower.startswith(_COMMAND_PREFIXES) or re.match(
                r"^(?:\.[\\/][^\s]+|[A-Za-z0-9_.-]+[\\/][^\s]+\.(?:sh|ps1|bat|cmd))(?:\s|$)",
                stripped,
            ):
                add(stripped)
            if len(commands) >= 4:
                break

    if len(commands) < 4 and (repo_root / "package.json").is_file():
        try:
            import json

            pkg = json.loads(
                (repo_root / "package.json").read_text(encoding="utf-8", errors="replace")
            )
            scripts = pkg.get("scripts", {}) if isinstance(pkg, dict) else {}
            if isinstance(scripts, dict) and scripts:
                add("npm install")
                for script_name in ("dev", "start", "build", "test"):
                    if script_name in scripts:
                        add(f"npm run {script_name}")
                    if len(commands) >= 4:
                        break
        except Exception:
            pass

    if len(commands) < 4 and (repo_root / "requirements.txt").is_file():
        add("pip install -r requirements.txt")

    if not commands:
        remote = _parse_remote_url(source)
        if remote:
            clone_target = remote[:-4] if remote.endswith(".git") else remote
            add(f"git clone {clone_target}")
        else:
            add(f"git clone https://github.com/{name}/{name}.git")
    return commands[:4]


def _local_repos_allowed() -> bool:
    explicit = (os.environ.get("DEMOCUT_ALLOW_LOCAL_REPOS") or "").strip().lower()
    if explicit in ("1", "true", "yes"):
        return True
    if explicit in ("0", "false", "no"):
        return False
    # Hosted multi-user instances disable local filesystem paths by default.
    require_auth = (os.environ.get("DEMOCUT_REQUIRE_AUTH") or "").strip().lower()
    return require_auth not in ("1", "true", "yes")


def inspect_repo(source: str, clone_dir: Path) -> RepoSnapshot:
    """Inspect a local repository folder or public GitHub repo."""
    raw_source = (source or "").strip()
    if not raw_source:
        raise ValueError("Repository source is empty. Provide a local folder path or GitHub URL.")

    repo_root: Path | None = None
    remote_name: str | None = None
    if _local_repos_allowed():
        local_candidate = Path(raw_source).expanduser()
        if local_candidate.exists():
            if not local_candidate.is_dir():
                raise ValueError(f"Repository path '{raw_source}' is not a directory")
            repo_root = local_candidate.resolve()
        elif _looks_like_path(raw_source):
            raise ValueError(f"Repository path '{raw_source}' does not exist")
    elif _looks_like_path(raw_source):
        raise ValueError(
            "Local filesystem paths are disabled on hosted instances. "
            "Provide a public GitHub URL like https://github.com/owner/repo or owner/repo."
        )

    if repo_root is None:
        remote_url = _parse_remote_url(raw_source)
        if remote_url is None:
            raise ValueError(
                f"Unsupported repository source '{raw_source}'. "
                "Provide an existing local folder path or a GitHub URL like "
                "https://github.com/owner/repo or owner/repo."
            )
        remote_name = remote_url.rsplit("/", 1)[-1]
        if remote_name.endswith(".git"):
            remote_name = remote_name[:-4]
        repo_root = _clone_repo(remote_url, Path(clone_dir))

    name = remote_name or repo_root.name
    files = _iter_repo_files(repo_root)
    languages = _compute_languages(files)
    tagline = _extract_tagline(repo_root, name)
    top_entries = _describe_top_entries(repo_root, files)
    code_path, code_lines = _select_code_preview(repo_root, files)
    quickstart_lines = _extract_quickstart(repo_root, raw_source, name)

    return RepoSnapshot(
        name=name,
        tagline=tagline,
        languages=languages,
        top_entries=top_entries,
        code_path=code_path,
        code_lines=code_lines,
        quickstart_lines=quickstart_lines,
        file_count=len(files),
    )


# ---------------------------------------------------------------------------
# Cross-platform TTS voiceover
# ---------------------------------------------------------------------------


def _wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wf:
        rate = wf.getframerate()
        frames = wf.getnframes()
    return frames / float(rate) if rate > 0 else 0.0


def _resample_to_16k(raw_wav: Path, out_wav: Path, sample_rate: int) -> bool:
    ffmpeg = resolve_ffmpeg()
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(raw_wav),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-c:a",
        "pcm_s16le",
        str(out_wav),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    return proc.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 44


def _try_system_tts(text: str, out_wav: Path, sample_rate: int) -> bool:
    if not text:
        return False
    raw_wav = out_wav.with_name(out_wav.stem + ".tts_raw.wav")
    text_file = out_wav.with_name(out_wav.stem + ".tts.txt")
    try:
        if os.name == "nt":
            powershell = shutil.which("powershell") or shutil.which("pwsh")
            if not powershell:
                return False
            text_file.write_text(text, encoding="utf-8")
            safe_raw = str(raw_wav).replace("'", "''")
            safe_txt = str(text_file).replace("'", "''")
            script = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "$s.Rate = 1; "
                f"$s.SetOutputToWaveFile('{safe_raw}'); "
                f"$t = Get-Content -Raw -Encoding UTF8 '{safe_txt}'; "
                "$s.Speak($t); "
                "$s.Dispose();"
            )
            proc = subprocess.run(
                [powershell, "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                text=True,
                timeout=25,
            )
            if proc.returncode != 0 or not raw_wav.is_file() or raw_wav.stat().st_size <= 100:
                return False
        elif os.name == "posix" and shutil.which("say"):
            raw_wav = out_wav.with_name(out_wav.stem + ".tts_raw.aiff")
            proc = subprocess.run(
                ["say", "-o", str(raw_wav), text],
                capture_output=True,
                text=True,
                timeout=25,
            )
            if proc.returncode != 0 or not raw_wav.is_file() or raw_wav.stat().st_size <= 100:
                return False
        else:
            engine = shutil.which("espeak-ng") or shutil.which("espeak")
            if not engine:
                return False
            proc = subprocess.run(
                [engine, "-w", str(raw_wav), text],
                capture_output=True,
                text=True,
                timeout=25,
            )
            if proc.returncode != 0 or not raw_wav.is_file() or raw_wav.stat().st_size <= 100:
                return False
        if not _resample_to_16k(raw_wav, out_wav, sample_rate):
            return False
        return _wav_duration(out_wav) > 0.2
    finally:
        for tmp in (raw_wav, text_file):
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


def _write_wav_int16(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


def _fallback_speech(text: str, out_wav: Path, sample_rate: int) -> float:
    words = text.split() if text else []
    if not words:
        duration = 1.2
        words = ["ready"]
    else:
        duration = max(1.2, len(words) / 2.6 + 0.4)
    total_samples = int(round(duration * sample_rate))
    audio = np.zeros(total_samples, dtype=np.float32)
    rng = np.random.default_rng(zlib.crc32(text.encode("utf-8")) & 0xFFFFFFFF)

    speech_start = 0.18
    speech_end = max(speech_start + 0.6, duration - 0.22)
    total_weight = sum(len(w) + 1.5 for w in words)
    cursor = speech_start
    for word_index, word in enumerate(words):
        weight = len(word) + 1.5
        slot = (speech_end - speech_start) * weight / total_weight
        word_len = slot * 0.78
        syllable_count = max(1, min(4, int(round(len(word) / 2.6))))
        syl_span = word_len / syllable_count
        base_freq = 126.0 + (word_index % 6) * 8.0
        for syllable in range(syllable_count):
            syl_start = cursor + syllable * syl_span
            i0 = int(round(syl_start * sample_rate))
            i1 = min(total_samples, int(round((syl_start + syl_span * 0.85) * sample_rate)))
            if i1 - i0 < 8:
                continue
            tt = np.arange(i1 - i0, dtype=np.float32) / sample_rate
            freq = base_freq * (1.0 + 0.04 * np.sin(2.0 * math.pi * 4.0 * tt + syllable))
            phase = 2.0 * math.pi * np.cumsum(freq) / sample_rate
            tone = (
                0.58 * np.sin(phase)
                + 0.26 * np.sin(2.0 * phase)
                + 0.10 * np.sin(3.0 * phase)
            )
            noise = rng.normal(0.0, 0.04, size=i1 - i0).astype(np.float32)
            amplitude = 0.24 + 0.18 * float(rng.random())
            signal = (tone * 0.8 + noise) * amplitude
            envelope = np.ones(i1 - i0, dtype=np.float32)
            ramp = max(1, int(0.012 * sample_rate))
            edge = min(ramp, len(envelope) // 2)
            if edge > 0:
                envelope[:edge] = np.linspace(0.0, 1.0, edge, dtype=np.float32)
                envelope[-edge:] = np.linspace(1.0, 0.0, edge, dtype=np.float32)
            audio[i0:i1] += signal * envelope
        cursor += slot

    _write_wav_int16(out_wav, np.tanh(audio * 1.2) * 0.8, sample_rate)
    return _wav_duration(out_wav)


def _synthesize_scene_audio(
    text: str,
    out_wav: Path,
    sample_rate: int = AUDIO_SAMPLE_RATE,
    elevenlabs_voice_id: str | None = None,
    use_elevenlabs: bool = False,
) -> float:
    """Synthesize spoken narration to a 16kHz mono WAV; returns exact duration in seconds.

    When ``use_elevenlabs`` is enabled and an ``ELEVENLABS_API_KEY`` is
    configured, narration is synthesized with ElevenLabs TTS first (voice
    chosen via ``elevenlabs_voice_id`` or the ``ELEVENLABS_VOICE_ID`` env
    var), falling back gracefully to the local TTS chain on any error. The
    default (``use_elevenlabs=False``) never touches the network.
    """
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    text = (text or "").strip()
    if use_elevenlabs and text:
        api_key = (os.environ.get("ELEVENLABS_API_KEY") or "").strip()
        if api_key:
            voice_id = (
                (elevenlabs_voice_id or "").strip()
                or (os.environ.get("ELEVENLABS_VOICE_ID") or "").strip()
                or None
            )
            try:
                synth_wav = synthesize_elevenlabs_audio(
                    text, out_wav, voice_id=voice_id, api_key=api_key
                )
                duration = _wav_duration(synth_wav)
                if duration > 0.2:
                    return duration
            except Exception:
                pass  # fall back to local TTS below
    try:
        if _try_system_tts(text, out_wav, sample_rate):
            return _wav_duration(out_wav)
    except Exception:
        pass
    return _fallback_speech(text, out_wav, sample_rate)


# ---------------------------------------------------------------------------
# Scene video rendering (Pillow + NumPy -> FFmpeg)
# ---------------------------------------------------------------------------

_BG_TOP = (12, 16, 26)
_BG_BOTTOM = (7, 10, 16)
_PANEL = (17, 21, 28)
_PANEL_2 = (22, 27, 34)
_BORDER = (31, 41, 55)
_TEXT = (230, 237, 243)
_SUBTEXT = (201, 209, 217)
_MUTED = (139, 148, 158)
_DIM = (75, 85, 99)
_ACCENT = (99, 102, 241)
_CYAN = (121, 192, 255)
_GREEN = (63, 185, 80)
_AMBER = (210, 153, 34)
_PINK = (191, 122, 242)
_TEAL = (45, 212, 191)
_RED = (248, 113, 113)
_LANG_COLORS = (_ACCENT, _CYAN, _GREEN, _AMBER, _PINK, _TEAL, _RED)

_KEYWORDS = frozenset(
    {
        "def", "class", "return", "import", "from", "as", "if", "elif", "else",
        "for", "while", "in", "not", "and", "or", "is", "None", "True", "False",
        "try", "except", "finally", "with", "raise", "yield", "async", "await",
        "lambda", "pass", "break", "continue", "global", "nonlocal", "assert",
        "const", "let", "var", "function", "export", "default", "interface",
        "type", "enum", "new", "this", "extends", "implements", "public",
        "private", "protected", "readonly", "static", "void", "string", "number",
        "boolean", "func", "package", "struct", "map", "range", "defer", "go",
        "chan", "select", "fn", "pub", "use", "mod", "impl", "match", "mut",
        "trait", "where", "crate", "self", "super", "typeof", "instanceof",
        "switch", "case", "throw", "catch", "null", "undefined", "true", "false",
    }
)

_TOKEN_RE = re.compile(
    r"(?P<comment>#.*$|//.*$)"
    r"|(?P<string>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"
    r"|(?P<number>\b\d+(?:\.\d+)?\b)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<ws>\s+)"
    r"|(?P<punct>.)"
)


@lru_cache(maxsize=64)
def _load_font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if mono:
        names = (
            ["consolab.ttf", "consola.ttf", "DejaVuSansMono-Bold.ttf", "DejaVuSansMono.ttf", "cour.ttf"]
            if bold
            else ["consola.ttf", "DejaVuSansMono.ttf", "cour.ttf", "arial.ttf"]
        )
    else:
        names = (
            ["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"]
            if bold
            else ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"]
        )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def _ease(value: float) -> float:
    v = max(0.0, min(1.0, value))
    return v * v * (3.0 - 2.0 * v)


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: float) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    trimmed = text
    while trimmed and draw.textlength(trimmed + "…", font=font) > max_width:
        trimmed = trimmed[:-1]
    return (trimmed.rstrip() + "…") if trimmed else text[:1]


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: float,
    max_lines: int = 2,
) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
            if len(lines) >= max_lines:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    if len(lines) == max_lines:
        last = lines[-1]
        rest_index = sum(len(line.split()) for line in lines)
        if rest_index < len(words):
            lines[-1] = _fit_text(draw, last + " …", font, max_width)
    return lines


@lru_cache(maxsize=256)
def _highlight_line(line: str, path_hint: str) -> tuple[tuple[str, tuple[int, int, int]], ...]:
    segments: list[tuple[str, tuple[int, int, int]]] = []
    for match in _TOKEN_RE.finditer(line):
        kind = match.lastgroup or "punct"
        text = match.group(0)
        if kind == "comment":
            color = (106, 153, 85)
        elif kind == "string":
            color = (163, 230, 53)
        elif kind == "number":
            color = (247, 170, 90)
        elif kind == "ident":
            if text in _KEYWORDS:
                color = _PINK
            elif text[:1].isupper():
                color = _AMBER
            else:
                after = line[match.end() :]
                color = _CYAN if after.lstrip().startswith("(") else _TEXT
        else:
            color = _TEXT
        segments.append((text, color))
    return tuple(segments)


def _make_background() -> Image.Image:
    top = np.array(_BG_TOP, dtype=np.float32)
    bottom = np.array(_BG_BOTTOM, dtype=np.float32)
    ramp = np.linspace(0.0, 1.0, REPO_HEIGHT, dtype=np.float32)[:, None, None]
    arr = top[None, None, :] * (1.0 - ramp) + bottom[None, None, :] * ramp
    arr = np.broadcast_to(arr, (REPO_HEIGHT, REPO_WIDTH, 3)).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def _draw_header(draw: ImageDraw.ImageDraw, label: str, repo_name: str) -> None:
    draw.rounded_rectangle((72, 44, 78, 70), radius=3, fill=_ACCENT)
    draw.text((92, 47), label.upper(), font=_load_font(17, bold=True), fill=_MUTED)
    name_font = _load_font(16)
    width = draw.textlength(repo_name, font=name_font)
    draw.text((REPO_WIDTH - 72 - width, 48), repo_name, font=name_font, fill=_DIM)


def _draw_scene_overview(
    draw: ImageDraw.ImageDraw,
    snapshot: RepoSnapshot,
    display_name: str,
    t: float,
) -> None:
    _draw_header(draw, "01 Overview", display_name)
    appear = _ease(_clamp01(t / 0.55))
    dy = int((1.0 - appear) * 16)

    name_font = _load_font(72, bold=True)
    draw.text(
        (72, 108 + dy),
        _fit_text(draw, display_name, name_font, 1060),
        font=name_font,
        fill=_TEXT,
    )

    tagline_font = _load_font(25)
    lines = _wrap_text(draw, snapshot.tagline, tagline_font, 1080, max_lines=2)
    y = 208 + dy
    for line in lines:
        draw.text((72, y), line, font=tagline_font, fill=_SUBTEXT)
        y += 34

    section_y = max(y + 44, 330)
    draw.text((72, section_y), "LANGUAGES", font=_load_font(14, bold=True), fill=_DIM)

    bar_x0, bar_x1 = 72, REPO_WIDTH - 72
    bar_y = section_y + 28
    total_w = bar_x1 - bar_x0
    draw.rounded_rectangle((bar_x0, bar_y, bar_x1, bar_y + 24), radius=12, fill=_PANEL)

    grow = _ease(_clamp01((t - 0.15) / 1.1))
    languages = snapshot.languages[:5]
    if not languages:
        languages = [("Source", 100.0)]
    cursor = float(bar_x0)
    for index, (lang, pct) in enumerate(languages):
        color = _LANG_COLORS[index % len(_LANG_COLORS)]
        full_w = total_w * max(0.0, pct) / 100.0
        seg_w = full_w * grow
        if seg_w >= 3:
            draw.rounded_rectangle(
                (cursor, bar_y, cursor + seg_w, bar_y + 24),
                radius=6,
                fill=color,
            )
        cursor += full_w

    legend_y = bar_y + 50
    x = bar_x0
    legend_font = _load_font(18)
    for index, (lang, pct) in enumerate(languages):
        color = _LANG_COLORS[index % len(_LANG_COLORS)]
        draw.ellipse((x, legend_y + 3, x + 12, legend_y + 15), fill=color)
        label = f"{lang} {pct:g}%"
        draw.text((x + 20, legend_y), label, font=legend_font, fill=_TEXT)
        x += 20 + int(draw.textlength(label, font=legend_font)) + 34

    badge_font = _load_font(20, bold=True)
    file_count = snapshot.file_count or 0
    badge_text = (
        f"{file_count} files · {len(snapshot.languages)} languages"
        if snapshot.languages
        else f"{file_count} files"
    )
    badge_w = int(draw.textlength(badge_text, font=badge_font))
    bx, by = 72, 520
    draw.rounded_rectangle(
        (bx, by, bx + badge_w + 44, by + 46),
        radius=23,
        fill=(24, 29, 49),
        outline=_ACCENT,
        width=2,
    )
    draw.text((bx + 22, by + 11), badge_text, font=badge_font, fill=(199, 210, 254))


def _draw_scene_architecture(
    draw: ImageDraw.ImageDraw,
    snapshot: RepoSnapshot,
    display_name: str,
    t: float,
) -> None:
    _draw_header(draw, "02 Architecture", display_name)
    draw.text((72, 96), "Repository layout", font=_load_font(46, bold=True), fill=_TEXT)
    entries = snapshot.top_entries[:8]
    draw.text(
        (72, 158),
        f"{len(entries)} top-level modules and files",
        font=_load_font(20),
        fill=_MUTED,
    )

    if not entries:
        draw.text((72, 240), "No source entries detected.", font=_load_font(24), fill=_MUTED)
        return

    cols = 2
    gap = 20
    x0 = 72
    total_w = REPO_WIDTH - 144
    card_w = (total_w - gap) // cols
    y0 = 214
    rows = max(1, math.ceil(len(entries) / cols))
    avail_h = REPO_HEIGHT - y0 - 46
    card_h = min(104, (avail_h - (rows - 1) * gap) // rows)

    name_font = _load_font(22, bold=True)
    kind_font = _load_font(13, bold=True)
    desc_font = _load_font(16)
    glyph_font = _load_font(12, bold=True)

    for index, (name, kind, desc) in enumerate(entries):
        reveal = _ease(_clamp01((t - 0.12 - index * 0.07) / 0.35))
        if reveal <= 0.0:
            continue
        col = index % cols
        row = index // cols
        cx = x0 + col * (card_w + gap)
        cy = y0 + row * (card_h + gap) + int((1.0 - reveal) * 14)
        is_dir = kind.lower() in ("directory", "dir")
        accent = _ACCENT if is_dir else _CYAN

        draw.rounded_rectangle(
            (cx, cy, cx + card_w, cy + card_h),
            radius=14,
            fill=_PANEL,
            outline=_BORDER,
            width=1,
        )
        draw.rounded_rectangle((cx, cy + 10, cx + 5, cy + card_h - 10), radius=2, fill=accent)

        icon_x = cx + 22
        icon_y = cy + (card_h - 40) // 2
        draw.rounded_rectangle(
            (icon_x, icon_y, icon_x + 40, icon_y + 40),
            radius=10,
            fill=(28, 35, 51),
        )
        glyph = "DIR" if is_dir else (kind[:3].upper() or "SRC")
        glyph_w = draw.textlength(glyph, font=glyph_font)
        draw.text((icon_x + 20 - glyph_w / 2, icon_y + 13), glyph, font=glyph_font, fill=accent)

        kind_label = kind.upper()
        kind_w = draw.textlength(kind_label, font=kind_font)
        draw.text((cx + card_w - 18 - kind_w, cy + 20), kind_label, font=kind_font, fill=_DIM)

        text_x = icon_x + 56
        name_max = card_w - 56 - 22 - 18 - int(kind_w) - 14
        draw.text(
            (text_x, cy + 16),
            _fit_text(draw, name, name_font, max(60, name_max)),
            font=name_font,
            fill=_TEXT,
        )
        draw.text(
            (text_x, cy + 50),
            _fit_text(draw, desc, desc_font, card_w - 90),
            font=desc_font,
            fill=_MUTED,
        )


def _draw_scene_code(
    draw: ImageDraw.ImageDraw,
    snapshot: RepoSnapshot,
    display_name: str,
    t: float,
    duration: float,
) -> None:
    _draw_header(draw, "03 Code Walkthrough", display_name)
    x0, y0, x1, y1 = 72, 96, REPO_WIDTH - 72, REPO_HEIGHT - 44
    draw.rounded_rectangle((x0, y0, x1, y1), radius=16, fill=(15, 20, 28), outline=_BORDER, width=1)
    draw.rounded_rectangle((x0, y0, x1, y0 + 44), radius=16, fill=_PANEL_2)
    draw.rectangle((x0, y0 + 22, x1, y0 + 44), fill=_PANEL_2)
    for index, color in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
        draw.ellipse((x0 + 20 + index * 22, y0 + 15, x0 + 34 + index * 22, y0 + 29), fill=color)
    path = snapshot.code_path or "source"
    draw.text(
        (x0 + 110, y0 + 12),
        _fit_text(draw, path, _load_font(17, mono=True), x1 - x0 - 150),
        font=_load_font(17, mono=True),
        fill=_TEXT,
    )

    gutter_x = x0 + 66
    draw.line((gutter_x, y0 + 44, gutter_x, y1 - 2), fill=(28, 37, 51), width=1)

    lines = snapshot.code_lines[:12] or ["# Source preview unavailable"]
    code_font = _load_font(20, mono=True)
    num_font = _load_font(17, mono=True)
    line_h = 32
    top = y0 + 66
    text_x = x0 + 84

    # The first four lines are always drawn from frame 0 so seeking straight
    # into Chapter 3 immediately shows vivid, bright syntax-highlighted code.
    base_lines = min(4, len(lines))
    remaining_chars = sum(len(line) for line in lines[base_lines:])
    start_t = 0.0
    end_t = max(0.8, duration * 0.78)
    if remaining_chars <= 0 or t >= end_t:
        revealed = remaining_chars
    elif t <= start_t:
        revealed = 0
    else:
        revealed = int((t - start_t) / (end_t - start_t) * remaining_chars)

    budget = revealed
    cursor_x = float(text_x)
    cursor_y = float(top)
    for index, line in enumerate(lines):
        ly = top + index * line_h
        number = str(index + 1)
        num_w = draw.textlength(number, font=num_font)
        draw.text((gutter_x - 18 - num_w, ly + 3), number, font=num_font, fill=_DIM)
        if index < base_lines:
            take = len(line)
        else:
            if budget <= 0:
                continue
            take = min(budget, len(line))
            budget -= take
        x = float(text_x)
        drawn = 0
        for segment, color in _highlight_line(line, path):
            if drawn >= take:
                break
            piece = segment[: take - drawn]
            draw.text((x, ly), piece, font=code_font, fill=color)
            x += draw.textlength(piece, font=code_font)
            drawn += len(piece)
        cursor_x, cursor_y = x, float(ly)
        if index >= base_lines and take < len(line):
            break

    typing = start_t < t < end_t and budget > 0
    if typing or int(t * 2.2) % 2 == 0:
        draw.rectangle(
            (cursor_x + 2, cursor_y - 2, cursor_x + 5, cursor_y + 22),
            fill=_TEXT,
        )


def _draw_scene_quickstart(
    draw: ImageDraw.ImageDraw,
    snapshot: RepoSnapshot,
    display_name: str,
    t: float,
    duration: float,
) -> None:
    _draw_header(draw, "04 Quick Start", display_name)
    x0, y0, x1, y1 = 72, 96, REPO_WIDTH - 72, REPO_HEIGHT - 44
    draw.rounded_rectangle((x0, y0, x1, y1), radius=16, fill=(9, 13, 19), outline=_BORDER, width=1)
    draw.rounded_rectangle((x0, y0, x1, y0 + 44), radius=16, fill=_PANEL_2)
    draw.rectangle((x0, y0 + 22, x1, y0 + 44), fill=_PANEL_2)
    for index, color in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
        draw.ellipse((x0 + 20 + index * 22, y0 + 15, x0 + 34 + index * 22, y0 + 29), fill=color)
    title = f"terminal — {display_name}"
    draw.text(
        (x0 + 110, y0 + 12),
        _fit_text(draw, title, _load_font(17, mono=True), x1 - x0 - 150),
        font=_load_font(17, mono=True),
        fill=_MUTED,
    )

    commands = snapshot.quickstart_lines[:4] or ["git clone <repository-url>"]
    term_font = _load_font(23, mono=True)
    line_h = 44
    top = y0 + 76
    total_chars = sum(len(cmd) for cmd in commands)
    start_t = 0.35
    typing_budget = max(0.8, total_chars / 30.0)
    end_t = min(start_t + typing_budget, max(start_t + 0.9, duration * 0.68))
    if t <= start_t:
        revealed = 0
    elif t >= end_t:
        revealed = total_chars
    else:
        revealed = int((t - start_t) / (end_t - start_t) * total_chars)

    budget = revealed
    cursor_x = float(x0 + 30)
    cursor_y = float(top)
    for index, cmd in enumerate(commands):
        ly = top + index * line_h
        prompt = "$ "
        draw.text((x0 + 30, ly), prompt, font=term_font, fill=_GREEN)
        prompt_w = draw.textlength(prompt, font=term_font)
        px = x0 + 30 + prompt_w
        if budget <= 0:
            if index == 0:
                cursor_x, cursor_y = px, float(ly)
            continue
        take = min(budget, len(cmd))
        draw.text((px, ly), cmd[:take], font=term_font, fill=_TEXT)
        cursor_x = px + draw.textlength(cmd[:take], font=term_font)
        cursor_y = float(ly)
        budget -= take
        if take < len(cmd):
            break

    ready_at = end_t + 0.25
    if t < ready_at and (start_t <= t <= end_t or int(t * 2.2) % 2 == 0):
        draw.rectangle(
            (cursor_x + 2, cursor_y - 2, cursor_x + 5, cursor_y + 24),
            fill=_TEXT,
        )

    # Progress bar along the bottom of the terminal.
    bar_x0, bar_x1 = x0 + 30, x1 - 30
    bar_y = y1 - 34
    draw.rounded_rectangle((bar_x0, bar_y, bar_x1, bar_y + 8), radius=4, fill=(23, 31, 43))
    progress = _clamp01(revealed / max(1, total_chars))
    fill_w = int((bar_x1 - bar_x0) * progress)
    if fill_w > 4:
        draw.rounded_rectangle(
            (bar_x0, bar_y, bar_x0 + fill_w, bar_y + 8),
            radius=4,
            fill=_GREEN,
        )

    if t >= ready_at:
        pop = _ease(_clamp01((t - ready_at) / 0.4))
        if pop > 0.0:
            banner_text = "Ready — repository runs locally"
            banner_font = _load_font(23, bold=True)
            text_w = draw.textlength(banner_text, font=banner_font)
            bw = int(text_w) + 82 + 30
            bh = 68
            bx = (REPO_WIDTH - bw) // 2
            by = y1 - 118
            draw.rounded_rectangle(
                (bx, by, bx + bw, by + bh),
                radius=18,
                fill=(17, 26, 22),
                outline=_GREEN,
                width=2,
            )
            cx, cy = bx + 48, by + bh // 2
            draw.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=_GREEN)
            draw.line((cx - 7, cy, cx - 1, cy + 6), fill=(11, 15, 23), width=4)
            draw.line((cx - 1, cy + 6, cx + 8, cy - 6), fill=(11, 15, 23), width=4)
            draw.text((bx + 82, by + 18), banner_text, font=banner_font, fill=_TEXT)


def _normalize_scene_specs(
    scene_specs: Sequence[SceneSpec | dict],
) -> list[SceneSpec]:
    normalized: list[SceneSpec] = []
    for index, spec in enumerate(scene_specs):
        if isinstance(spec, SceneSpec):
            normalized.append(spec)
            continue
        if isinstance(spec, dict):
            normalized.append(
                SceneSpec(
                    index=int(spec.get("index", index)),
                    label=str(spec.get("label", f"0{index + 1} Scene")),
                    title=str(spec.get("title", spec.get("label", f"Scene {index + 1}"))),
                    duration=float(spec.get("duration", 4.0)),
                    start=float(spec.get("start", 0.0)),
                    pause_after=float(spec.get("pause_after", 0.0)),
                )
            )
            continue
        raise ValueError(f"Unsupported scene spec: {spec!r}")
    if not normalized:
        raise ValueError("scene_specs must not be empty")
    return normalized


def _render_repo_video(
    snapshot: RepoSnapshot,
    scene_specs: Sequence[SceneSpec | dict],
    audio_wav: Path,
    output_mp4: Path,
) -> None:
    """Render 4 editorial scenes with Pillow and pipe raw frames to FFmpeg."""
    specs = _normalize_scene_specs(scene_specs)
    audio_wav = Path(audio_wav)
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = resolve_ffmpeg()

    display_name = snapshot.name or "Repository"
    total_duration = sum(spec.duration + spec.pause_after for spec in specs)
    if total_duration <= 0.0:
        total_duration = 1.0

    temp_video = output_mp4.with_name(f"{output_mp4.stem}.tmp{output_mp4.suffix}")
    stderr_file = tempfile.TemporaryFile(mode="w+b")
    proc: subprocess.Popen[bytes] | None = None
    try:
        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{REPO_WIDTH}x{REPO_HEIGHT}",
            "-r",
            str(REPO_FPS),
            "-i",
            "pipe:0",
            "-i",
            str(audio_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            "-shortest",
            str(temp_video),
        ]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=stderr_file,
        )
        assert proc.stdin is not None

        background = _make_background()
        total_frames = max(1, int(round(total_duration * REPO_FPS)))
        scene_starts = [spec.start for spec in specs]
        if any(start <= 0.0 for start in scene_starts[1:]):
            cursor = 0.0
            scene_starts = []
            for spec in specs:
                scene_starts.append(cursor)
                cursor += spec.duration + spec.pause_after

        for frame_index in range(total_frames):
            t = frame_index / float(REPO_FPS)
            scene_index = len(specs) - 1
            for idx, spec in enumerate(specs):
                window_end = scene_starts[idx] + spec.duration + spec.pause_after
                if idx == len(specs) - 1 or t < window_end:
                    scene_index = idx
                    break
            spec = specs[scene_index]
            local_t = t - scene_starts[scene_index]
            if local_t > spec.duration:
                local_t = spec.duration
            if local_t < 0.0:
                local_t = 0.0

            frame = background.copy()
            draw = ImageDraw.Draw(frame)
            if scene_index == 0:
                _draw_scene_overview(draw, snapshot, display_name, local_t)
            elif scene_index == 1:
                _draw_scene_architecture(draw, snapshot, display_name, local_t)
            elif scene_index == 2:
                _draw_scene_code(draw, snapshot, display_name, local_t, spec.duration)
            else:
                _draw_scene_quickstart(draw, snapshot, display_name, local_t, spec.duration)

            proc.stdin.write(np.asarray(frame, dtype=np.uint8).tobytes())

        proc.stdin.close()
        returncode = proc.wait()
        if returncode != 0:
            stderr_file.seek(0)
            tail = stderr_file.read()[-1200:].decode("utf-8", errors="replace")
            raise RuntimeError(f"FFmpeg repo video render failed ({returncode}): {tail}")
        temp_video.replace(output_mp4)
    finally:
        stderr_file.close()
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        if temp_video.exists():
            try:
                temp_video.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Project assembly
# ---------------------------------------------------------------------------


def _combine_scene_audio(
    scene_wavs: Sequence[Path],
    durations: Sequence[float],
    output_wav: Path,
    pause_sec: float = SCENE_PAUSE_SEC,
    sample_rate: int = AUDIO_SAMPLE_RATE,
) -> float:
    pause_samples = int(round(pause_sec * sample_rate))
    chunks: list[np.ndarray] = []
    for index, wav_path in enumerate(scene_wavs):
        with wave.open(str(wav_path), "rb") as wf:
            raw = wf.readframes(wf.getnframes())
        chunks.append(np.frombuffer(raw, dtype=np.int16).copy())
        if index < len(scene_wavs) - 1:
            chunks.append(np.zeros(pause_samples, dtype=np.int16))
    combined = np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.int16)
    with wave.open(str(output_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(combined.tobytes())
    return len(combined) / float(sample_rate)


def _build_narrations(
    snapshot: RepoSnapshot, display_name: str
) -> list[str]:
    tagline = snapshot.tagline.strip().rstrip(".")
    if not tagline:
        tagline = "an open-source software project"
    lang_names = [lang for lang, _ in snapshot.languages[:2]]
    if len(lang_names) >= 2:
        lang_phrase = f"{lang_names[0]} and {lang_names[1]}"
    elif lang_names:
        lang_phrase = lang_names[0]
    else:
        lang_phrase = "source code"
    file_phrase = (
        f"Across {snapshot.file_count} files, the codebase is built mainly with {lang_phrase}."
        if snapshot.file_count
        else f"The codebase is built mainly with {lang_phrase}."
    )

    entry_names = [name for name, _, _ in snapshot.top_entries[:4]]
    if entry_names:
        joined = ", ".join(entry_names[:-1]) + f" and {entry_names[-1]}" if len(entry_names) > 1 else entry_names[0]
        architecture = (
            f"The repository layout centers on {joined}. "
            "Each area stays focused, so contributors can find and extend modules quickly."
        )
    else:
        architecture = (
            "The repository keeps its modules small and focused, "
            "so contributors can find and extend code quickly."
        )

    code_path = snapshot.code_path or "the primary source file"
    line_count = max(1, len(snapshot.code_lines))
    code_script = (
        f"This is {code_path}. These {line_count} lines highlight the primary "
        "entry points that connect the application together."
    )

    commands = snapshot.quickstart_lines[:2]
    if len(commands) >= 2:
        quick = (
            f"To run it locally, start with {commands[0]}, then {commands[1]}. "
            f"That is {display_name}, ready to run locally."
        )
    elif commands:
        quick = (
            f"To run it locally, start with {commands[0]}. "
            f"That is {display_name}, ready to run locally."
        )
    else:
        quick = (
            f"Clone the repository and launch {display_name} locally. "
            f"That is {display_name}, ready to run locally."
        )

    overview = f"Meet {display_name}. {tagline}. {file_phrase}"
    return [overview, architecture, code_script, quick]


def _word_timings(text: str, start: float, end: float) -> list[tuple[str, float, float]]:
    tokens = text.split()
    if not tokens:
        return []
    span = max(0.0, end - start)
    margin = min(0.1, span * 0.05)
    w_start = start + margin
    w_end = end - margin
    if w_end <= w_start:
        w_start, w_end = start, end
    weights = [
        len(token) + 1.5 + (1.0 if token[-1] in ".,;:!?" else 0.0)
        for token in tokens
    ]
    total_weight = sum(weights)
    available = w_end - w_start
    cursor = w_start
    timings: list[tuple[str, float, float]] = []
    for token, weight in zip(tokens, weights):
        slot = available * weight / total_weight
        word_dur = slot * 0.86
        word_start = round(cursor, 3)
        word_end = round(min(w_end, cursor + word_dur), 3)
        if word_end <= word_start:
            word_end = round(min(w_end, word_start + 0.05), 3)
        timings.append((token, word_start, word_end))
        cursor += slot
    return timings


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower()
    return slug or "repo"


def create_repo_demo_project(
    data_dir: Path,
    repo_url: str,
    title: str | None = None,
    backdrop: Literal["midnight-indigo", "ember-slate", "emerald-dusk", "clean-dark"] = "midnight-indigo",
    mode: Literal["walkthrough", "product", "technical"] = "product",
    use_fireworks: bool = True,
    use_elevenlabs: bool = False,
    elevenlabs_voice_id: str | None = None,
    live_url: str | None = None,
    target_duration_sec: int = 60,
    progress: Callable[[str, float, str], None] | None = None,
    format: Literal["film", "tour"] = "film",
    narration: bool | None = None,
) -> ProjectEDL:
    """Inspect a repository (or live app URL) and generate a ready-to-edit demo project.

    ``target_duration_sec`` sets the length a walkthrough aims for. ``progress``
    receives a stage name, a fraction from 0 to 1 and a message as work moves on.
    """

    def report(stage: str, fraction: float, message: str) -> None:
        if progress is not None:
            progress(stage, fraction, message)

    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    project_id = uuid.uuid4().hex[:12]
    proj_dir = data_dir / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    clone_temp = Path(tempfile.mkdtemp(prefix="democut-repo-"))

    try:
        from .live_capture import (
            build_live_walkthrough_project,
            is_direct_web_url,
            try_build_repo_walkthrough,
        )

        # Direct non-GitHub web URL: record a real interactive browser walkthrough immediately.
        if is_direct_web_url(repo_url):
            return build_live_walkthrough_project(
                proj_dir,
                project_id,
                repo_url.strip(),
                display_name=title,
                backdrop=backdrop,
                use_fireworks=use_fireworks,
                use_elevenlabs=use_elevenlabs,
                elevenlabs_voice_id=elevenlabs_voice_id,
                allow_local=False,
                target_duration_sec=target_duration_sec,
                progress=progress,
                format=format,
                narration=narration,
            )

        report("inspecting", 0.03, "Reading the repository")
        snapshot = inspect_repo(repo_url, clone_temp / "repo")
        local_candidate = Path(repo_url.strip()).expanduser()
        repo_root = (
            local_candidate.resolve()
            if _local_repos_allowed() and local_candidate.exists()
            else clone_temp / "repo"
        )

        if mode == "walkthrough":
            walkthrough = try_build_repo_walkthrough(
                proj_dir,
                project_id,
                repo_root,
                snapshot,
                repo_url,
                title,
                backdrop,
                explicit_live_url=live_url,
                use_fireworks=use_fireworks,
                use_elevenlabs=use_elevenlabs,
                elevenlabs_voice_id=elevenlabs_voice_id,
                target_duration_sec=target_duration_sec,
                progress=progress,
                format=format,
                narration=narration,
            )
            if walkthrough is not None:
                return walkthrough
            report("building", 0.3, "No live site found for this repo, building a Slides demo instead")
            # Fall back to offline Product Demo when the repo has no live site or static web app.
            from .product_demo import build_product_demo_project

            return build_product_demo_project(
                proj_dir,
                project_id,
                repo_root,
                snapshot,
                repo_url,
                title,
                backdrop,
                use_fireworks=use_fireworks,
                use_elevenlabs=use_elevenlabs,
                elevenlabs_voice_id=elevenlabs_voice_id,
            )

        if mode == "product":
            from .product_demo import build_product_demo_project

            report("building", 0.3, "Building the product demo")

            return build_product_demo_project(
                proj_dir,
                project_id,
                repo_root,
                snapshot,
                repo_url,
                title,
                backdrop,
                use_fireworks=use_fireworks,
                use_elevenlabs=use_elevenlabs,
                elevenlabs_voice_id=elevenlabs_voice_id,
            )
        report("building", 0.3, "Building the code tour")
        display_name = (title or "").strip() or snapshot.name
        narrations = _build_narrations(snapshot, display_name)

        scene_wavs: list[Path] = []
        durations: list[float] = []
        for index, narration in enumerate(narrations):
            scene_wav = proj_dir / f"scene_{index}.wav"
            duration = _synthesize_scene_audio(
                narration,
                scene_wav,
                AUDIO_SAMPLE_RATE,
                elevenlabs_voice_id=elevenlabs_voice_id,
                use_elevenlabs=use_elevenlabs,
            )
            scene_wavs.append(scene_wav)
            durations.append(duration)

        combined_wav = proj_dir / "audio.wav"
        total_audio = _combine_scene_audio(scene_wavs, durations, combined_wav)

        scene_titles = ("Overview", "Architecture", "Code Walkthrough", "Quick Start")
        scene_labels = tuple(
            f"0{index + 1} {title}" for index, title in enumerate(scene_titles)
        )
        scene_specs: list[SceneSpec] = []
        scene_starts: list[float] = []
        cursor = 0.0
        for index in range(4):
            pause = SCENE_PAUSE_SEC if index < 3 else 0.0
            scene_starts.append(round(cursor, 4))
            scene_specs.append(
                SceneSpec(
                    index=index,
                    label=scene_labels[index],
                    title=scene_titles[index],
                    duration=durations[index],
                    start=round(cursor, 4),
                    pause_after=pause,
                )
            )
            cursor += durations[index] + pause
        total_duration = round(cursor, 4)

        normalized_path = proj_dir / "normalized.mp4"
        _render_repo_video(snapshot, scene_specs, combined_wav, normalized_path)
        probe = probe_video(normalized_path)
        video_duration = probe.duration if probe.duration > 0 else total_audio

        raw_words: list[tuple[str, float, float]] = []
        for index, narration in enumerate(narrations):
            scene_start = scene_starts[index]
            scene_end = scene_start + durations[index]
            raw_words.extend(_word_timings(narration, scene_start, scene_end))
        words = [
            TranscriptWord(
                id=f"w_{index}",
                text=token,
                start=max(0.0, min(start, video_duration)),
                end=max(0.0, min(end, video_duration)),
                confidence=0.97,
            )
            for index, (token, start, end) in enumerate(raw_words)
        ]
        analyzed_words, cuts = analyze_transcript(
            words, video_duration, silence_threshold=0.6, scripted=True
        )

        chapters = [
            ChapterMarker(
                id=f"ch_{index}",
                time=round(min(scene_starts[index], max(0.0, video_duration - 0.1)), 3),
                title=scene_titles[index],
                durationSec=2.6,
            )
            for index in range(4)
        ]

        def _zoom_window(scene_index: int) -> tuple[float, float]:
            start = scene_starts[scene_index] + 0.15
            end = scene_starts[scene_index] + durations[scene_index] - 0.05
            start = max(0.0, min(start, max(0.0, video_duration - 0.3)))
            end = max(start + 0.2, min(end, video_duration))
            return round(start, 3), round(end, 3)

        code_start, code_end = _zoom_window(2)
        quick_start, quick_end = _zoom_window(3)
        zoom_keyframes = [
            ZoomKeyframe(
                id="zoom_code",
                start=code_start,
                end=code_end,
                targetX=0.5,
                targetY=0.54,
                scale=1.42,
                easeIn=0.45,
                easeOut=0.45,
                source="auto",
                enabled=True,
            ),
            ZoomKeyframe(
                id="zoom_terminal",
                start=quick_start,
                end=quick_end,
                targetX=0.5,
                targetY=0.54,
                scale=1.32,
                easeIn=0.45,
                easeOut=0.45,
                source="auto",
                enabled=True,
            ),
        ]

        peaks = compute_waveform_peaks(combined_wav, samples_per_second=20)
        edl = ProjectEDL(
            projectId=project_id,
            source=SourceMedia(
                filename=f"{snapshot.name}-demo.mp4",
                width=probe.width,
                height=probe.height,
                fps=probe.fps,
                duration=video_duration,
                hasAudio=probe.has_audio,
                mediaUrl=f"/media/{project_id}/normalized.mp4",
            ),
            words=analyzed_words,
            cuts=cuts,
            zoomKeyframes=zoom_keyframes,
            chapters=chapters,
            waveform=WaveformData(samplesPerSecond=20, peaks=peaks),
            style=VideoStyle(backdrop=backdrop),
            status="ready",
        )
        (proj_dir / "edl.json").write_text(
            edl.model_dump_json(indent=2), encoding="utf-8"
        )
        return edl
    except Exception:
        shutil.rmtree(proj_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(clone_temp, ignore_errors=True)
        for leftover in proj_dir.glob("scene_*.wav"):
            try:
                leftover.unlink()
            except OSError:
                pass
