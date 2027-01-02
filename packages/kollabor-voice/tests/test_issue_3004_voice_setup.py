"""#3004: a voice setup brings only what the picked engines need, all of it at once, and never starts over."""

import hashlib
import json
import os
import subprocess
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from kollabor_voice import assets, bootstrap, speech_settings
from kollabor_voice.control import manifest
from kollabor_voice.parts import setup_parts
from kollabor_voice.speech_settings import load_speech_preferences, save_speech_preferences


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(speech_settings, "apple_silicon", lambda: True)


@pytest.fixture(autouse=True)
def no_real_home(tmp_path, monkeypatch):
    """No file of the person who runs the tests is reused, and a dropped connection waits for nothing."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in ("HF_HOME", "HF_HUB_CACHE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(assets, "RETRY_PAUSES", (0, 0), raising=False)


# -- what is needed ------------------------------------------------------------------------------


def files(preferences):
    return {key for _, bundles in setup_parts(preferences).values() for key in bundles}


@pytest.mark.parametrize("apple, engine", [(True, "vibevoice"), (False, "kokoro")])
def test_the_voice_that_speaks_by_default(tmp_path, monkeypatch, apple, engine):
    monkeypatch.setattr(speech_settings, "apple_silicon", lambda: apple)
    assert load_speech_preferences(tmp_path)["tts_engine"] == engine


def test_a_picked_kokoro_stays_picked(tmp_path, mac):
    save_speech_preferences({"tts_engine": "kokoro"}, tmp_path)
    assert load_speech_preferences(tmp_path)["tts_engine"] == "kokoro"


def test_a_setup_needs_only_the_picked_engines(tmp_path, mac):
    preferences = load_speech_preferences(tmp_path)
    vibevoice = {"vibevoice-code", "qwen2.5-tokenizer"}
    assert files(preferences) == {"parakeet-v3", "vibevoice", "vibevoice-prompts", *vibevoice}
    assert files({**preferences, "stt_engine": "whisper", "tts_engine": "kokoro"}) == {"whisper-base", "kokoro"}
    own = {**preferences, "vibevoice_model": "/my/model", "vibevoice_prompt": "/my/voice.pt"}
    assert files(own) == {"parakeet-v3", *vibevoice}, "a person's own model and voice are here already"


def test_every_file_of_every_engine_is_pinned(tmp_path, mac):
    preferences = load_speech_preferences(tmp_path)
    for picked in (preferences, {**preferences, "stt_engine": "whisper", "tts_engine": "kokoro"}):
        for runtime, bundles in setup_parts(picked).values():
            if runtime:
                assert runtime["runtime_size"]["installed"] > runtime["runtime_size"]["download"] > 0
                assert runtime["runtime_imports"].startswith(("import ", "from "))
                assert all("==" in pin for pin in runtime["runtime"]), "no package from a branch or an archive"
            for bundle in bundles.values():
                assert bundle["revision"] in bundle["base_url"]
                for item in bundle["files"]:
                    assert item["size"] > 0 and len(bytes.fromhex(item["sha256"])) == 32
    # One voice, the picked one.
    ((voice,),) = [b["files"] for _, bs in setup_parts(preferences).values() for k, b in bs.items() if "prompts" in k]
    assert voice == manifest()["tts"]["vibevoice"]["voices"]["Carter"]


# -- downloads -----------------------------------------------------------------------------------


class Files(BaseHTTPRequestHandler):
    """Serves server.contents. A test holds an answer with before(path), and breaks it off with sending(path, start)."""

    def do_GET(self):
        body = self.server.contents.get(self.path)
        self.server.asked.append((self.path, self.headers.get("Range")))
        self.server.before(self.path)
        if body is None:
            self.send_error(404)
            return
        start = int((self.headers.get("Range") or "bytes=0-").removeprefix("bytes=").rstrip("-"))
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
        self.send_header("Content-Length", str(len(body) - start))
        self.end_headers()
        until = self.server.sending(self.path, start)  # where this answer breaks off
        self.wfile.write(body[start:until])

    def log_message(self, *args):
        pass


@pytest.fixture
def server(monkeypatch):
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Files)
    httpd.daemon_threads = True
    httpd.contents, httpd.asked = {}, []
    httpd.before, httpd.sending = lambda path: None, lambda path, start: None
    httpd.url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def bundle(server, **contents):
    """A pinned bundle that the server has."""
    items = []
    for name, body in contents.items():
        server.contents[f"/{name}"] = body
        items.append({"name": name, "size": len(body), "sha256": hashlib.sha256(body).hexdigest()})
    return {"revision": "r1", "base_url": server.url, "files": items}


def quiet(**_):
    pass


def test_a_dropped_connection_goes_on_where_it_stopped(tmp_path, server):
    body = os.urandom(300_000)
    spec = bundle(server, model=body)
    server.sending = lambda path, start: None if start else 120_000
    folder = assets.ensure_models(tmp_path, quiet, {"ears": spec})["ears"]
    assert (folder / "model").read_bytes() == body
    assert server.asked == [("/model", None), ("/model", "bytes=120000-")]


def test_every_new_byte_gives_a_shaky_connection_new_tries(tmp_path, server):
    body = os.urandom(300_000)
    spec = bundle(server, model=body)
    server.sending = lambda path, start: start + 50_000  # drops six times, and RETRY_PAUSES allows two in a row
    folder = assets.ensure_models(tmp_path, quiet, {"ears": spec})["ears"]
    assert (folder / "model").read_bytes() == body


def test_no_internet_says_so_and_keeps_what_is_here(tmp_path, server):
    spec = bundle(server, model=os.urandom(300_000))
    server.sending = lambda path, start: max(start, 120_000)
    with pytest.raises(RuntimeError, match="The internet connection dropped"):
        assets.ensure_models(tmp_path, quiet, {"ears": spec})
    assert (tmp_path / "models/ears/r1/model.part").stat().st_size == 120_000


def test_a_file_that_is_gone_is_asked_for_once(tmp_path, server):
    spec = bundle(server, model=b"x" * 10)
    server.contents.clear()
    with pytest.raises(RuntimeError, match="could not download"):
        assets.ensure_models(tmp_path, quiet, {"ears": spec})
    assert len(server.asked) == 1


def test_a_damaged_download_starts_over_once(tmp_path, server):
    body = os.urandom(1000)
    spec = bundle(server, model=body)
    partial = tmp_path / "models/ears/r1/model.part"
    partial.parent.mkdir(parents=True)
    partial.write_bytes(b"\0" * 400)  # the first bytes are not this file's
    folder = assets.ensure_models(tmp_path, quiet, {"ears": spec})["ears"]
    assert (folder / "model").read_bytes() == body
    assert [asked for _, asked in server.asked] == ["bytes=400-", None]


def test_a_copy_that_hugging_face_tools_left_is_used(tmp_path, server, monkeypatch):
    body = os.urandom(1000)
    spec = {**bundle(server, good=body, bad=body[::-1]), "hf_cache": "models--org--ears/snapshots/r1"}
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    snapshot = tmp_path / "hub" / spec["hf_cache"]
    snapshot.mkdir(parents=True)
    blob = tmp_path / "hub/blob"
    blob.write_bytes(body)
    (snapshot / "good").symlink_to(blob)
    (snapshot / "bad").write_bytes(b"\0" * 1000)
    folder = assets.ensure_models(tmp_path, quiet, {"ears": spec})["ears"]
    assert not (folder / "good").is_symlink()
    assert (folder / "good").stat().st_ino == blob.stat().st_ino, "it takes no second 2 GB of the disk"
    assert (folder / "bad").read_bytes() == body[::-1]
    assert server.asked == [("/bad", None)]


# -- one setup ------------------------------------------------------------------------------------


def runtime(name):
    return {
        "runtime": [name],
        "runtime_imports": f"import {name}",
        "runtime_size": {"download": 1000, "installed": 5000},
    }


@pytest.fixture
def parts(monkeypatch, server):
    """Three small parts; ensure_runtime is a stand-in that calls installing(name)."""
    spec = {
        "support": (runtime("support"), {}),
        "hearing": (runtime("ears"), {"ears": bundle(server, ears=os.urandom(200_000))}),
        "speaking": (runtime("voice"), {"voice": bundle(server, voice=os.urandom(100_000))}),
    }
    setup = types.SimpleNamespace(spec=spec, installing=lambda name: None)

    def ensure_runtime(root, pins, imports, progress, *_, **__):
        setup.installing(pins[0])
        return Path(root, pins[0], "bin/python")

    monkeypatch.setattr(bootstrap, "setup_parts", lambda preferences: spec)
    monkeypatch.setattr(bootstrap, "ensure_runtime", ensure_runtime)
    return setup


def test_all_packages_come_first_and_a_model_as_soon_as_one_is_done(tmp_path, server, parts):
    together, asked, order = threading.Barrier(3, timeout=20), threading.Event(), []

    def installing(name):
        order.append(name)
        together.wait()  # until all three packages install
        assert name == "ears" or asked.wait(20)  # the others go on while the first model comes

    def before(path):
        order.append(path)
        asked.set()

    parts.installing, server.before = installing, before
    python = bootstrap.install(tmp_path, {}, quiet)
    assert python == tmp_path / "support/bin/python"
    assert (tmp_path / "models/ears/r1/ears").exists() and (tmp_path / "models/voice/r1/voice").exists()
    assert set(order[:3]) == {"support", "ears", "voice"} and order[3] == "/ears", "the biggest model first"


def test_the_models_come_at_the_same_time(tmp_path, server, parts, monkeypatch):
    monkeypatch.setattr(bootstrap, "prepared_runtime_python", lambda root, pins=None: Path("python"))
    together = threading.Barrier(2, timeout=20)
    server.before = lambda path: together.wait()
    bootstrap.install(tmp_path, {}, quiet)
    assert sorted(path for path, _ in server.asked) == ["/ears", "/voice"]


def test_the_steps_count_all_parts_together(tmp_path, server, parts):
    seen, spoken = [], threading.Event()

    def report(**step):
        seen.append(step)
        if step["parts"]["speaking"]["state"] == "ready":
            spoken.set()

    parts.installing = lambda name: name != "support" or spoken.wait(20)
    server.before = lambda path: path == "/voice" or spoken.wait(20)
    bootstrap.install(tmp_path, {}, report)

    total = 200_000 + 100_000 + 3 * 1000
    assert {step["total"] for step in seen} == {total}
    counts = [step["downloaded"] for step in seen]
    assert counts == sorted(counts) and counts[0] < total and counts[-1] == total
    waiting = next(step for step in seen if step["parts"]["speaking"]["state"] == "ready")
    assert waiting["state"] == "downloading"
    assert waiting["detail"] == "Downloading voice, 0.0 of 0.0 GB"
    assert {name: part["state"] for name, part in waiting["parts"].items()} == {
        "support": "installing",
        "hearing": "downloading",
        "speaking": "ready",
    }
    assert waiting["parts"]["speaking"] == {"state": "ready", "downloaded": 101_000, "total": 101_000}


def test_a_new_try_counts_what_is_kept(tmp_path, server, parts):
    ears, voice = server.contents["/ears"], server.contents["/voice"]
    kept = tmp_path / "models/ears/r1/ears.part"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(ears[:150_000])
    here = tmp_path / "models/voice/r1/voice"
    here.parent.mkdir(parents=True)
    here.write_bytes(voice)
    seen = []
    bootstrap.install(tmp_path, {}, lambda **step: seen.append(step))
    assert seen[0]["downloaded"] == 250_000
    assert server.asked == [("/ears", "bytes=150000-")]


def test_nothing_is_reported_when_everything_is_here(tmp_path, server, parts, monkeypatch):
    bootstrap.install(tmp_path, {}, quiet)
    monkeypatch.setattr(bootstrap, "prepared_runtime_python", lambda root, pins=None: Path("python"))
    seen = []
    assert bootstrap.install(tmp_path, {}, lambda **step: seen.append(step))
    assert seen == [], "a warm start does not claim a download"


def test_too_little_space_is_said_before_anything_downloads(tmp_path, server, parts, monkeypatch):
    for _, bundles in parts.spec.values():
        for spec in bundles.values():
            spec["files"][0]["size"] = 2_500_000_000
    monkeypatch.setattr(bootstrap.shutil, "disk_usage", lambda path: types.SimpleNamespace(free=3_000_000_000))
    parts.installing = lambda name: pytest.fail("nothing starts without the space for it")
    with pytest.raises(RuntimeError) as failure:
        bootstrap.install(tmp_path, {}, quiet)
    assert str(failure.value) == (
        "Voice needs 5.0 GB of free space, and this computer has 3.0 GB. Make room, then try again."
    )
    assert server.asked == []


def test_a_model_from_hugging_face_tools_needs_no_space_and_no_download(tmp_path, server, parts, monkeypatch):
    spec = parts.spec["hearing"][1]["ears"]
    spec["hf_cache"] = "models--org--ears/snapshots/r1"
    snapshot = tmp_path / "home/.cache/huggingface/hub" / spec["hf_cache"]
    snapshot.mkdir(parents=True)
    (snapshot / "ears").write_bytes(server.contents["/ears"])
    space = 3 * 5000 + 100_000  # the packages and the other model
    monkeypatch.setattr(bootstrap.shutil, "disk_usage", lambda path: types.SimpleNamespace(free=space))
    seen = []
    bootstrap.install(tmp_path, {}, lambda **step: seen.append(step))
    assert seen[0]["downloaded"] == 200_000
    assert server.asked == [("/voice", None)]


def test_one_broken_part_keeps_what_the_others_brought(tmp_path, server, parts):
    def installing(name):
        if name == "ears":
            raise RuntimeError("no ears")

    parts.installing = installing
    with pytest.raises(RuntimeError, match="no ears"):
        bootstrap.install(tmp_path, {}, quiet)
    assert (tmp_path / "models/ears/r1/ears").exists() and (tmp_path / "models/voice/r1/voice").exists()


# -- packages ------------------------------------------------------------------------------------


def prepared(root, pins):
    folder = root / "runtimes" / hashlib.sha256(json.dumps(pins).encode()).hexdigest()[:16]
    (folder / "bin").mkdir(parents=True)
    (folder / "bin/python").touch()
    (folder / "ready.json").write_text(json.dumps({"requirements": pins}))
    return folder / "bin/python"


def test_a_slow_check_on_a_busy_computer_installs_nothing_again(tmp_path, monkeypatch):
    python = prepared(tmp_path, ["x==1"])
    ran = []

    def run(command, **kwargs):
        ran.append(command)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(bootstrap.subprocess, "run", run)
    assert bootstrap.ensure_runtime(tmp_path, ["x==1"], "import x", lambda *_: None) == python
    assert len(ran) == 1


def test_packages_may_take_as_long_as_the_connection_needs(tmp_path, monkeypatch):
    ran = []

    def run(command, **kwargs):
        ran.append((command, kwargs))
        if "venv" in command:
            Path(command[-1], "bin").mkdir(parents=True)

    monkeypatch.setattr(bootstrap, "find_tool", lambda *_: "/mock/uv")
    monkeypatch.setattr(bootstrap.subprocess, "run", run)
    bootstrap.ensure_runtime(tmp_path, ["x==1"], "import x", lambda *_: None)
    (install,) = [kwargs for command, kwargs in ran if "install" in command]
    assert install.get("timeout") is None, "uv gives up by itself when the network stands still"


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """An engine whose packages are installed. repair: whether the check finds them broken."""
    packages = runtime("ears")
    prepared(tmp_path, packages["runtime"])
    seen = types.SimpleNamespace(checks=0, starts=0, repair=False, error=None)

    def ensure_runtime(root, pins, imports, progress, detail):
        seen.checks += 1
        if seen.repair:
            progress("installing", detail)
            seen.error = None
        return Path("python")

    def start(python):
        seen.starts += 1
        if seen.error:
            raise seen.error
        return "running"

    monkeypatch.setattr(bootstrap, "ensure_runtime", ensure_runtime)
    seen.run = lambda: bootstrap.start_with(tmp_path, packages, start, quiet, "Installing ears")
    return seen


def test_a_start_does_not_wait_for_a_check(engine):
    assert engine.run() == "running"
    assert (engine.starts, engine.checks) == (1, 0)


def test_broken_packages_are_repaired_when_the_engine_does_not_start(engine):
    engine.error, engine.repair = RuntimeError("ModuleNotFoundError: No module named 'ears'"), True
    assert engine.run() == "running"
    assert (engine.starts, engine.checks) == (2, 1)


def test_an_engine_that_fails_with_good_packages_says_why(engine):
    engine.error = RuntimeError("MPS backend out of memory")
    with pytest.raises(RuntimeError, match="out of memory"):
        engine.run()
    assert (engine.starts, engine.checks) == (1, 1)
