"""Isolated, explicit-import OKX history. Never downloads on an HTTP read."""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import re
import sys
import tarfile
from collections import Counter
from bisect import bisect_right
from pathlib import Path
from uuid import uuid4

import pandas as pd

from app.core.config import CACHE_ROOT
from app.data.file_lock import InterProcessFileLock, replace_snapshot
from app.services.volatility import volatility_index_calculation

METHOD = "OKX_ARCHIVE_BID_ASK_V2_STRICT_K0"
# New derived lots live beside legacy lots; source archives are not erased or
# relabelled as having passed the stricter Call+Put-at-K0 requirement.
ROOT = CACHE_ROOT / "vi-archive" / "v2-strict-k0"
# Access to a public download is not a redistribution licence. A reviewed
# release change, with the rights evidence, is required to enable commercial use.
COMMERCIAL_APPROVED = False
INSTRUMENT = re.compile(r"BTC-USD-(\d{6})-(\d+(?:\.\d+)?)-([CP])")


def read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        with InterProcessFileLock(path.with_suffix(".lock")):
            value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TimeoutError):
        return {}


def write_json(path: Path, value: dict, *, max_bytes: int | None = None) -> None:
    content = json.dumps(value, allow_nan=False, separators=(",", ":"))
    if max_bytes is not None and len(content.encode("utf-8")) > max_bytes:
        raise RuntimeError("Local cache quota reached; previous publication retained")
    path.parent.mkdir(parents=True, exist_ok=True)
    with InterProcessFileLock(path.with_suffix(".lock")):
        temporary = path.with_suffix(f".{uuid4().hex}.tmp")
        try:
            temporary.write_text(content, encoding="utf-8")
            if not replace_snapshot(temporary, path):
                raise PermissionError("Snapshot busy; previous publication retained")
        finally:
            temporary.unlink(missing_ok=True)


def sample_book(lines, instrument: str, day_ms: int, *, cadence_ms: int = 3600000) -> tuple[dict, Counter]:
    """Replay one instrument. Unknown continuity requires a new full snapshot.

    Official L2 archives may omit sequence IDs. In that case a >120-second
    event gap invalidates the book, rather than assuming no events were lost.
    No extracted files, future quotes, or carry-forward beyond 120 seconds.
    """
    bids, asks, samples = {}, {}, {}
    reasons = Counter()
    valid, last, sequence = False, None, None
    if cadence_ms not in (900000, 3600000):
        raise ValueError("Unsupported archive cadence")
    checkpoint = day_ms + cadence_ms

    def capture():
        if not valid or last is None or not 0 <= checkpoint - last <= 120000:
            reasons["stale_or_interrupted_book"] += 1
            return
        bid, ask = max(bids, default=0.), min(asks, default=0.)
        if ask <= 0 or bid > ask:
            reasons["missing_or_crossed_quote"] += 1
            return
        samples[checkpoint] = {"bid": bid, "ask": ask, "observed_ms": last}

    for line in lines:
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or event.get("instId") != instrument:
                raise ValueError("Wrong instrument")
            stamp = int(event["ts"])
            if not day_ms <= stamp < day_ms + 86400000:
                raise ValueError("Outside archive day")
            if last is not None and stamp < last:
                raise ValueError("Out-of-order event")
            while checkpoint < stamp and checkpoint <= day_ms + 86400000:
                capture()
                checkpoint += cadence_ms
            action = event.get("action")
            if action == "snapshot":
                bids, asks, valid = {}, {}, True
            elif action != "update":
                raise ValueError("Unknown book event")
            elif sequence is not None and event.get("prevSeqId") is not None:
                if int(event["prevSeqId"]) != sequence:
                    valid = False
                    reasons["sequence_gap"] += 1
            elif last is not None and stamp - last > 120000:
                valid = False
                reasons["event_gap_without_sequence"] += 1
            # This archive format currently has no checksum. Refuse an
            # unimplemented integrity scheme instead of silently ignoring it.
            if event.get("checksum") is not None:
                raise ValueError("Unsupported checksum")
            for side, levels in ((bids, event.get("bids")), (asks, event.get("asks"))):
                if not isinstance(levels, list):
                    raise ValueError("Missing levels")
                for level in levels:
                    price, quantity = float(level[0]), float(level[1])
                    if not all(map(math.isfinite, (price, quantity))) or price <= 0 or quantity < 0:
                        raise ValueError("Invalid level")
                    if quantity == 0:
                        side.pop(price, None)
                    else:
                        side[price] = quantity
                if len(side) > 10000:
                    raise ValueError("Unexpected book depth")
            last = stamp
            sequence = int(event["seqId"]) if event.get("seqId") is not None else None
        except (ValueError, TypeError, KeyError, IndexError, OverflowError):
            valid = False
            reasons["invalid_event"] += 1
    while checkpoint <= day_ms + 86400000:
        capture()
        checkpoint += cadence_ms
    return samples, reasons


