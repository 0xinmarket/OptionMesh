from datetime import datetime, timezone
import json

import pandas as pd
import pytest

from app import api
from app.services import option_history


def test_projection_preserves_generation_and_nulls_without_bulk_surface_payload() -> None:
    original = {"generation_id": "g1", "updated_at": "2026-09-30T00:00:00Z", "records": [{"strike": 100, "gamma": .5, "mark_iv": None}], "surface_history": [{"timestamp": "old", "observations": [[100, 30, 40]]}], "metric_history": [{"timestamp": "2026-09-30T00:00:00Z", "iv_atm": None, "skew_method": "MATCHED_25_DELTA", "call_premium_proxy": 900}]}
    lean = api._volatility_projection(original)
    assert lean["generation_id"] == "g1"
    assert lean["records"] == [{"strike": 100, "mark_iv": None}]
    assert "surface_history" not in lean
    assert api._volatility_projection(original, True)["surface_history"] == original["surface_history"]
    assert original["records"][0]["gamma"] == .5
    assert lean["metric_history"] == [{"timestamp": "2026-09-30T00:00:00Z", "iv_atm": None, "skew_method": "MATCHED_25_DELTA"}]
    assert original["metric_history"][0]["call_premium_proxy"] == 900


def test_previous_term_summary_does_not_require_surface_payload():
    previous = {"timestamp": "2026-09-30T00:00Z", "scope_id": "s", "term_method": "ATM_NEAREST_LOG_MONEYNESS_MARK_IV_V1", "term_structure": [{"expiry": "E", "dte": 30., "iv": 40.}], "observations": [[100., 30., 40.]]}
    payload = {"history_scope_id": "s", "updated_at": "2026-09-30T01:00Z", "records": [], "surface_history": [previous, {**previous, "timestamp": "2026-09-30T02:00Z"}, {**previous, "scope_id": "other"}]}
    lean = api._volatility_projection(payload)
    assert "surface_history" not in lean
    assert lean["previous_term_snapshot"]["term_structure"] == previous["term_structure"]
    assert lean["previous_term_snapshot"]["observations"] == []
    assert lean["previous_term_snapshot"]["timestamp"] == previous["timestamp"]


@pytest.mark.parametrize("path", ["ready", "cold", "fallback"])
@pytest.mark.parametrize("include", [None, False, True])
def test_full_chain_omits_unused_surface_only_when_explicitly_requested(monkeypatch, path, include):
    payload = {"symbol": "BTC", "generation_id": "g1", "updated_at": "2026-10-01T12:00Z",
               "records": [{"strike": 100, "mark_iv": None, "gamma": .5}],
               "surface_history": [{"timestamp": "old", "observations": [[100, 30, 40]]}]}
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["okx"]))
    monkeypatch.setattr(api, "_read_chain_view", lambda *args, **kwargs: payload if path == "ready" else None)
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args: None)

    def load(*args):
        if path == "fallback":
            raise RuntimeError("isolated source failure")
        return payload

    monkeypatch.setattr(api, "_load_chain_payload_with_budget", load)
    monkeypatch.setattr(api, "_chain_fallback_payload", lambda *args: payload)
    result = api.option_chain("BTC", "RAW", "session", ["okx"], include_surface_history=include)
    if include is False:
        assert result == {key: value for key, value in payload.items() if key != "surface_history"}
    else:
        assert result is payload
    assert payload["surface_history"][0]["observations"] == [[100, 30, 40]]


def test_surface_consolidates_all_venues_before_deterministic_maturity_budget():
    chain = pd.DataFrame([{"strike": float(strike), "dte": float(day), "expiry": f"E{day:02}", "mark_iv": 40. + venue, "underlying_price": 150., "exchange": f"v{venue}"}
                          for day in range(1, 21) for strike in range(1, 251) for venue in range(2)])
    first = option_history.option_surface_snapshot("BTC", chain, "2026-09-30T00:00Z", "s", "g")
    shuffled = option_history.option_surface_snapshot("BTC", chain.sample(frac=1, random_state=7), "2026-09-30T00:00Z", "s", "g")
    pd.testing.assert_frame_equal(first.reset_index(drop=True), shuffled.reset_index(drop=True))
    assert len(first) == 4000 and first.expiry.nunique() == 20
    assert first.mark_iv.eq(40.5).all() and first.contributors.eq("v0,v1").all()
    assert first.admissible_observations.eq(10000).all() and first.total_cells.eq(5000).all()
    for _, group in first.groupby("expiry"):
        assert {1., 150., 250.}.issubset(set(group.strike))


