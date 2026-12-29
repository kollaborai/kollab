"""Select fast, conservative pytest tiers from changed files and project history."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

if __package__:
    from . import pr_blast_radius as blast
else:
    import pr_blast_radius as blast

_HISTORY_SCHEMA = 1
_GRAPH_CACHE_SCHEMA = 4
_GRAPH_CACHE_NAME = "fast-test-tier-import-graph-v1.json"
_DEFAULT_HISTORY = Path("docs/testing/fast-tier-history.json")
_ISSUE_REFERENCE = re.compile(r"#(\d+)")
_ISSUE_CATEGORY = re.compile(r"\b(?:flake|flaky|regression)\b", re.IGNORECASE)
_DOC_ROOTS = ("docs/", "changes/")
_DOC_FILES = {"README.md", "CHANGELOG.md", "CONTRIBUTING.md"}
_LOCAL_DEFAULT_LIMIT = 1
_LOCAL_DEFAULT_BUDGET_SECONDS = 27.0
_FULL_TEST_ROOT = "tests/unit"
_PYTEST_ENV_ALLOWLIST = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
)
_TERMINATION_GRACE_SECONDS = 0.5
_WINDOWS_TASKKILL_TIMEOUT_SECONDS = 0.5
_FINAL_DRAIN_TIMEOUT_SECONDS = 0.5
_FINAL_WAIT_TIMEOUT_SECONDS = 0.25


@dataclass(frozen=True)
class ImportGraph:
    dependencies: dict[str, set[str]]
    dependents: dict[str, set[str]]
    module_index: dict[str, str]
    module_names: dict[str, str]
    dynamic_loaders: set[str]
    unresolved_imports: dict[str, set[str]]
    errors: tuple[str, ...]
    elapsed_seconds: float
    cache_hit: bool = False
    directory_scans: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class Selection:
    tier: str
    changed_files: tuple[str, ...]
    graph_tests: tuple[str, ...]
    history_tests: tuple[str, ...]
    history_scores: dict[str, int]
    selected_tests: tuple[str, ...]
    fallback_reason: str | None
    documentation_only: bool
    analysis_seconds: float
    graph_seconds: float = 0.0
    graph_cache_hit: bool = False

    @property
    def uses_full_suite(self) -> bool:
        return self.tier == "full" or self.fallback_reason is not None


def _repo_path(root: Path, value: str) -> str:
    raw = Path(value)
    candidate = raw if raw.is_absolute() else root / raw
    resolved = candidate.resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise ValueError(f"changed path is outside the repository: {value}") from exc


def _diff_paths(output: str) -> set[str]:
    paths: set[str] = set()
    for line in output.splitlines():
        fields = line.split("\t")
        if len(fields) < 2:
            continue
        status = fields[0]
        if status.startswith(("R", "C")):
            paths.update(fields[1:3])
        else:
            paths.add(fields[-1])
    return paths


def changed_files_from_git(
    root: Path, base: str, *, deadline: float | None = None
) -> list[str]:
    """Collect committed, staged, unstaged, and untracked paths without fetching."""
    root = root.resolve()
    commands = [
        ["git", "diff", "--name-status", f"{base}...HEAD"],
        ["git", "diff", "--name-status", "HEAD"],
        ["git", "diff", "--cached", "--name-status"],
    ]
    paths: set[str] = set()
    for command in commands:
        blast._check_deadline(deadline)
        result = subprocess.run(
            command,
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=(
                None
                if deadline is None
                else max(0.0, deadline - time.perf_counter())
            ),
        )
        paths.update(_diff_paths(result.stdout))
    blast._check_deadline(deadline)
    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        timeout=(
            None if deadline is None else max(0.0, deadline - time.perf_counter())
        ),
    )
    paths.update(untracked.stdout.splitlines())
    return sorted(_repo_path(root, path) for path in paths)


def _is_unit_test(path: str) -> bool:
    pure = PurePosixPath(path)
    return (
        pure.parts[:2] == ("tests", "unit")
        and pure.suffix == ".py"
        and (pure.name.startswith("test_") or pure.name.endswith("_test.py"))
    )


def _is_shared_unit_conftest(path: str) -> bool:
    pure = PurePosixPath(path)
    return pure.name == "conftest.py" and (
        pure.parent == PurePosixPath("tests") or path.startswith("tests/unit/")
    )


def unit_test_files(root: Path) -> list[str]:
    directory = root / _FULL_TEST_ROOT
    if not directory.is_dir():
        return []
    return sorted(
        path.relative_to(root).as_posix()
        for path in directory.rglob("*.py")
        if _is_unit_test(path.relative_to(root).as_posix())
    )


def _is_documentation(path: str) -> bool:
    return path.startswith(_DOC_ROOTS) or (
        PurePosixPath(path).name in _DOC_FILES and PurePosixPath(path).suffix == ".md"
    )


def _graph_cache_path(root: Path) -> Path | None:
    cache_path = root / ".pytest_cache" / _GRAPH_CACHE_NAME
    try:
        cache_path.parent.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    return cache_path


def _atomic_write_text(path: Path, content: str) -> None:
    """Atomically replace a file using a random, exclusively-created sibling."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def _source_fingerprint(
    root: Path, paths: set[Path], *, deadline: float | None = None
) -> tuple[str, dict[str, bytes], list[str]]:
    digest = hashlib.sha256()
    contents: dict[str, bytes] = {}
    errors: list[str] = []
    for config_name in ("pyproject.toml", "pytest.ini", "setup.cfg"):
        blast._check_deadline(deadline)
        config = root / config_name
        digest.update(f"config:{config_name}".encode("utf-8"))
        if config.is_file():
            try:
                digest.update(hashlib.sha256(config.read_bytes()).digest())
            except OSError as exc:
                errors.append(f"could not read {config_name}: {exc}")
        else:
            digest.update(b"<missing>")
    for path in sorted(paths):
        blast._check_deadline(deadline)
        relative = path.relative_to(root).as_posix()
        try:
            path.resolve().relative_to(root)
        except ValueError:
            errors.append(f"Python source escapes repository root: {relative}")
            continue
        try:
            data = path.read_bytes()
        except OSError as exc:
            errors.append(f"could not read {relative}: {exc}")
            continue
        contents[relative] = data
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest(), contents, errors


