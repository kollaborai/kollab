"""#3268: the first voice start gets livekit-server and uv by itself, with neither on the PATH."""

import contextlib
import errno
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from kollabor_voice import assets, bootstrap, control, tools

OFFLINE = "Kollab could not download voice support. Check the internet connection, then try again."
NO_BUILD = "Voice does not run on this computer."

# Stands in for uv: "venv" makes a runtime whose python is this one, "pip install" succeeds.
FAKE_UV = f"""#!/bin/sh
for last; do :; done
[ "$1" = venv ] && /bin/mkdir -p "$last/bin" && /bin/ln -s "{sys.executable}" "$last/bin/python"
/bin/echo "$1 python=$UV_PYTHON_INSTALL_DIR cache=$UV_CACHE_DIR" >> "$HOME/uv-calls"
exit 0
"""


def archive(files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as bundle:
        for name, text in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(text)
            bundle.addfile(entry, io.BytesIO(text.encode()))
    return out.getvalue()


@pytest.fixture
def internet(tmp_path, monkeypatch):
    """Both programs on a local file server, neither on the PATH, and an empty home folder."""
    served = {
        "/server": archive(
            {
                "livekit/1/LICENSE": "licence text",
                "livekit/1/NOTICE": "notice text",
                "livekit/1/bin/livekit-server": "#!/bin/sh\nexit 0\n",
            }
        ),
        "/uv": archive({"uv-build/uvx": "#!/bin/sh\nexit 3\n", "uv-build/uv": FAKE_UV}),
    }
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            body = json.dumps({"token": "anonymous"}).encode() if self.path == "/token" else served[self.path]
            if self.path == "/server" and self.headers["Authorization"] != "Bearer anonymous":
                return self.send_error(401)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body) + web.missing))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    web = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    web.missing = 0  # bytes promised but never sent: the connection drops in the middle
    threading.Thread(target=web.serve_forever, daemon=True).start()
    web.url = f"http://127.0.0.1:{web.server_port}"

    def tool(path, **more):
        build = {
            "url": web.url + path,
            "size": len(served[path]),
            "sha256": hashlib.sha256(served[path]).hexdigest(),
            **more,
        }
        return {"version": "1", "builds": {tools.system(): build}}

    web.pins = {"livekit-server": tool("/server", token=web.url + "/token"), "uv": tool("/uv")}
    web.asked, web.served = asked, served
    monkeypatch.setattr(tools, "manifest", lambda: {"tools": web.pins})
    empty, home = tmp_path / "path", tmp_path / "home"
    empty.mkdir()
    home.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("UV_CACHE_DIR", raising=False)
    monkeypatch.delenv("UV_PYTHON_INSTALL_DIR", raising=False)
    yield web
    web.shutdown()
    web.server_close()


def left_over(root):
    return sorted(p.name for p in root.rglob("*") if p.is_file() and p.name != "lock")


def test_the_first_start_gets_both_programs(internet, tmp_path, monkeypatch):
    monkeypatch.setattr(bootstrap, "RUNTIME_PYTHONS", set())  # as in the Kollab people install, which runs on 3.14
    root = tmp_path / "voice"
    server = Path(tools.ensure_tool("livekit-server", root))
    assert server.is_relative_to(root) and subprocess.run([server]).returncode == 0
    assert server.with_name("LICENSE").read_text() == "licence text"
    assert server.with_name("NOTICE").read_text() == "notice text"

    steps = []
    python = bootstrap.ensure_runtime(root, ["speech==1"], "pass", lambda state, _: steps.append(state))
    assert steps == ["installing"] and python.is_relative_to(root)
    assert json.loads((python.parents[1] / "ready.json").read_text()) == {"requirements": ["speech==1"]}
    # Kollab's own uv keeps the Python it downloads and its cache in Kollab's folder too.
    calls = (tmp_path / "home/uv-calls").read_text().splitlines()
    where = f"python={root}/tools/python cache={root}/tools/uv-cache"
    assert calls == ["--version python= cache=", f"venv {where}", f"pip {where}"]
    assert [p.name for p in (tmp_path / "home").iterdir()] == ["uv-calls"]


def test_an_installed_copy_is_used_again(internet, tmp_path):
    first = tools.ensure_tool("livekit-server", tmp_path / "voice")
    asked = list(internet.asked)
    assert tools.ensure_tool("livekit-server", tmp_path / "voice") == first
    assert tools.find_tool("livekit-server", tmp_path / "voice") == first
    assert internet.asked == asked


def test_programs_on_the_path_come_first(internet, tmp_path):
    for name in ("livekit-server", "uv"):
        program = tmp_path / "path" / name
        program.write_text("#!/bin/sh\nexit 0\n")
        program.chmod(0o755)
        assert tools.ensure_tool(name, tmp_path / "voice") == str(program)
    assert internet.asked == [] and not (tmp_path / "voice").exists()


def test_a_wrong_checksum_leaves_nothing_behind(internet, tmp_path):
    internet.pins["uv"]["builds"][tools.system()]["sha256"] = "0" * 64
    with pytest.raises(RuntimeError, match=re.escape(OFFLINE)):
        tools.ensure_tool("uv", tmp_path / "voice")
    assert left_over(tmp_path / "voice") == []


