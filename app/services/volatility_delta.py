"""BTC Delta closed mark history, never mixed with recorded IV or OKX bid/ask."""
from pathlib import Path
import hashlib
import json
import math

import pandas as pd

from app.core.config import CACHE_ROOT
from app.data.cache_maintenance import remaining_budget
from app.services import vi_archive
from app.services.delta_mark_history import DeltaMarkHistoryClient
from app.services.option_history import history_scope_id
from app.services.volatility_archive import compact_history_payload
from app.services.volatility_history import FIELDS, RV_METHOD, rolling_statistics

ROOT = CACHE_ROOT / "volatility-delta"
METHOD = "CLOSED_DELTA_MARK_BS_15M"
VERSION = "BTC_VENUE_PILOT_V1"
# User confirmed historical download, derived calculation and client display
# rights on 2026-10-01. Approval is scoped to Delta Volatility, not other sources.
COMMERCIAL_APPROVED = True
LIMITATION = ("DELTA MODEL MARKS · nearest listed term, not constant 30D or bid/ask. "
              "Only completed 15-minute candles; intra-candle mark age is unknown. "
              "Thirty BTC days validated; IV Rank needs 252 sessions. "
              "Crash Probability is not reconstructed from marks. Live panels retain their market scope.")


def scope_id(symbol: str) -> str:
    return history_scope_id(symbol, "DELTA_MARK", ["delta"], methodology=METHOD)


def history_payload(symbol: str, mode: str, venues: list[str], history_from=None, history_to=None, *, root: Path = ROOT) -> dict:
    blocked = ("Delta mark history is verified only for BTC." if symbol != "BTC" else
               "Select Delta among the RAW sources to view this history." if mode == "RAW" and "delta" not in venues else
               "Delta commercial data rights are not confirmed." if not COMMERCIAL_APPROVED else None)
    result = compact_history_payload(root / symbol.lower(), scope_id(symbol), METHOD, "delta_mark", "delta",
                                     blocked, LIMITATION, COMMERCIAL_APPROVED, history_from, history_to)
    # The reference belongs to this history, never to the multivenue live IV.
    points = result.get("series", {}).get("iv_atm", [])
    latest = next((p for p in reversed(points) if p.get("value") is not None), None)
    at = latest.get("timestamp") if latest else None
    reference = {"timestamp": at, "iv_atm": latest.get("value") if latest else None,
                 "iv_rank_status": "WARMING"}
    for field in ("iv_rank", "iv_percentile"):
        reference[field] = next((p.get("value") for p in reversed(result.get("series", {}).get(field, []))
                                 if p.get("timestamp") == at), None)
    if reference.get("iv_rank") is not None:
        reference["iv_rank_status"] = "AVAILABLE"
    result["current_reference"] = reference
    return result