def replay_tar(path: Path, day: pd.Timestamp, spots: dict[int, float] | None = None, *, all_terms: bool = False, symbol: str = "BTC", cadence_ms: int = 3600000, on_progress=None) -> tuple[list[dict], dict]:
    if symbol not in ("BTC", "ETH"):
        raise ValueError("Unsupported archive underlying")
    contracts, reasons, seen = [], Counter(), set()
    total_size = 0
    instrument_pattern = re.compile(symbol + r"-USD-(\d{6})-(\d+(?:\.\d+)?)-([CP])")
    pattern = re.compile(r"(" + symbol + r"-USD-\d{6}-\d+(?:\.\d+)?-[CP])-L2orderbook-400lv-" + str(day.date()) + r"\.data")
    # Reading headers first avoids decoding millions of irrelevant option
    # events: only expiries bracketing 30D at any checkpoint can contribute.
    expiries = set()
    if not all_terms:
        with tarfile.open(path, "r|gz") as catalogue:
            for member in catalogue:
                total_size += member.size
                match = pattern.fullmatch(member.name)
                if not member.isfile() or not match or member.size > 256 * 1024**2 or total_size > 32 * 1024**3:
                    raise ValueError("Unexpected archive member or inflated-size budget")
                contract = instrument_pattern.fullmatch(match[1])
                expiries.add(pd.to_datetime(contract[1], format="%y%m%d", utc=True) + pd.Timedelta(hours=8))
    selected = set()
    for hour in range(1, 25):
        checkpoint = day + pd.Timedelta(hours=hour)
        near = [expiry for expiry in expiries if checkpoint < expiry <= checkpoint + pd.Timedelta(days=30)]
        following = [expiry for expiry in expiries if expiry >= checkpoint + pd.Timedelta(days=30)]
        if near:
            selected.add(max(near))
        if following:
            selected.add(min(following))
    total_size = 0
    # Stream members, never extract paths from the downloaded tar.
    with gzip.open(path, "rb") as compressed, tarfile.open(fileobj=compressed, mode="r|") as archive:
        for member in archive:
            total_size += member.size
            if total_size > 32 * 1024**3 or member.size > 256 * 1024**2:
                raise ValueError("Archive inflated-size budget exceeded")
            match = pattern.fullmatch(member.name)
            if not member.isfile() or not match:
                raise ValueError("Unexpected archive member")
            instrument = match[1]
            if instrument in seen:
                raise ValueError("Duplicate instrument member")
            seen.add(instrument)
            contract = instrument_pattern.fullmatch(instrument)
            expiry = pd.to_datetime(contract[1], format="%y%m%d", utc=True) + pd.Timedelta(hours=8)
            if spots is not None and not all_terms and expiry not in selected:
                continue
            stream = archive.extractfile(member)
            def bounded_lines():
                while line := stream.readline(1048577):
                    if len(line) > 1048576:
                        raise ValueError("Archive line too long")
                    if on_progress:
                        on_progress(len(contracts))
                    yield line
            samples, diagnostics = sample_book(bounded_lines(), instrument, int(day.timestamp() * 1000), cadence_ms=cadence_ms)
            reasons.update(diagnostics)
            contracts.append({"instrument": instrument, "expiry": expiry, "strike": float(contract[2]),
                              "option_type": contract[3], "samples": samples})
        # Tar EOF may precede the gzip trailer. Consume it to verify CRC/length.
        trailing = 0
        while chunk := compressed.read(1024 * 1024):
            trailing += len(chunk)
            if trailing > 1024 * 1024 or chunk.strip(b"\0"):
                raise ValueError("Unexpected data after tar end")
    if not contracts:
        raise ValueError("No compatible option contracts")
    if spots is not None and not all_terms and any(p["vi"] is None for p in calculate_day(contracts, day, spots, {})):
        # A nearer calendar expiry may be unusable after quote filtering.
        # Replay all terms before declaring a genuine gap, as the live formula does.
        return replay_tar(path, day, spots, all_terms=True, symbol=symbol, cadence_ms=cadence_ms, on_progress=on_progress)
    return contracts, dict(reasons)


