"""Conservative cleanup for Hub sockets owned by an isolated tmux test."""

import hashlib
import json
import stat
import sys
from pathlib import Path


def _project_name(project_root: Path) -> str:
    return str(project_root.resolve()).replace("/", "_").replace("\\", "_").lstrip("_")


def project_socket_key(project_root: Path) -> str:
    return hashlib.sha256(_project_name(project_root).encode()).hexdigest()[:12]


def process_start_token(pid: int) -> str | bool | None:
    """Return a kernel-derived process identity, or None when it is unreadable."""
    if sys.platform.startswith("linux"):
        try:
            stat_line = Path(f"/proc/{int(pid)}/stat").read_text(encoding="ascii")
        except FileNotFoundError:
            return False
        except OSError:
            return None
        try:
            ticks = stat_line.rpartition(")")[2].split()[19]
            boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
            return f"linux:{boot_id}:{ticks}"
        except (OSError, IndexError, ValueError):
            return None
    try:
        import psutil

        process = psutil.Process(pid)
        if sys.platform == "win32":
            return f"win32:{process.create_time()!r}"
        if sys.platform == "darwin" or sys.platform.startswith("netbsd"):
            return repr(process._proc.create_time(monotonic=True))
    except ImportError:
        return None
    except psutil.NoSuchProcess:
        return False
    except (OSError, AttributeError, ValueError):
        return None
    except psutil.Error:
        return None
    return None


def _record_paths(home: Path, project_root: Path, socket_dir: Path) -> list[Path]:
    paths = [home / ".kollab" / "projects" / _project_name(project_root) / "hub" / "presence"]
    paths.append(socket_dir / "presence")
    return paths


def _owned_socket_path(value: object, socket_dir: Path) -> Path | None:
    if not isinstance(value, str):
        return None
    candidate = Path(value)
    if not candidate.is_absolute() or candidate.parent != socket_dir or candidate.name in ("", ".", ".."):
        return None
    try:
        root_info = socket_dir.lstat()
    except OSError:
        return None
    if not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode):
        return None
    try:
        socket_info = candidate.lstat()
    except FileNotFoundError:
        return candidate
    except OSError:
        return None
    if stat.S_ISLNK(socket_info.st_mode) or not stat.S_ISSOCK(socket_info.st_mode):
        return None
    return candidate


def _has_symlink_component(path: Path, boundary: Path) -> bool:
    try:
        parts = path.relative_to(boundary).parts
    except ValueError:
        return True
    current = boundary
    for part in parts:
        current /= part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            return False
        except OSError:
            return True
        if stat.S_ISLNK(mode):
            return True
    return False


def cleanup_test_hub(home: Path, project_root: Path, socket_root: Path) -> bool:
    """Remove only dead test-owned sockets; leave uncertain records for diagnosis."""
    uncertain = False
    home = Path(home)
    try:
        home_info = home.lstat()
        if not stat.S_ISDIR(home_info.st_mode) or stat.S_ISLNK(home_info.st_mode):
            return False
    except OSError:
        return False
    home = home.resolve()
    project_root = Path(project_root).resolve()
    socket_root = Path(socket_root)
    socket_dir = socket_root / project_socket_key(project_root)
    try:
        root_info = socket_root.lstat()
        if not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode):
            return False
    except FileNotFoundError:
        return True
    except OSError:
        return False

    for directory in _record_paths(home, project_root, socket_dir):
        try:
            boundary = home if directory.is_relative_to(home) else socket_root
            if _has_symlink_component(directory, boundary):
                uncertain = True
                continue
            if not directory.is_dir():
                continue
            records = list(directory.glob("*.json"))
        except OSError:
            uncertain = True
            continue
        for record in records:
            try:
                if record.is_symlink() or not record.is_file():
                    uncertain = True
                    continue
                data = json.loads(record.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    uncertain = True
                    continue
                pid = data.get("pid")
                token = data.get("start_token")
                if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
                    uncertain = True
                    continue
                if not isinstance(token, str) or not token:
                    uncertain = True
                    continue
                sock = _owned_socket_path(data.get("socket_path"), socket_dir)
                if sock is None:
                    uncertain = True
                    continue
                current = process_start_token(pid)
                # Only an absent PID proves the recorded owner has exited. A
                # different token means the PID was reused by a live process.
                if current is not False:
                    uncertain = True
                    continue
                if sock.exists() or sock.is_symlink():
                    sock.unlink()
                record.unlink()
            except (OSError, ValueError, TypeError):
                # A failed or interrupted cleanup retains the presence evidence.
                uncertain = True
                continue

    try:
        socket_info = socket_dir.lstat()
        if not stat.S_ISDIR(socket_info.st_mode) or stat.S_ISLNK(socket_info.st_mode):
            return False
    except FileNotFoundError:
        return not uncertain
    except OSError:
        return False
    try:
        presence_dir = socket_dir / "presence"
        try:
            presence_info = presence_dir.lstat()
            if stat.S_ISDIR(presence_info.st_mode) and not stat.S_ISLNK(presence_info.st_mode):
                presence_dir.rmdir()
        except FileNotFoundError:
            pass
        socket_dir.rmdir()
    except FileNotFoundError:
        pass
    except OSError:
        uncertain = True
    return not uncertain


if __name__ == "__main__":
    sys.exit(0 if cleanup_test_hub(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])) else 1)
