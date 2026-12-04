"""Pure dataframe transformations shared by market-data services.

These functions have no network, cache, credential, or global-state side
effects.  They are deliberately small so normalization rules can be tested in
isolation from the venue orchestration code.
"""
from __future__ import annotations

from typing import Protocol

import pandas as pd

from app.data.schemas import deduplicate_trade_events, enrich_usd_notional, expiry_timestamp, normalize_expiry, okx_contract_multiplier, option_parts


SETTLEMENT_ONLY_UNDERLYINGS = frozenset({"USD", "USDC", "USDT"})
DERIVE_COMPACT_VOLUME_CUTOVER = pd.Timestamp("2026-08-11T00:00:00Z")


class FrameRepository(Protocol):
    def latest_frame(self, layer: str, exchange: str, dataset: str) -> pd.DataFrame: ...


def repair_catalog_underlyings(frame: pd.DataFrame) -> pd.DataFrame:
    """Reparse venue symbols so settlement currencies never become assets."""
    if frame.empty or "instrument" not in frame.columns:
        return frame
    repaired = frame.copy()
    parsed = repaired["instrument"].astype(str).map(option_parts)
    for column in ("underlying", "expiry", "strike", "option_type"):
        values = parsed.map(lambda item: item.get(column))
        if column == "underlying" and {"exchange", "native_index", "underlying"}.issubset(repaired.columns):
            # CoinCall's first token is an index (BTCUSD), not the base asset.
            # Its connector verifies the explicit base against index metadata;
            # preserve that evidence instead of guessing a currency suffix.
            existing = repaired["underlying"].astype("string").str.upper()
            native_index = repaired["native_index"].astype("string").str.upper()
            verified = (repaired["exchange"].eq("coincall") & values.eq(native_index)
                        & existing.notna() & existing.ne("") & existing.ne(native_index)
                        & ~existing.isin(SETTLEMENT_ONLY_UNDERLYINGS))
            values = values.where(~verified.fillna(False), existing)
        if column == "expiry":
            existing = repaired.get("expiry", pd.Series("", index=repaired.index))
            if "source_expiry" in repaired:
                native = repaired["source_expiry"]
                existing = native.where(native.map(expiry_timestamp).notna(), existing)
            values = existing.where(existing.map(expiry_timestamp).notna(), values).map(normalize_expiry)
        valid = values.notna() if column == "strike" else values.notna() & values.astype(str).ne("")
        repaired.loc[valid, column] = values.loc[valid]
    if "underlying" in repaired:
        repaired["underlying"] = repaired["underlying"].astype(str).str.upper()
        repaired = repaired.loc[~repaired["underlying"].isin(SETTLEMENT_ONLY_UNDERLYINGS)]
    return repaired.reset_index(drop=True)


