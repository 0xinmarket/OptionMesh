from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

import app.api as api
import app.services.view_models as view_models
from app.core.capabilities import DataState
from app.services.market_models import MarketSnapshot
from app.services.option_history import (
    OI_VOLUME_METHODOLOGY_VERSION,
    OPTION_ANALYTICS_METHODOLOGY_VERSION,
    history_scope_id,
)

pytestmark = pytest.mark.usefixtures("isolated_vi_view")


def oi_cohort(timestamp: str, venue: str = "deribit", *, stale: bool = False) -> pd.DataFrame:
    return pd.DataFrame([
        {"underlying": "BTC", "exchange": venue, "option_type": side, "instrument": f"BTC-{side}",
         "timestamp": timestamp, "volume_underlying": 1.0, "is_stale": stale}
        for side in ("C", "P")
    ])


def test_chain_response_uses_requested_source_scope_when_success_subset(monkeypatch) -> None:
    snapshot = MarketSnapshot(
        pd.DataFrame([
            {
                "exchange": "deribit",
                "instrument": "BTC-C",
                "underlying": "BTC",
                "expiry": "2026-08-30",
                "dte": 30.0,
                "strike": 100.0,
                "underlying_price": 100.0,
                "bid_usd": 10.0,
                "ask_usd": 11.0,
                "mark_usd": 10.5,
                "last_usd": 10.5,
                "mark_iv": 50.0,
                "open_interest": 1.0,
                "volume_24h": 1.0,
                "oi_notional_usd": 100.0,
                "volume_notional_usd": 100.0,
                "option_type": "C",
                "timestamp": "2026-08-26T08:00:00Z",
            },
        ]),
        "RAW",
        ("deribit",),
        ("okx: timeout",),
        DataState.PARTIAL_HISTORY,
        "2026-08-26T08:00:00Z",
    )
    expected_scope = history_scope_id(
        "BTC",
        "RAW",
        ["deribit", "okx"],
        methodology=OPTION_ANALYTICS_METHODOLOGY_VERSION,
    )
    loaded: list[tuple[str, str | None]] = []
    persisted: list[str | None] = []

    def load_history(symbol: str, *, resolution: str = "daily", scope_id: str | None = None, **_kwargs):
        loaded.append((resolution, scope_id))
        return pd.DataFrame()

    monkeypatch.setattr(view_models, "load_option_metric_history", load_history)
    monkeypatch.setattr(view_models, "persist_option_metric_snapshot", lambda _symbol, _row, scope_id=None: persisted.append(scope_id))
    monkeypatch.setattr(view_models, "persist_option_surface_snapshot", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(view_models, "load_option_surface_history", lambda *_args, **_kwargs: [])

    payload = view_models.chain_response(
        "BTC",
        snapshot,
        pd.DataFrame(columns=["timestamp", "spot"]),
        pd.DataFrame(),
        requested_sources=("deribit", "okx"),
    )

    assert payload["history_scope_id"] == expected_scope
    assert set(loaded) == {("daily", expected_scope), ("snapshot", expected_scope)}
    assert persisted == [expected_scope]


def test_history_scope_separates_raw_venues_and_aggregated_mode() -> None:
    raw_deribit = history_scope_id("BTC", "RAW", ["deribit"])
    raw_okx = history_scope_id("BTC", "RAW", ["okx"])
    aggregated = history_scope_id("BTC", "AGGREGATED", ["deribit", "okx"])

    assert len({raw_deribit, raw_okx, aggregated}) == 3


def test_oi_volume_averages_require_exact_scoped_history(monkeypatch) -> None:
    expected_scope = history_scope_id(
        "BTC",
        "RAW",
        ["deribit"],
        methodology=OI_VOLUME_METHODOLOGY_VERSION,
    )
    calls: list[str | None] = []

    def load_history(symbol: str, *, scope_id: str | None = None, **_kwargs):
        calls.append(scope_id)
        if symbol == "BTC" and scope_id == expected_scope:
            return pd.DataFrame({"timestamp": ["2026-08-26T07:00:00Z"], "call_volume": [10.0], "put_volume": [6.0], "volume_contributors": ["C:deribit|P:deribit"]})
        return pd.DataFrame()

    monkeypatch.setattr(api, "load_option_metric_history", load_history)

    result = api._attach_oi_volume_averages(
        oi_cohort("2026-08-26T08:00:00Z"),
        mode="RAW",
        active_venues=["deribit"],
    )

    assert calls == [expected_scope]
    row = result.iloc[0]
    assert row["average_volume_samples"] == 1
    assert row["average_volume_state"] == "WARMING"
    assert pd.isna(row["average_volume_ticker"])
    assert pd.isna(row["call_average_volume_ticker"])
    assert pd.isna(row["put_average_volume_ticker"])


def test_delta_oi_volume_history_does_not_reuse_double_scaled_snapshots(monkeypatch) -> None:
    old_scope = history_scope_id("BTC", "RAW", ["delta"], methodology=OI_VOLUME_METHODOLOGY_VERSION)
    requested: list[str | None] = []

    def load_history(_symbol: str, *, scope_id: str | None = None, **_kwargs):
        requested.append(scope_id)
        return pd.DataFrame({"timestamp": ["2026-08-26T07:00:00Z"], "call_volume": [10.0], "put_volume": [6.0]}) if scope_id == old_scope else pd.DataFrame()

    monkeypatch.setattr(api, "load_option_metric_history", load_history)
    result = api._attach_oi_volume_averages(
        oi_cohort("2026-08-26T08:00:00Z", "delta"),
        mode="RAW", active_venues=["delta"],
    )

    assert requested == [history_scope_id("BTC", "RAW", ["delta"], methodology=OI_VOLUME_METHODOLOGY_VERSION + "_DELTA_UNITS_V2")]
    assert result.iloc[0]["average_volume_state"] == "WARMING"


def test_paradex_public_trades_reconstruct_both_sides_of_oi_comparison(monkeypatch) -> None:
    now = pd.Timestamp.now(tz="UTC")
    calls = [
        {"timestamp": now - pd.Timedelta(hours=age), "option_type": "C", "size": float(size), "trade_id": f"call-{age}",
         "trade_type": "BLOCK_TRADE", "instrument": f"BTC-{age}-C"}
        for size, age in enumerate((1, 7, 13, 19, 25, 31, 37, 43), start=1)
    ]
    puts = [
        {"timestamp": now - pd.Timedelta(hours=age), "option_type": "P", "size": 1.0, "trade_id": f"put-{age}",
         "trade_type": "FILL", "instrument": f"BTC-{age}-P"}
        for age in (1, 25)
    ]
    transfers = [{"timestamp": now - pd.Timedelta(hours=1), "option_type": "C", "size": 1000.0, "trade_id": "transfer-1",
                  "trade_type": "UNWIND_TRANSFER", "instrument": "BTC-TRANSFER-C"}]
    frame = pd.DataFrame([*calls, *puts, *transfers])
    monkeypatch.setattr(api.CONNECTORS, "public", lambda _venue: type("Source", (), {
        "get_historical_trades": lambda _self, _symbol, _since, _until: frame,
    })())

    summary = api._paradex_trade_volume_summary("BTC")

    assert summary["call_volume"] == 10.0
    assert summary["put_volume"] == 1.0
    assert summary["call_average_volume"] == 20.0
    assert summary["put_average_volume"] == 1.0
    assert summary["methodology"] == "PARADEX_PUBLIC_EXECUTED_TRADES_V1"

    frame.loc[0, "trade_type"] = "RPI"
    assert api._paradex_trade_volume_summary("BTC")["call_volume"] == 10.0


def test_paradex_oi_history_refresh_never_blocks_first_view(monkeypatch) -> None:
    scheduled = []
    monkeypatch.setattr(api, "_read_model_snapshot", lambda _key: None)
    monkeypatch.setattr(api, "_schedule_read_model_refresh", lambda *args: scheduled.append(args) or True)

    assert api._paradex_trade_volume_cached("BTC") is None
    assert len(scheduled) == 1
    assert scheduled[0][1] == "oi-paradex-trades-v2"


def test_oi_volume_averages_stay_null_through_three_prior_snapshots(monkeypatch) -> None:
    current = "2026-08-26T08:00:00Z"
    for count in range(4):
        history = pd.DataFrame({
            "timestamp": pd.date_range("2026-08-26T07:00:00Z", periods=count, freq="15min"),
            "call_volume": range(count),
            "put_volume": range(count),
            "volume_contributors": ["C:deribit|P:deribit"] * count,
        })
        monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, history=history, **_kwargs: history)
        row = api._attach_oi_volume_averages(
            oi_cohort(current),
            mode="RAW", active_venues=["deribit"],
        ).iloc[0]
        assert row["average_volume_samples"] == (1 if count else 0)
        assert row["average_volume_state"] == "WARMING"
        assert pd.isna(row["average_volume_ticker"])
        assert pd.isna(row["call_average_volume_ticker"])
        assert pd.isna(row["put_average_volume_ticker"])


