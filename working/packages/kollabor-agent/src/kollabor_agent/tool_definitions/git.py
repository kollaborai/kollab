"""Structured read-only repository inspection."""

from ..tool_definition import ToolDefinition, ToolParameter
from ..tool_registry import get_registry

git_tool = ToolDefinition(
    name="git",
    description="Inspect the current repository using a fixed read-only Git action.",
    category="file_ops",
    risk_level="low",
    xml_tag="git",
    xml_form="nested",
    parameters=[ToolParameter(name="action", type="string", required=True,
                              enum=["status", "log", "diff", "show"],
                              description="Read-only action to run in the workspace repository.")],
    examples=["<git><action>status</action></git>"],
    notes="No options or paths are accepted. Git writes and arbitrary commands require terminal access.",
    result_format="Git output, or an error if the action cannot run.",
)


def register_all():
    """Register the Git tool."""
    get_registry().register(git_tool)


register_all()
