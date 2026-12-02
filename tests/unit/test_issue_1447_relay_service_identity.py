"""Relay service ownership must follow the selected runtime channel (#1447)."""

import pytest

from plugins.hub import relay_selfhost


@pytest.mark.parametrize("channel", ["stable", "dev"])
def test_relay_uninstall_cannot_remove_the_other_channels_unit(tmp_path, monkeypatch, channel):
    from kollabor import service

    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", channel)
    monkeypatch.setattr(service, "has_systemd", lambda: True)
    removed = []
    monkeypatch.setattr(service, "uninstall_systemd", lambda name: removed.append(name) or True)
    assert relay_selfhost.main([
        "--domain", "example.test", "--state-dir", str(tmp_path), "--uninstall",
    ]) == 0
    suffix = "-dev" if channel == "dev" else ""
    assert removed == [f"kollab-relay{suffix}-example.test"]


def test_generated_dev_relay_unit_retains_its_channel(tmp_path, monkeypatch):
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    settings = relay_selfhost.settings_from(relay_selfhost.build_parser().parse_args([
        "--domain", "example.test", "--state-dir", str(tmp_path),
    ]))
    unit = relay_selfhost.systemd_unit(settings)
    assert "kollab-relay-dev-example.test.service" in unit
    assert "Environment=KOLLAB_RUNTIME_CHANNEL=dev" in unit.splitlines()
    assert f"--state-dir {tmp_path}" in unit