def test_projection_surface_maturities_share_snapshot_clock_without_changing_full_records():
    payload = {"updated_at": "2026-09-30T00:00:00Z", "records": [
        {"expiry": "2026-10-30", "source_expiry": "2026-10-30T08:00:00Z", "dte": 30.},
        {"expiry": "2026-10-30", "source_expiry": "2026-10-30T16:00:00Z", "dte": 30.},
    ]}
    result = api._volatility_projection(payload)
    assert [row["dte"] for row in result["records"]] == pytest.approx([30 + 8 / 24, 30 + 16 / 24])
    assert result["records"][0]["expiry"] != result["records"][1]["expiry"]
    assert payload["records"][0]["dte"] == 30.


@pytest.mark.parametrize("probability", [None, .15])
def test_crash_projection_joins_real_expirations_even_when_calculation_unavailable(probability):
    payload = {"updated_at": "2026-10-01T00:00:00Z", "records": [
        {"expiry": "2026-10-30", "source_expiry": "2026-10-30T08:00:00Z", "strike": 90., "bid_usd": 2., "ask_usd": 3., "underlying_price": 100., "option_type": "P"},
        {"expiry": "2026-10-30", "source_expiry": "2026-10-30T12:00:00Z", "strike": 90., "bid_usd": 9., "ask_usd": 10., "underlying_price": 100., "option_type": "P"}],
        "volatility_quant": {"crash_probability": {"probability": probability, "expirations": [{"expiry": "2026-10-30T08:00:00+00:00"}]}}}
    result = api._volatility_projection(payload)
    crash = result["volatility_quant"]["crash_probability"]
    assert crash["probability"] == probability
    assert len(crash["quote_curves"]) == 1
    assert crash["quote_curves"][0]["bid_usd"] == 2.
    assert payload["records"][0]["expiry"] == "2026-10-30"


def test_history_bounds_reject_reversed_future_and_overlong_ranges(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["okx"]))
    now = pd.Timestamp.now(tz="UTC")
    for start, end in [(now, now - pd.Timedelta(days=1)), (now + pd.Timedelta(days=1), None), (now - pd.Timedelta(days=367), None)]:
        with pytest.raises(HTTPException) as error:
            api.option_chain("BTC", "AGGREGATED", "session", None, "volatility", False, start, end)
        assert error.value.status_code == 422


def test_crash_quote_projection_does_not_copy_unrelated_chain_columns(monkeypatch):
    maturity_frame = api.volatility_maturity_frame
    columns_seen = []

    def measured(frame, as_of):
        columns_seen.append(set(frame.columns))
        return maturity_frame(frame, as_of)

    monkeypatch.setattr(api, "volatility_maturity_frame", measured)
    payload = {"updated_at": "2026-10-01T00:00:00Z", "records": [
        {"expiry": "2026-10-30", "source_expiry": "2026-10-30T08:00:00Z",
         "strike": 90., "bid_usd": 2., "ask_usd": 3., "underlying_price": 100.,
         "option_type": "P", "gamma": .5, "unused_diagnostic": "retained in FULL"}],
        "volatility_quant": {"crash_probability": {"probability": None, "expirations": []}}}
    result = api._volatility_projection(payload)
    assert "gamma" not in columns_seen[0] and "unused_diagnostic" not in columns_seen[0]
    assert result["volatility_quant"]["crash_probability"]["quote_curves"] == [
        {"expiry": "2026-10-30T08:00:00+00:00", "strike": 90., "bid_usd": 2., "ask_usd": 3.}]
    assert payload["records"][0]["gamma"] == .5


