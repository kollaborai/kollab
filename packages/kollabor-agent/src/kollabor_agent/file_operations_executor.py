"""File operations executor for LLM-driven file manipulation.

Provides safe file operations with automatic backups, validation, and
comprehensive error handling. Implements 11 file operation types:
- edit: Find/replace in files (replaces ALL occurrences)
- create: Create new files
- create_overwrite: Create/overwrite files
- delete: Delete files with safety checks
- move: Move/rename files
- copy: Copy files
- copy_overwrite: Copy with overwrite
- append: Append to files
- insert_after: Insert content after pattern (exact match required)
- insert_before: Insert content before pattern (exact match required)
- mkdir: Create directories
- rmdir: Remove empty directories
- read: Read file content
"""

import ast
import errno
import fnmatch
import hashlib
import json
import logging
import os
import shutil
import stat
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from kollabor_config.config_utils import (
    get_config_directory_candidates,
    get_project_data_dir,
)

from .tool_output_budget import ToolOutputArtifactStore, preview_text

logger = logging.getLogger(__name__)

# Global kollab config directories - allowed for read operations
KOLLAB_CONFIG_DIRS = get_config_directory_candidates()

# Suffixes an agent must not hand-write into the project: backups are automatic
# and stored outside the tree (see create_backup).
MANUAL_BACKUP_SUFFIXES = (".bak", ".backup", ".orig", ".deleted", ".old", ".save")

# Operations that create or modify a file on disk.
WRITE_OPERATION_TYPES = frozenset(
    {
        "file_edit",
        "file_create",
        "file_create_overwrite",
        "file_move",
        "file_copy",
        "file_copy_overwrite",
        "file_append",
        "file_insert_after",
        "file_insert_before",
    }
)


def _context_content_hash(content: bytes) -> str:
    """Match ContextService's compact content hash without a package cycle."""
    return hashlib.blake2b(content, digest_size=8).hexdigest()


class PathAccessMode:
    """Path access modes for file operations."""

    PROJECT_ONLY = "project_only"
    KOLLAB_CONFIG = "kollabor_config"
    ANYWHERE = "anywhere"


