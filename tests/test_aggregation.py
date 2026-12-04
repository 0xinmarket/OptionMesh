import math
import time
from itertools import permutations

import pandas as pd

from app.core.capabilities import DataState
from app.data.aggregator import (
    _deduplicate_venue_contract_rows,
    _provenance_frame,
    _quote_venue,
    _venue_list,
    _venue_list_for_numeric,
    aggregate_option_chain,
    aggregate_trades,
    annotate_chain_freshness,
)
from app.data.schemas import enrich_usd_notional
from app.services import market
from app.services.gex import add_exposures
from app.services.greeks import black_scholes


def test_contract_deduplication_hashes_only_unresolved_sort_ties(monkeypatch) -> None:
    keys = ["underlying", "expiry", "strike", "option_type"]
    rows = pd.DataFrame([
        {"exchange": "okx", "instrument": instrument, "underlying": "BTC",
         "expiry": "2026-11-01T08:00:00Z", "strike": strike, "option_type": "C",
         "timestamp": pd.Timestamp(timestamp), "mark_iv": iv}
        for instrument, strike, timestamp, iv in [
            ("older", 60_000., "2026-10-02T00:00:00Z", 40.),
            ("older", 60_000., "2026-10-02T00:01:00Z", 41.),
            ("other", 61_000., "2026-10-02T00:01:00Z", 42.),
            ("conflict", 62_000., "2026-10-02T00:01:00Z", 43.),
            ("conflict", 62_000., "2026-10-02T00:01:00Z", 44.),
        ]
    ])
    original = pd.util.hash_pandas_object
    def hash_conflicts(frame, **kwargs):
        assert len(frame) == 2
        assert set(frame.instrument) == {repr("conflict")}
        return original(frame, **kwargs)
    monkeypatch.setattr(pd.util, "hash_pandas_object", hash_conflicts)
    result = _deduplicate_venue_contract_rows(rows, keys)
    reverse = _deduplicate_venue_contract_rows(rows.iloc[::-1], keys)
    pd.testing.assert_frame_equal(result.reset_index(drop=True), reverse.reset_index(drop=True))
    assert result.loc[result.instrument.eq("older"), "mark_iv"].tolist() == [41.]


def test_aggregate_chain_uses_best_quotes_and_sums_open_interest() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 2., "volume_24h": 3., "underlying_price": 60000., "timestamp": pd.Timestamp("2024-01-01", tz="UTC")},
        {"exchange": "okx", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .11, "ask": .13, "mark": .12, "last": .12, "mark_iv": 52., "open_interest": 4., "volume_24h": 5., "underlying_price": 60010., "timestamp": pd.Timestamp("2024-01-02", tz="UTC")},
    ])
    # This synthetic notional oracle assumes one underlying unit per contract.
    # Production must obtain that unit from metadata, not from a missing field.
    frame["contract_multiplier"] = 1.0
    result = aggregate_option_chain(enrich_usd_notional(frame, price_is_underlying=True)).iloc[0]
    assert result.bid == 6601.1
    assert result.ask == 7200.0
    assert result.open_interest == 6.
    assert result.oi_notional_usd == 360040.
    assert result.venues == "deribit, okx"
    assert result.mark_venues == "deribit, okx"
    assert result.mark_iv_venues == "deribit, okx"
    assert result.oi_notional_venues == "deribit, okx"
    assert result.dte > 0


def test_delta_option_volume_is_scaled_once_in_raw_and_aggregate() -> None:
    frame = pd.DataFrame([{
        "exchange": "delta", "instrument": "C-BTC-100000-271126",
        "underlying": "BTC", "expiry": "27NOV26", "strike": 100_000.0,
        "option_type": "C", "volume_24h": 110.0, "contract_multiplier": 0.001,
        "open_interest": 1_000.0, "underlying_price": 77_000.0,
        "bid": 490.0, "ask": 510.0, "mark": 500.0, "last": 500.0,
        "mark_iv": 50.0, "timestamp": pd.Timestamp("2026-09-19T23:00:00Z"),
    }])

    raw = enrich_usd_notional(frame, price_is_underlying=False)
    aggregated = aggregate_option_chain(raw, now=frame["timestamp"].iloc[0]).iloc[0]

    assert raw.iloc[0].volume_underlying == 0.11
    assert aggregated.volume_underlying == 0.11
    assert aggregated.open_interest_underlying == 1.0