def test_compact_projection_is_atomically_persisted_and_reloaded(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    payload = {"records": [{"strike": 100, "mark_iv": 40, "theta": 4}], "generation_id": "g1"}
    api._write_chain_view("test", payload)
    assert api._read_chain_view("test")["records"][0]["theta"] == 4
    assert api._read_chain_view("test", view="volatility")["records"] == [{"strike": 100, "mark_iv": 40}]
    assert not list(tmp_path.glob("*.tmp"))


def test_ready_compact_projection_is_not_rebuilt_on_each_request(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    venues = ["okx"]
    key = api._chain_view_key("BTC", "RAW", venues)
    api._write_chain_view(key, {
        "symbol": "BTC", "updated_at": "2026-10-01T00:00:00Z", "generation_id": "g1",
        "records": [{"strike": 100., "mark_iv": None, "gamma": .5}],
        "surface_history": [{"observations": [[100., 30., 40.]]}],
    })
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", venues))
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args: None)
    monkeypatch.setattr(api, "schedule_volatility_history", lambda *args: None)
    monkeypatch.setattr(api, "volatility_history_payload", lambda *args: {"series": {}})
    monkeypatch.setattr(api, "_volatility_projection", lambda *args: pytest.fail("Verified persisted projection rebuilt"))
    response = api.option_chain("BTC", "RAW", "session", venues, "volatility", False)
    assert isinstance(response, api.Response)
    result = json.loads(response.body)
    assert result["generation_id"] == "g1"
    assert result["records"] == [{"strike": 100., "mark_iv": None}]
    assert result["freshness"] == "LAST AVAILABLE"
    assert "surface_history" not in result


def test_volatility_http_keeps_json_values_without_recursive_reencoding(monkeypatch):
    import fastapi.routing
    from fastapi.testclient import TestClient
    payload = {"symbol": "BTC", "view": "volatility", "generation_id": "verified-g1",
               "updated_at": "2020-01-01T00:00:00Z", "records": [{"strike": 100., "mark_iv": None,
               "instrument": "BTC-é", "native_instrument_id": "12345678901234567890"}] * 1000}
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["delta_global"]))
    monkeypatch.setattr(api, "_read_chain_view", lambda *args, **kwargs: payload)
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args: None)
    monkeypatch.setattr(api, "schedule_volatility_history", lambda *args: None)
    monkeypatch.setattr(api.MARKET_COLLECTOR, "note_foreground_activity", lambda: None)
    monkeypatch.setattr(api, "volatility_history_payload", lambda *args: {"series": {"iv_atm": [{"value": None}]}})
    monkeypatch.setattr(fastapi.routing, "jsonable_encoder", lambda *args, **kwargs: pytest.fail("Already JSON-compatible contracts recursively copied"))
    client = TestClient(api.app, base_url="http://127.0.0.1:8080")
    try:
        response = client.get("/api/v1/chain", params={"symbol": "BTC", "mode": "RAW", "view": "volatility", "include_surface_history": "false"})
    finally:
        client.close()
    assert response.status_code == 200
    result = response.json()
    assert result["records"] == payload["records"]
    assert result["generation_id"] == payload["generation_id"]
    assert result["updated_at"] == payload["updated_at"]
    assert result["freshness"] == "LAST AVAILABLE"
    assert result["volatility_history"]["series"]["iv_atm"] == [{"value": None}]


@pytest.mark.parametrize("updating,state,expected", [(True, "SYNCHRONIZING", "UPDATING"), (False, "NO_DATA", "NO DATA")])
def test_empty_construction_timestamp_never_claims_live(updating, state, expected):
    original = {"records": [], "updated_at": datetime.now(timezone.utc).isoformat(), "scope": "RAW · LIVE",
                "meta": {"data_state": state, "scope": "RAW · LIVE", "freshness_ms": 0}}
    result = api._volatility_view_freshness(original, updating)
    assert result["freshness"] == expected
    assert result["data_age_seconds"] is None and result["meta"]["freshness_ms"] is None
    assert result["meta"]["data_state"] == state
    assert "LIVE" not in result["scope"]
    assert result["updated_at"] == original["updated_at"]
    assert original["scope"] == "RAW · LIVE"


def test_retained_freshness_changes_without_changing_market_time() -> None:
    original = {"updated_at": "2020-01-01T00:00:00Z", "data_age_seconds": 0, "freshness": "LIVE", "meta": {"freshness_ms": 0}}
    refreshed = api._volatility_view_freshness(original, True)
    assert refreshed["updated_at"] == original["updated_at"]
    assert refreshed["freshness"] == "LAST AVAILABLE"
    assert refreshed["data_age_seconds"] > 600
    assert original["meta"]["freshness_ms"] == 0
    fresh = api._volatility_view_freshness({"updated_at": datetime.now(timezone.utc).isoformat()}, False)
    assert fresh["freshness"] == "LIVE"


