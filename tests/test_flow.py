import pandas as pd
import pytest

from app.services.greeks import black_scholes
from app.services.flow import (
    aggregate_delta_flow,
    attach_observed_side_volumes,
    classify_side,
    delta_flow,
    flow_alert_diagnostics,
    interval_flow,
    overview_flow_buckets,
    real_option_print_mask,
    repeated_hits,
)


def test_interval_flow_uses_aggressor_side_for_signed_usd_premium() -> None:
    trades = pd.DataFrame([
        {"underlying": "BTC", "option_type": "C", "timestamp": "2026-08-06T10:00:00Z", "size": 2, "premium_usd": 100, "side": "BUY"},
        {"underlying": "BTC", "option_type": "C", "timestamp": "2026-08-06T10:01:00Z", "size": 1, "premium_usd": 50, "side": "SELL"},
    ])
    row = interval_flow(trades).iloc[0]
    assert row.premium_usd == 150
    assert row.net_premium_usd == 50
    assert row.ask_pct == .5


def test_interval_flow_treats_signed_native_size_as_positive_volume() -> None:
    trades = pd.DataFrame([
        {"underlying": "BTC", "option_type": "C", "timestamp": "2026-08-06T10:00:00Z", "size": -2, "premium_usd": -100, "side": "SELL"},
    ])
    row = interval_flow(trades).iloc[0]
    assert row.volume == 2
    assert row.bid_volume == 2
    assert row.premium_usd == 100
    assert row.net_premium_usd == -100


def test_repeated_hits_emits_one_alert_per_time_window() -> None:
    trades = pd.DataFrame([
        {
            "exchange": "deribit", "underlying": "BTC",
            "instrument": "BTC-30AUG24-60000-C", "option_type": "C",
            "side": "BUY", "timestamp": f"2026-08-06T10:00:00.{millisecond:03d}Z",
            "price": 1, "size": 1, "premium_usd": 100,
        }
        for millisecond in (0, 10, 20, 30, 40)
    ])
    alerts = repeated_hits(trades, minimum_count=5, minimum_premium=500)
    assert len(alerts) == 1
    assert alerts.iloc[0].premium_usd == 500


def test_repeated_hits_matches_second_resolution_public_rest_prints() -> None:
    trades = pd.DataFrame([
        {
            "exchange": "bybit", "underlying": "AVAX",
            "instrument": "AVAX-28AUG26-40-C", "option_type": "C", "side": "BUY",
            "timestamp": f"2026-08-06T10:00:{second:02d}Z",
            "price": 2.0 + index * .05, "size": 1, "premium_usd": 400,
        }
        for index, second in enumerate((0, 30, 60))
    ])

    alerts = repeated_hits(trades)

    assert len(alerts) == 1
    assert alerts.iloc[0].rule == "RepeatedHitsAscendingFill"
    assert alerts.iloc[0]["count"] == 3
    assert alerts.iloc[0].premium_usd == 1200


def test_repeated_hits_does_not_mix_aggressor_sides() -> None:
    trades = pd.DataFrame([
        {
            "exchange": "deribit", "underlying": "ETH",
            "instrument": "ETH-28AUG26-2000-P", "option_type": "P",
            "side": side, "timestamp": f"2026-08-06T10:00:{index * 10:02d}Z",
            "price": 1, "size": 1, "premium_usd": 500,
        }
        for index, side in enumerate(("BUY", "SELL", "BUY"))
    ])

    assert repeated_hits(trades).empty


def test_flow_alert_diagnostics_separates_factual_and_convertible_prints() -> None:
    trades = pd.DataFrame([
        {
            "exchange": "deribit", "underlying": "BTC", "instrument": "BTC-C",
            "option_type": "C", "timestamp": "2026-08-06T10:00:00Z",
            "price": 1, "size": 1, "premium_usd": 100,
        },
        {
            "exchange": "okx", "underlying": "ETH", "instrument": "ETH-P",
            "option_type": "P", "timestamp": "2026-08-06T10:01:00Z",
            "price": 2, "size": 1,
        },
        {
            "exchange": "bybit", "underlying": "SOL", "instrument": "SOL-C",
            "option_type": "C", "timestamp": "not-a-time",
            "price": 2, "size": 1, "premium_usd": 200,
        },
    ])

    diagnostics = flow_alert_diagnostics(trades)

    assert real_option_print_mask(trades).tolist() == [True, True, False]
    assert diagnostics["incoming_prints"] == 3
    assert diagnostics["real_option_prints"] == 2
    assert diagnostics["rejected_prints"] == 1
    assert diagnostics["usd_convertible_prints"] == 1
    assert diagnostics["venues"] == ["deribit", "okx"]


