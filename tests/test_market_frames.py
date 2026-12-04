from __future__ import annotations

import pandas as pd
import pytest

from app.data.schemas import deduplicate_trade_events


def test_trade_revision_hashing_is_unnecessary_when_clocks_choose_the_winner(monkeypatch):
    frame = pd.DataFrame({"exchange": ["bullish"] * 4, "instrument": ["BTC-C"] * 4,
                          "trade_id": ["one", "two", "one", "two"], "price": [1., 2., 3., 4.],
                          "timestamp": ["2026-11-04T12:00Z"] * 4,
                          "received_timestamp": ["2026-11-04T12:01Z"] * 2 + ["2026-11-04T12:02Z"] * 2})
    before = frame.copy(deep=True)
    monkeypatch.setattr(pd.util, "hash_pandas_object", lambda *a, **k: pytest.fail("Clock-decided revisions were hashed again"))
    actual = deduplicate_trade_events(frame)
    assert actual.price.tolist() == [3., 4.]
    pd.testing.assert_frame_equal(frame, before)


@pytest.mark.parametrize("clocks", [(), ("timestamp",), ("received_timestamp",), ("timestamp", "received_timestamp")])
def test_clock_pruning_preserves_the_previous_revision_arbiter_exactly(clocks):
    import random
    from app.data.schemas import with_trade_event_ids, timestamp_ns_series
    rng = random.Random(7)
    rows = []
    for i in range(150):
        row = {"exchange": "bullish", "instrument": "BTC-C", "trade_id": str(i % 17),
               "price": rng.choice([None, 0., 1., 99.]), "payload": {"n": rng.randrange(4)},
               "large_id": 2**63 + rng.randrange(20)}
        row.update({c: rng.choice([None, "2026-11-04T12:00:00Z", "2026-11-04T12:00:01Z"]) for c in clocks})
        rows.append(row)
    frame = pd.DataFrame(rows)
    for candidate in (frame, frame.iloc[::-1].reset_index(drop=True)):
        reference = with_trade_event_ids(candidate).reset_index(drop=True)
        revision = reference[["event_id"]].copy()
        for c in clocks: revision[c] = timestamp_ns_series(reference[c])
        canonical = reference.reindex(columns=sorted(reference.columns)).apply(lambda c: c.map(repr))
        revision["_revision_hash"] = pd.util.hash_pandas_object(canonical, index=False, categorize=False)
        chosen = revision.sort_values([*clocks, "_revision_hash"], kind="stable").drop_duplicates("event_id", keep="last")
        expected = reference.loc[reference.index.isin(chosen.index)].reset_index(drop=True)
        actual = deduplicate_trade_events(candidate)
        pd.testing.assert_frame_equal(actual, expected, check_exact=True)

from app.services.market_frames import (
    attach_previous_chain_metrics,
    cached_underlying_frame,
    canonical_candles,
    repair_catalog_underlyings,
    repair_normalized_price_conventions,
    deduplicate_trades,
)


def test_catalog_repair_keeps_base_asset_and_filters_settlement_only_rows() -> None:
    frame = pd.DataFrame(
        [
            {"instrument": "AVAX_USDC-10AUG26-6D1-C", "underlying": "USDC"},
            {"instrument": "unparseable", "underlying": "USDC"},
        ]
    )

    repaired = repair_catalog_underlyings(frame)

    assert repaired["underlying"].tolist() == ["AVAX"]
    assert repaired["strike"].tolist() == [6.1]


def test_okx_cache_recomputes_factor_from_native_evidence_not_the_old_factor():
    original = pd.DataFrame([{
        "exchange": "okx", "instrument": "BTC-USD-261030-60000-C",
        "contract_multiplier": 1., "contract_value": 1., "contract_size_multiplier": .01,
        "contract_value_currency": "BTC", "open_interest": 200., "volume_24h": 300.,
        "open_interest_underlying": 200., "volume_underlying": 300.,
        "underlying_price": 60_000., "mark": .01,
    }])
    saved = original.copy(deep=True)
    first = repair_normalized_price_conventions(original)
    row = first.iloc[0]
    assert row.contract_multiplier == .01
    assert row.open_interest_underlying == 2.
    assert row.volume_underlying == 3.
    assert row.oi_notional_usd == 120_000.
    assert row.legacy_contract_multiplier == 1.
    pd.testing.assert_frame_equal(first, repair_normalized_price_conventions(first))
    pd.testing.assert_frame_equal(original, saved)


