"""Factual VI replay and independent, no-lookahead realized-volatility history."""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable

import numpy as np
import pandas as pd

from app.core.quant_conventions import CRYPTO_YEAR_DAYS, VOLATILITY_INDEX_METHODOLOGY_VERSION
from app.services.volatility import volatility_index_calculation, volatility_maturity_frame
from app.services.market_frames import repair_normalized_price_conventions
from app.services.option_history import METRIC_SCHEMA_VERSION, history_scope_id


def rolling_rv(candles: pd.DataFrame, target_days: float, cadence: int, *, now: pd.Timestamp | None = None) -> list[dict]:
    """Same elapsed-time variance as realized_volatility, using prefix sums."""
    if candles.empty or not {"timestamp", "close"}.issubset(candles):
        return []
    now = now if now is not None else pd.Timestamp.now(tz="UTC")
    frame = candles.copy()
    frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True, errors="coerce")
    frame["close"] = pd.to_numeric(frame.close, errors="coerce")
    frame = frame.dropna(subset=["timestamp", "close"])
    frame = frame.loc[np.isfinite(frame.close) & frame.close.gt(0) & (frame.timestamp + pd.Timedelta(seconds=cadence)).le(now)]
    frame = frame.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
    if "source" in frame and not frame.empty:
        frame = frame.loc[frame.source.eq(frame.source.iloc[-1])]
    if len(frame) < 3:
        return []
    # Candle timestamps identify their opening; values become factual at close.
    times = frame.timestamp.astype("datetime64[ns, UTC]").astype("int64").to_numpy() / 1e9 + cadence
    prices = np.log(frame.close.to_numpy(dtype=float))
    elapsed = np.diff(times, prepend=times[0])
    returns = np.diff(prices, prepend=prices[0])
    start = np.searchsorted(times, times - target_days * 86400, side="left")
    count = np.arange(len(times)) - start
    def total(values):
        sums = np.cumsum(values)
        return sums - sums[start]
    seconds = total(elapsed)
    r = total(returns)
    with np.errstate(divide="ignore", invalid="ignore"):
        drift = r / seconds
        residual = total(returns * returns) - 2 * drift * total(returns * elapsed) + drift * drift * total(elapsed * elapsed)
        variance = residual * count / (count - 1) * (CRYPTO_YEAR_DAYS * 86400) / seconds
    minimum = max(12 if cadence == 300 else 7, int(target_days * 86400 / cadence * .85))
    valid = (count + 1 >= minimum) & (seconds >= target_days * .85 * 86400) & np.isfinite(variance)
    largest: deque[int] = deque()
    for index, step in enumerate(elapsed):
        while largest and elapsed[largest[-1]] <= step:
            largest.pop()
        largest.append(index)
        while largest and largest[0] <= start[index]:
            largest.popleft()
        if not largest or elapsed[largest[0]] > cadence * 2 or (index > start[index] and seconds[index] / count[index] < cadence * .5):
            valid[index] = False
    source = str(frame["source"].iloc[-1]) if "source" in frame else "PUBLIC SPOT"
    return [{"timestamp": pd.Timestamp(times[i], unit="s", tz="UTC").isoformat(),
             "value": float(np.sqrt(max(0., variance[i])) * 100), "resolution_seconds": cadence,
             "source": source, "sampling": "5m" if cadence == 300 else "1d"}
            for i in np.flatnonzero(valid) if times[i] >= now.timestamp() - 365 * 86400]


