"""A default first launch shows the setup screen (#3351).

A default launch is a daemon plus the window attached to it. The daemon has no
terminal and defers setup; the window used to skip it as "attach mode", so nobody
showed it and a new user's first message failed.

The Connect notice opens on the same first launch. Setup comes after it, never
under or over it, and tells the truth about whether the daemon took the provider.
"""

import asyncio
import json
import sys
import threading
import types
from unittest.mock import AsyncMock, MagicMock

import pytest

import kollabor.cli as cli
import plugins.hub.plugin as hub_plugin
from kollabor.application import TerminalLLMChat
from kollabor.daemon import LAUNCH_ARGS_ENV
from kollabor.panels.setup import PROVIDERS
from kollabor.state.handlers import register_state_handlers
from kollabor.state.interface import ProfileActivationError
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor.state.snapshots import ProfileSnapshot
from kollabor_ai.jobs import get_jobs, resolve
from kollabor_ai.profile_manager import LLMProfile, ProfileManager
from kollabor_config.service import ConfigService
from kollabor_events.models import CommandResult, EventType
from kollabor_rpc.errors import (
    RpcError,
    RpcHandlerError,
    RpcMethodNotFound,
    RpcTimeoutError,
)
from plugins.altview.add_provider_altview import AddProviderAltView


@pytest.fixture(autouse=True)
def launch_arguments(monkeypatch):
    """A default launch leaves these in the environment, and everything it starts inherits them."""
    monkeypatch.setenv(LAUNCH_ARGS_ENV, "[]")


class Stack:
    """The screens that are open, as the alternate-view stack reports them."""

    def __init__(self):
        self.names = []
        self.opened = []
        self.closed = asyncio.Event()
        self.shown = asyncio.Event()  # a screen opened
        self.seen = asyncio.Event()  # the setup gate looked and found a screen open

    @property
    def is_in_altview(self):
        if self.names:
            self.seen.set()
        return bool(self.names)

    async def push(self, view, name, reuse=False):
        self.names.append(name)
        self.opened.append(name)
        self.shown.set()
        await self.closed.wait()
        self.names.remove(name)


def _window(*, available=False, error=None, stack=None, completed=False, default_launch=True, config=None):
    """What the setup gate reads in a window attached to its own daemon."""
    state = types.SimpleNamespace(
        is_provider_available=AsyncMock(return_value=available, side_effect=error)
    )
    services = {"state_service": state, "altview_stack_manager": stack}
    awaits_notice = asyncio.Event()

    def get_service(name):
        if name == "connect_guide_task":
            # Only the setup gate asks for it, and it awaits the notice right after.
            awaits_notice.set()
        return services.get(name)

    handler = AsyncMock(return_value=CommandResult(success=True, message="connected and ready"))
    registry = MagicMock()
    registry.get_command.return_value = types.SimpleNamespace(handler=handler)
    values = {"application.setup_completed": completed}
    if config is None:
        config = MagicMock()
        config.get.side_effect = lambda key, default=None: values.get(key, default)
    # The window's own provider slot is always empty: the daemon runs the turns.
    api = MagicMock()
    api.is_provider_available.return_value = False
    return types.SimpleNamespace(
        _attach_to="lapis",
        _default_launch=default_launch,
        _is_first_install=True,
        config=config,
        event_bus=types.SimpleNamespace(
            get_service=get_service,
            register_service=services.__setitem__,
            emit_with_hooks=AsyncMock(),
        ),
        input_handler=types.SimpleNamespace(command_registry=registry),
        llm_service=types.SimpleNamespace(api_service=api),
        setup=handler,
        awaits_notice=awaits_notice,
        daemon=state,
        saved=values,
    )


def _play(scenario):
    """Run it to its end, or fail: a screen nobody closes must not hang the suite."""
    asyncio.run(asyncio.wait_for(scenario, timeout=60))


def _run(app):
    _play(TerminalLLMChat._check_first_run_wizard(app))


