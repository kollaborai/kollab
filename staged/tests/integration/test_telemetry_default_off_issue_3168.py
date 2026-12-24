from __future__ import annotations

from . import test_telemetry_default_off as telemetry_probe


def test_thread_probe_survives_slow_cli_capture(tmp_path, monkeypatch) -> None:
    cli_entry = "try:\n    cli_main()"
    assert telemetry_probe._CHILD.count(cli_entry) == 1
    slow_child = telemetry_probe._CHILD.replace(
        cli_entry,
        "time.sleep(6)\n" + cli_entry,
        1,
    )
    monkeypatch.setattr(telemetry_probe, "_CHILD", slow_child)

    result = telemetry_probe._run(tmp_path, stub=False, ambient=False, mutate_thread=True)

    assert result["threads_added"] == ["OtelBatchSpanProcessor"]
