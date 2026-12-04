from __future__ import annotations

from pathlib import Path

import pytest

from app.core.runtime_paths import RuntimePathError, resolve_runtime_paths, validate_runtime_directories


def _desktop_env(root: Path) -> dict[str, str]:
    return {
        "OPTIONMESH_DESKTOP": "1",
        "OPTIONMESH_DATA_ROOT": str(root / "data"),
        "OPTIONMESH_CACHE_ROOT": str(root / "cache"),
        "OPTIONMESH_CONFIG_ROOT": str(root / "config"),
        "OPTIONMESH_LOG_ROOT": str(root / "logs"),
    }


def test_source_defaults_preserve_existing_project_cache_layout(tmp_path: Path) -> None:
    project = tmp_path / "repo"

    paths = resolve_runtime_paths(project_root=project, environ={}, desktop=False)

    assert paths.desktop is False
    assert paths.cache_root == (project / "cache").resolve()
    assert paths.data_root == paths.cache_root
    assert paths.metadata_path == paths.cache_root / "terminal_metadata.sqlite3"
    assert paths.config_root == (project / "config").resolve()
    assert paths.log_root == paths.cache_root / "logs"


def test_desktop_requires_all_runtime_roots(tmp_path: Path) -> None:
    project = tmp_path / "install"

    with pytest.raises(RuntimePathError, match="OPTIONMESH_DATA_ROOT"):
        resolve_runtime_paths(project_root=project, environ={"OPTIONMESH_DESKTOP": "1"}, desktop=True)


def test_desktop_rejects_roots_inside_installed_resources(tmp_path: Path) -> None:
    project = (tmp_path / "install").resolve()
    outside = tmp_path / "user"
    env = _desktop_env(outside)
    env["OPTIONMESH_CACHE_ROOT"] = str(project / "cache")

    with pytest.raises(RuntimePathError, match="overlap installed"):
        resolve_runtime_paths(project_root=project, resource_root=project, environ=env, desktop=True)


def test_desktop_rejects_runtime_parent_of_installed_resources(tmp_path: Path) -> None:
    project = (tmp_path / "install" / "OptionMesh").resolve()
    outside = tmp_path / "user"
    env = _desktop_env(outside)
    env["OPTIONMESH_DATA_ROOT"] = str(tmp_path / "install")

    with pytest.raises(RuntimePathError, match="overlap installed"):
        resolve_runtime_paths(project_root=project, resource_root=project, environ=env, desktop=True)


def test_desktop_rejects_identical_runtime_roots(tmp_path: Path) -> None:
    project = tmp_path / "install"
    env = _desktop_env(tmp_path / "user")
    env["OPTIONMESH_LOG_ROOT"] = env["OPTIONMESH_CACHE_ROOT"]

    with pytest.raises(RuntimePathError, match="distinct"):
        resolve_runtime_paths(project_root=project, resource_root=project, environ=env, desktop=True)


def test_desktop_runtime_directories_are_created_and_writable(tmp_path: Path) -> None:
    project = tmp_path / "install"
    paths = resolve_runtime_paths(project_root=project, environ=_desktop_env(tmp_path / "user"), desktop=True)

    validate_runtime_directories(paths, create=True)

    for root in (paths.data_root, paths.cache_root, paths.config_root, paths.log_root):
        assert root.is_dir()
        assert not (root / ".optionmesh-write-test").exists()


def test_legacy_dir_aliases_are_accepted_but_not_primary_contract(tmp_path: Path) -> None:
    project = tmp_path / "install"
    env = {
        "OPTIONMESH_DESKTOP": "1",
        "OPTIONMESH_DATA_DIR": str(tmp_path / "user" / "data"),
        "OPTIONMESH_CACHE_DIR": str(tmp_path / "user" / "cache"),
        "OPTIONMESH_CONFIG_DIR": str(tmp_path / "user" / "config"),
        "OPTIONMESH_LOG_DIR": str(tmp_path / "user" / "logs"),
    }

    paths = resolve_runtime_paths(project_root=project, environ=env, desktop=True)

    assert paths.data_root == (tmp_path / "user" / "data").resolve()
    assert paths.cache_root == (tmp_path / "user" / "cache").resolve()