def test_aggregate_chain_preserves_observed_greeks_for_screener() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 50., "delta": .4, "gamma": .01, "open_interest": 2., "volume_24h": 3., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
        {"exchange": "okx", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .11, "ask": .13, "mark": .12, "last": .12, "mark_iv": 52., "delta": .5, "gamma": .03, "open_interest": 4., "volume_24h": 5., "contract_multiplier": 1., "underlying_price": 60010., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
    ])
    result = aggregate_option_chain(enrich_usd_notional(frame, price_is_underlying=True)).iloc[0]
    assert result.delta == .45
    assert result.gamma == .02


def test_aggregate_chain_sums_row_local_exposures_and_preserves_raw_input() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-1FEB26-60000-C", "underlying": "BTC", "expiry": "1FEB26", "dte": 30., "strike": 60000.0, "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 35., "open_interest": 2., "volume_24h": 3., "contract_multiplier": 1., "underlying_price": 59000., "timestamp": pd.Timestamp("2026-01-02T08:00:00Z")},
        {"exchange": "okx", "instrument": "BTC-USD-260201-60000-C", "underlying": "BTC", "expiry": "1FEB26", "dte": 30., "strike": 60000.0, "option_type": "C", "bid": .11, "ask": .13, "mark": .12, "last": .12, "mark_iv": 80., "open_interest": 7., "volume_24h": 5., "contract_multiplier": .1, "underlying_price": 61000., "timestamp": pd.Timestamp("2026-01-02T08:00:00Z")},
    ])
    raw = enrich_usd_notional(frame, price_is_underlying=True)
    unchanged = raw.copy(deep=True)
    priced = add_exposures(black_scholes(raw))
    assert priced["gamma"].nunique() == 2

    result = aggregate_option_chain(raw, now=frame.timestamp.iloc[0]).iloc[0]
    reversed_result = aggregate_option_chain(raw.iloc[::-1].reset_index(drop=True), now=frame.timestamp.iloc[0]).iloc[0]

    for metric in ("gex", "dex", "vex", "cex"):
        expected = priced[metric].sum(min_count=1)
        assert math.isclose(result[metric], expected, rel_tol=1e-12)
        assert result[metric] == reversed_result[metric]
    pd.testing.assert_frame_equal(raw, unchanged)


def test_aggregate_chain_keeps_all_missing_exposures_null() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "P", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 40., "open_interest": float("nan"), "volume_24h": 1., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
        {"exchange": "okx", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "P", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 70., "open_interest": float("nan"), "volume_24h": 1., "contract_multiplier": .1, "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
    ])

    result = aggregate_option_chain(enrich_usd_notional(frame, price_is_underlying=True)).iloc[0]

    assert result[["gex", "dex", "vex", "cex"]].isna().all()


def test_aggregate_chain_tracks_metric_specific_exposure_venues() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 40., "open_interest": 2., "volume_24h": 1., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
        {"exchange": "aevo", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": float("nan"), "open_interest": 3., "volume_24h": 1., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
    ])

    result = aggregate_option_chain(enrich_usd_notional(frame, price_is_underlying=True)).iloc[0]

    assert result.oi_notional_venues == "aevo, deribit"
    assert result[["gex_venues", "dex_venues", "vex_venues", "cex_venues"]].tolist() == ["deribit"] * 4


def test_aggregate_chain_deduplicates_same_venue_contract_before_summing() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-30AUG29-60000-C", "settlement_currency": "BTC", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 2., "volume_24h": 3., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02T00:00:00Z")},
        {"exchange": "deribit", "instrument": "BTC-30AUG29-60000-C", "settlement_currency": "BTC", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .2, "ask": .22, "mark": .21, "last": .21, "mark_iv": 55., "open_interest": 5., "volume_24h": 7., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02T00:00:01Z")},
        {"exchange": "okx", "instrument": "BTC-USD-260830-60000-C", "settlement_currency": "USDT", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .15, "ask": .16, "mark": .155, "last": .155, "mark_iv": 53., "open_interest": 11., "volume_24h": 13., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02T00:00:01Z")},
    ])

    result = aggregate_option_chain(enrich_usd_notional(frame, price_is_underlying=True)).iloc[0]

    assert result.open_interest == 16.
    assert result.volume_24h == 20.
    assert result.bid == 12000.
    assert result.ask == 9600.
    assert result.active_row_count == 2


