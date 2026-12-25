"""Concurrent secret saves must not bypass explicit replacement (#2357)."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor

from kollabor_ai.profile_manager import _keyring_get
from kollabor_config.file_lock import locked_file as real_locked_file
from kollabor_plugins import cli
from kollabor_plugins.packages import files_sha256, secret_key


def test_concurrent_saves_only_accept_one_value_without_replace(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    home = tmp_path / ".kollab"
    root = home / "plugins" / "demo"
    root.mkdir(parents=True)
    (root / "kollab-plugin.json").write_text(json.dumps({"id": "demo"}))
    record = {
        "enabled": True,
        "enabled_path": "/bin",
        "granted": ["secret:TOKEN"],
        "files_sha256": files_sha256(root),
    }
    (home / "plugins.json").write_text(json.dumps({"plugins": {"demo": record}, "dev": {}}))

    lock_entry = threading.Barrier(2)

    def synchronized_lock(path, mode="a+", *, private=False):
        lock_entry.wait(timeout=5)
        return real_locked_file(path, mode, private=private)

    monkeypatch.setattr(cli, "locked_file", synchronized_lock, raising=False)

    class Inputs:
        def __init__(self):
            self._values = iter(("first\n", "second\n"))
            self._lock = threading.Lock()

        def isatty(self):
            return False

        def readline(self):
            with self._lock:
                return next(self._values)

    monkeypatch.setattr("sys.stdin", Inputs())

    def save():
        try:
            return cli.main(["secret", "demo", "TOKEN"])
        except ValueError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: save(), range(2)))

    assert sorted(type(result).__name__ for result in results) == ["ValueError", "int"]
    assert _keyring_get(secret_key("demo", "TOKEN")) in {"first", "second"}
