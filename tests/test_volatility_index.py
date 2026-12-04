from __future__ import annotations

import math

import pandas as pd
import pytest

from app.services.volatility_index import RV_METHODOLOGY_VERSION, _history_payload, index_name, realized_volatility, realized_volatility_30d


@pytest.mark.parametrize("cadence", [300, 86400])
def test_current_rv_rejects_old_window_and_missing_latest_closed_interval(cadence):
    as_of = pd.Timestamp("2026-10-28T12:03:00Z")
    count = 30 * 86400 // cadence + 1
    last_open = as_of.floor(f"{cadence}s") - pd.Timedelta(seconds=cadence)
    candles = pd.DataFrame({"timestamp": pd.date_range(end=last_open, periods=count, freq=f"{cadence}s"),
                            "close": [100 * math.exp(i * .00001 + math.sin(i / 4) * .001) for i in range(count)]})
    def measure(frame):
        return realized_volatility(frame if cadence == 300 else pd.DataFrame(),
                                   frame if cadence == 86400 else pd.DataFrame(), 30, as_of=as_of)
    assert measure(candles)[0] is not None
    assert measure(candles.assign(timestamp=candles.timestamp - pd.Timedelta(days=60))) == (None, None, None, None)
    assert measure(candles.iloc[:-1]) == (None, None, None, None)


def test_old_intraday_falls_back_to_daily_window_closed_at_snapshot():
    as_of = pd.Timestamp("2026-10-28T12:03:00Z")
    daily = pd.DataFrame({"timestamp": pd.date_range(end=as_of.floor("D")-pd.Timedelta(days=1), periods=40, freq="D"),
                          "close": [100 * math.exp(i * .001 + math.sin(i / 4) * .01) for i in range(40)]})
    intraday = pd.DataFrame({"timestamp": pd.date_range("2026-07-01", periods=9000, freq="5min", tz="UTC"),
                             "close": [100 * math.exp(i * .00001 + math.sin(i / 4) * .001) for i in range(9000)]})
    actual = realized_volatility(intraday, daily, 30, as_of=as_of)
    expected = realized_volatility(pd.DataFrame(), daily, 30, as_of=as_of)
    assert actual == expected and actual[1] == "1d/30d"


def test_old_metric_rv_is_not_reused_as_verified_current_method():
    old = pd.DataFrame([{"timestamp": "2026-10-27T12:00Z", "vi30": 50., "rv30": 40.,
                         "rv_value": 40., "drift_vol_points": 10., "variance_risk_premium": .09}])
    legacy = _history_payload(old)[0]
    assert legacy["vi"] == 50. and legacy["rv"] is None
    assert legacy["drift_vol_points"] is None and legacy["variance_risk_premium"] is None
    assert legacy["state"] == "UNVERIFIED_LEGACY_RV"
    verified = _history_payload(old.assign(rv_methodology_version=RV_METHODOLOGY_VERSION))[0]
    assert verified["rv"] == 40. and verified["drift_vol_points"] == 10.


def test_verified_rv_identity_survives_the_shared_metric_row_projection():
    from app.services.option_history import option_metric_row
    row = option_metric_row("BTC", pd.DataFrame(), {"vi_value": 50., "rv_value": 40.,
        "vi_target_days": 30., "rv_methodology_version": RV_METHODOLOGY_VERSION}, "2026-10-28T12:00Z")
    history = _history_payload(row)[0]
    assert history["vi"] == 50. and history["rv"] == 40.
    assert history["drift_vol_points"] == 10.


@pytest.mark.parametrize('cadence', [300, 86400])
def test_rv_cutoff_accepts_only_closed_candles_and_preserves_input(cadence) -> None:
    count = 30 * 86400 // cadence + 1
    cutoff = pd.Timestamp('2026-10-02T08:00:00Z').floor(f'{cadence}s')
    timestamps = pd.date_range(end=cutoff - pd.Timedelta(seconds=cadence), periods=count, freq=f'{cadence}s')
    prices = [100.0 * math.exp(index * .00001 + math.sin(index / 4) * .001) for index in range(count)]
    frame = pd.DataFrame({'timestamp': [*timestamps, cutoff, cutoff + pd.Timedelta(seconds=cadence)],
                          'close': [*prices, prices[-1] * 10, prices[-1] * 20]})
    before = frame.copy(deep=True)
    reference = realized_volatility(frame.iloc[:-2] if cadence == 300 else pd.DataFrame(),
                                    frame.iloc[:-2] if cadence == 86400 else pd.DataFrame(), 30)[0]
    result = realized_volatility(frame if cadence == 300 else pd.DataFrame(),
                                 frame if cadence == 86400 else pd.DataFrame(), 30, as_of=cutoff)
    assert result[0] == pytest.approx(reference, rel=1e-9)
    assert result[3] == cutoff.isoformat().replace('+00:00', 'Z')
    pd.testing.assert_frame_equal(frame, before)
    assert realized_volatility(frame, frame, 30, as_of='invalid') == (None, None, None, None)


def test_index_names_are_product_neutral() -> None:
    assert index_name("btc") == "VIB30"
    assert index_name("eth") == "VI30-ETH"
    assert index_name("btc", 14) == "VIB14"
    assert index_name("eth", 60) == "VI60-ETH"


