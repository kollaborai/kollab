"""python -m kollabor_engine serve [--port PORT] [--log-level LEVEL]"""

import argparse
import asyncio
import atexit
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


def _should_use_dev_runtime() -> bool:
    """Whether this engine launch runs from a source checkout or dev build."""
    checkout = Path(__file__).resolve().parents[4]
    if (checkout / "pyproject.toml").is_file() and (checkout / "packages").is_dir():
        return True
    try:
        from kollabor.version import get_kollabor_version

        version = get_kollabor_version()
    except Exception:
        version = ""
    return version == "source" or ".dev" in version or os.environ.get(
        "KOLLAB_RUNTIME_CHANNEL", ""
    ).strip().lower() == "dev"


def _prepare_runtime_namespace() -> None:
    """Use the same isolated runtime channel as Kollab's direct CLI launch."""
    use_dev_runtime = _should_use_dev_runtime()
    os.environ["KOLLAB_RUNTIME_CHANNEL"] = "dev" if use_dev_runtime else "stable"
    if use_dev_runtime:
        from kollabor_config.config_utils import prepare_runtime_environment

        prepare_runtime_environment()


def _build_engine_log_path(now: datetime | None = None) -> Path:
    """Return the per-session engine log path for the current project."""
    from kollabor_config.config_utils import get_logs_dir

    timestamp = (now or datetime.now()).strftime("%Y%m%d-%H%M")
    return get_logs_dir() / f"kollab-engine-{timestamp}.log"


_engine_stderr: Any = None


def _build_log_handler(log_path: Path) -> logging.Handler:
    """The engine's file handler; join codes and secrets are redacted from every record."""
    from kollabor_ai.providers.security import SecretRedactionFilter
    from kollabor_config.log_redaction import JoinCodeRedactionFilter

    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.addFilter(JoinCodeRedactionFilter())
    handler.addFilter(SecretRedactionFilter())
    return handler


class _RedactingStream:
    """stderr into the engine log, with join codes redacted like log records.

    ponytail: redacts per write() call; a code split across two writes would
    pass, which tracebacks (written a line at a time) never do.
    """

    def __init__(self, stream: Any) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        from kollabor_ai.providers.security import LoggingRedactor
        from kollabor_config.log_redaction import redact_join_codes

        return self._stream.write(LoggingRedactor.redact(redact_join_codes(text)))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def _configure_logging(log_level: str, log_path: Path) -> None:
    """Send engine logging and stderr prints to the timestamped log file."""
    global _engine_stderr
    log_path.parent.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, log_level.upper())

    logging.basicConfig(
        level=level,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[_build_log_handler(log_path)],
        force=True,
    )
    _engine_stderr = open(log_path, "a", buffering=1, encoding="utf-8")  # noqa: SIM115
    sys.stderr = _RedactingStream(_engine_stderr)
    atexit.register(_flush_engine_log)
    logging.getLogger(__name__).info("Engine logging to %s", log_path)


def _flush_engine_log() -> None:
    if _engine_stderr and not _engine_stderr.closed:
        _engine_stderr.flush()
        _engine_stderr.close()


def _build_uvicorn_config(app: Any, *, host: str, port: int, log_level: str):
    """Configure the engine without trusting client-supplied forwarded headers."""
    import uvicorn  # type: ignore[import-not-found]

    return uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level=log_level,
        log_config=None,
        access_log=False,
        proxy_headers=False,
    )



def main():
    parser = argparse.ArgumentParser(description="Kollab Engine Server")
    subparsers = parser.add_subparsers(dest="command")

    serve = subparsers.add_parser("serve", help="Start the engine server")
    serve.add_argument(
        "--port", type=int, default=7433, help="Port to bind (default: 7433)"
    )
    serve.add_argument(
        "--log-level",
        default="info",
        choices=["debug", "info", "warning", "error"],
    )
    serve.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host to bind (default: 127.0.0.1, local only)",
    )
    serve.add_argument("--no-plugins", action="store_true", help="Start without plugin code")

    args = parser.parse_args()

    if args.command != "serve":
        parser.print_help()
        sys.exit(1)

    _prepare_runtime_namespace()
    from kollabor_config.child_wait import keep_loop_running_for_paused_children

    keep_loop_running_for_paused_children()
    _configure_logging(args.log_level, _build_engine_log_path())

    import uvicorn  # type: ignore[import-not-found]

    # Generate auth token BEFORE starting server so the file exists
    # when the parent process reads it after the READY signal.
    from .auth import generate_token
    from .server import create_app

    generate_token()

    port = args.port
    app = create_app(port=port)
    app.state.warm_model_choices = True  # a served engine fills the model picker's cache at start
    host = args.host
    log_level = args.log_level

    async def _serve():
        config = _build_uvicorn_config(
            app, host=host, port=port, log_level=log_level
        )
        server = uvicorn.Server(config)

        # Patch startup to emit READY only after uvicorn is actually listening.
        # This prevents the race condition where Rust reads READY and immediately
        # tries to connect before the socket is bound.
        _original_startup = server.startup

        async def _startup_with_ready(sockets=None):
            await _original_startup(sockets)
            print(f"READY:{port}", flush=True)

        server.startup = _startup_with_ready
        await server.serve()

    asyncio.run(_serve())


if __name__ == "__main__":
    main()