@pytest.mark.parametrize("field,value", [
    ("price", -1.), ("price", float("inf")), ("price", -float("inf")),
    ("size", float("inf")), ("size", -float("inf")),
])
def test_invalid_fill_never_counts_as_factual_or_triggers_an_alert(field, value):
    trades = pd.DataFrame([
        {"exchange": "bybit", "instrument": "BTC-C", "option_type": "C",
         "timestamp": f"2026-08-06T10:00:0{index}Z", "side": "BUY",
         "price": 1., "size": -1., "premium_usd": 500.}
        for index in range(3)
    ])
    trades.loc[1:, field] = value
    assert real_option_print_mask(trades).tolist() == [True, False, False]
    diagnostics = flow_alert_diagnostics(trades)
    assert diagnostics["real_option_prints"] == 1
    assert diagnostics["usd_convertible_prints"] == 1
    assert repeated_hits(trades).empty


@pytest.mark.parametrize("field", ["price", "bid", "ask"])
def test_quote_side_inference_never_uses_nonfinite_prices(field):
    trades = pd.DataFrame([{"side": "", "price": 101., "bid": 99., "ask": 101.}])
    trades.loc[0, field] = float("inf")
    assert classify_side(trades).iloc[0].side == ""


@pytest.mark.parametrize("value", [float("inf"), -float("inf")])
def test_nonfinite_flow_amounts_remain_missing_across_consumers(value):
    trades = pd.DataFrame([{
        "exchange": "bybit", "instrument": "BTC-C", "option_type": "C",
        "timestamp": "2026-08-06T10:00:00Z", "side": "BUY", "price": 1.,
        "price_usd": value, "size": value, "contract_multiplier": 1.,
        "premium_usd": value,
    }])
    observed = attach_observed_side_volumes(trades).iloc[0]
    assert pd.isna(observed.ask_volume)
    assert pd.isna(observed.ask_premium_usd)
    interval = interval_flow(trades).iloc[0]
    assert pd.isna(interval.volume)
    assert pd.isna(interval.premium_usd)
    assert pd.isna(interval.net_premium_usd)
    assert pd.isna(interval.avg_fill)
    overview = overview_flow_buckets(trades).iloc[0]
    assert pd.isna(overview.premium)
    finite_fill = trades.assign(size=1.)
    assert flow_alert_diagnostics(finite_fill)["usd_convertible_prints"] == 0
    assert pd.isna(interval_flow(finite_fill).iloc[0].avg_fill)


def test_observed_taker_side_is_not_overwritten_by_lagged_quote() -> None:
    trades = pd.DataFrame([{"side": "BUY", "price": 99., "bid": 99., "ask": 101.}])
    assert classify_side(trades).iloc[0].side == "ASK"


def test_observed_side_volume_is_grouped_per_venue_contract() -> None:
    trades = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-C", "side": "BUY", "size": 2, "premium_usd": 20},
        {"exchange": "deribit", "instrument": "BTC-C", "side": "SELL", "size": -3, "premium_usd": 30},
        {"exchange": "deribit", "instrument": "BTC-C", "side": "MID", "size": 1, "premium_usd": 10},
    ])

    result = attach_observed_side_volumes(trades)

    assert result["ask_volume"].tolist() == [2, 2, 2]
    assert result["bid_volume"].tolist() == [3, 3, 3]
    assert result["neutral_volume"].tolist() == [1, 1, 1]
    assert result["ask_premium_usd"].tolist() == [20, 20, 20]
    assert result["bid_premium_usd"].tolist() == [30, 30, 30]
    assert result["neutral_premium_usd"].tolist() == [10, 10, 10]
    assert result["quote_volume_basis"].eq("OBSERVED_PRINTS").all()
    assert result["side_premium_basis"].eq("OBSERVED_PRINTS").all()


def test_observed_side_volume_keeps_missing_side_unavailable() -> None:
    trades = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-C", "side": "BUY", "size": None, "premium_usd": None},
        {"exchange": "deribit", "instrument": "BTC-C", "side": "SELL", "size": 3, "premium_usd": 30},
    ])

    result = attach_observed_side_volumes(trades)

    assert pd.isna(result.iloc[0].ask_volume)
    assert pd.isna(result.iloc[0].ask_premium_usd)
    assert result.iloc[0].bid_volume == 3
    assert result.iloc[0].bid_premium_usd == 30


