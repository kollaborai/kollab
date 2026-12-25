import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cleanup_hub import cleanup_test_hub, project_socket_key


class MissingBootIdCleanupTests(unittest.TestCase):
    def test_unreadable_boot_id_preserves_live_owner_state(self):
        with tempfile.TemporaryDirectory() as temporary, tempfile.TemporaryDirectory(
            prefix="kr-"
        ) as socket_temporary:
            root = Path(temporary)
            home = root / "home"
            project = home / "project"
            project.mkdir(parents=True)
            socket_root = Path(socket_temporary)
            socket_dir = socket_root / project_socket_key(project)
            (socket_dir / "presence").mkdir(parents=True)
            sock_path = socket_dir / "owner.sock"
            owner = socket.socket(socket.AF_UNIX)
            owner.bind(str(sock_path))
            record_dir = (
                home
                / ".kollab"
                / "projects"
                / str(project.resolve()).replace("/", "_").replace("\\", "_").lstrip("_")
                / "hub"
                / "presence"
            )
            record_dir.mkdir(parents=True)
            record = record_dir / "owner.json"
            record.write_text(
                json.dumps(
                    {
                        "pid": os.getpid(),
                        "start_token": "recorded-token",
                        "socket_path": str(sock_path),
                    }
                ),
                encoding="utf-8",
            )
            read_text = Path.read_text

            def without_boot_id(path, *args, **kwargs):
                if str(path) == "/proc/sys/kernel/random/boot_id":
                    raise FileNotFoundError(str(path))
                return read_text(path, *args, **kwargs)

            try:
                with patch.object(Path, "read_text", without_boot_id):
                    result = cleanup_test_hub(home, project, socket_root)
                self.assertFalse(result, "uncertain process identity must be reported")
                self.assertTrue(sock_path.exists(), "live owner's socket must be preserved")
                self.assertTrue(record.exists(), "live owner's presence record must be preserved")
            finally:
                owner.close()
