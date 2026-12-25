"""Tool execution engine for terminal commands, MCP tools, and file operations.

Provides unified execution interface for terminal commands, MCP tool calls, and
file operations with proper error handling, logging, and result processing.
"""

import asyncio
import contextlib
import errno
import hashlib
import logging
import math
import os
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, Iterator, List, Optional
from urllib.parse import unquote

from kollabor_ai.message_content import EphemeralAudioStore, EphemeralImageStore, MessageContentError
from kollabor_events.models import EventType

from .file_operations_executor import FileOperationsExecutor
from .mcp_identity import canonical_mcp_name, make_canonical_mcp_name, resolve_mcp_name, scope_allows_mcp_tool
from .mcp_integration import MCPIntegration
from .runtime import AgentToolScope, get_agent_tool_scope, room_reply_allowed_by_run
from .sandbox_gate import SandboxGate
from .shell_executor import ShellExecutor
from .tool_call_contract import native_mcp_media
from .tool_output_budget import ToolOutputArtifactStore
from .voice_admission import is_voice_origin
from .voice_tool_policy import (
    _SHELL_OPERATOR_CHARS,
    MAX_VOICE_COMMAND_BYTES,
    MAX_VOICE_COMMAND_SECONDS,
    MAX_VOICE_OUTPUT_BYTES,
    VoiceTerminalPlan,
    VoiceToolDecision,
    VoiceToolExecutionGuard,
    _git_leaves_project,
    _has_unsafe_ls_flags,
    _is_hard_blocked,
    _is_path_qualified_executable,
    _is_read_only_action,
    _resolve_trusted_executable,
)
from .yes_approval import NEEDS_YES, NOT_IN_HIDDEN_TURN, YesApprovals, call_approval

logger = logging.getLogger(__name__)