# ------------------------------------------------- which window shows setup


def test_window_of_a_default_launch_opens_setup():
    app = _window(available=False)
    _run(app)
    app.setup.assert_awaited_once()
    app.config.save_key.assert_called_once_with("application.setup_completed", True)


def test_window_stays_quiet_when_its_daemon_has_a_provider():
    app = _window(available=True)
    _run(app)
    app.setup.assert_not_awaited()
    app.config.save_key.assert_not_called()


def test_window_stays_quiet_once_setup_was_answered():
    app = _window(completed=True)
    _run(app)
    app.setup.assert_not_awaited()


def test_an_attach_from_inside_kollab_never_opens_setup():
    app = _window(available=False, default_launch=False)
    _run(app)
    app.setup.assert_not_awaited()


@pytest.mark.parametrize(("handed_over", "expected"), [("/tmp/x/lapis.sock", True), ("", False)])
def test_only_the_launch_that_hands_over_a_socket_is_a_default_launch(monkeypatch, handed_over, expected):
    class Built(BaseException):
        pass

    seen = {}

    def build(**options):
        seen.update(options)
        raise Built

    monkeypatch.setattr(cli, "TerminalLLMChat", build)
    monkeypatch.setattr(cli, "setup_bootstrap_logging", lambda: None)
    monkeypatch.setattr(sys, "argv", ["kollab", "--attach", "lapis"])
    monkeypatch.setenv("KOLLAB_ATTACH_SOCKET", handed_over)
    with pytest.raises(Built):
        asyncio.run(cli.async_main())
    assert seen["attach_to"] == "lapis"
    assert seen["default_launch"] is expected


# ----------------------------------------------------- asking a busy daemon


def test_a_daemon_too_busy_to_answer_is_asked_again():
    app = _window()
    app.daemon.is_provider_available.side_effect = [RpcTimeoutError("busy"), RpcTimeoutError("busy"), False]
    _run(app)
    app.setup.assert_awaited_once()


def test_a_daemon_that_takes_long_is_asked_until_it_answers():
    app = _window()
    app.daemon.is_provider_available.side_effect = [RpcTimeoutError("busy")] * 7 + [False]
    _run(app)
    app.setup.assert_awaited_once()


def test_a_daemon_that_goes_away_without_an_answer_opens_nothing():
    app = _window()
    app.daemon.is_provider_available.side_effect = [RpcTimeoutError("busy")] * 7 + [ConnectionResetError("closed")]
    _run(app)
    app.setup.assert_not_awaited()
    app.config.save_key.assert_not_called()


def test_a_daemon_that_cannot_answer_does_not_open_setup():
    # An older daemon does not know the question; that is not "no provider".
    app = _window(error=RpcMethodNotFound("state.is_provider_available"))
    _run(app)
    app.setup.assert_not_awaited()
    assert app.daemon.is_provider_available.await_count == 1


# ------------------------------------------------------ after the Connect notice


def _hub(app, stack, has_network):
    cls = next(
        value
        for value in vars(hub_plugin).values()
        if isinstance(value, type) and hasattr(value, "_on_startup_connect_guide")
    )
    hub = object.__new__(cls)
    hub._cli_args = types.SimpleNamespace()
    hub.event_bus = app.event_bus
    hub._altview_stack = lambda: stack
    hub._connect_has_network = has_network
    return hub


def test_setup_opens_after_the_connect_notice_not_under_it(monkeypatch):
    monkeypatch.setattr("plugins.hub.connect_guide.guide_applies", lambda *a, **k: True)

    async def scenario():
        stack = Stack()
        app = _window(stack=stack)
        asked, answered = asyncio.Event(), asyncio.Event()

        async def has_network():
            asked.set()
            await answered.wait()
            return False

        await _hub(app, stack, has_network)._on_startup_connect_guide({}, None)
        await asked.wait()  # the notice is on its way, no screen is open yet
        gate = asyncio.create_task(TerminalLLMChat._check_first_run_wizard(app))
        await app.awaits_notice.wait()
        app.setup.assert_not_awaited()
        answered.set()
        await stack.shown.wait()
        assert stack.names == ["connect-guide"]
        app.setup.assert_not_awaited()
        stack.closed.set()
        await gate
        app.setup.assert_awaited_once()

    _play(scenario())


