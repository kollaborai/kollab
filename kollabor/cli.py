"""CLI entry point for kollab command."""

import argparse
import asyncio
import difflib
import json
import logging
import math
import os
import re
import shlex
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

if TYPE_CHECKING:
    from .commands.registry import SlashCommandRegistry

# Fix encoding for Windows to support Unicode characters
if sys.platform == "win32":
    # Set UTF-8 mode for stdin/stdout/stderr
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdin, "reconfigure") and sys.stdin.isatty():
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")

    # Also set console output code page to UTF-8
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleOutputCP(65001)  # UTF-8
        kernel32.SetConsoleCP(65001)  # UTF-8 for input too
    except Exception:
        pass  # Ignore if this fails

# Import from the same directory
from kollabor_ai.profile_manager import EFFORT_LEVELS

from .application import (
    ApplicationCleanupIncompleteError,
    InvalidACPLoadoutError,
    TerminalLLMChat,
    UnknownLLMError,
)
from .hub_env import hub_disabled_by_env
from .logging import setup_bootstrap_logging
from .version import __version__, get_build_provenance

STOP_GRACE_SECONDS = 1.5
STOP_TERM_SECONDS = 1.0
STOP_KILL_SECONDS = 2.0  # final SIGKILL wait — a wedged event loop swallows SIGTERM


def parse_timeout(timeout_str: str) -> float:
    """Parse timeout string into seconds.

    Args:
        timeout_str: Timeout string like "30s", "2min", "1h"

    Returns:
        Timeout in seconds, including fractional seconds

    Raises:
        ValueError: If timeout format is invalid
    """
    timeout_str = timeout_str.strip().lower()

    # Match pattern like "30s", "2min", "1h"
    match = re.match(
        r"^(\d+(?:\.\d+)?)(s|sec|second|seconds|m|min|minute|minutes|h|hour|hours)$",
        timeout_str,
    )
    if not match:
        raise ValueError(
            f"Invalid timeout format: {timeout_str}. Use format like '30s', '2min', or '1h'"
        )

    value_text = match.group(1)
    value = float(value_text)
    unit = match.group(2)

    # Convert to seconds
    if unit in ("s", "sec", "second", "seconds"):
        seconds = value
    elif unit in ("m", "min", "minute", "minutes"):
        seconds = value * 60
    elif unit in ("h", "hour", "hours"):
        seconds = value * 3600
    else:
        raise ValueError(f"Unknown time unit: {unit}")

    if not math.isfinite(seconds):
        raise ValueError("Timeout value must be finite")

    if seconds == 0 and any(char in "123456789" for char in value_text):
        raise ValueError("Timeout value is too small to represent in seconds")
    return seconds


def parse_positive_int(value: str) -> int:
    """Parse a positive whole number for request-count limits."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def build_cli_help_text(command_registry: "SlashCommandRegistry") -> str:
    """Build help text showing CLI-invocable commands.

    Args:
        command_registry: Registry with all registered commands.

    Returns:
        Formatted help text for epilog.
    """
    # Get all non-hidden CLI commands
    cli_commands = []
    for cmd_def in command_registry.get_all_commands():
        if not cmd_def.cli_hidden:
            cli_commands.append(cmd_def)

    if not cli_commands:
        return ""

    # Build help text
    lines = ["\nslash commands (use as --command args...):"]

    # Limit to 50 commands to prevent OOM
    shown = cli_commands[:50]
    for cmd in shown:
        # Build flag list
        if cmd.aliases:
            flags = f"  --{cmd.name}, --{', --'.join(cmd.aliases[:2])}"
        else:
            flags = f"  --{cmd.name}"

        # Format help
        desc = (
            cmd.description[:60] + "..."
            if len(cmd.description) > 60
            else cmd.description
        )
        if len(flags) > 24:
            lines.append(flags)
            lines.append(f"{'':24}{desc}")
        else:
            lines.append(f"{flags:24}{desc}")

    if len(cli_commands) > 50:
        lines.append(f"\n  ... and {len(cli_commands) - 50} more commands")

    return "\n".join(lines)


def print_full_help(
    parser, command_registry: "SlashCommandRegistry", start_time: Optional[float] = None
) -> None:
    """Print full help including plugin commands.

    Args:
        parser: The argparse parser instance.
        command_registry: Registry with all registered commands.
        start_time: Optional start time for elapsed time display.
    """
    # Print standard argparse help
    parser.print_help()

    # Print plugin commands section
    cli_commands = []
    for cmd_def in command_registry.get_all_commands():
        if not cmd_def.cli_hidden:
            cli_commands.append(cmd_def)

    if cli_commands:
        print("\nPlugin Commands (invoke as kollab --<command>):")
        for cmd in sorted(cli_commands, key=lambda c: c.name):
            if cmd.aliases:
                aliases = f" ({', '.join(cmd.aliases[:2])})"
            else:
                aliases = ""
            name_part = f"--{cmd.name}{aliases}"
            desc = (
                cmd.description[:50] + "..."
                if len(cmd.description) > 50
                else cmd.description
            )
            print(f"  {name_part:36} {desc}")

    # Print render time
    if start_time is not None:
        import time

        elapsed = (time.perf_counter() - start_time) * 1000
        print(f"\n({elapsed:.0f}ms)")


def _unknown_command_error(cmd_name: str, available: list[str]) -> str:
    """Format an unknown CLI command error with a close-match hint."""
    known_cli_flags = {
        "hub",
        "org",
        "attach",
        "detached",
        "daemon",
        "agent",
        "profile",
        "project",
        "context",
        "update",
        "reset-config",
    }
    candidates = sorted(set(available) | known_cli_flags)
    available_flags = [f"--{c}" for c in candidates[:10]]
    message = f"Unknown command: --{cmd_name}\n"
    matches = difflib.get_close_matches(cmd_name, candidates, n=1, cutoff=0.6)
    if matches:
        message += f"Did you mean --{matches[0]}?\n"
    message += (
        f"Available commands: {', '.join(available_flags)}\n"
        f"Run 'kollab -h' to see all"
    )
    return message


def discover_plugin_args() -> tuple:
    """Discover plugins and collect their CLI arg registrations.

    Returns:
        Tuple of (plugin_classes, discovery) where:
        - plugin_classes: List of plugin class types that may register CLI args
        - discovery: PluginDiscovery object for reuse in app initialization
    """
    from pathlib import Path

    from kollabor_plugins import PluginRegistry

    # Determine plugins directory (same logic as application.py)
    package_dir = Path(__file__).parent.parent
    plugins_dir = package_dir / "plugins"
    plugin_registry = PluginRegistry(plugins_dir, no_plugins="--no-plugins" in sys.argv[1:])
    plugin_classes = plugin_registry.discover_classes_only()

    return plugin_classes, plugin_registry.discovery


def _resolve_font_dir() -> Path | None:
    """Return a usable local font directory for rendering tools."""
    try:
        from fonts import get_font_dir  # type: ignore[import-not-found]

        bundled_font_dir = Path(get_font_dir())
        if bundled_font_dir.exists() and bundled_font_dir.is_dir():
            return bundled_font_dir
    except ImportError:
        pass

    candidates = [
        Path(__file__).parent.parent / "fonts",
        Path.home() / "Library" / "Fonts",
        Path("/Library/Fonts"),
        Path("/System/Library/Fonts"),
        Path.home() / ".local" / "share" / "fonts",
        Path("/usr/local/share/fonts"),
        Path("/usr/share/fonts"),
    ]

    if sys.platform == "win32":
        windir = os.environ.get("WINDIR")
        if windir:
            candidates.append(Path(windir) / "Fonts")

    for font_dir in candidates:
        if font_dir.exists() and font_dir.is_dir():
            return font_dir

    return None


def parse_tool_allowlist(value: str) -> list[str]:
    """Parse and validate a per-run allowlist against registered tool names."""
    names = [name.strip() for name in value.split(",")]
    if not names or any(not name for name in names):
        raise argparse.ArgumentTypeError(
            "--tools requires comma-separated tool names"
        )

    unique_names = list(dict.fromkeys(names))
    from kollabor_agent.tool_registry import get_registry

    known_names = set(get_registry().names())
    unknown = [name for name in unique_names if name != "*" and name not in known_names]
    if unknown:
        raise argparse.ArgumentTypeError(
            f"Unknown tool name(s): {', '.join(unknown)}"
        )
    if "*" in unique_names:
        return ["*"]
    return unique_names


def positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def positive_cost(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive USD amount") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive USD amount")
    return parsed


def parse_arguments(
    plugin_classes: Optional[list] = None,
    argv: Optional[list[str]] = None,
    command_registry: Optional["SlashCommandRegistry"] = None,
):
    """Parse command-line arguments including plugin-registered args.

    Args:
        plugin_classes: Optional list of plugin classes for CLI arg registration.
        argv: Optional list of argument strings to parse (defaults to sys.argv).
        command_registry: Optional command registry for CLI slash command support.

    Returns:
        Parsed arguments namespace
    """
    # Check for -h/--help early - we'll handle it after plugins are initialized
    # so we can show plugin commands in help output
    args_to_check = argv if argv is not None else sys.argv[1:]

    # Pre-argparse intercept: `kollab --hub -h`, `--hub --help`, `--hub help`,
    # or a bare `--hub` with nothing after it should ALL print the hub help
    # and exit cleanly. Without this, argparse's nargs="+" on --hub errors
    # out ("expected at least one argument") because our early help-strip
    # removes -h before argparse sees it.
    if "--hub" in args_to_check:
        hub_idx = args_to_check.index("--hub")
        next_token = (
            args_to_check[hub_idx + 1] if hub_idx + 1 < len(args_to_check) else None
        )
        hub_help_tokens = {"-h", "--help", "help"}
        if next_token is None or next_token in hub_help_tokens:
            # Rewrite argv so argparse sees `--hub help` -- the hub handler
            # will recognize the "help" subcommand and print usage.
            if next_token is None:
                args_to_check = (
                    args_to_check[: hub_idx + 1]
                    + ["help"]
                    + args_to_check[hub_idx + 1 :]
                )
            elif next_token in ("-h", "--help"):
                args_to_check = (
                    args_to_check[: hub_idx + 1]
                    + ["help"]
                    + args_to_check[hub_idx + 2 :]
                )
            argv = args_to_check

    help_requested = "-h" in args_to_check or "--help" in args_to_check

    # Remove help flags so argparse doesn't handle them immediately
    if help_requested:
        args_to_check = [a for a in args_to_check if a not in ("-h", "--help")]
        argv = args_to_check

    # Build CLI help epilog if registry available
    cli_help = ""
    if command_registry:
        cli_help = build_cli_help_text(command_registry)

    parser = argparse.ArgumentParser(
        # Python 3.14 derives the default from how __main__ ran ("python /path/kollab")
        prog=os.path.basename(sys.argv[0]),
        description="Kollab - Terminal-based LLM chat interface",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,  # We handle -h ourselves to show plugin commands
        epilog=f"""
Examples:
  kollab                                    # Start interactive mode
  kollab "what is 1+1?"                     # Interactive mode with initial message
  kollab -p "what is 1+1?"                  # Pipe mode: process and exit
  kollab --timeout 30s -p "complex query"   # Pipe mode with custom timeout
  kollab --timeout 5min -p "long task"      # Pipe mode with custom timeout
  echo "hello" | kollab -p                  # Pipe mode from stdin
  cat file.txt | kollab -p --timeout 1h     # Process file with 1 hour timeout
  cat code.py | kollab "find issues" -p     # Combine stdin + query (stdin as context)
  git diff | kollab "write commit msg" -p   # Pipe git diff with instruction
  kollab --system-prompt my-prompt.md       # Use custom system prompt
  kollab --agent lint-editor               # Use specific agent
  kollab -a lint-editor                    # Short form for agent
  kollab --llm my-profile                  # Use a configured LLM profile
  # After signing in with kollab --login openai:
  kollab --llm openai-oauth --model gpt-6-luna --effort max
  kollab -a myagent -s coding -s review    # Agent with multiple skills
  kollab --agent myagent --skill coding    # Agent with skill (long form)
  kollab --agent coder --as lapis          # Run coder bundle under hub identity 'lapis'
  kollab --agent coder --as lapis --detached  # Same, detached (backgrounded agent)
  kollab -d                                # Short form for --detached
  kollab --attach lapis                     # Attach to agent 'lapis' and see its output
  kollab --attach lapis@devbox              # Attach to 'lapis' on devbox over ssh
  kollab --web-ui                           # Launch the engine + browser UI
  kollab --web-ui --restart                 # Stop the running web UI, start it again
  kollab --reset-config                    # Reset configs to defaults with updated profiles
  kollab --update                          # Update this source checkout from Git
  kollab --sub list                         # Execute /sub list and exit
  kollab --sub list --stay                  # Execute /sub list, then interactive mode

