"""Read-only Hub state check before discarding an isolated tmux test HOME."""

import hashlib
import os
import stat
import sys
from pathlib import Path


def _project_name(project_root: Path) -> str:
    return str(project_root.resolve()).replace("/", "_").replace("\\", "_").lstrip("_")


def project_socket_key(project_root: Path) -> str:
    return hashlib.sha256(_project_name(project_root).encode()).hexdigest()[:12]


def _directory_exists(path: Path) -> bool | None:
    """Return None for an uncertain path, checking ancestors before following them."""
    if not path.is_absolute() or ".." in path.parts:
        return None
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            return False
        except OSError:
            return None
        # lstat sees symlinks (including dangling links) as non-directories.
        if not stat.S_ISDIR(mode):
            return None
    return True


def cleanup_test_hub(
    home: Path, project_root: Path, socket_root: Path, *, private: bool = False
) -> bool:
    """Allow HOME disposal only when no Hub state remains in either location.

    Presence records are evidence, not deletion authority. Process shutdown owns
    socket removal; leftover shared sockets, records and even empty runtime
    directories require inspection. This helper never modifies the filesystem.
    """
    home, project_root, socket_root = Path(home), Path(project_root), Path(socket_root)
    if _directory_exists(home) is not True:
        return False
    if project_root != home / "project" or _directory_exists(project_root) is not True:
        return False
    # Source mode stores state under HOME/.kollab-dev/.kollab while installed
    # mode uses HOME/.kollab. Preserve either namespace without reading records.
    config_dirs = (home / ".kollab", home / ".kollab-dev" / ".kollab")
    for config_dir in config_dirs:
        # Keep all project evidence in this HOME, including records for a spec
        # that explicitly selected a different project. Do not parse records.
        if _directory_exists(config_dir / "projects") is not False:
            return False
        # Global-mode Hub records live outside the project-scoped state tree too.
        if _directory_exists(config_dir / "hub") is not False:
            return False

    if private:
        if socket_root.parent != Path(os.path.realpath("/tmp")) or not socket_root.name.startswith(
            ("kollab-tmux-hs-", "kollab-tmux-hs.")
        ):
            return False
        exists = _directory_exists(socket_root)
        if exists is None:
            return False
        if not exists:
            return True
        try:
            return not any(socket_root.iterdir())
        except OSError:
            return False

    # Source and installed runtimes use separate socket roots. The runner passes
    # a physical /tmp path so macOS /tmp symlinks cannot turn absence into unknown.
    socket_key = project_socket_key(project_root)
    socket_roots = (socket_root, socket_root.with_name(f"{socket_root.name}-dev"))
    return all(
        _directory_exists(socket_root / socket_key) is False
        for socket_root in socket_roots
    )


if __name__ == "__main__":
    sys.exit(
        0
        if cleanup_test_hub(
            Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]),
            private=sys.argv[4:] == ["--private"],
        )
        else 1
    )
