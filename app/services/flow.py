"""Side attribution, interval aggregation and rule-based flow alerts."""
from __future__ import annotations

import logging
import os

import numpy as np
import pandas as pd

from app.data.schemas import expiry_timestamp, timestamp_ns_series
from app.services.greeks import black_scholes


LOG = logging.getLogger(__name__)
FLOW_ALERT_WINDOW_MS = max(1_000, int(os.getenv("OPTIONS_CRYPTO_FLOW_ALERT_WINDOW_MS", "120000")))
FLOW_ALERT_MINIMUM_COUNT = max(2, int(os.getenv("OPTIONS_CRYPTO_FLOW_ALERT_MINIMUM_COUNT", "3")))
FLOW_ALERT_MINIMUM_PREMIUM_USD = max(0.0, float(os.getenv("OPTIONS_CRYPTO_FLOW_ALERT_MINIMUM_PREMIUM_USD", "1000")))
FLOW_DEBUG = os.getenv("OPTIONS_CRYPTO_FLOW_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}


def classify_side(trades: pd.DataFrame, epsilon: float = 1e-9) -> pd.DataFrame:
    result = trades.copy()
    observed = result.get("side", pd.Series("", index=result.index)).astype(str).str.upper().replace({"BUY": "ASK", "SELL": "BID"})
    result["side"] = observed
    if {"bid", "ask", "price"}.issubset(result.columns):
        price = pd.to_numeric(result["price"], errors="coerce").replace([np.inf, -np.inf], np.nan)
        bid = pd.to_numeric(result["bid"], errors="coerce").replace([np.inf, -np.inf], np.nan)
        ask = pd.to_numeric(result["ask"], errors="coerce").replace([np.inf, -np.inf], np.nan)
        # An exchange-provided taker side is authoritative. Quote inference is
        # only a fallback for feeds that omit it.
        needs_inference = ~observed.isin(["ASK", "BID"])
        valid_quote = needs_inference & price.gt(0) & bid.notna() & ask.notna() & ask.ge(bid) & bid.gt(0)
        result.loc[valid_quote, "side"] = "MID"
        at_ask, at_bid = price.ge(ask - epsilon), price.le(bid + epsilon)
        result.loc[valid_quote & at_ask & ~at_bid, "side"] = "ASK"
        result.loc[valid_quote & at_bid & ~at_ask, "side"] = "BID"
    return result


def attach_observed_side_volumes(trades: pd.DataFrame) -> pd.DataFrame:
    """Attach factual print-volume and premium splits per venue contract.

    Public trade feeds generally do not expose order-book quote sizes.  The
    resulting fields therefore describe the ASK/BID/neutral transaction volume
    observed in this response window and are explicitly labelled as such.
    """
    if trades.empty:
        return trades.copy()
    result = classify_side(trades)
    keys = [column for column in ("exchange", "instrument") if column in result]
    if len(keys) != 2 or "size" not in result:
        return result
    size = pd.to_numeric(result["size"], errors="coerce").replace([np.inf, -np.inf], np.nan).abs()
    premium = _premium_usd(result).abs()
    bid_side = result["side"].eq("BID")
    ask_side = result["side"].eq("ASK")
    neutral_side = ~result["side"].isin(["BID", "ASK"])
    working = result.assign(
        _bid_volume=size.where(bid_side, 0.0),
        _ask_volume=size.where(ask_side, 0.0),
        _neutral_volume=size.where(neutral_side, 0.0),
        _bid_volume_observed=bid_side.astype("int64"),
        _ask_volume_observed=ask_side.astype("int64"),
        _neutral_volume_observed=neutral_side.astype("int64"),
        _bid_volume_measured=size.where(bid_side).notna().astype("int64"),
        _ask_volume_measured=size.where(ask_side).notna().astype("int64"),
        _neutral_volume_measured=size.where(neutral_side).notna().astype("int64"),
        _bid_premium_usd=premium.where(bid_side, 0.0),
        _ask_premium_usd=premium.where(ask_side, 0.0),
        _neutral_premium_usd=premium.where(neutral_side, 0.0),
        _bid_premium_observed=bid_side.astype("int64"),
        _ask_premium_observed=ask_side.astype("int64"),
        _neutral_premium_observed=neutral_side.astype("int64"),
        _bid_premium_measured=premium.where(bid_side).notna().astype("int64"),
        _ask_premium_measured=premium.where(ask_side).notna().astype("int64"),
        _neutral_premium_measured=premium.where(neutral_side).notna().astype("int64"),
    )
    split = working.groupby(keys, as_index=False).agg(
        bid_volume=("_bid_volume", "sum"),
        ask_volume=("_ask_volume", "sum"),
        neutral_volume=("_neutral_volume", "sum"),
        _bid_volume_observed=("_bid_volume_observed", "sum"),
        _ask_volume_observed=("_ask_volume_observed", "sum"),
        _neutral_volume_observed=("_neutral_volume_observed", "sum"),
        _bid_volume_measured=("_bid_volume_measured", "sum"),
        _ask_volume_measured=("_ask_volume_measured", "sum"),
        _neutral_volume_measured=("_neutral_volume_measured", "sum"),
        # Coverage counts below restore unavailable premiums after native sums.
        bid_premium_usd=("_bid_premium_usd", "sum"),
        ask_premium_usd=("_ask_premium_usd", "sum"),
        neutral_premium_usd=("_neutral_premium_usd", "sum"),
        _bid_premium_observed=("_bid_premium_observed", "sum"),
        _ask_premium_observed=("_ask_premium_observed", "sum"),
        _neutral_premium_observed=("_neutral_premium_observed", "sum"),
        _bid_premium_measured=("_bid_premium_measured", "sum"),
        _ask_premium_measured=("_ask_premium_measured", "sum"),
        _neutral_premium_measured=("_neutral_premium_measured", "sum"),
    )
    for metric in ("volume", "premium"):
        suffix = "" if metric == "volume" else "_usd"
        for side in ("bid", "ask", "neutral"):
            observed = split[f"_{side}_{metric}_observed"]
            measured = split[f"_{side}_{metric}_measured"]
            split.loc[observed.gt(measured), f"{side}_{metric}{suffix}"] = np.nan
        for side, opposite in (("bid", "ask"), ("ask", "bid")):
            no_side_observation = split[f"_{side}_{metric}_observed"].eq(0)
            no_opposite_measurement = split[f"_{opposite}_{metric}_measured"].eq(0)
            split.loc[no_side_observation & no_opposite_measurement, f"{side}_{metric}{suffix}"] = np.nan
        no_neutral_observation = split[f"_neutral_{metric}_observed"].eq(0)
        no_bid_or_ask_measurement = split[f"_bid_{metric}_measured"].add(split[f"_ask_{metric}_measured"]).eq(0)
        split.loc[no_neutral_observation & no_bid_or_ask_measurement, f"neutral_{metric}{suffix}"] = np.nan
    split = split.drop(columns=[
        column for column in split.columns
        if column.startswith("_") and (column.endswith("_observed") or column.endswith("_measured"))
    ])
    observed_columns = (
        "bid_volume", "ask_volume", "neutral_volume",
        "bid_premium_usd", "ask_premium_usd", "neutral_premium_usd",
    )
    result = result.drop(columns=[column for column in observed_columns if column in result])
    result = result.merge(split, on=keys, how="left")
    result["quote_volume_basis"] = "OBSERVED_PRINTS"
    result["side_premium_basis"] = "OBSERVED_PRINTS"
    return result


def _premium_usd(trades: pd.DataFrame) -> pd.Series:
    if "premium_usd" in trades:
        return pd.to_numeric(trades["premium_usd"], errors="coerce").replace([np.inf, -np.inf], np.nan)
    # Native price * size is not necessarily USD and may omit the contract
    # multiplier. Missing conversions must remain missing, never relabelled USD.
    return pd.Series(float("nan"), index=trades.index, dtype="float64")


def real_option_print_mask(trades: pd.DataFrame) -> pd.Series:
    """Identify factual option fills without requiring a USD conversion.

    A public print is factual when it has a venue contract identity, a valid
    exchange timestamp, a positive native fill size and price, and an option
    side/type when that field is provided.  ``premium_usd`` is deliberately
    not part of this mask: a genuine provider print can be factual even when a
    venue does not expose enough metadata to convert it to dollars.  Alert
    rules that use a dollar threshold report that second limitation
    separately through :func:`flow_alert_diagnostics`.
    """
    if trades.empty:
        return pd.Series(False, index=trades.index, dtype="bool")
    valid = pd.Series(True, index=trades.index, dtype="bool")
    for column in ("exchange", "instrument"):
        if column not in trades:
            return pd.Series(False, index=trades.index, dtype="bool")
        valid &= trades[column].fillna("").astype(str).str.strip().ne("")
    if "timestamp" not in trades:
        return pd.Series(False, index=trades.index, dtype="bool")
    valid &= pd.to_datetime(trades["timestamp"], errors="coerce", utc=True).notna()
    for column in ("size", "price"):
        if column not in trades:
            return pd.Series(False, index=trades.index, dtype="bool")
        number = pd.to_numeric(trades[column], errors="coerce").replace([np.inf, -np.inf], np.nan)
        valid &= (number.abs() if column == "size" else number).gt(0)
    if "option_type" in trades:
        option_type = trades["option_type"].fillna("").astype(str).str.upper()
        valid &= option_type.isin(("C", "P", "CALL", "PUT"))
    return valid


def flow_alert_diagnostics(
    trades: pd.DataFrame,
    *,
    window_ms: int = FLOW_ALERT_WINDOW_MS,
    minimum_count: int = FLOW_ALERT_MINIMUM_COUNT,
    minimum_premium: float = FLOW_ALERT_MINIMUM_PREMIUM_USD,
) -> dict[str, object]:
    """Return non-sensitive stage counters for the Flow Alert pipeline."""
    real_mask = real_option_print_mask(trades)
    premium = _premium_usd(trades).abs()
    timestamps = pd.to_datetime(trades.get("timestamp"), errors="coerce", utc=True)
    real = trades.loc[real_mask]
    diagnostics: dict[str, object] = {
        "incoming_prints": int(len(trades)),
        "real_option_prints": int(real_mask.sum()),
        "rejected_prints": int((~real_mask).sum()),
        "usd_convertible_prints": int((real_mask & premium.notna()).sum()),
        "venues": sorted(real.get("exchange", pd.Series(dtype="object")).dropna().astype(str).str.lower().unique().tolist()),
        "underlyings": int(real.get("underlying", pd.Series(dtype="object")).dropna().astype(str).str.upper().nunique()),
        "contracts": int(real.get("instrument", pd.Series(dtype="object")).dropna().astype(str).nunique()),
        "window_ms": int(window_ms),
        "minimum_count": int(minimum_count),
        "minimum_premium_usd": float(minimum_premium),
        "observed_from": timestamps.min().isoformat() if timestamps.notna().any() else None,
        "observed_to": timestamps.max().isoformat() if timestamps.notna().any() else None,
    }
    if FLOW_DEBUG:
        sample_columns = [column for column in ("exchange", "underlying", "instrument", "timestamp", "price", "size", "side", "premium_usd") if column in trades]
        # The flag is opt-in, so emit at INFO: the standard launcher captures
        # INFO in cache/logs without requiring a second logging-level switch.
        LOG.info("flow-alert stage=prefilter diagnostics=%s sample=%s", diagnostics, trades.loc[:, sample_columns].head(3).to_dict("records"))
    return diagnostics


def interval_flow(trades: pd.DataFrame, interval_minutes: int = 5) -> pd.DataFrame:
    # A market-wide cache may be recovering while the collector republishes
    # its canonical trade snapshot.  A partial watermark frame (for example
    # only ``exchange`` and ``timestamp``) is not an option-print dataset and
    # must produce an honest empty result rather than a 500 response.
    if trades.empty or not {"timestamp", "size"}.issubset(trades.columns):
        return pd.DataFrame()
    frame = trades.copy()
    timestamps = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)
    frame = frame.loc[timestamps.notna()].copy()
    if frame.empty:
        return pd.DataFrame()
    frame["bucket"] = timestamps.loc[frame.index].dt.floor(f"{interval_minutes}min")
    frame = classify_side(frame)
    frame["premium_usd"] = _premium_usd(frame).abs()
    frame["signed_premium_usd"] = np.select(
        [frame["side"].eq("ASK"), frame["side"].eq("BID")],
        [frame["premium_usd"], -frame["premium_usd"]],
        default=0.0,
    )
    frame["signed_premium_usd"] = frame["signed_premium_usd"].where(frame["premium_usd"].notna())
    size = pd.to_numeric(frame["size"], errors="coerce").replace([np.inf, -np.inf], np.nan).abs()
    frame["size"] = size
    frame["ask_volume"] = size.where(frame["side"].eq("ASK"), 0.0)
    frame["bid_volume"] = size.where(frame["side"].eq("BID"), 0.0)
    frame["neutral_volume"] = size.where(~frame["side"].isin(["ASK", "BID"]), 0.0)
    frame["ask_trade"] = frame["side"].eq("ASK").astype(float)
    frame["bid_trade"] = frame["side"].eq("BID").astype(float)
    frame["neutral_trade"] = (~frame["side"].isin(["ASK", "BID"])).astype(float)
    fill_source = frame["price_usd"] if "price_usd" in frame else pd.Series(float("nan"), index=frame.index)
    fill = pd.to_numeric(fill_source, errors="coerce").replace([np.inf, -np.inf], np.nan)
    fill = fill.where(fill.ge(0))
    frame["avg_fill_numerator"] = fill * size
    frame["avg_fill_weight"] = size.where(fill.notna())
    group_columns = [column for column in ("exchange", "underlying", "instrument", "option_type", "bucket") if column in frame.columns]
    # Native grouped reductions avoid invoking Python lambdas for thousands of
    # contract buckets. Explicit counts preserve N/A when a venue did not
    # provide a USD-convertible premium instead of silently turning it to 0.
    aggregation: dict[str, object] = dict(
        volume=("size", "sum"),
        premium_usd=("premium_usd", "sum"),
        premium_observations=("premium_usd", "count"),
        net_premium_usd=("signed_premium_usd", "sum"),
        net_premium_observations=("signed_premium_usd", "count"),
        size_observations=("size", "count"),
        ask_volume=("ask_volume", "sum"), bid_volume=("bid_volume", "sum"), neutral_volume=("neutral_volume", "sum"),
        ask_trade_pct=("ask_trade", "mean"), bid_trade_pct=("bid_trade", "mean"),
        neutral_trade_pct=("neutral_trade", "mean"),
        avg_fill_numerator=("avg_fill_numerator", "sum"),
        avg_fill_weight=("avg_fill_weight", "sum"),
    )
    for column in ("dte", "strike", "underlying_price", "price_usd", "price", "open_interest", "open_interest_underlying", "volume_24h"):
        if column in frame.columns:
            aggregation[column] = (column, "median")
    result = frame.groupby(group_columns, as_index=False).agg(**aggregation)
    result["avg_fill"] = result.pop("avg_fill_numerator").div(result.pop("avg_fill_weight").where(lambda values: values.gt(0)))
    result.loc[result.pop("premium_observations").eq(0), "premium_usd"] = float("nan")
    result.loc[result.pop("net_premium_observations").eq(0), "net_premium_usd"] = float("nan")
    missing_size = result.pop("size_observations").eq(0)
    result.loc[missing_size, ["volume", "ask_volume", "bid_volume", "neutral_volume"]] = float("nan")
    total_volume = result["ask_volume"] + result["bid_volume"] + result["neutral_volume"]
    result["ask_volume_pct"] = result["ask_volume"].div(total_volume.where(total_volume.gt(0)))
    result["bid_volume_pct"] = result["bid_volume"].div(total_volume.where(total_volume.gt(0)))
    result["neutral_volume_pct"] = result["neutral_volume"].div(total_volume.where(total_volume.gt(0)))
    result["ask_pct"] = result["ask_trade_pct"]
    result["bid_pct"] = result["bid_trade_pct"]
    return result


