"""When a paired phone is told about a chat, and how that note is sealed (#3534)."""

from __future__ import annotations

import base64
import json
import os
import re
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from kollabor.user_input_source import UserInputSource
from kollabor_events.chat_stream import outcome_for_stop_reason

from .session_context import current_phone

APPROVAL_WAIT = 10  # seconds a prompt stays open, or a spend limit is near, before a phone hears of it
NEAR_LIMIT = 0.8  # the share of a spend limit that is worth a warning
AWAY = 120  # seconds without a person at the computer before its own turns are told
CHAT_GAP = 30  # seconds between two notes of one chat
MAX_TEXT = 150
_KNOWN_ACTS = 1000

# Typed into a terminal window. The engine sends everything else a person writes, so it
# knows who asked; what is left was written by an agent, a goal, a schedule or a voice call.
_TYPED = frozenset(
    {UserInputSource.TUI, UserInputSource.HUB_ATTACHMENT, UserInputSource.CLI_INITIAL}
)

SWITCHES = ("finished", "approval", "show_text")
_TOKENS = {"ios": r"[0-9a-f]{64,200}", "android": r"[A-Za-z0-9_:-]{20,1024}"}


def valid_entry(entry: Any) -> bool:
    """True for exactly the fields a phone may send, each in its own form."""
    try:
        return (
            set(entry) == {"platform", "token", "key", *SWITCHES}
            and re.fullmatch(_TOKENS[entry["platform"]], entry["token"]) is not None
            and len(base64.b64decode(entry["key"], validate=True)) == 32
            and all(type(entry[name]) is bool for name in SWITCHES)
        )
    except (KeyError, TypeError, ValueError):
        return False


def seal(key: bytes, note: dict[str, str], nonce: bytes | None = None) -> str:
    """Encrypt a note for one phone (AES-256-GCM): base64 of the nonce and the ciphertext."""
    nonce = nonce or os.urandom(12)
    text = json.dumps({"v": 1, **note}, ensure_ascii=False, separators=(",", ":"))
    sealed = AESGCM(key).encrypt(nonce, text.encode("utf-8", "replace"), None)
    return base64.b64encode(nonce + sealed).decode()


def _one_line(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1].rstrip() + "…"


def first_sentence(answer: str) -> str:
    """The first sentence of an answer, without its Markdown marks."""
    text = re.sub(r"```.*?(?:```|\Z)", "", answer, flags=re.S)
    text = re.sub(r"^#{1,6}\s.*$", "", text, flags=re.M).strip() or text.strip(" #\n")
    text = re.split(r"\n\s*(?:\n|(?=[-*+>|]\s|\d+\.\s))", text)[0]  # the first paragraph
    text = re.sub(r"^(?:[-*+>]|\d+\.)\s+", "", text)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)  # a link keeps its words
    text = re.sub(r"(?<!\w)(\*\*|__|\*|_|~~)(\S|\S.*?\S)\1(?!\w)", r"\2", text, flags=re.S)
    text = text.replace("`", "")
    return _one_line(re.split(r"(?<=[.!?])\s+(?=[^a-z])", text)[0])


def _what_it_asks(event: dict[str, Any]) -> str:
    details = event.get("details") or {}
    what = (
        details.get("command")
        or details.get("file_path")
        or details.get("title")
        or event.get("tool_name")
        or ""
    )
    return _one_line(" ".join(map(str, what)) if isinstance(what, list) else str(what))


def limit_step(state: dict[str, Any] | None) -> tuple[int, str, str]:
    """How close an agent is to its spend limit: a rank that grows, the kind of note and its text."""
    if not state or state["limit_usd"] is None:
        return 0, "", ""
    limit, used = state["limit_usd"], state["used_usd"]
    if state["paused"]:
        return (2, "at_limit", f"${limit}") if state["price_known"] else (2, "no_price", "")
    return (1, "near_limit", f"${used:.2f} of ${limit}") if used >= NEAR_LIMIT * limit else (0, "", "")


def chat_title(session: Any) -> str:
    """The name the sidebar shows for this chat's agent."""
    from kollabor_agent.agent_manager import default_display_name

    from .routes.agents import persona_in  # the routes import the session

    about = session.to_dict()
    name = about["identity"] or about["agent"]
    title = persona_in(name, session.workspace).get("display_name")
    return (title or default_display_name(name))[:80]


