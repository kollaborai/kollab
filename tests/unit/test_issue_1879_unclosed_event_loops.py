"""Unit tests close every event loop they create (#1879).

A selector loop holds its wake-up socket pair in a reference cycle, so an unclosed loop
is freed by the garbage collector at some later moment, inside whichever test happens to
be running. If that test turns warnings into errors, it fails for a leak it did not make.
"""

from __future__ import annotations

import ast
from pathlib import Path

UNIT = Path(__file__).parent


def _creates_loop(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    target = node.func
    return (target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")) == "new_event_loop"


def _same_target(left: ast.expr, right: ast.expr) -> bool:
    if isinstance(left, ast.Name) and isinstance(right, ast.Name):
        return left.id == right.id
    return (
        isinstance(left, ast.Attribute)
        and isinstance(right, ast.Attribute)
        and left.attr == right.attr
        and _same_target(left.value, right.value)
    )


def _closes(
    scope: ast.AST,
    targets: list[ast.expr],
    created: ast.Call,
    creator: ast.AST,
) -> bool:
    def position(node: ast.AST) -> tuple[int, int]:
        return (getattr(node, "lineno", -1), getattr(node, "col_offset", -1))

    def end_position(node: ast.AST) -> tuple[int, int]:
        return (
            getattr(node, "end_lineno", getattr(node, "lineno", -1)),
            getattr(node, "end_col_offset", getattr(node, "col_offset", -1)),
        )

    def reassigned_between(
        root: ast.AST,
        target: ast.expr,
        after: tuple[int, int],
        before: tuple[int, int] | None,
    ) -> bool:
        def contains_reassignment(node: ast.AST) -> bool:
            if node is not root and isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
                return False
            if isinstance(node, ast.If):
                if contains_reassignment(node.test):
                    return True
                if isinstance(node.test, ast.Constant):
                    branch = node.body if bool(node.test.value) else node.orelse
                    return any(contains_reassignment(child) for child in branch)
            if isinstance(node, ast.Assign | ast.AnnAssign):
                value = node.value
                assigned = node.targets if isinstance(node, ast.Assign) else [node.target]
                if (
                    position(node) > after
                    and (before is None or position(node) < before)
                    and not (value is not None and _same_target(value, target))
                    and any(_same_target(item, target) for item in assigned)
                ):
                    return True
            return any(contains_reassignment(child) for child in ast.iter_child_nodes(node))

        return contains_reassignment(root)

    def always_exits(statement: ast.stmt) -> bool:
        if isinstance(statement, ast.Return | ast.Raise | ast.Break | ast.Continue):
            return True
        if not isinstance(statement, ast.If):
            return False
        if isinstance(statement.test, ast.Constant):
            branch = statement.body if bool(statement.test.value) else statement.orelse
            return any(always_exits(child) for child in branch)
        return bool(statement.orelse) and any(
            always_exits(child) for child in statement.body
        ) and any(always_exits(child) for child in statement.orelse)

    def contains_reachable_sequence(statements: list[ast.stmt], root: ast.AST) -> bool:
        for statement in statements:
            if contains_reachable_close(statement, root):
                return True
            if always_exits(statement):
                break
        return False

    def contains_reachable_close(node: ast.AST, root: ast.AST) -> bool:
        if node is not root and isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            return False
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "close"
            and any(_same_target(node.func.value, target) for target in targets)
            and (root is not creator or position(node) > end_position(created))
        ):
            close_position = position(node)
            return any(
                not (
                    reassigned_between(
                        creator,
                        target,
                        end_position(created),
                        close_position if root is creator else None,
                    )
                    or (
                        root is not creator
                        and reassigned_between(root, target, (-1, -1), close_position)
                    )
                )
                for target in targets
                if _same_target(node.func.value, target)
            )
        if isinstance(node, ast.If):
            if contains_reachable_close(node.test, root):
                return True
            if isinstance(node.test, ast.Constant):
                branch = node.body if bool(node.test.value) else node.orelse
                return contains_reachable_sequence(branch, root)
            return contains_reachable_sequence(node.body, root) and contains_reachable_sequence(
                node.orelse, root
            )
        for _, value in ast.iter_fields(node):
            if isinstance(value, list):
                if value and all(isinstance(child, ast.stmt) for child in value):
                    if contains_reachable_sequence(value, root):
                        return True
                else:
                    for child in value:
                        if isinstance(child, ast.AST) and contains_reachable_close(child, root):
                            return True
            elif isinstance(value, ast.AST) and contains_reachable_close(value, root):
                return True
        return False

    if isinstance(scope, ast.ClassDef):
        # Fixture setup and teardown are separate methods, so inspect each method body
        # as an entry point while ignoring callbacks nested inside those methods.
        roots = [scope, *(child for child in scope.body if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef))]
        return any(contains_reachable_close(root, root) for root in roots)
    return contains_reachable_close(scope, scope)


