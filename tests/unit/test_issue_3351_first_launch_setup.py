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
import types
from unittest.mock import AsyncMock, MagicMock

import pytest

import kollabor.cli as cli
import plugins.hub.plugin as hub_plugin
from kollabor.application import TerminalLLMChat
from kollabor.daemon import LAUNCH_ARGS_ENV
from kollabor.panels.setup import PROVIDERS, create_and_activate_profile
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_config.service import ConfigService
from kollabor_events.models import CommandResult, EventType
from kollabor_rpc.errors import RpcMethodNotFound, RpcTimeoutError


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

    @property
    def is_in_altview(self):
        return bool(self.names)

    async def push(self, view, name, reuse=False):
        self.names.append(name)
        self.opened.append(name)
        await self.closed.wait()
        self.names.remove(name)


def _window(*, available=False, error=None, stack=None, completed=False, default_launch=True, config=None):
    """What the setup gate reads in a window attached to its own daemon."""
    state = types.SimpleNamespace(
        is_provider_available=AsyncMock(return_value=available, side_effect=error)
    )
    services = {"state_service": state, "altview_stack_manager": stack}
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
            get_service=services.get,
            register_service=services.__setitem__,
            emit_with_hooks=AsyncMock(),
        ),
        input_handler=types.SimpleNamespace(command_registry=registry),
        llm_service=types.SimpleNamespace(api_service=api),
        setup=handler,
        daemon=state,
        saved=values,
    )


def _play(scenario):
    """Run it to its end, or fail: a screen nobody closes must not hang the suite."""
    asyncio.run(asyncio.wait_for(scenario, timeout=5))


def _run(app):
    _play(TerminalLLMChat._check_first_run_wizard(app))


async def _settle(rounds=20):
    for _ in range(rounds):
        await asyncio.sleep(0)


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


def test_a_daemon_that_never_answers_does_not_open_setup():
    app = _window(error=RpcTimeoutError("busy"))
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
        await _settle()
        app.setup.assert_not_awaited()
        answered.set()
        await _settle()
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
        await _settle()
        if elsewhere == "provider added":
            app.daemon.is_provider_available.return_value = True
        stack.names.clear()
        await gate
        app.setup.assert_not_awaited()

    _play(scenario())


def test_closing_kollab_on_the_notice_opens_nothing():
    async def scenario():
        app = _window(stack=Stack())
        guide = asyncio.create_task(asyncio.Event().wait())
        app.event_bus.register_service("connect_guide_task", guide)
        gate = asyncio.create_task(TerminalLLMChat._check_first_run_wizard(app))
        await _settle()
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


@pytest.mark.parametrize("answer", [RpcTimeoutError("no reply in 10 s"), {"error": "profile not found: 'local'"}])
def test_a_provider_the_daemon_did_not_take_is_not_reported_as_ready(answer):
    class Rpc:
        async def call(self, method, params, timeout=None):
            if isinstance(answer, Exception):
                raise answer
            return answer

    profiles = types.SimpleNamespace(
        get_profile=lambda name: None,
        create_profile=lambda **values: True,
        set_active_profile=MagicMock(return_value=True),
    )
    window_service = types.SimpleNamespace(switch_profile=AsyncMock(return_value=True))
    with pytest.raises(RuntimeError, match="'local' is saved.*/llm"):
        asyncio.run(
            create_and_activate_profile(
                profiles,
                next(p for p in PROVIDERS if p.key == "local"),
                base_url="http://127.0.0.1:1/v1",
                model="m",
                api_key="",
                state_service=RemoteStateService(Rpc()),
                llm_service=window_service,
            )
        )
    window_service.switch_profile.assert_not_awaited()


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