Telegram bridge setup (run inside interactive mode):
  /hub bridge setup                         # Guided setup: token, chat ID, test message
  /hub bridge enable                        # Start receiving Telegram messages
  /hub bridge disable                       # Stop the bridge
  /hub notify channel telegram              # Set notification channel to Telegram
  /hub notify enable                        # Enable idle/status notifications
  Environment variables (alternative to interactive setup):
    KOLLAB_HUB_BRIDGE_TOKEN=<bot-token>   # From @BotFather on Telegram
    KOLLAB_HUB_BRIDGE_CHAT_ID=<chat-id>   # From @userinfobot on Telegram
{cli_help}
        """,
    )

    parser.add_argument("--no-plugins", action="store_true", help="Start without plugin code")

    # Manual help argument (we handle it after plugins are initialized)
    parser.add_argument(
        "-h",
        "--help",
        action="store_true",
        dest="show_help",
        help="Show this help message and exit",
    )

    build_provenance = get_build_provenance()

    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=(
            f"Build: {build_provenance.display.replace('%', '%%')}\n"
            f"%(prog)s {__version__}"
        ),
        help="Show version number and build provenance and exit",
    )

    parser.add_argument(
        "query",
        nargs="?",
        help=(
            "Message to send (interactive mode) or instruction (pipe mode). "
            "In pipe mode, combines with stdin content."
        ),
    )

    parser.add_argument(
        "-p",
        "--pipe",
        action="store_true",
        help="Pipe mode: process input and exit (requires -p flag or stdin redirect)",
    )

    parser.add_argument(
        "--approval",
        choices=("confirm_all", "default", "auto_approve_edits", "trust_all"),
        metavar="MODE",
        help="Approval mode for this pipe run (default: configured mode)",
    )

    parser.add_argument(
        "--tools",
        type=parse_tool_allowlist,
        default=None,
        metavar="NAMES",
        help=(
            "Comma-separated tool names allowed for this pipe run; narrows the "
            "active agent's tool list (use * for all bundle tools)"
        ),
    )

    parser.add_argument(
        "--json", action="store_true",
        help="Output one machine-readable result for a pipe run",
    )

    parser.add_argument(
        "--timeout",
        type=str,
        default="2min",
        help="Timeout for pipe mode processing (e.g., 30s, 2min, 1h). Default: 2min",
    )

    parser.add_argument(
        "--max-tokens",
        type=positive_int,
        default=None,
        metavar="N",
        help="Stop a pipe run after ledger input and output tokens reach N",
    )

    parser.add_argument(
        "--max-cost",
        type=positive_cost,
        default=None,
        metavar="USD",
        help="Stop a pipe run after known ledger cost reaches USD",
    )

    parser.add_argument(
        "--max-turns",
        type=parse_positive_int,
        metavar="N",
        default=None,
        help="Stop pipe mode after N model requests (including tool follow-ups)",
    )

    parser.add_argument(
        "--system-prompt",
        type=str,
        default=None,
        metavar="FILE",
        help="Use a custom system prompt file (e.g., --system-prompt my-prompt.md)",
    )

    parser.add_argument(
        "-a",
        "--agent",
        type=str,
        default=None,
        metavar="AGENT",
        help="Use a specific agent bundle (e.g., --agent coder)",
    )

    parser.add_argument(
        "--llm",
        type=str,
        default=None,
        metavar="LLM",
        help="Use a configured Provider or Profile name (see /setup, /llm)",
    )

    parser.add_argument(
        "--model",
        type=str,
        default=None,
        metavar="MODEL",
        help=(
            "Model id to use, applied over whatever --llm selected "
            "(e.g. --model gpt-6-luna). Not validated against the "
            "catalog -- an unlisted id still launches."
        ),
    )

    parser.add_argument(
        "--effort",
        type=str,
        default=None,
        metavar="LEVEL",
        choices=EFFORT_LEVELS,
        help=(
            "Reasoning effort for this run: " + ", ".join(EFFORT_LEVELS) + ". "
            "Providers 400 on anything else, so it is rejected here."
        ),
    )

    parser.add_argument(
        "--as",
        dest="as_identity",
        type=str,
        default=None,
        metavar="NAME",
        help=(
            "Hub identity for this agent (e.g., --as lapis), a persona from "
            "any roster. Use roster/name (--as marketing-crew/maya) when two "
            "rosters share a name. Pairs with --agent to run a bundle under "
            "a persona: 'kollab --agent coder --as lapis'. Without --as, the "
            "hub picks the next free name from the folder's roster."
        ),
    )

    parser.add_argument(
        "--project",
        type=str,
        default=None,
        metavar="PATH",
        help=(
            "Override project root for hub siloing (defaults to git root "
            "or cwd). Path is encoded the same way as conversation storage."
        ),
    )

    parser.add_argument(
        "--attach",
        type=str,
        default=None,
        metavar="IDENTITY[@HOST]",
        help=(
            "Watch and type to an agent that is already running. "
            "IDENTITY@HOST reaches an agent on another computer you can already log in to"
        ),
    )

    parser.add_argument(
        "--acp-profile",
        type=str,
        default=None,
        metavar="NAME",
        help="Run one outbound ACP prompt using a configured profile name",
    )
    parser.add_argument(
        "--acp-command",
        nargs="+",
        default=None,
        metavar="CMD",
        help="Local ACP adapter command (overrides profile command)",
    )
    parser.add_argument(
        "--acp-prompt",
        type=str,
        default=None,
        metavar="TEXT",
        help="Run one outbound ACP prompt and print the assembled answer",
    )

    parser.add_argument(
        "--context",
        type=str,
        default=None,
        metavar="NAME",
        help=(
            "Conversation context to attach to (created if it doesn't exist). "
            "Only meaningful with --attach."
        ),
    )

    parser.add_argument(
        "--hub",
        nargs="*",
        default=None,
        metavar="CMD",
        help=(
            "Hub CLI: status, agents, stop <name|all>, capture <name> [lines] [--cursor N] [--follow] [--raw], "
            "msg <name> <text>, broadcast <text>, where <name>, user [name], on/off, "
            "org <name> [mission] [--dir FOLDER] [--only a,b | --without a,b] "
            "[--member-profile NAME=PROFILE]. "
            "Pass '--hub help' for the full list. "
            "Telegram bridge and notifications are configured interactively "
            "via /hub bridge setup and /hub notify."
        ),
    )

    parser.add_argument(
        "--dir",
        dest="hub_org_dir",
        metavar="FOLDER",
        default=None,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--without",
        dest="hub_org_without",
        action="append",
        default=None,
        metavar="PERSONA,...",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--only",
        dest="hub_org_only",
        action="append",
        default=None,
        metavar="PERSONA,...",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--member-profile",
        dest="hub_org_member_profile",
        action="append",
        default=None,
        metavar="NAME=PROFILE",
        help=argparse.SUPPRESS,
    )

    parser.add_argument(
        "--everywhere",
        dest="hub_stop_everywhere",
        action="store_true",
        default=False,
        help=argparse.SUPPRESS,
    )

    parser.add_argument(
        "--raw",
        dest="hub_capture_raw",
        action="store_true",
        default=False,
        help=argparse.SUPPRESS,
    )

    # --hub uses nargs='*', so capture-only flags that the hub subcommand
    # consumes must be registered top-level (like --raw above) or argparse
    # stops consuming at the first '-...' token and drops them as unknown.
    parser.add_argument(
        "--cursor",
        dest="hub_capture_cursor",
        default=None,
        metavar="N",
        help=argparse.SUPPRESS,
    )

    parser.add_argument(
        "--follow",
        dest="hub_capture_follow",
        action="store_true",
        default=False,
        help=argparse.SUPPRESS,
    )

    parser.add_argument(
        "--org",
        type=str,
        default=None,
        metavar="ORG",
        help="Launch a team (e.g., --org engineering, --org marketing)",
    )

    parser.add_argument(
        "--web-ui",
        action="store_true",
        default=False,
        help="Open Kollab in your browser (automatically selects a free local port)",
    )
    parser.add_argument(
        "--web-ui-hosts",
        dest="web_ui_hosts",
        default=None,
        metavar="IP[,IP...]",
        help="With --web-ui: extra interface addresses to serve on, comma "
        "separated (LAN/VPN opt-in; localhost is always bound, and each "
        "extra address prints an exposure warning). Pass an empty value to "
        "force localhost-only even when KOLLAB_WEBUI_HOSTS is set",
    )
    parser.add_argument(
        "--mcp-hub",
        action="store_true",
        default=False,
        help=argparse.SUPPRESS,
    )

    parser.add_argument(
        "--restart",
        action="store_true",
        default=False,
        help="With --web-ui: stop the web UI running on its port, then start it again",
    )

    parser.add_argument(
        "--save",
        action="store_true",
        default=False,
        help="Save auto-created profile to global config (use with --llm for env-var profiles)",
    )

    parser.add_argument(
        "--local",
        action="store_true",
        default=False,
        help="With --save, save profile to local project config instead of global",
    )

    parser.add_argument(
        "--default",
        dest="make_default_profile",
        action="store_true",
        default=False,
        help=(
            "Set --llm as default for next startups "
            "(use --local to set project default instead of global)"
        ),
    )

    parser.add_argument(
        "--simple",
        action="store_true",
        default=False,
        help="Use simple text output (no fancy boxes or colors)",
    )

    parser.add_argument(
        "--no-mcp",
        action="store_true",
        default=False,
        help=(
            "Disable MCP discovery and external MCP tool calls for this "
            "process (does not modify saved config)"
        ),
    )

    parser.add_argument(
        "-d",
        "--detached",
        action="store_true",
        default=False,
        help="Run as a detached agent (interactive mode via piped stdin, implies --simple)",
    )

    parser.add_argument(
        "--daemon",
        action="store_true",
        default=False,
        help=(
            "Run kollab in the background and watch it from this window "
            "(Ctrl+Z to step away; the agent keeps running)"
        ),
    )

    parser.add_argument(
        "--no-daemon",
        action="store_true",
        default=False,
        help=argparse.SUPPRESS,  # Hidden, kept for compat
    )

    parser.add_argument(
        "-s",
        "--skill",
        type=str,
        action="append",
        default=None,
        metavar="SKILL",
        help="Load a skill for the active agent (can be used multiple times: -s skill1 -s skill2)",
    )

    parser.add_argument(
        "--mascot",
        nargs="+",
        default=None,
        metavar="ARG",
        help=(
            "Mascot packages: 'new <starter> <folder>' copies a starter (hamburger-hat, puddle or clay-walker) "
            "to a new folder named for the mascot's ID; 'install <folder>' checks a package folder and adds it "
            "to your mascot library, as Apps does"
        ),
    )

    parser.add_argument(
        "--font-dir",
        action="store_true",
        help="Print path to bundled Nerd Fonts directory and exit (for use with agg)",
    )

    parser.add_argument(
        "--reset-config",
        action="store_true",
        help="Reset global and local config.json to defaults with updated profiles",
    )

    parser.add_argument(
        "--cleanup-projects",
        dest="cleanup_projects",
        action="store_true",
        help=(
            "Sweep orphaned session directories under ~/.kollab/projects "
            "(issue #647). Dry-run report by default; pair with --execute "
            "to quarantine orphans, remove empty shells and purge expired "
            "quarantine trash."
        ),
    )

    parser.add_argument(
        "--execute",
        dest="cleanup_execute",
        action="store_true",
        help="Apply the --cleanup-projects plan (without it: dry run only)",
    )

    parser.add_argument(
        "--retention-days",
        dest="retention_days",
        type=int,
        default=None,
        metavar="N",
        help=(
            "Override the quarantine retention window (default 14) for "
            "--cleanup-projects --execute"
        ),
    )

    parser.add_argument(
        "--update",
        "--upgrade",
        dest="update",
        action="store_true",
        help="Update Kollab (source checkout, pip, pipx, uv tool or Homebrew install)",
    )

    parser.add_argument(
        "--login",
        type=str,
        choices=["openai"],
        default=None,
        metavar="PROVIDER",
        help="Login via OAuth (e.g., --login openai)",
    )

    # CLI slash command support
    parser.add_argument(
        "--stay",
        action="store_true",
        help="Stay in interactive mode after CLI command executes",
    )

    # Register plugin CLI arguments
    if plugin_classes:
        registered_args = set()  # Track registered argument names to detect conflicts
        for plugin_class in plugin_classes:
            if hasattr(plugin_class, "register_cli_args"):
                try:
                    # Track arguments before registration
                    before_count = len(parser._actions)
                    plugin_class.register_cli_args(parser)
                    # Check for conflicts by detecting new argument names
                    for action in parser._actions[before_count:]:
                        for arg_str in action.option_strings:
                            if arg_str in registered_args:
                                logging.warning(
                                    f"Plugin {plugin_class.__name__} argument conflict: "
                                    f"{arg_str} already registered by another plugin"
                                )
                            registered_args.add(arg_str)
                except Exception as e:
                    logging.warning(
                        f"Plugin {plugin_class.__name__} arg registration failed: {e}"
                    )

    # Parse known args, capture unknown as potential CLI commands
    args, unknown = parser.parse_known_args(argv)

    if args.attach == "":
        parser.error("--attach requires a non-empty identity")

    if args.retention_days is not None and args.retention_days < 0:
        parser.error("--retention-days must be non-negative")
    if args.retention_days is not None and args.retention_days > sys.float_info.max:
        parser.error("--retention-days is too large to represent")

    if args.hub_stop_everywhere:
        # --hub is nargs='*', so the flag arrives here, not in args.hub (#1408).
        if not args.hub or args.hub[0].lower() not in ("stop", "kill") or args.hub[1:2] != ["all"]:
            parser.error("--everywhere is only valid with --hub stop all")
        args.hub.append("--everywhere")

    if args.hub_capture_raw:
        if not args.hub or args.hub[0].lower() != "capture":
            parser.error("--raw is only valid with --hub capture")
        if args.hub_capture_cursor is not None or args.hub_capture_follow:
            # --raw keeps the byte-for-byte request/response path; it has no
            # cursor semantics, so silently dropping the flags would lie.
            parser.error(
                "--raw cannot be combined with --cursor/--follow"
            )
        args.hub.append("--raw")

    if args.hub_capture_cursor is not None or args.hub_capture_follow:
        if not args.hub or args.hub[0].lower() != "capture":
            parser.error("--cursor and --follow are only valid with --hub capture")
        if args.hub_capture_cursor is not None:
            args.hub.extend(["--cursor", str(args.hub_capture_cursor)])
        if args.hub_capture_follow:
            args.hub.append("--follow")

    hub_org_options_used = (
        args.hub_org_dir is not None
        or args.hub_org_without is not None
        or args.hub_org_only is not None
        or args.hub_org_member_profile is not None
    )
    if hub_org_options_used and (not args.hub or args.hub[0].lower() != "org"):
        parser.error("--dir, --only, --without, and --member-profile are only valid with --hub org")
    if args.hub_org_without is not None and args.hub_org_only is not None:
        parser.error("--only and --without are mutually exclusive")
    if args.hub_org_dir is not None and not args.hub_org_dir.strip():
        parser.error("--dir requires a non-empty folder path")

    # --profile was replaced by --llm. Unknown "--x" flags are otherwise
    # treated as CLI commands, so the old flag would resolve to a nonexistent
    # "/profile" command and fail obscurely well into startup. Name the
    # replacement instead. Not an alias -- the flag does not work.
    if any(
        arg == "--profile" or arg.startswith("--profile=") for arg in (unknown or [])
    ):
        parser.error(
            "--profile was replaced by --llm. Use: --llm <profile> "
            "[--model <id>] [--effort <level>]"
        )

    # Validate profile persistence flags
    if getattr(args, "make_default_profile", False) and not getattr(args, "llm", None):
        parser.error("--default requires --llm")

    # --project override: propagate to env BEFORE any hub code boots
    # (project_scope.resolve_project_root reads KOLLAB_PROJECT_ROOT).
    if getattr(args, "project", None):
        import os as _os

        _os.environ["KOLLAB_PROJECT_ROOT"] = str(args.project)

    # Store help request flag and parser for deferred help generation
    args._help_pending = help_requested or getattr(args, "show_help", False)
    args._parser = parser

    # Initialize CLI command storage
    args.cli_command = None
    args._unknown_args = []

    # Process unknown args as potential CLI commands
    if unknown:
        if unknown[0].startswith("--") and len(unknown[0]) > 2:
            cmd_name = unknown[0][2:]  # Strip '--'

            # Validate command name (prevent injection)
            if not cmd_name.replace("-", "").replace("_", "").isalnum():
                parser.error(f"Invalid command name: {cmd_name}")

            # IMPORTANT: Handle positional args that got split between query and unknown
            # due to argparse's greedy positional matching.
            #
            # Case 1: `kollab --permission trust`
            #   -> unknown=['--permission'], query='trust'
            #   -> CLI arg is 'trust', no message
            #
            # Case 2: `kollab "hello" --permission trust`
            #   -> unknown=['--permission', 'trust'], query='hello'
            #   -> CLI arg is 'trust', message is 'hello'
            #
            # Case 3: `kollab --permission trust --stay "hello"`
            #   -> unknown=['--permission', 'hello'], query='trust'
            #   -> CLI arg is 'trust', message is 'hello'
            #   -> Need to detect this by checking argv order!

            cmd_flag = unknown[0]
            non_flag_unknown = [a for a in unknown[1:] if not a.startswith("-")]

            if args.query and len(unknown) == 1:
                # Case 1: Just CLI flag, query is the CLI arg
                unknown.append(args.query)
                args.query = None
            elif args.query and non_flag_unknown:
                # Cases 2 or 3: Both query and extra positionals exist
                # Check original argv order to determine which is which
                argv_to_check = argv if argv is not None else sys.argv[1:]
                try:
                    cmd_pos = argv_to_check.index(cmd_flag)
                    query_pos = argv_to_check.index(args.query)

                    if query_pos > cmd_pos:
                        # Case 3: Query appears AFTER CLI flag in argv
                        # Collect contiguous positional args after cmd_flag from argv
                        # (these are all command args, not user messages)
                        cli_args = []
                        for i in range(cmd_pos + 1, len(argv_to_check)):
                            if argv_to_check[i].startswith("-"):
                                break
                            cli_args.append(argv_to_check[i])

                        unknown = [cmd_flag] + cli_args

                        # Any non-flag unknowns NOT in the contiguous block
                        # are user messages (e.g. after --stay)
                        cli_arg_set = set(cli_args)
                        leftover = [a for a in non_flag_unknown if a not in cli_arg_set]
                        args.query = leftover[0] if leftover else None
                    # else: Case 2 - query is BEFORE CLI flag, it's the user's message
                    # No changes needed, unknown already has the CLI arg
                except ValueError:
                    # Couldn't find positions, leave as-is
                    pass

            if command_registry:
                # Full processing with registry
                cmd_def = command_registry.get_command(cmd_name)

                if cmd_def:
                    if cmd_def.cli_hidden:
                        parser.error(
                            f"Command /{cmd_name} is not available from command line.\n"
                            f"Start kollabor in interactive mode and use /{cmd_name} instead."
                        )

                    # Sanitize arguments
                    sanitized_args = [shlex.quote(arg) for arg in unknown[1:]]

                    args.cli_command = {
                        "name": cmd_def.name,  # Use canonical name
                        "args": sanitized_args,
                        "raw": f"/{cmd_def.name} {' '.join(sanitized_args)}".strip(),
                        "requires_interactive": cmd_def.requires_interactive,
                        "command_def": cmd_def,
                    }
                else:
                    # Unknown command - show available commands
                    available = [
                        c.name
                        for c in command_registry.get_all_commands()
                        if not c.cli_hidden
                    ]
                    parser.error(_unknown_command_error(cmd_name, available))
            else:
                # No registry yet - store for later processing in application.py
                args._unknown_args = unknown
        else:
            # Unknown args that don't look like CLI commands
            parser.error(f"Unrecognized arguments: {' '.join(unknown)}")

    return args


def process_cli_command(
    args: argparse.Namespace, command_registry: "SlashCommandRegistry"
) -> Optional[dict]:
    """Process CLI command with command registry.

    Called from application.py once command registry is available.

    Args:
        args: Parsed arguments with potential _unknown_args.
        command_registry: Initialized command registry.

    Returns:
        CLI command dict if valid command found, None otherwise.

    Raises:
        ValueError: If command is invalid or not CLI-invocable.
    """
    # Check for stored unknown args
    unknown = getattr(args, "_unknown_args", [])
    if not unknown:
        return args.cli_command  # type: ignore[no-any-return, return-value]

    if not unknown[0].startswith("--") or len(unknown[0]) <= 2:
        raise ValueError(f"Unrecognized arguments: {' '.join(unknown)}")

    cmd_name = unknown[0][2:]  # Strip '--'

    # Validate command name
    if not cmd_name.replace("-", "").replace("_", "").isalnum():
        raise ValueError(f"Invalid command name: {cmd_name}")

    # NOTE: Positional arg fixing already happened in parse_arguments()
    # when _unknown_args was stored. Don't re-apply the fix here.

    # Look up in registry
    cmd_def = command_registry.get_command(cmd_name)

    if not cmd_def:
        available = [
            c.name for c in command_registry.get_all_commands() if not c.cli_hidden
        ]
        raise ValueError(_unknown_command_error(cmd_name, available))

    if cmd_def.cli_hidden:
        raise ValueError(
            f"Command /{cmd_name} is not available from command line.\n"
            f"Start kollabor in interactive mode and use /{cmd_name} instead."
        )

    # Sanitize arguments
    sanitized_args = [shlex.quote(arg) for arg in unknown[1:]]

    return {
        "name": cmd_def.name,  # Use canonical name
        "args": sanitized_args,
        "raw": f"/{cmd_def.name} {' '.join(sanitized_args)}".strip(),
        "requires_interactive": cmd_def.requires_interactive,
        "command_def": cmd_def,
    }


def _mascot_cli(argv: list[str]) -> int:
    """kollab --mascot new <starter> <folder> | install <folder>. Returns the exit code."""
    from pathlib import Path

    from kollabor.apps.service import MASCOT_STARTERS, install_mascot_package, new_mascot_folder, read_mascot_package
    from kollabor_config.config_utils import get_config_directory

    try:
        if argv[0] == "new" and len(argv) == 3:
            folder = Path(argv[2]).expanduser().resolve()
            new_id = new_mascot_folder(argv[1], folder)
            print(f"Copied the {argv[1]} starter to {folder} as {new_id}.")
            return 0
        if argv[0] == "install" and len(argv) == 2:
            package = read_mascot_package(Path(argv[1]).expanduser().resolve())
            install_mascot_package(package, get_config_directory() / "mascots")
            ids = ", ".join(manifest["id"] for _, _, manifest in package)
            print(f"Installed {ids}. Pick it in Agent Settings, under Appearance.")
            return 0
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(
        f"Usage: kollab --mascot new <{'|'.join(MASCOT_STARTERS)}> <folder>\n"
        "       kollab --mascot install <folder>",
        file=sys.stderr,
    )
    return 2


def handle_early_plugin_args(args, plugin_classes: list) -> bool:
    """Let plugins handle args that should exit early.

    Args:
        args: Parsed command-line arguments.
        plugin_classes: List of plugin classes.

    Returns:
        True if a plugin requested early exit, False otherwise.
    """
    should_exit = False

    for plugin_class in plugin_classes:
        if hasattr(plugin_class, "handle_early_args"):
            try:
                result = plugin_class.handle_early_args(args)
                # Handle both old-style (bool) and new-style (tuple) returns
                if isinstance(result, tuple):
                    plugin_should_exit, output_message = result
                    if plugin_should_exit and output_message:
                        print(output_message)
                    should_exit = should_exit or plugin_should_exit
                elif result:  # Old-style bool return
                    should_exit = True
            except Exception as e:
                logging.error(
                    f"Plugin {plugin_class.__name__} early arg handler failed: {e}"
                )

    return should_exit


async def _run_acp_cli(args: Any) -> None:
    from kollabor.llm.acp_bridge import ACPProfile, ACPRunner

    command = tuple(args.acp_command or ())
    profile_name = args.acp_profile or "cli"
    profile_data = None
    if not command and args.acp_profile:
        profile_path = Path(args.acp_profile).expanduser()
        if profile_path.is_file():
            import json

            profile_data = json.loads(profile_path.read_text())
            profile_name = str(profile_data.get("name") or profile_path.stem)
            command = tuple(profile_data.get("command") or ())
        else:
            from kollabor_ai.profile_manager import ProfileManager
            configured = ProfileManager().get_profile(profile_name)
            if configured is not None and configured.provider == "acp":
                profile_data = configured.to_dict()
                command = tuple(configured.command)
            elif profile_name in ACPProfile.BUILTIN_PROFILES:
                profile_data = dict(ACPProfile.BUILTIN_PROFILES[profile_name])
                command = tuple(profile_data["command"])
    if not command:
        raise SystemExit("--acp-command or a JSON --acp-profile is required")
    prompt = args.acp_prompt or args.query
    if not prompt:
        raise SystemExit("--acp-prompt or a positional query is required")
    profile = (
        ACPProfile.from_dict(profile_name, profile_data)
        if profile_data is not None
        else ACPProfile(
            name=profile_name,
            command=command,
            cwd=os.getcwd(),
            workspace=os.getcwd(),
        )
    )
    runner = ACPRunner(profile)
    try:
        await runner.start()
        result = await runner.prompt(prompt)
        print(result.text, end="" if result.text.endswith("\n") else "\n")
    finally:
        await runner.close()


def _hub_args_with_org_options(args: argparse.Namespace) -> list[str]:
    """Append top-level org selectors to the hub subcommand arguments."""
    hub_args = list(args.hub or [])
    if args.hub_org_dir is not None:
        hub_args.extend(["--dir", args.hub_org_dir])
    for flag, values in (
        ("--without", args.hub_org_without),
        ("--only", args.hub_org_only),
        ("--member-profile", args.hub_org_member_profile),
    ):
        for value in values or []:
            hub_args.extend([flag, value])
    return hub_args


async def async_main() -> None:
    """Main async entry point for the application with proper error handling."""
    import time

    _start_time = time.perf_counter()

    # Check for help flag - use null logging to avoid file creation
    help_mode = "-h" in sys.argv or "--help" in sys.argv

    if help_mode:
        # Use null logging for help mode - no files created
        logging.basicConfig(level=logging.WARNING, handlers=[logging.NullHandler()])
    else:
        # Setup bootstrap logging before application starts
        setup_bootstrap_logging()

    logger = logging.getLogger(__name__)

    # Early plugin discovery for CLI args
    plugin_classes, discovery = discover_plugin_args()

    # Parse all args (core + plugin)
    args = parse_arguments(plugin_classes)
    args._start_time = _start_time  # For timing display in help

    if args.mcp_hub:
        from kollabor.mcp_hub import main as mcp_hub_main

        mcp_hub_main()
        return

    if args.acp_prompt is not None or args.acp_command is not None:
        await _run_acp_cli(args)
        return

    # Handle early-exit args from plugins (like --capture)
    if handle_early_plugin_args(args, plugin_classes):
        return  # Plugin handled it and requested exit

    # Handle --reset-config: reset configs and exit
    if args.reset_config:
        from kollabor_config.config_utils import (
            get_global_config_path,
            get_local_config_path,
            initialize_config,
        )

        global_config = get_global_config_path()
        local_config = get_local_config_path()

        print("Resetting configuration files...")
        initialize_config(force=True)
        print("Configuration reset complete!")
        print(f"  - Global config: {global_config}")
        print(f"  - Local config:  {local_config}")
        return

    if args.cleanup_projects:
        from kollabor_config.projects_sweep import run_projects_sweep

        kwargs: dict = {"mode": "execute" if args.cleanup_execute else "dry-run"}
        if args.retention_days is not None:
            kwargs["retention_days"] = float(args.retention_days)
        plan, report = run_projects_sweep(own_project=Path.cwd(), **kwargs)
        if report:
            for line in report:
                print(line)
        else:
            print("No orphaned project directories found.")
        if kwargs["mode"] == "dry-run":
            print(
                "Dry run: nothing was changed. Re-run with --execute to "
                "quarantine these directories (recoverable for the retention "
                "window)."
            )
        else:
            print(
                f"Done: {len(plan.quarantines)} quarantined, "
                f"{len(plan.empty_shells)} empty shells removed, "
                f"{len(plan.purges)} expired trash entries purged."
            )
        return

    if args.update:
        from .updates import run_auto_update

        result = run_auto_update()
        print(result.message)
        if not result.success:
            sys.exit(1)
        return

    if getattr(args, "mascot", None) is not None:  # test doubles build args without it
        sys.exit(_mascot_cli(args.mascot))

    # Handle --font-dir: print font directory and exit
    if args.font_dir:
        font_dir = _resolve_font_dir()
        if font_dir is None:
            print("Error: no usable font directory found", file=sys.stderr)
            sys.exit(1)
        print(font_dir)
        return

    # Handle --login: run OAuth flow and exit (or continue to interactive)
    if args.login:
        if not sys.stdin.isatty():
            print("Error: --login requires an interactive terminal", file=sys.stderr)
            sys.exit(1)

        await _handle_cli_login(args.login)
        return

    # Handle --web-ui: spawn engine + browser UI and block until Ctrl+C.
    if args.web_ui:
        await _handle_cli_web_ui(restart=args.restart, hosts=args.web_ui_hosts)
        return
    if args.restart:
        print("Error: --restart works with --web-ui", file=sys.stderr)
        sys.exit(2)

    # Handle --hub.
    # Bare `--hub` (or help) must launch full interactive TUI with hub plugin.
    # The pipe_mode path has proven extremely fragile. Force the interactive
    # path immediately and let the hub plugin print the roster banner.
    if args.hub is not None:
        sub = args.hub[0].lower() if args.hub else ""
        if sub in ("help", "-h", "--help"):
            _print_hub_help()
            return
        if sub == "":
            print("hub: launching interactive session with mesh enabled...")
            args.hub = None
            args.pipe = False
            # force hub plugin on for this session
            if hasattr(args, "_cli_args") and args._cli_args is not None:
                args._cli_args.hub = True
            # continue to full TUI below
        else:
            await _handle_cli_hub(_hub_args_with_org_options(args))
            return

    # Handle --attach: boot full TUI app in proxy mode
    # (connects to remote agent's socket instead of local LLM)
    if args.attach:
        from kollabor.attach_remote import RemoteAttachError, open_attach_target

        # Set by a plain `kollab` for its own window only; the next line takes it out.
        default_launch = bool(os.environ.get("KOLLAB_ATTACH_SOCKET"))
        try:
            attach_identity, attach_socket = open_attach_target(args.attach)
        except RemoteAttachError as e:
            print(f"attach failed: {e}", file=sys.stderr)
            sys.exit(1)

    # Check if we have a CLI command or --help pending
    # These should bypass pipe mode detection.
    # --hub is explicitly treated as non-pipe (forces interactive TUI).
    has_cli_command = (
        getattr(args, "cli_command", None) is not None
        or getattr(args, "_unknown_args", [])
        or getattr(args, "_help_pending", False)
        or getattr(args, "hub", None) is not None
    )

    # --hub always forces interactive mode (zero-config multi-terminal workflow)
    # even if the parser turned it into hub=["help"]. This prevents the
    # "No input received from pipe" error on bare `kollab --hub`.
    if getattr(args, "hub", None) is not None:
        has_cli_command = True
        args.pipe = False

    # --detached renders the full TUI so attach clients get rich output.
    # Standalone launches redirect stdout/stderr; an owning supervisor may
    # keep captured output connected to its directly tracked child.

    # Determine if we're in pipe mode and what the input is.
    # Pipe mode ONLY when:
    # 1. Explicit -p/--pipe flag is set, OR
    # 2. stdin is not a tty (redirected/piped input) AND no CLI command.
    # Attach/detached sessions are excluded here because they still need the
    # full interactive app lifecycle even when stdin is not a normal TTY.
    # EXCEPTION: --detached forces interactive mode even with piped stdin
    is_detached = getattr(args, "detached", False)
    is_attach = getattr(args, "attach", None) is not None
    pipe_mode_active = args.pipe or (
        not sys.stdin.isatty()
        and not has_cli_command
        and not is_detached
        and not is_attach
    )

    if getattr(args, "tools", None) is not None and not pipe_mode_active:
        args._parser.error("--tools requires pipe mode")

    if getattr(args, "max_turns", None) is not None and not pipe_mode_active:
        args._parser.error("--max-turns requires pipe mode")

    if getattr(args, "json", False) and not pipe_mode_active:
        print("Error: --json requires pipe mode", file=sys.stderr)
        sys.exit(1)

    if (
        getattr(args, "max_tokens", None) is not None
        or getattr(args, "max_cost", None) is not None
    ) and not pipe_mode_active:
        print("Error: --max-tokens and --max-cost require pipe mode", file=sys.stderr)
        sys.exit(1)

    piped_input = None
    initial_message = None

    if pipe_mode_active:
        # Pipe mode: read from query arg and/or stdin, process and exit
        stdin_content = None
        query_text = None

        # Check for piped input from stdin
        if not sys.stdin.isatty():
            stdin_content = sys.stdin.read().strip()

        # Check for query argument
        if args.query:
            query_text = args.query.strip()

        # Combine both if present (stdin as context, query as instruction)
        if stdin_content and query_text:
            piped_input = f"{stdin_content}\n\n{query_text}"
        elif stdin_content:
            piped_input = stdin_content
        elif query_text:
            piped_input = query_text
        else:
            print("Error: No input received from pipe", file=sys.stderr)
            sys.exit(1)
    else:
        # Interactive mode: query arg becomes initial message
        if args.query:
            initial_message = args.query.strip()

    app = None
    first_cleanup_failure: ApplicationCleanupIncompleteError | None = None
    try:
        logger.info("Creating application instance...")

        # Create plugin registry once to avoid double discovery
        # Reuse the discovery object from CLI arg parsing
        from kollabor_plugins import PluginRegistry

        if getattr(args, "no_plugins", False):
            plugin_registry = PluginRegistry(discovery.plugins_dir, no_plugins=True)
        else:
            plugin_registry = PluginRegistry(discovery.plugins_dir)
        plugin_registry.discovery = discovery  # Reuse discovery from CLI args

        # Resolve attach identity (set earlier if --attach was used)
        _attach_to = locals().get("attach_identity", None)
        _attach_socket = locals().get("attach_socket", None)

        app = TerminalLLMChat(
            args=args,
            system_prompt_file=args.system_prompt,
            agent_name=args.agent,
            profile_name=args.llm,
            model_override=args.model,
            effort_override=args.effort,
            save_profile=args.save,
            save_local=args.local,
            make_default_profile=args.make_default_profile,
            skill_names=args.skill,
            plugin_registry=plugin_registry,
            attach_to=_attach_to,
            attach_socket=_attach_socket,
            default_launch=locals().get("default_launch", False),
            context_name=getattr(args, "context", None),
        )
        logger.info("Starting application...")

        if pipe_mode_active and piped_input:
            # Parse timeout for pipe mode
            try:
                timeout_seconds = parse_timeout(args.timeout)
            except ValueError as e:
                print(f"Error: {e}", file=sys.stderr)
                sys.exit(1)

            # Pipe mode: send input and exit after response
            if getattr(args, "json", False):
                from kollabor.pipe_json import run_json_pipe

                max_turns = getattr(args, "max_turns", None)
                if max_turns is None:
                    exit_code = await run_json_pipe(
                        app, piped_input, timeout_seconds
                    )
                else:
                    exit_code = await run_json_pipe(
                        app,
                        piped_input,
                        timeout_seconds,
                        max_turns=max_turns,
                    )
                if exit_code:
                    sys.exit(exit_code)
            else:
                max_turns = getattr(args, "max_turns", None)
                if max_turns is None:
                    await app.start_pipe_mode(
                        piped_input, timeout=timeout_seconds
                    )
                else:
                    await app.start_pipe_mode(
                        piped_input,
                        timeout=timeout_seconds,
                        max_turns=max_turns,
                    )
        else:
            # Interactive mode (with optional initial message)
            ready_event = getattr(app, "_startup_ready", None)
            from kollabor.daemon import DETACHED_READY_FD_ENV

            if os.environ.get(DETACHED_READY_FD_ENV) and ready_event is not None:
                app_start = asyncio.create_task(
                    app.start(initial_message=initial_message)
                )
                ready_wait = asyncio.create_task(ready_event.wait())
                done, _ = await asyncio.wait(
                    (app_start, ready_wait), return_when=asyncio.FIRST_COMPLETED
                )
                if ready_wait in done:
                    from kollabor.daemon import report_detached_startup

                    startup_complete = getattr(app, "_startup_complete", False)
                    report_detached_startup(
                        ready=startup_complete,
                        reason=(
                            ""
                            if startup_complete
                            else getattr(app, "_startup_error", "")
                            or "Application startup failed"
                        ),
                    )
                if not ready_wait.done():
                    ready_wait.cancel()
                await app_start
            else:
                await app.start(initial_message=initial_message)
    except KeyboardInterrupt:
        # print("\n\nApplication interrupted by user")
        logger.info("Application interrupted by user")
    except ApplicationCleanupIncompleteError as e:
        first_cleanup_failure = e
        logger.warning("Application cleanup incomplete; retrying before exit: %s", e)
    except (UnknownLLMError, InvalidACPLoadoutError) as e:
        print(f"Error: {e}", file=sys.stderr)
        from kollabor.daemon import report_detached_startup

        report_detached_startup(ready=False, reason=str(e))
        sys.exit(2)
    except Exception as e:
        print(f"\n\nApplication failed to start: {e}")
        logger.error(f"Application startup failed: {type(e).__name__}: {e}")
        # Print helpful error message for common issues
        if "permission" in str(e).lower():
            print(
                "\nTip: Check file permissions and try running with appropriate privileges"
            )
        elif "already in use" in str(e).lower():
            print(
                "\nTip: Another instance may be running. Try closing other applications."
            )
        elif "not found" in str(e).lower():
            print("\nTip: Check that all required dependencies are installed.")
        raise  # Re-raise for full traceback in debug mode
    finally:
        # Ensure cleanup happens even if startup fails (skip if in pipe mode and already cleaned up)
        pipe_mode = getattr(app, "pipe_mode", False) if app else False
        retry_cleanup = (
            not pipe_mode
            or first_cleanup_failure is not None
            or not getattr(app, "_cleanup_complete", False)
        )
        if app and not app._startup_complete and retry_cleanup:
            logger.info("Performing emergency cleanup after startup failure...")
            pending_error = sys.exception()
            cleanup_error: BaseException | None = None
            try:
                cleanup_completed = await app.cleanup()
                if cleanup_completed is not True:
                    cleanup_error = ApplicationCleanupIncompleteError(
                        "Emergency cleanup did not complete; queue workers may still be active"
                    )
                else:
                    cleanup_error = None
            except BaseException as error:
                cleanup_error = error
            if cleanup_error is not None:
                logger.error(f"Emergency cleanup failed: {cleanup_error}")
                if (
                    isinstance(pending_error, SystemExit)
                    and pending_error.code not in (None, 0)
                ):
                    pending_error.add_note(
                        "Emergency cleanup also failed: "
                        f"{type(cleanup_error).__name__}: {cleanup_error}"
                    )
                else:
                    cause = pending_error or first_cleanup_failure
                    if cause is not None and cause is not cleanup_error:
                        raise cleanup_error from cause
                    raise cleanup_error


def _hub_config_flag(key: str) -> bool:
    """plugins.hub.<key> from the global then the local config (local wins), for
    CLI paths that skip plugin boot."""
    import json as _json

    from kollabor_config.config_utils import get_existing_global_config_path

    value = False
    from kollabor_config.config_utils import get_local_config_directory

    for path in (get_existing_global_config_path(), get_local_config_directory() / "config.json"):
        try:
            hub = _json.loads(path.read_text()).get("plugins", {}).get("hub", {})
        except Exception:
            continue
        if key in hub:
            value = bool(hub[key])
    return value


def _apply_hub_project_scope_from_config() -> None:
    """Read plugins.hub.project_scoped from config and set the env var.

    CLI short-circuit paths (--hub, --attach) skip plugin boot, so they
    never see the flag the hub plugin would translate from config. Call
    this before any plugins.hub.* import that reads hub paths. Env var
    still takes precedence over config when explicitly set.
    """
    import os as _os

    if _os.environ.get("KOLLAB_HUB_PROJECT_SCOPED"):
        return
    try:
        import json as _json

        from kollabor_config.config_utils import get_existing_global_config_path

        cfg_path = get_existing_global_config_path()
        if not cfg_path.exists():
            _os.environ["KOLLAB_HUB_PROJECT_SCOPED"] = "1"
            return
        cfg = _json.loads(cfg_path.read_text())
        scoped = cfg.get("plugins", {}).get("hub", {}).get("project_scoped", True)
        _os.environ["KOLLAB_HUB_PROJECT_SCOPED"] = "1" if scoped else "0"
    except Exception:
        pass


async def _handle_cli_attach(identity: str) -> None:
    """Handle --attach flag: live TUI proxy to a running agent.

    Args:
        identity: The hub identity of the agent to attach to.
    """
    import json
    import os

    _apply_hub_project_scope_from_config()

    from plugins.hub.presence import _presence_files, get_presence_dir

    presence_dir = get_presence_dir()

    # Scan presence files for the target identity
    target_socket = None
    target_identity = None

    for f in _presence_files(presence_dir):
        try:
            with open(f) as fh:
                data = json.load(fh)
            if data.get("identity") == identity:
                pid = data.get("pid", 0)
                if os.name == "nt":
                    # os.kill(pid, 0) sends Ctrl+C on Windows
                    from kollabor_config import proc_ctl

                    if not proc_ctl.pid_alive(pid):
                        continue
                else:
                    try:
                        os.kill(pid, 0)
                    except (OSError, ProcessLookupError):
                        continue
                target_socket = data.get("socket_path", "")
                target_identity = data.get("identity", identity)
                break
        except Exception:
            continue

    if not target_socket:
        print(f"no agent found with identity '{identity}'", file=sys.stderr)

        available = []
        for f in _presence_files(presence_dir):
            try:
                with open(f) as fh:
                    data = json.load(fh)
                pid = data.get("pid", 0)
                if os.name == "nt":
                    # os.kill(pid, 0) sends Ctrl+C on Windows
                    from kollabor_config import proc_ctl

                    if not proc_ctl.pid_alive(pid):
                        continue
                else:
                    try:
                        os.kill(pid, 0)
                    except (OSError, ProcessLookupError):
                        continue
                available.append(data.get("identity", "?"))
            except Exception:
                continue

        if available:
            print(f"available: {', '.join(sorted(available))}", file=sys.stderr)
        else:
            print("no agents currently online", file=sys.stderr)
        sys.exit(1)

    # Launch live attach client
    from kollabor.attach_client import AttachClient

    if not target_socket or not target_identity:
        print(f"no agent found with identity '{identity}'", file=sys.stderr)
        sys.exit(1)
    interactive = "--interactive" in sys.argv or "-i" in sys.argv
    client = AttachClient(target_socket, target_identity, interactive=interactive)
    await client.run()

    print(f"\n-- end of {target_identity} output --")


def _print_hub_help() -> None:
    """Print hub CLI subcommand reference.

    Shared between `kollab --hub`, `kollab --hub help`, `kollab --hub -h`,
    and the unknown-subcommand fallback. Layout matches the rest of the
    CLI help (lowercase, aligned columns, dense).
    """
    print("usage: kollab --hub <subcommand> [args...]\n")
    print("subcommands:")
    print("  status                     show online agents and their state")
    print("  agents | list              alias for status")
    print("  stop <name>                send shutdown signal to an agent")
    print("  stop all [--everywhere]    stop this folder's agents (--everywhere: every folder)")
    print("  kill <name|all>            alias for stop")
    print("  halt [--reason <text>] [--revoke <device>]   halt the network (a person's terminal only)")
    print("  resume [--confirm <8-hex> | --local]         propose, confirm or lift here only")
    print(
        "  capture <name> [lines] [--raw]  readable transcript; --cursor N resumes a marker; --follow drains pages"
    )
    print("  msg <name> <text>          send a direct message to one agent")
    print("  broadcast <text>           send a message to all online agents")
    print("  where <name>               show where an agent is running")
    print("  user [name]                show or set the hub user display name")
    print("  on                         enable hub plugin (next session)")
    print("  off                        disable hub plugin (next session)")
    print(
        "  org <team> [mission] [--dir FOLDER] [--only a,b | --without a,b]"
    )
    print("  help                       show this help")
    print()
    print("examples:")
    print("  kollab --hub status")
    print("  kollab --hub stop koordinator")
    print("  kollab --hub stop all")
    print("  kollab --hub stop all --everywhere")
    print("  kollab --hub msg lapis 'hey, got a minute?'")
    print("  kollab --hub broadcast 'rolling to lunch, bbiab'")
    print("  kollab --hub capture koordinator 200")
    print("  kollab --hub capture koordinator 200 --raw")
    print("  kollab --hub org engineering 'ship the billing flow'")
    print("  kollab --hub org engineering --dir ./project --without designer")
    print("  kollab --hub org engineering --member-profile lead=Opus-Max")
    print()
    print("interactive equivalents (run these inside a kollab session):")
    print("  /hub status        /hub msg <name> <text>    /hub broadcast <text>")
    print("  /hub bridge setup  /hub notify channel <...>  /hub feed")


def _print_hub_health(health: Optional[dict]) -> None:
    """Print the handoff health sections `kollab --hub status` asked for.

    Issue #283: the same lines `/hub status` renders on the coordinator
    (supervisor section with "handoff awaiting ack", recent dispatch
    failures), printed verbatim. Nothing extra when the agent has none.
    """
    if not health:
        return
    lines = [str(line) for line in (health.get("supervisor") or [])]
    lines += [str(line) for line in (health.get("dispatch") or [])]
    lines = [line for line in lines if line]
    if not lines:
        return
    print()
    for line in lines:
        print(line)


async def _wait_for_pid_exit(pid: int, timeout: float = 5.0) -> bool:
    import time as _time

    from plugins.hub.presence import pid_alive

    if not pid:
        return True
    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        if not pid_alive(pid):
            return True
        await asyncio.sleep(0.1)
    return not pid_alive(pid)


def _current_process_and_ancestors() -> set[int]:
    """Return this process and its OS parent chain, nearest parent first."""
    import psutil

    current = psutil.Process(os.getpid())
    return {current.pid, *(parent.pid for parent in current.parents())}


def _directory_children(
    directory: Path, *, directories_only: bool = False
) -> list[Path]:
    """List direct children without pathlib.glob's suppressed scan errors.

    These roots are optional until created, but once present their directory
    scan must complete. Missing directories are empty; other I/O failures
    propagate to the caller's fail-closed guard.
    """
    try:
        directory.stat()
    except FileNotFoundError:
        return []

    children = []
    with os.scandir(directory) as entries:
        for entry in entries:
            child = Path(entry.path)
            if directories_only and not stat.S_ISDIR(child.stat().st_mode):
                continue
            children.append(child)
    return children


def _cli_hub_presence_pids(extra_dirs: list[Path] | None = None) -> set[int]:
    """Pids named by every Hub presence record on this machine. An unreadable record raises."""
    from plugins.hub import presence as hub_presence

    agent_pids: set[int] = set()
    presence_dirs = hub_presence.all_presence_dirs(extra_dirs=extra_dirs, strict=True)
    for presence_dir in presence_dirs:
        for path in _directory_children(presence_dir):
            if not path.name.endswith(".json"):
                continue
            with path.open() as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError(f"invalid Hub presence record: {path.name}")
            pid = int(data.get("pid") or 0)
            if pid > 0:
                agent_pids.add(pid)
    return agent_pids


def _cli_is_hub_agent_context() -> bool | None:
    """Whether mesh-wide stop was launched from a local Hub agent.

    Tool-shell markers are deny-only, including when background commands strip
    them and ancestry must be checked. Process ancestry covers all known local
    Hub presence roots so HOME and cwd changes cannot hide an agent parent. A
    code-terminal PTY does not prove who is driving its input, so it cannot
    grant an operator exception. An unreadable ancestry or presence scan returns
    ``None`` so callers can refuse with a diagnostic that distinguishes
    uncertainty from agent access.
    """

    from plugins.hub.network_halt import TOOL_SHELL_VARS

    if any(os.environ.get(var) for var in TOOL_SHELL_VARS):
        return True

    try:
        from kollabor_config import config_utils
        from kollabor_config.config_utils import get_config_directory

        process_ids = _current_process_and_ancestors()
        config_dir = get_config_directory()
        project_dirs = _directory_children(
            config_dir / "projects", directories_only=True
        )
        hub_dirs = [
            config_dir / "hub",
            *(project_dir / "hub" for project_dir in project_dirs),
        ]
        extra_presence_dirs = []
        if config_utils.IS_WINDOWS:
            # Windows permits an explicitly selected project state directory
            # outside ~/.kollab/projects. A terminal child can change cwd, so
            # use the inherited project selection that belongs to that state
            # path instead of resolving the child's current repository.
            from plugins.hub.project_scope import resolve_project_root

            selected_project = os.environ.get("KOLLAB_PROJECT_DATA_PROJECT", "").strip()
            configured_root = os.environ.get("KOLLAB_PROJECT_ROOT", "").strip()
            project_root = (
                Path(configured_root).expanduser().resolve()
                if configured_root
                else resolve_project_root()
            )
            if selected_project:
                selected_project_root = Path(selected_project).expanduser().resolve()
                if configured_root:
                    if (
                        selected_project_root
                        != Path(configured_root).expanduser().resolve()
                    ):
                        raise config_utils.ProjectStateLocationError(
                            "selected project state disagrees with KOLLAB_PROJECT_ROOT"
                        )
                elif selected_project_root != project_root:
                    raise config_utils.ProjectStateLocationError(
                        "external project state selection has no trusted project root"
                    )
                project_root = selected_project_root
            selected_state_dir = config_utils._windows_project_state_dir(
                project_root, config_dir, create_new=False
            )
            selected_hub_dir = selected_state_dir / "hub"
            selected_hub_resolved = selected_hub_dir.resolve()
            if all(path.resolve() != selected_hub_resolved for path in hub_dirs):
                # External selections are environment-provided and can be
                # changed by a terminal child. Require the existing private
                # project owner claim before letting one replace the trusted
                # current/default ancestry scan roots.
                expected_owner = config_utils._project_owner(project_root, None)
                if (
                    config_utils._read_project_owner(selected_state_dir)
                    != expected_owner
                ):
                    raise config_utils.ProjectStateLocationError(
                        "cannot verify selected external project state for Hub ancestry scan"
                    )
                hub_dirs.append(selected_hub_dir)
                extra_presence_dirs.append(selected_hub_dir / "presence")
        agent_pids = _cli_hub_presence_pids(extra_presence_dirs)
        return bool(process_ids & agent_pids)
    except Exception as exc:  # noqa: BLE001 - uncertainty cannot grant stop-all
        logging.getLogger(__name__).warning(
            "cannot verify Hub CLI caller ancestry; refusing stop all: %s", exc
        )
        return None


def _row_is_generation(row: dict, selected: dict) -> bool:
    """True when presence ``row`` still names the generation ``selected`` was
    read as: same agent id, pid and start (#1408). A selection missing any of
    the three cannot prove it, so nothing is removed."""
    keys = ("agent_id", "pid", "started_at")
    return all(selected.get(key) is not None for key in keys) and all(
        row.get(key) == selected[key] for key in keys
    )


def _cleanup_presence_for_pid(
    presence_dir: Path, pid: int, selected: Optional[dict] = None
) -> None:
    """Remove ``pid``'s matching presence row; leave its shared socket alone."""
    from plugins.hub.presence import _presence_file_lock, _presence_files

    if not pid:
        return
    for f in _presence_files(presence_dir):
        try:
            # Presence writers use this stable sidecar lock around atomic
            # replacement. Keep it through validation and unlink so a newer
            # generation cannot take the pathname between those operations.
            with _presence_file_lock(f):
                with open(f) as fh:
                    d = json.load(fh)
                if d.get("pid") == pid and (
                    selected is None or _row_is_generation(d, selected)
                ):
                    f.unlink(missing_ok=True)
                    # The socket path is shared by agent id and can already
                    # belong to a replacement that has not published its row.
                    # Leave it for generation-aware stale-socket cleanup.
                    break
        except Exception:
            pass


async def stop_agent_record(
    agent: dict, reason: str, *, presence_dir: Optional[Path] = None, kill=None,
    identity: Optional[Callable[[int], Optional[tuple]]] = None,
) -> tuple[bool, str]:
    """The stop ladder: graceful shutdown over the socket, SIGTERM, then SIGKILL.

    ``kill(pid, sig)`` defaults to ``os.kill``; the halt sweep passes one that
    signals the whole process group (``halt_runtime.group_kill``).

    F15b: every signal is bound to the process that was selected -- its start time,
    exe and argv hash, read once here and re-verified immediately before SIGTERM
    and again before SIGKILL. A pid reused during the waits is never signalled
    ("identity changed"), and a live pid whose identity cannot be read is not
    signalled either.
    """
    from plugins.hub.halt_runtime import same_identity
    from plugins.hub.messenger import AgentMessenger
    from plugins.hub.presence import get_presence_dir

    if identity is None:
        from plugins.hub.halt_runtime import process_identity

        identity = process_identity
    kill = kill or os.kill
    presence_dir = presence_dir or get_presence_dir()
    desig = agent.get("identity", "?")
    sock = agent.get("socket_path", "")
    pid = int(agent.get("pid") or 0)

    def cleanup() -> None:
        _cleanup_presence_for_pid(presence_dir, pid, agent)

    ident = identity(pid) if pid else None  # captured once, at selection time

    def signal_guard() -> str:
        """F15b: "" when the selected process may still be signalled, else the refusal line."""
        recorded = agent.get("start_token")
        if pid and recorded:
            # Bound to the row's writer, not to whatever holds the pid now (#1408).
            from kollabor_agent.runtime import process_start_token

            current = process_start_token(pid)
            if current is not None and current != recorded:
                return f"not killed: {desig} (pid {pid} now runs another process)"
        if pid and ident is None:
            if os.name == "nt":
                # os.kill(pid, 0) sends Ctrl+C on Windows
                from kollabor_config import proc_ctl

                if not proc_ctl.pid_alive(pid):
                    return ""  # already gone: the signal path reports it stopped
            else:
                try:
                    os.kill(pid, 0)
                except OSError:
                    return ""  # already gone: the signal path reports it stopped
            return f"not killed: {desig} (pid {pid} identity could not be read)"
        if ident is not None and not same_identity(identity(pid), ident):
            return f"not killed: {desig} (pid {pid} identity changed)"
        return ""

    async def hard_kill() -> tuple[bool, str]:
        # Uncatchable, so a wedged event loop that swallowed the graceful
        # shutdown *and* SIGTERM still dies here (`stop all` reaps a hung
        # coordinator instead of giving up).
        if not pid:
            return False, f"failed to stop {desig} (no pid)"
        refuse = signal_guard()
        if refuse:
            return False, refuse
        try:
            kill(pid, 9)  # SIGKILL
        except (OSError, ProcessLookupError):
            cleanup()
            return True, f"stopped {desig}"
        if await _wait_for_pid_exit(pid, timeout=STOP_KILL_SECONDS):
            cleanup()
            return True, f"stopped {desig} (SIGKILL — was unresponsive)"
        return False, f"failed to stop {desig} (pid {pid} survived SIGKILL)"

    # systemd/launchd start a `kollab service` agent again; say so.
    if sock and (await AgentMessenger.request_status(sock, timeout=1.0)).get("service"):
        desig += " (a kollab service: it restarts; `kollab service uninstall` stops it for good)"

    shutdown_acked = False
    if sock:
        shutdown_acked = await AgentMessenger.signal_shutdown(
            sock,
            reason=reason,
            **AgentMessenger.shutdown_generation(
                agent.get("agent_id"), pid, agent.get("started_at")
            ),
        )

    if shutdown_acked:
        if await _wait_for_pid_exit(pid, timeout=STOP_GRACE_SECONDS):
            cleanup()
            return True, f"stopped {desig}"
        refuse = signal_guard()
        if refuse:
            return False, refuse
        try:
            kill(pid, 15)  # SIGTERM
        except (OSError, ProcessLookupError):
            cleanup()
            return True, f"stopped {desig}"
        if await _wait_for_pid_exit(pid, timeout=STOP_TERM_SECONDS):
            cleanup()
            return True, f"stopped {desig} (SIGTERM after graceful timeout)"
        return await hard_kill()

    if pid:
        refuse = signal_guard()
        if refuse:
            return False, refuse
        try:
            kill(pid, 15)  # SIGTERM
        except (OSError, ProcessLookupError):
            cleanup()
            return True, f"stopped {desig}"
        if await _wait_for_pid_exit(pid, timeout=STOP_TERM_SECONDS):
            cleanup()
            return True, f"stopped {desig} (SIGTERM fallback)"
        return await hard_kill()

    return False, f"failed to stop {desig}"


async def _handle_cli_hub(hub_args: list) -> None:
    """Handle --hub CLI commands without starting the TUI.

    Reads presence files and talks to agent sockets directly.

    Commands:
        status                  show online agents
        agents / list           same as status
        stop <identity|all>     send shutdown signal (alias: kill)
        capture <name> [n]      readable transcript; --cursor N resumes; --follow drains; --raw terminal
        msg <name> <text>       send hub message to agent
        broadcast <text>        send message to all agents
        user [name]             show or set hub user name
        on / off                enable or disable hub
        org <name> [mission]    launch a team
    """
    import json
    import os
    from typing import List

    _apply_hub_project_scope_from_config()

    from plugins.hub.messenger import AgentMessenger
    from plugins.hub.presence import _presence_files, get_presence_dir

    subcmd = hub_args[0].lower() if hub_args else "status"
    rest = hub_args[1:] if len(hub_args) > 1 else []

    # bare `kollab --hub` or explicit help should launch full interactive TUI
    # with hub plugin active (zero-config multi-terminal workflow). only
    # real subcommands go through the CLI handler.
    if subcmd in ("help", "-h", "--help") or not hub_args:
        return  # fall through to normal interactive path

    # Read-only, and ahead of get_presence_dir() so it creates no hub dirs.
    # `kollab --attach name@host` runs this on the remote box over ssh.
    if subcmd == "where":
        from plugins.hub.presence import find_live_socket

        if len(rest) != 1:
            print("usage: kollab --hub where <name>", file=sys.stderr)
            sys.exit(2)
        sock = find_live_socket(rest[0])
        if not sock:
            print(f"no live agent named '{rest[0]}' on this machine", file=sys.stderr)
            sys.exit(1)
        print(sock)
        return

    presence_dir = get_presence_dir()

    def _get_live_agents(
        paths=None, cleanup: bool = True, probe_sockets: bool = False
    ) -> List[dict]:
        """Live agents in this folder's hub, or in ``paths`` (read-only when
        ``cleanup`` is False: another folder's dead rows are not ours, #875)."""
        import socket as _socket
        import time as _time
        def _drop(path, snapshot=None) -> None:
            """Remove a dead row, unless a newer agent replaced the file since
            ``snapshot`` was read (#1408)."""
            if not cleanup:
                return
            from plugins.hub.presence import _presence_file_lock

            try:
                with _presence_file_lock(path):
                    if snapshot is not None:
                        try:
                            with open(path) as fh:
                                if json.load(fh) != snapshot:
                                    return
                        except (OSError, ValueError):
                            return  # gone or unreadable: not provably the row we read
                    path.unlink(missing_ok=True)
            except OSError:
                # Without the stable lock, a pathname check still races with
                # presence writers, so leave the row for a later scan.
                return

        agents = []
        for f in _presence_files(presence_dir) if paths is None else paths:
            try:
                with open(f) as fh:
                    data = json.load(fh)
                pid = data.get("pid", 0)
                # Pid must exist
                if os.name == "nt":
                    # os.kill(pid, 0) sends Ctrl+C on Windows, so ask the process table (#268).
                    from kollabor_config import proc_ctl

                    if not proc_ctl.pid_alive(pid):
                        _drop(f, data)
                        continue
                else:
                    try:
                        os.kill(pid, 0)
                    except (OSError, ProcessLookupError):
                        _drop(f, data)
                        continue
                # Pid now runs a process the row's writer is not (#1408)
                from kollabor_agent.runtime import process_start_token

                recorded = data.get("start_token")
                current = process_start_token(pid) if recorded else None
                if current is not None and current != recorded:
                    _drop(f, data)
                    continue
                # A fresh heartbeat cannot prove the socket pathname still
                # has a listener behind it, so status probes it directly.
                heartbeat_age = _time.time() - (data.get("last_heartbeat") or 0)
                reachable = None
                sock = data.get("socket_path", "")
                stale_without_generation = heartbeat_age > 30 and current is None
                if (probe_sockets or stale_without_generation) and sock:
                    reachable = False
                    try:
                        if os.name == "nt":  # an endpoint file, not a socket (#268)
                            from kollabor_config import local_ipc

                            local_ipc.connect_blocking(sock, 1.0).close()
                        else:
                            s = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
                            s.settimeout(1.0)
                            s.connect(sock)
                            s.close()
                        reachable = True
                    except Exception:
                        pass
                if probe_sockets:
                    data["_socket_reachable"] = bool(reachable)
                elif stale_without_generation and not reachable:
                    _drop(f, data)
                    continue
                data["_presence_path"] = str(f)
                agents.append(data)
            except Exception:
                continue
        return agents

    def _other_folder_agents() -> List[dict]:
        """Live agents in every other folder's hub on this machine (#1408)."""
        from plugins.hub.presence import all_presence_dirs

        here = {str(Path(f).resolve()) for f in _presence_files(presence_dir)}
        here_ids = {a.get("agent_id") for a in _get_live_agents(cleanup=False)}
        paths = []
        for directory in all_presence_dirs(extra_dirs=[presence_dir]):
            try:
                paths += [p for p in directory.glob("*.json") if str(p.resolve()) not in here]
            except OSError:
                continue
        seen: set = set()
        others = []
        for agent in _get_live_agents(paths, cleanup=False):
            agent_id = agent.get("agent_id") or agent.get("identity")
            if agent_id in here_ids or agent_id in seen:
                continue
            seen.add(agent_id)
            others.append(agent)
        return others

    def _print_other_folders(others: List[dict], verb: str) -> None:
        if not others:
            return
        folders: dict = {}
        for agent in others:
            folder = agent.get("project") or "unknown folder"
            folders.setdefault(folder, []).append(agent.get("identity", "?"))
        print(f"\n{len(others)} agent(s) {verb} in other folders:")
        for folder, names in sorted(folders.items()):
            print(f"  {folder}: {', '.join(sorted(names))}")
            print(
                "    stop those too: KOLLAB_PROJECT_ROOT={} kollab --hub stop all".format(
                    shlex.quote(folder)
                )
            )

    def _find_agent(identity: str) -> Optional[dict]:
        for a in _get_live_agents():
            if a.get("identity") == identity:
                return a
        return None

    def _pick_relay_agent(agents: Optional[List[dict]] = None) -> Optional[dict]:
        """One online local agent to ask about the network: prefer the
        reachable coordinator, else the first reachable agent. If reachability
        was not probed or no socket is reachable, retain the socket fallback
        (docs/specs/
        agent-network-simple-flow.md, CLI bullet)."""
        candidates = [
            a
            for a in (agents if agents is not None else _get_live_agents())
            if a.get("socket_path")
        ]
        reachable = [a for a in candidates if a.get("_socket_reachable")]
        for a in reachable or candidates:
            if a.get("is_coordinator"):
                return a
        return (reachable or candidates or [None])[0]

    def _pid_alive(pid: int) -> bool:
        from plugins.hub.presence import pid_alive

        return pid_alive(pid)  # a zombie is not alive: the window may not have reaped it

    async def _stop_agent_record(agent: dict, reason: str) -> tuple[bool, str]:
        record = dict(agent)
        presence_path = record.pop("_presence_path", None)
        record_presence_dir = Path(presence_path).parent if presence_path else presence_dir
        return await stop_agent_record(
            record, reason, presence_dir=record_presence_dir
        )

    # --- config helpers for on/off/user ---
    from kollabor_config.atomic_write import write_text_atomic
    from kollabor_config.config_utils import get_existing_global_config_path
    from kollabor_config.file_lock import locked_file

    config_path = get_existing_global_config_path()
    _no_config_snapshot = object()
    config_snapshot: bytes | None | object = _no_config_snapshot

    def _read_config() -> dict | None:
        nonlocal config_snapshot
        try:
            contents = config_path.read_bytes()
        except FileNotFoundError:
            config_snapshot = None
            return {}
        except OSError:
            config_snapshot = _no_config_snapshot
            return None

        config_snapshot = contents
        try:
            config = json.loads(contents.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return config if isinstance(config, dict) else None

    def _write_config(cfg: dict) -> bool:
        nonlocal config_snapshot
        try:
            config_path.parent.mkdir(parents=True, exist_ok=True)
            with locked_file(
                config_path.with_name(config_path.name + ".lock"), private=True
            ):
                if config_snapshot is _no_config_snapshot:
                    print(
                        "Hub configuration could not be checked; it was left unchanged.",
                        file=sys.stderr,
                    )
                    return False
                try:
                    current = config_path.read_bytes()
                except FileNotFoundError:
                    current = None
                if current != config_snapshot:
                    print(
                        "Hub configuration changed while this command was running; "
                        "it was left unchanged. Retry the command.",
                        file=sys.stderr,
                    )
                    return False
                if current is not None:
                    try:
                        existing = json.loads(current.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        print(
                            "Hub configuration became unreadable; it was left unchanged.",
                            file=sys.stderr,
                        )
                        return False
                    if not isinstance(existing, dict):
                        print(
                            "Hub configuration has an invalid shape; it was left unchanged.",
                            file=sys.stderr,
                        )
                        return False

                contents = json.dumps(cfg, indent=2)
                try:
                    latest = config_path.read_bytes()
                except FileNotFoundError:
                    latest = None
                if latest != current:
                    print(
                        "Hub configuration changed while this command was running; "
                        "it was left unchanged. Retry the command.",
                        file=sys.stderr,
                    )
                    return False

                write_text_atomic(config_path, contents)
                config_snapshot = contents.encode("utf-8")
                return True
        except OSError:
            print(
                "Hub configuration could not be saved; it was left unchanged.",
                file=sys.stderr,
            )
            return False

    def _set_nested(d: dict, dotpath: str, value) -> None:
        keys = dotpath.split(".")
        for k in keys[:-1]:
            d = d.setdefault(k, {})
        d[keys[-1]] = value

    def _get_nested(d: dict, dotpath: str, default=None):
        keys = dotpath.split(".")
        for k in keys:
            if isinstance(d, dict):
                d = d.get(k, default)
            else:
                return default
        return d

    if subcmd in ("status", "agents", "list"):
        from plugins.hub.presence import stall_status

        agents = _get_live_agents(probe_sockets=True)
        if not agents:
            print("no agents in this folder")
        else:
            print(f"{len(agents)} agent(s) online or unreachable:\n")
            for a in sorted(agents, key=lambda x: x.get("identity", "")):
                desig = a.get("identity", "?")
                tags = a.get("tags") or {}
                harness = a.get("harness") or tags.get("harness")
                if harness:
                    desig += f" ({harness})"
                if a.get("_socket_reachable"):
                    state = a.get("state", "?")
                    if tags.get("acp_waiting"):
                        state = "waiting for your OK"
                    stall = stall_status(a)
                    if stall:
                        state = stall
                else:
                    state = "unreachable"
                pid = a.get("pid", "?")
                coord = " *" if a.get("is_coordinator") else ""
                task = a.get("current_task", "")
                task_str = f"  task: {task[:60]}" if task else ""
                print(f"  {desig}{coord}  pid={pid}  {state}{task_str}")
        _print_other_folders(_other_folder_agents(), "online")

        # Agent network (docs/specs/agent-network-simple-flow.md, CLI bullet):
        # ask one online local agent for its network section. Never print
        # keys or relay: addresses -- the daemon's answer never contains any.
        asker = _pick_relay_agent(agents)
        network = (
            await AgentMessenger.request_network_status(asker["socket_path"])
            if asker
            else None
        )
        print()
        if not network:
            print("network: not connected")
        else:
            name, trust = network.get("network"), network.get("trust") or "?"
            # An older agent sends no network name.
            print(f"network: {name}  (trust: {trust})" if name else f"trust: {trust}")
            print(f"this device: {network.get('device') or '?'}")
            rows = network.get("agents") or []
            if not rows:
                print("  (no remote agents)")
            for row in sorted(rows, key=lambda r: r.get("handle", "")):
                handle = row.get("handle") or "{}@{}".format(
                    row.get("name", "?"), row.get("device", "?")
                )
                state = row.get("state", "?")
                if row.get("harness"):
                    handle += f" ({row['harness']})"
                if row.get("acp_waiting"):
                    state = "waiting for your OK"
                task = row.get("task", "")
                detail = f"{state}: {task}" if task else state
                online = "online" if row.get("online") else "offline"
                print(f"  {handle} - {detail} ({online})")

        # Handoff health (issue #283): the same sections `/hub status`
        # shows on that agent -- supervisor cards, awaiting-ack handoffs,
        # recent dispatch failures.
        health = (
            await AgentMessenger.request_health_status(asker["socket_path"])
            if asker
            else None
        )
        _print_hub_health(health)

    elif subcmd in ("halt", "resume"):
        # Kill switch (spec section 1 "Commands"); kollabor_cli_main routes
        # these here before argparse so `--reason "<text>"` survives.
        from plugins.hub.halt_runtime import cli_control

        code = await cli_control(subcmd, rest)
        if code:
            sys.exit(code)

    elif subcmd in ("stop", "kill"):
        if not rest:
            print("usage: kollab --hub stop <identity|all> [--everywhere]")
            sys.exit(1)
        target = rest[0]

        if target == "all":
            # This folder's hub by default (#875); --everywhere adds every
            # other folder's live agents, which are otherwise named (#1408).
            everywhere = "--everywhere" in rest[1:]
            # The CLI stop-all path belongs to an operator shell. Environment
            # markers alone are insufficient because background terminal
            # commands filter them, so also check the caller's process tree.
            # --confirm is argv and cannot grant an agent an override.
            agent_context = _cli_is_hub_agent_context()
            if agent_context is None:
                print(
                    "refusing `stop all`: could not verify caller context; "
                    "the ancestry and Hub presence check failed.",
                    file=sys.stderr,
                )
                sys.exit(2)
            if agent_context:
                print(
                    "refusing `stop all`: agent-context present; agents may "
                    "only stop agents they started (run from an operator shell).",
                    file=sys.stderr,
                )
                sys.exit(2)
            agents = _get_live_agents()
            others = _other_folder_agents()
            unproven: List[dict] = []
            if everywhere:
                # Another folder's row is signalled only when its pid still runs
                # the process that wrote it (start_token matches, #1408).
                from kollabor_agent.runtime import process_start_token

                proven = [
                    a for a in others
                    if a.get("start_token")
                    and process_start_token(int(a.get("pid") or 0)) == a.get("start_token")
                    and AgentMessenger.shutdown_generation(
                        a.get("agent_id"), a.get("pid"), a.get("started_at")
                    )
                ]
                unproven = [a for a in others if a not in proven]
                agents, others = agents + proven, []
            skipped = ", ".join(sorted(a.get("identity", "?") for a in unproven))
            if not agents:
                print("no agents online" if everywhere else "no agents in this folder")
                if skipped:
                    print(f"skipped (cannot prove which process holds the pid): {skipped}")
                _print_other_folders(others, "still running")
                return
            stopped = 0
            results = await asyncio.gather(
                *[_stop_agent_record(a, reason="stopped via CLI (all)") for a in agents]
            )
            for ok, message in results:
                print(f"  {message}")
                if ok:
                    stopped += 1
            print(f"\n{stopped}/{len(agents)} agent(s) stopped")
            if skipped:
                print(f"skipped (cannot prove which process holds the pid): {skipped}")
            _print_other_folders(others, "still running")
        else:
            agent = _find_agent(target)
            if not agent:
                agents = _get_live_agents()
                available = [a.get("identity", "?") for a in agents]
                print(f"agent '{target}' not found")
                if available:
                    print(f"online: {', '.join(sorted(available))}")
                sys.exit(1)
            success, message = await _stop_agent_record(agent, reason="stopped via CLI")
            if success:
                print(message)
            else:
                print(message)
                sys.exit(1)

    elif subcmd == "capture":
        raw = "--raw" in rest
        follow = "--follow" in rest
        capture_args = [arg for arg in rest if arg not in ("--raw", "--follow")]
        if not capture_args:
            print(
                "usage: kollab --hub capture <identity|agent@device> [lines] "
                "[--cursor N] [--follow] [--raw]"
            )
            sys.exit(1)
        target = capture_args[0]
        positionals = capture_args[1:]
        cursor: Any = None
        if "--cursor" in positionals:
            flag_index = positionals.index("--cursor")
            value_index = flag_index + 1
            if value_index >= len(positionals):
                print(
                    "usage: kollab --hub capture <identity|agent@device> [lines] "
                    "[--cursor N] [--follow] [--raw]"
                )
                sys.exit(2)
            cursor_value = positionals[value_index]
            positionals = [
                arg
                for index, arg in enumerate(positionals)
                if index not in (flag_index, value_index)
            ]
            try:
                int(cursor_value)
            except ValueError:
                print(
                    "usage: kollab --hub capture <identity|agent@device> [lines] "
                    "[--cursor N] [--follow] [--raw]"
                )
                sys.exit(2)
            cursor = cursor_value
        if len(positionals) > 1:
            print(
                "usage: kollab --hub capture <identity|agent@device> [lines] "
                "[--cursor N] [--follow] [--raw]"
            )
            sys.exit(2)
        try:
            num_lines = int(positionals[0]) if positionals else 50
        except ValueError:
            print(
                "usage: kollab --hub capture <identity|agent@device> [lines] "
                "[--cursor N] [--follow] [--raw]"
            )
            sys.exit(2)
        from plugins.hub.device_names import parse_handle

        if parse_handle(target) is not None:
            # Another device of this network: a local daemon opens it through
            # the network attach, which that device's trust decides (a contact
            # never may). plugins.hub.disallow_cross_device_capture turns it off.
            if _hub_config_flag("disallow_cross_device_capture"):
                print("cross-device capture is off here (plugins.hub.disallow_cross_device_capture)")
                sys.exit(1)
            asker = _pick_relay_agent()
            if not asker:
                print("no local agent online to reach the network")
                sys.exit(1)
            reply = await AgentMessenger.request_network_attach(
                asker["socket_path"], target, quiet=True
            )
            if reply.get("type") != "network_attach" or not reply.get("socket_path"):
                print(f"capture of {target} refused: {reply.get('msg') or 'no answer from the network'}")
                sys.exit(1)
            socket_path = reply["socket_path"]
        else:
            agent = _find_agent(target)
            if not agent:
                agents = _get_live_agents()
                available = [a.get("identity", "?") for a in agents]
                print(f"agent '{target}' not found")
                if available:
                    print(f"online: {', '.join(sorted(available))}")
                sys.exit(1)
            socket_path = agent.get("socket_path", "")
            if not socket_path:
                print(f"agent '{target}' has no socket")
                sys.exit(1)
        if raw:
            # Keep the original terminal request/response path byte-for-byte.
            lines, capture_error = await AgentMessenger.request_output_diagnostic(
                socket_path, lines=num_lines
            )
            if capture_error:
                print(
                    f"capture failed for '{target}': {capture_error}", file=sys.stderr
                )
                sys.exit(1)
            if lines:
                for line in lines:
                    print(line)
            else:
                print("(no output)")
        else:
            from plugins.hub.capture import render_transcript

            capture, capture_error = await AgentMessenger.request_capture(
                socket_path,
                lines=num_lines,
                capture_format="json",
                max_chars=10_000,
                cursor=cursor,
            )
            if capture_error:
                print(
                    f"capture failed for '{target}': {capture_error}", file=sys.stderr
                )
                sys.exit(1)
            printed = render_transcript(
                capture,
                identity=target,
                max_lines=num_lines,
                max_chars=10_000,
            )
            print(printed)
            if follow:
                # The truncated marker's next_cursor is the only continuation
                # handle a script has; follow pages until the window is done
                # or a peer stops advancing the cursor (bounded, one page per
                # round trip; a stuck cursor keeps its marker instead of
                # spinning -- sweep-class guard, mirrors the bounded/repeat-
                # guard philosophy of scripts/pr_gates_dod.py).
                follow_budget = 50
                stuck_follow = False
                while follow_budget > 0:
                    marker_cursor = (capture or {}).get("next_cursor")
                    if not capture or not capture.get("truncated") or not marker_cursor:
                        break
                    capture, capture_error = await AgentMessenger.request_capture(
                        socket_path,
                        lines=num_lines,
                        capture_format="json",
                        max_chars=10_000,
                        cursor=marker_cursor,
                    )
                    if capture_error:
                        print(
                            f"capture failed for '{target}': {capture_error}",
                            file=sys.stderr,
                        )
                        sys.exit(1)
                    follow_budget -= 1
                    if capture.get("truncated") and capture.get("next_cursor") == marker_cursor:
                        # Stuck peer: same marker again. Stop instead of
                        # looping on an unadvancing cursor; the just-printed
                        # page already carries the marker.
                        stuck_follow = True
                        print(
                            "... (capture stopped: peer did not advance "
                            "next_cursor; use --cursor N to retry)"
                        )
                        break
                    page = render_transcript(
                        capture,
                        identity=target,
                        max_lines=num_lines,
                        max_chars=10_000,
                    )
                    if page.strip():
                        print(page)
                # Budget exhausted is only a stop reason when the LAST
                # response is still truncated with a cursor to resume from;
                # a final untruncated page means the window drained clean
                # exactly at the budget boundary.
                if (
                    follow_budget == 0
                    and not stuck_follow
                    and (capture or {}).get("truncated")
                    and (capture or {}).get("next_cursor")
                ):
                    print(
                        "... (capture stopped: too many pages, use --cursor N "
                        "to continue)"
                    )

    elif subcmd == "msg":
        if len(rest) < 2:
            print("usage: kollab --hub msg <identity|agent@device> <message> [--no-wait]")
            sys.exit(1)
        target = rest[0]
        msg_rest = rest[1:]

        from plugins.hub.device_names import parse_handle

        if parse_handle(target) is not None:
            # Agent network (docs/specs/agent-network-simple-flow.md, CLI
            # bullet): deliver through one online local agent's daemon and
            # wait for the reply to it. A plain local target below is
            # unchanged.
            wait_seconds = 0 if "--no-wait" in msg_rest else 600
            content = " ".join(tok for tok in msg_rest if tok != "--no-wait")
            if not content:
                print("usage: kollab --hub msg <agent@device> <message> [--no-wait]")
                sys.exit(1)
            asker = _pick_relay_agent()
            if not asker:
                print("no local agent online to reach the network")
                sys.exit(1)
            # Every reply on this request's thread is printed as it arrives;
            # the remote turn ending is what ends the wait.
            printed = 0

            def show_reply(frame: dict) -> None:
                nonlocal printed
                printed += 1
                print(f"{frame.get('from', target)}: {frame.get('content', '')}", flush=True)

            result = await AgentMessenger.request_network_send(
                asker["socket_path"],
                target,
                content,
                wait_seconds=wait_seconds,
                on_reply=show_reply,
            )
            rtype = result.get("type") if isinstance(result, dict) else None
            if rtype == "network_done":
                if not printed:
                    print(f"{target} finished without a reply")
            elif rtype == "network_sent":
                print(f"sent to {result.get('to', target)}")
            elif rtype == "network_timeout":
                if printed:
                    print(f"{target} did not finish within {wait_seconds} s")
                else:
                    print(f"no reply from {target} within {wait_seconds} s")
                sys.exit(1)
            else:
                print((result or {}).get("msg") or "network message failed")
                sys.exit(1)
            return

        content = " ".join(msg_rest)
        agent = _find_agent(target)
        if not agent:
            print(f"agent '{target}' not found")
            sys.exit(1)
        socket_path = agent.get("socket_path", "")
        from plugins.hub.models import HubMessage, MessageScope

        # `msg <identity>` is the direct operator path. Keep broadcast as an
        # explicit separate command so a targeted message cannot wake every
        # agent in the project.
        msg = HubMessage(
            action="message",
            from_agent="cli",
            from_identity=os.environ.get("USER", "user"),
            to=target,
            content=content,
            scope=MessageScope.DIRECT.value,
            # The operator typed this: it wakes the agent whatever it says.
            metadata={"operator_message": True, "source": "cli"},
        )
        if await AgentMessenger.send_to_agent(socket_path, msg):
            print(f"sent to {target}")
            # Show conversation file location for the target agent
            from kollabor_config.config_utils import get_conversations_dir

            conv_dir = str(get_conversations_dir())
            if os.path.isdir(conv_dir):
                # Find the most recent JSONL file
                import glob

                files = sorted(
                    glob.glob(os.path.join(conv_dir, "*.jsonl")),
                    key=os.path.getmtime,
                    reverse=True,
                )
                if files:
                    print(f"conversations: {conv_dir}")
        else:
            print(f"failed to send to {target}")
            sys.exit(1)

    elif subcmd == "broadcast":
        if not rest:
            print("usage: kollab --hub broadcast <message>")
            sys.exit(1)
        content = " ".join(rest)
        agents = _get_live_agents()
        if not agents:
            print("no agents online")
            return
        from plugins.hub.models import HubMessage, MessageScope

        sent_count = 0
        for a in agents:
            a_socket = a.get("socket_path", "")
            if not a_socket:
                continue
            msg = HubMessage(
                action="message",
                from_agent="cli",
                from_identity=os.environ.get("USER", "user"),
                to="all",
                content=content,
                scope=MessageScope.BROADCAST.value,
            )
            ok = await AgentMessenger.send_to_agent(a_socket, msg)
            if ok:
                sent_count += 1
        print(f"broadcast to {sent_count} agent{'s' if sent_count != 1 else ''}")

    elif subcmd == "user":
        cfg = _read_config()
        if cfg is None:
            print(
                "Hub configuration is unreadable; it was left unchanged.",
                file=sys.stderr,
            )
            return
        if not rest:
            current = _get_nested(cfg, "plugins.hub.user_name")
            if not current:
                current = os.environ.get("USER", "user")
            print(f"hub user: {current}")
        else:
            new_name = " ".join(rest)
            _set_nested(cfg, "plugins.hub.user_name", new_name)
            if _write_config(cfg):
                print(f"hub user set to: {new_name}")

    elif subcmd == "on":
        cfg = _read_config()
        if cfg is None:
            print(
                "Hub configuration is unreadable; it was left unchanged.",
                file=sys.stderr,
            )
            return
        _set_nested(cfg, "plugins.hub.enabled", True)
        if _write_config(cfg):
            print("hub enabled")

    elif subcmd == "off":
        cfg = _read_config()
        if cfg is None:
            print(
                "Hub configuration is unreadable; it was left unchanged.",
                file=sys.stderr,
            )
            return
        _set_nested(cfg, "plugins.hub.enabled", False)
        if _write_config(cfg):
            print("hub disabled")

    elif subcmd == "org":
        if not rest:
            print("usage: kollab --hub org <name> [mission] [--dir FOLDER] "
                  "[--only a,b | --without a,b] [--member-profile NAME=PROFILE]", file=sys.stderr)
            sys.exit(1)

        org_parser = argparse.ArgumentParser(
            prog="kollab --hub org", add_help=False
        )
        org_parser.add_argument("name")
        org_parser.add_argument("mission", nargs="*")
        org_parser.add_argument("--dir", dest="folder")
        org_parser.add_argument("--without", action="append", default=None)
        org_parser.add_argument("--only", action="append", default=None)
        org_parser.add_argument("--member-profile", action="append", default=None)
        parsed = org_parser.parse_intermixed_args(rest)
        if parsed.without is not None and parsed.only is not None:
            org_parser.error("--only and --without are mutually exclusive")

        def parse_member_names(values, flag):
            if values is None:
                return None
            names = [name.strip() for value in values for name in value.split(",")]
            if not names or any(not name for name in names):
                org_parser.error(f"{flag} requires one or more comma-separated names")
            return names

        org_name = parsed.name
        mission = " ".join(parsed.mission)
        members = parse_member_names(parsed.only, "--only")
        exclude = parse_member_names(parsed.without, "--without")
        member_profiles = {}
        for item in parsed.member_profile or []:
            name, separator, profile_name = item.partition("=")
            if not separator or not name.strip():
                print(f"--member-profile requires NAME=PROFILE; got '{item}'", file=sys.stderr)
                sys.exit(2)
            member_profiles[name.strip()] = profile_name.strip()
        folder = parsed.folder

        from plugins.hub.org_launcher import OrgLauncher, load_organization
        from plugins.hub.rosters import LibraryError

        try:
            team = load_organization(org_name, folder=folder)
        except LibraryError as exc:
            print(f"could not load team '{org_name}': {exc}", file=sys.stderr)
            sys.exit(2)
        if not team:
            print(f"team '{org_name}' not found")
            sys.exit(1)

        team_member_names = {member.persona.name for member in team.members}
        for member_name in member_profiles:
            if member_name not in team_member_names:
                print(f"unknown team member '{member_name}'", file=sys.stderr)
                sys.exit(2)
        if member_profiles:
            from kollabor_ai import ProfileManager
            from kollabor_ai.loadout_manager import LoadoutManager

            profile_manager = (
                ProfileManager(local_folder=Path(folder)) if folder else ProfileManager()
            )
            loadout_manager = LoadoutManager(profile_manager)
            for profile_name in member_profiles.values():
                if profile_name and not (
                    profile_manager.get_profile(profile_name)
                    or loadout_manager.get(profile_name)
                ):
                    print(f"Profile '{profile_name}' not found", file=sys.stderr)
                    sys.exit(2)

        launcher = OrgLauncher(folder or "")
        try:
            if members is not None or exclude is not None:
                launch = launcher.launch_org(
                    org_name,
                    mission=mission,
                    members=members,
                    exclude=exclude,
                    **({"member_profiles": member_profiles} if member_profiles else {}),
                )
            elif member_profiles:
                launch = launcher.launch_org(
                    org_name, mission=mission, member_profiles=member_profiles
                )
            else:
                launch = launcher.launch_org(org_name, mission=mission)
        except ValueError as exc:
            print(f"invalid selection for team '{org_name}': {exc}", file=sys.stderr)
            sys.exit(2)

        names = f": {', '.join(launch.started)}" if launch.started else ""
        print(f"launched {len(launch.started)} agent(s){names}")
        for line in launch.notes(team, mission):
            print(line)
        if launch.failed:
            sys.exit(1)

    elif subcmd in ("help", "-h", "--help"):
        _print_hub_help()
        return  # let async_main continue to full interactive TUI with hub enabled

    else:
        print(f"unknown hub command: {subcmd}\n")
        _print_hub_help()
        sys.exit(1)


async def _handle_cli_login(provider: str) -> None:
    """Handle --login flag: run OAuth flow from CLI.

    Args:
        provider: Provider to authenticate with (e.g. "openai").
    """
    if provider != "openai":
        print(f"Error: unsupported login provider: {provider}", file=sys.stderr)
        sys.exit(1)

    try:
        from kollabor_ai.oauth import OAuthTokenStorage, OpenAIOAuthClient
        from kollabor_ai.oauth.openai_oauth import DEVICE_VERIFY_URL

        client = OpenAIOAuthClient()
        storage = OAuthTokenStorage()

        print("\n  prerequisite: enable device code auth in ChatGPT")
        print("    1. go to chatgpt.com")
        print("    2. settings > security (or data controls)")
        print("    3. enable 'device code authorization' / Codex toggle")
        print()

        try:
            # Step 1: Request device code
            device = await client._request_device_code()

            print(f"  open: {DEVICE_VERIFY_URL}")
            print(f"  code: {device.user_code}\n")
            print("  waiting for browser authorization...")

            # Open browser
            import webbrowser

            try:
                webbrowser.open(DEVICE_VERIFY_URL)
            except Exception:
                print("  (could not open browser, use the URL above)")

            # Step 3: Poll for authorization_code
            auth_resp = await client._poll_for_auth_code(device)

            # Step 4: Exchange via PKCE for real tokens
            tokens = await client._exchange_code(
                auth_resp.authorization_code,
                auth_resp.code_verifier,
            )
        finally:
            await client.close()

        # Store tokens
        await storage.store_tokens("openai", tokens)

        # Query available models and pick the best one
        from kollabor_ai.oauth.openai_oauth import (
            pick_best_model,
            query_codex_models,
        )

        print("\n  querying available models...")
        available_models = await query_codex_models(
            tokens.access_token, tokens.account_id
        )
        model = pick_best_model(available_models)

        import time

        remaining = tokens.expires_at - time.time()
        if remaining > 86400:
            exp_str = f"{remaining / 86400:.1f}d"
        else:
            exp_str = f"{remaining / 3600:.1f}h"

        print("\n  logged in via OpenAI OAuth")
        print(f"  model:   {model}")
        if available_models:
            print(f"  available: {', '.join(available_models)}")
        print(f"  expires: {exp_str}")
        print("  run 'kollab' to start chatting\n")

    except Exception as e:
        print(f"\nError: {e}", file=sys.stderr)
        sys.exit(1)


def _terminate_child(proc, timeout: float = 5.0) -> None:
    """SIGTERM a child Popen, escalating to SIGKILL if it won't die."""
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        # CTRL_BREAK asks the child to shut down gracefully (SIGBREAK) before we force it.
        import signal
        import subprocess

        try:
            os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
            proc.wait(timeout=10)
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    proc.terminate()
    try:
        proc.wait(timeout=timeout)
    except Exception:
        proc.kill()
        try:
            proc.wait(timeout=timeout)
        except Exception:
            pass


def _stop_children_nt(children: dict, timeout: float = 8.0) -> None:
    """Windows: CTRL_BREAK each child's group once, then wait for all on one deadline (inside the
    desktop app's 10 s); end what is left. A second CTRL_BREAK would make uvicorn skip its shutdown.
    Every step prints a line: the desktop app keeps this output in its webui.log."""
    import signal
    import subprocess
    import time

    from kollabor_config import proc_ctl

    running = {name: p for name, p in children.items() if p is not None and p.poll() is None}
    started = time.monotonic()
    for name, proc in running.items():
        try:
            os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
        except OSError as error:
            print(f"  {name}: CTRL_BREAK to {proc.pid} failed: {error}", flush=True)
    for name, proc in running.items():
        try:
            code = proc.wait(timeout=max(0.0, started + timeout - time.monotonic()))
            print(f"  {name}: exited {code} after {time.monotonic() - started:.1f} s", flush=True)
        except subprocess.TimeoutExpired:
            print(f"  {name}: still running after {timeout:.0f} s, ending its tree", flush=True)
            try:
                # A venv's python.exe is a launcher that runs the interpreter as its child: end both.
                proc_ctl.kill_tree(proc.pid, proc_ctl.HARD)
                print(f"  {name}: ended, exit {proc.wait(timeout=2)}", flush=True)
            except (OSError, subprocess.TimeoutExpired) as error:  # the next child is still stopped
                print(f"  {name}: could not end it: {error!r}", flush=True)


def _stop_on_stdin_eof(stop) -> None:
    """Set ``stop`` once stdin reaches end-of-file (the desktop app closing it)."""
    sys.stdin.buffer.read()
    print("  stdin closed: stopping the engine and web ui", flush=True)
    stop.set()


def _webui_engine_port(webui_port: int) -> Optional[int]:
    """Find the engine URL from the Kollab WebUI process serving this port."""
    from urllib.parse import urlparse

    import psutil

    for proc in psutil.process_iter(["cmdline"]):
        try:
            if "kollabor_webui" not in " ".join(proc.info["cmdline"] or []):
                continue
            conns = getattr(proc, "net_connections", proc.connections)(kind="tcp")
            if not any(
                c.status == psutil.CONN_LISTEN and c.laddr.port == webui_port
                for c in conns
            ):
                continue
            parsed = urlparse(proc.environ().get("KOLLAB_ENGINE_URL", ""))
            if parsed.scheme not in {"http", "https"} or parsed.hostname not in {
                "127.0.0.1",
                "localhost",
                "::1",
            }:
                return None
            return parsed.port
        except (psutil.Error, OSError, ValueError):
            continue
    return None


def _open_local(request, timeout: float):
    """``urlopen`` for Kollab's own servers on this computer, which a proxy cannot reach (#3575)."""
    import urllib.request

    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout)


def _request_webui_handover(webui_port: int) -> bool:
    """Best-effort flush before restart; persistence does not depend on it."""
    import urllib.error
    import urllib.request

    engine_port = _webui_engine_port(webui_port)
    if engine_port is None:
        return False
    try:
        from kollabor_engine.auth import read_token_from_disk

        token = read_token_from_disk()
        request = urllib.request.Request(
            f"http://127.0.0.1:{engine_port}/handover",
            data=b"",
            method="POST",
            headers={"Authorization": f"Bearer {token}"},
        )
        with _open_local(request, timeout=2) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, RuntimeError, ValueError):
        return False



def _stop_webui(port: int, timeout: float = 20.0) -> bool:
    """Stop the web UI listening on ``port``; True once nothing serves it.

    SIGTERMs the ``kollab --web-ui`` launcher that owns the UI, so it stops the
    engine it started too (its SIGTERM handler runs the same cleanup as
    Ctrl+C, which a launcher started in the background ignores). A UI started
    by hand is signalled itself. Escalates to SIGKILL after ``timeout``.
    """
    import socket

    import psutil

    for proc in psutil.process_iter(["cmdline"]):
        try:
            if "kollabor_webui" not in " ".join(proc.info["cmdline"] or []):
                continue
            # psutil < 6 names it connections().
            conns = getattr(proc, "net_connections", proc.connections)(kind="tcp")
            if not any(c.status == psutil.CONN_LISTEN and c.laddr.port == port for c in conns):
                continue
            parent = proc.parent()
            launcher = parent if parent and "--web-ui" in parent.cmdline() else None
            target = launcher or proc
            family = [target, *target.children(recursive=True)]
            target.terminate()
        except psutil.Error:
            continue
        _, alive = psutil.wait_procs([target], timeout=timeout)
        if alive:
            for p in family:
                try:
                    p.kill()
                except psutil.Error:
                    pass
            psutil.wait_procs(family, timeout=5)
        break
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def _engine_is_ours(port: int) -> bool:
    """True when the engine listening on ``port`` runs from this install.

    The launcher starts its engine as ``sys.executable -m kollabor_engine``, so
    an engine on another interpreter (the desktop app's runtime, a test build,
    another checkout's venv) is one this launcher would not have started, and
    its owner stops it whenever that owner exits.
    """
    import psutil

    for proc in psutil.process_iter(["cmdline"]):
        cmdline = proc.info["cmdline"] or []
        if not any("kollabor_engine" in part or "kollabor-engine" in part for part in cmdline):
            continue
        try:
            # psutil < 6 names it connections().
            conns = getattr(proc, "net_connections", proc.connections)(kind="tcp")
        except psutil.Error:
            continue
        if any(c.status == psutil.CONN_LISTEN and c.laddr.port == port for c in conns):
            return os.path.dirname(cmdline[0]) == os.path.dirname(sys.executable)
    return False


ENGINE_DOWN_GRACE = 3.0  # seconds nothing answers on the engine port before --web-ui starts it again
WEBUI_WATCH_INTERVAL = 1.0  # how often --web-ui looks at its web UI and engine


class _EngineKeeper:
    """Keeps an engine answering on the port the web UI was started against (#1123).

    The web UI talks to one engine URL for its whole life. When that engine died
    (another program's dev script sent SIGTERM to everything on 7433), the web UI
    kept running against an empty port and every panel showed "Load failed" until
    Kollab was restarted by hand. ``check()`` runs once per watch interval:

    - our engine process still running: never touched, even when it is slow;
    - any engine answering on the port (ours reused, or one another program put
      there): left alone;
    - otherwise, after ``grace`` seconds of silence, ``start()`` runs again on the
      same port, at most ``limit`` times per ``window`` seconds.

    Returns a line for the log when it acts, else None.
    """

    def __init__(self, start, healthy, proc=None, *, grace=3.0, limit=5, window=600.0, clock=None):
        import time

        self.start, self.healthy, self.proc = start, healthy, proc
        self.grace, self.limit, self.window = grace, limit, window
        self.clock = clock or time.monotonic
        self.down_since = None
        self.restarts: list[float] = []
        self.warned = False

    def check(self):
        if self.proc is not None and self.proc.poll() is None:
            self.down_since = None
            return None
        if self.healthy():
            self.down_since = None
            return None
        now = self.clock()
        if self.down_since is None:
            self.down_since = now
        if now - self.down_since < self.grace:
            return None
        self.restarts = [t for t in self.restarts if now - t < self.window]
        if len(self.restarts) >= self.limit:
            if self.warned:
                return None
            self.warned = True
            return (f"engine is down; it was started {self.limit} times in {int(self.window)} s, "
                    "not restarting it for now")
        self.warned = False
        self.restarts.append(now)
        self.down_since = None
        self.proc = self.start()
        return (f"engine stopped answering; started it again "
                f"({len(self.restarts)} of {self.limit} in {int(self.window)} s)")


def _pick_engine_port(
    version: str, engine_version, ours, port: int = 7433, tries: int = 10
) -> tuple[int, bool]:
    """Return (port, reuse): the first port with this install's engine, or none.

    ``engine_version(port)`` is None when no engine answers there; ``ours(port)``
    says whether that engine runs from this install. Any other engine is left
    running, since other clients may use it, and skipped: reusing one of
    another version served a 0.10 engine to a 0.12 web UI, and reusing a test
    build's put this web UI on an engine its owner then stopped.
    """
    for candidate in range(port, port + tries):
        running = engine_version(candidate)
        if running is None:
            return candidate, False
        if running != version:
            print(f"  (engine on {candidate} is {running}, not {version}; leaving it running)")
        elif not ours(candidate):
            print(f"  (engine on {candidate} runs from another kollab install; leaving it running)")
        else:
            return candidate, True
    raise RuntimeError(f"no free engine port in {port}-{port + tries - 1}")


def _webui_port_candidates(port: int, *, fixed: bool, tries: int = 20) -> list[int]:
    """Return free WebUI ports, preserving an explicitly requested fixed port.

    Availability is only a hint because another process can bind after this
    check. The launcher retries the next candidate if that race happens.
    """
    import socket

    candidates = [port] if fixed else range(port, port + tries)
    free = []
    for candidate in candidates:
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", candidate))
            except OSError:
                continue
        free.append(candidate)
    return free


# launchd's PATH: what Kollab.app gets when it is opened from the Dock or Finder.
GUI_PATH = {"/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/local/bin"}
LOGIN_PATH_MARK = "KOLLAB_LOGIN_PATH"


def _adopt_login_path() -> None:
    """Swap a bare GUI PATH for the login shell's, the one a terminal launch has.

    Kollab.app opened from the Dock starts `--web-ui` with launchd's PATH: voice
    found neither livekit-server nor uv, and agents' shells missed the user's tools.
    """
    import subprocess

    current = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    if not set(current) <= GUI_PATH:
        return
    shell = os.environ.get("SHELL") or ("/bin/zsh" if sys.platform == "darwin" else "/bin/sh")
    try:
        out = subprocess.run(
            [shell, "-lc", f'printf "{LOGIN_PATH_MARK}%s{LOGIN_PATH_MARK}" "$PATH"'],
            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return
    # A profile may print its own lines around the marked PATH.
    _, _, rest = out.partition(LOGIN_PATH_MARK)
    login, found, _ = rest.partition(LOGIN_PATH_MARK)
    if found and login:
        os.environ["PATH"] = os.pathsep.join(dict.fromkeys(login.split(os.pathsep) + current))


async def _handle_cli_web_ui(restart: bool = False, hosts: Optional[str] = None) -> None:
    """Handle --web-ui: spawn the engine + browser UI, block until Ctrl+C.

    Both pieces already exist as installable console entry points
    (`kollabor_engine`, `kollabor_webui`); this just wires them together the
    way the two READMEs describe running them by hand. ``restart`` stops the
    web UI already on the port first (``--web-ui --restart``).
    """
    import http.client
    import json
    import subprocess
    import threading
    import time
    import urllib.error

    configured_webui_port = os.environ.get("KOLLAB_WEBUI_PORT")
    desktop_channel = os.environ.get("KOLLAB_DESKTOP_CHANNEL", "stable")
    default_webui_port = 8081 if desktop_channel == "nightly" else 8080
    try:
        requested_webui_port = int(configured_webui_port or default_webui_port)
        if not 1 <= requested_webui_port <= 65535:
            raise ValueError
    except ValueError:
        sys.exit("KOLLAB_WEBUI_PORT must be a port between 1 and 65535")
    fixed_webui_port = configured_webui_port is not None
    engine_port_start = int(os.environ.get("KOLLAB_ENGINE_PORT", "7433"))

    def engine_version(port: int) -> Optional[str]:
        base = f"http://127.0.0.1:{port}"
        try:
            with _open_local(f"{base}/health", timeout=1) as resp:
                if resp.status != 200:
                    return None
        except (urllib.error.URLError, OSError):
            return None
        try:
            with _open_local(f"{base}/version", timeout=1) as resp:
                return str(json.loads(resp.read()).get("version") or "unknown")
        except (urllib.error.URLError, OSError, ValueError):
            return "unknown"

    def webui_running(port: int) -> bool:
        """True when the WebUI on `port` belongs to this desktop channel."""
        try:
            with _open_local(f"http://127.0.0.1:{port}/openapi.json", timeout=1) as resp:
                info = json.loads(resp.read()).get("info", {})
                return (
                    info.get("title") == "Kollab WebUI"
                    and info.get("x-kollab-channel") == desktop_channel
                )
        except http.client.HTTPException, OSError, ValueError, AttributeError:
            return False

    webui_port = requested_webui_port
    found_webui = False
    for existing_port in range(
        requested_webui_port,
        requested_webui_port + (1 if fixed_webui_port else 20),
    ):
        if webui_running(existing_port):
            webui_port = existing_port
            found_webui = True
            break
    if restart and found_webui:
        if not _request_webui_handover(webui_port):
            # This flush is advisory only. Each WebUI session is durably
            # registered at spawn, so a crash or unavailable endpoint cannot
            # make persistence depend on this controlled-restart path.
            print("  (handover endpoint unavailable; durable agent records will still be adopted)")
        print(f"\n  stopping the kollab web ui on {webui_port}...")
        if not _stop_webui(webui_port):
            print(f"Error: the web ui on port {webui_port} did not stop", file=sys.stderr)
            sys.exit(1)

    # The UI keeps its port while it runs, so a second launch reuses it rather
    # than die binding the port. Anything else on the port is not ours to reuse.
    if found_webui and (not restart or webui_running(webui_port)):
        from kollabor_webui import rebuild_stale_bundle

        print(f"\n  kollab web ui already running\n  ui:     http://127.0.0.1:{webui_port}\n")
        rebuild_stale_bundle()
        return
    webui_ports = _webui_port_candidates(requested_webui_port, fixed=fixed_webui_port)
    if not webui_ports:
        if fixed_webui_port:
            print(
                f"Error: requested WebUI port {requested_webui_port} is unavailable; "
                "stop its owner or choose another KOLLAB_WEBUI_PORT",
                file=sys.stderr,
            )
        else:
            print(
                f"Error: no free WebUI port in {requested_webui_port}-{requested_webui_port + 19}",
                file=sys.stderr,
            )
        sys.exit(1)
    webui_port = webui_ports.pop(0)

    try:
        engine_port, reuse = _pick_engine_port(
            __version__, engine_version, _engine_is_ours, port=engine_port_start
        )
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    engine_url = f"http://127.0.0.1:{engine_port}"

    def engine_healthy() -> bool:
        return engine_version(engine_port) is not None

    print("\n  starting kollab web ui...")
    print(f"  engine: {engine_url}")
    print(f"  ui:     http://127.0.0.1:{webui_port}\n")
    _adopt_login_path()  # before the engine starts: every agent and voice inherits it

    # Kollab.app's runtime runs isolated (-I -B, see scripts/desktop_release.py);
    # its children run the same way, or a pip --user kollab in ~/.local or a
    # kollabor/ in the cwd shadows the bundled copy. Flags, not env, so nothing
    # leaks into the agents' shells. -I ignores PYTHONUNBUFFERED, hence -u.
    py = [sys.executable]
    if sys.flags.isolated:
        py += ["-I", "-B", *(["-u"] if os.environ.get("PYTHONUNBUFFERED") else [])]
    # Windows: a process group of their own, so CTRL_BREAK reaches only these children,
    # and no stdin. The desktop app's stdin pipe is read by _stop_on_stdin_eof below, and a
    # child that inherits a pipe another thread is reading stalls in its C runtime startup
    # until that read ends: Windows serializes synchronous I/O on one file object.
    group_flags = (
        {
            "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP,
            "stdin": subprocess.DEVNULL,
        }
        if os.name == "nt"
        else {}
    )
    def start_engine():
        command = [*py, "-m", "kollabor_engine", "serve", "--port", str(engine_port)]
        if "--no-plugins" in sys.argv[1:]:
            command.append("--no-plugins")
        return subprocess.Popen(
            command,
            **group_flags,
        )

    engine_proc = None
    if reuse:
        print(f"  (reusing engine already running on {engine_port})")
    else:
        engine_proc = start_engine()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not engine_healthy():
            if engine_proc.poll() is not None:
                break
            time.sleep(0.2)

        if not engine_healthy():
            code = engine_proc.poll()
            why = "did not answer within 30 s" if code is None else f"exited with code {code}"
            print(f"Error: engine failed to start ({why}), see ~/.kollab logs", file=sys.stderr)
            _terminate_child(engine_proc)
            sys.exit(1)

    env = dict(os.environ)
    env["KOLLAB_ENGINE_URL"] = engine_url
    env["KOLLAB_WEBUI_PORT"] = str(webui_port)
    if hosts is not None:
        # Explicit opt-in per invocation: the flag, not whatever the shell
        # exports, decides whether the UI is served beyond this machine. An
        # explicitly EMPTY value means "localhost only": it must override the
        # shell's KOLLAB_WEBUI_HOSTS, so absence and empty stay distinct.
        env["KOLLAB_WEBUI_HOSTS"] = hosts
    webui_command = [*py, "-c", "from kollabor_webui import main; main()"]
    webui_proc = subprocess.Popen(webui_command, env=env, **group_flags)

    import signal as signal_module

    def _on_sigterm(signum, frame):
        raise KeyboardInterrupt()

    # SIGINT (Ctrl+C) already raises KeyboardInterrupt via Python's default
    # handler. `kill <pid>` sends SIGTERM instead, whose default disposition
    # kills the process without running `finally` -- orphaning both children.
    # Route it through the same path so cleanup always runs.
    previous_sigterm = signal_module.signal(signal_module.SIGTERM, _on_sigterm)
    # The desktop app closes our stdin to quit: EOF sets `stop`, and the loop below ends.
    stop = threading.Event()
    if os.name == "nt" and os.environ.get("KOLLAB_STOP_ON_STDIN_EOF") == "1":
        threading.Thread(target=_stop_on_stdin_eof, args=(stop,), daemon=True).start()
    # Poll rather than wait: Windows' Popen.wait() ignores Ctrl+C, and the engine
    # needs watching too, so a dead one is started again (#1123).
    keeper = _EngineKeeper(start_engine, engine_healthy, engine_proc, grace=ENGINE_DOWN_GRACE)
    try:
        while not stop.is_set():
            code = webui_proc.poll()
            if code is not None:
                # Only retry a lost bind race. Other startup failures must surface.
                if code != 75:
                    if code:
                        sys.exit(code)
                    break
                if webui_running(webui_port):
                    print(f"  Kollab Web UI already running on {webui_port}")
                    break
                if not webui_ports:
                    sys.exit(
                        f"Web UI port {webui_port} is busy. Choose another KOLLAB_WEBUI_PORT."
                    )
                webui_port = webui_ports.pop(0)
                env["KOLLAB_WEBUI_PORT"] = str(webui_port)
                print(f"  retrying Web UI at http://127.0.0.1:{webui_port}", flush=True)
                webui_proc = subprocess.Popen(webui_command, env=env, **group_flags)
                continue
            if stop.wait(WEBUI_WATCH_INTERVAL):
                break
            note = keeper.check()
            if note:
                print(f"  {note}", flush=True)
                logging.getLogger(__name__).warning("web ui launcher: %s", note)
    except KeyboardInterrupt:
        pass
    finally:
        signal_module.signal(signal_module.SIGTERM, previous_sigterm)
        if os.name == "nt":
            _stop_children_nt({"web ui": webui_proc, "engine": keeper.proc})
        else:
            _terminate_child(webui_proc)
            _terminate_child(keeper.proc)


def _kill_owned_daemon() -> None:
    """Kill the daemon process we forked, if we own it.

    Called on ctrl+c exit. Sends SIGTERM for graceful shutdown.
    Skipped if KOLLAB_DAEMON_PID was cleared (ctrl+z detach).
    """
    import os
    import signal

    pid_str = os.environ.pop("KOLLAB_DAEMON_PID", "")
    if not pid_str:
        return  # ctrl+z cleared it, daemon should survive

    try:
        pid = int(pid_str)
        os.kill(pid, signal.SIGTERM)
    except (ValueError, OSError, ProcessLookupError):
        pass  # already dead


def _hub_is_enabled() -> bool:
    """Quick check if hub plugin is enabled in config.

    Daemon-first mode requires hub (for the socket server).
    If hub is disabled, fall back to single-process mode.
    """
    import json

    from kollabor_config.config_utils import get_existing_global_config_path

    if hub_disabled_by_env():
        return False

    config_path = get_existing_global_config_path()
    if not config_path.exists():
        return True  # Default is enabled

    try:
        with open(config_path) as f:
            config = json.load(f)
        return bool(config.get("plugins", {}).get("hub", {}).get("enabled", True))
    except Exception:
        return True  # Default is enabled


def _should_use_daemon() -> bool:
    """Determine if this invocation should auto-fork a daemon.

    Daemon mode only for normal interactive sessions. Skip for:
    - explicit flags (--detached, --attach, --no-daemon, --hub, --web-ui)
    - pipe mode (stdin not a tty, or -p flag)
    - info flags (-h, --help, --version, --reset-config, --update, --font-dir, --login)
    - Windows (no fork; the app runs in-process like --no-daemon)
    """
    if os.name == "nt":
        return False
    args = sys.argv[1:]
    if "--no-daemon" in args:
        return False
    return _interactive_app_launch(args) and _hub_is_enabled()


def _interactive_app_launch(args: list[str]) -> bool:
    """True when ``args`` start the interactive app, with or without a daemon.

    False for daemons, attach clients, pipe mode, CLI actions (--hub, --web-ui,
    --update, ...) and info flags.
    """
    skip_flags = {
        "--detached",
        "-d",
        "--attach",
        "--hub",
        "--org",
        "--web-ui",
        "--restart",
        "-h",
        "--help",
        "-v",
        "--version",
        "--reset-config",
        "--update",
        "--upgrade",
        "--font-dir",
        "--login",
        "-p",
        "--pipe",
        "--mcp-hub",
        "--acp-profile",
        "--acp-command",
        "--acp-prompt",
    }
    daemon_launch_flags = {
        "--agent",
        "-a",
        "--as",
        "--llm",
        "--model",
        "--effort",
        "--project",
        "--context",
        "--system-prompt",
        "--skill",
        "-s",
        "--timeout",
        "--no-mcp",
    }
    daemon_launch_switches = {
        "--daemon",
        "--no-daemon",
        "--simple",
        "--save",
        "--local",
        "--default",
    }
    for arg in args:
        if arg in skip_flags:
            return False
        # --attach=value or --hub=value style
        for flag in ("--attach=", "--hub=", "--org="):
            if arg.startswith(flag):
                return False
        if arg.startswith("--"):
            flag_name = arg.split("=", 1)[0]
            if (
                flag_name not in daemon_launch_flags
                and flag_name not in daemon_launch_switches
            ):
                return False

    # Skip if stdin is piped (non-interactive)
    return sys.stdin.isatty()


# Set on the restart after a launch-time update so the new version does not check again.
UPDATED_ENV = "KOLLAB_UPDATED_TO"


async def _newer_release_version(config) -> Optional[str]:
    """The newer release the version check knows of: its cache, or one quick request."""
    from .updates import VersionCheckService

    service = VersionCheckService(config, __version__)
    service.timeout_seconds = min(service.timeout_seconds, 3)
    await service.initialize()
    try:
        release = await service.check_for_updates()
    finally:
        await service.shutdown()
    return release.version if release else None


def _update_before_launch() -> None:
    """Opted-in auto-update (kollabor.updates.auto_update_enabled) at an interactive launch.

    A newer release is installed before this launch starts anything (TUI,
    daemon, agent), then the launch restarts as the new version with the same
    arguments, so nothing is interrupted. A failure leaves the launch on the
    current version; the in-app check reports it and tries again.
    """
    if os.environ.pop(UPDATED_ENV, None) is not None:
        return
    args = sys.argv[1:]
    if not sys.stdout.isatty() or not _interactive_app_launch(args):
        return
    try:
        from kollabor_config import ConfigService
        from kollabor_config.config_utils import get_config_directory

        config = ConfigService(get_config_directory() / "config.json", None, fast_mode=True)
        if not config.get("kollabor.updates.auto_update_enabled", False):
            return
        latest = asyncio.run(_newer_release_version(config))
    except Exception as e:  # never block a launch on the update check
        logging.getLogger(__name__).info(f"Launch update check failed: {e}")
        return
    if not latest:
        return

    from .binary import kollab_argv
    from .updates import run_auto_update

    print(f"kollab: updating v{__version__} -> v{latest}...", flush=True)
    result = run_auto_update(latest_version=latest)
    if not (result.success and result.changed):
        logging.getLogger(__name__).info(f"Launch auto-update did not install v{latest}: {result.message}")
        return
    print(f"kollab: {result.message} Restarting...", flush=True)
    os.environ[UPDATED_ENV] = latest
    argv = [*kollab_argv(), *args]
    os.execv(argv[0], argv)


def _run_async_main_with_sigterm_cleanup(detached_runtime: bool) -> None:
    """Run the app and route detached SIGTERM through normal cleanup."""
    previous_sigterm = None
    signal_module = None
    sigterm_received = False
    if detached_runtime:
        import signal as signal_module

        event_loop: asyncio.AbstractEventLoop | None = None
        main_task: asyncio.Task[Any] | None = None

        async def _run_detached_async_main() -> None:
            nonlocal event_loop, main_task
            event_loop = asyncio.get_running_loop()
            if os.name == "posix":
                # Wake the selector even if SIGTERM arrives just before it
                # blocks, before Python can run the startup handler. asyncio.run
                # closes the loop and unregisters its wakeup fd on exit.
                event_loop.add_signal_handler(signal_module.SIGTERM, _on_detached_sigterm)
            main_task = asyncio.current_task()
            if sigterm_received and main_task is not None:
                event_loop.call_soon_threadsafe(main_task.cancel)
            await async_main()

        def _on_detached_sigterm(signum=None, frame=None) -> None:
            nonlocal sigterm_received
            if sigterm_received:
                return
            sigterm_received = True
            if event_loop is None or main_task is None:
                return
            if event_loop.is_closed() or main_task.done():
                return
            # Defer cancellation to the top-level task. Raising KeyboardInterrupt
            # here can inject it into an unrelated child task's cleanup.
            event_loop.call_soon_threadsafe(main_task.cancel)

        previous_sigterm = signal_module.signal(
            signal_module.SIGTERM, _on_detached_sigterm
        )

    try:
        if detached_runtime:
            try:
                asyncio.run(_run_detached_async_main())
            except asyncio.CancelledError:
                if not sigterm_received:
                    raise
            if sigterm_received:
                logging.getLogger(__name__).info(
                    "Detached application shutdown requested by SIGTERM"
                )
        else:
            asyncio.run(async_main())
    except KeyboardInterrupt:
        pass
    finally:
        if detached_runtime and previous_sigterm is not None:
            signal_module.signal(signal_module.SIGTERM, previous_sigterm)


def _wait_for_detached_child_startup(read_fd: int, child_pid: int) -> str | None:
    """Wait for the forked child to report successful startup or its refusal."""
    from kollabor.daemon import wait_for_detached_startup

    return wait_for_detached_startup(read_fd, child_pid)


def _block_kollab_terminal_spawn_enabled() -> bool:
    """Return whether tools.block_kollab_terminal_spawn is on in the user config.

    Agent terminals may launch Kollab by default; any failure to read the
    setting keeps that default.
    """
    try:
        from kollabor_config import ConfigService
        from kollabor_config.config_utils import get_config_directory

        config = ConfigService(
            get_config_directory() / "config.json", None, fast_mode=True
        )
        return config.get("tools.block_kollab_terminal_spawn", False) is True
    except Exception:
        return False


def _is_tool_shell_agent_launch(argv: list[str]) -> bool:
    """Return whether a marked tool child is trying to launch an agent.

    Only applies when the owner opted in with tools.block_kollab_terminal_spawn.
    """
    if not any(
        marker in os.environ for marker in ("KOLLAB_TOOL_SHELL", "KOLLAB_AGENT_PID")
    ):
        return False

    if _is_agent_launch_argv(argv) and _block_kollab_terminal_spawn_enabled():
        return True
    return False


def _is_agent_launch_argv(argv: list[str]) -> bool:
    """Return whether argv selects an agent launch (-a/--agent or -d/--detached)."""
    for argument in argv[1:]:
        if argument == "--":
            break
        option = argument.split("=", 1)[0]
        if option in {"-a", "-d"} or (
            option.startswith("--")
            and ("--agent".startswith(option) or (option.startswith("--det") and "--detached".startswith(option)))
        ):
            return True
        if argument.startswith("-a") and not argument.startswith("--"):
            return True
    return False


def _cli_main() -> None:
    """Run the synchronous CLI entry point."""
    if sys.argv[1:2] == ["plugin"]:
        from kollabor_plugins.cli import main as plugin_main

        try:
            result = plugin_main(sys.argv[2:])
        except (ValueError, OSError) as exc:
            sys.stderr.write(f"plugin: {exc}\n")
            raise SystemExit(1) from None
        if result:
            raise SystemExit(result)
        return
    if _is_tool_shell_agent_launch(sys.argv):
        sys.stderr.write(
            "error: nested --agent launches are blocked in tool/agent contexts "
            "because tools.block_kollab_terminal_spawn is on; use hub_spawn "
            "instead or turn the setting off.\n"
        )
        raise SystemExit(2)

    _update_before_launch()

    # --detached: unless already detached by a supervisor, fork into a fully
    # detached daemon process.
    # Shell backgrounding (&) doesn't work because zsh suspends
    # processes that touch the TTY (SIGTTOU). Instead, we fork,
    # create a new session (setsid), redirect all fds, and let
    # the parent exit immediately. The child runs headless.
    detached_runtime = False
    if "--detached" in sys.argv or "-d" in sys.argv:
        import os

        from kollabor.daemon import (
            DETACHED_CHILD_ENV,
            SERVICE_ENV,
            SERVICE_PID_ENV,
            exec_detached_child,
            spawn_detached_child,
        )

        if os.environ.pop(DETACHED_CHILD_ENV, "") == "1":
            # Already detached before cli_main; do not create another process
            # so the supervisor's Popen continues to refer to this agent.
            detached_runtime = True
        elif os.environ.pop(SERVICE_ENV, "") == "1":
            detached_runtime = True
            # `kollab service`: systemd or launchd owns this process, so it
            # stays in the foreground (no fork, no setsid) and keeps stderr
            # for the manager's log.
            os.environ[SERVICE_PID_ENV] = str(os.getpid())
            devnull = os.open(os.devnull, os.O_RDWR)
            os.dup2(devnull, 0)  # stdin
            os.dup2(devnull, 1)  # stdout
            os.close(devnull)
        elif os.name == "nt":
            # Windows has no fork: a detached copy starts with DETACHED_CHILD_ENV set
            # and takes the first branch above (#268).
            from kollabor.daemon import (
                DaemonExited,
                wait_for_detached_startup,
            )

            child = spawn_detached_child(sys.argv, wait_for_startup=True)
            try:
                startup_error = wait_for_detached_startup(
                    child.stderr.fileno(), child.pid, child_process=child
                )
            except DaemonExited as exc:
                if exc.exit_code == 0:
                    print(
                        f"[detached] child {child.pid} exited before reporting ready (status 0)",
                        file=sys.stderr,
                    )
                    sys.exit(1)
                print(
                    f"detached child {child.pid} exited before startup (status {exc.exit_code})",
                    file=sys.stderr,
                )
                sys.exit(exc.exit_code or 1)
            except TimeoutError as exc:
                print(f"detached startup failed: {exc}", file=sys.stderr)
                sys.exit(1)
            finally:
                child.stderr.close()
            if startup_error:
                print(f"detached startup failed: {startup_error}", file=sys.stderr)
                sys.exit(1)
            sys.stdout.write(f"[detached] pid {child.pid}\n")
            sys.stdout.flush()
            sys.exit(0)
        else:
            from kollabor.daemon import (
                DETACHED_READY_FD_ENV,
                DaemonExited,
            )

            read_fd, write_fd = os.pipe()
            os.set_inheritable(write_fd, True)
            pid = os.fork()
            if pid > 0:
                # Parent waits until startup succeeds or the child refuses/exits.
                os.close(write_fd)
                try:
                    startup_error = _wait_for_detached_child_startup(read_fd, pid)
                except DaemonExited as exc:
                    if exc.exit_code == 0:
                        print(
                            f"[detached] child {pid} exited before reporting ready (status 0)",
                            file=sys.stderr,
                        )
                        sys.exit(1)
                    print(
                        f"detached child {pid} exited before startup (status {exc.exit_code})",
                        file=sys.stderr,
                    )
                    sys.exit(exc.exit_code)
                except TimeoutError as exc:
                    print(f"detached startup failed: {exc}", file=sys.stderr)
                    sys.exit(1)
                finally:
                    os.close(read_fd)
                if startup_error:
                    print(f"detached startup failed: {startup_error}", file=sys.stderr)
                    sys.exit(1)
                sys.stdout.write(f"[detached] pid {pid}\n")
                sys.stdout.flush()
                sys.exit(0)

            # Child: new session, detach from terminal
            os.close(read_fd)
            os.environ[DETACHED_READY_FD_ENV] = str(write_fd)
            os.setsid()
            detached_runtime = True
            devnull = os.open(os.devnull, os.O_RDWR)
            os.dup2(devnull, 0)  # stdin
            os.dup2(devnull, 1)  # stdout
            os.dup2(devnull, 2)  # stderr
            os.close(devnull)
            # Never keep running Python in a forked image on macOS (ObjC
            # fork-safety abort); on exec failure carry on in-process.
            exec_detached_child(sys.argv)

    # Daemon mode (default): auto-fork daemon + connect as attach client.
    # The daemon runs headless (like --detached). The parent becomes
    # an attach client. Ctrl+Z detaches; daemon keeps running.
    # Use --no-daemon for single-process mode.
    elif _should_use_daemon():
        import json
        import os

        from kollabor.daemon import LAUNCH_ARGS_ENV, find_workspace_daemon, fork_daemon

        try:
            # A bare relaunch attaches to the workspace's live daemon; forking
            # another one doubles the agent.
            found = find_workspace_daemon(sys.argv[1:])
            daemon_pid, socket_path, service = found or (*fork_daemon(sys.argv), False)
        except RuntimeError as e:
            # Exit status 2 is a rejected argument (an unknown --llm); the
            # in-process run below prints that error itself, so stay quiet.
            if getattr(e, "exit_code", None) != 2:
                print(f"daemon startup failed: {e}", file=sys.stderr)
                print("falling back to single-process mode", file=sys.stderr)
            # Fall through to normal async_main()
        else:
            # Parent: re-enter the CLI as a lightweight attach client.
            # Client only needs --attach <identity>. All other args
            # (--agent, --llm, query text) already went to the daemon.
            identity = os.path.basename(socket_path).replace(".sock", "")
            os.environ[LAUNCH_ARGS_ENV] = json.dumps(sys.argv[1:])
            # Attach to the socket in hand. Looking the name up again can land
            # before the new daemon's presence record lists its socket, and
            # ends in "agent 'koordinator' not found" (2026-10-04, 2026-10-09).
            os.environ["KOLLAB_ATTACH_SOCKET"] = socket_path
            sys.argv = [sys.argv[0], "--attach", identity]

            # Store daemon PID so cleanup knows to kill it on ctrl+c. A
            # service daemon belongs to systemd/launchd: closing this window
            # leaves it running.
            if not service:
                os.environ["KOLLAB_DAEMON_PID"] = str(daemon_pid)

            try:
                asyncio.run(async_main())
            except KeyboardInterrupt:
                pass
            finally:
                # Owner process: kill the daemon on exit (ctrl+c).
                # Ctrl+Z sets _attach_detaching which clears the env var
                # before we get here, so daemon survives detach.
                _kill_owned_daemon()
            return

    try:
        _run_async_main_with_sigterm_cleanup(detached_runtime)
    except SystemExit as exc:
        from kollabor.daemon import report_detached_startup

        report_detached_startup(
            ready=False, reason=f"child exited with status {exc.code} before startup"
        )
        raise
    except Exception as e:
        from kollabor.daemon import report_detached_startup

        report_detached_startup(ready=False, reason=str(e) or type(e).__name__)
        # Some detached launches redirect stdout; try the current stream anyway.
        try:
            print(f"\n\nFatal error: {e}")
        except Exception:
            pass
        sys.exit(1)


def cli_main() -> None:
    """Run the CLI, protecting JSON stdout from startup and cleanup output."""
    if "--json" not in sys.argv[1:] or any(arg in sys.argv[1:] for arg in ("-h", "--help")):
        _cli_main()
        return

    import contextlib
    import io

    output = io.StringIO()
    diagnostics = io.StringIO()
    code = 0
    failure = None
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(diagnostics):
        try:
            _cli_main()
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
        except Exception as exc:
            code = 1
            failure = str(exc) or type(exc).__name__
    diagnostic = diagnostics.getvalue()
    if diagnostic:
        sys.stderr.write(diagnostic)
    result = None
    for line in reversed(output.getvalue().splitlines()):
        try:
            candidate = json.loads(line)
        except ValueError:
            continue
        fields = {"status", "result", "usage", "tool_calls", "session", "error"}
        if isinstance(candidate, dict) and fields <= candidate.keys():
            result = candidate
            break
    if result is None:
        result = {
            "result": "", "status": "error",
            "error": failure or diagnostic.strip() or "Pipe run did not produce a result",
            "tool_calls": [],
            "usage": {"input_tokens": None, "output_tokens": None, "cost_usd": None},
            "session": None,
        }
    elif failure or (code and result["status"] == "finished"):
        result["status"] = "error"
        result["error"] = failure or diagnostic.strip() or f"Pipe run exited with status {code}"
    # docs/specs/pipe-json-result.md: an error status always exits 1.
    if result["status"] == "error":
        code = 1
    print(json.dumps(result))
    if code:
        raise SystemExit(code)