def test_the_connect_notice_stays_away_from_a_screen_opened_meanwhile():
    async def scenario():
        stack = Stack()

        async def has_network():
            stack.names.append("config")  # the person opened a screen in this moment
            return False

        await _hub(_window(stack=stack), stack, has_network)._run_connect_guide()
        assert stack.opened == []

    _play(scenario())


@pytest.mark.parametrize("elsewhere", ["setup finished", "provider added"])
def test_setup_is_not_asked_twice_when_another_window_answered(elsewhere):
    async def scenario():
        stack = Stack()
        stack.names.append("connect-guide")
        app = _window(stack=stack)

        def reload():
            if elsewhere == "setup finished":
                app.saved["application.setup_completed"] = True

        app.config.reload.side_effect = reload
        gate = asyncio.create_task(TerminalLLMChat._check_first_run_wizard(app))
        await stack.seen.wait()
        if elsewhere == "provider added":
            app.daemon.is_provider_available.return_value = True
        stack.names.clear()
        await gate
        app.setup.assert_not_awaited()

    _play(scenario())


def test_setup_waits_for_a_screen_opened_while_the_daemon_is_asked_again():
    async def scenario():
        stack = Stack()
        stack.names.append("connect-guide")
        app = _window(stack=stack)
        asked_again = asyncio.Event()

        async def available():
            if app.daemon.is_provider_available.await_count > 1 and not asked_again.is_set():
                stack.names.append("config")  # the person opens a screen in this moment
                asked_again.set()
            return False

        app.daemon.is_provider_available.side_effect = available
        gate = asyncio.create_task(TerminalLLMChat._check_first_run_wizard(app))
        await stack.seen.wait()
        stack.seen.clear()
        stack.names.clear()  # the notice is closed
        await asked_again.wait()
        await stack.seen.wait()  # the gate found the screen that opened meanwhile
        app.setup.assert_not_awaited()
        stack.names.clear()
        await gate
        app.setup.assert_awaited_once()

    _play(scenario())


def test_closing_kollab_on_the_notice_opens_nothing():
    async def scenario():
        app = _window(stack=Stack())
        guide = asyncio.create_task(asyncio.Event().wait())
        app.event_bus.register_service("connect_guide_task", guide)
        gate = asyncio.create_task(TerminalLLMChat._check_first_run_wizard(app))
        await app.awaits_notice.wait()
        guide.cancel()
        await gate
        app.setup.assert_not_awaited()
        app.config.save_key.assert_not_called()

    _play(scenario())


# --------------------------------------------------------- the outcome of setup


def test_the_person_sees_what_setup_did():
    app = _window()
    _run(app)
    (event, data, _source), _ = app.event_bus.emit_with_hooks.await_args
    assert event is EventType.COMMAND_OUTPUT_DISPLAY
    assert data["message"] == "connected and ready"


def test_setup_is_remembered_after_the_daemon_wrote_the_config_too(tmp_path, monkeypatch):
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "config.json"
    path.write_text("{}")
    app = _window(config=ConfigService(path, fast_mode=True))

    async def setup(_command):
        saved = json.loads(path.read_text())
        saved.setdefault("kollabor", {}).setdefault("llm", {})["active_profile"] = "local"
        path.write_text(json.dumps(saved))  # the daemon saves the choice
        return CommandResult(success=True, message="connected and ready")

    app.setup.side_effect = setup
    _run(app)
    saved = json.loads(path.read_text())
    assert saved["application"]["setup_completed"] is True
    assert saved["kollabor"]["llm"]["active_profile"] == "local"


