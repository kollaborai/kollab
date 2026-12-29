"""Two picture reviews that start together do not share a port (#3651)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2] / "scripts" / "readme_shots" / "ui_stack.py"
)
SPEC = importlib.util.spec_from_file_location("ui_stack_3651", SCRIPT)
ui_stack = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ui_stack
SPEC.loader.exec_module(ui_stack)


def test_a_stack_that_starts_before_the_first_one_listens_gets_other_ports(
    tmp_path, monkeypatch
):
    """No server of either stack listens yet, so all four ports still look free."""
    chosen = []

    def start(_cmd, env, **_):
        url = env.get("KOLLAB_ENGINE_URL")
        if url:  # the web UI: the last program `up` starts
            chosen.append({int(url.rsplit(":", 1)[1]), int(env["KOLLAB_WEBUI_PORT"])})
            raise RuntimeError("far enough")
        return type("Engine", (), {"pid": 0})()

    def build(cmd, **_):
        dist = Path(cmd[-1])
        dist.mkdir()
        (dist / "index.html").write_text("<head></head>")
        return type("Build", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    manifest = tmp_path / "worktree" / ui_stack.STAMPED
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{}")
    monkeypatch.setattr(ui_stack.subprocess, "run", build)
    monkeypatch.setattr(ui_stack.subprocess, "Popen", start)
    monkeypatch.setattr(ui_stack.time, "sleep", lambda _: None)
    monkeypatch.setattr(ui_stack, "private_hub_cmd", lambda _: [])
    monkeypatch.setattr(ui_stack, "sandbox_cmd", lambda: [])
    monkeypatch.setattr(ui_stack, "node_folder", lambda: "/usr/bin")
    monkeypatch.setattr(ui_stack, "match_bundle_version", lambda _: None)

    for name in ("first", "second"):
        args = type(
            "Args",
            (),
            {
                "wt": str(tmp_path / "worktree"),
                "dir": str(tmp_path / name),
                "python": sys.executable,
            },
        )
        try:
            ui_stack.up(args)
        except RuntimeError as stop:
            assert str(stop) == "far enough"

    first, second = chosen
    assert len(first) == len(second) == 2
    assert not first & second
