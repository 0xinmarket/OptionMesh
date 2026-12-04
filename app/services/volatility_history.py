"""Bounded, local-only Volatility replay. No download or synthetic IV history."""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor, wait
from threading import RLock
from time import monotonic
import logging
import hashlib
import json
from typing import Callable

import numpy as np
import pandas as pd
import pyarrow.parquet as parquet

from app.core.config import APP_CONFIG
from app.data.repository import MarketRepository
from app.data.aggregator import aggregate_option_chain
from app.services.option_history import METRIC_SCHEMA_VERSION, history_scope_id, option_metric_row, persist_option_metric_snapshot
from app.services.gex import calculate_exposures
from app.data.schemas import _identity_value, expiry_timestamp
from app.data.connectors.manager import CONNECTORS
from app.services.volatility import (
    atm_iv, put_call_skew_details, realized_volatility, volatility_maturity_frame,
)

LOG = logging.getLogger(__name__)
METHOD = "VOLATILITY_HISTORY_UTC_SLOTS_V5_IV_METHODS"
RV_METHOD = "CLOSED_UTC_DAILY_RETURNS_365_V1"
FIELDS = ("iv_atm", "skew", "iv_rank", "iv_percentile", "realized_vol_30d", "variance_risk_premium")
_guard = RLock()
_running: set[str] = set()
_last_started: dict[str, float] = {}
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="volatility-local-history")
_published: Callable[[], None] | None = None
_active_scopes: dict[str, dict] = {}
_record_pending = False
_pending: set[Future] = set()


def _submit(function: Callable, *args: object) -> Future | None:
    with _guard:
        if CONNECTORS.stopping:
            return None
        future = _executor.submit(function, *args)
        _pending.add(future)
        def completed(finished: Future) -> None:
            with _guard:
                _pending.discard(finished)
        future.add_done_callback(completed)
        return future


def wait_for_history_replays(timeout: float) -> None:
    """Join owned work after producer stop, without destroying the executor."""
    with _guard:
        pending = tuple(_pending)
    done, unfinished = wait(pending, timeout=max(0., timeout))
    with _guard:
        _pending.difference_update(done)
    if unfinished:
        raise TimeoutError("Volatility history still checkpointing at shutdown deadline")
    for future in done:
        future.result()


class StorageLimit(RuntimeError):
    pass


def _write_confirmed(repo: MarketRepository, dataset: str, frame: pd.DataFrame) -> None:
    expected = frame.copy()
    if "timestamp" in expected:
        expected["timestamp"] = pd.to_datetime(expected.timestamp, utc=True, format="mixed")
    # Account for the atomic replacement's temporary file, without removing user data.
    if repo._cache_size_bytes() + int(expected.memory_usage(deep=True).sum()) > APP_CONFIG.local_cache_max_bytes:
        raise StorageLimit("Local cache quota reached")
    repo.write_frame("derived", "all", dataset, expected)
    confirmed = repo.latest_frame("derived", "all", dataset)
    try:
        actual = confirmed.copy()
        if "timestamp" in expected:
            for item in (expected, actual):
                item["timestamp"] = pd.to_datetime(item.timestamp, utc=True)
                item.sort_values("timestamp", inplace=True)
        pd.testing.assert_frame_equal(expected.reset_index(drop=True).convert_dtypes(), actual.reset_index(drop=True).convert_dtypes(), check_dtype=False, check_like=True, check_exact=True)
    except (AssertionError, KeyError) as error:
        raise OSError("History publication not confirmed") from error