def test_okx_legacy_cache_without_native_multiplier_keeps_only_native_quantities():
    original = pd.DataFrame([{
        "exchange": "okx", "instrument": "BTC-USD-261030-60000-C",
        "contract_multiplier": 1., "open_interest": 200., "volume_24h": 300.,
        "open_interest_underlying": 200., "volume_underlying": 300.,
        "oi_notional_usd": 12_000_000., "volume_notional_usd": 18_000_000.,
        "underlying_price": 60_000., "mark": .01,
    }])
    saved = original.copy(deep=True)
    first = repair_normalized_price_conventions(original)
    row = first.iloc[0]
    assert row.open_interest == 200.
    assert row.volume_24h == 300.
    for column in ("contract_multiplier", "open_interest_underlying", "volume_underlying",
                   "oi_notional_usd", "volume_notional_usd", "premium_notional_usd"):
        assert pd.isna(row[column])
    assert row.legacy_contract_multiplier == 1.
    assert row.legacy_open_interest_underlying == 200.
    pd.testing.assert_frame_equal(first, repair_normalized_price_conventions(first))
    pd.testing.assert_frame_equal(original, saved)


def test_legacy_derive_compact_notional_is_not_multiplied_by_spot_twice() -> None:
    frame = pd.DataFrame([{
        "exchange": "derive",
        "instrument": "BTC-20260812-66000-C",
        "volume_24h": 2_434_933.838,
        "volume_underlying": 2_434_933.838,
        "volume_notional_usd": 155_594_707_182.038,
        "underlying_price": 63_919.0,
        "received_timestamp": "2026-08-10T23:00:00Z",
    }])

    repaired = repair_normalized_price_conventions(frame).iloc[0]

    assert repaired["volume_24h"] == pytest.approx(2_434_933.838 / 63_919.0)
    assert repaired["volume_underlying"] == pytest.approx(2_434_933.838 / 63_919.0)
    assert repaired["volume_notional_usd"] == pytest.approx(2_434_933.838)


def test_revision_two_derive_contract_volume_is_not_repaired_again() -> None:
    frame = pd.DataFrame([{
        "exchange": "derive",
        "instrument": "BTC-20260812-66000-C",
        "volume_24h": 38.09,
        "volume_underlying": 38.09,
        "volume_notional_usd": 2_434_933.84,
        "underlying_price": 63_919.0,
        "normalization_revision": 2,
    }])

    repaired = repair_normalized_price_conventions(frame).iloc[0]

    assert repaired["volume_24h"] == pytest.approx(38.09)
    assert repaired["volume_underlying"] == pytest.approx(38.09)
    assert repaired["volume_notional_usd"] == pytest.approx(2_434_933.84)


@pytest.mark.parametrize("instrument,price,multiplier", [
    ("BTC-30OCT26-60000-C", .01, .1),
    ("SOL_USDC-30OCT26-200-P", 2., 10.),
])
def test_cached_deribit_quantities_are_already_in_underlying_units(instrument, price, multiplier):
    old = pd.DataFrame([{
        "exchange": "deribit", "instrument": instrument, "normalization_revision": 2,
        "contract_multiplier": multiplier, "underlying_price": 100., "mark": price,
        "mark_usd": price if "_USDC-" in instrument else price * 100.,
        "open_interest": 2., "volume_24h": 3., "open_interest_underlying": 2. * multiplier,
        "volume_underlying": 3. * multiplier, "oi_notional_usd": 200. * multiplier,
        "volume_notional_usd": 300. * multiplier,
    }])
    original = old.copy(deep=True)
    repaired = repair_normalized_price_conventions(old)
    row = repaired.iloc[0]
    assert row.contract_multiplier == 1.
    assert row.quantity_unit == "UNDERLYING"
    assert row.open_interest_underlying == 2.
    assert row.volume_underlying == 3.
    assert row.oi_notional_usd == 200.
    assert row.volume_notional_usd == 300.
    assert row.premium_notional_usd == row.mark_usd * 3.
    assert row.legacy_contract_multiplier == multiplier
    assert row.legacy_oi_notional_usd == 200. * multiplier
    pd.testing.assert_frame_equal(old, original)
    pd.testing.assert_frame_equal(repair_normalized_price_conventions(repaired), repaired)


