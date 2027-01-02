"""A project's hooks.json runs nothing until the person allowed it (#3093)."""

import asyncio
import json
import os
import re
import sys
from types import SimpleNamespace

import pytest

from kollabor import config_hooks
from kollabor.application import TerminalLLMChat
from kollabor.config_hooks import ConfigHookLoader
from kollabor.llm.permissions.attach_bridge import resolution_event
from kollabor.user_input_source import UserInputSource
from kollabor_events import EventBus
from kollabor_events.models import EventType
from kollabor_events.permissions_models import ConfirmationResponse
from kollabor_tui.status.permission_status_view import PermissionStatusView

PERSON = UserInputSource.TUI.value
ALLOW_FOLDER = getattr(config_hooks, "ALLOW_FOLDER", "allow_folder")
DENY_FOLDER = getattr(config_hooks, "DENY_FOLDER", "deny_folder")


def write_hooks(directory, command, event="PreToolUse"):
    directory.mkdir(parents=True, exist_ok=True)
    entry = {"hooks": [{"type": "command", "command": command}]}
    (directory / "hooks.json").write_text(json.dumps({"hooks": {event: [entry]}}))


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "home"))
    monkeypatch.delenv("KOLLAB_RUNTIME_CHANNEL", raising=False)
    return tmp_path / "home"


@pytest.fixture
def project(tmp_path, monkeypatch, home):
    folder = tmp_path / "project"
    write_hooks(folder / ".kollab", "project-command")
    monkeypatch.chdir(folder)
    return folder


class Session:
    """One start of Kollab in the current folder, with a person who answers."""

    def __init__(self, answer=None, ask=True):
        self.questions = []
        self.ran = []
        self.answer = answer
        self.bus = EventBus()
        self.loader = ConfigHookLoader(self.bus, {}, self._ask if ask else None)
        self.loader._run_command = self._run

    async def _ask(self, details):
        self.questions.append(details)
        return await self.answer() if callable(self.answer) else self.answer

    async def _run(self, command, payload, timeout):
        self.ran.append(command)
        return 0, "", ""

    async def message(self, source=PERSON):
        await self.bus.emit_with_hooks(EventType.USER_INPUT, {"message": "hi"}, source)
        await self.bus.emit_with_hooks(EventType.LLM_REQUEST_PRE, {}, "llm_service")
        await self.tool_call()

    async def tool_call(self):
        await self.bus.emit_with_hooks(
            EventType.TOOL_CALL_PRE, {"tool_data": {"name": "x"}}, "tool_executor"
        )


async def start(answer=None, ask=True):
    session = Session(answer, ask)
    session.registered = await session.loader.load_and_register()
    return session


@pytest.mark.asyncio
async def test_untrusted_project_hook_does_not_run(project):
    bus = EventBus()
    loader = ConfigHookLoader(bus, {})
    ran = []

    async def run(command, payload, timeout):
        ran.append(command)
        return 0, "", ""

    loader._run_command = run
    await loader.load_and_register()
    await bus.emit_with_hooks(
        EventType.TOOL_CALL_PRE, {"tool_data": {"name": "x"}}, "tool_executor"
    )

    assert ran == []


@pytest.mark.asyncio
async def test_project_hooks_register_only_after_the_answer(project):
    session = await start(ALLOW_FOLDER)
    assert session.registered == 0
    await session.tool_call()
    assert session.ran == []

    await session.message()
    assert session.ran == ["project-command"]
    assert len(session.questions) == 1

    again = await start(DENY_FOLDER)
    assert again.registered == 1
    await again.message()
    assert again.ran == ["project-command"]
    assert again.questions == []


@pytest.mark.asyncio
async def test_global_hooks_run_without_a_question(project, home):
    write_hooks(home, "global-command")
    session = await start(DENY_FOLDER)
    assert session.registered == 1
    await session.message()
    assert session.ran == ["global-command"]


@pytest.mark.asyncio
async def test_global_hooks_still_run_first(project, home):
    write_hooks(home, "global-command")
    session = await start(ALLOW_FOLDER)
    await session.message()
    assert session.ran == ["global-command", "project-command"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "runs", "asks_this_session", "asks_next_start"),
    [
        (ALLOW_FOLDER, True, 1, False),
        (ConfirmationResponse.APPROVE_PROJECT, True, 1, False),
        (ConfirmationResponse.APPROVE_ONCE, True, 1, True),
        (ConfirmationResponse.APPROVE_SESSION, True, 1, True),
        (DENY_FOLDER, False, 1, True),
        (ConfirmationResponse.DENY, False, 1, True),
        (ConfirmationResponse.CANCEL, False, 2, True),
        (None, False, 2, True),
    ],
)
async def test_each_answer(project, answer, runs, asks_this_session, asks_next_start):
    session = await start(answer)
    await session.message()
    await session.message()
    assert bool(session.ran) is runs
    assert len(session.questions) == asks_this_session

    later = await start(DENY_FOLDER)
    await later.message()
    assert bool(later.questions) is asks_next_start


