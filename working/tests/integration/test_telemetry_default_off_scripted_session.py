"""Paired integrated scripted-session proof for the W0 default-off contract."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ._telemetry_default_off_helpers import NOOP_FACADE_SOURCE

FIXTURE = Path(__file__).with_name("_telemetry_default_off_scripted_session_fixture.py")
MARKER = "__W0_OBSERVATION__"
SOCKET_SKIP_ENV = "KOLLAB_W0_ALLOW_SANDBOX_SOCKET_SKIP"
AMBIENT = {
    "TRACEPARENT": "00-11111111111111111111111111111111-2222222222222222-01",
    "TRACESTATE": "vendor=value",
    "BAGGAGE": "tenant=fixture",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "https://collector.invalid",
    "OTEL_EXPORTER_OTLP_HEADERS": "x-fixture=value",
    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "true",
}


def _run(tmp_path: Path, *, stub: bool, ambient: bool) -> dict:
    home = tmp_path / f"{'ambient' if ambient else 'clean'}-{'stub' if stub else 'normal'}"
    home.mkdir()
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL") if key in os.environ}
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "PYTHONPATH": os.pathsep.join([str(Path.cwd()), *sys.path]),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    for name in AMBIENT:
        env.pop(name, None)
    if ambient:
        env.update(AMBIENT)
    source = FIXTURE.read_text(encoding="utf-8")
    prelude = NOOP_FACADE_SOURCE if stub else ""
    command = prelude + "\n__file__ = " + repr(str(FIXTURE)) + "\nexec(compile(" + repr(source) + ", __file__, 'exec'))"
    process = subprocess.run(
        [sys.executable, "-c", command], cwd=Path.cwd(), env=env, text=True, capture_output=True, timeout=30
    )
    payload = next((line[len(MARKER) :] for line in process.stdout.splitlines() if line.startswith(MARKER)), None)
    assert process.returncode == 0 and payload is not None, (
        f"{('stub' if stub else 'normal')} session failed: rc={process.returncode}; "
        f"stdout={process.stdout[-2000:]}; stderr={process.stderr[-3000:]}"
    )
    result = json.loads(payload)
    if "socket_bind_blocked" in result:
        assert os.environ.get(SOCKET_SKIP_ENV) == "1", (
            "the scripted session must bind its Unix socket; set "
            f"{SOCKET_SKIP_ENV}=1 only for a locally sandbox-blocked run"
        )
        pytest.skip(f"local sandbox denied Unix socket bind: {result['socket_bind_blocked']}")
    return result


def _assert_no_otel_keys(value) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            assert "otel" not in str(key).lower(), f"unexpected telemetry key {key!r}"
            _assert_no_otel_keys(item)
    elif isinstance(value, list):
        for item in value:
            _assert_no_otel_keys(item)


@pytest.mark.parametrize("ambient", [False, True], ids=["clean", "ambient-otel-and-trace"])
def test_integrated_scripted_session_matches_noop_facade(tmp_path: Path, ambient: bool) -> None:
    normal = _run(tmp_path, stub=False, ambient=ambient)
    stub = _run(tmp_path, stub=True, ambient=ambient)

    assert normal == stub
    assert len(normal["socket"]) == 3
    assert [frame["action"] for frame in normal["socket"]] == ["message", "message", "turn_end"]
    assert set(normal["socket"][0]) == {
        "id",
        "type",
        "action",
        "from_agent",
        "from_identity",
        "to",
        "content",
        "scope",
        "timestamp",
        "metadata",
        "force",
        "thread_id",
        "reply_to",
    }
    assert set(normal["socket"][2]) == {
        "action",
        "thread_id",
        "reply_to",
        "from_identity",
        "turn_end",
    }
    assert len(normal["mailbox"]) == 2
    assert len(normal["provider"]) == 1
    assert normal["provider"][0]["body"]["messages"][0]["content"] == "agent-alpha asks agent-beta"
    assert normal["provider"][0]["headers"] == {}
    assert normal["rpc"]["method"] == "session.complete"
    assert len(normal["relay"]) == 1
    for name in ("socket", "mailbox", "provider", "rpc", "relay", "mcp_tools", "mcp_result"):
        _assert_no_otel_keys(normal[name])
    assert normal["mcp_tools"] == [
        {
            "name": "synthetic_echo",
            "description": "Return the supplied fixture payload",
            "inputSchema": {"type": "object", "properties": {"nested": {"type": "object"}}, "required": ["nested"]},
        }
    ]
    assert normal["mcp_result"] == {
        "content": [
            {
                "type": "text",
                "text": '{"count": 7, "label": "mcp-child-payload"}',
            }
        ],
        "isError": False,
    }
    expected_child_env = {
        name: None
        for name in (
            "TRACEPARENT",
            "TRACESTATE",
            "BAGGAGE",
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_HEADERS",
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
        )
    }
    expected_child_env["W0_CHILD_VALUE"] = "synthetic-child-value"
    if ambient:
        expected_child_env.update(AMBIENT)
    assert normal["child"] == {
        "success": True,
        "exit_code": 0,
        "stdout": expected_child_env,
        "stderr": "",
    }