def test_rv30_prefers_regular_five_minute_history() -> None:
    timestamps = pd.date_range("2026-07-01", periods=9_000, freq="5min", tz="UTC")
    closes = [100.0 * math.exp(index * .00001 + math.sin(index / 30) * .001) for index in range(len(timestamps))]
    value, sampling, start, end = realized_volatility_30d(pd.DataFrame({"timestamp": timestamps, "close": closes}), pd.DataFrame())
    assert value is not None and value > 0
    assert sampling == "5m"
    assert start and end


def test_rv30_falls_back_to_daily_history() -> None:
    timestamps = pd.date_range("2026-06-01", periods=60, freq="D", tz="UTC")
    closes = [100.0 * math.exp(index * .001 + math.sin(index / 4) * .01) for index in range(len(timestamps))]
    value, sampling, _, _ = realized_volatility_30d(pd.DataFrame(), pd.DataFrame({"timestamp": timestamps, "close": closes}))
    assert value is not None and value > 0
    assert sampling == "1d"


def test_realized_volatility_uses_requested_horizon_label() -> None:
    timestamps = pd.date_range("2026-06-01", periods=75, freq="D", tz="UTC")
    closes = [100.0 * math.exp(index * .001 + math.sin(index / 4) * .01) for index in range(len(timestamps))]

    value, sampling, start, end = realized_volatility(pd.DataFrame(), pd.DataFrame({"timestamp": timestamps, "close": closes}), 60)

    assert value is not None and value > 0
    assert sampling == "1d/60d"
    assert start and end


def test_realized_volatility_rejects_one_concentrated_multi_day_gap() -> None:
    timestamps = pd.date_range("2026-07-01", periods=8_641, freq="5min", tz="UTC")
    # Removing 800 consecutive observations leaves more than the old 85%
    # density threshold, while creating the audited ~2.78 day hole.
    keep = (timestamps < timestamps[3_900]) | (timestamps > timestamps[4_700])
    irregular = timestamps[keep]
    closes = [100.0 * math.exp(index * .00001 + math.sin(index / 30) * .001) for index in range(len(irregular))]

    value, sampling, start, end = realized_volatility(
        pd.DataFrame({"timestamp": irregular, "close": closes}),
        pd.DataFrame(),
        30,
    )

    assert value is None
    assert sampling is None
    assert start is None
    assert end is None


def test_realized_volatility_falls_back_when_intraday_has_a_large_gap() -> None:
    intraday_timestamps = pd.date_range("2026-07-01", periods=8_641, freq="5min", tz="UTC")
    keep = (intraday_timestamps < intraday_timestamps[3_900]) | (intraday_timestamps > intraday_timestamps[4_700])
    irregular = intraday_timestamps[keep]
    daily_timestamps = pd.date_range("2026-06-01", periods=60, freq="D", tz="UTC")

    value, sampling, _, _ = realized_volatility(
        pd.DataFrame({"timestamp": irregular, "close": [100.0 + index * .01 for index in range(len(irregular))]}),
        pd.DataFrame({"timestamp": daily_timestamps, "close": [100.0 * math.exp(index * .001 + math.sin(index / 4) * .01) for index in range(60)]}),
        30,
    )

    assert value is not None and value > 0
    assert sampling == "1d/30d"


def test_legacy_history_without_quality_state_is_not_serialized_as_nan() -> None:
    rows = _history_payload(pd.DataFrame([{
        "timestamp": "2026-08-15T00:00:00Z",
        "vi30": 41.25,
        "quality_state": float("nan"),
    }]))
    assert rows[0]["state"] == "HISTORICAL"


def test_history_payload_filters_requested_horizon() -> None:
    rows = _history_payload(pd.DataFrame([
        {
            "timestamp": "2026-08-15T00:00:00Z",
            "vi_target_days": 14,
            "vi_value": 51.0,
            "rv_target_days": 14,
            "rv_value": 44.0,
            "rv_methodology_version": RV_METHODOLOGY_VERSION,
            "drift_vol_points": 7.0,
        },
        {
            "timestamp": "2026-08-15T00:01:00Z",
            "vi_target_days": 30,
            "vi_value": 61.0,
            "rv_target_days": 30,
            "rv_value": 48.0,
            "vi30": 61.0,
            "rv30": 48.0,
        },
    ]), target_days=14)

    assert len(rows) == 1
    assert rows[0]["vi"] == 51.0
    assert rows[0]["rv"] == 44.0
    assert rows[0]["vi30"] is None


def test_history_payload_quarantines_legacy_okx_unit_spikes() -> None:
    rows = _history_payload(pd.DataFrame([
        {
            "timestamp": "2026-08-26T02:42:59Z",
            "vi_value": 46.81,
            "rv_value": 41.87,
            "vi30": 46.81,
            "rv30": 41.87,
            "quality_state": "LIVE",
        },
        {
            "timestamp": "2026-08-26T03:15:05Z",
            "vi_value": 5_071.75,
            "rv_value": 41.87,
            "vi30": 5_071.75,
            "rv30": 41.87,
            "drift_vol_points": 5_029.88,
            "variance_risk_premium": 25_719_000.0,
            "quality_state": "LIVE",
        },
    ]))

    assert rows[0]["vi"] == 46.81
    assert rows[1]["vi"] is None
    assert rows[1]["vi30"] is None
    assert rows[1]["drift_vol_points"] is None
    assert rows[1]["variance_risk_premium"] is None
    assert rows[1]["state"] == "INVALID_LEGACY_PRICE_CONVENTION"