def test_aggregate_chain_is_invariant_to_input_order() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-30AUG29-60000-C", "settlement_currency": "BTC", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 2., "volume_24h": 3., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02T00:00:00Z")},
        {"exchange": "okx", "instrument": "BTC-USD-260830-60000-C", "settlement_currency": "USDT", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .11, "ask": .13, "mark": .12, "last": .12, "mark_iv": 52., "open_interest": 4., "volume_24h": 5., "contract_multiplier": .1, "underlying_price": 60010., "timestamp": pd.Timestamp("2026-01-02T00:00:02Z")},
        {"exchange": "deribit", "instrument": "BTC-30AUG29-60000-C", "settlement_currency": "BTC", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .2, "ask": .21, "mark": .205, "last": .205, "mark_iv": 51., "open_interest": 3., "volume_24h": 4., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02T00:00:01Z")},
    ])
    first = aggregate_option_chain(enrich_usd_notional(frame, price_is_underlying=True)).iloc[0]
    second = aggregate_option_chain(enrich_usd_notional(frame.iloc[::-1].reset_index(drop=True), price_is_underlying=True)).iloc[0]

    for column in ("bid", "ask", "mark", "open_interest", "volume_24h", "oi_notional_usd", "volume_notional_usd", "venues"):
        assert (pd.isna(first[column]) and pd.isna(second[column])) or first[column] == second[column]


def test_aggregate_chain_breaks_same_timestamp_conflicts_canonically() -> None:
    rows = [
        {"exchange": "deribit", "instrument": "BTC-30AUG29-60000-C", "settlement_currency": "BTC", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 2., "volume_24h": 3., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02T00:00:00Z")},
        {"exchange": "deribit", "instrument": "BTC-30AUG29-60000-C", "settlement_currency": "BTC", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .2, "ask": .22, "mark": .21, "last": .21, "mark_iv": 55., "open_interest": 5., "volume_24h": 7., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02T00:00:00Z")},
        {"exchange": "okx", "instrument": "BTC-USD-260830-60000-C", "settlement_currency": "USDT", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000.0, "option_type": "C", "bid": .15, "ask": .16, "mark": .155, "last": .155, "mark_iv": 53., "open_interest": 11., "volume_24h": 13., "contract_multiplier": .1, "underlying_price": 60010., "timestamp": pd.Timestamp("2026-01-02T00:00:00Z")},
    ]
    observed = []
    for ordering in permutations(rows):
        aggregated = aggregate_option_chain(
            enrich_usd_notional(pd.DataFrame(ordering), price_is_underlying=True),
            now=pd.Timestamp("2026-01-02T00:00:00Z"),
        ).sort_index(axis=1)
        observed.append(aggregated)

    for candidate in observed[1:]:
        pd.testing.assert_frame_equal(observed[0], candidate)


def test_aggregate_trades_deduplicates_and_sorts_stably() -> None:
    frame = pd.DataFrame([
        {"exchange": "okx", "instrument": "BTC-2-C", "trade_id": "2", "side": "SELL", "timestamp": pd.Timestamp("2026-01-02T00:00:02Z"), "price": 2., "size": 1.},
        {"exchange": "deribit", "instrument": "BTC-1-C", "trade_id": "1", "side": "BUY", "timestamp": pd.Timestamp("2026-01-02T00:00:01Z"), "price": 1., "size": 1.},
        {"exchange": "deribit", "instrument": "BTC-1-C", "trade_id": "1", "side": "BUY", "timestamp": pd.Timestamp("2026-01-02T00:00:01Z"), "price": 1., "size": 1.},
    ])

    result = aggregate_trades(frame)

    assert result["trade_id"].tolist() == ["1", "2"]
    assert result["event_id"].tolist() == [
        "deribit|BTC-1-C|trade_id:1",
        "okx|BTC-2-C|trade_id:2",
    ]


def test_aggregate_chain_sums_venue_premium_instead_of_repricing_total_volume() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 2., "volume_24h": 3., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
        {"exchange": "okx", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": .01, "ask": .02, "mark": .015, "last": .015, "mark_iv": 52., "open_interest": 4., "volume_24h": 5., "contract_multiplier": .1, "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
    ])
    normalized = enrich_usd_notional(frame, price_is_underlying=True)

    result = aggregate_option_chain(normalized).iloc[0]

    expected = normalized["mark_usd"].mul(normalized["volume_24h"] * normalized["contract_multiplier"]).sum()
    assert result.premium_notional_usd == expected


def test_aggregate_chain_preserves_comparable_previous_oi_notional() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG24", "strike": 60000.0, "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 2., "previous_open_interest": 1., "volume_24h": 3., "previous_volume_24h": 2., "contract_multiplier": .1, "underlying_price": 60000., "timestamp": pd.Timestamp("2024-01-01", tz="UTC")},
    ])
    normalized = enrich_usd_notional(frame, price_is_underlying=True)
    normalized["previous_oi_notional_usd"] = 6_000.
    result = aggregate_option_chain(normalized, now=frame.timestamp.iloc[0]).iloc[0]
    assert result.previous_oi_notional_usd == 6_000.
    assert result.oi_notional_change_usd == 6_000.


