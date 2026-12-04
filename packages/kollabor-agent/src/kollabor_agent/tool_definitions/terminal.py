"""Terminal tool definitions.

All terminal tools: foreground execution, background subprocess sessions,
and session management commands.
"""

from ..tool_definition import ToolDefinition, ToolParameter
from ..tool_registry import get_registry

terminal_tool = ToolDefinition(
    name="terminal",
    description=(
        "Execute a terminal/shell command and return the output."
    ),
    category="terminal",
    risk_level="high",
    requires_permission=True,
    xml_tag="terminal",
    xml_form="mixed",
    xml_body_param="command",
    xml_attributes=["background", "name", "timeout", "cwd"],
    parameters=[
        ToolParameter(
            name="command",
            type="string",
            description="Shell command to execute",
            required=True,
        ),
        ToolParameter(
            name="background",
            type="boolean",
            description=(
                "Run as a persistent subprocess session (default: false)"
            ),
            required=False,
            default=False,
        ),
        ToolParameter(
            name="name",
            type="string",
            description=(
                "Session name when background is true. Used by "
                "terminal-status, terminal-output, terminal-send, terminal-kill."
            ),
            required=False,
        ),
        ToolParameter(
            name="timeout",
            type="string",
            description=(
                "Execution limit (30s, 5m, 1h). Foreground requests may not "
                "exceed the configured limit; background values auto-kill."
            ),
            required=False,
        ),
        ToolParameter(
            name="cwd",
            type="string",
            description="Working directory for the command.",
            required=False,
        ),
    ],
    examples=[
        "<terminal>git status</terminal>",
        "<terminal>python -m pytest tests/</terminal>",
        '<terminal background="true" name="dev">npm run dev</terminal>',
        '<terminal background="true" name="build" timeout="10m">npm run build</terminal>',
    ],
    result_format=(
        "On success: command stdout (raw). On non-zero exit: "
        "'Exit code N: <stderr>'."
    ),
    error_modes=[
        "Exit code <N>: <stderr>",
        "Command timed out after <N> seconds",
        "Invalid terminal timeout",
        "Terminal timeout exceeds the configured limit",
        "Permission denied",
    ],
    notes=(
        "Background sessions run as persistent subprocesses and "
        "persist across turns. Use terminal-status, terminal-output, "
        "terminal-send, terminal-kill to manage them. Foreground commands use "
        "the configured terminal timeout when timeout is omitted. Requested "
        "foreground values may shorten but not exceed it; voice calls may use "
        "a stricter limit. Background sessions have no automatic timeout "
        "unless one is set. Use file-find for workspace filename discovery. "
        "Agent terminal commands run in an OS sandbox with writes limited to "
        "the run folder and network disabled by default. Session input is "
        "accepted only for sandboxed agent sessions."
    ),
    safety_features=[
        "background sessions run as subprocesses with auto-kill timeouts",
        "foreground commands enforce a requested timeout within the configured limit",
    ],
    key_rules=[
        "use file-find for filename searches inside the workspace; ask before searching another folder",
        "use background=true for dev servers, build scripts, and long-running processes",
        "use foreground (default) for git, pytest, pip, and quick commands",
        "user can view live sessions with /terminal view <name>",
    ],
)

terminal_read_tool = ToolDefinition(
    name="terminal-read",
    description=(
        "Run a read-only terminal command. Only commands accepted by the read-only "
        "command policy are executed; writes and unsupported shell syntax are refused."
    ),
    category="terminal",
    risk_level="low",
    requires_permission=False,
    parameters=[
        ToolParameter(
            name="command",
            type="string",
            description="Read-only command to run, such as git log --oneline -1",
            required=True,
        ),
        ToolParameter(
            name="cwd",
            type="string",
            description="Working directory inside the project.",
            required=False,
        ),
    ],
    examples=[
        "terminal-read(command='git log --oneline -1')",
        "terminal-read(command='rg TODO .')",
    ],
    result_format="On success: command stdout. On refusal: the reason the command is not allowed.",
    error_modes=["Read-only command refused", "Command timed out"],
    safety_features=[
        "uses the voice read-only command classifier",
        "executes parsed argv without a shell",
    ],
)

