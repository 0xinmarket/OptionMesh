from __future__ import annotations

from datetime import timedelta
from threading import Barrier
from types import SimpleNamespace

import pandas as pd
import pytest

import app.api as api
from app.data.aggregator import aggregate_option_chain
from app.api_models import VolatilityIndexResponse
from app.core.capabilities import DataState
from app.services import market
from app.services.greeks import black_scholes
from app.services.market_models import CandleHistory, MarketSnapshot
from app.services.option_history import history_scope_id
from app.services.volatility_index import METHODOLOGY_VERSION, build_volatility_index_response

pytestmark = pytest.mark.usefixtures("isolated_vi_view")


@pytest.mark.parametrize("version", [2, 3])
def test_vi_archive_resumes_successful_scan_without_dropping_old_points(monkeypatch, version):
    now = pd.Timestamp.now(tz="UTC").timestamp()
    previous_scan = now - 7200
    old_point = {"timestamp": pd.Timestamp(now - 86400 * 3, unit="s", tz="UTC").isoformat(), "value": 40.0}
    retained = {"points": [old_point], "state": "SCANNED", "replay_version": version}
    monkeypatch.setattr(api, "time", lambda: now)
    monkeypatch.setattr(api, "_read_model_snapshot", lambda _: (previous_scan, retained))
    reads, rebuilt = [], []
    class Repository:
        def iter_sampled_frames(self, layer, venue, dataset, since, **kwargs):
            reads.append(since)
            return iter([])
    monkeypatch.setattr(api, "MarketRepository", Repository)
    def replay(frames, *_args):
        assert list(frames) == []
        return [{"timestamp": pd.Timestamp(now - 60, unit="s", tz="UTC").isoformat(), "value": 42.0}]
    monkeypatch.setattr(api, "replay_vi", replay)
    monkeypatch.setattr(api, "_schedule_read_model_refresh", lambda _key, _name, build, _usable: rebuilt.append(build()))
    assert api._volatility_archive_payload("BTC", 14, ["deribit"], "scope") is retained
    expected = int(previous_scan * 1000) if version == 3 else int((now - 365 * 86400) * 1000)
    assert reads == [expected, expected]
    assert rebuilt[0]["points"] == [old_point, {"timestamp": pd.Timestamp(now - 60, unit="s", tz="UTC").isoformat(), "value": 42.0}]


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
def test_fresh_symbol_generation_is_not_replaced_by_older_global_publication(monkeypatch, mode):
    from app.services.collector import MARKET_COLLECTOR
    old_time = "2026-10-18T20:00:00Z"
    fresh_time = "2026-10-18T20:08:00Z"
    venues = ("deribit", "okx")
    old_rows = _raw_vi_chain(venues).assign(timestamp=old_time)
    old_rows["expiry"] = old_rows.expiry.map({"E20": "2026-11-07T08:00:00Z", "E40": "2026-11-27T08:00:00Z"})
    new_rows = old_rows.assign(timestamp=fresh_time, mark_iv=60.)
    old = MarketSnapshot(old_rows, "RAW", venues, updated_at=old_time, generation_id="global-old")
    new = MarketSnapshot(new_rows, "RAW", venues, updated_at=fresh_time, generation_id="symbol-fresh", requested_venues=venues)
    aggregated = market.derive_aggregated_chain_snapshot(new)
    assert not aggregated.chain.empty
    monkeypatch.setattr(market, "_market_snapshot_cache", {(venues, "RAW"): (market.monotonic(), old)})
    monkeypatch.setattr(market, "_chain_cache", {
        ("BTC", venues, "RAW"): (market.monotonic(), new),
        ("BTC", venues, "AGGREGATED"): (market.monotonic(), aggregated),
    })
    monkeypatch.setattr(market, "_chain_cache_sizes", {})
    monkeypatch.setattr(MARKET_COLLECTOR, "status", lambda: {"running": True, "writer": True, "venues": venues})
    monkeypatch.setattr(market, "MarketRepository", lambda: pytest.fail("No I/O or duplicate collection on read"))
    selected = market.load_chain("BTC", list(reversed(venues)), mode, "test")
    assert selected is (new if mode == "RAW" else aggregated)
    assert selected.updated_at == fresh_time
    assert selected.generation_id == "symbol-fresh"
    assert market._market_snapshot_cache[(venues, "RAW")][1] is old