def test_aggregate_chain_does_not_treat_new_venue_oi_as_change() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 12., "previous_open_interest": 10., "volume_24h": 3., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
        {"exchange": "okx", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 100., "previous_open_interest": float("nan"), "volume_24h": 3., "contract_multiplier": .01, "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
    ])
    normalized = enrich_usd_notional(frame, price_is_underlying=True)
    normalized["previous_oi_notional_usd"] = [600_000., float("nan")]
    result = aggregate_option_chain(normalized).iloc[0]
    assert result.oi_change == 2.
    assert result.oi_change_underlying == 2.
    assert result.oi_notional_change_usd == 120_000.
    assert result.open_interest_underlying == 13.


def test_aggregate_native_totals_are_not_sums_of_incompatible_units():
    clock = pd.Timestamp("2026-10-01T00:00:00Z")
    for second_multiplier in (.01, float("nan")):
        frame = pd.DataFrame([
            {"exchange": venue, "underlying": "BTC", "expiry": "30OCT26", "strike": 60_000.,
             "option_type": "C", "bid": 100., "ask": 120., "mark": 110., "last": 110.,
             "mark_iv": 50., "underlying_price": 60_000., "open_interest": quantity,
             "volume_24h": quantity, "contract_multiplier": multiplier, "timestamp": clock}
            for venue, quantity, multiplier in (("bybit", 2., 1.), ("okx", 100., second_multiplier))
        ])
        normalized = enrich_usd_notional(frame, price_is_underlying=False)
        row = aggregate_option_chain(normalized, now=clock).iloc[0]
        assert pd.isna(row.open_interest)
        assert pd.isna(row.volume_24h)
        assert row.oi_venues == ""
        expected_base = 3. if math.isfinite(second_multiplier) else 2.
        assert row.open_interest_underlying == expected_base
        assert row.volume_underlying == expected_base
        assert row.oi_notional_usd == 60_000. * expected_base
        assert row.oi_underlying_venues == ("bybit, okx" if math.isfinite(second_multiplier) else "bybit")
        # Reject only the invalid sum: source rows and valid USD exposures stay intact.
        assert normalized.open_interest.tolist() == [2., 100.]


def test_aggregate_chain_ignores_zero_quotes_and_all_missing_totals() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": 0., "ask": 0., "mark": 0., "last": float("nan"), "mark_iv": float("nan"), "open_interest": float("nan"), "volume_24h": float("nan"), "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
    ])
    result = aggregate_option_chain(enrich_usd_notional(frame, price_is_underlying=True)).iloc[0]
    assert pd.isna(result.bid)
    assert pd.isna(result.ask)
    assert pd.isna(result.open_interest)


def test_aggregate_chain_discards_non_contract_family_rows() -> None:
    frame = pd.DataFrame([
        {"exchange": "okx", "underlying": "BTC", "expiry": "", "strike": float("nan"), "option_type": "C", "bid": 0., "ask": 0., "mark": 0., "last": float("nan"), "mark_iv": float("nan"), "open_interest": float("nan"), "volume_24h": float("nan"), "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": .1, "ask": .2, "mark": .15, "last": .15, "mark_iv": 50., "open_interest": 1., "volume_24h": 1., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
    ])
    result = aggregate_option_chain(enrich_usd_notional(frame, price_is_underlying=True))
    assert result.instrument.tolist() == ["BTC-2029-08-30-60000-C"]
    assert not result.iloc[0].bbo_crossed


def test_aggregate_chain_marks_crossed_consolidated_bbo() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": .2, "ask": .21, "mark": .205, "last": .2, "mark_iv": 50., "open_interest": 1., "volume_24h": 1., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
        {"exchange": "okx", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": .1, "ask": .15, "mark": .125, "last": .15, "mark_iv": 50., "open_interest": 1., "volume_24h": 1., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
    ])
    result = aggregate_option_chain(enrich_usd_notional(frame, price_is_underlying=True)).iloc[0]
    assert result.bbo_crossed
    assert result.quoted_spread_usd < 0


