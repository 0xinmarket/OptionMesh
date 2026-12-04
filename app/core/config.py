from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.runtime_paths import RuntimePaths, resolve_runtime_paths

RUNTIME_PATHS: RuntimePaths = resolve_runtime_paths()
PROJECT_ROOT = RUNTIME_PATHS.project_root
RESOURCE_ROOT = RUNTIME_PATHS.resource_root
DATA_ROOT = RUNTIME_PATHS.data_root
CACHE_ROOT = RUNTIME_PATHS.cache_root
CONFIG_ROOT = RUNTIME_PATHS.config_root
LOG_ROOT = RUNTIME_PATHS.log_root
METADATA_PATH = RUNTIME_PATHS.metadata_path

MARKET_EXCHANGES = ("deribit", "okx", "bybit", "binance", "gate", "delta", "derive", "paradex", "coincall", "delta_global", "bullish", "thalex")
EXPERIMENTAL_EXCHANGES: tuple[str, ...] = ()


@dataclass(frozen=True)
class AppConfig:
    request_timeout_seconds: int = 15
    # The desktop cache is an acceleration layer, not the market-data archive.
    # Unique facts live longer than reconstructible native payloads/snapshots.
    raw_retention_days: int = 1
    normalized_retention_days: int = 7
    snapshot_retention_days: int = 7
    analytical_retention_days: int = 30
    long_candle_retention_days: int = 3650
    automatic_retention_enabled: bool = True
    local_cache_max_bytes: int = 5 * 1024**3
    local_cache_target_bytes: int = 4 * 1024**3
    refresh_seconds: int = 5


APP_CONFIG = AppConfig()
