"""Real provider HTTP captures for the telemetry default-off contract."""

from __future__ import annotations

import json
import os

import httpx
import pytest

from kollabor_ai.providers.models import OpenAIConfig
from kollabor_ai.providers.openai_provider import OpenAIProvider
from ._telemetry_default_off_helpers import run_paired_observation


_PROVIDER_OBSERVER = r'''import asyncio, json
import httpx
import openai
from kollabor_ai.providers.models import OpenAIConfig
from kollabor_ai.providers.openai_provider import OpenAIProvider
seen = []
def capture(request):
    headers = {k.lower(): v for k, v in request.headers.items() if k.lower() != "authorization"}
    if "user-agent" in headers: headers["user-agent"] = headers["user-agent"].split(" ", 1)[0]
    headers.pop("x-request-id", None)
    seen.append({"method": request.method, "path": request.url.path, "headers": headers,
                 "body": json.loads(request.content)})
    return httpx.Response(200, json={"id":"chatcmpl-test", "object":"chat.completion", "created":1,
      "model":"gpt-test", "choices":[{"index":0,"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}],
      "usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2}})
original = openai.AsyncOpenAI
def factory(**kwargs):
    kwargs["http_client"] = httpx.AsyncClient(transport=httpx.MockTransport(capture))
    return original(**kwargs)
openai.AsyncOpenAI = factory
async def main():
    provider = OpenAIProvider(OpenAIConfig(api_key="sk-test-only", model="gpt-test", base_url="https://provider.invalid/v1"))
    await provider.initialize()
    try:
        result = await provider.call([{"role":"user","content":"hello"}])
        assert result.content[0].text == "ok" and len(seen) == 1
    finally: await provider.shutdown()
    print("__W0_OBSERVATION__" + json.dumps(seen, sort_keys=True))
asyncio.run(main())
'''


@pytest.mark.parametrize("ambient", [False, True], ids=["clean-env", "ambient-env"])
def test_provider_actual_request_matches_stub_subprocess(tmp_path, ambient):
    normal, stub = run_paired_observation(tmp_path, _PROVIDER_OBSERVER, ambient=ambient)
    assert normal == stub
    assert not {"traceparent", "tracestate", "baggage"}.intersection(normal[0]["headers"])
    assert len(normal) == 1
    assert normal[0]["method"] == "POST"
    assert normal[0]["path"].endswith("/chat/completions")
    assert normal[0]["body"]["messages"] == [{"role": "user", "content": "hello"}]
    assert not {"traceparent", "tracestate", "baggage"}.intersection(normal[0]["headers"])


AMBIENT_ENV = {
    "TRACEPARENT": "00-11111111111111111111111111111111-2222222222222222-01",
    "TRACESTATE": "vendor=value",
    "BAGGAGE": "user.id=synthetic-user",
    "OTEL_EXPORTER_OTLP_HEADERS": "x-test-header=synthetic-value",
}
TRACE_ENV = tuple(AMBIENT_ENV)