def test_observed_side_volume_any_missing_print_makes_side_unavailable() -> None:
    trades = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-C", "side": "BUY", "size": 2, "premium_usd": 20},
        {"exchange": "deribit", "instrument": "BTC-C", "side": "BUY", "size": None, "premium_usd": None},
        {"exchange": "deribit", "instrument": "BTC-C", "side": "SELL", "size": 3, "premium_usd": 30},
    ])

    result = attach_observed_side_volumes(trades)

    assert pd.isna(result.iloc[0].ask_volume)
    assert pd.isna(result.iloc[0].ask_premium_usd)
    assert result.iloc[0].bid_volume == 3
    assert result.iloc[0].bid_premium_usd == 30


def test_observed_side_volume_zero_only_for_unobserved_side() -> None:
    trades = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-C", "side": "BUY", "size": 2, "premium_usd": 20},
    ])

    result = attach_observed_side_volumes(trades)

    assert result.iloc[0].ask_volume == 2
    assert result.iloc[0].ask_premium_usd == 20
    assert result.iloc[0].bid_volume == 0
    assert result.iloc[0].bid_premium_usd == 0


def test_observed_side_volume_neutral_only_leaves_bid_ask_unavailable() -> None:
    trades = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-C", "side": "MID", "size": 2, "premium_usd": 20},
    ])

    result = attach_observed_side_volumes(trades)

    assert pd.isna(result.iloc[0].bid_volume)
    assert pd.isna(result.iloc[0].ask_volume)
    assert result.iloc[0].neutral_volume == 2
    assert pd.isna(result.iloc[0].bid_premium_usd)
    assert pd.isna(result.iloc[0].ask_premium_usd)
    assert result.iloc[0].neutral_premium_usd == 20


def test_interval_flow_keeps_unavailable_usd_premium_missing() -> None:
    trades = pd.DataFrame([{"underlying": "BTC", "option_type": "C", "timestamp": "2026-08-06T10:00:00Z", "size": 1., "side": "BUY"}])
    row = interval_flow(trades).iloc[0]
    assert pd.isna(row.premium_usd)
    assert pd.isna(row.net_premium_usd)


def test_interval_flow_rejects_partial_cache_watermark_without_raising() -> None:
    partial = pd.DataFrame([
        {"exchange": "okx", "timestamp": "2026-08-14T18:00:00Z"},
        {"exchange": "derive", "timestamp": "2026-08-14T18:01:00Z"},
    ])

    assert interval_flow(partial).empty


def test_interval_flow_preserves_neutral_volume_in_denominator() -> None:
    trades = pd.DataFrame([
        {"underlying": "BTC", "timestamp": "2026-08-06T10:00:00Z", "size": 2., "premium_usd": 10., "side": "BUY"},
        {"underlying": "BTC", "timestamp": "2026-08-06T10:01:00Z", "size": 3., "premium_usd": 10., "side": "MID"},
    ])
    row = interval_flow(trades).iloc[0]
    assert row.ask_volume == 2
    assert row.neutral_volume == 3
    assert row.ask_volume_pct == .4
    assert row.neutral_volume_pct == .6


def test_interval_flow_missing_size_does_not_become_zero_volume() -> None:
    trades = pd.DataFrame([
        {"underlying": "BTC", "timestamp": "2026-08-06T10:00:00Z", "size": None, "premium_usd": 10., "side": "BUY"},
    ])

    row = interval_flow(trades).iloc[0]

    assert pd.isna(row.volume)
    assert pd.isna(row.ask_volume)
    assert pd.isna(row.bid_volume)
    assert pd.isna(row.neutral_volume)
    assert pd.isna(row.ask_volume_pct)


def test_interval_flow_mixed_missing_size_keeps_observed_volume_sum() -> None:
    trades = pd.DataFrame([
        {"underlying": "BTC", "timestamp": "2026-08-06T10:00:00Z", "size": 2., "premium_usd": 20., "side": "BUY"},
        {"underlying": "BTC", "timestamp": "2026-08-06T10:01:00Z", "size": None, "premium_usd": 10., "side": "SELL"},
        {"underlying": "BTC", "timestamp": "2026-08-06T10:02:00Z", "size": 3., "premium_usd": 30., "side": "MID"},
    ])

    row = interval_flow(trades).iloc[0]

    assert row.volume == 5
    assert row.ask_volume == 2
    assert row.bid_volume == 0
    assert row.neutral_volume == 3
    assert row.ask_volume_pct == .4
    assert row.neutral_volume_pct == .6