def checkpoint_quotes(contracts: list[dict], checkpoint: int, spots: dict[int, float], symbol: str = "BTC") -> tuple[pd.DataFrame, int | None]:
    """Canonical historical USD quotes; closed index and no future/stale books."""
    times = sorted(spots)
    position = bisect_right(times, checkpoint) - 1
    stamp = times[position] if position >= 0 else None
    spot = spots[stamp] if stamp is not None and checkpoint - stamp <= 120000 else None
    rows = []
    if spot is not None and math.isfinite(spot) and spot > 0:
        observed = pd.Timestamp(checkpoint, unit="ms", tz="UTC")
        for contract in contracts:
            quote = contract["samples"].get(checkpoint)
            if not quote or not 0 <= checkpoint - quote["observed_ms"] <= 120000:
                continue
            bid, ask = quote.get("bid"), quote.get("ask")
            if bid is None or ask is None or not all(map(math.isfinite, (bid, ask))) or not 0 <= bid <= ask or ask <= 0:
                continue
            rows.append({"expiry": str(contract["expiry"]), "dte": (contract["expiry"] - observed).total_seconds() / 86400,
                         "strike": contract["strike"], "option_type": contract["option_type"], "underlying": symbol,
                         "exchange": "okx", "underlying_price": spot, "bid_usd": bid * spot, "ask_usd": ask * spot})
    return pd.DataFrame(rows), stamp if spot is not None else None


def calculate_day(contracts: list[dict], day: pd.Timestamp, spots: dict[int, float], rv: dict[int, float]) -> list[dict]:
    start = int(day.timestamp() * 1000)
    points = []
    spot_times = sorted(spots)
    for checkpoint in range(start + 3600000, start + 86400001, 3600000):
        observed = pd.Timestamp(checkpoint, unit="ms", tz="UTC")
        position = bisect_right(spot_times, checkpoint) - 1
        spot_at = spot_times[position] if position >= 0 else None
        spot = spots[spot_at] if spot_at is not None and checkpoint - spot_at <= 120000 else None
        rows = []
        if spot is not None and math.isfinite(spot) and spot > 0:
            for contract in contracts:
                quote = contract["samples"].get(checkpoint)
                if not quote or not 0 <= checkpoint - quote["observed_ms"] <= 120000:
                    continue
                bid, ask = quote.get("bid"), quote.get("ask")
                if bid is None or ask is None or not all(map(math.isfinite, (bid, ask))) or not 0 <= bid <= ask or ask <= 0:
                    continue
                rows.append({"expiry": str(contract["expiry"]), "dte": (contract["expiry"] - observed).total_seconds() / 86400,
                             "strike": contract["strike"], "option_type": contract["option_type"],
                             "underlying": "BTC", "exchange": "okx", "bid_usd": bid * spot, "ask_usd": ask * spot})
        result = volatility_index_calculation(pd.DataFrame(rows), 30, 0., "BTC")
        value = result.value
        realized = rv.get(checkpoint)
        if realized is not None and not math.isfinite(realized):
            realized = None
        points.append({"timestamp": observed.isoformat(), "vi": value, "rv": realized,
                       "drift": value - realized if value is not None and realized is not None else None,
                       "contracts": len(rows), "spot_observed_ms": spot_at if spot is not None else None,
                       "reason": result.reason if spot is not None else "missing_closed_index_price"})
    return points