def test_an_interrupted_download_starts_cleanly_the_next_time(internet, tmp_path):
    good = internet.served["/uv"]
    internet.served["/uv"], internet.missing = good[: len(good) // 2], len(good) - len(good) // 2
    with pytest.raises(RuntimeError, match=re.escape(OFFLINE)):
        tools.ensure_tool("uv", tmp_path / "voice")
    assert left_over(tmp_path / "voice") == []
    internet.served["/uv"], internet.missing = good, 0
    assert Path(tools.ensure_tool("uv", tmp_path / "voice")).is_file()


def test_no_network_is_said_in_plain_words(internet, tmp_path):
    internet.shutdown()
    internet.server_close()
    for name in ("livekit-server", "uv"):
        with pytest.raises(RuntimeError, match=re.escape(OFFLINE)):
            tools.ensure_tool(name, tmp_path / "voice")
    assert left_over(tmp_path / "voice") == []


def test_a_full_disk_is_not_blamed_on_the_network(internet, tmp_path, monkeypatch):
    def full(*_):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(tools, "download", full)
    with pytest.raises(RuntimeError, match="disk of this computer is full"):
        tools.ensure_tool("uv", tmp_path / "voice")


def test_a_system_without_a_build_downloads_nothing(internet, tmp_path, monkeypatch):
    monkeypatch.setattr(tools.platform, "machine", lambda: "riscv64")
    with pytest.raises(RuntimeError, match=re.escape(NO_BUILD)):
        tools.ensure_tool("uv", tmp_path / "voice")
    assert internet.asked == []


def test_a_build_that_cannot_run_here_is_not_kept(internet, tmp_path):
    body = internet.served["/uv"] = archive({"uv": "#!/bin/sh\nexit 1\n"})
    internet.pins["uv"]["builds"][tools.system()].update(size=len(body), sha256=hashlib.sha256(body).hexdigest())
    with pytest.raises(RuntimeError, match=re.escape(NO_BUILD)):
        tools.ensure_tool("uv", tmp_path / "voice")
    assert left_over(tmp_path / "voice") == []


def test_two_starts_at_once_download_once(internet, tmp_path):
    found = []
    starts = [
        threading.Thread(target=lambda: found.append(tools.ensure_tool("uv", tmp_path / "voice"))) for _ in range(4)
    ]
    for start in starts:
        start.start()
    for start in starts:
        start.join()
    assert len(set(found)) == 1 and len(found) == 4 and internet.asked == ["/uv"]


def test_turning_voice_off_ends_the_download(internet, tmp_path):
    with pytest.raises(InterruptedError):
        tools.ensure_tool("uv", tmp_path / "voice", wanted=lambda: False)
    assert left_over(tmp_path / "voice") == []


def test_cancelled_before_start_does_not_download(internet, tmp_path):
    with pytest.raises(InterruptedError):
        tools.ensure_tool("uv", tmp_path / "voice", wanted=lambda: False)
    assert internet.asked == []
    assert left_over(tmp_path / "voice") == []


def test_a_missing_program_is_logged_with_the_places_searched(internet, tmp_path, caplog):
    tools.ensure_tool("uv", tmp_path / "voice")
    (line,) = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert "uv" in line and str(tmp_path / "path") in line and str(tmp_path / "voice") in line


def test_a_failed_package_install_never_shows_the_command(internet, tmp_path, monkeypatch):
    internet.served["/uv"] = body = archive({"uv": '#!/bin/sh\n[ "$1" = --version ]\n'})
    internet.pins["uv"]["builds"][tools.system()].update(size=len(body), sha256=hashlib.sha256(body).hexdigest())
    packages = {"runtime": ["speech==1"], "runtime_imports": "", "runtime_size": {"download": 1, "installed": 1}}
    monkeypatch.setattr(bootstrap, "setup_parts", lambda preferences: {"support": (packages, {})})
    monkeypatch.setattr(sys, "argv", ["bootstrap", "--root", str(tmp_path / "voice")])
    with contextlib.suppress(subprocess.SubprocessError):
        bootstrap.main()
    shown = json.loads((tmp_path / "voice/setup.json").read_text())
    assert shown["state"] == "error"
    assert shown["detail"] == (
        "Voice setup failed: Kollab could not install voice support. Check the internet connection, then try again."
    )


def test_the_pinned_builds_cover_every_system_voice_runs_on():
    for name, tool in control.manifest()["tools"].items():
        assert set(tool["builds"]) == {"darwin-arm64", "linux-arm64", "linux-x86_64"}, name
        for build in tool["builds"].values():
            assert build["url"].startswith("https://") and build["size"] > 1_000_000
            assert re.fullmatch(r"[0-9a-f]{64}", build["sha256"])


def test_a_token_never_follows_a_redirect(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(assets.urllib.request, "urlopen", lambda request, **_: seen.append(request) or 1 / 0)
    item = {"name": "x", "size": 1, "sha256": ""}
    with pytest.raises(ZeroDivisionError):
        assets.download("https://a/b", tmp_path / "x", item, lambda *_: None, {"Authorization": "Bearer t"})
    assert "Authorization" not in seen[0].headers and seen[0].unredirected_hdrs == {"Authorization": "Bearer t"}