def test_interval_flow_avg_fill_requires_usd_fill() -> None:
    trades = pd.DataFrame([
        {"underlying": "BTC", "timestamp": "2026-08-06T10:00:00Z", "size": 1., "price": 0.12, "premium_usd": 100., "side": "BUY"},
    ])

    row = interval_flow(trades).iloc[0]

    assert pd.isna(row.avg_fill)


def test_interval_flow_preserves_contract_context_and_weighted_fill() -> None:
    trades = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "instrument": "BTC-C", "option_type": "C", "timestamp": "2026-08-06T10:00:00Z", "size": 1., "price_usd": 100., "premium_usd": 100., "side": "BUY", "dte": 12., "strike": 70000., "underlying_price": 64000., "open_interest": 10., "volume_24h": 40.},
        {"exchange": "deribit", "underlying": "BTC", "instrument": "BTC-C", "option_type": "C", "timestamp": "2026-08-06T10:01:00Z", "size": 3., "price_usd": 120., "premium_usd": 360., "side": "SELL", "dte": 12., "strike": 70000., "underlying_price": 64010., "open_interest": 12., "volume_24h": 44.},
    ])
    row = interval_flow(trades).iloc[0]
    assert row.avg_fill == 115.
    assert row.dte == 12.
    assert row.strike == 70000.
    assert row.underlying_price == 64005.
    assert row.open_interest == 11.
    assert row.volume_24h == 42.


def test_overview_flow_buckets_preserve_real_calls_puts_and_premium() -> None:
    trades = pd.DataFrame([
        {"timestamp": "2026-08-06T10:01:00Z", "option_type": "C", "size": 2, "contract_multiplier": 1, "premium_usd": 100, "side": "BUY", "underlying_price": 64_000},
        # Signed native size is a direction convention, not negative volume.
        {"timestamp": "2026-08-06T10:04:00Z", "option_type": "P", "size": -3, "contract_multiplier": 1, "premium_usd": -150, "side": "SELL", "underlying_price": 64_010},
    ])
    row = overview_flow_buckets(trades, interval_minutes=5).iloc[0]
    assert row.calls == 2
    assert row.puts == 3
    assert row.call_premium == 100
    assert row.put_premium == 150
    assert row.bullish == 5
    assert row.bearish == 0
    assert row.premium == 250
    assert row.net_premium == 250
    assert row.trades == 2


def test_overview_unknown_option_type_is_neutral_not_put() -> None:
    trades = pd.DataFrame([{
        "timestamp": "2026-08-06T10:01:00Z", "option_type": "", "size": 2,
        "contract_multiplier": 1, "premium_usd": 100, "side": "SELL", "underlying_price": 64_000,
    }])
    row = overview_flow_buckets(trades).iloc[0]
    assert row.calls == 0
    assert row.puts == 0
    assert row.bullish == 0
    assert row.bearish == 0
    assert row.neutral == 2


@pytest.mark.parametrize("multiplier", [None, 0., -1., float("inf")])
def test_overview_never_assumes_a_quantity_unit_or_converts_invalid_multiplier(multiplier):
    trades = pd.DataFrame([{"timestamp": "2026-08-06T10:00:00Z", "option_type": "C",
                           "size": 2., "contract_multiplier": multiplier, "side": "BUY",
                           "underlying_price": 60_000., "premium_usd": 100.}])
    row = overview_flow_buckets(trades).iloc[0]
    assert pd.isna(row.calls)
    assert pd.isna(row.bullish)
    assert row.trades == 1
    assert row.premium == 100.
    missing_column = overview_flow_buckets(trades.drop(columns="contract_multiplier")).iloc[0]
    assert pd.isna(missing_column.calls)


def test_overview_partial_base_volume_is_unavailable_not_a_complete_total():
    trades = pd.DataFrame([
        {"timestamp": "2026-08-06T10:00:00Z", "option_type": "C", "size": 2.,
         "contract_multiplier": 1., "side": "BUY", "underlying_price": 60_000.},
        {"timestamp": "2026-08-06T10:00:01Z", "option_type": "C", "size": 3.,
         "contract_multiplier": None, "side": "BUY", "underlying_price": 60_000.},
    ])
    row = overview_flow_buckets(trades).iloc[0]
    assert pd.isna(row.calls)
    assert pd.isna(row.bullish)
    assert row.trades == 2