def published_history(root: Path = ROOT, *, now: pd.Timestamp | None = None) -> dict:
    now = now if now is not None else pd.Timestamp.now(tz="UTC")
    points = {}
    days = []
    identities, publications = [], []
    for path in sorted((root / "days").glob("????-??-??.json")):
        if path.stem < str((now - pd.Timedelta(days=366)).date()):
            continue
        batch = read_json(path)
        if not valid_batch(batch, path.stem):
            continue
        days.append(path.stem)
        identities.append(f"{path.stem}:{batch['sha256']}")
        if batch.get("published_at"):
            publications.append(batch["published_at"])
        for point in batch.get("points", []):
            stamp = pd.Timestamp(point["timestamp"])
            if now - pd.Timedelta(days=365) <= stamp <= now:
                points[stamp.isoformat()] = point
    series = {key: [] for key in ("vi", "rv", "drift", "rv_daily", "drift_daily")}
    gaps = Counter()
    for stamp, point in sorted(points.items()):
        if point.get("vi") is None:
            gaps[{
                "TARGET_NOT_BRACKETED": "No two usable expiries bracket 30 days",
                "NO_VALID_VARIANCE_TERMS": "Option quotes do not form a valid variance strip",
                "NO_OPTION_CHAIN": "No recent usable option quotes at the checkpoint",
                "missing_closed_index_price": "Historical index close unavailable",
            }.get(point.get("reason"), "Insufficient usable historical option quotes")] += 1
        if point.get("rv") is None:
            gaps["Insufficient continuous closed prices for RV30"] += 1
        for key in ("vi", "rv", "drift"):
            value = point.get(key)
            if value is not None and math.isfinite(value):
                series[key].append({"timestamp": stamp, "value": value, "resolution_seconds": 3600,
                                    "sampling": "5m" if key != "vi" else "hourly", "source": "OKX RECONSTRUCTED" if key == "vi" else "BYBIT 5M" if key == "rv" else "OKX VI MINUS BYBIT RV", "method": METHOD})
    progress = read_json(root / "progress.json")
    return {"scope": "okx_reconstructed", "method": METHOD, "venues": ["okx"], "cadence_seconds": 3600,
            "batch_id": "okx-" + hashlib.sha256((METHOD + "|" + "|".join(identities)).encode()).hexdigest()[:24] if identities else None,
            "published_at": max(publications) if publications else None,
            "series": series, "coverage": {key: {"rows": len(values), "from": values[0]["timestamp"] if values else None,
                                                    "to": values[-1]["timestamp"] if values else None} for key, values in series.items()},
            "replay_state": progress.get("state", "NOT_IMPORTED"), "price_rows": progress.get("price_rows", 0),
            "price_rows_required": min(395, int(progress.get("requested_days", 365)) + 30) * 288 + 1,
            "progress": progress, "validated_days": len(days), "gap_reasons": dict(gaps),
            "limitation": "OKX archives are normally published about three days later. Missing periods are not interpolated."}


def archive_access(symbol: str, target_days: float, mode: str, venues: list[str]) -> str | None:
    if symbol != "BTC" or target_days != 30:
        return "Reconstructed history is currently available only for BTC, 30 days."
    if mode == "RAW" and "okx" not in venues:
        return "Select OKX among the RAW sources to view its reconstructed history."
    research = not getattr(sys, "frozen", False) and os.environ.get("OPTIONMESH_VI_ARCHIVE_RESEARCH") == "1"
    if not COMMERCIAL_APPROVED and not research:
        return "Historical archive display is pending commercial data-rights approval."
    return None


def unavailable_history(reason: str) -> dict:
    return {"scope": "okx_reconstructed", "method": METHOD, "venues": ["okx"], "cadence_seconds": 3600,
            "series": {key: [] for key in ("vi", "rv", "rv_daily", "drift", "drift_daily")},
            "coverage": {}, "replay_state": "UNAVAILABLE", "price_rows": 0,
            "price_rows_required": 395 * 288 + 1, "limitation": reason}


def valid_batch(batch: dict, day: str) -> bool:
    """Only a whole, uniquely timestamped day can be resumed or published."""
    try:
        if batch.get("method") != METHOD or batch.get("status") != "validated" or batch.get("day") != day:
            return False
        if not re.fullmatch(r"[0-9a-f]{64}", batch.get("sha256", "")):
            return False
        rows = batch["points"]
        if len(rows) != 24:
            return False
        start = pd.Timestamp(day, tz="UTC")
        for hour, row in enumerate(rows, 1):
            if pd.Timestamp(row["timestamp"]) != start + pd.Timedelta(hours=hour):
                return False
            vi, rv, drift = (row[key] for key in ("vi", "rv", "drift"))
            if any(value is not None and (isinstance(value, bool) or not math.isfinite(value)) for value in (vi, rv, drift)):
                return False
            if (vi is not None and vi < 0) or (rv is not None and rv < 0):
                return False
            if vi is None or rv is None:
                if drift is not None:
                    return False
            elif drift is None or not math.isclose(drift, vi - rv, abs_tol=1e-10):
                return False
        return True
    except (ValueError, TypeError, KeyError, OverflowError):
        return False