@pytest.mark.parametrize("instrument", ["BTC-PERPETUAL", "BTC-30OCT26-0-C", "BTC-FOO-60000-C"])
def test_deribit_cache_quantity_repair_requires_a_verifiable_option(instrument):
    frame = pd.DataFrame([{"exchange": "deribit", "instrument": instrument,
                           "contract_multiplier": .1, "underlying_price": 100.,
                           "open_interest": 2., "volume_24h": 3.,
                           "open_interest_underlying": .2, "volume_underlying": .3}])
    repaired = repair_normalized_price_conventions(frame).iloc[0]
    assert repaired.contract_multiplier == .1
    assert repaired.open_interest_underlying == .2
    assert repaired.volume_underlying == .3


@pytest.mark.parametrize("multiplier", [.01, float("nan")])
def test_cached_bybit_option_amount_is_base_quantity_not_contract_size(multiplier):
    old = pd.DataFrame([{"exchange": "bybit", "instrument": "BTC-30OCT26-60000-C",
                         "contract_multiplier": multiplier, "underlying_price": 60_000.,
                         "mark": 100., "mark_usd": 100., "open_interest": 2., "volume_24h": 3.}])
    original = old.copy(deep=True)
    repaired = repair_normalized_price_conventions(old)
    row = repaired.iloc[0]
    assert row.contract_multiplier == 1.
    assert row.quantity_unit == "UNDERLYING"
    assert row.open_interest_underlying == 2.
    assert row.volume_underlying == 3.
    assert row.oi_notional_usd == 120_000.
    assert row.volume_notional_usd == 180_000.
    assert row.premium_notional_usd == 300.
    pd.testing.assert_frame_equal(old, original)
    pd.testing.assert_frame_equal(repair_normalized_price_conventions(repaired), repaired)


@pytest.mark.parametrize("price,volume", [(-2., 3.), (2., -3.), (float("inf"), 3.), (2., float("inf"))])
def test_cached_premium_never_turns_invalid_inputs_into_positive_money(price, volume):
    frame = pd.DataFrame([{"exchange": "gate", "instrument": "BTC_USDT-20261030-60000-C",
                           "mark_usd": price, "volume_underlying": volume,
                           "volume_24h_basis": "public_rest_trades_24h"}])
    assert pd.isna(repair_normalized_price_conventions(frame).iloc[0].premium_notional_usd)


def test_legacy_iv_sentinels_are_missing_in_normalized_views() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-10AUG26-65000-C", "mark_iv": 999},
        {"exchange": "bybit", "instrument": "BTC-10AUG26-66000-C", "mark_iv": 62.5},
    ])

    repaired = repair_normalized_price_conventions(frame)

    assert pd.isna(repaired.loc[0, "mark_iv"])
    assert repaired.loc[1, "mark_iv"] == 62.5


def test_cached_views_backfill_premium_and_flag_crossed_quotes() -> None:
    frame = pd.DataFrame([{
        "exchange": "gate",
        "instrument": "BTC_USDT-20260828-65000-C",
        "bid": 12.0,
        "ask": 10.0,
        "mark_usd": 11.0,
        "volume_underlying": 3.0,
        "volume_24h_basis": "public_rest_trades_24h",
        "quality_flags": "",
    }])

    repaired = repair_normalized_price_conventions(frame).iloc[0]

    assert repaired["premium_notional_usd"] == 33.0
    assert bool(repaired["bbo_crossed"])
    assert repaired["quality_flags"] == "crossed_quote"