def _unclosed(tree: ast.Module) -> list[int]:
    """Line of each loop made where its own function, or that function's class, never calls close()."""
    lines: list[int] = []

    def visit(scope: ast.AST, owners: list[ast.AST]) -> None:
        for child in ast.iter_child_nodes(scope):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                visit(child, [*owners, child])
                continue
            for node in ast.walk(child):
                if not _creates_loop(node):
                    continue
                # Match the close receiver to the value that holds this loop.
                targets = [
                    target
                    for parent in ast.walk(child)
                    if isinstance(parent, ast.Assign | ast.AnnAssign) and parent.value is node
                    for target in (parent.targets if isinstance(parent, ast.Assign) else [parent.target])
                    if isinstance(target, ast.Name | ast.Attribute)
                ]
                held = bool(targets)
                # a function may leave closing to its class (setUp and tearDown)
                if owners:
                    owner_closes = any(
                        _closes(owner, targets, node, owners[-1]) for owner in owners[-2:]
                    )
                else:
                    owner_closes = _closes(tree, targets, node, tree)
                if not held or not owner_closes:
                    lines.append(node.lineno)

    visit(tree, [])
    return lines


def test_every_event_loop_a_unit_test_creates_is_closed():
    offenders = []
    for path in sorted(UNIT.rglob("*.py")):
        if path == Path(__file__):
            continue
        for line in _unclosed(ast.parse(path.read_text(encoding="utf-8"))):
            offenders.append(f"{path.relative_to(UNIT)}:{line}")
    assert offenders == [], "event loops created and never closed:\n" + "\n".join(offenders)


def test_the_check_tells_a_closed_loop_from_an_unclosed_one():
    head = "import asyncio\ndef run(c):\n"
    closed = head + (
        "    loop = asyncio.new_event_loop()\n    try:\n        return loop.run_until_complete(c)\n"
        "    finally:\n        loop.close()\n"
    )
    left_open = head + "    loop = asyncio.new_event_loop()\n    return loop.run_until_complete(c)\n"
    unrelated_close = head + (
        "    loop = asyncio.new_event_loop()\n    unrelated_socket.close()\n"
    )
    unnamed = head + "    return asyncio.new_event_loop().run_until_complete(c)\n"
    by_class = (
        "import asyncio\nclass T:\n    def setUp(self):\n        self.loop = asyncio.new_event_loop()\n"
        "    def tearDown(self):\n        self.loop.close()\n"
    )
    unreachable_close = (
        "import asyncio\ndef run():\n    loop = asyncio.new_event_loop()\n"
        "    if False:\n        loop.close()\n"
    )
    deferred_close = (
        "import asyncio\ndef run(c):\n    loop = asyncio.new_event_loop()\n"
        "    def cleanup():\n        loop.close()\n"
        "    return loop.run_until_complete(c)\n"
    )
    assert _unclosed(ast.parse(closed)) == []
    assert _unclosed(ast.parse(by_class)) == []
    assert _unclosed(ast.parse(left_open)) == [3]
    assert _unclosed(ast.parse(unrelated_close)) == [3]
    assert _unclosed(ast.parse(unnamed)) == [3]
    assert _unclosed(ast.parse(unreachable_close)) == [3]
    assert _unclosed(ast.parse(deferred_close)) == [3]


def test_rebinding_a_loop_target_does_not_hide_an_unclosed_loop():
    rebound = (
        "import asyncio\ndef run():\n"
        "    loop = asyncio.new_event_loop()\n"
        "    loop = asyncio.new_event_loop()\n"
        "    loop.close()\n"
    )
    assert _unclosed(ast.parse(rebound)) == [3]


def test_conditional_close_does_not_hide_a_leaked_loop():
    conditional_close = (
        "import asyncio\ndef run(should_close):\n"
        "    loop = asyncio.new_event_loop()\n"
        "    if should_close:\n"
        "        loop.close()\n"
        "    return loop\n"
    )
    assert _unclosed(ast.parse(conditional_close)) == [3]
