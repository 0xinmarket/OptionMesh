from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import sys
from types import ModuleType, SimpleNamespace
from pathlib import Path

import pytest


ENTRYPOINT = Path(__file__).resolve().parents[1] / "packaging" / "python" / "entrypoint.py"
STRONG_SECRET = "A" * 43
OTHER_STRONG_SECRET = "B" * 43


def _load_entrypoint():
    spec = importlib.util.spec_from_file_location("optionmesh_engine_entrypoint", ENTRYPOINT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _argv(secret: str | None = STRONG_SECRET) -> list[str]:
    result = [
        "--port", "8123",
        "--data-root", "C:/om/data",
        "--cache-root", "C:/om/cache",
        "--config-root", "C:/om/config",
        "--log-root", "C:/om/logs",
    ]
    if secret is not None:
        result.extend(["--secret", secret])
    return result


def test_entrypoint_prefers_environment_secret_over_cli_fallback() -> None:
    module = _load_entrypoint()

    args = module.parse_args(_argv("C" * 43), environ={"OPTIONMESH_DESKTOP_SECRET": OTHER_STRONG_SECRET})

    assert args.host == "127.0.0.1"
    assert args.port == 8123
    assert args.secret == OTHER_STRONG_SECRET


def test_entrypoint_accepts_strong_cli_secret_as_dev_fallback() -> None:
    module = _load_entrypoint()

    args = module.parse_args(_argv(), environ={})

    assert args.secret == STRONG_SECRET


def test_entrypoint_rejects_weak_cli_secret() -> None:
    module = _load_entrypoint()

    with pytest.raises(ValueError, match="at least 32 encoded bytes"):
        module.parse_args(_argv("launch-secret"), environ={})


def test_entrypoint_rejects_weak_environment_secret_even_when_cli_is_strong() -> None:
    module = _load_entrypoint()

    with pytest.raises(ValueError, match="OPTIONMESH_DESKTOP_SECRET"):
        module.parse_args(_argv(), environ={"OPTIONMESH_DESKTOP_SECRET": "short"})


def test_entrypoint_rejects_non_loopback_host() -> None:
    module = _load_entrypoint()

    with pytest.raises(ValueError, match="127.0.0.1"):
        module.parse_args(["--host", "0.0.0.0", *_argv()], environ={})


def test_tls_check_loads_system_and_bundled_trust_without_launching_server(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_entrypoint()
    contexts = []
    monkeypatch.setattr(module.certifi, "where", lambda: "bundled-ca.pem")
    monkeypatch.setattr(module.ssl, "create_default_context", lambda **options: contexts.append(options))

    assert module.main(["--check-tls"]) == module.EX_OK
    assert contexts == [{}, {"cafile": "bundled-ca.pem"}]
    assert capsys.readouterr().out == "TLS contexts initialized\n"


def test_tls_check_refuses_an_incomplete_frozen_runtime(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_entrypoint()

    def missing_trust_file() -> None:
        raise FileNotFoundError("missing CA resource")

    monkeypatch.setattr(module.ssl, "create_default_context", missing_trust_file)
    assert module.main(["--check-tls"]) == module.EX_SOFTWARE
    assert "FileNotFoundError" in capsys.readouterr().err


def test_ready_payload_signature_rejects_secret_argument() -> None:
    module = _load_entrypoint()

    with pytest.raises(TypeError):
        module.ready_payload(
            host="127.0.0.1",
            port=8123,
            runtime_paths=SimpleNamespace(as_dict=lambda: {}),
            secret=STRONG_SECRET,
        )


def test_ready_json_is_single_line_and_never_contains_config_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load_entrypoint()
    monkeypatch.setenv("OPTIONMESH_DESKTOP_SECRET", STRONG_SECRET)
    stream = io.StringIO()
    payload = module.ready_payload(
        host="127.0.0.1",
        port=8123,
        runtime_paths=SimpleNamespace(as_dict=lambda: {"cache_root": "C:/om/cache"}),
    )
    payload["secret"] = STRONG_SECRET
    payload["nested"] = {"token": STRONG_SECRET}

    module.emit_ready(payload, stream)
    rendered = stream.getvalue()
    decoded = json.loads(rendered)

    assert rendered.endswith("\n")
    assert rendered.count("\n") == 1
    assert decoded["event"] == "ENGINE_READY"
    assert decoded["host"] == "127.0.0.1"
    assert decoded["pid"] == module.os.getpid()
    assert decoded["launcher_pid"] == module.os.getppid()
    assert "secret" not in rendered.lower()
    assert STRONG_SECRET not in rendered
    assert decoded["nested"]["token"] == "[redacted]"


def test_serve_configures_uvicorn_protocols_without_auto_imports(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load_entrypoint()
    captured: dict[str, object] = {}
    fake_app = SimpleNamespace(state=SimpleNamespace())
    fake_api = ModuleType("app.api")
    fake_api.app = fake_app

    class FakeConfig:
        def __init__(self, app, **kwargs):
            captured["app"] = app
            captured.update(kwargs)

    class FakeServer:
        def __init__(self, config, *, ready):
            self.config = config
            self.ready = ready
            self.started = True
            self.should_exit = False

        async def serve(self) -> None:
            return None

    monkeypatch.setattr(module, "configure_environment", lambda _args: SimpleNamespace(as_dict=lambda: {}))
    monkeypatch.setattr(module.uvicorn, "Config", FakeConfig)
    monkeypatch.setattr(module, "ReadyServer", FakeServer)
    monkeypatch.setitem(sys.modules, "app.api", fake_api)
    args = SimpleNamespace(
        host="127.0.0.1",
        port=8123,
        log_level="warning",
        ws="websockets-sansio",
        timeout_graceful_shutdown=15,
    )

    exit_code = asyncio.run(module.serve(args))

    assert exit_code == module.EX_OK
    assert captured["app"] is fake_app
    assert captured["http"] == "h11"
    assert captured["ws"] == "websockets-sansio"
    assert captured["lifespan"] == "on"
    assert captured["access_log"] is False
    assert captured["server_header"] is False
