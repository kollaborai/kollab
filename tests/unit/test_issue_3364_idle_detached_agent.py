"""A background agent with nothing to do does not draw and hardly wakes up (#3364)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.application import TerminalLLMChat
from kollabor_tui.input import input_loop_manager as keyboard
from kollabor_tui.render_loop import EventDrivenRenderLoop


def app(detached: bool) -> TerminalLLMChat:
    chat = object.__new__(TerminalLLMChat)
    chat.args = SimpleNamespace(detached=detached)
    chat.running = True
    chat.input_handler = SimpleNamespace(running=True)
    chat.renderer = SimpleNamespace(render_active_area=AsyncMock())
    return chat


def main_loop(chat: TerminalLLMChat) -> EventDrivenRenderLoop:
    """Use the production factory, or the pre-factory setup on the base revision."""
    factory = getattr(chat, "_create_render_loop", None)
    if factory:
        return factory()
    return EventDrivenRenderLoop(
        render_callback=chat._render_callback,
        input_callback=chat._input_callback,
        target_fps=20.0,
        input_poll_rate=100.0,
        name="MainRenderLoop",
    )


async def turns(monkeypatch, loop, count: int, at_turn=None) -> list[float]:
    """Run the loop on a clock of its own for this many sleeps; return the sleeps."""
    now, slept = [0.0], []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds
        if at_turn:
            at_turn(len(slept))
        if len(slept) == count:
            loop.running = False

    from kollabor_tui import render_loop

    monkeypatch.setattr(render_loop.asyncio, "sleep", sleep)
    monkeypatch.setattr(
        render_loop, "_get_loop", lambda: SimpleNamespace(time=lambda: now[0])
    )
    assert await loop.run()
    return slept


@pytest.mark.asyncio
async def test_a_detached_agent_draws_once_and_looks_five_times_a_second(monkeypatch):
    chat = app(detached=True)

    slept = await turns(monkeypatch, main_loop(chat), 50)

    assert chat.renderer.render_active_area.await_count == 1  # the first one
    assert sum(slept) == pytest.approx(10)


@pytest.mark.asyncio
async def test_a_detached_agent_still_draws_when_something_asks_for_it(monkeypatch):
    chat = app(detached=True)
    loop = main_loop(chat)

    await turns(
        monkeypatch, loop, 50, lambda turn: turn == 20 and loop.request_render()
    )

    assert chat.renderer.render_active_area.await_count == 2


@pytest.mark.asyncio
async def test_a_request_that_comes_while_it_draws_is_not_lost(monkeypatch):
    chat = app(detached=True)
    loop = main_loop(chat)

    async def draw(*_args, **_kwargs) -> None:
        if chat.renderer.render_active_area.await_count == 2:
            loop.request_render()  # such as a permission question

    chat.renderer.render_active_area.side_effect = draw

    await turns(
        monkeypatch, loop, 50, lambda turn: turn == 20 and loop.request_render()
    )

    assert chat.renderer.render_active_area.await_count == 3


@pytest.mark.asyncio
async def test_an_agent_on_a_screen_keeps_drawing_on_a_timer(monkeypatch):
    chat = app(detached=False)

    slept = await turns(monkeypatch, main_loop(chat), 100)

    assert sum(slept) == pytest.approx(1)
    assert chat.renderer.render_active_area.await_count > 15


@pytest.mark.asyncio
@pytest.mark.parametrize(("terminal", "delay"), [(False, 0.2), (True, 0.01)])
async def test_an_input_that_has_ended_is_looked_at_rarely(
    monkeypatch, terminal, delay
):
    config = SimpleNamespace(get=lambda _key, default=None: default)
    manager = keyboard.InputLoopManager(
        MagicMock(), MagicMock(), MagicMock(), MagicMock(), config
    )
    monkeypatch.setattr(manager, "_check_input_available", AsyncMock(return_value=True))
    monkeypatch.setattr(manager, "_read_input_chunk", AsyncMock(return_value=""))
    monkeypatch.setattr(keyboard.sys, "stdin", SimpleNamespace(isatty=lambda: terminal))
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        manager.running = len(slept) < 3

    monkeypatch.setattr(asyncio, "sleep", sleep)
    manager.running = True

    await manager._input_loop()

    assert slept == [delay] * 3
