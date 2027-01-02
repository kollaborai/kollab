"""Idle supervisor: open hub work must never idle past the wake cooldown.

Issue #211: agents and the koordinator go idle while work sits queued.
Agents only act when a message or cron fires, and a finished worker reports
to a koordinator that itself ends its turn — so open work could sit for
hours until an operator nudged someone.

This module holds the supervisor's decision logic. ``evaluate`` is a pure
function of (ledger, roster, now, config, state) -> decisions with ONE
documented side effect: stalled cards past their nudge grace are requeued
on the ledger itself, so the wake text always matches disk state. The hub
plugin runs it on a poll loop (coordinator only) and delivers decisions
through the existing wake paths: a self-targeted message re-invokes the
local coordinator the same way self-targeted cron does, and remote peers
get ``_deliver_to_agent``.

Acceptance (issue #211): a hub with open ledger items never stays idle
past the wake cooldown (~2 minutes by default, poll every 10s) without an
operator nudge.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .task_ledger import TASK_FOLDER

DEFAULT_POLL_INTERVAL = 10.0
DEFAULT_STALL_THRESHOLD = 900.0
"""Seconds of card inactivity before a worker is nudged (15m default)."""

DEFAULT_WAKE_COOLDOWN = 120.0
"""Minimum seconds between coordinator wakes, so one poll pass per burst."""

DEFAULT_NUDGE_GRACE = 300.0
"""Seconds a worker has to respond after a stall nudge before requeue."""

DEFAULT_MAX_REASSIGNMENTS = 3
"""A card requeued this many times is reported as blocked, not requeued."""

DEFAULT_WAKE_INEFFICACY = 3
"""Wakes delivered with no completed coordinator turn before alerting.

