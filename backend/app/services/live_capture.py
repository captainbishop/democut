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
from typing import Any, Callable, Literal

import httpx
import numpy as np

from ..models import (
    CaptionStyle,
    ChapterMarker,
    ClickMarker,
    GenerationReceipt,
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
    ProductBrief,
    _brief_for_prompt,
    _extract_live_url,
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

from .walkthrough_director import (
    DEFAULT_TARGET_SEC,
    Action,
    DemoPlan,
    DirectorSession,
    Treatment,
    _join_names,
    clamp_target,
    click_is_safe,
    field_is_typeable,
    list_targets,
    open_session,
    speech_seconds,
    steps_for_target,
    vet_action,
)

logger = logging.getLogger(__name__)

# stage name, fraction done (0 to 1), message for the person waiting
ProgressFn = Callable[[str, float, str], None]

VIEWPORT_W = 1280
VIEWPORT_H = 720
CAPTURE_TIMEOUT_MS = 22_000
GITHUB_API_TIMEOUT_SEC = 5.0
XFADE_SEC = 0.02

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
    plan: DemoPlan | None = None
    recorded_steps: int = 0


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
    """Read the current screen: metadata, headings, and the controls and fields a visitor can reach."""
    script = r"""
    () => {
      const vw = window.innerWidth || 1280;
      const vh = window.innerHeight || 720;
      const scrollH = Math.max(
        document.documentElement?.scrollHeight || 0,
        document.body?.scrollHeight || 0
      );
      const clean = (value) => (value || "").replace(/\s+/g, " ").trim();
      const title = clean(document.title);
      const metaDesc = clean(
        document.querySelector('meta[name="description"]')?.getAttribute("content") ||
        document.querySelector('meta[property="og:description"]')?.getAttribute("content")
      );
      const h1 = clean(document.querySelector("h1")?.innerText);

      const shown = (el, rect) => {
        const style = getComputedStyle(el);
        return style.visibility !== "hidden" && style.display !== "none" && parseFloat(style.opacity || "1") >= 0.2;
      };
      const inView = (rect) => rect.top >= 8 && rect.bottom <= vh - 8 && rect.left >= 8 && rect.right <= vw - 8;
      // Skip anything sitting under a dialog or overlay: a visitor could not click it either.
      const onTop = (el, rect) => {
        const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
        return Boolean(hit) && (hit === el || el.contains(hit) || hit.contains(el));
      };
      const box = (rect) => ({
        cx: Math.round(rect.left + rect.width / 2),
        cy: Math.round(rect.top + rect.height / 2),
        w: Math.round(rect.width),
        h: Math.round(rect.height),
      });

      const headings = [];
      for (const el of document.querySelectorAll("h1, h2, h3")) {
        const rect = el.getBoundingClientRect();
        const text = clean(el.innerText);
        if (!text || text.length < 2 || text.length > 90) continue;
        if (rect.width < 40 || rect.height < 12) continue;
        // The text that follows a heading is what a narrator would say about that section.
        let blurb = "";
        for (let node = el.nextElementSibling; node && blurb.length < 240; node = node.nextElementSibling) {
          if (/^H[1-6]$/.test(node.tagName)) break;
          blurb += " " + clean(node.innerText);
        }
        headings.push({
          tag: el.tagName.toLowerCase(),
          text,
          blurb: clean(blurb).slice(0, 240),
          absY: Math.round(rect.top + window.scrollY),
          ...box(rect),
        });
      }

      const controls = [];
      const selector = "button, [role='tab'], [role='switch'], [role='button'], a[href]";
      for (const el of document.querySelectorAll(selector)) {
        const rect = el.getBoundingClientRect();
        if (rect.width < 32 || rect.height < 20) continue;
        if (!inView(rect) || !shown(el, rect) || !onTop(el, rect)) continue;
        const text = clean(el.innerText || el.getAttribute("aria-label"));
        if (!text || text.length > 60) continue;
        controls.push({
          text,
          role: (el.getAttribute("role") || el.tagName.toLowerCase()).toLowerCase(),
          href: el.tagName.toLowerCase() === "a" ? (el.getAttribute("href") || "") : "",
          disabled: Boolean(el.disabled || el.getAttribute("aria-disabled") === "true"),
          selected: ["aria-selected", "aria-pressed", "aria-checked"].some((name) => el.getAttribute(name) === "true"),
          ...box(rect),
        });
      }

      const skipTypes = ["hidden", "checkbox", "radio", "file", "submit", "button", "range", "color", "image", "reset"];
      const inputs = [];
      let authWall = false;
      for (const el of document.querySelectorAll("input, textarea")) {
        const inputType = el.tagName.toLowerCase() === "textarea" ? "textarea" : (el.getAttribute("type") || "text").toLowerCase();
        const rect = el.getBoundingClientRect();
        if (inputType === "password" && rect.width > 0 && shown(el, rect)) authWall = true;
        if (skipTypes.includes(inputType)) continue;
        if (rect.width < 60 || rect.height < 16) continue;
        if (!inView(rect) || !shown(el, rect) || !onTop(el, rect)) continue;
        const text = clean(
          el.getAttribute("placeholder") || el.getAttribute("aria-label") || el.labels?.[0]?.innerText || el.getAttribute("name")
        );
        if (!text || text.length > 140) continue;
        inputs.push({
          text,
          role: "input",
          inputType,
          name: el.getAttribute("name") || "",
          value: clean(el.value).slice(0, 80),
          disabled: Boolean(el.disabled || el.readOnly),
          ...box(rect),
        });
      }

      const dialog = Array.from(document.querySelectorAll("[role='dialog'], [aria-modal='true'], dialog[open]")).some((el) => {
        const rect = el.getBoundingClientRect();
        return rect.width > 40 && rect.height > 40 && shown(el, rect);
      });

      return {
        title, metaDesc, h1, scrollH, vw, vh,
        scrollY: Math.round(window.scrollY || 0),
        path: location.pathname + location.hash,
        excerpt: clean(document.body?.innerText).slice(0, 700),
        dialogOpen: dialog,
        authWall,
        headings: headings.slice(0, 16),
        controls: controls.slice(0, 30),
        inputs: inputs.slice(0, 8),
      };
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


def _report(progress: ProgressFn | None, stage: str, fraction: float, message: str) -> None:
    if progress is None:
        return
    try:
        progress(stage, max(0.0, min(1.0, fraction)), message)
    except Exception:
        logger.debug("Progress callback failed", exc_info=True)


def _observe(page: Any) -> dict[str, Any]:
    """Describe the current screen in the shape the directors work with."""
    dom = _inspect_dom_targets(page)
    return {
        "dom": dom,
        "targets": list_targets(dom, VIEWPORT_H),
        "title": str(dom.get("title") or ""),
        "page_description": str(dom.get("metaDesc") or ""),
        "path": str(dom.get("path") or ""),
        "excerpt": str(dom.get("excerpt") or ""),
        "dialog_open": bool(dom.get("dialogOpen")),
        "auth_wall": bool(dom.get("authWall")),
        "scroll_h": int(dom.get("scrollH") or VIEWPORT_H),
        "viewport_h": VIEWPORT_H,
    }


def _screen_signature(screen: dict[str, Any]) -> tuple[Any, ...]:
    dom = screen["dom"]
    labels = sorted(
        (str(target["label"]), str(target.get("state") or ""))
        for target in screen["targets"]
        if target["kind"] != "heading"
    )
    return (screen["path"], screen["dialog_open"], int(dom.get("scrollY") or 0) // 200, tuple(labels))


def _find_item(dom: dict[str, Any], action: Action) -> dict[str, Any] | None:
    """Look a step's target up again by its visible text."""
    pool_key = {"input": "inputs", "heading": "headings"}.get(action.target, "controls")
    wanted = action.label.casefold()
    for item in dom.get(pool_key) or []:
        if item.get("disabled"):
            continue
        if re.sub(r"\s+", " ", str(item.get("text") or "")).strip().casefold() == wanted:
            return item
    return None


def _settle(page: Any, wait_ms: int) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=1200)
    except Exception:
        pass
    page.wait_for_timeout(wait_ms)


