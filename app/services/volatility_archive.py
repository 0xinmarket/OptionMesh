"""Explicit OKX quote reconstruction for Volatility, separate from mark-IV and VI."""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from app.core.config import CACHE_ROOT
from app.data.cache_maintenance import remaining_budget
from app.services import vi_archive
from app.services.greeks import black_scholes, implied_volatility
from app.services.option_history import history_scope_id
from app.services.volatility import atm_iv, put_call_skew_details, risk_neutral_crash_probability_30d, volatility_maturity_frame
from app.services.volatility_history import FIELDS, RV_METHOD, daily_rv_history, rebuild_metric_history, rolling_statistics

ROOT = CACHE_ROOT / "volatility-okx"
METHOD = "OKX_BID_ASK_MIDPOINT_BS_IV_15M_V1"
CADENCE_MS = 900000
SERIES = (*FIELDS, "vol_of_vol", "regime", "crash_probability")
# User confirmed OKX download, derived calculation and client display rights on
# 2026-10-01. This approval is scoped to Volatility, not Volatility Index.
COMMERCIAL_APPROVED = True


def scope_id(symbol: str) -> str:
    return history_scope_id(symbol, "OKX_RECONSTRUCTED", ["okx"], methodology=METHOD)


def access_reason(symbol: str, mode: str, venues: list[str]) -> str | None:
    if symbol not in ("BTC", "ETH"):
        return "Verified OKX option archives are available only for BTC and ETH."
    if mode == "RAW" and "okx" not in venues:
        return "Select OKX among the RAW sources to view this history."
    research = not getattr(sys, "frozen", False) and os.environ.get("OPTIONMESH_VOLATILITY_ARCHIVE_RESEARCH") == "1"
    if not COMMERCIAL_APPROVED and not research:
        return "OKX historical display is pending confirmed commercial data rights."
    return None


def midpoint_iv_frame(quotes: pd.DataFrame, as_of: object) -> pd.DataFrame:
    """Use the existing inverter; never reinterpret a source mark IV as midpoint IV."""
    frame = volatility_maturity_frame(quotes, as_of)
    required = {"bid_usd", "ask_usd", "strike", "underlying_price", "dte", "option_type"}
    if frame.empty or not required.issubset(frame):
        return pd.DataFrame()
    for column in required - {"option_type"}:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    valid = np.isfinite(frame[list(required - {"option_type"})]).all(axis=1)
    frame = frame.loc[valid & frame.dte.gt(0) & frame.strike.gt(0) & frame.underlying_price.gt(0)
                      & frame.bid_usd.ge(0) & frame.ask_usd.gt(0) & frame.bid_usd.le(frame.ask_usd)].copy()
    frame["mark_iv"] = [implied_volatility((row.bid_usd + row.ask_usd) / 2, row.underlying_price,
                                         row.strike, row.dte / 365, row.option_type, 0., 0.) for row in frame.itertuples()]
    frame["mark_iv"] = frame.mark_iv.where(frame.mark_iv.gt(0) & frame.mark_iv.lt(500))
    return black_scholes(frame) if not frame.empty else frame


def calculate_day(contracts: list[dict], day: pd.Timestamp, spots: dict[int, float], symbol: str, on_progress=None) -> list[dict]:
    start = int(day.timestamp() * 1000)
    points = []
    for checkpoint in range(start + CADENCE_MS, start + 86400001, CADENCE_MS):
        at = pd.Timestamp(checkpoint, unit="ms", tz="UTC")
        quotes, price_at = vi_archive.checkpoint_quotes(contracts, checkpoint, spots, symbol)
        frame = midpoint_iv_frame(quotes, at)
        iv, (skew, skew_method) = atm_iv(frame), put_call_skew_details(frame)
        crash = risk_neutral_crash_probability_30d(frame, symbol=symbol, as_of=at)
        points.append({"timestamp": at.isoformat(), "iv_atm": float(iv) if np.isfinite(iv) else None,
                       "skew": float(skew) if np.isfinite(skew) else None, "skew_method": skew_method,
                       "crash_probability": crash["probability"], "crash_reason": crash["unavailable_reason"],
                       "scope_id": scope_id(symbol), "history_method": METHOD, "history_source": "OKX BID/ASK MIDPOINT",
                       "contracts": len(frame), "spot_observed_ms": price_at})
        if on_progress:
            on_progress(len(points))
    return points


