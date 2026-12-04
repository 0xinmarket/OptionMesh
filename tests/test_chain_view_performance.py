import json
import weakref
import pytest
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Barrier, Event, Thread

import app.api as api
import app.data.file_lock as file_lock
import app.services.view_models as view_models


def test_closing_chain_keeps_both_histories_without_serializing_or_publishing_views(monkeypatch):
    from types import SimpleNamespace
    import pandas as pd

    registry = SimpleNamespace(stopping=False)
    raw = SimpleNamespace(generation_id="g", scope="RAW", updated_at="2026-11-04T12:00Z")
    monkeypatch.setattr(api, "CONNECTORS", registry)
    monkeypatch.setattr(api, "load_chain", lambda *_a, **_k: raw)
    monkeypatch.setattr(api, "derive_aggregated_chain_snapshot", lambda _: SimpleNamespace(**{**vars(raw), "scope": "AGGREGATED"}))
    monkeypatch.setattr(api, "_chain_risk_history", lambda _: pd.DataFrame())
    monkeypatch.setattr(api, "cached_market_trades", lambda *_: pd.DataFrame())
    durable = []

    def build(_symbol, snapshot, *_a, render_if=None, **_k):
        durable.append(snapshot.scope)
        registry.stopping = True
        assert render_if is not None and render_if() is False
        return None

    monkeypatch.setattr(api, "chain_response", build)
    monkeypatch.setattr(api, "_write_chain_view", lambda *_a: pytest.fail("Closing view should retain its previous coherent pair"))
    monkeypatch.setattr(api, "_mark_read_model_publication", lambda *_a: pytest.fail("No empty publication"))
    monkeypatch.setattr(api, "_chain_source_pending", {})
    api._refresh_chain_view_from_source("key", "BTC", ["okx"], "RAW", "older")
    assert durable == ["RAW", "AGGREGATED"]


