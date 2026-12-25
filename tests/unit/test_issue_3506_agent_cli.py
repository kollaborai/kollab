"""An agent CLI (ACP) in voice mode: its silence, and the reminders to speak (#3506)."""

from __future__ import annotations

import asyncio
import json
import time

import pytest
import pytest_asyncio

from kollabor.llm.acp_bridge import ACPAdmission, ACPResult
from kollabor.llm.voice_mode import ANSWER_REMINDER, REMINDER, VoiceMode
from kollabor_ai.response_channels import turn_display_texts
from kollabor_tui.display_tap import DisplayTap
from tests.unit import test_acp_orchestrator as acp_rig
from tests.unit import test_issue_1653_acp_default_steering as web_rig


class Harness(acp_rig.FakeRunner):
    """Every turn plays the next script: text chunks, ("tool", its name), or a call."""

    busy = False
    supports_steering = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.scripts: list[list] = []
        self.got: list[str] = []
        self.steered: list[str] = []

    async def steer(self, text, *, origin, thread_id=None, **_kwargs):
        assert origin["operator"] is True
        self.steered.append(text)
        return True

    def admit(self, text, *, request_id, source, thread_id=None, origin=None, **_kwargs):
        self.got.append(text)
        turn, future = len(self.got), asyncio.get_running_loop().create_future()
        self.playing = asyncio.create_task(self._play(turn, request_id, source, future))
        return ACPAdmission(
            request_id, source, thread_id, 1, turn, text, future, origin or {},
            history_key=f"turn-{turn}",
        )

    async def _play(self, turn, request_id, source, future):
        ids = {"request_id": request_id, "turn_id": turn, "generation": 1, "source": source}
        updates = []

        def send(**update):
            if update["kind"] not in {"turn_start", "turn_finished"}:
                updates.append({**update, **ids})
            return self.update_callback({**update, **ids})

        saved = send(kind="turn_start", acp_turn_key=f"turn-{turn}")
        if saved is not None:
            await saved
        for number, step in enumerate(self.scripts.pop(0)):
            if callable(step):
                step()
            elif isinstance(step, tuple):
                card = {"toolCallId": f"call-{turn}-{number}", "title": step[1]}
                send(kind="tool_call", payload={**card, "status": "pending"})
                send(kind="tool_call_update", payload={**card, "status": "completed"})
            else:
                send(kind="text", text=step)
        send(kind="turn_finished")
        answer = "".join(u.get("text", "") for u in updates)
        future.set_result(ACPResult(
            1, "s1", answer, "end_turn", tuple(updates), {"type": "turn_end"}, turn,
            request_id, source, history_key=f"turn-{turn}",
        ))


@pytest_asyncio.fixture
async def chat(tmp_path, monkeypatch):
    orchestrator, llm = await acp_rig._started_orchestrator(tmp_path, monkeypatch, Harness)
    orchestrator.event_bus.services["display_tap"] = DisplayTap()
    said: list[str] = []
    llm.voice_mode, llm.said = VoiceMode(said.append), said
    yield orchestrator, orchestrator._runner, llm
    await orchestrator.close()


async def turn(orchestrator, harness, *script, text="is it green", then=()):
    """One turn from the user; `then` is the script of a hidden turn that may follow it."""
    harness.scripts = [list(script), list(then)]
    await orchestrator.submit(text)
    while tasks := orchestrator._delivery_tasks | orchestrator._completion_tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.sleep(0)


def on_screen(orchestrator) -> str:
    """The reply text the web chat got live."""
    tap = orchestrator.event_bus.services["display_tap"]
    return "|".join(e["text"] for e in tap.get_snapshot() if e["type"] == "token")


def replies(messages) -> list[tuple[str, str | None]]:
    """(what the model's history keeps, what a screen shows) of each stored reply."""
    shown = turn_display_texts(messages)
    return [(m["content"], text) for m, text in zip(messages, shown) if m["role"] == "assistant"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("script", "live", "shown"),
    [
        (["."], "", ""),
        (["\n", ".\n"], "", ""),
        (["Let me look.", ("tool", "Read file"), "."], "Let me look.", "Let me look."),
        ([("tool", "mcp__kollab-hub__speak"), "."], "", ""),
        ([".", "env has it", "."], ".env has it|.", ".env has it."),
    ],
)
async def test_a_reply_of_only_a_period_never_reaches_a_screen(chat, script, live, shown):
    orchestrator, harness, llm = chat
    llm.voice_mode.turn_on()
    await turn(orchestrator, harness, *script)

    text = "".join(step for step in script if isinstance(step, str))
    assert on_screen(orchestrator) == live
    assert replies(llm.conversation_manager.messages) == [(text, shown)]
    # and after a restart, from the file
    session = llm.conversation_logger.session_id
    llm.conversation_manager.load_session(session)
    assert replies(llm.conversation_manager.messages) == [(text, shown)]


@pytest.mark.asyncio
async def test_without_a_listener_a_period_is_an_answer_like_any_other(chat):
    orchestrator, harness, llm = chat
    await turn(orchestrator, harness, ".", text="answer with a period")

    assert on_screen(orchestrator) == "."
    assert replies(llm.conversation_manager.messages) == [(".", None)]


