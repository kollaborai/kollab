"""Detached singleton launcher; installs audio support outside the host runtime."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from functools import partial
from pathlib import Path

from . import file_lock
from .assets import ensure_models, kept, same_size, shared_copy, verified
from .control import SetupWanted, atomic_json, end_setup_processes, manifest, prepare_root, service_root
from .module_runtime import isolated_env, module_command
from .parts import model_parts, setup_parts
from .speech_settings import load_speech_preferences
from .tools import ensure_tool, find_tool

RUNTIME_PYTHONS = {(3, 12), (3, 13)}  # the versions the pinned packages are built for
GB = 1_000_000_000
# How many things a setup brings at the same time. The three package sets go first, and a model takes the place of each
# one that is done: a model file takes nearly the whole connection, and packages still have to be unpacked and checked.
AT_ONCE = 3


def ensure_runtime(
    root,
    pins,
    imports,
    progress,
    detail="Installing voice support (first time only, a few minutes)",
):
    """Install and verify a pinned, isolated runtime. One process at a time; the others wait for it."""
    signature = hashlib.sha256(json.dumps(pins).encode()).hexdigest()[:16]
    (root / "runtimes").mkdir(exist_ok=True)
    with file_lock.locked_file(root / "runtimes" / f"{signature}.lock"):
        return _ensure_runtime(root, root / "runtimes" / signature, pins, imports, progress, detail)


def _ensure_runtime(root, runtime, pins, imports, progress, detail):
    python = runtime / "bin/python"
    marker = runtime / "ready.json"
    probe = [str(python), "-I", "-c", imports]
    child_env = isolated_env(os.environ)
    ready = False
    if marker.exists() and python.exists():
        try:
            if json.loads(marker.read_text()).get("requirements") == pins:
                subprocess.run(probe, check=True, timeout=60, env=child_env)
                ready = True
        except subprocess.TimeoutExpired:
            ready = True  # a busy computer. Installing everything again would only make it busier.
        except (ValueError, OSError, subprocess.SubprocessError):
            pass  # A marker is not proof of a working environment.
    if not ready:
        progress("installing", detail)
        uv = find_tool("uv", root)
        interpreter = sys.executable
        if sys.version_info[:2] not in RUNTIME_PYTHONS:
            uv = uv or ensure_tool("uv", root)
            interpreter = "3.12"
        child_env = {"UV_HTTP_RETRIES": "10", **child_env}  # a connection that drops for a moment ends nothing
        if uv and Path(uv).is_relative_to(root):
            # Kollab's own uv keeps the Python it gets, and its cache, in Kollab's folder.
            child_env = {
                "UV_PYTHON_INSTALL_DIR": str(root / "tools/python"),
                "UV_CACHE_DIR": str(root / "tools/uv-cache"),
                **child_env,
            }
        repair_existing = python.exists()
        if not python.exists():
            cmd = (
                [uv, "venv", "--python", interpreter, str(runtime)]
                if uv
                else [sys.executable, "-I", "-m", "venv", str(runtime)]
            )
            subprocess.run(cmd, check=True, timeout=180, env=child_env)
        cmd = (
            [uv, "pip", "install", "--python", str(python), *pins]
            if uv
            else [str(python), "-I", "-m", "pip", "install", *pins]
        )
        if repair_existing:
            cmd.append("--reinstall" if uv else "--force-reinstall")
        # No time limit: these downloads share a slow connection with the models, and uv ends one that stands still.
        subprocess.run(cmd, check=True, env=child_env)
        subprocess.run(probe, check=True, timeout=600, env=child_env)  # the first import compiles every module
        atomic_json(marker, {"requirements": pins})
    return python


def prepared_runtime_python(root=None, pins=None):
    """The interpreter of a runtime (the service's by default) if its setup finished for these pins, else None.

    Same signature/marker rule as ensure_runtime, without installing anything.
    """
    pins = pins or manifest()["runtime"]
    signature = hashlib.sha256(json.dumps(pins).encode()).hexdigest()[:16]
    runtime = (root or service_root()) / "runtimes" / signature
    python = runtime / "bin/python"
    try:
        ready = json.loads((runtime / "ready.json").read_text())
    except (ValueError, OSError):
        return None
    return python if ready.get("requirements") == pins and python.exists() else None


def room_python(root=None):
    """The interpreter for a talk's room. A computer that neither hears nor speaks has a smaller one (#904)."""
    return prepared_runtime_python(root) or prepared_runtime_python(root, manifest()["room"]["runtime"])


def room_parts(root: Path) -> dict:
    """What a room needs while another computer hears and speaks. All of voice has it, too."""
    return {"support": (manifest() if prepared_runtime_python(root) else manifest()["room"], {})}


def start_with(root: Path, packages: dict, start, progress, detail: str):
    """start(python) with an engine's packages, after installing them when they are missing.

    Checking them takes as long as a start, so that waits for a reason: when the start fails, they are checked, and
    if they had to be repaired it starts once more.
    """
    installed = []

    def step(state, detail):
        installed.append(state)
        progress(state=state, detail=detail)

    def ensure():
        return ensure_runtime(root, packages["runtime"], packages["runtime_imports"], step, detail)

    python = prepared_runtime_python(root, packages["runtime"])
    if python is None:
        return start(ensure())
    try:
        return start(python)
    except Exception:
        python = ensure()
        if not installed:
            raise
        return start(python)


class Setup:
    """Parts of voice (parts.py), brought onto this computer all at the same time (#3004)."""

    def __init__(self, root: Path, parts: dict, by_size: bool = False):
        """by_size: only a look at what is here, fast enough for every second. It reads no model and changes no file."""
        self.root, self.space = root, 0  # space: the bytes of the disk that the missing things take
        self.by_size = by_size
        self.jobs, self.failed = {}, set()  # a job is (part, name)
        self.size, self.here = {}, {}  # job -> {file: bytes}, all of them and those on this computer
        for part, (packages, bundles) in parts.items():
            if packages:
                self.add_packages(part, packages)
            for key, bundle in bundles.items():
                self.add_files(part, key, bundle)
        self.missing = self.here != self.size

    def add_packages(self, part: str, packages: dict) -> None:
        pins, size, job = packages["runtime"], packages["runtime_size"], (part, "packages")
        ready = prepared_runtime_python(self.root, pins) is not None
        self.size[job] = {"": size["download"]}
        self.here[job] = {"": size["download"] if ready else 0}
        self.space += 0 if ready else size["installed"]
        if part == "support" or not ready:  # an engine checks its own packages when it loads
            self.jobs[job] = partial(ensure_runtime, self.root, pins, packages["runtime_imports"], lambda *_: None)

    def add_files(self, part: str, key: str, bundle: dict) -> None:
        job, folder = (part, key), self.root / "models" / key / bundle["revision"]
        items = {f"{key} / {item['name']}": item for item in bundle["files"]}  # the names ensure_models reports
        self.size[job] = {name: item["size"] for name, item in items.items()}
        self.here[job] = {}
        here = same_size if self.by_size else verified
        for name, item in items.items():
            shared = shared_copy(bundle, item, here)
            if shared and self.by_size:
                self.here[job][name] = item["size"]  # ensure_models takes it from there
            elif shared:
                destination = folder / item["name"]
                if kept(destination, item) == item["size"]:
                    self.here[job][name] = item["size"]
                    continue
                try:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    os.link(shared.resolve(), destination)
                except OSError:
                    self.here[job][name] = 0
                else:
                    self.here[job][name] = item["size"]
            else:
                self.here[job][name] = kept(folder / item["name"], item, here)
        self.space += sum(self.size[job].values()) - sum(self.here[job].values())
        if self.here[job] != self.size[job]:

            def progress(*, detail, downloaded=None, **_):
                if downloaded is not None:
                    self.here[job][detail] = downloaded

            self.jobs[job] = partial(ensure_models, self.root, progress, {key: bundle})

    def bring(self, job):
        try:
            result = self.jobs[job]()
        except BaseException:
            self.failed.add(job)
            raise
        self.here[job] = self.size[job]  # also what needed no download
        return result

    def step(self, running) -> dict:
        """What setup.json says while these jobs run: all parts together, and each one."""

        def summary(jobs):
            busy = [name for part, name in jobs if (part, name) in running]
            state = "installing" if busy == ["packages"] * len(busy) else "downloading"
            if not busy:
                state = "error" if self.failed.intersection(jobs) else "ready"
            return {
                "state": state,
                "downloaded": sum(sum(self.here[job].values()) for job in jobs),
                "total": sum(sum(self.size[job].values()) for job in jobs),
            }

        everything = summary(list(self.size))
        done, total = (f"{everything[key] / GB:.1f}" for key in ("downloaded", "total"))
        downloading = everything["state"] == "downloading"
        return {
            **everything,
            "detail": f"Downloading voice, {done} of {total} GB" if downloading else "Installing voice support",
            "parts": {part: summary([job for job in self.size if job[0] == part]) for part, _ in self.size},
        }

    def run(self, report) -> Path:
        free = shutil.disk_usage(self.root).free
        if free < self.space:
            raise RuntimeError(
                f"Voice needs {self.space / GB:.1f} GB of free space, and this computer has {free / GB:.1f} GB. "
                "Make room, then try again."
            )
        if self.missing:
            report(**self.step(set(self.jobs)))
        order = sorted(self.jobs, key=lambda job: (job[1] != "packages", -sum(self.size[job].values())))
        with ThreadPoolExecutor(AT_ONCE) as pool:
            futures = {pool.submit(self.bring, job): job for job in order}
            running = set(futures)
            while running:
                running = wait(running, timeout=0.5).not_done
                if self.missing:
                    report(**self.step({futures[future] for future in running}))
        results = {job: future.result() for future, job in futures.items()}  # raises what went wrong first
        return results["support", "packages"]


def install(root: Path, preferences: dict, report) -> Path:
    """Bring what is missing. report(**step) gets what setup.json says meanwhile. Returns the service's Python."""
    parts = setup_parts(preferences)
    setup = Setup(root, parts, by_size=True)  # the service compares the content of each model when it loads it
    return (Setup(root, parts) if setup.missing else setup).run(report)


def end_when_unwanted(root: Path, seconds: float) -> None:
    """Cancel leaves no installer running, unless another chat still waits for the same setup (#2975)."""
    wanted = SetupWanted(root, seconds)
    while wanted():
        time.sleep(0.5)
    (root / "setup.json").unlink(missing_ok=True)
    end_setup_processes()


def readable(exc: Exception) -> str:
    """What went wrong, for the person."""
    if isinstance(exc, subprocess.SubprocessError):  # its text is the command; service.log has the output
        return "Kollab could not install voice support. Check the internet connection, then try again."
    return str(exc)


def bring(root: Path, model: str) -> None:
    """Bring one model while the voice that is here goes on (#3638). Changes no setting. Prints what failed.

    "room" is no model, but what a talk needs here when another computer hears and speaks (#904).
    """
    preferences = load_speech_preferences(root)
    try:
        if model == "room":
            parts = room_parts(root)
        else:
            parts = {"support": setup_parts(preferences)["support"], model: model_parts(preferences)[model]}
        Setup(root, parts).run(lambda **_: None)
    except Exception as exc:
        print(json.dumps({"error": readable(exc)}), flush=True)
        raise SystemExit(1) from exc


def main() -> None:
    # client.launch refuses off POSIX too: the service serves on AF_UNIX, and on Windows os.execve
    # starts a new process, which would drop the setup lock taken below (#268).
    if os.name != "posix":
        raise SystemExit("The local voice service currently requires macOS or Linux")
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=service_root())
    parser.add_argument("--while-wanted", type=float)
    parser.add_argument("--bring")
    args = parser.parse_args()
    root = args.root
    prepare_root(root)
    if args.bring:
        return bring(root, args.bring)
    lock = (root / "service.lock").open("a+")
    if not file_lock.try_lock(lock.fileno()):
        return  # The current owner performs setup and owns audio.

    def report(**step):
        atomic_json(root / "setup.json", {**step, "pid": os.getpid(), "updated_at": time.time()})

    if args.while_wanted:
        threading.Thread(target=end_when_unwanted, args=(root, args.while_wanted), daemon=True).start()
    try:
        python = install(root, load_speech_preferences(root), report)
        report(state="starting", detail="Starting shared voice service")
        # The lock survives exec. No second setup or daemon can race this one.
        os.set_inheritable(lock.fileno(), True)
        os.execve(
            str(python),
            module_command(
                python,
                "kollabor_voice.service",
                "--root",
                root,
                "--lock-fd",
                lock.fileno(),
                *(["--while-wanted", args.while_wanted] if args.while_wanted else []),
            ),
            isolated_env(os.environ),
        )
    except Exception as exc:
        report(state="error", detail=f"Voice setup failed: {readable(exc)}")
        raise


if __name__ == "__main__":
    main()