def reconcile_observations(frame: pd.DataFrame, as_of: object) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Resolve proven copies before selecting the last fact in each completed UTC slot."""
    if frame.empty or "timestamp" not in frame:
        return frame.copy(), pd.DataFrame(), {"rows": 0, "unique_observations": 0, "covered_slots": 0, "excluded_rows": 0}
    cutoff = pd.to_datetime(as_of, utc=True)
    facts = frame.copy()
    facts["timestamp"] = pd.to_datetime(facts.timestamp, utc=True, errors="coerce")
    facts = facts.loc[facts.timestamp.notna() & facts.timestamp.le(cutoff)].sort_values("timestamp", kind="stable")
    # Only exact documented input identities can prove a copy. Timestamp proximity alone cannot.
    def identity(row):
        proof = row.get("input_fingerprint")
        generation = row.get("generation_id")
        token = proof if pd.notna(proof) and str(proof) else generation if pd.notna(generation) and str(generation) else None
        return (row.get("scope_id"), row.get("iv_method", "MARK_IV"), token) if token else None
    retained, excluded, proven = [], [], {}
    for row in facts.to_dict("records"):
        key = identity(row)
        if key is not None:
            prior = proven.get(key)
            if prior is not None:
                equal = all((pd.isna(prior.get(field)) and pd.isna(row.get(field))) or prior.get(field) == row.get(field)
                            for field in ("iv_atm", "skew", "skew_method"))
                if not equal or pd.notna(prior.get("exclusion_reason")):
                    prior["exclusion_reason"] = row["exclusion_reason"] = "CONFLICTING_INPUT_IDENTITY"
                    excluded.append(row)
                    continue
                prior.update(row)  # sorted: retain the real, most precise/latest timestamp
                continue
            proven[key] = row
        retained.append(row)
    # Unknown ms/us copies and simultaneous unidentifiable events are diagnostics, not statistics.
    candidates = pd.DataFrame(retained)
    if candidates.empty:
        return candidates, pd.DataFrame(excluded), {"rows": len(facts), "unique_observations": 0, "covered_slots": 0, "excluded_rows": len(excluded)}
    candidates["_millisecond"] = candidates.timestamp.dt.floor("ms")
    ambiguous = set()
    for _, group in candidates.groupby("_millisecond", sort=False):
        if len(group) > 1:
            unidentified = [index for index, row in group.iterrows() if identity(row) is None]
            ambiguous.update(unidentified)
            # An unidentifiable copy cannot invalidate a separately documented fact.
            identified = group.drop(index=unidentified)
            ambiguous.update(identified.loc[identified.timestamp.duplicated(keep=False)].index)
    for index in ambiguous:
        excluded.append({**candidates.loc[index].to_dict(), "exclusion_reason": "AMBIGUOUS_OBSERVATION_IDENTITY"})
    conflicts = candidates.get("exclusion_reason", pd.Series(None, index=candidates.index)).notna()
    excluded.extend(candidates.loc[conflicts].to_dict("records"))
    candidates = candidates.loc[~candidates.index.isin(ambiguous) & ~conflicts].drop(columns="_millisecond")
    unique = len(candidates)
    candidates["utc_slot"] = candidates.timestamp.dt.floor("15min")
    candidates = candidates.sort_values("timestamp").drop_duplicates([column for column in ("scope_id", "iv_method", "utc_slot") if column in candidates], keep="last")
    candidates["provisional"] = candidates.utc_slot.ge(cutoff.floor("15min"))
    return candidates.reset_index(drop=True), pd.DataFrame(excluded).drop(columns="_millisecond", errors="ignore"), {
        "rows": len(facts), "unique_observations": unique, "covered_slots": int((~candidates.provisional).sum()), "excluded_rows": len(excluded)}


def input_fingerprint(chain: pd.DataFrame) -> str:
    columns = [name for name in ("exchange", "instrument", "expiry", "strike", "option_type", "timestamp", "mark_iv", "underlying_price", "delta") if name in chain]
    source = chain[columns].copy()
    if "timestamp" in source:
        source["timestamp"] = pd.to_datetime(source.timestamp, utc=True, errors="coerce").map(lambda value: value.value if pd.notna(value) else None)
    if "expiry" in source:
        source["expiry"] = source.expiry.map(lambda value: str(expiry_timestamp(value)))
    rows = sorted(json.loads(source.to_json(orient="records", double_precision=15)), key=lambda row: json.dumps(row, sort_keys=True))
    return hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _row_key(row: dict) -> str:
    values = {field: _identity_value(row.get(field)) for field in ("timestamp", "scope_id", "generation_id", "input_fingerprint", "history_source", "iv_method", "iv_atm", "skew", "skew_method")}
    stamp = pd.to_datetime(row.get("timestamp"), utc=True, errors="coerce")
    if pd.notna(stamp):
        values["timestamp"] = stamp.isoformat()
    return json.dumps(values, sort_keys=True)


def rolling_statistics(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Full retained windows before range filtering; reset on gaps and method changes."""
    result = frame.copy()
    if not result.empty:
        result["timestamp"] = pd.to_datetime(result.timestamp, utc=True, errors="coerce")
        result = result.dropna(subset=["timestamp"]).sort_values("timestamp").drop_duplicates("timestamp", keep="last")
    windows = {}
    for field, source, required in (("vol_of_vol", "iv_atm", 20), ("regime", "variance_risk_premium", 60)):
        values, outputs, prior, method = [], [], None, None
        for row in result.to_dict("records"):
            if row.get("provisional") is True:
                outputs.append(np.nan)
                continue
            stamp = pd.to_datetime(row["timestamp"], utc=True)
            identity = tuple(value if pd.notna(value) else None for value in (
                row.get("scope_id"), row.get("history_method"), row.get("iv_method"),
                row.get("realized_vol_method") if field == "regime" else None))
            if prior is not None and (stamp.value - prior.value > 30 * 60 * 10**9 or identity != method):
                values = []
            value = row.get(source)
            if value is None or not np.isfinite(float(value)):
                values = []
            else:
                values = [*values, float(value)][-required:]
            output = np.nan
            if len(values) == required:
                deviation = float(np.std(values, ddof=1))
                output = deviation if field == "vol_of_vol" else (values[-1] - float(np.mean(values))) / deviation if deviation > 1e-12 else np.nan
            outputs.append(output)
            prior, method = stamp, identity
        result[field] = outputs
        windows[field] = {"observations": len(values), "required": required,
                          "state": "BUILDING" if len(values) < required else "AVAILABLE" if outputs and np.isfinite(outputs[-1]) else "UNDEFINED"}
    return result, windows