@pytest.mark.asyncio
@pytest.mark.parametrize("ambient", [False, True], ids=["clean-env", "ambient-env"])
async def test_openai_provider_http_request_has_no_trace_headers(monkeypatch, ambient):
    """Capture the SDK's real HTTP request instead of inspecting a mock call."""
    _set_ambient(monkeypatch, ambient)

    captured: list[httpx.Request] = []

    def capture(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 1,
                "model": "gpt-test",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    import openai

    original = openai.AsyncOpenAI

    def client_factory(**kwargs):
        kwargs["http_client"] = httpx.AsyncClient(transport=httpx.MockTransport(capture))
        return original(**kwargs)

    monkeypatch.setattr(openai, "AsyncOpenAI", client_factory)
    provider = OpenAIProvider(
        OpenAIConfig(api_key="sk-test-only", model="gpt-test", base_url="https://provider.invalid/v1")
    )
    await provider.initialize()
    try:
        result = await provider.call([{"role": "user", "content": "hello"}])
        assert result.content[0].text == "ok"
        assert len(captured) == 1
        request = captured[0]
        assert request.method == "POST"
        assert request.url.path.endswith("/chat/completions")
        assert json.loads(request.content)["messages"] == [{"role": "user", "content": "hello"}]
        for name in ("traceparent", "tracestate", "baggage"):
            assert name not in request.headers
    finally:
        await provider.shutdown()


@pytest.mark.parametrize("ambient", [False, True], ids=["clean-env", "ambient-env"])
def test_detached_child_builder_passes_observed_environment(monkeypatch, ambient):
    """Capture the environment passed by Kollab's production spawn builder."""
    import kollabor.daemon as daemon
    from kollabor_config import proc_ctl

    _set_synthetic_parent(monkeypatch, ambient)

    observed = {}

    class Child:
        pid = 4321

    def capture(argv, **kwargs):
        observed["argv"] = argv
        observed.update(kwargs)
        return Child()

    monkeypatch.setattr(proc_ctl, "start_child", capture)
    parent = dict(os.environ)
    assert daemon.spawn_detached_child(["kollab", "--help"]) == 4321
    assert set(observed["env"]) == set(parent) | {daemon.DETACHED_CHILD_ENV}
    assert observed["env"][daemon.DETACHED_CHILD_ENV] == "1"
    assert {name: observed["env"].get(name) for name in TRACE_ENV} == {name: parent.get(name) for name in TRACE_ENV}


def _set_ambient(monkeypatch, ambient):
    if ambient:
        for name, value in AMBIENT_ENV.items():
            monkeypatch.setenv(name, value)
    else:
        for name in TRACE_ENV:
            monkeypatch.delenv(name, raising=False)


def _set_synthetic_parent(monkeypatch, ambient):
    parent = {"PATH": "/bin:/usr/bin", "HOME": "/tmp/telemetry-test-home", "APP_MARKER": "synthetic"}
    if ambient:
        parent.update(AMBIENT_ENV)
    monkeypatch.setattr(os, "environ", parent)


def test_child_environment_assertion_rejects_injected_extra(monkeypatch):
    """Keep the exact env assertion sensitive to an unexpected child variable."""
    import kollabor.daemon as daemon
    from kollabor_config import proc_ctl

    class Child:
        pid = 4321

    observed = {}

    def capture(argv, **kwargs):
        kwargs["env"]["OTEL_TEST_INJECTED"] = "synthetic"
        observed.update(kwargs)
        return Child()

    monkeypatch.setattr(proc_ctl, "start_child", capture)
    _set_synthetic_parent(monkeypatch, False)
    parent = dict(os.environ)
    daemon.spawn_detached_child(["kollab", "--help"])
    with pytest.raises(AssertionError):
        assert observed["env"] == {**parent, daemon.DETACHED_CHILD_ENV: "1"}


@pytest.mark.parametrize("ambient", [False, True], ids=["clean-env", "ambient-env"])
def test_org_launcher_builder_passes_observed_environment(monkeypatch, tmp_path, ambient):
    """Capture the actual Popen call made by the hub org launcher."""
    import plugins.hub.org_launcher as org_launcher

    _set_ambient(monkeypatch, ambient)
    observed = {}

    class Child:
        pid = 4322

    def capture(argv, **kwargs):
        observed.update(kwargs)
        return Child()

    monkeypatch.setattr(org_launcher.subprocess, "Popen", capture)
    launcher = org_launcher.OrgLauncher.__new__(org_launcher.OrgLauncher)
    launcher.project_dir = tmp_path
    launcher._launch_agent("synthetic-agent", "synthetic brief")
    parent = dict(os.environ)
    assert set(observed["env"]) == set(parent) | {"KOLLAB_LAUNCH_BRIEF"}
    assert observed["env"]["KOLLAB_LAUNCH_BRIEF"] == "synthetic brief"
    assert {name: observed["env"].get(name) for name in TRACE_ENV} == {name: parent.get(name) for name in TRACE_ENV}