Issue #283: a wake that never produces a turn (provider down, context
overflow, compaction paused) is indistinguishable from a working wake
unless someone counts. Once this many wakes land without a completed
turn, the supervisor says so instead of looping in silence.
"""

DEFAULT_ALERT_COOLDOWN = 900.0
"""Minimum seconds between stalled-coordinator alerts."""

DEFAULT_HANDOFF_ACK_TIMEOUT = 120.0
"""Seconds a handed-off task may go unacknowledged before a resend, and
again before the unacknowledged handoff is surfaced (issue #283)."""

HANDOFF_MAX_RETRIES = 1

DEFAULT_HANDOFF_RESEND = False
"""Resend an unacknowledged handoff once before alerting. Off by default: a
resend wakes the assignee again, which changes how agents take messages."""

# Presence states from which a direct coordinator-originated message can
# re-invoke an agent. "waiting" agents accept coordinator delivery, which
# is exactly what the supervisor is.
WAKEABLE_STATES = frozenset(
    {"idle", "ready", "registered", "booting", "waiting", "unknown"}
)

DEAD_STATES = frozenset({"dead", "disconnecting", "disconnected"})


@dataclass
class SupervisorDecision:
    """One action the hub plugin should take for the supervisor."""

    kind: str  # wake_coordinator | nudge_worker | requeue_stalled |
    # retry_handoff | alert_handoff_unacked | alert_handoff_unreadable |
    # alert_coordinator_stalled
    card_id: str = ""
    worker: str = ""  # coordinator identity for wakes, assignee for nudges
    text: str = ""


@dataclass
class SupervisorState:
    """Cooldown bookkeeping carried between evaluate() calls.

    ``last_turn_end`` / ``wakes_since_turn`` / ``last_error`` are stamped
    by the hub plugin: a completed turn proves the coordinator is alive,
    a failed turn only explains why it is not. Wakes are counted against
    the last completed turn so a wedged coordinator is detected rather
    than endlessly re-woken.
    """

    last_wake: float = 0.0
    nudges: Dict[str, float] = field(default_factory=dict)
    last_turn_end: float = 0.0
    wakes_since_turn: int = 0
    last_error: str = ""
    last_alert: float = 0.0


# -- handoff tracking (issue #283) -----------------------------------------
# A handoff is a ledger card plus structured checkpoints (data.handoff =
# sent | retry | alert | ack). The card is the durable record, so a handed
# off task stays visible on the ledger until the assignee proves receipt:
# any checkpoint after the last sent/retry marker (a claim, a progress note
# or an explicit ack) counts. No new storage layer.


def handoff_status(card) -> Tuple[float, bool, int, bool]:
    """(sent_at, acked, retries, alerted) for a card's current handoff."""
    sent_at, acked, retries, alerted = 0.0, False, 0, False
    for cp in card.checkpoints or []:
        mark = (cp.get("data") or {}).get("handoff")
        if mark == "sent":
            sent_at, acked, retries, alerted = cp.get("ts", 0.0), False, 0, False
        elif mark == "retry":
            sent_at, acked, retries = cp.get("ts", 0.0), False, retries + 1
        elif mark == "alert":
            alerted = True
        elif sent_at:
            acked = True
    return sent_at, acked, retries, alerted


def begin_handoff(ledger, task_id: str, assigner: str, assignee: str, directive: str):
    """Track a directive just sent to ``assignee``; returns the card or None.

    Reuses the card ``task_id`` names (claiming it for the assignee when
    still open), else creates one under that id. None when the card is held
    by someone else or is terminal.
    """
    card = ledger.get(task_id) if task_id else None
    if card is None:
        card = ledger.create(
            assigner=assigner,
            assignee=assignee,
            directive=directive[:500],
            report_to=assigner,
            card_id=task_id,
        )
    elif card.status == "open" and not card.assignee:
        card = ledger.claim(card.id, assignee)
    if card is None or card.status != "active" or card.assignee != assignee:
        return None
    ledger.checkpoint(card.id, f"handed off to {assignee}", {"handoff": "sent"})
    return card


def ack_handoff(ledger, task_id: str, by: str) -> bool:
    """The assignee received the task; clears its unacknowledged handoff."""
    card = ledger.get(task_id) if task_id else None
    if card is None or card.status != "active":
        return False
    sent_at, acked, _, _ = handoff_status(card)
    if not sent_at or acked:
        return False
    return ledger.checkpoint(
        card.id, f"handoff acknowledged by {by}", {"handoff": "ack"}
    )


def unacked_handoffs(
    ledger, *, read_errors: Optional[List[str]] = None
) -> List[Any]:
    """Active cards with a handoff nobody has acknowledged, oldest first."""
    out = []
    for card in ledger.get_all(status="active", read_errors=read_errors):
        sent_at, acked, _, _ = handoff_status(card)
        if sent_at and not acked:
            out.append((sent_at, card))
    return [c for _, c in sorted(out, key=lambda p: p[0])]


def runs_on_acp(agent: Any) -> bool:
    """True for an agent whose harness speaks ACP (a roster dict or an AgentRuntime)."""
    tags = agent.get("tags") if isinstance(agent, dict) else getattr(agent, "tags", None)
    return str((tags or {}).get("provider", "")) == "acp"


def task_report_calls(card_id: str, acp: bool) -> Tuple[str, str]:
    """How a worker saves progress on a card and how it finishes it.

    An ACP harness never reaches kollab's tag parser, so a written
    <task_checkpoint> tag saves nothing; it has the kollab-hub tools instead (#2322).
    """
    if acp:
        return (
            f'the kollab-hub task_checkpoint tool (task_id "{card_id}", note)',
            f'the kollab-hub task_complete tool (task_id "{card_id}", result)',
        )
    return (
        f'<task_checkpoint id="{card_id}">note</task_checkpoint>',
        f'<task_complete id="{card_id}">result</task_complete>',
    )


def nothing_to_decide(card_id: str) -> str:
    """Why task_approve or task_reject changed nothing."""
    return (
        f"nothing to decide on task {card_id}: the id is wrong, the task is not finished,"
        " it was already decided, or it reports to another agent"
    )


def send_back_call(card_id: str, worker: str, acp: bool) -> str:
    """How a reviewer sends finished work back. An ACP harness has no reject tool, so it messages the worker."""
    if acp:
        return f"message {worker} with the kollab-hub hub_msg tool"
    return f'<task_reject id="{card_id}">what to change</task_reject>'


def _online(roster: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    return [
        a for a in (roster or []) if str(a.get("state", "")).lower() not in DEAD_STATES
    ]


def _pick_coordinator(
    roster: Optional[List[Dict[str, Any]]],
) -> Optional[Dict[str, Any]]:
    """Prefer an idle coordinator (it can be woken cheapest); else any."""
    coords = [a for a in _online(roster) if a.get("is_coordinator")]
    for coord in coords:
        if str(coord.get("state", "")).lower() in WAKEABLE_STATES:
            return coord
    return coords[0] if coords else None


def _idle_workers(
    roster: Optional[List[Dict[str, Any]]],
) -> List[str]:
    """Worker identities that could take a card right now."""
    out = []
    for a in _online(roster):
        identity = str(a.get("identity", "") or "").strip()
        if not identity or a.get("is_coordinator"):
            continue
        if str(a.get("state", "")).lower() in ("idle", "ready"):
            out.append(identity)
    return sorted(out)


def _card_line(card) -> str:
    title = " ".join(str(card.directive or "").split())[:70]
    return f"  [{card.id}] (p{card.priority}) {title}"


def evaluate(
    ledger,
    roster: Optional[List[Dict[str, Any]]],
    now: float,
    *,
    stall_threshold: float = DEFAULT_STALL_THRESHOLD,
    wake_cooldown: float = DEFAULT_WAKE_COOLDOWN,
    nudge_grace: float = DEFAULT_NUDGE_GRACE,
    max_reassignments: int = DEFAULT_MAX_REASSIGNMENTS,
    wake_inefficacy: int = DEFAULT_WAKE_INEFFICACY,
    alert_cooldown: float = DEFAULT_ALERT_COOLDOWN,
    handoff_ack_timeout: float = DEFAULT_HANDOFF_ACK_TIMEOUT,
    handoff_resend: bool = DEFAULT_HANDOFF_RESEND,
    state: Optional[SupervisorState] = None,
) -> Tuple[List[SupervisorDecision], SupervisorState]:
    """Decide what the supervisor should do this pass.

    Decisions in order:
      retry_handoff            — a handed-off task is still unacknowledged
                                 after ``handoff_ack_timeout``: resend once
                                 (``text`` is the directive). Only when
                                 ``handoff_resend`` is on.
      alert_handoff_unacked    — still unacknowledged (after the resend, if
                                 any): say
                                 so (issue #283). Both are recorded on the
                                 card here, so each fires once per handoff.
      alert_handoff_unreadable — at least one task card could not be read, so
                                 its handoff state is unknown.
      nudge_worker             — first stall of an active card whose worker
                                 is online; one nudge per stall window.
      requeue_stalled          — card still stalled after its nudge grace (or
                                 worker offline): back to the open queue,
                                 unassigned. Done on the ledger here so the
                                 wake text below reflects it; the plugin only
                                 logs this decision.
      wake_coordinator         — open or stalled work exists and the
                                 coordinator is idle, throttled by
                                 ``wake_cooldown``.
      alert_coordinator_stalled — too many wakes without a completed
                                 coordinator turn: the coordinator is wedged
                                 and a human must see it (issue #283). The
                                 wake still goes out, so the hub recovers by
                                 itself the moment the blockage clears.

    Returns (decisions, next_state). ``state`` may be shared/mutated.
    """
    state = state if state is not None else SupervisorState()
    decisions: List[SupervisorDecision] = []

    read_errors: List[str] = []
    for card in unacked_handoffs(ledger, read_errors=read_errors):
        sent_at, _, retries, alerted = handoff_status(card)
        if now - sent_at < handoff_ack_timeout:
            continue
        who = card.assignee
        if handoff_resend and retries < HANDOFF_MAX_RETRIES:
            ledger.checkpoint(
                card.id,
                "handoff resent: no acknowledgement",
                {"handoff": "retry"},
            )
            decisions.append(
                SupervisorDecision(
                    kind="retry_handoff",
                    card_id=card.id,
                    worker=who,
                    text=str(card.directive or ""),
                )
            )

        elif not alerted:
            ledger.checkpoint(
                card.id, "handoff unacknowledged: alerted", {"handoff": "alert"}
            )
            decisions.append(
                SupervisorDecision(
                    kind="alert_handoff_unacked",
                    card_id=card.id,
                    worker=who,
                    text=(
                        f"task {card.id} was handed to {who}"
                        f"{' and resent' if retries else ''} but"
                        f" never acknowledged ({int(now - sent_at)}s)."
                        f" {who} may be offline, wedged or not reading its"
                        " inbox."
                    ),
                )
            )

    unreadable_ids = sorted(set(read_errors))
    if unreadable_ids and now - state.last_alert >= alert_cooldown:
        card_list = ", ".join(unreadable_ids)
        card_label = "card" if len(unreadable_ids) == 1 else "cards"
        unread = (
            "the task folder"
            if TASK_FOLDER in unreadable_ids
            else f"task {card_label} {card_list}"
        )
        decisions.append(
            SupervisorDecision(
                kind="alert_handoff_unreadable",
                card_id=unreadable_ids[0],
                text=(
                    f"could not read {unread}; task status "
                    "and handoff acknowledgement are unknown, so an "
                    "unacknowledged handoff may have been skipped"
                ),
            )
        )
        state.last_alert = now

    open_cards = ledger.get_open()
    stalled_cards = ledger.get_stalled(stall_threshold, now=now)

    # Nudge records for cards that recovered (checkpoint arrived) are
    # stale: a fresh stall must earn a fresh nudge.
    stalled_ids = {c.id for c in stalled_cards}
    nudges = {cid: ts for cid, ts in state.nudges.items() if cid in stalled_ids}

    requeued: List[Any] = []
    blocked: List[Any] = []

    for card in stalled_cards:
        worker = str(card.assignee or "").strip()
        worker_presence = next(
            (a for a in _online(roster) if a.get("identity") == worker), None
        )
        worker_online = worker_presence is not None
        worker_working = (
            worker_presence is not None
            and str(worker_presence.get("state", "")).lower() == "working"
        )
        ref = card.last_activity_at or card.updated_at
        # A working worker may be in a long turn. Give it up to four stall
        # windows before treating the card as abandoned.
        if worker_working and now - ref <= 4 * stall_threshold:
            continue

        nudged_at = nudges.get(card.id)
        if worker and worker_online and nudged_at is None:
            # First stall: give the worker one nudge before taking the
            # card back. The nudge itself re-invokes the worker.
            minutes = max(1, int(stall_threshold / 60))
            checkpoint, complete = task_report_calls(
                card.id, runs_on_acp(worker_presence)
            )
            decisions.append(
                SupervisorDecision(
                    kind="nudge_worker",
                    card_id=card.id,
                    worker=worker,
                    text=(
                        f"[idle-supervisor] task {card.id} has had no"
                        f" activity for over {minutes}m. Report progress"
                        f" with {checkpoint} or finish with {complete}."
                        " If you are stuck, say so —"
                        " otherwise the card will be requeued to the"
                        " open queue for reassignment."
                    ),
                )
            )
            nudges[card.id] = now
        elif (
            worker
            and worker_online
            and nudged_at is not None
            and now - nudged_at < nudge_grace
        ):
            # The worker has a real grace window to receive and answer the
            # nudge; a later poll must not churn the assignment.
            continue
        elif card.reassignments < max_reassignments:
            fresh = ledger.requeue_stalled(
                card.id,
                reason=(
                    "worker offline since claim"
                    if not worker_online
                    else "stalled past nudge grace"
                ),
            )
            if fresh is not None:
                decisions.append(
                    SupervisorDecision(
                        kind="requeue_stalled",
                        card_id=card.id,
                        worker=worker,
                        text=_card_line(fresh),
                    )
                )
                requeued.append(fresh)
                nudges.pop(card.id, None)
        else:
            blocked.append(card)

    needs_wake = bool(open_cards or requeued or blocked)
    wake_decision: Optional[SupervisorDecision] = None
    if needs_wake:
        coord = _pick_coordinator(roster)
        if coord is not None and now - state.last_wake >= wake_cooldown:
            lines: List[str] = ["[idle-supervisor] open work on the ledger."]
            if open_cards:
                lines.append(f"open cards ({len(open_cards)}):")
                lines.extend(_card_line(c) for c in open_cards)
            if requeued:
                lines.append(f"requeued after stall ({len(requeued)}):")
                lines.extend(_card_line(c) for c in requeued)
            if blocked:
                lines.append(
                    f"blocked at max reassignments ({len(blocked)}):"
                    " needs human/coordinator review"
                )
                lines.extend(_card_line(c) for c in blocked)
            idle = _idle_workers(roster)
            if idle:
                lines.append(f"idle workers: {', '.join(idle)}")
            lines.append(
                "assign before ending your turn:"
                ' <hub_msg to="worker" task_id="card-id">directive'
                "</hub_msg> claims the open card for that worker,"
                ' or claim it yourself with <hub_claim id="card-id"/>.'
            )
            wake_decision = SupervisorDecision(
                kind="wake_coordinator",
                worker=str(coord.get("identity", "") or ""),
                text="\n".join(lines),
            )
            # Wake efficacy (issue #283): count this wake against the last
            # COMPLETED turn. A wake whose turn errors out (context
            # overflow, provider outage) never proves life, so enough of
            # them in a row means the coordinator is stalled, not busy.
            # The wake still goes out — it is also the recovery path once
            # the blockage clears (e.g. compaction finished).
            state.wakes_since_turn += 1
            stalled_seconds = now - state.last_turn_end if state.last_turn_end else 0.0
            if (
                state.wakes_since_turn >= wake_inefficacy
                and stalled_seconds >= stall_threshold
                and now - state.last_alert >= alert_cooldown
            ):
                minutes = max(1, int(stalled_seconds // 60))
                err = (
                    f"; last turn error: {state.last_error}" if state.last_error else ""
                )
                decisions.append(
                    SupervisorDecision(
                        kind="alert_coordinator_stalled",
                        worker=str(coord.get("identity", "") or ""),
                        text=(
                            f"coordinator has not completed a turn in"
                            f" {minutes}m while {state.wakes_since_turn}"
                            f" supervisor wakes were delivered{err}."
                            " Waking cannot fix this: check the provider"
                            " profile, /compact status and the app log."
                        ),
                    )
                )
                state.last_alert = now
            decisions.append(wake_decision)
            state.last_wake = now
            state.nudges = nudges
            return decisions, state

    state.nudges = nudges
    return decisions, state