def overview_flow_buckets(trades: pd.DataFrame, interval_minutes: int = 5) -> pd.DataFrame:
    """Build compact factual candles for the Overview flow chart.

    The browser used to download and join thousands of individual prints before
    it could draw a single bar. This aggregation keeps observed venue values,
    but reduces the payload to one row per time bucket. Some native feeds encode
    direction in the sign of ``size``; volume and gross premium are magnitudes,
    while aggressor side carries the direction.
    """
    columns = [
        "timestamp", "price", "calls", "puts", "call_premium", "put_premium",
        "bullish", "neutral", "bearish", "premium", "net_premium", "trades",
    ]
    if trades.empty:
        return pd.DataFrame(columns=columns)

    frame = classify_side(trades)
    timestamps = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True)
    frame = frame.loc[timestamps.notna()].copy()
    if frame.empty:
        return pd.DataFrame(columns=columns)
    frame["timestamp"] = timestamps.loc[frame.index].dt.floor(f"{interval_minutes}min")

    size = pd.to_numeric(frame.get("size", pd.Series(float("nan"), index=frame.index)), errors="coerce").replace([np.inf, -np.inf], np.nan).abs()
    multiplier = pd.to_numeric(
        frame.get("contract_multiplier", pd.Series(float("nan"), index=frame.index)), errors="coerce"
    ).replace([np.inf, -np.inf], np.nan)
    frame["observed_volume"] = (size * multiplier.where(multiplier.gt(0))).replace([np.inf, -np.inf], np.nan)
    frame["observed_premium"] = _premium_usd(frame).abs()
    option_type = frame.get("option_type", pd.Series("", index=frame.index)).astype(str).str.upper()
    is_call = option_type.isin(["C", "CALL"])
    is_put = option_type.isin(["P", "PUT"])
    side = frame.get("side", pd.Series("", index=frame.index)).astype(str).str.upper()
    bullish = (is_call & side.eq("ASK")) | (is_put & side.eq("BID"))
    bearish = (is_call & side.eq("BID")) | (is_put & side.eq("ASK"))
    neutral = ~(bullish | bearish)

    frame["calls"] = frame["observed_volume"].where(is_call, 0.0)
    frame["puts"] = frame["observed_volume"].where(is_put, 0.0)
    frame["call_premium"] = frame["observed_premium"].where(is_call, 0.0)
    frame["put_premium"] = frame["observed_premium"].where(is_put, 0.0)
    frame["bullish"] = frame["observed_volume"].where(bullish, 0.0)
    frame["neutral"] = frame["observed_volume"].where(neutral, 0.0)
    frame["bearish"] = frame["observed_volume"].where(bearish, 0.0)
    frame["net_premium"] = frame["observed_premium"].where(bullish, 0.0) - frame["observed_premium"].where(bearish, 0.0)
    frame["price"] = pd.to_numeric(frame.get("underlying_price"), errors="coerce")

    result = frame.groupby("timestamp", as_index=False).agg(
        price=("price", "median"),
        calls=("calls", lambda values: values.sum(min_count=len(values))),
        puts=("puts", lambda values: values.sum(min_count=len(values))),
        call_premium=("call_premium", lambda values: values.sum(min_count=1)),
        put_premium=("put_premium", lambda values: values.sum(min_count=1)),
        bullish=("bullish", lambda values: values.sum(min_count=len(values))),
        neutral=("neutral", lambda values: values.sum(min_count=len(values))),
        bearish=("bearish", lambda values: values.sum(min_count=len(values))),
        premium=("observed_premium", lambda values: values.sum(min_count=1)),
        net_premium=("net_premium", lambda values: values.sum(min_count=1)),
        trades=("observed_volume", "size"),
    )
    return result.sort_values("timestamp").reset_index(drop=True)[columns]


