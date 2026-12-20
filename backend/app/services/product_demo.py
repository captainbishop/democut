from __future__ import annotations

import json
import math
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Callable, Sequence
from urllib.parse import unquote

import cv2
import httpx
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
from .repo_demo import (
    AUDIO_SAMPLE_RATE,
    REPO_FPS,
    REPO_HEIGHT,
    REPO_WIDTH,
    SCENE_PAUSE_SEC,
    RepoSnapshot,
    SceneSpec,
    _combine_scene_audio,
    _synthesize_scene_audio,
    _word_timings,
)

FIREWORKS_CHAT_URL = "https://api.fireworks.ai/inference/v1/chat/completions"
DEFAULT_FIREWORKS_MODEL = "auto"
FIREWORKS_PRODUCT_MODEL = (
    os.environ.get("FIREWORKS_PRODUCT_MODEL") or DEFAULT_FIREWORKS_MODEL
)
FIREWORKS_TIMEOUT_SEC = 18.0


def _nexus_providers_header(model: str) -> str | None:
    """Resolve the x-nexus-providers value, keeping Nexus Auto open-weight."""
    providers = os.environ.get("FIREWORKS_NEXUS_PROVIDERS")
    if providers is not None:
        return providers or None
    return "fireworks" if model == DEFAULT_FIREWORKS_MODEL else None

PRODUCT_CHAPTERS = (
    "The Problem",
    "Product Tour",
    "In Action",
    "Built to Ship",
    "Try It Now",
)

RASTER_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
SCREENSHOT_DIRS = ("docs", "screenshots", "assets", "images")
SCREENSHOT_EXCLUDE_WORDS = ("banner", "logo", "icon", "badge", "architecture")

# Editorial flat-matte dark palette
_BG = (9, 9, 11)          # #09090b
_CARD = (17, 17, 20)      # #111114
_BORDER = (39, 39, 42)    # #27272a
_TEXT = (250, 250, 250)   # #fafafa
_BODY = (161, 161, 170)   # #a1a1aa
_MUTED = (113, 113, 122)
_DIM = (63, 63, 70)
_ACCENT = (99, 102, 241)  # #6366f1
_ACCENT_SOFT = (129, 140, 248)
_GREEN = (74, 222, 128)


@dataclass
class RepoScreenshot:
    path: Path
    caption: str
    width: int
    height: int


@dataclass
class ProductBeat:
    chapter: str
    headline: str
    callout: str
    narration: str


@dataclass
class ProductBrief:
    name: str
    display_name: str
    repo_slug: str
    problem_hook: str
    features: list[tuple[str, str]]
    screenshots: list[RepoScreenshot]
    proof_stats: list[tuple[str, str]]
    live_url: str | None
    quickstart_cmd: str


# ---------------------------------------------------------------------------
# README / repository extraction
# ---------------------------------------------------------------------------


def _find_readme(repo_root: Path) -> Path | None:
    for candidate in ("README.md", "readme.md", "README.MD", "README.rst", "README.txt"):
        path = repo_root / candidate
        if path.is_file():
            return path
    return None


def _read_readme(repo_root: Path) -> str:
    readme = _find_readme(repo_root)
    if readme is None:
        return ""
    try:
        return readme.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _clean_md(text: str) -> str:
    value = text.strip()
    value = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"<[^>]+>", "", value)
    value = value.replace("**", "").replace("__", "").replace("`", "")
    value = re.sub(r"(?<!\w)[*_]([^*_]+)[*_](?!\w)", r"\1", value)
    return re.sub(r"\s+", " ", value).strip()


def _extract_display_name(readme_text: str, repo_name: str) -> str:
    in_fence = False
    for raw_line in readme_text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^#\s+(.+?)\s*#*\s*$", stripped)
        if match:
            title = _clean_md(match.group(1))
            if title:
                return title
    humanized = re.sub(r"[-_]+", " ", repo_name or "Project").strip()
    return humanized.title() or "Project"


