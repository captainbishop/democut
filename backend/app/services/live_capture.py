from __future__ import annotations

import http.server
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
import urllib.parse
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import httpx
import numpy as np

from ..models import (
    CaptionStyle,
    ChapterMarker,
    ClickMarker,
    ProjectEDL,
    SourceMedia,
    TranscriptWord,
    VideoStyle,
    WaveformData,
)
from .analyzer import analyze_transcript
from .autozoom import merge_click_markers
from .ffmpeg_utils import (
    compute_waveform_peaks,
    normalize_to_cfr,
    probe_video,
    resolve_ffmpeg,
)
from .product_demo import (
    FIREWORKS_CHAT_URL,
    FIREWORKS_TIMEOUT_SEC,
    ProductBrief,
    _extract_live_url,
    _nexus_providers_header,
    extract_product_brief,
)
from .repo_demo import (
    AUDIO_SAMPLE_RATE,
    RepoSnapshot,
    _parse_remote_url,
    _slugify,
    _synthesize_scene_audio,
    _word_timings,
)

logger = logging.getLogger(__name__)

VIEWPORT_W = 1280
VIEWPORT_H = 720
CAPTURE_TIMEOUT_MS = 22_000
GITHUB_API_TIMEOUT_SEC = 5.0
XFADE_SEC = 0.02

_UNSAFE_ACTION_RE = re.compile(
    r"\b(delete|remove|destroy|logout|log\s*out|sign\s*out|buy|purchase|checkout|"
    r"pay|billing|subscribe|cancel|close\s*account|reset|submit|send|confirm|deploy|"
    r"revoke|drop|purge|kill|stop)\b",
    re.I,
)
_SAFE_CLICK_ROLE_RE = re.compile(r"^(tab|switch)$", re.I)
_SAFE_CLICK_TEXT_RE = re.compile(
    r"\b(demo|tour|preview|overview|features?|pricing|docs?|examples?|templates?|"
    r"code\s*tour|product\s*demo|sample|interactive|how\s+it\s+works|dark|light|monthly|yearly)\b",
    re.I,
)
_COOKIE_DISMISS_RE = re.compile(
    r"^(accept(\s+all)?|allow(\s+all)?|got\s*it|i\s+understand|agree|ok|dismiss)$",
    re.I,
)

_CURSOR_INIT_SCRIPT = r"""
(() => {
  if (window.__democutCursorInstalled) return;
  window.__democutCursorInstalled = true;

  function ensureCursor() {
    if (!document.body) return null;
    let el = document.getElementById("__democut_cursor");
    if (el) return el;
    el = document.createElement("div");
    el.id = "__democut_cursor";
    el.style.cssText = [
      "position:fixed",
      "left:0",
      "top:0",
      "width:24px",
      "height:24px",
      "z-index:2147483647",
      "pointer-events:none",
      "transform:translate3d(640px,360px,0)",
      "will-change:transform",
      "filter:drop-shadow(0 3px 6px rgba(0,0,0,0.48))",
      "transition:opacity 180ms ease",
      "opacity:1"
    ].join(";");
    el.innerHTML = `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
      <path d="M5.2 3.2L18.4 13.1L12.1 14.2L8.9 19.8L5.2 3.2Z" fill="#09090b" stroke="#ffffff" stroke-width="1.7" stroke-linejoin="round"/>
    </svg>`;
    document.body.appendChild(el);
    return el;
  }

  window.__democutMoveCursor = (x, y) => {
    const el = ensureCursor();
    if (!el) return;
    el.style.transform = `translate3d(${Math.round(x)}px, ${Math.round(y)}px, 0)`;
  };

  window.__democutClickRipple = (x, y) => {
    if (!document.body) return;
    const ring = document.createElement("div");
    ring.style.cssText = [
      "position:fixed",
      `left:${Math.round(x)}px`,
      `top:${Math.round(y)}px`,
      "width:16px",
      "height:16px",
      "margin-left:-8px",
      "margin-top:-8px",
      "border-radius:9999px",
      "border:2px solid rgba(255,255,255,0.92)",
      "background:rgba(255,255,255,0.18)",
      "z-index:2147483646",
      "pointer-events:none",
      "transform:scale(0.6)",
      "opacity:0.95",
      "transition:transform 420ms cubic-bezier(0.22,1,0.36,1), opacity 420ms ease"
    ].join(";");
    document.body.appendChild(ring);
    requestAnimationFrame(() => {
      ring.style.transform = "scale(2.6)";
      ring.style.opacity = "0";
    });
    setTimeout(() => ring.remove(), 460);
  };
})();
"""


@dataclass
class WalkthroughBeat:
    chapter: str
    start_sec: float
    end_sec: float
    focus_x: float
    focus_y: float
    scale: float
    context: str
    narration: str = ""


@dataclass
class LiveCaptureResult:
    video_path: Path
    url: str
    page_title: str
    page_description: str
    headings: list[str]
    beats: list[WalkthroughBeat] = field(default_factory=list)
    click_markers: list[ClickMarker] = field(default_factory=list)
    duration: float = 0.0


# ---------------------------------------------------------------------------
# URL classification & SSRF protection
# ---------------------------------------------------------------------------


