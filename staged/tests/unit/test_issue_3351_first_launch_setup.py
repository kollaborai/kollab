"""A default first launch shows the setup screen (#3351).

A default launch is a daemon plus the window attached to it. The daemon has no
terminal and defers setup; the window used to skip it as "attach mode", so nobody
showed it and a new user's first message failed.
"""

import asyncio
import types
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.application import TerminalLLMChat
from kollabor.daemon import LAUNCH_ARGS_ENV
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_events.models import CommandResult


def _window(*, available=False, error=None, stack=None, completed=False):
    """What the setup gate reads in a window attached to its own daemon."""
    state = types.SimpleNamespace(
        is_provider_available=AsyncMock(return_value=available, side_effect=error)
    )
    services = {"state_service": state, "altview_stack_manager": stack}
    handler = AsyncMock(return_value=CommandResult(success=True, message="ok"))
    registry = MagicMock()
    registry.get_command.return_value = types.SimpleNamespace(handler=handler)
    config = MagicMock()
    values = {"application.setup_completed": completed}
    config.get.side_effect = lambda key, default=None: values.get(key, default)
    # The window's own provider slot is always empty: the daemon runs the turns.
    api = MagicMock()
    api.is_provider_available.return_value = False
    return types.SimpleNamespace(
        _attach_to="lapis",
        _is_first_install=True,
        config=config,
        event_bus=types.SimpleNamespace(get_service=services.get),
        input_handler=types.SimpleNamespace(command_registry=registry),
        llm_service=types.SimpleNamespace(api_service=api),
        setup=handler,
    )


def _run(app):
    asyncio.run(TerminalLLMChat._check_first_run_wizard(app))


@pytest.fixture
def default_launch(monkeypatch):
    monkeypatch.setenv(LAUNCH_ARGS_ENV, "[]")


def test_window_of_a_default_launch_opens_setup(default_launch):
    app = _window(available=False)
    _run(app)
    app.setup.assert_awaited_once()
    app.config.save_key.assert_called_once_with("application.setup_completed", True)


def test_window_stays_quiet_when_its_daemon_has_a_provider(default_launch):
    app = _window(available=True)
    _run(app)
    app.setup.assert_not_awaited()
    app.config.save_key.assert_not_called()


def test_window_stays_quiet_once_setup_was_answered(default_launch):
    app = _window(completed=True)
    _run(app)
    app.setup.assert_not_awaited()


def test_a_daemon_that_cannot_answer_does_not_open_setup(default_launch):
    # An older daemon does not know the question; that is not "no provider".
    app = _window(error=RuntimeError("unknown method"))
    _run(app)
    app.setup.assert_not_awaited()
    app.config.save_key.assert_not_called()


def test_attaching_to_another_agent_never_opens_setup(monkeypatch):
    monkeypatch.delenv(LAUNCH_ARGS_ENV, raising=False)
    app = _window(available=False)
    _run(app)
    app.setup.assert_not_awaited()


def test_setup_waits_until_the_connect_notice_is_answered(default_launch):
    stack = types.SimpleNamespace(is_in_altview=True)
    app = _window(stack=stack)

    async def scenario():
        gate = asyncio.create_task(TerminalLLMChat._check_first_run_wizard(app))
        # The gate has asked the daemon and is held by the open notice.
        asked = app.event_bus.get_service("state_service").is_provider_available
        while not asked.await_count and not gate.done():
            await asyncio.sleep(0)
        for _ in range(5):
            await asyncio.sleep(0)
        app.setup.assert_not_awaited()
        stack.is_in_altview = False
        await asyncio.wait_for(gate, timeout=5)

    asyncio.run(scenario())
    app.setup.assert_awaited_once()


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