def test_aggregate_chain_fills_missing_spot_from_same_underlying_refresh(monkeypatch) -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29", "strike": 60000., "option_type": "C", "bid": .1, "ask": .2, "mark": .15, "last": .15, "mark_iv": 50., "open_interest": 1., "volume_24h": 1., "contract_multiplier": 1., "underlying_price": 60000., "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
        {"exchange": "okx", "underlying": "BTC", "expiry": "30AUG29", "strike": 61000., "option_type": "C", "bid": .1, "ask": .2, "mark": .15, "last": .15, "mark_iv": 50., "open_interest": 1., "volume_24h": 1., "contract_multiplier": 1., "underlying_price": float("nan"), "timestamp": pd.Timestamp("2026-01-02", tz="UTC")},
    ])
    assign = pd.DataFrame.assign

    def without_full_chain_spot_copy(self, **columns):
        assert "_fallback_spot" not in columns, "Spot reduction must not copy the complete option chain"
        return assign(self, **columns)

    monkeypatch.setattr(pd.DataFrame, "assign", without_full_chain_spot_copy)
    normalized = enrich_usd_notional(frame, price_is_underlying=True)
    original = normalized.copy(deep=True)
    result = aggregate_option_chain(normalized)
    assert result.loc[result["strike"].eq(61000), "underlying_price"].iloc[0] == 60000.
    pd.testing.assert_frame_equal(normalized, original, check_exact=True)


def test_aggregate_chain_excludes_stale_rows_and_tracks_field_provenance() -> None:
    now = pd.Timestamp("2026-08-26T12:00:00Z")
    frame = pd.DataFrame([
        {
            "exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29",
            "strike": 60000., "option_type": "C", "bid": .1, "ask": .12,
            "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 2.,
            "volume_24h": 3., "contract_multiplier": 1.,
            "underlying_price": 60000., "timestamp": now - pd.Timedelta(30, unit="s"),
        },
        {
            "exchange": "okx", "underlying": "BTC", "expiry": "30AUG29",
            "strike": 60000., "option_type": "C", "bid": .2, "ask": .01,
            "mark": .105, "last": .105, "mark_iv": 51., "open_interest": 1000.,
            "volume_24h": 1000., "contract_multiplier": 1.,
            "underlying_price": 60000., "timestamp": now - pd.Timedelta(1, unit="h"),
        },
    ])

    result = aggregate_option_chain(
        enrich_usd_notional(frame, price_is_underlying=True),
        now=now,
    ).iloc[0]

    assert result.bid == 6000.
    assert result.ask == 7200.
    assert result.open_interest == 2.
    assert result.volume_24h == 3.
    assert result.bid_venue == "deribit"
    assert result.ask_venue == "deribit"
    assert result.oi_venues == "deribit"
    assert result.volume_venues == "deribit"
    assert result.stale_venues == "okx"
    assert result.active_row_count == 1
    assert result.stale_row_count == 1
    assert bool(result.stale_aggregation_excluded)


def test_mixed_fresh_and_stale_chain_snapshot_is_not_reported_live() -> None:
    now = pd.Timestamp.now(tz="UTC")
    frame = annotate_chain_freshness(pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "timestamp": now - pd.Timedelta(10, unit="s")},
        {"exchange": "okx", "underlying": "BTC", "timestamp": now - pd.Timedelta(30, unit="min")},
        {"exchange": "gate", "underlying": "BTC", "timestamp": now - pd.Timedelta(40, unit="min")},
    ]), now=now)

    scope, state, _updated_at = market._snapshot_delivery("RAW", frame)

    assert state is DataState.PARTIAL_HISTORY
    assert scope == "RAW · PARTIAL STALE COVERAGE"