def valid_batch(batch: dict, day: str, symbol: str) -> bool:
    try:
        if batch.get("status") != "validated" or batch.get("method") != METHOD or batch.get("symbol") != symbol or batch.get("day") != day:
            return False
        if len(batch.get("sha256", "")) != 64 or any(c not in "0123456789abcdef" for c in batch["sha256"]):
            return False
        rows = batch["points"]
        if len(rows) != 96:
            return False
        start = pd.Timestamp(day, tz="UTC")
        for index, row in enumerate(rows, 1):
            if pd.Timestamp(row["timestamp"]) != start + pd.Timedelta(minutes=15 * index) or row.get("scope_id") != scope_id(symbol) or row.get("history_method") != METHOD:
                return False
            for field in ("iv_atm", "skew", "crash_probability"):
                value = row.get(field)
                if value is not None and (isinstance(value, bool) or not math.isfinite(value)):
                    return False
            if row.get("crash_probability") is not None and not 0 <= row["crash_probability"] <= 1:
                return False
            if row.get("iv_atm") is not None and not 0 < row["iv_atm"] < 500:
                return False
            price_at = row.get("spot_observed_ms")
            if price_at is not None and not 0 <= int(pd.Timestamp(row["timestamp"]).timestamp() * 1000) - price_at <= 120000:
                return False
        return True
    except (ValueError, TypeError, KeyError, OverflowError):
        return False


def publish(root: Path, symbol: str, now: pd.Timestamp) -> dict:
    """Import path only: calculate windows before filtering displayed ranges."""
    rows, reasons = [], Counter()
    for path in sorted((root / "days").glob("????-??-??.json")):
        if path.stem < str((now - pd.Timedelta(days=366)).date()):
            continue
        batch = vi_archive.read_json(path)
        if not valid_batch(batch, path.stem, symbol):
            continue
        rows.extend(batch["points"])
        reasons.update(batch.get("diagnostics", {}))
    prices = pd.DataFrame(vi_archive.read_json(root / "prices.json").get("points", []))
    frame = rebuild_metric_history(pd.DataFrame(rows), prices, now)
    if not frame.empty:
        frame["history_method"] = METHOD
    frame, windows = rolling_statistics(frame)
    rv = daily_rv_history(prices, now)
    sessions = int(frame.loc[frame.iv_atm.notna(), "timestamp"].dt.normalize().nunique()) if not frame.empty else 0
    windows["iv_rank"] = {"observations": min(252, sessions), "required": 252, "state": "AVAILABLE" if sessions >= 252 else "BUILDING"}
    for row in rows:
        if row.get("crash_reason"):
            reasons[row["crash_reason"]] += 1
    def json_rows(value):
        return json.loads(value.to_json(orient="records", date_format="iso"))
    publication = {"method": METHOD, "scope_id": scope_id(symbol), "symbol": symbol,
                   "published_at": now.isoformat(), "points": json_rows(frame), "rv_points": json_rows(rv),
                   "windows": windows, "gap_reasons": dict(reasons)}
    vi_archive.write_json(root / "history.json", publication, max_bytes=remaining_budget(root.parent.parent))
    return publication


@lru_cache(maxsize=2)
def _read_publication(path: str, mtime: int) -> dict:
    # ponytail: two compact yearly datasets; no quote DataFrame cache on HTTP reads.
    publication = vi_archive.read_json(Path(path))
    for name in ("points", "rv_points"):
        rows = publication.get(name, [])
        stamps = pd.to_datetime([row["timestamp"] for row in rows], utc=True, format="mixed", errors="coerce")
        for row, stamp in zip(rows, stamps, strict=True):
            row["_time_ns"] = None if pd.isna(stamp) else stamp.value
    return publication


def history_payload(symbol: str, mode: str, venues: list[str], history_from=None, history_to=None, *, root: Path = ROOT) -> dict:
    return compact_history_payload(root / symbol.lower(), scope_id(symbol), METHOD, "okx_reconstructed", "okx",
                                   access_reason(symbol, mode, venues),
                                   "OKX archives normally arrive at J+3; missing periods are not interpolated.",
                                   COMMERCIAL_APPROVED, history_from, history_to)