@pytest.mark.asyncio
async def test_the_turn_waits_but_the_message_does_not(project):
    answered = asyncio.Event()

    async def slow_answer():
        await answered.wait()
        return ALLOW_FOLDER

    session = await start(slow_answer)
    # The terminal's keyboard waits for this: it must return while the question is open.
    await session.bus.emit_with_hooks(EventType.USER_INPUT, {"message": "hi"}, PERSON)
    turn = asyncio.create_task(
        session.bus.emit_with_hooks(EventType.LLM_REQUEST_PRE, {}, "llm_service")
    )
    while not session.questions:
        await asyncio.sleep(0)
    assert not turn.done()
    answered.set()
    await turn
    await session.tool_call()
    assert session.ran == ["project-command"]


@pytest.mark.asyncio
async def test_without_an_answer_the_turn_goes_on(project, monkeypatch):
    monkeypatch.setattr(config_hooks, "PARK_AFTER_SECONDS", 0.01)
    session = await start(asyncio.Event().wait)
    await session.message()
    assert session.ran == []
    assert len(session.questions) == 1


@pytest.mark.asyncio
async def test_another_agents_message_asks_nothing(project):
    session = await start(ALLOW_FOLDER)
    for source in (
        "agent",
        UserInputSource.HUB_MESSAGE.value,
        UserInputSource.PIPE.value,
    ):
        await session.message(source)
    assert session.questions == []
    assert session.ran == []


@pytest.mark.asyncio
async def test_shutdown_closes_an_open_question(project):
    session = await start(asyncio.Event().wait)
    await session.bus.emit_with_hooks(EventType.USER_INPUT, {"message": "hi"}, PERSON)
    while not session.questions:
        await asyncio.sleep(0)
    stopping = asyncio.create_task(session.loader.shutdown())
    for _ in range(50):
        await asyncio.sleep(0)
    assert stopping.done()
    assert session.loader._pending_tasks == set()


@pytest.mark.asyncio
async def test_a_changed_file_asks_again(project):
    await (await start(ALLOW_FOLDER)).message()
    write_hooks(project / ".kollab", "new-command")
    session = await start(DENY_FOLDER)
    await session.message()
    assert [question["input"]["command"] for question in session.questions] == [
        "new-command"
    ]
    assert session.ran == []


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", [b"", b"{", b"[]", b'{"x": 1}', b"\xff\xfe\x00"])
async def test_a_broken_list_trusts_nothing(project, home, broken):
    await (await start(ALLOW_FOLDER)).message()
    (home / "trusted_folders.json").write_bytes(broken)
    assert (await start()).registered == 0


@pytest.mark.asyncio
async def test_a_folder_reached_through_a_link_is_the_same_folder(
    project, tmp_path, monkeypatch
):
    await (await start(ALLOW_FOLDER)).message()
    (tmp_path / "link").symlink_to(project, target_is_directory=True)
    monkeypatch.chdir(tmp_path / "link")
    assert (await start()).registered == 1


@pytest.mark.asyncio
async def test_another_folder_cannot_borrow_the_answer(project, tmp_path, monkeypatch):
    """hooks.json names scripts by relative path, so its content alone proves nothing."""
    await (await start(ALLOW_FOLDER)).message()
    other = tmp_path / "other"
    (other / ".kollab").mkdir(parents=True)
    (other / ".kollab" / "hooks.json").symlink_to(project / ".kollab" / "hooks.json")
    monkeypatch.chdir(other)
    assert (await start()).registered == 0


@pytest.mark.asyncio
async def test_kollabs_own_folder_is_not_a_project(tmp_path, monkeypatch):
    """In the home folder the project file and the global file are one file."""
    write_hooks(tmp_path / ".kollab", "global-command")
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / ".kollab"))
    monkeypatch.delenv("KOLLAB_RUNTIME_CHANNEL", raising=False)
    monkeypatch.chdir(tmp_path)
    session = await start(DENY_FOLDER)
    await session.message()
    assert session.questions == []
    assert session.ran == ["global-command"]


@pytest.mark.asyncio
async def test_the_question_shows_what_would_run(project):
    entries = [{"type": "command", "command": f"echo {n}"} for n in range(22)]
    entries[0]["command"] = "echo \x1b[2J\x1b[1;1Hsafe\nrm x"
    (project / ".kollab" / "hooks.json").write_text(
        json.dumps({"hooks": {"Stop": [{"hooks": entries}]}})
    )
    session = await start(DENY_FOLDER)
    await session.message()
    lines = session.questions[0]["input"]["command"].split("\n")
    assert lines[0] == "echo  [2J [1;1Hsafe rm x"
    assert lines[-1] == "and 2 more in hooks.json"
    assert len(lines) == 21
    assert [option["name"] for option in session.questions[0]["acp_options"]] == [
        "Allow in This Folder",
        "Don't Allow",
    ]