def test_stopping_chain_does_not_begin_another_derived_build(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(api, "CONNECTORS", SimpleNamespace(stopping=True))
    monkeypatch.setattr(api, "load_chain", lambda *_a, **_k: pytest.fail("New chain input read after shutdown"))
    key = "closing"
    monkeypatch.setattr(api, "_chain_view_refreshing", {key})
    monkeypatch.setattr(api, "_chain_source_pending", {key: (key, "BTC", ["okx"], "RAW", "")})
    api._refresh_chain_view_from_source(key, "BTC", ["okx"], "RAW", "")
    assert not api._chain_view_refreshing and not api._chain_source_pending


def test_stop_during_raw_write_finishes_its_paired_aggregate(monkeypatch):
    from types import SimpleNamespace
    import pandas as pd
    registry = SimpleNamespace(stopping=False)
    raw = SimpleNamespace(generation_id="g", scope="RAW", updated_at="2026-10-19T08:00Z")
    monkeypatch.setattr(api, "CONNECTORS", registry)
    monkeypatch.setattr(api, "load_chain", lambda *_a, **_k: raw)
    monkeypatch.setattr(api, "derive_aggregated_chain_snapshot", lambda _: SimpleNamespace(**{**vars(raw), "scope": "AGGREGATED"}))
    monkeypatch.setattr(api, "_chain_risk_history", lambda _: pd.DataFrame())
    monkeypatch.setattr(api, "cached_market_trades", lambda *_: pd.DataFrame())
    monkeypatch.setattr(api, "chain_response", lambda _s, view, *_a, **_k: {"scope": view.scope, "generation_id": "g"})
    writes = []
    def write(key, payload):
        writes.append(payload["scope"])
        registry.stopping = True
        return True
    monkeypatch.setattr(api, "_write_chain_view", write)
    monkeypatch.setattr(api, "_mark_read_model_publication", lambda *_: None)
    monkeypatch.setattr(api, "_chain_source_pending", {})
    api._refresh_chain_view_from_source("key", "BTC", ["okx"], "RAW", "old")
    assert writes == ["RAW", "AGGREGATED"]


@pytest.mark.parametrize("summaries,rows,age,updating,expected", [
    ([{"ticker": "BTC", "oi": 0}], [], 10, False, "LIVE"),
    ([{"ticker": "BTC", "oi": None}], [], 180, False, "DELAYED"),
    ([{"ticker": "BTC", "oi": 12}], [], 700, True, "LAST AVAILABLE"),
    ([{"ticker": "BTC", "oi": 12}], [], None, False, "LAST AVAILABLE"),
    ([], [{"instrument": "BTC-C"}], 180, False, "DELAYED"),
    ([], [], 10, False, "NO DATA"),
    ([], [], 10, True, "UPDATING"),
])
def test_oi_summary_projection_ages_observations_without_requiring_contract_rows(summaries, rows, age, updating, expected):
    import pandas as pd
    observed = None if age is None else (pd.Timestamp.now(tz="UTC") - pd.Timedelta(seconds=age)).isoformat()
    payload = {"records": rows, "ticker_summaries": summaries, "updated_at": observed,
               "generation_id": "factual-generation", "meta": {"data_state": "PARTIAL"}}
    result = api._volatility_view_freshness(payload, updating)
    assert result["freshness"] == expected
    assert result["updated_at"] == observed and result["generation_id"] == "factual-generation"
    assert result["ticker_summaries"] == summaries and result["records"] == rows
    if age is not None and (rows or summaries):
        assert age <= result["data_age_seconds"] < age + 5


@pytest.mark.parametrize("fail_first", [False, True])
def test_chain_refresh_keeps_one_latest_request_and_recovers_after_failure(monkeypatch, fail_first):
    from types import SimpleNamespace
    import pandas as pd
    monkeypatch.setattr(api, "_chain_source_pending", {})
    monkeypatch.setattr(api, "_chain_source_checked_at", {})
    monkeypatch.setattr(api, "_chain_view_refreshing", set())
    workers, generations, events = [], [], []
    class HeldThread:
        def __init__(self, **kwargs):
            self.target, self.args = kwargs["target"], kwargs["args"]
        def start(self):
            workers.append(self)
    monkeypatch.setattr(api, "Thread", HeldThread)
    current = [1]
    def load(*args, **kwargs):
        assert kwargs == {"revalidate_async": True}
        return SimpleNamespace(scope="RAW", generation_id=f"g{current[0]}", updated_at=f"2026-10-19T08:0{current[0]}:00Z")
    monkeypatch.setattr(api, "load_chain", load)
    monkeypatch.setattr(api, "derive_aggregated_chain_snapshot", lambda raw: SimpleNamespace(**{**vars(raw), "scope": "AGGREGATED"}))
    monkeypatch.setattr(api, "_chain_risk_history", lambda _: pd.DataFrame())
    monkeypatch.setattr(api, "cached_market_trades", lambda *_: pd.DataFrame())
    monkeypatch.setattr(api, "_write_chain_view", lambda key, payload: generations.append(payload["generation_id"]))
    monkeypatch.setattr(api, "_mark_read_model_publication", lambda *args: events.append(args))
    def build(_symbol, snapshot, *_args, **_kwargs):
        if current[0] == 1:
            for newer in (2, 3):
                current[0] = newer
                api._schedule_chain_source_refresh("ignored", "BTC", ["okx"], "RAW", snapshot.updated_at, f"g{newer}")
            assert len(api._chain_source_pending) == 1
            if fail_first:
                raise RuntimeError("controlled build failure")
        return {"generation_id": snapshot.generation_id, "records": [{}]}
    monkeypatch.setattr(api, "chain_response", build)
    api._schedule_chain_source_refresh("ignored", "BTC", ["okx"], "RAW", "older")
    workers[0].target(*workers[0].args)
    assert len(workers) == 2
    workers[1].target(*workers[1].args)
    assert generations == (["g3", "g3"] if fail_first else ["g1", "g1", "g3", "g3"])
    assert len(events) == (1 if fail_first else 2)
    assert not api._chain_source_pending and not api._chain_view_refreshing


def test_chain_writer_refuses_a_late_older_publication(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    monkeypatch.setattr(api, "_view_cache", {})
    monkeypatch.setattr(api, "_queue_view_maintenance", lambda: None)
    key = api._chain_view_key("BTC", "RAW", ["okx"])
    latest = {"generation_id": "latest", "updated_at": "2026-10-19T08:00:00Z",
              "published_at": "2026-10-19T08:02:00Z", "records": [{"instrument": "factual"}]}
    assert api._write_chain_view(key, latest)
    assert api._write_chain_view(key, {**latest, "generation_id": "late-old", "published_at": "2026-10-19T08:01:00Z"}) is False
    assert api._read_chain_view(key)["generation_id"] == "latest"
    # A new cohort may keep the same maximum quote clock; publication identity still matters.
    assert api._write_chain_view(key, {**latest, "generation_id": "new-cohort", "published_at": "2026-10-19T08:03:00Z"})
    assert api._read_chain_view(key)["generation_id"] == "new-cohort"


def test_visible_chain_consumes_source_callback_without_waiting_for_cache_publication(monkeypatch):
    import pandas as pd
    from app.services.market_models import MarketSnapshot
    source = MarketSnapshot(pd.DataFrame(), "RAW", ("okx",), requested_venues=("okx",), generation_id="fresh-source")
    key = api._chain_view_key("BTC", "RAW", ["okx"])
    monkeypatch.setattr(api, "_chain_source_checked_at", {key: api.monotonic()})
    monkeypatch.setattr(api, "_refresh_visible_vi", lambda *_: None)
    scheduled = []
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args, **kwargs: scheduled.append((args, kwargs)))
    api._refresh_visible_views("BTC", source)
    assert scheduled[0][1] == {"raw_snapshot": source}
    monkeypatch.setattr(api, "_chain_source_checked_at", {})
    api._refresh_visible_views("BTC", source)
    assert len(scheduled) == 1, "Do not rebuild analytical pages that are not active"


def test_pending_factual_source_is_not_replaced_by_polling_or_an_older_callback(monkeypatch):
    import pandas as pd
    from app.services.market_models import MarketSnapshot
    key = api._chain_view_key("BTC", "RAW", ["okx"])
    monkeypatch.setattr(api, "_chain_source_pending", {})
    monkeypatch.setattr(api, "_chain_view_refreshing", {key})
    def snapshot(minute):
        clock = f"2026-10-19T08:0{minute}:00Z"
        return MarketSnapshot(pd.DataFrame(), "RAW", ("okx",), updated_at=clock, published_at=clock, generation_id=f"g{minute}")
    newest = snapshot(3)
    api._schedule_chain_source_refresh(key, "BTC", ["okx"], "RAW", "", raw_snapshot=newest)
    api._schedule_chain_source_refresh(key, "BTC", ["okx"], "RAW", "", raw_snapshot=snapshot(2))
    api._schedule_chain_source_refresh(key, "BTC", ["okx"], "RAW", "", "old-browser-generation")
    assert api._chain_source_pending[key][-1] is newest


def test_waiting_analytical_worker_builds_latest_pending_generation_only(monkeypatch):
    from types import SimpleNamespace
    import pandas as pd
    from app.services.market_models import MarketSnapshot

    monkeypatch.setattr(api, "CONNECTORS", SimpleNamespace(stopping=False))
    monkeypatch.setattr(api, "_chain_source_pending", {})
    monkeypatch.setattr(api, "_chain_source_checked_at", {})
    monkeypatch.setattr(api, "_chain_view_refreshing", set())
    workers, built = [], []
    class HeldThread:
        def __init__(self, **kwargs):
            self.target, self.args = kwargs["target"], kwargs["args"]
        def start(self):
            workers.append(self)
    monkeypatch.setattr(api, "Thread", HeldThread)
    monkeypatch.setattr(api, "_chain_view_metadata", lambda *_: None)
    monkeypatch.setattr(api, "_chain_risk_history", lambda _: pd.DataFrame())
    monkeypatch.setattr(api, "cached_market_trades", lambda *_: pd.DataFrame())
    monkeypatch.setattr(api, "derive_aggregated_chain_snapshot", lambda raw: raw)
    monkeypatch.setattr(api, "chain_response", lambda _symbol, snapshot, *_a, **_k: built.append(snapshot.generation_id) or {"generation_id": snapshot.generation_id})
    monkeypatch.setattr(api, "_write_chain_view", lambda *_: True)
    monkeypatch.setattr(api, "_mark_read_model_publication", lambda *_: None)
    for minute in (1, 2, 3):
        clock = f"2026-10-19T08:0{minute}:00Z"
        snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("okx",), generation_id=f"g{minute}", published_at=clock, updated_at=clock)
        api._schedule_chain_source_refresh("ignored", "BTC", ["okx"], "RAW", "", raw_snapshot=snapshot)
    workers[0].target(*workers[0].args)
    assert built == ["g3", "g3"]
    assert len(workers) == 1
    assert not api._chain_source_pending and not api._chain_view_refreshing


