"""Directs a live walkthrough.

A walkthrough is made in three passes. The director first decides how this
particular product should be shown (the treatment). It then scouts the app off
camera, one screen at a time, choosing what to click, type and scroll to. Last,
it writes one script for the whole take, sized to the length the user asked
for. The recorder in ``live_capture`` replays the scouted actions on camera and
holds each one for as long as its line takes to read.

Two directors share one interface. ``NexusDirector`` asks Fireworks Nexus Auto.
``LocalDirector`` works from what is on the page and needs no network.

This module does not drive the browser. Every action a director proposes goes
through ``vet_action`` before the recorder is allowed to run it.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from .product_demo import (
    FIREWORKS_CHAT_URL,
    _nexus_providers_header,
)
from .themes import THEME_IDS
from .walkthrough_look import (
    MAX_SECTION_CARDS,
    clean_section,
    intro_text,
    section_text,
)

logger = logging.getLogger(__name__)

# A reasoning model can take most of a minute to plan steps or write a script.
DIRECTOR_TIMEOUT_SEC = 75.0

MIN_TARGET_SEC = 20
MAX_TARGET_SEC = 180
DEFAULT_TARGET_SEC = 60
MAX_STEPS = 28
# Cursor travel and settling time around each step, on top of its narration.
STEP_OVERHEAD_SEC = 1.4

PACE_WORDS_PER_SEC = {"calm": 2.2, "steady": 2.5, "brisk": 2.8}
FRAMING_SCALE = {"close": 1.7, "medium": 1.5, "wide": 1.3}

ACTION_KINDS = ("click", "type", "hover", "scroll", "press")
_ALLOWED_KEYS = frozenset({"Escape"})
_TYPEABLE_INPUT_TYPES = frozenset({"text", "search", "url", "textarea"})

UNSAFE_ACTION_RE = re.compile(
    r"\b(delete|remove|destroy|logout|log\s*out|sign\s*out|buy|purchase|checkout|"
    r"pay|billing|subscribe|cancel|close\s*account|reset|submit|send|confirm|deploy|"
    r"revoke|drop|purge|kill|stop)\b",
    re.I,
)
# A demo cannot sign in, so account controls are never offered to a director.
AUTH_ACTION_RE = re.compile(
    r"\b(sign\s*in|log\s*in|login|sign\s*up|signup|register|create\s+(an\s+)?account)\b",
    re.I,
)
PRIVATE_FIELD_RE = re.compile(
    r"\b(pass(word|code)?|e-?mail|card|cvv|cvc|ssn|phone|token|secret|api[\s_-]*key|otp|pin)\b",
    re.I,
)


class DirectorError(RuntimeError):
    """The director could not give a usable answer."""


@dataclass
class Treatment:
    style: str  # one sentence: how this product is being shown, and why
    tone: str = "plain and direct"
    pace: str = "steady"
    framing: str = "medium"
    # A theme id for the finished video. None keeps the one read from the page.
    theme: str | None = None

    @property
    def words_per_sec(self) -> float:
        return PACE_WORDS_PER_SEC.get(self.pace, PACE_WORDS_PER_SEC["steady"])

    @property
    def zoom_scale(self) -> float:
        return FRAMING_SCALE.get(self.framing, FRAMING_SCALE["medium"])


@dataclass
class Action:
    kind: str  # click, type, hover, scroll or press
    label: str  # visible text of the target, used to find it again on camera
    target: str  # control, input or heading; empty for a key press
    text: str = ""  # what to type, or the key to press
    submit: bool = False  # press Enter after typing
    note: str = ""  # what changed on screen when the scout tried it

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.kind, self.label.casefold(), self.text.casefold())


@dataclass
class ScriptLine:
    chapter: str
    narration: str


@dataclass
class DemoPlan:
    treatment: Treatment
    opening: str
    actions: list[Action]
    lines: list[ScriptLine]
    closing: str
    target_sec: int
    engine: str = "local"
    model: str | None = None
    latency_ms: int | None = None
    # Director calls the local director answered in place of Nexus, and why.
    fallbacks: list[str] = field(default_factory=list)
    # Title cards: the opening one, and section cards keyed by the step they come before.
    intro_card: str = ""
    section_cards: dict[int, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Small text helpers
# ---------------------------------------------------------------------------


def _squash(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def clip_words(value: Any, limit: int) -> str:
    words = _squash(value).split(" ")
    if words == [""]:
        return ""
    if len(words) <= limit:
        return " ".join(words)
    return " ".join(words[: max(1, limit)]).rstrip(",;:") + "."


def clean_chapter(value: Any, fallback: str) -> str:
    cleaned = re.sub(r"[^\w\s&/+.'-]", "", _squash(value)).strip()
    if len(cleaned) < 2:
        cleaned = re.sub(r"[^\w\s&/+.'-]", "", _squash(fallback)).strip() or "Walkthrough"
    if len(cleaned) > 36:
        cleaned = cleaned[:36].rsplit(" ", 1)[0].strip() or cleaned[:36]
    return cleaned


def clamp_target(target_sec: int | float | None) -> int:
    try:
        value = int(round(float(target_sec if target_sec is not None else DEFAULT_TARGET_SEC)))
    except (TypeError, ValueError):
        value = DEFAULT_TARGET_SEC
    return max(MIN_TARGET_SEC, min(MAX_TARGET_SEC, value))


def steps_for_target(target_sec: int, seconds_per_step: float = 9.5) -> int:
    """How many on-screen steps a take of this length has room for."""
    return max(2, min(MAX_STEPS, round(target_sec / seconds_per_step)))


def speech_seconds(text: str, treatment: Treatment) -> float:
    return len(text.split()) / treatment.words_per_sec + 0.35


def word_budget(target_sec: int, steps: int, treatment: Treatment) -> tuple[int, int, int]:
    """Words for the opening, for each step, and for the closing."""
    speech_sec = max(8.0, target_sec - steps * STEP_OVERHEAD_SEC - 1.5)
    total = speech_sec * treatment.words_per_sec
    opening = max(8.0, min(42.0, total * 0.16))
    closing = max(6.0, min(22.0, total * 0.09))
    per_step = max(5.0, min(38.0, (total - opening - closing) / max(1, steps)))
    return int(round(opening)), int(round(per_step)), int(round(closing))


# ---------------------------------------------------------------------------
# What a director is allowed to see and do
# ---------------------------------------------------------------------------


def list_targets(dom: dict[str, Any], viewport_h: int) -> list[dict[str, Any]]:
    """Number what is on screen so a director can point at it."""
    targets: list[dict[str, Any]] = []

    def add(kind: str, item: dict[str, Any], **extra: Any) -> None:
        label = _squash(item.get("text"))
        if not label or AUTH_ACTION_RE.search(label):
            return
        entry = {"id": f"t{len(targets)}", "kind": kind, "label": label}
        entry.update({key: value for key, value in extra.items() if value})
        targets.append(entry)

    for item in dom.get("controls") or []:
        if not item.get("disabled"):
            add(
                "control",
                item,
                role=str(item.get("role") or ""),
                href=str(item.get("href") or ""),
                state="selected" if item.get("selected") else "",
                area=int(item.get("w") or 0) * int(item.get("h") or 0),
            )
    for item in dom.get("inputs") or []:
        # Private fields are left out entirely, so a director cannot even hover them.
        typeable = field_is_typeable(
            str(item.get("inputType") or ""), _squash(item.get("text")), str(item.get("name") or "")
        )
        if typeable and not item.get("disabled"):
            add(
                "input",
                item,
                input_type=str(item.get("inputType") or ""),
                name=str(item.get("name") or ""),
                value=_squash(item.get("value"))[:60],
            )
    scroll_y = int(dom.get("scrollY") or 0)
    for item in dom.get("headings") or []:
        # A heading is a scroll target only while it is still below the fold.
        if int(item.get("absY") or 0) - scroll_y > viewport_h * 0.65:
            add("heading", item)
    return targets


AUTH_PATH_RE = re.compile(r"(log-?in|sign-?in|sign-?up|register|auth|account|oauth|sso)", re.I)
PAGE_LINK_RE = re.compile(r"^(?![a-z][a-z0-9+.-]*:|//)[^#]", re.I)


def is_page_link(href: str) -> bool:
    """A relative link to another page of the same site."""
    return bool(href) and bool(PAGE_LINK_RE.match(href)) and not AUTH_PATH_RE.search(href)


def click_is_safe(label: str, href: str) -> bool:
    if UNSAFE_ACTION_RE.search(label) or AUTH_ACTION_RE.search(label):
        return False
    return not href or href.startswith("#") or is_page_link(href)


def field_is_typeable(input_type: str, label: str, name: str) -> bool:
    if input_type not in _TYPEABLE_INPUT_TYPES:
        return False
    return not PRIVATE_FIELD_RE.search(f"{label} {name}")


def typed_text_allowed(text: str, source_text: str) -> bool:
    """A walkthrough only types strings that already appear in the brief or on the page."""
    cleaned = _squash(text)
    if not cleaned or len(cleaned) > 140:
        return False
    return cleaned.casefold() in _squash(source_text).casefold()


def vet_action(raw: Any, targets: list[dict[str, Any]], source_text: str) -> Action | None:
    """Turn a director's proposal into an action the recorder may run, or drop it.

    A proposal is dropped when it points at something that is not on screen,
    clicks a destructive or account control or a link that leaves the page,
    types into a private field, types text that did not come from the brief or
    the page, or presses a key other than Escape.
    """
    if not isinstance(raw, dict):
        return None
    kind = _squash(raw.get("action")).lower()
    if kind == "press":
        key = _squash(raw.get("text") or raw.get("key"))
        key = key[:1].upper() + key[1:].lower() if key else ""
        return Action("press", key, "", text=key) if key in _ALLOWED_KEYS else None

    by_id = {target["id"]: target for target in targets}
    target = by_id.get(_squash(raw.get("target_id")))
    if target is None:
        return None
    label = str(target["label"])
    target_kind = str(target["kind"])
    if kind == "click":
        if target_kind != "control" or not click_is_safe(label, str(target.get("href") or "")):
            return None
        return Action("click", label, "control")
    if kind == "type":
        typed = _squash(raw.get("text"))
        typeable = target_kind == "input" and field_is_typeable(
            str(target.get("input_type") or ""), label, str(target.get("name") or "")
        )
        if not typeable or not typed_text_allowed(typed, source_text):
            return None
        submit = bool(raw.get("submit")) and not UNSAFE_ACTION_RE.search(label)
        return Action("type", label, "input", text=typed, submit=submit)
    if kind == "scroll":
        return Action("scroll", label, "heading") if target_kind == "heading" else None
    if kind == "hover":
        return Action("hover", label, target_kind) if target_kind != "heading" else None
    return None


# ---------------------------------------------------------------------------
# Local director
# ---------------------------------------------------------------------------

_INTERESTING_CONTROL_RE = re.compile(
    r"\b(demo|tour|preview|overview|features?|pricing|docs?|examples?|templates?|sample|"
    r"try|start|open|new|create|generate|run|play|show|view|how\s+it\s+works)\b",
    re.I,
)


class LocalDirector:
    """Directs from what is on the page, with no network calls."""

    engine = "local"
    model: str | None = None
    latency_ms: int | None = None
    # Its lines are short, so it needs more steps than Nexus to fill the same time.
    seconds_per_step = 6.5

    def choose_treatment(
        self, brief: dict[str, Any], screen: dict[str, Any], target_sec: int
    ) -> Treatment:
        targets = screen.get("targets") or []
        inputs = sum(1 for target in targets if target["kind"] == "input")
        toggles = sum(
            1 for target in targets if target.get("role") in ("tab", "switch") or target.get("state")
        )
        sections = sum(1 for target in targets if target["kind"] == "heading")
        long_page = int(screen.get("scroll_h") or 0) > int(screen.get("viewport_h") or 720) * 2.2
        theme = (screen.get("look") or {}).get("suggested_theme")

        if inputs or toggles >= 2:
            return Treatment(
                style="A hands-on pass through the working controls, because people operate this screen more than they read it.",
                tone="practical and specific",
                pace="steady",
                framing="close",
                theme=theme,
            )
        if long_page and sections >= 2:
            return Treatment(
                style="A guided read of the page, one section at a time, because the product explains itself in long-form sections.",
                tone="calm and explanatory",
                pace="calm" if target_sec >= 90 else "steady",
                framing="medium",
                theme=theme,
            )
        return Treatment(
            style="A short tour of the main screen and the actions it offers, because that is where the product starts.",
            tone="plain and direct",
            pace="steady",
            framing="medium",
            theme=theme,
        )

    def next_actions(
        self,
        treatment: Treatment,
        brief: dict[str, Any],
        screen: dict[str, Any],
        history: list[Action],
        remaining: int,
    ) -> list[dict[str, Any]]:
        done = {action.key for action in history}
        tried = set(screen.get("tried") or [])

        def fresh(kind: str, target: dict[str, Any]) -> bool:
            key = (kind, str(target["label"]).casefold(), "")
            return key not in done and key not in tried

        targets = screen.get("targets") or []
        controls = [t for t in targets if t["kind"] == "control" and not t.get("state")]
        proposals: list[dict[str, Any]] = []

        if screen.get("dialog_open") and ("press", "escape", "escape") not in done and history:
            # Something opened over the page. Look at it once, then close it.
            proposals.append({"action": "press", "text": "Escape"})

        # Other pages of the site are visited after this page has been shown in full.
        clickable = [
            t
            for t in controls
            if click_is_safe(str(t["label"]), str(t.get("href") or ""))
            and not is_page_link(str(t.get("href") or ""))
            and fresh("click", t)
        ]
        clickable.sort(key=self._appeal, reverse=True)
        for target in clickable[:2]:
            proposals.append({"action": "click", "target_id": target["id"]})

        for target in targets:
            if len(proposals) >= 3:
                break
            if target["kind"] == "heading" and fresh("scroll", target):
                proposals.append({"action": "scroll", "target_id": target["id"]})
                break

        for target in targets:
            if len(proposals) >= 3:
                break
            if target["kind"] == "input" and fresh("hover", target):
                proposals.append({"action": "hover", "target_id": target["id"]})
        for target in controls:
            if len(proposals) >= 2:
                break
            if fresh("hover", target) and fresh("click", target):
                proposals.append({"action": "hover", "target_id": target["id"]})
        return proposals[:3]

    @staticmethod
    def _appeal(target: dict[str, Any]) -> int:
        """Rank controls so the scout tries real buttons before incidental ones."""
        label = str(target["label"])
        score = 0
        if target.get("role") in ("tab", "switch"):
            score += 3
        if _INTERESTING_CONTROL_RE.search(label):
            score += 2
        if int(target.get("area") or 0) >= 4000:
            score += 2
        if 3 <= len(label) <= 30:
            score += 1
        return score

    def write_script(
        self,
        treatment: Treatment,
        brief: dict[str, Any],
        actions: list[Action],
        target_sec: int,
        max_sections: int = MAX_SECTION_CARDS,
    ) -> dict[str, Any]:
        """Write a script that fills its word budget with what the page says.

        Each line starts with what the step does, then takes whole sentences
        from the page (section text, the description, headings and labels)
        until it reaches its share of words. No sentence is said twice.
        """
        opening_words, step_words, closing_words = word_budget(target_sec, len(actions), treatment)
        name = _squash(brief.get("display_name") or brief.get("product")) or "This product"
        hook = _squash(brief.get("problem_hook") or brief.get("page_description"))
        features = [
            _squash(item.get("title")) for item in brief.get("features") or [] if item.get("title")
        ]
        used: set[str] = set()
        sections = _page_sections(brief)
        general = _page_sentences(brief, sections)

        opening = hook or f"{name} puts its whole workflow on one screen."
        if features and opening_words >= 22:
            opening += f" {name} answers that with {_join_names(features[:3])}."
        used.update(sentence.casefold() for sentence in _split_sentences(opening))
        opening = _fill(opening, general, opening_words - 4, used) + " Here it is, live."

        lines = []
        chapter = ""
        visits: dict[str, int] = {}
        for index, action in enumerate(actions):
            # A new chapter starts when the screen changes.
            if not chapter or action.kind == "scroll" or action.note.startswith(("opens", "switches")):
                chapter = clean_chapter(action.label, "Walkthrough")
            seen = visits.get(action.label.casefold(), 0)
            visits[action.label.casefold()] = seen + 1
            line = self._line(action, index, step_words, revisit=seen)
            for sentence in _split_sentences(line):
                used.add(sentence.casefold())
            if action.kind == "scroll":
                own = _split_sentences(sections.get(action.label.casefold(), "")) + _split_sentences(action.note)
                line = _fill(line, own, step_words, used, stretch=1.3)
            line = _fill(line, general + _step_extras(action, name), step_words, used)
            lines.append({"step": index + 1, "chapter": chapter, "narration": line})

        where = _squash(brief.get("live_url")) or (
            f"github.com/{brief['repo_slug']}" if brief.get("repo_slug") else _squash(brief.get("url"))
        )
        where = re.sub(r"^https?://", "", where).rstrip("/")
        if re.match(r"^(localhost|\d{1,3}(\.\d{1,3}){3}|\[)", where):
            # A local address means nothing to a viewer.
            where = ""
        closing = f"That is {name}."
        if where:
            closing += f" Try it yourself at {where}."
        return {
            "opening_line": clip_words(opening, opening_words + 6),
            "lines": lines,
            "closing_line": clip_words(closing, closing_words + 6),
            "intro_card": intro_text(_squash(brief.get("headline")), "", name),
        }

    @staticmethod
    def _line(action: Action, index: int, words: int, revisit: int = 0) -> str:
        # Long labels (a project card, say) are cut to their first few words.
        label = action.label if len(action.label) <= 32 else " ".join(action.label.split()[:4])
        note = action.note
        lead = ("", "Next, ", "Then ")[index % 3]
        if action.kind == "click":
            line = f"{lead}{label} {note}." if note else f"{lead}{label} is one click away."
        elif action.kind == "type":
            line = f"{lead}typing {action.text} into {label} {note or 'fills in the field'}."
        elif action.kind == "scroll" and revisit:
            line = ("Back at {0}.", "{0}, once more.", "One last look at {0}.", "Again, {0}.")[(revisit - 1) % 4].format(label)
        elif action.kind == "scroll":
            # The section's own text is added by the script writer, once.
            line = f"Further down, {label}."
        elif action.kind == "press":
            line = "Closing that returns to the main view."
        elif revisit:
            line = ("Once more, {0}.", "Back to {0}.", "{0}, one more time.", "Again, {0}.")[(revisit - 1) % 4].format(label)
        else:
            line = ("This is {0}.", "Over here, {0}.", "{0} sits right here.")[index % 3].format(label)
        return line[:1].upper() + line[1:]


def _split_sentences(text: Any) -> list[str]:
    """Whole sentences of a useful length, each ending in punctuation."""
    out = []
    for part in re.split(r"(?<=[.!?])\s+", _squash(text)):
        part = part.strip()
        if not part or not 3 <= len(part.split()) <= 40:
            continue
        if part[-1] not in ".!?":
            part += "."
        out.append(part[:1].upper() + part[1:])
    return out


def _page_sections(brief: dict[str, Any]) -> dict[str, str]:
    sections: dict[str, str] = {}
    for item in brief.get("page_sections") or []:
        if isinstance(item, dict) and item.get("heading"):
            sections.setdefault(_squash(item["heading"]).casefold(), _squash(item.get("blurb")))
    return sections


def _page_sentences(brief: dict[str, Any], sections: dict[str, str]) -> list[str]:
    pool: list[str] = []
    pool += _split_sentences(brief.get("page_description"))
    for item in brief.get("features") or []:
        if isinstance(item, dict):
            pool += _split_sentences(item.get("description") or item.get("detail"))
    for blurb in sections.values():
        pool += _split_sentences(blurb)
    headings = [h for h in (_squash(i.get("heading")) for i in brief.get("page_sections") or [] if isinstance(i, dict)) if h]
    if len(headings) >= 2:
        pool.append(f"The page is organised into {_join_names(headings[:5])}.")
    controls = [_squash(label) for label in brief.get("page_controls") or [] if _squash(label)]
    if len(controls) >= 2:
        pool.append(f"The main controls are {_join_names(controls[:4])}.")
    return pool


def _step_extras(action: Action, name: str) -> list[str]:
    """Plain statements about the step itself, used once the page has nothing new to say."""
    label = action.label if len(action.label) <= 40 else " ".join(action.label.split()[:5])
    if action.kind == "scroll":
        return [
            f"The {label} section has a place of its own on the page.",
            f"Take a moment to read what {label} covers.",
            f"{label} is part of what {name} shows a first-time visitor.",
        ]
    if action.kind in ("click", "type"):
        return [
            f"{label} works without signing in.",
            f"The {label} control answers straight away.",
            f"This is the kind of step people repeat every day in {name}.",
        ]
    return [
        f"{label} is one of the controls {name} puts up front.",
        f"The pointer rests on {label} so you can see where it sits.",
        f"{label} is within easy reach from this screen.",
    ]


def _fill(line: str, pool: list[str], words: int, used: set[str], stretch: float = 1.15) -> str:
    """Add whole, unused sentences from ``pool`` until ``line`` is close to ``words`` long."""
    count = len(line.split())
    for sentence in pool:
        if count >= words * 0.85:
            break
        key = sentence.casefold()
        size = len(sentence.split())
        if key in used or count + size > words * stretch + 2:
            continue
        used.add(key)
        line = f"{line} {sentence}"
        count += size
    return line


def _join_names(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


# ---------------------------------------------------------------------------
# Nexus Auto director
# ---------------------------------------------------------------------------

_TREATMENT_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "set_treatment",
        "description": "Decide how this product should be shown in a demo video.",
        "parameters": {
            "type": "object",
            "properties": {
                "style": {
                    "type": "string",
                    "description": "One sentence, at most 28 words: the approach that suits this product, and why.",
                },
                "tone": {"type": "string", "description": "The voice of the narration, in a few words."},
                "pace": {"type": "string", "enum": list(PACE_WORDS_PER_SEC)},
                "framing": {
                    "type": "string",
                    "enum": list(FRAMING_SCALE),
                    "description": "How tight the camera sits on each step.",
                },
                "theme": {
                    "type": "string",
                    "enum": list(THEME_IDS),
                    "description": "The video theme, from the offered themes, that sets this product off best.",
                },
            },
            "required": ["style", "tone", "pace", "framing"],
        },
    },
}

_TREATMENT_PROMPT = (
    "You direct product demo videos. Decide how this one product should be shown. "
    "Products differ, and so do good demos of them. A tool is best shown by doing one real task from start to finish. "
    "A dashboard is best shown by answering a question with its data. A developer tool wants a quick start. "
    "A marketing or content site wants a guided read. Many products need something else entirely. "
    "Choose from the brief and what is on screen, not from a template, and say why in one sentence. "
    "Pick the tone, pace and camera framing that suit the product and the requested length. "
    "Pick a theme from the offered list that sets the product off: a dark page on a dark stage, a light page on a light one. "
    "The suggested theme was read from the page's own colours. Keep it unless another offered theme clearly suits the product better. "
    "Call set_treatment once."
)

_SCOUT_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "next_actions",
        "description": "Choose the next actions to try on the current screen.",
        "parameters": {
            "type": "object",
            "properties": {
                "actions": {
                    "type": "array",
                    "maxItems": 3,
                    "items": {
                        "type": "object",
                        "properties": {
                            "action": {"type": "string", "enum": list(ACTION_KINDS)},
                            "target_id": {"type": "string", "description": "Not needed for press."},
                            "text": {
                                "type": "string",
                                "description": "Text to type, or the key for press (only Escape).",
                            },
                            "submit": {"type": "boolean", "description": "Press Enter after typing."},
                        },
                        "required": ["action"],
                    },
                },
                "done": {"type": "boolean", "description": "True when the demo has shown enough."},
            },
            "required": ["actions", "done"],
        },
    },
}

_SCOUT_PROMPT = (
    "You are scouting a live web app off camera to prepare a demo video. "
    "You get the treatment the demo follows, what has been tried so far and what each attempt changed, "
    "and the current screen. Choose the next 1 to 3 actions that move this demo forward. "
    "Use only target ids from the current screen. Do not repeat an action. "
    "Prefer actions that show the product doing its job over hovering. "
    "Use click on controls, type on inputs, hover on controls or inputs, scroll on headings, "
    "and press Escape to close a dialog. Type only text copied from the brief or the page, never credentials. "
    "Signing in is not possible, so stay on screens that work without an account. "
    "Set done to true when the demo has shown enough or nothing useful is left. Call next_actions once."
)

_SCRIPT_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "write_script",
        "description": "Write the voiceover for the scouted demo.",
        "parameters": {
            "type": "object",
            "properties": {
                "opening_line": {"type": "string"},
                "lines": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "step": {"type": "integer", "description": "The step number this line plays over."},
                            "chapter": {"type": "string", "description": "At most four words."},
                            "narration": {"type": "string"},
                        },
                        "required": ["step", "chapter", "narration"],
                    },
                },
                "closing_line": {"type": "string"},
                "intro_card": {
                    "type": "string",
                    "description": "The opening title card: what the product is, at most six words.",
                },
                "section_cards": {
                    "type": "array",
                    "maxItems": MAX_SECTION_CARDS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "step": {"type": "integer", "description": "The step this card comes before."},
                            "text": {"type": "string", "description": "Two to five words naming what this part shows."},
                        },
                        "required": ["step", "text"],
                    },
                },
            },
            "required": ["opening_line", "lines", "closing_line"],
        },
    },
}

_SCRIPT_PROMPT = (
    "You write the voiceover for a product demo video that has already been scouted. "
    "You get the treatment and tone, the product brief, the steps in the order they will be shown with what each "
    "one changed on screen, and a word budget. Write one line per step, in order, plus an opening and a closing. "
    "Open in the way that suits the treatment: the problem, the promise, or straight into the action. "
    "Each line says what the viewer is watching and why it matters, in the given tone. "
    "Stay close to the word budget: it sets the length of the video. "
    "Steps that belong together share one chapter title, so a chapter runs for about 20 to 30 seconds. "
    "Use only facts from the brief and the scout notes. Do not invent features, numbers or URLs. "
    "Also write the title cards that carry the story on screen. intro_card says what the product is in at most six words. "
    "section_cards puts a card of two to five words before each main part, naming what that part shows, "
    "at most the number given in max_section_cards. "
    "Call write_script once."
)


def _tool_arguments(data: dict[str, Any], tool_name: str) -> dict[str, Any] | None:
    choices = data.get("choices") or []
    message = (choices[0].get("message") or {}) if choices else {}
    for call in message.get("tool_calls") or []:
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict) or function.get("name") != tool_name:
            continue
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            arguments = json.loads(arguments)
        if isinstance(arguments, dict):
            return arguments
    # Some open-weight models put the JSON in the message body instead of a tool call.
    match = re.search(r"\{.*\}", str(message.get("content") or ""), re.S)
    if match:
        parsed = json.loads(match.group(0))
        if isinstance(parsed, dict):
            return parsed
    return None


def _finish_reason(data: Any) -> str:
    choices = data.get("choices") if isinstance(data, dict) else None
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        return str(choices[0].get("finish_reason") or "")
    return ""


ROUTER_MODEL = "auto"
# Directing a take is the hardest thing the generator asks of a model, so it goes to the
# largest open-weight model Fireworks serves instead of whichever one the router picks.
WALKTHROUGH_DIRECTOR_MODEL = "accounts/fireworks/models/kimi-k3p1-pro"
# The same model under the other names Fireworks gives it. Which one a key may call depends
# on the account: Nexus takes the short name, and a US-only account takes the US router.
WALKTHROUGH_DIRECTOR_MODELS = (
    "kimi-k3p1-pro",
    WALKTHROUGH_DIRECTOR_MODEL,
    "accounts/fireworks/routers/kimi-k3p1-pro-us",
)
# The name that last answered, so later takes skip the ones this key cannot call.
_answering_model: list[str] = []
# A model that reasons before it answers needs room for that ahead of the tool call.
PINNED_MIN_TOKENS = 3000


def walkthrough_model() -> str:
    """The model that directs generated walkthroughs."""
    return (os.environ.get("FIREWORKS_WALKTHROUGH_MODEL") or "").strip() or WALKTHROUGH_DIRECTOR_MODEL


def walkthrough_models() -> list[str]:
    """Model names to try in order. A model named in the environment is the only one tried."""
    named = (os.environ.get("FIREWORKS_WALKTHROUGH_MODEL") or "").strip()
    if named:
        return [named]
    if _answering_model:
        return list(_answering_model)
    return list(WALKTHROUGH_DIRECTOR_MODELS)


def _refusal(exc: Exception) -> str:
    """Why a request failed, in a form that is safe to log."""
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if status is None:
        return type(exc).__name__
    try:
        detail = " ".join(str(response.text).split())[:160]
    except Exception:
        detail = ""
    return f"HTTP {status} {detail}".strip()


class NexusDirector:
    """Directs on Fireworks open-weight models: a named one, or whichever Nexus Auto picks."""

    engine = "nexus"

    def __init__(self, api_key: str, model: str | list[str] = ROUTER_MODEL) -> None:
        self._headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        names = [model] if isinstance(model, str) else list(model) or [ROUTER_MODEL]
        # Names still to try if the current one is refused. The router is always last.
        self._spare_models = [name for name in names[1:] if name != ROUTER_MODEL]
        self._requested_model = ROUTER_MODEL
        self._use_model(names[0])
        self.model: str | None = None
        self.latency_ms: int | None = 0

    def _use_model(self, model: str) -> None:
        self._requested_model = model
        self._headers.pop("x-nexus-providers", None)
        providers = _nexus_providers_header(model)
        if providers:
            self._headers["x-nexus-providers"] = providers

    def _post(self, tool: dict[str, Any], prompt: str, payload: dict[str, Any], ceiling: int, forced: bool) -> Any:
        response = httpx.post(
            FIREWORKS_CHAT_URL,
            headers=self._headers,
            json={
                "model": self._requested_model,
                "temperature": 0.3,
                "max_tokens": ceiling,
                "messages": [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
                "tools": [tool],
                "tool_choice": {"type": "function", "function": {"name": tool["function"]["name"]}}
                if forced
                else "auto",
            },
            timeout=DIRECTOR_TIMEOUT_SEC,
        )
        response.raise_for_status()
        return response.json()

    def _ask(self, tool: dict[str, Any], prompt: str, payload: dict[str, Any], max_tokens: int) -> dict[str, Any]:
        """Call one tool. A cut-off or malformed answer is retried once with a higher token ceiling.

        ``auto`` can route to models that reason before they answer, and those
        spend part of the ceiling before the tool call starts.
        """
        name = tool["function"]["name"]
        pinned = self._requested_model != ROUTER_MODEL
        ceiling = max(max_tokens, PINNED_MIN_TOKENS) if pinned else max_tokens
        problem = "no usable answer"
        for attempt in (1, 2):
            started = time.perf_counter()
            # The second try names the tool, so a model that answered in prose has to call it.
            forced = attempt == 2
            try:
                while True:
                    try:
                        data = self._post(tool, prompt, payload, ceiling, forced)
                        break
                    except Exception as exc:
                        if self._requested_model == ROUTER_MODEL:
                            raise
                        refused = getattr(getattr(exc, "response", None), "status_code", 500) < 500
                        # A refusal says this key cannot call the model under this name, so the next
                        # name is worth a try. Anything else is a slow or failing service.
                        following = self._spare_models.pop(0) if refused and self._spare_models else ROUTER_MODEL
                        logger.warning(
                            "Director model %s did not answer %s (%s). Trying %s.",
                            self._requested_model,
                            name,
                            _refusal(exc),
                            "Nexus Auto for the rest of this take" if following == ROUTER_MODEL else following,
                        )
                        self._use_model(following)
            except Exception as exc:
                logger.info("Director call %s attempt %d: failed, request error %s", name, attempt, type(exc).__name__)
                raise DirectorError(f"{name}: {exc}") from exc
            finally:
                self.latency_ms = (self.latency_ms or 0) + int(round((time.perf_counter() - started) * 1000))
            finish = _finish_reason(data)
            try:
                arguments = _tool_arguments(data, name)
                if arguments is None:
                    problem = "no usable answer"
            except (ValueError, TypeError) as exc:
                arguments = None
                problem = str(exc)
            logger.info(
                "Director call %s attempt %d: %s, finish reason %s",
                name,
                attempt,
                "ok" if arguments is not None else "unusable answer",
                finish or "unknown",
            )
            if arguments is not None:
                self.model = str(data.get("model") or self._requested_model)
                if self._requested_model != ROUTER_MODEL and self._requested_model in WALKTHROUGH_DIRECTOR_MODELS:
                    _answering_model[:] = [self._requested_model]
                return arguments
            ceiling = min(16000, ceiling * 2)
        raise DirectorError(f"{name}: {problem}")

    def choose_treatment(
        self, brief: dict[str, Any], screen: dict[str, Any], target_sec: int
    ) -> Treatment:
        look = screen.get("look") or {}
        offered = look.get("themes") or []
        answer = self._ask(
            _TREATMENT_TOOL,
            _TREATMENT_PROMPT,
            {
                "brief": brief,
                "screen": _screen_for_prompt(screen),
                "target_seconds": target_sec,
                "page_colors": {key: look.get(key) for key in ("page_is_dark", "brand_color", "suggested_theme")},
                "themes": offered,
            },
            max_tokens=1200,
        )
        style = clip_words(answer.get("style"), 30)
        if not style:
            raise DirectorError("set_treatment: empty style")
        pace = _squash(answer.get("pace")).lower()
        framing = _squash(answer.get("framing")).lower()
        chosen = _squash(answer.get("theme")).lower()
        return Treatment(
            style=style,
            tone=clip_words(answer.get("tone"), 8) or "plain and direct",
            pace=pace if pace in PACE_WORDS_PER_SEC else "steady",
            framing=framing if framing in FRAMING_SCALE else "medium",
            theme=chosen if chosen in {item.get("id") for item in offered} else look.get("suggested_theme"),
        )

    def next_actions(
        self,
        treatment: Treatment,
        brief: dict[str, Any],
        screen: dict[str, Any],
        history: list[Action],
        remaining: int,
    ) -> list[dict[str, Any]]:
        answer = self._ask(
            _SCOUT_TOOL,
            _SCOUT_PROMPT,
            {
                "treatment": treatment.style,
                "product": brief.get("display_name") or brief.get("product"),
                "what_it_does": brief.get("problem_hook") or brief.get("page_description"),
                "features": [item.get("title") for item in brief.get("features") or []][:6],
                "steps_left": remaining,
                "tried": [
                    {"action": a.kind, "target": a.label, "text": a.text, "result": a.note or "no visible change"}
                    for a in history
                ],
                "screen": _screen_for_prompt(screen),
            },
            max_tokens=3000,
        )
        if answer.get("done") and not answer.get("actions"):
            return []
        actions = answer.get("actions")
        if not isinstance(actions, list):
            raise DirectorError("next_actions: no action list")
        return [item for item in actions if isinstance(item, dict)][:3]

    def write_script(
        self,
        treatment: Treatment,
        brief: dict[str, Any],
        actions: list[Action],
        target_sec: int,
        max_sections: int = MAX_SECTION_CARDS,
    ) -> dict[str, Any]:
        opening_words, step_words, closing_words = word_budget(target_sec, len(actions), treatment)
        return self._ask(
            _SCRIPT_TOOL,
            _SCRIPT_PROMPT,
            {
                "treatment": treatment.style,
                "tone": treatment.tone,
                "brief": brief,
                "target_seconds": target_sec,
                "word_budget": {
                    "opening_line": opening_words,
                    "each_step_about": step_words,
                    "closing_line": closing_words,
                },
                "max_section_cards": max_sections,
                "steps": [
                    {
                        "step": index + 1,
                        "action": action.kind,
                        "target": action.label,
                        "typed": action.text if action.kind == "type" else "",
                        "result": action.note or "no visible change",
                    }
                    for index, action in enumerate(actions)
                ],
            },
            max_tokens=min(12000, 3000 + target_sec * 50),
        )


def _screen_for_prompt(screen: dict[str, Any]) -> dict[str, Any]:
    keep = ("id", "kind", "label", "role", "state", "value")
    return {
        "title": screen.get("title"),
        "path": screen.get("path"),
        "dialog_open": bool(screen.get("dialog_open")),
        "sign_in_wall": bool(screen.get("auth_wall")),
        "visible_text": screen.get("excerpt"),
        "targets": [{key: target[key] for key in keep if target.get(key)} for target in screen.get("targets") or []],
    }


# ---------------------------------------------------------------------------
# A session falls back to the local director call by call
# ---------------------------------------------------------------------------


@dataclass
class DirectorSession:
    """Runs one take.

    A failed Nexus call is answered by the local director for that call only.
    The local director takes over the rest of the take when Nexus has not
    answered once yet, or after several failures in a row.
    """

    primary: NexusDirector | LocalDirector
    local: LocalDirector = field(default_factory=LocalDirector)
    degraded: bool = False
    successes: int = 0
    failures_in_row: int = 0
    fallbacks: list[str] = field(default_factory=list)

    MAX_FAILURES_IN_ROW = 3

    @property
    def active(self) -> NexusDirector | LocalDirector:
        return self.local if self.degraded else self.primary

    @property
    def engine(self) -> str:
        if self.primary is self.local or self.successes == 0:
            return "local"
        return self.primary.engine

    def _run(self, method: str, *args: Any) -> Any:
        if not self.degraded and self.primary is not self.local:
            try:
                result = getattr(self.primary, method)(*args)
            except DirectorError as exc:
                self.fallbacks.append(str(exc)[:200])
                self.failures_in_row += 1
                if self.successes == 0 or self.failures_in_row >= self.MAX_FAILURES_IN_ROW:
                    logger.warning("Nexus director handed over to the local director: %s", exc)
                    self.degraded = True
                else:
                    logger.warning("Local director answered this call instead of Nexus: %s", exc)
            else:
                self.successes += 1
                self.failures_in_row = 0
                return result
        return getattr(self.local, method)(*args)

    def choose_treatment(self, brief: dict[str, Any], screen: dict[str, Any], target_sec: int) -> Treatment:
        return self._run("choose_treatment", brief, screen, target_sec)

    def next_actions(
        self,
        treatment: Treatment,
        brief: dict[str, Any],
        screen: dict[str, Any],
        history: list[Action],
        remaining: int,
    ) -> list[dict[str, Any]]:
        return self._run("next_actions", treatment, brief, screen, history, remaining)

    def write_plan(
        self,
        treatment: Treatment,
        brief: dict[str, Any],
        actions: list[Action],
        target_sec: int,
        max_sections: int = MAX_SECTION_CARDS,
    ) -> DemoPlan:
        raw = self._run("write_script", treatment, brief, actions, target_sec, max_sections)
        filler = self.local.write_script(treatment, brief, actions, target_sec, max_sections)
        opening, lines, closing = fit_script(raw, filler, actions, treatment, target_sec)
        intro, sections = fit_cards(raw, filler, actions, lines, brief, max_sections)
        nexus = self.engine == "nexus"
        return DemoPlan(
            intro_card=intro,
            section_cards=sections,
            treatment=treatment,
            opening=opening,
            actions=actions,
            lines=lines,
            closing=closing,
            target_sec=target_sec,
            engine="nexus" if nexus else "local",
            model=self.primary.model if nexus else None,
            latency_ms=self.primary.latency_ms if nexus else None,
            fallbacks=list(self.fallbacks),
        )


def fit_script(
    raw: dict[str, Any],
    filler: dict[str, Any],
    actions: list[Action],
    treatment: Treatment,
    target_sec: int,
) -> tuple[str, list[ScriptLine], str]:
    """Line the script up with the steps and keep it inside the word budget.

    Missing or empty lines are filled from the local script, so every step that
    is recorded has something to say.
    """
    opening_words, step_words, closing_words = word_budget(target_sec, len(actions), treatment)
    spare = filler.get("lines") or []

    by_step: dict[int, dict[str, Any]] = {}
    ordered = [item for item in raw.get("lines") or [] if isinstance(item, dict)]
    for position, item in enumerate(ordered):
        try:
            step = int(item.get("step"))
        except (TypeError, ValueError):
            step = position + 1
        by_step.setdefault(step, item)

    lines: list[ScriptLine] = []
    previous_chapter = ""
    for index, action in enumerate(actions):
        item = by_step.get(index + 1) or {}
        backup = spare[index] if index < len(spare) else {}
        narration = clip_words(item.get("narration"), int(step_words * 1.6) + 2) or _squash(
            backup.get("narration")
        )
        chapter = clean_chapter(item.get("chapter"), previous_chapter or str(backup.get("chapter") or action.label))
        previous_chapter = chapter
        lines.append(ScriptLine(chapter=chapter, narration=narration))

    opening = clip_words(raw.get("opening_line"), int(opening_words * 1.4) + 2) or _squash(
        filler.get("opening_line")
    )
    closing = clip_words(raw.get("closing_line"), int(closing_words * 1.4) + 2) or _squash(
        filler.get("closing_line")
    )

    # If the script still runs long, trim the step lines evenly.
    budget = opening_words + closing_words + step_words * len(actions)
    spoken = len(opening.split()) + len(closing.split()) + sum(len(line.narration.split()) for line in lines)
    if lines and spoken > budget * 1.12:
        keep = max(0.5, (budget * 1.08 - len(opening.split()) - len(closing.split())) / max(1, spoken - len(opening.split()) - len(closing.split())))
        for line in lines:
            line.narration = clip_sentences(line.narration, max(5, int(len(line.narration.split()) * keep)))
    return opening, lines, closing


def fit_cards(
    raw: dict[str, Any],
    filler: dict[str, Any],
    actions: list[Action],
    lines: list[ScriptLine],
    brief: dict[str, Any],
    max_sections: int,
) -> tuple[str, dict[int, str]]:
    """The intro card and the section cards, held to the card length limits.

    The director's section cards are kept where it put them. Without them a
    card goes before each step that starts a new chapter, spread evenly when
    there are more chapters than cards.
    """
    name = _squash(brief.get("display_name") or brief.get("product"))
    intro = intro_text(_squash(brief.get("headline")), _squash(raw.get("intro_card")), name)
    if not _squash(raw.get("intro_card")):
        intro = _squash(filler.get("intro_card")) or intro
    limit = max(0, min(MAX_SECTION_CARDS, max_sections))
    if not actions or not limit:
        return intro, {}

    chosen: dict[int, str] = {}
    for item in raw.get("section_cards") or []:
        if not isinstance(item, dict):
            continue
        try:
            index = int(item.get("step")) - 1
        except (TypeError, ValueError):
            continue
        text = clean_section(item.get("text"))
        if 0 <= index < len(actions) and text and index not in chosen:
            chosen[index] = text
        if len(chosen) >= limit:
            break
    if chosen:
        return intro, dict(sorted(chosen.items()))

    starts = [i for i in range(len(lines)) if i == 0 or lines[i].chapter != lines[i - 1].chapter]
    if len(starts) > limit:
        starts = [starts[round(k * (len(starts) - 1) / max(1, limit - 1))] for k in range(limit)] if limit > 1 else starts[:1]
        starts = sorted(set(starts))
    return intro, {i: section_text(actions[i].kind, actions[i].label) for i in starts}


def clip_sentences(text: str, limit: int) -> str:
    """Keep whole sentences up to ``limit`` words; cut inside a sentence only when the first is too long."""
    if len(text.split()) <= limit:
        return text
    kept: list[str] = []
    count = 0
    for sentence in re.split(r"(?<=[.!?])\s+", _squash(text)):
        size = len(sentence.split())
        if count + size > limit:
            break
        kept.append(sentence)
        count += size
    if kept and count >= 3:
        return " ".join(kept)
    first = re.split(r"(?<=[.!?])\s+", _squash(text))[0]
    if len(first.split()) <= limit * 1.5:
        return first
    return clip_words(text, limit)


def open_session(api_key: str, model: str | list[str] = ROUTER_MODEL) -> DirectorSession:
    local = LocalDirector()
    if api_key:
        return DirectorSession(primary=NexusDirector(api_key, model), local=local)
    return DirectorSession(primary=local, local=local)
