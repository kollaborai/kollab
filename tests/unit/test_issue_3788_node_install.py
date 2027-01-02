"""Private Node runtime installation uses only a local archive server."""
import hashlib
import io
import platform
import tarfile
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from kollabor.llm import node_runtime as runtime


@pytest.fixture
def archive_server(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for name, content in (("bin/node", b"#!/bin/sh\necho v24.24.0\n"), ("bin/npm", b"#!/bin/sh\n")):
            info = tarfile.TarInfo("node-v24.24.0-linux-x64/" + name)
            info.mode = 0o755
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    body = data.getvalue()
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(runtime, "_NODE_BASE_URL", f"http://127.0.0.1:{server.server_port}", raising=False)
    monkeypatch.setattr(
        runtime, "_NODE_CHECKSUMS", {"node-v24.24.0-linux-x64.tar.gz": hashlib.sha256(body).hexdigest()}, raising=False
    )
    yield tmp_path, requests, server
    server.shutdown()
    thread.join()
    server.server_close()


def test_install_find_and_repeat(archive_server):
    home, requests, _ = archive_server
    node = runtime.install_node()
    assert node == str(home / ".local/share/kollab/node/v24.24.0/bin/node")
    assert runtime.find_node(search_path="", home=home, fixed_dirs=()) == node
    assert runtime.find_npm(node, search_path="") == str(Path(node).parent / "npm")
    assert runtime.install_node() == node
    assert len(requests) == 1
    assert runtime.find_node(search_path="", home=home, fixed_dirs=()) == node


@pytest.mark.parametrize("script", ["#!/bin/sh\nexit 127\n", "#!/bin/sh\necho v16.0.0\n", None])
def test_a_damaged_copy_is_replaced(archive_server, script):
    home, requests, _ = archive_server
    node = home / ".local/share/kollab/node/v24.24.0/bin/node"
    node.parent.mkdir(parents=True)
    if script:
        node.write_text(script)
        node.chmod(0o755)

    assert runtime.install_node() == str(node)

    assert runtime.find_node(search_path="", home=home, fixed_dirs=()) == str(node)
    assert len(requests) == 1
    left = sorted(entry.name for entry in (home / ".local/share/kollab/node").iterdir())
    assert left == [".install.lock", "v24.24.0"]


def test_cached_node_with_nonzero_version_exit_is_replaced(archive_server):
    home, requests, _ = archive_server
    node = home / ".local/share/kollab/node/v24.24.0/bin/node"
    node.parent.mkdir(parents=True)
    node.write_text("#!/bin/sh\necho v24.24.0\nexit 127\n")
    node.chmod(0o755)

    assert runtime.install_node() == str(node)
    assert len(requests) == 1
    assert runtime.find_node(search_path="", home=home, fixed_dirs=()) == str(node)


def test_system_node_wins(archive_server, tmp_path):
    home, _, _ = archive_server
    runtime.install_node()
    system = tmp_path / "system"
    system.mkdir()
    node = system / "node"
    node.write_text("#!/bin/sh\necho v20.0.0\n")
    node.chmod(0o755)
    assert runtime.find_node(search_path=str(system), home=home, fixed_dirs=()) == str(node)


def test_checksum_failure_leaves_no_target(archive_server, monkeypatch):
    home, _, _ = archive_server
    monkeypatch.setitem(runtime._NODE_CHECKSUMS, "node-v24.24.0-linux-x64.tar.gz", "0" * 64)
    with pytest.raises(runtime.NodeInstallError) as exc:
        runtime.install_node()
    assert exc.value.reason == "checksum"
    assert not (home / ".local/share/kollab/node/v24.24.0").exists()
    assert not list((home / ".local/share/kollab/node").glob(".tmp-*"))


@pytest.mark.parametrize("script", ["#!/bin/sh\nexit 127\n", "#!/bin/sh\necho v16.0.0\n"])
def test_node_that_cannot_be_used_is_not_installed(archive_server, monkeypatch, script):
    home, _, _ = archive_server
    unpack = tarfile.TarFile.extractall

    def broken(self, path=".", **kwargs):
        unpack(self, path, **kwargs)
        node = next(Path(path).glob("*/bin/node"))
        node.write_text(script)

    monkeypatch.setattr(tarfile.TarFile, "extractall", broken)
    with pytest.raises(runtime.NodeInstallError) as exc:
        runtime.install_node()
    assert exc.value.reason == "unsupported"
    assert [entry.name for entry in (home / ".local/share/kollab/node").iterdir()] == [".install.lock"]


def test_offline(archive_server):
    home, _, server = archive_server
    server.shutdown()
    server.server_close()
    with pytest.raises(runtime.NodeInstallError) as exc:
        runtime.install_node()
    assert exc.value.reason == "offline"
    assert not (home / ".local/share/kollab/node/v24.24.0").exists()


def test_unsupported(archive_server, monkeypatch):
    _, requests, _ = archive_server
    monkeypatch.setattr(platform, "machine", lambda: "unknown")
    with pytest.raises(runtime.NodeInstallError) as exc:
        runtime.install_node()
    assert exc.value.reason == "unsupported"
    assert not requests


def test_concurrent_installs_download_once(archive_server):
    _, requests, _ = archive_server
    with ThreadPoolExecutor(max_workers=2) as pool:
        nodes = list(pool.map(lambda _: runtime.install_node(), range(2)))
    assert nodes[0] == nodes[1]
    assert len(requests) == 1


def test_windows_archive_layout(monkeypatch, tmp_path):
    import zipfile
    from types import SimpleNamespace

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(platform, "system", lambda: "Windows")
    monkeypatch.setattr(platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(
        runtime.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="v24.24.0"),
    )
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        # The official node-v24.24.0-win-x64.zip has 2,460 entries, all below this one folder, like the tar.gz files.
        archive.writestr("node-v24.24.0-win-x64/node.exe", "#!/bin/sh\necho v24.24.0\n")
        archive.writestr("node-v24.24.0-win-x64/npm.cmd", "@echo off\n")
    body = data.getvalue()
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(runtime, "_NODE_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setitem(
        runtime._NODE_CHECKSUMS,
        "node-v24.24.0-win-x64.zip",
        hashlib.sha256(body).hexdigest(),
    )
    try:
        node = runtime.install_node()
        assert node == str(tmp_path / ".local/share/kollab/node/v24.24.0/node.exe")
        assert runtime.find_node(search_path="", home=tmp_path, fixed_dirs=()) == node
        assert runtime.find_npm(node, search_path="") == str(Path(node).parent / "npm.cmd")
        assert len(requests) == 1
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