def _extract_repo_slug(source_input: str, repo_root: Path, repo_name: str) -> str:
    raw = (source_input or "").strip()
    local = Path(raw).expanduser() if raw else None
    is_local = bool(local is not None and local.exists())

    if raw and not is_local:
        match = re.match(
            r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$",
            raw,
            re.IGNORECASE,
        )
        if match:
            return f"{match.group(1)}/{match.group(2)}"
        short = re.match(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?$", raw)
        if short:
            return f"{short.group(1)}/{short.group(2)}"

    git_config = repo_root / ".git" / "config"
    if git_config.is_file():
        try:
            config_text = git_config.read_text(encoding="utf-8", errors="replace")
        except OSError:
            config_text = ""
        match = re.search(
            r"github\.com[:/]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:\s|$)",
            config_text,
            re.IGNORECASE,
        )
        if match:
            return f"{match.group(1)}/{match.group(2)}"

    return repo_name


def _looks_robotic_hook(text: str) -> bool:
    lower = text.strip().lower()
    return lower.startswith(
        ("repo is ", "this repo is ", "the repo is ", "repository is ", "this repository is ")
    )


def _clean_hook_text(text: str) -> str:
    value = text.strip()
    if _looks_robotic_hook(value):
        value = re.sub(r"^(?:this\s+|the\s+)?repo(?:sitory)?\s+is\s+", "", value, flags=re.I)
        if value:
            value = value[0].upper() + value[1:]
    return value


def _truncate_hook(cleaned: str, limit: int = 160) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    picked: list[str] = []
    length = 0
    for sentence in sentences[:2]:
        sentence = sentence.strip()
        if not sentence:
            continue
        projected = length + len(sentence) + (1 if picked else 0)
        if projected > limit:
            break
        picked.append(sentence)
        length = projected
    if picked:
        return _clean_hook_text(" ".join(picked))
    if len(cleaned) > limit:
        cut = cleaned[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
        return _clean_hook_text(cut + "…")
    return _clean_hook_text(cleaned)


def _extract_problem_hook(readme_text: str, snapshot: RepoSnapshot, display_name: str) -> str:
    in_fence = False
    for raw_line in readme_lines(readme_text):
        stripped = raw_line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence or not stripped:
            continue
        lower = stripped.lower()
        if lower.startswith(
            ("#", "<", "![", "[![", "---", "===", "|", ">", "- ", "* ", "1.", "+ ")
        ):
            continue
        if "shields.io" in lower or "badge" in lower or "img src" in lower:
            continue
        if re.match(r"^\[[^\]]+\]\([^)]+\)\s*$", stripped):
            continue
        if stripped.count("](") >= 2 and "·" in stripped:
            continue
        if lower.startswith(("table of contents", "contents", "quick links")):
            continue
        cleaned = _clean_md(stripped)
        if len(cleaned) < 20 or len(cleaned.split()) < 4:
            continue
        if not re.search(r"[A-Za-z]{3}", cleaned):
            continue
        # A line like "Live app: https://..." points to the product without describing it.
        prose = re.sub(r"https?://\S+", "", cleaned).strip(" :-")
        if len(prose.split()) < 4:
            continue
        hook = _truncate_hook(cleaned)
        if hook and not _looks_robotic_hook(hook):
            return hook

    tagline = _clean_hook_text((snapshot.tagline or "").strip())
    if tagline and len(tagline) >= 20 and not _looks_robotic_hook(tagline):
        return _truncate_hook(tagline)
    return f"{display_name} turns a real workflow into something fast, clear, and shareable."


def readme_lines(readme_text: str) -> list[str]:
    return readme_text.splitlines()


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _extract_features(
    readme_text: str, snapshot: RepoSnapshot, display_name: str, hook: str
) -> list[tuple[str, str]]:
    features: list[tuple[str, str]] = []
    lines = readme_text.splitlines()

    # 1. Markdown tables (prefer the first feature-like table).
    index = 0
    while index < len(lines) - 1 and len(features) < 4:
        current = lines[index].strip()
        following = lines[index + 1].strip() if index + 1 < len(lines) else ""
        if current.startswith("|") and re.match(r"^\|?\s*:?-{2,}", following):
            header = " ".join(_split_table_row(current)).lower()
            skip_table = any(
                word in header for word in ("technology", "stack", "path", "license", "version")
            )
            cursor = index + 2
            if not skip_table:
                while cursor < len(lines) and lines[cursor].strip().startswith("|"):
                    cells = _split_table_row(lines[cursor])
                    if len(cells) >= 2:
                        title = _clean_md(cells[0])
                        detail = _clean_md(" ".join(cells[1:]))
                        if title and detail and len(detail) >= 8:
                            if len(detail) > 180:
                                detail = detail[:177].rstrip() + "…"
                            features.append((title, detail))
                    cursor += 1
                    if len(features) >= 4:
                        break
            else:
                while cursor < len(lines) and lines[cursor].strip().startswith("|"):
                    cursor += 1
            index = cursor
            continue
        index += 1

    # 2. Bullet sections with bold titles.
    if len(features) < 4:
        for raw_line in lines:
            if len(features) >= 4:
                break
            match = re.match(
                r"^\s*[-*+]\s+\*\*(.+?)\*\*\s*[—–:\-]\s*(.+)$", raw_line.strip()
            )
            if not match:
                continue
            title = _clean_md(match.group(1))
            detail = _clean_md(match.group(2))
            if not title or len(detail) < 8:
                continue
            if any(title.lower() == existing.lower() for existing, _ in features):
                continue
            if len(detail) > 180:
                detail = detail[:177].rstrip() + "…"
            features.append((title, detail))

    # 3. Fallback to repository structure and language stack.
    if not features:
        entries = [
            entry for entry in snapshot.top_entries if entry[1].lower() in ("directory", "dir")
        ] or list(snapshot.top_entries)
        for name, kind, desc in entries[:3]:
            label = name if any(ch.isupper() for ch in name) else name.replace("-", " ").title()
            features.append((label, desc))
        if snapshot.languages and len(features) < 4:
            top_langs = [lang for lang, _ in snapshot.languages[:3]]
            features.append(
                (
                    f"Built with {top_langs[0]}",
                    f"Core stack across the codebase: {', '.join(top_langs)}.",
                )
            )
    if not features:
        features.append((display_name, hook))
    return features[:4]


def _is_excluded_image_name(name: str) -> bool:
    lower = name.lower()
    return any(word in lower for word in SCREENSHOT_EXCLUDE_WORDS)


def _humanize_caption(stem: str) -> str:
    key = re.sub(r"[-_\s]+", " ", stem).strip().lower()
    known = {
        "studio": "Studio Workspace",
        "landing": "Landing Page",
        "export": "Export Workspace",
        "dashboard": "Dashboard Overview",
        "home": "Home Page",
        "editor": "Editor Workspace",
        "settings": "Settings Panel",
    }
    if key in known:
        return known[key]
    return re.sub(r"\s+", " ", key).title() or "Product Screenshot"


_TRAILING_CONNECTORS = re.compile(r"\s+(?:and|or|with|of|to|for|the|a|an|in|on)$", re.IGNORECASE)


def _clause_cut(text: str, limit: int) -> str:
    """Shorten text at a natural clause boundary instead of mid-phrase."""
    for sep in (" showing ", " with ", " featuring ", " for ", ", ", " ("):
        idx = text.find(sep)
        if 12 <= idx <= limit:
            return text[:idx].rstrip(" ,;:-")
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    while True:
        trimmed = _TRAILING_CONNECTORS.sub("", cut)
        if trimmed == cut:
            break
        cut = trimmed
    return cut


def _clean_caption(alt: str, path: Path) -> str:
    cleaned = _clean_md(alt or "")
    if cleaned:
        cleaned = re.sub(r"^(?:screenshot|image|figure)\s*(?:of|:)?\s*", "", cleaned, flags=re.I)
        if len(cleaned) > 70:
            cleaned = _clause_cut(cleaned, 70)
        if cleaned:
            return cleaned
    return _humanize_caption(path.stem)


_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+[^)]*)?\)")
_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_SRC_ATTR_RE = re.compile(r"""src\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_ALT_ATTR_RE = re.compile(r"""alt\s*=\s*["']([^"']*)["']""", re.IGNORECASE)


def _readme_image_refs(readme_text: str) -> list[tuple[str, str]]:
    refs: list[tuple[int, str, str]] = []
    for match in _MD_IMAGE_RE.finditer(readme_text):
        refs.append((match.start(), match.group(1), match.group(2)))
    for tag_match in _IMG_TAG_RE.finditer(readme_text):
        tag = tag_match.group(0)
        src_match = _SRC_ATTR_RE.search(tag)
        if not src_match:
            continue
        alt_match = _ALT_ATTR_RE.search(tag)
        refs.append(
            (
                tag_match.start(),
                alt_match.group(1) if alt_match else "",
                src_match.group(1),
            )
        )
    refs.sort(key=lambda item: item[0])
    return [(alt, src) for _, alt, src in refs]


def _candidate_screenshot(
    raw_src: str, alt: str, repo_root: Path, seen: set[Path]
) -> RepoScreenshot | None:
    src = (raw_src or "").strip()
    if not src:
        return None
    lower = src.lower()
    if lower.startswith(("http://", "https://", "data:", "//")):
        return None
    src = unquote(src).split("#", 1)[0].split("?", 1)[0]
    if not src:
        return None
    if src.lower().startswith(("http://", "https://", "data:", "//")):
        return None
    rel = src.lstrip("./\\")
    if not rel:
        return None
    path = (repo_root / rel).resolve()
    try:
        path.relative_to(repo_root.resolve())
    except ValueError:
        return None
    if path in seen or not path.is_file():
        return None
    if path.suffix.lower() not in RASTER_EXTENSIONS:
        return None
    if _is_excluded_image_name(path.name):
        return None
    try:
        with Image.open(path) as img:
            width, height = img.size
    except Exception:
        return None
    if width <= 0 or height <= 0:
        return None
    if width / float(height) > 2.4:
        return None
    if width < 400 or height < 250:
        return None
    seen.add(path)
    return RepoScreenshot(
        path=path,
        caption=_clean_caption(alt, path),
        width=width,
        height=height,
    )


def _extract_screenshots(readme_text: str, repo_root: Path) -> list[RepoScreenshot]:
    screenshots: list[RepoScreenshot] = []
    seen: set[Path] = set()

    for alt, src in _readme_image_refs(readme_text):
        shot = _candidate_screenshot(src, alt, repo_root, seen)
        if shot is not None:
            screenshots.append(shot)
        if len(screenshots) >= 4:
            return screenshots

    for dirname in SCREENSHOT_DIRS:
        directory = repo_root / dirname
        if not directory.is_dir():
            continue
        try:
            files = sorted(
                (p for p in directory.rglob("*") if p.is_file()),
                key=lambda p: p.relative_to(repo_root).as_posix().lower(),
            )
        except OSError:
            continue
        for path in files:
            if len(screenshots) >= 4:
                return screenshots
            if path.suffix.lower() not in RASTER_EXTENSIONS:
                continue
            rel = path.relative_to(repo_root).as_posix()
            shot = _candidate_screenshot(rel, "", repo_root, seen)
            if shot is not None:
                screenshots.append(shot)

    return screenshots


def _extract_live_url(readme_text: str) -> str | None:
    skip_hosts = (
        "github.com",
        "www.github.com",
        "shields.io",
        "img.shields.io",
        "badgen.net",
        "badge.fury.io",
        "codecov.io",
        "travis-ci",
        "circleci.com",
        "api.fireworks.ai",
        "pypi.org",
        "npmjs.com",
        "discord.gg",
        "discord.com",
    )
    for match in re.finditer(r"https://[^\s\)\]\"'<>]+", readme_text):
        url = match.group(0).rstrip(".,;:!?")
        lower = url.lower()
        if any(host in lower for host in skip_hosts):
            continue
        if "localhost" in lower or "127.0.0.1" in lower:
            continue
        if "badge" in lower:
            continue
        return url
    return None


def _detect_license(repo_root: Path, readme_text: str) -> str | None:
    candidates = []
    for name in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"):
        path = repo_root / name
        if path.is_file():
            try:
                candidates.append(path.read_text(encoding="utf-8", errors="replace")[:4000])
            except OSError:
                pass
    candidates.append(readme_text[:8000])
    joined = "\n".join(candidates).lower()
    if "mit license" in joined or re.search(r"license[-_ ]mit\b", joined):
        return "MIT"
    if "apache license" in joined or "apache-2.0" in joined:
        return "Apache 2.0"
    if "gnu general public license" in joined or "gpl-3" in joined:
        return "GPL"
    if "bsd" in joined and "license" in joined:
        return "BSD"
    if "mozilla public license" in joined:
        return "MPL 2.0"
    if "isc license" in joined:
        return "ISC"
    if "unlicense" in joined:
        return "Unlicense"
    return None


def _extract_proof_stats(
    repo_root: Path,
    readme_text: str,
    snapshot: RepoSnapshot,
    screenshots: Sequence[RepoScreenshot],
) -> list[tuple[str, str]]:
    stats: list[tuple[str, str]] = []

    test_count: str | None = None
    patterns = (
        r"Tests-(\d+)",
        r"(\d+)\s+passing\s+tests?",
        r"(\d+)\s+(?:pytest|vitest|unit|integration)?\s*tests?\b",
    )
    for pattern in patterns:
        match = re.search(pattern, readme_text, re.IGNORECASE)
        if match:
            test_count = match.group(1)
            break
    if test_count:
        stats.append((test_count, "passing tests"))

    if snapshot.languages:
        top = [lang for lang, _ in snapshot.languages[:2]]
        stats.append((" + ".join(top), "Core stack"))

    license_name = _detect_license(repo_root, readme_text)
    if license_name:
        stats.append((license_name, "License"))

    lower = readme_text.lower()
    if any(
        phrase in lower
        for phrase in (
            "local-first",
            "runs 100% locally",
            "runs locally",
            "on your machine",
            "zero-cloud",
            "no cloud",
            "local disk",
        )
    ):
        stats.append(("Local-first", "Zero-cloud workflow"))
    elif snapshot.file_count:
        stats.append((str(snapshot.file_count), "Source files"))
    elif screenshots:
        stats.append((str(len(screenshots)), "UI screenshots"))

    if len(stats) < 2 and screenshots:
        stats.append((str(len(screenshots)), "UI screenshots"))
    if len(stats) < 2 and snapshot.file_count:
        stats.append((str(snapshot.file_count), "Source files"))
    if not stats:
        stats.append((snapshot.name or "Open", "Source project"))
    return stats[:4]


def extract_product_brief(
    repo_root: Path, snapshot: RepoSnapshot, source_input: str
) -> ProductBrief:
    repo_root = Path(repo_root)
    readme_text = _read_readme(repo_root)
    display_name = _extract_display_name(readme_text, snapshot.name)
    repo_slug = _extract_repo_slug(source_input, repo_root, snapshot.name)
    problem_hook = _extract_problem_hook(readme_text, snapshot, display_name)
    features = _extract_features(readme_text, snapshot, display_name, problem_hook)
    screenshots = _extract_screenshots(readme_text, repo_root)
    proof_stats = _extract_proof_stats(repo_root, readme_text, snapshot, screenshots)
    live_url = _extract_live_url(readme_text)
    quickstart_cmd = (
        snapshot.quickstart_lines[0].strip()
        if snapshot.quickstart_lines
        else f"git clone https://github.com/{repo_slug}"
    )
    return ProductBrief(
        name=snapshot.name,
        display_name=display_name,
        repo_slug=repo_slug,
        problem_hook=problem_hook,
        features=features,
        screenshots=screenshots,
        proof_stats=proof_stats,
        live_url=live_url,
        quickstart_cmd=quickstart_cmd,
    )


# ---------------------------------------------------------------------------
# Product script planning
# ---------------------------------------------------------------------------


def _phrase(text: str) -> str:
    return (text or "").strip().rstrip(" .!?:;…—–-")


def _sentence(text: str) -> str:
    value = _phrase(text)
    if not value:
        return ""
    return value + "."


def _clean_narration(text: str) -> str:
    value = re.sub(r"\s+", " ", (text or "").strip())
    value = re.sub(r"([.!?…])\s*[:;]+", r"\1", value)
    value = re.sub(r"…\.", ".", value)
    value = re.sub(r"\.{2,}", ".", value)
    return value.strip()


def _short_detail(detail: str, limit: int = 110) -> str:
    value = _sentence(detail)
    if len(value) <= limit:
        return value
    cut = value[: limit - 1].rsplit(" ", 1)[0]
    if cut.count("(") > cut.count(")") and cut.rfind("(") > 8:
        cut = cut[: cut.rfind("(")]
    while True:
        trimmed = _TRAILING_CONNECTORS.sub("", cut.rstrip(" ,;:-.")).rstrip(" ,;:-.")
        if trimmed == cut or not trimmed:
            break
        cut = trimmed
    return cut + "."


def _fallback_beats(brief: ProductBrief) -> list[ProductBeat]:
    name = brief.display_name
    hook = _sentence(brief.problem_hook)
    features = brief.features or [(name, brief.problem_hook)]
    shots = brief.screenshots

    feat1_title, feat1_detail = features[0]
    feat2_title, feat2_detail = features[1] if len(features) > 1 else features[0]
    f1 = _phrase(feat1_title)
    f2 = _phrase(feat2_title)

    if shots:
        caption1 = _phrase(shots[0].caption)
        beat2_headline = shots[0].caption
        beat2_callout = shots[0].caption
        beat2_narration = _clean_narration(
            f"Here is the {caption1} in {name}. "
            f"{f1}: {_short_detail(feat1_detail)}"
        )
    else:
        beat2_headline = "Product Tour"
        beat2_callout = feat1_title
        beat2_narration = _clean_narration(
            f"Here is {name} at a glance. "
            f"{f1}: {_short_detail(feat1_detail)}"
        )

    if len(shots) >= 3:
        cap2 = _phrase(shots[1].caption)
        cap3 = _phrase(shots[2].caption)
        beat3_callout = feat2_title
        beat3_narration = _clean_narration(
            f"In action, {cap2} flows straight into {cap3}. "
            f"{f2} keeps every step clear."
        )
    elif len(shots) == 2:
        cap2 = _phrase(shots[1].caption)
        beat3_callout = shots[1].caption
        beat3_narration = _clean_narration(
            f"In action, {cap2} shows {name} working end to end. "
            f"{f2} keeps the workflow moving."
        )
    elif len(shots) == 1:
        beat3_callout = feat2_title
        beat3_narration = _clean_narration(
            f"Zoom in and the details stand out. "
            f"{f2}: {_short_detail(feat2_detail)}"
        )
    else:
        beat3_callout = feat2_title
        beat3_narration = _clean_narration(
            f"The workflow stays simple from start to finish. "
            f"{f2}: {_short_detail(feat2_detail)}"
        )

    stats_phrase = ", ".join(f"{value} {label}" for value, label in brief.proof_stats)
    beat4_narration = _clean_narration(
        f"Built to ship: {stats_phrase}. {name} is ready for real work."
        if stats_phrase
        else f"Built to ship with a clean, focused codebase. {name} is ready for real work."
    )

    target = brief.live_url or f"github.com/{brief.repo_slug}"
    beat5_narration = _clean_narration(
        f"Try {name} now at {target}. Get started with {brief.quickstart_cmd}."
    )

    return [
        ProductBeat(
            chapter=PRODUCT_CHAPTERS[0],
            headline=name,
            callout=brief.problem_hook,
            narration=f"Meet {name}. {hook} It turns a messy workflow into something fast and shareable.",
        ),
        ProductBeat(
            chapter=PRODUCT_CHAPTERS[1],
            headline=beat2_headline,
            callout=beat2_callout,
            narration=beat2_narration,
        ),
        ProductBeat(
            chapter=PRODUCT_CHAPTERS[2],
            headline=feat2_title,
            callout=beat3_callout,
            narration=beat3_narration,
        ),
        ProductBeat(
            chapter=PRODUCT_CHAPTERS[3],
            headline="Built to Ship",
            callout=stats_phrase or "Production ready",
            narration=beat4_narration,
        ),
        ProductBeat(
            chapter=PRODUCT_CHAPTERS[4],
            headline=f"Try {name}",
            callout=target,
            narration=beat5_narration,
        ),
    ]


def _brief_for_prompt(brief: ProductBrief) -> dict[str, object]:
    return {
        "name": brief.name,
        "display_name": brief.display_name,
        "repo_slug": brief.repo_slug,
        "problem_hook": brief.problem_hook,
        "features": [{"title": t, "detail": d} for t, d in brief.features],
        "screenshots": [
            {"caption": s.caption, "width": s.width, "height": s.height}
            for s in brief.screenshots
        ],
        "proof_stats": [{"value": v, "label": l} for v, l in brief.proof_stats],
        "live_url": brief.live_url,
        "quickstart_cmd": brief.quickstart_cmd,
    }


def _parse_beats_payload(content: str) -> list[ProductBeat] | None:
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("[")
    end = text.rfind("]")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except Exception:
        return None
    if not isinstance(data, list) or len(data) != 5:
        return None
    beats: list[ProductBeat] = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            return None
        chapter = str(item.get("chapter") or PRODUCT_CHAPTERS[index]).strip()
        headline = str(item.get("headline") or "").strip()
        callout = str(item.get("callout") or "").strip()
        narration = str(item.get("narration") or "").strip()
        if not headline or not narration:
            return None
        beats.append(
            ProductBeat(
                chapter=chapter,
                headline=headline,
                callout=callout,
                narration=narration,
            )
        )
    return beats


def _fireworks_beats(brief: ProductBrief, api_key: str) -> list[ProductBeat] | None:
    system = (
        "You write tight, natural voiceover scripts for short product demo videos. "
        "Use ONLY facts present in the provided product brief; never invent metrics, "
        "features, URLs, or commands. Return ONLY a JSON array of exactly 5 objects "
        'with keys "chapter", "headline", "callout", "narration". '
        f'Use these exact chapter names in order: {", ".join(PRODUCT_CHAPTERS)}. '
        "Each narration should be 2 short conversational sentences, 20-35 words."
    )
    user = json.dumps(_brief_for_prompt(brief), ensure_ascii=False)
    payload = {
        "model": FIREWORKS_PRODUCT_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.4,
        "max_tokens": 1200,
    }
    try:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        nexus_providers = _nexus_providers_header(FIREWORKS_PRODUCT_MODEL)
        if nexus_providers:
            headers["x-nexus-providers"] = nexus_providers
        response = httpx.post(
            FIREWORKS_CHAT_URL,
            headers=headers,
            json=payload,
            timeout=FIREWORKS_TIMEOUT_SEC,
        )
        response.raise_for_status()
        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            return None
        content = (choices[0].get("message") or {}).get("content") or ""
        return _parse_beats_payload(str(content))
    except Exception:
        return None


def _plan_product_script(
    brief: ProductBrief,
    fireworks_api_key: str | None = None,
    use_fireworks: bool = True,
) -> list[ProductBeat]:
    api_key = (
        fireworks_api_key or os.environ.get("FIREWORKS_API_KEY") or ""
    ).strip()
    if use_fireworks and api_key:
        beats = _fireworks_beats(brief, api_key)
        if beats:
            return beats
    return _fallback_beats(brief)


# ---------------------------------------------------------------------------
# Product demo video rendering (Pillow + NumPy/OpenCV -> FFmpeg)
# ---------------------------------------------------------------------------


@lru_cache(maxsize=64)
def _font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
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
        used = sum(len(line.split()) for line in lines)
        if used < len(words):
            lines[-1] = _fit_text(draw, lines[-1] + " …", font, max_width)
    return lines


def _canvas() -> Image.Image:
    return Image.new("RGB", (REPO_WIDTH, REPO_HEIGHT), _BG)


def _flat_bg_np() -> np.ndarray:
    arr = np.empty((REPO_HEIGHT, REPO_WIDTH, 3), dtype=np.uint8)
    arr[:, :] = _BG
    return arr


def _to_np(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("RGB"), dtype=np.uint8).copy()


def _draw_product_header(draw: ImageDraw.ImageDraw, chapter: str, display_name: str) -> None:
    draw.ellipse((72, 51, 84, 63), fill=_ACCENT)
    draw.text((96, 46), chapter.upper(), font=_font(15, bold=True), fill=_MUTED)
    _draw_product_header_right(draw, display_name)


def _draw_product_header_right(draw: ImageDraw.ImageDraw, display_name: str) -> None:
    """Header without the top-left chapter eyebrow (beats whose chapter
    eyebrow must avoid the player's top-left overlay badge)."""
    name_font = _font(15)
    width = draw.textlength(display_name, font=name_font)
    draw.text(
        (REPO_WIDTH - 72 - width, 46),
        _fit_text(draw, display_name, name_font, 320),
        font=name_font,
        fill=_MUTED,
    )


def _draw_centered_eyebrow(draw: ImageDraw.ImageDraw, text: str, y: int) -> None:
    font = _font(15, bold=True)
    label = text.upper()
    width = draw.textlength(label, font=font)
    draw.text(((REPO_WIDTH - width) / 2, y), label, font=font, fill=_MUTED)


def _draw_caption_pill(
    draw: ImageDraw.ImageDraw,
    text: str,
    center_x: int,
    y: int,
    max_w: int = 780,
    font_size: int = 18,
) -> None:
    font = _font(font_size)
    label = _fit_text(draw, text, font, max_w - 60)
    if not label:
        return
    width = int(draw.textlength(label, font=font)) + 60
    height = 40
    x0 = int(center_x - width / 2)
    draw.rounded_rectangle(
        (x0, y, x0 + width, y + height),
        radius=20,
        fill=_CARD,
        outline=_BORDER,
        width=1,
    )
    draw.ellipse((x0 + 18, y + 16, x0 + 26, y + 24), fill=_ACCENT)
    draw.text((x0 + 36, y + 10), label, font=font, fill=_TEXT)


def _draw_feature_pill(draw: ImageDraw.ImageDraw, x: int, y: int, title: str) -> int:
    font = _font(18)
    label = _fit_text(draw, title, font, 300)
    width = int(draw.textlength(label, font=font)) + 54
    draw.rounded_rectangle(
        (x, y, x + width, y + 42),
        radius=21,
        fill=_CARD,
        outline=_BORDER,
        width=1,
    )
    draw.ellipse((x + 16, y + 17, x + 24, y + 25), fill=_ACCENT)
    draw.text((x + 34, y + 10), label, font=font, fill=_TEXT)
    return width


def _draw_window_bezel(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    title: str,
    titlebar_h: int = 34,
    pad: int = 8,
) -> tuple[int, int, int, int]:
    draw.rounded_rectangle(
        (x0, y0, x1, y1), radius=16, fill=_CARD, outline=_BORDER, width=1
    )
    for index in range(3):
        cx = x0 + 24 + index * 18
        cy = y0 + titlebar_h // 2
        draw.ellipse((cx - 4, cy - 4, cx + 4, cy + 4), fill=_DIM)
    if title:
        title_font = _font(14, mono=True)
        draw.text(
            (x0 + 88, y0 + 8),
            _fit_text(draw, title, title_font, x1 - x0 - 110),
            font=title_font,
            fill=_MUTED,
        )
    draw.line((x0 + 1, y0 + titlebar_h, x1 - 1, y0 + titlebar_h), fill=_BORDER, width=1)
    return (x0 + pad, y0 + titlebar_h + pad, x1 - pad, y1 - pad)


def _rounded_mask(width: int, height: int, radius: int) -> np.ndarray:
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, width - 1, height - 1), radius=radius, fill=255
    )
    return (np.asarray(mask, dtype=np.float32) / 255.0)[..., None]