def _graph_from_cache(
    path: Path | None,
    fingerprint: str,
    source_paths: set[str],
    started: float,
) -> ImportGraph | None:
    if path is None or path.is_symlink():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        if raw.get("schema_version") != _GRAPH_CACHE_SCHEMA:
            return None
        if raw.get("fingerprint") != fingerprint:
            return None
        module_names = raw["module_names"]
        module_index = raw["module_index"]
        dependencies_raw = raw["dependencies"]
        if not all(
            isinstance(value, dict)
            for value in (module_names, module_index, dependencies_raw)
        ):
            return None
        if any(
            not isinstance(source, str)
            or not isinstance(targets, list)
            or any(not isinstance(target, str) for target in targets)
            for source, targets in dependencies_raw.items()
        ):
            return None
        dependencies = {
            source: set(targets) for source, targets in dependencies_raw.items()
        }
        if set(dependencies) != set(module_names):
            return None
        if not set(dependencies).issubset(source_paths):
            return None
        if any(
            target not in source_paths
            for targets in dependencies.values()
            for target in targets
        ):
            return None
        if any(source not in source_paths for source in module_index.values()):
            return None
        dynamic_loaders = set(raw["dynamic_loaders"])
        if not dynamic_loaders.issubset(source_paths):
            return None
        directory_scans = set(raw["directory_scans"])
        if not directory_scans.issubset(source_paths):
            return None
        unresolved_imports = {
            source: set(names) for source, names in raw["unresolved_imports"].items()
        }
        if not set(unresolved_imports).issubset(source_paths):
            return None
        errors = tuple(str(error) for error in raw.get("errors", []))
    except OSError, KeyError, TypeError, ValueError, AttributeError:
        return None

    dependents: dict[str, set[str]] = defaultdict(set)
    for importer, imported in dependencies.items():
        for dependency in imported:
            dependents[dependency].add(importer)
    return ImportGraph(
        dependencies=dependencies,
        dependents=dict(dependents),
        module_index={str(name): str(source) for name, source in module_index.items()},
        module_names={str(source): str(name) for source, name in module_names.items()},
        dynamic_loaders=dynamic_loaders,
        directory_scans=directory_scans,
        unresolved_imports=unresolved_imports,
        errors=errors,
        elapsed_seconds=time.perf_counter() - started,
        cache_hit=True,
    )


def _write_graph_cache(path: Path | None, fingerprint: str, graph: ImportGraph) -> None:
    if path is None or graph.errors:
        return
    payload = {
        "schema_version": _GRAPH_CACHE_SCHEMA,
        "fingerprint": fingerprint,
        "module_index": graph.module_index,
        "module_names": graph.module_names,
        "dependencies": {
            source: sorted(targets) for source, targets in graph.dependencies.items()
        },
        "dynamic_loaders": sorted(graph.dynamic_loaders),
        "directory_scans": sorted(graph.directory_scans),
        "unresolved_imports": {
            source: sorted(names) for source, names in graph.unresolved_imports.items()
        },
        "errors": [],
    }
    try:
        _atomic_write_text(path, json.dumps(payload, sort_keys=True))
    except OSError:
        # Cache failure must never change test selection or prevent a full scan.
        pass


def _ast_walk_aliases(tree: ast.Module) -> tuple[set[str], set[str]]:
    walk_aliases: set[str] = set()
    ast_module_aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            ast_module_aliases.update(
                alias.asname or alias.name
                for alias in node.names
                if alias.name == "ast"
            )
        elif isinstance(node, ast.ImportFrom) and node.module == "ast":
            walk_aliases.update(
                alias.asname or alias.name
                for alias in node.names
                if alias.name == "walk"
            )
    return walk_aliases, ast_module_aliases


def _is_ast_walk_call(
    node: ast.Call,
    name: str,
    walk_aliases: set[str],
    ast_module_aliases: set[str],
) -> bool:
    if isinstance(node.func, ast.Name):
        return node.func.id in walk_aliases
    if not isinstance(node.func, ast.Attribute) or node.func.attr != "walk":
        return False
    root = node.func.value
    while isinstance(root, ast.Attribute):
        root = root.value
    return name == "ast.walk" or (
        isinstance(root, ast.Name) and root.id in ast_module_aliases
    )


