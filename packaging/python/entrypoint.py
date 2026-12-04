from __future__ import annotations

import argparse
import asyncio
import json
import multiprocessing
import os
from pathlib import Path
import ssl
import sys
from typing import Mapping, Sequence, TextIO

import certifi
import uvicorn


EX_OK = 0
EX_USAGE = 64
EX_SOFTWARE = 70
EX_CONFIG = 78
_SECRET_MIN_CHARS = 43
_SECRET_MAX_CHARS = 256
_SECRET_ALPHABET = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def _source_project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def _resource_root() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(str(bundled)).resolve()
    return _source_project_root()


def _valid_launch_secret(value: object) -> bool:
    if not isinstance(value, str):
        return False
    if not _SECRET_MIN_CHARS <= len(value) <= _SECRET_MAX_CHARS:
        return False
    return all(character in _SECRET_ALPHABET for character in value)


def _launch_secret(args: argparse.Namespace, environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    secret = str(env.get("OPTIONMESH_DESKTOP_SECRET") or "").strip()
    if secret:
        source = "OPTIONMESH_DESKTOP_SECRET"
    else:
        secret = str(args.secret or "").strip()
        source = "--secret"
    if not _valid_launch_secret(secret):
        raise ValueError(
            f"{source} must be a URL-safe per-launch capability with at least 32 encoded bytes"
        )
    return secret


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OptionMesh packaged Python engine")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--secret", default=None, help="Compatibility fallback; prefer OPTIONMESH_DESKTOP_SECRET")
    parser.add_argument("--data-root", required=True)
    parser.add_argument("--cache-root", required=True)
    parser.add_argument("--config-root", required=True)
    parser.add_argument("--log-root", required=True)
    parser.add_argument("--log-level", default="warning")
    parser.add_argument("--ws", default="websockets-sansio")
    parser.add_argument("--timeout-graceful-shutdown", type=int, default=15)
    return parser


def parse_args(argv: Sequence[str] | None = None, *, environ: Mapping[str, str] | None = None) -> argparse.Namespace:
    args = build_parser().parse_args(argv)
    if args.host != "127.0.0.1":
        raise ValueError("Desktop engine must bind to 127.0.0.1")
    if not 1 <= int(args.port) <= 65535:
        raise ValueError("Port must be between 1 and 65535")
    args.secret = _launch_secret(args, environ)
    return args


def configure_environment(args: argparse.Namespace):
    project_root = _source_project_root()
    resource_root = _resource_root()
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    os.environ.update(
        {
            "OPTIONMESH_DESKTOP": "1",
            "OPTIONMESH_RESOURCE_ROOT": str(resource_root),
            "OPTIONMESH_DATA_ROOT": str(Path(args.data_root).expanduser().resolve()),
            "OPTIONMESH_CACHE_ROOT": str(Path(args.cache_root).expanduser().resolve()),
            "OPTIONMESH_CONFIG_ROOT": str(Path(args.config_root).expanduser().resolve()),
            "OPTIONMESH_LOG_ROOT": str(Path(args.log_root).expanduser().resolve()),
            "OPTIONMESH_DESKTOP_SECRET": str(args.secret),
        }
    )
    from app.core.runtime_paths import resolve_runtime_paths, validate_runtime_directories

    paths = resolve_runtime_paths(project_root=project_root, resource_root=resource_root, desktop=True)
    validate_runtime_directories(paths, create=True)
    return paths


def ready_payload(*, host: str, port: int, runtime_paths) -> dict[str, object]:
    return {
        "event": "ENGINE_READY",
        "host": host,
        "port": port,
        "pid": os.getpid(),
        # On Windows a virtual-environment ``python.exe`` can be a launcher
        # that starts the base interpreter as its child.  Electron owns the
        # launcher PID while Uvicorn runs under this PID, so publish both ends
        # of that one-hop relationship for strict development validation.
        "launcher_pid": os.getppid(),
        "desktop": True,
        "runtime_paths": runtime_paths.as_dict(),
    }


def _scrub_ready_payload(value: object) -> object:
    configured_secret = os.environ.get("OPTIONMESH_DESKTOP_SECRET", "")
    if isinstance(value, dict):
        return {
            str(key): _scrub_ready_payload(item)
            for key, item in value.items()
            if "secret" not in str(key).lower()
        }
    if isinstance(value, list):
        return [_scrub_ready_payload(item) for item in value]
    if isinstance(value, str) and configured_secret and value == configured_secret:
        return "[redacted]"
    return value


def emit_ready(payload: dict[str, object], stream: TextIO = sys.stdout) -> None:
    stream.write(json.dumps(_scrub_ready_payload(payload), sort_keys=True, separators=(",", ":")) + "\n")
    stream.flush()


class ReadyServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, *, ready: dict[str, object]) -> None:
        super().__init__(config)
        self._ready = ready
        self._ready_emitted = False

    async def startup(self, sockets=None) -> None:  # type: ignore[override]
        await super().startup(sockets=sockets)
        if self.started and not self._ready_emitted:
            if os.name == "nt":
                from app.core.agent_access import publish
                try:
                    self.config.app.state.agent_read_key = publish(
                        Path(os.environ["OPTIONMESH_CONFIG_ROOT"]), self.config.port
                    )
                except OSError:
                    # Preserve GUI startup if Windows cannot open the user's key store.
                    print("Local CLI discovery is unavailable.", file=sys.stderr, flush=True)
            emit_ready(self._ready)
            self._ready_emitted = True


async def serve(args: argparse.Namespace) -> int:
    paths = configure_environment(args)
    from app.api import app

    config = uvicorn.Config(
        app,
        host=args.host,
        port=args.port,
        log_level=args.log_level,
        http="h11",
        lifespan="on",
        ws=args.ws,
        timeout_graceful_shutdown=args.timeout_graceful_shutdown,
        access_log=False,
        server_header=False,
    )
    server = ReadyServer(config, ready=ready_payload(host=args.host, port=args.port, runtime_paths=paths))
    app.state.request_shutdown = lambda: setattr(server, "should_exit", True)
    await server.serve()
    return EX_OK if server.started else EX_SOFTWARE


def main(argv: Sequence[str] | None = None) -> int:
    multiprocessing.freeze_support()
    try:
        if list(sys.argv[1:] if argv is None else argv) == ["--check-tls"]:
            # Validate the frozen client's trust setup without making a network request.
            ssl.create_default_context()
            ssl.create_default_context(cafile=certifi.where())
            print("TLS contexts initialized")
            return EX_OK
        args = parse_args(argv)
        return asyncio.run(serve(args))
    except SystemExit as error:
        return int(error.code) if isinstance(error.code, int) else EX_USAGE
    except ValueError as error:
        print(f"OptionMesh engine usage error: {error}", file=sys.stderr)
        return EX_USAGE
    except Exception as error:
        try:
            from app.core.runtime_paths import RuntimePathError
        except Exception:
            RuntimePathError = RuntimeError  # type: ignore[assignment]
        code = EX_CONFIG if isinstance(error, RuntimePathError) else EX_SOFTWARE
        print(f"OptionMesh engine failed: {type(error).__name__}: {error}", file=sys.stderr)
        return code


if __name__ == "__main__":
    raise SystemExit(main())
