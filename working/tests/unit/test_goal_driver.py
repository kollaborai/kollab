"""GoalTurnDriver wiring tests: steering injection, evidence provenance
from real tool batches, completion after batch settles, pause intents at
the boundary, and user-input priority — the round-3 gates at the seam
level (spec sections 8.3, 8.5, 9.3).
"""

import asyncio
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any

from kollabor.goals.driver import GoalTurnDriver
from kollabor.goals.service import (
    BoundaryContext,
    GoalControl,
    GoalService,
    TurnOutcome,
)
from kollabor.llm.llm_coordinator import LLMService
from kollabor.state.goal_store import GoalStore
from kollabor_ai.message_content import EphemeralImageStore


class FakeQueueProcessor:
    def __init__(self):
        self.processing_queue = asyncio.Queue()
        self.is_processing = False
        # mirrors the real queue: turn_completed inits False and only a
        # completed turn flips it True (queue_processor.py:239). The goal
        # driver must open the HUD drain itself on a fresh conversation.
        self.turn_completed = False
        self.cancel_processing = False
        self.last_turn_error = None
        self.on_tool_batch = None


class FakeCoordinator:
    """Just enough coordinator surface for the driver."""

    def __init__(self, turn_script=None, pipe_mode=False, chain=False):
        self.profile_manager = SimpleNamespace(
            get_active_profile=lambda: SimpleNamespace(get_provider=lambda: "openai")
        )
        self.response_parser = SimpleNamespace(register_plugin_tag=lambda *a, **k: None)
        self.tool_executor = SimpleNamespace(
            register_plugin_handler=lambda *a, **k: None
        )
        self.renderer = SimpleNamespace(pipe_mode=pipe_mode, message_coordinator=None)
        self._queue_processor = FakeQueueProcessor()
        self._image_store = EphemeralImageStore()
        self.supports_image_input = lambda: True
        self.on_tool_batch_hook: Any = None
        # HUD queue: inject_system_message queues; _continue_conversation
        # drains it into the turn (mirrors llm_coordinator's real contract)
        self.pending_hud: list[tuple[str, str]] = []
        self.hud_carriers: list[dict] = []
        self.continues = 0
        # each entry: list of fake tool results produced by that turn
        self.turn_script = turn_script or []
        # admission-serial surface the driver must claim per goal turn (#676)
        self._turn_serial = 0
        self._continue_serial: int | None = None
        # chain=True keeps the turn open while scripted turns remain, so a
        # test can drive the driver's chain loop (site two)
        self.chain = chain

    async def inject_system_message(self, content: str, subtype: str = "") -> None:
        self.pending_hud.append((subtype, content))

    def _add_conversation_message(self, role, content, parent_uuid=None, metadata=None):
        # real coordinator contract: drained HUD rides with agent_hud
        # metadata, never as plain user input from the driver
        self.hud_carriers.append(
            {"role": role, "content": content, "metadata": dict(metadata or {})}
        )
        return "fake-uuid"

    async def _continue_conversation(self) -> None:
        self.continues += 1
        if self.pending_hud and self._queue_processor.turn_completed:
            subtype, content = self.pending_hud.pop(0)
            self._add_conversation_message(
                "user", content, metadata={"agent_hud": True, "subtype": subtype}
            )
        if self.turn_script:
            batch = self.turn_script.pop(0)
            if self.on_tool_batch_hook and batch:
                self.on_tool_batch_hook(batch)
        self._queue_processor.turn_completed = not (
            self.chain and self.turn_script
        )

    def claim_turn_serial(self) -> int:
        self._turn_serial += 1
        return self._turn_serial

    def create_background_task(self, coro, name=None):
        task = asyncio.get_running_loop().create_task(coro)
        return task


class FakeResult:
    def __init__(self, tool_type, output, tool_id="t"):
        self.tool_type = tool_type
        self.output = output
        self.tool_id = tool_id
        self.success = True


class DriverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.store = GoalStore(Path(self.tmp.name) / "goals.db")
        self.service = GoalService(self.store, daemon_id="daemon-A")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _make_driver(
        self, turn_script=None, chain=False
    ) -> tuple[GoalTurnDriver, FakeCoordinator]:
        coord = FakeCoordinator(turn_script, chain=chain)
        driver = GoalTurnDriver(self.service, coord)
        coord.on_tool_batch_hook = driver._on_tool_batch
        return driver, coord

    def _create(self, **kw: Any) -> str:
        # Goals have no default turn cap (#2234); these driver tests rely on a
        # cap to end the driver loop, so they keep the old 40-turn bound.
        kw.setdefault("auto_turn_limit", 40)
        record = self.service.create_goal(
            "conv-1", "make the tests pass", "/repo", **kw
        )
        goal_id: str = record.goal_id
        return goal_id

    def test_store_error_is_reported_and_driver_stops(self):
        goal_id = self._create()
        driver, coord = self._make_driver()
        displayed = []
        coord.renderer.message_coordinator = SimpleNamespace(
            display_message_sequence=lambda sequence: displayed.extend(sequence)
        )
        original_transition = self.store.transition

        def fail_transition(*args, **kwargs):
            raise sqlite3.OperationalError("database or disk is full")

        self.store.transition = fail_transition
        try:
            asyncio.run(driver.start(goal_id))
        finally:
            self.store.transition = original_transition

        self.assertNotIn(goal_id, driver._running_goals)
        self.assertEqual(len(displayed), 1)
        self.assertIn("database or disk is full", displayed[0][1])
        self.assertIn("stopped", displayed[0][1].lower())

    def test_resume_schedules_an_active_goal_without_persisted_pause(self):
        from kollabor.commands.system_commands.handlers.goal import GoalCommandHandler

        goal_id = self._create()
        scheduled = []
        handler = GoalCommandHandler(None, None)
        handler._service = self.service
        handler._conversation_uid = lambda: "conv-1"
        handler._execution_unavailable_reason = lambda: None
        handler._schedule_goal_turn = lambda record: scheduled.append(record.goal_id)

        result = handler._do_resume("")

        self.assertTrue(result.success)
        self.assertEqual(scheduled, [goal_id])

    def test_goal_turns_claim_a_fresh_serial_per_turn(self):
        """Each goal turn is an admitted turn and claims a fresh admission
        serial before continuing (#676) -- the hub-wake contract. Reusing the
        queue's stale ``_continue_serial`` made goal rows publish on an
        already-consumed ticket, so the cursor ignored them and the next
        wake re-parented before the goal's rows."""
        goal_id = self._create(auto_turn_limit=2)
        script = [
            [{"tool_type": "terminal", "output": "one", "tool_id": "t1",
              "success": True}],
            [{"tool_type": "terminal", "output": "two", "tool_id": "t2",
              "success": True}],
        ]
        driver, coord = self._make_driver(turn_script=script, chain=True)
        asyncio.run(driver.start(goal_id))

        # Deterministic script: turn 1 chains two scripted rounds, turn 2
        # (auto_turn_limit=2) runs once -> exactly 3 goal-turn continuations.
        self.assertEqual(coord.continues, 3)
        # One fresh claim per goal turn, ticket always the newest claim --
        # never the queue's stale batch ticket. Exact counts, no looser bound.
        self.assertEqual(coord._turn_serial, 3)
        self.assertEqual(coord._continue_serial, 3)

    def test_steering_is_internal_context_not_user_message(self):
        goal_id = self._create(auto_turn_limit=1)
        driver, coord = self._make_driver()
        asyncio.run(driver.start(goal_id))

        # §9.3: the driver queues one internal goal context item through
        # the HUD pipeline; it never fabricates a user message itself
        self.assertTrue(coord.pending_hud or coord.hud_carriers)
        carrier_subtypes = [c["metadata"].get("subtype") for c in coord.hud_carriers]
        self.assertIn("goal_context", carrier_subtypes)
        for carrier in coord.hud_carriers:
            self.assertTrue(carrier["metadata"].get("agent_hud"))
            self.assertNotIn("goal_id", carrier["metadata"])
        carrier = coord.hud_carriers[0]
        self.assertIn("[goal context]", carrier["content"])
        self.assertIn("turn 1/1", carrier["content"])  # live counter
        self.assertIn("<goal_report", carrier["content"])  # report template
        # one turn dispatched, then the auto limit stopped the goal
        rec = self.store.get(goal_id)
        self.assertEqual(rec.turn_count, 1)
        self.assertEqual(rec.status, "budget_limited")
        self.assertIn("auto_turn_limit", rec.blocked_reason or "")

    def test_pipe_mode_never_schedules(self):
        goal_id = self._create(auto_turn_limit=1)
        coord = FakeCoordinator(pipe_mode=True)
        driver = GoalTurnDriver(self.service, coord)
        coord.on_tool_batch_hook = driver._on_tool_batch

        async def run():
            # schedule() must drop the kick entirely in pipe mode: a goal
            # loop there would race process teardown (one query + exit)
            driver.schedule(goal_id)
            await asyncio.sleep(0.05)

        asyncio.run(run())
        self.assertEqual(coord.continues, 0)

    def test_provider_error_turn_pauses_not_loops(self):
        """§8.6: provider errors surface as completed turns with a recorded
        error — the driver must pause, never burn turns on a dead endpoint
        (regression: a 400 loop once ate all 40 turns)."""
        goal_id = self._create(auto_turn_limit=40)
        driver, coord = self._make_driver()
        original = coord._continue_conversation
        turns = []

        async def failing_turn():
            turns.append(1)
            await original()
            coord._queue_processor.last_turn_error = "[1211] Unknown Model (HTTP 400)"

        coord._continue_conversation = failing_turn
        asyncio.run(driver.start(goal_id))
        self.assertEqual(len(turns), 1)  # one attempt, no retry loop
        rec = self.store.get(goal_id)
        self.assertEqual(rec.status, "paused")
        self.assertIn("Unknown Model", rec.last_reason or "")

    def test_cancelled_turn_pauses(self):
        goal_id = self._create(auto_turn_limit=3)
        driver, coord = self._make_driver()

        async def cancel_mid_turn():
            coord._queue_processor.cancel_processing = True
            await asyncio.sleep(0)

        original = coord._continue_conversation

        async def turn_then_cancel():
            await original()
            coord._queue_processor.cancel_processing = True

        coord._continue_conversation = turn_then_cancel
        asyncio.run(driver.start(goal_id))
        self.assertEqual(self.store.get(goal_id).status, "paused")

    def test_completion_via_reported_evidence(self):
        goal_id = self._create()
        driver, coord = self._make_driver(
            turn_script=[[FakeResult("shell", "pytest: 12 passed")]]
        )

        # make turn 1 complete the goal: after tools recorded, the model's
        # goal_report arrives through the tool handler path
        original_continue = coord._continue_conversation

        async def turn_with_report():
            await original_continue()
            current = self.service.current_goal_attempt()
            if current is not None:
                record, attempt = current
                control = GoalControl(
                    goal_id=goal_id,
                    expected_record_version=record.record_version,
                    kind="complete",
                    reason="tests green",
                    evidence=[
                        {"ref": "shell:pytest: 12 passed", "claim": "suite green"}
                    ],
                )
                self.service.handle_goal_report(control, attempt)

        coord._continue_conversation = turn_with_report
        asyncio.run(driver.start(goal_id))

        rec = self.store.get(goal_id)
        self.assertEqual(rec.status, "complete")
        self.assertTrue(rec.completion_declared)  # no checker registered

    def test_invented_evidence_rejected_at_wiring_level(self):
        goal_id = self._create(auto_turn_limit=1)
        driver, coord = self._make_driver(
            turn_script=[[FakeResult("read", "file contents")]]
        )
        original_continue = coord._continue_conversation
        seen = {}

        async def turn_with_report():
            await original_continue()
            current = self.service.current_goal_attempt()
            if current is not None and "result" not in seen:
                seen["result"] = True
                record, attempt = current
                control = GoalControl(
                    goal_id=goal_id,
                    expected_record_version=record.record_version,
                    kind="complete",
                    reason="done",
                    evidence=[{"ref": "shell:i never ran this", "claim": "x"}],
                )
                out = self.service.handle_goal_report(control, attempt)
                seen["out"] = out

        coord._continue_conversation = turn_with_report
        asyncio.run(driver.start(goal_id))
        self.assertFalse(seen["out"]["accepted"])
        self.assertIn("not produced by a goal tool", seen["out"]["detail"])
        self.assertNotEqual(self.store.get(goal_id).status, "complete")

    def test_user_input_wins_no_continuation(self):
        goal_id = self._create()
        driver, coord = self._make_driver(turn_script=[[FakeResult("read", "hello")]])
        original_continue = coord._continue_conversation

        async def turn_then_user():
            await original_continue()
            # user message lands right after turn 1 settles
            await coord._queue_processor.processing_queue.put("user msg")

        coord._continue_conversation = turn_then_user
        asyncio.run(driver.start(goal_id))
        rec = self.store.get(goal_id)
        self.assertEqual(rec.status, "active")  # not stopped, just yielded
        self.assertEqual(rec.turn_count, 1)  # exactly one turn dispatched

    def test_pause_intent_applied_at_boundary(self):
        goal_id = self._create()
        driver, coord = self._make_driver(turn_script=[[FakeResult("read", "x")]])
        original_continue = coord._continue_conversation

        async def turn_then_pause():
            await original_continue()
            self.service.pause(goal_id)  # user hits /goal pause mid-flow

        coord._continue_conversation = turn_then_pause
        asyncio.run(driver.start(goal_id))
        self.assertEqual(self.store.get(goal_id).status, "paused")
        self.assertEqual(self.store.get(goal_id).turn_count, 1)

    def test_yielded_goal_wakes_after_interrupting_turn_settles(self):
        """Settle-driven wake (10.3): user input mid-goal yields the loop;
        when the queue drains, qp.on_turn_settled -> wake_yielded re-kicks
        the goal and it completes a second turn."""
        goal_id = self._create(auto_turn_limit=2)
        driver, coord = self._make_driver(
            turn_script=[[FakeResult("read", "part-1")], [FakeResult("read", "part-2")]]
        )
        original_continue = coord._continue_conversation

        async def turn_then_user():
            await original_continue()
            # user message lands right after turn 1 settles
            await coord._queue_processor.processing_queue.put("user msg")

        coord._continue_conversation = turn_then_user
        asyncio.run(driver.start(goal_id))
        rec = self.store.get(goal_id)
        self.assertEqual(rec.turn_count, 1)  # yielded, not stopped
        self.assertEqual(rec.status, "active")
        self.assertIn(goal_id, driver._yielded_goals)

        # the interrupting user turn settles -> hook fires -> wake re-kicks
        coord._continue_conversation = original_continue

        async def run_wake():
            # the interrupting user turn was processed (queue drained)
            # before qp fires on_turn_settled
            await coord._queue_processor.processing_queue.get()
            driver.wake_yielded()  # qp's on_turn_settled fires here
            await asyncio.sleep(0.05)  # let the background wake task run

        asyncio.run(run_wake())
        rec = self.store.get(goal_id)
        self.assertEqual(rec.turn_count, 2)  # second turn ran
        self.assertEqual(rec.status, "budget_limited")  # auto limit reached

    def test_human_input_during_goal_hud_logging_keeps_the_human_cursor(self):
        goal_id = self._create()
        template = FakeCoordinator()
        coord = object.__new__(LLMService)
        coord.profile_manager = template.profile_manager
        coord.response_parser = template.response_parser
        coord.tool_executor = template.tool_executor
        coord.renderer = template.renderer
        coord._image_store = template._image_store
        coord.supports_image_input = template.supports_image_input
        coord.event_bus = SimpleNamespace(get_service=lambda _name: None)
        coord._queue_processor = FakeQueueProcessor()
        qp = coord._queue_processor
        coord._pending_agent_hud = []
        coord.current_parent_uuid = "parent-before-human"
        coord._turn_serial = 0
        coord._cursor_winner_serial = -1
        coord._continue_serial = None

        hud_log_started = asyncio.Event()
        release_hud_log = asyncio.Event()
        goal_serial_at_hud_log: list[int] = []
        continued_serials: list[int | None] = []
        enqueued_items: list[Any] = []

        async def log_system_message(_content, **_kwargs):
            goal_serial_at_hud_log.append(coord._turn_serial)
            hud_log_started.set()
            await release_hud_log.wait()
            return "goal-hud-row"

        async def log_user_message(_content, *, parent_uuid=None, message_metadata=None):
            return "human-row"

        async def enqueue(item):
            enqueued_items.append(item)
            await qp.processing_queue.put(item)
            return True

        async def continue_conversation(*, current_parent_uuid):
            continued_serials.append(coord._continue_serial)
            return "goal-output"

        qp.enqueue = enqueue
        qp.continue_conversation = continue_conversation
        qp.session_stats = {}
        coord.conversation_logger = SimpleNamespace(
            log_system_message=log_system_message,
            log_user_message=log_user_message,
        )
        coord.message_display_service = SimpleNamespace(
            display_user_message=lambda *_args, **_kwargs: None,
            display_error_message=lambda *_args, **_kwargs: None,
            display_system_message=lambda *_args, **_kwargs: None,
        )
        # Keep the real LLMService continuation path; only the persistence
        # boundary is stubbed so it can return a deterministic row id.
        coord._add_conversation_message = lambda *_args, **_kwargs: "goal-hud-row"
        # The test owns queue draining; record background kicks without racing
        # an independent fake drain against the gated logger.
        coord.create_background_task = lambda *_args, **_kwargs: None
        from kollabor_tui.display_tap import DisplayTap
        tap = DisplayTap()
        emitted = []
        tap.add_listener(emitted.append)
        coord.event_bus = SimpleNamespace(get_service=lambda name: tap if name == "display_tap" else None)
        driver = GoalTurnDriver(self.service, coord)

        async def scenario():
            goal_task = asyncio.create_task(driver.start(goal_id))
            try:
                await asyncio.wait_for(hud_log_started.wait(), timeout=1)
                result = await coord.process_user_input(
                    "please handle this first", pre_displayed=True
                )
                self.assertEqual(result["status"], "queued")
                self.assertEqual(coord.current_parent_uuid, "human-row")
                release_hud_log.set()
                await asyncio.wait_for(goal_task, timeout=1)
            finally:
                release_hud_log.set()
                if not goal_task.done():
                    await goal_task

        asyncio.run(scenario())

        self.assertEqual(coord.current_parent_uuid, "human-row")
        self.assertEqual(goal_serial_at_hud_log, [1])
        self.assertEqual([item.admission_serial for item in enqueued_items], [2])
        self.assertEqual(continued_serials, [])
        self.assertEqual(len(coord._pending_agent_hud), 0)
        self.assertEqual(qp.processing_queue.qsize(), 1)
        self.assertEqual(self.store.get(goal_id).status, "active")
        self.assertIn(goal_id, driver._yielded_goals)
        self.assertIsNone(self.store.attempts(goal_id)[0].turn_id)
        self.assertFalse(
            [
                event
                for event in emitted
                if event["type"] == "turn_start"
                and event.get("origin", {}).get("kind") == "goal"
            ]
        )

    def test_settle_while_goal_is_running_is_replayed_after_it_exits(self):
        goal_id = self._create()
        driver, coord = self._make_driver()
        scheduled = []
        coord.create_background_task = lambda coro, name=None: scheduled.append(
            (coro, name)
        )

        async def drive(_goal_id):
            driver._yielded_goals.add(goal_id)
            # Models the queue's on_turn_settled callback while start() still
            # owns the running-goal guard.
            driver.wake_yielded()

        driver._drive = drive
        asyncio.run(driver.start(goal_id))
        try:
            self.assertEqual(
                [name for _coro, name in scheduled],
                [f"goal_driver_{goal_id[:8]}"],
            )
        finally:
            for coro, _name in scheduled:
                coro.close()


    def test_usage_flows_from_session_stats_to_tokens_used(self):
        """Bug: finish_turn got no usage, tokens_used stayed NULL, the
        budget gate could never fire. Driver must snapshot qp.session_stats
        deltas and hand them to finish_turn."""
        goal_id = self._create(token_budget=40.0, auto_turn_limit=5)
        driver, coord = self._make_driver(turn_script=[[FakeResult("read", "x")]])
        qp = coord._queue_processor
        qp.session_stats = {"total_input_tokens": 0, "total_output_tokens": 0}
        # fake turn that spends tokens
        original_continue = coord._continue_conversation

        async def spending_turn():
            await original_continue()
            qp.session_stats["total_input_tokens"] += 40

        coord._continue_conversation = spending_turn
        asyncio.run(driver.start(goal_id))
        rec = self.store.get(goal_id)
        self.assertEqual(rec.tokens_used, 40.0)  # real spend recorded
        self.assertEqual(rec.status, "budget_limited")
        self.assertIn("token budget reached", rec.last_reason or "")

    def test_attachment_promotion_and_missing_pause(self):
        # promote → create with ref → artifact present: turn runs;
        # then delete artifact, resume → turn pauses hard
        ref = self.service.promote_image_attachment("data:image/png;base64,aGVsbG8=")
        rec = self.service.create_goal(
            "conv-2",
            "diagram goal",
            "/repo",
            attachment_refs=[ref],
            auto_turn_limit=1,
        )
        driver, coord = self._make_driver()
        asyncio.run(driver.start(rec.goal_id))
        self.assertEqual(self.store.get(rec.goal_id).status, "budget_limited")

        art = self.store.db_path.parent / "artifacts" / ref["ref"]
        art.unlink()
        self.service.resume(rec.goal_id, auto_turn_limit=5)
        coord2 = FakeCoordinator()
        driver2 = GoalTurnDriver(self.service, coord2)
        coord2.on_tool_batch_hook = driver2._on_tool_batch
        asyncio.run(driver2.start(rec.goal_id))
        final = self.store.get(rec.goal_id)
        self.assertEqual(final.status, "paused")
        self.assertIn("artifact_missing", final.blocked_reason or "")

    def _bus(self, coord, uid="conv-1"):
        state = SimpleNamespace(get_conversation_uid=lambda: uid)
        coord.event_bus = SimpleNamespace(
            get_service=lambda name: state if name == "state_service" else None
        )

    def test_watchdog_schedules_a_stalled_active_goal(self):
        goal_id = self._create()
        driver, coord = self._make_driver()
        self._bus(coord)
        started: list[str] = []
        driver.schedule = started.append
        self.assertEqual(driver.check_stalled(), goal_id)
        self.assertEqual(started, [goal_id])

    def test_watchdog_skips_a_goal_its_loop_is_driving(self):
        goal_id = self._create()
        driver, coord = self._make_driver()
        self._bus(coord)
        driver._running_goals.add(goal_id)
        started: list[str] = []
        driver.schedule = started.append
        self.assertIsNone(driver.check_stalled())
        self.assertEqual(started, [])

    def test_watchdog_skips_a_paused_goal(self):
        goal_id = self._create()
        self.service.pause(goal_id)
        driver, coord = self._make_driver()
        self._bus(coord)
        started: list[str] = []
        driver.schedule = started.append
        self.assertIsNone(driver.check_stalled())
        self.assertEqual(started, [])

    def test_watchdog_never_continues_past_an_unsettled_attempt(self):
        # a daemon that died mid-turn leaves its attempt dispatched
        goal_id = self._create()
        start = TurnOutcome(
            turn_id="goal-start", origin="goal", status="ok", goal_id=goal_id
        )
        self.assertIsNotNone(
            self.service.maybe_continue(goal_id, start, BoundaryContext())
        )
        driver, coord = self._make_driver()
        self._bus(coord)
        started: list[str] = []
        driver.schedule = started.append
        self.assertIsNone(driver.check_stalled())
        self.assertEqual(started, [])

    def _dispatch_from(self, goal_id: str, daemon_id: str) -> None:
        # another process dispatches a goal turn and never settles it
        other = GoalService(self.store, daemon_id=daemon_id)
        start = TurnOutcome(
            turn_id="goal-start", origin="goal", status="ok", goal_id=goal_id
        )
        self.assertIsNotNone(other.maybe_continue(goal_id, start, BoundaryContext()))

    def test_watchdog_pauses_a_goal_whose_dispatcher_is_gone(self):
        goal_id = self._create()
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        self._dispatch_from(goal_id, f"testhost:{gone.pid}")
        driver, coord = self._make_driver()
        self._bus(coord)
        started: list[str] = []
        driver.schedule = started.append
        self.assertIsNone(driver.check_stalled())
        self.assertEqual(started, [])
        record = self.store.get(goal_id)
        self.assertEqual(record.status, "paused")
        self.assertIn("cut off", record.last_reason or "")
        self.assertFalse(self.service._goal_turn_in_flight(goal_id))
        # the user checks that work and resumes: the watchdog drives it again
        self.service.resume(goal_id)
        self.assertEqual(driver.check_stalled(), goal_id)
        self.assertEqual(started, [goal_id])

    def test_watchdog_leaves_a_live_dispatcher_alone(self):
        goal_id = self._create()
        self._dispatch_from(goal_id, f"testhost:{os.getppid()}")
        driver, coord = self._make_driver()
        self._bus(coord)
        started: list[str] = []
        driver.schedule = started.append
        self.assertIsNone(driver.check_stalled())
        self.assertEqual(started, [])
        self.assertEqual(self.store.get(goal_id).status, "active")
        self.assertTrue(self.service._goal_turn_in_flight(goal_id))

    def test_watchdog_finds_a_live_dispatcher_behind_many_events(self):
        # a long turn writes many events after its turn_started
        goal_id = self._create()
        self._dispatch_from(goal_id, f"testhost:{os.getppid()}")
        for _ in range(250):
            version = self.store.get(goal_id).record_version
            self.store.transition(goal_id, version, "progress")
        driver, coord = self._make_driver()
        self._bus(coord)
        driver.schedule = lambda _goal_id: None
        self.assertIsNone(driver.check_stalled())
        self.assertEqual(self.store.get(goal_id).status, "active")
        self.assertTrue(self.service._goal_turn_in_flight(goal_id))

    def test_a_turn_that_raises_settles_its_attempt(self):
        goal_id = self._create()
        driver, _coord = self._make_driver(turn_script=[[FakeResult("read", "x")]])

        def boom(record: Any) -> str:
            raise RuntimeError("render failed")

        self.service.render_goal_context = boom
        asyncio.run(driver.start(goal_id))
        self.assertEqual(self.store.get(goal_id).status, "paused")
        self.assertFalse(self.service._goal_turn_in_flight(goal_id))

    def test_watchdog_leaves_other_conversations_alone(self):
        self._create()
        driver, coord = self._make_driver()
        self._bus(coord, uid="conv-2")
        started: list[str] = []
        driver.schedule = started.append
        self.assertIsNone(driver.check_stalled())
        self.assertEqual(started, [])

    def test_watchdog_without_a_state_service_does_nothing(self):
        self._create()
        driver, _coord = self._make_driver()
        started: list[str] = []
        driver.schedule = started.append
        self.assertIsNone(driver.check_stalled())
        self.assertEqual(started, [])

    def test_watchdog_pickup_runs_a_goal_turn(self):
        goal_id = self._create()
        driver, coord = self._make_driver(turn_script=[[FakeResult("read", "x")]])
        self._bus(coord)

        async def tick() -> None:
            self.assertEqual(driver.check_stalled(), goal_id)
            for _ in range(100):
                await asyncio.sleep(0.01)
                if self.store.get(goal_id).turn_count >= 1:
                    return

        asyncio.run(tick())
        self.assertGreaterEqual(self.store.get(goal_id).turn_count, 1)

    def test_boundary_counts_a_running_turn_as_pending_work(self):
        driver, coord = self._make_driver()
        qp = coord._queue_processor
        self.assertFalse(driver._boundary_ctx().pending_work)
        qp.is_processing = True
        self.assertTrue(driver._boundary_ctx().pending_work)
        qp.is_processing = False

        async def locked() -> None:
            qp._turn_lock = asyncio.Lock()
            async with qp._turn_lock:
                self.assertTrue(driver._boundary_ctx().pending_work)

        asyncio.run(locked())

    def test_watchdog_never_starts_a_goal_turn_over_a_running_turn(self):
        # a user turn takes its message off the queue before it runs, so the
        # queue is empty while it is in flight
        goal_id = self._create()
        driver, coord = self._make_driver(turn_script=[[FakeResult("read", "x")]])
        self._bus(coord)
        qp = coord._queue_processor
        qp.is_processing = True

        async def scenario() -> None:
            self.assertEqual(driver.check_stalled(), goal_id)
            await asyncio.sleep(0.05)
            self.assertEqual(self.store.get(goal_id).turn_count, 0)
            self.assertIn(goal_id, driver._yielded_goals)
            qp.is_processing = False  # the user's turn settles
            driver.wake_yielded()
            for _ in range(100):
                await asyncio.sleep(0.01)
                if self.store.get(goal_id).turn_count >= 1:
                    return

        asyncio.run(scenario())
        self.assertGreaterEqual(self.store.get(goal_id).turn_count, 1)

    def test_watch_keeps_running_after_a_failed_check(self):
        driver, _coord = self._make_driver()
        calls: list[int] = []

        def boom() -> None:
            calls.append(1)
            raise RuntimeError("db locked")

        driver.check_stalled = boom

        async def run_briefly() -> None:
            task = asyncio.get_running_loop().create_task(driver.watch(interval=0.01))
            await asyncio.sleep(0.08)
            task.cancel()

        asyncio.run(run_briefly())
        self.assertGreaterEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()


