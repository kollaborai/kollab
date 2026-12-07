"""Regression for folder validation in async agent-definition routes (#2077)."""

import asyncio
import threading

import pytest
from kollabor_engine.routes import agents


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route", "body"),
    [
        (agents.put_agent_prompt, {"text": "updated"}),
        (agents.put_agent_definition, {"description": "updated"}),
    ],
)
async def test_agent_definition_folder_validation_keeps_loop_responsive(
    monkeypatch, tmp_path, route, body
):
    loop = asyncio.get_running_loop()
    canary = threading.Event()
    observed = []
    source = tmp_path / "source"
    source.mkdir()
    (source / "system_prompt.md").write_text("source", encoding="utf-8")

    def slow_presence(*_args, **_kwargs):
        observed.append(canary.is_set())
        threading.Event().wait(0.08)
        return str(tmp_path)

    monkeypatch.setattr(agents, "folder_or_400", slow_presence)
    monkeypatch.setattr(
        agents,
        "_resolved_agent",
        lambda *_: ("worker", source, "bundled", tmp_path, None),
    )
    monkeypatch.setattr(agents, "_copy_agent_definition", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(agents, "_atomic_agent_write", lambda *_args, **_kwargs: None)
    body.update(scope="project", workspace=str(tmp_path))
    loop.call_later(0.01, canary.set)

    await route("worker", body)

    assert observed and all(observed), "agent definition folder validation blocked event-loop callbacks"