def test_compact_chain_preserves_all_contracts_fields_and_default_response(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["thalex", "bullish"]))
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args: None)
    key = api._chain_view_key("BTC", "RAW", ["thalex", "bullish"])
    rows = [{"instrument": f"BTC-{i}", "gamma": None, "open_interest": 0,
             "native_delta": 0.25 if i % 2 else None, "native_instrument_id": str(2**53 + i)}
            for i in range(12_000)]
    payload = {"symbol": "BTC", "generation_id": "g-columns", "records": rows,
               "updated_at": "2026-10-04T23:00:00Z", "surface_history": []}
    api._write_chain_view(key, payload)
    monkeypatch.setattr(api, "_read_chain_view", lambda *args, **kwargs: pytest.fail("Decoded warm chain"))
    default = json.loads(api.option_chain("BTC", "RAW", "session", None, "FULL", False).body)
    response = api.option_chain("BTC", "RAW", "session", None, "compact", False)
    compact = json.loads(response.body)
    assert default["records"] == rows and "record_columns" not in default
    assert [dict(zip(compact["record_columns"], row)) for row in compact["records"]] == rows
    assert compact["generation_id"] == default["generation_id"] == "g-columns"
    assert len(response.body) < len(json.dumps(default).encode()) * 0.6
    assert "surface_history" not in compact


def test_volatility_wire_reuses_verified_contracts_and_refreshes_history(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["delta_global"]))
    key = api._chain_view_key("BTC", "RAW", ["delta_global"])
    payload = {"symbol": "BTC", "view": "volatility", "history_scope_id": "verified-scope",
               "generation_id": "g1", "updated_at": "2020-01-01T00:00:00Z", "scope": "RAW",
               "venues": ["delta_global"], "requested_venues": ["delta_global"],
               "metric_history": [{"timestamp": "2020-01-01T00:00:00Z", "iv_atm": None}],
               "records": [{"instrument": "BTC-é", "mark_iv": None, "strike": 100.}] * 1000}
    api._write_chain_view(f"{key}-volatility", payload)
    monkeypatch.setattr(api, "_read_chain_view", lambda *args, **kwargs: pytest.fail("Verified contracts decoded again"))
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args: None)
    monkeypatch.setattr(api, "schedule_volatility_history", lambda *args: None)
    calls = []
    def history(context, lower, upper):
        calls.append((context, lower, upper))
        return {"series": {"iv_atm": [{"value": float(len(calls))}]}}
    monkeypatch.setattr(api, "volatility_history_payload", history)
    for n in (1, 2):
        api._mark_read_model_publication("chain")
        result = json.loads(api.option_chain("BTC", "RAW", "session", ["delta_global"], "volatility", False).body)
        assert result["records"] == payload["records"]
        assert result["generation_id"] == "g1" and result["updated_at"] == payload["updated_at"]
        assert result["freshness"] == "LAST AVAILABLE"
        assert result["volatility_history"]["series"]["iv_atm"] == [{"value": float(n)}]
        assert "records" not in calls[-1][0]
        assert calls[-1][0]["history_scope_id"] == payload["history_scope_id"]
        assert calls[-1][0]["metric_history"] == payload["metric_history"]
    # A context above the existing wire ceiling falls back, never truncates history.
    api._write_chain_view(f"{key}-volatility", {**payload, "metric_history": [{"label": "x" * 70_000}]})
    assert api._read_chain_wire(f"{key}-volatility") is None


def test_recorded_history_reuses_only_same_publication_scope_and_range(monkeypatch):
    api._view_cache.clear()
    clock = [10.]
    monkeypatch.setattr(api, "time", lambda: clock[0])
    calls = []
    def history(context, lower, upper):
        calls.append((context, lower, upper))
        return {"series": {"iv_atm": [{"value": len(calls)}]}}
    monkeypatch.setattr(api, "volatility_history_payload", history)
    context = {"symbol": "BTC", "history_scope_id": "scope", "generation_id": "g1",
               "updated_at": "2026-10-04T22:00:00Z", "metric_history": []}
    first = api._recorded_volatility_history(context, "2026-10-01", None)
    assert api._recorded_volatility_history(context, "2026-10-01", None) == first
    assert len(calls) == 1
    api._mark_read_model_publication("chain")
    assert api._recorded_volatility_history(context, "2026-10-01", None) != first
    api._recorded_volatility_history({**context, "generation_id": "g2"}, "2026-10-01", None)
    api._recorded_volatility_history({**context, "history_scope_id": "other"}, "2026-10-01", None)
    api._recorded_volatility_history(context, "2026-10-02", None)
    api._recorded_volatility_history(context, "2026-10-01", "2026-10-03")
    assert len(calls) == 6
    clock[0] += 1.01
    api._recorded_volatility_history(context, "2026-10-01", None)
    assert len(calls) == 7
    api._view_cache.clear()


def test_recorded_history_does_not_retain_large_annual_payload(monkeypatch):
    api._view_cache.clear()
    calls = []
    def history(*args):
        calls.append(1)
        return {"series": {"iv_atm": [{"value": "x" * (1024 * 1024)}]}}
    monkeypatch.setattr(api, "volatility_history_payload", history)
    for _ in range(2):
        assert len(api._recorded_volatility_history({"symbol": "BTC"}, None, None)) > 1024 * 1024
    assert len(calls) == 2 and not api._view_cache