class PhoneNotifier:
    """Follows who asked for what, and answers which notes are due.

    It reads what a session tells it and keeps nothing on disk. ``due`` hands over
    ``(session, kind, text, approval)``; the phone link gives each one to the phones that want it.
    """

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        # Who sent a message, answered a prompt or stopped a chat: True for a phone.
        self._from_phone: dict[tuple[str, str], bool] = {}
        self._at_computer = float("-inf")
        self._waiting: dict[str, list[tuple[float, Callable[[], bool], tuple[Any, str, str, str]]]] = {}
        self._told: dict[str, float] = {}

    def person_acted(self, session_id: str, act: str) -> None:
        """A person sent the message ``act``, answered the prompt ``act``, or did a "stop"."""
        phone = bool(current_phone.get())
        self._remember(session_id, act, phone)
        if not phone:
            self._at_computer = self.clock()

    def _remember(self, chat: str, act: str, phone: bool) -> None:
        self._from_phone[chat, act] = phone
        if len(self._from_phone) > _KNOWN_ACTS:
            del self._from_phone[next(iter(self._from_phone))]  # the oldest

    def on_event(self, session: Any, event: dict[str, Any]) -> None:
        kind, chat = event.get("type"), session.session_id
        if kind == "user_message":
            for typed in event.get("operator_inputs") or ():
                if typed.get("source") in _TYPED:
                    sent = datetime.fromisoformat(typed["timestamp"]).timestamp()
                    self._at_computer = max(self._at_computer, sent)
                    self._remember(chat, str(typed.get("request_id") or event.get("request_id")), False)
        elif kind == "permission_request":
            prompt = (str(event.get("tool_id") or ""), str(event.get("permission_id") or ""))
            self._wait(
                session, "approval", _what_it_asks(event), APPROVAL_WAIT,
                lambda: prompt in session._pending_permissions, prompt[1],
            )
        elif kind == "permission_granted":
            if not self._from_phone.pop((chat, str(event.get("permission_id"))), False):
                self._at_computer = self.clock()  # answered in the terminal, or a page there
        elif kind == "spend_limit":
            # The session still holds the state before this event, and after a restart the one it read from the agent.
            before, (step, note, text) = limit_step(session.spend_limit)[0], limit_step(event["state"])
            if step > before:
                self._wait(
                    session, note, text, APPROVAL_WAIT, lambda: limit_step(session.spend_limit)[1] == note
                )

    def turn_ended(self, session: Any, event: dict[str, Any], failed: bool, answer: str) -> None:
        """A turn is over and the chat's history has its last words."""
        chat, now = session.session_id, self.clock()
        ids = event.get("request_ids") or [event.get("request_id")]
        senders = {self._from_phone.pop((chat, str(each)), None) for each in ids}
        reason = event.get("stop_reason")
        if reason == "cancelled":
            if not self._from_phone.pop((chat, "stop"), False):
                self._at_computer = now  # stopped in the terminal, or a page there
        elif failed or reason == "spend_limit" or outcome_for_stop_reason(reason) != "completed":
            return  # the spend limit has its own note
        elif True in senders or (False in senders and now - self._at_computer >= AWAY):
            self._wait(session, "finished", first_sentence(answer), 0, lambda: True)

    def _wait(
        self, session: Any, kind: str, text: str, seconds: float, holds: Callable[[], bool],
        approval: str = "",
    ) -> None:
        self._waiting.setdefault(session.session_id, []).append(
            (self.clock() + seconds, holds, (session, kind, text, approval))
        )

    def due(self) -> list[tuple[Any, str, str, str]]:
        """The notes to send now: the newest of each chat that still holds."""
        now, ready = self.clock(), []
        self._told = {chat: at for chat, at in self._told.items() if now - at < CHAT_GAP}
        for chat, notes in list(self._waiting.items()):
            notes = [note for note in notes if note[1]()]
            ripe = [note for note in notes if note[0] <= now]
            if ripe and chat not in self._told:
                ready.append(ripe[-1][2])
                self._told[chat] = now
                notes = [note for note in notes if note[0] > now]
            if notes:
                self._waiting[chat] = notes
            else:
                del self._waiting[chat]
        return ready