def test_legacy_gate_trade_size_is_not_presented_as_24h_volume() -> None:
    old = pd.DataFrame([{
        "exchange": "gate", "instrument": "BTC_USDT-20260925-115000-C",
        "volume_24h": 25_490.0, "volume_underlying": 254.9,
        "volume_notional_usd": 20_600_000.0, "mark_usd": 10.0,
    }])

    repaired = repair_normalized_price_conventions(old).iloc[0]

    assert pd.isna(repaired["volume_24h"])
    assert pd.isna(repaired["volume_underlying"])
    assert pd.isna(repaired["volume_notional_usd"])
    assert pd.isna(repaired["premium_notional_usd"])


def test_cached_delta_option_volume_is_repaired_once() -> None:
    old = pd.DataFrame([{
        "exchange": "delta", "instrument": "P-XAUT-4520-250926",
        "volume_24h": 0.947, "contract_multiplier": 0.001,
        "volume_underlying": 0.000947, "underlying_price": 4500.0,
        "mark_usd": 20.0,
    }])

    repaired = repair_normalized_price_conventions(old)
    row = repaired.iloc[0]
    assert row["volume_24h"] == pytest.approx(947.0)
    assert row["volume_underlying"] == 0.947
    assert row["volume_notional_usd"] == 0.947 * 4500
    assert row["premium_notional_usd"] == 0.947 * 20
    assert repair_normalized_price_conventions(repaired).iloc[0]["volume_24h"] == pytest.approx(947.0)


def test_cached_okx_usd_margined_premiums_are_repaired_without_mutating_native_prices() -> None:
    frame = pd.DataFrame([
        {
            "exchange": "okx",
            "instrument": "BTC-USD_UM-260925-78000-P",
            "bid": 2_995.0,
            "ask": 3_190.0,
            "mark": 3_100.0,
            "last": 3_050.0,
            "bid_usd": 232_711_799.5,
            "ask_usd": 247_863_319.0,
            "mark_usd": 240_870_000.0,
            "last_usd": 236_985_000.0,
            "price_currency": "UNDERLYING",
        },
        {
            "exchange": "okx",
            "instrument": "BTC-USD-260925-78000-P",
            "bid": 0.001,
            "bid_usd": 77.7,
            "price_currency": "UNDERLYING",
        },
    ])

    repaired = repair_normalized_price_conventions(frame)

    assert repaired.loc[0, "bid"] == 2_995.0
    assert repaired.loc[0, "bid_usd"] == 2_995.0
    assert repaired.loc[0, "ask_usd"] == 3_190.0
    assert repaired.loc[0, "mark_usd"] == 3_100.0
    assert repaired.loc[0, "last_usd"] == 3_050.0
    assert repaired.loc[0, "price_currency"] == "USD"
    assert repaired.loc[1, "bid_usd"] == 77.7
    assert repaired.loc[1, "price_currency"] == "UNDERLYING"