def test_delta_flow_uses_side_for_direction_and_size_magnitude_for_notional() -> None:
    trades = pd.DataFrame([
        {
            "exchange": "gate", "instrument": "BTC-C", "timestamp": "2026-08-06T10:00:00Z",
            "expiry": "2026-09-06", "strike": 64_000.0, "option_type": "C",
            "size": -2, "premium_usd": -100, "side": "SELL", "mark_iv": 50.0,
            "underlying_price": 64_000.0, "contract_multiplier": 1.0,
        },
    ])
    expected_delta = black_scholes(pd.DataFrame([{
        "underlying_price": 64_000.0, "strike": 64_000.0,
        "dte": (
            pd.Timestamp("2026-09-06T08:00:00Z")
            - pd.Timestamp("2026-08-06T10:00:00Z")
        ).total_seconds() / 86_400,
        "mark_iv": 50.0, "option_type": "C",
    }])).iloc[0]["delta"]

    row = delta_flow(trades).iloc[0]

    assert row.signed_delta_usd == -(expected_delta * 2 * 64_000.0)
    assert row.premium_usd == 100


def test_delta_flow_ignores_current_chain_and_excludes_missing_causal_inputs() -> None:
    trades = pd.DataFrame([
        {
            "exchange": "gate", "instrument": "BTC-C", "timestamp": "2026-08-06T10:00:00Z",
            "expiry": "2026-09-06", "strike": 64_000.0, "option_type": "C",
            "size": 1, "premium_usd": 100, "side": "ASK", "mark_iv": 50.0,
            "underlying_price": 64_000.0, "contract_multiplier": 1.0,
        },
        {
            "exchange": "gate", "instrument": "BTC-MISSING-IV", "timestamp": "2026-08-06T10:01:00Z",
            "expiry": "2026-09-06", "strike": 64_000.0, "option_type": "C",
            "size": 1, "premium_usd": 100, "side": "ASK",
            "underlying_price": 64_000.0, "contract_multiplier": 1.0,
        },
    ])
    stale_current_chain = pd.DataFrame([
        {"exchange": "gate", "instrument": "BTC-C", "delta": -0.99, "underlying_price": 1.0, "contract_multiplier": 100.0},
        {"exchange": "gate", "instrument": "BTC-MISSING-IV", "delta": 0.99, "underlying_price": 99_999.0, "contract_multiplier": 100.0},
    ])

    without_chain = delta_flow(trades)
    with_chain = delta_flow(trades, stale_current_chain)

    pd.testing.assert_frame_equal(without_chain, with_chain)
    coverage = without_chain.attrs["delta_flow_coverage"]
    assert coverage["received_trades"] == 2
    assert coverage["eligible_trades"] == 1
    assert coverage["excluded_trades"] == 1
    assert coverage["missing_reasons"] == {"missing_mark_iv": 1}


def test_delta_flow_raw_preserves_venues_and_aggregated_reconciles() -> None:
    trades = pd.DataFrame([
        {
            "exchange": venue, "instrument": f"BTC-{venue}-C", "timestamp": "2026-08-06T10:00:00Z",
            "expiry": "2026-09-06", "strike": 64_000.0, "option_type": "C",
            "size": 1, "premium_usd": premium, "side": "ASK", "mark_iv": 50.0,
            "underlying_price": 64_000.0, "contract_multiplier": 1.0,
        }
        for venue, premium in (("okx", 100.0), ("bybit", 200.0))
    ])

    raw = delta_flow(trades, interval_minutes=5, group_by_venue=True)
    aggregated = aggregate_delta_flow(raw)

    assert raw.venue.tolist() == ["bybit", "okx"]
    assert len(aggregated) == 1
    assert aggregated.iloc[0].signed_delta_usd == raw.signed_delta_usd.sum()
    assert aggregated.iloc[0].premium_usd == 300.0
    assert aggregated.iloc[0].venues == ["bybit", "okx"]
    assert raw.attrs["delta_flow_coverage"]["contributor_venues"] == ["bybit", "okx"]


@pytest.mark.parametrize("field", [
    "strike", "mark_iv", "underlying_price", "contract_multiplier", "size",
])
@pytest.mark.parametrize("value", [float("inf"), -float("inf")])
def test_delta_flow_rejects_nonfinite_causal_inputs_with_coverage(field, value):
    trade = {"exchange": "bybit", "instrument": "BTC-C", "option_type": "C",
             "timestamp": "2026-08-06T10:00:00Z", "expiry": "2026-09-06",
             "strike": 64_000., "mark_iv": 50., "underlying_price": 64_000.,
             "contract_multiplier": 1., "size": 1., "side": "BUY"}
    trade[field] = value
    result = delta_flow(pd.DataFrame([trade]))
    assert result.empty
    coverage = result.attrs["delta_flow_coverage"]
    assert coverage["eligible_trades"] == 0
    assert coverage["missing_reasons"] == {f"missing_{field}": 1}
    assert coverage["contributor_venues"] == []