def build_import_graph(
    root: Path, *, deadline: float | None = None
) -> ImportGraph:
    """Build a focused, content-cached graph without repo-wide path expansion."""
    started = time.perf_counter()
    root = root.resolve()
    try:
        if deadline is None:
            python_paths, package_src_roots = blast._python_sources(root)
        else:
            python_paths, package_src_roots = blast._python_sources(
                root, deadline=deadline
            )
        python_paths.update(root.glob("*.py"))
    except OSError as exc:
        return ImportGraph(
            {},
            {},
            {},
            {},
            set(),
            {},
            (f"could not scan Python sources: {exc}",),
            time.perf_counter() - started,
        )

    fingerprint, source_bytes, errors = _source_fingerprint(
        root, python_paths, deadline=deadline
    )
    cache_path = _graph_cache_path(root)
    if not errors:
        cached = _graph_from_cache(cache_path, fingerprint, set(source_bytes), started)
        if cached is not None:
            return cached

    module_index: dict[str, str] = {}
    module_names: dict[str, str] = {}
    module_info: dict[str, tuple[str, bool]] = {}
    for path in sorted(python_paths):
        blast._check_deadline(deadline)
        relative = path.relative_to(root).as_posix()
        if relative not in source_bytes:
            continue
        module_name, is_package = blast._module_name(path, root, package_src_roots)
        if not module_name:
            continue
        if module_name in module_index and module_index[module_name] != relative:
            errors.append(
                f"ambiguous Python module {module_name!r}: "
                f"{module_index[module_name]} and {relative}"
            )
            continue
        module_index[module_name] = relative
        module_names[relative] = module_name
        module_info[relative] = (module_name, is_package)

    package_index = {
        module_name: relative
        for relative, (module_name, is_package) in module_info.items()
        if is_package
    }
    dependencies: dict[str, set[str]] = {relative: set() for relative in module_info}
    dynamic_loaders: set[str] = set()
    directory_scans: set[str] = set()
    unresolved_imports: dict[str, set[str]] = {}
    for path in sorted(python_paths):
        blast._check_deadline(deadline)
        relative = path.relative_to(root).as_posix()
        module = module_info.get(relative)
        content = source_bytes.get(relative)
        if module is None or content is None:
            continue
        try:
            tree = ast.parse(content.decode("utf-8"), filename=relative)
        except (SyntaxError, UnicodeError) as exc:
            errors.append(f"could not parse {relative}: {exc}")
            continue
        dependencies[relative] = blast._python_imports(
            tree,
            module[0],
            module[1],
            module_index,
            package_index,
            unresolved=unresolved_imports.setdefault(relative, set()),
            include_dynamic_package_ancestors=True,
        )
        blast._check_deadline(deadline)
        aliases = blast._dynamic_import_aliases(tree)
        ast_walk_aliases, ast_module_aliases = _ast_walk_aliases(tree)
        for node_index, node in enumerate(ast.walk(tree)):
            if node_index % 256 == 0:
                blast._check_deadline(deadline)
            if not isinstance(node, ast.Call):
                continue
            name = blast._call_name(node, aliases) or ""
            short_name = name.rsplit(".", 1)[-1]
            if (
                short_name in blast._DYNAMIC_EXECUTION_CALLS
                or short_name == "exec_module"
            ):
                dynamic_loaders.add(relative)
                continue
            if short_name in blast._DYNAMIC_MODULE_CALLS:
                argument = blast._call_argument(
                    node, 0, {"name", "name_or_path", "mod_name"}
                )
                literal_module = blast._literal_string(argument)
                if (
                    literal_module is not None
                    and literal_module.partition(".")[0] in sys.stdlib_module_names
                ):
                    continue
                if blast._is_dynamic_load_call(
                    root, node, module_index, package_index, aliases
                ):
                    dynamic_loaders.add(relative)
                continue
            if short_name in {"spec_from_file_location", "run_path"}:
                if blast._is_dynamic_load_call(
                    root, node, module_index, package_index, aliases
                ):
                    dynamic_loaders.add(relative)
                continue
            if short_name in blast._DYNAMIC_DIRECTORY_CALLS and not _is_ast_walk_call(
                node, name, ast_walk_aliases, ast_module_aliases
            ):
                # Keep scans distinct: only changed sources/affected tests make
                # an unexpanded filesystem scan a selection uncertainty.
                directory_scans.add(relative)

    dependents: dict[str, set[str]] = defaultdict(set)
    for importer, imported in dependencies.items():
        for dependency in imported:
            dependents[dependency].add(importer)
    graph = ImportGraph(
        dependencies=dependencies,
        dependents=dict(dependents),
        module_index=module_index,
        module_names=module_names,
        dynamic_loaders=dynamic_loaders,
        directory_scans=directory_scans,
        unresolved_imports=unresolved_imports,
        errors=tuple(errors),
        elapsed_seconds=time.perf_counter() - started,
    )
    _write_graph_cache(cache_path, fingerprint, graph)
    return graph


def _reverse_reachable(graph: ImportGraph, roots: set[str]) -> set[str]:
    """Return changed nodes and every statically importing module/test."""
    reached = set(roots)
    queue = deque(roots)
    while queue:
        dependency = queue.popleft()
        for importer in graph.dependents.get(dependency, ()):
            if importer not in reached:
                reached.add(importer)
                queue.append(importer)
    return reached


