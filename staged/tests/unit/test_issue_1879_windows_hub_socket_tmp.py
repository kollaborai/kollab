"""Use the platform temp directory for Windows unit hub sockets."""

import tempfile
from contextlib import suppress
from types import SimpleNamespace

from tests.unit import conftest


def test_private_hub_socket_folder_uses_system_temp_dir_on_windows(
    tmp_path, monkeypatch
):
    requested_dirs = []
    folder = tmp_path / "kh-test"

    def fake_mkdtemp(*, dir=None, prefix=""):
        requested_dirs.append(dir)
        return str(folder)

    monkeypatch.setattr(tempfile, "mkdtemp", fake_mkdtemp)
    monkeypatch.setattr(conftest, "os", SimpleNamespace(name="nt"), raising=False)

    fixture = conftest._private_hub_socket_folder.__wrapped__(monkeypatch)
    try:
        next(fixture)
        assert requested_dirs == [None]
    finally:
        with suppress(StopIteration):
            next(fixture)