def test_canonical_candles_sorts_deduplicates_and_rejects_invalid_rows() -> None:
    rows = [
        {"timestamp": 2_000, "open": 2, "high": 3, "low": 1, "close": 2.5, "volume": 4},
        {"timestamp": 1_000, "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 3},
        {"timestamp": 2_000, "open": 2, "high": 4, "low": 1, "close": 3.0, "volume": 5},
        {"timestamp": 3_000, "open": 0, "high": 0, "low": 0, "close": 0, "volume": 0},
    ]

    result = canonical_candles(rows, "BTC", "1m", "test")

    assert result["close"].tolist() == [1.5, 3.0]
    assert result["symbol"].tolist() == ["BTC", "BTC"]
    assert str(result["timestamp"].dt.tz) == "UTC"


def test_previous_chain_metrics_are_attached_by_instrument() -> None:
    current = pd.DataFrame(
        [{
            "instrument": "BTC-C", "open_interest": 12, "volume_24h": 8,
            "contract_multiplier": 0.1, "open_interest_underlying": 1.2,
            "oi_notional_usd": 78_000,
        }]
    )
    previous = pd.DataFrame(
        [{
            "instrument": "BTC-C", "open_interest": 10, "volume_24h": 5,
            "oi_notional_usd": 65_000, "timestamp": "2026-08-09T12:00:00Z",
        }]
    )

    result = attach_previous_chain_metrics(current, previous).iloc[0]

    assert result["oi_change"] == 2
    assert result["previous_open_interest_underlying"] == 1
    assert result["oi_change_underlying"] == pytest.approx(0.2)
    assert result["previous_volume_underlying"] == pytest.approx(0.5)
    assert result["oi_notional_change_usd"] == 13_000


def test_previous_okx_usd_reference_without_native_unit_is_not_verified():
    current = pd.DataFrame([{"exchange": "okx", "instrument": "BTC-USD-261030-60000-C",
        "open_interest": 300., "volume_24h": 400., "contract_multiplier": .01,
        "open_interest_underlying": 3., "oi_notional_usd": 180_000.}])
    previous = pd.DataFrame([{"exchange": "okx", "instrument": "BTC-USD-261030-60000-C",
        "open_interest": 200., "volume_24h": 300., "contract_multiplier": 1.,
        "open_interest_underlying": 200., "oi_notional_usd": 12_000_000.,
        "underlying_price": 60_000., "timestamp": "2026-09-30T00:01Z"}])
    original = previous.copy(deep=True)
    row = attach_previous_chain_metrics(current, previous).iloc[0]
    assert pd.isna(row.previous_oi_notional_usd)
    assert pd.isna(row.oi_notional_change_usd)
    assert row.previous_open_interest == 200.
    pd.testing.assert_frame_equal(previous, original)


def test_cached_underlying_frame_filters_without_mutating_repository_data() -> None:
    original = pd.DataFrame([{"underlying": "BTC", "value": 1}, {"underlying": "ETH", "value": 2}])

    class Repository:
        def latest_frame(self, layer: str, exchange: str, dataset: str) -> pd.DataFrame:
            assert (layer, exchange, dataset) == ("normalized", "deribit", "option_chain")
            return original

    result = cached_underlying_frame(Repository(), "deribit", "option_chain", "btc")
    result.loc[:, "value"] = 99

    assert result["underlying"].tolist() == ["BTC"]
    assert original["value"].tolist() == [1, 2]


def test_trade_ids_are_scoped_to_the_option_instrument() -> None:
    frame = pd.DataFrame([
        {"exchange": "okx", "trade_id": "42", "instrument": "BTC-1-C", "timestamp": "2026-08-12T10:00:00Z"},
        {"exchange": "okx", "trade_id": "42", "instrument": "BTC-2-C", "timestamp": "2026-08-12T10:00:01Z"},
        {"exchange": "okx", "trade_id": "42", "instrument": "BTC-2-C", "timestamp": "2026-08-12T10:00:01Z"},
    ])

    result = deduplicate_trades(frame)

    assert result["instrument"].tolist() == ["BTC-1-C", "BTC-2-C"]
    assert "event_id" in result.columns


def test_rest_and_websocket_trade_with_same_event_id_is_counted_once() -> None:
    frame = pd.DataFrame([
        {
            "exchange": "deribit", "event_id": "deribit|BTC-1-C|trade_id:42",
            "trade_id": "42", "instrument": "BTC-1-C",
            "timestamp": "2026-08-12T10:00:00Z", "price": 1.0, "size": 1.0,
            "side": "BUY", "transport": "REST",
        },
        {
            "exchange": "deribit", "event_id": "deribit|BTC-1-C|trade_id:42",
            "trade_id": "42", "instrument": "BTC-1-C",
            "timestamp": "2026-08-12T10:00:00Z", "price": 1.0, "size": 1.0,
            "side": "BUY", "transport": "WS",
        },
    ])

    result = deduplicate_trades(frame)

    assert len(result) == 1
    # The transport is not a revision clock: reversing REST/WS arrival order
    # must preserve the selected fact, rather than always keeping the last row.
    reverse = deduplicate_trades(frame.iloc[::-1])
    assert result.to_dict("records") == reverse.to_dict("records")
    assert result.iloc[0]["event_id"] == "deribit|BTC-1-C|trade_id:42"
    assert result.iloc[0]["price"] == result.iloc[0]["size"] == 1.0


def test_unscoped_event_ids_are_scoped_to_venue_and_instrument() -> None:
    frame = pd.DataFrame([
        {"exchange": "okx", "event_id": "42", "instrument": "BTC-1-C"},
        {"exchange": "okx", "event_id": "42", "instrument": "BTC-2-C"},
        {"exchange": "deribit", "event_id": "42", "instrument": "BTC-1-C"},
    ])

    result = deduplicate_trades(frame)

    assert len(result) == 3
    assert result["event_id"].tolist() == [
        "okx|BTC-1-C|event_id:42",
        "okx|BTC-2-C|event_id:42",
        "deribit|BTC-1-C|event_id:42",
    ]


def test_event_id_with_unrelated_pipe_is_still_scoped() -> None:
    frame = pd.DataFrame([
        {"exchange": "okx", "event_id": "channel|42", "instrument": "BTC-1-C"},
        {"exchange": "deribit", "event_id": "channel|42", "instrument": "BTC-1-C"},
    ])

    result = deduplicate_trades(frame)

    assert result["event_id"].tolist() == [
        "okx|BTC-1-C|event_id:channel|42",
        "deribit|BTC-1-C|event_id:channel|42",
    ]


def test_identical_trade_prints_are_preserved_when_source_sequence_differs() -> None:
    frame = pd.DataFrame([
        {
            "exchange": "deribit", "trade_sequence": 10, "instrument": "BTC-1-C",
            "timestamp": "2026-08-12T10:00:00Z", "price": 1.0, "size": 1.0,
            "side": "BUY",
        },
        {
            "exchange": "deribit", "trade_sequence": 11, "instrument": "BTC-1-C",
            "timestamp": "2026-08-12T10:00:00Z", "price": 1.0, "size": 1.0,
            "side": "BUY",
        },
    ])

    result = deduplicate_trades(frame)

    assert len(result) == 2
    assert result["trade_sequence"].tolist() == [10, 11]


def test_fallback_identity_collisions_are_measured() -> None:
    frame = pd.DataFrame([
        {"exchange": "venue", "instrument": "BTC-1-C", "timestamp": "2026-08-26T08:00:00Z", "price": 1.0, "size": 2.0, "side": "ASK"},
        {"exchange": "venue", "instrument": "BTC-1-C", "timestamp": "2026-08-26T08:00:00Z", "price": 1.0, "size": 2.0, "side": "ASK"},
    ])

    result = deduplicate_trade_events(frame)

    assert len(result) == 1
    assert result.attrs["heuristic_identity_rows"] == 2
    assert result.attrs["heuristic_identity_collisions"] == 1


@pytest.mark.parametrize("duplicate", [False, True])
def test_trade_dedup_resets_owned_indices_without_wide_copies(monkeypatch, duplicate):
    frame = pd.DataFrame({
        "exchange": ["bybit"] * 3,
        "instrument": ["BTC-A-C"] * 3,
        "trade_id": ["1", "1" if duplicate else "2", "3"],
        "timestamp": ["2026-10-02T09:00:00Z", "2026-10-02T10:00:00Z", None],
        "payload": [1., 2., 3.],
    }, index=pd.Index([9, 9, 3], name="legacy_row"))
    frame.attrs["scope"] = {"venue": "bybit"}
    before = frame.copy(deep=True)
    reset = pd.DataFrame.reset_index
    resets = []

    def metadata_only(value, *args, **kwargs):
        if "payload" in value and kwargs.get("drop"):
            assert kwargs.get("inplace") is True, "Owned trade index reset must not recopy wide blocks"
            resets.append(len(value))
        return reset(value, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "reset_index", metadata_only)
    result = deduplicate_trade_events(frame)
    assert len(resets) == 2
    assert result["payload"].tolist() == ([2., 3.] if duplicate else [1., 2., 3.])
    assert result.index.equals(pd.RangeIndex(len(result))) and result.index.name is None
    assert result.attrs["heuristic_identity_rows"] == 0
    result.loc[:, "payload"] = 0.
    result.attrs["scope"]["venue"] = "changed"
    pd.testing.assert_frame_equal(frame, before, check_exact=True)
    assert frame.attrs == before.attrs