def _labels(issue: dict[str, Any]) -> set[str]:
    values = issue.get("labels", [])
    return {
        str(value.get("name", "") if isinstance(value, dict) else value).casefold()
        for value in values
    }


def issue_category(issue: dict[str, Any]) -> str | None:
    """Classify issue metadata from GitHub; ignore unrelated issue history."""
    labels = _labels(issue)
    title = str(issue.get("title", ""))
    combined = " ".join((*labels, title))
    if re.search(r"\b(?:flake|flaky)\b", combined, re.IGNORECASE):
        return "flake"
    if "bug" in labels or re.search(r"\bregression\b", combined, re.IGNORECASE):
        return "regression"
    return None


def _is_unit_path(path: str) -> bool:
    return path.startswith("tests/unit/") and _is_unit_test(path)


def build_history_index(
    issues: list[dict[str, Any]],
    git_log: str,
    *,
    source_name: str = "gh issue list + git log",
) -> dict[str, Any]:
    """Link issue-classified fixes to their co-mentioned source and unit tests."""
    relevant: dict[str, dict[str, Any]] = {}
    for issue in issues:
        category = issue_category(issue)
        if category:
            relevant[str(issue["number"])] = {
                "category": category,
                "title": str(issue.get("title", "")),
                "labels": sorted(_labels(issue)),
                "sources": set(),
                "tests": set(),
                "latest_commit_time": 0,
            }

    issue_changes: dict[str, dict[str, Any]] = {
        number: {"sources": set(), "tests": set(), "latest_commit_time": 0}
        for number in relevant
    }
    for record in git_log.split("\x1e"):
        lines = [line for line in record.strip().splitlines() if line]
        if not lines or "\t" not in lines[0]:
            continue
        commit_hash, subject = lines[0].split("\t", 1)
        del commit_hash
        timestamps_match = re.match(r"^\d+\t", subject)
        timestamp = 0
        if timestamps_match:
            timestamp = int(timestamps_match.group(0).split("\t", 1)[0])
            subject = subject[timestamps_match.end() :]
        referenced = {
            number for number in _ISSUE_REFERENCE.findall(subject) if number in relevant
        }
        if not referenced:
            continue
        files = [line.strip() for line in lines[1:] if line.strip()]
        sources = {
            path
            for path in files
            if path.endswith(".py")
            and not path.startswith("tests/")
            and "/tests/" not in path
        }
        tests = {path for path in files if path.endswith(".py") and _is_unit_path(path)}
        if not sources and not tests:
            continue
        for number in referenced:
            record = issue_changes[number]
            record["sources"].update(sources)
            record["tests"].update(tests)
            record["latest_commit_time"] = max(record["latest_commit_time"], timestamp)

    source_to_tests: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    issue_records: dict[str, dict[str, Any]] = {}
    test_scores: dict[str, int] = defaultdict(int)
    weights = {"flake": -1, "regression": 1}
    for number, issue in relevant.items():
        changes = issue_changes[number]
        sources = sorted(changes["sources"])
        tests = sorted(changes["tests"])
        if not sources or not tests:
            continue
        weight = weights[issue["category"]]
        issue_records[number] = {
            "category": issue["category"],
            "title": issue["title"],
            "labels": issue["labels"],
            "sources": sources,
            "tests": tests,
            "latest_commit_time": changes["latest_commit_time"],
        }
        for test in tests:
            test_scores[test] += weight
            for source in sources:
                item = source_to_tests[source].setdefault(
                    test,
                    {"score": 0, "issues": [], "latest_commit_time": 0},
                )
                item["score"] += weight
                item["issues"].append(number)
                item["latest_commit_time"] = max(
                    item["latest_commit_time"], changes["latest_commit_time"]
                )

    serialized_source_map = {
        source: [
            {
                "test": test,
                "score": details["score"],
                "issues": sorted(details["issues"], key=int),
                "latest_commit_time": details["latest_commit_time"],
            }
            for test, details in sorted(
                test_items.items(),
                key=lambda pair: (
                    -pair[1]["score"],
                    -pair[1]["latest_commit_time"],
                    pair[0],
                ),
            )
        ]
        for source, test_items in sorted(source_to_tests.items())
    }
    return {
        "schema_version": _HISTORY_SCHEMA,
        "source": source_name,
        "issue_count": len(issues),
        "indexed_issue_count": len(issue_records),
        "weights": weights,
        "source_to_tests": serialized_source_map,
    }


def refresh_history_index(root: Path, destination: Path) -> dict[str, Any]:
    """Explicitly refresh history using the GitHub CLI and local Git history."""
    root = root.resolve()
    issues_result = subprocess.run(
        [
            "gh",
            "issue",
            "list",
            "--state",
            "all",
            "--limit",
            "1000",
            "--json",
            "number,title,labels",
        ],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    history_result = subprocess.run(
        [
            "git",
            "log",
            "--all",
            "--format=%x1e%H%x09%ct%x09%s",
            "--name-only",
            "--since=3 years ago",
        ],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    index = build_history_index(json.loads(issues_result.stdout), history_result.stdout)
    output = destination if destination.is_absolute() else root / destination
    _atomic_write_text(output, json.dumps(index, indent=2, sort_keys=True) + "\n")
    return index


def load_history_index(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"unsupported history index schema in {path}")
    schema_version = raw.get("schema_version")
    if (
        not isinstance(schema_version, int)
        or isinstance(schema_version, bool)
        or schema_version != _HISTORY_SCHEMA
    ):
        raise ValueError(f"unsupported history index schema in {path}")
    source_to_tests = raw.get("source_to_tests")
    if not isinstance(source_to_tests, dict):
        raise ValueError(f"missing source_to_tests map in {path}")
    for source, items in source_to_tests.items():
        if not isinstance(source, str) or not isinstance(items, list):
            raise ValueError(f"invalid source_to_tests entry in {path}")
        for item in items:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("test"), str)
                or not isinstance(item.get("score", 0), int)
                or isinstance(item.get("score", 0), bool)
            ):
                raise ValueError(f"invalid test history record for {source} in {path}")
    return raw