def test_oi_volume_average_requires_four_six_hour_periods(monkeypatch) -> None:
    history = pd.DataFrame({
        "timestamp": ["2026-08-25T13:00:00Z", "2026-08-25T19:00:00Z", "2026-08-26T01:00:00Z", "2026-08-26T07:00:00Z", "2026-08-26T08:00:00Z"],
        "call_volume": [10.0, 20.0, 30.0, 40.0, 999.0],
        "put_volume": [1.0, 2.0, 3.0, 4.0, 999.0],
        "volume_contributors": ["C:deribit|P:deribit"] * 5,
    })
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: history)

    result = api._attach_oi_volume_averages(
        oi_cohort("2026-08-26T08:00:00Z"),
        mode="AGGREGATED",
        active_venues=["deribit"],
    )

    row = result.iloc[0]
    assert row["average_volume_samples"] == 4
    assert row["average_volume_window_hours"] == 24
    assert row["average_volume_state"] == "READY"
    assert row["average_volume_ticker"] == 27.5
    assert row["call_average_volume_ticker"] == 25.0
    assert row["put_average_volume_ticker"] == 2.5


def test_oi_volume_average_pauses_when_current_ticker_contains_retained_rows(monkeypatch) -> None:
    history = pd.DataFrame({
        "timestamp": ["2026-08-25T13:00:00Z", "2026-08-25T19:00:00Z", "2026-08-26T01:00:00Z", "2026-08-26T07:00:00Z"],
        "call_volume": [10.0] * 4,
        "put_volume": [5.0] * 4,
    })
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: history)
    current = pd.concat([oi_cohort("2026-08-26T08:00:00Z"), oi_cohort("2026-08-26T07:30:00Z", stale=True)], ignore_index=True)

    result = api._attach_oi_volume_averages(current, mode="RAW", active_venues=["deribit"])

    assert result["average_volume_samples"].eq(0).all()
    assert result["average_volume_state"].eq("WARMING").all()
    assert result["reference_reason"].str.contains("2/4 contracts").all()
    assert result["average_volume_ticker"].isna().all()
    aggregated = api._attach_oi_volume_averages(
        current.assign(is_stale=False, stale_row_count=[0, 0, 1, 1]),
        mode="AGGREGATED", active_venues=["deribit"],
    )
    assert aggregated["average_volume_state"].eq("WARMING").all()