def test_chain_refresh_releases_published_raw_before_building_aggregate(monkeypatch):
    from types import SimpleNamespace
    import pandas as pd

    class Payload(dict):
        pass

    raw = SimpleNamespace(scope="RAW", generation_id="g-new", updated_at="2026-10-02T08:00:00Z")
    aggregated = SimpleNamespace(scope="AGGREGATED", generation_id="g-new", updated_at=raw.updated_at)
    references, alive_at_build, writes, publications = [], [], [], []
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: raw)
    monkeypatch.setattr(api, "derive_aggregated_chain_snapshot", lambda _raw: aggregated)
    monkeypatch.setattr(api, "_chain_risk_history", lambda _symbol: pd.DataFrame())
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: pd.DataFrame())

    def build(_symbol, snapshot, *_args, **_kwargs):
        if references:
            alive_at_build.append(references[-1]() is not None)
        payload = Payload(generation_id=snapshot.generation_id, records=[{"scope": snapshot.scope}])
        references.append(weakref.ref(payload))
        return payload

    monkeypatch.setattr(api, "chain_response", build)
    monkeypatch.setattr(api, "_write_chain_view", lambda key, payload: writes.append((key, payload["generation_id"])))
    monkeypatch.setattr(api, "_mark_read_model_publication", lambda name, _payload=None: publications.append(name))

    api._refresh_chain_view_from_source("requested", "BTC", ["okx"], "RAW", "older")

    assert alive_at_build == [False], "The full RAW response must not survive into the next calculation"
    assert all(reference() is None for reference in references)
    assert writes == [(api._chain_view_key("BTC", mode, ["okx"]), "g-new") for mode in ("RAW", "AGGREGATED")]
    assert publications == ["chain"]


def test_cold_chain_view_returns_synchronizing_without_waiting_for_rebuild(monkeypatch) -> None:
    future: Future[dict[str, object]] = Future()
    monkeypatch.setattr(api, "_submit_chain_source_task", lambda *_args: future)
    monkeypatch.setattr(api, "_chain_fallback_payload", lambda *_args: {"state": "SYNCHRONIZING", "records": []})
    api._chain_source_inflight.clear()

    payload = api._load_chain_payload_with_budget("cold", "BTC", ["deribit"], "RAW")

    assert payload == {"state": "SYNCHRONIZING", "records": []}
    assert api._chain_source_inflight["cold"] is future


def test_chain_builds_share_one_slot_and_release_it_after_failure(monkeypatch):
    first_entered, second_entered, release = Event(), Event(), Event()

    def build(key, *_args):
        if key == "first":
            first_entered.set()
            assert release.wait(2)
            raise ValueError("isolated build failure")
        second_entered.set()
        return {"records": [{"instrument": "verified"}]}

    monkeypatch.setattr(api, "_chain_payload_from_source", build)
    first = api._submit_chain_source_task("first", "BTC", ["okx"], "RAW")
    assert first_entered.wait(1)
    second = api._submit_chain_source_task("second", "ETH", ["okx"], "RAW")
    try:
        assert not second_entered.wait(.15), "Concurrent full analytical payloads multiply peak memory"
    finally:
        release.set()
        with pytest.raises(ValueError, match="isolated"):
            first.result(timeout=2)
        assert second.result(timeout=2) == {"records": [{"instrument": "verified"}]}