def spoke(llm, text="It's green."):
    return lambda: llm.voice_mode.say(text)


@pytest.mark.asyncio
async def test_an_answer_only_in_writing_is_asked_for_out_loud_once(chat):
    orchestrator, harness, llm = chat
    llm.voice_mode.turn_on()
    llm.voice_mode.user_said(spoken=True)
    await turn(orchestrator, harness, "The build is green.", then=["Again only written."])

    assert harness.got == ["is it green", ANSWER_REMINDER]
    users = [m["content"] for m in llm.conversation_manager.messages if m["role"] == "user"]
    assert users == ["is it green"]  # nobody said the reminder


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["said", "typed", "not for it", "more words wait", "voice is off"])
async def test_when_no_answer_is_owed_the_turn_is_over(chat, why):
    orchestrator, harness, llm = chat
    if why != "voice is off":
        llm.voice_mode.turn_on()
    llm.voice_mode.user_said(spoken=why != "typed")
    harness.busy = why == "more words wait"
    script = {
        "said": [spoke(llm), "Yes, all 40 tests passed."], "not for it": ["."],
    }.get(why, ["Yes, all 40 tests passed."])
    await turn(orchestrator, harness, *script)

    assert harness.got == ["is it green"]


@pytest.mark.asyncio
@pytest.mark.parametrize("steering", [True, False])
async def test_a_long_silence_is_mentioned_once_while_it_works(chat, steering):
    orchestrator, harness, llm = chat
    harness.supports_steering = steering
    llm.voice_mode.turn_on()

    def work():  # 25 s of it
        for observed in orchestrator._observed_turns.values():
            observed.started -= 25
        llm.voice_mode._silent_since -= 25

    await turn(
        orchestrator, harness, ("tool", "Read"), work, ("tool", "Edit"), work, ("tool", "Run"), "Done."
    )
    assert harness.steered == ([REMINDER] if steering else [])


@pytest.mark.asyncio
async def test_an_agent_that_said_it_will_be_quiet_is_left_alone(chat):
    orchestrator, harness, llm = chat
    llm.voice_mode.turn_on()

    def quiet_work():
        llm.voice_mode.say("Give me a few minutes.", quiet=True)
        for observed in orchestrator._observed_turns.values():
            observed.started = time.monotonic() - 60
        llm.voice_mode._silent_since -= 60

    await turn(orchestrator, harness, quiet_work, ("tool", "Edit"), "Done.")
    assert harness.steered == []


@pytest.mark.asyncio
async def test_words_from_the_web_queue_bring_the_voice_note_into_a_running_turn(tmp_path):
    done, working = asyncio.Event(), asyncio.Event()
    connection = web_rig._Connection(on_cancel=done)
    state, llm, logger, orchestrator, runner = await web_rig._integration_services(
        tmp_path, connection
    )

    async def run_prompt(admission, generation):
        runner._active_generation, runner._active_turn_id = generation, admission.turn_id
        working.set()
        await done.wait()
        return web_rig._acp_result(admission, generation)

    runner._run_prompt = run_prompt
    active = orchestrator.admit("current work", request_id="active", source="web")
    await asyncio.gather(*tuple(orchestrator._history_tasks))
    drain = asyncio.create_task(runner._drain_queue())
    queue = web_rig.WebMessageQueue(scope_id="scope")
    worker = web_rig.WebMessageQueueWorker(
        queue,
        web_rig.ConversationIdentity(
            llm._current_conversation_uid(), llm.get_conversation_revision()
        ),
        state.get_conversation_identity,
        web_rig.WebMessageQueueDispatcher(
            state,
            web_rig.WebMessageAttachmentRegistry(
                resolve_scope=lambda *_: web_rig.AttachmentScopeBinding(
                    queue.scope_id, queue.incarnation
                ),
                validate_owner_id=lambda *_: True,
            ),
        ),
    )

    async def send(text):
        batch = queue.new_batch_id()
        message = web_rig.WebMessage(queue.new_request_id(), json.dumps({"text": text}).encode())
        await queue.enqueue_batch(queue.new_operation_id(), batch, (message,))
        result = await worker.dispatch_batch(batch, send_now=False)
        assert result.status is web_rig.WorkerStatus.ADMITTED

    try:
        await working.wait()
        llm.voice_mode.turn_on()
        note = llm.voice_mode.state_note()
        await send("also the docs")
        await send("and the changelog")
        got = [call["prompt"][0]["text"] for call in connection.steering]
        assert got == [f"{note}\n\n---\n\nalso the docs", "and the changelog"]  # once is enough
        rows = [json.loads(line) for line in logger.session_file.read_text().splitlines()]
        words = [row["message"]["content"] for row in rows if row.get("type") == "user"]
        assert words[-2:] == ["also the docs", "and the changelog"]  # nobody said the note
    finally:
        done.set()
        await active.future
        runner._closing = True
        runner._queue_release.set()
        runner._queue_changed.set()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        await orchestrator.close()