def compact_history_payload(directory: Path, scope: str, method: str, source_name: str, venue: str,
                            blocked: str | None, limitation: str, approved: bool, history_from=None, history_to=None) -> dict:
    """Read either validated archive publication without replay or network on the display path."""
    now = pd.Timestamp.now(tz="UTC")
    lower = pd.to_datetime(history_from, utc=True) if history_from else now - pd.Timedelta(days=30)
    upper = min(pd.to_datetime(history_to, utc=True) if history_to else now, now)
    path = directory / "history.json"
    try:
        publication = _read_publication(str(path), path.stat().st_mtime_ns) if not blocked else {}
    except OSError:
        publication = {}
    series, coverage = {}, {}
    for field in SERIES:
        daily = field == "realized_vol_30d"
        cadence = 86400 if daily else 900
        source = publication.get("rv_points" if daily else "points", [])
        if not any(field in row for row in source):
            source = []  # An unassessed series has no observations, not fabricated null checkpoints.
        points = []
        for row in source:
            stamp = row.get("_time_ns")
            if stamp is None or not lower.value <= stamp <= upper.value:
                continue
            keys = ("timestamp", "skew_method") if field == "skew" else ("timestamp", "realized_vol_method") if field in ("realized_vol_30d", "variance_risk_premium") else ("timestamp",)
            points.append({key: row.get(key) for key in keys}
                          | {"value": row.get(field), "scope_id": scope, "history_method": RV_METHOD if daily else method})
        valid = sum(row["value"] is not None for row in points)
        expected = max(0, int((upper.floor(f"{cadence}s") - lower.ceil(f"{cadence}s")).total_seconds() // cadence) + 1)
        series[field] = points
        coverage[field] = {"scope_id": scope, "cadence_seconds": cadence, "method": RV_METHOD if daily else method,
                           "from": points[0]["timestamp"] if points else None, "to": points[-1]["timestamp"] if points else None,
                           "rows": len(points), "valid_points": valid, "expected_points": expected,
                           "state": "NO_DATA" if not valid else "LIMITED" if valid < expected else "AVAILABLE"}
    return {"source": source_name, "scope_id": scope, "method": method, "venues": [venue],
            "published_at": publication.get("published_at"),
            "period_from": lower.isoformat(), "period_to": upper.isoformat(), "series": series, "coverage": coverage,
            "windows": publication.get("windows", {}), "gap_reasons": publication.get("gap_reasons", {}),
            "reconstruction": {"state": "NOT_STARTED", **vi_archive.read_json(directory / "progress.json"), **({"state": "UNAVAILABLE"} if blocked else {})},
            "limitation": blocked or limitation,
            "research_only": not approved}


def current_reference(payload: dict, symbol: str, publication: dict) -> dict:
    """Current IV Rank uses only matching OKX midpoint quotes and prior OKX sessions."""
    frame = pd.DataFrame(payload.get("records", []))
    if frame.empty or "exchange" not in frame:
        return {"iv_rank": None, "iv_percentile": None}
    frame = frame.loc[frame.exchange.astype(str).str.lower().eq("okx")]
    at = pd.to_datetime(payload.get("updated_at"), utc=True, errors="coerce")
    if pd.isna(at):
        return {"iv_rank": None, "iv_percentile": None}
    if "timestamp" not in frame:
        return {"iv_rank": None, "iv_percentile": None}
    stamps = pd.to_datetime(frame.timestamp, utc=True, errors="coerce")
    frame = frame.loc[stamps.le(at) & stamps.ge(at - pd.Timedelta(seconds=120))]
    quotes = midpoint_iv_frame(frame, at)
    current = atm_iv(quotes)
    sessions = {}
    for row in publication.get("points", []):
        stamp = row.get("_time_ns")
        if stamp is None:
            stamp = pd.to_datetime(row["timestamp"], utc=True).value
        if row.get("iv_atm") is not None and stamp <= at.value:
            sessions[row["timestamp"][:10]] = row["iv_atm"]
    if np.isfinite(current):
        sessions[at.strftime("%Y-%m-%d")] = current
    values = list(sessions.values())[-252:]
    span = max(values) - min(values) if values else 0
    eligible = len(values) == 252 and np.isfinite(current)
    return {"iv_atm": float(current) if np.isfinite(current) else None,
            "iv_rank": float(100 * (current - min(values)) / span) if eligible and span > 0 else None,
            "iv_percentile": float(100 * sum(value <= current for value in values) / 252) if eligible else None,
            "iv_rank_sessions": len(values), "iv_rank_required_sessions": 252,
            "iv_rank_status": "READY" if eligible else "WARMING", "method": METHOD,
            "updated_at": at.isoformat(), "scope_id": scope_id(symbol)}


def reference_for_payload(payload: dict) -> dict:
    symbol = payload.get("symbol", "")
    if symbol not in ("BTC", "ETH") or access_reason(symbol, "AGGREGATED", ["okx"]):
        return {}
    path = ROOT / symbol.lower() / "history.json"
    try:
        publication = _read_publication(str(path), path.stat().st_mtime_ns)
    except OSError:
        publication = {}
    return current_reference(payload, symbol, publication)