def test_cold_chain_fallback_does_not_persist_metric_or_surface_history(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(view_models, "persist_option_metric_snapshot", lambda *_args, **_kwargs: calls.append("metric"))
    monkeypatch.setattr(view_models, "persist_option_surface_snapshot", lambda *_args, **_kwargs: calls.append("surface"))

    api._chain_fallback_payload("BTC", ["deribit"], "RAW")

    assert calls == []


def test_pending_chain_fallback_never_waits_for_historical_storage(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("The bounded pending response must not read historical storage")
    monkeypatch.setattr(api, "_chain_risk_history", forbidden)
    monkeypatch.setattr(api, "cached_market_trades", forbidden)
    monkeypatch.setattr(view_models, "load_option_metric_history", forbidden)
    monkeypatch.setattr(view_models, "load_option_surface_history", forbidden)
    payload = api._chain_fallback_payload("SOL", ["okx"], "RAW")
    assert payload["records"] == [] and payload["state"] == "SYNCHRONIZING"
    assert payload["surface_history"] == []
    assert payload["meta"]["completeness"]["complete"] is False
    assert payload["analytics"]["iv_atm"] is None


@pytest.mark.parametrize("schema", [
    f"14-volatility-expiry-admissible-pairs-{api.METRIC_SCHEMA_VERSION}",
    f"17-volatility-native-clock-slots-surface-{api.METRIC_SCHEMA_VERSION}",
    f"18-verified-quantity-iv-methods-{api.METRIC_SCHEMA_VERSION}",
])
@pytest.mark.parametrize("view", ["FULL", "volatility"])
def test_chain_view_rejects_pre_normalization_numbers_without_removing_file(monkeypatch, tmp_path, schema, view):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    path = api._chain_view_path("old" if view == "FULL" else "old-volatility")
    contents = json.dumps({"_chain_view_schema_version": schema, "records": [
        {"exchange": "okx", "contract_multiplier": 1, "open_interest_underlying": 100},
    ]}).encode()
    path.write_bytes(contents)
    assert api._read_chain_view("old", view=view) is None
    assert path.read_bytes() == contents


def test_current_chain_view_stays_visible_while_same_generation_is_refreshed(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(api.pd.Timestamp, "now", lambda **kwargs: api.pd.Timestamp("2026-09-27T12:10:01Z"))
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    venues = list(api.MARKET_EXCHANGES)
    key = api._chain_view_key("BTC", "AGGREGATED", venues)
    previous = {
        "symbol": "BTC", "scope": "AGGREGATED · LIVE", "updated_at": "2026-09-27T12:00:00Z",
        "generation_id": "unchanged-generation", "records": [{"instrument": "BTC-TEST"}],
        "_chain_view_schema_version": api._CHAIN_VIEW_SCHEMA_VERSION,
    }
    api._chain_view_path(key).write_text(json.dumps(previous), encoding="utf-8")
    scheduled: list[tuple[object, ...]] = []
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args: scheduled.append(args))

    response = api.option_chain("BTC", "AGGREGATED", None, None)

    assert response == {**previous, "scope": "AGGREGATED · LAST AVAILABLE"}
    assert scheduled == [(key, "BTC", venues, "AGGREGATED", previous["updated_at"], previous["generation_id"])]


def test_unchanged_chain_refresh_reuses_only_file_matched_metadata(monkeypatch, tmp_path):
    from types import SimpleNamespace
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    monkeypatch.setattr(api, "_view_cache", {})
    venues = ["okx"]
    snapshot = SimpleNamespace(generation_id="g1", updated_at="2026-10-02T08:00:00Z")
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: snapshot)
    for mode in ("RAW", "AGGREGATED"):
        api._write_chain_view(api._chain_view_key("BTC", mode, venues), {
            "generation_id": snapshot.generation_id, "updated_at": snapshot.updated_at,
            "records": [{"instrument": "BTC-C"}], "surface_history": [{"observations": [[1., 2., 3.]]}],
        })
    api._view_cache.clear()  # Exercise the persisted cold fallback too.
    read_text = type(tmp_path).read_text
    reads = []

    def measured_read(path, *args, **kwargs):
        reads.append(path.name)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(type(tmp_path), "read_text", measured_read)
    key = api._chain_view_key("BTC", "RAW", venues)
    for _ in range(3):
        api._refresh_chain_view_from_source(key, "BTC", venues, "RAW", snapshot.updated_at, snapshot.generation_id)
    assert not reads  # Verified wire metadata does not decode the FULL JSON.
    assert all(set(entry[1]) == {"generation_id", "updated_at"} for entry in api._view_cache.values())
    target = api._chain_view_path(key)
    contents = read_text(target, encoding="utf-8")
    changed = contents.replace('"generation_id":"g1"', '"generation_id":"g2"')
    assert len(changed) == len(contents) and changed != contents
    target.write_text(changed, encoding="utf-8")
    assert api._chain_view_metadata(key)["generation_id"] == "g2"
    target.write_text(json.dumps({"_chain_view_schema_version": api._CHAIN_VIEW_SCHEMA_VERSION,
                                 "generation_id": "different-generation", "records": [{"instrument": "BTC-C"}]}))
    assert api._chain_view_metadata(key)["generation_id"] == "different-generation"
    target.write_text('{"corrupt":')
    assert api._chain_view_metadata(key) is None
    target.unlink()
    assert api._chain_view_metadata(key) is None


@pytest.mark.parametrize("rows", [[{"instrument": "BTC-C"}], []])
def test_chain_writer_reuses_verified_metadata_without_redecoding(monkeypatch, tmp_path, rows):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    monkeypatch.setattr(api, "_view_cache", {})
    api._write_chain_view("published", {
        "generation_id": "g-new", "updated_at": "2026-10-02T14:00:00Z", "records": rows,
    })
    if not rows:
        assert not api._view_cache
        assert api._chain_view_metadata("published") is None
        return
    monkeypatch.setattr(api, "_read_chain_view", lambda *_args, **_kwargs: pytest.fail("published JSON decoded again"))
    assert api._chain_view_metadata("published") == {
        "generation_id": "g-new", "updated_at": "2026-10-02T14:00:00Z",
    }
    assert all(set(entry[1]) == {"generation_id", "updated_at"} for entry in api._view_cache.values())


def test_cold_generation_check_uses_verified_wire_not_full_json(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    monkeypatch.setattr(api, "_view_cache", {})
    api._write_chain_view("published", {"generation_id": "g-new", "updated_at": "2026-10-19T12:00Z", "records": [{"instrument": "BTC-C"}]})
    api._view_cache.clear()
    monkeypatch.setattr(api, "_read_chain_view", lambda *_a, **_kw: pytest.fail("Full JSON decode for a generation check"))
    assert api._chain_view_metadata("published") == {"generation_id": "g-new", "updated_at": "2026-10-19T12:00Z"}


def test_chain_view_concurrent_writes_use_distinct_temporary_files(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    for _ in range(3):
        barrier = Barrier(8)

        def write(writer: int) -> None:
            barrier.wait()
            api._write_chain_view("same", {"records": [{"writer": writer}]})

        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(write, range(8)))

        payload = api._read_chain_view("same")
        assert payload is not None
        assert payload["records"][0]["writer"] in set(range(8))
    assert not list(tmp_path.glob("*.tmp"))


def test_chain_view_readers_keep_the_previous_snapshot_during_serialization(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    api._write_chain_view("same", {"generation_id": "old", "records": [{"version": "old"}]})
    serializing, release_writer, read_finished = Event(), Event(), Event()
    dumps = api.json.dumps
    observations = []

    def slow_dump(value, *args, **kwargs):
        if value == {"version": "new"}:
            serializing.set()
            assert release_writer.wait(timeout=2), "test did not release the writer"
        return dumps(value, *args, **kwargs)

    monkeypatch.setattr(api.json, "dumps", slow_dump)

    def read():
        observations.append(api._read_chain_wire("same"))
        read_finished.set()

    with ThreadPoolExecutor(max_workers=2) as executor:
        writer = executor.submit(api._write_chain_view, "same", {
            "generation_id": "new", "records": [{"version": "new"}],
        })
        try:
            assert serializing.wait(timeout=1)
            reader = executor.submit(read)
            assert read_finished.wait(timeout=.2), "reading is blocked by snapshot preparation"
            assert json.loads(observations[0][0])["generation_id"] == "old"
        finally:
            release_writer.set()
        writer.result()
        reader.result()
    assert api._read_chain_wire("same")[1]["generation_id"] == "new"
    assert not list(tmp_path.glob("*.tmp"))


def test_chain_view_reader_and_writer_share_the_key_lock(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    api._write_chain_view("same", {"records": [{"version": "old"}]})
    target = api._chain_view_path("same")
    original_read_text = target.read_text
    reader_started = Event()
    release_reader = Event()
    writer_finished = Event()

    def blocked_read(path, *args, **kwargs):
        if path == target:
            reader_started.set()
            release_reader.wait(timeout=1.0)
        return original_read_text(*args, **kwargs)

    monkeypatch.setattr(type(target), "read_text", blocked_read)
    reader = Thread(target=lambda: api._read_chain_view("same"))
    writer = Thread(target=lambda: (api._write_chain_view("same", {"records": [{"version": "new"}]}), writer_finished.set()))
    reader.start()
    assert reader_started.wait(timeout=1.0)
    writer.start()
    assert not writer_finished.wait(timeout=0.05)
    release_reader.set()
    reader.join(timeout=1.0)
    writer.join(timeout=1.0)
    assert writer_finished.is_set()
    assert api._read_chain_view("same")["records"] == [{"version": "new"}]


def test_chain_view_retries_four_locked_replaces_then_succeeds(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    target = api._chain_view_path("same")
    original_replace = type(target).replace
    attempts = 0
    waits: list[float] = []

    def locked_replace(source, destination):
        nonlocal attempts
        if destination == target:
            attempts += 1
            if attempts < 5:
                raise PermissionError("reader holds snapshot")
        return original_replace(source, destination)

    monkeypatch.setattr(type(target), "replace", locked_replace)
    monkeypatch.setattr(file_lock.time, "sleep", waits.append)
    api._write_chain_view("same", {"records": [{"version": "new"}]})

    assert attempts == 5
    assert [round(wait, 3) for wait in waits] == [0.025, 0.05, 0.075, 0.1]
    assert api._read_chain_view("same")["records"] == [{"version": "new"}]
    assert not list(tmp_path.glob("*.tmp"))


def test_chain_view_permanent_lock_keeps_previous_snapshot(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    api._write_chain_view("same", {"records": [{"version": "old"}]})
    target = api._chain_view_path("same")
    original_replace = type(target).replace
    waits: list[float] = []

    def locked_replace(source, destination):
        if destination == target:
            raise PermissionError("reader holds snapshot")
        return original_replace(source, destination)

    monkeypatch.setattr(type(target), "replace", locked_replace)
    monkeypatch.setattr(file_lock.time, "sleep", waits.append)
    with pytest.raises(OSError, match="publish"):
        api._write_chain_view("same", {"records": [{"version": "new"}]})

    assert [round(wait, 3) for wait in waits] == [0.025, 0.05, 0.075, 0.1, 0.125]
    assert api._read_chain_view("same")["records"] == [{"version": "old"}]
    assert not list(tmp_path.glob("*.tmp"))


def test_read_model_uses_a_unique_temp_and_keeps_its_last_snapshot_when_locked(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(api, "_READ_MODEL_ROOT", tmp_path)
    key = api._read_model_key("unit", "locked")
    api._write_read_model(key, "unit", {"records": ["old"]})
    target = api._read_model_path(key)
    original_replace = type(target).replace
    temporary_names: list[str] = []

    def locked_replace(source, destination):
        if destination == target:
            temporary_names.append(source.name)
            raise PermissionError("reader holds snapshot")
        return original_replace(source, destination)

    monkeypatch.setattr(type(target), "replace", locked_replace)
    monkeypatch.setattr(api, "sleep", lambda _seconds: None)
    with pytest.raises(OSError, match="publish"):
        api._write_read_model(key, "unit", {"records": ["new"]})
    assert api._read_model_from_memory(key)[1] == {"records": ["old"]}
    published = []
    monkeypatch.setattr(api, "_mark_read_model_publication", published.append)
    event = Event()
    api._refresh_read_model(key, "unit", lambda: {"records": ["new"]}, lambda payload: True, event)
    assert event.is_set()
    assert not published
    with api._read_model_guard:
        api._read_model_memory.clear()

    assert len(temporary_names) == 10
    assert temporary_names[0] != f"{key}.tmp"
    assert api._read_model_from_disk(key)[1] == {"records": ["old"]}
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
@pytest.mark.parametrize("surface", [None, [{"observations": [[1., 2., 3.]], "label": "échéance"}]])
def test_published_chain_http_sends_exact_current_values_without_decoding_again(monkeypatch, tmp_path, mode, surface):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["okx", "deribit"]))
    monkeypatch.setattr(api.MARKET_COLLECTOR, "note_foreground_activity", lambda: None)
    scheduled = []
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args: scheduled.append(args))
    venues = ["okx"] if mode == "RAW" else ["okx", "deribit"]
    key = api._chain_view_key("BTC", mode, venues)
    payload = {"symbol": "BTC", "generation_id": "wire-g1", "updated_at": "2026-10-02T15:00:00Z",
               "records": [{"instrument": "BTC-é", "gamma": .5, "mark_iv": None, "trade_id": 10**20}],
               "scope": mode, "venues": venues, "diagnostics": {"label": "quotes ✓", "text": "x" * 2000}}
    if surface is not None:
        payload["surface_history"] = surface
    api._write_chain_view(key, payload)
    original = api._read_chain_view(key)
    monkeypatch.setattr(api, "_read_chain_view", lambda *_args, **_kwargs: pytest.fail("ready JSON decoded again"))
    client = TestClient(api.app, base_url="http://127.0.0.1:8080")
    try:
        response = client.get("/api/v1/chain", params={"symbol": "BTC", "mode": mode,
                              "venues": "okx", "include_surface_history": "false"})
    finally:
        client.close()
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["content-encoding"] == "gzip"
    assert response.json() == {name: value for name, value in original.items() if name != "surface_history"}
    assert scheduled == [(key, "BTC", venues, mode, payload["updated_at"], payload["generation_id"])]


def test_chain_wire_rejects_content_changed_even_when_file_stats_are_unchanged(monkeypatch, tmp_path):
    import os
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    api._write_chain_view("same", {"generation_id": "g1", "records": [{"gamma": 1}]})
    original = api._read_chain_wire("same")
    assert json.loads(original[0])["generation_id"] == "g1"
    target = api._chain_view_path("same")
    stat = target.stat()
    content = target.read_bytes()
    changed = content.replace(b'"gamma":1', b'"gamma":2')
    assert content != changed and len(content) == len(changed)
    target.write_bytes(changed)
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert api._read_chain_wire("same") is None
    assert api._read_chain_view("same")["records"] == [{"gamma": 2}]


def test_chain_wire_legacy_freshness_index_keeps_normal_snapshot_readable(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    api._write_chain_view("legacy", {"scope": "RAW · LIVE", "records": [{"gamma": None}]})
    target = api._chain_view_path("legacy")
    before = target.read_bytes()
    index_path = target.with_suffix(".wire.json")
    index = json.loads(index_path.read_bytes())
    index.pop("freshness_version")
    index_path.write_text(json.dumps(index), encoding="utf-8")
    assert api._read_chain_wire("legacy") is None
    assert api._read_chain_view("legacy")["records"] == [{"gamma": None}]
    assert target.read_bytes() == before


def test_chain_wire_ages_only_metadata_without_decoding_records(monkeypatch, tmp_path):
    import pandas as pd
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    payload = {"generation_id": "g1", "updated_at": "2026-10-02T19:30:00Z",
               "scope": "RAW · LIVE · PARTIAL VENUES",
               "freshness": "LIVE", "data_age_seconds": 0, "sync_state": "READY",
               "completeness": {"complete": True}, "missing_reasons": [],
               "meta": {"data_state": "READY", "freshness_ms": 0,
                        "completeness": {"complete": True}, "missing_reasons": []},
               "records": [{"gamma": None, "trade_id": 10**20, "label": '"meta":{"data_state":"READY"}'}] * 1000}
    api._write_chain_view("same", payload)
    target = api._chain_view_path("same")
    before = target.read_bytes()
    decode = json.loads

    def bounded_decode(value, *args, **kwargs):
        assert len(value) <= 4097, "wire reader must not decode the full record array"
        return decode(value, *args, **kwargs)

    monkeypatch.setattr(api.json, "loads", bounded_decode)
    monkeypatch.setattr(api, "_read_chain_view", lambda *args, **kwargs: pytest.fail("FULL view decoded again"))
    for age, state, freshness in [(120, "READY", "LIVE"), (121, "STALE", "DELAYED"), (601, "STALE", "LAST AVAILABLE")]:
        clock = pd.Timestamp(payload["updated_at"]) + pd.Timedelta(seconds=age)
        monkeypatch.setattr(pd.Timestamp, "now", lambda **kwargs: clock)
        body, metadata = api._read_chain_wire("same")
        result = decode(body)
        assert result["meta"]["data_state"] == result["sync_state"] == state
        assert result["freshness"] == freshness and result["data_age_seconds"] == age
        assert result["scope"] == f"RAW · {freshness} · PARTIAL VENUES"
        assert result["records"] == payload["records"]
        assert result["updated_at"] == metadata["updated_at"] == payload["updated_at"]
        assert result["generation_id"] == metadata["generation_id"] == "g1"
    assert target.read_bytes() == before
    assert payload["meta"]["data_state"] == "READY" and payload["data_age_seconds"] == 0


@pytest.mark.parametrize("offset", [None, True, -1, 0, "5", 10**10, 1])
def test_chain_wire_missing_or_invalid_metadata_offset_preserves_readable_view(monkeypatch, tmp_path, offset):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    payload = {"generation_id": "g1", "records": [{"gamma": .5}]}
    api._write_chain_view("same", payload)
    path = api._chain_view_path("same")
    before = path.read_bytes()
    index_path = path.with_suffix(".wire.json")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    if offset is None:
        index.pop("metadata_offset")
    else:
        index["metadata_offset"] = offset
    index_path.write_text(json.dumps(index), encoding="utf-8")
    assert api._read_chain_wire("same") is None
    assert api._read_chain_view("same")["records"] == payload["records"]
    assert path.read_bytes() == before


def test_chain_wire_offset_cannot_turn_metadata_decode_into_full_records_decode(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    api._write_chain_view("same", {"generation_id": "g1", "records": [{"label": "x" * 100}] * 2000})
    path = api._chain_view_path("same")
    index_path = path.with_suffix(".wire.json")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["metadata_offset"] = path.read_bytes().index(b',"records"')
    index_path.write_text(json.dumps(index), encoding="utf-8")
    decode = json.loads

    def bounded_decode(value, *args, **kwargs):
        assert len(value) <= 4097, "invalid offset must not decode the record array"
        return decode(value, *args, **kwargs)

    monkeypatch.setattr(api.json, "loads", bounded_decode)
    assert api._read_chain_wire("same") is None


@pytest.mark.parametrize("problem", ["empty", "old_schema", "missing_index", "invalid_index", "truncated"])
def test_chain_wire_invalid_or_legacy_view_uses_existing_read_path(monkeypatch, tmp_path, problem):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    payload = {"generation_id": "g1", "records": [] if problem == "empty" else [{"gamma": .5}]}
    api._write_chain_view("same", payload)
    index = api._chain_view_path("same").with_suffix(".wire.json")
    target = api._chain_view_path("same")
    if problem == "old_schema":
        target.write_text(json.dumps({**payload, "_chain_view_schema_version": "old"}), encoding="utf-8")
    elif problem == "missing_index":
        index.unlink()
    elif problem == "invalid_index":
        index.write_bytes(b'{"offset":')
    elif problem == "truncated":
        target.write_bytes(b'{"records":')
    assert api._read_chain_wire("same") is None


def test_chain_wire_index_publication_failure_never_loses_the_valid_view(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    api._write_chain_view("same", {"generation_id": "g1", "records": [{"gamma": 1}]})
    replace = api._replace_snapshot
    monkeypatch.setattr(api, "_replace_snapshot", lambda source, target:
                        False if target.suffixes[-2:] == [".wire", ".json"] else replace(source, target))
    api._write_chain_view("same", {"generation_id": "g2", "records": [{"gamma": 2}]})
    assert api._read_chain_wire("same") is None
    assert api._read_chain_view("same")["generation_id"] == "g2"
    assert api._read_chain_view("same", view="volatility")["generation_id"] == "g2"
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("include", [None, "true", "false"])
def test_chain_wire_preserves_full_contract_and_authorization(monkeypatch, tmp_path, include):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["okx"]))
    monkeypatch.setattr(api.MARKET_COLLECTOR, "note_foreground_activity", lambda: None)
    monkeypatch.setattr(api, "_schedule_chain_source_refresh", lambda *args: None)
    key = api._chain_view_key("BTC", "RAW", ["okx"])
    api._write_chain_view(key, {"generation_id": "g1", "records": [{"gamma": 1}],
                               "surface_history": [{"observations": [[1, 2, 3]]}]})
    expected = api._read_chain_view(key)
    params = {"symbol": "BTC", "mode": "RAW", "venues": "okx"}
    if include is not None:
        params["include_surface_history"] = include
    client = TestClient(api.app, base_url="http://127.0.0.1:8080")
    try:
        result = client.get("/api/v1/chain", params=params)
        assert result.status_code == 200
        assert result.json() == ({name: value for name, value in expected.items() if name != "surface_history"}
                                 if include == "false" else expected)
        assert client.get("/api/v1/chain", params={**params, "venues": "unknown"}).status_code == 400
        monkeypatch.setattr(api, "_desktop_auth_enabled", lambda: True)
        assert client.get("/api/v1/chain", params=params).status_code == 401
    finally:
        client.close()


@pytest.mark.parametrize("field", ["records", "surface_history"])
def test_nonfinite_wire_input_cannot_replace_the_last_valid_snapshot(monkeypatch, tmp_path, field):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    api._write_chain_view("same", {"generation_id": "g1", "records": [{"gamma": 1}]})
    original = api._read_chain_wire("same")
    candidate = {"generation_id": "g2", "records": [{"gamma": 2}], field: [{"value": float("nan")}]}
    with pytest.raises(ValueError, match="Out of range"):
        api._write_chain_view("same", candidate)
    assert api._read_chain_wire("same") == original
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("history", [[], [
    {"timestamp": "2026-10-02T12:00:00Z", "observations": [[100., 30., 42.125]],
     "label": "échéance ✓ 🚀", "nullable": None, "sequence": 10**20},
    {"timestamp": "2026-10-02T12:15:00Z", "observations": [[110., 29.99, 0.]],
     "label": "quote \"\\\n", "points": [{"iv": 42.125, "expiry": "2026-11-01T08:00:00Z"}]},
]])
def test_chain_writer_bounds_surface_serialization_without_changing_bytes(monkeypatch, tmp_path, history):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    payload = {"generation_id": "g2", "records": [{"gamma": None, "label": "échéance ✓ 🚀"}],
               "surface_history": history}
    current = {"generation_id": "g2", "records": payload["records"],
               "_chain_view_schema_version": api._CHAIN_VIEW_SCHEMA_VERSION}
    dump = json.dumps
    options = {"separators": (",", ":"), "ensure_ascii": False, "allow_nan": False}
    expected = (dump(current, **options)[:-1] + ',"surface_history":'
                + dump(history, **options) + '}').encode("utf-8")

    def bounded_dump(value, *args, **kwargs):
        assert value is not history, "whole surface history materialized as one string"
        assert not (isinstance(value, dict) and value.get("records") is payload["records"]), \
            "whole current chain materialized as one string"
        return dump(value, *args, **kwargs)

    monkeypatch.setattr(api.json, "dumps", bounded_dump)
    api._write_chain_view("bounded", payload)
    assert api._chain_view_path("bounded").read_bytes() == expected
    assert api._read_chain_view("bounded")["surface_history"] == history
    assert json.loads(api._read_chain_wire("bounded")[0]) == current
    assert "surface_history" not in api._read_chain_view("bounded", view="volatility")
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("field", ["records", "surface_history"])
def test_chain_writer_keeps_published_generation_after_a_later_batch_fails(monkeypatch, tmp_path, field):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    api._write_chain_view("bounded", {"generation_id": "g1", "records": [{"gamma": 1}]})
    target = api._chain_view_path("bounded")
    before, wire = target.read_bytes(), api._read_chain_wire("bounded")
    candidate = {"generation_id": "g2", "records": [{"gamma": 2}], field: [
        {"observations": [[100., 30., 42.]]}, {"observations": [[100., 30., float("nan")]]},
    ]}
    with pytest.raises(ValueError, match="Out of range"):
        api._write_chain_view("bounded", candidate)
    assert target.read_bytes() == before
    assert api._read_chain_wire("bounded") == wire
    assert api._read_chain_view("bounded", view="volatility")["generation_id"] == "g1"
    assert not list(tmp_path.glob("*.tmp"))


def test_chain_wire_reader_and_writer_cannot_mix_generations(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    api._write_chain_view("same", {"generation_id": "g1", "records": [{"gamma": 1}]})
    barrier = Barrier(2)
    observations = []

    def writer():
        barrier.wait()
        for generation in range(2, 12):
            api._write_chain_view("same", {"generation_id": f"g{generation}", "records": [{"gamma": generation}],
                                          "surface_history": [{"generation_id": f"g{generation}"}]})

    def reader():
        barrier.wait()
        for _ in range(20):
            body, metadata = api._read_chain_wire("same")
            payload = json.loads(body)
            assert payload["generation_id"] == metadata["generation_id"] == f'g{payload["records"][0]["gamma"]}'
            observations.append(payload["generation_id"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        writes, reads = pool.submit(writer), pool.submit(reader)
        writes.result()
        reads.result()
    assert len(observations) == 20 and api._read_chain_wire("same")[1]["generation_id"] == "g11"