def daily_rv_history(candles: pd.DataFrame, as_of: object) -> pd.DataFrame:
    """Exact existing 30-return formula; timestamps denote availability at close."""
    columns = ["timestamp", "realized_vol_30d", "realized_vol_method"]
    if candles.empty or not {"timestamp", "spot"}.issubset(candles):
        return pd.DataFrame(columns=columns)
    cutoff = pd.to_datetime(as_of, utc=True, errors="coerce")
    if pd.isna(cutoff):
        return pd.DataFrame(columns=columns)
    frame = candles.copy()
    frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True, errors="coerce")
    frame["spot"] = pd.to_numeric(frame.spot, errors="coerce")
    frame = frame.loc[frame.timestamp.lt(cutoff.floor("D")) & np.isfinite(frame.spot) & frame.spot.gt(0)]
    if frame.empty:
        return pd.DataFrame(columns=columns)
    # Keep missing calendar days: dropping them would make thirty returns span more than thirty days.
    daily = frame.sort_values("timestamp").set_index("timestamp").spot.resample("1D").last()
    values = realized_volatility(daily, periods=30, periods_per_year=365)
    return pd.DataFrame({"timestamp": daily.index + pd.Timedelta(days=1),
                         "realized_vol_30d": values.to_numpy(), "realized_vol_method": RV_METHOD})


def rebuild_metric_history(history: pd.DataFrame, candles: pd.DataFrame, as_of: object) -> pd.DataFrame:
    """Only documented IV/skew; RV and VRP rebuilt without look-ahead."""
    if history.empty or "timestamp" not in history:
        return pd.DataFrame()
    frame = history.copy()
    frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True, errors="coerce")
    cutoff = pd.to_datetime(as_of, utc=True)
    frame = frame.loc[frame.timestamp.between(cutoff - pd.Timedelta(days=365), cutoff)]
    # Callers own their grain: recorded history is reconciled before this calculation;
    # Delta/OKX retain their independently documented checkpoints and schemas.
    frame = frame.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
    frame["iv_atm"] = pd.to_numeric(frame.get("iv_atm"), errors="coerce")
    frame["iv_atm"] = frame.iv_atm.where(frame.iv_atm.gt(0) & frame.iv_atm.lt(500))
    frame["skew"] = pd.to_numeric(frame.get("skew"), errors="coerce")
    methods = frame.get("skew_method", pd.Series(None, index=frame.index, dtype="object"))
    frame["skew"] = frame["skew"].where(methods.isin(["MATCHED_25_DELTA", "EXACT_25_DELTA", "INTERPOLATED_25_DELTA", "APPROXIMATE_25_DELTA", "MATCHED_ATM_STRIKE"]))
    rv = daily_rv_history(candles, cutoff)
    rv_by_day = rv.set_index("timestamp").realized_vol_30d if not rv.empty else pd.Series(dtype=float)
    frame["realized_vol_30d"] = frame.timestamp.dt.floor("D").map(rv_by_day)
    frame["realized_vol_method"] = RV_METHOD
    frame["variance_risk_premium"] = (frame.iv_atm / 100) ** 2 - (frame.realized_vol_30d / 100) ** 2
    # At each checkpoint, today's representative is the latest IV known then, not today's future close.
    sessions: dict[str, float] = {}
    session_identity = None
    ranks, percentiles = [], []
    for row in frame.itertuples():
        identity = tuple(value if pd.notna(value) else None for value in (
            getattr(row, "scope_id", None), getattr(row, "iv_method", None)))
        if identity != session_identity:
            sessions.clear()
        session_identity = identity
        provisional = getattr(row, "provisional", False)
        if pd.notna(row.iv_atm) and not provisional:
            sessions[row.timestamp.strftime("%Y-%m-%d")] = float(row.iv_atm)
        values = list(sessions.values())[-252:]
        valid = len(values) == 252 and pd.notna(row.iv_atm) and not provisional
        span = max(values) - min(values) if valid else 0
        ranks.append(100 * (values[-1] - min(values)) / span if valid and span > 0 else np.nan)
        percentiles.append(100 * sum(value <= values[-1] for value in values) / 252 if valid else np.nan)
    frame["iv_rank"], frame["iv_percentile"] = ranks, percentiles
    frame["history_method"] = METHOD
    return frame.reset_index(drop=True)


def _dataset(symbol: str, scope: str) -> str:
    return f"volatility_history_module_{symbol.lower()}_{scope}_v5"


def _legacy_datasets(dataset: str) -> tuple[str, ...]:
    base = dataset.removesuffix("_v5")
    return tuple(base + suffix for suffix in ("_v4", "_v3", ""))


def _progress(repo: MarketRepository, dataset: str, **values: object) -> None:
    repo.write_frame("derived", "all", dataset + "_progress", pd.DataFrame([{
        "timestamp": pd.Timestamp.now(tz="UTC"), "method": METHOD, **values,
    }]))