def _cover_image(path: Path, target_w: int, target_h: int, quality: float = 1.0) -> np.ndarray:
    out_w = max(1, int(round(target_w * quality)))
    out_h = max(1, int(round(target_h * quality)))
    with Image.open(path) as image:
        image = image.convert("RGB")
        src_w, src_h = image.size
        scale = max(out_w / float(src_w), out_h / float(src_h))
        new_w = max(out_w, int(round(src_w * scale)))
        new_h = max(out_h, int(round(src_h * scale)))
        image = image.resize((new_w, new_h), Image.LANCZOS)
        left = (new_w - out_w) // 2
        top = (new_h - out_h) // 2
        image = image.crop((left, top, left + out_w, top + out_h))
        return np.asarray(image, dtype=np.uint8).copy()


def _warp_zoom(
    src: np.ndarray,
    target_w: int,
    target_h: int,
    zoom: float,
    center_x: float,
    center_y: float,
) -> np.ndarray:
    src_h, src_w = src.shape[:2]
    scale_x = src_w / float(target_w)
    scale_y = src_h / float(target_h)
    matrix = np.array(
        [
            [scale_x / zoom, 0.0, scale_x * (center_x * target_w - target_w / (2.0 * zoom))],
            [0.0, scale_y / zoom, scale_y * (center_y * target_h - target_h / (2.0 * zoom))],
        ],
        dtype=np.float32,
    )
    return cv2.warpAffine(
        src,
        matrix,
        (target_w, target_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def _paste_masked(
    base: np.ndarray, image: np.ndarray, x: int, y: int, mask: np.ndarray
) -> None:
    h, w = image.shape[:2]
    roi = base[y : y + h, x : x + w].astype(np.float32)
    blended = roi * (1.0 - mask) + image.astype(np.float32) * mask
    base[y : y + h, x : x + w] = np.clip(blended, 0, 255).astype(np.uint8)


def _composite_rgba(
    base_np: np.ndarray, layer: Image.Image, alpha: float, dy: int = 0
) -> np.ndarray:
    arr = np.asarray(layer, dtype=np.float32)
    rgb = arr[..., :3]
    a = (arr[..., 3:4] / 255.0) * alpha
    out = base_np.astype(np.float32)
    if dy == 0:
        out = out * (1.0 - a) + rgb * a
    elif dy > 0:
        h = REPO_HEIGHT - dy
        out[dy:] = out[dy:] * (1.0 - a[:h]) + rgb[:h] * a[:h]
    else:
        h = REPO_HEIGHT + dy
        out[:h] = out[:h] * (1.0 - a[-dy:]) + rgb[-dy:] * a[-dy:]
    return np.clip(out, 0, 255).astype(np.uint8)


# --- Beat 1: The Problem ---------------------------------------------------

def _build_problem_renderer(
    brief: ProductBrief, beat: ProductBeat
) -> Callable[[float, float], np.ndarray]:
    base = _flat_bg_np()
    layer = Image.new("RGBA", (REPO_WIDTH, REPO_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    draw.ellipse((72, 51, 84, 63), fill=(*_ACCENT, 255))
    draw.text((96, 46), beat.chapter.upper(), font=_font(15, bold=True), fill=(*_MUTED, 255))

    title_font = _font(80, bold=True)
    draw.text(
        (72, 138),
        _fit_text(draw, brief.display_name, title_font, 1136),
        font=title_font,
        fill=(*_TEXT, 255),
    )

    hook_font = _font(28)
    lines = _wrap_text(draw, brief.problem_hook, hook_font, 1020, max_lines=3)
    y = 264
    for line in lines:
        draw.text((72, y), line, font=hook_font, fill=(*_BODY, 255))
        y += 38

    pill_y = max(y + 34, 430)
    slug_text = f"github.com/{brief.repo_slug}"
    slug_font = _font(19)
    slug_w = int(draw.textlength(slug_text, font=slug_font)) + 66
    draw.rounded_rectangle(
        (72, pill_y, 72 + slug_w, pill_y + 44),
        radius=22,
        fill=(*_CARD, 255),
        outline=(*_BORDER, 255),
        width=1,
    )
    draw.ellipse((90, pill_y + 18, 98, pill_y + 26), fill=(*_ACCENT, 255))
    draw.text((108, pill_y + 11), slug_text, font=slug_font, fill=(*_TEXT, 255))

    px, py = 72, pill_y + 76
    for title, _detail in brief.features[:3]:
        width = int(draw.textlength(_fit_text(draw, title, _font(18), 300), font=_font(18))) + 54
        if px + width > REPO_WIDTH - 72:
            px = 72
            py += 54
        _draw_feature_pill_rgba(draw, px, py, title)
        px += width + 14

    full = _composite_rgba(base, layer, 1.0, 0)

    def render(local_t: float, duration: float) -> np.ndarray:
        slide = _ease(_clamp01(local_t / 0.65))
        # Start nearly opaque (0.88) so frame 0 / thumbnails show the intro
        # card instead of a black fade-in.
        alpha = 0.88 + 0.12 * _clamp01(local_t / 0.42)
        if slide >= 1.0 and alpha >= 1.0:
            return full
        dy = int(round((1.0 - slide) * 18))
        return _composite_rgba(base, layer, alpha, dy)

    return render


def _draw_feature_pill_rgba(
    draw: ImageDraw.ImageDraw, x: int, y: int, title: str
) -> None:
    font = _font(18)
    label = _fit_text(draw, title, font, 300)
    width = int(draw.textlength(label, font=font)) + 54
    draw.rounded_rectangle(
        (x, y, x + width, y + 42),
        radius=21,
        fill=(*_CARD, 255),
        outline=(*_BORDER, 255),
        width=1,
    )
    draw.ellipse((x + 16, y + 17, x + 24, y + 25), fill=(*_ACCENT, 255))
    draw.text((x + 34, y + 10), label, font=font, fill=(*_TEXT, 255))


# --- Screenshot showcase helper --------------------------------------------

_BEZEL_INNER_W = 820
_BEZEL_INNER_H = 512
_BEZEL_PAD = 8
_BEZEL_TITLEBAR = 34
_BEZEL_X0 = (REPO_WIDTH - (_BEZEL_INNER_W + _BEZEL_PAD * 2)) // 2  # 222
_BEZEL_Y0 = 86
_BEZEL_X1 = _BEZEL_X0 + _BEZEL_INNER_W + _BEZEL_PAD * 2
_BEZEL_Y1 = _BEZEL_Y0 + _BEZEL_TITLEBAR + _BEZEL_PAD * 2 + _BEZEL_INNER_H
_INNER_X0 = _BEZEL_X0 + _BEZEL_PAD
_INNER_Y0 = _BEZEL_Y0 + _BEZEL_TITLEBAR + _BEZEL_PAD


def _build_screenshot_base(
    brief: ProductBrief,
    beat: ProductBeat,
    title: str,
    caption: str,
) -> tuple[np.ndarray, np.ndarray]:
    canvas = _canvas()
    draw = ImageDraw.Draw(canvas)
    _draw_product_header(draw, beat.chapter, brief.display_name)
    _draw_window_bezel(draw, _BEZEL_X0, _BEZEL_Y0, _BEZEL_X1, _BEZEL_Y1, title)
    _draw_caption_pill(draw, caption, REPO_WIDTH // 2, 660)
    return _to_np(canvas), _rounded_mask(_BEZEL_INNER_W, _BEZEL_INNER_H, 10)


# --- Beat 2: Product Tour --------------------------------------------------

def _build_tour_renderer(
    brief: ProductBrief, beat: ProductBeat
) -> Callable[[float, float], np.ndarray]:
    if brief.screenshots:
        shot = brief.screenshots[0]
        title = shot.path.name
        base, mask = _build_screenshot_base(brief, beat, title, shot.caption)
        source = _cover_image(shot.path, _BEZEL_INNER_W, _BEZEL_INNER_H)

        def render(local_t: float, duration: float) -> np.ndarray:
            frac = _clamp01(local_t / max(0.1, duration))
            eased = _ease(frac)
            zoom = 1.0 + 0.07 * eased
            center_x = 0.48 + 0.04 * eased
            center_y = 0.5
            warped = _warp_zoom(
                source, _BEZEL_INNER_W, _BEZEL_INNER_H, zoom, center_x, center_y
            )
            frame = base.copy()
            _paste_masked(frame, warped, _INNER_X0, _INNER_Y0, mask)
            return frame

        return render

    # No screenshots: clean 2x2 product capabilities showcase card.
    canvas = _canvas()
    draw = ImageDraw.Draw(canvas)
    _draw_product_header(draw, beat.chapter, brief.display_name)
    draw.text((72, 108), beat.headline, font=_font(42, bold=True), fill=_TEXT)
    draw.text(
        (72, 164),
        _fit_text(draw, beat.callout or "Product capabilities", _font(20), 1100),
        font=_font(20),
        fill=_BODY,
    )
    features = brief.features[:4] or [(brief.display_name, brief.problem_hook)]
    gap = 20
    card_w = (REPO_WIDTH - 144 - gap) // 2
    card_h = 200
    top = 222
    for index, (title, detail) in enumerate(features):
        col = index % 2
        row = index // 2
        x0 = 72 + col * (card_w + gap)
        y0 = top + row * (card_h + gap)
        draw.rounded_rectangle(
            (x0, y0, x0 + card_w, y0 + card_h), radius=16, fill=_CARD, outline=_BORDER, width=1
        )
        draw.rounded_rectangle((x0 + 24, y0 + 26, x0 + 54, y0 + 31), radius=2, fill=_ACCENT)
        draw.text(
            (x0 + 24, y0 + 48),
            _fit_text(draw, title, _font(22, bold=True), card_w - 48),
            font=_font(22, bold=True),
            fill=_TEXT,
        )
        detail_font = _font(17)
        for line_index, line in enumerate(
            _wrap_text(draw, detail, detail_font, card_w - 48, max_lines=3)
        ):
            draw.text((x0 + 24, y0 + 92 + line_index * 26), line, font=detail_font, fill=_BODY)
    frame = _to_np(canvas)

    def render(local_t: float, duration: float) -> np.ndarray:
        return frame

    return render


# --- Beat 3: In Action -----------------------------------------------------

def _build_action_renderer(
    brief: ProductBrief, beat: ProductBeat
) -> Callable[[float, float], np.ndarray]:
    shots = brief.screenshots

    if len(shots) >= 2:
        primary = shots[1]
        secondary = shots[2] if len(shots) >= 3 else shots[1]
        title = primary.path.name
        base, mask = _build_screenshot_base(brief, beat, title, beat.callout or primary.caption)
        source_a = _cover_image(primary.path, _BEZEL_INNER_W, _BEZEL_INNER_H)
        source_b = (
            _cover_image(secondary.path, _BEZEL_INNER_W, _BEZEL_INNER_H)
            if secondary is not primary
            else source_a
        )

        def render(local_t: float, duration: float) -> np.ndarray:
            frac = _clamp01(local_t / max(0.1, duration))
            eased = _ease(frac)
            warped_a = _warp_zoom(
                source_a,
                _BEZEL_INNER_W,
                _BEZEL_INNER_H,
                1.0 + 0.06 * eased,
                0.46 + 0.06 * eased,
                0.5,
            )
            midpoint = duration * 0.5
            fade = _clamp01((local_t - (midpoint - 0.35)) / 0.7)
            if fade <= 0.0 or secondary is primary:
                warped = warped_a
            else:
                warped_b = _warp_zoom(
                    source_b,
                    _BEZEL_INNER_W,
                    _BEZEL_INNER_H,
                    1.06 - 0.04 * eased,
                    0.54 - 0.06 * eased,
                    0.5,
                )
                alpha = _ease(fade)
                warped = cv2.addWeighted(warped_a, 1.0 - alpha, warped_b, alpha, 0.0)
            frame = base.copy()
            _paste_masked(frame, warped, _INNER_X0, _INNER_Y0, mask)
            return frame

        return render

    if len(shots) == 1:
        shot = shots[0]
        inner_w, inner_h = 680, 425
        bezel_x0, bezel_y0 = 72, 126
        bezel_x1 = bezel_x0 + inner_w + 16
        bezel_y1 = bezel_y0 + 32 + 16 + inner_h
        canvas = _canvas()
        draw = ImageDraw.Draw(canvas)
        _draw_product_header(draw, beat.chapter, brief.display_name)
        inner = _draw_window_bezel(
            draw, bezel_x0, bezel_y0, bezel_x1, bezel_y1, shot.path.name, titlebar_h=32, pad=8
        )
        mask = _rounded_mask(inner_w, inner_h, 10)
        _draw_caption_pill(draw, shot.caption, bezel_x0 + (inner_w + 16) // 2, bezel_y1 + 12, max_w=700)

        callout_x = bezel_x1 + 42
        callout_w = REPO_WIDTH - 72 - callout_x
        draw.rounded_rectangle(
            (callout_x, 126, callout_x + 4, 162), radius=2, fill=_ACCENT
        )
        draw.text(
            (callout_x + 18, 124),
            _fit_text(draw, beat.headline, _font(30, bold=True), callout_w - 18),
            font=_font(30, bold=True),
            fill=_TEXT,
        )
        y = 186
        for title, detail in brief.features[1:3] or brief.features[:2]:
            draw.text(
                (callout_x, y),
                _fit_text(draw, title, _font(19, bold=True), callout_w),
                font=_font(19, bold=True),
                fill=_ACCENT_SOFT,
            )
            y += 30
            detail_font = _font(16)
            for line in _wrap_text(draw, detail, detail_font, callout_w, max_lines=3):
                draw.text((callout_x, y), line, font=detail_font, fill=_BODY)
                y += 24
            y += 20
        base = _to_np(canvas)
        source = _cover_image(shot.path, inner_w, inner_h, quality=1.4)
        ix0, iy0 = inner[0], inner[1]

        def render(local_t: float, duration: float) -> np.ndarray:
            frac = _clamp01(local_t / max(0.1, duration))
            eased = _ease(frac)
            warped = _warp_zoom(
                source,
                inner_w,
                inner_h,
                1.22 + 0.2 * eased,
                0.46 + 0.08 * eased,
                0.46 + 0.06 * eased,
            )
            frame = base.copy()
            _paste_masked(frame, warped, ix0, iy0, mask)
            return frame

        return render

    # 0 screenshots: clean workflow card.
    canvas = _canvas()
    draw = ImageDraw.Draw(canvas)
    _draw_product_header(draw, beat.chapter, brief.display_name)
    draw.text((72, 112), beat.headline, font=_font(44, bold=True), fill=_TEXT)
    draw.text(
        (72, 172),
        _fit_text(draw, beat.callout or brief.problem_hook, _font(21), 1100),
        font=_font(21),
        fill=_BODY,
    )
    steps = brief.features[:3] or [(brief.display_name, brief.problem_hook)]
    for index, (title, detail) in enumerate(steps):
        y0 = 246 + index * 132
        draw.rounded_rectangle((72, y0, REPO_WIDTH - 72, y0 + 108), radius=16, fill=_CARD, outline=_BORDER, width=1)
        draw.ellipse((100, y0 + 36, 136, y0 + 72), fill=_ACCENT)
        number = str(index + 1)
        nf = _font(20, bold=True)
        nw = draw.textlength(number, font=nf)
        draw.text((118 - nw / 2, y0 + 41), number, font=nf, fill=_TEXT)
        draw.text(
            (160, y0 + 24),
            _fit_text(draw, title, _font(22, bold=True), 940),
            font=_font(22, bold=True),
            fill=_TEXT,
        )
        draw.text(
            (160, y0 + 58),
            _fit_text(draw, detail, _font(17), 940),
            font=_font(17),
            fill=_BODY,
        )
    frame = _to_np(canvas)

    def render(local_t: float, duration: float) -> np.ndarray:
        return frame

    return render


# --- Beat 4: Built to Ship ------------------------------------------------

def _build_ship_renderer(
    brief: ProductBrief, beat: ProductBeat
) -> Callable[[float, float], np.ndarray]:
    canvas = _canvas()
    draw = ImageDraw.Draw(canvas)
    _draw_product_header_right(draw, brief.display_name)
    # Top-caption safe zone: when captions move to the top they occupy roughly
    # y=20..64 at 720p, so keep the eyebrow, heading, and grid below y=112.
    _draw_centered_eyebrow(draw, beat.chapter, 120)
    heading_font = _font(38, bold=True)
    heading = "Built to ship"
    heading_w = draw.textlength(heading, font=heading_font)
    draw.text(((REPO_WIDTH - heading_w) / 2, 146), heading, font=heading_font, fill=_TEXT)

    stats = brief.proof_stats[:4] or [(brief.name or "Ready", "Product")]
    cols = 2
    rows = max(1, math.ceil(len(stats) / cols))
    gap = 18
    grid_top = 206
    grid_bottom = 508
    card_w = (REPO_WIDTH - 144 - gap) // cols
    card_h = (grid_bottom - grid_top - (rows - 1) * gap) // rows

    for index, (value, label) in enumerate(stats):
        col = index % cols
        row = index // cols
        x0 = 72 + col * (card_w + gap)
        y0 = grid_top + row * (card_h + gap)
        draw.rounded_rectangle(
            (x0, y0, x0 + card_w, y0 + card_h), radius=16, fill=_CARD, outline=_BORDER, width=1
        )
        draw.rounded_rectangle((x0 + 28, y0 + 18, x0 + 58, y0 + 23), radius=2, fill=_ACCENT)
        value_font = _font(42 if len(value) <= 12 else 32, bold=True)
        draw.text(
            (x0 + 28, y0 + 32),
            _fit_text(draw, value, value_font, card_w - 56),
            font=value_font,
            fill=_TEXT,
        )
        draw.text(
            (x0 + 28, y0 + card_h - 38),
            _fit_text(draw, label, _font(17), card_w - 56),
            font=_font(17),
            fill=_BODY,
        )

    # Feature pills kept above the bottom caption safe-area (y=532..572).
    row_y = 532
    draw.text((72, row_y + 13), "TOP FEATURES", font=_font(13, bold=True), fill=_MUTED)
    x = 72 + int(draw.textlength("TOP FEATURES", font=_font(13, bold=True))) + 22
    for title, _detail in brief.features[:3]:
        font = _font(16)
        label = _fit_text(draw, title, font, 240)
        width = int(draw.textlength(label, font=font)) + 46
        if x + width > REPO_WIDTH - 72:
            break
        draw.rounded_rectangle(
            (x, row_y, x + width, row_y + 40), radius=20, fill=_CARD, outline=_BORDER, width=1
        )
        draw.ellipse((x + 14, row_y + 17, x + 20, row_y + 23), fill=_ACCENT)
        draw.text((x + 30, row_y + 10), label, font=font, fill=_TEXT)
        x += width + 12

    frame = _to_np(canvas)

    def render(local_t: float, duration: float) -> np.ndarray:
        return frame

    return render


# --- Beat 5: Try It Now ----------------------------------------------------

def _build_try_renderer(
    brief: ProductBrief, beat: ProductBeat
) -> Callable[[float, float], np.ndarray]:
    canvas = _canvas()
    draw = ImageDraw.Draw(canvas)
    _draw_product_header_right(draw, brief.display_name)
    _draw_centered_eyebrow(draw, beat.chapter, 174)

    title_font = _font(72, bold=True)
    title = _fit_text(draw, brief.display_name, title_font, 1100)
    title_w = draw.textlength(title, font=title_font)
    draw.text(((REPO_WIDTH - title_w) / 2, 208), title, font=title_font, fill=_TEXT)

    target = brief.live_url or f"github.com/{brief.repo_slug}"
    target_font = _font(25, mono=True)
    target_label = _fit_text(draw, target, target_font, 1000)
    target_w = draw.textlength(target_label, font=target_font)
    target_y = 314
    draw.ellipse(
        (REPO_WIDTH / 2 - target_w / 2 - 24, target_y + 11, REPO_WIDTH / 2 - target_w / 2 - 12, target_y + 23),
        fill=_ACCENT,
    )
    draw.text(
        ((REPO_WIDTH - target_w) / 2, target_y), target_label, font=target_font, fill=_BODY
    )

    cmd = brief.quickstart_cmd or f"git clone https://github.com/{brief.repo_slug}"
    cmd_font = _font(23, mono=True)
    prompt = "$ "
    prompt_w = draw.textlength(prompt, font=cmd_font)
    cmd_label = _fit_text(draw, cmd, cmd_font, 960 - prompt_w)
    cmd_w = draw.textlength(cmd_label, font=cmd_font)
    pill_w = int(prompt_w + cmd_w) + 72
    pill_h = 72
    px0 = (REPO_WIDTH - pill_w) // 2
    py0 = 404
    draw.rounded_rectangle(
        (px0, py0, px0 + pill_w, py0 + pill_h),
        radius=18,
        fill=_CARD,
        outline=_BORDER,
        width=1,
    )
    draw.rounded_rectangle((px0 + 18, py0 + 22, px0 + 22, py0 + pill_h - 22), radius=2, fill=_ACCENT)
    draw.text((px0 + 38, py0 + 21), prompt, font=cmd_font, fill=_GREEN)
    draw.text((px0 + 38 + prompt_w, py0 + 21), cmd_label, font=cmd_font, fill=_TEXT)

    frame = _to_np(canvas)

    def render(local_t: float, duration: float) -> np.ndarray:
        return frame

    return render


def _build_beat_renderer(
    index: int, brief: ProductBrief, beats: Sequence[ProductBeat]
) -> Callable[[float, float], np.ndarray]:
    beat = beats[min(index, len(beats) - 1)]
    if index == 0:
        return _build_problem_renderer(brief, beat)
    if index == 1:
        return _build_tour_renderer(brief, beat)
    if index == 2:
        return _build_action_renderer(brief, beat)
    if index == 3:
        return _build_ship_renderer(brief, beat)
    return _build_try_renderer(brief, beat)


def render_product_demo_video(
    brief: ProductBrief,
    beats: Sequence[ProductBeat],
    scene_specs: Sequence[SceneSpec],
    combined_wav: Path,
    output_path: Path,
) -> None:
    """Render 5 product-demo beats at 1280x720/30fps and pipe frames to FFmpeg."""
    specs = list(scene_specs)
    if not specs:
        raise ValueError("scene_specs must not be empty")
    beats = list(beats)
    if not beats:
        beats = _fallback_beats(brief)
    combined_wav = Path(combined_wav)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = resolve_ffmpeg()

    total_duration = sum(spec.duration + spec.pause_after for spec in specs)
    if total_duration <= 0.0:
        total_duration = 1.0

    # Resolve scene start times.
    scene_starts = [float(spec.start) for spec in specs]
    if any(start <= 0.0 for start in scene_starts[1:]):
        cursor = 0.0
        scene_starts = []
        for spec in specs:
            scene_starts.append(cursor)
            cursor += spec.duration + spec.pause_after

    renderers = [
        _build_beat_renderer(index, brief, beats) for index in range(len(specs))
    ]
    end_frames: dict[int, np.ndarray] = {}

    temp_video = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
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
            str(combined_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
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

        total_frames = max(1, int(round(total_duration * REPO_FPS)))
        transition_frames = 10

        for frame_index in range(total_frames):
            t = frame_index / float(REPO_FPS)
            scene_index = len(specs) - 1
            for idx, spec in enumerate(specs):
                window_end = scene_starts[idx] + spec.duration + spec.pause_after
                if idx == len(specs) - 1 or t < window_end:
                    scene_index = idx
                    break
            spec = specs[scene_index]
            local_t = max(0.0, min(t - scene_starts[scene_index], spec.duration))
            frame = renderers[scene_index](local_t, spec.duration)

            elapsed_in_scene = t - scene_starts[scene_index]
            if (
                scene_index > 0
                and 0.0 <= elapsed_in_scene < transition_frames / float(REPO_FPS)
            ):
                if scene_index not in end_frames:
                    prev_spec = specs[scene_index - 1]
                    end_frames[scene_index] = renderers[scene_index - 1](
                        prev_spec.duration, prev_spec.duration
                    )
                alpha = (elapsed_in_scene * REPO_FPS + 1.0) / float(transition_frames + 1)
                frame = cv2.addWeighted(
                    end_frames[scene_index], 1.0 - alpha, frame, alpha, 0.0
                )

            proc.stdin.write(np.ascontiguousarray(frame, dtype=np.uint8).tobytes())

        proc.stdin.close()
        returncode = proc.wait()
        if returncode != 0:
            stderr_file.seek(0)
            tail = stderr_file.read()[-1200:].decode("utf-8", errors="replace")
            raise RuntimeError(f"FFmpeg product demo render failed ({returncode}): {tail}")
        temp_video.replace(output_path)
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


def build_product_demo_project(
    proj_dir: Path,
    project_id: str,
    repo_root: Path,
    snapshot: RepoSnapshot,
    source_input: str,
    title: str | None,
    backdrop: str,
    use_fireworks: bool = True,
    use_elevenlabs: bool = False,
    elevenlabs_voice_id: str | None = None,
) -> ProjectEDL:
    proj_dir = Path(proj_dir)
    repo_root = Path(repo_root)
    brief = extract_product_brief(repo_root, snapshot, source_input)
    if title and title.strip():
        brief = replace(brief, display_name=title.strip())
    beats = _plan_product_script(brief, use_fireworks=use_fireworks)

    scene_wavs: list[Path] = []
    durations: list[float] = []
    try:
        for index, beat in enumerate(beats):
            scene_wav = proj_dir / f"scene_{index}.wav"
            duration = _synthesize_scene_audio(
                beat.narration,
                scene_wav,
                AUDIO_SAMPLE_RATE,
                elevenlabs_voice_id=elevenlabs_voice_id,
                use_elevenlabs=use_elevenlabs,
            )
            scene_wavs.append(scene_wav)
            durations.append(duration)

        combined_wav = proj_dir / "audio.wav"
        total_audio = _combine_scene_audio(scene_wavs, durations, combined_wav)

        scene_specs: list[SceneSpec] = []
        scene_starts: list[float] = []
        cursor = 0.0
        for index, beat in enumerate(beats):
            pause = SCENE_PAUSE_SEC if index < len(beats) - 1 else 0.0
            scene_starts.append(round(cursor, 4))
            scene_specs.append(
                SceneSpec(
                    index=index,
                    label=f"0{index + 1} {beat.chapter}",
                    title=beat.chapter,
                    duration=durations[index],
                    start=round(cursor, 4),
                    pause_after=pause,
                )
            )
            cursor += durations[index] + pause
        total_duration = round(cursor, 4)

        normalized_path = proj_dir / "normalized.mp4"
        render_product_demo_video(brief, beats, scene_specs, combined_wav, normalized_path)
        probe = probe_video(normalized_path)
        video_duration = probe.duration if probe.duration > 0 else total_audio

        raw_words: list[tuple[str, float, float]] = []
        for index, beat in enumerate(beats):
            scene_start = scene_starts[index]
            scene_end = scene_start + durations[index]
            raw_words.extend(_word_timings(beat.narration, scene_start, scene_end))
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
                time=round(
                    min(scene_starts[index], max(0.0, video_duration - 0.1)), 3
                ),
                title=beat.chapter,
                durationSec=2.6,
            )
            for index, beat in enumerate(beats)
        ]

        def _zoom_window(scene_index: int) -> tuple[float, float]:
            start = scene_starts[scene_index] + 0.15
            end = scene_starts[scene_index] + durations[scene_index] - 0.05
            start = max(0.0, min(start, max(0.0, video_duration - 0.3)))
            end = max(start + 0.2, min(end, video_duration))
            return round(start, 3), round(end, 3)

        tour_start, tour_end = _zoom_window(1)
        action_start, action_end = _zoom_window(2)
        zoom_keyframes = [
            ZoomKeyframe(
                id="zoom_tour",
                start=tour_start,
                end=tour_end,
                targetX=0.5,
                targetY=0.54,
                scale=1.22,
                easeIn=0.45,
                easeOut=0.45,
                source="auto",
                enabled=True,
            ),
            ZoomKeyframe(
                id="zoom_action",
                start=action_start,
                end=action_end,
                targetX=0.5,
                targetY=0.54,
                scale=1.28,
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
                filename=f"{snapshot.name}-product-demo.mp4",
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
    finally:
        for scene_wav in scene_wavs:
            try:
                if scene_wav.exists():
                    scene_wav.unlink()
            except OSError:
                pass