def _history_scores(
    changed_sources: set[str], history: dict[str, Any]
) -> tuple[dict[str, int], set[str]]:
    scores: dict[str, int] = defaultdict(int)
    related: set[str] = set()
    source_map = history["source_to_tests"]
    for source in changed_sources:
        for item in source_map.get(source, []):
            test = str(item.get("test", ""))
            if not _is_unit_test(test):
                continue
            related.add(test)
            scores[test] += int(item.get("score", 0))
    return dict(scores), related


def _test_source_specificity(test_path: str, changed_sources: set[str]) -> int:
    test_stem = Path(test_path).stem.casefold()
    test_tokens = set(re.findall(r"[a-z0-9]+", test_stem))
    generic_tokens = {"test", "issue", "unit"}
    score = 0
    for source in changed_sources:
        source_stem = Path(source).stem.casefold()
        if source_stem and source_stem in test_stem:
            score += 1_000 + len(source_stem)
            continue
        source_tokens = set(re.findall(r"[a-z0-9]+", source_stem))
        score += sum(
            len(token)
            for token in source_tokens & test_tokens
            if token not in generic_tokens
        )
    return score


def _test_rank_key(
    test_path: str, scores: dict[str, int], changed_sources: set[str]
) -> tuple[int, int, str]:
    return (
        -scores.get(test_path, 0),
        -_test_source_specificity(test_path, changed_sources),
        test_path,
    )