def repair_normalized_price_conventions(frame: pd.DataFrame) -> pd.DataFrame:
    """Repair persisted rows written before quote-currency metadata existed.

    Deribit inverse contracts are quoted in the underlying, but ``BASE_USDC``
    contracts are quoted directly in USDC. OKX ``*_USD_UM-*`` contracts are
    likewise already quoted in USD-like units. Older cache files scaled these
    stable-margined families by spot, which can create impossible consolidated
    quotes. RAW payloads remain immutable; only normalized comparison columns
    are corrected here.
    """
    if frame.empty or not {"exchange", "instrument"}.issubset(frame.columns):
        return frame
    repaired = frame.copy()
    # Sanitize legacy cache rows written before venue IV sentinels were
    # normalized. Raw payloads stay immutable; only the canonical view changes.
    if "mark_iv" in repaired.columns:
        mark_iv = pd.to_numeric(repaired["mark_iv"], errors="coerce")
        repaired["mark_iv"] = mark_iv.mask(mark_iv.le(0) | mark_iv.ge(999))

    if {"bid", "ask"}.issubset(repaired.columns):
        bid = pd.to_numeric(repaired["bid"], errors="coerce")
        ask = pd.to_numeric(repaired["ask"], errors="coerce")
        crossed = bid.notna() & ask.notna() & bid.gt(ask)
        repaired["bbo_crossed"] = crossed
        if "quality_flags" not in repaired:
            repaired["quality_flags"] = ""
        flags = repaired["quality_flags"].fillna("").astype(str)
        repaired.loc[crossed, "quality_flags"] = flags.loc[crossed].map(
            lambda value: value if "crossed_quote" in value.split("|") else "|".join(filter(None, (value, "crossed_quote")))
        )
    exchange = repaired["exchange"].astype(str).str.lower()
    instrument = repaired["instrument"].astype(str).str.upper()
    quote = repaired.get("quote_currency", pd.Series("", index=repaired.index)).astype(str).str.upper()
    settlement = repaired.get("settlement_currency", pd.Series("", index=repaired.index)).astype(str).str.upper()
    stable_deribit = exchange.eq("deribit") & (
        instrument.str.contains("_USDC-") | quote.isin({"USD", "USDC", "USDT"})
    )
    stable_okx = exchange.eq("okx") & (
        instrument.str.contains("_UM-", regex=False) | settlement.isin({"USD", "USDC", "USDT"})
    )
    stable_quoted = stable_deribit | stable_okx
    for native, usd in (("bid", "bid_usd"), ("ask", "ask_usd"), ("mark", "mark_usd"), ("last", "last_usd")):
        if native in repaired.columns:
            repaired.loc[stable_quoted, usd] = pd.to_numeric(repaired.loc[stable_quoted, native], errors="coerce")
    repaired.loc[stable_quoted, "price_currency"] = "USD"

    # Deribit and Bybit option OI/volume are base-currency amounts. Minimum
    # lots or physical contract sizes are not another scale factor for these feeds.
    base_quantity = exchange.isin({"deribit", "bybit"})
    parsed = instrument.loc[base_quantity].map(option_parts)
    valid_option = parsed.map(lambda item: bool(item["underlying"]) and item["strike"] > 0
                              and pd.notna(expiry_timestamp(item["expiry"]))).astype(bool)
    base_quantity.loc[base_quantity] = valid_option
    if base_quantity.any():
        multiplier = pd.to_numeric(repaired.get("contract_multiplier", pd.Series(float("nan"), index=repaired.index)), errors="coerce")
        legacy = base_quantity & multiplier.ne(1)
        quantity_columns = ("open_interest_underlying", "volume_underlying", "oi_notional_usd", "volume_notional_usd")
        for column in ("contract_multiplier", *quantity_columns):
            if column in repaired and legacy.any():
                diagnostic = f"legacy_{column}"
                repaired[diagnostic] = repaired.get(diagnostic, pd.Series(float("nan"), index=repaired.index)).combine_first(
                    repaired[column].where(legacy)
                )
        repaired.loc[base_quantity, "contract_multiplier"] = 1.0
        repaired.loc[base_quantity, "quantity_unit"] = "UNDERLYING"
        inputs = repaired.loc[base_quantity].copy()
        for column in ("underlying_price", "open_interest", "volume_24h"):
            if column not in inputs:
                inputs[column] = float("nan")
        inverse = exchange.eq("deribit") & ~stable_quoted
        quantities = enrich_usd_notional(inputs, price_is_underlying=inverse.loc[base_quantity])
        for column in quantity_columns:
            repaired.loc[base_quantity, column] = quantities[column]

    okx = exchange.eq("okx")
    if okx.any():
        inputs = repaired.loc[okx].copy()
        for column in ("contract_value", "contract_size_multiplier", "contract_value_currency",
                       "underlying_price", "open_interest", "volume_24h"):
            if column not in inputs:
                inputs[column] = float("nan")
        base = instrument.loc[okx].map(option_parts).map(lambda item: item["underlying"])
        inputs["contract_multiplier"] = [
            okx_contract_multiplier(value, factor, currency, asset)
            for value, factor, currency, asset in zip(
                inputs.contract_value, inputs.contract_size_multiplier, inputs.contract_value_currency, base)
        ]
        quantities = enrich_usd_notional(inputs, price_is_underlying=~stable_quoted.loc[okx])
        for column in ("contract_multiplier", "open_interest_underlying", "volume_underlying",
                       "oi_notional_usd", "volume_notional_usd", "premium_notional_usd"):
            if column in repaired:
                previous = repaired.loc[okx, column]
                changed = previous.notna() & (quantities[column].isna() | previous.ne(quantities[column]))
                if changed.any():
                    legacy = f"legacy_{column}"
                    repaired.loc[okx, legacy] = repaired.get(legacy, pd.Series(float("nan"), index=repaired.index)).loc[okx].combine_first(previous.where(changed))
            repaired.loc[okx, column] = quantities[column]

    # Before the cutover, the compact Derive key "v" (USD notional) was stored
    # as contract volume and was then multiplied by spot again. RAW payloads
    # remain immutable; repair only normalized cache rows written by that build.
    received_source = repaired["received_timestamp"] if "received_timestamp" in repaired else pd.Series(pd.NaT, index=repaired.index)
    received = pd.to_datetime(received_source, errors="coerce", utc=True)
    if "normalization_revision" in repaired:
        revision = pd.to_numeric(repaired["normalization_revision"], errors="coerce").fillna(0)
        legacy_derive = exchange.eq("derive") & revision.lt(2)
    else:
        legacy_derive = exchange.eq("derive") & (received.isna() | received.lt(DERIVE_COMPACT_VOLUME_CUTOVER))
    if legacy_derive.any() and {"volume_24h", "underlying_price"}.issubset(repaired.columns):
        legacy_notional = pd.to_numeric(repaired.loc[legacy_derive, "volume_24h"], errors="coerce")
        spot = pd.to_numeric(repaired.loc[legacy_derive, "underlying_price"], errors="coerce")
        contracts = legacy_notional.div(spot.where(spot.gt(0)))
        repaired.loc[legacy_derive, "volume_24h"] = contracts
        repaired.loc[legacy_derive, "volume_underlying"] = contracts
        repaired.loc[legacy_derive, "volume_notional_usd"] = legacy_notional

    # Older Paradex cache rows treated the venue's documented USD turnover as
    # base-asset quantity. Repair the canonical cache without editing RAW.
    basis = repaired.get("volume_24h_basis", pd.Series("", index=repaired.index)).fillna("").astype(str)
    legacy_paradex = exchange.eq("paradex") & basis.ne("underlying_equivalent_from_reported_usd")
    if legacy_paradex.any() and {"volume_24h", "underlying_price"}.issubset(repaired.columns):
        reported_usd = pd.to_numeric(repaired.loc[legacy_paradex, "volume_24h"], errors="coerce")
        spot = pd.to_numeric(repaired.loc[legacy_paradex, "underlying_price"], errors="coerce")
        underlying = reported_usd.div(spot.where(spot.gt(0)))
        repaired.loc[legacy_paradex, "volume_reported_usd"] = reported_usd
        repaired.loc[legacy_paradex, "volume_24h"] = underlying
        repaired.loc[legacy_paradex, "volume_underlying"] = underlying
        repaired.loc[legacy_paradex, "volume_notional_usd"] = reported_usd
        repaired.loc[legacy_paradex, "volume_24h_basis"] = "underlying_equivalent_from_reported_usd"

    # Old Delta tickers already reported underlying-equivalent option volume.
    # The former connector treated it as contracts and multiplied it twice.
    legacy_delta = exchange.eq("delta") & basis.ne("delta_ticker_underlying_divided_by_multiplier")
    if legacy_delta.any() and {"volume_24h", "contract_multiplier"}.issubset(repaired.columns):
        reported = pd.to_numeric(repaired.loc[legacy_delta, "volume_24h"], errors="coerce")
        multiplier = pd.to_numeric(repaired.loc[legacy_delta, "contract_multiplier"], errors="coerce")
        repaired.loc[legacy_delta, "volume_24h"] = reported.div(multiplier.where(multiplier.gt(0)))
        repaired.loc[legacy_delta, "volume_underlying"] = reported
        if "underlying_price" in repaired:
            spot = pd.to_numeric(repaired.loc[legacy_delta, "underlying_price"], errors="coerce")
            repaired.loc[legacy_delta, "volume_notional_usd"] = reported * spot
        repaired.loc[legacy_delta, "volume_24h_basis"] = "delta_ticker_underlying_divided_by_multiplier"

    # Gate contract.trade_size is not a 24-hour volume. Old cache rows must
    # not keep exposing that cumulative value while the public trade window
    # is being collected or when it is temporarily unavailable.
    legacy_gate = exchange.eq("gate") & basis.ne("public_rest_trades_24h")
    for column in ("volume_24h", "volume_underlying", "volume_notional_usd"):
        if column in repaired:
            repaired.loc[legacy_gate, column] = float("nan")

    # Backfill derived fields only after legacy venue volumes have been
    # repaired; otherwise old Derive rows would multiply USD notional by spot
    # a second time. RAW payloads remain unchanged.
    if {"mark_usd", "volume_underlying"}.issubset(repaired.columns):
        price = pd.to_numeric(repaired["mark_usd"], errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
        volume = pd.to_numeric(repaired["volume_underlying"], errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
        repaired["premium_notional_usd"] = (price.where(price.gt(0)) * volume.where(volume.ge(0))).replace(
            [float("inf"), -float("inf")], float("nan")
        )
        forward = repaired.get("pricing_basis", pd.Series("", index=repaired.index)).eq("FORWARD_PREMIUM")
        if forward.any():
            repaired["forward_value_notional_usd"] = repaired["premium_notional_usd"].where(forward)
            repaired.loc[forward, "premium_notional_usd"] = float("nan")
    return repaired


def deduplicate_trades(frame: pd.DataFrame, *, copy: bool = True) -> pd.DataFrame:
    """Deduplicate mixed old/new schemas without collapsing legacy rows."""
    return deduplicate_trade_events(frame, copy=copy)


def timestamp_coverage(frame: pd.DataFrame) -> tuple[str | None, str | None]:
    if frame.empty or "timestamp" not in frame.columns:
        return None, None
    values = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True).dropna()
    return (values.min().isoformat(), values.max().isoformat()) if not values.empty else (None, None)


def canonical_candles(rows: list[dict[str, object]], symbol: str, interval: str, source: str) -> pd.DataFrame:
    columns = ["timestamp", "open", "high", "low", "close", "volume"]
    frame = pd.DataFrame(rows, columns=columns)
    if frame.empty:
        return pd.DataFrame(columns=[*columns, "symbol", "interval", "source"])
    frame["timestamp"] = pd.to_datetime(
        pd.to_numeric(frame["timestamp"], errors="coerce"), unit="ms", errors="coerce", utc=True
    )
    for column in columns[1:]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=columns).loc[lambda value: value["close"].gt(0)]
    frame = frame.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
    frame["symbol"] = symbol
    frame["interval"] = interval
    frame["source"] = source
    return frame.reset_index(drop=True)