def _replay(payload: dict, key: str) -> None:
    repo = MarketRepository()
    dataset = _dataset(payload["symbol"], payload["history_scope_id"])
    scope = payload["history_scope_id"]
    cutoff = pd.to_datetime(payload.get("updated_at"), utc=True, errors="coerce")
    try:
        if pd.isna(cutoff) or CONNECTORS.stopping:
            return
        progress = repo.latest_frame("derived", "all", dataset + "_progress")
        if not progress.empty and progress.iloc[-1].get("method") == METHOD and progress.iloc[-1].get("state") == "READY":
            completed = pd.to_datetime(progress.iloc[-1].get("cutoff"), utc=True, errors="coerce")
            # The current observation is appended by history_payload independently.
            if pd.notna(completed) and completed.floor("15min") >= cutoff.floor("15min"):
                return
        if repo._cache_size_bytes() >= APP_CONFIG.local_cache_max_bytes:
            _progress(repo, dataset, state="PAUSED_STORAGE", stage="STORAGE LIMIT", last_error="Local cache quota reached")
            return
        previous = repo.latest_frame("derived", "all", dataset)
        migrating = previous.empty
        for legacy_dataset in _legacy_datasets(dataset):
            if previous.empty:
                previous = repo.latest_frame("derived", "all", legacy_dataset)
        if not previous.empty:
            previous["timestamp"] = pd.to_datetime(previous.timestamp, utc=True, errors="coerce")
        # A queued view can precede a recorded observation (including sub-millisecond
        # timestamps). Rebuild only up to its clock, without discarding newer facts
        # or making the repository reject the final batch as a stale snapshot.
        newer = previous.loc[previous.timestamp.gt(cutoff)] if not previous.empty else previous
        rows = {_row_key(row): row for row in previous.to_dict("records") if row.get("timestamp")}
        if migrating:
            required = {"exclusion_reason", "input_fingerprint", "scope_id", "iv_method"}
            for legacy_dataset in _legacy_datasets(dataset)[:2]:
                rejected = repo.latest_frame("derived", "all", legacy_dataset + "_excluded")
                if required.issubset(rejected.columns):
                    # Recover only independently identified facts; unknown copies
                    # and conflicting fingerprints stay in the legacy diagnostics.
                    recovered = rejected.loc[rejected.exclusion_reason.eq("AMBIGUOUS_OBSERVATION_IDENTITY")
                                             & rejected.input_fingerprint.notna() & rejected.input_fingerprint.astype(str).ne("")
                                             & rejected.scope_id.eq(scope) & rejected.iv_method.eq("MARK_IV")].drop(columns="exclusion_reason")
                    for row in recovered.to_dict("records"):
                        rows[_row_key(row)] = row
        candidate = repo.latest_frame("derived", "all", dataset + "_candidate")
        for row in candidate.to_dict("records"):
            stamp = pd.to_datetime(row.get("timestamp"), utc=True, errors="coerce")
            if row.get("history_method") == METHOD and row.get("scope_id") == scope and pd.notna(stamp) and stamp <= pd.Timestamp.now(tz="UTC"):
                rows[_row_key(row)] = row
        journal = repo.latest_frame("derived", "all", dataset + "_journal")
        imported = {str(row["file"]): str(row["fingerprint"]) for row in journal.to_dict("records")}
        methods_documented = (not previous.empty
                              and previous.get("iv_method", pd.Series(None, index=previous.index)).fillna("").astype(str).str.strip().ne("").all()
                              and previous.get("scope_id", pd.Series(None, index=previous.index)).eq(scope).all())
        if migrating and methods_documented:
            # Window semantics changed, not immutable quote decoding. Only
            # reuse journals when the retained observations document the IV method.
            for legacy_dataset in _legacy_datasets(dataset)[:2]:
                legacy_journal = repo.latest_frame("derived", "all", legacy_dataset + "_journal")
                for row in legacy_journal.to_dict("records"):
                    fingerprint = str(row.get("fingerprint", ""))
                    if fingerprint.startswith(("VOLATILITY_HISTORY_UTC_SLOTS_V4:", "VOLATILITY_HISTORY_UTC_SLOTS_V3:")):
                        imported.setdefault(str(row["file"]), METHOD + ":" + fingerprint.split(":", 1)[1])
        processed = recovered = rejected = 0

        def checkpoint() -> None:
            if rows:
                _write_confirmed(repo, dataset + "_candidate", pd.DataFrame(rows.values()).assign(history_method=METHOD))
            if imported:
                _write_confirmed(repo, dataset + "_journal", pd.DataFrame([
                    {"file": name, "fingerprint": value, "method": METHOD} for name, value in imported.items()]))

        def pause_if_stopping() -> bool:
            if not CONNECTORS.stopping:
                return False
            # A partial file is not journaled; its facts deduplicate on resume.
            checkpoint()
            _progress(repo, dataset, state="PAUSED", stage="APPLICATION CLOSING",
                      files_processed=processed, recovered_points=len(rows), unverified_files=rejected, last_error=None)
            return True

        if pause_if_stopping():
            return
        _progress(repo, dataset, state="REBUILDING", stage="LOCAL METRICS", files_processed=0, recovered_points=0, unverified_files=0)
        # Read one file at a time. Never retain hundreds of quote DataFrames.
        datasets = [f"option_metrics_{payload['symbol'].lower()}_{scope}", f"volatility_history_{payload['symbol'].lower()}_{scope}"]
        files = [path for name in datasets for path in repo.manifest.files("derived", "all", name)]
        started = monotonic()
        for path in sorted(files):
            if pause_if_stopping():
                return
            stat = path.stat()
            fingerprint = f"{METHOD}:{stat.st_size}:{stat.st_mtime_ns}"
            if imported.get(str(path)) == fingerprint:
                continue
            try:
                chunk = pd.read_parquet(path)
                if not {"timestamp", "scope_id", "metric_schema_version"}.issubset(chunk):
                    rejected += 1
                    continue
                chunk = chunk.loc[chunk.scope_id.eq(scope) & pd.to_numeric(chunk.metric_schema_version, errors="coerce").eq(METRIC_SCHEMA_VERSION)]
                complete = not pd.to_datetime(chunk.timestamp, utc=True, errors="coerce").gt(cutoff).any()
                for row in chunk.to_dict("records"):
                    stamp = pd.to_datetime(row.get("timestamp"), utc=True, errors="coerce")
                    if pd.notna(stamp) and cutoff - pd.Timedelta(days=365) <= stamp <= cutoff:
                        fact = {column: row.get(column) for column in ("timestamp", *FIELDS, "scope_id", "skew_method", "generation_id", "input_fingerprint", "iv_method", "realized_vol_method", "history_method", "history_source")}
                        rows[_row_key(fact)] = fact
                if complete:
                    imported[str(path)] = fingerprint
            except (OSError, ValueError):
                rejected += 1
            processed += 1
            if monotonic() - started >= 2:
                _progress(repo, dataset, state="REBUILDING", stage="LOCAL METRICS", files_processed=processed, recovered_points=len(rows), unverified_files=rejected)
                started = monotonic()
        # Native quote snapshots are a separate proof source; accept only canonical USD/IV units.
        venues = [str(value).lower() for value in (payload.get("requested_venues") or payload.get("venues") or [])]
        mode = "RAW" if str(payload.get("scope", "")).upper().startswith("RAW") else "AGGREGATED"
        quote_files = repo.manifest.files("derived", "all", "market_option_chain_raw")
        _progress(repo, dataset, state="REBUILDING", stage="LOCAL QUOTES", files_processed=processed, recovered_points=len(rows), unverified_files=rejected)
        for path in sorted(quote_files, key=str):
            if pause_if_stopping():
                return
            stat = path.stat()
            fingerprint = f"{METHOD}:{stat.st_size}:{stat.st_mtime_ns}"
            if imported.get(str(path)) == fingerprint:
                continue
            complete = True
            try:
                required = {"timestamp", "underlying", "exchange", "normalization_revision", "mark_iv", "expiry", "instrument"}
                # Read just quantitative inputs, not every provenance string/exposure column.
                with parquet.ParquetFile(path) as archive:
                    available = set(archive.schema_arrow.names)
                    if not required.issubset(available):
                        rejected += 1
                        continue
                    columns = required | {"source_expiry", "strike", "option_type", "underlying_price", "delta", "bid_usd", "ask_usd", "mark_price_usd", "last_price_usd"}
                    chunk = archive.read(columns=sorted(columns & available)).to_pandas()
                chunk = chunk.loc[chunk.underlying.astype(str).str.upper().eq(payload["symbol"])
                                  & chunk.exchange.astype(str).str.lower().isin(venues)
                                  & pd.to_numeric(chunk.normalization_revision, errors="coerce").ge(2)].copy()
                chunk["timestamp"] = pd.to_datetime(chunk.timestamp, utc=True, errors="coerce")
                # A queued snapshot can lag an already archived quote. Leave
                # that file resumable until its observations are no longer future.
                complete = not chunk.timestamp.gt(cutoff).any()
                chunk = chunk.loc[chunk.timestamp.between(cutoff - pd.Timedelta(days=365), cutoff)]
                native = chunk.get("source_expiry", chunk.expiry).fillna(chunk.expiry)
                chunk = chunk.loc[native.map(expiry_timestamp).notna()]
                for _, group in chunk.groupby(chunk.timestamp.dt.floor("15min")):
                    if pause_if_stopping():
                        return
                    observed = group.timestamp.max()
                    group = group.loc[group.timestamp.ge(observed - pd.Timedelta(seconds=120))].sort_values("timestamp").drop_duplicates(["exchange", "instrument"], keep="last")
                    group = volatility_maturity_frame(group, observed)
                    if mode == "AGGREGATED":
                        group = aggregate_option_chain(group, now=observed)
                    group = calculate_exposures(group)
                    fingerprint_inputs = input_fingerprint(group)
                    iv, (skew, method) = atm_iv(group), put_call_skew_details(group)
                    if np.isfinite(iv):
                        fact = {"timestamp": observed, "iv_atm": iv, "skew": skew, "skew_method": method,
                                "scope_id": scope, "history_source": "REPLAYED_CANONICAL_QUOTES", "input_fingerprint": fingerprint_inputs, "iv_method": "MARK_IV", "generation_id": None}
                        rows[_row_key(fact)] = fact
                        recovered += 1
            except (OSError, ValueError, KeyError):
                rejected += 1
            processed += 1
            if complete:
                imported[str(path)] = fingerprint
            if monotonic() - started >= 2:
                _progress(repo, dataset, state="REBUILDING", stage="LOCAL QUOTES", files_processed=processed, recovered_points=len(rows), unverified_files=rejected)
                if rows:
                    # Checkpoints are resumable work, not a replacement for the
                    # previously validated series currently displayed by users.
                    checkpoint()
                started = monotonic()
        if pause_if_stopping():
            return
        for row in payload.get("metric_history", []):
            if row.get("scope_id") == scope:
                rows[_row_key(row)] = row
        candles = repo.latest_frame("normalized", "all", f"spot_candles_{payload['symbol'].lower()}_1d")
        prices = candles.rename(columns={"close": "spot"})
        facts = pd.DataFrame(rows.values())
        unidentified = pd.DataFrame()
        if not facts.empty:
            known_method = facts.get("iv_method", pd.Series(None, index=facts.index)).fillna("").astype(str).str.strip().ne("")
            same_scope = facts.get("scope_id", pd.Series(None, index=facts.index)).eq(scope)
            unidentified = facts.loc[~known_method | ~same_scope].copy()
            unidentified["exclusion_reason"] = np.where(~same_scope.loc[unidentified.index], "SCOPE_MISMATCH", "UNVERIFIED_IV_METHOD")
            unidentified = unidentified.loc[pd.to_datetime(unidentified.timestamp, utc=True, errors="coerce").le(cutoff)]
            facts = facts.loc[known_method & same_scope]
        reconciled, exclusions, counts = reconcile_observations(facts, cutoff)
        if not unidentified.empty:
            exclusions = pd.concat([item for item in (exclusions, unidentified) if not item.empty], ignore_index=True)
            counts["excluded_rows"] += len(unidentified)
            counts["rows"] += len(unidentified)
        frame = rebuild_metric_history(reconciled, prices, cutoff)
        frame, windows = rolling_statistics(frame)
        rv = daily_rv_history(prices, cutoff)
        if not newer.empty:
            newer = newer.loc[newer.get("iv_method", pd.Series(None, index=newer.index)).fillna("").astype(str).str.strip().ne("")
                              & newer.get("scope_id", pd.Series(None, index=newer.index)).eq(scope)].copy()
            if migrating:
                # Preserve later factual observations, not obsolete statistics
                # calculated beyond this queued view's cutoff.
                newer[[field for field in FIELDS if field not in {"iv_atm", "skew"}]] = np.nan
                newer[["vol_of_vol", "regime"]] = np.nan
            frame = pd.concat([frame, newer], ignore_index=True).sort_values("timestamp").drop_duplicates("timestamp", keep="last")
        if pause_if_stopping():
            return
        if not exclusions.empty:
            # Diagnostics are cumulative; an older rejected fact must not move
            # the atomic alias backwards or block a newer valid publication.
            rejected_rows = {(_row_key(row), row.get("exclusion_reason")): row
                             for source in (repo.latest_frame("derived", "all", dataset + "_excluded"), exclusions)
                             for row in source.to_dict("records")}
            _write_confirmed(repo, dataset + "_excluded", pd.DataFrame(rejected_rows.values()))
        if rows:
            # Resume from factual inputs, not derived output: validation can
            # legitimately mask skew, which must not alter an input identity.
            _write_confirmed(repo, dataset + "_candidate", pd.DataFrame(rows.values()).assign(history_method=METHOD))
        if not rv.empty:
            _write_confirmed(repo, dataset + "_rv", rv.loc[rv.timestamp.ge(cutoff - pd.Timedelta(days=365))])
        if imported:
            _write_confirmed(repo, dataset + "_journal", pd.DataFrame([{"file": name, "fingerprint": value, "method": METHOD} for name, value in imported.items()]))
        if not frame.empty:
            _write_confirmed(repo, dataset, frame)
        _progress(repo, dataset, state="READY", stage="LOCAL HISTORY COMPLETE", generation_id=payload.get("generation_id"), cutoff=cutoff.isoformat(), files_processed=processed, recovered_points=len(frame), quote_points=recovered, unverified_files=rejected, last_error=None, **counts)
        if _published and not CONNECTORS.stopping:
            _published()
    except StorageLimit as error:
        _progress(repo, dataset, state="PAUSED_STORAGE", stage="STORAGE LIMIT", last_error=str(error))
    except Exception as error:
        LOG.warning("Volatility local history failed for %s", payload["symbol"], exc_info=True)
        _progress(repo, dataset, state="FAILED", stage="RETRY AVAILABLE", last_error=str(error))
    finally:
        with _guard:
            _running.discard(key)


