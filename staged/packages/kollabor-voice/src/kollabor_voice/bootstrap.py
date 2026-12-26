"""Detached singleton launcher; installs audio support outside the host runtime."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import file_lock
from .control import SetupWanted, atomic_json, end_setup_processes, manifest, prepare_root, service_root
from .module_runtime import isolated_env, module_command
from .tools import ensure_tool, find_tool

RUNTIME_PYTHONS = {(3, 12), (3, 13)}  # the versions the pinned packages are built for


def ensure_runtime(
    root,
    pins,
    imports,
    progress,
    detail="Installing voice support (first time only, a few minutes)",
):
    """Install and verify a pinned, isolated runtime; caller serializes setup."""
    signature = hashlib.sha256(json.dumps(pins).encode()).hexdigest()[:16]
    runtime = root / "runtimes" / signature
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
        except (ValueError, OSError, subprocess.SubprocessError):
            pass  # A marker is not proof of a working environment.
    if not ready:
        progress("installing", detail)
        runtime.parent.mkdir(exist_ok=True)
        uv = find_tool("uv", root)
        interpreter = sys.executable
        if sys.version_info[:2] not in RUNTIME_PYTHONS:
            uv = uv or ensure_tool("uv", root)
            interpreter = "3.12"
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
        subprocess.run(cmd, check=True, timeout=900, env=child_env)
        subprocess.run(
            [str(python), "-I", "-c", imports],
            check=True,
            timeout=90,
            env=child_env,
        )
        atomic_json(marker, {"requirements": pins})
    return python


def prepared_runtime_python(root=None):
    """The service runtime's interpreter if setup finished for the current pins, else None.

    Same signature/marker rule as ensure_runtime, without installing anything.
    """
    pins = manifest()["runtime"]
    signature = hashlib.sha256(json.dumps(pins).encode()).hexdigest()[:16]
    runtime = (root or service_root()) / "runtimes" / signature
    python = runtime / "bin/python"
    try:
        ready = json.loads((runtime / "ready.json").read_text())
    except (ValueError, OSError):
        return None
    return python if ready.get("requirements") == pins and python.exists() else None


def end_when_unwanted(root: Path, seconds: float) -> None:
    """Cancel leaves no installer running, unless another chat still waits for the same setup (#2975)."""
    wanted = SetupWanted(root, seconds)
    while wanted():
        time.sleep(0.5)
    (root / "setup.json").unlink(missing_ok=True)
    end_setup_processes()


def main() -> None:
    # client.launch refuses off POSIX too: the service serves on AF_UNIX, and on Windows os.execve
    # starts a new process, which would drop the setup lock taken below (#268).
    if os.name != "posix":
        raise SystemExit("The local voice service currently requires macOS or Linux")
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=service_root())
    parser.add_argument("--while-wanted", type=float)
    args = parser.parse_args()
    root = args.root
    prepare_root(root)
    lock = (root / "service.lock").open("a+")
    if not file_lock.try_lock(lock.fileno()):
        return  # The current owner performs setup and owns audio.

    def progress(state, detail):
        atomic_json(
            root / "setup.json",
            {
                "state": state,
                "detail": detail,
                "pid": os.getpid(),
                "updated_at": time.time(),
            },
        )

    if args.while_wanted:
        threading.Thread(target=end_when_unwanted, args=(root, args.while_wanted), daemon=True).start()
    try:
        pins = manifest()["runtime"]
        python = ensure_runtime(
            root,
            pins,
            "import faster_whisper, kokoro_onnx, sounddevice, numpy, livekit.rtc, "
            "livekit.agents, livekit.plugins.silero, livekit.local_inference",
            progress,
        )
        progress("starting", "Starting shared voice service")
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
        reason = str(exc)
        if isinstance(exc, subprocess.SubprocessError):  # its text is the command; service.log has the output
            reason = "Kollab could not install voice support. Check the internet connection, then try again."
        progress("error", f"Voice setup failed: {reason}")
        raise


if __name__ == "__main__":
    main()