def _approach(
    page: Any,
    action: Action,
    item: dict[str, Any],
    cursor: list[float] | None,
) -> tuple[float, float, float, float]:
    """Bring the target into reach. Returns the pointer position and where the camera should look.

    With a ``cursor`` the move is acted out for the recording. Without one it
    happens instantly, which is what the off-camera scout wants.
    """
    if action.kind == "press":
        return VIEWPORT_W * 0.5, VIEWPORT_H * 0.45, 0.5, 0.45
    if action.kind == "scroll":
        target_y = max(0, int(item.get("absY") or 0) - 110)
        tx = float(min(max(int(item.get("cx") or VIEWPORT_W // 2), 80), VIEWPORT_W - 80))
        ty = 150.0
        if cursor is None:
            page.evaluate("(y) => window.scrollTo(0, y)", target_y)
        else:
            _smooth_scroll(page, target_y, duration_ms=1000)
            page.wait_for_timeout(300)
            _smooth_move(page, cursor, tx, ty, duration_ms=600)
        return tx, ty, 0.5, 0.42

    tx, ty = float(item["cx"]), float(item["cy"])
    if cursor is None:
        page.mouse.move(tx, ty)
    else:
        _smooth_move(page, cursor, tx, ty, duration_ms=680)
        page.wait_for_timeout(300)
    fx = round(max(0.15, min(0.85, tx / VIEWPORT_W)), 4)
    fy = round(max(0.15, min(0.85, ty / VIEWPORT_H)), 4)
    return tx, ty, fx, fy


def _act(page: Any, action: Action, item: dict[str, Any], tx: float, ty: float, on_camera: bool) -> bool:
    """Run one vetted action. The safety checks are repeated against the live element."""
    label = str(item.get("text") or action.label)
    try:
        if action.kind == "press":
            page.keyboard.press(action.text)
        elif action.kind == "click":
            if not click_is_safe(label, str(item.get("href") or "")):
                return False
            if on_camera:
                page.evaluate("([x, y]) => window.__democutClickRipple?.(x, y)", [tx, ty])
            page.mouse.click(tx, ty)
        elif action.kind == "type":
            if not field_is_typeable(str(item.get("inputType") or ""), label, str(item.get("name") or "")):
                return False
            if on_camera:
                page.evaluate("([x, y]) => window.__democutClickRipple?.(x, y)", [tx, ty])
            page.mouse.click(tx, ty)
            page.keyboard.press("ControlOrMeta+a")
            page.keyboard.type(action.text, delay=55 if on_camera else 0)
            if action.submit:
                page.wait_for_timeout(350 if on_camera else 0)
                page.keyboard.press("Enter")
        return True
    except Exception as exc:
        logger.info("Walkthrough step on '%s' did not complete: %s", label, exc)
        return False


def _describe_change(
    before: dict[str, Any],
    after: dict[str, Any],
    action: Action,
    item: dict[str, Any],
) -> str:
    """Say what an action changed on screen, in words a script writer can use."""
    if action.kind == "scroll":
        return str(item.get("blurb") or "").strip() or "comes into view"
    old_labels = {str(target["label"]) for target in before["targets"]}
    new_labels = [
        str(target["label"])
        for target in after["targets"]
        if target["label"] not in old_labels and len(str(target["label"])) <= 28
    ]
    listed = _join_names(new_labels[:3])
    if after["dialog_open"] and not before["dialog_open"]:
        return f"opens a dialog with {listed}" if listed else "opens a dialog"
    if before["dialog_open"] and not after["dialog_open"]:
        return "closes the dialog"
    if after["path"] != before["path"]:
        where = after["title"] or after["path"]
        return f"opens {where}, showing {listed}" if listed else f"opens {where}"
    if new_labels:
        return f"brings up {listed}"
    old_states = {(str(t["label"]), str(t.get("state") or "")) for t in before["targets"]}
    new_states = {(str(t["label"]), str(t.get("state") or "")) for t in after["targets"]}
    if old_states != new_states:
        return "switches the view"
    if action.kind == "type":
        return "fills in the field"
    if after["excerpt"] != before["excerpt"]:
        return "updates what the page shows"
    return ""


def _scout(
    page: Any,
    session: DirectorSession,
    treatment: Treatment,
    brief: dict[str, Any],
    source_parts: list[str],
    steps_wanted: int,
    progress: ProgressFn | None,
) -> list[Action]:
    """Explore the app off camera and keep the actions worth filming.

    Each round the director sees the current screen and proposes up to three
    actions. Every proposal is vetted, tried, and kept only if it ran and
    changed something a viewer would notice.
    """
    history: list[Action] = []
    tried: set[tuple[str, str, str]] = set()
    start_host = urllib.parse.urlparse(page.url).netloc
    stalls = 0
    for _ in range(steps_wanted * 2 + 2):
        if len(history) >= steps_wanted or stalls >= 2:
            break
        screen = _observe(page)
        screen["tried"] = tried
        source_parts.append(screen["excerpt"])
        source_parts.extend(str(target["label"]) for target in screen["targets"])
        proposals = session.next_actions(treatment, brief, screen, history, steps_wanted - len(history))
        if not proposals:
            break

        kept = 0
        for raw in proposals:
            if len(history) >= steps_wanted:
                break
            action = vet_action(raw, screen["targets"], " ".join(source_parts))
            if action is None or action.key in tried:
                continue
            tried.add(action.key)
            item = {} if action.kind == "press" else _find_item(screen["dom"], action)
            if item is None:
                continue
            tx, ty, _, _ = _approach(page, action, item, None)
            if not _act(page, action, item, tx, ty, on_camera=False):
                continue
            _settle(page, 450)
            if urllib.parse.urlparse(page.url).netloc != start_host:
                # The click left the site. Come back and leave that step out.
                try:
                    page.go_back(wait_until="domcontentloaded", timeout=CAPTURE_TIMEOUT_MS)
                except Exception:
                    return history
                _settle(page, 600)
                break
            after = _observe(page)
            action.note = _describe_change(screen, after, action, item)
            if action.kind in ("click", "press") and not action.note:
                continue
            history.append(action)
            kept += 1
            _report(
                progress,
                "scouting",
                0.08 + 0.22 * len(history) / steps_wanted,
                f"Scouting the app: step {len(history)} of {steps_wanted}",
            )
            if _screen_signature(after) != _screen_signature(screen):
                break
        stalls = 0 if kept else stalls + 1
    return history


def _open_page(context: Any, url: str, route_guard: Callable[[Any], None]) -> Any:
    page = context.new_page()
    page.route("**/*", route_guard)
    page.goto(url, wait_until="domcontentloaded", timeout=CAPTURE_TIMEOUT_MS)
    try:
        page.wait_for_load_state("networkidle", timeout=6000)
    except Exception:
        pass
    return page


def record_live_walkthrough(
    url: str,
    output_dir: Path,
    *,
    allow_local: bool = False,
    session: DirectorSession | None = None,
    brief: dict[str, Any] | None = None,
    target_duration_sec: int = DEFAULT_TARGET_SEC,
    progress: ProgressFn | None = None,
) -> LiveCaptureResult:
    """Scout ``url`` off camera, script the demo, then record the take in headless Chromium.

    The first browser context is never recorded. The director uses it to
    choose a treatment for the product and to try actions across screens. The
    script is then written for the whole take, and a second, recorded context
    replays the actions with the pointer, holding each one for as long as its
    line takes to read.
    """
    validated_url = validate_public_url(url, allow_local=allow_local)
    target_sec = clamp_target(target_duration_sec)
    session = session or open_session("")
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
    plan: DemoPlan | None = None
    recorded_steps = 0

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
        try:
            # Pass 1, off camera: pick the treatment and scout the app.
            _report(progress, "inspecting", 0.04, "Opening the app")
            scout_context = browser.new_context(
                viewport={"width": VIEWPORT_W, "height": VIEWPORT_H},
                color_scheme="dark",
            )
            try:
                page = _open_page(scout_context, validated_url, _route_guard)
                page.wait_for_timeout(600)
                _try_dismiss_cookie_banner(page)
                first = _observe(page)
                page_title = first["title"]
                page_desc = first["page_description"]
                heading_texts = [
                    str(h.get("text") or "") for h in first["dom"].get("headings") or [] if h.get("text")
                ]
                brief_data = dict(brief or {})
                brief_data.setdefault("display_name", page_title or validated_url)
                brief_data.setdefault("page_description", page_desc)
                brief_data.setdefault("url", validated_url)

                _report(progress, "directing", 0.06, "Deciding how to show this product")
                treatment = session.choose_treatment(brief_data, first, target_sec)
                steps_wanted = steps_for_target(target_sec, getattr(session.active, "seconds_per_step", 9.5))
                source_parts = [json.dumps(brief_data, ensure_ascii=False), page_title, page_desc]
                actions = _scout(page, session, treatment, brief_data, source_parts, steps_wanted, progress)
            finally:
                scout_context.close()

            _report(progress, "scripting", 0.34, "Writing the script")
            plan = session.write_plan(treatment, brief_data, actions, target_sec)

            # Pass 2, on camera: replay the scouted actions to the script.
            _report(progress, "recording", 0.4, "Recording the take")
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

            page.goto(validated_url, wait_until="domcontentloaded", timeout=CAPTURE_TIMEOUT_MS)
            try:
                page.wait_for_load_state("networkidle", timeout=6000)
            except Exception:
                pass
            page.wait_for_timeout(850)
            _try_dismiss_cookie_banner(page)

            cursor = [VIEWPORT_W * 0.5, VIEWPORT_H * 0.48]
            page.evaluate("([x, y]) => window.__democutMoveCursor?.(x, y)", cursor)
            first_chapter = plan.lines[0].chapter if plan.lines else (page_title or "Walkthrough")[:36]

            # The opening line plays over the first screen, before anything is touched.
            opening_start = elapsed()
            _smooth_move(page, cursor, VIEWPORT_W * 0.5, VIEWPORT_H * 0.36, duration_ms=650)
            page.wait_for_timeout(700)
            _smooth_move(page, cursor, VIEWPORT_W * 0.54, VIEWPORT_H * 0.55, duration_ms=800)
            hold = speech_seconds(plan.opening, plan.treatment) - (elapsed() - opening_start)
            page.wait_for_timeout(int(max(0.3, hold) * 1000))
            beats.append(
                WalkthroughBeat(
                    chapter=first_chapter,
                    start_sec=opening_start,
                    end_sec=elapsed(),
                    focus_x=0.5,
                    focus_y=0.45,
                    scale=1.12,
                    context="opening",
                    narration=plan.opening,
                )
            )

            for index, (action, line) in enumerate(zip(plan.actions, plan.lines)):
                item = {} if action.kind == "press" else _find_item(_inspect_dom_targets(page), action)
                if item is None:
                    # The page did not come back to the state the scout saw. Leave the step out.
                    continue
                started = elapsed()
                tx, ty, fx, fy = _approach(page, action, item, cursor)
                speak_sec = speech_seconds(line.narration, plan.treatment)
                scale = plan.treatment.zoom_scale
                if action.kind == "scroll":
                    scale = max(1.2, scale - 0.2)
                if action.kind != "press":
                    markers.append(
                        ClickMarker(
                            t=elapsed(),
                            x=fx,
                            y=fy,
                            scale=scale,
                            holdSec=round(max(2.0, min(6.0, speak_sec)), 2),
                        )
                    )
                if not _act(page, action, item, tx, ty, on_camera=True):
                    if action.kind != "press" and markers:
                        markers.pop()
                    continue
                page.wait_for_timeout(450)
                remaining = speak_sec - (elapsed() - started)
                page.wait_for_timeout(int(max(0.6, remaining) * 1000))
                beats.append(
                    WalkthroughBeat(
                        chapter=line.chapter,
                        start_sec=started,
                        end_sec=elapsed(),
                        focus_x=fx,
                        focus_y=fy,
                        scale=scale,
                        context=f"{action.kind} {action.label}".strip(),
                        narration=line.narration,
                    )
                )
                recorded_steps += 1
                _report(
                    progress,
                    "recording",
                    0.4 + 0.42 * (index + 1) / max(1, len(plan.actions)),
                    f"Recording the take: step {index + 1} of {len(plan.actions)}",
                )

            # The closing line plays over wherever the demo ended up.
            closing_start = elapsed()
            _smooth_move(page, cursor, VIEWPORT_W * 0.5, VIEWPORT_H * 0.46, duration_ms=700)
            hold = speech_seconds(plan.closing, plan.treatment) - (elapsed() - closing_start)
            page.wait_for_timeout(int(max(0.6, hold) * 1000))
            beats.append(
                WalkthroughBeat(
                    chapter=beats[-1].chapter,
                    start_sec=closing_start,
                    end_sec=elapsed(),
                    focus_x=0.5,
                    focus_y=0.46,
                    scale=1.12,
                    context="closing",
                    narration=plan.closing,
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
        plan=plan,
        recorded_steps=recorded_steps,
    )


# ---------------------------------------------------------------------------
# Audio and video composition for live walkthroughs
# ---------------------------------------------------------------------------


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
    target_duration_sec: int = DEFAULT_TARGET_SEC,
    progress: ProgressFn | None = None,
) -> ProjectEDL:
    """Scout, script and record a live walkthrough, then assemble a complete Studio ProjectEDL."""
    proj_dir = Path(proj_dir)
    proj_dir.mkdir(parents=True, exist_ok=True)

    api_key = (os.environ.get("FIREWORKS_API_KEY") or "").strip() if use_fireworks else ""
    model = (
        os.environ.get("FIREWORKS_PRODUCT_MODEL")
        or os.environ.get("FIREWORKS_DIRECTOR_MODEL")
        or "auto"
    )
    session = open_session(api_key, model)
    brief_data: dict[str, Any] = {}
    if brief is not None:
        brief_data = _brief_for_prompt(brief)
        brief_data.pop("screenshots", None)
    if (display_name or "").strip():
        brief_data["display_name"] = (display_name or "").strip()

    capture = record_live_walkthrough(
        live_url,
        proj_dir,
        allow_local=allow_local,
        session=session,
        brief=brief_data,
        target_duration_sec=target_duration_sec,
        progress=progress,
    )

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

    narrations = [beat.narration for beat in capture.beats]
    _report(progress, "narrating", 0.84, "Recording the narration")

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

        _report(progress, "assembling", 0.94, "Building the project")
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
            words, final_duration, silence_threshold=1.2, scripted=True
        )

        # Steps that share a chapter title get one chapter card, at the first of them.
        chapters: list[ChapterMarker] = []
        for idx, beat in enumerate(capture.beats):
            if chapters and chapters[-1].title == beat.chapter[:60]:
                continue
            chapters.append(
                ChapterMarker(
                    id=f"ch_{len(chapters)}",
                    time=round(min(beat_starts[idx], max(0.0, final_duration - 0.2)), 3),
                    title=beat.chapter[:60],
                    durationSec=2.4,
                    enabled=True,
                )
            )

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
        plan = capture.plan
        if plan is not None:
            edl.generation = GenerationReceipt(
                engine="nexus" if plan.engine == "nexus" else "local",
                model=plan.model,
                latencyMs=plan.latency_ms,
                style=plan.treatment.style,
                targetDurationSec=plan.target_sec,
                plannedSteps=len(plan.actions),
                recordedSteps=capture.recorded_steps,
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
    target_duration_sec: int = DEFAULT_TARGET_SEC,
    progress: ProgressFn | None = None,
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
                target_duration_sec=target_duration_sec,
                progress=progress,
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
                    target_duration_sec=target_duration_sec,
                    progress=progress,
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
