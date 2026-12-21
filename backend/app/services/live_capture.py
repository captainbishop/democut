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
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, Literal

import httpx
import numpy as np

from ..models import (
    CaptionStyle,
    CursorStyle,
    ChapterMarker,
    ClickMarker,
    CutSegment,
    GenerationReceipt,
    PointerTrack,
    ProjectEDL,
    SourceMedia,
    TITLE_CARD_MAX_SEC,
    TitleCard,
    TranscriptWord,
    VideoStyle,
    WalkthroughFormat,
    WaveformData,
)
from ..sound_models import EffectsSound, MusicSound, SoundDesign
from .analyzer import analyze_transcript
from .autozoom import CLICK_MARKER_LEAD_IN_SEC, merge_click_markers
from .ffmpeg_utils import (
    compute_waveform_peaks,
    normalize_to_cfr,
    probe_video,
    resolve_ffmpeg,
)
from .pointer import PointerRecorder, pointer_position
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

from .walkthrough_look import (
    END_CARD_SEC,
    INTRO_CARD_SEC,
    MAX_SECTION_CARDS,
    PAGE_COLORS_SCRIPT,
    SECTION_CARD_SEC,
    LIGHT_STAGE,
    Look,
    end_line,
    finish_look,
    offered_themes,
    read_look,
    wordmark_text,
)
from .themes import apply_theme
from .walkthrough_director import (
    AUTH_ACTION_RE,
    AUTH_PATH_RE,
    DEFAULT_TARGET_SEC,
    MIN_TARGET_SEC,
    Action,
    DemoPlan,
    DirectorSession,
    Treatment,
    _join_names,
    clamp_target,
    click_is_safe,
    field_is_typeable,
    is_page_link,
    list_targets,
    open_session,
    speech_seconds,
    steps_for_target,
    vet_action,
    walkthrough_models,
)

logger = logging.getLogger(__name__)

# stage name, fraction done (0 to 1), message for the person waiting
ProgressFn = Callable[[str, float, str], None]

VIEWPORT_W = 1280
# A page that is up within this long loads under the intro card. A slower one has its loading cut.
INTRO_COVERS_LOAD_SEC = 2.5
VIEWPORT_H = 720
CAPTURE_TIMEOUT_MS = 22_000
GITHUB_API_TIMEOUT_SEC = 5.0
XFADE_SEC = 0.02
FILM_LENGTH_SHARE = 0.85
SHORT_TAKE_SEC = 25
SHORT_INTRO_SEC = 2.0
SHORT_END_SEC = 2.4

_COOKIE_DISMISS_RE = re.compile(
    r"^(accept(\s+all)?|allow(\s+all)?|got\s*it|i\s+understand|agree|ok|dismiss)$",
    re.I,
)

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
    # Markers that frame something other than the pointer, such as a dialog a click opened.
    pinned_markers: frozenset[int] = frozenset()
    duration: float = 0.0
    plan: DemoPlan | None = None
    recorded_steps: int = 0
    pointer: PointerTrack | None = None
    notes: list[str] = field(default_factory=list)
    cards: list[TitleCard] = field(default_factory=list)
    look: Look | None = None
    # When the take ended on its own clock. The browser can keep recording a little past that.
    take_sec: float = 0.0


