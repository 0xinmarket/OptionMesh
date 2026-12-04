from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


class RuntimePathError(RuntimeError):
    """Raised when desktop runtime roots would write into installed resources."""


_TRUE_VALUES = {"1", "true", "yes", "on", "desktop"}


@dataclass(frozen=True)
class RuntimePaths:
    project_root: Path
    resource_root: Path
    data_root: Path
    cache_root: Path
    config_root: Path
    log_root: Path
    desktop: bool

    @property
    def metadata_path(self) -> Path:
        return self.data_root / "terminal_metadata.sqlite3"

    def as_dict(self) -> dict[str, str | bool]:
        return {
            "project_root": str(self.project_root),
            "resource_root": str(self.resource_root),
            "data_root": str(self.data_root),
            "cache_root": str(self.cache_root),
            "config_root": str(self.config_root),
            "log_root": str(self.log_root),
            "desktop": self.desktop,
        }


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in _TRUE_VALUES


def _resolve(value: str | os.PathLike[str]) -> Path:
    return Path(value).expanduser().resolve()


def _env_path(environ: dict[str, str], name: str) -> Path | None:
    value = environ.get(name)
    if value:
        return _resolve(value)
    legacy = environ.get(name.replace("_ROOT", "_DIR"))
    return _resolve(legacy) if legacy else None


def _contains(parent: Path, child: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _overlaps(left: Path, right: Path) -> bool:
    return _contains(left, right) or _contains(right, left)


def _default_source_roots(project_root: Path, environ: dict[str, str]) -> dict[str, Path]:
    cache = _env_path(environ, "OPTIONMESH_CACHE_ROOT") or _resolve(project_root / "cache")
    return {
        "data": _env_path(environ, "OPTIONMESH_DATA_ROOT") or cache,
        "cache": cache,
        "config": _env_path(environ, "OPTIONMESH_CONFIG_ROOT") or _resolve(project_root / "config"),
        "log": _env_path(environ, "OPTIONMESH_LOG_ROOT") or _resolve(cache / "logs"),
    }


def _validate_desktop_topology(project: Path, resource: Path, roots: dict[str, Path | None]) -> None:
    installed = {"project": project, "resource": resource}
    for label, root in roots.items():
        assert root is not None
        for installed_label, installed_root in installed.items():
            if _overlaps(installed_root, root):
                raise RuntimePathError(
                    f"Desktop {label} root must not overlap installed {installed_label} resources: {root}"
                )
    seen: dict[Path, str] = {}
    for label, root in roots.items():
        assert root is not None
        other = seen.get(root)
        if other is not None:
            raise RuntimePathError(f"Desktop {label} root must be distinct from {other} root: {root}")
        seen[root] = label


def resolve_runtime_paths(
    *,
    project_root: Path | None = None,
    resource_root: Path | None = None,
    environ: dict[str, str] | None = None,
    desktop: bool | None = None,
) -> RuntimePaths:
    env = dict(os.environ if environ is None else environ)
    project = _resolve(project_root or Path(__file__).resolve().parents[2])
    resource = _resolve(resource_root or env.get("OPTIONMESH_RESOURCE_ROOT") or project)
    is_desktop = _truthy(env.get("OPTIONMESH_DESKTOP")) if desktop is None else desktop

    if is_desktop:
        missing = [
            name
            for name in (
                "OPTIONMESH_DATA_ROOT",
                "OPTIONMESH_CACHE_ROOT",
                "OPTIONMESH_CONFIG_ROOT",
                "OPTIONMESH_LOG_ROOT",
            )
            if _env_path(env, name) is None
        ]
        if missing:
            raise RuntimePathError(
                "Desktop runtime requires explicit writable roots: "
                + ", ".join(missing)
            )
        roots = {
            "data": _env_path(env, "OPTIONMESH_DATA_ROOT"),
            "cache": _env_path(env, "OPTIONMESH_CACHE_ROOT"),
            "config": _env_path(env, "OPTIONMESH_CONFIG_ROOT"),
            "log": _env_path(env, "OPTIONMESH_LOG_ROOT"),
        }
        _validate_desktop_topology(project, resource, roots)
    else:
        roots = _default_source_roots(project, env)

    return RuntimePaths(
        project_root=project,
        resource_root=resource,
        data_root=roots["data"],  # type: ignore[arg-type]
        cache_root=roots["cache"],  # type: ignore[arg-type]
        config_root=roots["config"],  # type: ignore[arg-type]
        log_root=roots["log"],  # type: ignore[arg-type]
        desktop=is_desktop,
    )


def validate_runtime_directories(paths: RuntimePaths, *, create: bool = False) -> None:
    for root in (paths.data_root, paths.cache_root, paths.config_root, paths.log_root):
        if root.exists() and not root.is_dir():
            raise RuntimePathError(f"Runtime path is not a directory: {root}")
        if create:
            root.mkdir(parents=True, exist_ok=True)
        if not root.exists():
            raise RuntimePathError(f"Runtime directory does not exist: {root}")
        probe = root / ".optionmesh-write-test"
        try:
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError as error:
            raise RuntimePathError(f"Runtime directory is not writable: {root}") from error