def test_oi_volume_average_rejects_changed_contributing_venues(monkeypatch) -> None:
    history = pd.DataFrame({
        "timestamp": ["2026-08-25T13:00:00Z", "2026-08-25T19:00:00Z", "2026-08-26T01:00:00Z", "2026-08-26T07:00:00Z"],
        "call_volume": [10.0, 20.0, 30.0, 40.0],
        "put_volume": [1.0, 2.0, 3.0, 4.0],
        "volume_contributors": ["C:deribit|P:okx", "C:deribit|P:deribit", "C:deribit|P:okx", "C:deribit|P:deribit"],
    })
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: history)
    current = pd.DataFrame([
        {"underlying": "BTC", "exchange": "deribit", "option_type": "C", "timestamp": "2026-08-26T08:00:00Z", "volume_underlying": 5.0},
        {"underlying": "BTC", "exchange": "deribit", "option_type": "P", "timestamp": "2026-08-26T08:00:00Z", "volume_underlying": 3.0},
    ])

    row = api._attach_oi_volume_averages(current, mode="RAW", active_venues=["deribit", "okx"]).iloc[0]

    assert row["average_volume_samples"] == 2
    assert row["average_volume_state"] == "WARMING"
    assert pd.isna(row["average_volume_ticker"])


def test_oi_volume_average_rejects_changed_missing_option_contracts(monkeypatch) -> None:
    current = pd.DataFrame([
        {"underlying": "BTC", "exchange": "delta", "instrument": "BTC-C-known", "option_type": "C", "volume_underlying": 5.0, "timestamp": "2026-08-26T08:00:00Z"},
        {"underlying": "BTC", "exchange": "delta", "instrument": "BTC-C-missing-now", "option_type": "C", "volume_underlying": None, "timestamp": "2026-08-26T08:00:00Z"},
        {"underlying": "BTC", "exchange": "delta", "instrument": "BTC-P-known", "option_type": "P", "volume_underlying": 3.0, "timestamp": "2026-08-26T08:00:00Z"},
    ])
    prior = current.copy()
    prior.loc[1, "instrument"] = "BTC-C-missing-before"
    history = pd.DataFrame({
        "timestamp": ["2026-08-25T13:00:00Z", "2026-08-25T19:00:00Z", "2026-08-26T01:00:00Z", "2026-08-26T07:00:00Z"],
        "call_volume": [5.0] * 4,
        "put_volume": [3.0] * 4,
        "volume_contributors": [api.oi_volume_contributors(prior)] * 4,
    })
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: history)

    row = api._attach_oi_volume_averages(current, mode="RAW", active_venues=["delta"]).iloc[0]

    assert row["average_volume_samples"] == 0
    # A partial cohort may warm, but cannot reuse a different exclusion set.
    assert row["average_volume_state"] == "WARMING"
    assert row["reference_state"] == "WARMING"
    assert pd.isna(row["reference_volume_ticker"])
    assert pd.isna(row["average_volume_ticker"])


