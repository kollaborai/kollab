import importlib
import sys
from pathlib import Path

from kollabor_config.hub_paths import hub_socket_root


def test_dev_cli_uses_selected_hub_root_after_presence_import(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "stable")
    from plugins.hub import presence

    monkeypatch.delattr(presence, "SOCKET_DIR_ROOT")
    importlib.reload(presence)
    import kollabor_cli_main
    from kollabor import service
    from plugins.hub import halt_runtime

    monkeypatch.setattr(
        kollabor_cli_main, "package_dir", Path(__file__).resolve().parents[2]
    )
    monkeypatch.setattr(halt_runtime, "capture_entry", lambda: None)
    monkeypatch.setattr(halt_runtime, "boot_check", lambda: None)
    monkeypatch.setattr(presence, "secure_socket_dir", lambda path, **_kwargs: Path(path))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    monkeypatch.setattr(sys, "argv", ["kollab", "service", "status"])
    seen = []
    monkeypatch.setattr(
        service,
        "main",
        lambda _args: seen.append(
            (presence.SOCKET_DIR_ROOT, hub_socket_root(), presence.get_socket_dir())
        )
        or 0,
    )

    assert kollabor_cli_main.cli_main() == 0
    assert seen[0][0] == seen[0][1], seen[0]
    assert seen[0][2].is_relative_to(seen[0][1]), seen[0]