SIGN_IN_NOTE = "The app asks for sign-in, so this walkthrough covers the public pages."
_PUBLIC_PAGE_RE = re.compile(
    r"\b(docs?|documentation|features?|pricing|plans?|about|how\s+it\s+works|product|guides?|examples?|"
    r"showcase|blog|faq|changelog|tour|demo)\b",
    re.I,
)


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
    pointer: PointerRecorder | None = None,
) -> None:
    x0, y0 = cur[0], cur[1]
    step_ms = max(12, duration_ms // max(1, steps))
    if pointer is not None:
        pointer.hold()
    for i in range(1, steps + 1):
        u = i / float(steps)
        eased = u * u * (3.0 - 2.0 * u)
        nx = x0 + (target_x - x0) * eased
        ny = y0 + (target_y - y0) * eased
        try:
            page.mouse.move(nx, ny)
        except Exception:
            break
        if pointer is not None:
            pointer.move(nx, ny)
        page.wait_for_timeout(step_ms)
    cur[0], cur[1] = target_x, target_y


def _smooth_scroll(
    page: Any,
    target_y: int,
    duration_ms: int = 900,
    steps: int = 28,
    pointer: PointerRecorder | None = None,
) -> None:
    try:
        start_y = int(page.evaluate("() => Math.round(window.scrollY || 0)"))
    except Exception:
        return
    if abs(target_y - start_y) < 12:
        return
    if pointer is not None:
        pointer.event("scroll")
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
          // Button and link labels are not sentences a narrator can read out.
          if (node.matches("button, a, input, select, textarea, [role='button'], [role='tab']")) continue;
          const said = clean(node.innerText);
          if (said) blurb += " " + (/[.!?:]$/.test(said) ? said : said + ".");
        }
        // Block headings span the page; the camera wants where the words are.
        const range = document.createRange();
        range.selectNodeContents(el);
        const inked = range.getBoundingClientRect();
        headings.push({
          tag: el.tagName.toLowerCase(),
          text,
          blurb: clean(blurb).slice(0, 240),
          absY: Math.round(rect.top + window.scrollY),
          ...box(inked.width > 0 && inked.height > 0 ? inked : rect),
        });
      }

      const controls = [];
      const selector = "button, summary, [role='tab'], [role='switch'], [role='button'], a[href]";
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
    pointer: PointerRecorder | None = None,
) -> tuple[float, float, float, float]:
    """Bring the target into reach. Returns the pointer position and where the camera should look.

    With a ``cursor`` the move is acted out for the recording, and ``pointer``
    keeps its path. Without one it happens instantly, which is what the
    off-camera scout wants.
    """
    if action.kind == "press":
        return VIEWPORT_W * 0.5, VIEWPORT_H * 0.45, 0.5, 0.45
    if action.kind == "scroll":
        target_y = max(0, int(item.get("absY") or 0) - 110)
        if target_y < VIEWPORT_H * 0.4:
            # A heading near the top is shown with the top of the page, header and links included.
            target_y = 0
        tx = float(min(max(int(item.get("cx") or VIEWPORT_W // 2), 80), VIEWPORT_W - 80))
        ty = 150.0
        if cursor is None:
            page.evaluate("(y) => window.scrollTo(0, y)", target_y)
        else:
            _smooth_scroll(page, target_y, duration_ms=1000, pointer=pointer)
            page.wait_for_timeout(300)
            settled = _find_item(_inspect_dom_targets(page), action)
            if settled is not None:
                tx = float(min(max(int(settled.get("cx") or tx), 80), VIEWPORT_W - 80))
                ty = float(min(max(int(settled.get("cy") or ty), 40), VIEWPORT_H - 40))
            _smooth_move(page, cursor, tx, ty, duration_ms=600, pointer=pointer)
        return tx, ty, 0.5, 0.42

    tx, ty = float(item["cx"]), float(item["cy"])
    if cursor is None:
        page.mouse.move(tx, ty)
    else:
        _smooth_move(page, cursor, tx, ty, duration_ms=680, pointer=pointer)
        page.wait_for_timeout(300)
    fx = round(max(0.15, min(0.85, tx / VIEWPORT_W)), 4)
    fy = round(max(0.15, min(0.85, ty / VIEWPORT_H)), 4)
    return tx, ty, fx, fy


def _act(
    page: Any,
    action: Action,
    item: dict[str, Any],
    tx: float,
    ty: float,
    on_camera: bool,
    pointer: PointerRecorder | None = None,
) -> bool:
    """Run one vetted action. The safety checks are repeated against the live element.

    On camera, ``pointer`` notes each click and keystroke as it happens.
    """
    label = str(item.get("text") or action.label)

    def note(kind: str) -> None:
        if pointer is not None:
            pointer.event(kind)

    try:
        if action.kind == "press":
            note("key")
            page.keyboard.press(action.text)
        elif action.kind == "click":
            if not click_is_safe(label, str(item.get("href") or "")):
                return False
            note("click")
            page.mouse.click(tx, ty)
        elif action.kind == "type":
            if not field_is_typeable(str(item.get("inputType") or ""), label, str(item.get("name") or "")):
                return False
            note("click")
            page.mouse.click(tx, ty)
            page.keyboard.press("ControlOrMeta+a")
            if on_camera:
                # One character at a time, so each keystroke gets its own time.
                for char in action.text:
                    note("key")
                    page.keyboard.type(char)
                    page.wait_for_timeout(55)
            else:
                page.keyboard.type(action.text)
            if action.submit:
                page.wait_for_timeout(350 if on_camera else 0)
                note("key")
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


_OVERLAY_PROBE = """
() => {
  const vw = window.innerWidth, vh = window.innerHeight;
  const fits = (r) => r.width > 120 && r.height > 80 && r.width < vw * 0.92 && r.height <= vh
    && r.right > 0 && r.bottom > 0 && r.left < vw && r.top < vh;
  const box = (r) => ({cx: r.left + r.width / 2, cy: r.top + r.height / 2, w: r.width, h: r.height});
  const seen = (el) => {
    const s = getComputedStyle(el);
    return s.visibility !== "hidden" && s.display !== "none" && Number(s.opacity) > 0.05;
  };
  for (const el of document.querySelectorAll("[role='dialog'], [aria-modal='true'], dialog[open]")) {
    const r = el.getBoundingClientRect();
    if (fits(r) && seen(el)) return box(r);
  }
  let el = document.elementFromPoint(vw / 2, vh / 2);
  while (el && el !== document.body && el !== document.documentElement) {
    const s = getComputedStyle(el);
    if ((s.position === "fixed" || s.position === "absolute") && parseInt(s.zIndex, 10) >= 10) {
      const r = el.getBoundingClientRect();
      if (fits(r) && seen(el)) return box(r);
    }
    el = el.parentElement;
  }
  return null;
}
"""


def _overlay_box(page: Any) -> dict[str, float] | None:
    """The dialog or floating panel in front of the page, if there is one."""
    try:
        found = page.evaluate(_OVERLAY_PROBE)
    except Exception:
        return None
    return found if isinstance(found, dict) else None


def _screen_replaced(page: Any, text_before: str) -> bool:
    """True when most of the visible text is different, as when an app swaps views in place."""
    if not text_before:
        return False
    try:
        text_after = str(_inspect_dom_targets(page).get("excerpt") or "")
    except Exception:
        return False
    return SequenceMatcher(None, text_before, text_after).ratio() < 0.5


def _release_zoom(markers: list[ClickMarker], now: float) -> None:
    """End the latest zoom just after the click, so what the click brought up is not cropped."""
    marker = markers[-1]
    hold = round(max(0.5, min(marker.holdSec, now - marker.t + 0.25)), 2)
    markers[-1] = marker.model_copy(update={"holdSec": hold})


def _zoom_frame(item: dict[str, Any], kind: str, scale: float) -> tuple[float, float, float] | None:
    """Where to point the camera for a step, and how far in, so the element and some context fit.

    Returns None when the element is too large for a zoom to help.
    """
    try:
        cx, cy = float(item["cx"]), float(item["cy"])
    except (KeyError, TypeError, ValueError):
        return None
    w = max(40.0, float(item.get("w") or 0))
    h = max(20.0, float(item.get("h") or 0))
    if kind == "scroll":
        # A heading is shown with the text under it.
        cy += 70.0
        h += 140.0
    region_w, region_h = w + 220.0, h + 160.0
    fit = min(VIEWPORT_W / region_w, VIEWPORT_H / region_h)
    scale = round(min(scale, fit), 3)
    if scale < 1.1:
        return None
    half_w, half_h = 0.5 / scale, 0.5 / scale
    fx = min(max(cx / VIEWPORT_W, half_w), 1.0 - half_w)
    fy = min(max(cy / VIEWPORT_H, half_h), 1.0 - half_h)
    return round(fx, 4), round(fy, 4), scale


_BLANK_SAMPLE_W, _BLANK_SAMPLE_H = 320, 180


def _frame_gray(video_path: Path, t: float) -> np.ndarray | None:
    """One frame of the video at ``t`` as a small grayscale array."""
    cmd = [
        resolve_ffmpeg(), "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(video_path),
        "-frames:v", "1", "-vf", f"scale={_BLANK_SAMPLE_W}:{_BLANK_SAMPLE_H}",
        "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=30)
    except Exception:
        return None
    size = _BLANK_SAMPLE_W * _BLANK_SAMPLE_H
    if proc.returncode != 0 or len(proc.stdout) < size:
        return None
    return np.frombuffer(proc.stdout[:size], dtype=np.uint8).reshape(_BLANK_SAMPLE_H, _BLANK_SAMPLE_W)


def zoom_region_is_blank(gray: np.ndarray, x: float, y: float, scale: float) -> bool:
    """True when the area a zoom would fill has nothing on it: one flat colour or a soft gradient."""
    rows, cols = gray.shape
    half_w, half_h = cols / scale / 2, rows / scale / 2
    left, right = int(max(0, x * cols - half_w)), int(min(cols, x * cols + half_w))
    top, bottom = int(max(0, y * rows - half_h)), int(min(rows, y * rows + half_h))
    region = gray[top:bottom, left:right].astype(np.float32)
    if region.size < 16:
        return True
    marked = float(np.mean(np.abs(region - np.median(region)) > 24))
    return float(region.std()) < 6.0 or marked < 0.005


def _check_zooms(zooms: list[Any], video_path: Path) -> list[Any]:
    """Drop each zoom whose framed area is blank in the recorded frame, so that step stays on the full frame."""
    kept = []
    for zoom in zooms:
        acted_at = zoom.start + CLICK_MARKER_LEAD_IN_SEC
        gray = _frame_gray(video_path, min(zoom.end, acted_at + 0.4))
        if gray is not None and zoom_region_is_blank(gray, zoom.targetX, zoom.targetY, zoom.scale):
            logger.info("Zoom at %.2fs framed a blank area and was left out", zoom.start)
            continue
        kept.append(zoom)
    return [z.model_copy(update={"id": f"z_{i}"}) for i, z in enumerate(kept)]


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


def _page_content(dom: dict[str, Any]) -> dict[str, Any]:
    """Headings with their text, button labels and visible copy, for the script writers."""
    sections = [
        {"heading": str(h.get("text") or ""), "blurb": str(h.get("blurb") or "")}
        for h in dom.get("headings") or []
        if h.get("text")
    ]
    controls = [
        str(t["label"]) for t in list_targets(dom, VIEWPORT_H) if t["kind"] == "control"
    ]
    return {"page_sections": sections[:12], "page_controls": controls[:8], "page_excerpt": str(dom.get("excerpt") or "")}


def _top_up(
    actions: list[Action], dom: dict[str, Any], steps_wanted: int, more_passes: bool = True
) -> list[Action]:
    """Add steps that work on any page until the take has as many steps as its length needs.

    First every section not yet shown, top to bottom, then a return to the top
    with a hover on each main control, then a second pass over the sections.
    ``dom`` is the page as the scout left it, scrolled back to the top.
    """
    if len(actions) >= steps_wanted:
        return actions
    out = list(actions)
    shown = {a.label.casefold() for a in actions if a.kind == "scroll"}
    touched = {a.label.casefold() for a in actions if a.kind in ("hover", "click", "type")}
    headings = [
        h for h in sorted(dom.get("headings") or [], key=lambda h: int(h.get("absY") or 0))
        if str(h.get("text") or "").strip()
    ]

    def scroll_to(h: dict[str, Any]) -> Action:
        label = re.sub(r"\s+", " ", str(h["text"])).strip()
        return Action("scroll", label, "heading", note=str(h.get("blurb") or "").strip() or "comes into view")

    for h in headings:
        if len(out) >= steps_wanted:
            return out
        if str(h["text"]).strip().casefold() not in shown:
            out.append(scroll_to(h))
            shown.add(str(h["text"]).strip().casefold())
    if not more_passes:
        return out

    primary = [
        t for t in list_targets(dom, VIEWPORT_H) if t["kind"] in ("control", "input")
    ][:4]
    passes = 0
    while len(out) < steps_wanted and passes < 4 and (headings or primary):
        passes += 1
        if headings and len(out) < steps_wanted:
            # Back to the top of the page, where the main controls are.
            out.append(scroll_to(headings[0]))
        for target in primary:
            if len(out) >= steps_wanted:
                break
            if passes == 1 and target["label"].casefold() in touched:
                continue
            out.append(Action("hover", str(target["label"]), str(target["kind"])))
        for h in headings[1:]:
            if len(out) >= steps_wanted:
                break
            out.append(scroll_to(h))
    return out


def _needs_sign_in(dom: dict[str, Any]) -> bool:
    if dom.get("authWall"):
        return True
    return any(
        AUTH_ACTION_RE.search(str(item.get("text") or "")) or AUTH_PATH_RE.search(str(item.get("href") or ""))
        for item in dom.get("controls") or []
    )


def _visit_public_pages(
    page: Any, actions: list[Action], steps_wanted: int, start_host: str, max_pages: int = 3
) -> list[Action]:
    """Off camera, open other public pages of the site and add a step for each and its sections.

    Each visit is a click on a same-site link from the top of the current page,
    followed by a scroll through the new page's sections.
    """
    out = list(actions)
    visited = {a.label.casefold() for a in actions if a.kind == "click"}
    for _ in range(max_pages):
        if len(out) >= steps_wanted:
            break
        try:
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(200)
        except Exception:
            break
        dom = _inspect_dom_targets(page)
        links = [
            t for t in list_targets(dom, VIEWPORT_H)
            if t["kind"] == "control"
            and is_page_link(str(t.get("href") or ""))
            and click_is_safe(str(t["label"]), str(t.get("href") or ""))
            and str(t["label"]).casefold() not in visited
        ]
        links.sort(key=lambda t: 0 if _PUBLIC_PAGE_RE.search(str(t["label"])) else 1)
        if not links:
            break
        target = links[0]
        visited.add(str(target["label"]).casefold())
        action = Action("click", str(target["label"]), "control")
        item = _find_item(dom, action)
        if item is None:
            continue
        before = _observe(page)
        if out and out[-1].kind == "scroll":
            # Back to the top first, where the site's links are.
            headings = sorted(dom.get("headings") or [], key=lambda h: int(h.get("absY") or 0))
            if headings and out[-1].label.casefold() != str(headings[0]["text"]).strip().casefold():
                out.append(Action("scroll", re.sub(r"\s+", " ", str(headings[0]["text"])).strip(), "heading",
                                  note=str(headings[0].get("blurb") or "").strip() or "comes into view"))
        if not _act(page, action, item, float(item["cx"]), float(item["cy"]), on_camera=False):
            continue
        _settle(page, 600)
        if urllib.parse.urlparse(page.url).netloc != start_host:
            try:
                page.go_back(wait_until="domcontentloaded", timeout=CAPTURE_TIMEOUT_MS)
                _settle(page, 400)
            except Exception:
                break
            continue
        after = _observe(page)
        action.note = _describe_change(before, after, action, item) or f"opens {after['title'] or after['path']}"
        out.append(action)
        out = _top_up(out, after["dom"], steps_wanted, more_passes=False)
    return out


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
    pinned: set[int] = set()
    page_title = ""
    page_desc = ""
    heading_texts: list[str] = []
    video_file: Path | None = None
    plan: DemoPlan | None = None
    recorded_steps = 0
    pointer: PointerRecorder | None = None
    notes: list[str] = []
    cards: list[TitleCard] = []
    look: Look | None = None
    intro_sec, end_sec = INTRO_CARD_SEC, END_CARD_SEC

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
                try:
                    look = read_look(page.evaluate(PAGE_COLORS_SCRIPT) or {})
                except Exception:
                    look = read_look({})
                first["look"] = {**look.for_director(), "themes": offered_themes(look)}
                brief_data = dict(brief or {})
                brief_data.setdefault("headline", str(first["dom"].get("h1") or ""))
                brief_data.setdefault("display_name", page_title or validated_url)
                brief_data.setdefault("page_description", page_desc)
                brief_data.setdefault("url", validated_url)

                _report(progress, "directing", 0.06, "Deciding how to show this product")
                if _needs_sign_in(first["dom"]):
                    notes.append(SIGN_IN_NOTE)
                    brief_data.setdefault("note", SIGN_IN_NOTE)
                treatment = session.choose_treatment(brief_data, first, target_sec)
                if treatment.theme and treatment.theme != look.theme:
                    look = finish_look(treatment.theme, look.page_dark, look.brand)
                # The intro and end cards hold the take still, so the steps get what is left.
                steps_wanted = steps_for_target(
                    round(target_sec - INTRO_CARD_SEC - END_CARD_SEC),
                    getattr(session.active, "seconds_per_step", 9.5),
                )
                max_sections = min(MAX_SECTION_CARDS, max(1, round(steps_wanted / 3)))
                if target_sec < SHORT_TAKE_SEC:
                    # A short take has no room for section cards, and its other cards are briefer.
                    intro_sec, end_sec, max_sections = SHORT_INTRO_SEC, SHORT_END_SEC, 0
                source_parts = [json.dumps(brief_data, ensure_ascii=False), page_title, page_desc]
                actions = _scout(page, session, treatment, brief_data, source_parts, steps_wanted, progress)
                # Whatever the director found, the take gets enough steps to fill its length.
                try:
                    page.evaluate("() => window.scrollTo(0, 0)")
                    page.wait_for_timeout(250)
                except Exception:
                    pass
                settled_dom = _inspect_dom_targets(page)
                content = _page_content(settled_dom if settled_dom.get("headings") else first["dom"])
                for key, value in content.items():
                    brief_data.setdefault(key, value)
                scouted = len(actions)
                # Every section of this page first, then the site's other public pages.
                actions = _top_up(actions, settled_dom or first["dom"], steps_wanted, more_passes=False)
                actions = _visit_public_pages(
                    page, actions, steps_wanted, urllib.parse.urlparse(page.url).netloc
                )
                try:
                    page.evaluate("() => window.scrollTo(0, 0)")
                    page.wait_for_timeout(200)
                except Exception:
                    pass
                actions = _top_up(actions, _inspect_dom_targets(page) or settled_dom or first["dom"], steps_wanted)
                if len(actions) > scouted:
                    logger.info("Walkthrough topped up from %d to %d steps", scouted, len(actions))
            finally:
                scout_context.close()

            _report(progress, "scripting", 0.34, "Writing the script")
            # Section cards take their time out of the narration.
            speech_target = max(
                8, round(target_sec - INTRO_CARD_SEC - END_CARD_SEC - max(1, max_sections) * SECTION_CARD_SEC)
            )
            plan = session.write_plan(treatment, brief_data, actions, speech_target, max_sections)
            plan.target_sec = target_sec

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
            rec_start = time.perf_counter()

            def elapsed() -> float:
                return round(max(0.0, time.perf_counter() - rec_start), 3)

            # The cursor is not part of the page. Its path is kept on the same
            # clock as the zoom markers and drawn over the footage afterwards.
            pointer = PointerRecorder(elapsed, VIEWPORT_W, VIEWPORT_H)

            page.goto(validated_url, wait_until="domcontentloaded", timeout=CAPTURE_TIMEOUT_MS)
            try:
                page.wait_for_load_state("networkidle", timeout=6000)
            except Exception:
                pass
            page.wait_for_timeout(850)
            _try_dismiss_cookie_banner(page)

            cursor = [VIEWPORT_W * 0.5, VIEWPORT_H * 0.48]
            pointer.move(cursor[0], cursor[1])

            # Seconds of loading at the head of the take that the finished video leaves out.
            trimmed = [0.0]

            def hold_for_card(kind: str, seconds: float, lines: list[str], **extra: Any) -> None:
                """Hold the take still for as long as the card covers it."""
                start = elapsed()
                page.wait_for_timeout(int(seconds * 1000))
                if kind == "title":
                    if start <= INTRO_COVERS_LOAD_SEC:
                        # A quick page loads under the intro.
                        start = 0.0
                    else:
                        # A slow one would stretch the card, so the loading is cut and the card keeps its length.
                        start = max(0.0, start - 0.4)
                        trimmed[0] = start
                cards.append(
                    TitleCard(
                        id=f"card_{len(cards)}",
                        start=round(start, 3),
                        duration=round(min(10.0, elapsed() - start), 3),
                        lines=lines,
                        kind=kind,
                        animation="words",
                        **extra,
                    )
                )
                pointer.hold()

            hold_for_card("title", intro_sec, [plan.intro_card] if plan.intro_card else [])
            first_chapter = plan.lines[0].chapter if plan.lines else (page_title or "Walkthrough")[:36]

            # The opening line plays over the first screen, before anything is touched.
            opening_start = elapsed()
            _smooth_move(
                page, cursor, VIEWPORT_W * 0.5, VIEWPORT_H * 0.36, duration_ms=650, pointer=pointer
            )
            page.wait_for_timeout(700)
            _smooth_move(
                page, cursor, VIEWPORT_W * 0.54, VIEWPORT_H * 0.55, duration_ms=800, pointer=pointer
            )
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
                    logger.info("Walkthrough step %s '%s' was not on screen and was left out", action.kind, action.label)
                    continue
                section = plan.section_cards.get(index)
                if section:
                    hold_for_card("section", SECTION_CARD_SEC, [section])
                started = elapsed()
                tx, ty, fx, fy = _approach(page, action, item, cursor, pointer)
                speak_sec = speech_seconds(line.narration, plan.treatment)
                scale = plan.treatment.zoom_scale
                if action.kind == "scroll":
                    scale = max(1.2, scale - 0.2)
                frame = None
                text_before = ""
                if action.kind != "press":
                    dom_before = _inspect_dom_targets(page)
                    text_before = str(dom_before.get("excerpt") or "")
                    settled = _find_item(dom_before, action) or item
                    frame = _zoom_frame(settled, action.kind, scale)
                if frame is not None:
                    fx, fy, scale = frame
                    markers.append(
                        ClickMarker(
                            t=elapsed(),
                            x=fx,
                            y=fy,
                            scale=scale,
                            holdSec=round(max(2.0, min(6.0, speak_sec)), 2),
                        )
                    )
                acting = elapsed()
                url_before = page.url
                overlay_before = _overlay_box(page) if action.kind == "click" else None
                if not _act(page, action, item, tx, ty, on_camera=True, pointer=pointer):
                    if frame is not None and markers:
                        markers.pop()
                    pointer.forget_events(acting)
                    continue
                if action.kind == "click" and is_page_link(str(item.get("href") or "")):
                    try:
                        page.wait_for_url(lambda u: u != url_before, timeout=8000)
                        page.wait_for_load_state("domcontentloaded", timeout=8000)
                    except Exception:
                        pass
                page.wait_for_timeout(450)
                remaining = speak_sec - (elapsed() - started)
                if action.kind == "click" and frame is not None and markers:
                    overlay = _overlay_box(page)
                    opened = overlay is not None and overlay_before is None
                    if opened or page.url != url_before or _screen_replaced(page, text_before):
                        # The click changed the screen. Staying on the button would crop the result.
                        _release_zoom(markers, elapsed())
                        follow = _zoom_frame(overlay, "click", plan.treatment.zoom_scale) if opened else None
                        if follow is not None:
                            fx, fy, scale = follow
                            pinned.add(len(markers))
                            markers.append(
                                ClickMarker(
                                    t=elapsed() + 0.45,
                                    x=fx,
                                    y=fy,
                                    scale=scale,
                                    holdSec=round(max(1.2, min(6.0, remaining - 0.45)), 2),
                                )
                            )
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

            # Last resort when the steps ran short: a slow return to the top of the page.
            closing_sec = speech_seconds(plan.closing, plan.treatment) + 0.9 + end_sec
            short_by = target_sec - (elapsed() - trimmed[0] + closing_sec + 0.5)
            if short_by > 1.0:
                logger.info("Walkthrough ran %.1fs short of its length, holding before the closing", short_by)
                hold_start = elapsed()
                _smooth_scroll(page, 0, duration_ms=int(min(short_by, 3.0) * 1000))
                page.wait_for_timeout(int(max(0.0, short_by - (elapsed() - hold_start)) * 1000))

            # The closing line plays over wherever the demo ended up.
            closing_start = elapsed()
            _smooth_move(
                page, cursor, VIEWPORT_W * 0.5, VIEWPORT_H * 0.46, duration_ms=700, pointer=pointer
            )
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
            host = urllib.parse.urlparse(validated_url).hostname or ""
            hold_for_card(
                "end",
                end_sec,
                [end_line(host)],
                wordmark=wordmark_text(str(brief_data.get("display_name") or page_title or host)),
            )

            pointer.hold()
            take_end = elapsed()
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
        pinned_markers=frozenset(pinned),
        duration=probe.duration,
        take_sec=take_end,
        plan=plan,
        recorded_steps=recorded_steps,
        pointer=pointer.track(duration=probe.duration) if pointer is not None else None,
        notes=notes,
        cards=cards,
        look=look,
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


def _trim_tail(video_path: Path, seconds: float) -> float:
    """Cut a video to its first ``seconds``. Returns the new length, or 0 if it could not be cut."""
    trimmed = video_path.with_name(f"{video_path.stem}.trim{video_path.suffix}")
    cmd = [resolve_ffmpeg(), "-y", "-i", str(video_path), "-t", f"{seconds:.3f}", "-c", "copy", str(trimmed)]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=120)
        length = probe_video(trimmed).duration
        if length <= 0:
            return 0.0
        trimmed.replace(video_path)
        return length
    except Exception:
        logger.warning("Could not trim the recording to the end of the take")
        return 0.0
    finally:
        trimmed.unlink(missing_ok=True)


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


def generated_sound(format: str = "tour", narration: bool = True) -> SoundDesign:
    """Sound for a generated walkthrough: effects on and the calm bed.

    A tour keeps the bed quiet under the voice. A film puts the music up front.
    Narration off mutes the voice but keeps it, so unmuting brings it back.
    """
    sound = SoundDesign(
        music=MusicSound(track="calm", volume=0.3 if format == "film" else 0.14, duck=0.7),
        effects=EffectsSound(enabled=True, clicks=True, typing=True, whoosh=True),
    )
    sound.voice.muted = not narration
    return sound


def film_target(target_sec: int) -> int:
    """A film aims near the low end of the length asked for."""
    return max(MIN_TARGET_SEC, round(target_sec * FILM_LENGTH_SHARE))


def _clear_of_cards(start: float, length: float, spans: list[tuple[float, float]]) -> float:
    """The first start at or after ``start`` where a line of ``length`` seconds overlaps no card."""
    moved = True
    while moved:
        moved = False
        for card_start, card_end in spans:
            if start < card_end and start + length > card_start:
                start = card_end + 0.15
                moved = True
    return start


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
    format: WalkthroughFormat = "tour",
    narration: bool | None = None,
) -> ProjectEDL:
    """Scout, script and record a live walkthrough, then assemble a complete Studio ProjectEDL.

    ``format`` is ``film`` (title cards carry the story over music) or
    ``tour`` (narrated, with captions). ``narration`` defaults to off for a
    film and on for a tour.
    """
    format = "film" if format == "film" else "tour"
    voice_on = (format == "tour") if narration is None else bool(narration)
    requested_sec = clamp_target(target_duration_sec)
    proj_dir = Path(proj_dir)
    proj_dir.mkdir(parents=True, exist_ok=True)

    api_key = (os.environ.get("FIREWORKS_API_KEY") or "").strip() if use_fireworks else ""
    session = open_session(api_key, walkthrough_models())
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
        target_duration_sec=film_target(requested_sec) if format == "film" else requested_sec,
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
    if 0 < capture.take_sec < video_duration - 0.3:
        # Still frames recorded after the take ended would sit under the end card and stretch it.
        video_duration = _trim_tail(normalized_path, capture.take_sec + 0.1) or video_duration

    narrations = [beat.narration for beat in capture.beats]
    _report(progress, "narrating", 0.84, "Recording the narration")

    beat_wavs: list[Path] = []
    beat_samples: list[np.ndarray] = []
    beat_starts: list[float] = []
    beat_ends: list[float] = []

    # Lines keep clear of the intro and section cards. The end card waits for the last line instead.
    card_spans = [(card.start, card.start + card.duration) for card in capture.cards if card.kind != "end"]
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
            dur_sec = samples.size / float(AUDIO_SAMPLE_RATE)
            actual_start = _clear_of_cards(max(desired_start, next_free_sec), dur_sec, card_spans)
            beat_starts.append(round(actual_start, 3))
            beat_ends.append(round(actual_start + dur_sec, 3))
            next_free_sec = actual_start + dur_sec + 0.35

        total_audio_sec = max(video_duration, (beat_ends[-1] + 0.4) if beat_ends else video_duration)
        closing_card = capture.cards[-1] if capture.cards and capture.cards[-1].kind == "end" else None
        if closing_card is not None and beat_ends and beat_ends[-1] + 0.3 > closing_card.start:
            # The voice ran past where the end card was recorded, so the card moves to follow it.
            moved = closing_card.model_copy(update={"start": round(beat_ends[-1] + 0.3, 3)})
            capture.cards[-1] = moved
            total_audio_sec = max(total_audio_sec, moved.start + moved.duration)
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
        # The pauses in a walkthrough are the screen being shown, and the take was
        # timed to the length asked for. They stay listed, switched off, for the
        # Studio to tighten if wanted.
        for cut in cuts:
            if cut.reason == "silence":
                cut.enabled = False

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
                    # In a film the section cards name each part instead.
                    enabled=format != "film",
                )
            )

        samples = capture.pointer.samples if capture.pointer is not None else []
        clamped_markers = []
        for index, m in enumerate(capture.click_markers):
            x, y = m.x, m.y
            # Where the pointer was when the step settled is where the action happened.
            if index not in capture.pinned_markers and samples and samples[0][0] <= m.t <= samples[-1][0]:
                x, y = pointer_position(samples, m.t, 0.0)
            clamped_markers.append(
                ClickMarker(
                    t=min(m.t, max(0.5, final_duration - 0.5)),
                    x=min(1.0, max(0.0, x)),
                    y=min(1.0, max(0.0, y)),
                    scale=m.scale,
                    holdSec=m.holdSec,
                )
            )
        zooms = merge_click_markers([], clamped_markers, final_duration)
        zooms = _check_zooms(zooms, normalized_path)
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
        if capture.pointer is not None:
            edl.pointer = capture.pointer.within(final_duration)
        edl.sound = generated_sound(format, voice_on)
        look = capture.look or finish_look(LIGHT_STAGE, False, None)
        apply_theme(edl.style, look.theme)
        edl.style.accentColor = look.accent
        edl.style.captions.enabled = format == "tour"
        edl.style.cursor = CursorStyle(size=1.35, clickEffect="ripple", clickColor=look.accent)
        edl.cards = _fit_cards(capture.cards, final_duration, resolved_name)
        opening = edl.cards[0] if edl.cards else None
        if opening is not None and opening.kind == "title" and opening.start > 0.3:
            # A slow site was still loading before the intro card could cover it.
            edl.cuts.insert(
                0, CutSegment(id="cut_loading", start=0.0, end=opening.start, reason="manual", enabled=True)
            )
        plan = capture.plan
        if plan is not None:
            edl.generation = GenerationReceipt(
                engine="nexus" if plan.engine == "nexus" else "local",
                model=plan.model,
                latencyMs=plan.latency_ms,
                style=plan.treatment.style,
                targetDurationSec=requested_sec,
                plannedSteps=len(plan.actions),
                recordedSteps=capture.recorded_steps,
                recordedDurationSec=round(final_duration, 2),
                fallbacks=plan.fallbacks[:6],
                notes=list(capture.notes),
                format=format,
                narration=voice_on,
                theme=look.theme,
                accentColor=look.accent,
                look=look.reason,
            )
        (proj_dir / "edl.json").write_text(edl.model_dump_json(indent=2), encoding="utf-8")
        return edl
    finally:
        for wav_p in beat_wavs:
            wav_p.unlink(missing_ok=True)


def _fit_cards(cards: list[TitleCard], duration: float, name: str) -> list[TitleCard]:
    """Keep each card inside the finished video and put the product name on the end card."""
    kept = []
    for index, card in enumerate(cards):
        start = min(card.start, max(0.0, duration - 1.0))
        length = max(1.0, min(card.duration, duration - start))
        if card.kind == "end" and index == len(cards) - 1:
            # The end card is the last thing on screen, however long the narration ran.
            length = max(length, duration - start)
            if length > TITLE_CARD_MAX_SEC:
                start, length = duration - TITLE_CARD_MAX_SEC, TITLE_CARD_MAX_SEC
        update: dict[str, Any] = {"start": round(start, 3), "duration": round(length, 3)}
        if card.kind == "end" and name:
            update["wordmark"] = wordmark_text(name)
        kept.append(card.model_copy(update=update))
    return kept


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
    format: WalkthroughFormat = "tour",
    narration: bool | None = None,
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
                format=format,
                narration=narration,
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
                    format=format,
                    narration=narration,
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
