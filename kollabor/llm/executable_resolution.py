"""Shared, non-blocking capture of the desktop user's interactive PATH."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import threading

_LOCK = threading.Lock()
_KEY: tuple[str, ...] | None = None
_PATH = ""
_COMPLETE = False
_EVENT = threading.Event()
_GENERATION = 0
_BEGIN = "__KOLLAB_PATH_BEGIN__"
_END = "__KOLLAB_PATH_END__"


def _capture_path(shell: str) -> str | None:
    """Read only PATH from one bounded shell, ignoring startup output."""
    command = "printf '\\n__KOLLAB_PATH_BEGIN__%s__KOLLAB_PATH_END__\\n' \"$PATH\""
    args = [shell, "-ilc" if os.path.basename(shell) in ("zsh", "bash", "fish") else "-lc", command]
    try:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, start_new_session=True,
                                   cwd=os.path.expanduser("~"))
        try:
            output, _ = process.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            return None
    except OSError:
        return None
    if process.returncode:
        return None
    text = output.decode(errors="replace")
    start = text.rfind(_BEGIN)
    end = text.find(_END, start + len(_BEGIN)) if start >= 0 else -1
    return text[start + len(_BEGIN):end] if end >= 0 else None


def _refresh(key: tuple[str, ...], generation: int, event: threading.Event) -> None:
    global _PATH, _COMPLETE
    try:
        captured = _capture_path(key[0])
        with _LOCK:
            if generation == _GENERATION and key == _KEY:
                if captured is not None:
                    _PATH = captured
                _COMPLETE = captured is not None and _path_is_complete(captured) and _path_is_complete(key[2])
    finally:
        event.set()


def _path_is_complete(path: str) -> bool:
    # An empty PATH is a valid captured value. Empty components inside a
    # nonempty PATH mean the current directory and are deliberately rejected.
    return path == "" or all(entry and os.path.isabs(entry) for entry in path.split(os.pathsep))


def invalidate() -> None:
    """Forget PATH after an install, retry, or environment change."""
    global _KEY, _PATH, _COMPLETE, _EVENT, _GENERATION
    with _LOCK:
        current = (os.environ.get("SHELL") or "/bin/sh", os.environ.get("HOME", ""),
                   os.environ.get("PATH", ""), os.environ.get("ZDOTDIR", ""),
                   os.environ.get("XDG_CONFIG_HOME", ""))
        if _KEY == current:
            if not _EVENT.is_set():
                return  # A single capture is already resolving this environment.
            _GENERATION += 1
            _COMPLETE, _EVENT = False, threading.Event()
            threading.Thread(target=_refresh, args=(current, _GENERATION, _EVENT), daemon=True).start()
            return
        _GENERATION += 1
        _KEY, _PATH, _COMPLETE, _EVENT = None, "", False, threading.Event()


def search_path() -> str:
    """Return the best known PATH immediately, starting one capture per environment."""
    global _KEY, _PATH, _COMPLETE, _EVENT, _GENERATION
    inherited = os.environ.get("PATH", "")
    if sys.platform == "win32":
        return inherited
    shell = os.environ.get("SHELL") or "/bin/sh"
    key = (shell, os.environ.get("HOME", ""), inherited, os.environ.get("ZDOTDIR", ""),
           os.environ.get("XDG_CONFIG_HOME", ""))
    with _LOCK:
        if key != _KEY:
            _GENERATION += 1
            _KEY, _PATH, _COMPLETE, _EVENT = key, "", False, threading.Event()
            threading.Thread(target=_refresh, args=(key, _GENERATION, _EVENT), daemon=True).start()
        captured = _PATH
    entries = [part for part in (captured + os.pathsep + inherited).split(os.pathsep)
               if part and os.path.isabs(part) and os.path.isdir(part)]
    return os.pathsep.join(dict.fromkeys(entries))


def capture_complete() -> bool:
    if sys.platform == "win32":
        return True
    with _LOCK:
        return _COMPLETE


def wait_for_capture(timeout: float) -> bool:
    with _LOCK:
        event = _EVENT
    return event.wait(timeout)


def which(name: str) -> str:
    return shutil.which(name, path=search_path()) or ""