def _raw_vi_chain(venues: tuple[str, ...] = ("deribit", "okx")) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for exchange in venues:
        for dte in (20.0, 40.0):
            for strike in range(70, 131, 10):
                for option_type in ("C", "P"):
                    priced = black_scholes(pd.DataFrame([{
                        "underlying_price": 100.0,
                        "strike": float(strike),
                        "dte": dte,
                        "mark_iv": 50.0,
                        "option_type": option_type,
                    }])).iloc[0]
                    mid = float(priced.theo)
                    volume = 1.0
                    open_interest = 1.0
                    rows.append({
                        "exchange": exchange,
                        "underlying": "BTC",
                        "instrument": f"BTC-{exchange}-{int(dte)}-{strike}-{option_type}",
                        "expiry": f"E{int(dte)}",
                        "dte": dte,
                        "strike": float(strike),
                        "option_type": option_type,
                        "bid_usd": max(mid * 0.995, 1e-8),
                        "ask_usd": mid * 1.005,
                        "mark_usd": mid,
                        "last_usd": mid,
                        "mark_iv": 50.0,
                        "underlying_price": 100.0,
                        "open_interest": open_interest,
                        "open_interest_underlying": open_interest,
                        "volume_24h": volume,
                        "volume_underlying": volume,
                        "oi_notional_usd": open_interest * 100.0,
                        "volume_notional_usd": volume * 100.0,
                        "contract_multiplier": 1.0,
                        "price_currency": "USD",
                        "timestamp": "2026-08-26T08:00:00Z",
                    })
    return pd.DataFrame(rows)


def test_vi_builder_keeps_index_but_never_historizes_old_rv_as_current():
    observed = "2026-10-28T12:00:00Z"
    raw = MarketSnapshot(_raw_vi_chain(("deribit",)).assign(timestamp=observed), "RAW", ("deribit",),
                         updated_at=observed, generation_id="rv-stale-proof")
    daily = pd.DataFrame({"timestamp": pd.date_range("2026-07-01", periods=61, freq="D", tz="UTC"),
                          "close": [100 + i + (i % 3) for i in range(61)]})
    payload = build_volatility_index_response("BTC", 30., raw, raw, pd.DataFrame(), daily,
                                              pd.DataFrame(), ["deribit"])
    assert payload["current"]["vi"] is not None
    assert payload["current"]["rv"] is None
    assert payload["current"]["drift_vol_points"] is None
    assert payload["current"]["variance_risk_premium"] is None
    assert payload["history"][-1]["rv"] is None
    assert "NO_COMPATIBLE_CURRENT_CLOSED_PRICE_WINDOW" in payload["quality"]["warnings"]


def _install_common_vi_fakes(monkeypatch, raw_snapshot: MarketSnapshot) -> list[tuple[str, tuple[str, ...], str, str]]:
    monkeypatch.setattr(api, "_volatility_archive_payload", lambda *_args: {"points": [], "state": "SCANNED"})
    chain_calls: list[tuple[str, tuple[str, ...], str, str]] = []
    monkeypatch.setattr(api, "load_instrument_catalog", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("VI cold path must not load the global instrument catalog")))

    def load_chain(symbol: str, venues: list[str], mode: str, session_id: str, *, refresh_retained: bool, revalidate_async: bool):
        chain_calls.append((symbol, tuple(venues), mode, session_id))
        assert mode == "RAW"
        assert refresh_retained is False
        assert revalidate_async is True
        return raw_snapshot

    monkeypatch.setattr(api, "load_chain", load_chain)
    monkeypatch.setattr(
        api,
        "load_public_candles_cache_first",
        lambda symbol, interval, _limit, **_kwargs: CandleHistory(
            pd.DataFrame(), symbol, interval, "LOCAL CACHE MISS · REFRESHING", DataState.SYNCHRONIZING, "2026-08-26T08:00:00Z"
        ),
    )
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: pd.DataFrame())
    monkeypatch.setattr(api, "persist_option_metric_snapshot", lambda *_args, **_kwargs: None)
    return chain_calls


