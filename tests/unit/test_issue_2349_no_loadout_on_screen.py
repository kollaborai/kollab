"""Keep internal Profile implementation names out of user-facing Python prose."""

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST: dict[str, str] = {}


def _is_user_visible_text(text: str) -> bool:
    return "loadout" in text.lower() and (
        any(character.isspace() for character in text) or text in {"Loadout", "Loadouts"}
    )


class _VisibleStringVisitor(ast.NodeVisitor):
    def __init__(self, source: str, allowed: set[str]) -> None:
        self.source = source
        self.allowed = allowed
        self.hits: list[tuple[int, str]] = []

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id in {"logger", "logging"}
        ):
            return
        self.generic_visit(node)

    def visit_Expr(self, node: ast.Expr) -> None:
        # Module, class, and function docstrings are documentation, not UI.
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and _is_user_visible_text(node.value):
            if node.value not in self.allowed:
                self.hits.append((node.lineno, node.value))


def test_python_has_no_user_visible_loadout_text() -> None:
    hits: list[str] = []
    paths = [ROOT / "kollabor", ROOT / "plugins", ROOT / "packages/kollabor-tui/src"]
    for directory in paths:
        for path in sorted(directory.rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
            visitor = _VisibleStringVisitor(source, set(ALLOWLIST))
            visitor.visit(tree)
            hits.extend(
                f"{path.relative_to(ROOT)}:{line}: {text}"
                for line, text in visitor.hits
            )

    assert not hits, "User-visible loadout text found:\n" + "\n".join(hits)