def select_tests(
    root: Path,
    changed_files: list[str],
    *,
    tier: str,
    history: dict[str, Any],
    local_limit: int = _LOCAL_DEFAULT_LIMIT,
    deadline: float | None = None,
) -> Selection:
    """Build separate graph/history signals and a conservative test-file set."""
    if tier not in {"local", "pre-push", "full"}:
        raise ValueError(f"unknown tier: {tier}")
    if local_limit < 1:
        raise ValueError("local_limit must be positive")
    started = time.perf_counter()
    root = root.resolve()
    normalized = tuple(sorted({_repo_path(root, path) for path in changed_files}))
    if not normalized and tier != "full":
        raise ValueError("no changed files were supplied or found")

    blast._check_deadline(deadline)
    tests = set(unit_test_files(root))
    blast._check_deadline(deadline)
    if tier == "full":
        return Selection(
            tier,
            normalized,
            tuple(tests),
            (),
            {},
            tuple(tests),
            "full tier requested",
            False,
            time.perf_counter() - started,
        )

    documentation_only = bool(normalized) and all(
        _is_documentation(path) for path in normalized
    )
    if documentation_only:
        return Selection(
            tier,
            normalized,
            (),
            (),
            {},
            (),
            None,
            True,
            time.perf_counter() - started,
        )

    graph = (
        build_import_graph(root)
        if deadline is None
        else build_import_graph(root, deadline=deadline)
    )
    blast._check_deadline(deadline)
    fallback: str | None = None
    if graph.errors:
        fallback = "import graph could not be trusted: " + "; ".join(graph.errors[:3])

    changed_sources: set[str] = set()
    direct_tests: set[str] = set()
    for path in normalized:
        if _is_shared_unit_conftest(path):
            fallback = fallback or f"shared pytest configuration changed: {path}"
            continue
        if path.startswith("tests/unit/") and _is_unit_test(path):
            if not (root / path).is_file():
                fallback = (
                    fallback or f"changed unit test was deleted or renamed: {path}"
                )
            else:
                direct_tests.add(path)
            continue
        if _is_documentation(path):
            continue
        if not path.endswith(".py"):
            fallback = fallback or f"non-Python behavior changed: {path}"
            continue
        if path.startswith("tests/") and not path.startswith("tests/unit/"):
            fallback = fallback or f"change is outside the unit-test tier: {path}"
            continue
        if "/tests/" in path and not path.startswith("tests/unit/"):
            fallback = fallback or f"change is outside the unit-test tier: {path}"
            continue
        if path not in graph.module_names:
            fallback = (
                fallback or f"changed Python module is not in the import graph: {path}"
            )
            continue
        changed_sources.add(path)

    roots = changed_sources | direct_tests
    impacted = _reverse_reachable(graph, roots) if roots else set()
    affected_conftests = sorted(
        path for path in impacted if _is_shared_unit_conftest(path)
    )
    if affected_conftests:
        fallback = fallback or (
            "affected shared pytest configuration may influence every unit test: "
            + ", ".join(affected_conftests[:5])
        )
    graph_tests = {path for path in impacted if _is_unit_test(path)} | direct_tests
    changed_modules = {graph.module_names[path] for path in changed_sources}
    unresolved_matches = sorted(
        importer
        for importer, names in graph.unresolved_imports.items()
        if _is_unit_test(importer)
        and importer not in impacted
        and any(
            name == module or name.startswith(f"{module}.")
            for name in names
            for module in changed_modules
        )
    )
    if unresolved_matches:
        fallback = fallback or (
            "unresolved unit-test import may refer to changed code: "
            + ", ".join(unresolved_matches[:5])
        )
    relevant_dynamic = sorted(impacted & graph.dynamic_loaders)
    if relevant_dynamic:
        fallback = fallback or (
            "dynamic import/execution affects the static dependency closure: "
            + ", ".join(relevant_dynamic[:5])
        )
    relevant_scans = sorted(
        (changed_sources | direct_tests | (impacted & tests)) & graph.directory_scans
    )
    if relevant_scans:
        fallback = fallback or (
            "unexpanded filesystem scan in changed code or affected tests: "
            + ", ".join(relevant_scans[:5])
        )

    graph_tests = {path for path in graph_tests if path in tests}
    scores, history_tests = _history_scores(changed_sources, history)
    scores = {test: score for test, score in scores.items() if test in tests}
    history_tests &= tests
    candidates = graph_tests | history_tests | direct_tests
    source_candidates: dict[str, set[str]] = {}
    for source in changed_sources:
        source_impacted = _reverse_reachable(graph, {source})
        source_graph_tests = {
            path for path in source_impacted if _is_unit_test(path) and path in tests
        }
        _source_scores, source_history = _history_scores({source}, history)
        source_candidates[source] = source_graph_tests | (source_history & tests)
    uncovered_sources = sorted(
        source for source, source_tests in source_candidates.items() if not source_tests
    )
    if uncovered_sources:
        dynamic_tests = sorted(
            path
            for path in graph.dynamic_loaders | graph.directory_scans
            if _is_unit_test(path)
        )
        if dynamic_tests:
            fallback = fallback or (
                "no test edge for changed module; dynamic loading in unit tests may "
                "hide impact: " + ", ".join(dynamic_tests[:5])
            )
        else:
            fallback = fallback or (
                "no unit test is statically or historically tied to changed code: "
                + ", ".join(uncovered_sources[:5])
            )

    if not tests:
        fallback = fallback or "tests/unit contains no pytest test files"

    if fallback:
        selected = tests
    elif tier == "pre-push":
        selected = candidates
    else:
        ranked = sorted(
            graph_tests | history_tests,
            key=lambda path: _test_rank_key(path, scores, changed_sources),
        )
        required = {
            min(
                related,
                key=lambda path, source=source: _test_rank_key(path, scores, {source}),
            )
            for source, related in source_candidates.items()
            if related
        }
        selected = direct_tests | required | set(ranked[:local_limit])

    return Selection(
        tier=tier,
        changed_files=normalized,
        graph_tests=tuple(sorted(graph_tests)),
        history_tests=tuple(sorted(history_tests)),
        history_scores=scores,
        selected_tests=tuple(sorted(selected)),
        fallback_reason=fallback,
        documentation_only=False,
        analysis_seconds=time.perf_counter() - started,
        graph_seconds=graph.elapsed_seconds,
        graph_cache_hit=graph.cache_hit,
    )


def _selection_dict(selection: Selection) -> dict[str, Any]:
    return {
        "tier": selection.tier,
        "changed_files": list(selection.changed_files),
        "graph_tests": list(selection.graph_tests),
        "graph_test_file_count": len(selection.graph_tests),
        "history_tests": list(selection.history_tests),
        "history_test_file_count": len(selection.history_tests),
        "history_scores": selection.history_scores,
        "selected_tests": list(selection.selected_tests),
        "selected_test_file_count": len(selection.selected_tests),
        "full_suite_fallback": (
            selection.tier != "full" and selection.fallback_reason is not None
        ),
        "fallback_reason": selection.fallback_reason,
        "documentation_only": selection.documentation_only,
        "analysis_seconds": round(selection.analysis_seconds, 4),
        "graph_seconds": round(selection.graph_seconds, 4),
        "graph_cache_hit": selection.graph_cache_hit,
    }


def _pytest_child_environment(root: Path, scratch_home: Path) -> dict[str, str]:
    """Keep only launch essentials; never inherit Kollab, MCP or pytest controls."""
    environment = {
        key: os.environ[key] for key in _PYTEST_ENV_ALLOWLIST if key in os.environ
    }
    environment.setdefault("PATH", os.defpath)
    interpreter_dir = str(Path(sys.executable).parent)
    path_entries = environment["PATH"].split(os.pathsep)
    normalized_interpreter_dir = os.path.normcase(os.path.abspath(interpreter_dir))
    if normalized_interpreter_dir not in {
        os.path.normcase(os.path.abspath(entry)) for entry in path_entries if entry
    }:
        environment["PATH"] = os.pathsep.join([interpreter_dir, *path_entries])
    home = str(scratch_home)
    environment.update(
        {
            "HOME": home,
            "XDG_CONFIG_HOME": str(scratch_home / "config"),
            "XDG_DATA_HOME": str(scratch_home / "data"),
            "XDG_CACHE_HOME": str(scratch_home / "cache"),
            "KOLLAB_RUNTIME_CHANNEL": "stable",
            "KOLLAB_HUB_PROJECT_SCOPED": "1",
            "KOLLAB_PROJECT_ROOT": str(root.resolve()),
            "KOLLAB_NO_KEYRING": "1",
            "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
        }
    )
    if os.name == "nt":
        environment.update(
            {
                "USERPROFILE": home,
                "APPDATA": str(scratch_home / "AppData" / "Roaming"),
                "LOCALAPPDATA": str(scratch_home / "AppData" / "Local"),
                "TEMP": home,
                "TMP": home,
            }
        )
    else:
        environment["TMPDIR"] = home
    return environment


