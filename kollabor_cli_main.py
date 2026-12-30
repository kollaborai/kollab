"""Entry point module for kollab to avoid namespace conflicts.

This module serves as the CLI entry point and ensures imports are resolved
from the correct location, avoiding conflicts with other 'core' packages.
"""

import os
import sys

# --------------------------------------------------------------------------
# Stdlib-shadowing preflight
#
# Obsolete Python-2-era backport packages (typing, dataclasses, asyncio,
# argparse, enum34, pathlib, uuid, ...) install top-level modules whose names
# collide with modules that are built into Python 3. On 3.12+ they shadow the
# genuine standard library and make kollab crash on launch with a raw,
# confusing traceback (it dies importing asyncio / importlib.metadata). This is
# not kollab's fault, but the user just sees "kollab is broken."
#
# This guard runs BEFORE any kollabor import (and before importing pathlib,
# which is itself a shadowable name) so the crash never happens. It uses only
# ``sys`` and ``os`` so the check itself cannot be poisoned, and it never raises
# for healthy environments -- only the intentional exit (when offenders are
# found) propagates.
# --------------------------------------------------------------------------

# Module name (as installed in site-packages) -> PyPI distribution to uninstall,
# for the rare cases where they differ.
_STDLIB_SHADOW_DIST_NAMES = {
    "enum": "enum34",
    "concurrent": "futures",
}


def _detect_stdlib_shadowing():
    """Return ``{module_name: path}`` for site-packages entries shadowing stdlib.

    Scans every site-packages/dist-packages directory on ``sys.path`` for
    top-level module names (``.py`` files or package dirs) that collide with
    ``sys.stdlib_module_names``. Names starting with ``_`` are skipped.
    """
    stdlib = getattr(sys, "stdlib_module_names", None)
    if not stdlib:
        # Python < 3.10 has no reliable stdlib name set; skip the check.
        return {}

    offenders = {}
    seen = set()
    for entry in sys.path:
        if not entry or ("site-packages" not in entry and "dist-packages" not in entry):
            continue
        real = os.path.realpath(entry)
        if real in seen:
            continue
        seen.add(real)
        try:
            names = os.listdir(entry)
        except OSError:
            continue
        for name in names:
            if name.startswith("_"):
                continue
            if name.endswith(".py"):
                module = name[:-3]
            elif os.path.isdir(os.path.join(entry, name)):
                module = name
            else:
                continue
            if module in stdlib and module not in offenders:
                offenders[module] = os.path.join(entry, name)
    return offenders


def _stdlib_shadow_preflight():
    """Exit with an actionable message if stdlib-shadowing backports exist."""
    try:
        offenders = _detect_stdlib_shadowing()
    except Exception:
        # A bug in the guard must never break startup for healthy environments.
        return
    if not offenders:
        return

    modules = sorted(offenders)
    dists = sorted({_STDLIB_SHADOW_DIST_NAMES.get(m, m) for m in modules})
    lines = [
        "",
        "kollab: incompatible packages detected in this Python environment.",
        "",
        "These obsolete backport packages shadow the standard library and make",
        "kollab (and other modern Python tools) crash on startup:",
        "",
    ]
    lines.extend(f"    {module:<13} {offenders[module]}" for module in modules)
    lines.extend(
        [
            "",
            "They are Python-2-era backports of modules now built into Python 3.",
            "Remove them with:",
            "",
            "    pip uninstall " + " ".join(dists),
            "",
            "To avoid this class of failure entirely, install kollab in an",
            "isolated environment with pipx:",
            "",
            "    pipx install kollab",
            "",
        ]
    )
    try:
        sys.stderr.write("\n".join(lines) + "\n")
        sys.stderr.flush()
    except Exception:
        pass
    raise SystemExit(1)


_stdlib_shadow_preflight()

from pathlib import Path  # noqa: E402

package_dir = Path(__file__).parent.absolute()


def _prepend_dev_workspace_paths(repo_root: Path = package_dir) -> None:
    """Prefer this checkout's workspace packages when running from source."""
    packages_dir = repo_root / "packages"
    if not packages_dir.exists():
        return

    paths = [repo_root]
    paths.extend(sorted(packages_dir.glob("kollabor-*/src")))

    for path in reversed(paths):
        if path.exists():
            path_str = str(path)
            if path_str in sys.path:
                sys.path.remove(path_str)
            sys.path.insert(0, path_str)


_prepend_dev_workspace_paths()