def test_periodic_vi_does_not_block_quote_notifications_on_a_durable_rescan(monkeypatch):
    raw = MarketSnapshot(_raw_vi_chain(), "RAW", ("deribit", "okx"),
                         updated_at="2026-08-26T08:00:00Z", generation_id="completed-collector")
    _install_common_vi_fakes(monkeypatch, raw)
    monkeypatch.setattr(api, "load_chain", market.load_chain)
    monkeypatch.setattr(market, "_collector_market_snapshot", lambda *_args, **_kwargs: raw)
    monkeypatch.setattr(market, "_persisted_chain_snapshot", lambda *_args, **_kwargs: pytest.fail("Periodic VI must not rescan disk ahead of new quote notifications"))
    scheduled = []
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *args, **kwargs: scheduled.append((args, kwargs)))
    payload = api._volatility_index_payload("BTC", 30., ["deribit", "okx"])
    assert payload["generation_id"] == raw.generation_id
    assert pd.Timestamp(payload["timestamp"]) == pd.Timestamp(raw.updated_at)
    assert payload["current"]["vi"] is not None
    assert len(scheduled) == 1
    assert scheduled[0][0][1:] == ("BTC", ["deribit", "okx"], "RAW", "system")
    assert scheduled[0][1] == {"allow_owned": True}


def test_volatility_index_cold_build_uses_one_raw_chain_load(monkeypatch) -> None:
    raw_snapshot = MarketSnapshot(_raw_vi_chain(), "RAW · LIVE", ("deribit", "okx"), (), DataState.LIVE, "2026-08-26T08:00:00Z")
    chain_calls = _install_common_vi_fakes(monkeypatch, raw_snapshot)
    monkeypatch.setattr(api, "derive_aggregated_chain_snapshot", lambda *_args: (_ for _ in ()).throw(AssertionError("VI consolidates its own quotes")))

    payload = api._volatility_index_payload("BTC", 30.0, ["deribit", "okx"])

    assert chain_calls == [("BTC", ("deribit", "okx"), "RAW", "system")]
    assert payload["history_scope_id"] == history_scope_id(
        "BTC",
        "AGGREGATED",
        ["deribit", "okx"],
        methodology=f"{METHODOLOGY_VERSION}:target_days=30",
    )
    assert {row["venue"] for row in payload["by_venue"]} == {"deribit", "okx"}
    assert VolatilityIndexResponse(**payload).symbol == "BTC"


def test_variance_strip_preserves_values_and_contributors_without_row_series(monkeypatch):
    from app.services.volatility import volatility_index_calculation
    chain = _raw_vi_chain()
    chain["venues"] = "deribit,other"
    chain.loc[chain.exchange.eq("okx"), "venues"] = None
    expected = volatility_index_calculation(chain, 30., symbol="BTC")
    monkeypatch.setattr(pd.DataFrame, "apply", lambda *_args, **_kwargs: pytest.fail("No Series construction per quote"))
    actual = volatility_index_calculation(chain, 30., symbol="BTC")
    assert actual == expected
    assert set(actual.near_term.venues) == {"deribit", "okx", "other"}
    assert volatility_index_calculation(chain.iloc[::-1], 30., symbol="BTC") == expected


def test_quote_callback_precedes_aggregation_and_receives_the_exact_source_generation(monkeypatch):
    from app.services.collector import MARKET_COLLECTOR
    raw = MarketSnapshot(_raw_vi_chain(("deribit",)), "RAW", ("deribit",),
                         updated_at="2026-08-26T08:00:00Z", generation_id="observed")
    monkeypatch.setattr(market, "_chain_cache", {})
    monkeypatch.setattr(market, "_chain_cache_sizes", {})
    monkeypatch.setattr(market, "_load_chain_uncached", lambda *_args, **_kwargs: raw)
    events = []
    def published(symbol, snapshot):
        assert symbol == "BTC" and snapshot is raw
        events.append("quotes")
    monkeypatch.setattr(MARKET_COLLECTOR, "after_chain", published)
    def aggregate(snapshot):
        assert events == ["quotes"]
        events.append("aggregate")
        return snapshot
    monkeypatch.setattr(market, "derive_aggregated_chain_snapshot", aggregate)
    assert market.refresh_chain_snapshot("BTC", ["deribit"], "RAW", "collector") is raw
    assert events == ["quotes", "aggregate"]


