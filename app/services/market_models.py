"""Stable view models returned by the market-data orchestration layer.

Keeping these transport-neutral records outside the orchestration module makes
the public service contract easy to discover and prevents HTTP or connector
details from leaking into callers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from uuid import uuid4

import pandas as pd

from app.core.capabilities import DataState


@dataclass(frozen=True)
class MarketSnapshot:
    chain: pd.DataFrame
    scope: str
    exchanges: tuple[str, ...]
    failures: tuple[str, ...] = ()
    state: DataState = DataState.LIVE
    updated_at: str = ""
    # Snapshot provenance was added after the original transport contract.
    # Keep it optional so existing positional callers remain compatible.
    requested_venues: tuple[str, ...] = ()
    fresh_venues: tuple[str, ...] = ()
    retained_venues: tuple[str, ...] = ()
    failed_venues: tuple[str, ...] = ()
    generation_id: str = ""
    published_at: str = ""
    # Internal reference, never serialized: nonlinear repricing needs the
    # actual components, not the aggregate's median parameters. No frame copy.
    raw_snapshot: MarketSnapshot | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class InstrumentCatalog:
    """Searchable contracts and underlying quotes from active venues."""

    instruments: pd.DataFrame
    quotes: dict[str, float | None]
    exchanges: tuple[str, ...]
    failures: tuple[str, ...] = ()
    state: DataState = DataState.LIVE
    updated_at: str = ""
    generation_id: str = field(default_factory=lambda: uuid4().hex, compare=False)


@dataclass(frozen=True)
class PublicQuotes:
    quotes: dict[str, float | None]
    sources: tuple[str, ...]
    failures: tuple[str, ...] = ()
    state: DataState = DataState.LIVE
    scope: str = "PUBLIC"
    updated_at: str = ""


@dataclass(frozen=True)
class CandleHistory:
    """Internet-first public OHLCV history with an explicit cache state."""

    candles: pd.DataFrame
    symbol: str
    interval: str
    source: str
    state: DataState = DataState.LIVE
    updated_at: str = ""
    attempted_sources: tuple[str, ...] = ()
    failed_sources: tuple[str, ...] = ()