class ToolExecutionResult:
    """Result of tool execution."""

    def __init__(
        self,
        tool_id: str,
        tool_type: str,
        success: bool,
        output: str = "",
        error: str = "",
        execution_time: float = 0.0,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        """Initialize tool execution result.

        Args:
            tool_id: Unique identifier for the tool
            tool_type: Type of tool (terminal, mcp_tool, file_edit, etc.)
            success: Whether execution was successful
            output: Tool output/result
            error: Error message if failed
            execution_time: Execution time in seconds
            metadata: Additional metadata (e.g., diff_info for file edits)
        """
        self.tool_id = tool_id
        self.tool_type = tool_type
        self.success = success
        self.output = output
        self.error = error
        self.execution_time = execution_time
        self.metadata = metadata or {}
        self.timestamp = time.time()

    def to_dict(self) -> Dict[str, Any]:
        """Convert result to dictionary."""
        return {
            "tool_id": self.tool_id,
            "tool_type": self.tool_type,
            "success": self.success,
            "output": self.output,
            "error": self.error,
            "execution_time": self.execution_time,
            "timestamp": self.timestamp,
        }

    def __str__(self) -> str:
        """String representation of result."""
        status = "SUCCESS" if self.success else "FAILED"
        return (
            f"[{status}] {self.tool_type}:{self.tool_id} ({self.execution_time:.2f}s)"
        )


def _is_blocked_kollab_spawn(
    command: str, *, background: bool = False, _depth: int = 0
) -> bool:
    """Detect Kollab launches through common wrappers using a shell-text heuristic."""
    import ast
    import base64
    import re
    import shlex

    assignment = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
    shell_names = {"sh", "bash", "dash", "zsh", "ksh"}
    python_name = re.compile(r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?")
    separators = {";", "&", "&&", "|", "||", "(", ")"}
    heredoc_body_ranges: list[tuple[int, int]] = []

    def basename(token: str) -> str:
        return token.replace("\\", "/").rsplit("/", 1)[-1].lower()

    def suspicious_launch(text: str, is_background: bool) -> bool:
        target = re.search(
            r"\b(?:kollab|main\.py|kollabor_cli_main)\b", text, re.IGNORECASE
        )
        dangerous = re.search(
            r"(?<![\w-])-a\S*|(?<![\w-])-d(?==|[^\w-]|$)|"
            r"(?<![\w-])--ag(?:e(?:n(?:t)?)?)?(?==|[^\w-]|$)|"
            r"(?<![\w-])--det(?:a(?:c(?:h(?:e(?:d)?)?)?)?)?(?==|[^\w-]|$)|"
            r"--hub(?:=|\s+)(?:stop|kill)(?:\s+|=)all",
            text,
            re.IGNORECASE,
        )
        return bool(target and (is_background or dangerous))

    def substitution_end(text: str, opening_index: int) -> int | None:
        frames = [
            {
                "depth": 1,
                "single": False,
                "double": False,
                "ansi": False,
                "heredocs": [],
            }
        ]
        index = opening_index + 2

        def comment_starts_word(comment_index: int) -> bool:
            previous = comment_index - 1
            if previous < 0 or text[previous] in ";|&(":
                return True
            if not text[previous].isspace():
                return False
            if text[previous] not in " \t":
                return True
            slash_count = 0
            while (
                previous > slash_count
                and text[previous - slash_count - 1] == "\\"
            ):
                slash_count += 1
            return slash_count % 2 == 0

        def heredoc_delimiter(operator_end: int) -> tuple[str, bool] | None:
            cursor = operator_end
            strip_tabs = text.startswith("-", cursor)
            if strip_tabs:
                cursor += 1
            while cursor < len(text) and text[cursor] in " \t":
                cursor += 1
            delimiter: list[str] = []
            quote: str | None = None
            while cursor < len(text):
                char = text[cursor]
                if quote is not None:
                    if char == quote:
                        quote = None
                    else:
                        delimiter.append(char)
                    cursor += 1
                    continue
                if char in "'\"":
                    quote = char
                    cursor += 1
                    continue
                if char == "\\":
                    if cursor + 1 >= len(text):
                        return None
                    if text[cursor + 1] == "\n":
                        cursor += 2
                        continue
                    delimiter.append(text[cursor + 1])
                    cursor += 2
                    continue
                if char.isspace() or char in ";|&()<>":
                    break
                delimiter.append(char)
                cursor += 1
            if quote is not None or not delimiter:
                return None
            return "".join(delimiter), strip_tabs

        def skip_heredocs(cursor: int, heredocs: list[tuple[str, bool]]) -> int | None:
            for delimiter, strip_tabs in heredocs:
                while cursor < len(text):
                    line_end = text.find("\n", cursor)
                    if line_end < 0:
                        line_end = len(text)
                    line = text[cursor:line_end]
                    candidate = line.lstrip("\t") if strip_tabs else line
                    if candidate == delimiter:
                        cursor = line_end + 1 if line_end < len(text) else line_end
                        break
                    if line_end == len(text):
                        return None
                    cursor = line_end + 1
                else:
                    return None
            return cursor

        while index < len(text):
            frame = frames[-1]
            char = text[index]

            if frame["ansi"]:
                if char == "\\":
                    index += 2
                    continue
                if char == "'":
                    frame["ansi"] = False
                index += 1
                continue
            if char == "\\" and not frame["single"]:
                index += 2
                continue
            if frame["single"]:
                if char == "'":
                    frame["single"] = False
                index += 1
                continue
            if frame["double"]:
                if char == '"':
                    frame["double"] = False
                elif text.startswith("$(", index):
                    frames.append(
                        {
                            "depth": 1,
                            "single": False,
                            "double": False,
                            "ansi": False,
                            "heredocs": [],
                        }
                    )
                    index += 2
                    continue
                index += 1
                continue
            if text.startswith("$'", index):
                frame["ansi"] = True
                index += 2
                continue
            if char == "'":
                frame["single"] = True
            elif char == '"':
                frame["double"] = True
            elif text.startswith("<<", index) and not text.startswith("<<<", index):
                delimiter = heredoc_delimiter(index + 2)
                if delimiter is None:
                    return None
                frame["heredocs"].append(delimiter)
                index += 2
                continue
            elif char == "#" and comment_starts_word(index):
                newline = text.find("\n", index)
                if newline < 0:
                    return None
                index = newline
                continue
            elif text.startswith(("$(", "<(", ">("), index):
                frames.append(
                    {
                        "depth": 1,
                        "single": False,
                        "double": False,
                        "ansi": False,
                        "heredocs": [],
                    }
                )
                index += 2
                continue
            elif char == "\n" and frame["heredocs"]:
                next_index = skip_heredocs(index + 1, frame["heredocs"])
                if next_index is None:
                    return None
                frame["heredocs"].clear()
                index = next_index
                continue
            elif char == "(":
                frame["depth"] += 1
            elif char == ")":
                frame["depth"] -= 1
                if frame["depth"] == 0:
                    if len(frames) == 1:
                        return index
                    frames.pop()
            index += 1
        return None

    def closing_backtick(text: str, opening_index: int) -> int | None:
        index = opening_index + 1
        while index < len(text):
            if text[index] == "\\":
                index += 2
            elif text[index] == "`":
                return index
            else:
                index += 1
        return None

    def shell_substitutions_blocked(
        text: str, is_background: bool, depth: int
    ) -> bool:
        in_single = False
        in_double = False
        pending_heredocs: list[tuple[str | None, bool, bool]] = []
        active_heredocs: list[tuple[str | None, bool, bool]] = []
        heredoc_header = False
        heredoc_body_start: int | None = None
        index = 0

        def read_heredoc_delimiter(
            operator_end: int,
        ) -> tuple[str | None, bool, bool]:
            delimiter_index = operator_end
            strip_tabs = text.startswith("-", delimiter_index)
            if strip_tabs:
                delimiter_index += 1
            while delimiter_index < len(text) and text[delimiter_index] in " \t":
                delimiter_index += 1

            delimiter: list[str] = []
            quote: str | None = None
            was_quoted = False
            while delimiter_index < len(text):
                char = text[delimiter_index]
                if quote is not None:
                    if char == quote:
                        quote = None
                    else:
                        delimiter.append(char)
                    delimiter_index += 1
                    continue
                if char in "'\"":
                    quote = char
                    was_quoted = True
                    delimiter_index += 1
                    continue
                if char == "\\":
                    was_quoted = True
                    if delimiter_index + 1 >= len(text):
                        return None, strip_tabs, True
                    escaped = text[delimiter_index + 1]
                    if escaped == "\n":
                        delimiter_index += 2
                        continue
                    if (
                        escaped == "\r"
                        and delimiter_index + 2 < len(text)
                        and text[delimiter_index + 2] == "\n"
                    ):
                        delimiter_index += 3
                        continue
                    delimiter.append(escaped)
                    delimiter_index += 2
                    continue
                if char.isspace() or char in ";|&()<>":
                    break
                delimiter.append(char)
                delimiter_index += 1

            if quote is not None or not delimiter:
                return None, strip_tabs, True
            return "".join(delimiter), strip_tabs, not was_quoted

        def read_heredoc_body(
            body_start: int, heredoc: tuple[str | None, bool, bool]
        ) -> tuple[str, int, int]:
            delimiter, strip_tabs, _expands = heredoc
            line_start = body_start
            while line_start < len(text):
                line_end = text.find("\n", line_start)
                if line_end < 0:
                    line_end = len(text)
                line = text[line_start:line_end]
                candidate = line.lstrip("\t") if strip_tabs else line
                if delimiter is not None and candidate == delimiter:
                    next_index = line_end + 1 if line_end < len(text) else line_end
                    return text[body_start:line_start], next_index, line_start
                if line_end == len(text):
                    break
                line_start = line_end + 1
            return text[body_start:], len(text), len(text)

        def heredoc_substitutions_blocked(body: str) -> bool:
            body_index = 0
            while body_index < len(body):
                if (
                    body[body_index] == "\\"
                    and body_index + 1 < len(body)
                    and body[body_index + 1] in {"$", "`", "\\", "\n"}
                ):
                    body_index += 2
                    continue
                if body.startswith("$(", body_index):
                    end = substitution_end(body, body_index)
                    nested = (
                        body[body_index + 2 : end]
                        if end is not None
                        else body[body_index + 2 :]
                    )
                    if _is_blocked_kollab_spawn(
                        nested, background=is_background, _depth=depth + 1
                    ):
                        return True
                    if end is None and suspicious_launch(nested, is_background):
                        return True
                    body_index = end + 1 if end is not None else len(body)
                    continue
                if body[body_index] == "`":
                    end = closing_backtick(body, body_index)
                    nested = (
                        body[body_index + 1 : end]
                        if end is not None
                        else body[body_index + 1 :]
                    )
                    if _is_blocked_kollab_spawn(
                        nested, background=is_background, _depth=depth + 1
                    ):
                        return True
                    if end is None and suspicious_launch(nested, is_background):
                        return True
                    body_index = end + 1 if end is not None else len(body)
                    continue
                body_index += 1
            return False

        def comment_starts_shell_word(comment_index: int) -> bool:
            previous = comment_index - 1
            while previous >= 0:
                if (
                    text[previous] == "\n"
                    and previous > 0
                    and text[previous - 1] == "\\"
                ):
                    previous -= 2
                    continue
                if (
                    text[previous] == "\n"
                    and previous > 1
                    and text[previous - 1] == "\r"
                    and text[previous - 2] == "\\"
                ):
                    previous -= 3
                    continue
                break
            if previous < 0 or text[previous] in ";|&(":
                return True
            if not text[previous].isspace():
                return False
            if text[previous] not in " \t":
                return True
            slash_count = 0
            while previous > slash_count and text[previous - slash_count - 1] == "\\":
                slash_count += 1
            return slash_count % 2 == 0

        while index < len(text):
            if active_heredocs and index == heredoc_body_start:
                heredoc = active_heredocs.pop(0)
                body_start = index
                body, index, body_end = read_heredoc_body(index, heredoc)
                heredoc_body_ranges.append((body_start, body_end))
                if heredoc[2] and heredoc_substitutions_blocked(body):
                    return True
                heredoc_body_start = index if active_heredocs else None
                continue

            char = text[index]
            if char == "\\" and not in_single:
                index += 2
                continue
            if not in_single and not in_double and text.startswith("$'", index):
                index += 2
                while index < len(text):
                    if text[index] == "\\":
                        index += 2
                    elif text[index] == "'":
                        index += 1
                        break
                    else:
                        index += 1
                continue
            if char == "'" and not in_double:
                in_single = not in_single
                index += 1
                continue
            if char == '"' and not in_single:
                in_double = not in_double
                index += 1
                continue

            if (
                not in_single
                and not in_double
                and text.startswith("<<", index)
                and not text.startswith("<<<", index)
            ):
                pending_heredocs.append(read_heredoc_delimiter(index + 2))
                heredoc_header = True
            if (
                char == "#"
                and not in_single
                and not in_double
                and comment_starts_shell_word(index)
            ):
                newline = text.find("\n", index)
                if newline < 0:
                    return False
                if heredoc_header:
                    active_heredocs.extend(
                        pending_heredocs or [(None, False, True)]
                    )
                    pending_heredocs.clear()
                    heredoc_header = False
                    heredoc_body_start = newline + 1
                index = newline + 1
                continue
            if char == "\n":
                if heredoc_header:
                    active_heredocs.extend(
                        pending_heredocs or [(None, False, True)]
                    )
                    pending_heredocs.clear()
                    heredoc_header = False
                    heredoc_body_start = index + 1
                index += 1
                continue

            if char == "`" and not in_single:
                end = closing_backtick(text, index)
                nested = (
                    text[index + 1 : end]
                    if end is not None
                    else text[index + 1 :]
                )
                if _is_blocked_kollab_spawn(
                    nested, background=is_background, _depth=depth + 1
                ):
                    return True
                if end is None and suspicious_launch(nested, is_background):
                    return True
                index = end + 1 if end is not None else len(text)
                continue

            is_command_substitution = not in_single and text.startswith("$(", index)
            is_process_substitution = (
                not in_single
                and not in_double
                and char in "<>"
                and text.startswith("(", index + 1)
            )
            if is_command_substitution or is_process_substitution:
                end = substitution_end(text, index)
                body = text[index + 2 : end] if end is not None else text[index + 2 :]
                if _is_blocked_kollab_spawn(
                    body, background=is_background, _depth=depth + 1
                ):
                    return True
                if end is None:
                    return suspicious_launch(body, is_background)
                index = end + 1
                continue
            index += 1
        return False

    def blocked_args(args: list[str], is_background: bool) -> bool:
        if is_background:
            return True
        lowered = [str(arg).lower() for arg in args]
        # Shell indirection such as eval is outside this text heuristic;
        # cli_main also checks launch context at runtime.
        for index, arg in enumerate(lowered):
            if arg == "--":
                break
            option = arg.split("=", 1)[0]
            if arg.startswith("-a") and not arg.startswith("--"):
                return True
            if option == "-d" or (
                option.startswith(("--ag", "--det"))
                and any(long_option.startswith(option) for long_option in ("--agent", "--detached"))
            ):
                return True
            if option == "--hub":
                tail = lowered[index + 1:]
                if "=" in arg:
                    action = arg.split("=", 1)[1]
                elif tail:
                    action, tail = tail[0], tail[1:]
                else:
                    continue
                if action in {"stop", "kill"}:
                    return bool(tail and tail[0] == "all")
                # Hub subcommands own the rest of argv. In particular, msg
                # text is free text and may look like a Kollab launch flag.
                return False
        return False

    def python_code_spawns(code: str, is_background: bool, depth: int) -> bool:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return False
        spawn_calls = {
            "Popen",
            "run",
            "call",
            "check_call",
            "check_output",
            "system",
            "exec",
            "execv",
            "execve",
            "execvp",
            "execvpe",
            "getoutput",
            "popen",
            "create_subprocess_exec",
            "create_subprocess_shell",
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            name = (
                function.id
                if isinstance(function, ast.Name)
                else getattr(function, "attr", "")
            )
            if name not in spawn_calls and not name.startswith(("spawn", "exec")):
                continue

            shell_mode: bool | None = False
            shell_keyword = next(
                (keyword.value for keyword in node.keywords if keyword.arg == "shell"),
                None,
            )
            shell_argument = shell_keyword
            if shell_argument is None and len(node.args) > 8:
                shell_argument = node.args[8]
            if shell_argument is not None:
                try:
                    shell_mode = bool(ast.literal_eval(shell_argument))
                except (ValueError, TypeError):
                    shell_mode = None

            for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
                try:
                    value = ast.literal_eval(argument)
                except ValueError, TypeError:
                    continue
                if isinstance(value, str):
                    if _is_blocked_kollab_spawn(
                        value, background=is_background, _depth=depth + 1
                    ):
                        return True
                elif isinstance(value, (list, tuple)) and all(
                    isinstance(item, str) for item in value
                ):
                    if shell_mode is True and value and _is_blocked_kollab_spawn(
                        value[0], background=is_background, _depth=depth + 1
                    ):
                        return True
                    if scan_tokens(
                        list(value),
                        is_background,
                        depth + 1,
                        scan_substitutions=shell_mode is None,
                    ):
                        return True
        return False

    def unwrap(
        tokens: list[str], is_background: bool, depth: int
    ) -> tuple[list[str], bool]:
        tokens = list(tokens)
        while tokens:
            executable = basename(tokens[0]).removesuffix(".exe")
            if assignment.match(tokens[0]):
                tokens = tokens[1:]
                continue

            if executable == "env":
                index = 1
                while index < len(tokens):
                    token = tokens[index]
                    if token == "--":
                        index += 1
                        break
                    if token in {"-u", "--unset", "-C", "--chdir"}:
                        index += 2
                    elif token.startswith("--unset=") or token.startswith("--chdir="):
                        index += 1
                    elif token in {"-S", "--split-string"} and index + 1 < len(tokens):
                        return [], _is_blocked_kollab_spawn(
                            tokens[index + 1],
                            background=is_background,
                            _depth=depth + 1,
                        )
                    elif token.startswith("-") or assignment.match(token):
                        index += 1
                    else:
                        break
                tokens = tokens[index:]
                continue
            if executable == "nohup":
                tokens = tokens[1:]
                if tokens and tokens[0] == "--":
                    tokens = tokens[1:]
                continue
            if executable == "setsid":
                index = 1
                while index < len(tokens) and tokens[index].startswith("-"):
                    index += 1
                tokens = tokens[index:]
                continue
            if executable == "time":
                index = 1
                while index < len(tokens) and tokens[index].startswith("-"):
                    if tokens[index] in {"-f", "--format", "-o", "--output"}:
                        index += 2
                    elif tokens[index] == "--":
                        index += 1
                        break
                    else:
                        index += 1
                tokens = tokens[index:]
                continue
            if executable == "stdbuf":
                index = 1
                while index < len(tokens) and tokens[index].startswith("-"):
                    if tokens[index] in {"-i", "-o", "-e"}:
                        index += 2
                    elif tokens[index] == "--":
                        index += 1
                        break
                    else:
                        index += 1
                tokens = tokens[index:]
                continue
            if executable in {"command", "exec"}:
                index = 1
                while index < len(tokens) and tokens[index].startswith("-"):
                    token = tokens[index]
                    if token == "--":
                        index += 1
                        break
                    if executable == "exec" and token in {"-a", "--argv0"}:
                        index += 2
                    elif executable == "exec" and token in {"-c", "-l"}:
                        index += 1
                    elif executable == "command" and token in {"-p", "-v", "-V"}:
                        index += 1
                    else:
                        break
                tokens = tokens[index:]
                continue
            if executable == "xargs":
                index = 1
                value_options = {
                    "-a",
                    "--arg-file",
                    "-I",
                    "--replace",
                    "-L",
                    "--max-lines",
                    "-n",
                    "--max-args",
                    "-d",
                    "--delimiter",
                    "-P",
                    "--max-procs",
                }
                while index < len(tokens):
                    token = tokens[index]
                    if token == "--":
                        index += 1
                        break
                    if token in value_options:
                        index += 2
                    elif token.startswith("-"):
                        index += 1
                    else:
                        break
                tokens = tokens[index:]
                continue
            if executable in {"sudo", "doas"}:
                index = 1
                while index < len(tokens) and tokens[index].startswith("-"):
                    if tokens[index] in {
                        "-u",
                        "--user",
                        "-g",
                        "--group",
                        "-h",
                        "--host",
                        "-p",
                        "--prompt",
                    }:
                        index += 2
                    else:
                        index += 1
                tokens = tokens[index:]
                continue
            if executable == "nice":
                index = 1
                while index < len(tokens) and tokens[index].startswith("-"):
                    index += 2 if tokens[index] in {"-n", "--adjustment"} else 1
                tokens = tokens[index:]
                continue
            if executable == "timeout":
                index = 1
                while index < len(tokens) and tokens[index].startswith("-"):
                    index += (
                        2
                        if tokens[index] in {"-k", "--kill-after", "-s", "--signal"}
                        else 1
                    )
                if index < len(tokens):
                    index += 1  # timeout duration
                tokens = tokens[index:]
                continue
            if (
                executable in {"uv", "poetry", "pipenv", "pipx"}
                and len(tokens) > 1
                and tokens[1] == "run"
            ):
                tokens = tokens[2:]
                continue
            break
        return tokens, False

    def inspect_windows_wrapper(
        executable: str, args: list[str], is_background: bool, depth: int
    ) -> bool | None:
        if executable in shell_names or python_name.fullmatch(executable):
            return None

        # Search patterns and Git directory flags are data, but rg can execute
        # a preprocessor, and Git configuration or a grep pager can execute
        # commands. Inspect those values separately. Shell substitutions are
        # also checked by scan_tokens' separate pass.
        if executable in {"grep", "egrep", "fgrep", "rg", "git"}:
            git_command_index = 0
            if executable == "git":
                global_options_with_values = {
                    "-C",
                    "-c",
                    "--git-dir",
                    "--work-tree",
                    "--namespace",
                    "--super-prefix",
                    "--config-env",
                }
                while git_command_index < len(args):
                    item = args[git_command_index]
                    if item in global_options_with_values:
                        git_command_index += 2
                    elif item.startswith("-"):
                        git_command_index += 1
                    else:
                        break
            git_is_grep = (
                executable == "git"
                and git_command_index < len(args)
                and args[git_command_index] == "grep"
            )
            for index, argument in enumerate(args):
                if argument == "--":
                    break
                value = None
                if executable == "rg":
                    if argument.startswith("--pre="):
                        value = argument.partition("=")[2]
                    elif argument == "--pre" and index + 1 < len(args):
                        value = args[index + 1]
                elif executable == "git":
                    if index < git_command_index:
                        if argument == "-c" and index + 1 < len(args):
                            value = args[index + 1]
                        elif argument.startswith("-c") and len(argument) > 2:
                            value = argument[2:]
                    elif git_is_grep:
                        if argument.startswith("--open-files-in-pager="):
                            value = argument.partition("=")[2]
                        elif argument.startswith("-O") and len(argument) > 2:
                            value = argument[2:]
                        elif argument in {
                            "--open-files-in-pager",
                            "-O",
                        } and index + 1 < len(args):
                            value = args[index + 1]
                if value and suspicious_launch(value, is_background):
                    return True
            return None

        def inspect_command(command_text: str) -> bool:
            return _is_blocked_kollab_spawn(
                command_text, background=is_background, _depth=depth + 1
            )

        def suspicious_wrapper() -> bool:
            return suspicious_launch(f"{executable} {' '.join(args)}", is_background)

        if executable in {"powershell", "pwsh"}:
            index = 0
            while index < len(args):
                option = args[index].lower()
                if option in {
                    "-noprofile",
                    "-nop",
                    "-nologo",
                    "-nol",
                    "-noexit",
                    "-noe",
                    "-noninteractive",
                    "-noni",
                }:
                    index += 1
                    continue

                if option in {"-command", "-commandwithargs", "-c"}:
                    command_text = " ".join(args[index + 1 :]).strip()
                    return command_text == "-" or (
                        bool(command_text) and inspect_command(command_text)
                    )

                if option in {"-encodedcommand", "-enc", "-ec", "-e"}:
                    if index + 1 >= len(args):
                        return True
                    try:
                        command_text = (
                            base64.b64decode(args[index + 1], validate=True)
                            .decode("utf-16le")
                            .lstrip("\ufeff")
                        )
                    except ValueError:
                        return True
                    return inspect_command(command_text)

                if option in {
                    "-executionpolicy",
                    "-ep",
                    "-inputformat",
                    "-if",
                    "-outputformat",
                    "-of",
                    "-version",
                    "-v",
                }:
                    if index + 1 >= len(args):
                        return suspicious_wrapper()
                    index += 2
                    continue

                if option.startswith("-"):
                    return suspicious_wrapper()
                return inspect_command(" ".join(args[index:]))
            return False

        if executable == "cmd":
            index = 0
            while index < len(args):
                option = args[index].lower()
                if option in {"/d", "/s", "/q", "/a", "/u"}:
                    index += 1
                    continue
                if option in {"/c", "/k"}:
                    command_text = " ".join(args[index + 1 :]).strip()
                    return bool(command_text) and inspect_command(command_text)
                if option.startswith("/"):
                    return suspicious_wrapper()
                return inspect_command(" ".join(args[index:]))
            return False

        wrapper_options = {
            "-c",
            "-command",
            "-commandwithargs",
            "-e",
            "-ec",
            "-enc",
            "-encodedcommand",
            "/c",
            "/k",
        }
        normalized = [argument.lower().split("=", 1)[0] for argument in args]
        # Outside PowerShell, the short -e flag belongs to many ordinary
        # programs. Inspect its payload instead of rejecting every occurrence;
        # retain conservative handling for less ambiguous encoded flags.
        encoded_options = {
            "-e",
            "-ec",
            "-enc",
            "-encodedcommand",
            "--ec",
            "--enc",
            "--encodedcommand",
        }
        for index, option in enumerate(normalized):
            if option not in encoded_options:
                continue
            # Only short -e overlaps broadly with ordinary programs. Keep
            # other encoded flags and unfamiliar shells conservative.
            if option != "-e" or executable.endswith("shell"):
                return True
            _, has_inline_value, inline_value = args[index].partition("=")
            if has_inline_value:
                payload = inline_value
            elif index + 1 < len(args):
                payload = args[index + 1]
            else:
                continue
            # Inline runtimes (for example node's eval flag) execute plain
            # source rather than PowerShell base64; keep their launches gated.
            if suspicious_launch(payload, is_background):
                return True
            try:
                command_text = (
                    base64.b64decode(payload, validate=True)
                    .decode("utf-16le")
                    .lstrip("\ufeff")
                )
            except ValueError:
                continue
            if inspect_command(command_text):
                return True
        command_options = wrapper_options - encoded_options
        if any(option in command_options for option in normalized):
            return suspicious_wrapper()
        return None

    def inspect_segment(tokens: list[str], is_background: bool, depth: int) -> bool:
        if not tokens:
            return False
        tokens, nested_result = unwrap(tokens, is_background, depth)
        if nested_result:
            return True
        if not tokens:
            return False

        executable = basename(tokens[0]).removesuffix(".exe")
        args = tokens[1:]
        windows_result = inspect_windows_wrapper(executable, args, is_background, depth)
        if windows_result is not None:
            return windows_result
        if executable in shell_names:
            for index, token in enumerate(args[:-1]):
                if token == "-c" or (
                    token.startswith("-")
                    and not token.startswith("--")
                    and "c" in token[1:]
                ):
                    return _is_blocked_kollab_spawn(
                        args[index + 1], background=is_background, _depth=depth + 1
                    )
            return False

        if python_name.fullmatch(executable):
            index = 0
            while index < len(args):
                token = args[index]
                if token == "-c" and index + 1 < len(args):
                    return python_code_spawns(args[index + 1], is_background, depth)
                if token == "-m" and index + 1 < len(args):
                    module = args[index + 1].split(":", 1)[0].lower()
                    if module in {"kollabor_cli_main", "kollabor"}:
                        return blocked_args(args[index + 2 :], is_background)
                    return False
                if token in {"-X", "-W"}:
                    index += 2
                    continue
                if token.startswith("-"):
                    index += 1
                    continue
                script = basename(token)
                if script in {"main.py", "kollabor_cli_main.py", "kollabor_cli_main"}:
                    return blocked_args(args[index + 1 :], is_background)
                return False
            return False

        if executable in {
            "kollab",
            "main.py",
            "kollabor_cli_main",
            "kollabor_cli_main.py",
        }:
            return blocked_args(args, is_background)
        return False

    def scan_tokens(
        tokens: list[str],
        is_background: bool,
        depth: int,
        *,
        scan_substitutions: bool = True,
    ) -> bool:
        if depth > 8:
            return suspicious_launch(" ".join(tokens), is_background)
        segment: list[str] = []
        for index, token in enumerate(tokens):
            # shlex separates the ampersand in fd duplication (2>&1), but
            # that ampersand is a redirection, not a background operator.
            is_fd_dup = (
                token == "&"
                and index > 0
                and index + 1 < len(tokens)
                and re.fullmatch(r"\d*[<>]", tokens[index - 1])
                and re.fullmatch(r"(?:\d+-?|-)", tokens[index + 1])
            )
            if is_fd_dup:
                segment.append(token)
            elif token in separators:
                if inspect_segment(segment, is_background or token == "&", depth):
                    return True
                segment = []
            else:
                segment.append(token)
        if inspect_segment(segment, is_background, depth):
            return True

        # Keep the conservative marker scan for already-tokenized argv lists.
        # Shell strings are scanned before shlex removes their quote context.
        if scan_substitutions:
            for token in tokens:
                nested_commands = re.findall(r"\$\(([^()]*)\)|[<>]\(([^()]*)\)", token)
                for groups in nested_commands:
                    nested = next((group for group in groups if group), "")
                    if nested and _is_blocked_kollab_spawn(
                        nested, background=is_background, _depth=depth + 1
                    ):
                        return True
        return False

    if _depth > 8:
        return suspicious_launch(command, background)

    if shell_substitutions_blocked(command, background, _depth):
        return True

    token_scan_command = command
    for body_start, body_end in reversed(heredoc_body_ranges):
        masked_body = " " * (body_end - body_start)
        token_scan_command = (
            token_scan_command[:body_start]
            + masked_body
            + token_scan_command[body_end:]
        )

    token_parts: list[str] = []
    token_single = False
    token_double = False
    token_ansi = False
    token_comment = False
    token_index = 0

    def token_comment_starts_word(comment_index: int) -> bool:
        previous = comment_index - 1
        while previous >= 0:
            if (
                token_scan_command[previous] == "\n"
                and previous > 0
                and token_scan_command[previous - 1] == "\\"
            ):
                previous -= 2
                continue
            if (
                token_scan_command[previous] == "\n"
                and previous > 1
                and token_scan_command[previous - 1] == "\r"
                and token_scan_command[previous - 2] == "\\"
            ):
                previous -= 3
                continue
            break
        if previous < 0 or token_scan_command[previous] in ";|&(":
            return True
        if not token_scan_command[previous].isspace():
            return False
        if token_scan_command[previous] not in " \t":
            return True
        slash_count = 0
        while (
            previous > slash_count
            and token_scan_command[previous - slash_count - 1] == "\\"
        ):
            slash_count += 1
        return slash_count % 2 == 0

    while token_index < len(token_scan_command):
        char = token_scan_command[token_index]
        if token_comment:
            if char == "\n":
                token_parts.append("\n;")
                token_comment = False
            else:
                token_parts.append(char)
            token_index += 1
            continue
        if token_ansi:
            if char == "\\":
                token_parts.append(token_scan_command[token_index : token_index + 2])
                token_index += 2
                continue
            if char == "'":
                token_ansi = False
            token_parts.append(char)
            token_index += 1
            continue
        if char == "\\" and not token_single:
            token_parts.append(token_scan_command[token_index : token_index + 2])
            token_index += 2
            continue
        if (
            not token_single
            and not token_double
            and token_scan_command.startswith("$'", token_index)
        ):
            token_parts.append("$'")
            token_ansi = True
            token_index += 2
            continue
        if char == "'" and not token_double:
            token_single = not token_single
        elif char == '"' and not token_single:
            token_double = not token_double
        elif (
            char == "#"
            and not token_single
            and not token_double
            and token_comment_starts_word(token_index)
        ):
            token_comment = True
        if char == "\n" and not token_single and not token_double:
            token_parts.append(";\n")
        else:
            token_parts.append(char)
        token_index += 1
    token_scan_command = "".join(token_parts)

    try:
        lexer = shlex.shlex(token_scan_command, posix=True, punctuation_chars=";&|()")
        lexer.whitespace_split = True
        lexer.commenters = "#"
        tokens = list(lexer)
    except ValueError:
        return suspicious_launch(command, background)
    return scan_tokens(tokens, background, _depth, scan_substitutions=False)


KOLLAB_SPAWN_BLOCK_MESSAGE = (
    "Kollab agent launches, stop-all, and background Kollab commands are "
    "blocked in agent terminals because tools.block_kollab_terminal_spawn is "
    "on. Run informational commands such as `kollab --version` or "
    "`kollab --hub status` in the foreground instead. Use <hub_spawn> to start "
    "peers and /hub stop all to stop agents owned by this caller. Turn the "
    "setting off to allow these commands."
)


def _has_symlink(path: Path) -> bool:
    """True when path, or anything beneath it, is a symbolic link."""
    if os.path.islink(path):
        return True
    if not path.is_dir():
        return False
    return any(
        os.path.islink(os.path.join(dirpath, name))
        for dirpath, dirnames, filenames in os.walk(path)
        for name in (*dirnames, *filenames)
    )


def _workspace_git_dirs(root: Path) -> Optional[tuple[Path, Path, tuple[int, int]]]:
    """Return the (git dir, common dir) that provably belong to root, or None.

    The workspace's `.git` is untrusted content. It is accepted only as a real
    repository directory. A `.git` file can name an administrative directory
    whose common object store belongs to a different checkout, even when its
    `gitdir` backlink names this workspace. A `commondir` in a repository
    directory, a symbolic link, or an alternate object store could also make Git
    read another repository, so each one refuses.
    """
    dotgit = root / ".git"
    try:
        dotgit_stat = os.lstat(dotgit)
    except OSError:
        return None
    if not stat.S_ISDIR(dotgit_stat.st_mode):
        return None
    gitdir = common = dotgit
    if os.path.lexists(dotgit / "commondir"):
        return None
    if not (gitdir / "HEAD").is_file() or not (common / "objects").is_dir():
        return None
    if os.path.lexists(common / "objects" / "info" / "alternates"):
        return None
    entries = [
        gitdir / "HEAD",
        gitdir / "index",
        *gitdir.glob("sharedindex.*"),
        common / "objects",
        common / "refs",
        common / "packed-refs",
        common / "info",
        common / "config",
    ]
    if any(_has_symlink(entry) for entry in entries):
        return None
    return gitdir, common, (dotgit_stat.st_dev, dotgit_stat.st_ino)


def _open_nofollow(directory_fd: int, relative: str, *, directory: bool) -> int:
    """Open a relative path one component at a time, refusing a link at every step.

    Each component is opened with O_NOFOLLOW relative to the descriptor before it, so
    a symbolic link swapped in after validation fails the open instead of being
    followed out of the workspace's Git metadata. The caller owns the descriptor.
    """
    names = relative.split("/")
    current, owned = directory_fd, False
    try:
        for position, name in enumerate(names):
            if directory or position < len(names) - 1:
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            else:
                # O_NONBLOCK stops a planted FIFO from blocking the open; fstat rejects it.
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            child = os.open(name, flags, dir_fd=current)
            if owned:
                os.close(current)
            current, owned = child, True
        return current
    except BaseException:
        if owned:
            os.close(current)
        raise


@contextlib.contextmanager
def _nofollow_directory(
    path: Path, *, expected_identity: Optional[tuple[int, int]] = None
) -> Iterator[int]:
    """Yield a descriptor for an absolute directory with no link in any component."""
    anchor_fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fd = _open_nofollow(anchor_fd, path.relative_to(path.anchor).as_posix(), directory=True)
    finally:
        os.close(anchor_fd)
    try:
        if expected_identity is not None:
            info = os.fstat(fd)
            if (info.st_dev, info.st_ino) != expected_identity:
                raise OSError(errno.ESTALE, "Git metadata directory changed during inspection")
        yield fd
    finally:
        os.close(fd)


def _copy_file_at(directory_fd: int, relative: str, destination: Path) -> bool:
    """Copy a regular file beneath directory_fd. Returns False when it does not exist."""
    try:
        source_fd = _open_nofollow(directory_fd, relative, directory=False)
    except FileNotFoundError:
        return False
    try:
        if not stat.S_ISREG(os.fstat(source_fd).st_mode):
            raise OSError(errno.EINVAL, f"Git metadata {relative} is not a regular file")
        with os.fdopen(os.dup(source_fd), "rb") as source, open(destination, "xb") as target:
            shutil.copyfileobj(source, target)
    finally:
        os.close(source_fd)
    return True


def _link_or_copy_at(directory_fd: int, name: str, destination: Path) -> None:
    """Hard-link a file beneath directory_fd, copying it when the link crosses devices."""
    try:
        os.link(name, destination, src_dir_fd=directory_fd, follow_symlinks=False)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        _copy_file_at(directory_fd, name, destination)


def _copy_directory_at(directory_fd: int, relative: str, destination: Path) -> None:
    """Copy a directory tree beneath directory_fd. Links and special files refuse."""
    source_fd = _open_nofollow(directory_fd, relative, directory=True)
    try:
        destination.mkdir()
        with os.scandir(source_fd) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    _copy_directory_at(source_fd, entry.name, destination / entry.name)
                elif entry.is_file(follow_symlinks=False):
                    _link_or_copy_at(source_fd, entry.name, destination / entry.name)
                else:
                    raise OSError(errno.EINVAL, f"Git metadata {entry.name} is a link or special file")
    finally:
        os.close(source_fd)


class ToolExecutor:
    """Execute tools with unified interface for terminal, MCP, and file operations.

    Handles execution of terminal commands, MCP tool calls, and file operations
    with proper error handling, timeouts, and result logging.
    """

    def __init__(
        self,
        mcp_integration: MCPIntegration,
        event_bus,
        terminal_timeout: int = 90,
        mcp_timeout: int = 180,
        config=None,
        renderer=None,
        tmux_plugin=None,
        workspace=None,
        image_store: Optional[EphemeralImageStore] = None,
        audio_store: Optional[EphemeralAudioStore] = None,
    ):
        """Initialize tool executor.

        Args:
            mcp_integration: MCP integration instance
            event_bus: Event bus for hook emissions
            terminal_timeout: Timeout for terminal commands in seconds
            mcp_timeout: Timeout for MCP tool calls in seconds
            config: Configuration manager (optional)
            renderer: Terminal renderer for tool execution state (optional)
            tmux_plugin: TmuxPlugin instance for terminal execution (optional)
            workspace: Default working directory for terminal and file tools
        """
        self.mcp_integration = mcp_integration
        self.event_bus = event_bus
        self.terminal_timeout = terminal_timeout
        self.mcp_timeout = mcp_timeout
        self.renderer = renderer  # Store renderer for tool execution state
        self.tmux_plugin = tmux_plugin  # Store tmux plugin reference
        self._config = config
        self.workspace = Path(workspace).expanduser().resolve() if workspace else None
        self._image_store = image_store
        self._audio_store = audio_store

        # Create own shell executor instance (fallback if tmux_plugin not available)
        # Check config for interactive shell mode (sources .zshrc/.bashrc for aliases)
        interactive_shell = False
        if config:
            interactive_shell = config.get("terminal.interactive_shell", False)
        network_access = (
            config.get("tools.agent_shell_sandbox.network", False) is True
            if config
            else False
        )
        self.shell_executor = ShellExecutor(
            interactive=interactive_shell,
            agent_sandbox=False,
            network_access=network_access,
        )
        self.agent_shell_executor = self.shell_executor
        self._voice_tool_guard = VoiceToolExecutionGuard()
        self.yes_approvals = YesApprovals()
        # Promotion gate (#725): off unless sandbox_gate.enabled.
        self.sandbox_gate = SandboxGate(config)
        # Trust All, kept in step by PermissionManager: a voice turn then runs its
        # tools as a typed one does, with no voice list and no spoken yes.
        self.trust_all = False

        # True while a tool is genuinely executing. The TurnWatchdog reads this
        # (like an in-flight API call) so a long-running foreground tool — e.g.
        # a 10-minute build — is never mistaken for a wedged session and
        # interrupted. Independent of the renderer so it works headless.
        self.tool_executing = False

        # Tools executed since the last turn_complete. Counted here because
        # every tool path funnels through execute_tool, and one turn can span
        # several continuation passes.
        self._executed_count = 0

        # File operations executor
        self.file_ops_executor = FileOperationsExecutor(
            config=config,
            workspace=self.workspace,
        )
        self.file_ops_executor.event_bus = event_bus
        self._tool_output_store: Optional[ToolOutputArtifactStore] = None
        self._tool_output_max_chars = 80000
        self._tool_output_preview_chars = 12000

        # Plugin-registered tool handlers (populated via register_plugin_handler)
        self._plugin_handlers: Dict[
            str, Callable[[Dict[str, Any]], Awaitable["ToolExecutionResult"]]
        ] = {}
        # Plugin tool types that tool scopes never block (register_plugin_handler bypass_scope)
        self._scope_exempt_types: set[str] = set()

        # Bundle scope enforcement
        self._bundle_tools: Optional[List[str]] = None
        """If set, only these tool names are allowed. None = all tools allowed."""
        self._mcp_bundle_tools: Optional[List[str]] = None
        self._run_tools: Optional[List[str]] = None
        """Optional per-run scope, intersected with the bundle scope."""
        self._enforce_bundle_scope: bool = True
        """Whether to enforce bundle scope. Can be toggled via config."""
        sync_scope_checker = getattr(self.mcp_integration, "set_executor_scope_checker", None)
        if callable(sync_scope_checker):
            sync_scope_checker(lambda name: self._check_bundle_scope("mcp_tool", tool_name=name) is None)

        # Execution statistics
        self.stats = {
            "total_executions": 0,
            "successful_executions": 0,
            "failed_executions": 0,
            "terminal_executions": 0,
            "mcp_executions": 0,
            "file_op_executions": 0,
            "total_execution_time": 0.0,
        }

        # Cancellation callback - checked between tool executions
        self._cancel_callback = None
        self._operation_observer = None

        # Async callback fired after dynamic tool scope changes (tool
        # loads) so the owner can refresh derived state such as the
        # native API tool schema list. Issue #202.
        self._scope_change_callback: Optional[Callable[[], Awaitable[None]]] = None

        # Track active shell executor so ESC can cancel running subprocesses
        self._active_shell_executor: Optional[ShellExecutor] = None
        self._tool_cancellation_generation = 0
        # Serialize only calls that share mutable subprocess state; independent
        # session-management operations must remain available while they run.
        self._terminal_execution_lock = asyncio.Lock()

        logger.info(
            "Tool executor initialized with terminal, MCP, and file operations support"
        )

    def set_cancel_callback(self, callback):
        """Set callback to check for cancellation requests.

        Args:
            callback: Callable that returns True if cancellation is requested
        """
        self._cancel_callback = callback

    def set_operation_observer(self, observer):
        """Attach a best-effort observer for shared tool execution phases."""
        self._operation_observer = observer

    def _notify_operation_observer(
        self,
        phase: str,
        *,
        tool_data: Dict[str, Any],
        tool_call_id: str,
        tool_call_id_generated: bool,
        operation_generation: int | None = None,
        begin: bool = False,
    ) -> int | None:
        observer = self._operation_observer
        if not callable(observer):
            return None
        try:
            generation = observer(
                phase=phase,
                tool_data=tool_data,
                tool_call_id=tool_call_id,
                tool_call_id_generated=tool_call_id_generated,
                operation_generation=operation_generation,
                begin=begin,
            )
            return generation if isinstance(generation, int) else None
        except Exception:
            # Diagnostics must never alter permission decisions or tool results.
            logger.debug("Tool operation observer failed")
            return None

    def configure_tool_output_store(
        self,
        store: ToolOutputArtifactStore,
        *,
        max_result_chars: int = 80000,
        preview_chars: int = 12000,
    ) -> None:
        """Install the shared lossless tool-output boundary.

        QueueProcessor owns the session/batch budget, while ToolExecutor is the
        earliest common producer boundary. Applying the per-result pass here
        keeps oversized output out of the renderer, hooks, and history.
        """
        self._tool_output_store = store
        self._tool_output_max_chars = max_result_chars
        self._tool_output_preview_chars = preview_chars
        self.file_ops_executor.configure_tool_output_store(
            store,
            preview_chars=preview_chars,
        )

    async def _notify_scope_change(self) -> None:
        """Invoke the scope-change callback, absorbing its failures.

        Best-effort by design: the tool load itself succeeded, and a
        broken refresh must not turn it into an error.
        """
        callback = getattr(self, "_scope_change_callback", None)
        if callback is None:
            return
        try:
            await callback()
        except Exception as e:
            logger.warning("Scope-change callback failed: %s", e)

    def set_scope_change_callback(
        self, callback: Optional[Callable[[], Awaitable[None]]]
    ) -> None:
        """Set an async callback invoked after the dynamic tool scope changes.

        Tool loads (built-in and MCP) mutate the in-memory scope/enable
        state directly, so the native API tool schemas go stale unless
        something reloads them. The coordinator wires this callback to
        its native-tool refresh (issue #202). Failures in the callback
        must never fail the tool load itself.

        Args:
            callback: Async callable taking no arguments, or None to clear.
        """
        self._scope_change_callback = callback

    def set_bundle_scope(self, allowed_tools: Optional[List[str]]) -> None:
        """Set the bundle scope for tool access control.

        Args:
            allowed_tools: List of registry tool names (e.g. ['file-read',
                'terminal', 'hub-msg']) this agent has access to.
                None = all tools allowed (legacy default).
                Any list containing "*" = wildcard, treated as None (all tools allowed).
        """
        if allowed_tools is not None and "*" in allowed_tools:
            allowed_tools = None
        self._bundle_tools = allowed_tools
        self._mcp_bundle_tools = (
            list(allowed_tools.mcp_bundle) if isinstance(allowed_tools, AgentToolScope)
            else list(allowed_tools) if allowed_tools is not None else None
        )
        sync = getattr(self.mcp_integration, "set_executor_bundle_scope", None)
        if callable(sync):
            sync(allowed_tools)
        sync_mcp = getattr(self.mcp_integration, "set_executor_mcp_bundle_scope", None)
        if callable(sync_mcp):
            sync_mcp(self._mcp_bundle_tools)
        logger.debug(
            f"Bundle scope set: {len(allowed_tools) if allowed_tools is not None else 'all'} tools"
        )

    def update_bundle_scope(self, allowed_tools: List[str]) -> None:
        """Update session grants without flattening the MCP declaration."""
        current = self._bundle_tools
        if isinstance(current, AgentToolScope):
            old, new = set(current), set(allowed_tools)
            mcp = [name for name in current.mcp_bundle if name not in old - new]
            mcp.extend(name for name in allowed_tools if name in new - old and name not in mcp)
            self.set_bundle_scope(AgentToolScope(allowed_tools, mcp))
        else:
            self.set_bundle_scope(allowed_tools)

    def clear_bundle_scope(self) -> None:
        """Clear bundle scope, allowing all tools."""
        self.set_bundle_scope(None)

    def set_run_tool_scope(self, allowed_tools: Optional[List[str]]) -> None:
        """Set a per-run tool scope that can only further restrict the bundle."""
        if allowed_tools is not None and "*" in allowed_tools:
            allowed_tools = None
        self._run_tools = list(allowed_tools) if allowed_tools is not None else None
        sync = getattr(self.mcp_integration, "set_run_tool_scope", None)
        if callable(sync):
            sync(self._run_tools)

    # Internal dispatch types that bypass scope checks. ``mcp_tool`` is
    # deliberately absent: external MCP calls are agent-facing and must be
    # denied when a bounded bundle does not grant them.
    _INTERNAL_TYPES = frozenset({
        "malformed_file_op",
        "malformed_tool",
        "unknown",
    })

    def _tool_type_to_registry_name(self, tool_type: str) -> Optional[str]:
        """Convert a tool_type (from dispatch) to a registry tool name.

        Uses the registry's reverse lookup (get_by_native_name,
        get_by_xml_tag) to find the canonical name. Falls back to
        simple underscore-to-hyphen conversion.

        Args:
            tool_type: The 'type' field from parsed tool data.

        Returns:
            Registry-compatible name, or None if it's an internal type.
        """
        if tool_type in {"terminal_status", "terminal_output", "terminal_kill"}:
            return "terminal"
        if tool_type == "hub_reply":
            return "hub-msg"  # the same send, kept in the thread it answers

        # Internal dispatch types — not agent-facing tools
        if tool_type in self._INTERNAL_TYPES:
            return None

        # Try registry reverse lookups
        try:
            from .tool_registry import get_registry
            registry = get_registry()

            # Try native name lookup (handles file_mkdir -> directory)
            tool = registry.get_by_native_name(tool_type)
            if tool:
                return tool.name

            # Try xml tag lookup (handles hub_msg -> hub-msg)
            tool = registry.get_by_xml_tag(tool_type)
            if tool:
                return tool.name
        except Exception:
            pass  # Registry not available — fall through

        # Fallback: simple underscore-to-hyphen
        return tool_type.replace("_", "-")

    def _check_bundle_scope(
        self,
        tool_type: str,
        tool_name: Optional[str] = None,
        command: Optional[str] = None,
        cwd: Optional[str] = None,
    ) -> Optional[str]:
        """Check if a tool_type is allowed by the bundle scope.

        Args:
            tool_type: The dispatch tool type to check.
            tool_name: Optional MCP tool name for per-tool scope checks.

        Returns:
            None if allowed, error message string if denied.
        """
        # A room handler can be exempt from role checks. It still publishes
        # to a peer, so enforce run limits even for XML and unadvertised calls.
        if tool_type in ("room_reply", "room-reply") and not room_reply_allowed_by_run(
            self._run_tools
        ):
            return "This run does not allow the room-reply tool."

        # A plugin run's environment is a hard ceiling even if a later
        # connection dynamically grants a tool to the agent bundle.
        if tool_type == "mcp_tool":
            plugin_limit = get_agent_tool_scope(None)
            registry = getattr(self.mcp_integration, "tool_registry", {})
            if plugin_limit is not None and not scope_allows_mcp_tool(
                plugin_limit, tool_name or "", registry, self._plugin_handlers
            ):
                return "This plugin run does not allow this MCP tool."

        # Internal dispatch types and runtime control channels bypass scope
        if tool_type in self._INTERNAL_TYPES or tool_type in self._scope_exempt_types:
            return None

        registry_name = self._tool_type_to_registry_name(tool_type)

        # Internal type (returned None)
        if registry_name is None:
            return None

        if tool_type != "mcp_tool":
            plugin_limit = get_agent_tool_scope(None)
            if plugin_limit is not None and not self._scope_allows_tool(
                plugin_limit, registry_name, tool_type, tool_name
            ):
                return f"This plugin run does not allow the {registry_name} tool."

        if not self._enforce_bundle_scope and self._run_tools is None:
            return None

        if self._run_tools is not None and not self._scope_allows_tool(
            self._run_tools, registry_name, tool_type, tool_name
        ):
            return (
                f"[{tool_type}] this pipe run does not allow the {registry_name} "
                f"tool. allowed tools: {', '.join(sorted(set(self._run_tools)))}"
            )

        bundle_scope = self._mcp_bundle_tools if tool_type == "mcp_tool" else self._bundle_tools
        if bundle_scope is None:
            return None  # Legacy: all bundle tools allowed

        # Direct match against bundle tools
        if self._scope_allows_tool(
            bundle_scope, registry_name, tool_type, tool_name
        ):
            return None

        # Tool not in scope
        sorted_tools = sorted(set(bundle_scope))
        return (
            f"[{tool_type}] this agent does not have access to the "
            f"{registry_name} tool. available tools: "
            f"{', '.join(sorted_tools)}"
        )

    def _scope_allows_tool(
        self,
        scope: List[str],
        registry_name: str,
        tool_type: str,
        tool_name: Optional[str],
    ) -> bool:
        if registry_name in scope or tool_type in scope:
            return True
        if tool_type == "mcp_tool" and isinstance(tool_name, str):
            registry = getattr(self.mcp_integration, "tool_registry", {})
            return scope_allows_mcp_tool(scope, tool_name, registry, self._plugin_handlers)
        return False

    def register_plugin_handler(
        self,
        tool_type: str,
        handler: Callable[[Dict[str, Any]], Awaitable["ToolExecutionResult"]],
        bypass_scope: bool = False,
    ) -> None:
        """Register a plugin tool handler.

        When execute_tool encounters this tool_type, it routes to
        the registered handler instead of the built-in if/elif chain.

        Args:
            tool_type: matches tool_type from parser registration
            handler: async function that executes the tool and returns ToolExecutionResult
            bypass_scope: a control channel of the runtime itself (goal_report, the tags
                the hub asks agents to answer with), not an agent capability; bundle
                and run tool scopes never block it
        """
        self._plugin_handlers[tool_type] = handler
        sync = getattr(self.mcp_integration, "set_executor_reserved_tool_names", None)
        if callable(sync):
            sync(self._plugin_handlers)
        if bypass_scope:
            self._scope_exempt_types.add(tool_type)
        else:
            self._scope_exempt_types.discard(tool_type)
        logger.debug(f"Registered plugin handler for tool type: {tool_type}")

    @property
    def plugin_handlers(self) -> Dict[str, Any]:
        """Return registered plugin handlers dict (for native_tools_handler routing)."""
        return self._plugin_handlers

    def is_cancelled(self) -> bool:
        """Check if cancellation has been requested."""
        if self._cancel_callback:
            return self._cancel_callback()
        return False

    async def cancel_running_tool(self) -> None:
        """Cancel any currently running subprocess-backed tool.

        Called by the ESC/cancel handler to interrupt long-running terminal
        commands and MCP requests that are waiting on a stdio server.
        """
        self._tool_cancellation_generation += 1
        if self._active_shell_executor is not None:
            logger.info("Cancelling active shell executor subprocess")
            await self._active_shell_executor.cancel()
            self._active_shell_executor = None

        # Also cancel via tmux plugin if it has a running foreground process
        if self.tmux_plugin and hasattr(self.tmux_plugin, "_active_executor"):
            active = getattr(self.tmux_plugin, "_active_executor", None)
            if active is not None:
                logger.info("Cancelling tmux plugin foreground subprocess")
                await active.cancel()
                self.tmux_plugin._active_executor = None

        # MCP reload and MCP tool calls wait on stdio responses. Closing the
        # active connection resolves those waits and terminates the child
        # process; merely setting the LLM cancellation flag is not enough.
        cancel_mcp = getattr(self.mcp_integration, "cancel_active_connections", None)
        if callable(cancel_mcp):
            try:
                cancellation = cancel_mcp()
                if hasattr(cancellation, "__await__"):
                    await cancellation
            except Exception as e:
                logger.debug("Could not cancel active MCP connections: %s", e)

    def take_executed_count(self) -> int:
        """Return tools executed since the last call, then reset the counter."""
        count = self._executed_count
        self._executed_count = 0
        return count

    def _ask_for_yes(self, tool_data: Dict[str, Any], context: Dict[str, Any] | None) -> str:
        """Keep a call for the user's yes; what the model reads in place of its result."""
        self.yes_approvals.ask(tool_data, context)  # never a hidden turn's call
        if isinstance(context, dict) and context.get("voice_hidden") is True:
            return NOT_IN_HIDDEN_TURN
        return NEEDS_YES

    async def execute_tool(
        self,
        tool_data: Dict[str, Any],
        *,
        execution_context: Dict[str, Any] | None = None,
    ) -> ToolExecutionResult:
        """Execute a single tool and emit tool_start/tool_result to the tap.

        Every tool path funnels through here - XML tools from queue_processor
        and native tool calls via native_tools_handler - so this is the one
        place remote clients need instrumented.
        """
        from kollabor_tui.display_tap import publish_semantic

        if tool_data.get("type") == "mcp_tool":
            # Names supplied by the model are not trusted display metadata.
            # Resolve server and raw name from the registered wire identity.
            tool_data = dict(tool_data)
            for field in ("server_name", "mcp_tool_name", "mcp_canonical_name", "mcp_wire_name", "_mcp_identity_error"):
                tool_data.pop(field, None)
            registry = getattr(self.mcp_integration, "tool_registry", {})
            name = tool_data.get("name")
            if isinstance(name, str):
                alias, ambiguous = resolve_mcp_name(registry, name, self._plugin_handlers)
                if alias is not None and not ambiguous:
                    item = registry[alias]
                    tool_data.update({
                        "server_name": item.get("server", ""),
                        "mcp_tool_name": item.get("remote_name") or alias,
                        "mcp_canonical_name": canonical_mcp_name(alias, item),
                        "mcp_wire_name": alias,
                    })
                elif ambiguous:
                    tool_data["_mcp_identity_error"] = "MCP tool name is ambiguous; use mcp:server:tool"

        tool_id = tool_data.get("id", "unknown")
        tool_name = self._get_display_name(tool_data)
        approval = "yes" if self.yes_approvals.take(tool_data) else None
        voice_decision: VoiceToolDecision | None = None
        if is_voice_origin(execution_context) and not self.trust_all:
            voice_decision = self._voice_tool_guard.evaluate(
                tool_data,
                execution_context,
                repository_root=self.workspace or Path.cwd(),
            )
            if approval is None:
                approval = "ask"  # a voice turn asks for a yes, never waits on a prompt
            elif voice_decision.reason_code == "confirmation_required":
                # Their yes OK'd it: the guard plans it again, argv with no shell.
                voice_decision = self._voice_tool_guard.evaluate(
                    tool_data,
                    execution_context,
                    repository_root=self.workspace or Path.cwd(),
                    approved=True,
                )
            if not voice_decision.allowed:
                reason_code = voice_decision.reason_code or "command_blocked"
                message = voice_decision.message or "Voice tool policy denied this action."
                error = f"{reason_code}: {message}"
                if reason_code == "confirmation_required":
                    error = self._ask_for_yes(tool_data, execution_context)
                logger.info(f"Voice tool {tool_id} not run: {reason_code}")
                result = ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type=tool_data.get("type", "unknown"),
                    success=False,
                    error=error,
                    metadata={
                        "reason_code": reason_code,
                        "voice_tool_policy": execution_context.get("voice_tool_policy"),
                    },
                )
                self._executed_count += 1
                publish_semantic(
                    self.event_bus,
                    "tool_result",
                    tool_id=tool_id,
                    tool_name=tool_name,
                    success=False,
                    output="",
                    error=result.error,
                    execution_time=0.0,
                    metadata=result.metadata,
                )
                return result

        raw_operation_id = tool_data.get("id")
        if (
            isinstance(raw_operation_id, str)
            and len(raw_operation_id) <= 128
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", raw_operation_id)
            and raw_operation_id != "unknown"
        ):
            operation_call_id = raw_operation_id
            operation_call_id_generated = False
        else:
            operation_call_id = uuid.uuid4().hex
            operation_call_id_generated = True

        operation_generation = self._notify_operation_observer(
            "tool_permission",
            tool_data=tool_data,
            tool_call_id=operation_call_id,
            tool_call_id_generated=operation_call_id_generated,
            begin=True,
        )

        tool_input = (
            tool_data.get("input")
            or tool_data.get("arguments")
            or tool_data.get("params")
        )
        if not isinstance(tool_input, dict) or not tool_input:
            try:
                from .tool_registry import get_registry

                tool_definition = get_registry().get_by_native_name(
                    str(tool_data.get("name") or tool_data.get("type") or "")
                )
                argument_names = (
                    {parameter.name for parameter in tool_definition.parameters}
                    if tool_definition is not None
                    else set()
                )
            except Exception:
                argument_names = set()
            tool_input = {
                key: value
                for key, value in tool_data.items()
                if key in argument_names and key not in {"id", "name", "type"}
            }

        publish_semantic(
            self.event_bus,
            "tool_start",
            tool_id=tool_id,
            tool_name=tool_name,
            tool_type=tool_data.get("type", "unknown"),
            input=tool_input,
        )

        try:
            inner_kwargs: Dict[str, Any] = {
                "operation_generation": operation_generation,
                "operation_call_id": operation_call_id,
                "operation_call_id_generated": operation_call_id_generated,
            }
            if execution_context is not None:
                inner_kwargs["execution_context"] = execution_context
                inner_kwargs["voice_decision"] = voice_decision
            approval_token = call_approval.set(approval)
            try:
                result = await self._execute_tool_inner(tool_data, **inner_kwargs)
            finally:
                call_approval.reset(approval_token)
            self._executed_count += 1

            if self._tool_output_store is not None:
                self._tool_output_store.prepare_result(
                    result,
                    max_chars=self._tool_output_max_chars,
                    preview_chars=self._tool_output_preview_chars,
                )

            publish_semantic(
                self.event_bus,
                "tool_result",
                tool_id=result.tool_id,
                tool_name=tool_name,
                success=result.success,
                output=result.output,
                error=result.error,
                execution_time=result.execution_time,
                metadata={
                    key: value for key, value in (result.metadata or {}).items()
                    if key not in {"mcp_model_content", "mcp_model_text_digest"}
                },
            )
            return result
        finally:
            self._notify_operation_observer(
                "tool_complete",
                tool_data=tool_data,
                tool_call_id=operation_call_id,
                tool_call_id_generated=operation_call_id_generated,
                operation_generation=operation_generation,
            )

    async def _execute_tool_inner(
        self,
        tool_data: Dict[str, Any],
        *,
        operation_generation: int | None = None,
        operation_call_id: str | None = None,
        operation_call_id_generated: bool = False,
        execution_context: Dict[str, Any] | None = None,
        voice_decision: VoiceToolDecision | None = None,
    ) -> ToolExecutionResult:
        """Execute a single tool (terminal, MCP, or file operation).

        Args:
            tool_data: Tool information from ResponseParser

        Returns:
            Tool execution result
        """
        tool_type = tool_data.get("type", "unknown")
        tool_id = tool_data.get("id", "unknown")
        if tool_type == "mcp_tool" and tool_data.get("_mcp_identity_error"):
            return ToolExecutionResult(
                tool_id=tool_id, tool_type=tool_type, success=False,
                error=tool_data["_mcp_identity_error"],
            )
        voice_terminal_plan: VoiceTerminalPlan | None = None
        voice_terminal_timeout = self.terminal_timeout
        if is_voice_origin(execution_context) and not self.trust_all:
            decision = voice_decision or self._voice_tool_guard.evaluate(
                tool_data,
                execution_context,
                repository_root=self.workspace or Path.cwd(),
            )
            if not decision.allowed:
                reason_code = decision.reason_code or "command_blocked"
                message = decision.message or "Voice tool policy denied this action."
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type=tool_type,
                    success=False,
                    error=f"{reason_code}: {message}",
                    metadata={
                        "reason_code": reason_code,
                        "voice_tool_policy": execution_context.get("voice_tool_policy"),
                    },
                )
            voice_terminal_plan = decision.plan
            if voice_terminal_plan is not None:
                requested_timeout = tool_data.get("timeout")
                if requested_timeout is not None:
                    try:
                        voice_terminal_timeout = self._parse_terminal_timeout(
                            requested_timeout
                        )
                    except ValueError:
                        return ToolExecutionResult(
                            tool_id=tool_id,
                            tool_type=tool_type,
                            success=False,
                            error=(
                                "Invalid terminal timeout. Use a positive duration "
                                "such as 30s, 5m, or 1h."
                            ),
                        )

        # Check for cancellation before starting
        if self.is_cancelled():
            logger.info(f"Tool {tool_id} skipped - cancellation requested")
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type=tool_type,
                success=False,
                error="Cancelled by user",
                metadata={"cancelled": True},
            )

        # Check bundle scope — reject tools not in the agent's allowed set
        scope_error = self._check_bundle_scope(
            tool_type, tool_data.get("name"), tool_data.get("command"), tool_data.get("cwd")
        )
        if scope_error:
            logger.warning(f"Tool {tool_id} rejected by bundle scope: {tool_type}")
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type=tool_type,
                success=False,
                error=scope_error,
                metadata={"scope_denied": True},
            )

        gate_refusal = self.sandbox_gate.check(tool_data, self.workspace or Path.cwd())
        if gate_refusal:
            logger.warning(f"Tool {tool_id} refused by sandbox gate")
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type=tool_type,
                success=False,
                error=gate_refusal,
                metadata={"sandbox_gate": True},
            )

        # Set tool executing state for spinner animation
        tool_name = self._get_display_name(tool_data)
        self.tool_executing = True  # watchdog: real work in flight
        if self.renderer:
            self.renderer.set_tool_executing(True, tool_name)

        start_time = time.time()

        try:
            # Emit pre-execution hook (includes permission check)
            logger.info(f"[DIAG] Emitting TOOL_CALL_PRE for {tool_id}")
            pre_call_results = await self.event_bus.emit_with_hooks(
                EventType.TOOL_CALL_PRE, {"tool_data": tool_data}, "tool_executor"
            )
            logger.info(f"[DIAG] TOOL_CALL_PRE completed for {tool_id}")

            # Check if event was cancelled (permission denied)
            if pre_call_results and pre_call_results.get("cancelled", False):
                # Get permission decision details from the final data
                final_data = pre_call_results.get("main", {}).get("final_data", {})
                permission_decision = final_data.get("permission_decision", {})
                reason = permission_decision.get("reason", "Permission denied")
                if permission_decision.get("needs_yes") is True:
                    # A prompt it did not wait on: the manager's own decision, never
                    # a tool's text, keeps the call for the user's yes.
                    reason = self._ask_for_yes(tool_data, execution_context)

                logger.warning(f"Tool {tool_id} execution denied: {reason}")
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type=tool_type,
                    success=False,
                    error=reason,
                    execution_time=time.time() - start_time,
                    metadata={"permission_denied": True},
                )

            # Time the tool itself: the pre hook can sit on a permission
            # prompt until the user answers, which is not the tool's run time.
            start_time = time.time()

            # Execute based on tool type
            execution_phase_started = False

            def mark_tool_execution() -> None:
                nonlocal execution_phase_started
                if execution_phase_started:
                    return
                execution_phase_started = True
                self._notify_operation_observer(
                    "tool_execution",
                    tool_data=tool_data,
                    tool_call_id=operation_call_id or uuid.uuid4().hex,
                    tool_call_id_generated=operation_call_id_generated,
                    operation_generation=operation_generation,
                )

            try:
                logger.debug(f"Executing tool {tool_id} of type {tool_type}")
                try:
                    # Check plugin handlers BEFORE built-in types.
                    # Normalize hyphen->underscore: native tools use hyphens
                    # (hub-msg) but handlers register with underscores (hub_msg).
                    _plugin_key = tool_type
                    if _plugin_key not in self._plugin_handlers:
                        _plugin_key = tool_type.replace("-", "_")
                    if tool_type == "git":
                        mark_tool_execution()
                        result = await self._execute_structured_git(tool_data)
                    elif _plugin_key in self._plugin_handlers:
                        logger.debug(
                            f"Routing to plugin handler for {_plugin_key}"
                        )
                        mark_tool_execution()
                        result = await self._plugin_handlers[_plugin_key](tool_data)
                    elif tool_type in (
                        "terminal",
                        "terminal_read",
                        "terminal_status",
                        "terminal_output",
                        "terminal_send",
                        "terminal_kill",
                    ):
                        logger.debug(
                            f"About to call _execute_terminal_command for {tool_id}"
                        )
                        mark_tool_execution()
                        if voice_terminal_plan is not None:
                            result = await self._execute_voice_terminal_plan(
                                tool_data,
                                voice_terminal_plan,
                                voice_terminal_timeout,
                            )
                        else:
                            result = await self._execute_terminal_command(tool_data)
                        logger.debug(
                            f"_execute_terminal_command completed for {tool_id}"
                        )
                    elif tool_type == "mcp_tool":
                        logger.debug(f"About to call _execute_mcp_tool for {tool_id}")
                        mark_tool_execution()
                        result = await self._execute_mcp_tool(
                            tool_data, capture_media=native_mcp_media.get()
                        )
                        logger.debug(f"_execute_mcp_tool completed for {tool_id}")
                    elif tool_type in ("web_fetch", "web-fetch"):
                        logger.debug(f"About to call _execute_web_fetch for {tool_id}")
                        mark_tool_execution()
                        result = await self._execute_web_fetch(tool_data)
                        logger.debug(f"_execute_web_fetch completed for {tool_id}")
                    elif tool_type in ("web_search", "web-search"):
                        logger.debug(f"About to call _execute_web_search for {tool_id}")
                        mark_tool_execution()
                        result = await self._execute_web_search(tool_data)
                        logger.debug(f"_execute_web_search completed for {tool_id}")
                    elif (
                        tool_type.startswith("file_")
                        or tool_type == "malformed_file_op"
                    ):
                        # File operation (including malformed ops for error reporting)
                        logger.debug(
                            f"About to call _execute_file_operation for {tool_id}"
                        )
                        mark_tool_execution()
                        result = await self._execute_file_operation(tool_data)
                        logger.debug(f"_execute_file_operation completed for {tool_id}")
                    elif tool_type in ("sandbox_promote", "sandbox-promote"):
                        mark_tool_execution()
                        result = await self._execute_sandbox_promote(tool_data)
                    elif tool_type in ("workspace_set", "workspace-set"):
                        logger.debug(
                            f"About to call _execute_workspace_set for {tool_id}"
                        )
                        mark_tool_execution()
                        result = await self._execute_workspace_set(tool_data)
                        logger.debug(
                            f"_execute_workspace_set completed for {tool_id}"
                        )
                    elif tool_type in ("mcp_reload", "mcp-reload"):
                        logger.debug(
                            f"About to call _execute_mcp_reload for {tool_id}"
                        )
                        mark_tool_execution()
                        result = await self._execute_mcp_reload(tool_data)
                        logger.debug(
                            f"_execute_mcp_reload completed for {tool_id}"
                        )
                    elif tool_type in ("tool_search", "tool-search"):
                        logger.debug(
                            f"About to call _execute_tool_search for {tool_id}"
                        )
                        mark_tool_execution()
                        result = await self._execute_tool_search(tool_data)
                        logger.debug(
                            f"_execute_tool_search completed for {tool_id}"
                        )
                    elif tool_type in ("tool_load", "tool-load"):
                        logger.debug(
                            f"About to call _execute_tool_load for {tool_id}"
                        )
                        mark_tool_execution()
                        result = await self._execute_tool_load(tool_data)
                        logger.debug(
                            f"_execute_tool_load completed for {tool_id}"
                        )
                    elif tool_type == "malformed_tool":
                        # The parser could not read the call: say which and why.
                        result = ToolExecutionResult(
                            tool_id=tool_id,
                            tool_type=tool_type,
                            success=False,
                            error=(
                                f"Could not read this tool call "
                                f"({tool_data.get('error', 'malformed')}): "
                                f"{str(tool_data.get('raw', ''))[:300]}"
                            ),
                        )
                    else:
                        result = ToolExecutionResult(
                            tool_id=tool_id,
                            tool_type=tool_type,
                            success=False,
                            error=f"Unknown tool type: {tool_type}",
                        )
                    logger.debug(
                        f"Tool {tool_id} execution result: success={result.success}"
                    )
                except Exception as inner_e:
                    import traceback

                    inner_trace = traceback.format_exc()
                    logger.error(f"Inner execution error for {tool_id}: {str(inner_e)}")
                    logger.error(
                        f"Inner execution traceback for {tool_id}: {inner_trace}"
                    )
                    raise  # Re-raise for outer handler
            except Exception as e:
                import traceback

                error_details = f"Tool execution exception: {str(e)}\nTraceback: {traceback.format_exc()}"
                logger.error(
                    f"Critical error during tool {tool_id} execution: {error_details}"
                )
                result = ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type=tool_type,
                    success=False,
                    error=f"Tool execution error: {str(e) or type(e).__name__}",
                )

            # Update execution time
            result.execution_time = time.time() - start_time

            # Emit post-execution hook
            await self.event_bus.emit_with_hooks(
                EventType.TOOL_CALL_POST,
                {"tool_data": tool_data, "result": result.to_dict()},
                "tool_executor",
            )

            # Update statistics
            self._update_stats(result)

            logger.info(f"Tool execution completed: {result}")
            return result

        except Exception as e:
            execution_time = time.time() - start_time
            error_result = ToolExecutionResult(
                tool_id=tool_id,
                tool_type=tool_type,
                success=False,
                error=f"Execution error: {str(e) or type(e).__name__}",
                execution_time=execution_time,
            )

            self._update_stats(error_result)
            logger.error(f"Tool execution failed: {e}")
            return error_result
        finally:
            # Always clear tool executing state, even if exception occurs
            self.tool_executing = False
            if self.renderer:
                self.renderer.set_tool_executing(False)

    async def execute_all_tools(
        self, tools: List[Dict[str, Any]]
    ) -> List[ToolExecutionResult]:
        """Execute multiple tools in sequence.

        Args:
            tools: List of tool data from ResponseParser

        Returns:
            List of execution results in order
        """
        if not tools:
            return []

        logger.info(f"Executing {len(tools)} tools in sequence")
        results = []
        cancellation_generation = self._tool_cancellation_generation

        for i, tool_data in enumerate(tools):
            # Check for cancellation between tools
            if (
                self.is_cancelled()
                or cancellation_generation != self._tool_cancellation_generation
            ):
                logger.info(f"Tool batch cancelled at {i+1}/{len(tools)}")
                # Add cancelled results for remaining tools
                for remaining in tools[i:]:
                    results.append(
                        ToolExecutionResult(
                            tool_id=remaining.get("id", "unknown"),
                            tool_type=remaining.get("type", "unknown"),
                            success=False,
                            error="Cancelled by user",
                            metadata={"cancelled": True},
                        )
                    )
                break

            logger.info(
                f"[DIAG] About to execute tool {i+1}/{len(tools)}: {tool_data.get('id', 'unknown')}"
            )

            result = await self.execute_tool(tool_data)
            logger.info(
                f"[DIAG] Completed tool {i+1}/{len(tools)}: success={result.success}"
            )
            results.append(result)

            # Log intermediate result
            if result.success:
                logger.debug(f"Tool {i+1} succeeded: {len(result.output)} chars output")
            else:
                logger.warning(f"Tool {i+1} failed: {result.error}")
                # Continue executing remaining tools even if one fails

        cancelled_count = sum(1 for r in results if r.metadata.get("cancelled"))
        if cancelled_count:
            logger.info(
                f"Tool execution batch: {cancelled_count} cancelled, "
                f"{sum(1 for r in results if r.success)}/{len(results)} successful"
            )
        else:
            logger.info(
                f"Tool execution batch completed: "
                f"{sum(1 for r in results if r.success)}/{len(results)} successful"
            )

        return results

    def _sync_agent_sandbox(self) -> bool:
        """Say whether agent shells use the OS sandbox now, and set the shell to match.

        The sandbox is opt-in (``tools.agent_shell_sandbox.enabled``) and Trust All
        always runs without it (#1947). Read per command so a config or approval-mode
        change applies to the next command.
        """
        enabled = (
            self._config.get("tools.agent_shell_sandbox.enabled", False) is True
            if self._config
            else False
        )
        active = enabled and not self.trust_all
        self.agent_shell_executor.agent_sandbox = active
        return active

    async def _execute_voice_terminal_plan(
        self,
        tool_data: Dict[str, Any],
        plan: VoiceTerminalPlan,
        timeout_seconds: int,
    ) -> ToolExecutionResult:
        """Run a canonical voice plan with argv, never through a command shell."""
        async with self._terminal_execution_lock:
            self._sync_agent_sandbox()
            self._active_shell_executor = self.agent_shell_executor
            try:
                result = await self.agent_shell_executor.run_argv(
                    plan.argv,
                    timeout=min(
                        timeout_seconds,
                        self.terminal_timeout,
                        MAX_VOICE_COMMAND_SECONDS,
                    ),
                    cwd=plan.canonical_cwd,
                    max_output_bytes=MAX_VOICE_OUTPUT_BYTES,
                )
            finally:
                self._active_shell_executor = None

        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="terminal",
            success=result.success,
            output=result.stdout if result.success else result.stderr,
            error=(
                ""
                if result.success
                else result.error or f"Exit code {result.exit_code}: {result.stderr}"
            ),
            execution_time=result.execution_time,
            metadata={
                "voice_terminal_plan_id": plan.plan_id,
                "voice_action_digest": plan.digest,
                "classification": plan.classification,
            },
        )

    def _parse_terminal_timeout(self, timeout: Any) -> int:
        """Parse the terminal tool's duration and reject values we cannot enforce."""
        if not isinstance(timeout, str):
            raise ValueError("Invalid terminal timeout")

        match = re.fullmatch(r"(\d+)([smh]?)", timeout.strip().lower())
        if not match:
            raise ValueError("Invalid terminal timeout")

        value = int(match.group(1))
        multiplier = {"": 1, "s": 1, "m": 60, "h": 3600}[match.group(2)]
        timeout_seconds = value * multiplier
        try:
            finite_timeout = math.isfinite(timeout_seconds)
        except OverflowError:
            finite_timeout = False
        if timeout_seconds <= 0 or not finite_timeout:
            raise ValueError("Invalid terminal timeout")
        return timeout_seconds

    async def _execute_terminal_command(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Execute a terminal command using TmuxPlugin or fallback to ShellExecutor.

        Routes to appropriate handler based on tool_type:
        - terminal: Regular execution (foreground or background)
        - terminal_status: Get session status
        - terminal_output: Capture session output
        - terminal_kill: Kill session

        Args:
            tool_data: Terminal tool data with command and attributes

        Returns:
            Execution result
        """
        tool_id = tool_data.get("id", "unknown")
        tool_type = tool_data.get("type", "terminal")

        if tool_type == "terminal_read":
            return await self._execute_read_only_terminal_command(tool_data)

        # Route to specific handler based on type
        if tool_type == "terminal_status":
            return await self._execute_terminal_status(tool_data)
        elif tool_type == "terminal_output":
            return await self._execute_terminal_output(tool_data)
        elif tool_type == "terminal_send":
            return await self._execute_terminal_send(tool_data)
        elif tool_type == "terminal_kill":
            return await self._execute_terminal_kill(tool_data)

        # Regular terminal execution (foreground or background)
        command = tool_data.get("command", "").strip()
        background = tool_data.get("background", False)

        if not command:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type=tool_type,
                success=False,
                error="Empty command",
            )

        requested_timeout = tool_data.get("timeout")
        if requested_timeout is None:
            timeout_seconds = self.terminal_timeout
            background_timeout = None
        else:
            try:
                timeout_seconds = self._parse_terminal_timeout(requested_timeout)
            except ValueError:
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type=tool_type,
                    success=False,
                    error=(
                        "Invalid terminal timeout. Use a positive duration such as "
                        "30s, 5m, or 1h."
                    ),
                )
            if not background and timeout_seconds > self.terminal_timeout:
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type=tool_type,
                    success=False,
                    error=(
                        "Terminal timeout exceeds the configured limit of "
                        f"{self.terminal_timeout}s."
                    ),
                )
            background_timeout = requested_timeout.strip().lower()

        # Shell fallback is synchronous, including when a background request
        # cannot use the persistent-session runner.
        fallback_timeout_seconds = min(timeout_seconds, self.terminal_timeout)

        # Kollab commands run freely from agent terminals by default (#1147).
        # When the owner opts in with tools.block_kollab_terminal_spawn, agent
        # launches, stop-all, and background Kollab commands are refused so
        # peers are started through hub_spawn and stay visible on the hub mesh.
        if self._block_kollab_terminal_spawn_enabled() and _is_blocked_kollab_spawn(
            command, background=bool(background)
        ):
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type=tool_type,
                success=False,
                error=KOLLAB_SPAWN_BLOCK_MESSAGE,
            )

        cwd = self._resolve_terminal_cwd(tool_data.get("cwd"))
        logger.debug(
            f"Executing terminal command: {command[:100]}... (background={background})"
        )

        # Use TmuxPlugin if available, otherwise fallback to ShellExecutor
        if self.tmux_plugin:
            try:
                if background:
                    # Persistent background session via subprocess
                    result = await self.tmux_plugin.execute_background(
                        command=command,
                        name=tool_data.get("name"),
                        timeout=background_timeout,
                        cwd=str(cwd) if cwd else None,
                        agent_sandbox=self._sync_agent_sandbox(),
                        network_access=self.agent_shell_executor.network_access,
                    )
                    return ToolExecutionResult(
                        tool_id=tool_id,
                        tool_type=tool_type,
                        success=result.get("success", False),
                        output=result.get("message", "Background session started"),
                        error=(
                            ""
                            if result.get("success")
                            else result.get("message", "Unknown error")
                        ),
                        metadata={"session_name": result.get("session_name")},
                    )
                else:
                    # Foreground execution via temporary subprocess
                    async with self._terminal_execution_lock:
                        result = await self.tmux_plugin.execute_foreground(
                            command=command,
                            timeout=timeout_seconds,
                            cwd=str(cwd) if cwd else None,
                            agent_sandbox=self._sync_agent_sandbox(),
                            network_access=self.agent_shell_executor.network_access,
                        )
                    return ToolExecutionResult(
                        tool_id=tool_id,
                        tool_type=tool_type,
                        success=result.get("success", False),
                        output=result.get("output", ""),
                        error=result.get("error", ""),
                        metadata={"exit_code": result.get("exit_code", -1)},
                    )
            except Exception as e:
                logger.error(f"Error executing terminal command via subprocess: {e}")
                # Fallback to ShellExecutor
                logger.debug("Falling back to ShellExecutor for command execution")

        # Fallback: Use ShellExecutor (no terminal plugin available or it failed)
        async with self._terminal_execution_lock:
            self._sync_agent_sandbox()
            self._active_shell_executor = self.agent_shell_executor
            try:
                result = await self.agent_shell_executor.run(
                    command,
                    timeout=fallback_timeout_seconds,
                    cwd=cwd,
                )
            finally:
                self._active_shell_executor = None

        if result.error:
            return ToolExecutionResult(
                tool_id=tool_id, tool_type=tool_type, success=False, error=result.error
            )

        output = result.stdout if result.success else result.stderr
        error = (
            "" if result.success else f"Exit code {result.exit_code}: {result.stderr}"
        )

        return ToolExecutionResult(
            tool_id=tool_id,
            tool_type=tool_type,
            success=result.success,
            output=output,
            error=error,
        )

    async def _execute_structured_git(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Run a fixed action against a configuration-free snapshot of Git metadata."""
        tool_id = tool_data.get("id", "unknown")

        def refuse(message: str) -> ToolExecutionResult:
            return ToolExecutionResult(tool_id=tool_id, tool_type="git", success=False, error=message)

        allowed_envelope = {"type", "id", "name", "action", "input", "arguments", "raw", "_position"}
        if set(tool_data) - allowed_envelope:
            return refuse("Git accepts only an action, with no options or paths")
        for key in ("input", "arguments"):
            value = tool_data.get(key)
            if value is not None and (not isinstance(value, dict) or set(value) - {"action"}):
                return refuse("Git accepts only an action, with no options or paths")
        action = tool_data.get("action")
        actions = {
            "status": ["status", "--short", "--ignore-submodules=all"],
            "log": ["log", "--no-show-signature", "--oneline", "-20"],
            "diff": ["diff", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all"],
            "show": ["show", "--no-show-signature", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all"],
        }
        if not isinstance(action, str) or action not in actions:
            return refuse("Git action must be status, log, diff, or show")
        root = Path(self.workspace or Path.cwd()).resolve()
        executable = shutil.which("git", path=os.defpath)
        if executable is None:
            return refuse("Git executable is unavailable")
        if (
            os.name != "posix" or not hasattr(os, "O_NOFOLLOW")
            or not hasattr(os, "O_DIRECTORY") or os.scandir not in os.supports_fd
            or os.open not in os.supports_dir_fd or os.link not in os.supports_dir_fd
        ):
            return refuse("Git needs safe directory descriptor traversal, which this platform lacks")
        try:
            located = _workspace_git_dirs(root)
            if located is None:
                return refuse(
                    "Workspace must be a Git repository root with a real .git directory, "
                    "without symbolic links or alternate object stores"
                )
            gitdir, common, gitdir_identity = located
            object_format = "sha1"
            repository_format_version = "0"
            with tempfile.TemporaryDirectory(prefix="kollab-git-") as tmp:
                isolated = Path(tmp)
                # Every read of the workspace's Git metadata goes through a descriptor
                # opened with O_NOFOLLOW, so a link planted after validation refuses the
                # call instead of being followed into another repository.
                with (
                    _nofollow_directory(gitdir, expected_identity=gitdir_identity) as gitdir_fd,
                    _nofollow_directory(common, expected_identity=gitdir_identity) as common_fd,
                ):
                    source_config = isolated / "source-config"
                    if _copy_file_at(common_fd, "config", source_config):
                        format_result = subprocess.run(
                            [
                                executable,
                                "config",
                                "--no-includes",
                                f"--file={source_config}",
                                "--get",
                                "extensions.objectformat",
                            ],
                            capture_output=True,
                            check=False,
                            cwd=root,
                            env={
                                "PATH": os.defpath,
                                "HOME": os.devnull,
                                "GIT_CONFIG_NOSYSTEM": "1",
                                "GIT_CONFIG_GLOBAL": os.devnull,
                            },
                            text=True,
                            timeout=min(self.terminal_timeout, MAX_VOICE_COMMAND_SECONDS),
                        )
                        if format_result.returncode == 0:
                            object_format = format_result.stdout.strip().lower()
                            repository_format_version = "1"
                        elif format_result.returncode != 1:
                            return refuse("Git repository format could not be inspected")
                    if object_format not in {"sha1", "sha256"}:
                        return refuse("Git repository uses an unsupported object format")
                    _copy_directory_at(common_fd, "objects", isolated / "objects")
                    if _has_symlink(isolated / "objects") or os.path.lexists(
                        isolated / "objects" / "info" / "alternates"
                    ):
                        return refuse("Git object metadata changed while it was being inspected")
                    if not _copy_file_at(gitdir_fd, "HEAD", isolated / "HEAD"):
                        return refuse("Git HEAD changed while it was being inspected")
                    _copy_file_at(gitdir_fd, "index", isolated / "index")
                    with os.scandir(gitdir_fd) as entries:
                        shared_indexes = [
                            entry.name for entry in entries if entry.name.startswith("sharedindex.")
                        ]
                    for name in shared_indexes:
                        _copy_file_at(gitdir_fd, name, isolated / name)
                    try:
                        _copy_directory_at(common_fd, "refs", isolated / "refs")
                    except FileNotFoundError:
                        (isolated / "refs").mkdir()
                    if _has_symlink(isolated / "refs"):
                        return refuse("Git references changed while they were being inspected")
                    (isolated / "info").mkdir()
                    _copy_file_at(common_fd, "info/exclude", isolated / "info" / "exclude")
                    _copy_file_at(common_fd, "packed-refs", isolated / "packed-refs")
                isolated_config = (
                    "[core]\n"
                    f"\trepositoryformatversion = {repository_format_version}\n"
                    "\tbare = false\n"
                )
                if repository_format_version == "1":
                    isolated_config += (
                        "[extensions]\n"
                        f"\tobjectformat = {object_format}\n"
                    )
                (isolated / "config").write_text(isolated_config)
                env = {"PATH": os.defpath, "HOME": tmp, "GIT_CONFIG_NOSYSTEM": "1",
                       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ATTR_NOSYSTEM": "1",
                       "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
                       "GIT_PAGER": "cat", "LC_ALL": "C"}
                argv = [str(executable), "--no-pager", f"--git-dir={isolated}",
                        f"--work-tree={root}", "-c", "core.fsmonitor=false",
                        "-c", f"core.hooksPath={os.devnull}", "-c", "credential.helper=",
                        "-c", "protocol.allow=never", *actions[action]]
                async with self._terminal_execution_lock:
                    result = await ShellExecutor().run_argv(
                        argv, timeout=min(self.terminal_timeout, MAX_VOICE_COMMAND_SECONDS),
                        cwd=root, env=env, max_output_bytes=MAX_VOICE_OUTPUT_BYTES,
                    )
            return ToolExecutionResult(tool_id=tool_id, tool_type="git", success=result.success,
                                       output=result.stdout,
                                       error=(result.error or result.stderr) if not result.success else "",
                                       metadata={"exit_code": result.exit_code})
        except (OSError, ValueError, UnicodeError) as exc:
            return refuse(f"Git repository could not be inspected: {exc}")

    async def _execute_read_only_terminal_command(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Run a classifier-approved terminal command without a shell."""
        tool_id = tool_data.get("id", "unknown")
        command = tool_data.get("command")

        def refuse(reason: str) -> ToolExecutionResult:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_read",
                success=False,
                error=f"Read-only terminal refused command: {reason}",
            )

        if not isinstance(command, str) or not command.strip():
            return refuse("command is empty or malformed")
        try:
            if len(command.encode("utf-8")) > MAX_VOICE_COMMAND_BYTES:
                return refuse("command exceeds the read-only policy size limit")
        except UnicodeEncodeError:
            return refuse("command is not valid UTF-8")
        if any(char in _SHELL_OPERATOR_CHARS for char in command):
            return refuse("compound shell syntax is not supported")
        if tool_data.get("background"):
            return refuse("background sessions are not supported")

        try:
            argv = tuple(shlex.split(command, posix=True))
        except ValueError:
            return refuse("command could not be parsed safely")
        if not argv or any(not part or "\\" in part for part in argv):
            return refuse("command contains unsupported escaping")
        if _has_unsafe_ls_flags(argv):
            return refuse("recursive or symlink-following ls is not allowed")
        if _is_path_qualified_executable(argv[0]):
            return refuse("executable must use a trusted bare command name")

        root = Path(self.workspace or Path.cwd()).expanduser().resolve()
        cwd = self._resolve_terminal_cwd(tool_data.get("cwd")) or root
        try:
            cwd = cwd.resolve()
            cwd.relative_to(root)
        except (OSError, RuntimeError, ValueError):
            return refuse("working directory must stay inside the project")

        if _is_hard_blocked(argv):
            return refuse("command is permanently blocked by the read-only policy")
        if Path(argv[0]).name.lower() == "git" and any(
            token.split("=", 1)[0].lower() == "--no-index" for token in argv[1:]
        ):
            return refuse("Git diff --no-index may read files outside the project")
        if _git_leaves_project(argv, cwd, root):
            return refuse("Git command must stay inside the project")
        if not _is_read_only_action(argv, cwd, root):
            return refuse("command is not classified as read-only")

        if Path(argv[0]).name.lower() == "git" and len(argv) > 1:
            subcommand = argv[1].lower()
            emits_diff = subcommand in {"diff", "show"} or (
                subcommand == "log"
                and any(token.lower() in {"-p", "--patch"} for token in argv[2:])
            )
            if emits_diff:
                if any(
                    token.split("=", 1)[0].lower() in {"--ext-diff", "--textconv"}
                    for token in argv[2:]
                ):
                    return refuse("external Git helpers are not allowed")
                argv = (
                    argv[0],
                    argv[1],
                    "--no-ext-diff",
                    "--no-textconv",
                    *argv[2:],
                )
            elif subcommand == "blame" and any(
                token.split("=", 1)[0].lower() == "--textconv" for token in argv[2:]
            ):
                return refuse("external Git helpers are not allowed")

        executable = _resolve_trusted_executable(argv[0], root)
        if executable is None:
            return refuse("executable is not on the trusted system path")
        argv = (str(executable), *argv[1:])
        if Path(executable).stem.lower() == "git":
            argv = (argv[0], "-c", "core.fsmonitor=false", *argv[1:])
        command_env = self.shell_executor._filter_env(os.environ.copy())
        if Path(argv[0]).stem.lower() == "git":
            command_env = {
                name: value
                for name, value in command_env.items()
                if not name.upper().startswith("GIT_")
            }

        async with self._terminal_execution_lock:
            self._sync_agent_sandbox()
            self._active_shell_executor = self.agent_shell_executor
            try:
                result = await self.agent_shell_executor.run_argv(
                    argv,
                    timeout=min(self.terminal_timeout, MAX_VOICE_COMMAND_SECONDS),
                    cwd=cwd,
                    env=command_env,
                    max_output_bytes=MAX_VOICE_OUTPUT_BYTES,
                )
            finally:
                self._active_shell_executor = None

        return ToolExecutionResult(
            tool_id=tool_id,
            tool_type="terminal_read",
            success=result.success,
            output=result.stdout if result.success else result.stderr,
            error=(
                ""
                if result.success
                else result.error or f"Exit code {result.exit_code}: {result.stderr}"
            ),
            execution_time=result.execution_time,
            metadata={"exit_code": result.exit_code},
        )

    async def _execute_terminal_status(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Handle <terminal-status>session_name</terminal-status>

        Args:
            tool_data: Tool data with session_name

        Returns:
            Execution result with session status
        """
        tool_id = tool_data.get("id", "unknown")
        session_name = tool_data.get("session_name", "*")

        if not self.tmux_plugin:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_status",
                success=False,
                error="Tmux plugin not available",
            )

        try:
            result = await self.tmux_plugin.get_session_status(session_name)

            if result.get("success"):
                if session_name == "*":
                    # Format list of sessions
                    sessions = result.get("sessions", [])
                    if not sessions:
                        output = "No sessions found"
                    else:
                        lines = ["Active sessions:"]
                        for session in sessions:
                            sandbox = session.get("sandbox_state", "inactive")
                            network = "on" if session.get("network_access") else "off"
                            lines.append(
                                f"  - {session['name']}: {session['status']} ({session['command']}) "
                                f"[OS sandbox: {sandbox}; network: {network}]"
                            )
                        output = "\n".join(lines)
                else:
                    # Single session status
                    sandbox = result.get("sandbox_state", "inactive")
                    network = "on" if result.get("network_access") else "off"
                    output = (
                        f"Session '{session_name}': {result['status']} "
                        f"(command: {result['command']}) "
                        f"[OS sandbox: {sandbox}; network: {network}]"
                    )
            else:
                output = result.get("message", "Failed to get session status")

            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_status",
                success=result.get("success", False),
                output=output,
                error="" if result.get("success") else result.get("message", ""),
            )
        except Exception as e:
            logger.error(f"Error getting terminal status: {e}")
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_status",
                success=False,
                error=str(e),
            )

    async def _execute_terminal_output(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Handle <terminal-output lines="50">session_name</terminal-output>

        Args:
            tool_data: Tool data with session_name and lines

        Returns:
            Execution result with captured output
        """
        tool_id = tool_data.get("id", "unknown")
        session_name = tool_data.get("session_name", "")
        lines = tool_data.get("lines", 50)

        if not self.tmux_plugin:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_output",
                success=False,
                error="Tmux plugin not available",
            )

        if not session_name:
            try:
                status = await self.tmux_plugin.get_session_status("*")
            except Exception as e:
                logger.error(f"Error listing terminal sessions: {e}")
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="terminal_output",
                    success=False,
                    error="Session name required; unable to list active terminal sessions",
                )

            if not isinstance(status, dict) or not status.get("success"):
                message = (
                    status.get("message", "") if isinstance(status, dict) else ""
                )
                error = "Session name required; unable to list active terminal sessions"
                if message:
                    error = f"{error}: {message}"
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="terminal_output",
                    success=False,
                    error=error,
                )

            session_list = status.get("sessions")
            sessions = (
                [
                    session
                    for session in session_list
                    if isinstance(session, dict)
                    and isinstance(session.get("name"), str)
                    and session["name"].strip()
                    and str(session.get("status", "")).lower() == "alive"
                ]
                if isinstance(session_list, list)
                else []
            )
            if len(sessions) == 1:
                session_name = sessions[0].get("name", "")
            elif not sessions:
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="terminal_output",
                    success=False,
                    error=(
                        "Session name required; no active terminal sessions. "
                        "Use terminal-status to list sessions."
                    ),
                )
            else:
                names = ", ".join(
                    str(session.get("name", "?")) for session in sessions
                )
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="terminal_output",
                    success=False,
                    error=(
                        "Session name required; multiple active terminal sessions: "
                        f"{names}. Use terminal_output with one of these names."
                    ),
                )

        try:
            result = await self.tmux_plugin.capture_session_output(
                session_name, lines=lines
            )

            if result.get("success"):
                output_lines = result.get("output", [])
                output = f"Output from session '{session_name}' (last {lines} lines):\n"
                output += "\n".join(output_lines)
            else:
                output = result.get("message", "Failed to capture output")

            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_output",
                success=result.get("success", False),
                output=output,
                error="" if result.get("success") else result.get("message", ""),
            )
        except Exception as e:
            logger.error(f"Error capturing terminal output: {e}")
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_output",
                success=False,
                error=str(e),
            )

    async def _execute_terminal_kill(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Handle <terminal-kill>session_name</terminal-kill>

        Args:
            tool_data: Tool data with session_name

        Returns:
            Execution result
        """
        tool_id = tool_data.get("id", "unknown")
        session_name = tool_data.get("session_name", "")

        if not self.tmux_plugin:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_kill",
                success=False,
                error="Tmux plugin not available",
            )

        if not session_name:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_kill",
                success=False,
                error="Session name required",
            )

        try:
            result = await self.tmux_plugin.kill_background_session(session_name)

            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_kill",
                success=result.get("success", False),
                output=result.get("message", ""),
                error="" if result.get("success") else result.get("message", ""),
            )
        except Exception as e:
            logger.error(f"Error killing terminal session: {e}")
            return ToolExecutionResult(
                tool_id=tool_id, tool_type="terminal_kill", success=False, error=str(e)
            )

    async def _execute_terminal_send(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Send one line of input to a named background terminal session."""
        tool_id = tool_data.get("id", "unknown")
        arguments = tool_data.get("input") or tool_data.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        session_name = (
            tool_data.get("session_name")
            or arguments.get("session_name")
        )
        text = tool_data.get("text", arguments.get("text"))

        if not self.tmux_plugin:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_send",
                success=False,
                error="Tmux plugin not available",
            )
        if not isinstance(session_name, str) or not session_name.strip():
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_send",
                success=False,
                error="Session name required",
            )
        if not isinstance(text, str):
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_send",
                success=False,
                error="Text must be a string",
            )

        try:
            safe_name = session_name.strip()
            status = await self.tmux_plugin.get_session_status(safe_name)
            if not status.get("success"):
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="terminal_send",
                    success=False,
                    error=status.get("message") or "Terminal session not found",
                )
            # With the sandbox on, input never reaches a session started outside it.
            if self._sync_agent_sandbox() and status.get("sandbox_state") != "active":
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="terminal_send",
                    success=False,
                    error=(
                        "Input is allowed only for an active OS-sandboxed agent "
                        "terminal session"
                    ),
                )
            result = self.tmux_plugin.send_to_session(safe_name, text)
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_send",
                success=result.get("success", False),
                output=result.get("message", ""),
                error="" if result.get("success") else result.get("message", ""),
            )
        except Exception as e:
            logger.error(f"Error sending input to terminal session: {e}")
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="terminal_send",
                success=False,
                error=str(e),
            )

    async def _execute_mcp_tool(
        self, tool_data: Dict[str, Any], *, capture_media: bool = True
    ) -> ToolExecutionResult:
        """Execute an MCP tool call.

        Args:
            tool_data: MCP tool data with name and arguments

        Returns:
            Execution result
        """
        tool_name = tool_data.get("name", "")
        tool_arguments = tool_data.get("arguments", {})
        tool_id = tool_data.get("id", "unknown")

        if not tool_name:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="mcp_tool",
                success=False,
                error="Missing tool name",
            )

        logger.debug("Executing MCP tool: %s", tool_name)

        try:
            # MCPIntegration owns call timeout cleanup so it can close and
            # reconnect poisoned stdio connections before later tool calls.
            mcp_result = await self.mcp_integration.call_mcp_tool(
                tool_name,
                tool_arguments,
                timeout=self.mcp_timeout,
            )

            # Process MCP result
            if "error" in mcp_result:
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="mcp_tool",
                    success=False,
                    error=mcp_result["error"],
                )
            else:
                # Format MCP output for display
                output = self._format_mcp_output(mcp_result)

                # MCP reports a tool-level failure inside a normal result.
                if mcp_result.get("isError") is True:
                    return ToolExecutionResult(
                        tool_id=tool_id,
                        tool_type="mcp_tool",
                        success=False,
                        error=output or "MCP tool reported an error",
                    )

                model_parts = self._mcp_media_content(mcp_result) if capture_media else None
                if model_parts:
                    output = re.sub(
                        r"(\[MCP image \([^\]]+\)); binary content is not available to the model\.\]",
                        r"\1; model availability depends on support.]",
                        output,
                    )
                    output = re.sub(
                        r"(\[MCP audio \([^\]]+\)); binary content is not available to the model\.\]",
                        r"\1; model availability depends on support.]",
                        output,
                    )
                    output = output.replace(
                        "[MCP resource contains binary content unavailable to the model.]",
                        "[MCP resource binary content: availability depends on format and model.]",
                    )
                return ToolExecutionResult(
                    tool_id=tool_id, tool_type="mcp_tool", success=True, output=output,
                    metadata={
                        "mcp_model_content": model_parts,
                        "mcp_model_text_digest": hashlib.sha256(output.encode("utf-8")).hexdigest(),
                    } if model_parts else None,
                )

        except Exception as e:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="mcp_tool",
                success=False,
                error=f"MCP execution error: {str(e)}",
            )

    def _mcp_media_content(self, result: Dict[str, Any]) -> Optional[list[dict[str, Any]]]:
        """Keep supported media bytes in bounded session stores, never history."""
        store = self._image_store
        audio_store = self._audio_store
        blocks = result.get("content")
        if (store is None and audio_store is None) or not isinstance(blocks, list):
            return None
        parts: list[dict[str, Any]] = []
        stored = False
        stored_count = 0
        audio_count = 0
        for block in blocks:
            image = block if isinstance(block, dict) and block.get("type") == "image" else None
            audio = block if isinstance(block, dict) and block.get("type") == "audio" else None
            if isinstance(block, dict) and block.get("type") == "resource":
                resource = block.get("resource")
                if (isinstance(resource, dict) and "blob" in resource
                    and str(resource.get("mimeType") or "").lower().startswith("image/")):
                    image = {"mimeType": resource.get("mimeType"), "data": resource.get("blob")}
                elif (isinstance(resource, dict) and "blob" in resource
                      and str(resource.get("mimeType") or "").lower().startswith("audio/")):
                    audio = {"mimeType": resource.get("mimeType"), "data": resource.get("blob")}
            if audio is not None:
                media_type, encoded = audio.get("mimeType"), audio.get("data")
                if audio_store is not None and audio_count < 16:
                    try:
                        media_id = audio_store.add_base64(encoded, media_type)
                    except MessageContentError:
                        pass
                    else:
                        parts.append({"type": "audio", "source": {
                            "kind": "managed_upload", "media_id": media_id, "media_type": "audio/wav",
                        }})
                        stored = True
                        audio_count += 1
                        continue
                parts.append({
                    "type": "text",
                    "text": "[MCP audio unavailable: invalid, unsupported, or over the session limit.]",
                })
                continue
            if image is not None:
                media_type, encoded = image.get("mimeType"), image.get("data")
                if (
                    store is not None
                    and isinstance(media_type, str)
                    and media_type.lower() in {"image/png", "image/jpeg", "image/gif", "image/webp"}
                    and isinstance(encoded, str)
                    and len(encoded) <= 4 * ((store.max_image_bytes + 2) // 3)
                    and stored_count < 16
                    and store.count < 64
                ):
                    try:
                        media_id = store.add_data_url(f"data:{media_type.lower()};base64,{encoded}")
                    except MessageContentError:
                        pass
                    else:
                        parts.append({"type": "image", "source": {
                            "kind": "managed_upload", "media_id": media_id,
                            "media_type": media_type.lower(),
                        }})
                        stored = True
                        stored_count += 1
                        continue
                parts.append({
                    "type": "text",
                    "text": "[MCP image unavailable: invalid, unsupported, or over the session limit.]",
                })
            else:
                text = self._format_mcp_output({"content": [block]})
                if text:
                    parts.append({"type": "text", "text": text})
        if not stored:
            return None
        if result.get("structuredContent") is not None:
            import json

            parts.append({
                "type": "text",
                "text": "Structured content: " + json.dumps(result["structuredContent"], ensure_ascii=False),
            })
        return parts

    def _format_mcp_output(self, mcp_result: Dict[str, Any]) -> str:
        """Format MCP tool result for display.

        Args:
            mcp_result: Raw MCP result dictionary

        Returns:
            Formatted output string
        """
        if mcp_result.get("structuredContent") is not None:
            import json

            structured = json.dumps(mcp_result["structuredContent"], ensure_ascii=False)
            content_only = {
                key: value for key, value in mcp_result.items()
                if key != "structuredContent" and not (key == "content" and value == [])
            }
            if any(key in content_only for key in ("content", "output", "result")):
                text = self._format_mcp_output(content_only)
                return f"{text}\nStructured content: {structured}"
            return structured

        # Handle different MCP result formats
        if "content" in mcp_result:
            # Standard MCP content format
            content = mcp_result["content"]
            if isinstance(content, list) and content:
                # Multiple content blocks
                parts = []
                for block in content:
                    if isinstance(block, dict):
                        kind = block.get("type")
                        if kind == "text":
                            value = block.get("text", "")
                            parts.append(value if isinstance(value, str) else "")
                        elif kind in ("image", "audio"):
                            media_type = block.get("mimeType", "")
                            if not isinstance(media_type, str) or not re.fullmatch(
                                r"[A-Za-z0-9.+-]{1,64}/[A-Za-z0-9.+-]{1,64}", media_type
                            ):
                                media_type = "unknown format"
                            parts.append(f"[MCP {kind} ({media_type}); binary content is not available to the model.]")
                        elif kind == "resource" and isinstance(block.get("resource"), dict):
                            resource = block["resource"]
                            text = resource.get("text")
                            if isinstance(text, str):
                                parts.append(text)
                            else:
                                parts.append("[MCP resource contains binary content unavailable to the model.]")
                        elif kind == "resource_link":
                            name, uri = block.get("name"), block.get("uri")
                            parts.append("MCP resource: " + " ".join(
                                item for item in (name, uri) if isinstance(item, str)
                            ))
                        else:
                            parts.append("[Unsupported MCP content block.]")
                    else:
                        parts.append(str(block) if isinstance(block, (str, int, float, bool)) else "")
                return "\n".join(parts)
            else:
                return str(content)

        elif "output" in mcp_result:
            # Simple output format
            return str(mcp_result["output"])

        elif "result" in mcp_result:
            # JSON-RPC result format
            return str(mcp_result["result"])

        else:
            # Fallback: stringify entire result
            return str(mcp_result)

    async def _execute_file_operation(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Execute a file operation.

        Args:
            tool_data: File operation data from parser

        Returns:
            Tool execution result
        """
        tool_id = tool_data.get("id", "unknown")
        tool_type = tool_data.get("type", "unknown")

        logger.debug(f"Executing file operation: {tool_type}")

        # Run file operation synchronously (file I/O is blocking anyway)
        # Use asyncio.to_thread to avoid blocking the event loop
        try:
            if tool_type == "file_find":
                # Capture the active workspace before entering the worker. Search
                # never accepts a root or session cwd from the tool arguments.
                result_dict = await asyncio.to_thread(
                    self.file_ops_executor.execute_operation,
                    tool_data,
                    workspace=self.workspace or Path.cwd(),
                )
            else:
                result_dict = await asyncio.to_thread(
                    self.file_ops_executor.execute_operation, tool_data
                )

            # Convert to ToolExecutionResult, preserving metadata (e.g., diff_info)
            metadata = {}
            if "diff_info" in result_dict:
                metadata["diff_info"] = result_dict["diff_info"]
            if "diffs" in result_dict:
                metadata["diffs"] = result_dict["diffs"]
            if "tool_output_path" in result_dict:
                metadata["tool_output_path"] = result_dict["tool_output_path"]
            if "file_content_hash" in result_dict:
                metadata["file_content_hash"] = result_dict["file_content_hash"]
            if "file_read_complete" in result_dict:
                metadata["file_read_complete"] = result_dict["file_read_complete"]
            # Propagate file path for context-service ledger ingestion
            file_path = (
                tool_data.get("file")
                or tool_data.get("file_path")
                or tool_data.get("arguments", {}).get("path")
                or tool_data.get("arguments", {}).get("file_path")
                or tool_data.get("from")  # move/copy source
            )
            if file_path:
                metadata["file_path"] = self._resolve_workspace_path(file_path)
            to_path = tool_data.get("to")  # move/copy destination
            if to_path:
                metadata["to_path"] = self._resolve_workspace_path(to_path)

            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type=tool_type,
                success=result_dict.get("success", False),
                output=result_dict.get("output", ""),
                error=result_dict.get("error", ""),
                metadata=metadata,
            )

        except Exception as e:
            import traceback

            error_trace = traceback.format_exc()
            logger.error(f"File operation execution failed: {error_trace}")
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type=tool_type,
                success=False,
                error=f"File operation error: {str(e)}",
            )

    def _resolve_workspace_path(self, file_path: str) -> str:
        """Resolve relative file metadata against the executor workspace."""
        try:
            path = Path(file_path).expanduser()
            if path.is_absolute() or self.workspace is None:
                return str(path)
            return str((self.workspace / path).resolve())
        except Exception:
            return file_path

    def _block_kollab_terminal_spawn_enabled(self) -> bool:
        """Return whether the owner opted in to the Kollab terminal block."""
        if not self._config:
            return False
        return self._config.get("tools.block_kollab_terminal_spawn", False) is True

    def _resolve_terminal_cwd(self, cwd_value: Optional[str]) -> Optional[Path]:
        """Resolve terminal cwd relative to the executor workspace when present."""
        if not cwd_value:
            return self.workspace

        path = Path(cwd_value).expanduser()
        if not path.is_absolute() and self.workspace is not None:
            path = self.workspace / path
        return path.resolve()

    async def _execute_sandbox_promote(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Validate a scratch checkout and issue a promotion token (#725)."""
        args = tool_data.get("arguments") or {}
        scratch = tool_data.get("scratch") or args.get("scratch") or ""
        root = tool_data.get("root") or args.get("root") or ""
        tool_id = tool_data.get("id", "unknown")
        if not scratch or not root:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="sandbox_promote",
                success=False,
                error="sandbox-promote needs both scratch and root",
            )
        outcome = await asyncio.to_thread(
            self.sandbox_gate.promote,
            self._resolve_workspace_path(scratch),
            self._resolve_workspace_path(root),
        )
        ok = outcome["success"]
        return ToolExecutionResult(
            tool_id=tool_id,
            tool_type="sandbox_promote",
            success=ok,
            output=outcome["message"] if ok else "",
            error="" if ok else outcome["message"],
        )

    async def _execute_workspace_set(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Switch the agent's working directory.

        Updates self.workspace and calls os.chdir() so the status bar
        cwd widget reflects the change immediately.

        Args:
            tool_data: Tool information containing the path parameter.

        Returns:
            ToolExecutionResult with confirmation or error.
        """
        import os

        tool_id = tool_data.get("id", "unknown")

        # Extract path from tool_data — support both nested XML and flat params
        params = tool_data.get("parameters", tool_data)
        raw_path = (
            params.get("path")
            or params.get("Path")
            or tool_data.get("path")
        )

        if not raw_path:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="workspace_set",
                success=False,
                error="Missing required parameter: path",
            )

        try:
            # Expand ~ and resolve relative to current workspace
            expanded = Path(raw_path).expanduser()
            if not expanded.is_absolute() and self.workspace is not None:
                expanded = self.workspace / expanded
            resolved = expanded.resolve()

            if not resolved.exists():
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="workspace_set",
                    success=False,
                    error=f"Directory not found: {raw_path}",
                )

            if not resolved.is_dir():
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="workspace_set",
                    success=False,
                    error=f"Not a directory: {raw_path}",
                )

            # Update both tool roots only after changing the process cwd succeeds.
            old_workspace = str(self.workspace) if self.workspace else str(Path.cwd())
            os.chdir(str(resolved))
            self.workspace = resolved
            self.file_ops_executor.project_root = resolved

            logger.info(f"Workspace switched: {old_workspace} -> {resolved}")

            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="workspace_set",
                success=True,
                output=f"Workspace changed to: {resolved}",
                metadata={
                    "old_workspace": old_workspace,
                    "new_workspace": str(resolved),
                },
            )

        except PermissionError:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="workspace_set",
                success=False,
                error=f"Permission denied: {raw_path}",
            )
        except Exception as e:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="workspace_set",
                success=False,
                error=f"Failed to switch workspace: {e}",
            )

    async def _execute_mcp_reload(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Reload MCP server connections and rediscover tools.

        Calls mcp_integration.reload_mcp_servers() to close active
        connections, reload config files, and reconnect.

        Args:
            tool_data: Tool information (no required params).

        Returns:
            ToolExecutionResult with reload summary or error.
        """
        import time

        tool_id = tool_data.get("id", "unknown")
        start_time = time.time()

        if self.mcp_integration is None:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="mcp_reload",
                success=False,
                error="MCP integration is not available in this session.",
            )

        try:
            counts = await self.mcp_integration.reload_mcp_servers()
            elapsed = time.time() - start_time

            configured = counts.get("configured", 0)
            discovered = counts.get("discovered", 0)
            reconnected = counts.get("reconnected", 0)
            failed = int(counts.get("failed", 0) or 0)
            failed_servers = counts.get("failed_servers", []) or []
            cancelled = bool(counts.get("cancelled", False))

            if not isinstance(failed_servers, list):
                failed_servers = [str(failed_servers)]
            failed = max(failed, len(failed_servers))

            # Count total tools discovered
            total_tools = 0
            if hasattr(self.mcp_integration, "get_tool_definitions_for_api"):
                total_tools = len(
                    self.mcp_integration.get_tool_definitions_for_api()
                )

            output = (
                f"MCP servers {'reloaded' if not failed and not cancelled else 'reload incomplete'}.\n"
                f"  Configured: {configured}\n"
                f"  Discovered: {discovered}\n"
                f"  Reconnected: {reconnected}\n"
                f"  Failed: {failed}\n"
                f"  Tools available: {total_tools}"
            )
            if failed_servers:
                output += f"\n  Failed servers: {', '.join(str(name) for name in failed_servers)}"
            if cancelled:
                output += "\n  Cancelled by user."

            success = not failed and not cancelled
            error = ""
            if failed_servers:
                error = f"MCP reload failed for: {', '.join(str(name) for name in failed_servers)}"
            elif cancelled:
                error = "MCP reload cancelled by user"

            logger.info(
                f"MCP reload {'complete' if success else 'incomplete'}: "
                f"{reconnected}/{configured} servers, {total_tools} tools "
                f"({elapsed:.1f}s)"
            )

            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="mcp_reload",
                success=success,
                output=output,
                error=error,
                metadata={
                    "configured": configured,
                    "discovered": discovered,
                    "reconnected": reconnected,
                    "failed": failed,
                    "failed_servers": failed_servers,
                    "cancelled": cancelled,
                    "total_tools": total_tools,
                    "elapsed": round(elapsed, 2),
                },
            )

        except Exception as e:
            logger.error(f"MCP reload failed: {e}")
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="mcp_reload",
                success=False,
                error=f"MCP reload failed: {e}",
            )

    async def _execute_tool_search(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Search for available tools by keyword.

        Searches both the built-in ToolRegistry and the MCP integration's
        tool_registry dict. Returns a compact list (name, category/source,
        one-line description) without full schemas.

        Args:
            tool_data: Tool information containing 'query' (required).

        Returns:
            ToolExecutionResult with formatted search results.
        """
        tool_id = tool_data.get("id", "unknown")

        # Extract query — support both nested XML and flat params
        params = tool_data.get("parameters", tool_data)
        query = (
            params.get("query")
            or params.get("Query")
            or tool_data.get("query")
            or ""
        )
        query = query.strip().lower()

        results: List[Dict[str, str]] = []

        # Search built-in tools from the ToolRegistry
        try:
            from .tool_registry import get_registry
            registry = get_registry()

            for tool in registry.list():
                # Skip the on-demand tools themselves — no recursive searching
                if tool.category == "on_demand":
                    continue

                if not query:
                    # No query — return all tools (full catalog)
                    results.append({
                        "name": tool.name,
                        "category": tool.category,
                        "source": "built-in",
                        "description": tool.description.split(".")[0] + ".",
                    })
                else:
                    searchable = f"{tool.name} {tool.category} {tool.description}".lower()
                    if query in searchable:
                        results.append({
                            "name": tool.name,
                            "category": tool.category,
                            "source": "built-in",
                            "description": tool.description.split(".")[0] + ".",
                        })
        except Exception as e:
            logger.warning(f"Tool search: registry query failed: {e}")

        # Search MCP tools from the MCP integration
        if self.mcp_integration and hasattr(self.mcp_integration, "tool_registry"):
            for tool_name, tool_info in self.mcp_integration.tool_registry.items():
                if not tool_info.get("enabled", True):
                    continue

                server = tool_info.get("server", "unknown")
                canonical = canonical_mcp_name(tool_name, tool_info)
                definition = tool_info.get("definition", {})
                description = definition.get("description", "")

                searchable = f"{tool_name} {canonical} {server} {description}".lower()
                if query in searchable:
                    results.append({
                        "name": canonical,
                        "category": "mcp",
                        "source": f"MCP ({server})",
                        "description": description.split(".")[0] + "." if description else "",
                    })

        # Rank results: name matches first, then description matches
        def _rank(r: Dict[str, str]) -> int:
            name_lower = r["name"].lower()
            if query in name_lower:
                return 0  # name match = highest relevance
            return 1

        results.sort(key=_rank)

        if not results:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_search",
                success=True,
                output=f"No tools found matching '{query}'.",
                metadata={"query": query, "result_count": 0},
            )

        # Format compact output
        lines = [f"Found {len(results)} tool(s) matching '{query}':\n"]
        for r in results:
            desc = r["description"] or "(no description)"
            lines.append(f"  {r['name']}  [{r['source']}]  {desc}")

        lines.append("\nUse tool-load to activate any of these tools.")

        return ToolExecutionResult(
            tool_id=tool_id,
            tool_type="tool_search",
            success=True,
            output="\n".join(lines),
            metadata={"query": query, "result_count": len(results)},
        )

    async def _execute_tool_load(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Load a tool's full definition into the active session.

        For built-in tools: returns full markdown docs when the tool is in
        the bundle's declared scope. For MCP tools: marks a declared tool as
        enabled and returns its schema. Loading never expands bundle scope.

        Args:
            tool_data: Tool information containing 'name' (required).

        Returns:
            ToolExecutionResult with the loaded tool's full definition.
        """
        tool_id = tool_data.get("id", "unknown")

        # Extract name — support both nested XML and flat params
        params = tool_data.get("parameters", tool_data)
        tool_name = (
            params.get("name")
            or params.get("Name")
            or tool_data.get("name")
            or ""
        )
        tool_name = tool_name.strip()

        if not tool_name:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error="Missing required parameter: name",
            )

        # A tool-load call may expose documentation, but it must not grant
        # capabilities outside the bundle's declared tool list.
        if (
            tool_name.startswith("mcp:")
            and self._enforce_bundle_scope
            and self._mcp_bundle_tools is not None
        ):
            registry = getattr(self.mcp_integration, "tool_registry", {})
            if not scope_allows_mcp_tool(self._mcp_bundle_tools, tool_name, registry, self._plugin_handlers):
                allowed_tools = ", ".join(sorted(set(self._mcp_bundle_tools)))
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="tool_load",
                    success=False,
                    error=(
                        f"Tool '{tool_name}' is not in this agent's allowed "
                        f"tools list: {allowed_tools}"
                    ),
                )

        # Check if it's an MCP tool (format: mcp:server:tool_name)
        if tool_name.startswith("mcp:"):
            return await self._load_mcp_tool(tool_id, tool_name)

        # Built-in tool — look up in the ToolRegistry
        try:
            from .tool_registry import get_registry
            registry = get_registry()
        except Exception as e:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error=f"Tool registry unavailable: {e}",
            )

        tool_def = registry.get(tool_name)
        if tool_def is None:
            # Try native name lookup (user might pass underscore form)
            tool_def = registry.get_by_native_name(tool_name)
        if tool_def is None:
            # Try XML tag lookup
            tool_def = registry.get_by_xml_tag(tool_name)

        if tool_def is None:
            available = ", ".join(registry.names())
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error=f"Tool not found: {tool_name}. Use tool-search to find available tools.",
                metadata={"available_tools": available},
            )

        declared_names = {tool_def.name, tool_name}
        if (
            self._enforce_bundle_scope
            and self._bundle_tools is not None
            and not declared_names.intersection(self._bundle_tools)
        ):
            allowed_tools = ", ".join(sorted(set(self._bundle_tools)))
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error=(
                    f"Tool '{tool_def.name}' is not in this agent's allowed "
                    f"tools list: {allowed_tools}"
                ),
            )

        # Generate full documentation
        markdown = tool_def.to_markdown()

        output = (
            f"Tool loaded: {tool_def.name}\n\n"
            f"{markdown}"
        )

        # Issue #202: a load just changed the dynamic scope, so the native
        # API schema list must be refreshed for the tool to be callable
        # in native mode on the next turn.
        await self._notify_scope_change()

        return ToolExecutionResult(
            tool_id=tool_id,
            tool_type="tool_load",
            success=True,
            output=output,
            metadata={
                "loaded_tool": tool_def.name,
                "category": tool_def.category,
                "already_active": True,
            },
        )

    async def _load_mcp_tool(
        self, tool_id: str, full_name: str
    ) -> ToolExecutionResult:
        """Load an MCP tool by its full name (mcp:server:tool_name).

        Args:
            tool_id: The executing tool's ID.
            full_name: Full MCP tool name in mcp:server:tool_name format.

        Returns:
            ToolExecutionResult with the MCP tool's schema.
        """
        # Parse mcp:server:tool_name
        parts = full_name.split(":", 2)
        if len(parts) < 3:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error=(
                    f"Invalid MCP tool name format: {full_name}. "
                    f"Expected: mcp:<server>:<tool_name>"
                ),
            )

        _prefix, encoded_server, encoded_tool_name = parts
        server, tool_name = unquote(encoded_server), unquote(encoded_tool_name)
        if make_canonical_mcp_name(server, tool_name) != full_name:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error="Invalid MCP tool name encoding; use the name shown by tool-search.",
            )

        if self.mcp_integration is None:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error="MCP integration is not available in this session.",
            )

        denied = self._check_bundle_scope("mcp_tool", tool_name=full_name)
        if denied:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error=denied,
            )

        # Resolve canonical display names to their provider-safe wire aliases.
        registry = self.mcp_integration.tool_registry
        _, ambiguous = resolve_mcp_name(registry, full_name, self._plugin_handlers)
        if ambiguous:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error=f"MCP tool name is ambiguous: {full_name}",
            )
        matching = [
            (alias, item) for alias, item in registry.items()
            if item.get("server") == server and (alias == tool_name or item.get("remote_name", alias) == tool_name)
        ]
        if not matching:
            other = [
                (alias, item) for alias, item in registry.items()
                if alias == tool_name or item.get("remote_name", alias) == tool_name
            ]
            if len(other) == 1:
                actual_server = other[0][1].get("server", "")
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="tool_load",
                    success=False,
                    error=f"Tool '{tool_name}' belongs to server '{actual_server}', not '{server}'.",
                )
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error=f"MCP tool not found: {tool_name}. Use tool-search to find available tools.",
            )

        if len(matching) != 1:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error=f"MCP tool name is ambiguous: {full_name}",
            )
        alias, mcp_tool = matching[0]

        # Check if server is connected
        if server not in self.mcp_integration.server_connections:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="tool_load",
                success=False,
                error=f"MCP server '{server}' is not connected. Use mcp-reload to reconnect.",
            )

        # Ensure enabled
        mcp_tool["enabled"] = True

        # Issue #202: enabling an MCP tool changes what the native API
        # should expose — refresh the schema list via the coordinator
        # callback (no-op when none is wired).
        await self._notify_scope_change()

        definition = mcp_tool.get("definition", {})
        description = definition.get("description", "(no description)")
        schema = definition.get("parameters", {})

        # Format the schema for the agent
        import json

        schema_str = json.dumps(schema, indent=2) if schema else "{}"

        output = (
            f"MCP tool loaded: {full_name}\n"
            f"  Server: {server}\n"
            f"  Description: {description}\n"
            f"  Schema: {schema_str}\n\n"
            f"This tool is now active. Use it as an MCP tool call with "
            f"the name '{alias}'."
        )

        return ToolExecutionResult(
            tool_id=tool_id,
            tool_type="tool_load",
            success=True,
            output=output,
            metadata={
                "loaded_tool": full_name,
                "mcp_server": server,
                "mcp_tool_name": mcp_tool.get("remote_name") or alias,
                "mcp_wire_name": alias,
                "category": "mcp",
            },
        )


    def _update_stats(self, result: ToolExecutionResult):
        """Update execution statistics.

        Args:
            result: Tool execution result
        """
        self.stats["total_executions"] += 1
        self.stats["total_execution_time"] += result.execution_time

        if result.success:
            self.stats["successful_executions"] += 1
        else:
            self.stats["failed_executions"] += 1

        if result.tool_type == "terminal":
            self.stats["terminal_executions"] += 1
        elif result.tool_type == "mcp_tool":
            self.stats["mcp_executions"] += 1
        elif result.tool_type.startswith("file_"):
            self.stats["file_op_executions"] += 1
        elif result.tool_type in ("web_fetch", "web_search"):
            self.stats.setdefault("web_executions", 0)
            self.stats["web_executions"] += 1
        elif result.tool_type in ("mcp_reload", "mcp-reload"):
            self.stats.setdefault("mcp_reload_executions", 0)
            self.stats["mcp_reload_executions"] += 1
        elif result.tool_type in ("tool_search", "tool_load"):
            self.stats.setdefault("on_demand_executions", 0)
            self.stats["on_demand_executions"] += 1

    def get_execution_stats(self) -> Dict[str, Any]:
        """Get execution statistics.

        Returns:
            Dictionary of execution statistics
        """
        total = self.stats["total_executions"]
        if total == 0:
            return {**self.stats, "success_rate": 0.0, "average_time": 0.0}

        return {
            **self.stats,
            "success_rate": self.stats["successful_executions"] / total,
            "average_time": self.stats["total_execution_time"] / total,
        }

    def format_result_for_conversation(self, result: ToolExecutionResult) -> str:
        """Format tool result for conversation history.

        Args:
            result: Tool execution result

        Returns:
            Formatted string for conversation logging
        """
        if result.success:
            return f"[{result.tool_type}] {result.output}"
        else:
            return f"[{result.tool_type}] ERROR: {result.error}"

    def reset_stats(self):
        """Reset execution statistics."""
        self.stats = {
            "total_executions": 0,
            "successful_executions": 0,
            "failed_executions": 0,
            "terminal_executions": 0,
            "mcp_executions": 0,
            "file_op_executions": 0,
            "total_execution_time": 0.0,
        }
        logger.info("Tool execution statistics reset")

    # ------------------------------------------------------------------
    # WEB TOOLS (web-fetch, web-search)
    # ------------------------------------------------------------------

    async def _execute_web_fetch(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Fetch a URL and return cleaned text content.

        Uses aiohttp with a 30-second timeout. Content extraction prioritizes
        JSON-LD article bodies, semantic HTML5, and readability. JSON-LD
        descriptions supplement the result only when longer than page text.
        If the extracted text is suspiciously sparse (<500 chars
        from a 200 OK), retries with Playwright headless browser (if installed)
        to handle JS-rendered pages.

        At most 500000 downloaded bytes are retained and decoded input is
        capped at 2000000 bytes. A one-byte lookahead detects overflow. The
        complete output, including its URL header and any truncation marker,
        is capped by max_chars (default 5000, maximum 50000).

        Args:
            tool_data: Dict with 'url' (required), 'max_chars' (optional),
                       and 'extract_main' (optional, default true).

        Returns:
            ToolExecutionResult with the cleaned text or an error message.
        """
        import zlib
        from contextlib import asynccontextmanager
        from urllib.parse import urljoin, urlparse

        import aiohttp

        tool_id = tool_data.get("id", "unknown")
        url = tool_data.get("url", "").strip()
        max_chars = tool_data.get("max_chars", 5000)
        extract_main = tool_data.get("extract_main", True)

        if isinstance(max_chars, str):
            try:
                max_chars = int(max_chars)
            except ValueError:
                max_chars = None

        if (
            isinstance(max_chars, bool)
            or not isinstance(max_chars, int)
            or max_chars < 1
            or max_chars > 50_000
        ):
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_fetch",
                success=False,
                error="max_chars must be an integer from 1 to 50000",
            )

        if not url:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_fetch",
                success=False,
                error="No URL provided",
            )

        # Basic URL validation
        parsed = urlparse(url)
        if not parsed.scheme or not parsed.netloc:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_fetch",
                success=False,
                error="Invalid URL",
            )
        if parsed.scheme not in ("http", "https"):
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_fetch",
                success=False,
                error=f"Unsupported scheme: {parsed.scheme} (only http/https)",
            )

        try:
            max_download_bytes = 500_000
            max_decoded_bytes = 2_000_000
            redirect_statuses = {301, 302, 303, 307, 308}
            timeout = aiohttp.ClientTimeout(total=30)
            loop = asyncio.get_running_loop()
            total_timeout = timeout.total if timeout.total is not None else 30
            deadline = loop.time() + total_timeout

            @asynccontextmanager
            async def request_before_deadline(
                request_context: Any,
            ) -> AsyncIterator[Any]:
                async with asyncio.timeout_at(deadline):
                    async with request_context as response:
                        yield response

            headers = {
                "Accept-Encoding": "identity, gzip, deflate",
                "User-Agent": (
                    "Mozilla/5.0 (compatible; KollabAgent/1.0; "
                    "+https://github.com/kollaborai/kollab)"
                ),
            }
            async with aiohttp.ClientSession(
                timeout=timeout, auto_decompress=False
            ) as session:
                current_url = url
                downloaded = 0
                for redirect_count in range(11):
                    if downloaded > max_download_bytes:
                        return ToolExecutionResult(
                            tool_id=tool_id,
                            tool_type="web_fetch",
                            success=False,
                            error="Response exceeded the 500000-byte download limit",
                        )
                    async with request_before_deadline(
                        session.get(
                            current_url, headers=headers, allow_redirects=False
                        )
                    ) as resp:
                        if resp.status in redirect_statuses:
                            location = resp.headers.get("Location")
                            if not location:
                                return ToolExecutionResult(
                                    tool_id=tool_id,
                                    tool_type="web_fetch",
                                    success=False,
                                    error="Redirect response had no Location header",
                                )
                            if redirect_count == 10:
                                return ToolExecutionResult(
                                    tool_id=tool_id,
                                    tool_type="web_fetch",
                                    success=False,
                                    error="Too many redirects",
                                )
                            try:
                                redirect_length = int(
                                    resp.headers.get("Content-Length", "")
                                )
                            except ValueError, TypeError:
                                redirect_length = None
                            if (
                                redirect_length is not None
                                and redirect_length > max_download_bytes - downloaded
                            ):
                                return ToolExecutionResult(
                                    tool_id=tool_id,
                                    tool_type="web_fetch",
                                    success=False,
                                    error="Response exceeded the 500000-byte download limit",
                                )
                            while True:
                                redirect_chunk = await resp.content.read(
                                    min(
                                        64 * 1024,
                                        max_download_bytes - downloaded + 1,
                                    )
                                )
                                if not redirect_chunk:
                                    break
                                downloaded += len(redirect_chunk)
                                if downloaded > max_download_bytes:
                                    return ToolExecutionResult(
                                        tool_id=tool_id,
                                        tool_type="web_fetch",
                                        success=False,
                                        error="Response exceeded the 500000-byte download limit",
                                    )
                            current_url = urljoin(current_url, location)
                            redirected = urlparse(current_url)
                            if redirected.scheme not in ("http", "https"):
                                return ToolExecutionResult(
                                    tool_id=tool_id,
                                    tool_type="web_fetch",
                                    success=False,
                                    error="Redirect used an unsupported URL scheme",
                                )
                            continue

                        if resp.status >= 400:
                            return ToolExecutionResult(
                                tool_id=tool_id,
                                tool_type="web_fetch",
                                success=False,
                                error=f"HTTP {resp.status} {resp.reason}",
                            )

                        final_url = str(resp.url)
                        content_length = resp.headers.get("Content-Length")
                        try:
                            declared_length = (
                                int(content_length) if content_length else None
                            )
                        except ValueError, TypeError:
                            declared_length = None
                        if declared_length is not None and declared_length < 0:
                            declared_length = None
                        if (
                            declared_length is not None
                            and declared_length > max_download_bytes - downloaded
                        ):
                            return ToolExecutionResult(
                                tool_id=tool_id,
                                tool_type="web_fetch",
                                success=False,
                                error="Response exceeded the 500000-byte download limit",
                            )

                        encoding = resp.headers.get(
                            "Content-Encoding", "identity"
                        ).lower()
                        decompressor = None
                        if encoding in ("", "identity"):
                            pass
                        elif encoding == "gzip":
                            decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
                        elif encoding == "deflate":
                            # Servers use both the zlib wrapper and raw DEFLATE
                            # despite the HTTP deflate coding specifying a wrapper.
                            decompressor = None
                        else:
                            return ToolExecutionResult(
                                tool_id=tool_id,
                                tool_type="web_fetch",
                                success=False,
                                error="Response uses an unsupported content encoding",
                            )

                        decoded_parts = []
                        decoded_size = 0
                        deflate_prefix = bytearray()
                        while True:
                            chunk = await resp.content.read(
                                min(64 * 1024, max_download_bytes - downloaded + 1)
                            )
                            if not chunk:
                                break
                            downloaded += len(chunk)
                            if downloaded > max_download_bytes:
                                return ToolExecutionResult(
                                    tool_id=tool_id,
                                    tool_type="web_fetch",
                                    success=False,
                                    error="Response exceeded the 500000-byte download limit",
                                )
                            if encoding == "deflate" and decompressor is None:
                                deflate_prefix.extend(chunk)
                                if len(deflate_prefix) < 2:
                                    continue
                                cmf, flg = deflate_prefix[:2]
                                has_zlib_header = (
                                    cmf & 0x0F == 8
                                    and cmf >> 4 <= 7
                                    and ((cmf << 8) | flg) % 31 == 0
                                )
                                window_bits = (
                                    zlib.MAX_WBITS if has_zlib_header else -zlib.MAX_WBITS
                                )
                                decompressor = zlib.decompressobj(window_bits)
                                chunk = bytes(deflate_prefix)
                                deflate_prefix.clear()
                            if (
                                encoding == "gzip"
                                and decompressor is not None
                                and decompressor.eof
                            ):
                                # A gzip member can end exactly at a read boundary.
                                decompressor = zlib.decompressobj(
                                    16 + zlib.MAX_WBITS
                                )
                            if decompressor is None:
                                decoded = chunk
                            else:
                                pending = chunk
                                while True:
                                    decoded = decompressor.decompress(
                                        pending,
                                        max_decoded_bytes - decoded_size + 1,
                                    )
                                    if decompressor.unconsumed_tail:
                                        return ToolExecutionResult(
                                            tool_id=tool_id,
                                            tool_type="web_fetch",
                                            success=False,
                                            error="Response exceeded the 2000000-byte decoded limit",
                                        )
                                    decoded_size += len(decoded)
                                    if decoded_size > max_decoded_bytes:
                                        return ToolExecutionResult(
                                            tool_id=tool_id,
                                            tool_type="web_fetch",
                                            success=False,
                                            error="Response exceeded the 2000000-byte decoded limit",
                                        )
                                    decoded_parts.append(decoded)
                                    if encoding != "gzip" or not decompressor.unused_data:
                                        break
                                    pending = decompressor.unused_data
                                    decompressor = zlib.decompressobj(
                                        16 + zlib.MAX_WBITS
                                    )
                            if decompressor is None:
                                decoded_size += len(chunk)
                                if decoded_size > max_decoded_bytes:
                                    return ToolExecutionResult(
                                        tool_id=tool_id,
                                        tool_type="web_fetch",
                                        success=False,
                                        error="Response exceeded the 2000000-byte decoded limit",
                                    )
                                decoded_parts.append(chunk)

                        if encoding == "gzip" and not decompressor.eof:
                            return ToolExecutionResult(
                                tool_id=tool_id,
                                tool_type="web_fetch",
                                success=False,
                                error="Response contained an incomplete gzip stream",
                            )
                        if encoding == "deflate" and (
                            decompressor is None or not decompressor.eof
                        ):
                            return ToolExecutionResult(
                                tool_id=tool_id,
                                tool_type="web_fetch",
                                success=False,
                                error="Response contained an incomplete deflate stream",
                            )

                        if decompressor is not None:
                            tail = decompressor.flush()
                            decoded_size += len(tail)
                            if decoded_size > max_decoded_bytes:
                                return ToolExecutionResult(
                                    tool_id=tool_id,
                                    tool_type="web_fetch",
                                    success=False,
                                    error="Response exceeded the 2000000-byte decoded limit",
                                )
                            decoded_parts.append(tail)

                        charset = resp.charset
                        if not isinstance(charset, str) or not charset:
                            charset = "utf-8"
                        decoded_body = b"".join(decoded_parts)
                        try:
                            raw = decoded_body.decode(charset, errors="replace")
                        except LookupError:
                            raw = decoded_body.decode("utf-8", errors="replace")
                        break

            # Extract main content using priority chain
            text = self._extract_main_content(raw, extract_main)

            # Playwright fallback: if aiohttp got suspiciously little text
            # from a valid response, render the bounded source and its
            # byte-budgeted script subresources. A JSON-LD article body or a
            # meta description that is the returned text is kept as it is.
            json_ld_body = (
                self._extract_json_ld_article_body(raw)
                if extract_main and 0 < len(text) < 500
                else ""
            )
            meta_description = (
                self._page_meta_description(raw)
                if extract_main and 0 < len(text) < 500
                else ""
            )
            if (
                len(text) < 500
                and not (meta_description and text == meta_description)
                and (not json_ld_body or text != json_ld_body)
            ):
                pw_text = await self._playwright_fetch(
                    raw,
                    page_url=final_url,
                    max_chars=2_000_000,
                    max_download_bytes=max_download_bytes - downloaded,
                    max_decoded_bytes=max_decoded_bytes - decoded_size,
                    deadline=deadline,
                )
                if pw_text and len(pw_text) > len(text):
                    text = pw_text
                    logger.info("web_fetch: used Playwright fallback")

            header = f"URL: {final_url}\n\n"
            output = header + text
            if len(output) > max_chars:
                marker = "\n...[truncated]"
                if max_chars > len(marker):
                    output = output[: max_chars - len(marker)] + marker
                else:
                    output = output[:max_chars]

            parsed_final_url = urlparse(final_url)
            metadata_url = parsed_final_url._replace(
                netloc=parsed_final_url.netloc.rsplit("@", 1)[-1],
                query="",
                fragment="",
            ).geturl()
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_fetch",
                success=True,
                output=output,
                metadata={"url": metadata_url, "chars": len(output)},
            )

        except asyncio.TimeoutError:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_fetch",
                success=False,
                error="Request timeout after 30 seconds",
            )
        except aiohttp.ClientError as e:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_fetch",
                success=False,
                error=f"Network error: {type(e).__name__}",
            )
        except Exception as e:
            logger.error("web_fetch failed: %s", type(e).__name__, exc_info=True)
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_fetch",
                success=False,
                error=f"Fetch error: {type(e).__name__}",
            )

    async def _execute_web_search(
        self, tool_data: Dict[str, Any]
    ) -> ToolExecutionResult:
        """Search the web using DuckDuckGo's HTML endpoint and return results.

        No API key required. Parses the top N results (title, URL, snippet)
        from the DuckDuckGo HTML search page.

        Args:
            tool_data: Dict with 'query' (required) and 'max_results' (optional).

        Returns:
            ToolExecutionResult with formatted search results.
        """
        import aiohttp

        tool_id = tool_data.get("id", "unknown")
        query = tool_data.get("query", "").strip()
        max_results = int(tool_data.get("max_results", 5))

        if not query:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_search",
                success=False,
                error="No search query provided",
            )

        search_url = "https://html.duckduckgo.com/html/"
        params = {"q": query}
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (compatible; KollabAgent/1.0; "
                "+https://github.com/kollaborai/kollab)"
            ),
        }

        try:
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    search_url, data=params, headers=headers, allow_redirects=True
                ) as resp:
                    if resp.status != 200:
                        error = f"Search failed: HTTP {resp.status}"
                        if resp.status == 202:
                            error += "; the search site blocked the request. Use web-fetch to access known URLs."
                        return ToolExecutionResult(
                            tool_id=tool_id,
                            tool_type="web_search",
                            success=False,
                            error=error,
                        )
                    html = await resp.text(errors="replace")

            results = self._parse_ddg_results(html, max_results)

            if not results:
                return ToolExecutionResult(
                    tool_id=tool_id,
                    tool_type="web_search",
                    success=True,
                    output=f"No results found for: {query}",
                    metadata={"query": query, "count": 0},
                )

            lines = [f"Search results for: {query}", ""]
            for i, r in enumerate(results, 1):
                lines.append(f"{i}. {r['title']}")
                lines.append(f"   {r['url']}")
                if r.get("snippet"):
                    lines.append(f"   {r['snippet']}")
                lines.append("")

            lines.append("Use web-fetch to get full content from any result.")

            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_search",
                success=True,
                output="\n".join(lines).strip(),
                metadata={"query": query, "count": len(results)},
            )

        except asyncio.TimeoutError:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_search",
                success=False,
                error="Search timed out after 30 seconds",
            )
        except aiohttp.ClientError as e:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_search",
                success=False,
                error=f"Network error: {e}",
            )
        except Exception as e:
            logger.error(f"web_search error for '{query}': {e}", exc_info=True)
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="web_search",
                success=False,
                error=f"Search error: {e}",
            )

    # ------------------------------------------------------------------
    # HTML / search-result helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _html_to_text(html: str) -> str:
        """Backward-compatible alias for _extract_main_content."""
        return ToolExecutor._extract_main_content(html)

    @staticmethod
    def _extract_main_content(html: str, extract_main: bool = True) -> str:
        """Extract main content from HTML using a priority chain.

        Priority order:
        1. JSON-LD articleBody
        2. Meta description, when longer than the JSON-LD description. It is
           returned ahead of semantic HTML when no JSON-LD articleBody exists;
           otherwise it competes with the articleBody by length.
        3. Semantic HTML5 (<article>, <main>, <section>)
        4. Readability heuristic (highest text-to-tag ratio element)
        5. Longer JSON-LD description, then stripped page text

        Uses beautifulsoup4 with lxml when available and Python's built-in
        html.parser otherwise. Falls back to regex-based extraction if bs4 is
        not available; the regex fallback cannot inspect JSON-LD before
        stripping scripts.
        """
        try:
            from bs4 import BeautifulSoup
            from bs4.exceptions import FeatureNotFound
        except ImportError:
            # bs4 not available — fall back to regex-based extraction
            return ToolExecutor._html_to_text_regex(html, extract_main=extract_main)

        try:
            soup = BeautifulSoup(html, "lxml")
        except FeatureNotFound:
            soup = BeautifulSoup(html, "html.parser")

        if extract_main:
            # JSON-LD lives in script tags, so read it before removing scripts.
            article_body, description = ToolExecutor._extract_json_ld(soup)
            meta_description = ToolExecutor._extract_meta_description(soup)
            if len(description) >= len(meta_description):
                # Only a meta description longer than the JSON-LD description may
                # compete; otherwise the JSON-LD description keeps its place.
                meta_description = ""
        else:
            article_body = description = meta_description = ""

        # Remove non-content elements entirely
        for tag in soup.find_all(["script", "style", "nav", "footer",
                                   "aside", "header", "noscript", "svg", "form",
                                   "button", "iframe"]):
            tag.decompose()

        if extract_main:
            if meta_description and not article_body:
                return meta_description

            # Priority 3: Semantic HTML5 — <article>, <main>
            for selector in ["article", "main", "[role='main']"]:
                element = soup.select_one(selector)
                if element:
                    text = ToolExecutor._soup_to_text(element)
                    if len(text) > 200:
                        structured = max(article_body, meta_description, key=len)
                        return structured if len(structured) > len(text) else text

            # Preformatted samples and inline code are not page prose. A
            # malformed inline code wrapper with block children must not hide
            # the page content it swallowed.
            block_tags = [
                "p", "div", "section", "article", "main", "h1", "h2", "h3",
                "h4", "h5", "h6", "ul", "ol", "li", "table", "blockquote",
            ]
            for tag in soup.find_all("pre"):
                tag.decompose()

            code_tags = soup.find_all("code")
            code_with_blocks = [tag for tag in code_tags if tag.find(block_tags)]
            if code_with_blocks:
                import re

                line_offsets = [0]
                for line in html.splitlines(keepends=True):
                    line_offsets.append(line_offsets[-1] + len(line))
                code_tag_tokens = re.compile(r"<(/?)\s*code\b[^>]*>", re.IGNORECASE)

            for tag in code_tags:
                if tag.find(block_tags):
                    source_line = getattr(tag, "sourceline", None)
                    source_pos = getattr(tag, "sourcepos", None)
                    if (
                        source_line is None
                        or source_pos is None
                        or source_line < 1
                        or source_line >= len(line_offsets)
                    ):
                        has_closing_tag = True
                    else:
                        source_start = line_offsets[source_line - 1] + source_pos
                        tokens = code_tag_tokens.finditer(html, source_start)
                        opening = next(tokens, None)
                        has_closing_tag = (
                            opening is None
                            or opening.start() != source_start
                            or bool(opening.group(1))
                        )
                        if not has_closing_tag:
                            depth = 1
                            for token in tokens:
                                if token.group(1):
                                    depth -= 1
                                    if depth == 0:
                                        has_closing_tag = True
                                        break
                                elif not token.group(0).rstrip().endswith("/>"):
                                    depth += 1

                    if has_closing_tag:
                        tag.decompose()
                    else:
                        for child in list(tag.contents):
                            if isinstance(child, str):
                                child.extract()
                            elif child.name not in block_tags and child.find(block_tags) is None:
                                child.decompose()
                        tag.unwrap()
                else:
                    tag.decompose()

            # Priority 3: Readability heuristic — find densest content block
            text = ToolExecutor._readability_extract(soup)
            if text and len(text) > 200:
                structured = max(article_body, meta_description, key=len)
                return structured if len(structured) > len(text) else text

        # Prefer shorter structured candidates only when they add more than
        # the semantic, readability, and plain-text fallbacks already found.
        text = ToolExecutor._soup_to_text(soup)
        if extract_main:
            if len(article_body) > len(text):
                return article_body
            if len(meta_description) > len(text):
                return meta_description
            if len(description) > len(text):
                return description
        return text

    @staticmethod
    def _extract_json_ld_article_body(html: str) -> str:
        """Return a usable JSON-LD article body when the parser is available."""
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            return ""

        soup = BeautifulSoup(html, "html.parser")
        article_body, _ = ToolExecutor._extract_json_ld(soup)
        return article_body

    @staticmethod
    def _has_meta_description(html: str) -> bool:
        """Whether HTML has a supported non-empty meta description."""
        return bool(ToolExecutor._page_meta_description(html))

    @staticmethod
    def _page_meta_description(html: str) -> str:
        """Return the longest supported meta description in HTML, or "".

        This is the text `_extract_main_content` returns when it picks the meta
        description, so a fetch can tell that result from other text. It reads
        with bs4 when installed and with the regex fallback otherwise.
        """
        try:
            from bs4 import BeautifulSoup
            from bs4.exceptions import FeatureNotFound
        except ImportError:
            return ToolExecutor._regex_meta_description(html)

        try:
            soup = BeautifulSoup(html, "lxml")
        except FeatureNotFound:
            soup = BeautifulSoup(html, "html.parser")
        return ToolExecutor._extract_meta_description(soup)

    @staticmethod
    def _regex_meta_description(html: str) -> str:
        """Longest standard or social meta description, for the no-bs4 fallback."""
        return max(
            (
                " ".join(content.split())
                for name, content in ToolExecutor._regex_meta_name_content(html)
                if name in {"description", "og:description", "twitter:description"}
            ),
            key=len,
            default="",
        )

    @staticmethod
    def _extract_json_ld(soup) -> tuple[str, str]:
        """Return the longest articleBody and description from JSON-LD tags."""
        import json

        article_body = ""
        description = ""
        for script in soup.find_all("script"):
            script_type = script.get("type")
            if not isinstance(script_type, str) or (
                script_type.split(";", 1)[0].strip().lower()
                != "application/ld+json"
            ):
                continue
            try:
                data = json.loads(script.string or "")
                # Handle top-level arrays and graph-wrapped JSON-LD nodes.
                items = [data]
                while items:
                    item = items.pop()
                    if isinstance(item, list):
                        items.extend(reversed(item))
                        continue
                    if not isinstance(item, dict):
                        continue
                    graph = item.get("@graph")
                    if isinstance(graph, (dict, list)):
                        items.append(graph)
                    # Look for articleBody first (richest content)
                    body = item.get("articleBody")
                    if not isinstance(body, str) or not body.strip():
                        body = item.get("text", "")
                    if isinstance(body, str):
                        # Normalize each line so padded text cannot win by length.
                        lines = [" ".join(ln.split()) for ln in body.splitlines()]
                        lines = [line for line in lines if line]
                        normalized_body = "\n".join(lines)
                        if normalized_body and len(normalized_body) > len(article_body):
                            article_body = normalized_body
                    # Keep the longest usable description while examining all
                    # scripts for an article body.
                    desc = item.get("description")
                    if isinstance(desc, str):
                        normalized_description = desc.strip()
                        if (
                            len(normalized_description) > len(description)
                            and len(normalized_description) > 100
                        ):
                            description = normalized_description
            except (json.JSONDecodeError, TypeError):
                continue
        return article_body, description

    @staticmethod
    def _extract_meta_description(soup) -> str:
        """Return the longest usable standard or social meta description."""
        descriptions = []
        for tag in soup.find_all("meta"):
            kind = (tag.get("name") or tag.get("property") or "").strip().lower()
            content = tag.get("content")
            if (
                kind in {"description", "og:description", "twitter:description"}
                and isinstance(content, str)
            ):
                normalized = " ".join(content.split())
                if normalized:
                    descriptions.append(normalized)
        return max(descriptions, key=len, default="")

    @staticmethod
    def _readability_extract(soup) -> str:
        """Find the element with the highest text-to-tag ratio.

        Scores each <div> and <section> by text length / number of child
        tags. Returns the text from the highest-scoring element.
        """
        best_text = ""
        best_score = 0

        for element in soup.find_all(["div", "section"]):
            # Skip tiny elements
            text = element.get_text(separator=" ", strip=True)
            if len(text) < 200:
                continue

            # Score: text length weighted by text-to-tag ratio
            tag_count = len(element.find_all())
            if tag_count == 0:
                continue
            ratio = len(text) / tag_count
            # Prefer elements with more text, but penalize high tag density
            score = len(text) * min(ratio / 10, 1.0)

            if score > best_score:
                best_score = score
                best_text = text

        if best_text:
            lines = [ln.strip() for ln in best_text.split("\n") if ln.strip()]
            return "\n".join(lines)
        return ""

    @staticmethod
    def _soup_to_text(element) -> str:
        """Extract clean text from a BeautifulSoup element.

        Inserts newlines for block-level tags, decodes entities,
        collapses whitespace.
        """
        # Insert newlines for block-level elements
        for tag in element.find_all(["p", "div", "br", "h1", "h2", "h3",
                                      "h4", "h5", "h6", "li", "tr", "blockquote",
                                      "pre"]):
            tag.append("\n")

        text = element.get_text()
        lines = [line.strip() for line in text.split("\n")]
        lines = [line for line in lines if line]
        return "\n".join(lines)

    @staticmethod
    def _regex_meta_name_content(html: str) -> list[tuple[str, str]]:
        """(name or property, content) for each meta tag, for the no-bs4 fallback.

        Attribute names are matched whole and quoted values are consumed as
        tokens, so `data-name`, `data-content`, or `name=` inside a value cannot
        stand in for a real attribute. As in HTML, the first duplicate wins.
        """
        import html as html_mod
        import re

        pairs: list[tuple[str, str]] = []
        for tag in re.findall(
            r"<meta\b(?:\"[^\"]*\"|'[^']*'|[^'\">])*?>",
            html,
            flags=re.IGNORECASE,
        ):
            attrs: dict[str, str] = {}
            for attr, double, single, bare in re.findall(
                r"([^\s\"'<>/=]+)(?:\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+)))?",
                tag,
            ):
                attrs.setdefault(attr.lower(), double or single or bare)
            name = (attrs.get("name") or attrs.get("property") or "").strip().lower()
            content = html_mod.unescape(attrs.get("content", "")).strip()
            pairs.append((name, content))
        return pairs

    @staticmethod
    def _html_to_text_regex(html: str, extract_main: bool = True) -> str:
        """Regex-based HTML to text fallback (no bs4 dependency).

        Used when beautifulsoup4 is not installed.
        """
        import html as html_mod
        import re

        if extract_main:
            # The regex fallback reads no JSON-LD, so the longest standard or
            # social meta description is returned ahead of semantic content.
            meta_description = ToolExecutor._regex_meta_description(html)
            if meta_description:
                return meta_description

        # Unterminated script/style content runs to the end; other malformed
        # non-content tags should not erase the rest of the page.
        raw_content = re.compile(
            r"<(script|style)\b[^>]*>.*?(?:</\1\s*>|$)",
            re.DOTALL | re.IGNORECASE,
        )
        html = raw_content.sub("", html)

        if extract_main:
            # Remove complete pre/code blocks first, including any block tags
            # nested inside them.
            closed_code_blocks = re.compile(
                r"<(pre|code)\b[^>]*>.*?</\1\s*>",
                re.DOTALL | re.IGNORECASE,
            )
            html = closed_code_blocks.sub("", html)

            # For unclosed wrappers, stop at the next block boundary so
            # malformed inline markup cannot hide following page text.
            block_start = r"(?=<\s*(?:p|div|section|article|main|h[1-6]|li|ul|ol|table|blockquote)\b)"
            unclosed_code_blocks = re.compile(
                r"<(pre|code)\b[^>]*>.*?(?:" + block_start + r"|$)",
                re.DOTALL | re.IGNORECASE,
            )
            html = unclosed_code_blocks.sub("", html)

        # Remove self-closing non-content tags before matching paired tags. A
        # self-closing tag has no corresponding close tag, so pairing it with a
        # later element of the same name would consume the intervening page text.
        self_closing_non_content = re.compile(
            r"<(?:nav|footer|aside|header|noscript|svg|form|iframe)\b[^>]*?/\s*>",
            re.IGNORECASE,
        )
        html = self_closing_non_content.sub("", html)

        # Remove structural non-content elements only when their closing tag
        # is present, so a malformed navigation tag cannot consume the page.
        non_content = re.compile(
            r"<(nav|footer|aside|header|noscript|svg|form|iframe)\b[^>]*>.*?</\1\s*>",
            re.DOTALL | re.IGNORECASE,
        )
        html = non_content.sub("", html)

        # Remove HTML comments
        html = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)

        # Insert newlines for block-level tags before stripping
        block_tags = re.compile(
            r"</?(p|div|br|h[1-6]|li|tr|td|th|section|article|blockquote|pre)\b[^>]*>",
            re.IGNORECASE,
        )
        html = block_tags.sub("\n", html)

        # Strip all remaining tags
        html = re.sub(r"<[^>]+>", "", html)

        # Decode HTML entities
        html = html_mod.unescape(html)

        # Collapse whitespace
        lines = [line.strip() for line in html.split("\n")]
        lines = [line for line in lines if line]

        text = "\n".join(lines)
        return text

    async def _playwright_fetch(
        self,
        html: str,
        *,
        page_url: str,
        max_chars: int = 2_000_000,
        max_download_bytes: int = 500_000,
        max_decoded_bytes: int = 2_000_000,
        deadline: float | None = None,
    ) -> str:
        """Render sparse HTML with script resources under the remaining budgets.

        The main document is served from the already-bounded response. Script
        resources are fetched through the remaining byte limits; other browser
        requests are blocked.
        """
        try:
            import zlib
            from urllib.parse import urljoin, urlparse

            import aiohttp
            from playwright.async_api import async_playwright
        except ImportError:
            return ""

        try:
            downloaded_bytes = 0
            decoded_bytes = 0
            resource_lock = asyncio.Lock()
            document_served = False
            redirect_statuses = {301, 302, 303, 307, 308}
            request_headers = {
                "Accept-Encoding": "identity, gzip, deflate",
                "User-Agent": (
                    "Mozilla/5.0 (compatible; KollabAgent/1.0; "
                    "+https://github.com/kollaborai/kollab)"
                ),
            }

            def decode_resource(body: bytes, encoding: str, limit: int):
                if encoding in ("", "identity"):
                    return body if len(body) <= limit else None
                if encoding == "gzip":
                    window_bits = 16 + zlib.MAX_WBITS
                elif encoding == "deflate":
                    has_zlib_header = False
                    if len(body) >= 2:
                        cmf, flg = body[:2]
                        has_zlib_header = (
                            cmf & 0x0F == 8
                            and cmf >> 4 <= 7
                            and ((cmf << 8) | flg) % 31 == 0
                        )
                    window_bits = (
                        zlib.MAX_WBITS if has_zlib_header else -zlib.MAX_WBITS
                    )
                else:
                    return None

                output = bytearray()
                decoder = zlib.decompressobj(window_bits)
                pending = body
                try:
                    while pending:
                        decoded = decoder.decompress(
                            pending, limit - len(output) + 1
                        )
                        output.extend(decoded)
                        if len(output) > limit:
                            return None
                        if decoder.unconsumed_tail:
                            pending = decoder.unconsumed_tail
                            continue
                        if encoding == "gzip" and decoder.eof and decoder.unused_data:
                            pending = decoder.unused_data
                            decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
                            continue
                        pending = b""

                    if not decoder.eof:
                        return None
                    output.extend(decoder.flush())
                except zlib.error:
                    return None
                return bytes(output) if len(output) <= limit else None

            async def read_bounded_body(response):
                nonlocal downloaded_bytes
                remaining = max_download_bytes - downloaded_bytes
                if remaining < 0:
                    return None
                try:
                    declared_length = int(response.headers.get("Content-Length", ""))
                except (ValueError, TypeError):
                    declared_length = None
                if declared_length is not None and declared_length < 0:
                    declared_length = None
                if declared_length is not None and declared_length > remaining:
                    downloaded_bytes = max_download_bytes
                    return None

                parts = []
                body_size = 0
                while True:
                    chunk = await response.content.read(
                        min(64 * 1024, remaining - body_size + 1)
                    )
                    if not chunk:
                        break
                    body_size += len(chunk)
                    if body_size > remaining:
                        downloaded_bytes = max_download_bytes
                        return None
                    parts.append(chunk)
                downloaded_bytes += body_size
                return b"".join(parts)

            async def fetch_script(url: str, session):
                nonlocal decoded_bytes
                parsed_url = urlparse(url)
                if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
                    return None

                async with resource_lock:
                    current_url = url
                    for redirect_count in range(11):
                        timeout_context = (
                            asyncio.timeout_at(deadline)
                            if deadline is not None
                            else asyncio.timeout(20)
                        )
                        try:
                            async with timeout_context:
                                async with session.get(
                                    current_url,
                                    headers=request_headers,
                                    allow_redirects=False,
                                ) as response:
                                    if response.status in redirect_statuses:
                                        location = response.headers.get("Location")
                                        body = await read_bounded_body(response)
                                        if body is None or not location or redirect_count == 10:
                                            return None
                                        current_url = urljoin(current_url, location)
                                        redirected_url = urlparse(current_url)
                                        if (
                                            redirected_url.scheme not in ("http", "https")
                                            or not redirected_url.netloc
                                        ):
                                            return None
                                        continue
                                    if response.status >= 400:
                                        return None

                                    body = await read_bounded_body(response)
                                    if body is None:
                                        return None
                                    encoding = response.headers.get(
                                        "Content-Encoding", "identity"
                                    ).lower().strip()
                                    remaining_decoded = max_decoded_bytes - decoded_bytes
                                    decoded_body = decode_resource(
                                        body, encoding, remaining_decoded
                                    )
                                    if decoded_body is None:
                                        decoded_bytes = max_decoded_bytes
                                        return None
                                    decoded_bytes += len(decoded_body)
                                    response_headers = {
                                        name: value
                                        for name, value in response.headers.items()
                                        if name.lower()
                                        not in {
                                            "connection",
                                            "content-encoding",
                                            "content-length",
                                            "set-cookie",
                                            "transfer-encoding",
                                        }
                                    }
                                    return response.status, response_headers, decoded_body
                        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                            return None
                    return None

            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=None), auto_decompress=False
            ) as session:
                async with async_playwright() as p:
                    browser = await p.chromium.launch(headless=True)
                    try:
                        page = await browser.new_page()

                        async def handle_request(route):
                            nonlocal document_served
                            request = route.request
                            if request.resource_type == "document":
                                if not document_served:
                                    document_served = True
                                    await route.fulfill(
                                        status=200,
                                        headers={
                                            "content-type": "text/html; charset=utf-8"
                                        },
                                        body=html,
                                    )
                                else:
                                    await route.abort()
                                return
                            if request.resource_type != "script":
                                await route.abort()
                                return

                            resource = await fetch_script(request.url, session)
                            if resource is None:
                                await route.abort()
                                return
                            status, headers, body = resource
                            await route.fulfill(
                                status=status,
                                headers=headers,
                                body=body,
                            )

                        await page.route("**/*", handle_request)
                        await page.goto(
                            page_url,
                            wait_until="domcontentloaded",
                            timeout=20_000,
                        )
                        text = await page.locator("body").evaluate(
                            "(body, limit) => body.innerText.slice(0, limit)",
                            max_chars,
                        )
                    finally:
                        await browser.close()

            return str(text)[:max_chars]
        except Exception as e:
            logger.debug("Playwright fetch failed: %s", type(e).__name__)
            return ""

    @staticmethod
    def _parse_ddg_results(html: str, max_results: int) -> list:
        """Parse DuckDuckGo HTML search results into structured data.

        Extracts result links and snippets from the DDG HTML endpoint.
        Returns a list of dicts: {title, url, snippet}.
        """
        import re

        results = []

        # DDG HTML results have result blocks in <div class="result ...">
        # Each contains an <a class="result__a" href="...">title</a>
        # and an <a class="result__snippet">snippet</a>

        # Extract result blocks
        result_blocks = re.findall(
            r'<a[^>]+class="result__a"[^>]*href="([^"]*)"[^>]*>(.*?)</a>',
            html,
            re.DOTALL,
        )

        # Extract snippets
        snippets = re.findall(
            r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>',
            html,
            re.DOTALL,
        )

        # Also try the newer DDG layout with result__url
        if not result_blocks:
            result_blocks = re.findall(
                r'<a[^>]+rel="nofollow"[^>]*href="([^"]*)"[^>]*>(.*?)</a>',
                html,
                re.DOTALL,
            )

        for i, (raw_url, raw_title) in enumerate(result_blocks[:max_results]):
            # DDG wraps URLs in a redirect; extract actual URL
            # Format: //duckduckgo.com/l/?uddg=ENCODED_URL&...
            if "uddg=" in raw_url:
                from urllib.parse import parse_qs, urlparse

                parsed = urlparse(raw_url)
                qs = parse_qs(parsed.query)
                actual_url = qs.get("uddg", [raw_url])[0]
            elif raw_url.startswith("//"):
                actual_url = "https:" + raw_url
            else:
                actual_url = raw_url

            # Strip HTML from title
            title = re.sub(r"<[^>]+>", "", raw_title).strip()
            if not title:
                title = actual_url

            snippet = ""
            if i < len(snippets):
                snippet = re.sub(r"<[^>]+>", "", snippets[i]).strip()

            results.append({"title": title, "url": actual_url, "snippet": snippet})

        return results

    def _get_display_name(self, tool_data: Dict[str, Any]) -> str:
        """Get a human-readable display name for the tool.

        Args:
            tool_data: Tool data dictionary

        Returns:
            Display name for the tool
        """
        tool_type = tool_data.get("type", "tool")

        if tool_type == "terminal":
            command = tool_data.get("command", "")
            # Collapse multi-line commands (heredocs, chained commands) to first line
            if "\n" in command:
                first_line = command.split("\n")[0]
                return f"terminal: {first_line}..."
            return f"terminal: {command}"

        elif tool_type == "mcp_tool":
            canonical = tool_data.get("mcp_canonical_name")
            if isinstance(canonical, str) and canonical:
                return canonical
            name = str(tool_data.get("name", "mcp_tool"))
            name = "".join("�" if unicodedata.category(char) in {"Cc", "Cf", "Cs"} else char for char in name)
            # Clean up malformed tool names
            if "<" in name or ">" in name:
                import re

                match = re.search(r"<([^<]+)", name)
                if match:
                    name = match.group(1).strip()
                else:
                    words = re.findall(r"\b([a-z_]+)\b", name.lower())
                    name = words[-1] if words else "mcp_tool"
            return str(name)

        elif tool_type.startswith("file_"):
            # For file operations, show the operation type
            return str(tool_type)

        elif tool_type in ("web_fetch", "web-fetch"):
            url = tool_data.get("url", "")
            return f"web-fetch: {url[:60]}" if url else "web-fetch"

        elif tool_type in ("web_search", "web-search"):
            query = tool_data.get("query", "")
            return f"web-search: {query[:60]}" if query else "web-search"

        elif tool_type in ("mcp_reload", "mcp-reload"):
            return "mcp-reload"

        elif tool_type in ("tool_search", "tool-search"):
            query = tool_data.get("query", "")
            return f"tool-search: {query[:60]}" if query else "tool-search"

        elif tool_type in ("tool_load", "tool-load"):
            name = tool_data.get("name", "")
            return f"tool-load: {name[:60]}" if name else "tool-load"

        return str(tool_type)