class _Daemon:
    """The daemon's end of the connection: one answer for each request to switch, and the provider it runs on."""

    def __init__(self, *answers, in_use="default"):
        self.answers = list(answers)
        self.in_use = in_use

    async def call(self, method, params, timeout=None):
        if method == "state.get_active_profile":
            answer = self.in_use
            if isinstance(answer, str):
                answer = ProfileSnapshot(name=answer, provider="custom").to_dict()
        else:
            answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


SWITCHED = ProfileSnapshot(name="local", provider="custom").to_dict()


def _add_provider(tmp_path, monkeypatch, *answers, port=1, in_use="default"):
    """Add Provider in an attached window, filled in for a local server, over a real config file."""
    monkeypatch.setenv("HOME", str(tmp_path))
    config = ConfigService(tmp_path / ".kollab" / "config.json", None, fast_mode=True)
    profiles = ProfileManager(config)
    window_service = types.SimpleNamespace(switch_profile=AsyncMock(return_value=True))
    state = RemoteStateService(_Daemon(*answers, in_use=in_use))
    view = AddProviderAltView()
    view.set_context(
        profile_manager=profiles,
        llm_service=window_service,
        event_bus=types.SimpleNamespace(get_service={"state_service": state}.get),
    )
    view._provider = next(p for p in PROVIDERS if p.key == "local")
    view._name = "local"
    view._values = {"base_url": f"http://127.0.0.1:{port}/v1", "model": "m", "api_key": ""}
    return view, profiles, config, window_service


def _saved_addresses(tmp_path):
    saved = json.loads((tmp_path / ".kollab" / "config.json").read_text())
    profiles = saved["kollabor"]["llm"]["profiles"]
    return {name: entry.get("base_url") for name, entry in profiles.items() if name.startswith("local")}


@pytest.mark.parametrize(
    ("address", "says"),
    [
        ("http://192.168.1.5:11434/v1", "must use HTTPS"),
        ("localhost:11434", "must start with http"),
        ("", "Enter a server address"),
    ],
)
def test_an_address_that_cannot_work_is_corrected_before_anything_is_saved(tmp_path, monkeypatch, address, says):
    view, profiles, config, _ = _add_provider(tmp_path, monkeypatch, SWITCHED)
    view._values["base_url"] = address

    asyncio.run(view._save())
    assert not view.result_saved
    assert says in view._error
    assert profiles.get_profile("local") is None
    assert not get_jobs(config)["default"].use

    view._values["base_url"] = "http://127.0.0.1:2/v1"
    asyncio.run(view._save())
    assert view.result_saved
    assert view.result_profile_name == "local"
    assert _saved_addresses(tmp_path) == {"local": "http://127.0.0.1:2/v1"}
    assert resolve(config, profiles, "default").provider_profile == "local"


def test_a_provider_the_agent_refuses_stays_saved_and_the_form_is_done(tmp_path, monkeypatch):
    # Taking it back could take along what another window saved since, and saving again would add a second one.
    view, profiles, config, window_service = _add_provider(tmp_path, monkeypatch, {"error": "a turn is running"})

    asyncio.run(view._save())
    assert view.result_saved
    assert view.result_profile_name == "local"
    assert "'local' is saved" in view.result_summary
    assert "a turn is running" in view.result_summary
    assert "ready" not in view.result_summary
    assert _saved_addresses(tmp_path) == {"local": "http://127.0.0.1:1/v1"}
    assert resolve(config, profiles, "default").provider_profile == "local"
    window_service.switch_profile.assert_not_awaited()


def test_adding_a_provider_keeps_what_this_session_changed(tmp_path, monkeypatch):
    # A model picked for this session and a profile added for it live in the profile manager only, not in the file.
    view, profiles, *_ = _add_provider(tmp_path, monkeypatch, SWITCHED)
    profiles.get_profile("default").model = "picked-for-this-session"
    profiles.add_profile(LLMProfile(name="this-session-only", provider="custom", model="m"))

    asyncio.run(view._save())
    assert view.result_saved
    assert profiles.get_profile("default").model == "picked-for-this-session"
    assert profiles.get_profile("this-session-only") is not None