def test_delta_flow_rejects_notional_overflow_before_claiming_coverage():
    result = delta_flow(pd.DataFrame([{
        "exchange": "bybit", "instrument": "BTC-C", "option_type": "C",
        "timestamp": "2026-08-06T10:00:00Z", "expiry": "2026-09-06",
        "strike": 64_000., "mark_iv": 50., "underlying_price": 64_000.,
        "contract_multiplier": 1., "size": 1e308, "side": "BUY",
    }]))
    assert result.empty
    coverage = result.attrs["delta_flow_coverage"]
    assert coverage["eligible_trades"] == 0
    assert coverage["excluded_trades"] == 1
    assert coverage["contributor_venues"] == []
@pytest.mark.parametrize("side,expected", [("","MID"),("BUY","ASK"),("SELL","BID")])
def test_locked_quotes_do_not_invent_a_signed_flow(side,expected):
    frame = pd.DataFrame([{"side":side,"price":10.,"bid":10.,"ask":10.,"size":2.,
                           "premium_usd":20.,"timestamp":"2026-10-28T12:00Z"}])
    assert classify_side(frame).iloc[0].side == expected
    result = interval_flow(frame).iloc[0]
    assert result.net_premium_usd == ({"MID":0.,"ASK":20.,"BID":-20.}[expected])
    assert result.premium_usd == 20.


def test_repeated_hits_skips_groups_that_cannot_reach_minimum_count(monkeypatch):
    from app.services import flow
    clock = pd.Timestamp("2026-11-09T04:00Z")
    rows = [{"exchange": "bybit", "instrument": f"BTC-SINGLE-{index}-C", "underlying": "BTC",
             "option_type": "C", "timestamp": clock, "size": 1., "price": 10.,
             "premium_usd": 100., "side": "BUY"} for index in range(20)]
    rows += [{**rows[0], "instrument": "BTC-CLUSTER-C", "timestamp": clock + pd.Timedelta(index, unit="s")} for index in range(3)]
    trades = pd.DataFrame(rows)
    before = trades.copy(deep=True)
    convert = flow.timestamp_ns_series
    calls = []
    def measured(values, **kwargs):
        calls.append(len(values))
        return convert(values, **kwargs)
    monkeypatch.setattr(flow, "timestamp_ns_series", measured)
    result = flow.repeated_hits(trades, minimum_count=3, minimum_premium=10.)
    assert result[["instrument", "count", "premium_usd"]].to_dict("records") == [
        {"instrument": "BTC-CLUSTER-C", "count": 3, "premium_usd": 300.}]
    assert result.iloc[0].timestamp == clock + pd.Timedelta(2, unit="s")
    pd.testing.assert_frame_equal(trades, before)
    assert calls == [3], "An undersized identity group cannot emit an alert and needs no rolling-window arrays"


def test_observed_side_premiums_convert_numeric_columns_once(monkeypatch):
    from app.services import flow
    trades = pd.DataFrame([
        {"exchange": "bybit", "instrument": "A", "side": "BUY", "size": "2", "premium_usd": "20"},
        {"exchange": "bybit", "instrument": "A", "side": "SELL", "size": "3", "premium_usd": None},
        {"exchange": "bybit", "instrument": "B", "side": "MID", "size": "1", "premium_usd": None},
        {"exchange": "bybit", "instrument": "C", "side": "BUY", "size": "1", "premium_usd": "0"},
    ])
    before = trades.copy(deep=True)
    convert = pd.to_numeric
    calls = []
    def measured(values, *args, **kwargs):
        calls.append(len(values))
        return convert(values, *args, **kwargs)
    monkeypatch.setattr(flow.pd, "to_numeric", measured)
    result = flow.attach_observed_side_volumes(trades)
    assert result.iloc[0].ask_premium_usd == 20.
    assert pd.isna(result.iloc[0].bid_premium_usd)
    assert pd.isna(result.iloc[2].neutral_premium_usd)
    assert result.iloc[3].ask_premium_usd == 0.
    pd.testing.assert_frame_equal(trades, before)
    assert calls == [4, 4], "Already numeric columns must not be converted again for every contract"
