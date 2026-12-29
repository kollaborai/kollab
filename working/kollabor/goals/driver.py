"""GoalTurnDriver: bridges GoalService policy to the existing queue
processor execution path (spec section 11 seam 5).

GoalService owns policy and state only; this driver runs goal-owned turns
through the SAME continuation machinery the Hub path uses
(`_continue_conversation` + tool loop). There is no second provider-calling
loop. After each turn settles, the driver re-runs the guarded eligibility
check — user input wins, stop intents apply, bounds gate dispatch.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

from kollabor.goals.reviewer import load_reviewer_prompt, resolve_reviewer_profile, review_goal
from kollabor.goals.service import (
    BoundaryContext,
    GoalError,
    GoalService,
    TurnOutcome,
)
from kollabor.state.goal_store import GoalStoreError
from kollabor_ai.goal_image_scope import goal_image_scope
from kollabor_ai.message_content import MessageContentError, normalize_message_content
from kollabor_tui.display_tap import publish_semantic
from kollabor_tui.turn_context import current_turn

logger = logging.getLogger(__name__)

MAX_GOAL_CHAIN_TURNS = 50  # per-attempt spin backstop, mirrors hub continue

#: tool types whose results count as file/state mutations for evidence
#: freshness (8.5). Unknown tools default to non-mutating.
MUTATING_TOOL_TYPES = {
    "file_write",
    "file_edit",
    "edit_file",
    "write_file",
    "create_file",
    "shell",
    "bash",
    "terminal",
    "apply_patch",
}


def goal_execution_unavailable_reason(coordinator: Any) -> Optional[str]:
    """Report a known unsupported selected provider before scheduling work.

    ACP harnesses own their tools; Kollab does not yet bind their controls
    and results to its typed goal-reporting and evidence contract. Sending
    the native continuation to them cannot satisfy that contract.
    """
    unknown_profile = (
        "/goal cannot start or resume because the active profile could not "
        "be determined. Select a working profile and try again."
    )
    manager = getattr(coordinator, "profile_manager", None)
    if manager is None:
        return unknown_profile
    try:
        profile = manager.get_active_profile()
        if profile is None:
            return unknown_profile
        provider = profile.get_provider()
    except Exception:
        return unknown_profile
    if not str(provider or "").strip():
        return unknown_profile
    if str(provider).strip().lower() == "acp":
        return (
            "/goal is unavailable for ACP: Kollab cannot verify goal evidence "
            "or token spend yet. Switch to a native provider profile."
        )
    queue = getattr(coordinator, "_queue_processor", None)
    if getattr(queue, "spend_paused", False) is True:
        return f"{queue.spend_limit.pause_text} Change the limit or the model, then resume the goal."
    return None


class GoalTurnDriver:
    def __init__(self, service: GoalService, coordinator):
        self.service = service
        self.coord = coordinator
        self._running_goals: set[str] = set()
        self._yielded_goals: set[str] = set()
        self._settled_while_running: set[str] = set()
        self._tool_seq = 0

        # single reporting surface (9.1) through the unified tool pipeline
        from kollabor.goals.tooling import register_goal_tools

        register_goal_tools(
            coordinator.response_parser, coordinator.tool_executor, service
        )
        # evidence provenance: the runtime records tool results itself
        qp = getattr(coordinator, "_queue_processor", None)
        if qp is not None:
            qp.on_tool_batch = self._on_tool_batch
            # settle-driven wake (10.3): qp calls this once the queue
            # drains and no continuation is pending
            qp.on_turn_settled = self.wake_yielded

    # ------------------------------------------------------------------
    # public entry
    # ------------------------------------------------------------------

    def schedule(self, goal_id: str) -> None:
        """Kick the goal loop as a background task (idempotent per goal)."""
        if goal_id in self._running_goals:
            return
        # pipe mode is one query + exit (same guard as hub continue);
        # a goal loop there would race process teardown
        renderer = getattr(self.coord, "renderer", None)
        if getattr(renderer, "pipe_mode", False):
            logger.info("goal driver: pipe mode active, not scheduling")
            return
        runner = getattr(self.coord, "create_background_task", None)

        def _fallback_runner(coro, name=None):
            asyncio.get_running_loop().create_task(coro)

        runner = runner or _fallback_runner
        runner(self.start(goal_id), name=f"goal_driver_{goal_id[:8]}")

    async def start(self, goal_id: str) -> None:
        if goal_id in self._running_goals:
            return
        self._running_goals.add(goal_id)
        try:
            await self._drive(goal_id)
        except Exception as exc:
            logger.error("goal driver error for %s: %s", goal_id, exc)
            self._report_driver_error(goal_id, exc)
            self._safe_error_pause(goal_id, exc)
        finally:
            replay_settlement = goal_id in self._settled_while_running
            self._settled_while_running.discard(goal_id)
            self._running_goals.discard(goal_id)
            self.service.clear_dispatched(goal_id)
            if replay_settlement:
                # A queue-settle callback can arrive while this driver owns
                # the running guard. Replay it only after releasing that guard
                # so a just-yielded goal cannot lose its wake.
                self.wake_yielded()

    def wake_yielded(self) -> None:
        """Settle-driven wake (spec 10.3): after the interrupting turn
        settles (queue drained + no continuation), re-kick goal loops that
        yielded to user input. schedule() re-runs the full boundary
        checklist — user input still wins over the wake."""
        for goal_id in list(self._yielded_goals):
            if goal_id in self._running_goals:
                self._settled_while_running.add(goal_id)
                continue
            try:
                record = self.service.store.get(goal_id)
            except GoalStoreError:
                self._yielded_goals.discard(goal_id)
                continue
            if record.status != "active":
                self._yielded_goals.discard(goal_id)
                continue
            self._yielded_goals.discard(goal_id)
            self.schedule(goal_id)

    def _conversation_uid(self) -> Optional[str]:
        """This daemon's conversation uid, read the way /goal reads it."""
        bus = getattr(self.coord, "event_bus", None)
        try:
            state = bus.get_service("state_service") if bus is not None else None
            uid = state.get_conversation_uid() if state is not None else None
        except Exception:
            return None
        return uid or None

    def check_stalled(self) -> Optional[str]:
        """Schedule this conversation's active goal when no loop drives it (#389).

        A loop that yields waits for a settled turn to wake it. When that turn
        never comes (the provider was down, a /resume into the conversation),
        the goal stays active with nothing driving it. schedule() is idempotent
        and maybe_continue still lets user input win. A goal whose last turn was
        cut off by a process that is gone is paused instead (#397). Returns the
        goal id it scheduled, or None.
        """
        uid = self._conversation_uid()
        if not uid:
            return None
        try:
            record = self.service.active(uid)
        except GoalStoreError:
            return None
        if (
            record is None
            or record.status != "active"
            or record.goal_id in self._running_goals
        ):
            return None
        if self.service._goal_turn_in_flight(record.goal_id):
            # dispatched and never settled, and no loop here drives it: that
            # work is ambiguous, never continued on its own (spec 7.4). Once
            # the process that dispatched it is gone, pause the goal so the
            # user can check that work and /goal resume (#397)
            if not self._dispatcher_alive(record.goal_id):
                self._pause_unsettled(record.goal_id)
            return None
        self.schedule(record.goal_id)
        return record.goal_id

    def _dispatcher_alive(self, goal_id: str) -> bool:
        """True while another live process may still own an unsettled attempt."""
        try:
            unsettled = {
                attempt.attempt_id
                for attempt in self.service.store.unfinished_attempts(goal_id)
                if attempt.state in ("dispatched", "acked")
            }
            # turn_started rows only: one per attempt and one attempt in flight,
            # so a busy turn's other events can never push its row out
            events = self.service.store.events(goal_id, limit=200, kind="turn_started")
        except GoalStoreError:
            return True  # cannot tell: leave it alone
        from kollabor_config import proc_ctl

        for event in events:
            if event.kind != "turn_started" or event.turn_id not in unsettled:
                continue
            # daemon ids are "<host>:<pid>"; goals.db is local to this machine
            pid_text = (event.daemon_id or "").rpartition(":")[2]
            if not pid_text.isdigit():
                return True  # an owner we cannot check: leave it alone
            pid = int(pid_text)
            if pid == os.getpid():
                continue  # this process, and no loop here drives it
            if not proc_ctl.pid_alive(pid):  # os.kill(pid, 0) sends Ctrl+C on Windows
                continue
            return True
        return False

    def _pause_unsettled(self, goal_id: str) -> None:
        try:
            _record, report = self.service.store.recover_lease(
                goal_id, self.service.daemon_id
            )
        except GoalStoreError as exc:  # LeaseHeld is a GoalStoreError
            logger.warning("goal %s: unsettled attempt left alone: %s", goal_id, exc)
            return
        logger.warning("goal %s paused, its last turn was cut off: %s", goal_id, report)

    async def watch(self, interval: float = 60.0) -> None:
        """Run check_stalled every ``interval`` seconds for the daemon's life."""
        # ponytail: fixed 60 s poll; make it a setting if a goal needs faster pickup
        while True:
            await asyncio.sleep(interval)
            try:
                self.check_stalled()
            except Exception as exc:
                logger.warning("goal watchdog check failed: %s", exc)

    # ------------------------------------------------------------------
    # the loop
    # ------------------------------------------------------------------

    async def _drive(self, goal_id: str) -> None:
        first = True
        while True:
            try:
                record = self.service.store.get(goal_id)
            except GoalStoreError:
                return
            if record.status != "active":
                return

            # An existing goal can outlive a profile change. Apply pending
            # stop intents first, or pause without creating a turn attempt.
            capability_error = goal_execution_unavailable_reason(self.coord)
            if capability_error:
                self.service.maybe_continue(
                    goal_id,
                    TurnOutcome(
                        turn_id="goal-capability",
                        origin="goal",
                        status="error",
                        goal_id=goal_id,
                        error=capability_error,
                    ),
                    self._boundary_ctx(),
                )
                return

            # boundary eligibility: fresh queue state each iteration; user
            # input or pending work here means no dispatch this round (the
            # settle-driven wake or next user turn re-runs the check)
            ctx = self._boundary_ctx()
            if first:
                outcome = TurnOutcome(
                    turn_id="goal-start",
                    origin="goal",
                    status="ok",
                    goal_id=goal_id,
                )
                first = False
            else:
                # settle-driven wake path: caller re-invoked us; treat as
                # a fresh ok boundary
                outcome = TurnOutcome(
                    turn_id=f"wake-{int(time.time())}",
                    origin="goal",
                    status="ok",
                    goal_id=goal_id,
                )

            attempt = self.service.maybe_continue(goal_id, outcome, ctx)
            if attempt is None:
                # not a stop state: record eligibility only when the goal
                # is still active — the settle-driven wake (10.3) re-runs
                # this loop after the application dispatches its own turn
                try:
                    still = self.service.store.get(goal_id)
                except GoalStoreError:
                    still = None
                if still is not None and still.status == "active":
                    self._yielded_goals.add(goal_id)
                return
            self._yielded_goals.discard(goal_id)

            # usage snapshot (8.6): qp settles authoritative per-turn token
            # totals into session_stats as the turn runs — capture the
            # baseline so the delta gates token budgets on real spend
            qp = getattr(self.coord, "_queue_processor", None)
            stats = getattr(qp, "session_stats", None) or {}
            pre_in = int(stats.get("total_input_tokens", 0) or 0)
            pre_out = int(stats.get("total_output_tokens", 0) or 0)

            self.service.note_dispatched(goal_id, attempt)
            task_cancelled = False
            try:
                turn_status, error = await self._run_one_turn(goal_id, attempt)
            except asyncio.CancelledError:
                task_cancelled = True
                turn_status, error = "cancelled", None
            except Exception as exc:
                # settle it as an error turn: an attempt left dispatched reads
                # as a daemon that died mid-turn, and check_stalled skips it
                logger.error("goal turn failed: %s", exc)
                turn_status, error = "error", f"turn failed: {exc}"

            if turn_status == "yielded":
                # No provider request was sent. Keep the goal active and mark
                # this unsent attempt cancelled; the queue's settle callback
                # will re-run the boundary checklist when the human turn ends.
                self.service.store.cancel_attempt(
                    attempt.attempt_id, attempt.lease_epoch
                )
                self._yielded_goals.add(goal_id)
                return

            final = self.service.store.get(goal_id)
            real_outcome = TurnOutcome(
                turn_id=self.service.store.get_attempt(attempt.attempt_id).turn_id,
                origin="goal",
                status=turn_status,
                goal_id=goal_id,
                error=error,
            )
            # usage accounting (8.6): qp settles authoritative per-turn
            # token totals into session_stats after each turn — snapshot
            # the delta so token budgets gate on real spend
            stats = getattr(qp, "session_stats", None) or {}
            delta_in = int(stats.get("total_input_tokens", 0) or 0) - pre_in
            delta_out = int(stats.get("total_output_tokens", 0) or 0) - pre_out
            usage: List[Dict[str, Any]] = []
            if delta_in or delta_out:
                usage = [{"tokens": float(delta_in + delta_out)}]
            try:
                self.service.finish_turn(
                    goal_id, attempt, real_outcome, request_usage=usage
                )
            except GoalStoreError as exc:
                logger.warning("finish_turn failed for %s: %s", goal_id, exc)

            if task_cancelled:
                try:
                    self.service.maybe_continue(goal_id, real_outcome, self._boundary_ctx())
                finally:
                    raise asyncio.CancelledError

            # commit completion only after the tool batch settled (8.5)
            try:
                done = await self._review_pending_completion(goal_id)
            except GoalStoreError:
                done = None
            if done is not None:
                logger.info("goal %s complete", goal_id[:8])
                return

            if turn_status != "ok":
                # cancelled/error outcomes apply their policy at the
                # boundary (8.3): pause, never auto-restart
                try:
                    self.service.maybe_continue(
                        goal_id, real_outcome, self._boundary_ctx()
                    )
                except GoalStoreError:
                    pass
                return

            final = self.service.store.get(goal_id)
            if final.status != "active":
                return
            # loop: next iteration re-runs the full checklist

    async def _review_pending_completion(self, goal_id: str):
        record = self.service.store.get(goal_id)
        if not record.pending_completion or record.status != "active":
            return None
        config = getattr(self.coord, "config", None) or {}
        if not config.get("goals.reviewer_enabled", True):
            return self.service.apply_pending_completion(goal_id)
        try:
            profile = resolve_reviewer_profile(
                config,
                getattr(self.coord, "profile_manager", None),
                getattr(record, "goal_profile_name", None),
            )
            prompt = load_reviewer_prompt(config)
            history = getattr(self.coord, "conversation_history", []) or []
            transcript = json.dumps(history, default=str, ensure_ascii=False)
            evidence = record.pending_completion.get("control", {}).get("evidence", [])
            result = await review_goal(record.objective, transcript, evidence, prompt, profile)
        except Exception as exc:
            from kollabor.goals.reviewer import ReviewResult
            result = ReviewResult("error", [str(exc) or type(exc).__name__], None)
        # A pause, clear, new report or another owner invalidates this review.
        current = self.service.store.get(goal_id)
        if current.record_version != record.record_version or current.status != "active":
            return None
        reasons = "; ".join(result.reasons) or "no reasons provided"
        details = {"verdict": result.verdict, "model": result.model, "reasons": result.reasons}
        if result.verdict == "not_met":
            self.service.reject_pending_completion(goal_id, result.reasons, result.model)
            return None
        if result.verdict == "impossible":
            self.service._t(goal_id, current.record_version, "review_impossible", actor="system",
                            daemon_id=self.service.daemon_id, reason=f"reviewer: impossible: {reasons}",
                            event_evidence_refs=[details], status="blocked",
                            blocked_reason=f"reviewer: impossible: {reasons}", pending_completion=None)
            return None
        kind = "review_met" if result.verdict == "met" else "review_skipped"
        if result.verdict != "met":
            logger.warning("goal reviewer skipped for %s: %s", goal_id, reasons)
        self.service._t(goal_id, current.record_version, kind, actor="system",
                        daemon_id=self.service.daemon_id, reason=f"reviewer: {result.verdict}: {reasons}",
                        event_evidence_refs=[details])
        return self.service.apply_pending_completion(goal_id)

    async def _run_one_turn(self, goal_id: str, attempt) -> tuple[str, Optional[str]]:
        """Inject steering (9.3), run the continuation loop, return outcome."""
        capability_error = goal_execution_unavailable_reason(self.coord)
        if capability_error:
            return "error", capability_error
        record = self.service.store.get(goal_id)

        # Rehydrate into the existing bounded session resolver, only for this
        # attempt. Do not allocate or encode an unbounded artifact.
        refs = [ref for ref in record.attachment_refs if ref.get("kind") == "image"]
        if refs and not self.coord.supports_image_input():
            return "error", "goal attachments require a model that accepts images"
        parts = []
        scope = None
        try:
            for ref in refs:
                image_store = self.coord._image_store
                available = max(0, image_store.max_total_bytes - image_store.total_bytes)
                limit = min(image_store.max_image_bytes, available)
                payload = self.service.load_attachment(ref, max_bytes=limit)
                if payload is None:
                    self.service.pause_artifact_missing(goal_id, str(ref.get("ref")))
                    return "cancelled", f"artifact_missing: {ref.get('ref')}"
                media_type = str(ref.get("media_type") or "")
                encoded = base64.b64encode(payload).decode("ascii")
                part = {"type": "image", "image": f"data:{media_type};base64,{encoded}"}
                parts.extend(normalize_message_content([part], image_store))
            with goal_image_scope(
                parts, self.coord._queue_processor, getattr(self.coord, "api_service", None),
            ) as scope:
                return await self._run_turn_with_context(record, attempt, scope)
        except (GoalError, MessageContentError) as exc:
            return "error", f"goal image unavailable: {exc}"
        finally:
            if scope is not None:
                # This private marker survives in-memory compaction copies but
                # is not a dataclass field or persisted message metadata.
                messages = [scope.carrier, *getattr(self.coord, "conversation_history", [])]
                for message in messages:
                    if getattr(message, "_goal_image_marker", None) == scope.marker:
                        delattr(message, "_goal_image_marker")
            for part in parts:
                self.coord._image_store.remove(part["source"]["media_id"])

    async def _run_turn_with_context(self, record, attempt, image_scope) -> tuple[str, Optional[str]]:
        note = self.service.render_goal_context(record)
        previous_hud = tuple(getattr(self.coord, "_pending_agent_hud", None) or ())
        previous_hud_ids = {id(entry) for entry in previous_hud}
        qp = self.coord._queue_processor
        self._tool_seq = 0
        error: Optional[str] = None
        yielded = False
        cancelled = False
        cursor_before = getattr(self.coord, "_cursor_winner_serial", -1)
        stream_turn_id = None
        turn_context_token = None

        def discard_pending_context() -> None:
            pending = getattr(self.coord, "_pending_agent_hud", None)
            if not isinstance(pending, list):
                return
            for index in range(len(pending) - 1, -1, -1):
                entry = pending[index]
                if (
                    id(entry) not in previous_hud_ids
                    and getattr(entry, "section", None) == "system"
                    and getattr(entry, "label", None) == "goal_context"
                    and getattr(entry, "content", None) == note.strip()
                ):
                    del pending[index]
                    break

        try:
            # Reserve the goal ticket and queue ownership before the first
            # HUD logger await, so a later human admission keeps priority.
            qp.is_processing = True
            qp.turn_completed = True
            goal_serial = self.coord.claim_turn_serial()
            self.coord._continue_serial = goal_serial
            # Fresh chain: the first goal turn parents on the pointer, not the
            # previous chain's tail.
            self.coord._batch_tail_uuid = None

            # §9.3: one internal goal context item per goal turn — never a
            # synthetic user message. inject_system_message queues the entry
            # and the continuation drains it as internal HUD.
            try:
                await self.coord.inject_system_message(note, subtype="goal_context")
            except Exception as exc:
                logger.error("goal steering injection failed: %s", exc)
                discard_pending_context()
                error = f"steering injection failed: {exc}"

            if error is None and not qp.cancel_processing:
                # A user may be admitted while the HUD logger awaits. Do not
                # send a goal request after its ticket has lost ownership.
                interrupted = (
                    getattr(self.coord, "_turn_serial", goal_serial) > goal_serial
                    or getattr(
                        self.coord,
                        "_cursor_winner_serial",
                        cursor_before,
                    )
                    > cursor_before
                    or not qp.processing_queue.empty()
                )
                if interrupted:
                    discard_pending_context()
                    self._yielded_goals.add(record.goal_id)
                    yielded = True
                else:
                    # Profile activation can complete while the HUD logger is
                    # awaiting I/O. Never send an unavailable profile or leave
                    # this goal's unsent context for another turn.
                    capability_error = goal_execution_unavailable_reason(self.coord)
                    if capability_error:
                        discard_pending_context()
                        error = capability_error
                    else:
                        # Open the HUD drain deterministically. A fresh queue
                        # initializes turn_completed=False and would otherwise
                        # send a system-only request.
                        stream_turn_id = f"goal-{attempt.attempt_id}"
                        self.service.store.bind_attempt_turn(
                            attempt.attempt_id, attempt.lease_epoch, stream_turn_id
                        )
                        fields = {
                            "turn_id": stream_turn_id,
                            "conversation_uid": record.conversation_uid,
                            "origin": {
                                "kind": "goal",
                                "goal_id": record.goal_id,
                                "attempt_id": attempt.attempt_id,
                            },
                        }
                        turn_context_token = current_turn.set(fields)
                        publish_semantic(
                            getattr(self.coord, "event_bus", None),
                            "turn_start",
                            **fields,
                        )
                        await self.coord._continue_conversation()
                        chain_turns = 0
                        while not qp.turn_completed and not qp.cancel_processing:
                            if not qp.processing_queue.empty():
                                logger.info(
                                    "goal turn: user message arrived, yielding"
                                )
                                break
                            if chain_turns >= MAX_GOAL_CHAIN_TURNS:
                                logger.error(
                                    "goal turn: spin backstop hit, stopping chain"
                                )
                                qp.turn_completed = True
                                break
                            capability_error = goal_execution_unavailable_reason(
                                self.coord
                            )
                            if capability_error:
                                error = capability_error
                                break
                            chain_turns += 1
                            try:
                                # Each chain turn is a separate admitted turn;
                                # the first has consumed its ticket.
                                self.coord._continue_serial = (
                                    self.coord.claim_turn_serial()
                                )
                                await self.coord._continue_conversation()
                            except Exception as exc:
                                logger.error("goal turn continuation error: %s", exc)
                                error = str(exc)
                                break
        except Exception as exc:
            logger.error("goal turn error: %s", exc)
            error = str(exc)
        finally:
            if stream_turn_id is not None:
                stop_reason = "cancelled" if qp.cancel_processing else (
                    "error" if error or getattr(qp, "last_turn_error", None) else "end_turn"
                )
                # Task cancellation can bypass the ordinary exception handler.
                if asyncio.current_task() and asyncio.current_task().cancelling():
                    stop_reason = "cancelled"
                publish_semantic(getattr(self.coord, "event_bus", None), "turn_complete",
                                 turn_id=stream_turn_id, conversation_uid=record.conversation_uid,
                                 stop_reason=stop_reason, goal_attempt_terminal=True)
            if turn_context_token is not None:
                current_turn.reset(turn_context_token)
            if image_scope is not None:
                try:
                    image_scope.close()
                except Exception as scope_exc:
                    logger.warning("goal image scope cleanup failed: %s", scope_exc)
                    if error is None:
                        error = str(scope_exc)
            qp.is_processing = False
            cancelled = bool(qp.cancel_processing)
            # Drain any human messages queued while we held processing.
            drain = getattr(self.coord, "_process_queue", None)
            if (
                drain is not None
                and not qp.processing_queue.empty()
                and not qp.cancel_processing
            ):
                try:
                    self.coord.create_background_task(
                        lambda: drain(),
                        name="process_queue_drain_after_goal_turn",
                    )
                except Exception as drain_exc:
                    logger.debug("goal turn queue drain failed: %s", drain_exc)
        if cancelled:
            return "cancelled", None
        if yielded:
            return "yielded", None
        # Provider errors surface as a completed turn with a displayed error.
        # The queue processor records them in last_turn_error.
        turn_error = getattr(qp, "last_turn_error", None)
        if turn_error:
            return "error", turn_error
        if error:
            return "error", error
        return "ok", None

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    def _boundary_ctx(self) -> BoundaryContext:
        qp = getattr(self.coord, "_queue_processor", None)
        if qp is None:
            return BoundaryContext(queue_empty=False, pending_work=True)
        queue_empty = qp.processing_queue.empty()
        # a running turn took its message off the queue before it ran, so an
        # empty queue alone is not idle: same settle rule as the queue
        # processor's note_chain_end (#389)
        lock = getattr(qp, "_turn_lock", None)
        busy = bool(qp.is_processing) or (lock is not None and lock.locked())
        return BoundaryContext(
            queue_empty=queue_empty,
            pending_work=busy,
            invalidated=bool(qp.cancel_processing),
        )

    def _on_tool_batch(self, results: List[Any]) -> None:
        """Runtime-recorded evidence provenance (8.5): every tool result of
        a goal-owned turn becomes an evidence row the model may cite."""
        current = self.service.current_goal_attempt()
        if current is None:
            return
        record, attempt = current
        for result in results:
            self._tool_seq += 1
            tool_type = str(getattr(result, "tool_type", "tool"))
            output = str(getattr(result, "output", "") or "")
            ref = f"{tool_type}:{output[:80]}".strip()
            try:
                self.service.note_tool_result(
                    goal_id=record.goal_id,
                    attempt_id=attempt.attempt_id,
                    tool_result_id=str(getattr(result, "tool_id", self._tool_seq)),
                    kind=tool_type,
                    ref=ref,
                    tool_seq=self._tool_seq,
                    turn_id=attempt.attempt_id[:12],
                    is_mutating=tool_type in MUTATING_TOOL_TYPES,
                )
            except GoalStoreError as exc:
                logger.debug("evidence recording skipped: %s", exc)

    def _safe_error_pause(self, goal_id: str, exc: Exception) -> None:
        try:
            record = self.service.store.get(goal_id)
            self.service.store.transition(
                goal_id,
                record.record_version,
                "error",
                actor="system",
                daemon_id=self.service.daemon_id,
                status="paused",
                reason=f"driver error: {exc}",
                last_reason=f"driver error: {exc}",
            )
        except Exception as store_exc:
            logger.warning(
                "could not pause goal %s after driver error: %s", goal_id, store_exc
            )

    def _report_driver_error(self, goal_id: str, exc: Exception) -> None:
        """Show a driver failure in the active session even if persistence fails."""
        renderer = getattr(self.coord, "renderer", None)
        message_coordinator = getattr(renderer, "message_coordinator", None)
        if message_coordinator is None:
            logger.warning("goal driver error could not be displayed for %s", goal_id)
            return
        try:
            message_coordinator.display_message_sequence(
                [
                    (
                        "error",
                        f"Goal {goal_id[:8]} stopped after a driver error: {exc}",
                        {},
                    )
                ]
            )
        except Exception as display_exc:
            logger.warning(
                "goal driver error could not be displayed for %s: %s",
                goal_id,
                display_exc,
            )