def test_oi_average_ignores_uncertified_deribit_rest_backfill(monkeypatch) -> None:
    history = pd.DataFrame({
        "timestamp": ["2026-08-25T13:00:00Z", "2026-08-25T19:00:00Z", "2026-08-26T01:00:00Z", "2026-08-26T07:00:00Z"],
        "call_volume": [10.0] * 4,
        "put_volume": [5.0] * 4,
        "volume_contributors": ["C:deribit|P:deribit"] * 4,
        "history_origin": ["DERIBIT_PUBLIC_REST_TRADES"] * 4,
    })
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: history)
    current = pd.DataFrame([
        {"underlying": "BTC", "exchange": "deribit", "option_type": side,
         "volume_underlying": 3.0, "timestamp": "2026-08-26T08:00:00Z"}
        for side in ("C", "P")
    ])

    row = api._attach_oi_volume_averages(current, mode="RAW", active_venues=["deribit"]).iloc[0]

    assert row["average_volume_samples"] == 0
    assert row["average_volume_state"] == "WARMING"


def test_oi_volume_average_requires_complete_call_put_snapshots(monkeypatch) -> None:
    history = pd.DataFrame({
        "timestamp": ["2026-08-25T13:00:00Z", "2026-08-25T19:00:00Z", "2026-08-26T01:00:00Z", "2026-08-26T07:00:00Z", "2026-08-26T08:00:00Z"],
        "call_volume": [10.0, 20.0, None, 40.0, 999.0],
        "put_volume": [1.0, 2.0, 3.0, 4.0, 999.0],
        "volume_contributors": ["C:deribit|P:deribit"] * 5,
    })
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: history)

    row = api._attach_oi_volume_averages(
        oi_cohort("2026-08-26T08:00:00Z"),
        mode="RAW", active_venues=["deribit"],
    ).iloc[0]

    assert row["average_volume_samples"] == 3
    assert row["average_volume_state"] == "WARMING"
    assert pd.isna(row["average_volume_ticker"])


