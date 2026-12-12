"""Keep internal Profile implementation names out of user-facing Python prose."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST = {
    "scope must be session or loadout": "The API validation message names the protocol scope value.",
}


def test_standalone_lowercase_loadout_is_user_visible() -> None:
    assert _is_user_visible_text("loadout")


def _is_user_visible_text(text: str) -> bool:
    return "loadout" in text.lower() and (
        any(character.isspace() for character in text) or text in {"Loadout", "Loadouts"}
    )


class _VisibleStringVisitor(ast.NodeVisitor):
    def __init__(self, allowed: set[str]) -> None:
        self.allowed = allowed
        self.hits: list[tuple[int, str]] = []

    def _visit_body(self, body: list[ast.stmt]) -> None:
        if body and isinstance(body[0], ast.Expr):
            value = body[0].value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                for statement in body[1:]:
                    self.visit(statement)
                return
        for statement in body:
            self.visit(statement)

    def visit_Module(self, node: ast.Module) -> None:
        self._visit_body(node.body)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for decorator in node.decorator_list:
            self.visit(decorator)
        for type_param in getattr(node, "type_params", []):
            self.visit(type_param)
        for base in node.bases:
            self.visit(base)
        for keyword in node.keywords:
            self.visit(keyword.value)
        self._visit_body(node.body)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        for decorator in node.decorator_list:
            self.visit(decorator)
        self.visit(node.args)
        if node.returns is not None:
            self.visit(node.returns)
        for type_param in getattr(node, "type_params", []):
            self.visit(type_param)
        self._visit_body(node.body)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id in {"logger", "logging"}
        ):
            return
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and _is_user_visible_text(node.value):
            if node.value not in self.allowed:
                self.hits.append((node.lineno, node.value))


def test_python_has_no_user_visible_loadout_text() -> None:
    hits: list[str] = []
    paths = [ROOT / "kollabor", ROOT / "plugins", *sorted((ROOT / "packages").glob("*/src"))]
    for directory in paths:
        for path in sorted(directory.rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            if "loadout" not in source.lower():
                continue
            tree = ast.parse(source, filename=str(path))
            visitor = _VisibleStringVisitor(set(ALLOWLIST))
            visitor.visit(tree)
            hits.extend(
                f"{path.relative_to(ROOT)}:{line}: {text}"
                for line, text in visitor.hits
            )

    assert not hits, "User-visible loadout text found:\n" + "\n".join(hits)