class FileOperationsExecutor:
    """Execute file operations with comprehensive safety features.

    Features:
    - Automatic backups before destructive operations
    - Protected path checking
    - Path traversal prevention
    - Binary file detection
    - Optional Python syntax validation
    - File size limits
    - Multi-occurrence handling (edit vs insert operations)
    """

    def __init__(self, config=None, workspace: Optional[Path] = None):
        """Initialize file operations executor.

        Args:
            config: Configuration manager (optional)
            workspace: Base directory for relative project paths
        """
        self.config = config
        self.event_bus = None  # Set by tool_executor
        self.path_access_mode = PathAccessMode.PROJECT_ONLY
        self.project_root = (
            Path(workspace).expanduser().resolve()
            if workspace
            else Path.cwd().resolve()
        )

        # Default configuration values
        self.enabled = self._get_config("file_operations.enabled", True)
        self.automatic_backups = self._get_config(
            "file_operations.automatic_backups", True
        )
        self.validate_python_syntax = self._get_config(
            "file_operations.validate_python_syntax", True
        )
        self.rollback_on_syntax_error = self._get_config(
            "file_operations.rollback_on_syntax_error", True
        )
        self.max_edit_size_mb = self._get_config("file_operations.max_edit_size_mb", 10)
        self.max_create_size_mb = self._get_config(
            "file_operations.max_create_size_mb", 5
        )
        self.max_read_size_mb = self._get_config("file_operations.max_read_size_mb", 10)
        # Cap a single read's RETURNED output so one big file can't blow the
        # model context window. A full dump of a large file (e.g. a ~9.5k-line
        # module ≈ 95k tokens) plus the system prompt, tool schemas, and the
        # max_tokens budget can exceed the provider window — the call then comes
        # back empty (stop_reason=model_context_window_exceeded). These bound the
        # text injected into conversation history, independent of the on-disk
        # size limit above. Set either to 0 to disable that bound.
        self.max_read_lines = self._get_config("file_operations.max_read_lines", 2000)
        self.max_read_output_chars = self._get_config(
            "file_operations.max_read_output_chars", 80000
        )
        self._tool_output_store: Optional[ToolOutputArtifactStore] = None
        self._tool_output_preview_chars = 12000
        self._last_tool_output_path: Optional[str] = None
        self.create_parent_directories = self._get_config(
            "file_operations.create_parent_directories", True
        )
        self.allow_binary_operations = self._get_config(
            "file_operations.allow_binary_operations", False
        )

        # Protected paths (cannot delete/modify)
        self.protected_files = self._get_config(
            "file_operations.protected_files", ["core/application.py", "main.py"]
        )

        self.protected_patterns = self._get_config(
            "file_operations.protected_patterns",
            [".git/**", "venv/**", ".venv/**", "node_modules/**"],
        )

        logger.info(f"File operations executor initialized (enabled={self.enabled})")

    def _get_config(self, key: str, default: Any) -> Any:
        """Get configuration value with fallback.

        Args:
            key: Config key in dot notation
            default: Default value if not found

        Returns:
            Configuration value or default
        """
        if self.config:
            return self.config.get(key, default)
        return default

    def configure_tool_output_store(
        self,
        store: ToolOutputArtifactStore,
        *,
        preview_chars: int = 12000,
    ) -> None:
        """Preserve complete oversized read slices in the shared store."""
        self._tool_output_store = store
        self._tool_output_preview_chars = preview_chars

    def set_path_access_mode(self, mode: str) -> None:
        """Set path access mode for file operations."""
        self.path_access_mode = mode

    def validate_file_path(
        self, filepath: str, allow_kollabor_config: bool = False
    ) -> Tuple[bool, str, str]:
        """Validate file path for security and correctness.

        Args:
            filepath: File path to validate
            allow_kollabor_config: If True, allow absolute paths within Kollab config dirs.

        Returns:
            (is_valid, error_message, normalized_path)
            normalized_path will be the filepath with tilde expanded if applicable
        """
        if not filepath:
            return False, "Empty file path", filepath

        # Security: No path traversal
        if ".." in Path(filepath).parts:
            return False, f"Path traversal detected: {filepath}", filepath

        # Expand tilde if present
        normalized_path = filepath
        if filepath.startswith("~"):
            normalized_path = str(Path(filepath).expanduser())

        path_obj = Path(normalized_path)
        is_absolute = path_obj.is_absolute() or (
            len(normalized_path) > 1 and normalized_path[1] == ":"
        )

        if not is_absolute:
            try:
                normalized_path = str((self.project_root / normalized_path).resolve())
            except (ValueError, OSError):
                return False, f"Invalid path: {filepath}", normalized_path
            path_obj = Path(normalized_path)
            is_absolute = True

        # Security: control absolute path access by mode
        if is_absolute:
            if self.path_access_mode == PathAccessMode.ANYWHERE:
                pass
            elif self._is_within_project(path_obj):
                pass
            elif allow_kollabor_config:
                try:
                    resolved = path_obj.resolve()
                    if any(
                        resolved.is_relative_to(config_dir)
                        for config_dir in KOLLAB_CONFIG_DIRS
                    ):
                        pass
                    else:
                        return (
                            False,
                            "Absolute paths only allowed within "
                            f"{self.project_root} or Kollab config dirs: {filepath}",
                            normalized_path,
                        )
                except (ValueError, OSError):
                    return False, f"Invalid absolute path: {filepath}", normalized_path
            else:
                return (
                    False,
                    "Absolute paths not allowed outside workspace "
                    f"{self.project_root}: {filepath}",
                    normalized_path,
                )

        # Practical: Path length limit
        if len(normalized_path) > 255:
            return (
                False,
                f"Path too long: {len(normalized_path)} chars (max 255)",
                normalized_path,
            )

        # Security: No null bytes
        if "\x00" in normalized_path:
            return False, "Null byte in file path", normalized_path

        return True, "", normalized_path

    def _is_within_project(self, path: Path) -> bool:
        """Return True when path resolves inside the configured workspace."""
        try:
            path.resolve().relative_to(self.project_root)
            return True
        except (ValueError, OSError):
            return False

    def is_read_denied_path(self, filepath: str) -> bool:
        """Deny agent file tools access to plugin code and data.

        This is not a shell sandbox. Resolve symlinks before checking so aliases
        cannot be used to read the protected paths.
        """
        try:
            path = Path(filepath).expanduser()
            if not path.is_absolute():
                path = self.project_root / path
            lexical = Path(os.path.abspath(path))
            resolved = lexical.resolve()

            def same_or_case_aliased_prefix(candidate: Path, protected: Path) -> bool:
                if candidate.is_relative_to(protected):
                    return True
                parts = candidate.parts
                if len(parts) < len(protected.parts):
                    return False
                prefix = Path(*parts[:len(protected.parts)])
                try:
                    return prefix.exists() and protected.exists() and os.path.samefile(prefix, protected)
                except OSError:
                    return False

            home_root = Path.home() / ".kollab"
            roots = {Path(os.path.abspath(home_root)), home_root.resolve()}
            override = os.environ.get("KOLLAB_CONFIG_DIR", "").strip()
            if override:
                override_root = Path(override).expanduser()
                roots.update({Path(os.path.abspath(override_root)), override_root.resolve()})
            token_paths = {root / "engine.token" for root in roots}
            token_paths |= {token.resolve() for token in token_paths}
            if any(
                same_or_case_aliased_prefix(candidate, token)
                for candidate in (lexical, resolved)
                for token in token_paths
            ):
                return True
            for candidate in (lexical, resolved):
                for root in roots:
                    if same_or_case_aliased_prefix(candidate, root / "plugins"):
                        return True
                    data = root / "plugin-data"
                    if same_or_case_aliased_prefix(candidate, data):
                        return True
            return False
        except (OSError, RuntimeError, ValueError):
            return True

    def is_protected_path(self, filepath: str) -> bool:
        """Check if file path is protected from deletion/modification.

        Args:
            filepath: File path to check

        Returns:
            True if path is protected
        """
        candidates = self._protected_path_candidates(filepath)

        # Check exact matches
        if any(candidate in self.protected_files for candidate in candidates):
            return True

        # Check pattern matches
        for pattern in self.protected_patterns:
            # Simple wildcard matching
            if pattern.endswith("/**"):
                prefix = pattern[:-3]
                if any(
                    candidate == prefix or candidate.startswith(f"{prefix}/")
                    for candidate in candidates
                ):
                    return True
            elif pattern.endswith("/*"):
                prefix = pattern[:-2]
                if any(
                    str(Path(candidate).parent) == prefix
                    or str(Path(candidate).parent).startswith(f"{prefix}/")
                    for candidate in candidates
                ):
                    return True

        return False

    def _protected_path_candidates(self, filepath: str) -> set[str]:
        """Return absolute and workspace-relative path strings for protection checks."""
        candidates = {filepath}
        path = Path(filepath).expanduser()
        candidates.add(path.as_posix())

        try:
            resolved = path.resolve()
            candidates.add(str(resolved))
            candidates.add(resolved.as_posix())

            relative = resolved.relative_to(self.project_root)
            candidates.add(str(relative))
            candidates.add(relative.as_posix())
        except (ValueError, OSError):
            pass

        return candidates

    def is_text_file(self, filepath: str) -> bool:
        """Return whether a regular file passes the UTF-8 content probe.

        Tool handlers use _validate_text_file directly to retain the reason
        when this boolean check would discard it.
        """
        is_valid, _ = self._validate_text_file(filepath, "read")
        return is_valid

    def _validate_text_file(
        self, filepath: str, action: str, max_size_mb: Optional[float] = None
    ) -> Tuple[bool, str]:
        """Validate a text-operation input without collapsing errors into binary.

        Only regular files reach the content probe. File kind takes precedence
        over size, and only a decoding failure is classified as binary.
        Path access validation must already have succeeded in tool handlers.
        """
        try:
            mode = os.stat(filepath).st_mode
            if stat.S_ISDIR(mode):
                return False, f"Cannot {action} directory: {filepath}"
            if not stat.S_ISREG(mode):
                return False, f"Cannot {action} non-regular file: {filepath}"

            if max_size_mb is not None:
                is_valid, error = self.check_file_size(filepath, max_size_mb)
                if not is_valid:
                    return False, error

            with open(filepath, "r", encoding="utf-8") as f:
                f.read(1024)  # Try reading first 1KB as text
            return True, ""
        except UnicodeDecodeError:
            return False, f"Cannot {action} binary file: {filepath}"
        except FileNotFoundError:
            return False, f"File not found: {filepath}"
        except OSError as e:
            return False, f"Cannot {action} file: {filepath}: {e}"

    def check_file_size(self, filepath: str, max_size_mb: float) -> Tuple[bool, str]:
        """Check if file size is within limits.

        Args:
            filepath: File path to check
            max_size_mb: Maximum size in MB

        Returns:
            (is_valid, error_message)
        """
        try:
            size_bytes = os.path.getsize(filepath)
            size_mb = size_bytes / (1024 * 1024)

            if size_mb > max_size_mb:
                return False, f"File too large: {size_mb:.1f}MB (max {max_size_mb}MB)"

            return True, ""
        except FileNotFoundError:
            return True, ""  # File doesn't exist yet, allow operation

    def _backup_root(self) -> Path:
        """Directory backups live in: the project's data dir, never the repo.

        Writing `foo.py.bak` next to the source pollutes the working tree --
        the copies get committed, break test collection and linters, and
        accumulate forever because nothing deletes them. Backups are runtime
        state, so they belong with the rest of it under
        ~/.kollab/projects/<encoded-path>/backups/.
        """
        return get_project_data_dir(self.project_root) / "backups"

    def create_backup(self, filepath: str, suffix: str = ".bak") -> Optional[str]:
        """Create backup of file before modification.

        The backup is written outside the project tree and is transient:
        callers must hand it to discard_backup() once the guarded operation
        succeeds. It is retained only when an operation fails and the file
        had to be rolled back.

        Args:
            filepath: File to backup
            suffix: Backup file suffix

        Returns:
            Backup file path or None if failed
        """
        if not self.automatic_backups:
            return None

        if not os.path.exists(filepath):
            return None

        source = Path(filepath).resolve()
        try:
            relative = source.relative_to(self.project_root)
        except ValueError:
            # Outside the project root (allowed for some paths) -- flatten to
            # the bare filename rather than escaping the backup directory.
            relative = Path(source.name)

        # Flatten nested paths so two files with the same name can't collide,
        # and stamp so repeated edits to one file don't clobber each other.
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        flat_name = str(relative).replace(os.sep, "_")
        backup_path = self._backup_root() / f"{flat_name}.{stamp}{suffix}"

        try:
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, backup_path)
            logger.debug(f"Created backup: {backup_path}")
            return str(backup_path)
        except Exception as e:
            logger.error(f"Failed to create backup: {e}")
            return None

    def discard_backup(self, backup_path: Optional[str]) -> None:
        """Delete a backup whose guarded operation succeeded.

        A backup exists to roll back a failed write. Once the write lands it
        is garbage -- keeping it is what left 90+ stale .bak files in the tree.

        Args:
            backup_path: Path returned by create_backup(), or None
        """
        if not backup_path:
            return

        try:
            os.remove(backup_path)
        except FileNotFoundError:
            pass
        except OSError as e:
            logger.debug(f"Could not remove backup {backup_path}: {e}")

    def rollback_from_backup(
        self, backup_path: Optional[str], filepath: str, reason: str
    ) -> Dict[str, Any]:
        """Restore a file from its backup and build a stop-and-fix error.

        Single path for every failed write so the agent always gets the same
        signal: what broke, whether the file is intact, where the retained
        backup is, and an instruction to stop rather than retry blindly.

        Args:
            backup_path: Path returned by create_backup(), or None
            filepath: File the operation was modifying
            reason: Why the operation failed

        Returns:
            Failure result dict with an actionable error message
        """
        restored = False
        if backup_path and os.path.exists(backup_path):
            try:
                shutil.copy2(backup_path, filepath)
                restored = True
            except Exception as e:
                logger.error(f"Rollback failed for {filepath}: {e}")

        message = reason
        if restored:
            message += f"\n{filepath} was restored from its backup (unchanged on disk)."
        if backup_path:
            message += f"\nBackup retained: {backup_path}"
        message += (
            "\nSTOP: do not retry this edit as-is. Read the file's current"
            " contents, work out why the write failed, then issue a corrected"
            " edit."
        )
        return {"success": False, "error": message}

    def validate_python_syntax_file(self, filepath: str) -> Tuple[bool, str]:
        """Validate Python file syntax.

        Args:
            filepath: Python file to validate

        Returns:
            (is_valid, error_message)
        """
        if not self.validate_python_syntax:
            return True, ""

        if not filepath.endswith(".py"):
            return True, ""

        try:
            with open(filepath, "r") as f:
                content = f.read()
            ast.parse(content)
            return True, ""
        except SyntaxError as e:
            return False, f"Syntax error at line {e.lineno}: {e.msg}"
        except Exception as e:
            return False, f"Validation error: {str(e)}"

    def find_pattern_occurrences(self, content: str, pattern: str) -> List[int]:
        """Find all line numbers where pattern occurs.

        Args:
            content: File content
            pattern: Pattern to search for

        Returns:
            List of line numbers (1-indexed) where pattern appears
        """
        lines = content.split("\n")
        occurrences = []

        # For multi-line patterns
        pattern_lines = pattern.split("\n")
        pattern_len = len(pattern_lines)

        for i in range(len(lines) - pattern_len + 1):
            # Check if pattern matches starting at line i
            matches = True
            for j in range(pattern_len):
                if pattern_lines[j] != lines[i + j]:
                    matches = False
                    break

            if matches:
                occurrences.append(i + 1)  # 1-indexed

        # Also try simple substring search if no multi-line matches
        if not occurrences and pattern in content:
            for i, line in enumerate(lines, 1):
                if pattern in line:
                    occurrences.append(i)

        return occurrences

    def _reject_manual_backup(
        self, op_type: str, operation: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Block writes that create a backup-suffixed file inside the project.

        Agents reach for `cp foo.py foo.py.bak` out of habit. Those copies are
        redundant (this executor already backs up and rolls back), and they
        stay in the working tree forever. Refuse the write and say why, so the
        agent stops and uses the real edit path.

        Args:
            op_type: Operation type from the parser
            operation: Operation dictionary

        Returns:
            Failure result if the write should be blocked, else None
        """
        if op_type not in WRITE_OPERATION_TYPES:
            return None

        target = operation.get("file") or operation.get("to") or ""
        if not target or not str(target).endswith(MANUAL_BACKUP_SUFFIXES):
            return None

        return {
            "success": False,
            "error": (
                f"Refused to write backup-style file: {target}\n"
                "Backups are automatic: the file is copied outside the project"
                " before every edit, restored if the write fails, and deleted"
                " when it succeeds.\n"
                "STOP: drop the manual backup and edit the real file directly."
            ),
        }

    def execute_operation(
        self, operation: Dict[str, Any], *, workspace: Optional[Path] = None
    ) -> Dict[str, Any]:
        """Execute a file operation.

        Args:
            operation: Operation dictionary from parser

        Returns:
            Result dictionary with success, output, error
        """
        if not self.enabled:
            return {
                "success": False,
                "error": "File operations are disabled in configuration",
            }

        op_type = operation.get("type", "unknown")
        op_id = operation.get("id", "unknown")

        logger.info(f"Executing file operation: {op_type} ({op_id})")

        # Malformed operations - provide helpful error message
        if op_type == "malformed_file_op":
            op_name = operation.get("operation", "unknown")
            error_msg = operation.get("error", "Unknown error")
            expected = operation.get("expected_format", "")
            preview = operation.get("content_preview", "")

            error_lines = [
                f"Malformed <{op_name}> operation: {error_msg}",
                "",
                "Expected format:",
                expected,
            ]
            if preview:
                error_lines.extend(
                    [
                        "",
                        "Received:",
                        preview[:200] + "..." if len(preview) > 200 else preview,
                    ]
                )

            return {"success": False, "error": "\n".join(error_lines)}

        # Several file operations read contents indirectly (copy, edit and ACP
        # snapshots as well as read/grep). Check both paths before any snapshot.
        if op_type.startswith("file_"):
            for key in ("file", "from", "to"):
                candidate = operation.get(key)
                if isinstance(candidate, str) and self.is_read_denied_path(candidate):
                    return {"success": False, "error": "Access to protected file denied"}

        # Single chokepoint for every write: refuse hand-rolled backup files.
        # Backups are automatic, live outside the project, and are dropped on
        # success. A `.bak` written into the tree gets committed, breaks test
        # collection, and nothing ever cleans it up.
        blocked = self._reject_manual_backup(op_type, operation)
        if blocked:
            return blocked

        # Route to specific operation handler
        handlers = {
            "file_edit": self._execute_edit,
            "file_create": self._execute_create,
            "file_create_overwrite": self._execute_create_overwrite,
            "file_delete": self._execute_delete,
            "file_move": self._execute_move,
            "file_copy": self._execute_copy,
            "file_copy_overwrite": self._execute_copy_overwrite,
            "file_append": self._execute_append,
            "file_insert_after": self._execute_insert_after,
            "file_insert_before": self._execute_insert_before,
            "file_mkdir": self._execute_mkdir,
            "file_rmdir": self._execute_rmdir,
            "file_read": self._execute_read,
            "file_grep": self._execute_grep,
            "file_find": lambda data: self._execute_find(data, workspace or self.project_root),
        }

        handler = handlers.get(op_type)

        if not handler:
            return {"success": False, "error": f"Unknown operation type: {op_type}"}

        # Native ACP clients receive edits as real file snapshots, rather than
        # attempting to reconstruct a whole file from find/replace fragments.
        snapshots = []
        if op_type in {"file_edit", "file_create", "file_create_overwrite", "file_append",
                       "file_insert_after", "file_insert_before", "file_delete", "file_move",
                       "file_copy", "file_copy_overwrite"}:
            targets = ([operation.get("from"), operation.get("to")] if op_type == "file_move" else
                       [operation.get("to")] if op_type in {"file_copy", "file_copy_overwrite"} else
                       [operation.get("file")])
            for target in targets:
                valid, _, normalized = self.validate_file_path(target or "", allow_kollabor_config=True)
                if valid:
                    path = Path(normalized)
                    snapshots.append((path, self._diff_text(path), not path.exists()))
        try:
            result = handler(operation)
            if result.get("success"):
                diffs = []
                for path, before, missing in snapshots:
                    after = self._diff_text(path)
                    if after is not None and (before is not None or missing):
                        diffs.append({"path": str(path.resolve()), "old_text": before, "new_text": after})
                    elif not path.exists() and before is not None:
                        diffs.append({"path": str(path.resolve()), "old_text": before, "new_text": ""})
                if diffs:
                    result["diffs"] = diffs
            return result
        except Exception as e:
            import traceback

            error_trace = traceback.format_exc()
            logger.error(f"Operation {op_type} failed: {error_trace}")
            return {"success": False, "error": f"Operation failed: {str(e)}"}

    def _execute_find(self, operation: Dict[str, Any], workspace: Path) -> Dict[str, Any]:
        """Match basenames beneath a pinned directory, without shell execution.

        Directory descriptors and O_NOFOLLOW keep every descent attached to its
        parent. Ancestry and directory metadata checks reject entries renamed
        during a scan, including a move out and back before traversal completes.
        There is deliberately no path, shell program or symlink-follow option.
        """
        pattern = operation.get("pattern")
        if (
            not isinstance(pattern, str) or not pattern
            or any(char in pattern for char in ("/", "\\", "\x00"))
            or len(pattern) > 1024
        ):
            return {
                "success": False,
                "error": "Expected a basename pattern without path separators (max 1024 characters)",
            }
        if (
            os.name != "posix" or not hasattr(os, "O_NOFOLLOW")
            or not hasattr(os, "O_DIRECTORY") or os.scandir not in os.supports_fd
        ):
            return {
                "success": False,
                "error": "Workspace search is unavailable without safe directory descriptor traversal",
            }

        matches: list[str] = []
        scanned = 0
        output_chars = 0
        truncated = False
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

        def is_beneath_workspace(directory_fd: int, workspace_fd: int) -> bool:
            """Check the opened directory's current ancestry reaches the root."""
            workspace_stat = os.fstat(workspace_fd)
            current_fd = os.dup(directory_fd)
            try:
                for _ in range(1024):
                    current_stat = os.fstat(current_fd)
                    if (current_stat.st_dev, current_stat.st_ino) == (
                        workspace_stat.st_dev,
                        workspace_stat.st_ino,
                    ):
                        return True
                    parent_fd = os.open("..", flags, dir_fd=current_fd)
                    parent_stat = os.fstat(parent_fd)
                    if (parent_stat.st_dev, parent_stat.st_ino) == (
                        current_stat.st_dev,
                        current_stat.st_ino,
                    ):
                        os.close(parent_fd)
                        return False
                    os.close(current_fd)
                    current_fd = parent_fd
                return False
            finally:
                os.close(current_fd)

        def visit(
            directory_fd: int, prefix: str, depth: int, workspace_fd: int
        ) -> None:
            nonlocal scanned, output_chars, truncated
            # Renames update the containing directory's timestamps, so this
            # catches an out-and-back child move that final ancestry misses.
            before = os.fstat(directory_fd)
            try:
                with os.scandir(directory_fd) as entries:
                    for entry in entries:
                        if scanned >= 10000 or len(matches) >= 200 or output_chars >= 12000:
                            truncated = True
                            return
                        scanned += 1
                        relative = f"{prefix}{entry.name}"
                        if fnmatch.fnmatchcase(entry.name, pattern):
                            encoded_size = len(json.dumps(relative)) + 2
                            if output_chars + encoded_size > 12000:
                                truncated = True
                                return
                            matches.append(relative)
                            output_chars += encoded_size
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                        if depth >= 64:
                            truncated = True
                            continue
                        # Never open a symlink, including one swapped in after the
                        # is_dir check. A race or a permission error fails visibly.
                        child_fd = os.open(entry.name, flags, dir_fd=directory_fd)
                        try:
                            visit(child_fd, relative + "/", depth + 1, workspace_fd)
                            if not is_beneath_workspace(child_fd, workspace_fd):
                                raise OSError(
                                    errno.EXDEV,
                                    "Directory moved outside the active workspace during search",
                                )
                        finally:
                            os.close(child_fd)
            finally:
                after = os.fstat(directory_fd)
                if (after.st_mtime_ns, after.st_ctime_ns) != (
                    before.st_mtime_ns,
                    before.st_ctime_ns,
                ):
                    raise OSError(
                        errno.EXDEV,
                        "Directory changed during active workspace search",
                    )

        # Open every ancestor without following links, then hold the workspace
        # descriptor for the complete scan. A path swap cannot redirect a child
        # traversal. The configured workspace is the sole search authority.
        root = Path(workspace).absolute()
        directory_fd = os.open(root.anchor, flags)
        try:
            for component in root.parts[1:]:
                if component == "..":
                    raise OSError(errno.EINVAL, "Workspace must be canonical")
                child_fd = os.open(component, flags, dir_fd=directory_fd)
                os.close(directory_fd)
                directory_fd = child_fd
            visit(directory_fd, "", 0, directory_fd)
        finally:
            os.close(directory_fd)
        return {
            "success": True,
            "output": json.dumps({"matches": sorted(matches), "truncated": truncated}),
        }

    @staticmethod
    def _diff_text(path: Path) -> str | None:
        try:
            if not path.is_file() or path.stat().st_size > 256 * 1024:
                return None
            content = path.read_text(encoding="utf-8")
            return None if "\x00" in content else content
        except (OSError, UnicodeError):
            return None

    def _execute_edit(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute file edit operation (find/replace).

        Behavior: Replaces ALL occurrences, reports count.

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        filepath = operation.get("file")
        find_content = operation.get("find")
        replace_content = operation.get("replace")

        # Validation — include what we received so the model can self-correct
        if not filepath or not find_content or replace_content is None:
            got = {
                "file": repr(filepath)[:120] if filepath else "MISSING",
                "find": repr(find_content)[:120] if find_content else "MISSING",
                "replace": "present" if replace_content is not None else "MISSING",
            }
            keys_sent = list(operation.keys())
            return {
                "success": False,
                "error": (
                    f"Malformed file_edit: required fields are 'file', 'find', 'replace'. "
                    f"You sent keys={keys_sent}. "
                    f"Received: file={got['file']}, find={got['find']}, "
                    f"replace={got['replace']}. "
                    f"Check that each parameter is a separate JSON key."
                ),
            }

        # Allow editing files in ~/.kollab/ (skill files for global agents)
        is_valid, error, filepath = self.validate_file_path(
            filepath, allow_kollabor_config=True
        )
        if not is_valid:
            return {"success": False, "error": error}

        is_valid, error = self._validate_text_file(
            filepath, "edit", self.max_edit_size_mb
        )
        if not is_valid:
            return {"success": False, "error": error}

        # Read file
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception as e:
            return {"success": False, "error": f"Failed to read file: {str(e)}"}

        # Check pattern exists
        count = content.count(find_content)
        if count == 0:
            return {"success": False, "error": f"Pattern not found in {filepath}"}

        # Find line numbers for reporting
        line_numbers = self.find_pattern_occurrences(content, find_content)

        # Create backup
        backup_path = self.create_backup(filepath)

        # Perform replacement (REPLACE ALL)
        new_content = content.replace(find_content, replace_content)

        # Write back
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(new_content)
        except Exception as e:
            return self.rollback_from_backup(
                backup_path, filepath, f"Failed to write file: {str(e)}"
            )

        # Optional: Validate Python syntax
        if filepath.endswith(".py") and self.validate_python_syntax:
            is_valid, error = self.validate_python_syntax_file(filepath)
            if not is_valid and self.rollback_on_syntax_error:
                return self.rollback_from_backup(
                    backup_path, filepath, f"Syntax validation failed: {error}"
                )

        # Build success message with diff info
        if count == 1:
            output = f"✓ Replaced 1 occurrence in {filepath}"
        else:
            lines_str = ", ".join(str(ln) for ln in line_numbers[:10])
            if len(line_numbers) > 10:
                lines_str += f" (+{len(line_numbers) - 10} more)"
            output = f"✓ Replaced {count} occurrences in {filepath}\nLocations: lines {lines_str}"

        self.discard_backup(backup_path)

        return {
            "success": True,
            "output": output,
            "diff_info": {
                "find": find_content,
                "replace": replace_content,
                "count": count,
                "lines": line_numbers[:5],  # First 5 line numbers for context
            },
        }

    def _execute_create(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute file create operation.

        Fails if file already exists.

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        filepath = operation.get("file")
        content = operation.get("content", "")

        # Validation
        if not filepath:
            return {"success": False, "error": "Missing file path"}

        # Allow creating files in ~/.kollab/ (skill files for global agents)
        is_valid, error, filepath = self.validate_file_path(
            filepath, allow_kollabor_config=True
        )
        if not is_valid:
            return {"success": False, "error": error}

        if os.path.exists(filepath):
            return {
                "success": False,
                "error": f"File already exists: {filepath}. Use <edit> to modify or <create_overwrite> to replace.",
            }

        # Check content size
        size_mb = len(content.encode("utf-8")) / (1024 * 1024)
        if size_mb > self.max_create_size_mb:
            return {
                "success": False,
                "error": f"Content too large: {size_mb:.1f}MB (max {self.max_create_size_mb}MB)",
            }

        # Create parent directories if needed
        parent_dir = os.path.dirname(filepath)
        if parent_dir and not os.path.exists(parent_dir):
            if self.create_parent_directories:
                try:
                    os.makedirs(parent_dir, exist_ok=True)
                    logger.debug(f"Created parent directories: {parent_dir}")
                except Exception as e:
                    return {
                        "success": False,
                        "error": f"Failed to create parent directories: {str(e)}",
                    }
            else:
                return {
                    "success": False,
                    "error": f"Parent directory does not exist: {parent_dir}",
                }

        # Exclusive creation preserves the no-overwrite contract even when
        # another process creates the file after the preflight exists check.
        try:
            with open(filepath, "x", encoding="utf-8") as f:
                f.write(content)

            # Set permissions (644 = rw-r--r--)
            os.chmod(filepath, 0o644)

            size_bytes = len(content.encode("utf-8"))
            return {
                "success": True,
                "output": f"✓ Created {filepath} ({size_bytes} bytes)",
            }
        except Exception as e:
            return {"success": False, "error": f"Failed to create file: {str(e)}"}

    def _execute_create_overwrite(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute file create with overwrite.

        Creates backup if file exists.

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        filepath = operation.get("file")
        content = operation.get("content", "")

        # Validation
        if not filepath:
            return {"success": False, "error": "Missing file path"}

        # Allow overwriting files in ~/.kollab/ (skill files for global agents)
        is_valid, error, filepath = self.validate_file_path(
            filepath, allow_kollabor_config=True
        )
        if not is_valid:
            return {"success": False, "error": error}

        # Create backup if file exists
        backup_path = None
        if os.path.exists(filepath):
            backup_path = self.create_backup(filepath)

        # Check content size
        size_mb = len(content.encode("utf-8")) / (1024 * 1024)
        if size_mb > self.max_create_size_mb:
            return {
                "success": False,
                "error": f"Content too large: {size_mb:.1f}MB (max {self.max_create_size_mb}MB)",
            }

        # Create parent directories if needed
        parent_dir = os.path.dirname(filepath)
        if parent_dir and not os.path.exists(parent_dir):
            if self.create_parent_directories:
                try:
                    os.makedirs(parent_dir, exist_ok=True)
                except Exception as e:
                    return {
                        "success": False,
                        "error": f"Failed to create parent directories: {str(e)}",
                    }

        # Write file
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)

            os.chmod(filepath, 0o644)

            size_bytes = len(content.encode("utf-8"))
            output = f"✓ Created/overwrote {filepath} ({size_bytes} bytes)"

            self.discard_backup(backup_path)
            return {"success": True, "output": output}
        except Exception as e:
            return self.rollback_from_backup(
                backup_path, filepath, f"Failed to write file: {str(e)}"
            )

    def _execute_delete(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute file delete operation.

        Creates backup before deletion.

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        filepath = operation.get("file")

        # Validation
        if not filepath:
            return {"success": False, "error": "Missing file path"}

        is_valid, error, filepath = self.validate_file_path(filepath)
        if not is_valid:
            return {"success": False, "error": error}

        if not os.path.exists(filepath):
            return {"success": False, "error": f"File not found: {filepath}"}

        # Check protected paths
        if self.is_protected_path(filepath):
            return {
                "success": False,
                "error": f"Cannot delete protected file: {filepath}",
            }

        # Create backup with .deleted suffix
        backup_path = self.create_backup(filepath, suffix=".deleted")

        # Delete file
        try:
            os.remove(filepath)

            output = f"✓ Deleted {filepath}"
            if backup_path:
                # Kept deliberately: this is the only remaining copy.
                output += f"\nRecovery copy: {backup_path}"

            return {"success": True, "output": output}
        except Exception as e:
            return {"success": False, "error": f"Failed to delete file: {str(e)}"}

    def _execute_move(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute file move operation.

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        from_path = operation.get("from")
        to_path = operation.get("to")

        # Validation
        if not from_path or not to_path:
            return {"success": False, "error": "Missing from/to paths"}

        is_valid, error, from_path = self.validate_file_path(from_path)
        if not is_valid:
            return {"success": False, "error": f"Source: {error}"}

        is_valid, error, to_path = self.validate_file_path(to_path)
        if not is_valid:
            return {"success": False, "error": f"Destination: {error}"}

        if not os.path.exists(from_path):
            return {"success": False, "error": f"Source file not found: {from_path}"}

        if os.path.exists(to_path):
            return {
                "success": False,
                "error": f"Destination already exists: {to_path}. Delete it first or choose different destination.",
            }

        if from_path == to_path:
            return {
                "success": False,
                "error": f"Source and destination are the same: {from_path}",
            }

        # Create parent directories for destination if needed
        parent_dir = os.path.dirname(to_path)
        if parent_dir and not os.path.exists(parent_dir):
            if self.create_parent_directories:
                try:
                    os.makedirs(parent_dir, exist_ok=True)
                except Exception as e:
                    return {
                        "success": False,
                        "error": f"Failed to create destination directory: {str(e)}",
                    }

        # Move file
        try:
            shutil.move(from_path, to_path)

            return {"success": True, "output": f"✓ Moved {from_path} → {to_path}"}
        except Exception as e:
            return {"success": False, "error": f"Failed to move file: {str(e)}"}

    def _execute_copy(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute file copy operation.

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        from_path = operation.get("from")
        to_path = operation.get("to")

        # Validation
        if not from_path or not to_path:
            return {"success": False, "error": "Missing from/to paths"}

        is_valid, error, from_path = self.validate_file_path(from_path)
        if not is_valid:
            return {"success": False, "error": f"Source: {error}"}

        is_valid, error, to_path = self.validate_file_path(to_path)
        if not is_valid:
            return {"success": False, "error": f"Destination: {error}"}

        if not os.path.exists(from_path):
            return {"success": False, "error": f"Source file not found: {from_path}"}

        if os.path.exists(to_path):
            return {
                "success": False,
                "error": f"Destination already exists: {to_path}. Use <copy_overwrite> to replace.",
            }

        # Create parent directories for destination if needed
        parent_dir = os.path.dirname(to_path)
        if parent_dir and not os.path.exists(parent_dir):
            if self.create_parent_directories:
                try:
                    os.makedirs(parent_dir, exist_ok=True)
                except Exception as e:
                    return {
                        "success": False,
                        "error": f"Failed to create destination directory: {str(e)}",
                    }

        # Copy file with metadata
        try:
            shutil.copy2(from_path, to_path)

            return {"success": True, "output": f"✓ Copied {from_path} → {to_path}"}
        except Exception as e:
            return {"success": False, "error": f"Failed to copy file: {str(e)}"}

    def _execute_copy_overwrite(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute file copy with overwrite.

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        from_path = operation.get("from")
        to_path = operation.get("to")

        # Validation
        if not from_path or not to_path:
            return {"success": False, "error": "Missing from/to paths"}

        is_valid, error, from_path = self.validate_file_path(from_path)
        if not is_valid:
            return {"success": False, "error": f"Source: {error}"}

        is_valid, error, to_path = self.validate_file_path(to_path)
        if not is_valid:
            return {"success": False, "error": f"Destination: {error}"}

        if not os.path.exists(from_path):
            return {"success": False, "error": f"Source file not found: {from_path}"}

        # Create backup if destination exists
        backup_path = None
        if os.path.exists(to_path):
            backup_path = self.create_backup(to_path)

        # Create parent directories for destination if needed
        parent_dir = os.path.dirname(to_path)
        if parent_dir and not os.path.exists(parent_dir):
            if self.create_parent_directories:
                try:
                    os.makedirs(parent_dir, exist_ok=True)
                except Exception as e:
                    return {
                        "success": False,
                        "error": f"Failed to create destination directory: {str(e)}",
                    }

        # Copy file with metadata
        try:
            shutil.copy2(from_path, to_path)

            output = f"✓ Copied {from_path} → {to_path}"

            self.discard_backup(backup_path)
            return {"success": True, "output": output}
        except Exception as e:
            return self.rollback_from_backup(
                backup_path, to_path, f"Failed to copy file: {str(e)}"
            )

    def _execute_append(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute file append operation.

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        filepath = operation.get("file")
        content = operation.get("content", "")

        # Validation
        if not filepath:
            return {"success": False, "error": "Missing file path"}

        if not content:
            return {"success": False, "error": "Empty content"}

        # Allow appending to files in ~/.kollab/ (skill files for global agents)
        is_valid, error, filepath = self.validate_file_path(
            filepath, allow_kollabor_config=True
        )
        if not is_valid:
            return {"success": False, "error": error}

        is_valid, error = self._validate_text_file(filepath, "append to")
        if not is_valid:
            return {"success": False, "error": error}

        # Create backup
        backup_path = self.create_backup(filepath)

        # Append content
        try:
            with open(filepath, "a", encoding="utf-8") as f:
                f.write(content)

            output = f"✓ Appended content to {filepath}"

            self.discard_backup(backup_path)
            return {"success": True, "output": output}
        except Exception as e:
            return self.rollback_from_backup(
                backup_path, filepath, f"Failed to append to file: {str(e)}"
            )

    def _execute_insert_after(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute insert after pattern operation.

        Pattern must appear exactly once (fails on 0 or 2+ matches).

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        filepath = operation.get("file")
        pattern = operation.get("pattern")
        content = operation.get("content", "")

        # Validation
        if not filepath or not pattern:
            return {"success": False, "error": "Missing file or pattern"}

        # Allow inserting in files in ~/.kollab/ (skill files for global agents)
        is_valid, error, filepath = self.validate_file_path(
            filepath, allow_kollabor_config=True
        )
        if not is_valid:
            return {"success": False, "error": error}

        is_valid, error = self._validate_text_file(filepath, "insert into")
        if not is_valid:
            return {"success": False, "error": error}

        # Read file
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                file_content = f.read()
        except Exception as e:
            return {"success": False, "error": f"Failed to read file: {str(e)}"}

        # Find pattern occurrences
        count = file_content.count(pattern)
        line_numbers = self.find_pattern_occurrences(file_content, pattern)

        # Validate exact match
        if count == 0:
            return {"success": False, "error": f"Pattern not found: '{pattern}'"}
        elif count > 1:
            lines_str = ", ".join(str(ln) for ln in line_numbers[:10])
            return {
                "success": False,
                "error": f"Ambiguous pattern: '{pattern}' appears {count} times at lines {lines_str}. "
                f"Pattern must be unique for insert operations. Use <edit> with full context instead.",
            }

        # Create backup
        backup_path = self.create_backup(filepath)

        # Insert content after pattern
        new_content = file_content.replace(pattern, f"{pattern}\n{content}", 1)

        # Write back
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(new_content)

            output = f"✓ Inserted content after pattern in {filepath} (line {line_numbers[0]})"

            self.discard_backup(backup_path)
            return {"success": True, "output": output}
        except Exception as e:
            return self.rollback_from_backup(
                backup_path, filepath, f"Failed to write file: {str(e)}"
            )

    def _execute_insert_before(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute insert before pattern operation.

        Pattern must appear exactly once (fails on 0 or 2+ matches).

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        filepath = operation.get("file")
        pattern = operation.get("pattern")
        content = operation.get("content", "")

        # Validation
        if not filepath or not pattern:
            return {"success": False, "error": "Missing file or pattern"}

        # Allow inserting in files in ~/.kollab/ (skill files for global agents)
        is_valid, error, filepath = self.validate_file_path(
            filepath, allow_kollabor_config=True
        )
        if not is_valid:
            return {"success": False, "error": error}

        is_valid, error = self._validate_text_file(filepath, "insert into")
        if not is_valid:
            return {"success": False, "error": error}

        # Read file
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                file_content = f.read()
        except Exception as e:
            return {"success": False, "error": f"Failed to read file: {str(e)}"}

        # Find pattern occurrences
        count = file_content.count(pattern)
        line_numbers = self.find_pattern_occurrences(file_content, pattern)

        # Validate exact match
        if count == 0:
            return {"success": False, "error": f"Pattern not found: '{pattern}'"}
        elif count > 1:
            lines_str = ", ".join(str(ln) for ln in line_numbers[:10])
            return {
                "success": False,
                "error": f"Ambiguous pattern: '{pattern}' appears {count} times at lines {lines_str}. "
                f"Pattern must be unique for insert operations. Use <edit> with full context instead.",
            }

        # Create backup
        backup_path = self.create_backup(filepath)

        # Insert content before pattern
        new_content = file_content.replace(pattern, f"{content}\n{pattern}", 1)

        # Write back
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(new_content)

            output = f"✓ Inserted content before pattern in {filepath} (line {line_numbers[0]})"

            self.discard_backup(backup_path)
            return {"success": True, "output": output}
        except Exception as e:
            return self.rollback_from_backup(
                backup_path, filepath, f"Failed to write file: {str(e)}"
            )

    def _execute_mkdir(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute create directory operation.

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        dir_path = operation.get("path")

        # Validation
        if not dir_path:
            return {"success": False, "error": "Missing directory path"}

        is_valid, error, dir_path = self.validate_file_path(dir_path)
        if not is_valid:
            return {"success": False, "error": error}

        if os.path.exists(dir_path):
            if os.path.isdir(dir_path):
                return {
                    "success": False,
                    "error": f"Directory already exists: {dir_path}",
                }
            else:
                return {"success": False, "error": f"Path exists as a file: {dir_path}"}

        # Create directory with parents
        try:
            os.makedirs(dir_path, mode=0o755, exist_ok=False)

            return {"success": True, "output": f"✓ Created directory: {dir_path}"}
        except Exception as e:
            return {"success": False, "error": f"Failed to create directory: {str(e)}"}

    def _execute_rmdir(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute remove directory operation.

        Only removes empty directories.

        Args:
            operation: Operation data

        Returns:
            Result dictionary
        """
        dir_path = operation.get("path")

        # Validation
        if not dir_path:
            return {"success": False, "error": "Missing directory path"}

        is_valid, error, dir_path = self.validate_file_path(dir_path)
        if not is_valid:
            return {"success": False, "error": error}

        if not os.path.exists(dir_path):
            return {"success": False, "error": f"Directory not found: {dir_path}"}

        if not os.path.isdir(dir_path):
            return {"success": False, "error": f"Path is not a directory: {dir_path}"}

        # Check protected paths
        if self.is_protected_path(dir_path):
            return {
                "success": False,
                "error": f"Cannot delete protected directory: {dir_path}",
            }

        # Check if directory is empty
        try:
            if os.listdir(dir_path):
                return {
                    "success": False,
                    "error": f"Directory not empty: {dir_path}. Only empty directories can be removed.",
                }
        except Exception as e:
            return {"success": False, "error": f"Failed to check directory: {str(e)}"}

        # Remove directory
        try:
            os.rmdir(dir_path)

            return {"success": True, "output": f"✓ Removed directory: {dir_path}"}
        except Exception as e:
            return {"success": False, "error": f"Failed to remove directory: {str(e)}"}

    def _get_context_service(self):
        """Get the ContextService from the event bus.

        Returns:
            ContextService instance or None if not available.
        """
        if self.event_bus is None:
            return None
        return self.event_bus.get_service("context_service")

    def _cap_read_output(
        self,
        content: str,
        filepath: str,
        total_lines: int,
        start_line: int = 0,
        tool_id: str = "file_read",
    ) -> Tuple[str, str]:
        """Cap a read's returned text so one file can't blow the context window.

        Reading a whole large file dumps its full content into conversation
        history. Combined with the system prompt, tool schemas, and the
        max_tokens budget that can exceed the provider context window, and the
        next API call returns empty (stop_reason=model_context_window_exceeded),
        bricking the session. Truncate here and tell the agent exactly which
        commands to use to fetch the rest surgically.

        Args:
            content: Text about to be returned to the model.
            filepath: File being read (used in the guidance message).
            total_lines: Total line count of the file on disk.
            start_line: 0-indexed line the returned slice starts at, so the
                guidance can suggest the correct next offset.

        Returns:
            (possibly_truncated_content, guidance_note). guidance_note is ""
            when nothing was truncated.
        """
        self._last_tool_output_path = None
        original_content = content
        max_lines = self.max_read_lines
        max_chars = self.max_read_output_chars
        full_chars = len(content)
        truncated = False

        if max_lines and content.count("\n") + 1 > max_lines:
            content = "\n".join(content.split("\n")[:max_lines])
            truncated = True

        if max_chars and len(content) > max_chars:
            content = content[:max_chars]
            newline = content.rfind("\n")
            if newline > 0:
                content = content[:newline]
            truncated = True

        if not truncated:
            return content, ""

        artifact_path: Optional[Path] = None
        if self._tool_output_store is not None:
            try:
                artifact_path = self._tool_output_store.write_output(
                    original_content,
                    tool_id=tool_id,
                    tool_type="file_read",
                )
                self._last_tool_output_path = str(artifact_path)
                preview_limit = self._tool_output_preview_chars
                if max_chars:
                    preview_limit = min(int(max_chars), preview_limit)
                content = preview_text(original_content, preview_limit)
            except Exception as exc:
                logger.warning(
                    "Could not save oversized file_read output for %s: %s",
                    filepath,
                    exc,
                )

        shown = content.count("\n") + 1
        next_offset = start_line + shown
        full_tokens_k = max(1, full_chars // 3500)
        # Describe the next action by tool + params rather than a literal tag,
        # so it reads correctly whether the agent calls tools natively
        # (file_read / file_grep) or via XML (<read> / <grep>).
        note = (
            f"\n\n[truncated — showing {shown} of {total_lines} lines]\n"
            f"The full file is ~{full_tokens_k}K tokens; loading it whole would "
            f"consume that much of your context window, so it was capped here. "
            f"To continue, read this file again with offset={next_offset}, "
            f"limit={max_lines} — or grep it for the specific part you need."
        )
        if artifact_path is not None:
            note += f"\nThe complete returned output is saved at: {artifact_path}"
        return content, note

    def _execute_read(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute read file operation.

        Args:
            operation: Operation data

        Returns:
            Result dictionary with file content
        """
        filepath = operation.get("file")
        lines_spec = operation.get("lines")  # Optional: "10-20"
        offset = operation.get("offset")  # Optional: line offset (0-indexed)
        limit = operation.get("limit")  # Optional: number of lines to read
        self._last_tool_output_path = None

        # Validation
        if not filepath:
            return {"success": False, "error": "Missing file path"}

        for name, value in (("offset", offset), ("limit", limit)):
            if value is not None and value < 0:
                return {"success": False, "error": f"{name} must be non-negative"}

        # Allow reading from ~/.kollab/ (agent/skill files)
        is_valid, error, filepath = self.validate_file_path(
            filepath, allow_kollabor_config=True
        )
        if not is_valid:
            return {"success": False, "error": error}

        is_valid, error = self._validate_text_file(
            filepath, "read", self.max_read_size_mb
        )
        if not is_valid:
            return {"success": False, "error": error}

        # Read file as bytes (needed for ContextService hash dedup)
        try:
            with open(filepath, "rb") as f:
                disk_content_bytes = f.read()
        except Exception as e:
            return {"success": False, "error": f"Failed to read file: {str(e)}"}

        file_content_hash = _context_content_hash(disk_content_bytes)

        # Consult ContextService for dedup before returning content
        context_svc = self._get_context_service()
        force = operation.get("force", False)
        if context_svc is not None and offset is None and limit is None and not lines_spec:
            hook_result = context_svc.file_read_hook(
                path=filepath,
                disk_content=disk_content_bytes,
                lines_spec=lines_spec,
                force=force,
            )

            if hook_result["action"] == "stale":
                return {
                    "success": True,
                    "output": hook_result["content"].decode("utf-8"),
                    "file_content_hash": file_content_hash,
                }

            if hook_result["action"] == "diff":
                return {
                    "success": True,
                    "output": hook_result["content"].decode("utf-8"),
                    "file_content_hash": file_content_hash,
                }

            # fresh or force_fresh: fall through to normal read path

        # Decode bytes to text for normal processing
        try:
            content = disk_content_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return {
                "success": False,
                "error": f"Cannot read binary file: {filepath}",
            }

        # Count total lines for display
        all_lines = content.split("\n")
        total_lines = len(all_lines)

        # Handle offset/limit if specified (Claude Code style)
        if offset is not None or limit is not None:
            start_line = offset if offset is not None else 0
            end_line = start_line + limit if limit is not None else total_lines
            end_line = min(end_line, total_lines)

            selected_lines = all_lines[start_line:end_line]
            content = "\n".join(selected_lines)
            line_count = len(selected_lines)

            # An empty page has no line range to display.
            display_range = (
                f" (lines {start_line + 1}-{start_line + line_count})"
                if line_count else ""
            )

            content, note = self._cap_read_output(
                content,
                filepath,
                total_lines,
                start_line=start_line,
                tool_id=str(operation.get("id", "file_read")),
            )
            result = {
                "success": True,
                "file_read_complete": False,
                "output": (
                    f"✓ Read {line_count} lines from {filepath}"
                    f"{display_range}:\n\n{content}{note}"
                ),
            }
            if self._last_tool_output_path:
                result["tool_output_path"] = self._last_tool_output_path
            result["file_content_hash"] = file_content_hash
            return result

        # Handle line range if specified (lines="10-20" style)
        if lines_spec:
            try:
                if "-" in lines_spec:
                    start_str, end_str = lines_spec.split("-")
                    start_line = int(start_str.strip()) - 1  # Convert to 0-indexed
                    end_line = int(end_str.strip())
                else:
                    start_line = int(lines_spec.strip()) - 1
                    end_line = start_line + 1

                if start_line < 0 or end_line < 1:
                    raise ValueError("line numbers must be at least 1")
                if start_line + 1 > end_line:
                    raise ValueError("start line must not exceed end line")

                selected_lines = all_lines[start_line:end_line]
                content = "\n".join(selected_lines)
                line_count = len(selected_lines)

                content, note = self._cap_read_output(
                    content,
                    filepath,
                    total_lines,
                    start_line=start_line,
                    tool_id=str(operation.get("id", "file_read")),
                )
                result = {
                    "success": True,
                    "file_read_complete": False,
                    "output": f"✓ Read {line_count} lines from {filepath} (lines {lines_spec}):\n\n{content}{note}",
                }
                if self._last_tool_output_path:
                    result["tool_output_path"] = self._last_tool_output_path
                result["file_content_hash"] = file_content_hash
                return result
            except Exception as e:
                return {
                    "success": False,
                    "error": f"Invalid line specification '{lines_spec}': {str(e)}",
                }

        content, note = self._cap_read_output(
            content,
            filepath,
            total_lines,
            tool_id=str(operation.get("id", "file_read")),
        )
        if note:
            # Truncated: report what was actually returned, not the file's full
            # length, so the UI summary and the model both see the real size.
            # Keep "Read <n> lines from <path>" contiguous for path extraction.
            shown = content.count("\n") + 1
            header = (
                f"✓ Read {shown} lines from {filepath} "
                f"(lines 1-{shown}, truncated from {total_lines}):"
            )
        else:
            header = f"✓ Read {total_lines} lines from {filepath}:"
        result = {
            "success": True,
            "file_read_complete": not bool(note),
            "output": f"{header}\n\n{content}{note}",
        }
        if self._last_tool_output_path:
            result["tool_output_path"] = self._last_tool_output_path
        result["file_content_hash"] = file_content_hash
        return result

    def _execute_grep(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Execute grep file operation (search for pattern in file).

        Args:
            operation: Operation data

        Returns:
            Result dictionary with matching lines
        """
        filepath = operation.get("file")
        pattern = operation.get("pattern")
        case_insensitive = operation.get("case_insensitive", False)

        # Validation
        if not filepath:
            return {"success": False, "error": "Missing file path"}

        if not pattern:
            return {"success": False, "error": "Missing search pattern"}

        # Allow grepping from ~/.kollab/ (agent/skill files)
        is_valid, error, filepath = self.validate_file_path(
            filepath, allow_kollabor_config=True
        )
        if not is_valid:
            return {"success": False, "error": error}

        is_valid, error = self._validate_text_file(
            filepath, "grep", self.max_read_size_mb
        )
        if not is_valid:
            return {"success": False, "error": error}

        # Read file and search for pattern
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                lines = f.readlines()
        except Exception as e:
            return {"success": False, "error": f"Failed to read file: {str(e)}"}

        # Search for pattern in each line
        import re

        matches = []
        flags = re.IGNORECASE if case_insensitive else 0

        try:
            regex = re.compile(pattern, flags)
        except re.error as e:
            return {"success": False, "error": f"Invalid regex pattern: {str(e)}"}

        for line_num, line in enumerate(lines, start=1):
            if regex.search(line):
                # Remove trailing newline for cleaner display
                matches.append((line_num, line.rstrip("\n")))

        # Build result output
        if not matches:
            return {
                "success": True,
                "output": f"✓ No matches found for '{pattern}' in {filepath}",
            }

        match_count = len(matches)
        result_lines = [
            f"✓ Found {match_count} match{'es' if match_count != 1 else ''} for '{pattern}' in {filepath}:\n"
        ]

        # Show up to 50 matches
        for line_num, line_content in matches[:50]:
            result_lines.append(f"{line_num}: {line_content}")

        if len(matches) > 50:
            result_lines.append(f"\n... ({len(matches) - 50} more matches)")

        return {"success": True, "output": "\n".join(result_lines)}