@pytest.mark.parametrize("variant", ["regular", "categories", "float32", "missing", "duplicates"])
def test_batched_terms_match_scalar_reference_for_every_expiry(variant):
    from app.services.volatility import volatility_index_calculation, _single_term_diagnostics
    chain = _raw_vi_chain()
    if variant == "categories":
        chain["exchange"] = chain.exchange.astype("category")
        chain["venues"] = pd.Series([None] * len(chain), dtype="category")
    elif variant == "float32":
        chain[["dte", "bid_usd", "ask_usd"]] = chain[["dte", "bid_usd", "ask_usd"]].astype("float32")
    elif variant == "missing":
        chain["strike"] = pd.Series([None] * len(chain), dtype="Float64")
    elif variant == "duplicates":
        chain = pd.concat([chain, chain.iloc[:7]])
    expected = tuple(_single_term_diagnostics(group, 0.) for _, group in chain.groupby("expiry", sort=False))
    result = volatility_index_calculation(chain, 30., symbol="BTC")
    assert result.terms == expected


def test_vi_reads_prices_and_history_concurrently_then_captures_current_quotes(monkeypatch) -> None:
    raw_snapshot = MarketSnapshot(_raw_vi_chain(("deribit",)), "RAW · LIVE", ("deribit",), (), DataState.LIVE, "2026-08-26T08:00:00Z")
    started: set[str] = set()
    barrier = Barrier(3, timeout=5.0)

    def mark_started(name: str) -> None:
        started.add(name)
        barrier.wait()

    def load_chain(*_args, **_kwargs):
        assert started == {"5m", "1d", "history"}
        started.add("raw")
        return raw_snapshot

    def load_candles(_symbol: str, interval: str, _limit: int, **_kwargs):
        mark_started(interval)
        return CandleHistory(pd.DataFrame(), _symbol, interval, "LOCAL CACHE MISS · REFRESHING", DataState.SYNCHRONIZING, "2026-08-26T08:00:00Z")

    def load_history(*_args, **_kwargs):
        mark_started("history")
        return pd.DataFrame()

    monkeypatch.setattr(api, "load_instrument_catalog", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("catalog should not be loaded")))
    monkeypatch.setattr(api, "load_chain", load_chain)
    monkeypatch.setattr(api, "load_public_candles_cache_first", load_candles)
    monkeypatch.setattr(api, "load_option_metric_history", load_history)
    monkeypatch.setattr(api, "persist_option_metric_snapshot", lambda *_args, **_kwargs: None)

    payload = api._volatility_index_payload("BTC", 30.0, ["deribit"])

    assert started == {"raw", "5m", "1d", "history"}
    assert VolatilityIndexResponse(**payload).symbol == "BTC"


def test_derived_aggregated_snapshot_matches_market_delivery_semantics() -> None:
    fresh_at = pd.Timestamp.now(tz="UTC").isoformat()
    stale_at = (pd.Timestamp.now(tz="UTC") - timedelta(minutes=20)).isoformat()
    cases = (
        (_raw_vi_chain(("deribit",)).assign(timestamp=fresh_at), (), False, "AGGREGATED · LIVE", DataState.LIVE),
        (
            _raw_vi_chain(("deribit",)).assign(timestamp=fresh_at),
            ("Okx: timeout",),
            False,
            "AGGREGATED · LIVE · PARTIAL VENUES",
            DataState.LIVE,
        ),
        (
            _raw_vi_chain(("deribit",)).assign(timestamp=stale_at),
            ("Okx: timeout",),
            True,
            "AGGREGATED · CACHE FALLBACK",
            DataState.PARTIAL_HISTORY,
        ),
    )
    for chain, failures, stale_fallback, expected_scope, expected_state in cases:
        raw_scope, raw_state, raw_updated_at = market._snapshot_delivery(
            "RAW",
            chain,
            failures=failures,
            used_stale_fallback=stale_fallback,
        )
        raw_snapshot = MarketSnapshot(chain, raw_scope, ("deribit",), failures, raw_state, raw_updated_at)
        canonical_scope, canonical_state, canonical_updated_at = market._snapshot_delivery(
            "AGGREGATED",
            chain,
            failures=failures,
            used_stale_fallback=stale_fallback,
        )

        derived = market.derive_aggregated_chain_snapshot(raw_snapshot)

        assert canonical_scope == expected_scope
        assert canonical_state == expected_state
        assert derived.scope == expected_scope
        assert derived.state == expected_state
        assert derived.updated_at == canonical_updated_at
        assert derived.exchanges == raw_snapshot.exchanges
        assert derived.failures == raw_snapshot.failures
        # Both calls stamp diagnostic row ages at execution time. Their factual
        # values must be identical; sub-second age drift is expected.
        pd.testing.assert_frame_equal(
            derived.chain.reset_index(drop=True),
            aggregate_option_chain(chain).reset_index(drop=True),
            check_exact=False,
            atol=1.0,
        )