def test_two_windows_that_add_the_same_provider_keep_both(tmp_path, monkeypatch):
    first, *_ = _add_provider(tmp_path, monkeypatch, SWITCHED, port=1001)
    second, *_ = _add_provider(tmp_path, monkeypatch, SWITCHED, port=1002)

    asyncio.run(first._save())
    asyncio.run(second._save())
    assert _saved_addresses(tmp_path) == {"local": "http://127.0.0.1:1001/v1", "local-2": "http://127.0.0.1:1002/v1"}


def test_two_windows_that_save_at_the_same_moment_keep_both(tmp_path, monkeypatch):
    first, profiles, *_ = _add_provider(tmp_path, monkeypatch, SWITCHED, port=1001)
    second, *_ = _add_provider(tmp_path, monkeypatch, SWITCHED, port=1002)
    create = profiles.create_profile

    def create_after_the_other_window(**fields):
        # The name is chosen and not saved yet. Now the other window saves its provider under the same name.
        monkeypatch.setattr(profiles, "create_profile", create)
        other_window = threading.Thread(target=lambda: asyncio.run(second._save()))
        other_window.start()
        other_window.join()
        return create(**fields)

    monkeypatch.setattr(profiles, "create_profile", create_after_the_other_window)
    asyncio.run(first._save())
    assert first.result_saved and second.result_saved
    assert first.result_profile_name == "local-2"
    assert _saved_addresses(tmp_path) == {
        "local": "http://127.0.0.1:1002/v1",
        "local-2": "http://127.0.0.1:1001/v1",
    }


def test_a_new_provider_never_replaces_one_that_was_saved_meanwhile(
    tmp_path, monkeypatch
):
    _, profiles, *_ = _add_provider(tmp_path, monkeypatch, port=1001)
    _, other_window, *_ = _add_provider(tmp_path, monkeypatch, port=1002)
    assert other_window.create_profile(
        "local", base_url="http://127.0.0.1:1002/v1", save_to_config=True
    )

    assert (
        profiles.create_profile(
            "local", base_url="http://127.0.0.1:1001/v1", save_to_config=True
        )
        is None
    )
    assert not profiles.add_profile(
        LLMProfile(name="local", provider="acp", command=("x",)), save_to_config=True
    )
    assert profiles.get_profile("local") is None
    assert _saved_addresses(tmp_path) == {"local": "http://127.0.0.1:1002/v1"}


@pytest.mark.parametrize(
    "answer",
    [
        RpcHandlerError("remote result not serializable"),
        {"error": "the answer could not be built"},
        RpcTimeoutError("no reply in 10 s"),
        RpcError("client closed"),
    ],
    ids=[
        "answer not readable",
        "failed after the switch",
        "timeout",
        "connection lost",
    ],
)
def test_a_daemon_that_runs_on_the_new_provider_has_switched(
    tmp_path, monkeypatch, answer
):
    view, profiles, config, _ = _add_provider(
        tmp_path, monkeypatch, answer, in_use="local"
    )

    asyncio.run(view._save())
    assert view.result_saved
    assert view.result_summary == "Provider 'local' is connected and ready."
    assert _saved_addresses(tmp_path) == {"local": "http://127.0.0.1:1/v1"}
    assert resolve(config, profiles, "default").provider_profile == "local"


NOT_RESTORED = {
    "error": "provider activation failed; previous profile restoration failed",
    "error_code": ProfileActivationError.ERROR_CODE,
    "previous_profile_restored": False,
}


LOST = RpcError("client closed")