def is_direct_web_url(source: str) -> bool:
    """Return True if ``source`` is an HTTP(S) URL that is NOT a GitHub repo link."""
    raw = (source or "").strip()
    if not raw.lower().startswith(("http://", "https://")):
        return False
    if _parse_remote_url(raw) is not None:
        return False
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or "").lower()
    return bool(host) and host not in ("github.com", "www.github.com")


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_url(url: str, *, allow_local: bool = False) -> str:
    """Validate an HTTP(S) URL and block SSRF targets (private/loopback/metadata IPs)."""
    clean = (url or "").strip()
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Live URL must start with http:// or https://")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("Live URL is missing a hostname")

    if not allow_local:
        if (
            host == "localhost"
            or host.endswith(".localhost")
            or host.endswith(".local")
            or host.endswith(".internal")
        ):
            raise ValueError(f"Blocked internal hostname '{host}'")
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        except socket.gaierror as exc:
            raise ValueError(f"Could not resolve hostname '{host}'") from exc
        if not infos:
            raise ValueError(f"No IP addresses found for '{host}'")
        for info in infos:
            addr = info[4][0]
            if _is_forbidden_ip(addr):
                raise ValueError(f"Blocked non-public address for '{host}'")

    return clean


def resolve_chromium_executable() -> str | None:
    """Locate an installed Chromium/Chrome/Edge binary, or None to use Playwright's default."""
    env_path = (os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or "").strip()
    if env_path and Path(env_path).is_file():
        return env_path

    candidates = [
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    for binary in ("chromium", "chromium-browser", "google-chrome", "msedge"):
        found = shutil.which(binary)
        if found:
            return found
    return None


def fetch_github_homepage(repo_slug: str) -> str | None:
    """Query the public GitHub API for a repo's configured homepage URL."""
    slug = (repo_slug or "").strip().strip("/")
    if not slug or "/" not in slug:
        return None
    owner, repo = slug.split("/", 1)
    if not owner or not repo:
        return None
    try:
        resp = httpx.get(
            f"https://api.github.com/repos/{owner}/{repo}",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "DemoCut"},
            timeout=GITHUB_API_TIMEOUT_SEC,
        )
        if resp.status_code != 200:
            return None
        homepage = str(resp.json().get("homepage") or "").strip()
        if not homepage:
            return None
        if not homepage.lower().startswith(("http://", "https://")):
            homepage = f"https://{homepage}"
        if "github.com" in homepage.lower():
            return None
        return homepage
    except Exception:
        return None


def discover_live_url(
    repo_slug: str | None = None,
    readme_text: str = "",
    explicit_url: str | None = None,
    fallback_url: str | None = None,
) -> str | None:
    """Resolve the best live web URL for a repo in priority order."""
    if explicit_url and explicit_url.strip():
        candidate = explicit_url.strip()
        if not candidate.lower().startswith(("http://", "https://")):
            candidate = f"https://{candidate}"
        return candidate
    if repo_slug:
        gh_home = fetch_github_homepage(repo_slug)
        if gh_home:
            return gh_home
    if fallback_url and fallback_url.strip():
        return fallback_url.strip()
    if readme_text:
        readme_url = _extract_live_url(readme_text)
        if readme_url:
            return readme_url
    return None


def find_static_site_dir(repo_root: Path) -> Path | None:
    """Return a static web directory containing an index.html with no bundler syntax."""
    for rel in (".", "public", "docs", "dist", "build", "site"):
        candidate_dir = (repo_root / rel).resolve()
        index_html = candidate_dir / "index.html"
        if not index_html.is_file():
            continue
        try:
            html = index_html.read_text(encoding="utf-8", errors="replace")[:4000]
        except OSError:
            continue
        # Skip Vite/SPA source templates whose scripts require a TS/JSX bundler.
        if re.search(r'<script[^>]+src=["\'][^"\']*\.(?:tsx?|jsx)["\']', html, re.I):
            continue
        return candidate_dir
    return None


class _QuietStaticHandler(http.server.SimpleHTTPRequestHandler):
    """Serves only real files inside the site folder (no symlinks out of it)."""

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def send_head(self):  # type: ignore[override]
        root = os.path.realpath(self.directory)
        target = os.path.realpath(self.translate_path(self.path))
        if target != root and not target.startswith(root + os.sep):
            self.send_error(404)
            return None
        return super().send_head()


class _LocalStaticServer:
    """Ephemeral read-only localhost HTTP server for static HTML repo previews."""

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory).resolve()
        self._httpd: socketserver.TCPServer | None = None
        self._thread: threading.Thread | None = None
        self.url: str = ""

    def __enter__(self) -> "_LocalStaticServer":
        directory = str(self.directory)

        class _BoundHandler(_QuietStaticHandler):
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, directory=directory, **kwargs)

        httpd = socketserver.TCPServer(("127.0.0.1", 0), _BoundHandler)
        port = httpd.server_address[1]
        self._httpd = httpd
        self.url = f"http://127.0.0.1:{port}/"
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None


# ---------------------------------------------------------------------------
# Headless browser walkthrough choreographer
# ---------------------------------------------------------------------------