def test_stale_only_contract_is_retained_but_marked_stale() -> None:
    now = pd.Timestamp("2026-08-26T12:00:00Z")
    frame = pd.DataFrame([
        {
            "exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29",
            "strike": 60000., "option_type": "C", "bid": .1, "ask": .12,
            "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 2.,
            "volume_24h": 3., "contract_multiplier": 1., "underlying_price": 60000.,
            "timestamp": now - pd.Timedelta(30, unit="s"),
        },
        {
            "exchange": "okx", "underlying": "ETH", "expiry": "30AUG29",
            "strike": 3000., "option_type": "C", "bid": .1, "ask": .12,
            "mark": .11, "last": .11, "mark_iv": 50., "open_interest": 4.,
            "volume_24h": 5., "contract_multiplier": 1., "underlying_price": 2500.,
            "timestamp": now - pd.Timedelta(1, unit="h"),
        },
    ])

    result = aggregate_option_chain(enrich_usd_notional(frame, price_is_underlying=True), now=now)

    assert set(result["underlying"]) == {"BTC", "ETH"}
    eth = result.loc[result["underlying"].eq("ETH")].iloc[0]
    assert eth.open_interest == 4.
    assert eth.current_row_count == 0
    assert eth.stale_row_count == 1
    assert bool(eth.aggregate_is_stale)
    assert not bool(eth.stale_aggregation_excluded)