def _process_group_options(*, platform: str | None = None) -> dict[str, Any]:
    current_platform = os.name if platform is None else platform
    if current_platform == "posix":
        return {"start_new_session": True}
    if current_platform == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {}


def _windows_taskkill_command(pid: int) -> list[str]:
    system_root = (
        os.environ.get("SYSTEMROOT") or os.environ.get("WINDIR") or r"C:\Windows"
    )
    executable = str(Path(system_root) / "System32" / "taskkill.exe")
    return [executable, "/PID", str(pid), "/T", "/F"]


def _terminate_process_tree(
    process: Any, *, force: bool, platform: str | None = None
) -> None:
    current_platform = os.name if platform is None else platform
    if current_platform == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
        except ProcessLookupError:
            pass
        except OSError:
            try:
                process.kill() if force else process.terminate()
            except OSError:
                pass
        return

    if current_platform == "nt":
        if not force:
            control_break = getattr(signal, "CTRL_BREAK_EVENT", None)
            if control_break is not None:
                try:
                    process.send_signal(control_break)
                    return
                except AttributeError, OSError, ValueError:
                    pass
            try:
                process.terminate()
            except OSError:
                pass
            return
        try:
            result = subprocess.run(
                _windows_taskkill_command(process.pid),
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=_WINDOWS_TASKKILL_TIMEOUT_SECONDS,
            )
        except OSError, subprocess.SubprocessError:
            result = None
        if result is None or result.returncode != 0:
            try:
                process.kill()
            except OSError:
                pass
        return

    try:
        process.kill() if force else process.terminate()
    except OSError:
        pass


def _decode_process_output(output: str | bytes | None) -> str:
    if output is None:
        return ""
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace")
    return output


def _collect_after_timeout(process: Any) -> str:
    _terminate_process_tree(process, force=False)
    try:
        output, _ = process.communicate(timeout=_TERMINATION_GRACE_SECONDS)
        return _decode_process_output(output)
    except subprocess.TimeoutExpired as graceful_timeout:
        _terminate_process_tree(process, force=True)
        try:
            output, _ = process.communicate(timeout=_FINAL_DRAIN_TIMEOUT_SECONDS)
            return _decode_process_output(output or graceful_timeout.output)
        except subprocess.TimeoutExpired as forced_timeout:
            output = _decode_process_output(
                forced_timeout.output or graceful_timeout.output
            )
            stdout = getattr(process, "stdout", None)
            if stdout is not None:
                try:
                    stdout.close()
                except OSError:
                    pass
            try:
                process.wait(timeout=_FINAL_WAIT_TIMEOUT_SECONDS)
            except AttributeError, OSError, subprocess.TimeoutExpired:
                pass
            return output