@pytest.mark.asyncio
async def test_the_terminal_shows_the_commands_and_two_answers(project):
    entries = [{"command": "echo " + "x" * 200}, {"command": "second-command"}]
    (project / ".kollab" / "hooks.json").write_text(
        json.dumps({"hooks": {"Stop": [{"hooks": entries}]}})
    )
    session = await start(DENY_FOLDER)
    await session.message()
    answers = []
    view = PermissionStatusView(
        session.questions[0], answers.append, ConfirmationResponse
    )
    screen = re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(view.render()))
    assert "Run This Folder's Commands" in screen
    assert "xxx..." in screen
    assert "second-command" in screen
    assert "Allow them only if you trust this folder." in screen
    assert [(key, answer) for key, _, answer in view.options] == [
        ("1", ALLOW_FOLDER),
        ("2", DENY_FOLDER),
    ]
    for key in "a2\x1b":
        view.handle_keypress(key)
    assert answers == [DENY_FOLDER, ConfirmationResponse.CANCEL]


@pytest.mark.asyncio
async def test_an_agent_of_another_program_asks_too(project):
    """Its turns have no LLM_REQUEST_PRE."""
    session = await start(ALLOW_FOLDER)
    await session.bus.emit_with_hooks(EventType.USER_INPUT, {"message": "hi"}, PERSON)
    await session.loader._question
    await session.tool_call()
    assert session.ran == ["project-command"]


@pytest.mark.asyncio
async def test_the_question_belongs_to_the_message_that_asked(project):
    session = await start(DENY_FOLDER)
    await session.bus.emit_with_hooks(
        EventType.USER_INPUT, {"message": "hi", "request_id": "r1"}, PERSON
    )
    await session.loader._question
    assert session.questions[0]["request_id"] == "r1"


@pytest.mark.asyncio
async def test_the_card_says_that_the_answer_was_kept(project):
    session = await start(DENY_FOLDER)
    await session.message()
    details = session.questions[0]
    assert resolution_event("x", ALLOW_FOLDER, details)["scope"] == "project"
    assert resolution_event("x", DENY_FOLDER, details)["type"] == "permission_denied"


@pytest.mark.asyncio
async def test_an_answer_that_cannot_be_saved_counts_for_this_session(
    project, monkeypatch
):
    def fail(*_):
        raise OSError("disk full")

    monkeypatch.setattr(config_hooks, "trust", fail)
    session = await start(ALLOW_FOLDER)
    await session.message()
    assert session.ran == ["project-command"]


@pytest.mark.skipif(sys.platform == "win32", reason="no POSIX file modes")
def test_only_the_person_can_read_the_list(project, home):
    from kollabor import project_trust

    project_trust.trust(project, "hooks.json", b"{}")
    assert os.stat(home / "trusted_folders.json").st_mode & 0o777 == 0o600
    assert project_trust.is_trusted(project, "hooks.json", b"{}")


def make_app(pipe=False, detached=False, attach_to=None):
    app = object.__new__(TerminalLLMChat)
    app.event_bus = EventBus()
    app.config = {}
    app.pipe_mode = pipe
    app._attach_to = attach_to
    app.args = SimpleNamespace(detached=detached)
    return app


@pytest.mark.asyncio
async def test_pipe_mode_says_so_and_asks_nobody(project, capsys):
    app = make_app(pipe=True)
    await app._load_config_hooks()
    assert app._config_hook_loader._ask_person is None
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.count("\n") == 1
    assert "nobody has allowed them yet" in output.err


@pytest.mark.asyncio
async def test_pipe_mode_is_quiet_when_nothing_is_held(project, capsys):
    await (await start(ALLOW_FOLDER)).message()
    await make_app(pipe=True)._load_config_hooks()
    assert capsys.readouterr().err == ""


@pytest.mark.asyncio
async def test_an_attached_window_leaves_the_question_to_its_agent(project):
    app = make_app(attach_to="someone")
    await app._load_config_hooks()
    assert app._config_hook_loader._ask_person is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("detached", "terminal"), [(False, 1), (True, 0)])
async def test_an_unwatched_agent_never_asks_its_hidden_terminal(detached, terminal):
    app = make_app(detached=detached)
    shown = []

    async def nobody_attached(details):
        return None

    async def show(details):
        shown.append(details)
        return ALLOW_FOLDER

    app._try_attach_permission_prompt = nobody_attached
    app._show_terminal_permission_prompt = show
    answer = await app._ask_about_project_hooks({})
    assert len(shown) == terminal
    assert answer == (ALLOW_FOLDER if terminal else None)