def _slow_provenance_frame(all_rows: pd.DataFrame, active_rows: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    all_grouped = all_rows.groupby(keys, dropna=False)
    for key_values, group in active_rows.groupby(keys, dropna=False):
        if not isinstance(key_values, tuple):
            key_values = (key_values,)
        all_group = all_grouped.get_group(key_values) if key_values in all_grouped.groups else group
        stale_mask = all_group.get("is_stale", pd.Series(False, index=all_group.index)).fillna(False)
        stale_group = all_group.loc[stale_mask]
        current_group = all_group.loc[~stale_mask]
        timestamps = pd.to_datetime(group["timestamp"], errors="coerce", utc=True) if "timestamp" in group else pd.Series(pd.NaT, index=group.index)
        ages = pd.to_numeric(group.get("row_age_seconds"), errors="coerce") if "row_age_seconds" in group else pd.Series(dtype="float64")
        rows.append({
            **dict(zip(keys, key_values)),
            "bid_venue": _quote_venue(group, "bid_usd", best="max"),
            "ask_venue": _quote_venue(group, "ask_usd", best="min"),
            "mark_venues": _venue_list_for_numeric(group, "mark_usd"),
            "last_venues": _venue_list_for_numeric(group, "last_usd"),
            "mark_iv_venues": _venue_list_for_numeric(group, "mark_iv"),
            "spot_venues": _venue_list_for_numeric(group, "underlying_price"),
            "oi_venues": _venue_list_for_numeric(group, "open_interest"),
            "oi_underlying_venues": _venue_list_for_numeric(group, "open_interest_underlying"),
            "volume_venues": _venue_list_for_numeric(group, "volume_underlying"),
            "oi_notional_venues": _venue_list_for_numeric(group, "oi_notional_usd"),
            "volume_notional_venues": _venue_list_for_numeric(group, "volume_notional_usd"),
            "premium_venues": _venue_list_for_numeric(group, "premium_notional_usd"),
            "gex_venues": _venue_list_for_numeric(group, "gex"),
            "dex_venues": _venue_list_for_numeric(group, "dex"),
            "vex_venues": _venue_list_for_numeric(group, "vex"),
            "cex_venues": _venue_list_for_numeric(group, "cex"),
            "active_venues": _venue_list(group["exchange"]) if "exchange" in group else "",
            "all_venues": _venue_list(all_group["exchange"]) if "exchange" in all_group else "",
            "stale_venues": _venue_list(stale_group["exchange"]) if not stale_group.empty and "exchange" in stale_group else "",
            "active_row_count": int(len(group)),
            "current_row_count": int(len(current_group)),
            "stale_row_count": int(len(stale_group)),
            "row_count": int(len(all_group)),
            "freshest_timestamp": timestamps.max().isoformat() if timestamps.notna().any() else None,
            "oldest_timestamp": timestamps.min().isoformat() if timestamps.notna().any() else None,
            "max_row_age_seconds": float(ages.max()) if not ages.empty and ages.notna().any() else float("nan"),
            "stale_aggregation_excluded": bool(not stale_group.empty and len(group) < len(all_group)),
            "aggregate_is_stale": bool(current_group.empty),
        })
    return pd.DataFrame(rows)


def test_vectorized_provenance_matches_slow_reference_for_ties_nan_and_stale_mix(monkeypatch) -> None:
    from app.data import aggregator

    memberships = aggregator._venue_membership_frame
    numeric_masks = []

    def counted_memberships(frame, keys, mask, column):
        if column not in {"active_venues", "all_venues", "stale_venues"}:
            numeric_masks.append(mask.to_numpy(dtype=bool).tobytes())
        return memberships(frame, keys, mask, column)

    monkeypatch.setattr(aggregator, "_venue_membership_frame", counted_memberships)
    keys = ["underlying", "expiry", "strike", "option_type"]
    rows = [
        {
            "exchange": "deribit", "underlying": "BTC", "expiry": "30AUG29",
            "strike": 60000., "option_type": "C", "bid_usd": 10.,
            "ask_usd": 8., "mark_usd": 11., "last_usd": float("nan"),
            "mark_iv": 50., "underlying_price": 60000., "open_interest": 2.,
            "volume_24h": 3., "oi_notional_usd": 120000.,
            "volume_notional_usd": 180000., "premium_notional_usd": 33000.,
            "timestamp": pd.Timestamp("2026-08-26T10:00:00Z"),
            "instrument": "BTC-DERIBIT", "settlement_currency": "BTC",
            "row_age_seconds": 30., "is_stale": False,
        },
        {
            "exchange": "bybit", "underlying": "BTC", "expiry": "30AUG29",
            "strike": 60000., "option_type": "C", "bid_usd": 10.,
            "ask_usd": 8., "mark_usd": float("nan"), "last_usd": 9.,
            "mark_iv": float("nan"), "underlying_price": 60010.,
            "open_interest": float("nan"), "volume_24h": 0.,
            "oi_notional_usd": float("nan"), "volume_notional_usd": 0.,
            "premium_notional_usd": float("nan"),
            "timestamp": pd.Timestamp("2026-08-26T10:01:00Z"),
            "instrument": "BTC-BYBIT", "settlement_currency": "USDC",
            "row_age_seconds": 20., "is_stale": False,
        },
        {
            "exchange": float("nan"), "underlying": "BTC", "expiry": "30AUG29",
            "strike": 60000., "option_type": "C", "bid_usd": 99.,
            "ask_usd": 99., "mark_usd": 12., "last_usd": 12.,
            "mark_iv": 55., "underlying_price": 60020.,
            "open_interest": 7., "volume_24h": 8.,
            "oi_notional_usd": 420000., "volume_notional_usd": 480000.,
            "premium_notional_usd": 96.,
            "timestamp": pd.Timestamp("2026-08-26T10:02:00Z"),
            "instrument": "BTC-MISSING-EXCHANGE", "settlement_currency": "USDT",
            "row_age_seconds": 10., "is_stale": False,
        },
        {
            "exchange": "okx", "underlying": "BTC", "expiry": "30AUG29",
            "strike": 60000., "option_type": "C", "bid_usd": 12.,
            "ask_usd": 6., "mark_usd": 10., "last_usd": 10.,
            "mark_iv": 49., "underlying_price": 59990.,
            "open_interest": 100., "volume_24h": 100.,
            "oi_notional_usd": 5999000., "volume_notional_usd": 5999000.,
            "premium_notional_usd": 100000.,
            "timestamp": pd.Timestamp("2026-08-26T09:00:00Z"),
            "instrument": "BTC-OKX", "settlement_currency": "USDT",
            "row_age_seconds": 3600., "is_stale": True,
        },
        {
            "exchange": "gate", "underlying": "ETH", "expiry": "30AUG29",
            "strike": 3000., "option_type": "P", "bid_usd": 2.,
            "ask_usd": 3., "mark_usd": 2.5, "last_usd": 2.4,
            "mark_iv": 60., "underlying_price": 2500., "open_interest": 4.,
            "volume_24h": 5., "oi_notional_usd": 10000.,
            "volume_notional_usd": 12500., "premium_notional_usd": 12.5,
            "timestamp": pd.Timestamp("2026-08-26T08:00:00Z"),
            "instrument": "ETH-GATE", "settlement_currency": "USDT",
            "row_age_seconds": 7200., "is_stale": True,
        },
    ]
    all_rows = pd.DataFrame(rows)
    active_rows = all_rows.loc[[0, 1, 2, 4]].copy()

    expected = _slow_provenance_frame(all_rows, active_rows, keys).sort_values(keys).reset_index(drop=True)
    observed = _provenance_frame(all_rows, active_rows, keys).sort_values(keys).reset_index(drop=True)

    pd.testing.assert_frame_equal(observed, expected)
    assert len(numeric_masks) == len(set(numeric_masks)), "Identical contributor masks must not regroup the same rows"


def test_vectorized_provenance_performance_budget_is_bounded() -> None:
    keys = ["underlying", "expiry", "strike", "option_type"]
    venues = ["deribit", "okx", "bybit", "gate"]
    rows: list[dict[str, object]] = []
    now = pd.Timestamp("2026-08-26T12:00:00Z")
    for contract in range(900):
        for venue_index, venue in enumerate(venues):
            stale = venue_index == 3 and contract % 3 != 0
            rows.append({
                "exchange": venue,
                "underlying": "ETH",
                "expiry": f"2026-09-{contract % 28 + 1:02d}",
                "strike": float(2000 + contract),
                "option_type": "C" if contract % 2 == 0 else "P",
                "bid_usd": float(10 + venue_index),
                "ask_usd": float(12 + venue_index),
                "mark_usd": float(11 + venue_index),
                "last_usd": float(11 + venue_index),
                "mark_iv": float(50 + venue_index),
                "underlying_price": 2500.,
                "open_interest": float(contract + venue_index),
                "volume_24h": float(venue_index),
                "oi_notional_usd": float((contract + venue_index) * 2500),
                "volume_notional_usd": float(venue_index * 2500),
                "premium_notional_usd": float((11 + venue_index) * venue_index),
                "timestamp": now - pd.Timedelta(venue_index, unit="s"),
                "instrument": f"ETH-{venue}-{contract}",
                "settlement_currency": "USDT",
                "row_age_seconds": 30. if not stale else 3600.,
                "is_stale": stale,
            })
    all_rows = pd.DataFrame(rows)
    active_rows = all_rows.loc[~all_rows["is_stale"]].copy()

    started = time.perf_counter()
    result = _provenance_frame(all_rows, active_rows, keys)
    elapsed = time.perf_counter() - started

    assert len(result) == 900
    assert elapsed < 2.0


def test_venue_membership_joins_native_positions_without_per_contract_series(monkeypatch) -> None:
    from app.data import aggregator

    frame = pd.DataFrame([
        {"root": "BTC", "strike": float(strike), "exchange": venue}
        for strike in range(40)
        for venue in ("bybit", "DERIBIT", " okx ", None)
    ])
    series_group = type(frame.groupby("root")["exchange"])
    aggregate = series_group.aggregate
    joins = []

    def observe(group, function=None, *args, **kwargs):
        if getattr(function, "__name__", "") == "join":
            joins.append(function)
        return aggregate(group, function, *args, **kwargs)

    monkeypatch.setattr(series_group, "agg", observe)
    result = aggregator._venue_membership_frame(
        frame, ["root", "strike"], pd.Series(True, index=frame.index), "venues",
    )
    expected = pd.DataFrame({
        "root": ["BTC"] * 40, "strike": [float(value) for value in range(40)],
        "venues": ["bybit, deribit, okx"] * 40,
    })
    pd.testing.assert_frame_equal(result, expected)
    assert joins == [], "Canonical contracts must not allocate a Series for every venue-list join"


def test_venue_membership_preserves_nullable_keys_and_unused_categories() -> None:
    from app.data import aggregator

    nullable = pd.DataFrame({"root": pd.Series(["ETH", None], dtype="string"),
                             "exchange": ["bybit", "DERIBIT"]})
    result = aggregator._venue_membership_frame(
        nullable, ["root"], pd.Series(True, index=nullable.index), "venues",
    )
    expected = pd.DataFrame({"root": pd.Series(["ETH", None], dtype="string"),
                            "venues": ["bybit", "deribit"]})
    pd.testing.assert_frame_equal(result, expected)

    categorical = pd.DataFrame({"root": pd.Categorical(["ETH"], categories=["BTC", "ETH", "SOL"]),
                               "exchange": ["bybit"]})
    result = aggregator._venue_membership_frame(
        categorical, ["root"], pd.Series(True, index=categorical.index), "venues",
    )
    expected = pd.DataFrame({"root": pd.Categorical(["BTC", "ETH", "SOL"], categories=["BTC", "ETH", "SOL"]),
                            "venues": ["", "bybit", ""]})
    pd.testing.assert_frame_equal(result, expected)