github_read_tool = ToolDefinition(
    name="github-read",
    description=(
        "Run an allowlisted, read-only GitHub CLI command with the owner's gh "
        "login, outside the agent shell."
    ),
    category="terminal",
    risk_level="low",
    requires_permission=False,
    xml_tag="github-read",
    xml_form="mixed",
    xml_body_param="command",
    xml_attributes=["repo"],
    parameters=[
        ToolParameter(
            name="command",
            type="string",
            description=(
                "gh arguments without the leading gh, such as pr list or issue view 42."
            ),
            required=True,
        ),
        ToolParameter(
            name="repo",
            type="string",
            description="Optional repository selector, such as owner/repository.",
            required=False,
        ),
    ],
    examples=[
        "<github-read>pr list --state open</github-read>",
        '<github-read repo="owner/repository">issue view 42</github-read>',
        'github-read(command="api repos/owner/repository/issues", repo="owner/repository")',
    ],
    result_format=(
        "On success: GitHub CLI output. On refusal: the reason the command is not allowed."
    ),
    error_modes=["GitHub read refused", "GitHub CLI unavailable", "GitHub auth required"],
    safety_features=[
        "allows only read-only GitHub commands and GET API requests",
        "parses argv without a shell and runs gh outside the agent shell",
        "caps output and command runtime",
    ],
)

terminal_status = ToolDefinition(
    name="terminal-status",
    description="List or check status of background terminal sessions.",
    category="terminal",
    risk_level="low",
    requires_permission=False,
    xml_tag="terminal-status",
    xml_form="body",
    xml_body_param="name",
    parameters=[
        ToolParameter(
            name="name",
            type="string",
            description=(
                "Session name to check, or '*' to list all sessions"
            ),
            required=True,
        ),
    ],
    examples=[
        "<terminal-status>*</terminal-status>",
        "<terminal-status>dev</terminal-status>",
    ],
    result_format="Status of matching session(s).",
)

terminal_output = ToolDefinition(
    name="terminal-output",
    description="Capture recent output from a background terminal session.",
    category="terminal",
    risk_level="low",
    requires_permission=False,
    xml_tag="terminal-output",
    xml_form="mixed",
    xml_body_param="name",
    xml_attributes=["lines"],
    parameters=[
        ToolParameter(
            name="name",
            type="string",
            description="Session name to capture output from",
            required=True,
        ),
        ToolParameter(
            name="lines",
            type="integer",
            description="Number of recent lines to capture (default: 50)",
            required=False,
            default=50,
        ),
    ],
    examples=[
        "<terminal-output>dev</terminal-output>",
        '<terminal-output lines="100">dev</terminal-output>',
    ],
    result_format="Recent output from the session.",
)

terminal_send = ToolDefinition(
    name="terminal-send",
    description="Send one line of input to an existing background terminal session.",
    category="terminal",
    risk_level="high",
    requires_permission=True,
    xml_tag="terminal-send",
    xml_form="nested",
    parameters=[
        ToolParameter(
            name="session_name",
            type="string",
            description="Name of the existing background terminal session",
            required=True,
        ),
        ToolParameter(
            name="text",
            type="string",
            description="Line to write to the session's standard input",
            required=True,
        ),
    ],
    examples=[
        "<terminal-send><session_name>dev</session_name><text>y</text></terminal-send>",
    ],
    result_format="Confirmation that the input was sent to the session.",
    notes="A newline is appended to the input. Sending input requires permission.",
)

terminal_kill = ToolDefinition(
    name="terminal-kill",
    description="Kill a background terminal session or all sessions.",
    category="terminal",
    risk_level="medium",
    requires_permission=False,
    xml_tag="terminal-kill",
    xml_form="body",
    xml_body_param="name",
    parameters=[
        ToolParameter(
            name="name",
            type="string",
            description="Session name to kill, or '*' to kill all",
            required=True,
        ),
    ],
    examples=[
        "<terminal-kill>dev</terminal-kill>",
        "<terminal-kill>*</terminal-kill>",
    ],
    result_format="Confirmation that session(s) were killed.",
)


def register_all():
    """Register all terminal tool definitions."""
    registry = get_registry()
    registry.register(terminal_tool)
    registry.register(terminal_read_tool)
    registry.register(github_read_tool)
    registry.register(terminal_status)
    registry.register(terminal_output)
    registry.register(terminal_send)
    registry.register(terminal_kill)


# Auto-register on import
register_all()
