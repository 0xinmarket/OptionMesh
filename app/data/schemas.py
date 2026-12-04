"""Canonical schemas and safe helpers for options market records."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from math import isfinite
from typing import Any

import pandas as pd

from app.core.quant_conventions import DATE_ONLY_EXPIRY_HOUR_UTC

CHAIN_COLUMNS = [
    "exchange", "instrument", "contract_id", "canonical_instrument_id",
    "underlying", "expiry", "strike", "option_type",
    "bid", "ask", "mark", "last", "mark_iv", "open_interest", "volume_24h",
    "underlying_price", "contract_multiplier", "price_currency", "bid_usd", "ask_usd",
    "mark_usd", "last_usd", "oi_notional_usd", "volume_notional_usd",
    "premium_notional_usd", "timestamp",
]
TRADE_COLUMNS = [
    "exchange", "instrument", "contract_id", "canonical_instrument_id",
    "event_id", "trade_id", "trade_sequence",
    "venue_sequence", "underlying", "expiry", "strike", "option_type", "price",
    "size", "side", "mark_iv", "contract_multiplier", "price_currency",
    "underlying_price", "price_usd", "premium_usd", "timestamp",
]
SCHEMA_VERSION = 2
_INSTRUMENT = re.compile(
    r"^(?P<underlying>[A-Z0-9]+)(?:_(?P<quote>[A-Z0-9]+))?-(?:USD(?:_[A-Z0-9]+)?-)?"
    r"(?P<expiry>\d{6,8}[A-Z]*|\d{1,2}[A-Z]{3}\d{2})-"
    r"(?P<strike>\d+(?:[D._]\d+)?)-(?P<option_type>[CP])(?:-[A-Z]+)?$"
)


def option_parts(instrument: str, fallback_underlying: str = "") -> dict[str, Any]:
    text = str(instrument or "").upper()
    match = _INSTRUMENT.match(text)
    if match:
        values = match.groupdict()
        # Deribit USDC-settled contracts use BASE_USDC as the first token and
        # encode decimal strikes with ``d`` (for example AVAX_USDC-...-6d1-C).
        # BASE remains the option underlying; USDC is only quote/settlement.
        return {"underlying": values["underlying"], "expiry": values["expiry"], "strike": float(values["strike"].replace("D", ".").replace("_", ".")), "option_type": values["option_type"]}
    parts = text.split("-")
    return {"underlying": fallback_underlying.upper(), "expiry": "", "strike": float("nan"), "option_type": parts[-1] if parts[-1:] and parts[-1] in {"C", "P"} else ""}


def empty_chain() -> pd.DataFrame:
    return pd.DataFrame(columns=CHAIN_COLUMNS)


def empty_trades() -> pd.DataFrame:
    return pd.DataFrame(columns=TRADE_COLUMNS)


def utc_timestamp(value: Any = None) -> pd.Timestamp:
    if value is None:
        return pd.Timestamp.now(tz="UTC")
    if isinstance(value, (int, float)):
        # Providers currently mix seconds (Gate), milliseconds (Deribit), and
        # microseconds (Delta).  Infer the unit from magnitude instead of
        # silently turning a valid timestamp into a date thousands of years out.
        absolute = abs(float(value))
        unit = "s" if absolute < 1e11 else "ms" if absolute < 1e14 else "us" if absolute < 1e17 else "ns"
        if isinstance(value, int):
            return pd.Timestamp(value, unit=unit, tz="UTC").as_unit("ns")
        return pd.to_datetime(value, unit=unit, utc=True)
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        digits = len(value.strip().lstrip("-"))
        unit = "s" if digits <= 10 else "ms" if digits <= 13 else "us" if digits <= 16 else "ns"
        return pd.Timestamp(int(value), unit=unit, tz="UTC").as_unit("ns")
    # Hot socket clocks are scalars; avoid the vector parser and keep ns bounds.
    if isinstance(value, str) and len(value) >= 19 and value[4] == "-" and value[7] == "-" and value[10] in "T ":
        timestamp = pd.Timestamp(value).as_unit("ns")
        return timestamp.tz_localize("UTC") if timestamp.tzinfo is None else timestamp.tz_convert("UTC")
    return pd.to_datetime(value, utc=True)


def timestamp_ns_series(values: Any, index: pd.Index | None = None) -> pd.Series:
    """Return UTC nanosecond timestamps, independent of source datetime unit."""
    if isinstance(values, pd.Series):
        timestamps = pd.to_datetime(values, errors="coerce", utc=True)
    else:
        timestamps = pd.Series(pd.to_datetime(values, errors="coerce", utc=True), index=index)
    if not isinstance(timestamps, pd.Series):
        timestamps = pd.Series(timestamps, index=index)
    try:
        timestamps = timestamps.dt.as_unit("ns")
    except (AttributeError, TypeError, ValueError):
        timestamps = pd.Series(pd.DatetimeIndex(timestamps).as_unit("ns"), index=timestamps.index)
    return timestamps.astype("int64").where(timestamps.notna(), -1)


def numeric(value: Any) -> float:
    try:
        return float(value) if value not in (None, "") else float("nan")
    except (TypeError, ValueError):
        return float("nan")


def _identity_value(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (TypeError, ValueError):
            pass
    return str(value).strip()


def canonical_trade_event_ids(trades: pd.DataFrame) -> pd.Series:
    """Build a venue-scoped trade identity suitable for REST/WS deduplication."""
    if trades.empty:
        return pd.Series(dtype="object", index=trades.index)
    exchange = trades.get("exchange", pd.Series("", index=trades.index)).map(_identity_value).str.lower()
    instrument = trades.get("instrument", pd.Series("", index=trades.index)).map(_identity_value).str.upper()
    explicit = trades.get("event_id", pd.Series("", index=trades.index)).map(_identity_value)
    result = pd.Series("", index=trades.index, dtype="object")
    mask = explicit.ne("")
    expected_prefix = exchange + "|" + instrument + "|"
    scoped = pd.Series(
        [
            bool(value) and (value.startswith(prefix) or value.startswith("heuristic:"))
            for value, prefix in zip(explicit, expected_prefix)
        ],
        index=trades.index,
        dtype="bool",
    )
    result.loc[mask & scoped] = explicit.loc[mask & scoped]
    needs_scope = mask & ~scoped
    result.loc[needs_scope] = exchange.loc[needs_scope] + "|" + instrument.loc[needs_scope] + "|event_id:" + explicit.loc[needs_scope]
    if result.ne("").all():
        return result
    for column in ("trade_id", "trade_sequence", "venue_sequence", "sequence"):
        if column not in trades:
            continue
        values = trades[column].map(_identity_value)
        mask = result.eq("") & values.ne("")
        result.loc[mask] = exchange.loc[mask] + "|" + instrument.loc[mask] + f"|{column}:" + values.loc[mask]
    if result.eq("").any():
        timestamp = pd.to_datetime(
            trades.get("timestamp", pd.Series(pd.NaT, index=trades.index)),
            errors="coerce",
            utc=True,
        ).map(lambda value: value.isoformat() if pd.notna(value) else "")
        pieces = [
            exchange,
            instrument,
            timestamp,
            trades.get("price", pd.Series("", index=trades.index)).map(_identity_value),
            trades.get("size", pd.Series("", index=trades.index)).map(_identity_value),
            trades.get("side", pd.Series("", index=trades.index)).map(_identity_value).str.upper(),
        ]
        fallback = pieces[0]
        for piece in pieces[1:]:
            fallback = fallback + "|" + piece
        result.loc[result.eq("")] = "heuristic:" + fallback.loc[result.eq("")]
    return result


def canonical_contract_ids(frame: pd.DataFrame) -> pd.Series:
    """Build a RAW contract identity that keeps venue settlement books separate."""
    if frame.empty:
        return pd.Series(dtype="object", index=frame.index)
    def normalized(column: str, uppercase: bool = True) -> pd.Series:
        values = frame.get(column, pd.Series("", index=frame.index))
        if values.dtype == object:
            try:
                unique = values.unique()
            except TypeError:
                unique = ()  # Unhashable native values keep scalar semantics.
            if len(unique) and all(isinstance(value, str) for value in unique):
                # Normalize repeated contract strings once, without a global cache.
                return values.map({value: (_identity_value(value).upper() if uppercase
                                           else _identity_value(value).lower()) for value in unique})
        identities = values.map(_identity_value)
        return identities.str.upper() if uppercase else identities.str.lower()

    exchange = normalized("exchange", False)
    instrument = normalized("instrument")
    settlement = normalized("settlement_currency")
    quote = normalized("quote_currency")
    settlement = settlement.where(settlement.ne(""), quote)
    result = exchange + "|" + instrument + "|" + settlement
    missing = instrument.eq("")
    if missing.any():
        fallback = exchange.loc[missing] + "|" + frame.get("underlying", pd.Series("", index=frame.index)).loc[missing].map(_identity_value).str.upper()
        fallback = fallback + "|" + frame.get("expiry", pd.Series("", index=frame.index)).loc[missing].map(_identity_value).str.upper()
        fallback = fallback + "|" + frame.get("strike", pd.Series("", index=frame.index)).loc[missing].map(_identity_value)
        fallback = fallback + "|" + frame.get("option_type", pd.Series("", index=frame.index)).loc[missing].map(_identity_value).str.upper()
        result.loc[missing] = fallback
    return result


def with_trade_event_ids(trades: pd.DataFrame, *, copy: bool = True) -> pd.DataFrame:
    """Attach event identity; copy=False requires exclusive frame ownership."""
    result = trades.copy() if copy else trades
    if trades.empty:
        return result
    result["event_id"] = canonical_trade_event_ids(result)
    return result


def deduplicate_trade_events(trades: pd.DataFrame, *, copy: bool = True) -> pd.DataFrame:
    """Keep distinct venue ids; copy=False requires exclusive frame ownership."""
    if trades.empty:
        return trades
    result = with_trade_event_ids(trades, copy=copy)
    result.reset_index(drop=True, inplace=True)
    heuristic = result["event_id"].astype(str).str.startswith("heuristic:")
    heuristic_rows = int(heuristic.sum())
    heuristic_collisions = int(result.loc[heuristic, "event_id"].duplicated(keep="last").sum())
    collisions = result["event_id"].duplicated(keep=False)
    if collisions.any():
        candidates = result.loc[collisions]
        revision = candidates[["event_id"]].copy()
        clocks = []
        for column in ("timestamp", "received_timestamp"):
            if column in candidates:
                revision[column] = timestamp_ns_series(candidates[column])
                clocks.append(column)
        # Clocks decide most replays; hash only revisions still tied at their maxima.
        for column in clocks:
            revision = revision.loc[revision[column].eq(revision.groupby("event_id", sort=False)[column].transform("max"))]
        tied = revision["event_id"].duplicated(keep=False)
        chosen = revision.index[~tied]
        if tied.any():
            canonical = candidates.loc[revision.index[tied]].reindex(columns=sorted(candidates.columns)).apply(lambda column: column.map(repr))
            ties = revision.loc[tied].assign(_revision_hash=pd.util.hash_pandas_object(canonical, index=False, categorize=False))
            winners = ties.sort_values("_revision_hash", kind="stable").drop_duplicates("event_id", keep="last")
            chosen = chosen.union(winners.index, sort=False)
        result = result.loc[~collisions | result.index.isin(chosen)]
    result.reset_index(drop=True, inplace=True)
    result.attrs["heuristic_identity_rows"] = heuristic_rows
    result.attrs["heuristic_identity_collisions"] = heuristic_collisions
    return result


def positive_or_one(value: Any) -> float:
    """Keep the legacy helper name; unknown units never imply one underlying."""
    candidate = numeric(value)
    return candidate if isfinite(candidate) and candidate > 0 else float("nan")


def okx_contract_multiplier(value: Any, multiplier: Any, currency: Any, underlying: Any) -> float:
    """OPTION contracts × ctVal × ctMult, only when ctValCcy is the base asset."""
    base = _identity_value(underlying).upper()
    if not base or _identity_value(currency).upper() != base:
        return float("nan")
    return positive_or_one(positive_or_one(value) * positive_or_one(multiplier))


def iv_percent(value: Any, source_unit: str) -> float:
    """Normalize native IV fields to percent, the app-wide representation."""
    raw = numeric(value)
    if not pd.notna(raw):
        return raw
    if source_unit == "fraction":
        normalized = raw * 100.0
    elif source_unit == "percent":
        normalized = raw
    else:
        raise ValueError(f"Unsupported IV unit: {source_unit}")
    # Several option venues use 0 or 999 as an unavailable-IV sentinel.  Those
    # values must stay missing throughout analytics instead of drawing false
    # zero-volatility lines or 999% spikes.
    return normalized if 0 < normalized < 999 else float("nan")


def enrich_usd_notional(frame: pd.DataFrame, price_is_underlying: bool | pd.Series) -> pd.DataFrame:
    """Add USD-comparable fields while preserving venue-native price/OI values."""
    result = frame.copy()
    multiplier = pd.to_numeric(result.get("contract_multiplier", pd.Series(float("nan"), index=result.index)), errors="coerce")
    multiplier = multiplier.replace([float("inf"), -float("inf")], float("nan")).where(multiplier.gt(0))
    spot = pd.to_numeric(result["underlying_price"], errors="coerce")
    spot = spot.replace([float("inf"), -float("inf")], float("nan")).where(spot.gt(0))
    if isinstance(price_is_underlying, pd.Series):
        underlying_mask = price_is_underlying.reindex(result.index, fill_value=False).astype(bool)
    else:
        underlying_mask = pd.Series(bool(price_is_underlying), index=result.index)
    scale = spot.where(underlying_mask, 1.0)
    if "quote_usd_rate" in result:
        # Product convention: USD, USDT and USDC are equivalent, including forward values.
        fx = pd.to_numeric(result["quote_usd_rate"], errors="coerce").replace(
            [float("inf"), -float("inf")], float("nan")).where(lambda values: values.gt(0))
        supplied = result.get("pricing_basis", pd.Series("", index=result.index)).eq("FORWARD_PREMIUM")
        quote = result.get("quote_currency", result.get("price_currency", pd.Series("USD", index=result.index))).astype(str).str.upper()
        fixed = quote.isin({"USD", "USDT", "USDC"})
        scale = scale.where(~(supplied & ~underlying_mask), fx.where(~fixed, 1.0))
    for source, target in (("bid", "bid_usd"), ("ask", "ask_usd"), ("mark", "mark_usd"), ("last", "last_usd")):
        values = result[source] if source in result.columns else pd.Series(float("nan"), index=result.index)
        result[target] = pd.to_numeric(values, errors="coerce") * scale
    oi = pd.to_numeric(result["open_interest"], errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
    volume = pd.to_numeric(result["volume_24h"], errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
    result["open_interest_underlying"] = oi.where(oi.ge(0)) * multiplier
    result["volume_underlying"] = volume.where(volume.ge(0)) * multiplier
    result["oi_notional_usd"] = result["open_interest_underlying"] * spot
    result["volume_notional_usd"] = result["volume_underlying"] * spot
    if "volume_reported_usd" in result:
        reported_usd = pd.to_numeric(result["volume_reported_usd"], errors="coerce")
        reported_usd = reported_usd.replace([float("inf"), -float("inf")], float("nan")).where(reported_usd.ge(0))
        result["volume_notional_usd"] = reported_usd.combine_first(result["volume_notional_usd"])
    # Premium paid is option price × option quantity. It is deliberately
    # distinct from underlying-equivalent turnover.
    result["premium_notional_usd"] = (
        pd.to_numeric(result["mark_usd"], errors="coerce").where(result["mark_usd"].gt(0))
        * result["volume_underlying"]
    )
    forward = result.get("pricing_basis", pd.Series("", index=result.index)).eq("FORWARD_PREMIUM")
    if forward.any():
        # Futures-style options quote a forward value, not an upfront cash
        # premium. Keep that valuation separate from paid-premium aggregates.
        result["forward_value_notional_usd"] = result["premium_notional_usd"].where(forward)
        result.loc[forward, "premium_notional_usd"] = float("nan")
    comparison_columns = ["bid_usd", "ask_usd", "mark_usd", "last_usd", "open_interest_underlying", "volume_underlying", "oi_notional_usd", "volume_notional_usd", "premium_notional_usd"]
    result[comparison_columns] = result[comparison_columns].replace([float("inf"), -float("inf")], float("nan"))
    result["price_currency"] = underlying_mask.map({True: "UNDERLYING", False: "USD"})
    return result


def enrich_trade_notional(
    trades: pd.DataFrame,
    chain: pd.DataFrame | None = None,
    spot_history: pd.DataFrame | None = None,
    *,
    copy: bool = True,
) -> pd.DataFrame:
    """Calculate USD-comparable trade prices/premia without discarding native fields.

    The venue-specific trade feeds do not always repeat the index price or contract
    multiplier. Contract metadata may be joined by venue and instrument, but a
    spot sample must precede the trade. copy=False requires exclusive ownership.
    Missing conversion inputs remain NaN
    instead of being silently treated as one USD.
    """
    result = trades.copy() if copy else trades
    converted = pd.Series(False, index=result.index)
    for column in ("price_usd", "premium_usd"):
        if column in result:
            converted |= pd.to_numeric(result[column], errors="coerce").notna()
    source = result.get("spot_source", pd.Series("", index=result.index)).fillna("").astype(str).str.strip()
    observed = pd.to_datetime(result.get("spot_observed_at", pd.Series(pd.NaT, index=result.index)), errors="coerce", utc=True)
    unverified_spot = converted & ~(source.ne("") & observed.notna())
    if "underlying_price" in result and unverified_spot.any():
        result["legacy_underlying_price"] = result.get("legacy_underlying_price", pd.Series(float("nan"), index=result.index)).combine_first(
            result["underlying_price"].where(unverified_spot)
        )
        result.loc[unverified_spot, "underlying_price"] = float("nan")
    result["_trade_spot_present"] = pd.to_numeric(
        result.get("underlying_price", pd.Series(float("nan"), index=result.index)), errors="coerce"
    ).gt(0)
    if chain is not None and not chain.empty:
        lookup_columns = [
            column for column in ("exchange", "instrument", "contract_multiplier", "price_currency", "underlying_price")
            if column in chain.columns
        ]
        if {"exchange", "instrument"}.issubset(lookup_columns):
            key_columns = ["_notional_exchange_key", "_notional_instrument_key"]
            lookup = chain[lookup_columns].copy()
            lookup[key_columns[0]] = lookup["exchange"].astype(str).str.strip().str.lower()
            lookup[key_columns[1]] = lookup["instrument"].astype(str).str.strip().str.upper()
            if "timestamp" in chain:
                lookup["_contract_spot_observed_at"] = pd.to_datetime(
                    chain["timestamp"], errors="coerce", utc=True
                )
            lookup = lookup.drop_duplicates(key_columns, keep="last").drop(columns=["exchange", "instrument"])
            # Expand metadata only for missing inputs, not every already
            # documented print in the retained journal. Causal checks below
            # still apply to all rows, including previously converted amounts.
            result.reset_index(drop=True, inplace=True)
            missing_fields = {}
            needs_metadata = pd.Series(False, index=result.index)
            for column in lookup_columns[2:]:
                if column in result:
                    values = result[column]
                    missing = values.isna()
                    if values.dtype == object:
                        missing |= values.astype(str).str.strip().eq("")
                else:
                    missing = pd.Series(True, index=result.index)
                missing_fields[column] = missing
                needs_metadata |= missing
            keys = pd.DataFrame({
                key_columns[0]: result.get("exchange", pd.Series("", index=result.index)).loc[needs_metadata].astype(str).str.strip().str.lower().to_numpy(),
                key_columns[1]: result.get("instrument", pd.Series("", index=result.index)).loc[needs_metadata].astype(str).str.strip().str.upper().to_numpy(),
            })
            matched = keys.merge(lookup, on=key_columns, how="left")
            matched.index = result.index[needs_metadata]
            result.attrs = dict(matched.attrs)
            for column in lookup_columns[2:]:
                if column in result:
                    result[column] = result[column].where(~missing_fields[column], matched[column])
                else:
                    result[column] = matched[column].reindex(result.index)
            if "_contract_spot_observed_at" in matched and "_contract_spot_observed_at" not in result:
                result["_contract_spot_observed_at"] = matched["_contract_spot_observed_at"].reindex(result.index)
            for key in key_columns:
                if key in result:
                    del result[key]
            del keys, matched, lookup, missing_fields, needs_metadata
    if "contract_multiplier" not in result:
        result["contract_multiplier"] = float("nan")
    if "price_currency" not in result:
        result["price_currency"] = ""
    result["spot_source"] = result.get("spot_source", pd.Series("", index=result.index))
    result["spot_observed_at"] = pd.to_datetime(result.get(
        "spot_observed_at", pd.Series(pd.NaT, index=result.index, dtype="datetime64[ns, UTC]")
    ), errors="coerce", utc=True)
    exchanges = result.get("exchange", pd.Series("", index=result.index)).astype(str).str.lower()
    binance = exchanges.eq("binance")
    trade_timestamp = pd.to_datetime(
        result.get("timestamp", pd.Series(pd.NaT, index=result.index)), errors="coerce", utc=True
    )
    explicit_source = result["spot_source"].fillna("").astype(str).str.strip().ne("")
    trade_payload_spot = ~binance & result["_trade_spot_present"] & trade_timestamp.notna() & ~explicit_source
    result.loc[trade_payload_spot, "spot_source"] = "trade_payload"
    result.loc[trade_payload_spot, "spot_observed_at"] = trade_timestamp.loc[trade_payload_spot]
    if binance.any():
        # A current contract snapshot may be newer than the print.  Binance
        # conversion therefore accepts only a preceding factual spot sample.
        result.loc[binance, "underlying_price"] = float("nan")
        result.loc[binance, "spot_source"] = ""
        result.loc[binance, "spot_observed_at"] = pd.NaT
        if spot_history is not None and not spot_history.empty and {"timestamp", "spot"}.issubset(spot_history.columns):
            history = spot_history.copy()
            history["timestamp"] = pd.to_datetime(history["timestamp"], errors="coerce", utc=True)
            history["spot"] = pd.to_numeric(history["spot"], errors="coerce")
            history = history.loc[history["timestamp"].notna() & history["spot"].gt(0)]
            for underlying in result.loc[binance, "underlying"].dropna().astype(str).str.upper().unique():
                indexes = result.index[binance & result.get("underlying", pd.Series("", index=result.index)).astype(str).str.upper().eq(underlying)]
                candidates = history
                if "underlying" in history:
                    candidates = candidates.loc[history["underlying"].astype(str).str.upper().eq(underlying)]
                if not len(indexes) or candidates.empty:
                    continue
                left = pd.DataFrame({"index": indexes, "trade_timestamp": trade_timestamp.loc[indexes]}).dropna().sort_values("trade_timestamp")
                candidates = candidates.rename(columns={"timestamp": "spot_timestamp"}).sort_values("spot_timestamp")
                matched = pd.merge_asof(
                    left, candidates, left_on="trade_timestamp", right_on="spot_timestamp", direction="backward",
                    tolerance=pd.Timedelta(5, unit="min"),
                ).set_index("index")
                result.loc[matched.index, "underlying_price"] = matched["spot"]
                result.loc[matched.index, "spot_observed_at"] = matched["spot_timestamp"]
                result.loc[matched.index, "spot_source"] = matched.get("source", "spot_history")
    chain_spot_at = pd.to_datetime(
        result.get("_contract_spot_observed_at", pd.Series(pd.NaT, index=result.index)), errors="coerce", utc=True
    )
    if "_contract_spot_observed_at" in result:
        del result["_contract_spot_observed_at"]
    spot = pd.to_numeric(result.get("underlying_price", pd.Series(float("nan"), index=result.index)), errors="coerce")
    contract_spot = ~binance & ~result.pop("_trade_spot_present") & spot.gt(0) & chain_spot_at.notna()
    no_source = result["spot_source"].fillna("").astype(str).str.strip().eq("")
    result.loc[contract_spot & no_source, "spot_source"] = "contract_snapshot"
    result.loc[contract_spot & result["spot_observed_at"].isna(), "spot_observed_at"] = chain_spot_at.loc[contract_spot & result["spot_observed_at"].isna()]
    # Contract metadata can enrich any print, but a later market price cannot.
    # Apply the same causal guard to every venue, including retained prints.
    observed_at = pd.to_datetime(result["spot_observed_at"], errors="coerce", utc=True)
    causal_spot = observed_at.notna() & trade_timestamp.notna() & observed_at.le(trade_timestamp)
    spot = spot.replace([float("inf"), -float("inf")], float("nan")).where(causal_spot & spot.gt(0))
    result["underlying_price"] = spot
    native_price = pd.to_numeric(result.get("price", pd.Series(float("nan"), index=result.index)), errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
    native_price = native_price.where(native_price.ge(0))
    multiplier = pd.to_numeric(result["contract_multiplier"], errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
    multiplier = multiplier.where(multiplier.gt(0))
    currency = result["price_currency"].astype(str).str.upper().str.strip()
    # Native option quotation is known even before its chain is published.
    # Repair retained REST/WS prints too; never infer unknown contract sizes.
    instrument = result.get("instrument", pd.Series("", index=result.index)).fillna("").astype(str).str.upper()
    missing_currency = result["price_currency"].isna() | currency.eq("")
    option_name = instrument.str.match(_INSTRUMENT)
    dollar_option = (exchanges.isin({"bybit", "binance"}) & option_name
                     & ~instrument.str.contains("_", regex=False))
    linear_deribit = exchanges.eq("deribit") & option_name & instrument.str.contains("_USDC-", regex=False)
    inverse_deribit = exchanges.eq("deribit") & option_name & instrument.str.match(r"^(BTC|ETH)-")
    currency = currency.mask(missing_currency & (dollar_option | linear_deribit), "USD")
    currency = currency.mask(missing_currency & inverse_deribit, "UNDERLYING")
    known_currency = missing_currency & (dollar_option | linear_deribit | inverse_deribit)
    result.loc[known_currency, "price_currency"] = currency.loc[known_currency]
    in_underlying = currency.eq("UNDERLYING")
    fixed_quote = currency.isin({"USD", "USDT", "USDC"})
    price_inputs = fixed_quote | (in_underlying & spot.gt(0))
    forward = result.get("pricing_basis", pd.Series("", index=result.index)).eq("FORWARD_PREMIUM")
    fx = pd.to_numeric(result.get("quote_usd_rate", pd.Series(float("nan"), index=result.index)), errors="coerce")
    fx_at = pd.to_datetime(result.get("quote_rate_observed_at", pd.Series(pd.NaT, index=result.index)), errors="coerce", utc=True)
    native_quote = result.get("quote_currency", pd.Series("", index=result.index)).astype(str).str.upper()
    causal_fx = forward & ~fixed_quote & currency.eq(native_quote) & fx.gt(0) & fx.lt(float("inf")) & fx_at.notna() & fx_at.le(trade_timestamp)
    causal_fx &= (trade_timestamp - fx_at).le(pd.Timedelta(seconds=120))
    previous_amounts = {column: result[column].copy() for column in ("price_usd", "premium_usd") if column in result}
    result["price_usd"] = native_price.where(~in_underlying, native_price * spot).where(price_inputs)
    result.loc[causal_fx, "price_usd"] = native_price.loc[causal_fx] * fx.loc[causal_fx]
    # Trade amount is a magnitude. A few venues encode aggressor direction in
    # its sign; preserving that sign in USD premium produced negative gross
    # bars and cancelled factual call/put activity in charts.
    size = pd.to_numeric(result.get("size", pd.Series(float("nan"), index=result.index)), errors="coerce").replace([float("inf"), -float("inf")], float("nan")).abs()
    result["premium_usd"] = result["price_usd"] * size * multiplier
    if forward.any():
        result["forward_value_usd"] = result["premium_usd"].where(forward)
        result.loc[forward, "premium_usd"] = float("nan")
    result[["price_usd", "premium_usd"]] = result[["price_usd", "premium_usd"]].replace([float("inf"), -float("inf")], float("nan"))
    for column, previous in previous_amounts.items():
        rejected = result[column].isna() & previous.notna()
        if rejected.any():
            legacy = f"legacy_{column}"
            result[legacy] = result.get(legacy, pd.Series(float("nan"), index=result.index)).combine_first(previous.where(rejected))
    return result


def expiry_timestamp(
    expiry: object,
    default_expiry_hour_utc: int = DATE_ONLY_EXPIRY_HOUR_UTC,
) -> pd.Timestamp:
    """Parse a common crypto-option expiry into its factual UTC timestamp.

    Date-only instrument symbols across the supported crypto venues conventionally
    settle at 08:00 UTC.  An explicit timestamp, when supplied, remains authoritative.
    """
    text = str(expiry or "").upper().strip()
    # Native instrument metadata uses epoch milliseconds (occasionally finer
    # units). Six/eight-digit symbol dates must still use the date parser.
    if (text.isdigit() and len(text) >= 11) or (isinstance(expiry, float) and isfinite(expiry) and expiry >= 1e11):
        try:
            return utc_timestamp(text if text.isdigit() else float(expiry))
        except (ValueError, TypeError, OverflowError):
            return pd.NaT
    # OCT contains a T, but is a date-only instrument token, not an ISO time.
    if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", text):
        try:
            parsed = pd.Timestamp(text)
            return parsed.tz_localize("UTC") if parsed.tzinfo is None else parsed.tz_convert("UTC")
        except (ValueError, TypeError):
            pass
    if re.match(r"^\d{4}-\d{2}-\d{2}", text):
        text = text[:10]
    parsed: datetime | None = None
    for pattern in ("%d%b%y", "%y%m%d", "%Y%m%d", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(text, pattern).replace(hour=default_expiry_hour_utc, tzinfo=timezone.utc)
            break
        except ValueError:
            continue
    if parsed is None:
        return pd.NaT
    return pd.Timestamp(parsed)


def expiry_to_dte(
    expiry: object,
    now: pd.Timestamp | None = None,
    default_expiry_hour_utc: int = DATE_ONLY_EXPIRY_HOUR_UTC,
) -> float:
    """Parse common crypto-option expiries to fractional UTC days."""
    parsed = expiry_timestamp(expiry, default_expiry_hour_utc)
    if pd.isna(parsed):
        return float("nan")
    current = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="UTC")
    current = current.tz_localize("UTC") if current.tzinfo is None else current.tz_convert("UTC")
    # Preserve the fractional day so a contract expiring later today remains
    # identifiable as 0DTE. Expired contracts clamp to zero instead of being
    # incorrectly presented as having one hour remaining.
    return max((pd.Timestamp(parsed) - current).total_seconds() / 86_400, 0.0)


def normalize_expiry(expiry: object) -> str:
    """Return an ISO display key while the immutable RAW payload remains native."""
    text = str(expiry or "").upper().strip()
    parsed = expiry_timestamp(expiry)
    if pd.notna(parsed):
        if (parsed.hour, parsed.minute, parsed.second, parsed.microsecond, parsed.nanosecond) != (DATE_ONLY_EXPIRY_HOUR_UTC, 0, 0, 0, 0):
            return parsed.isoformat()
        return parsed.strftime("%Y-%m-%d")
    return text


def add_dte(frame: pd.DataFrame, now: pd.Timestamp | None = None) -> pd.DataFrame:
    result = frame.copy()
    if "expiry" not in result:
        if not result.empty:
            raise ValueError("Option cohort is missing its expiry identity")
        result["expiry"] = pd.Series(index=result.index, dtype="object")
    current = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="UTC")
    expiry = result["expiry"]
    # Repeated symbols share work only within this call; native scalars keep their parser semantics.
    if "source_expiry" in result:
        native = result["source_expiry"]
        parsed = {value: expiry_timestamp(value) for value in {value for value in native if isinstance(value, str)}}
        valid = native.map(lambda value: parsed[value] if isinstance(value, str) and value in parsed else expiry_timestamp(value)).notna()
        expiry = native.where(valid, expiry)
    dtes = {value: expiry_to_dte(value, current) for value in {value for value in expiry if isinstance(value, str)}}
    result["dte"] = expiry.map(lambda value: dtes[value] if isinstance(value, str) and value in dtes else expiry_to_dte(value, current))
    return result


def canonicalize_observations(frame: pd.DataFrame, *, copy: bool = True) -> pd.DataFrame:
    """Attach factual identity/clocks; copy=False requires exclusive frame ownership."""
    result = frame.copy() if copy else frame
    if "expiry" in result:
        native = result.get("source_expiry", result["expiry"])
        parsed = {value: expiry_timestamp(value) for value in {value for value in native if isinstance(value, str)}}
        valid = native.map(lambda value: parsed[value] if isinstance(value, str) and value in parsed else expiry_timestamp(value)).notna()
        result["source_expiry"] = native.where(valid, result["expiry"])
        # Parquet requires one type per column; preserve token strings and the
        # exact settlement of native epochs without mutating the RAW payload.
        result["source_expiry"] = result["source_expiry"].map(lambda value: value if isinstance(value, str) else normalize_expiry(value))
        expiries = result["source_expiry"]
        normalized = {value: normalize_expiry(value) for value in {value for value in expiries if isinstance(value, str)}}
        result["expiry"] = expiries.map(lambda value: normalized[value] if isinstance(value, str) and value in normalized else normalize_expiry(value))
    result["schema_version"] = SCHEMA_VERSION
    if "exchange" in result and "instrument" in result:
        result["canonical_instrument_id"] = result["exchange"].astype(str).str.lower() + ":" + result["instrument"].astype(str)
    else:
        result["canonical_instrument_id"] = ""
    result["exchange_timestamp"] = result["timestamp"] if "timestamp" in result else pd.NaT
    if "timestamp_source" in result:
        result.loc[result.timestamp_source.eq("LOCAL_RECEIVED_TIME"), "exchange_timestamp"] = pd.NaT
    if "received_timestamp" not in result:
        result["received_timestamp"] = pd.Timestamp.now(tz="UTC")
    for column in ("quote_currency", "settlement_currency"):
        if column not in result:
            result[column] = ""
    result["contract_id"] = canonical_contract_ids(result) if {"exchange", "instrument"}.issubset(result.columns) else ""
    # Share immutable generated strings within this frame, never in a global cache.
    for column in ("canonical_instrument_id", "contract_id"):
        identities = result[column]
        unique = identities.unique()
        if len(unique) < len(identities):
            result[column] = identities.map(dict(zip(unique, unique)))
    result["quality_flags"] = ""
    return result
