from __future__ import annotations

import importlib
from pathlib import Path


def test_runtime_roots_can_be_isolated_with_environment(monkeypatch, tmp_path: Path) -> None:
    import app.core.config as config

    original = config.RUNTIME_PATHS
    monkeypatch.setenv("OPTIONMESH_DATA_ROOT", str(tmp_path / "isolated-data"))
    monkeypatch.setenv("OPTIONMESH_CACHE_ROOT", str(tmp_path / "isolated-cache"))
    monkeypatch.setenv("OPTIONMESH_CONFIG_ROOT", str(tmp_path / "isolated-config"))
    monkeypatch.setenv("OPTIONMESH_LOG_ROOT", str(tmp_path / "isolated-logs"))
    reloaded = importlib.reload(config)
    try:
        assert reloaded.DATA_ROOT == (tmp_path / "isolated-data").resolve()
        assert reloaded.CACHE_ROOT == (tmp_path / "isolated-cache").resolve()
        assert reloaded.CONFIG_ROOT == (tmp_path / "isolated-config").resolve()
        assert reloaded.LOG_ROOT == (tmp_path / "isolated-logs").resolve()
        assert reloaded.METADATA_PATH == reloaded.DATA_ROOT / "terminal_metadata.sqlite3"
    finally:
        monkeypatch.undo()
        importlib.reload(config)
        assert config.RUNTIME_PATHS == original