def cached_underlying_frame(
    repository: FrameRepository, exchange: str, dataset: str, symbol: str
) -> pd.DataFrame:
    """Read a real persisted observation for one underlying, without writes."""
    matcher = getattr(repository, "latest_matching_frame", None)
    if callable(matcher):
        return matcher("normalized", exchange, dataset, "underlying", symbol)
    cached = repository.latest_frame("normalized", exchange, dataset)
    if cached.empty or "underlying" not in cached.columns:
        return pd.DataFrame()
    return cached.loc[cached["underlying"].astype(str).str.upper().eq(symbol.upper())].copy()


def attach_previous_chain_metrics(current: pd.DataFrame, previous: pd.DataFrame) -> pd.DataFrame:
    """Attach comparable prior OI/volume values to a current normalized chain."""
    if previous.empty or not {"instrument", "open_interest"}.issubset(previous.columns):
        return current
    previous = repair_normalized_price_conventions(previous)
    columns = [
        column
        for column in ("instrument", "open_interest", "volume_24h", "oi_notional_usd", "mark", "timestamp")
        if column in previous.columns
    ]
    prior_rows = previous[columns]
    if "timestamp" in prior_rows.columns:
        prior_rows = prior_rows.sort_values("timestamp")
    lookup = prior_rows.drop_duplicates("instrument", keep="last").rename(
        columns={
            "open_interest": "previous_open_interest",
            "volume_24h": "previous_volume_24h",
            "oi_notional_usd": "previous_oi_notional_usd",
            "mark": "previous_mark",
        }
    )
    result = current.merge(lookup.drop(columns=["timestamp"], errors="ignore"), on="instrument", how="left")
    result["oi_change"] = pd.to_numeric(result["open_interest"], errors="coerce") - pd.to_numeric(
        result["previous_open_interest"], errors="coerce"
    )
    multiplier = pd.to_numeric(result.get("contract_multiplier"), errors="coerce")
    result["previous_open_interest_underlying"] = pd.to_numeric(
        result["previous_open_interest"], errors="coerce"
    ) * multiplier
    result["oi_change_underlying"] = result["open_interest_underlying"] - result["previous_open_interest_underlying"]
    if "previous_volume_24h" in result:
        result["previous_volume_underlying"] = pd.to_numeric(
            result["previous_volume_24h"], errors="coerce"
        ) * multiplier
    if "previous_oi_notional_usd" in result:
        result["oi_notional_change_usd"] = pd.to_numeric(result["oi_notional_usd"], errors="coerce") - pd.to_numeric(
            result["previous_oi_notional_usd"], errors="coerce"
        )
    return result