def repeated_hits(
    trades: pd.DataFrame,
    window_ms: int = FLOW_ALERT_WINDOW_MS,
    minimum_count: int = FLOW_ALERT_MINIMUM_COUNT,
    minimum_premium: float = FLOW_ALERT_MINIMUM_PREMIUM_USD,
) -> pd.DataFrame:
    if trades.empty:
        return pd.DataFrame(columns=["instrument", "timestamp", "count", "premium", "rule"])
    # REST option-trade pages are sampled and commonly have one-second
    # timestamps.  The former 100 ms / five-hit rule was stricter than the
    # resolution of several factual feeds, so no cluster could ever qualify.
    # Use a short rolling observation window while retaining contract, venue
    # and aggressor side as the grouping identity.  No synthetic rows are
    # introduced and every emitted alert still refers to observed fills.
    work = classify_side(trades.loc[real_option_print_mask(trades)].copy())
    if work.empty:
        return pd.DataFrame(columns=["exchange", "instrument", "underlying", "timestamp", "count", "premium_usd", "rule"])
    work["premium_usd"] = _premium_usd(work).abs()
    alerts: list[dict[str, object]] = []
    identity_columns = [column for column in ("exchange", "instrument", "side") if column in work.columns]
    if not identity_columns:
        identity_columns = ["instrument"]
    for identity, group in work.sort_values("timestamp").groupby(identity_columns, sort=False):
        if len(group) < minimum_count:
            continue
        identity_values = identity if isinstance(identity, tuple) else (identity,)
        identity_record = dict(zip(identity_columns, identity_values))
        timestamps = pd.to_datetime(group["timestamp"], errors="coerce", utc=True)
        valid = timestamps.notna()
        group = group.loc[valid]
        timestamps_ns = timestamp_ns_series(timestamps.loc[valid], index=group.index).to_numpy()
        premiums = pd.to_numeric(group["premium_usd"], errors="coerce").to_numpy(dtype=float)
        prices = pd.to_numeric(group.get("price"), errors="coerce").to_numpy(dtype=float)
        underlyings = group.get("underlying", pd.Series(None, index=group.index)).to_numpy()
        original_timestamps = group["timestamp"].to_numpy()
        left = 0
        running_premium = 0.0
        finite_premium_count = 0
        emitted_left = -1
        window_ns = int(window_ms * 1_000_000)
        for right in range(len(group)):
            if np.isfinite(premiums[right]):
                running_premium += premiums[right]
                finite_premium_count += 1
            while left <= right and timestamps_ns[right] - timestamps_ns[left] > window_ns:
                if np.isfinite(premiums[left]):
                    running_premium -= premiums[left]
                    finite_premium_count -= 1
                left += 1
            count = right - left + 1
            if count >= minimum_count and finite_premium_count > 0 and running_premium >= minimum_premium and left != emitted_left:
                cluster_prices = prices[left:right + 1]
                finite_prices = cluster_prices[np.isfinite(cluster_prices)]
                differences = np.diff(finite_prices)
                rule = "RepeatedHits"
                if finite_prices.size >= 2 and np.all(differences >= 0) and finite_prices[-1] > finite_prices[0]:
                    rule = "RepeatedHitsAscendingFill"
                elif finite_prices.size >= 2 and np.all(differences <= 0) and finite_prices[-1] < finite_prices[0]:
                    rule = "RepeatedHitsDescendingFill"
                alerts.append({
                    **identity_record,
                    "underlying": underlyings[right],
                    "timestamp": original_timestamps[right],
                    "count": count,
                    "premium_usd": running_premium,
                    "rule": rule,
                })
                emitted_left = left
    result = pd.DataFrame(alerts)
    if FLOW_DEBUG:
        LOG.info(
            "flow-alert stage=pattern-match real_prints=%d alerts=%d window_ms=%d minimum_count=%d minimum_premium_usd=%.2f",
            len(work), len(result), window_ms, minimum_count, minimum_premium,
        )
    return result