def _smooth_move(
    page: Any,
    cur: list[float],
    target_x: float,
    target_y: float,
    duration_ms: int = 550,
    steps: int = 24,
) -> None:
    x0, y0 = cur[0], cur[1]
    step_ms = max(12, duration_ms // max(1, steps))
    for i in range(1, steps + 1):
        u = i / float(steps)
        eased = u * u * (3.0 - 2.0 * u)
        nx = x0 + (target_x - x0) * eased
        ny = y0 + (target_y - y0) * eased
        try:
            page.mouse.move(nx, ny)
            page.evaluate("([x, y]) => window.__democutMoveCursor?.(x, y)", [nx, ny])
        except Exception:
            break
        page.wait_for_timeout(step_ms)
    cur[0], cur[1] = target_x, target_y


def _smooth_scroll(page: Any, target_y: int, duration_ms: int = 900, steps: int = 28) -> None:
    try:
        start_y = int(page.evaluate("() => Math.round(window.scrollY || 0)"))
    except Exception:
        return
    if abs(target_y - start_y) < 12:
        return
    step_ms = max(16, duration_ms // max(1, steps))
    for i in range(1, steps + 1):
        u = i / float(steps)
        eased = u * u * (3.0 - 2.0 * u)
        ny = int(round(start_y + (target_y - start_y) * eased))
        try:
            page.evaluate("(y) => window.scrollTo(0, y)", ny)
        except Exception:
            break
        page.wait_for_timeout(step_ms)


def _clean_chapter_label(text: str, fallback: str) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    cleaned = re.sub(r"[^\w\s&/+.-]", "", cleaned).strip()
    if len(cleaned) < 2:
        return fallback
    if len(cleaned) > 36:
        cleaned = cleaned[:36].rsplit(" ", 1)[0].strip() or cleaned[:36]
    return cleaned


def _inspect_dom_targets(page: Any) -> dict[str, Any]:
    """Extract page metadata, section headings, and safe visible interactive targets."""
    script = r"""
    () => {
      const vw = window.innerWidth || 1280;
      const vh = window.innerHeight || 720;
      const scrollH = Math.max(
        document.documentElement?.scrollHeight || 0,
        document.body?.scrollHeight || 0
      );
      const title = (document.title || "").trim();
      const metaDesc = (
        document.querySelector('meta[name="description"]')?.getAttribute("content") ||
        document.querySelector('meta[property="og:description"]')?.getAttribute("content") ||
        ""
      ).trim();

      const h1El = document.querySelector("h1");
      const h1 = (h1El?.innerText || "").replace(/\s+/g, " ").trim();

      const headings = [];
      for (const el of document.querySelectorAll("h1, h2, h3")) {
        const rect = el.getBoundingClientRect();
        const text = (el.innerText || "").replace(/\s+/g, " ").trim();
        if (!text || text.length < 2 || text.length > 90) continue;
        if (rect.width < 40 || rect.height < 12) continue;
        headings.push({
          tag: el.tagName.toLowerCase(),
          text,
          absY: Math.round(rect.top + window.scrollY),
          cx: Math.round(rect.left + rect.width / 2),
          cy: Math.round(rect.top + rect.height / 2),
        });
      }

      const controls = [];
      const selector = "button, [role='tab'], [role='switch'], [role='button'], a[href]";
      for (const el of document.querySelectorAll(selector)) {
        const rect = el.getBoundingClientRect();
        if (rect.width < 32 || rect.height < 20) continue;
        if (rect.top < 8 || rect.bottom > vh - 8 || rect.left < 8 || rect.right > vw - 8) continue;
        const style = getComputedStyle(el);
        if (style.visibility === "hidden" || style.display === "none" || parseFloat(style.opacity || "1") < 0.2) continue;
        const text = (el.innerText || el.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
        if (!text || text.length > 60) continue;
        const role = (el.getAttribute("role") || el.tagName.toLowerCase()).toLowerCase();
        const href = el.tagName.toLowerCase() === "a" ? (el.getAttribute("href") || "") : "";
        controls.push({
          text,
          role,
          href,
          disabled: Boolean(el.disabled || el.getAttribute("aria-disabled") === "true"),
          cx: Math.round(rect.left + rect.width / 2),
          cy: Math.round(rect.top + rect.height / 2),
          w: Math.round(rect.width),
          h: Math.round(rect.height),
        });
      }

      return { title, metaDesc, h1, scrollH, vw, vh, headings: headings.slice(0, 12), controls: controls.slice(0, 24) };
    }
    """
    try:
        return page.evaluate(script) or {}
    except Exception:
        return {}


def _try_dismiss_cookie_banner(page: Any) -> None:
    try:
        buttons = page.locator("button, [role='button']").all()[:20]
        for btn in buttons:
            if not btn.is_visible():
                continue
            label = (btn.inner_text() or "").strip()
            if _COOKIE_DISMISS_RE.match(label):
                btn.click(timeout=1500)
                page.wait_for_timeout(250)
                return
    except Exception:
        return


def record_live_walkthrough(
    url: str,
    output_dir: Path,
    *,
    allow_local: bool = False,
) -> LiveCaptureResult:
    """Open ``url`` in headless Chromium and record an interactive walkthrough video."""
    validated_url = validate_public_url(url, allow_local=allow_local)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_video_dir = output_dir / "_pw_video"
    raw_video_dir.mkdir(parents=True, exist_ok=True)

    from playwright.sync_api import sync_playwright

    exe = resolve_chromium_executable()
    beats: list[WalkthroughBeat] = []
    markers: list[ClickMarker] = []
    page_title = ""
    page_desc = ""
    heading_texts: list[str] = []
    video_file: Path | None = None

    def _route_guard(route: Any) -> None:
        req_url = route.request.url
        if req_url.startswith(("data:", "blob:", "about:")):
            route.continue_()
            return
        if allow_local:
            parsed = urllib.parse.urlparse(req_url)
            if (parsed.hostname or "").lower() in ("127.0.0.1", "localhost"):
                route.continue_()
                return
            route.abort()
            return
        try:
            validate_public_url(req_url, allow_local=False)
            route.continue_()
        except ValueError:
            route.abort()

    with sync_playwright() as p:
        launch_kwargs: dict[str, Any] = {
            "headless": True,
            "args": [
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
                "--hide-scrollbars",
            ],
        }
        if exe:
            launch_kwargs["executable_path"] = exe

        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(
            viewport={"width": VIEWPORT_W, "height": VIEWPORT_H},
            color_scheme="dark",
            record_video_dir=str(raw_video_dir),
            record_video_size={"width": VIEWPORT_W, "height": VIEWPORT_H},
        )
        page = context.new_page()
        page.route("**/*", _route_guard)
        page.add_init_script(_CURSOR_INIT_SCRIPT)

        rec_start = time.perf_counter()

        def elapsed() -> float:
            return round(max(0.0, time.perf_counter() - rec_start), 3)

        try:
            page.goto(validated_url, wait_until="domcontentloaded", timeout=CAPTURE_TIMEOUT_MS)
            try:
                page.wait_for_load_state("networkidle", timeout=6000)
            except Exception:
                pass
            page.wait_for_timeout(850)
            _try_dismiss_cookie_banner(page)

            # Re-stamp recording start once the page is visually ready for beat alignment.
            ready_offset = elapsed()
            dom = _inspect_dom_targets(page)
            page_title = str(dom.get("title") or "").strip()
            page_desc = str(dom.get("metaDesc") or "").strip()
            h1 = str(dom.get("h1") or "").strip()
            scroll_h = int(dom.get("scrollH") or VIEWPORT_H)
            headings = list(dom.get("headings") or [])
            controls = list(dom.get("controls") or [])
            heading_texts = [str(h.get("text") or "") for h in headings if h.get("text")]

            cursor = [VIEWPORT_W * 0.5, VIEWPORT_H * 0.48]
            page.evaluate("([x, y]) => window.__democutMoveCursor?.(x, y)", cursor)

            # --- Beat 1: Establishing Hero Overview ---
            b1_start = ready_offset
            hero_target_x = VIEWPORT_W * 0.5
            hero_target_y = VIEWPORT_H * 0.34
            _smooth_move(page, cursor, hero_target_x, hero_target_y, duration_ms=650)
            page.wait_for_timeout(950)
            _smooth_move(page, cursor, VIEWPORT_W * 0.52, VIEWPORT_H * 0.56, duration_ms=700)
            page.wait_for_timeout(900)
            b1_end = elapsed()
            beats.append(
                WalkthroughBeat(
                    chapter="Overview",
                    start_sec=b1_start,
                    end_sec=b1_end,
                    focus_x=0.5,
                    focus_y=0.45,
                    scale=1.18,
                    context=f"Hero screen showing '{h1 or page_title}'. {page_desc}".strip(),
                )
            )

            # --- Beat 2: Interactive Focus (hover + safe non-destructive click) ---
            b2_start = elapsed()
            safe_controls = [
                c
                for c in controls
                if not c.get("disabled")
                and not _UNSAFE_ACTION_RE.search(str(c.get("text") or ""))
                and c.get("cy", 0) > 65
            ]
            # Prefer explicit tab/switch or known safe interactive labels
            primary_target = None
            for ctrl in safe_controls:
                text = str(ctrl.get("text") or "")
                role = str(ctrl.get("role") or "")
                if _SAFE_CLICK_ROLE_RE.match(role) or _SAFE_CLICK_TEXT_RE.search(text):
                    primary_target = ctrl
                    break
            if primary_target is None and safe_controls:
                primary_target = safe_controls[0]

            if primary_target is not None:
                tx = float(primary_target["cx"])
                ty = float(primary_target["cy"])
                label = str(primary_target["text"])
                _smooth_move(page, cursor, tx, ty, duration_ms=680)
                page.wait_for_timeout(450)
                fx = round(max(0.15, min(0.85, tx / VIEWPORT_W)), 4)
                fy = round(max(0.15, min(0.85, ty / VIEWPORT_H)), 4)
                markers.append(ClickMarker(t=elapsed(), x=fx, y=fy, scale=1.55, holdSec=2.6))

                # Click only non-navigating safe UI controls (tabs, switches, buttons without external href).
                href = str(primary_target.get("href") or "")
                should_click = (
                    not href or href.startswith("#")
                ) and (
                    _SAFE_CLICK_ROLE_RE.match(str(primary_target.get("role") or ""))
                    or _SAFE_CLICK_TEXT_RE.search(label)
                )
                if should_click:
                    try:
                        page.evaluate("([x, y]) => window.__democutClickRipple?.(x, y)", [tx, ty])
                        page.mouse.click(tx, ty)
                        page.wait_for_timeout(1400)
                    except Exception:
                        page.wait_for_timeout(900)
                else:
                    page.evaluate("([x, y]) => window.__democutClickRipple?.(x, y)", [tx, ty])
                    page.wait_for_timeout(1300)

                # Glide gently to a second control in the same fold if available.
                secondary = next(
                    (
                        c
                        for c in safe_controls
                        if c is not primary_target
                        and abs(c["cx"] - tx) + abs(c["cy"] - ty) > 140
                    ),
                    None,
                )
                if secondary is not None:
                    _smooth_move(page, cursor, float(secondary["cx"]), float(secondary["cy"]), duration_ms=650)
                    page.wait_for_timeout(950)
                else:
                    page.wait_for_timeout(700)

                b2_end = elapsed()
                beats.append(
                    WalkthroughBeat(
                        chapter=_clean_chapter_label(label, "Interactive Workspace"),
                        start_sec=b2_start,
                        end_sec=b2_end,
                        focus_x=fx,
                        focus_y=fy,
                        scale=1.55,
                        context=f"Highlighting interactive control '{label}' on screen.",
                    )
                )
            else:
                _smooth_move(page, cursor, VIEWPORT_W * 0.36, VIEWPORT_H * 0.52, duration_ms=700)
                markers.append(ClickMarker(t=elapsed(), x=0.38, y=0.52, scale=1.45, holdSec=2.5))
                page.wait_for_timeout(1900)
                b2_end = elapsed()
                beats.append(
                    WalkthroughBeat(
                        chapter="Core Workspace",
                        start_sec=b2_start,
                        end_sec=b2_end,
                        focus_x=0.38,
                        focus_y=0.52,
                        scale=1.45,
                        context=f"Touring the main workspace of {page_title or 'the application'}.",
                    )
                )

            # --- Beat 3: Guided Scroll & Section Tour (or secondary UI zone) ---
            b3_start = elapsed()
            max_scroll = max(0, scroll_h - VIEWPORT_H)
            if max_scroll >= 180:
                below_headings = [h for h in headings if int(h.get("absY", 0)) > VIEWPORT_H * 0.65]
                stop1_y = min(
                    max_scroll,
                    max(240, int(below_headings[0]["absY"]) - 110)
                    if below_headings
                    else int(max_scroll * 0.42),
                )
                _smooth_scroll(page, stop1_y, duration_ms=1050)
                page.wait_for_timeout(450)
                _smooth_move(page, cursor, VIEWPORT_W * 0.42, VIEWPORT_H * 0.42, duration_ms=600)
                markers.append(ClickMarker(t=elapsed(), x=0.45, y=0.44, scale=1.42, holdSec=2.4))
                page.wait_for_timeout(1350)

                sec_label = (
                    _clean_chapter_label(str(below_headings[0]["text"]), "Key Capabilities")
                    if below_headings
                    else "Key Capabilities"
                )
                sec_ctx = (
                    f"Scrolling to section '{below_headings[0]['text']}'."
                    if below_headings
                    else "Scrolling through core product capabilities and layout."
                )

                if max_scroll >= 650:
                    stop2_y = min(
                        max_scroll,
                        max(stop1_y + 260, int(below_headings[-1]["absY"]) - 120)
                        if len(below_headings) >= 2
                        else int(max_scroll * 0.82),
                    )
                    _smooth_scroll(page, stop2_y, duration_ms=1050)
                    page.wait_for_timeout(400)
                    _smooth_move(page, cursor, VIEWPORT_W * 0.56, VIEWPORT_H * 0.5, duration_ms=550)
                    page.wait_for_timeout(1200)
                    if len(below_headings) >= 2:
                        sec_ctx += f" Continues to '{below_headings[-1]['text']}'."
            else:
                # Single-screen app: showcase lower card / secondary region smoothly.
                _smooth_move(page, cursor, VIEWPORT_W * 0.68, VIEWPORT_H * 0.62, duration_ms=750)
                markers.append(ClickMarker(t=elapsed(), x=0.62, y=0.6, scale=1.42, holdSec=2.4))
                page.wait_for_timeout(1400)
                _smooth_move(page, cursor, VIEWPORT_W * 0.34, VIEWPORT_H * 0.72, duration_ms=700)
                page.wait_for_timeout(1100)
                sec_label = "Studio Controls"
                sec_ctx = "Reviewing primary controls and workflow actions in the live interface."

            b3_end = elapsed()
            beats.append(
                WalkthroughBeat(
                    chapter=sec_label,
                    start_sec=b3_start,
                    end_sec=b3_end,
                    focus_x=0.5,
                    focus_y=0.48,
                    scale=1.42,
                    context=sec_ctx,
                )
            )

            # --- Beat 4: Clean Return & Call to Action ---
            b4_start = elapsed()
            if max_scroll >= 180:
                _smooth_scroll(page, 0, duration_ms=950)
                page.wait_for_timeout(350)
            _smooth_move(page, cursor, VIEWPORT_W * 0.5, VIEWPORT_H * 0.44, duration_ms=650)
            page.wait_for_timeout(1600)
            b4_end = elapsed()
            beats.append(
                WalkthroughBeat(
                    chapter="Get Started",
                    start_sec=b4_start,
                    end_sec=b4_end,
                    focus_x=0.5,
                    focus_y=0.44,
                    scale=1.12,
                    context=f"Returning to the main view of {page_title or validated_url}.",
                )
            )

            vid = page.video
            context.close()
            if vid is not None:
                video_file = Path(vid.path())
        finally:
            try:
                browser.close()
            except Exception:
                pass

    if video_file is None or not video_file.is_file() or video_file.stat().st_size < 1024:
        raise RuntimeError("Headless browser did not produce a valid walkthrough video")

    final_raw = output_dir / "live_walkthrough_raw.webm"
    shutil.move(str(video_file), str(final_raw))
    shutil.rmtree(raw_video_dir, ignore_errors=True)

    probe = probe_video(final_raw)
    return LiveCaptureResult(
        video_path=final_raw,
        url=validated_url,
        page_title=page_title,
        page_description=page_desc,
        headings=heading_texts,
        beats=beats,
        click_markers=markers,
        duration=probe.duration,
    )


# ---------------------------------------------------------------------------
# Narration planning & audio/video composition for live walkthroughs
# ---------------------------------------------------------------------------


def _fallback_walkthrough_narration(
    display_name: str,
    capture: LiveCaptureResult,
    brief: ProductBrief | None,
) -> list[str]:
    hook = (
        brief.problem_hook
        if brief and brief.problem_hook
        else (capture.page_description or f"{display_name} brings a focused, fast workflow right to your browser.")
    )
    hook = re.sub(r"\s+", " ", hook).strip()
    if len(hook) > 130:
        hook = hook[:130].rsplit(" ", 1)[0].rstrip(",;:") + "."

    feat_summary = ""
    if brief and brief.features:
        top_names = [title for title, _ in brief.features[:3]]
        feat_summary = f"Key capabilities include {', '.join(top_names)}."
    elif len(capture.headings) >= 2:
        feat_summary = f"Highlights across the page cover {', '.join(capture.headings[1:3])}."
    else:
        feat_summary = "Every section is laid out so you can move from start to finish without friction."

    cta_target = (
        (brief.live_url if brief and brief.live_url else None)
        or (f"github.com/{brief.repo_slug}" if brief and brief.repo_slug else None)
        or capture.url
    )
    cta_target = re.sub(r"^https?://", "", cta_target).rstrip("/")

    templates = [
        f"Here is {display_name} live in action. {hook}",
        f"Interacting directly with the workspace keeps every control responsive and easy to reach.",
        f"{feat_summary}",
        f"Explore {display_name} yourself at {cta_target}.",
    ]
    out: list[str] = []
    for idx in range(len(capture.beats)):
        out.append(templates[min(idx, len(templates) - 1)])
    return out


def _plan_walkthrough_narration(
    display_name: str,
    capture: LiveCaptureResult,
    brief: ProductBrief | None,
    *,
    use_fireworks: bool = True,
) -> list[str]:
    api_key = (os.environ.get("FIREWORKS_API_KEY") or "").strip() if use_fireworks else ""
    if api_key and capture.beats:
        model = (
            os.environ.get("FIREWORKS_PRODUCT_MODEL")
            or os.environ.get("FIREWORKS_DIRECTOR_MODEL")
            or "auto"
        )
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        providers = _nexus_providers_header(model)
        if providers:
            headers["x-nexus-providers"] = providers

        beat_specs = [
            {
                "index": idx,
                "chapter": beat.chapter,
                "seconds": round(max(2.0, beat.end_sec - beat.start_sec), 1),
                "on_screen": beat.context,
            }
            for idx, beat in enumerate(capture.beats)
        ]
        prompt_data = {
            "product": display_name,
            "url": capture.url,
            "page_title": capture.page_title,
            "page_description": capture.page_description,
            "headings": capture.headings[:6],
            "features": brief.features[:4] if brief else [],
            "beats": beat_specs,
        }
        try:
            resp = httpx.post(
                FIREWORKS_CHAT_URL,
                headers=headers,
                json={
                    "model": model,
                    "temperature": 0.35,
                    "max_tokens": 550,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "You write crisp, natural spoken voiceover scripts for live product walkthrough videos. "
                                "Return ONLY JSON: {\"narrations\": [\"beat 0 text\", ...]}. "
                                "Match the exact number of beats. Keep each beat concise (~2.2 words per second of beat duration, "
                                "1-2 short sentences), conversational, concrete, and grounded strictly in the provided product details."
                            ),
                        },
                        {"role": "user", "content": json.dumps(prompt_data)},
                    ],
                },
                timeout=FIREWORKS_TIMEOUT_SEC,
            )
            if resp.status_code == 200:
                content = str(resp.json()["choices"][0]["message"]["content"] or "")
                match = re.search(r"\{.*\}", content, re.S)
                if match:
                    parsed = json.loads(match.group(0))
                    lines = parsed.get("narrations")
                    if (
                        isinstance(lines, list)
                        and len(lines) == len(capture.beats)
                        and all(isinstance(x, str) and x.strip() for x in lines)
                    ):
                        return [re.sub(r"\s+", " ", x).strip() for x in lines]
        except Exception as exc:
            logger.warning("Walkthrough narration Fireworks fallback: %s", exc)

    return _fallback_walkthrough_narration(display_name, capture, brief)