def test_volatility_index_optimized_payload_matches_builder_for_same_frames(monkeypatch) -> None:
    raw_snapshot = MarketSnapshot(_raw_vi_chain(), "RAW · LIVE", ("deribit", "okx"), (), DataState.LIVE, "2026-08-26T08:00:00Z")
    _install_common_vi_fakes(monkeypatch, raw_snapshot)

    payload = api._volatility_index_payload("BTC", 30.0, ["deribit", "okx"])
    expected_consolidated = market.derive_aggregated_chain_snapshot(raw_snapshot)
    expected = build_volatility_index_response(
        symbol="BTC",
        target_days=30.0,
        consolidated_snapshot=expected_consolidated,
        raw_snapshot=raw_snapshot,
        intraday_candles=pd.DataFrame(),
        daily_candles=pd.DataFrame(),
        history=pd.DataFrame(),
        expected_venues=["deribit", "okx"],
    )

    assert payload["current"] == expected["current"]
    assert payload["consolidated"] == expected["consolidated"]
    assert payload["by_venue"] == expected["by_venue"]
    assert payload["methodology"] == expected["methodology"]
    expected["quality"]["warnings"] = [
        *expected["quality"]["warnings"],
        "SPOT_CANDLES_5M_SYNCHRONIZING",
        "SPOT_CANDLES_1D_SYNCHRONIZING",
    ]
    expected["quality"]["state"] = "LIMITED_COVERAGE"
    assert payload["quality"] == expected["quality"]


def test_volatility_index_missing_inputs_remain_truthful_not_zero_filled(monkeypatch) -> None:
    raw_snapshot = MarketSnapshot(
        _raw_vi_chain(("deribit",)),
        "RAW · PARTIAL HISTORY",
        ("deribit",),
        ("Okx: timeout",),
        DataState.PARTIAL_HISTORY,
        "2026-08-26T08:00:00Z",
    )
    chain_calls = _install_common_vi_fakes(monkeypatch, raw_snapshot)

    def failed_candles(*_args, **_kwargs):
        raise RuntimeError("spot candles unavailable")

    monkeypatch.setattr(api, "load_public_candles_cache_first", failed_candles)

    payload = api._volatility_index_payload("BTC", 30.0, ["deribit", "okx"])

    assert len(chain_calls) == 1
    assert payload["current"]["rv"] is None
    assert payload["current"]["variance_risk_premium"] is None
    assert payload["current"]["rv"] != 0
    assert payload["quality"]["state"] == "LIMITED_COVERAGE"
    assert "Okx: timeout" in payload["quality"]["warnings"]
    assert "INSUFFICIENT_REGULAR_PRICE_HISTORY_FOR_RV30" in payload["quality"]["warnings"]


def test_vi_candle_cache_miss_schedules_refresh_once_without_caller_network(monkeypatch) -> None:
    submissions: list[tuple[object, tuple[str, str, int]]] = []

    class EmptyRepository:
        def latest_frame(self, *_args, **_kwargs):
            return pd.DataFrame()

    class Executor:
        def submit(self, fn, cache_key):
            submissions.append((fn, cache_key))
            return SimpleNamespace()

    monkeypatch.setattr(market, "MarketRepository", EmptyRepository)
    monkeypatch.setattr(market, "_candle_refresh_executor", Executor())
    monkeypatch.setattr(
        market,
        "_load_public_candles_network_first",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("caller must not load candles over the network")),
    )
    key = ("ETH", "5m", 9_000)
    with market._candle_refresh_guard:
        market._candle_refreshing.clear()
    market._candle_cache.pop(key, None)
    try:
        first = market.load_public_candles_cache_first("ETH", "5m", 9_000)
        second = market.load_public_candles_cache_first("ETH", "5m", 9_000)
    finally:
        market._candle_cache.pop(key, None)
        with market._candle_refresh_guard:
            market._candle_refreshing.clear()

    assert first.candles.empty
    assert second.candles.empty
    assert first.state == DataState.SYNCHRONIZING
    assert first.source == "LOCAL CACHE MISS · REFRESHING"
    assert submissions == [(market._refresh_public_candles, key)]


