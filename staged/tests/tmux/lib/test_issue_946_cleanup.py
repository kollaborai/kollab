import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cleanup_hub import cleanup_test_hub, project_socket_key


class CleanupTestHubTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.project = self.home / "project"
        self.home.mkdir()
        self.project.mkdir()
        self.socket_root = self.base / "sockets"
        self.key = project_socket_key(self.project)
        self.socket_dir = self.socket_root / self.key
        self.socket_dir.mkdir(parents=True)
        self.presence = self.socket_dir / "presence"
        self.presence.mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def record(self, name, sock, pid=4321, token="old-process"):
        path = self.presence / f"{name}.json"
        path.write_text(json.dumps({"socket_path": str(sock), "pid": pid, "start_token": token}))
        return path

    def bind_socket(self, path):
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(path))
        sock.close()

    def cleanup(self):
        return cleanup_test_hub(self.home, self.project, self.socket_root)

    def test_macos_missing_process_does_not_authorize_socket_removal(self):
        import psutil

        sock = self.socket_dir / "gone.sock"
        self.bind_socket(sock)
        record = self.record("gone", sock)
        with patch("cleanup_hub.sys.platform", "darwin"), patch(
            "psutil.Process", side_effect=psutil.NoSuchProcess(4321)
        ) as process:
            self.assertFalse(self.cleanup())
            process.assert_not_called()
        self.assertTrue(sock.exists())
        self.assertTrue(record.exists())

    def test_preserves_stale_socket_and_presence_directory(self):
        sock = self.socket_dir / "agent.sock"
        self.bind_socket(sock)
        record = self.record("agent", sock)
        self.assertFalse(self.cleanup())
        self.assertTrue(sock.exists())
        self.assertTrue(record.exists())

    def test_preserves_unrelated_live_socket(self):
        other = self.socket_root / "foreign"
        other.mkdir()
        sock = other / "agent.sock"
        self.bind_socket(sock)
        self.record("agent", sock)
        self.assertFalse(self.cleanup())
        self.assertTrue(sock.exists())

    def test_preserves_symlink_socket(self):
        sock = self.socket_dir / "agent.sock"
        target = self.base / "foreign.sock"
        self.bind_socket(target)
        sock.symlink_to(target)
        self.record("agent", sock)
        self.assertFalse(self.cleanup())
        self.assertTrue(sock.is_symlink())
        self.assertTrue(target.exists())

    def test_preserves_records_reached_through_symlinked_home_parent(self):
        project_name = (
            str(self.project.resolve()).replace("/", "_").replace("\\", "_").lstrip("_")
        )
        external_presence = self.base / "external" / "projects" / project_name / "hub" / "presence"
        external_presence.mkdir(parents=True)
        sock = self.socket_dir / "gone.sock"
        record = external_presence / "stale.json"
        record.write_text(
            json.dumps(
                {"socket_path": str(sock), "pid": 4321, "start_token": "old-process"}
            )
        )
        (self.home / ".kollab").symlink_to(self.base / "external", target_is_directory=True)

        cleanup_test_hub(self.home, self.project, self.socket_root)
        self.assertTrue(record.exists(), "cleanup followed a symlinked HOME parent")

    def test_rejects_path_traversal(self):
        sock = self.socket_root / "foreign" / "agent.sock"
        sock.parent.mkdir()
        self.bind_socket(sock)
        self.record("agent", self.socket_dir / ".." / "foreign" / "agent.sock")
        self.assertFalse(self.cleanup())
        self.assertTrue(sock.exists())

    def test_preserves_live_owner_and_malformed_record(self):
        sock = self.socket_dir / "live.sock"
        self.bind_socket(sock)
        self.record("live", sock, pid=os.getpid())
        (self.presence / "bad.json").write_text("{")
        self.assertFalse(self.cleanup())
        self.assertTrue(sock.exists())
        self.assertTrue((self.presence / "bad.json").exists())

    def test_preserves_socket_when_pid_has_been_reused(self):
        sock = self.socket_dir / "reused.sock"
        self.bind_socket(sock)
        record = self.record("reused", sock, pid=os.getpid(), token="old-process")
        with patch.object(Path, "read_text", side_effect=AssertionError("identity probe")):
            self.assertFalse(self.cleanup())
        self.assertTrue(sock.exists())
        self.assertTrue(record.exists())

    def test_missing_socket_does_not_discard_presence_evidence(self):
        record = self.record("gone", self.socket_dir / "gone.sock")
        self.assertFalse(self.cleanup())
        self.assertTrue(record.exists())

    def test_uncertain_process_identity_and_interrupted_cleanup_preserve_evidence(self):
        sock = self.socket_dir / "uncertain.sock"
        self.bind_socket(sock)
        self.record("uncertain", sock)
        self.assertFalse(self.cleanup())
        self.assertTrue(sock.exists())
        self.assertTrue((self.presence / "uncertain.json").exists())

    def test_unlink_interruption_preserves_record(self):
        sock = self.socket_dir / "interrupted.sock"
        self.bind_socket(sock)
        record = self.record("interrupted", sock)
        with patch("pathlib.Path.unlink", side_effect=OSError("interrupted")) as unlink:
            self.assertFalse(self.cleanup())
            unlink.assert_not_called()
        self.assertTrue(sock.exists())
        self.assertTrue(record.exists())


if __name__ == "__main__":
    unittest.main()
