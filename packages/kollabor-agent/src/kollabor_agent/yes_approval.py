"""Tool calls that run on the user's own yes instead of an approval prompt.

A voice turn never waits on a prompt nobody can click. A call it may not run
unasked (the voice guard's ``confirmation_required``, or a permission prompt)
comes back "not run yet" and is kept here, and the model asks for the OK in its
reply. A yes answers only the agent's last reply, once it is finished: a short
yes lets each call that reply asked for run once, a short no drops them, and
anything else is a normal turn that leaves nothing for a later yes. A yes said
while the reply is still being written or spoken (a talk-over) answers nothing,
and a voice ask stops counting after ASK_OPEN_SECONDS. In voice mode the ask is said with
the speak tool, before the turn is over: from there on a yes answers it (`asked_aloud`).

A typed turn's approval prompt that its turn leaves open (a Stop, 5 minutes with
no answer) is parked here too: its card answers it, and the user's typed yes or
no closes that card.
"""

from __future__ import annotations

import json
import logging
import re
import time
from contextvars import ContextVar
from typing import Any, Callable, Mapping

from .voice_admission import is_voice_origin

logger = logging.getLogger(__name__)

NEEDS_YES = (
    "Not run yet: this needs the user's OK. Tell them in a few plain words what you "
    "want to run and why, and ask for a yes. Their yes runs it."
)
# A turn the user did not say (the voice greeting) asks for nothing.
NOT_IN_HIDDEN_TURN = (
    "Not run: nothing that needs the user's OK runs before they have said anything."
)
ASK_OPEN_SECONDS = 300.0  # a voice ask nobody answered in 5 minutes stops counting

# How the call running now may get the user's OK, for PermissionManager: "yes"
# (their yes already approved it) or "ask" (a voice turn: never wait on a prompt).
call_approval: ContextVar[str | None] = ContextVar("call_approval", default=None)

# "Yes, run it.", "okay, you don't have to ask, just do it": "thanks" is still no yes.
_YES_HEAD = (
    r"(?:yes|yeah|yep|yup|sure(?: thing)?|ok|okay|all right|alright|absolutely|of course|affirmative"
    r"|go|go on|go ahead|go for it|proceed|sounds good|fine|that's fine|(?:i )?approved?(?: it| that)?"
    r"|please do|(?:just )?(?:do|run) (?:it|that|this|them|those)"
    r"|you (?:don't|do not) (?:have|need) to ask(?: me)?|no need to ask)"
)
_YES = re.compile(rf"(?:please )?{_YES_HEAD}(?: (?:and )?(?:{_YES_HEAD}|please|now))*")
_NO_HEAD = r"(?:no|nope|nah|don't|do not|cancel|deny|never mind)"
_NO = re.compile(rf"{_NO_HEAD}(?: (?:{_NO_HEAD}|thanks|thank you|do it|do that|it|that))*")


def human_answer(text: str) -> str | None:
    """"yes" or "no" when the whole message is a short answer, else None."""
    words = " ".join(re.sub(r"[^a-z']+", " ", text.lower().replace("’", "'")).split())
    if _YES.fullmatch(words):
        return "yes"
    if _NO.fullmatch(words):
        return "no"
    return None


def _call(tool_data: Mapping[str, Any]) -> tuple[str, str, dict[str, Any]]:
    raw_kind = str(tool_data.get("type", "")).lower().replace("-", "_")
    kind = "terminal" if raw_kind == "git" else raw_kind
    # An MCP or plugin tool's own name: two tools never share a yes.
    name = str(tool_data.get("name") or "")
    if name.lower().replace("-", "_") in (kind, raw_kind):
        name = ""
    # A native call's arguments, an MCP call's, or an XML call's on top.
    args = next(
        (value for value in (tool_data.get("input"), tool_data.get("arguments")) if isinstance(value, Mapping)),
        None,
    )
    if args is None:
        args = {
            key: value
            for key, value in tool_data.items()
            if key not in ("id", "raw", "name", "type", "arguments", "input")
            and not str(key).startswith("_")
        }
    fields = {key: value for key, value in args.items() if value not in (None, "", False)}
    if isinstance(fields.get("command"), str):
        fields["command"] = fields["command"].strip()  # quotes stay: a shell runs them
    return kind, name, fields