def test_short_candle_refresh_cannot_truncate_retained_rv_window() -> None:
    timestamps = pd.date_range("2026-08-01", periods=9_000, freq="5min", tz="UTC")
    retained = pd.DataFrame({"timestamp": timestamps, "close": range(9_000)})
    incoming = pd.DataFrame({"timestamp": timestamps[-2_000:], "close": range(20_000, 22_000)})

    merged = market._merge_candle_history(retained, incoming, "5m", 2_000)

    assert len(merged) == 9_000
    assert merged.iloc[-1]["close"] == 21_999


def test_vi_ignores_unused_price_history_and_standalone_venue_failure(monkeypatch) -> None:
    fresh = pd.Timestamp.now(tz="UTC").isoformat()
    raw = MarketSnapshot(_raw_vi_chain(), "RAW", ("deribit", "okx"), (), DataState.LIVE, fresh)
    _install_common_vi_fakes(monkeypatch, raw)
    prices = pd.DataFrame({"timestamp": pd.date_range(end=pd.Timestamp(fresh).floor("5min"), periods=8641, freq="5min"), "close": [100.0] * 8641})
    monkeypatch.setattr(api, "load_public_candles_cache_first", lambda symbol, interval, *_args, **_kwargs: CandleHistory(
        prices if interval == "5m" else pd.DataFrame(), symbol, interval, "PUBLIC", DataState.PARTIAL_HISTORY, fresh))
    builder = api.build_volatility_index_response
    def build(**kwargs):
        result = builder(**kwargs)
        # OKX quotes contribute to the combined strip even when it cannot
        # provide a complete standalone strip of its own.
        result["by_venue"][1]["value"] = None
        result["by_venue"][1]["reason"] = "NO_VALID_VARIANCE_TERMS"
        return result
    monkeypatch.setattr(api, "build_volatility_index_response", build)
    payload = api._volatility_index_payload("BTC", 30, ["deribit", "okx"])
    assert payload["current"]["rv"] is not None
    assert payload["quality"]["state"] == "LIVE"
    assert not payload["quality"]["warnings"]
    assert "okx" in payload["meta"]["index_coverage"]["contributing_venues"]
    assert "okx" not in payload["meta"]["index_coverage"]["unavailable_by_venue"]


def test_autonomous_vi_history_only_records_bracketed_horizons(monkeypatch) -> None:
    snapshot = MarketSnapshot(pd.DataFrame({
        "underlying": ["BTC", "BTC", "ETH"],
        "dte": [10.0, 40.0, 5.0],
    }), "RAW", ("deribit",), generation_id="generation")
    calls: list[tuple[str, float]] = []
    monkeypatch.setattr(api, "cached_market_raw_chain", lambda _venues: snapshot)
    def record(symbol, target, _venues, raw_snapshot):
        assert raw_snapshot.generation_id == "generation"
        assert set(raw_snapshot.chain["underlying"]) == {symbol}
        calls.append((symbol, target))
    monkeypatch.setattr(api, "_record_volatility_index_chain", record)

    api._refresh_volatility_index_history()

    assert calls == [("BTC", 14.0), ("BTC", 30.0)]


def test_vi_history_reuses_supplied_generation_without_chain_refresh(monkeypatch) -> None:
    raw = MarketSnapshot(_raw_vi_chain(), "RAW", ("deribit", "okx"), updated_at="2026-08-26T08:00:00Z", generation_id="retained-generation")
    calls = _install_common_vi_fakes(monkeypatch, raw)
    payload = api._volatility_index_payload("BTC", 30, ["deribit", "okx"], raw_snapshot=raw)
    assert calls == []
    assert payload["generation_id"] == "retained-generation"
    assert payload["current"]["vi"] is not None


