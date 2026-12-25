"""#3268: no text that can reach the web UI tells the person to install something with a command."""

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# Add Provider shows this one until #3497 gives OpenCode an Install button. That fix removes it here too.
KNOWN = {"npm install -g @opencode/cli"}
COMMAND = re.compile(
    r"\b(brew|apt|apt-get|dnf|yum|pacman|port|winget|choco|scoop|pip3?|pipx|uv|npm|cargo) install\b"
)


def python_texts(path):
    """Every text in a Python file that code can show, so not its docstrings and comments."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docs
    ]


def test_engine_and_voice_messages_name_no_install_command():
    files = [
        *(REPO / "packages/kollabor-engine/src").rglob("*.py"),
        *(REPO / "packages/kollabor-voice/src").rglob("*.py"),
    ]
    assert len(files) > 50
    assert {
        text for path in files for text in python_texts(path) if COMMAND.search(text)
    } == KNOWN


def test_web_pages_name_no_install_command():
    source = REPO / "packages/kollabor-webui/frontend/src"
    files = [
        path for path in source.rglob("*") if path.suffix in {".ts", ".tsx", ".json"}
    ]
    assert len(files) > 100
    found = []
    for path in files:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if COMMAND.search(line) and not line.lstrip().startswith(
                ("//", "*", "/*", "{/*")
            ):
                found.append(f"{path.relative_to(REPO)}:{number}: {line.strip()}")
    assert found == []