def _should_use_dev_runtime() -> bool:
    """Whether this artifact or launch selects the isolated dev channel."""
    version = ""
    if (package_dir / "pyproject.toml").is_file() and (package_dir / "packages").is_dir():
        version = "source"
    else:
        try:
            from kollabor.version import get_kollabor_version

            version = get_kollabor_version()
        except Exception:
            version = ""
    return version == "source" or ".dev" in version or os.environ.get(
        "KOLLAB_RUNTIME_CHANNEL", ""
    ).strip().lower() == "dev"


def _prepare_runtime_namespace() -> None:
    """Select isolated state automatically for source and nightly runtimes."""
    if _should_use_dev_runtime():
        os.environ["KOLLAB_RUNTIME_CHANNEL"] = "dev"
        from kollabor_config.config_utils import prepare_runtime_environment

        prepare_runtime_environment()
    else:
        os.environ["KOLLAB_RUNTIME_CHANNEL"] = "stable"


def cli_main():
    """Run the interactive app, its headless account-free relay, or `kollab service`."""
    # The invocation owns its runtime environment. In-process callers retain
    # their channel, home and credentials on return, SystemExit or failed boot.
    environment = os.environ.copy()
    try:
        return _cli_main()
    finally:
        os.environ.clear()
        os.environ.update(environment)


def _cli_main():
    # The model-free relay is an exempt command in halt_runtime.boot_decision.
    # Dispatch it before importing the full app's kill-switch runtime: the
    # standalone relay artifact intentionally contains no configuration services.
    if sys.argv[1:2] == ["relay"]:
        # The relay has no provider sessions to prepare. Select its channel
        # without importing configuration services or mutating the home.
        os.environ["KOLLAB_RUNTIME_CHANNEL"] = "dev" if _should_use_dev_runtime() else "stable"
        if sys.argv[2:3] == ["run"]:
            from plugins.hub.relay_runtime import main

            return main(sys.argv[3:])
        if sys.argv[2:3] != ["serve"]:
            print("usage: kollab relay serve --domain <domain> [options] | run --config <file>")
            if sys.argv[2:] and sys.argv[2] not in {"-h", "--help"}:
                raise SystemExit(2)
            return
        # `serve --origin ...` is the bare worker `run` supervises; every other `serve` is the directory.
        if any(arg == "--origin" or arg.startswith("--origin=") for arg in sys.argv[3:]):
            from plugins.hub.relay_service import main
        else:
            from plugins.hub.relay_selfhost import main

        return main(sys.argv[3:])
    # Only app commands need Kollab's runtime state; the relay is a standalone
    # artifact, and importing this module must not change its host process.
    _prepare_runtime_namespace()
    from kollabor_config.child_wait import keep_loop_running_for_paused_children

    keep_loop_running_for_paused_children()
    # Kill switch (spec section 1, "Waiters"): keep argv and the full
    # environment before anything pops KOLLAB_SERVICE or the detached flag,
    # then hold, refuse or wait when this folder is halted.
    from plugins.hub import halt_runtime

    halt_runtime.capture_entry()
    if sys.argv[1:2] == [halt_runtime.LISTENER_FLAG]:
        return halt_runtime.listener_main()
    halt_runtime.boot_check()
    if sys.argv[1:2] == ["--hub"] and sys.argv[2:3] in (["halt"], ["resume"]):
        import asyncio

        return asyncio.run(halt_runtime.cli_control(sys.argv[2], sys.argv[3:])) or None
    if sys.argv[1:2] == ["acp"]:
        from kollabor.acp_stdio import isolated_stdout
        protocol = isolated_stdout()
        from kollabor.acp_server import main as acp_main
        return acp_main(sys.argv[2:], protocol=protocol)
    if sys.argv[1:3] == ["mcp", "hub"]:
        from kollabor.acp_stdio import isolated_stdout
        protocol = isolated_stdout()
        from kollabor.mcp_hub import main as mcp_hub_main
        return mcp_hub_main(protocol=protocol)
    if sys.argv[1:2] == ["service"]:
        from kollabor.service import ACTIONS
        from kollabor.service import main as service_main

        # Only its actions: `kollab service is down?` is still a question for the agent.
        if len(sys.argv) == 2 or sys.argv[2] in {*ACTIONS, "-h", "--help"}:
            return service_main(sys.argv[2:])
    # Server-only startup must not initialize a TUI, provider or workspace agent.
    from kollabor.cli import cli_main as app_cli_main

    return app_cli_main()


# This is the entry point that setuptools will call
__all__ = ["cli_main"]

if __name__ == "__main__":
    raise SystemExit(cli_main())