def _read_wav_f32(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    if not raw:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _write_wav_f32(path: Path, samples: np.ndarray) -> None:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(AUDIO_SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())


def _fade_edges(samples: np.ndarray) -> np.ndarray:
    fade_n = int(round(XFADE_SEC * AUDIO_SAMPLE_RATE))
    if fade_n <= 0 or samples.size <= fade_n * 2:
        return samples
    out = samples.copy()
    ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
    out[:fade_n] *= ramp
    out[-fade_n:] *= ramp[::-1]
    return out


def _mux_walkthrough_audio(video_path: Path, audio_wav: Path) -> float:
    """Mux synthesized walkthrough narration onto normalized 30fps MP4."""
    ffmpeg = resolve_ffmpeg()
    video_dur = probe_video(video_path).duration
    with wave.open(str(audio_wav), "rb") as wf:
        audio_dur = wf.getnframes() / float(wf.getframerate() or AUDIO_SAMPLE_RATE)

    tmp_out = video_path.with_name(f"{video_path.stem}.mux{video_path.suffix}")
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(video_path),
        "-i",
        str(audio_wav),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
    ]
    if audio_dur > video_dur + 0.08:
        pad = audio_dur - video_dur
        cmd.extend(
            [
                "-vf",
                f"tpad=stop_mode=clone:stop_duration={pad:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
            ]
        )
    else:
        cmd.extend(["-c:v", "copy"])

    cmd.extend(
        [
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
            str(tmp_out),
        ]
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    if proc.returncode != 0 or not tmp_out.is_file():
        tmp_out.unlink(missing_ok=True)
        raise RuntimeError(f"FFmpeg walkthrough mux failed: {proc.stderr[-300:]}")
    tmp_out.replace(video_path)
    return probe_video(video_path).duration


def build_live_walkthrough_project(
    proj_dir: Path,
    project_id: str,
    live_url: str,
    *,
    display_name: str | None = None,
    backdrop: Literal["midnight-indigo", "ember-slate", "emerald-dusk", "clean-dark"] = "midnight-indigo",
    brief: ProductBrief | None = None,
    use_fireworks: bool = True,
    use_elevenlabs: bool = False,
    elevenlabs_voice_id: str | None = None,
    allow_local: bool = False,
) -> ProjectEDL:
    """Record a live browser walkthrough and assemble a complete Studio ProjectEDL."""
    proj_dir = Path(proj_dir)
    proj_dir.mkdir(parents=True, exist_ok=True)

    capture = record_live_walkthrough(live_url, proj_dir, allow_local=allow_local)

    parsed_host = (urllib.parse.urlparse(capture.url).hostname or "app").replace("www.", "")
    resolved_name = (
        (display_name or "").strip()
        or (brief.display_name if brief else "")
        or (capture.page_title.split("—")[0].split("|")[0].split("-")[0].strip() if capture.page_title else "")
        or parsed_host
    )

    normalized_path = proj_dir / "normalized.mp4"
    probe = normalize_to_cfr(capture.video_path, normalized_path, target_fps=30)
    capture.video_path.unlink(missing_ok=True)
    video_duration = probe.duration if probe.duration > 0 else max(capture.duration, 10.0)

    # Shift beat timestamps relative to trimmed/normalized timeline cleanly.
    narrations = _plan_walkthrough_narration(
        resolved_name, capture, brief, use_fireworks=use_fireworks
    )

    beat_wavs: list[Path] = []
    beat_samples: list[np.ndarray] = []
    beat_starts: list[float] = []
    beat_ends: list[float] = []

    try:
        next_free_sec = 0.25
        for idx, (beat, line) in enumerate(zip(capture.beats, narrations)):
            beat.narration = line
            wav_p = proj_dir / f"walk_beat_{idx}.wav"
            _synthesize_scene_audio(
                line,
                wav_p,
                AUDIO_SAMPLE_RATE,
                elevenlabs_voice_id=elevenlabs_voice_id,
                use_elevenlabs=use_elevenlabs,
            )
            samples = _fade_edges(_read_wav_f32(wav_p))
            beat_wavs.append(wav_p)
            beat_samples.append(samples)

            desired_start = max(0.2, min(beat.start_sec, max(0.2, video_duration - 1.0)))
            actual_start = max(desired_start, next_free_sec)
            dur_sec = samples.size / float(AUDIO_SAMPLE_RATE)
            beat_starts.append(round(actual_start, 3))
            beat_ends.append(round(actual_start + dur_sec, 3))
            next_free_sec = actual_start + dur_sec + 0.35

        total_audio_sec = max(video_duration, (beat_ends[-1] + 0.4) if beat_ends else video_duration)
        track = np.zeros(int(round(total_audio_sec * AUDIO_SAMPLE_RATE)), dtype=np.float32)
        for start_s, samples in zip(beat_starts, beat_samples):
            off = int(round(start_s * AUDIO_SAMPLE_RATE))
            end_off = min(track.size, off + samples.size)
            if end_off > off:
                track[off:end_off] = samples[: end_off - off]

        audio_path = proj_dir / "audio.wav"
        _write_wav_f32(audio_path, track)
        final_duration = _mux_walkthrough_audio(normalized_path, audio_path)
        if final_duration <= 0:
            final_duration = total_audio_sec

        # Build aligned word timings, cuts, chapters, and smoothstep zoom keyframes.
        raw_words: list[tuple[str, float, float]] = []
        for idx, beat in enumerate(capture.beats):
            raw_words.extend(_word_timings(beat.narration, beat_starts[idx], beat_ends[idx]))

        words = [
            TranscriptWord(
                id=f"w_{idx}",
                text=token,
                start=max(0.0, min(s, final_duration)),
                end=max(0.0, min(e, final_duration)),
                confidence=0.97,
            )
            for idx, (token, s, e) in enumerate(raw_words)
        ]
        analyzed_words, cuts = analyze_transcript(
            words, final_duration, silence_threshold=1.2
        )

        chapters = [
            ChapterMarker(
                id=f"ch_{idx}",
                time=round(min(beat_starts[idx], max(0.0, final_duration - 0.2)), 3),
                title=beat.chapter[:60],
                durationSec=2.4,
                enabled=True,
            )
            for idx, beat in enumerate(capture.beats)
        ]

        clamped_markers = [
            ClickMarker(
                t=min(m.t, max(0.5, final_duration - 0.5)),
                x=m.x,
                y=m.y,
                scale=m.scale,
                holdSec=m.holdSec,
            )
            for m in capture.click_markers
        ]
        zooms = merge_click_markers([], clamped_markers, final_duration)
        peaks = compute_waveform_peaks(audio_path, samples_per_second=20)
        final_probe = probe_video(normalized_path)

        edl = ProjectEDL(
            projectId=project_id,
            source=SourceMedia(
                filename=f"{_slugify(resolved_name)}-walkthrough.mp4",
                width=final_probe.width or VIEWPORT_W,
                height=final_probe.height or VIEWPORT_H,
                fps=final_probe.fps or 30.0,
                duration=round(final_duration, 3),
                hasAudio=True,
                mediaUrl=f"/media/{project_id}/normalized.mp4",
            ),
            words=analyzed_words,
            cuts=cuts,
            zoomKeyframes=zooms,
            chapters=chapters,
            waveform=WaveformData(samplesPerSecond=20, peaks=peaks),
            style=VideoStyle(
                backdrop=backdrop,
                silenceMode="speedup",
                silenceSpeed=2.0,
                silenceThreshold=1.2,
                captions=CaptionStyle(enabled=True, position="bottom", highlightActiveWord=True),
            ),
            status="ready",
        )
        (proj_dir / "edl.json").write_text(edl.model_dump_json(indent=2), encoding="utf-8")
        return edl
    finally:
        for wav_p in beat_wavs:
            wav_p.unlink(missing_ok=True)


def try_build_repo_walkthrough(
    proj_dir: Path,
    project_id: str,
    repo_root: Path,
    snapshot: RepoSnapshot,
    source_input: str,
    title: str | None,
    backdrop: Literal["midnight-indigo", "ember-slate", "emerald-dusk", "clean-dark"],
    *,
    explicit_live_url: str | None = None,
    use_fireworks: bool = True,
    use_elevenlabs: bool = False,
    elevenlabs_voice_id: str | None = None,
) -> ProjectEDL | None:
    """Attempt a real browser walkthrough for a repository; return None to fall back cleanly."""
    brief = extract_product_brief(repo_root, snapshot, source_input)
    if title and title.strip():
        from dataclasses import replace

        brief = replace(brief, display_name=title.strip())

    live_url = discover_live_url(
        repo_slug=brief.repo_slug,
        explicit_url=explicit_live_url,
        fallback_url=brief.live_url,
    )
    if live_url:
        try:
            return build_live_walkthrough_project(
                proj_dir,
                project_id,
                live_url,
                display_name=brief.display_name,
                backdrop=backdrop,
                brief=brief,
                use_fireworks=use_fireworks,
                use_elevenlabs=use_elevenlabs,
                elevenlabs_voice_id=elevenlabs_voice_id,
                allow_local=False,
            )
        except Exception as exc:
            logger.warning("Live URL walkthrough failed for '%s' (%s); trying fallback", live_url, exc)

    # Static HTML fallback inside the cloned repo (zero arbitrary code execution).
    static_dir = find_static_site_dir(repo_root)
    if static_dir is not None:
        try:
            with _LocalStaticServer(static_dir) as server:
                return build_live_walkthrough_project(
                    proj_dir,
                    project_id,
                    server.url,
                    display_name=brief.display_name,
                    backdrop=backdrop,
                    brief=brief,
                    use_fireworks=use_fireworks,
                    use_elevenlabs=use_elevenlabs,
                    elevenlabs_voice_id=elevenlabs_voice_id,
                    allow_local=True,
                )
        except Exception as exc:
            logger.warning("Static HTML walkthrough failed for '%s': %s", static_dir, exc)

    return None


__all__ = [
    "LiveCaptureResult",
    "WalkthroughBeat",
    "build_live_walkthrough_project",
    "discover_live_url",
    "fetch_github_homepage",
    "find_static_site_dir",
    "is_direct_web_url",
    "record_live_walkthrough",
    "resolve_chromium_executable",
    "try_build_repo_walkthrough",
    "validate_public_url",
]