def schedule_history(payload: dict, on_publication: Callable[[], None] | None = None) -> None:
    global _published
    if CONNECTORS.stopping or not payload.get("history_scope_id") or not payload.get("updated_at"):
        return
    key = f"{payload['symbol']}:{payload['history_scope_id']}"
    if pd.isna(pd.to_datetime(payload.get("updated_at"), utc=True, errors="coerce")):
        return
    if on_publication:
        _published = on_publication
    with _guard:
        if CONNECTORS.stopping:
            return
        _active_scopes[key] = {name: payload.get(name) for name in ("symbol", "scope", "history_scope_id", "requested_venues", "venues")}
        if key in _running or monotonic() - _last_started.get(key, -1000) < 60:
            return
        _running.add(key)
        _last_started[key] = monotonic()
    compact = {name: payload.get(name) for name in ("symbol", "scope", "history_scope_id", "requested_venues", "venues", "updated_at", "generation_id", "metric_history")}
    if _submit(_replay, compact, key) is None:
        with _guard:
            _running.discard(key)


def record_collected_history(chain: pd.DataFrame, generation: str | None, venues: list[str], on_publication: Callable[[], None]) -> None:
    """Serial, lightweight recording on collector publication, independent of the tab."""
    global _record_pending
    with _guard:
        if CONNECTORS.stopping or _record_pending:
            return
        scopes = list(_active_scopes.values())
    if chain.empty or "underlying" not in chain:
        return
    if "delta" in venues:
        from app.services.volatility_delta import schedule_recent_catch_up
        schedule_recent_catch_up(on_publication)
    for symbol in ("BTC", "ETH", "SOL"):
        for mode in ("RAW", "AGGREGATED"):
            scope = history_scope_id(symbol, mode, venues)
            if not any(item.get("history_scope_id") == scope for item in scopes):
                scopes.append({"symbol": symbol, "scope": mode, "history_scope_id": scope, "venues": venues})

    def record():
        for context in scopes:
            if CONNECTORS.stopping:
                return
            selected = context.get("requested_venues") or context.get("venues") or venues
            group = chain.loc[chain.underlying.astype(str).str.upper().eq(context["symbol"]) & chain.exchange.astype(str).str.lower().isin(selected)]
            if group.empty:
                continue
            observed = pd.to_datetime(group.timestamp, utc=True, errors="coerce").max()
            repo = MarketRepository()
            previous = repo.latest_frame("derived", "all", _dataset(context["symbol"], context["history_scope_id"]))
            if not previous.empty and "generation_id" in previous and previous.iloc[-1].get("generation_id") == generation:
                continue
            group = volatility_maturity_frame(group, observed)
            if str(context["scope"]).upper().startswith("AGGREGATED"):
                group = aggregate_option_chain(group, now=observed)
            group = calculate_exposures(group)
            iv, (skew, method) = atm_iv(group), put_call_skew_details(group)
            if not np.isfinite(iv):
                continue
            row = option_metric_row(context["symbol"], group, {"iv_atm": iv, "skew": skew, "skew_method": method}, observed.isoformat(), scope_id=context["history_scope_id"])
            row["generation_id"] = generation
            row["input_fingerprint"] = input_fingerprint(group)
            row["iv_method"] = "MARK_IV"
            persist_option_metric_snapshot(context["symbol"], row, context["history_scope_id"])
            schedule_history({**context, "updated_at": observed.isoformat(), "generation_id": generation, "metric_history": row.to_dict("records")}, on_publication)
    def guarded_record():
        global _record_pending
        try:
            record()
        except Exception:
            LOG.warning("Volatility background recording failed; retained history preserved", exc_info=True)
        finally:
            with _guard:
                _record_pending = False
    with _guard:
        _record_pending = True
    if _submit(guarded_record) is None:
        with _guard:
            _record_pending = False