def import_pilot(path: Path, *, root: Path = ROOT, cache_root: Path = CACHE_ROOT, now=None) -> dict:
    """Explicit promotion of the tested 30-day artifact; no download on page opening."""
    now = pd.to_datetime(now, utc=True) if now is not None else pd.Timestamp.now(tz="UTC")
    if path.stat().st_size > 16 * 1024**2:
        raise ValueError("Delta pilot exceeds the compact import limit")
    raw = path.read_bytes()
    report = json.loads(raw)
    days = report.get("days")
    if ((report.get("version"), report.get("venue"), report.get("method")) != (VERSION, "delta", METHOD)
            or report.get("symbol", "BTC") != "BTC"
            or isinstance(days, bool) or days not in (1, 2, 7, 30, 252)):
        raise ValueError("Unsupported Delta mark import method or bounded duration")
    start, end = pd.to_datetime(report["from"], utc=True), pd.to_datetime(report["to"], utc=True)
    partial = report.get("partial_day") is True
    if (end > (now.floor("15min") if partial else now.floor("D")) or start != start.floor("D")
            or end != end.floor("15min") or not 0 < (end - start).total_seconds()
            or (not partial and end - start != pd.Timedelta(days=days))
            or (partial and (days not in (1, 2) or days != math.ceil((end - start).total_seconds() / 86400)))):
        raise ValueError("Import requires complete UTC days, never future data")
    daily = report.get("daily", [])
    rows = report.get("points", [])
    if len(daily) != days or len(rows) != int((end - start).total_seconds() // 900):
        raise ValueError("Delta pilot has missing days or checkpoints")
    for i, day in enumerate(daily):
        if (day.get("day") != str((start + pd.Timedelta(days=i)).date()) or day.get("error") or
                day.get("version") != VERSION or day.get("method") != METHOD or not day.get("selected_contracts")):
            raise ValueError("Delta day provenance is incomplete")
        expiry = pd.to_datetime(day["expiry"], utc=True)
        if not start + pd.Timedelta(days=i) < expiry or expiry.hour != 12:
            raise ValueError("Delta settlement provenance is incompatible")
    rv_days = {}
    for i, row in enumerate(rows, 1):
        at = pd.to_datetime(row["timestamp"], utc=True)
        if (at != start + pd.Timedelta(minutes=15 * i) or row.get("scope_id") != "delta" or
                row.get("history_method") != METHOD or row.get("realized_vol_method") != RV_METHOD):
            raise ValueError("Delta checkpoint, scope or method is incompatible")
        for field in (*FIELDS, "vol_of_vol", "regime"):
            value = row.get(field)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                raise ValueError("Delta metric must be finite or null")
        if row.get("iv_atm") is not None and not 0 < row["iv_atm"] < 500:
            raise ValueError("Delta IV is outside the supported domain")
        rv, iv = row.get("realized_vol_30d"), row.get("iv_atm")
        if rv is not None and rv < 0:
            raise ValueError("Realized volatility cannot be negative")
        expected_vrp = (iv / 100)**2 - (rv / 100)**2 if iv is not None and rv is not None else None
        actual_vrp = row.get("variance_risk_premium")
        if ((expected_vrp is None) != (actual_vrp is None) or
                expected_vrp is not None and not math.isclose(actual_vrp, expected_vrp, abs_tol=1e-8)):
            raise ValueError("Delta VRP is inconsistent with IV and closed-index RV")
        if days < 252 and (row.get("iv_rank") is not None or row.get("iv_percentile") is not None):
            raise ValueError("Thirty sessions cannot validate IV Rank")
        day = at.normalize().isoformat()
        if day in rv_days and rv_days[day] != rv:
            raise ValueError("Daily RV changed inside a completed UTC day")
        rv_days[day] = rv
        row.update(scope_id=scope_id("BTC"), history_method=METHOD, history_source="DELTA CLOSED MODEL MARK")
    if any(sum(row.get(field) is not None and (field != "skew" or row.get("skew_method") in {"MATCHED_25_DELTA", "EXACT_25_DELTA", "INTERPOLATED_25_DELTA"})
               for row in rows) / len(rows) < .9 for field in ("iv_atm", "skew")):
        raise ValueError("Delta pilot is below the 90% IV/skew coverage gate")
    directory = root / "btc"
    from app.data.file_lock import InterProcessFileLock
    with InterProcessFileLock(root / "import.lock"):
        previous = vi_archive.read_json(directory / "history.json")
        if previous.get("points") and (previous.get("scope_id"), previous.get("method")) != (scope_id("BTC"), METHOD):
            raise ValueError("Cannot merge incompatible Delta publications")
        if days in (1, 2) and not previous:
            raise ValueError("A recent catch-up requires a validated initial publication")
        if days == 252 and len(previous.get("daily_provenance", [])) < 30:
            raise ValueError("Validate thirty days before extending to 252 sessions")
        if previous.get("coverage_to") and pd.to_datetime(previous["coverage_to"], utc=True) > end:
            raise ValueError("An older pilot cannot replace a newer Delta publication")
        merged = {pd.to_datetime(row["timestamp"], utc=True): row for row in previous.get("points", [])}
        merged.update({pd.to_datetime(row["timestamp"], utc=True): row for row in rows})
        rows = [row for at, row in sorted(merged.items()) if at > end - pd.Timedelta(days=365)]
        frame, windows = rolling_statistics(pd.DataFrame(rows))
        # Daily-session rank is recomputed causally in this single mark method.
        sessions = {}
        for i, row in frame.iterrows():
            at = pd.to_datetime(row["timestamp"], utc=True)
            iv = row.get("iv_atm")
            valid = pd.notna(iv) and math.isfinite(float(iv))
            if valid:
                sessions[(at - pd.Timedelta(minutes=15)).date()] = float(iv)
            values = list(sessions.values())[-252:]
            ready = valid and len(values) == 252 and max(values) > min(values)
            frame.at[i, "iv_rank"] = (float(iv) - min(values)) / (max(values) - min(values)) * 100 if ready else None
            frame.at[i, "iv_percentile"] = sum(v <= float(iv) for v in values) / 252 * 100 if valid and len(values) == 252 else None
        windows["iv_rank"] = {"observations": min(252, len(sessions)), "required": 252,
                              "state": "AVAILABLE" if len(sessions) >= 252 else "BUILDING"}
        rv_days.update({p["timestamp"]: p["realized_vol_30d"] for p in previous.get("rv_points", [])
                        if p["timestamp"] not in rv_days and pd.to_datetime(p["timestamp"], utc=True) >= end - pd.Timedelta(days=365)})
        provenance = {d["day"]: d for d in previous.get("daily_provenance", [])}
        provenance.update({d["day"]: d for d in daily})
        publication = _publication(frame, windows, rows, rv_days, sorted(provenance.values(), key=lambda d: d["day"]), raw, now, end)
        vi_archive.write_json(directory / "history.json", publication, max_bytes=remaining_budget(cache_root))
        vi_archive.write_json(directory / "progress.json", {"state": "COMPLETE", "stage": "PUBLISHED", "processed_days": days,
                              "requested_days": days, "recovered_points": len(rows), "pilot_sha256": publication["pilot_sha256"]},
                              max_bytes=remaining_budget(cache_root))
    return publication


def _publication(frame, windows, rows, rv_days, daily, raw, now, end):
    publication = {"symbol": "BTC", "scope_id": scope_id("BTC"), "method": METHOD, "published_at": now.isoformat(),
                   "pilot_sha256": hashlib.sha256(raw).hexdigest(), "coverage_from": (pd.to_datetime(rows[0]["timestamp"], utc=True) - pd.Timedelta(minutes=15)).isoformat(), "coverage_to": end.isoformat(),
                   "daily_provenance": daily,
                   "points": json.loads(frame.to_json(orient="records", date_format="iso")), "windows": windows,
                   "rv_points": [{"timestamp": day, "realized_vol_30d": value, "realized_vol_method": RV_METHOD,
                                  "history_source": "DELTA CLOSED UTC INDEX"} for day, value in sorted(rv_days.items())],
                   "gap_reasons": {**({"IV_RANK_REQUIRES_252_SESSIONS": 1} if windows["iv_rank"]["observations"] < 252 else {}), "CRASH_NOT_RECONSTRUCTED_FROM_MARKS": 1}}
    return publication


def catch_up_recent(*, root: Path = ROOT, cache_root: Path = CACHE_ROOT, now=None, probe=None) -> dict:
    """Bounded closed-candle catch-up; no initial or annual import on display."""
    from app.services.volatility_history import rebuild_metric_history
    from app.data.file_lock import InterProcessFileLock
    directory = root / "btc"
    previous = vi_archive.read_json(directory / "history.json")
    if (previous.get("scope_id"), previous.get("method")) != (scope_id("BTC"), METHOD) or len(previous.get("daily_provenance", [])) < 30:
        return {"state": "NOT_STARTED", "stage": "EXPLICIT INITIAL IMPORT REQUIRED"}
    now = pd.to_datetime(now, utc=True) if now is not None else pd.Timestamp.now(tz="UTC")
    end = now.floor("15min")
    last = pd.to_datetime(previous["coverage_to"], utc=True)
    if last >= end:
        return {"state": "COMPLETE", "stage": "UP TO DATE"}
    start = last.floor("D")
    days = math.ceil((end - start).total_seconds() / 86400)
    if days > 2:
        progress = {"state": "PAUSED", "stage": "EXPLICIT RESUME REQUIRED", "last_error": "More than two UTC days missing; resume the bounded pilot explicitly."}
        vi_archive.write_json(directory / "progress.json", progress)
        return progress
    lock = InterProcessFileLock(cache_root / "volatility-history-import.lock")
    if not lock.acquire(timeout=0):
        return {"state": "WAITING", "stage": "WAITING FOR HISTORY IMPORT SLOT"}
    progress = {"state": "IMPORTING", "requested_days": days, "processed_days": 0, "recovered_points": 0,
                "started_at": now.isoformat(), "bytes_transferred": 0}
    staging = directory / "recent-import.json"
    try:
        probe = probe or DeltaMarkHistoryClient()
        daily, rows = [], []
        for i in range(days):
            day = start + pd.Timedelta(days=i)
            progress.update(stage=f"DOWNLOADING CLOSED MARKS {day.date()}", updated_at=pd.Timestamp.now(tz="UTC").isoformat())
            vi_archive.write_json(directory / "progress.json", progress, max_bytes=remaining_budget(cache_root))
            checkpoint = directory / "days" / f"{day.date()}.json"
            batch = vi_archive.read_json(checkpoint)
            cutoff = min(end, day + pd.Timedelta(days=1))
            if batch.get("version") != VERSION or batch.get("method") != METHOD or batch.get("to") != cutoff.isoformat():
                batch = probe.delta_day(day, cutoff)
                batch.update(version=VERSION, method=METHOD, day=str(day.date()), to=cutoff.isoformat())
                vi_archive.write_json(checkpoint, batch, max_bytes=remaining_budget(cache_root))
            rows.extend(batch["points"])
            daily.append({k: v for k, v in batch.items() if k != "points"})
            progress.update(processed_days=i + 1, recovered_points=len(rows), bytes_transferred=probe.bytes)
        frame = pd.DataFrame(rows)
        frame["scope_id"], frame["history_method"] = "delta", METHOD
        candles = pd.DataFrame([{"timestamp": pd.Timestamp(int(row["time"]), unit="s", tz="UTC"), "spot": float(row["close"])}
                                for row in probe.candles(probe.index_symbol, start - pd.Timedelta(days=31), end, "1d")])
        frame = rebuild_metric_history(frame, candles, end)
        frame["history_method"] = METHOD
        # Rank is rebuilt over retained sessions during atomic publication.
        frame["iv_rank"], frame["iv_percentile"] = None, None
        report = {"version": VERSION, "symbol": "BTC", "venue": "delta", "method": METHOD, "days": days,
                  "partial_day": end != end.floor("D"), "from": start.isoformat(), "to": end.isoformat(),
                  "daily": daily, "points": json.loads(frame.to_json(orient="records", date_format="iso"))}
        vi_archive.write_json(staging, report, max_bytes=remaining_budget(cache_root))
        publication = import_pilot(staging, root=root, cache_root=cache_root, now=now)
        return {"state": "COMPLETE", "stage": "PUBLISHED", "recovered_points": len(publication["points"]), "coverage_to": end.isoformat()}
    except Exception as error:
        progress.update(state="PAUSED_STORAGE" if "quota" in str(error).lower() else "FAILED", stage="LAST VALID HISTORY RETAINED", last_error=str(error)[:200])
        vi_archive.write_json(directory / "progress.json", progress)
        return progress
    finally:
        staging.unlink(missing_ok=True)  # Exact importer-owned compact staging, never user history.
        lock.release()


from threading import Lock, Thread
from time import monotonic

_recent_guard = Lock()
_recent_running = False
_recent_attempt_at = 0.


def schedule_recent_catch_up(on_publication=None) -> None:
    global _recent_running, _recent_attempt_at
    with _recent_guard:
        if _recent_running or monotonic() - _recent_attempt_at < 1800:
            return
        _recent_running, _recent_attempt_at = True, monotonic()
    def rebuild():
        global _recent_running
        try:
            result = catch_up_recent()
            if result["state"] == "COMPLETE" and result["stage"] == "PUBLISHED" and on_publication:
                on_publication()
        finally:
            with _recent_guard:
                _recent_running = False
    Thread(target=rebuild, name="volatility-delta-recent", daemon=True).start()