def test_oi_volume_average_weights_six_hour_periods_equally(monkeypatch) -> None:
    history = pd.DataFrame({
        "timestamp": ["2026-08-25T13:00:00Z", "2026-08-25T19:00:00Z", "2026-08-26T01:00:00Z", "2026-08-26T06:00:00Z", "2026-08-26T07:00:00Z"],
        "call_volume": [10.0, 20.0, 30.0, 40.0, 60.0],
        "put_volume": [1.0, 2.0, 3.0, 4.0, 6.0],
        "volume_contributors": ["C:deribit|P:deribit"] * 5,
    })
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: history)

    row = api._attach_oi_volume_averages(
        oi_cohort("2026-08-26T08:00:00Z"),
        mode="RAW", active_venues=["deribit"],
    ).iloc[0]

    assert row["average_volume_state"] == "READY"
    assert row["call_average_volume_ticker"] == 27.5
    assert row["put_average_volume_ticker"] == 2.75


def test_volatility_index_history_scope_separates_horizons_and_venue_sets(monkeypatch) -> None:
    chain = pd.DataFrame([
        {
            "exchange": "deribit",
            "underlying": "BTC",
            "instrument": "BTC-C",
            "expiry": "2026-08-30",
            "dte": 30.0,
            "strike": 100.0,
            "underlying_price": 100.0,
            "bid_usd": 10.0,
            "ask_usd": 11.0,
            "mark_usd": 10.5,
            "last_usd": 10.5,
            "mark_iv": 50.0,
            "open_interest": 1.0,
            "volume_24h": 1.0,
            "oi_notional_usd": 100.0,
            "volume_notional_usd": 100.0,
            "option_type": "C",
            "timestamp": "2026-08-26T08:00:00Z",
        },
    ])
    snapshot = MarketSnapshot(chain, "AGGREGATED", ("deribit",), (), DataState.LIVE, "2026-08-26T08:00:00Z")
    loaded: list[str | None] = []
    row_scopes: list[str | None] = []
    persisted: list[str | None] = []

    monkeypatch.setattr(api, "load_instrument_catalog", lambda *_args, **_kwargs: SimpleNamespace(instruments=pd.DataFrame({"underlying": ["BTC"]})))
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: snapshot)
    monkeypatch.setattr(
        api,
        "load_public_candles_cache_first",
        lambda _symbol, interval, _limit, **_kwargs: SimpleNamespace(
                candles=pd.DataFrame(),
                interval=interval,
                source="TEST",
                state=DataState.SYNCHRONIZING,
        ),
    )
    monkeypatch.setattr(api, "load_option_metric_history", lambda _symbol, **kwargs: loaded.append(kwargs.get("scope_id")) or pd.DataFrame())

    def metric_row(_symbol, _chain, _analytics, _timestamp, scope_id=None):
        row_scopes.append(scope_id)
        return pd.DataFrame([{"timestamp": pd.Timestamp("2026-08-26T08:00:00Z"), "vi_target_days": _analytics["vi_target_days"], "scope_id": scope_id}])

    monkeypatch.setattr(api, "option_metric_row", metric_row)
    monkeypatch.setattr(api, "persist_option_metric_snapshot", lambda _symbol, _row, scope_id=None: persisted.append(scope_id))
    monkeypatch.setattr(
        api,
        "build_volatility_index_response",
        lambda *, symbol, target_days, history, **_kwargs: {
            "symbol": symbol,
            "index_name": f"VI{target_days}",
            "display_name": f"VI {target_days}",
            "target_days": target_days,
            "timestamp": "2026-08-26T08:00:00Z",
            "data_age_seconds": 0.0,
            "current": {
                "vi": 50.0,
                "rv": 40.0,
                "vi30": 50.0 if abs(float(target_days) - 30.0) <= 1e-9 else None,
                "rv30": 40.0 if abs(float(target_days) - 30.0) <= 1e-9 else None,
                "drift_vol_points": 10.0,
                "variance_risk_premium": 0.09,
            },
                "consolidated": {"venues": ["deribit"]},
                "by_venue": [],
                "quality": {"state": "LIVE"},
                "methodology": {"rv_sampling": "5m"},
                "history": [],
        },
    )

    first = api._volatility_index_payload("BTC", 14.0, ["deribit"])
    second = api._volatility_index_payload("BTC", 30.0, ["deribit"])
    third = api._volatility_index_payload("BTC", 14.0, ["deribit", "okx"])

    scopes = [first["history_scope_id"], second["history_scope_id"], third["history_scope_id"]]
    assert len(set(scopes)) == 3
    assert loaded == scopes
    assert row_scopes == scopes
    assert persisted == []  # No fabricated persistence without two admissible expiries.