def _empty_delta_flow(coverage: dict[str, object] | None = None, *, by_venue: bool = False) -> pd.DataFrame:
    columns = ["bucket", "option_type", "signed_delta_usd", "premium_usd", "spot_price", "eligible_prints"]
    if by_venue:
        columns.insert(1, "venue")
    result = pd.DataFrame(columns=columns)
    result.attrs["delta_flow_coverage"] = coverage or {
        "method": "TRADE_RETAINED_INPUTS_BLACK_SCHOLES",
        "received_trades": 0,
        "eligible_trades": 0,
        "excluded_trades": 0,
        "coverage_ratio": None,
        "missing_reasons": {},
        "required_fields": [
            "timestamp", "expiry", "strike", "option_type", "mark_iv",
            "underlying_price", "contract_multiplier", "size", "side",
        ],
    }
    return result


def _missing_reason_counts(frame: pd.DataFrame, masks: dict[str, pd.Series]) -> dict[str, int]:
    return {
        reason: int(mask.reindex(frame.index, fill_value=False).sum())
        for reason, mask in masks.items()
        if int(mask.reindex(frame.index, fill_value=False).sum()) > 0
    }


def delta_flow(
    trades: pd.DataFrame,
    _chain_with_greeks: pd.DataFrame | None = None,
    interval_minutes: int = 5,
    *,
    group_by_venue: bool = False,
) -> pd.DataFrame:
    """Aggregate signed delta notional using only fields retained on each trade.

    Historical prints must be causal: a current option chain or freshly
    calculated Greek must not alter old buckets.  Delta is recomputed from the
    trade's own observed timestamp, expiry, strike, side, IV, spot and
    multiplier. Rows missing those causal inputs are excluded with diagnostics.
    """
    if trades.empty:
        return _empty_delta_flow(by_venue=group_by_venue)
    frame = classify_side(trades)
    timestamps = pd.to_datetime(frame.get("timestamp", pd.Series(pd.NaT, index=frame.index)), errors="coerce", utc=True)
    option_type = frame.get("option_type", pd.Series("", index=frame.index)).astype(str).str.upper().str.strip()
    option_type = option_type.replace({"CALL": "C", "PUT": "P"}).str[:1]
    strike = pd.to_numeric(frame.get("strike", pd.Series(float("nan"), index=frame.index)), errors="coerce").replace([np.inf, -np.inf], np.nan)
    mark_iv = pd.to_numeric(frame.get("mark_iv", pd.Series(float("nan"), index=frame.index)), errors="coerce").replace([np.inf, -np.inf], np.nan)
    spot = pd.to_numeric(frame.get("underlying_price", pd.Series(float("nan"), index=frame.index)), errors="coerce").replace([np.inf, -np.inf], np.nan)
    multiplier = pd.to_numeric(frame.get("contract_multiplier", pd.Series(float("nan"), index=frame.index)), errors="coerce").replace([np.inf, -np.inf], np.nan)
    size = pd.to_numeric(frame.get("size", pd.Series(float("nan"), index=frame.index)), errors="coerce").replace([np.inf, -np.inf], np.nan)
    side = frame.get("side", pd.Series("", index=frame.index)).astype(str).str.upper()
    expiry = frame.get("expiry", pd.Series("", index=frame.index))
    expiry_text = expiry.fillna("").astype(str)
    parsed_expiry = pd.to_datetime(
        expiry_text.map({value: expiry_timestamp(value) for value in expiry_text.unique()}),
        errors="coerce",
        utc=True,
    )
    dte = ((parsed_expiry - timestamps).dt.total_seconds() / 86_400).clip(lower=0)
    masks = {
        "missing_timestamp": timestamps.isna(),
        "missing_expiry": expiry.isna() | expiry.astype(str).str.strip().isin(["", "nan", "NaT", "None"]),
        "missing_strike": strike.isna() | strike.le(0),
        "missing_option_type": ~option_type.isin(["C", "P"]),
        "missing_mark_iv": mark_iv.isna() | mark_iv.le(0),
        "missing_underlying_price": spot.isna() | spot.le(0),
        "missing_contract_multiplier": multiplier.isna() | multiplier.le(0),
        "missing_size": size.isna() | size.eq(0),
        "missing_side": ~side.isin(["ASK", "BID"]),
        "expired_or_missing_dte": dte.isna() | dte.le(0),
    }
    eligible = pd.Series(True, index=frame.index)
    for mask in masks.values():
        eligible &= ~mask
    received = int(len(frame))
    eligible_count = int(eligible.sum())
    venues = frame.get("exchange", pd.Series("unknown", index=frame.index)).fillna("unknown").astype(str).str.lower().str.strip()
    venue_coverage: dict[str, dict[str, object]] = {}
    for venue in sorted(venue for venue in venues.unique() if venue):
        venue_mask = venues.eq(venue)
        venue_received = int(venue_mask.sum())
        venue_eligible = int((venue_mask & eligible).sum())
        venue_coverage[venue] = {
            "received_trades": venue_received,
            "eligible_trades": venue_eligible,
            "excluded_trades": venue_received - venue_eligible,
            "coverage_ratio": round(venue_eligible / venue_received, 6) if venue_received else None,
            "missing_reasons": _missing_reason_counts(frame.loc[venue_mask], masks),
        }
    coverage = {
        "method": "TRADE_RETAINED_INPUTS_BLACK_SCHOLES",
        "received_trades": received,
        "eligible_trades": eligible_count,
        "excluded_trades": received - eligible_count,
        "coverage_ratio": round(eligible_count / received, 6) if received else None,
        "missing_reasons": _missing_reason_counts(frame, masks),
        "by_venue": venue_coverage,
        "contributor_venues": sorted(venue for venue, item in venue_coverage.items() if int(item["eligible_trades"]) > 0),
        "required_fields": [
            "timestamp", "expiry", "strike", "option_type", "mark_iv",
            "underlying_price", "contract_multiplier", "size", "side",
        ],
    }
    if eligible_count <= 0:
        return _empty_delta_flow(coverage, by_venue=group_by_venue)
    work = frame.loc[eligible].copy()
    work["option_type"] = option_type.loc[eligible]
    work["strike"] = strike.loc[eligible]
    work["dte"] = dte.loc[eligible]
    work["mark_iv"] = mark_iv.loc[eligible]
    work["underlying_price"] = spot.loc[eligible]
    work["contract_multiplier"] = multiplier.loc[eligible]
    priced = black_scholes(work)
    delta = pd.to_numeric(priced.get("delta"), errors="coerce")
    direction = np.select([work["side"].eq("ASK"), work["side"].eq("BID")], [1.0, -1.0], default=0.0)
    notional = direction * delta * size.loc[work.index].abs() * work["contract_multiplier"] * work["underlying_price"]
    valid_delta = delta.notna() & np.isfinite(delta) & np.isfinite(notional)
    if not bool(valid_delta.all()):
        coverage["missing_reasons"] = dict(coverage["missing_reasons"])
        coverage["missing_reasons"]["invalid_delta_inputs"] = int((~valid_delta).sum())
        invalid_venues = venues.loc[work.index].loc[~valid_delta].value_counts()
        by_venue = coverage.get("by_venue")
        if isinstance(by_venue, dict):
            for venue, count in invalid_venues.items():
                venue_item = by_venue.get(str(venue))
                if not isinstance(venue_item, dict):
                    continue
                missing = dict(venue_item.get("missing_reasons") or {})
                missing["invalid_delta_inputs"] = int(count)
                eligible_for_venue = max(0, int(venue_item.get("eligible_trades") or 0) - int(count))
                received_for_venue = int(venue_item.get("received_trades") or 0)
                venue_item.update({
                    "eligible_trades": eligible_for_venue,
                    "excluded_trades": received_for_venue - eligible_for_venue,
                    "coverage_ratio": round(eligible_for_venue / received_for_venue, 6) if received_for_venue else None,
                    "missing_reasons": missing,
                })
            coverage["contributor_venues"] = sorted(
                venue for venue, item in by_venue.items()
                if isinstance(item, dict) and int(item.get("eligible_trades") or 0) > 0
            )
        work = work.loc[valid_delta].copy()
        delta = delta.loc[valid_delta]
        coverage["eligible_trades"] = int(len(work))
        coverage["excluded_trades"] = received - int(len(work))
        coverage["coverage_ratio"] = round(int(len(work)) / received, 6) if received else None
    if work.empty:
        return _empty_delta_flow(coverage, by_venue=group_by_venue)
    work["signed_delta_usd"] = notional.loc[work.index]
    work["premium_usd"] = _premium_usd(work).abs()
    work["spot_price"] = work["underlying_price"]
    work["bucket"] = pd.to_datetime(work["timestamp"], utc=True).dt.floor(f"{interval_minutes}min")
    if group_by_venue:
        work["venue"] = venues.loc[work.index].replace("", "unknown")
    group_columns = ["bucket", "option_type"]
    if group_by_venue:
        group_columns.insert(1, "venue")
    result = work.groupby(group_columns, as_index=False).agg(
        signed_delta_usd=("signed_delta_usd", lambda values: pd.to_numeric(values, errors="coerce").sum(min_count=1)),
        premium_usd=("premium_usd", lambda values: pd.to_numeric(values, errors="coerce").sum(min_count=1)),
        spot_price=("spot_price", "median"),
        eligible_prints=("signed_delta_usd", "size"),
    )
    result.attrs["delta_flow_coverage"] = coverage
    return result


def aggregate_delta_flow(raw: pd.DataFrame) -> pd.DataFrame:
    """Derive the consolidated Delta Flow view from one validated RAW generation."""
    coverage = dict(raw.attrs.get("delta_flow_coverage") or {})
    if raw.empty:
        return _empty_delta_flow(coverage)
    result = raw.groupby(["bucket", "option_type"], as_index=False).agg(
        signed_delta_usd=("signed_delta_usd", lambda values: pd.to_numeric(values, errors="coerce").sum(min_count=1)),
        premium_usd=("premium_usd", lambda values: pd.to_numeric(values, errors="coerce").sum(min_count=1)),
        spot_price=("spot_price", "median"),
        eligible_prints=("eligible_prints", "sum"),
        venues=("venue", lambda values: sorted({str(value) for value in values if str(value)})),
    )
    result.attrs["delta_flow_coverage"] = coverage
    return result