def approval_key(tool_data: Mapping[str, Any]) -> str:
    """The call itself: the same tool and arguments, whatever its call id."""
    return json.dumps(_call(tool_data), sort_keys=True, default=str)


def _describe(tool_data: Mapping[str, Any]) -> str:
    kind, name, fields = _call(tool_data)
    if isinstance(fields.get("command"), str):
        return fields["command"]
    return f"{name or kind} {json.dumps(fields, sort_keys=True, default=str)[:300]}"


class YesApprovals:
    """The calls the agent's last reply asked the user to OK, and the ones their yes approved."""

    def __init__(self) -> None:
        # The reply being written: approval key -> (what it runs, its voice turn).
        self._replying: dict[str, tuple[str, str | None]] = {}
        self._asked: dict[str, str] = {}  # the last finished reply's: approval key -> what it runs
        self._asked_until = 0.0  # when a voice ask stops counting (0: a typed one never does)
        self._aloud = False  # the turn that runs asked with the speak tool
        self._approved: set[str] = set()
        self._note = ""
        self._conversation: str | None = None
        self._cards: dict[tuple[str, str], tuple[str, str | None]] = {}  # (call id, permission owner) -> approval key
        self._unclaimed_cards: dict[str, list[tuple[str, str]]] = {}
        self._replying_cards: dict[str, set[tuple[str, str]]] = {}
        self._asked_cards: dict[str, set[tuple[str, str]]] = {}
        # Closes a parked prompt's card with its exact permission owner.
        self.close_card: Callable[[str, str | None, bool | None], None] | None = None

    def ask(self, tool_data: Mapping[str, Any], context: Mapping[str, Any] | None = None) -> None:
        """Keep a call that needs the user's OK for the reply being written."""
        turn = None
        if is_voice_origin(context):
            if context.get("voice_hidden") is True:
                key = approval_key(tool_data)
                call_id = str(tool_data.get("id") or "")
                unclaimed = self._unclaimed_cards.get(key, [])
                for index in range(len(unclaimed) - 1, -1, -1):
                    if unclaimed[index][0] == call_id:
                        unclaimed.pop(index)
                        break
                if not unclaimed:
                    self._unclaimed_cards.pop(key, None)
                return  # the greeting: the user has not said anything yet
            turn = str(context.get("turn_id") or "")
        key = approval_key(tool_data)
        self._replying[key] = (_describe(tool_data), turn)
        call_id = str(tool_data.get("id") or "")
        unclaimed = self._unclaimed_cards.get(key, [])
        for index in range(len(unclaimed) - 1, -1, -1):
            card = unclaimed[index]
            if card[0] == call_id:
                unclaimed.pop(index)
                self._replying_cards.setdefault(key, set()).add(card)
                break
        if not unclaimed:
            self._unclaimed_cards.pop(key, None)

    def on_reply_done(self) -> None:
        """The agent's reply is finished: what it asked for, or nothing, is what a yes answers now."""
        asks = dict(self._replying)
        self._replying.clear()
        if self._aloud:  # what it asked for out loud stays open; the rest was never heard
            self._aloud = False
            self._replying_cards.clear()
            return
        self._asked = {key: what for key, (what, _) in asks.items()}
        self._asked_cards = {
            key: set(self._replying_cards.get(key, set())) for key in asks
        }
        self._replying_cards.clear()
        spoken = any(turn is not None for _, turn in asks.values())
        self._asked_until = time.monotonic() + ASK_OPEN_SECONDS if spoken else 0.0

    def asked_aloud(self) -> None:
        """The agent said a line with the speak tool: a yes answers what it asked for up to here."""
        if self._replying:
            self._aloud = False
            self.on_reply_done()
            self._aloud = True

    def has_open_ask(self) -> bool:
        """The agent's last reply asked for an OK that a yes would still answer."""
        if not self._asked:
            return False
        return not self._asked_until or time.monotonic() < self._asked_until

    def take(self, tool_data: Mapping[str, Any]) -> bool:
        """True once for a call the user's yes approved."""
        if not self._approved:
            return False
        key = approval_key(tool_data)
        if key not in self._approved:
            return False
        self._approved.discard(key)
        return True

    def park(self, tool_data: Mapping[str, Any], permission_id: str | None = None) -> None:
        """Its approval prompt stays open past its turn: its card answers it too."""
        card = (str(tool_data.get("id")), str(permission_id or ""))
        key = approval_key(tool_data)
        self._cards[card] = (key, permission_id)
        self._unclaimed_cards.setdefault(key, []).append(card)

    def _forget_card(self, card: tuple[str, str]) -> tuple[str, str | None] | None:
        owner = self._cards.pop(card, None)
        if owner is None:
            return None
        key, _permission_id = owner
        unclaimed = self._unclaimed_cards.get(key)
        if unclaimed is not None:
            self._unclaimed_cards[key] = [candidate for candidate in unclaimed if candidate != card]
            if not self._unclaimed_cards[key]:
                self._unclaimed_cards.pop(key, None)
        for associations in (self._replying_cards, self._asked_cards):
            cards = associations.get(key)
            if cards is not None:
                cards.discard(card)
                if not cards:
                    associations.pop(key, None)
        return owner

    def answered_on_card(
        self,
        tool_data: Mapping[str, Any],
        allowed: bool | None,
        permission_id: str | None = None,
    ) -> str:
        """A parked prompt was answered on its card: what to run now, or "".

        Allow approves that call once and Deny drops the ask; a prompt that closed
        unanswered (None) leaves it open. A card the user's typed answer already
        closed does nothing.
        """
        if not permission_id:
            return ""
        card = (str(tool_data.get("id")), permission_id)
        owner = self._forget_card(card)
        if owner is None or allowed is None:
            return ""
        key, _permission_id = owner
        self._asked.pop(key, None)
        if not allowed:
            return ""
        self._approved.add(key)
        return _describe(tool_data)

    def _close_cards(self, cards: set[tuple[str, str]], allowed: bool | None) -> None:
        for card in cards:
            owner = self._forget_card(card)
            if owner is not None and self.close_card is not None:
                self.close_card(card[0], owner[1], allowed)

    def on_human_input(self, text: str, conversation: str | None = None, *, talk_over: bool = False) -> None:
        """The user's own message (never another agent's or the model's).

        ``talk_over``: they started saying it while the agent was still talking.
        """
        self._approved.clear()
        self._note = ""
        self._replying.clear()  # said before that reply was done: it answers none of it
        self._replying_cards.clear()
        self._aloud = False
        if conversation != self._conversation:
            if self._conversation is not None:
                # /resume or a new chat: what the agent asked is not in this one.
                self._asked.clear()
                self._asked_cards.clear()
                self._close_cards(set(self._cards), None)
            self._conversation = conversation
        if self._asked_until and time.monotonic() > self._asked_until:
            self._asked.clear()
            self._asked_cards.clear()
        answer = human_answer(text) if self._asked and not talk_over else None
        if answer == "yes":
            self._approved = set(self._asked)
            calls = "\n".join(f"- {what}" for what in self._asked.values())
            self._note = (
                f"The user just said yes to what you asked to run:\n{calls}\n"
                "Run exactly those now, then tell them what you found."
            )
        if answer:
            logger.info(f"The user's {answer} answered {len(self._asked)} asked call(s)")
            cards = set().union(*(self._asked_cards.get(key, set()) for key in self._asked))
            self._close_cards(cards, answer == "yes")
        self._asked.clear()  # a yes answers only the reply just before it; its card stays open
        self._asked_cards.clear()

    def take_note(self) -> str:
        """The one-shot note that tells the model what the user's yes approved."""
        note, self._note = self._note, ""
        return note