@pytest.mark.parametrize("age,expected", [(120, "LIVE"), (121, "DELAYED"), (600, "DELAYED"), (601, "LAST AVAILABLE")])
@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
def test_retained_chain_scope_ages_with_the_same_market_timestamp(monkeypatch, age, expected, mode):
    clock = pd.Timestamp("2026-10-02T23:30:00Z")
    observed = (clock - pd.Timedelta(seconds=age)).isoformat()
    original = {"scope": f"{mode} · MULTI-TICKER · LIVE · PARTIAL VENUES", "updated_at": observed,
                "freshness": "LIVE", "records": [{"mark_iv": None}], "generation_id": "factual-g1",
                "meta": {"scope": f"{mode} · MULTI-TICKER · LIVE · PARTIAL VENUES"}}
    monkeypatch.setattr(pd.Timestamp, "now", lambda **kwargs: clock)
    for refresh in (lambda value: api._volatility_view_freshness(value, True), api._full_chain_view_freshness):
        result = refresh(original)
        assert result["scope"] == f"{mode} · MULTI-TICKER · {expected} · PARTIAL VENUES"
        assert result["meta"]["scope"] == result["scope"]
        assert result["records"] is original["records"]
        assert result["updated_at"] == observed and result["generation_id"] == "factual-g1"
    assert original["scope"] == f"{mode} · MULTI-TICKER · LIVE · PARTIAL VENUES"


def test_retained_chain_scope_can_be_absent_in_both_metadata_levels():
    result = api._volatility_view_freshness({"scope": None, "updated_at": "invalid", "meta": {"scope": None}}, True)
    assert result["scope"] is None and result["meta"]["scope"] is None
    assert result["freshness"] == "LAST AVAILABLE"


@pytest.mark.parametrize("state,age,expected", [
    ("READY", 120, "READY"), ("READY", 121, "STALE"),
    ("PARTIAL", 600, "PARTIAL"), ("PARTIAL", 601, "STALE"),
    ("READY", None, "STALE"), ("PARTIAL", None, "STALE"),
    ("NO_DATA", 601, "NO_DATA"), ("ERROR", 601, "ERROR"),
    ("NOT_SUPPORTED", 601, "NOT_SUPPORTED"), ("STALE", 1, "STALE"),
])
def test_retained_projection_canonical_state_ages_without_promoting_coverage(monkeypatch, state, age, expected):
    from copy import deepcopy
    clock = pd.Timestamp("2026-10-02T19:30:00Z")
    observed = (clock - pd.Timedelta(seconds=age)).isoformat() if age is not None else "invalid"
    original = {
        "updated_at": observed, "generation_id": "same-generation", "published_at": "2026-10-02T19:31:00Z",
        "state": "LIVE", "sync_state": state, "records": [{"strike": 100., "mark_iv": None}],
        "completeness": {"complete": True, "source_count": 2}, "missing_reasons": ["source_gap"],
        "meta": {"data_state": state, "freshness_ms": 0, "observed_at": observed,
                 "generated_at": "2026-10-02T19:31:00Z", "missing_reasons": ["source_gap"],
                 "completeness": {"complete": True, "received": 1}},
    }
    before = deepcopy(original)
    monkeypatch.setattr(pd.Timestamp, "now", lambda **kwargs: clock)
    result = api._volatility_view_freshness(original, True)
    assert result["meta"]["data_state"] == expected
    assert result["sync_state"] == expected
    assert result["records"] is original["records"]
    for field in ("updated_at", "published_at", "generation_id", "state"):
        assert result[field] == original[field]
    assert result["meta"]["observed_at"] == observed
    assert result["meta"]["generated_at"] == original["meta"]["generated_at"]
    if expected == "STALE" and state != "STALE":
        assert result["meta"]["completeness"] == {"complete": False, "received": 1}
        assert result["completeness"] == {"complete": False, "source_count": 2}
        assert result["missing_reasons"] == result["meta"]["missing_reasons"] == ["source_gap", "stale_snapshot_retained"]
    else:
        assert result["meta"]["completeness"] == original["meta"]["completeness"]
    assert original == before