def replay_vi(frames: Iterable[pd.DataFrame], symbol: str, venues: list[str], target_days: float) -> list[dict]:
    """Replay co-observed quotes only; no carry-forward across checkpoints."""
    batches: dict[int, pd.DataFrame] = {}
    for frame in frames:
        if frame.empty or not {"timestamp", "underlying", "exchange", "expiry"}.issubset(frame):
            continue
        rows = frame.loc[frame.underlying.astype(str).str.upper().eq(symbol.upper()) & frame.exchange.astype(str).str.lower().isin(venues)].copy()
        rows = repair_normalized_price_conventions(rows)
        # Keep the full strip, not OI/Greeks/display metadata copied at every
        # checkpoint. Repair legacy price conventions before projecting.
        columns = ("timestamp", "underlying", "exchange", "instrument", "venues", "expiry", "source_expiry",
                   "dte", "strike", "option_type", "bid", "ask", "bid_usd", "ask_usd", "pricing_basis")
        rows = rows.loc[:, [column for column in columns if column in rows]]
        rows["timestamp"] = pd.to_datetime(rows.timestamp, utc=True, errors="coerce")
        rows = rows.dropna(subset=["timestamp"])
        rows = rows.loc[rows.timestamp.le(pd.Timestamp.now(tz="UTC"))]
        if not {"exchange", "instrument"}.issubset(rows):
            continue
        for bucket, group in rows.groupby(rows.timestamp.astype("datetime64[ns, UTC]").astype("int64") // (300 * 10**9)):
            prior = batches.get(int(bucket))
            batch = pd.concat([prior, group], ignore_index=True) if prior is not None else group
            batches[int(bucket)] = batch.sort_values("timestamp", kind="stable").drop_duplicates(["exchange", "instrument"], keep="last")
    points = []
    for bucket in sorted(batches):
        rows = batches.pop(bucket)
        observed = rows.timestamp.max()
        # A delayed venue must not discard the other co-observed quotes. No
        # quote older than two minutes is carried into the reconstructed strip.
        rows = rows.loc[rows.timestamp.ge(observed - pd.Timedelta(seconds=120))].copy()
        rows = volatility_maturity_frame(rows, observed)
        result = volatility_index_calculation(rows, target_days, 0., symbol)
        if result.value is not None and np.isfinite(result.value):
            points.append({"timestamp": observed.isoformat(), "value": float(result.value),
                           "resolution_seconds": 3600, "source": "REPLAYED PUBLIC QUOTES (HOURLY ARCHIVE)", "sampling": "observed"})
    return sorted(points, key=lambda point: point["timestamp"])


def recorded_raw_vi(history: pd.DataFrame, symbol: str, venues: list[str], target_days: float) -> list[dict]:
    """Reuse the identical RAW variance strip already saved by chain analytics.

    Its legacy Drift is based on ATM IV, not VI: deliberately never reuse it.
    Scope includes quant methodology, venues and mode; only current-schema,
    unfiltered RAW 30-day observations are compatible with this calculation.
    """
    required = {"symbol", "scope_id", "metric_schema_version", "timestamp", "vi30", "vi_methodology_version"}
    if target_days != 30 or history.empty or not required.issubset(history):
        return []
    rows = history.loc[
        history.symbol.astype(str).str.upper().eq(symbol.upper())
        & history.scope_id.eq(history_scope_id(symbol, "RAW", venues))
        & pd.to_numeric(history.metric_schema_version, errors="coerce").eq(METRIC_SCHEMA_VERSION)
        & history.vi_methodology_version.eq(VOLATILITY_INDEX_METHODOLOGY_VERSION)
    ].copy()
    rows["timestamp"] = pd.to_datetime(rows.timestamp, utc=True, errors="coerce")
    rows["vi30"] = pd.to_numeric(rows.vi30, errors="coerce")
    now = pd.Timestamp.now(tz="UTC")
    rows = rows.loc[rows.timestamp.between(now - pd.Timedelta(days=365), now) & np.isfinite(rows.vi30) & rows.vi30.gt(0)]
    return [{"timestamp": row.timestamp.isoformat(), "value": float(row.vi30),
             "resolution_seconds": 900, "source": "RECORDED RAW VARIANCE STRIP", "sampling": "observed"}
            for row in rows.sort_values("timestamp").drop_duplicates("timestamp", keep="last").itertuples()]


def independent_histories(history: list[dict], intraday: pd.DataFrame, daily: pd.DataFrame,
                          target_days: float, replay: list[dict] = ()) -> dict:
    vi = {point["timestamp"]: point for point in replay}
    for row in history:
        value = row.get("vi")
        if row.get("timestamp") and value is not None and np.isfinite(value):
            stamp = pd.Timestamp(row["timestamp"]).isoformat()
            vi[stamp] = {"timestamp": stamp, "value": value, "resolution_seconds": 300,
                         "source": "RECORDED INDEX", "sampling": "observed"}
    vi_points = sorted(vi.values(), key=lambda point: point["timestamp"])
    rv_5m = rolling_rv(intraday, target_days, 300)
    rv_daily = rolling_rv(daily, target_days, 86400)
    # Keep the two samplings separate. Never splice daily values into a 5m line.
    def drift_for(rv):
        drift = []
        if not rv:
            return drift
        times = np.array([pd.Timestamp(point["timestamp"]).value for point in rv])
        for point in vi_points:
            stamp = pd.Timestamp(point["timestamp"]).value
            index = int(np.searchsorted(times, stamp, side="right")) - 1
            if index >= 0 and stamp - times[index] <= rv[index]["resolution_seconds"] * 10**9:
                drift.append({**point, "value": point["value"] - rv[index]["value"],
                              "sampling": rv[index]["sampling"], "source": "VI MINUS RV"})
        return drift
    series = {"vi": vi_points, "rv": rv_5m, "rv_daily": rv_daily, "drift": drift_for(rv_5m), "drift_daily": drift_for(rv_daily)}
    coverage = {key: {"rows": len(points), "from": points[0]["timestamp"] if points else None,
                      "to": points[-1]["timestamp"] if points else None}
                for key, points in series.items()}
    return {"series": series, "coverage": coverage}