def _run_pytest(
    root: Path,
    selection: Selection,
    *,
    timeout: float | None,
) -> int:
    if selection.documentation_only:
        print("No Python tests selected: the changed paths are documentation only.")
        return 0
    targets = (
        [_FULL_TEST_ROOT]
        if selection.uses_full_suite
        else list(selection.selected_tests)
    )
    if not targets:
        print("No unit tests selected; no pytest pass is being reported.")
        return 0

    command = [
        sys.executable,
        "-m",
        "pytest",
        *targets,
        "-q",
        "-p",
        "no:cacheprovider",
        "-m",
        "not quarantine",
        "--deselect=tests/unit/test_hub_email_bridge.py::test_disconnect_ends_a_poll_blocked_in_idle",
        "--deselect=tests/unit/test_relay_build_allowlist.py::test_packaged_relay_imports_and_help_from_allowlist_alone",
    ]
    if selection.tier != "local":
        command.extend(("-n", "4"))
    with tempfile.TemporaryDirectory(prefix="kollab-fast-tier-home-") as raw_home:
        scratch_home = Path(raw_home)
        environment = _pytest_child_environment(root, scratch_home)
        process = subprocess.Popen(
            command,
            cwd=root,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            **_process_group_options(),
        )
        started = time.perf_counter()
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            output = _collect_after_timeout(process)
            if output:
                print(output, end="" if output.endswith("\n") else "\n")
            print(
                f"Local tier incomplete: pytest exceeded its remaining "
                f"{timeout:.2f}s budget; no passing result is reported."
            )
            return 124
        elapsed = time.perf_counter() - started
    if output:
        print(output, end="" if output.endswith("\n") else "\n")
    print(
        f"pytest wall time: {elapsed:.3f}s (includes collection/import and execution)."
    )
    return process.returncode


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Select relevant Kollab unit tests with conservative uncertainty fallback."
    )
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument(
        "--base", default="origin/main", help="Git base used when --files is omitted"
    )
    parser.add_argument("--files", nargs="+", help="Changed repository paths (offline)")
    parser.add_argument(
        "--tier", choices=("local", "pre-push", "full"), default="local"
    )
    parser.add_argument("--history-index", type=Path, default=_DEFAULT_HISTORY)
    parser.add_argument("--local-limit", type=int, default=_LOCAL_DEFAULT_LIMIT)
    parser.add_argument(
        "--budget-seconds", type=float, default=_LOCAL_DEFAULT_BUDGET_SECONDS
    )
    parser.add_argument(
        "--refresh-history",
        action="store_true",
        help="Refresh history from `gh issue list` and `git log`",
    )
    parser.add_argument(
        "--run", action="store_true", help="Run the selected pytest paths"
    )
    parser.add_argument(
        "--json", action="store_true", help="Print selection metadata as JSON"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _argument_parser()
    args = parser.parse_args(argv)
    if args.json and args.run:
        parser.error("--json cannot be combined with --run")
    if args.tier == "local" and not 0 < args.budget_seconds < 30:
        parser.error("--budget-seconds must be greater than zero and below 30")
    command_started = time.perf_counter()
    deadline = (
        command_started + args.budget_seconds
        if args.tier == "local" and args.run
        else None
    )
    root = args.root.resolve()
    history_path = (
        args.history_index
        if args.history_index.is_absolute()
        else root / args.history_index
    )

    if args.refresh_history:
        try:
            index = refresh_history_index(root, history_path)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            print(
                f"History refresh failed; existing index was not replaced: {exc}",
                file=sys.stderr,
            )
            return 2
        print(
            f"Wrote {history_path}: {index['indexed_issue_count']} issue-linked "
            f"bug/flake records, {len(index['source_to_tests'])} source modules."
        )
        return 0

    try:
        if args.tier == "full":
            changed = (
                [_repo_path(root, filename) for filename in args.files]
                if args.files
                else []
            )
        else:
            changed = (
                [_repo_path(root, filename) for filename in args.files]
                if args.files
                else changed_files_from_git(root, args.base, deadline=deadline)
            )
    except (TimeoutError, subprocess.TimeoutExpired):
        print(
            f"Local tier incomplete: changed-file selection exceeded its total "
            f"{args.budget_seconds:.2f}s budget."
        )
        return 124
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"Could not determine changed files: {exc}", file=sys.stderr)
        return 2

    force_full_reason: str | None = None
    if args.tier == "full":
        history = {"schema_version": _HISTORY_SCHEMA, "source_to_tests": {}}
    else:
        try:
            history = load_history_index(history_path)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"History index unavailable: {exc}", file=sys.stderr)
            if not args.json:
                print("Failing closed to the full unit suite.")
            if not changed:
                return 2
            history = {"schema_version": _HISTORY_SCHEMA, "source_to_tests": {}}
            force_full_reason = "historical issue index is missing or invalid"

    try:
        blast._check_deadline(deadline)
        selection = select_tests(
            root,
            changed,
            tier=args.tier,
            history=history,
            local_limit=args.local_limit,
            deadline=deadline,
        )
    except TimeoutError:
        print(
            f"Local tier incomplete: test selection exceeded its total "
            f"{args.budget_seconds:.2f}s budget."
        )
        return 124
    except (OSError, ValueError) as exc:
        print(f"Test selection failed: {exc}", file=sys.stderr)
        return 2
    if force_full_reason and not selection.documentation_only:
        selection = Selection(
            tier=selection.tier,
            changed_files=selection.changed_files,
            graph_tests=selection.graph_tests,
            history_tests=selection.history_tests,
            history_scores=selection.history_scores,
            selected_tests=tuple(unit_test_files(root)),
            fallback_reason=force_full_reason,
            documentation_only=False,
            analysis_seconds=selection.analysis_seconds,
            graph_seconds=selection.graph_seconds,
            graph_cache_hit=selection.graph_cache_hit,
        )

    report = _selection_dict(selection)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"Tier: {selection.tier}")
        print(f"Changed files: {len(selection.changed_files)}")
        print(f"Import-graph tests: {len(selection.graph_tests)}")
        print(f"History-ranked tests: {len(selection.history_tests)}")
        print(f"Selected test files: {len(selection.selected_tests)}")
        if selection.fallback_reason:
            print(f"Full unit suite fallback: {selection.fallback_reason}")
        for test in selection.selected_tests:
            score = selection.history_scores.get(test, 0)
            suffix = f" (history score {score})" if score else ""
            print(f"  {test}{suffix}")
        print(f"Import graph build/cache: {selection.graph_seconds:.3f}s")
        print(f"Selection analysis: {selection.analysis_seconds:.3f}s")

    if not args.run:
        return 0
    remaining: float | None = None
    if selection.tier == "local":
        remaining = args.budget_seconds - (time.perf_counter() - command_started)
        if remaining <= 0:
            print(
                "Local tier incomplete: selection exceeded its total "
                f"{args.budget_seconds:.2f}s budget before pytest started."
            )
            return 124
    try:
        result = _run_pytest(root, selection, timeout=remaining)
    except OSError as exc:
        print(f"Could not start pytest: {exc}", file=sys.stderr)
        return 2
    print(
        f"Fast-tier end-to-end wall time: "
        f"{time.perf_counter() - command_started:.3f}s."
    )
    return result


if __name__ == "__main__":
    raise SystemExit(main())