def test_admitted_goal_publishes_persisted_attempt_origin():
    from types import SimpleNamespace

    from kollabor_tui.display_tap import DisplayTap

    with TemporaryDirectory() as tmp:
        store = GoalStore(Path(tmp) / "goals.db")
        try:
            service = GoalService(store, daemon_id="test")
            record = service.create_goal("conv-1", "objective", "/repo")
            outcome = TurnOutcome(
                turn_id="start",
                origin="goal",
                status="ok",
                goal_id=record.goal_id,
            )
            boundary = BoundaryContext(queue_empty=True, pending_work=False)
            attempt = service.maybe_continue(record.goal_id, outcome, boundary)
            coord = FakeCoordinator()
            tap = DisplayTap()
            events = []
            tap.add_listener(events.append)
            coord.event_bus = SimpleNamespace(get_service=lambda name: tap if name == "display_tap" else None)
            driver = GoalTurnDriver(service, coord)
            async def run():
                original = coord._continue_conversation
                async def check():
                    starts = [e for e in events if e["type"] == "turn_start"]
                    assert len(starts) == 1
                    assert store.get_attempt(attempt.attempt_id).turn_id == starts[0]["turn_id"]
                    await original()
                coord._continue_conversation = check
                return await driver._run_one_turn(record.goal_id, attempt)
            assert asyncio.run(run()) == ("ok", None)
            starts = [e for e in events if e["type"] == "turn_start"]
            ends = [e for e in events if e["type"] == "turn_complete"]
            assert starts[0]["origin"] == {"kind": "goal", "goal_id": record.goal_id, "attempt_id": attempt.attempt_id}
            assert ends[0]["turn_id"] == starts[0]["turn_id"]
        finally:
            store.close()


def test_task_cancellation_closes_and_settles_admitted_goal_turn():
    from kollabor_tui.display_tap import DisplayTap
    with TemporaryDirectory() as tmp:
        store = GoalStore(Path(tmp) / "goals.db")
        try:
            service = GoalService(store, daemon_id="test")
            record = service.create_goal("conv-1", "objective", "/repo")
            coord = FakeCoordinator()
            tap = DisplayTap()
            events = []
            tap.add_listener(events.append)
            coord.event_bus = SimpleNamespace(get_service=lambda name: tap if name == "display_tap" else None)
            driver = GoalTurnDriver(service, coord)
            async def run():
                started = asyncio.Event()
                async def block():
                    started.set()
                    await asyncio.Event().wait()
                coord._continue_conversation = block
                task = asyncio.create_task(driver.start(record.goal_id))
                await started.wait()
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            asyncio.run(run())
            attempt = store.attempts(record.goal_id)[0]
            assert attempt.state == "settled"
            assert attempt.turn_id == next(e["turn_id"] for e in events if e["type"] == "turn_start")
            assert [e["stop_reason"] for e in events if e["type"] == "turn_complete"] == ["cancelled"]
        finally:
            store.close()