@pytest.mark.parametrize(
    ("answer", "in_use", "says"),
    [
        # On the old provider it may still switch.
        (RpcTimeoutError("no reply in 10 s"), "default", "not confirmed"),
        # The connection can close after the daemon switched and before its answer arrives.
        (LOST, LOST, "not confirmed"),
        (RpcHandlerError("KeyError: 'model'"), LOST, "not confirmed"),
        (NOT_RESTORED, "default", "could not be restored"),
    ],
    ids=[
        "timeout",
        "connection lost",
        "failed, then lost",
        "previous provider not restored",
    ],
)
def test_a_switch_the_daemon_did_not_confirm_is_not_called_failed(tmp_path, monkeypatch, answer, in_use, says):
    view, profiles, config, window_service = _add_provider(tmp_path, monkeypatch, answer, in_use=in_use)

    asyncio.run(view._save())
    # The switch may still finish, so the provider stays and the screen is done: saving again would add a second one.
    assert view.result_saved
    assert view.result_profile_name == "local"
    assert "'local' is saved" in view.result_summary
    assert says in view.result_summary
    assert "ready" not in view.result_summary
    assert (
        "/llm" not in view.result_summary
    )  # the web UI shows the same text, and has no commands
    assert _saved_addresses(tmp_path) == {"local": "http://127.0.0.1:1/v1"}
    assert resolve(config, profiles, "default").provider_profile == "local"
    window_service.switch_profile.assert_not_awaited()


def test_everything_that_is_open_is_named(tmp_path, monkeypatch):
    view, _, config, _ = _add_provider(tmp_path, monkeypatch, RpcTimeoutError("no reply in 10 s"))
    monkeypatch.setattr(config, "reload", lambda: False)

    asyncio.run(view._save())
    assert "not confirmed" in view.result_summary
    assert "not the default for new sessions" in view.result_summary


def test_a_provider_in_use_that_is_not_the_default_yet_is_not_saved_twice(tmp_path, monkeypatch):
    view, profiles, config, _ = _add_provider(tmp_path, monkeypatch, SWITCHED)
    monkeypatch.setattr(config, "reload", lambda: False)

    asyncio.run(view._save())
    assert view.result_saved
    assert "'local' is saved" in view.result_summary
    assert "default" in view.result_summary
    assert _saved_addresses(tmp_path) == {"local": "http://127.0.0.1:1/v1"}


def test_a_provider_the_daemon_took_is_connected_also_when_this_window_cannot_follow(tmp_path, monkeypatch):
    view, profiles, config, _ = _add_provider(tmp_path, monkeypatch, SWITCHED)

    def fails(name, **options):
        raise RuntimeError("this window could not follow")

    monkeypatch.setattr(profiles, "set_active_profile", fails)
    asyncio.run(view._save())
    assert view.result_saved
    assert view.result_summary == "Provider 'local' is connected and ready."
    assert _saved_addresses(tmp_path) == {"local": "http://127.0.0.1:1/v1"}
    assert resolve(config, profiles, "default").provider_profile == "local"


# ------------------------------------------------------ the question to the daemon


def _local(provider, available):
    service = LocalStateService.__new__(LocalStateService)
    service._profile_manager = types.SimpleNamespace(
        get_active_profile=lambda: types.SimpleNamespace(provider=provider)
    )
    api = types.SimpleNamespace(is_provider_available=lambda: available)
    service._llm_service = types.SimpleNamespace(api_service=api)
    return service


@pytest.mark.parametrize(
    ("provider", "slot", "expected"),
    [("auto", False, False), ("custom", True, True), ("acp", False, True)],
)
def test_the_daemon_answers_for_its_active_profile(provider, slot, expected):
    # A harness runs its own turns, so its empty provider slot is not "no provider".
    assert asyncio.run(_local(provider, slot).is_provider_available()) is expected


def test_the_question_crosses_the_daemon_connection():
    handlers = {}
    register_state_handlers(
        types.SimpleNamespace(register=handlers.__setitem__), _local("auto", False)
    )

    class Rpc:
        async def call(self, method, params, timeout=None):
            return await handlers[method](params)

    assert asyncio.run(RemoteStateService(Rpc()).is_provider_available()) is False
