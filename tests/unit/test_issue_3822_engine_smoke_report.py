from scripts import engine_smoke


def test_failed_start_reports_unfiltered_tail_after_diagnostics(tmp_path, monkeypatch, capsys):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(engine_smoke, "_state_dir", lambda home: state)
    (state / "agent.log").write_text(
        "\n".join(["discarded oldest", *[f"step {i}" for i in range(40)]]) + "\n",
        encoding="utf-8",
    )
    (state / "other.log").write_text("ERROR early\nINFO continuing café\n", encoding="utf-8")
    stderr = tmp_path / "stderr.txt"
    stderr.write_text("engine detail\n", encoding="utf-8")

    engine_smoke._report(engine_smoke.SmokeFailure("POST /sessions", 503, "timeout"), tmp_path, stderr)
    output = capsys.readouterr().out

    assert "FAILED: POST /sessions\nHTTP status: 503\nbody: timeout" in output
    assert "engine detail" in output
    agent_section, other_section = output.split("--- other.log:", 1)
    assert "discarded oldest" not in agent_section
    assert "step 0\n" in agent_section and "step 39\n" in agent_section
    assert "ERROR early" in other_section
    assert other_section.index("ERROR early") < other_section.index("last 40 lines")
    assert "INFO continuing café" in other_section
    assert other_section.count("ERROR early") == 2


def test_failed_start_handles_empty_and_missing_logs(tmp_path, monkeypatch, capsys):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(engine_smoke, "_state_dir", lambda home: state)
    (state / "empty.log").touch()

    engine_smoke._report(engine_smoke.SmokeFailure("startup"), tmp_path, tmp_path / "missing")
    output = capsys.readouterr().out

    assert "FAILED: startup" in output
    assert "--- empty.log: last 40 lines ---" in output