@pytest.mark.parametrize("path", ["ready", "cold", "fallback"])
@pytest.mark.parametrize("view,include", [("volatility", None), ("FULL", None), ("FULL", False)])
def test_chain_endpoint_retained_paths_never_report_canonical_ready(monkeypatch, path, view, include):
    from copy import deepcopy
    payload = {"symbol": "BTC", "scope": "RAW", "generation_id": "retained-g1",
               "updated_at": "2020-01-01T00:00:00Z", "records": [{"strike": 100., "mark_iv": None}],
               "freshness": "LIVE", "data_age_seconds": 0, "sync_state": "READY",
               "meta": {"data_state": "READY", "freshness_ms": 0,
                        "completeness": {"complete": True}, "missing_reasons": []}}
    before = deepcopy(payload)
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["okx"]))
    monkeypatch.setattr(api, "_read_chain_view", lambda *args, **kwargs: payload if path == "ready" else None)
    monkeypatch.setattr(api, "_read_chain_wire", lambda *args: None)
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args: None)
    monkeypatch.setattr(api, "schedule_volatility_history", lambda *args: None)
    monkeypatch.setattr(api, "volatility_history_payload", lambda *args: {"series": {}})
    monkeypatch.setattr(api, "_chain_fallback_payload", lambda *args: payload)

    def load(*args):
        if path == "fallback":
            raise RuntimeError("isolated source failure")
        return payload

    monkeypatch.setattr(api, "_load_chain_payload_with_budget", load)
    result = api.option_chain("BTC", "RAW", "session", ["okx"], view, include)
    if view == "volatility":
        assert isinstance(result, api.JSONResponse)
        result = json.loads(result.body)
    assert result["freshness"] == "LAST AVAILABLE"
    assert result["meta"]["data_state"] == result["sync_state"] == "STALE"
    assert result["meta"]["completeness"]["complete"] is False
    assert result["updated_at"] == payload["updated_at"]
    assert result["generation_id"] == "retained-g1"
    assert result["records"] == payload["records"]
    assert payload == before


@pytest.mark.parametrize("source", ["okx_reconstructed", "delta_mark"])
def test_reconstructed_history_never_changes_current_market_generation_or_full_response(monkeypatch, source):
    from app.services import volatility_archive, volatility_delta
    archive = volatility_delta if source == "delta_mark" else volatility_archive
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["okx", "deribit"]))
    value = {"symbol": "BTC", "scope": "RAW", "venues": ["okx", "deribit"], "generation_id": "market-g1", "updated_at": "2026-09-30T00:00:00Z", "view": "volatility", "records": [{"strike": 100}], "_chain_view_schema_version": api._CHAIN_VIEW_SCHEMA_VERSION}
    monkeypatch.setattr(api, "_read_chain_view", lambda *args, **kwargs: value)
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args: None)
    monkeypatch.setattr(api, "schedule_volatility_history", lambda *args: pytest.fail("Recorded replay scheduled for archive request"))
    calls = []
    def history(symbol, mode, venues, *bounds):
        calls.append((symbol, mode, venues))
        return {"source": source, "series": {}, "coverage": {}, "reconstruction": {"state": "READY"}, "published_at": "2026-10-01T00:00:00Z"}
    monkeypatch.setattr(archive, "history_payload", history)
    response = api.option_chain("BTC", "RAW", "session", None, "volatility", volatility_history_source=source)
    assert isinstance(response, api.JSONResponse)
    result = json.loads(response.body)
    assert result["generation_id"] == "market-g1"
    assert result["updated_at"] == value["updated_at"]
    assert calls == [("BTC", "RAW", ["okx", "deribit"])]
    assert api.option_chain("BTC", "RAW", "session", volatility_history_source=source) is value


def test_concurrent_publication_preserves_full_and_display_generation(tmp_path, monkeypatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: api._write_chain_view("concurrent", {"records": [{"strike": i}], "generation_id": str(i)}), range(20)))
    assert api._read_chain_view("concurrent")["generation_id"] == api._read_chain_view("concurrent", view="volatility")["generation_id"]


def test_surface_keeps_exact_expiry_historical_spot_scope_and_generation(tmp_path, monkeypatch) -> None:
    from app.data import repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    option_history._last_surface_write.clear()
    option_history._last_surface_timestamp.clear()
    chain = pd.DataFrame([
        {"strike": 100., "dte": 7., "mark_iv": 40., "expiry": "E", "underlying_price": 105.},
        {"strike": 100., "dte": 7., "mark_iv": 42., "expiry": "E", "underlying_price": 105.},
    ])
    frame = option_history.option_surface_snapshot("BTC", chain, "2026-09-30T00:00:00Z", "RAW_OKX", "g1")
    option_history.persist_option_surface_snapshot("BTC", frame, "RAW_OKX")
    stored = option_history.load_option_surface_history("BTC", scope_id="RAW_OKX")[0]
    assert stored["spot"] == 105.
    assert stored["scope_id"] == "RAW_OKX"
    assert stored["generation_id"] == "g1"
    assert stored["points"] == [{"strike": 100., "dte": 7., "iv": 41., "expiry": "E", "contributors": ""}]
    assert stored["surface_counts"] == {"admissible_observations": 2, "total_cells": 1, "represented_cells": 1}