@pytest.mark.parametrize("case", ["new", "older", "other-scope", "different-venues"])
def test_vi_consumes_compatible_quotes_arriving_while_candles_are_prepared(monkeypatch, case):
    venues = ["deribit", "okx"]
    old = MarketSnapshot(_raw_vi_chain(), "RAW", tuple(venues), updated_at="2026-08-26T08:00Z", generation_id="old", requested_venues=tuple(venues))
    incoming = MarketSnapshot(old.chain.copy(), "RAW", tuple(venues), updated_at="2026-08-26T07:59Z" if case == "older" else "2026-08-26T08:01Z", generation_id="incoming", requested_venues=("deribit",) if case == "different-venues" else tuple(venues))
    _install_common_vi_fakes(monkeypatch, old)
    key = api._read_model_key("volatility-index", "BTC", "RAW", 30.0, api._VOLATILITY_INDEX_READ_MODEL_CONTRACT, "recorded", *sorted(venues))
    monkeypatch.setattr(api, "_vi_visible_model", (key, "BTC", lambda _: None, api.monotonic()))
    def prepare_history(*_):
        with api._read_model_guard:
            api._vi_pending_snapshot = ("other" if case == "other-scope" else key, incoming)
        return pd.DataFrame()
    monkeypatch.setattr(api, "_vi_metric_history", prepare_history)
    payload = api._volatility_index_payload("BTC", 30., venues, "RAW", raw_snapshot=old)
    assert payload["generation_id"] == ("incoming" if case == "new" else "old")
    assert (api._vi_pending_snapshot is None) == (case == "new")


def test_vi_candle_cache_first_returns_retained_memory_without_refresh(monkeypatch) -> None:
    frame = pd.DataFrame([{
        "timestamp": "2026-08-26T08:00:00Z",
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.5,
        "volume": 1.0,
        "symbol": "SOL",
        "interval": "5m",
    }])
    key = ("SOL", "5m", 50)
    market._candle_cache[key] = (
        market.monotonic(),
        CandleHistory(frame, "SOL", "5m", "BYBIT", DataState.LIVE, "2026-08-26T08:00:00Z"),
    )
    monkeypatch.setattr(
        market,
        "_schedule_candle_refresh",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("retained memory should not schedule refresh")),
    )
    try:
        snapshot = market.load_public_candles_cache_first("SOL", "5m", 50)
    finally:
        market._candle_cache.pop(key, None)

    assert len(snapshot.candles) == 1
    assert snapshot.state == DataState.LIVE
    assert snapshot.source == "BYBIT"


def test_volatility_index_uses_nonblocking_candle_cache_miss(monkeypatch) -> None:
    raw_snapshot = MarketSnapshot(_raw_vi_chain(("deribit",)), "RAW · LIVE", ("deribit",), (), DataState.LIVE, "2026-08-26T08:00:00Z")
    chain_calls = _install_common_vi_fakes(monkeypatch, raw_snapshot)

    def cache_only(symbol: str, interval: str, _limit: int, **_kwargs) -> CandleHistory:
        return CandleHistory(pd.DataFrame(), symbol, interval, "LOCAL CACHE MISS · REFRESHING", DataState.SYNCHRONIZING, "2026-08-26T08:00:00Z")

    monkeypatch.setattr(
        api,
        "load_public_candles",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("VI must not call synchronous candle network fallback")),
    )
    monkeypatch.setattr(api, "load_public_candles_cache_first", cache_only)

    payload = api._volatility_index_payload("BTC", 30.0, ["deribit"])

    assert len(chain_calls) == 1
    assert VolatilityIndexResponse(**payload).symbol == "BTC"
    assert payload["current"]["rv"] is None
    assert payload["current"]["variance_risk_premium"] is None
    assert payload["quality"]["state"] == "LIMITED_COVERAGE"
    assert "SPOT_CANDLES_5M_SYNCHRONIZING" in payload["quality"]["warnings"]
    assert "SPOT_CANDLES_1D_SYNCHRONIZING" in payload["quality"]["warnings"]
