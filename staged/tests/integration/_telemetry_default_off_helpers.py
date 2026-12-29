"""Shared W0 no-op facade used before importing real producers in child probes."""

from typing import Any

NOOP_FACADE_SOURCE = r"""
import sys, types
m = types.ModuleType("kollabor_telemetry")
class _Noop:
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def add(self, *args, **kwargs): return None
    def record(self, *args, **kwargs): return None
def _noop(*args, **kwargs): return _Noop()
m.enabled = lambda: False
m.span = m.start_span = m.counter = m.histogram = m.flush_and_shutdown = _noop
sys.modules["kollabor_telemetry"] = m
"""


def run_paired_observation(tmp_path, source: str, *, ambient: bool) -> tuple[Any, Any]:
    """Run one real producer scenario with and without the facade stub."""
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    results = []
    for label, stub in (("normal", False), ("stub", True)):
        home = tmp_path / f"{label}-{'ambient' if ambient else 'clean'}"
        home.mkdir()
        env = {
            key: os.environ[key]
            for key in ("PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "TMPDIR", "LANG", "LC_ALL")
            if key in os.environ
        }
        env.update(
            {
                "HOME": str(home),
                "USERPROFILE": str(home),
                "PYTHONPATH": os.pathsep.join([str(Path.cwd()), *sys.path]),
                "PYTHONNOUSERSITE": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
                "KOLLAB_NO_KEYRING": "1",
            }
        )
        ambient_values = {
            "TRACEPARENT": "00-11111111111111111111111111111111-2222222222222222-01",
            "TRACESTATE": "vendor=value",
            "BAGGAGE": "tenant=fixture",
            "OTEL_EXPORTER_OTLP_HEADERS": "x-fixture=value",
        }
        for key in ambient_values:
            env.pop(key, None)
        if ambient:
            env.update(ambient_values)
        assert not set(env).intersection(
            {
                "OPENAI_API_KEY",
                "ANTHROPIC_API_KEY",
                "GEMINI_API_KEY",
                "GH_TOKEN",
                "GITHUB_TOKEN",
                "KOLLAB_TELEMETRY",
                "OTEL_EXPORTER_OTLP_ENDPOINT",
            }
        )
        prelude = NOOP_FACADE_SOURCE if stub else ""
        proc = subprocess.run(
            [sys.executable, "-c", prelude + source],
            cwd=Path.cwd(),
            env=env,
            text=True,
            capture_output=True,
            timeout=20,
        )
        marker = "__W0_OBSERVATION__"
        payload = next((line[len(marker) :] for line in proc.stdout.splitlines() if line.startswith(marker)), None)
        assert proc.returncode == 0 and payload is not None, (
            f"{label} producer subprocess failed: rc={proc.returncode}; "
            f"stdout={proc.stdout[-1500:]}; stderr={proc.stderr[-2500:]}"
        )
        results.append(json.loads(payload))
    return results[0], results[1]
