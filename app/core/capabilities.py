"""Stable connector capabilities and observable data-service states."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum


class DataState(StrEnum):
    LIVE = "LIVE"
    SYNCHRONIZING = "SYNCHRONIZING"
    PARTIAL_HISTORY = "PARTIAL_HISTORY"
    STALE = "STALE"
    FAILED = "FAILED"


class ContractDataState(StrEnum):
    READY = "READY"
    SYNCHRONIZING = "SYNCHRONIZING"
    PARTIAL = "PARTIAL"
    STALE = "STALE"
    NO_DATA = "NO_DATA"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    ERROR = "ERROR"


@dataclass(frozen=True)
class ConnectorCapabilities:
    public_rest: bool = True
    public_websocket: bool = True
    instrument_discovery: bool = True
    option_chain: bool = True
    trades: bool = True
    open_interest: bool = True
    contract_volume: bool = True
    orderbook: bool = True
    candles: bool = False
    remote_history: str = "venue-limited"

    def as_dict(self) -> dict[str, object]:
        return asdict(self)
