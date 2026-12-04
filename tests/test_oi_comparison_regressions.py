import pandas as pd
import pytest

from app import api
from app.services import option_history


def cohort(venue="bullish"):
    now = pd.Timestamp.now(tz="UTC")
    return pd.DataFrame([
        {"underlying": "BTC", "exchange": venue, "instrument": f"BTC-{side}",
         "option_type": side, "timestamp": now - pd.Timedelta(hours=1),
         "strike": 80_000., "open_interest_underlying": 1.,
         "volume_observed_at": now - pd.Timedelta(seconds=1),
         "volume_underlying": volume, "is_stale": True}
        for side, volume in (("C", 10.), ("P", 20.))
    ])


def prior(frame):
    return pd.DataFrame([{"timestamp": pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=15),
        "call_volume": 7., "put_volume": 18.,
        "volume_contributors": option_history.oi_volume_contributors(option_history.oi_volume_comparison_cohort(frame))}])


def test_fresh_volume_does_not_depend_on_old_quote_timestamp(monkeypatch):
    frame = cohort()
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: prior(frame))
    result = api._attach_oi_volume_averages(frame, mode="RAW", active_venues=["bullish"])
    assert result.reference_state.eq("READY").all()
    assert result.reference_current_volume_ticker.eq(30.).all()
    assert result.reference_volume_ticker.eq(25.).all()
    summary = api._oi_ticker_summaries(result, split_by_venue=True)[0]
    assert pd.Timestamp(summary["volume_as_of"]) == frame.volume_observed_at.max()
    assert frame.is_stale.all()  # Original quotes are not made fresh.


def test_partial_comparison_matches_exact_exclusions_without_zero_filling(monkeypatch):
    frame = pd.concat([cohort(), cohort().iloc[[0]].assign(instrument="BTC-OLD", volume_observed_at=pd.NaT)], ignore_index=True)
    history = prior(frame)
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: history)
    result = api._attach_oi_volume_averages(frame, mode="RAW", active_venues=["bullish"])
    assert result.reference_state.eq("READY").all()
    assert result.reference_current_volume_ticker.eq(30.).all()
    assert result.reference_reason.str.contains("2/3 contracts").all()
    assert len(result) == len(frame) == 3  # Full catalogue unchanged.
    history.loc[0, "volume_contributors"] = "C:bullish|P:bullish"
    unmatched = api._attach_oi_volume_averages(frame, mode="RAW", active_venues=["bullish"])
    assert unmatched.reference_state.eq("WARMING").all()
    assert unmatched.reference_volume_ticker.isna().all()


def test_future_volume_and_missing_side_are_not_comparable(monkeypatch):
    frame = cohort()
    frame.loc[1, "volume_observed_at"] = pd.Timestamp.now(tz="UTC") + pd.Timedelta(minutes=1)
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: pytest.fail("Invalid cohort read history"))
    result = api._attach_oi_volume_averages(frame, mode="RAW", active_venues=["bullish"])
    assert result.reference_state.eq("STALE").all()
    assert result.reference_reason.str.contains("both Call and Put").all()
    assert result.reference_volume_ticker.isna().all()


def test_multi_venue_persistence_uses_independent_reader_scopes(monkeypatch):
    written = []
    monkeypatch.setattr(option_history, "_last_write", {})
    monkeypatch.setattr(option_history, "persist_option_metric_snapshot", lambda symbol, row, scope_id: written.append((scope_id, row)))
    frame = pd.concat([cohort(), cohort("thalex").assign(volume_observed_at=pd.NaT)], ignore_index=True)
    option_history.persist_oi_volume_snapshots(frame, mode="RAW", venues=["bullish", "thalex"])
    assert len(written) == 1
    assert written[0][0] == option_history.history_scope_id("BTC", "RAW", ["bullish"], methodology=option_history.OI_VOLUME_METHODOLOGY_VERSION)
    assert written[0][1].iloc[0].call_volume == 10.
    assert written[0][1].iloc[0].put_volume == 20.


def test_aevo_is_unavailable_to_live_requests_but_archives_are_not_deleted():
    from app.services.live_options import _STREAMING_VENUES
    assert "aevo" not in api.MARKET_EXCHANGES
    assert "aevo" not in _STREAMING_VENUES
    with pytest.raises(api.HTTPException) as error:
        api._select_market_venues(list(api.MARKET_EXCHANGES), ["aevo"])
    assert error.value.status_code == 400