def _json_rows(frame: pd.DataFrame) -> list[dict]:
    import json
    return json.loads(frame.to_json(orient="records", date_format="iso", date_unit="ns"))


def history_payload(payload: dict, history_from: object | None = None, history_to: object | None = None) -> dict:
    """Only compact reads on the UI path; heavy replay remains off-thread."""
    scope, symbol = payload.get("history_scope_id"), payload.get("symbol")
    if not scope or not symbol:
        return {"series": {}, "coverage": {}, "reconstruction": {"state": "NOT_STARTED"}}
    repo = MarketRepository()
    dataset = _dataset(symbol, scope)
    # Periods anchor to now, not to an old retained observation.
    now = pd.Timestamp.now(tz="UTC")
    lower = pd.to_datetime(history_from, utc=True) if history_from else now - pd.Timedelta(days=30)
    upper = min(pd.to_datetime(history_to, utc=True) if history_to else now, now)
    frame = repo.latest_frame("derived", "all", dataset)
    rv_frame = repo.latest_frame("derived", "all", dataset + "_rv")
    legacy = frame.empty
    if legacy:
        for legacy_dataset in _legacy_datasets(dataset):
            if frame.empty:
                frame = repo.latest_frame("derived", "all", legacy_dataset)
            if rv_frame.empty:
                rv_frame = repo.latest_frame("derived", "all", legacy_dataset + "_rv")
        if not frame.empty:
            # Keep factual IV visible while V5 rebuilds independently. Annual
            # values calculated before method separation are not verified.
            frame[["iv_rank", "iv_percentile"]] = np.nan
    current = pd.DataFrame(payload.get("metric_history", []) if frame.empty else payload.get("metric_history", [])[-1:])
    if not current.empty:
        current["timestamp"] = pd.to_datetime(current.timestamp, utc=True, errors="coerce")
        current["history_method"] = METHOD
    if not frame.empty and not current.empty:
        current = current.loc[~current.timestamp.isin(pd.to_datetime(frame.timestamp, utc=True))]
    prefix = frame.iloc[:-62].copy() if not legacy and len(frame) > 62 else pd.DataFrame()
    retained = frame if legacy else frame.tail(62)
    inputs = [item.dropna(axis=1, how="all") for item in (retained, current) if not item.empty]
    combined = pd.concat(inputs, ignore_index=True) if inputs else pd.DataFrame()
    frame, _, counts = reconcile_observations(combined, now)
    if not prefix.empty:
        prefix["provisional"] = False
        frame = pd.concat([prefix, frame], ignore_index=True)
        counts["unique_observations"] += len(prefix)
        counts["covered_slots"] += len(prefix)
        counts["rows"] += len(prefix)
    # Only the tail needs rolling work; historical windows were already validated at publication.
    statistical_inputs = (frame if legacy else frame.tail(61)).copy()
    verified_method = statistical_inputs.get("iv_method", pd.Series(None, index=statistical_inputs.index)).fillna("").astype(str).str.strip().ne("")
    verified_scope = statistical_inputs.get("scope_id", pd.Series(None, index=statistical_inputs.index)).eq(scope)
    statistical_inputs.loc[~verified_method | ~verified_scope, ["iv_atm", "variance_risk_premium"]] = np.nan
    tail, windows = rolling_statistics(statistical_inputs)
    if not frame.empty:
        for field in ("vol_of_vol", "regime"):
            if field not in frame or legacy:
                frame[field] = np.nan
            changed = tail if legacy else tail.tail(max(1, len(current)))
            frame.loc[changed.index, field] = changed[field]
    market_clock = pd.to_datetime(payload.get("updated_at"), utc=True, errors="coerce")
    sessions = 0
    if not frame.empty and "iv_atm" in frame:
        stamps = pd.to_datetime(frame.timestamp, utc=True, errors="coerce")
        iv = pd.to_numeric(frame.iv_atm, errors="coerce")
        factual = ~frame.provisional & stamps.le(market_clock if pd.notna(market_clock) else upper)
        known = np.isfinite(iv) & iv.gt(0) & iv.lt(500) & factual
        known &= frame.get("iv_method", pd.Series(None, index=frame.index)).fillna("").astype(str).str.strip().ne("")
        known &= frame.get("scope_id", pd.Series(None, index=frame.index)).eq(scope)
        identity_columns = [column for column in ("scope_id", "iv_method") if column in frame]
        if identity_columns and factual.any():
            identity = frame[identity_columns].fillna("").astype(str)
            segment = identity.ne(identity.shift()).any(axis=1).cumsum()
            known &= segment.eq(segment.loc[factual].iloc[-1])
        sessions = int(stamps.loc[known].dt.normalize().nunique())
    windows["iv_rank"] = {"observations": min(sessions, 252), "required": 252,
                          "state": "BUILDING" if sessions < 252 else "AVAILABLE"}
    # Prepare each independent series once, not once per displayed metric.
    # Keep repository frames untouched; callers may retain those observations.
    frame, rv_frame = frame.copy(), rv_frame.copy()
    for source in (frame, rv_frame):
        if not source.empty:
            source["timestamp"] = pd.to_datetime(source.timestamp, utc=True, errors="coerce")
            source["scope_id"] = scope
    series, coverage = {}, {}
    for field in (*FIELDS, "vol_of_vol", "regime"):
        independent_rv = field == "realized_vol_30d" and not rv_frame.empty
        source = rv_frame if independent_rv else frame
        cadence = 86400 if independent_rv else 900
        if source.empty or field not in source:
            selected = pd.DataFrame()
        else:
            columns = [column for column in ("timestamp", field, "scope_id", "skew_method", "realized_vol_method", "history_method", "history_source", "generation_id", "input_fingerprint", "iv_method", "utc_slot", "provisional") if column in source]
            selected = source.loc[source.timestamp.between(lower, upper), columns].sort_values("timestamp").drop_duplicates("timestamp", keep="last")
        points = [] if selected.empty else _json_rows(selected.rename(columns={field: "value"}))
        valid = sum(point.get("value") is not None for point in points)
        # Count actual UTC checkpoints, not an extra partial day at each range edge.
        expected = max(0, int((upper.floor(f"{cadence}s") - lower.ceil(f"{cadence}s")).total_seconds() // cadence) + 1)
        series[field] = points
        coverage[field] = {"scope_id": scope, "cadence_seconds": cadence, "method": RV_METHOD if cadence == 86400 else METHOD,
                           "from": points[0]["timestamp"] if points else None, "to": points[-1]["timestamp"] if points else None,
                           "valid_points": valid, "rows": len(points), "expected_points": expected,
                           "unique_observations": len(points), "covered_slots": sum(point.get("value") is not None and not point.get("provisional", False) for point in points),
                           "state": "NO_DATA" if not valid else "LIMITED" if valid < expected else "AVAILABLE"}
    progress = repo.latest_frame("derived", "all", dataset + "_progress")
    reconstruction = _json_rows(progress)[-1] if not progress.empty else {"state": "NOT_STARTED"}
    return {"scope_id": scope, "method": METHOD, "period_from": lower.isoformat(), "period_to": upper.isoformat(),
            "series": series, "coverage": coverage, "windows": windows, "reconstruction": reconstruction, "identity_counts": counts}
