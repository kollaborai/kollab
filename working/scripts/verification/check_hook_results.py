"""Prevent #1151. The phase envelope returned by the event bus is not its input payload."""

import argparse
import ast
import subprocess
from pathlib import Path

SOURCES = ("plugins/*.py", "kollabor/*.py", "packages/*/src/*.py")


def check(source: bytes, path: str) -> list[str]:
    errors = []
    for node in ast.walk(ast.parse(source, filename=path)):
        if not isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            continue
        if not isinstance(node.value, ast.Await):
            continue
        call = node.value.value
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
            continue
        if call.func.attr != "emit_with_hooks":
            continue
        data = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "data"), None)
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if isinstance(data, ast.Name) and any(isinstance(t, ast.Name) and t.id == data.id for t in targets):
            errors.append(
                f"{path}:{node.lineno}: preserve {data.id}. Assign the hook result to a separate name "
                "and read the phase's final_data and cancellation status."
            )
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", help="inspect tracked blobs at a revision instead of the working tree")
    args = parser.parse_args()
    ref = [args.ref] if args.ref else []
    paths = subprocess.check_output(["git", "grep", "-lz", "emit_with_hooks", *ref, "--", *SOURCES])
    errors = []
    for name in paths.decode().split("\0"):
        if name:
            source = subprocess.check_output(["git", "show", name]) if ref else Path(name).read_bytes()
            errors.extend(check(source, name))
    if errors:
        raise SystemExit("\n".join(errors))


if __name__ == "__main__":
    main()
