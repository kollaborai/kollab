"""Keep internal Profile implementation names out of user-facing Python prose."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST = {
    "scope must be session or loadout": "The API validation message names the protocol scope value.",
}


def _is_user_visible_text(text: str) -> bool:
    if "loadout" not in text.lower():
        return False
    if any(character.isspace() for character in text):
        return True
    if text.startswith("/"):
        return False
    return bool(re.fullmatch(r"\W*loadouts?\W*", text, re.IGNORECASE))


class _VisibleStringVisitor(ast.NodeVisitor):
    def __init__(self, allowed: set[str]) -> None:
        self.allowed = allowed
        self.hits: list[tuple[int, str]] = []
        self.parents: dict[ast.AST, ast.AST] = {}
        self._parent: ast.AST | None = None

    def visit(self, node: ast.AST) -> None:
        if self._parent is not None:
            self.parents[node] = self._parent
        previous = self._parent
        self._parent = node
        super().visit(node)
        self._parent = previous

    def _is_internal_single_word(self, node: ast.Constant) -> bool:
        if not isinstance(node.value, str) or node.value.lower() not in {"loadout", "loadouts"}:
            return False
        parent = self.parents.get(node)
        if isinstance(parent, (ast.Compare, ast.Set, ast.Subscript)):
            return True
        if isinstance(parent, ast.Dict) and node in parent.keys:
            return True
        if isinstance(parent, ast.Call):
            function = parent.func
            if isinstance(function, ast.Attribute) and function.attr == "get":
                return True
        if isinstance(parent, ast.Tuple):
            grandparent = self.parents.get(parent)
            if isinstance(grandparent, (ast.For, ast.AsyncFor, ast.Return)):
                return True
        if isinstance(parent, ast.List):
            keyword = self.parents.get(parent)
            call = self.parents.get(keyword) if keyword is not None else None
            if isinstance(keyword, ast.keyword) and keyword.arg == "tags" and isinstance(call, ast.Call):
                return True
        return False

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
            if node.value not in self.allowed and not self._is_internal_single_word(node):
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


def test_standalone_lowercase_label_is_user_visible() -> None:
    assert _is_user_visible_text("loadout")
