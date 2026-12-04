from __future__ import annotations

from datetime import timedelta
from time import monotonic, sleep
import weakref

import pandas as pd
import pytest

from app.services import market
from app.services.view_models import snapshot_metadata


def test_retained_reconstruction_stops_between_existing_partitions_without_deleting_facts(monkeypatch):
    from types import SimpleNamespace
    manager = SimpleNamespace(stopping=False)
    monkeypatch.setattr(market, "CONNECTORS", manager)
    scanned = []
    class Repository:
        def read_recent_frames(self, *args, **kwargs):
            scanned.append("first")
            yield pd.DataFrame({"underlying": ["BTC"], "trade_id": ["durable-btc"]})
            manager.stopping = True
            scanned.append("stop")
            yield pd.DataFrame({"underlying": ["ETH"], "trade_id": ["durable-eth"]})
            pytest.fail("Stopped reconstruction must not scan remaining partitions")
    with pytest.raises(RuntimeError, match="reconstruction cancelled"):
        market._recent_multi_asset_frames(Repository(), ["deribit"], "trades", {"deribit": {"BTC", "ETH", "SOL"}}, 1)
    assert scanned == ["first", "stop"]


@pytest.mark.parametrize("hydrate", [False, True])
def test_rest_stop_preserves_received_facts_without_reconstructing_old_windows(monkeypatch, hydrate):
    from types import SimpleNamespace
    registry = SimpleNamespace(stopping=False)
    received = _trades().assign(trade_id="received-before-stop")
    writes = []
    class Connector:
        def get_trades(self, *_a, **_k):
            registry.stopping = True
            return received
    class Repository:
        def write_raw(self, *_a): pass
        def write_frame(self, _layer, _venue, _dataset, rows): writes.append(rows.copy())
    monkeypatch.setattr(market, "CONNECTORS", registry)
    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_public_connector", lambda *_: Connector())
    monkeypatch.setattr(market, "_drain_raw", lambda *_: [])
    monkeypatch.setattr(market, "enrich_flow_trades", lambda rows, _chain: rows)
    monkeypatch.setattr(market, "_persisted_trades", lambda *_: pytest.fail("Full old window rebuilt during shutdown"))
    monkeypatch.setattr(market, "_latest_persisted_trades", lambda *_: pytest.fail("Old aliases reloaded during shutdown"))
    result = market._refresh_trades_uncached("BTC", ["deribit"], "test", chain=_chain(), hydrate_history=hydrate)
    assert len(writes) == 1 and writes[0].trade_id.tolist() == ["received-before-stop"]
    assert result.trade_id.tolist() == ["received-before-stop"]


@pytest.fixture(autouse=True)
def isolated_flow_chain_fragments(monkeypatch):
    monkeypatch.setattr(market, "_flow_chain_fragments", {})


def test_flow_revision_advances_on_every_publication_even_with_the_same_clock(monkeypatch):
    monkeypatch.setattr(market, "_market_flow_cache", {})
    monkeypatch.setattr(market, "_market_flow_revision", 0)
    monkeypatch.setattr(market, "monotonic", lambda: 1.)
    monkeypatch.setattr(market, "_usable_market_trades", lambda frame: frame)
    first = pd.DataFrame({"exchange": ["okx"], "trade_id": ["a"]})
    market._publish_market_flow_cache(("okx",), first)
    assert market.market_flow_revision() == 1
    market._publish_market_flow_cache(("okx",), first, base_frame=first)
    assert market.market_flow_revision() == 2
    market._publish_market_flow_cache(("okx",), first.iloc[:0])
    assert market.market_flow_revision() == 2


def test_current_multi_asset_chain_uses_live_state_not_legacy_history():
    now = pd.Timestamp.now(tz="UTC")
    current = pd.concat([
        _chain().assign(underlying="BTC", instrument="BTC-current"),
        _chain().assign(underlying="ETH", instrument="ETH-current"),
        _chain().assign(underlying="SOL", instrument="SOL-current"),
    ], ignore_index=True)
    current = current.assign(timestamp=now.isoformat(), expiry=(now + timedelta(days=30)).isoformat())

    class Repository:
        @property
        def state_store(self):
            return self

        def contract_state(self, exchange, dataset):
            assert (exchange, dataset) == ("deribit", "option_chain")
            return current

        def latest_frame(self, layer, exchange, dataset):
            pytest.fail("The latest venue alias can contain only its last refreshed underlying")

        def read_recent_frames(self, *_args, **_kwargs):
            pytest.fail("Current chains must not load hundreds of historical frames")

    result = market._recent_multi_asset_frames(
        Repository(), ["deribit"], "option_chain", {"deribit": {"BTC", "ETH", "SOL"}}, 1,
    )
    assert set(result.instrument) == {"BTC-current", "ETH-current", "SOL-current"}
    assert len(result) == len(current)


def test_current_multi_asset_chain_keeps_legacy_fallback_when_state_is_absent():
    now = pd.Timestamp.now(tz="UTC")
    class Repository:
        def latest_frame(self, *_args):
            return pd.DataFrame()

        def read_recent_frames(self, *_args, **_kwargs):
            return [_chain().assign(timestamp=now.isoformat(), expiry=(now + timedelta(days=30)).isoformat())]

    result = market._recent_multi_asset_frames(
        Repository(), ["deribit"], "option_chain", {"deribit": {"BTC"}}, 1,
    )
    assert len(result) == 1
    assert result.underlying.tolist() == ["BTC"]


def test_current_state_excludes_expired_contracts_without_erasing_storage():
    now = pd.Timestamp.now(tz="UTC")
    current = pd.concat([
        _chain().assign(instrument="expired", timestamp=now.isoformat(), expiry=(now - timedelta(hours=1)).isoformat()),
        _chain().assign(instrument="live", timestamp=now.isoformat(), expiry=(now + timedelta(days=30)).isoformat()),
        _chain().assign(instrument="old", timestamp=(now - timedelta(days=2)).isoformat(), expiry=(now + timedelta(days=30)).isoformat()),
    ], ignore_index=True)
    before = current.copy(deep=True)

    class Repository:
        state_store = None

        def latest_frame(self, *args):
            return current

        def read_recent_frames(self, *args, **kwargs):
            pytest.fail("Current states must not scan historical partitions")

    result = market._recent_multi_asset_frames(Repository(), ["deribit"], "option_chain", {"deribit": {"BTC"}}, 1)
    assert result.instrument.tolist() == ["live"]
    pd.testing.assert_frame_equal(current, before)


def _chain() -> pd.DataFrame:
    return pd.DataFrame([
        {
            "exchange": "deribit", "instrument": "BTC-30AUG26-60000-C",
            "underlying": "BTC", "expiry": "2026-08-30", "strike": 60000,
            "option_type": "call", "bid": 0.1, "ask": 0.2, "mark": 0.15,
            "open_interest": 12, "volume_24h": 4, "contract_multiplier": 1,
            "bid_usd": 6500, "ask_usd": 13000, "mark_usd": 9750,
            "last_usd": 9750, "oi_notional_usd": 117000,
            "volume_notional_usd": 39000,
            "underlying_price": 65000, "timestamp": "2026-08-06T10:00:00Z",
        }
    ])


def _trades() -> pd.DataFrame:
    return pd.DataFrame([
        {
            "exchange": "deribit", "instrument": "BTC-30AUG26-60000-C",
            "underlying": "BTC", "timestamp": "2026-08-06T10:00:00Z",
            "size": 1, "price": 0.15, "premium_usd": 9750,
        }
    ])


@pytest.mark.parametrize("stop_at", ["entry", "merge", "locked"])
def test_shutdown_preserves_chain_inputs_without_rebuilding_a_full_generation(tmp_path, monkeypatch, stop_at):
    from threading import Event, Thread
    from types import SimpleNamespace
    from app.data import repository

    old = _chain().assign(instrument="BTC-30NOV26-60000-C", option_type="C", expiry="2026-11-30T08:00:00Z",
                          timestamp="2026-10-03T17:00:00Z", mark_iv=42.)
    incoming = old.assign(timestamp="2026-10-03T18:00:00Z", mark_iv=70.)
    incoming.attrs["fresh_exchanges"] = ("deribit",)
    snapshot = market.MarketSnapshot(old, "RAW", ("deribit",), generation_id="complete-old")
    key = (("deribit",), "RAW")
    cache = {key: (0., snapshot)}
    registry = SimpleNamespace(stopping=stop_at != "merge")
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(market, "CONNECTORS", registry)
    monkeypatch.setattr(market, "_market_snapshot_cache", cache)
    disk = repository.MarketRepository()
    disk.write_frame("normalized", "deribit", "option_chain", old)
    disk.write_frame("derived", "all", "market_option_chain_raw", old)
    monkeypatch.setattr(market, "_publish_market_chain_snapshots", lambda *_args, **_kwargs: pytest.fail("derived rebuild after stop"))
    merge = market._merge_market_raw_frames
    if stop_at == "merge":
        def stopping_merge(*frames):
            result = merge(*frames)
            registry.stopping = True
            return result
        monkeypatch.setattr(market, "_merge_market_raw_frames", stopping_merge)
    done, results, errors = Event(), [], []

    def publish():
        try:
            results.append(market.publish_market_chain_observations(["deribit"], [incoming]))
        except BaseException as error:
            errors.append(error)
        finally:
            done.set()

    if stop_at == "locked":
        # Another publisher must not postpone saving new source observations.
        with market._market_publication_guard:
            worker = Thread(target=publish)
            worker.start()
            finished_without_lock = done.wait(timeout=1)
        worker.join(timeout=3)
        assert finished_without_lock and not worker.is_alive()
    else:
        publish()
    assert not errors and results == [snapshot]
    assert cache[key][1] is snapshot and len(cache) == 1
    persisted = disk.latest_frame("normalized", "deribit", "option_chain")
    assert persisted.mark_iv.tolist() == [70.]
    assert disk.latest_frame("derived", "all", "market_option_chain_raw").mark_iv.tolist() == [42.]
    pd.testing.assert_frame_equal(incoming, old.assign(timestamp="2026-10-03T18:00:00Z", mark_iv=70.))
    # Recreate the consumer without the process cache: source facts remain usable.
    monkeypatch.setattr(market, "_market_snapshot_cache", {})
    registry.stopping = False
    raw = market._persisted_chain_snapshot("BTC", ["deribit"], "RAW")
    assert raw is not None and raw.chain.mark_iv.tolist() == [70.]
    agg = market.derive_aggregated_chain_snapshot(raw)
    assert agg.chain.mark_iv.tolist() == [70.] and agg.generation_id == raw.generation_id


def test_completed_raw_refresh_during_stop_keeps_the_previous_coherent_pair(monkeypatch):
    from types import SimpleNamespace
    incoming = market.MarketSnapshot(_chain(), "RAW", ("deribit",), generation_id="received")
    old = market.MarketSnapshot(_chain(), "RAW", ("deribit",), generation_id="old")
    cache = {("BTC", ("deribit",), "RAW"): (0., old),
             ("BTC", ("deribit",), "AGGREGATED"): (0., market.derive_aggregated_chain_snapshot(old))}
    monkeypatch.setattr(market, "_chain_cache", cache)
    monkeypatch.setattr(market, "CONNECTORS", SimpleNamespace(stopping=True))
    monkeypatch.setattr(market, "_load_chain_uncached", lambda *_args, **_kwargs: incoming)
    monkeypatch.setattr(market, "derive_aggregated_chain_snapshot", lambda *_: pytest.fail("unrequested derivative during stop"))
    returned = market.refresh_chain_snapshot("BTC", ["deribit"], "RAW", "collector")
    assert returned is incoming
    assert {entry[1].generation_id for entry in cache.values()} == {"old"}


def test_stop_after_native_chain_write_keeps_facts_without_a_second_publication(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from app.data import repository

    registry = SimpleNamespace(stopping=False)
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(market, "CONNECTORS", registry)
    monkeypatch.setattr(market, "_chain_cache", {})
    monkeypatch.setattr(market, "persist_oi_volume_snapshots", lambda *_a, **_k: None)
    frame = _chain().assign(expiry="2027-08-30T08:00:00Z", mark_iv=42.)
    monkeypatch.setattr(market, "_public_connector", lambda *_: SimpleNamespace(
        get_option_chain=lambda *_: frame, raw_events=[]))
    writes = []
    write = repository.MarketRepository.write_frame

    def stop_after_write(self, layer, venue, dataset, values, **kwargs):
        result = write(self, layer, venue, dataset, values, **kwargs)
        if dataset == "option_chain":
            writes.append((layer, venue))
            registry.stopping = True
        return result

    monkeypatch.setattr(repository.MarketRepository, "write_frame", stop_after_write)
    monkeypatch.setattr(market, "publish_market_chain_observations", lambda *_a, **_k: pytest.fail("second write after stop"))
    monkeypatch.setattr(market, "_refresh_trades_uncached", lambda *_a, **_k: pytest.fail("new collection after stop"))
    snapshot, trades = market.refresh_flow_snapshot("BTC", ["deribit"], "collector", publish_chain_early=True)
    assert writes == [("normalized", "deribit")] and trades.empty
    saved = repository.MarketRepository().latest_frame("normalized", "deribit", "option_chain")
    assert saved.instrument.tolist() == frame.instrument.tolist()
    assert saved.mark_iv.tolist() == snapshot.chain.mark_iv.tolist() == [42.]


def test_periodic_tape_skips_alias_work_when_stop_arrives_during_native_journal(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from app.data import repository

    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    disk = repository.MarketRepository()
    old = _trades().assign(exchange="bullish", trade_id="old")
    disk.write_frame("normalized", "bullish", "trades", old)
    alias = tmp_path / "latest/normalized/bullish/trades/latest.parquet"
    before = alias.read_bytes()
    registry = SimpleNamespace(stopping=False)
    monkeypatch.setattr(market, "CONNECTORS", registry)
    received = pd.concat([old, old.assign(trade_id="late", timestamp="2026-08-06T09:00:00Z")], ignore_index=True)
    monkeypatch.setattr(market, "_market_flow_cache", {("bullish",): (0., received)})
    write = repository.MarketRepository._write_trade_events

    def stop_after_journal(self, *args, **kwargs):
        path = write(self, *args, **kwargs)
        registry.stopping = True
        return path

    monkeypatch.setattr(repository.MarketRepository, "_write_trade_events", stop_after_journal)
    assert market.persist_realtime_market_flow_snapshot() == 2
    assert alias.read_bytes() == before, "An active writer must stop rebuilding aliases once its facts are durable"
    retained = disk.read_trade_events("bullish", int(pd.Timestamp("2026-08-06T00:00Z").timestamp() * 1000))
    assert set(retained.trade_id) == {"old", "late"}
    assert set(disk.latest_frame("derived", "all", "market_trades").trade_id) == {"old", "late"}


@pytest.mark.parametrize("path", ["rest", "cold_reader", "subset_reader", "new_parent"])
def test_flow_publication_preserves_socket_facts_arriving_after_its_base_read(tmp_path, monkeypatch, path):
    from threading import Event, Thread, current_thread
    from app.data import repository

    seed = _trades().assign(trade_id="seed", price=0.15)
    rest = seed.assign(trade_id="rest", timestamp="2026-08-06T10:01:00Z")
    socket = seed.assign(trade_id="socket", timestamp="2026-08-06T10:02:00Z")
    key = ("bybit", "deribit") if path in {"subset_reader", "new_parent"} else ("deribit",)
    cache = {("deribit",) if path == "new_parent" else key: (0., seed)}
    if path == "subset_reader":
        cache[("deribit",)] = (0., seed)
    preparing, release = Event(), Event()
    errors = []
    deduplicate = market._deduplicate_trades
    monkeypatch.setattr(market, "_market_flow_cache", cache)
    monkeypatch.setattr(market, "_trade_cache", {})

    def delayed_deduplication(frame, **kwargs):
        if current_thread().name == "delayed-flow-writer" and not preparing.is_set():
            preparing.set()
            assert release.wait(timeout=5)
        return deduplicate(frame, **kwargs)

    def delayed_publication():
        try:
            if path == "rest":
                market.publish_market_flow_observations(["deribit"], rest, persist=False)
            else:
                # A cold reader finished loading an older disk window while
                # the socket advanced the same scope before its commit.
                loaded = pd.concat([seed, rest], ignore_index=True)
                preparing.set()
                assert release.wait(timeout=5)
                market._publish_market_flow_cache(key, loaded)
        except Exception as error:
            errors.append(error)

    monkeypatch.setattr(market, "_deduplicate_trades", delayed_deduplication)
    worker = Thread(target=delayed_publication, name="delayed-flow-writer")
    worker.start()
    try:
        assert preparing.wait(timeout=3)
        if path in {"subset_reader", "new_parent"}:
            market._publish_market_flow_cache(("deribit",), pd.concat([seed, socket], ignore_index=True))
            assert set(cache[("deribit",)][1].trade_id) == {"seed", "socket"}
        else:
            market.publish_realtime_market_flow_observations(["deribit"], socket)
            assert set(cache[key][1].trade_id) == {"seed", "socket"}
    finally:
        release.set()
        worker.join(timeout=5)
    assert not worker.is_alive() and not errors
    assert set(cache[key][1].trade_id) == {"seed", "rest", "socket"}
    assert seed.trade_id.tolist() == ["seed"] and socket.trade_id.tolist() == ["socket"]
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    assert market.persist_realtime_market_flow_snapshot() == 3
    persisted = repository.MarketRepository().latest_frame("normalized", "deribit", "trades")
    assert set(persisted.trade_id) == {"seed", "rest", "socket"}
    events = pd.read_parquet(tmp_path / "normalized/deribit/trades/date=2026-08-06/hour=10/events.parquet")
    assert set(events.trade_id) == {"seed", "rest", "socket"}


def test_socket_publication_keeps_a_new_venue_when_only_a_partial_cache_exists(tmp_path, monkeypatch):
    from app.data import repository

    seed = _trades().assign(trade_id="seed")
    first = seed.assign(trade_id="socket-deribit", timestamp="2026-08-06T10:01:00Z")
    second = first.assign(exchange="bybit", trade_id="socket-bybit", instrument="BTC-BYBIT")
    incoming = pd.concat([first, second], ignore_index=True)
    cache = {("deribit",): (0., seed)}
    monkeypatch.setattr(market, "_market_flow_cache", cache)
    monkeypatch.setattr(market, "_trade_cache", {})
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)

    market.publish_realtime_market_flow_observations(["bybit", "deribit"], incoming)
    retained = set().union(*(set(value[1].trade_id) for value in cache.values()))
    assert retained == {"seed", "socket-deribit", "socket-bybit"}
    assert set(cache[("deribit",)][1].trade_id) == {"seed", "socket-deribit"}
    assert seed.trade_id.tolist() == ["seed"]
    assert incoming.trade_id.tolist() == ["socket-deribit", "socket-bybit"]
    assert market.persist_realtime_market_flow_snapshot() == 3
    persisted = repository.MarketRepository().latest_frame("normalized", "bybit", "trades")
    assert persisted.trade_id.tolist() == ["socket-bybit"]


def test_flow_publication_does_not_repeat_a_merge_when_its_base_is_unchanged(monkeypatch):
    seed = _trades().assign(trade_id="seed", price=0.15)
    incoming = seed.assign(trade_id="incoming", timestamp="2026-08-06T10:01:00Z")
    cache = {("deribit",): (0., seed)}
    calls = []
    deduplicate = market._deduplicate_trades
    monkeypatch.setattr(market, "_market_flow_cache", cache)

    def counted(frame, **kwargs):
        calls.append(len(frame))
        return deduplicate(frame, **kwargs)

    monkeypatch.setattr(market, "_deduplicate_trades", counted)
    market.publish_market_flow_observations(["deribit"], incoming, persist=False)
    assert calls == [2], "unchanged publication must not remerge the large hot tape"
    assert set(cache[("deribit",)][1].trade_id) == {"seed", "incoming"}


@pytest.mark.parametrize("scope", ["disjoint", "newer_subset", "current_parent"])
def test_tape_persistence_keeps_all_independent_or_newer_scope_facts(tmp_path, monkeypatch, scope):
    from app.data import repository

    first = _trades().assign(trade_id="first", price=0.15)
    second = first.assign(exchange="bybit", trade_id="second", instrument="BTC-BYBIT")
    child = first.assign(trade_id="child", timestamp="2026-08-06T10:02:00Z")
    if scope == "disjoint":
        cache = {("deribit",): (1., first), ("bybit",): (2., second)}
        expected = {"first", "second"}
    else:
        parent = pd.concat([first, second], ignore_index=True)
        if scope == "current_parent":
            parent = pd.concat([parent, child], ignore_index=True)
        cache = {("bybit", "deribit"): (3. if scope == "current_parent" else 1., parent),
                 ("deribit",): (2., child)}
        expected = {"first", "second", "child"}
    originals = {key: value[1].copy() for key, value in cache.items()}
    monkeypatch.setattr(market, "_market_flow_cache", cache)
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    if scope == "current_parent":
        monkeypatch.setattr(market, "_concat_observations", lambda *_: pytest.fail("coherent child remerged"))
    assert market.persist_realtime_market_flow_snapshot() == len(expected)
    persisted = repository.MarketRepository().latest_frame("derived", "all", "market_trades")
    assert set(persisted.trade_id) == expected
    journaled = set()
    for venue in ("deribit", "bybit"):
        events = pd.read_parquet(tmp_path / f"normalized/{venue}/trades/date=2026-08-06/hour=10/events.parquet")
        journaled.update(events.trade_id)
    assert journaled == expected
    for key, original in originals.items():
        pd.testing.assert_frame_equal(cache[key][1], original)


def test_tape_persistence_bounds_the_alias_without_truncating_event_journals(tmp_path, monkeypatch):
    from app.data import repository

    first = pd.concat([_trades().assign(trade_id=f"deribit-{i}") for i in range(3)], ignore_index=True)
    second = pd.concat([_trades().assign(exchange="bybit", instrument="BTC-BYBIT", trade_id=f"bybit-{i}")
                        for i in range(3)], ignore_index=True)
    monkeypatch.setattr(market, "_market_flow_cache", {("deribit",): (1., first), ("bybit",): (2., second)})
    monkeypatch.setattr(market, "_MARKET_FLOW_HOT_ROWS", 2)
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    assert market.persist_realtime_market_flow_snapshot() == 6
    store = repository.MarketRepository()
    assert len(store.latest_frame("derived", "all", "market_trades")) == 2
    for venue in ("deribit", "bybit"):
        events = pd.read_parquet(tmp_path / f"normalized/{venue}/trades/date=2026-08-06/hour=10/events.parquet")
        assert set(events.trade_id) == {f"{venue}-{i}" for i in range(3)}


def test_shutdown_tape_journals_facts_without_rebuilding_native_aliases(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from app.data import repository

    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(market, "CONNECTORS", SimpleNamespace(stopping=True))
    store = repository.MarketRepository()
    old = _trades().assign(trade_id="old")
    store.write_frame("normalized", "deribit", "trades", old)
    alias = tmp_path / "latest/normalized/deribit/trades/latest.parquet"
    previous = alias.read_bytes()
    late = old.assign(trade_id="late", timestamp="2026-08-06T09:30:00Z")
    revised = old.assign(price=123., received_timestamp="2026-08-06T10:05:00Z")
    facts = pd.concat([revised, late], ignore_index=True)
    monkeypatch.setattr(market, "_market_flow_cache", {("deribit",): (1., facts)})
    write_index = store._write_index
    def no_native_index(layer, *args):
        assert layer != "normalized", "shutdown rebuilt a reconstructible native index"
        return write_index(layer, *args)
    monkeypatch.setattr(repository.MarketRepository, "_write_index", lambda self, *args: no_native_index(*args))
    assert market.persist_realtime_market_flow_snapshot() == 2
    assert alias.read_bytes() == previous
    events = [pd.read_parquet(f) for f in (tmp_path / "normalized/deribit/trades").glob("date=*/hour=*/events.parquet")]
    restored = pd.concat(events, ignore_index=True).set_index("trade_id")
    assert set(restored.index) == {"old", "late"} and restored.loc["old", "price"] == 123.
    assert set(store.latest_frame("derived", "all", "market_trades").trade_id) == {"old", "late"}


@pytest.mark.parametrize("change", ["pending", "publication", "revision", "failure"])
def test_persistence_receipt_reuses_only_the_durable_cache_revision(tmp_path, monkeypatch, change):
    from types import SimpleNamespace
    from app.data import repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(market, "CONNECTORS", SimpleNamespace(stopping=True))
    monkeypatch.setattr(market, "_market_flow_cache", {})
    monkeypatch.setattr(market, "_market_flow_revision", 0)
    first = _trades().assign(trade_id="cached")
    late = first.assign(trade_id="late", timestamp="2026-08-06T09:30:00Z")
    market._publish_market_flow_cache(("deribit",), first)
    receipt = {}
    market.persist_realtime_market_flow_snapshot(market_checkpoint=receipt)
    original = dict(receipt)
    writes = []
    write = repository.MarketRepository.write_frame
    def tracked(self, layer, venue, dataset, frame, **kwargs):
        if layer == "normalized": writes.append(set(frame.trade_id))
        if change == "failure" and layer == "derived": raise OSError("controlled alias failure")
        return write(self, layer, venue, dataset, frame, **kwargs)
    monkeypatch.setattr(repository.MarketRepository, "write_frame", tracked)
    if change in {"publication", "revision"}:
        advanced = (pd.concat([first, late], ignore_index=True) if change == "publication"
                    else first.assign(price=123., received_timestamp="2026-08-06T10:05:00Z"))
        market._publish_market_flow_cache(("deribit",), advanced)
        market.persist_realtime_market_flow_snapshot(market_checkpoint=receipt)
        assert writes == [set(advanced.trade_id)] and receipt["revision"] > original["revision"]
    elif change == "failure":
        with pytest.raises(OSError, match="alias failure"):
            market.persist_realtime_market_flow_snapshot(late, market_checkpoint=receipt)
        assert receipt == original
    else:
        market.persist_realtime_market_flow_snapshot(late, market_checkpoint=receipt)
        assert writes == [{"late"}] and receipt["revision"] == original["revision"]
        writes.clear()
        assert market.persist_realtime_market_flow_snapshot(market_checkpoint=receipt) == 2
        assert not writes, "No-op drain must not rewrite or erase the previously persisted pending fact"
        alias = repository.MarketRepository().latest_frame("derived", "all", "market_trades")
        assert set(alias.trade_id) == {"cached", "late"}
    events = [pd.read_parquet(f) for f in (tmp_path / "normalized/deribit/trades").glob("date=*/hour=*/events.parquet")]
    restored = pd.concat(events, ignore_index=True)
    assert set(restored.trade_id) == ({"cached"} if change == "revision" else {"cached", "late"})
    if change == "revision":
        assert restored.price.tolist() == [123.]


def test_persistence_receipt_identifies_capture_not_later_publication(tmp_path, monkeypatch):
    from app.data import repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(market, "_market_flow_cache", {})
    monkeypatch.setattr(market, "_market_flow_revision", 0)
    first = _trades().assign(trade_id="first")
    market._publish_market_flow_cache(("deribit",), first)
    captured = market.market_flow_revision()
    write = repository.MarketRepository.write_frame
    def advance(self, layer, venue, dataset, frame, **kwargs):
        if layer == "normalized":
            market._publish_market_flow_cache(("deribit",), first.assign(trade_id="after-capture"))
        return write(self, layer, venue, dataset, frame, **kwargs)
    monkeypatch.setattr(repository.MarketRepository, "write_frame", advance)
    receipt = {}
    market.persist_realtime_market_flow_snapshot(market_checkpoint=receipt)
    assert receipt["revision"] == captured < market.market_flow_revision()


@pytest.mark.parametrize("state", ["complete", "read_error", "empty"])
def test_complete_flow_releases_consumed_journals_before_enrichment(monkeypatch, state):
    """A full-day worker must not retain venue frames alongside every copy."""
    snapshot = market.MarketSnapshot(_chain(), "RAW", ("deribit", "delta"))
    journal_refs, combined_refs = [], []
    since = int(pd.Timestamp("2026-08-06T00:00:00Z").timestamp() * 1000)

    class Repository:
        def read_trade_events(self, exchange, _since, *, cancelled=None):
            assert callable(cancelled) and not cancelled()
            frame = _trades().assign(exchange=exchange, trade_id=exchange, payload=exchange)
            if state == "empty":
                frame = frame.head(0)
            frame.attrs.update({
                "partitions_read": 2,
                "read_errors": ("delta: ValueError",) if state == "read_error" and exchange == "delta" else (),
            })
            journal_refs.append(weakref.ref(frame))
            return frame

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(
        market, "load_market_flow_snapshot",
        lambda *_: (snapshot, _trades().assign(trade_id="hot").head(0 if state == "empty" else 1)),
    )
    concat = market._concat_observations
    filter_window = market._filter_trade_window
    copy_frame = pd.DataFrame.copy

    def tracked_concat(frames):
        result = concat(frames)
        combined_refs.append(weakref.ref(result))
        return result

    def checked_filter(*args, **kwargs):
        assert all(ref() is None for ref in journal_refs), "Consumed venue journals remain alive"
        assert kwargs.get("copy") is False, "The combined journal belongs exclusively to this worker"
        return filter_window(*args, **kwargs)

    def reject_combined_copy(frame, *args, **kwargs):
        assert not (kwargs.get("deep", True) and any(ref() is frame for ref in combined_refs)), (
            "Filtering recopies the exclusively owned combined journal"
        )
        return copy_frame(frame, *args, **kwargs)

    def checked_enrichment(frame, chain, *, copy=True):
        assert all(ref() is None or ref() is frame for ref in combined_refs), (
            "A second combined journal remains alive alongside the owned result"
        )
        assert chain is snapshot.chain
        assert copy is False, "The filtered worker journal is exclusively owned"
        return frame

    monkeypatch.setattr(market, "_concat_observations", tracked_concat)
    monkeypatch.setattr(market, "_filter_trade_window", checked_filter)
    monkeypatch.setattr(market, "enrich_flow_trades", checked_enrichment)
    monkeypatch.setattr(pd.DataFrame, "copy", reject_combined_copy)

    returned, trades = market.load_complete_flow_snapshot("ALL", ["deribit", "delta"], "test", since)
    assert returned is snapshot
    assert trades.empty if state == "empty" else set(trades.trade_id) == {"deribit", "delta", "hot"}
    assert trades.attrs["window_complete"] is (state != "read_error")
    assert trades.attrs["partitions_read"] == 4
    assert trades.attrs["read_errors"] == (("delta: ValueError",) if state == "read_error" else ())
    result_ref = weakref.ref(trades)
    del trades
    assert result_ref() is None, "The worker must transfer the window to its caller, not retain a second cache"


@pytest.mark.parametrize("verb", ["get", "post"])
def test_raw_drain_preserves_response_arriving_during_batch_copy(monkeypatch, verb):
    from types import SimpleNamespace
    from app.data.connectors.binance import BinanceConnector

    connector = BinanceConnector({})
    response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"id": 2})
    monkeypatch.setattr(connector.session, verb, lambda *_args, **_kwargs: response)

    class Pending(list):
        emitted = False

        def __iter__(self):
            yield from super().__iter__()
            if not self.emitted:
                self.emitted = True
                if verb == "get":
                    connector._get("https://example.invalid/public")
                else:
                    connector._post_public("https://example.invalid/public", {"public": True})

    pending = Pending([{"payload": {"id": 1}}])
    connector.raw_events = pending
    try:
        first = market._drain_raw(connector)
        copied = list(first)
        second = market._drain_raw(connector)
        assert [event["payload"]["id"] for event in [*copied, *second]] == [1, 2]
        assert first is pending, "Transfer the complete batch without copying or clearing it"
        assert connector.raw_events == []
    finally:
        connector.close()


def test_stopped_universe_worker_does_not_discover_or_refresh(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(market, "CONNECTORS", SimpleNamespace(stopping=True))
    monkeypatch.setattr(market, "_market_refreshing", True)
    monkeypatch.setattr(market, "_catalog_venues_by_asset", lambda *_: pytest.fail("discovery after stop"))
    market._refresh_multi_asset_worker(["okx"], "collector", 0)
    assert market._market_refreshing is False


@pytest.mark.parametrize("stop_after_observation", [False, True])
def test_long_tail_publishes_one_batch_only_while_running(monkeypatch, stop_after_observation):
    from types import SimpleNamespace

    registry = SimpleNamespace(stopping=False)
    assets = {asset: ["deribit"] for asset in ("ADA", "AVAX", "BNB", "CC", "CL", "DOGE")}
    observed, chain_publications, trade_publications = [], [], []
    monkeypatch.setattr(market, "CONNECTORS", registry)
    monkeypatch.setattr(market, "_market_refresh_cursor", 0)
    monkeypatch.setattr(market, "_market_refresh_last_success", {})
    monkeypatch.setattr(market, "_market_refresh_last_error", {})
    monkeypatch.setattr(market, "_catalog_venues_by_asset", lambda *_: assets)

    def publish_chain(_venues, frames):
        chain_publications.append({str(frame.underlying.iloc[0]) for frame in frames})

    def collect(asset, _venues, _session, **kwargs):
        chain = _chain().assign(underlying=asset)
        chain.attrs["fresh_exchanges"] = ("deribit",)
        trades = _trades().assign(underlying=asset, trade_id=asset)
        observed.append(asset)
        # Reproduce the actual early-publication branch, not just a kwarg assertion.
        if kwargs.get("publish_chain_early"):
            publish_chain(kwargs.get("publish_chain_exchanges"), [chain])
        if stop_after_observation:
            registry.stopping = True
        return market.MarketSnapshot(chain, "RAW", ("deribit",)), trades

    monkeypatch.setattr(market, "refresh_flow_snapshot", collect)
    monkeypatch.setattr(market, "publish_market_chain_observations", publish_chain)
    monkeypatch.setattr(market, "publish_market_flow_observations", lambda _venues, frame: trade_publications.append(frame))
    market._refresh_multi_asset_worker(["deribit"], "collector", 0)

    assert observed
    assert chain_publications == ([] if stop_after_observation else [set(observed)])
    assert len(trade_publications) == (0 if stop_after_observation else 1)
    if not stop_after_observation:
        assert set(trade_publications[0].trade_id) == set(observed)
    assert set(observed).issubset(market._market_refresh_last_success)
    assert market._market_refreshing is False


def test_stopped_universe_scheduler_does_not_create_worker(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(market, "CONNECTORS", SimpleNamespace(stopping=True))
    monkeypatch.setattr(market, "_market_refreshing", False)
    monkeypatch.setattr(market, "_market_refresh_started_at", 0)
    monkeypatch.setattr(market, "Thread", lambda **_: pytest.fail("worker created after stop"))
    market._schedule_multi_asset_refresh(["okx"], "collector", 0)
    assert market._market_refreshing is False


def test_market_shutdown_joins_local_history_with_the_remaining_budget(monkeypatch):
    import app.services.volatility_history as history
    monkeypatch.setattr(market, "_market_refresh_thread", None)
    monkeypatch.setattr(market, "_quote_refresh_thread", None)
    budgets = []
    monkeypatch.setattr(history, "wait_for_history_replays", budgets.append, raising=False)
    market.wait_for_market_refreshes(1.)
    assert len(budgets) == 1 and 0 < budgets[0] <= 1.


def test_shutdown_waits_for_completed_universe_publication_and_reports_timeout(monkeypatch):
    from threading import Event
    from types import SimpleNamespace
    registry = SimpleNamespace(stopping=False)
    entered, release, published = Event(), Event(), Event()
    monkeypatch.setattr(market, "CONNECTORS", registry)
    monkeypatch.setattr(market, "_market_refreshing", False)
    monkeypatch.setattr(market, "_market_refresh_started_at", 0)
    monkeypatch.setattr(market, "_market_refresh_thread", None, raising=False)
    monkeypatch.setattr(market, "_quote_refresh_thread", None, raising=False)
    monkeypatch.setattr(market, "_market_refresh_last_success", {})
    monkeypatch.setattr(market, "_market_refresh_last_error", {})
    monkeypatch.setattr(market, "_catalog_venues_by_asset", lambda *_: {"CC": ["derive"]})
    monkeypatch.setattr(market, "publish_market_flow_observations", lambda *_: published.set())

    def collect(*_args, **_kwargs):
        entered.set()
        assert release.wait(2)
        return SimpleNamespace(chain=pd.DataFrame()), pd.DataFrame({"trade_id": ["observed"]})

    monkeypatch.setattr(market, "refresh_flow_snapshot", collect)
    market._schedule_multi_asset_refresh(["derive"], "collector", 0)
    try:
        assert entered.wait(2)
        registry.stopping = True
        with pytest.raises(TimeoutError, match="multi-market-refresh"):
            market.wait_for_market_refreshes(timeout=.001)
    finally:
        release.set()
    market.wait_for_market_refreshes(timeout=2)
    assert not published.is_set()
    assert not market._market_refreshing
    assert market._market_refresh_thread is not None
    assert not market._market_refresh_thread.is_alive()


def test_universe_stop_skips_queued_assets_and_late_publications(monkeypatch):
    from threading import Event, Lock, Thread
    from types import SimpleNamespace
    registry = SimpleNamespace(stopping=False)
    started, release, guard = Event(), Event(), Lock()
    calls, published, errors = [], [], []
    monkeypatch.setattr(market, "CONNECTORS", registry)
    monkeypatch.setattr(market, "_market_refresh_cursor", 0)
    monkeypatch.setattr(market, "_market_refreshing", True)
    monkeypatch.setattr(market, "_market_refresh_last_success", {})
    monkeypatch.setattr(market, "_market_refresh_last_error", {})
    monkeypatch.setattr(market, "_MARKET_REFRESH_BATCH_SIZE", 4)
    monkeypatch.setattr(market, "_catalog_venues_by_asset", lambda *_: {asset: ["okx"] for asset in "ABCD"})
    monkeypatch.setattr(market, "publish_market_flow_observations", lambda _venues, trades: published.append(trades))

    def collect(asset, *_args, **_kwargs):
        with guard:
            calls.append(asset)
            if len(calls) == 2:
                started.set()
        assert release.wait(2)
        return SimpleNamespace(chain=pd.DataFrame()), pd.DataFrame({"trade_id": [asset]})

    def run():
        try:
            market._refresh_multi_asset_worker(["okx"], "collector", 0)
        except BaseException as error:
            errors.append(error)

    monkeypatch.setattr(market, "refresh_flow_snapshot", collect)
    thread = Thread(target=run)
    thread.start()
    try:
        assert started.wait(2)
        registry.stopping = True
    finally:
        release.set()
        thread.join(3)
    assert not thread.is_alive() and not errors
    assert sorted(calls) == ["A", "B"]
    assert published == []
    assert market._market_refreshing is False


@pytest.mark.parametrize("native", [False, True])
def test_retained_expiry_filter_projects_only_native_expiry_inputs(monkeypatch, native):
    now = pd.Timestamp("2026-10-03T10:00:00Z")
    frame = pd.DataFrame({
        "instrument": ["settled", "live", "ambiguous", "old"],
        "expiry": ["2026-10-03T08:00:00Z", "2026-10-03T12:00:00Z", "invalid", "2026-10-04"],
        "timestamp": ["2026-10-03T09:00:00Z"] * 3 + ["2026-10-01T09:00:00Z"],
        "payload": [1., 2., 3., 4.],
    }, index=[4, 4, 9, 10])
    if native:
        frame["source_expiry"] = ["2026-10-03T12:00:00Z", "2026-10-03T08:00:00Z", None, "invalid"]
    before = frame.copy(deep=True)
    add_dte = market.add_dte
    seen = []
    copy = pd.DataFrame.copy
    wide_copies = []

    def copy_once(value, *args, **kwargs):
        deep = args[0] if args else kwargs.get("deep", True)
        if "payload" in value and deep:
            wide_copies.append(len(value))
        return copy(value, *args, **kwargs)

    def compact_expiry(value, **kwargs):
        expected = ["expiry", "source_expiry"] if native else ["expiry"]
        assert value.columns.tolist() == expected, "DTE must not copy unrelated wide quote columns"
        seen.append(len(value))
        return add_dte(value, **kwargs)

    monkeypatch.setattr(market, "add_dte", compact_expiry)
    monkeypatch.setattr(pd.DataFrame, "copy", copy_once)
    result = market._unexpired_retained_market_chain(frame, now=now)
    assert result.instrument.tolist() == (["settled", "ambiguous"] if native else ["live", "ambiguous"])
    assert seen == [4]
    assert wide_copies == [2], "Apply both retention masks before copying the wide result"
    assert result.columns.tolist() == frame.columns.tolist()
    result.loc[:, "payload"] = 0.
    pd.testing.assert_frame_equal(frame, before, check_exact=True)


def test_raw_merge_materializes_tie_text_only_for_equal_identity_and_clock(monkeypatch) -> None:
    rows = pd.DataFrame([
        {"exchange": "okx", "underlying": "BTC", "instrument": instrument,
         "timestamp": timestamp, "mark_iv": iv}
        for instrument, timestamp, iv in [
            ("older", "2026-10-02T00:00:00Z", 40.),
            ("older", "2026-10-02T00:01:00Z", 41.),
            ("other", "2026-10-02T00:01:00Z", 42.),
            ("conflict", "2026-10-02T00:01:00Z", 43.),
            ("conflict", "2026-10-02T00:01:00Z", 44.),
        ]
    ])
    original = pd.DataFrame.astype
    def only_tied_rows(frame, dtype, *args, **kwargs):
        if dtype is str:
            assert len(frame) == 2
            assert set(frame.instrument) == {"conflict"}
        return original(frame, dtype, *args, **kwargs)
    monkeypatch.setattr(pd.DataFrame, "astype", only_tied_rows)
    monkeypatch.setattr(market, "annotate_chain_freshness", lambda frame: frame)
    result = market._merge_market_raw_frames(rows)
    reversed_result = market._merge_market_raw_frames(rows.iloc[::-1])
    pd.testing.assert_frame_equal(result, reversed_result)
    assert result.set_index("instrument").mark_iv.to_dict() == {"older": 41., "other": 42., "conflict": 44.}


@pytest.mark.parametrize("timestamp", ["2026-10-02T00:01Z", None])
def test_raw_merge_only_materializes_genuinely_conflicting_copies(monkeypatch, timestamp):
    rows = pd.DataFrame([
        {"exchange": "okx", "underlying": "BTC", "instrument": instrument,
         "timestamp": timestamp, "mark_iv": iv}
        for instrument, iv in [("duplicate", 40.), ("duplicate", 40.), ("conflict", 43.), ("conflict", 44.)]
    ])
    original = pd.DataFrame.itertuples
    materialized = []

    def only_conflicts(frame, *args, **kwargs):
        if "instrument" in frame and "mark_iv" in frame:
            assert frame.instrument.tolist() == ["conflict", "conflict"]
            materialized.append(len(frame))
        return original(frame, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "itertuples", only_conflicts)
    monkeypatch.setattr(market, "annotate_chain_freshness", lambda frame: frame)
    before = rows.copy(deep=True)
    result = market._merge_market_raw_frames(rows)
    reverse = market._merge_market_raw_frames(rows.iloc[::-1])
    pd.testing.assert_frame_equal(result, reverse, check_exact=True)
    pd.testing.assert_frame_equal(rows, before, check_exact=True)
    assert result.set_index("instrument").mark_iv.to_dict() == {"duplicate": 40., "conflict": 44.}
    assert materialized == [2, 2]


def test_raw_merge_tie_text_preserves_pandas_formatting_without_string_frame(monkeypatch) -> None:
    rows = pd.DataFrame({
        "exchange": ["okx"] * 8, "underlying": ["BTC"] * 8,
        "instrument": ["contract"] * 8, "timestamp": ["2026-10-02T00:01Z"] * 8,
        "mark_iv": [40., 41., 42., 43., 44., 45., 46., 47.],
        "fraction32": pd.Series([.1, .2, 1e-8, 1e8, 1e-30, 3.14, 0., -0.], dtype="float32"),
        "nullable32": pd.Series([.1, .2, 1e-8, 1e8, 1e-30, 3.14, 0., -0.], dtype="Float32"),
        "day": pd.to_datetime(["2026-10-02"] * 8),
        "clock": pd.date_range("2026-10-02", periods=8, freq="s", tz="UTC"),
        "duration": pd.to_timedelta(range(8), unit="d"),
        "category": pd.Categorical([.1, .2, .1, .2, .1, .2, .1, .2]).add_categories([""]),
        "native": pd.Series([20261030, 20261030., [1, 2], None, True, float("nan"), "", "a\x1fb"], dtype=object),
    })
    before = rows.copy(deep=True)
    original_sort = pd.DataFrame.sort_values
    original_astype = pd.DataFrame.astype
    seen = []

    def inspect_ties(frame, by, *args, **kwargs):
        if "_raw_tie_breaker" in frame:
            columns = sorted(column for column in frame if not column.startswith("_raw_"))
            expected = original_astype(frame[columns].fillna(""), str).agg("\x1f".join, axis=1)
            pd.testing.assert_series_equal(frame._raw_tie_breaker, expected, check_names=False)
            seen.append(len(frame))
        return original_sort(frame, by, *args, **kwargs)

    def refuse_string_matrix(frame, dtype, *args, **kwargs):
        assert dtype is not str, "RAW tie resolution must not allocate a full string DataFrame"
        return original_astype(frame, dtype, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "sort_values", inspect_ties)
    monkeypatch.setattr(pd.DataFrame, "astype", refuse_string_matrix)
    monkeypatch.setattr(market, "annotate_chain_freshness", lambda frame: frame)
    result = market._merge_market_raw_frames(rows)
    reversed_result = market._merge_market_raw_frames(rows.iloc[::-1])
    pd.testing.assert_frame_equal(result, reversed_result, check_exact=True)
    pd.testing.assert_frame_equal(rows, before, check_exact=True)
    assert seen == [8, 8]


def test_chain_cache_bounds_pairs_by_count_and_bytes_without_refreshing_market_time(monkeypatch) -> None:
    monkeypatch.setattr(market, "_chain_cache", {})
    monkeypatch.setattr(market, "_chain_cache_sizes", {}, raising=False)
    monkeypatch.setattr(market, "_CHAIN_CACHE_MAX_ENTRIES", 4, raising=False)
    monkeypatch.setattr(market, "_CHAIN_CACHE_MAX_BYTES", 10**6, raising=False)
    frame = pd.DataFrame({"instrument": ["observed"], "mark_iv": [40.]})
    raw = market.MarketSnapshot(frame, "RAW", ("okx",), updated_at="2026-10-02T00:00Z", generation_id="g")
    agg = market.MarketSnapshot(frame.copy(), "AGGREGATED", ("okx",), updated_at=raw.updated_at, generation_id="g", raw_snapshot=raw)
    venues = ("okx",)
    market._cache_chain_snapshots("BTC", venues, raw, agg)
    original_time = market._chain_cache[("BTC", venues, "RAW")][0]
    market._cache_chain_snapshots("ETH", venues, raw, agg)
    assert market._cached_chain_snapshot(("BTC", venues, "AGGREGATED"))[1] is agg
    assert market._chain_cache[("BTC", venues, "RAW")][0] == original_time
    market._cache_chain_snapshots("SOL", venues, raw, agg)
    assert {key[0] for key in market._chain_cache} == {"BTC", "SOL"}
    assert len(market._chain_cache) == 4
    one_pair_bytes = int(frame.memory_usage(index=True, deep=True).sum()) * 2
    monkeypatch.setattr(market, "_CHAIN_CACHE_MAX_BYTES", one_pair_bytes)
    market._cache_chain_snapshots("ETH", venues, raw, agg)
    assert {key[0] for key in market._chain_cache} == {"ETH"}
    assert sum(market._chain_cache_sizes.values()) == one_pair_bytes
    monkeypatch.setattr(market, "_CHAIN_CACHE_MAX_BYTES", one_pair_bytes - 1)
    market._cache_chain_snapshots("BTC", venues, raw, agg)
    assert not market._chain_cache and not market._chain_cache_sizes
    assert raw.chain is frame and agg.raw_snapshot is raw


class _OfflineConnector:
    def __init__(self, _: dict[str, str]) -> None:
        self.raw_events: list[object] = []

    def get_option_chain(self, _: str) -> pd.DataFrame:
        raise RuntimeError("venue temporarily unavailable")

    def get_trades(self, _: str) -> pd.DataFrame:
        raise RuntimeError("venue temporarily unavailable")


class _Repository:
    def write_raw(self, *_: object) -> None: pass
    def write_frame(self, *_: object) -> None: pass

    def latest_frame(self, layer: str, exchange: str, dataset: str) -> pd.DataFrame:
        assert layer == "normalized"
        assert exchange == "deribit"
        return _chain() if dataset == "option_chain" else _trades()


@pytest.mark.parametrize("field,value", [("price", -1.), ("price", float("inf")),
                                         ("price", -float("inf")), ("size", float("inf")),
                                         ("size", -float("inf"))])
def test_market_trade_boundary_rejects_invalid_factual_inputs(field, value):
    row = {"exchange": "deribit", "instrument": "BTC-30OCT26-60000-C", "underlying": "BTC",
           "timestamp": "2026-09-30T00:01Z", "price": .001, "size": -2.}
    valid = pd.DataFrame([row])
    assert len(market._usable_market_trades(valid)) == 1  # Native signed sizes stay factual.
    assert market._usable_market_trades(pd.DataFrame([{**row, field: value}])).empty


def test_persisted_catalog_preserves_native_settlement_through_api(monkeypatch):
    from app import api
    frame = pd.DataFrame([
        {"exchange": venue, "instrument": "BTC-30OCT26-100-C", "underlying": "BTC",
         "expiry": "2026-10-30", "source_expiry": settlement, "strike": 100., "option_type": "C"}
        for venue, settlement in (("deribit", "2026-10-30T08:00:00Z"),
                                  ("bybit", "2026-10-30T12:00:00Z"))
    ])
    before = frame.copy(deep=True)
    class Repository:
        def latest_frame(self, _layer, venue, _dataset):
            return frame.loc[frame.exchange.eq(venue)].copy()
    monkeypatch.setattr(market, "MarketRepository", Repository)
    snapshot = market._persisted_instrument_catalog(["deribit", "bybit"])
    monkeypatch.setattr(api, "load_instrument_catalog", lambda *_: snapshot)
    monkeypatch.setattr(api, "_require_session", lambda *_: ("test", ["deribit", "bybit"]))
    import json
    response = json.loads(api.instrument_catalog(None).body)
    assert {row["exchange"]: row.get("source_expiry") for row in response["instruments"]} == {
        "deribit": "2026-10-30T08:00:00Z", "bybit": "2026-10-30T12:00:00Z",
    }
    pd.testing.assert_frame_equal(frame, before)


def test_real_local_cache_keeps_chain_catalog_and_flow_available_during_outage(monkeypatch) -> None:
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setitem(market.CONNECTOR_TYPES, "deribit", _OfflineConnector)
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *_: None)
    market._chain_cache.clear()
    market._trade_cache.clear()
    market._trade_history_floor.clear()

    snapshot = market.load_chain("BTC", ["deribit"], "RAW", "system")
    trades = market.load_trades("BTC", ["deribit"], "system", chain=snapshot.chain)
    catalog = market.load_instrument_catalog(["deribit"], "system")

    assert snapshot.scope == "RAW · CACHE FALLBACK"
    assert snapshot.chain.instrument.tolist() == ["BTC-30AUG26-60000-C"]
    assert trades.instrument.tolist() == ["BTC-30AUG26-60000-C"]
    assert catalog.instruments.instrument.tolist() == ["BTC-30AUG26-60000-C"]
    assert catalog.quotes["BTC"] == 65000.0


def test_persisted_chain_is_returned_before_background_refresh(monkeypatch) -> None:
    scheduled: list[tuple[object, ...]] = []
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *args: scheduled.append(args))
    market._chain_cache.clear()

    snapshot = market.load_chain("BTC", ["deribit"], "RAW", "system")

    assert snapshot.scope == "RAW · CACHE FALLBACK"
    assert snapshot.chain.instrument.tolist() == ["BTC-30AUG26-60000-C"]
    assert len(scheduled) == 1


def test_memory_chain_stale_while_refresh_projects_contract_stale(monkeypatch) -> None:
    scheduled: list[tuple[object, ...]] = []
    observed_at = (pd.Timestamp.now(tz="UTC") - timedelta(seconds=121)).isoformat()
    retained = market.MarketSnapshot(
        _chain().assign(timestamp=observed_at),
        "RAW · LIVE",
        ("deribit",),
        (),
        market.DataState.LIVE,
        observed_at,
    )
    key = ("BTC", ("deribit",), "RAW")
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *args: scheduled.append(args))
    market._chain_cache.clear()
    market._chain_cache[key] = (monotonic() - market._CHAIN_CACHE_SECONDS - 1.0, retained)

    snapshot = market.load_chain("BTC", ["deribit"], "RAW", "system")
    payload = snapshot_metadata(snapshot, requested_sources=("deribit",))

    assert snapshot is retained
    assert len(scheduled) == 1
    assert payload["state"] == "LIVE"
    assert payload["sync_state"] == "STALE"
    assert payload["missing_reasons"] == ["stale_snapshot_retained"]


def test_persisted_aggregated_chain_normalizes_notional_columns(monkeypatch) -> None:
    class Repository:
        def latest_frame(self, layer: str, exchange: str, dataset: str) -> pd.DataFrame:
            assert layer == "normalized"
            assert exchange == "deribit"
            assert dataset == "option_chain"
            return _chain().assign(mark_iv=52.0, option_type="C").drop(columns=["oi_notional_usd", "volume_notional_usd"])

    monkeypatch.setattr(market, "MarketRepository", Repository)

    snapshot = market._persisted_chain_snapshot("BTC", ["deribit"], "AGGREGATED")

    assert snapshot is not None
    assert snapshot.chain.instrument.tolist() == ["BTC-2026-08-30-60000-C"]
    row = snapshot.chain.iloc[0]
    assert row.oi_notional_usd == 780000
    assert row.volume_notional_usd == 260000


def test_chain_cache_identity_is_independent_of_venue_order(monkeypatch) -> None:
    snapshot = market.MarketSnapshot(
        _chain(), "RAW · DERIBIT", ("deribit",), (), market.DataState.LIVE,
        "2026-08-06T10:00:00Z",
    )
    calls: list[tuple[str, ...]] = []

    def uncached(_symbol, exchanges, _mode, _session_id, live_timeout_seconds=10.0):
        calls.append(tuple(exchanges))
        return snapshot

    monkeypatch.setattr(market, "_load_chain_uncached", uncached)
    monkeypatch.setattr(market, "_persisted_chain_snapshot", lambda *_: None)
    market._chain_cache.clear()

    first = market.load_chain("BTC", ["OKX", "deribit", "okx"], "RAW", "system")
    second = market.load_chain("BTC", ["deribit", "okx"], "RAW", "system")

    assert first is second
    assert calls == [("deribit", "okx")]


def test_raw_refresh_atomically_publishes_the_aggregated_view(monkeypatch) -> None:
    chain = _chain().copy()
    chain["timestamp"] = pd.Timestamp.now(tz="UTC").isoformat()
    snapshot = market.MarketSnapshot(
        chain, "RAW · LIVE", ("deribit",), (), market.DataState.LIVE,
        chain.iloc[0]["timestamp"], generation_id="generation-1",
    )
    monkeypatch.setattr(market, "_load_chain_uncached", lambda *_args, **_kwargs: snapshot)
    aggregation_clocks = []
    def aggregate_at_market_clock(frame, *, now):
        aggregation_clocks.append(now)
        return frame.assign(exchange="AGGREGATED")
    monkeypatch.setattr(
        market,
        "aggregate_option_chain",
        aggregate_at_market_clock,
    )
    market._chain_cache.clear()

    raw = market.refresh_chain_snapshot("BTC", ["deribit"], "RAW", "system")

    aggregated = market._chain_cache[("BTC", ("deribit",), "AGGREGATED")][1]
    assert aggregated.scope.startswith("AGGREGATED · LIVE")
    assert not aggregated.chain.empty
    assert aggregated.exchanges == ("deribit",)
    assert aggregated.generation_id == raw.generation_id == "generation-1"
    assert aggregated.published_at == raw.published_at
    assert aggregated.updated_at == raw.updated_at
    assert aggregated.state is raw.state
    assert aggregation_clocks == [pd.Timestamp(raw.updated_at)]


def test_same_refresh_spot_fills_only_missing_venue_notional() -> None:
    chain = pd.DataFrame([
        {
            "exchange": "binance", "instrument": "BTC-30AUG26-60000-C", "underlying": "BTC",
            "underlying_price": None, "mark": 5.0, "open_interest": 2.0, "volume_24h": 3.0,
            "contract_multiplier": 1.0,
        },
        {
            "exchange": "deribit", "instrument": "BTC-30AUG26-60000-P", "underlying": "BTC",
            "underlying_price": 80_000.0, "mark": 0.01, "open_interest": 1.0, "volume_24h": 1.0,
            "contract_multiplier": 1.0,
        },
    ])

    enriched = market._enrich_missing_chain_spots(chain)
    binance = enriched.loc[enriched.exchange.eq("binance")].iloc[0]

    assert binance.underlying_price == 80_000.0
    assert binance.spot_source == "same_refresh_cross_venue_median"
    assert binance.oi_notional_usd == 160_000.0
    assert binance.volume_notional_usd == 240_000.0
    assert binance.premium_notional_usd == 15.0


def test_mixed_trade_schema_does_not_collapse_legacy_history() -> None:
    frame = pd.DataFrame([
        {"exchange": "deribit", "trade_id": None, "instrument": "BTC-A", "timestamp": "2026-08-06T10:00:00Z", "price": 1, "size": 1, "side": "BUY"},
        {"exchange": "deribit", "trade_id": None, "instrument": "BTC-B", "timestamp": "2026-08-06T10:01:00Z", "price": 2, "size": 1, "side": "SELL"},
        {"exchange": "deribit", "trade_id": "42", "instrument": "BTC-C", "timestamp": "2026-08-09T10:00:00Z", "price": 3, "size": 1, "side": "BUY"},
        {"exchange": "deribit", "trade_id": "42", "instrument": "BTC-C", "timestamp": "2026-08-09T10:00:00Z", "price": 3, "size": 1, "side": "BUY"},
    ])
    result = market._deduplicate_trades(frame)
    assert len(result) == 3
    assert set(result["instrument"]) == {"BTC-A", "BTC-B", "BTC-C"}


def test_filter_trade_window_does_not_invent_multiplier_for_stable_deribit_cache() -> None:
    frame = pd.DataFrame([
        {
            "exchange": "deribit",
            "instrument": "ETH_USDC-26SEP26-3000-C",
            "underlying": "ETH",
            "timestamp": "2026-08-06T10:00:00Z",
            "price": 12.5,
            "size": 2.0,
            "side": "BUY",
        }
    ])
    result = market._filter_trade_window(frame, "ETH", ["deribit"], None)

    assert result["price_currency"].tolist() == ["USD"]
    assert result["price_usd"].tolist() == [12.5]
    assert pd.isna(result.loc[0, "premium_usd"])
    known = market._filter_trade_window(frame.assign(contract_multiplier=.1), "ETH", ["deribit"], None)
    assert known.loc[0, "premium_usd"] == 2.5


def test_flow_refresh_without_rest_trade_venues_returns_canonical_empty_tape(monkeypatch) -> None:
    snapshot = market.MarketSnapshot(_chain(), "RAW", ("deribit",))
    monkeypatch.setattr(market, "refresh_chain_snapshot", lambda *_args, **_kwargs: snapshot)

    returned, trades = market.refresh_flow_snapshot(
        "BTC", ["deribit"], "collector", trade_exchanges=[]
    )

    assert returned is snapshot
    assert trades.empty
    assert set(market.empty_trades().columns).issubset(trades.columns)
    assert trades.attrs["fresh_exchanges"] == ()
    assert trades.attrs["checked_exchanges"] == ()


@pytest.mark.parametrize("stop_at", ["chain", "publication"])
def test_flow_refresh_stopping_between_phases_keeps_completed_chain_and_retained_tape(monkeypatch, stop_at):
    from types import SimpleNamespace

    registry = SimpleNamespace(stopping=False)
    chain = _chain()
    chain.attrs["fresh_exchanges"] = ("deribit",)
    snapshot = market.MarketSnapshot(chain, "RAW", ("deribit",))
    retained = (123., _trades())
    key = ("BTC", ("deribit",))
    cache = {key: retained}
    published = []
    monkeypatch.setattr(market, "CONNECTORS", registry)
    monkeypatch.setattr(market, "_trade_cache", cache)

    def completed_chain(*_args, **_kwargs):
        registry.stopping = stop_at == "chain"
        return snapshot

    def publish(_venues, frames):
        published.extend(frames)
        registry.stopping = True

    monkeypatch.setattr(market, "refresh_chain_snapshot", completed_chain)
    monkeypatch.setattr(market, "publish_market_chain_observations", publish)
    monkeypatch.setattr(market, "_refresh_trades_uncached", lambda *_args, **_kwargs: pytest.fail("new trade phase after stop"))
    returned, trades = market.refresh_flow_snapshot("BTC", ["deribit"], "collector", publish_chain_early=True)
    assert returned is snapshot
    assert published == ([] if stop_at == "chain" else [chain])
    assert trades.empty and set(market.empty_trades().columns).issubset(trades.columns)
    assert trades.attrs["fresh_exchanges"] == () and trades.attrs["checked_exchanges"] == ()
    assert cache[key] is retained and len(cache) == 1


def test_collector_publishes_fresh_chain_before_slow_trade_refresh(monkeypatch) -> None:
    events: list[str] = []
    chain = _chain()
    chain.attrs["fresh_exchanges"] = ("deribit",)
    snapshot = market.MarketSnapshot(chain, "RAW", ("deribit",))
    monkeypatch.setattr(market, "refresh_chain_snapshot", lambda *_args, **_kwargs: snapshot)
    monkeypatch.setattr(
        market, "publish_market_chain_observations",
        lambda *_args: events.append("chain"),
    )
    monkeypatch.setattr(
        market, "_refresh_trades_uncached",
        lambda *_args, **_kwargs: events.append("trades") or market.empty_trades(),
    )

    market.refresh_flow_snapshot(
        "BTC", ["deribit"], "collector", trade_exchanges=["deribit"], publish_chain_early=True,
    )

    assert events == ["chain", "trades"]


def test_collector_does_not_publish_retained_chain_as_fresh_early(monkeypatch) -> None:
    chain = _chain()
    chain.attrs["fresh_exchanges"] = ()
    snapshot = market.MarketSnapshot(chain, "RAW", ("deribit",))
    monkeypatch.setattr(market, "refresh_chain_snapshot", lambda *_args, **_kwargs: snapshot)
    monkeypatch.setattr(
        market, "publish_market_chain_observations",
        lambda *_args: pytest.fail("retained chain must not be published as fresh"),
    )

    market.refresh_flow_snapshot(
        "BTC", ["deribit"], "collector", trade_exchanges=[], publish_chain_early=True,
    )


def test_long_tail_chain_publishes_to_full_market_scope_before_trades(monkeypatch) -> None:
    chain = _chain()
    chain.attrs["fresh_exchanges"] = ("deribit",)
    snapshot = market.MarketSnapshot(chain, "RAW", ("deribit",))
    events: list[tuple[str, object]] = []
    monkeypatch.setattr(market, "refresh_chain_snapshot", lambda *_args, **_kwargs: snapshot)
    monkeypatch.setattr(
        market, "publish_market_chain_observations",
        lambda exchanges, _frames: events.append(("chain", exchanges)),
    )
    monkeypatch.setattr(
        market, "_refresh_trades_uncached",
        lambda *_args, **_kwargs: events.append(("trades", None)) or market.empty_trades(),
    )

    market.refresh_flow_snapshot(
        "DOGE", ["deribit"], "collector", trade_exchanges=["deribit"],
        publish_chain_early=True, publish_chain_exchanges=["deribit", "okx"],
    )

    assert events == [("chain", ["deribit", "okx"]), ("trades", None)]


def test_balanced_recent_trades_preserves_secondary_underlyings() -> None:
    btc = pd.DataFrame([
        {
            "underlying": "BTC",
            "instrument": f"BTC-{index}",
            "timestamp": pd.Timestamp("2026-08-12T22:00:00Z")
            - pd.Timedelta(index, unit="s"),
        }
        for index in range(100)
    ])
    secondary = pd.DataFrame([
        {
            "underlying": asset,
            "instrument": f"{asset}-1",
            "timestamp": "2026-08-12T21:00:00Z",
        }
        for asset in ("AVAX", "XRP", "DOGE", "HYPE")
    ])

    result = market.balanced_recent_trades(
        pd.concat([btc, secondary], ignore_index=True), 20, minimum_per_underlying=2
    )

    assert len(result) == 20
    assert {"BTC", "AVAX", "XRP", "DOGE", "HYPE"}.issubset(
        set(result["underlying"])
    )


def test_market_trade_cache_rejects_partial_venue_watermarks() -> None:
    partial = pd.DataFrame([
        {"exchange": "derive", "timestamp": "2026-08-14T18:01:00Z"},
        {"exchange": "okx", "timestamp": "2026-08-14T18:00:00Z"},
    ])

    assert market._usable_market_trades(partial).empty
    assert len(market._usable_market_trades(_trades())) == 1


@pytest.mark.parametrize("native_id", [False, True])
def test_full_market_publication_refreshes_existing_raw_venue_subsets(monkeypatch, native_id) -> None:
    class Repository:
        def write_frame(self, *_: object) -> None: pass

    monkeypatch.setattr(market, "MarketRepository", Repository)
    market._market_flow_cache.clear()
    trade = _trades().assign(trade_id="print" if native_id else None)
    market._market_flow_cache[("deribit",)] = (0.0, trade.assign(timestamp="2026-08-06T09:00:00Z"))
    fresh = pd.concat([
        trade.assign(timestamp="2026-08-06T10:00:00Z"),
        trade.assign(exchange="bybit", instrument="BTC-BYBIT", timestamp="2026-08-06T10:01:00Z"),
    ], ignore_index=True)

    market.publish_market_flow_observations(["deribit", "bybit"], fresh)

    subset = market._market_flow_cache[("deribit",)][1]
    assert set(subset["exchange"]) == {"deribit"}
    # A native id identifies a revised print; without it, 09:00 and 10:00
    # are distinct heuristic identities and must not be silently discarded.
    assert set(subset["timestamp"]) == ({"2026-08-06T10:00:00Z"} if native_id else
                                       {"2026-08-06T09:00:00Z", "2026-08-06T10:00:00Z"})


def test_market_chain_publication_keeps_rotating_long_tail_underlyings(monkeypatch) -> None:
    reads = []

    class Repository:
        def write_frame(self, *_: object) -> None: pass
        def latest_frame(self, *scope: object) -> pd.DataFrame:
            reads.append(scope)
            return pd.DataFrame()

    def comparable(frame: pd.DataFrame) -> pd.DataFrame:
        result = frame.copy()
        result["option_type"] = "C"
        result["bid_usd"] = result["bid"]
        result["ask_usd"] = result["ask"]
        result["mark_usd"] = result["mark"]
        result["last_usd"] = result["mark"]
        result["mark_iv"] = 0.5
        result["oi_notional_usd"] = result["open_interest"] * result["underlying_price"]
        result["volume_notional_usd"] = result["volume_24h"] * result["underlying_price"]
        return result

    monkeypatch.setattr(market, "MarketRepository", Repository)
    market._market_snapshot_cache.clear()
    observed_at = pd.Timestamp.now(tz="UTC")
    btc = comparable(_chain().assign(instrument="BTC-30AUG27-60000-C", timestamp=observed_at.isoformat(), expiry="2027-08-30"))
    avax = comparable(_chain().assign(
        instrument="AVAX-30AUG27-40-C", underlying="AVAX", strike=40,
        underlying_price=35, timestamp=(observed_at + timedelta(minutes=1)).isoformat(), expiry="2027-08-30",
    ))

    market._publish_market_chain_observations(["deribit"], [btc])
    market._publish_market_chain_observations(["deribit"], [avax])

    raw = market._market_snapshot_cache[(("deribit",), "RAW")][1].chain
    aggregated = market._market_snapshot_cache[(("deribit",), "AGGREGATED")][1].chain
    assert set(raw["underlying"]) == {"BTC", "AVAX"}
    assert set(aggregated["underlying"]) == {"BTC", "AVAX"}
    assert reads == [("derived", "all", "market_option_chain_raw")]


def test_market_chain_publication_persists_the_coherent_raw_and_aggregate(monkeypatch) -> None:
    class Repository:
        def write_frame(self, *_: object) -> None: pass

    persisted: list[tuple[str, set[str], tuple[str, ...]]] = []
    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(
        market,
        "persist_oi_volume_snapshots",
        lambda frame, *, mode, venues: persisted.append((mode, set(frame["underlying"]), tuple(venues))),
    )
    market._market_snapshot_cache.clear()
    chain = _chain().assign(
        instrument="BTC-30AUG27-60000-C", expiry="2027-08-30", option_type="C", mark_iv=50.0,
    )

    market._publish_market_chain_observations(["deribit"], [chain])

    expected = {
        ("RAW", frozenset({"BTC"}), ("deribit",)),
        ("AGGREGATED", frozenset({"BTC"}), ("deribit",)),
    }
    deadline = monotonic() + 1.0
    while not expected.issubset({(mode, frozenset(symbols), venues) for mode, symbols, venues in persisted}) and monotonic() < deadline:
        sleep(0.01)
    assert {(mode, frozenset(symbols), venues) for mode, symbols, venues in persisted}.issuperset(expected)


@pytest.mark.parametrize("path", ["publication", "cold_read"])
def test_market_publication_releases_consumed_baseline_before_snapshot_write(monkeypatch, path):
    from types import SimpleNamespace

    retained_refs = {}
    now = pd.Timestamp.now(tz="UTC").isoformat()
    fresh = _chain().assign(expiry="2030-01-01", timestamp=now, mark_iv=50.0)

    def persisted(*_):
        frame = fresh.assign(exchange="okx", instrument="BTC-20300101-60000-C")
        retained_refs["persisted"] = weakref.ref(frame)
        return frame

    unexpired = market._unexpired_retained_market_chain

    def baseline(frame):
        result = unexpired(frame)
        retained_refs["baseline"] = weakref.ref(result)
        return result

    def publish(_repository, _venues, frame, **metadata):
        assert all(reference() is None for reference in retained_refs.values())
        assert set(frame.exchange) == {"deribit", "okx"}
        assert metadata["fresh_venues"] == ("deribit",)
        assert metadata["retained_venues"] == ("okx",)
        assert set(frame.mark_iv) == {50.0}
        snapshot = SimpleNamespace(chain=frame, exchanges=("deribit", "okx"))
        return snapshot, snapshot

    monkeypatch.setattr(market, "_market_snapshot_cache", {})
    monkeypatch.setattr(market, "_persisted_market_raw_frame", persisted)
    monkeypatch.setattr(market, "_unexpired_retained_market_chain", baseline)
    monkeypatch.setattr(market, "_publish_market_chain_snapshots", publish)
    monkeypatch.setattr(market, "_catalog_venues_by_asset", lambda *_: {"BTC": ["deribit", "okx"]})
    monkeypatch.setattr(market, "_recent_multi_asset_frames", lambda *_args, **_kwargs: fresh)
    if path == "publication":
        result = market._publish_market_chain_observations(["deribit", "okx"], [fresh])
    else:
        result = market.load_market_chain_snapshot(["deribit", "okx"], "RAW", "test")
    assert len(result.chain) == 2
    assert len(fresh) == 1


def test_market_snapshot_releases_preindex_dte_copy_before_aggregation(monkeypatch):
    refs = []
    add_dte = market.add_dte
    derive = market.derive_aggregated_chain_snapshot

    def dated(frame, **kwargs):
        result = add_dte(frame, **kwargs)
        refs.append(weakref.ref(result))
        return result

    def aggregate(snapshot):
        assert refs[0]() is None, "The pre-reset DTE copy has no remaining consumer"
        assert snapshot.chain.index.equals(pd.RangeIndex(1))
        assert snapshot.chain.mark_iv.iloc[0] == 50.0
        return derive(snapshot)

    class Repository:
        def write_frame(self, *_): pass

    monkeypatch.setattr(market, "add_dte", dated)
    monkeypatch.setattr(market, "derive_aggregated_chain_snapshot", aggregate)
    monkeypatch.setattr(market, "persist_oi_volume_snapshots", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(market, "_market_snapshot_cache", {})
    chain = _chain().assign(expiry="2030-01-01", option_type="C", mark_iv=50.0)
    chain.index = [42]
    raw, aggregate = market._publish_market_chain_snapshots(
        Repository(), ("deribit",), chain,
        fresh_venues=("deribit",), retained_venues=(), cache_label="LIVE",
    )
    assert len(raw.chain) == len(aggregate.chain) == 1
    assert chain.index.tolist() == [42]


def test_partial_chain_publication_attempts_per_ticker_oi_history(monkeypatch) -> None:
    class Repository:
        def write_frame(self, *_: object) -> None: pass

    persisted: list[str] = []
    monkeypatch.setattr(market, "persist_oi_volume_snapshots", lambda _frame, *, mode, venues: persisted.append(mode))
    chain = _chain().assign(instrument="BTC-30AUG27-60000-C", expiry="2027-08-30", option_type="C", mark_iv=50.0)

    market._publish_market_chain_snapshots(
        Repository(), ("deribit", "okx"), chain,
        fresh_venues=("deribit",), retained_venues=("okx",), cache_label="LIVE",
    )

    deadline = monotonic() + 1.0
    while not {"RAW", "AGGREGATED"}.issubset(persisted) and monotonic() < deadline:
        sleep(0.01)
    assert {"RAW", "AGGREGATED"}.issubset(persisted)


def test_sparse_cold_chain_keeps_unknown_usd_fields_without_crashing(monkeypatch) -> None:
    class Repository:
        def write_frame(self, *_: object) -> None: pass

    monkeypatch.setattr(market, "persist_oi_volume_snapshots", lambda *_args, **_kwargs: None)
    sparse = _chain().assign(expiry="2027-08-30", option_type="C", mark_iv=50.0).drop(
        columns=["ask_usd", "bid_usd", "last_usd", "oi_notional_usd", "volume_notional_usd"]
    )

    raw, aggregate = market._publish_market_chain_snapshots(
        Repository(), ("deribit",), sparse,
        fresh_venues=("deribit",), retained_venues=(), cache_label="LIVE",
    )

    assert len(raw.chain) == len(aggregate.chain) == 1
    assert pd.isna(raw.chain.iloc[0]["ask_usd"])
    assert pd.isna(aggregate.chain.iloc[0]["ask_usd"])
    assert pd.isna(aggregate.chain.iloc[0]["oi_notional_usd"])


def test_history_writer_keeps_one_active_one_pending_and_waits_without_loss(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, Semaphore, Thread

    entered, release, second_submitted, third_finished = (Event() for _ in range(4))
    third_waiting = Event()
    persisted, submitted, failures = [], [], []
    executor = ThreadPoolExecutor(max_workers=1)

    class MeasuredExecutor:
        def submit(self, work):
            submitted.append(work)
            if len(submitted) == 2:
                second_submitted.set()
            return executor.submit(work)

    class Repository:
        def write_frame(self, *_): pass

    class MeasuredSlots(Semaphore):
        calls = 0

        def acquire(self, *args, **kwargs):
            self.calls += 1
            if self.calls == 3:
                third_waiting.set()
            return super().acquire(*args, **kwargs)

    def persist(frame, *, mode, venues):
        entered.set()
        assert release.wait(3)
        persisted.append((int(frame.strike.iloc[0]), mode))

    monkeypatch.setattr(market, "_history_persist_executor", MeasuredExecutor())
    monkeypatch.setattr(market, "_history_persist_slots", MeasuredSlots(2), raising=False)
    monkeypatch.setattr(market, "_history_persist_jobs", {}, raising=False)
    monkeypatch.setattr(market, "_market_snapshot_cache", {})
    monkeypatch.setattr(market, "persist_oi_volume_snapshots", persist)

    def publish(index):
        try:
            market._publish_market_chain_snapshots(
                Repository(), ("deribit",), _chain().assign(
                    instrument=f"BTC-30AUG27-{60000 + index}-C", strike=60000 + index,
                    option_type="C", expiry="2027-08-30", mark_iv=50.),
                fresh_venues=("deribit",), retained_venues=(), cache_label="LIVE")
        except BaseException as error:
            failures.append(error)
        finally:
            if index == 2:
                third_finished.set()

    threads = [Thread(target=publish, args=(index,)) for index in range(3)]
    try:
        threads[0].start()
        assert entered.wait(1)
        threads[1].start()
        assert second_submitted.wait(1)
        threads[2].start()
        assert third_waiting.wait(1), "Third producer reached the full history slot"
        assert not third_finished.wait(.1), "Third producer must wait, not queue another snapshot"
        assert len(submitted) == 2
        status = market.history_persistence_status()
        assert (status["active"], status["queued"], status["waiting_producers"]) == (1, 1, 1)
        assert status["referenced_frame_bytes_estimate"] > 0
        assert status["oldest_age_seconds"] >= .1
    finally:
        release.set()
        for thread in threads:
            if thread.ident is not None:
                thread.join(3)
        executor.shutdown(wait=True)
    assert not failures
    assert set(persisted) == {(60000 + index, mode) for index in range(3) for mode in ("RAW", "AGGREGATED")}
    assert market.history_persistence_status()["referenced_frame_bytes_estimate"] == 0


def test_history_submit_failure_releases_its_slot(monkeypatch):
    from threading import Semaphore

    class Executor:
        def submit(self, _work):
            raise RuntimeError("executor stopped")

    class Repository:
        def write_frame(self, *_): pass

    slots = Semaphore(2)
    monkeypatch.setattr(market, "_history_persist_slots", slots)
    monkeypatch.setattr(market, "_history_persist_jobs", {}, raising=False)
    monkeypatch.setattr(market, "_history_persist_executor", Executor())
    monkeypatch.setattr(market, "_market_snapshot_cache", {})
    with pytest.raises(RuntimeError, match="executor stopped"):
        market._publish_market_chain_snapshots(
            Repository(), ("deribit",), _chain(),
            fresh_venues=("deribit",), retained_venues=(), cache_label="LIVE")
    assert slots.acquire(blocking=False) and slots.acquire(blocking=False)
    assert not slots.acquire(blocking=False)
    assert market.history_persistence_status()["referenced_frame_bytes_estimate"] == 0


def test_history_worker_failure_releases_telemetry_and_slot(monkeypatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Semaphore

    class Repository:
        def write_frame(self, *_): pass

    def unavailable(*_args, **_kwargs):
        assert market.history_persistence_status()["active"] == 1
        raise OSError("isolated history write failure")

    slots = Semaphore(2)
    monkeypatch.setattr(market, "_history_persist_slots", slots)
    monkeypatch.setattr(market, "_history_persist_jobs", {})
    monkeypatch.setattr(market, "_market_snapshot_cache", {})
    monkeypatch.setattr(market, "persist_oi_volume_snapshots", unavailable)
    with ThreadPoolExecutor(max_workers=1) as executor:
        monkeypatch.setattr(market, "_history_persist_executor", executor)
        market._publish_market_chain_snapshots(
            Repository(), ("deribit",), _chain(),
            fresh_venues=("deribit",), retained_venues=(), cache_label="LIVE")
    status = market.history_persistence_status()
    assert (status["active"], status["queued"], status["waiting_producers"]) == (0, 0, 0)
    assert status["referenced_frame_bytes_estimate"] == status["oldest_age_seconds"] == 0
    assert slots.acquire(blocking=False) and slots.acquire(blocking=False)


def _market_chain_fixture_dates() -> tuple[str, str, str, str]:
    now = pd.Timestamp.now(tz="UTC").floor("min")
    expiry = now + pd.Timedelta(days=90)
    return (
        (now - pd.Timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        expiry.date().isoformat(),
        expiry.strftime("%d%b%y").upper(),
    )


def test_market_chain_publication_restores_persisted_raw_before_partial_refresh(monkeypatch) -> None:
    retained_at, current_at, expiry, term = _market_chain_fixture_dates()
    persisted = pd.concat([
        _chain().assign(instrument=f"BTC-{term}-60000-C", timestamp=retained_at, mark_iv=50.0, option_type="C", expiry=expiry),
        _chain().assign(
            exchange="okx", instrument=f"ETH-{term}-3000-C", underlying="ETH", strike=3000,
            underlying_price=2500, timestamp=retained_at, mark_iv=50.0, option_type="C", expiry=expiry,
        ),
    ], ignore_index=True)

    class Repository:
        def latest_frame(self, _layer: str, _exchange: str, dataset: str) -> pd.DataFrame:
            return persisted.copy() if dataset == "market_option_chain_raw" else pd.DataFrame()
        def write_frame(self, *_: object) -> None: pass

    monkeypatch.setattr(market, "MarketRepository", Repository)
    market._market_snapshot_cache.clear()
    avax = _chain().assign(
        instrument=f"AVAX-{term}-40-C", underlying="AVAX", strike=40,
        underlying_price=35, timestamp=current_at, mark_iv=50.0, option_type="C", expiry=expiry,
    )

    market._publish_market_chain_observations(["deribit", "okx"], [avax])

    raw = market._market_snapshot_cache[(("deribit", "okx"), "RAW")][1]
    assert set(raw.chain["underlying"]) == {"BTC", "ETH", "AVAX"}
    assert raw.retained_venues == ("okx",)
    assert raw.fresh_venues == ("deribit",)
    metadata = snapshot_metadata(raw)
    assert metadata["sync_state"] == "PARTIAL"
    assert metadata["requested_venues"] == ["deribit", "okx"]
    assert metadata["fresh_venues"] == ["deribit"]
    assert metadata["retained_venues"] == ["okx"]
    assert metadata["generation_id"]
    assert metadata["published_at"]


def test_market_chain_publication_does_not_mark_retained_rows_fresh(monkeypatch) -> None:
    now = pd.Timestamp.now(tz="UTC")
    old = _chain().assign(
        exchange="okx", instrument="BTC-30AUG27-60000-C", expiry="2027-08-30",
        timestamp=(now - pd.Timedelta(minutes=5)).isoformat(), mark_iv=50.0,
    )
    class Repository:
        def latest_frame(self, _layer, _exchange, dataset):
            return old.copy() if dataset == "market_option_chain_raw" else pd.DataFrame()
        def write_frame(self, *_: object) -> None: pass

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "persist_oi_volume_snapshots", lambda *_args, **_kwargs: None)
    market._market_snapshot_cache.clear()
    fresh = _chain().assign(expiry="2027-08-30", timestamp=now.isoformat())
    retained = old.assign(open_interest=999, timestamp=now.isoformat())
    mixed = pd.concat([fresh, retained], ignore_index=True)
    mixed.attrs["fresh_exchanges"] = ("deribit",)

    result = market._publish_market_chain_observations(["deribit", "okx"], [mixed])

    assert result is not None
    assert result.fresh_venues == ("deribit",)
    assert result.retained_venues == ("okx",)
    assert result.chain.loc[result.chain.exchange.eq("okx"), "open_interest"].tolist() == [12]


def test_market_chain_aggregate_restart_derives_from_raw_and_reports_missing_venue(monkeypatch) -> None:
    retained_at, _, expiry, term = _market_chain_fixture_dates()
    persisted = _chain().assign(instrument=f"BTC-{term}-60000-C", timestamp=retained_at, mark_iv=50.0, option_type="C", expiry=expiry)
    reads: list[str] = []

    class Repository:
        def latest_frame(self, _layer: str, _exchange: str, dataset: str) -> pd.DataFrame:
            reads.append(dataset)
            if dataset == "market_option_chain_aggregated":
                raise AssertionError("aggregated alias must not be restored directly")
            return persisted.copy() if dataset == "market_option_chain_raw" else pd.DataFrame()
        def write_frame(self, *_: object) -> None: pass

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_catalog_venues_by_asset", lambda *_: {})
    monkeypatch.setattr(market, "_recent_multi_asset_frames", lambda *_args, **_kwargs: pd.DataFrame())
    market._market_snapshot_cache.clear()

    snapshot = market.load_market_chain_snapshot(["deribit", "okx"], "AGGREGATED", "system")
    payload = snapshot_metadata(snapshot, requested_sources=("deribit", "okx"))

    assert "market_option_chain_aggregated" not in reads
    assert snapshot.chain["exchange"].eq("aggregated").all()
    assert snapshot.retained_venues == ("deribit",)
    assert snapshot.failed_venues == ("okx",)
    assert payload["sync_state"] == "PARTIAL"
    assert payload["sources_complete"] is False


def test_bounded_market_chain_rebuild_does_not_reduce_raw_lkg(monkeypatch) -> None:
    retained_at, current_at, expiry, term = _market_chain_fixture_dates()
    baseline = pd.concat([
        _chain().assign(instrument=f"BTC-{term}-60000-C", timestamp=retained_at, mark_iv=50.0, option_type="C", expiry=expiry),
        _chain().assign(
            instrument=f"ETH-{term}-3000-C", underlying="ETH", strike=3000,
            underlying_price=2500, timestamp=retained_at, mark_iv=50.0, option_type="C", expiry=expiry,
        ),
    ], ignore_index=True)

    class Repository:
        def latest_frame(self, *_: object) -> pd.DataFrame: return pd.DataFrame()
        def write_frame(self, *_: object) -> None: pass

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_catalog_venues_by_asset", lambda *_: {})
    monkeypatch.setattr(
        market, "_recent_multi_asset_frames",
        lambda *_args, **_kwargs: _chain().assign(instrument=f"BTC-{term}-60000-C", timestamp=current_at, mark_iv=50.0, option_type="C", expiry=expiry),
    )
    market._market_snapshot_cache.clear()
    market._market_snapshot_cache[(("deribit",), "RAW")] = (
        market.monotonic() - market._MARKET_SNAPSHOT_CACHE_SECONDS - 1,
        market.MarketSnapshot(baseline, "RAW", ("deribit",)),
    )

    snapshot = market.load_market_chain_snapshot(["deribit"], "RAW", "system")

    assert set(snapshot.chain["underlying"]) == {"BTC", "ETH"}
    assert len(snapshot.chain) == 2
    assert snapshot.chain.loc[snapshot.chain["underlying"].eq("BTC"), "timestamp"].item() == current_at


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
def test_running_writer_owns_market_generation_even_after_view_ttl(monkeypatch, mode):
    from app.services.collector import MARKET_COLLECTOR
    observed = "2026-10-05T01:00:00Z"
    published = market.MarketSnapshot(_chain(), mode, ("deribit",), updated_at=observed,
                                      generation_id="collector-generation")
    monkeypatch.setattr(market, "_market_snapshot_cache", {
        (("deribit",), mode): (market.monotonic() - 600, published)
    })
    monkeypatch.setattr(MARKET_COLLECTOR, "status", lambda: {"running": True, "writer": True, "venues": ["deribit"]})
    monkeypatch.setitem(market._market_snapshot_cache, (("deribit",), "RAW"), (
        market.monotonic() - 600, published,
    ))
    monkeypatch.setattr(market, "MarketRepository", lambda: pytest.fail("A screen must not rebuild the collected portfolio"))
    assert market.load_market_chain_snapshot(["deribit"], mode, "screen") is published
    assert published.updated_at == observed
    assert published.generation_id == "collector-generation"


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
@pytest.mark.parametrize("stage", ["catalog", "state_read"])
def test_market_restart_reuses_writer_published_during_local_restore(monkeypatch, mode, stage):
    from app.services.collector import MARKET_COLLECTOR
    now = pd.Timestamp.now(tz="UTC")
    retained = _chain().assign(timestamp=(now-pd.Timedelta(minutes=20)).isoformat(), expiry="2027-08-30")
    current = market.MarketSnapshot(retained.assign(timestamp=now.isoformat()), mode, ("deribit",),
                                   updated_at=now.isoformat(), generation_id="writer-current")
    monkeypatch.setattr(market, "_market_snapshot_cache", {})
    ready = [False]
    monkeypatch.setattr(MARKET_COLLECTOR, "status", lambda: {"running": ready[0], "writer": ready[0], "venues": ["deribit"]})
    class Repository:
        def latest_frame(self, *_): return retained
    monkeypatch.setattr(market, "MarketRepository", Repository)
    def publish():
        ready[0] = True
        for selected in ("RAW", "AGGREGATED"):
            market._market_snapshot_cache[(("deribit",), selected)] = (market.monotonic(), current)
    def catalog(*_):
        if stage == "catalog": publish()
        return {"BTC": ["deribit"]}
    def read(*_, **__):
        if stage == "catalog": pytest.fail("The writer already published; do not decode the SQLite universe again")
        publish()
        return retained
    monkeypatch.setattr(market, "_catalog_venues_by_asset", catalog)
    monkeypatch.setattr(market, "_recent_multi_asset_frames", read)
    monkeypatch.setattr(market, "_publish_market_chain_snapshots", lambda *_args, **_kwargs: pytest.fail("Restore must not overwrite a newer writer generation"))
    assert market.load_market_chain_snapshot(["deribit"], mode, "screen") is current
    assert current.generation_id == "writer-current"


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
def test_screen_waits_for_first_collector_generation_without_rebuilding_it(monkeypatch, mode):
    from app.services.collector import MARKET_COLLECTOR
    monkeypatch.setattr(market, "_market_snapshot_cache", {})
    monkeypatch.setattr(MARKET_COLLECTOR, "status", lambda: {"running": True, "writer": True, "venues": ["deribit"]})
    monkeypatch.setattr(market, "MarketRepository", lambda: pytest.fail("The collector owns cold restoration"))
    pending = market.load_market_chain_snapshot(["deribit"], mode, "screen")
    assert pending.chain.empty and pending.state is market.DataState.SYNCHRONIZING
    assert pending.requested_venues == ("deribit",)
    assert pending.updated_at == "" and pending.generation_id == ""


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
def test_market_source_selection_tracks_parent_without_rewriting_global_state(monkeypatch, mode):
    from app.services.collector import MARKET_COLLECTOR
    observed = "2026-10-05T18:00:00Z"
    frame = pd.concat([_chain().assign(exchange="deribit"), _chain().assign(exchange="bybit")], ignore_index=True)
    frame = frame.assign(timestamp=observed, expiry="2026-11-04T08:00:00Z", option_type="C", mark_iv=50.)
    source = market.MarketSnapshot(frame, "RAW", ("bybit", "deribit"), updated_at=observed,
                                   fresh_venues=("bybit", "deribit"), generation_id="first")
    key = (("bybit", "deribit"), "RAW")
    monkeypatch.setattr(market, "_market_snapshot_cache", {key: (market.monotonic(), source)})
    monkeypatch.setattr(MARKET_COLLECTOR, "status", lambda: {"running": True, "writer": True, "venues": ["bybit", "deribit"]})
    monkeypatch.setattr(market, "MarketRepository", lambda: pytest.fail("A source selector must not rewrite global storage"))
    selected = market.load_market_chain_snapshot(["bybit"], mode, "screen")
    assert selected.exchanges == ("bybit",)
    assert selected.generation_id == "first"
    assert market._market_snapshot_cache[key][1] is source
    assert len(source.chain) == 2
    assert market.load_market_chain_snapshot(["bybit"], mode, "screen") is selected
    newer = market.MarketSnapshot(frame.assign(mark_iv=75), "RAW", source.exchanges,
                                   updated_at=observed, fresh_venues=source.fresh_venues, generation_id="second")
    market._market_snapshot_cache[key] = (market.monotonic(), newer)
    updated = market.load_market_chain_snapshot(["bybit"], mode, "screen")
    assert updated.generation_id == "second"
    assert updated.chain.mark_iv.iloc[0] == 75


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
@pytest.mark.parametrize("selection", [["deribit"], ["bybit", "deribit"]])
def test_symbol_screen_uses_new_global_collector_generation(monkeypatch, mode, selection):
    from app.services.collector import MARKET_COLLECTOR
    frame = pd.concat([_chain().assign(exchange="deribit"), _chain().assign(exchange="bybit"),
                       _chain().assign(exchange="bybit", underlying="ETH")], ignore_index=True)
    frame = frame.assign(timestamp="2026-10-05T18:01:00Z", expiry="2026-11-04T08:00:00Z", option_type="C", mark_iv=75.)
    venues = ("bybit", "deribit")
    source = market.MarketSnapshot(frame, "RAW", venues, updated_at="2026-10-05T18:01:00Z",
                                   fresh_venues=venues, generation_id="global-current")
    old = market.MarketSnapshot(frame.loc[frame.underlying.eq("BTC")].assign(mark_iv=50.), "RAW", venues,
                                updated_at="2026-10-05T18:00:00Z", generation_id="symbol-old")
    monkeypatch.setattr(market, "_market_snapshot_cache", {(venues, "RAW"): (market.monotonic(), source)})
    monkeypatch.setattr(market, "_chain_cache", {("BTC", venues, "RAW"): (market.monotonic(), old)})
    monkeypatch.setattr(market, "_chain_cache_sizes", {})
    monkeypatch.setattr(MARKET_COLLECTOR, "status", lambda: {"running": True, "writer": True, "venues": list(venues)})
    monkeypatch.setattr(market, "MarketRepository", lambda: pytest.fail("No per-screen disk restore"))
    selected = market.load_chain("BTC", selection, mode, "screen")
    assert selected.generation_id == "global-current"
    assert set(selected.chain.underlying) == {"BTC"} and set(selected.chain.mark_iv) == {75.}
    assert set(selected.exchanges) == set(selection)
    assert market.load_chain("BTC", selection, mode, "screen") is selected
    assert len(source.chain) == 3 and old.chain.mark_iv.eq(50.).all()


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
def test_symbol_selection_reuses_collector_and_never_schedules_duplicate_refresh(monkeypatch, mode):
    from app.services.collector import MARKET_COLLECTOR
    observed = "2026-10-05T18:00:00Z"
    frame = pd.concat([_chain().assign(exchange="deribit"), _chain().assign(exchange="bybit")], ignore_index=True)
    frame = frame.assign(timestamp=observed, expiry="2026-11-04T08:00:00Z", option_type="C", mark_iv=50.)
    source = market.MarketSnapshot(frame, "RAW", ("bybit", "deribit"), updated_at=observed,
                                   fresh_venues=("bybit", "deribit"), generation_id="first")
    key = ("BTC", ("bybit", "deribit"), "RAW")
    monkeypatch.setattr(market, "_market_snapshot_cache", {})
    monkeypatch.setattr(market, "_chain_cache", {key: (market.monotonic() - 600, source)})
    monkeypatch.setattr(market, "_chain_cache_sizes", {})
    monkeypatch.setattr(MARKET_COLLECTOR, "status", lambda: {"running": True, "writer": True, "venues": ["bybit", "deribit"]})
    monkeypatch.setattr(market, "MarketRepository", lambda: pytest.fail("A symbol view must not rewrite collected state"))
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *_: pytest.fail("A symbol view must not start another collector"))
    selected = market.load_chain("BTC", ["bybit"], mode, "screen")
    assert selected.exchanges == ("bybit",) and selected.generation_id == "first"
    assert pd.Timestamp(selected.updated_at) == pd.Timestamp(observed) and len(selected.chain) == 1
    assert market.load_chain("BTC", ["bybit"], mode, "screen") is selected
    assert market._chain_cache[key][1] is source and len(source.chain) == 2
    newer = market.MarketSnapshot(frame.assign(mark_iv=75), "RAW", source.exchanges,
                                   updated_at=observed, fresh_venues=source.fresh_venues, generation_id="second")
    market._chain_cache[key] = (market.monotonic(), newer)
    updated = market.load_chain("BTC", ["bybit"], mode, "screen")
    assert updated.generation_id == "second" and updated.chain.mark_iv.iloc[0] == 75


@pytest.mark.parametrize("running", [False, True])
@pytest.mark.parametrize("allow_owned", [False, True])
def test_chain_background_refresh_does_not_compete_with_collector_startup(monkeypatch, running, allow_owned):
    from app.services.collector import MARKET_COLLECTOR
    started = []
    class Thread:
        def __init__(self, **kwargs):
            self.name = kwargs["name"]
        def start(self):
            started.append(self.name)
    monkeypatch.setattr(market, "Thread", Thread)
    monkeypatch.setattr(market, "_chain_refreshing", set())
    monkeypatch.setattr(MARKET_COLLECTOR, "status", lambda: {
        "running": running, "writer": True, "symbols": ["BTC"], "venues": ["bybit", "deribit"],
    })
    market._schedule_chain_refresh(("BTC", ("bybit",), "RAW"), "BTC", ["bybit"], "RAW", "screen", allow_owned=allow_owned)
    assert len(started) == (0 if running and not allow_owned else 1)


@pytest.mark.parametrize("age", [10, 60])
def test_vi_requests_only_stale_retained_quotes_without_blocking(monkeypatch, age):
    observed = (pd.Timestamp.now(tz="UTC") - timedelta(seconds=age)).isoformat()
    snapshot = market.MarketSnapshot(_chain(), "RAW", ("deribit",), updated_at=observed)
    monkeypatch.setattr(market, "_collector_market_snapshot", lambda *_args, **_kwargs: snapshot)
    monkeypatch.setattr(market, "_persisted_chain_snapshot", lambda *_args, **_kwargs: None)
    scheduled = []
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *args, **kwargs: scheduled.append((args, kwargs)))
    assert market.load_chain("BTC", ["deribit"], "RAW", "system", refresh_retained=True) is snapshot
    assert len(scheduled) == (1 if age > 30 else 0)
    if scheduled:
        assert scheduled[0][1] == {"allow_owned": True}
    assert snapshot.updated_at == observed


@pytest.mark.parametrize("age", [10, 60, None])
@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
def test_async_chain_revalidation_never_reads_disk_or_changes_the_market_clock(monkeypatch, age, mode):
    observed = "" if age is None else (pd.Timestamp.now(tz="UTC") - timedelta(seconds=age)).isoformat()
    published = market.MarketSnapshot(_chain(), mode, ("deribit",), updated_at=observed, generation_id="retained")
    monkeypatch.setattr(market, "_collector_market_snapshot", lambda *_args, **_kwargs: published)
    monkeypatch.setattr(market, "_persisted_chain_snapshot", lambda *_args, **_kwargs: pytest.fail("No disk rescan on the async path"))
    scheduled = []
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *args, **kwargs: scheduled.append((args, kwargs)))
    assert market.load_chain("btc", ["DERIBIT"], mode, "vi", revalidate_async=True) is published
    assert len(scheduled) == (0 if age == 10 else 1)
    if scheduled:
        assert scheduled[0][0][1:] == ("BTC", ["deribit"], mode, "vi")
        assert scheduled[0][1] == {"allow_owned": True}
    assert published.updated_at == observed and published.generation_id == "retained"


@pytest.mark.parametrize("age", [10, 180, None])
@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
def test_vi_revalidates_just_restored_memory_by_market_age_not_cache_age(monkeypatch, age, mode):
    observed = "" if age is None else (pd.Timestamp.now(tz="UTC") - timedelta(seconds=age)).isoformat()
    restored = market.MarketSnapshot(_chain(), mode, ("deribit",), updated_at=observed, generation_id="restored")
    key = ("BTC", ("deribit",), mode)
    monkeypatch.setattr(market, "_collector_market_snapshot", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(market, "_cached_chain_snapshot", lambda _: (market.monotonic(), restored))
    monkeypatch.setattr(market, "_persisted_chain_snapshot", lambda *_args, **_kwargs: pytest.fail("No disk rescan"))
    scheduled = []
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *args, **kwargs: scheduled.append((args, kwargs)))
    assert market.load_chain("BTC", ["deribit"], mode, "vi", revalidate_async=True) is restored
    assert len(scheduled) == (0 if age == 10 else 1)
    if scheduled:
        assert scheduled[0] == ((key, "BTC", ["deribit"], mode, "vi"), {"allow_owned": True})
    assert restored.updated_at == observed and restored.generation_id == "restored"


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
def test_cold_vi_restore_requests_one_owned_refresh(monkeypatch, mode):
    restored = market.MarketSnapshot(_chain(), "RAW", ("deribit",), updated_at="2026-08-01T00:00Z")
    aggregated = market.MarketSnapshot(restored.chain, "AGGREGATED", restored.exchanges, updated_at=restored.updated_at)
    monkeypatch.setattr(market, "_collector_market_snapshot", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(market, "_cached_chain_snapshot", lambda _: None)
    monkeypatch.setattr(market, "_persisted_chain_snapshot", lambda *_args, **_kwargs: restored)
    monkeypatch.setattr(market, "derive_aggregated_chain_snapshot", lambda _: aggregated)
    monkeypatch.setattr(market, "_cache_chain_snapshots", lambda *_: None)
    scheduled = []
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *args, **kwargs: scheduled.append((args, kwargs)))
    result = market.load_chain("BTC", ["deribit"], mode, "vi", revalidate_async=True)
    assert result is (restored if mode == "RAW" else aggregated)
    assert len(scheduled) == 1 and scheduled[0][1] == {"allow_owned": True}
    assert result.updated_at == restored.updated_at


def test_async_chain_revalidation_shares_one_flight_and_retries_after_failure(monkeypatch):
    from app.services.collector import MARKET_COLLECTOR
    observed = (pd.Timestamp.now(tz="UTC") - timedelta(minutes=3)).isoformat()
    published = market.MarketSnapshot(_chain(), "RAW", ("deribit",), updated_at=observed)
    monkeypatch.setattr(market, "_collector_market_snapshot", lambda *_args, **_kwargs: published)
    monkeypatch.setattr(market, "_persisted_chain_snapshot", lambda *_args, **_kwargs: pytest.fail("No disk rescan"))
    monkeypatch.setattr(market, "_chain_refreshing", set())
    monkeypatch.setattr(MARKET_COLLECTOR, "status", lambda: {"running": True, "writer": True, "symbols": ["BTC"], "venues": ["deribit"]})
    workers = []
    class HeldThread:
        def __init__(self, **kwargs):
            self.target, self.args = kwargs["target"], kwargs["args"]
        def start(self):
            workers.append(self)
    monkeypatch.setattr(market, "Thread", HeldThread)
    assert market.load_chain("BTC", ["deribit"], "RAW", "ordinary-module") is published
    assert workers == []  # Other consumers keep their existing policy.
    for _ in range(10):
        for mode in ("RAW", "AGGREGATED"):
            assert market.load_chain("BTC", ["deribit"], mode, "vi", revalidate_async=True) is published
    assert len(workers) == 1
    assert market._chain_refreshing == {("BTC", ("deribit",), "RAW")}
    def fail(*_args, **_kwargs):
        raise RuntimeError("controlled source failure")
    monkeypatch.setattr(market, "refresh_chain_snapshot", fail)
    workers[0].target(*workers[0].args)
    assert not market._chain_refreshing
    assert market.load_chain("BTC", ["deribit"], "RAW", "vi", revalidate_async=True) is published
    assert len(workers) == 2
    assert published.updated_at == observed
    workers[1].target(*workers[1].args)
    assert not market._chain_refreshing


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
@pytest.mark.parametrize("stored_age", [10, 180, 240])
def test_vi_uses_newer_durable_quotes_before_full_collector_publication(monkeypatch, mode, stored_age):
    now = pd.Timestamp.now(tz="UTC")
    published_at = (now - timedelta(seconds=180)).isoformat()
    stored_at = (now - timedelta(seconds=stored_age)).isoformat()
    published = market.MarketSnapshot(_chain(), mode, ("deribit",), updated_at=published_at, generation_id="published")
    stored = market.MarketSnapshot(_chain(), mode, ("deribit",), updated_at=stored_at, generation_id="durable")
    monkeypatch.setattr(market, "_collector_market_snapshot", lambda *_args, **_kwargs: published)
    def read(symbol, venues, requested_mode, *, current_only):
        assert (symbol, venues, requested_mode) == ("BTC", ["deribit"], mode)
        assert current_only is True
        return stored
    monkeypatch.setattr(market, "_persisted_chain_snapshot", read)
    scheduled = []
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *_args, **_kwargs: scheduled.append(1))
    result = market.load_chain("btc", ["DERIBIT"], mode, "system", refresh_retained=True)
    assert result is (stored if stored_age < 180 else published)
    assert result.updated_at == (stored_at if stored_age < 180 else published_at)
    assert len(scheduled) == (0 if stored_age < 30 else 1)
    assert published.updated_at == published_at


def test_vi_keeps_published_quotes_when_durable_alias_cannot_be_read(monkeypatch):
    observed = (pd.Timestamp.now(tz="UTC") - timedelta(minutes=3)).isoformat()
    published = market.MarketSnapshot(_chain(), "RAW", ("deribit",), updated_at=observed)
    monkeypatch.setattr(market, "_collector_market_snapshot", lambda *_args, **_kwargs: published)
    def unreadable(*_args, **_kwargs):
        raise OSError("test: atomic alias replacement is temporarily unavailable")
    monkeypatch.setattr(market, "_persisted_chain_snapshot", unreadable)
    scheduled = []
    monkeypatch.setattr(market, "_schedule_chain_refresh", lambda *_args, **_kwargs: scheduled.append(1))
    assert market.load_chain("BTC", ["deribit"], "RAW", "system", refresh_retained=True) is published
    assert published.updated_at == observed and scheduled == [1]


def test_vi_durable_projection_keeps_global_expiry_and_retention_rules(monkeypatch):
    now = pd.Timestamp.now(tz="UTC")
    active = _chain().assign(timestamp=now.isoformat(), expiry=(now + timedelta(days=30)).isoformat())
    expired = active.assign(instrument="expired", expiry=(now - timedelta(days=1)).isoformat())
    stale = active.assign(instrument="stale", timestamp=(now - timedelta(days=2)).isoformat())
    frames = {"deribit": pd.concat([active, expired], ignore_index=True), "okx": stale.assign(exchange="okx")}
    monkeypatch.setattr(market, "MarketRepository", lambda: object())
    monkeypatch.setattr(market, "cached_underlying_frame", lambda _repo, venue, _dataset, _symbol: frames[venue])
    result = market._persisted_chain_snapshot("BTC", ["deribit", "okx"], "RAW", current_only=True)
    assert result.chain.instrument.tolist() == active.instrument.tolist()
    assert result.exchanges == ("deribit",) and result.failed_venues == ("okx",)
    assert result.updated_at == now.isoformat()
    # Offline fallback semantics and the source frames stay unchanged.
    fallback = market._persisted_chain_snapshot("BTC", ["deribit", "okx"], "RAW")
    assert len(fallback.chain) == 3 and len(frames["deribit"]) == 2


def test_concurrent_collector_and_vi_share_one_quote_refresh(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, RLock
    from types import SimpleNamespace

    started, waiting, release = Event(), Event(), Event()
    lock = RLock()
    class ObservedLock:
        def __enter__(self):
            if started.is_set():
                waiting.set()
            lock.acquire()
        def __exit__(self, *_args):
            lock.release()

    snapshot = market.MarketSnapshot(_chain(), "RAW", ("deribit",), generation_id="shared")
    aggregated = market.MarketSnapshot(_chain(), "AGGREGATED", ("deribit",), generation_id="shared")
    calls = []
    def fetch(*_args, **_kwargs):
        calls.append(1)
        started.set()
        assert release.wait(5)
        return snapshot

    monkeypatch.setattr(market, "_chain_cache", {})
    monkeypatch.setattr(market, "_chain_cache_sizes", {})
    monkeypatch.setattr(market, "_chain_locks", {("BTC", ("deribit",), "RAW"): ObservedLock()})
    monkeypatch.setattr(market, "CONNECTORS", SimpleNamespace(stopping=False))
    monkeypatch.setattr(market, "_load_chain_uncached", fetch)
    monkeypatch.setattr(market, "derive_aggregated_chain_snapshot", lambda _: aggregated)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(market.refresh_chain_snapshot, "BTC", ["deribit"], "RAW", "collector")
        assert started.wait(5)
        second = executor.submit(market.refresh_chain_snapshot, "BTC", ["deribit"], "AGGREGATED", "system")
        assert waiting.wait(5)
        release.set()
        assert first.result(timeout=5) is snapshot
        assert second.result(timeout=5) is aggregated
    assert calls == [1]


def test_retained_market_chain_drops_only_expired_contracts_after_utc_settlement() -> None:
    frame = pd.DataFrame([
        {"instrument": "BTC-EXPIRED", "expiry": "2026-08-08"},
        {"instrument": "BTC-0DTE", "expiry": "2026-08-09"},
        {"instrument": "BTC-UNKNOWN", "expiry": ""},
    ])

    retained = market._unexpired_retained_market_chain(
        frame, now=pd.Timestamp("2026-08-09T07:59:00Z")
    )
    settled = market._unexpired_retained_market_chain(
        frame, now=pd.Timestamp("2026-08-09T08:01:00Z")
    )

    assert set(retained["instrument"]) == {"BTC-0DTE", "BTC-UNKNOWN"}
    assert set(settled["instrument"]) == {"BTC-UNKNOWN"}


def test_retained_market_chain_drops_old_unexpired_oi_without_deleting_archive() -> None:
    now = pd.Timestamp("2026-09-19T20:00:00Z")
    frame = pd.DataFrame([
        {"instrument": "TRX-OLD", "expiry": "2026-12-30", "timestamp": "2026-09-09T20:00:00Z"},
        {"instrument": "BTC-RETAINED", "expiry": "2026-12-30", "timestamp": "2026-09-19T19:00:00Z"},
    ])

    retained = market._unexpired_retained_market_chain(frame, now=now)

    assert retained["instrument"].tolist() == ["BTC-RETAINED"]
    assert len(frame) == 2


def test_legacy_paradex_usd_volume_is_repaired_once_from_cache() -> None:
    old = pd.DataFrame([{
        "exchange": "paradex", "instrument": "BTC-USD-25SEP26-70000-C",
        "underlying_price": 72_200.0, "volume_24h": 722_000.0,
        "volume_underlying": 722_000.0, "volume_notional_usd": 52_128_400_000.0,
        "mark_usd": 1_000.0,
    }])

    repaired = market._repair_normalized_price_conventions(old)
    repaired_again = market._repair_normalized_price_conventions(repaired)

    assert repaired_again.loc[0, "volume_24h"] == 10.0
    assert repaired_again.loc[0, "volume_underlying"] == 10.0
    assert repaired_again.loc[0, "volume_notional_usd"] == 722_000.0
    assert repaired_again.loc[0, "premium_notional_usd"] == 10_000.0


def test_same_venue_fresh_contract_does_not_hide_retained_stale_contract(monkeypatch) -> None:
    now = pd.Timestamp.now(tz="UTC")
    baseline = pd.concat([
        _chain().assign(instrument="BTC-30AUG27-60000-C", timestamp=(now - timedelta(minutes=20)).isoformat(), expiry="2027-08-30", mark_iv=50.0, option_type="C"),
        _chain().assign(
            instrument="ETH-30AUG27-3000-C", underlying="ETH", strike=3000,
            underlying_price=2500, timestamp=(now - timedelta(minutes=20)).isoformat(),
            expiry="2027-08-30", mark_iv=50.0, option_type="C",
        ),
    ], ignore_index=True)

    class Repository:
        def latest_frame(self, *_: object) -> pd.DataFrame: return pd.DataFrame()
        def write_frame(self, *_: object) -> None: pass

    monkeypatch.setattr(market, "MarketRepository", Repository)
    market._market_snapshot_cache.clear()
    market._market_snapshot_cache[(("deribit",), "RAW")] = (market.monotonic(), market.MarketSnapshot(baseline, "RAW", ("deribit",)))
    fresh_btc = _chain().assign(instrument="BTC-30AUG27-60000-C", timestamp=now.isoformat(), expiry="2027-08-30", mark_iv=50.0, option_type="C")

    snapshot = market._publish_market_chain_observations(["deribit"], [fresh_btc])

    assert snapshot is not None
    assert snapshot.state is market.DataState.PARTIAL_HISTORY
    assert snapshot.chain.loc[snapshot.chain["underlying"].eq("BTC"), "row_freshness"].item() == "FRESH"
    assert snapshot.chain.loc[snapshot.chain["underlying"].eq("ETH"), "row_freshness"].item() == "STALE"
    assert snapshot_metadata(snapshot)["sync_state"] == "PARTIAL"


def test_empty_fresh_exchange_attribute_is_authoritative() -> None:
    frame = _chain()
    frame.attrs["fresh_exchanges"] = ()

    assert market._frame_venues([frame]) == ()


def test_indexed_multi_asset_trades_loads_every_listed_underlying(monkeypatch) -> None:
    chain = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC"},
        {"exchange": "deribit", "underlying": "AVAX"},
        {"exchange": "gate", "underlying": "DOGE"},
    ])

    def cached(_repository, exchange: str, _dataset: str, symbol: str):
        return pd.DataFrame([{
            "exchange": exchange,
            "underlying": symbol,
            "instrument": f"{symbol}-TEST-C",
            "timestamp": "2026-08-12T22:00:00Z",
            "price": 1.0,
            "size": 1.0,
            "side": "BUY",
        }])

    monkeypatch.setattr(market, "cached_underlying_frame", cached)
    since = int(pd.Timestamp("2026-08-12T00:00:00Z").timestamp() * 1000)

    result = market._indexed_multi_asset_trades(
        object(), ["deribit", "gate"], chain, since
    )

    assert set(result["underlying"]) == {"BTC", "AVAX", "DOGE"}


def test_memory_trade_cache_returns_immediately_and_schedules_stale_refresh(monkeypatch) -> None:
    scheduled: list[tuple[object, ...]] = []
    key = ("BTC", ("deribit",))
    market._trade_cache.clear()
    market._trade_history_floor.clear()
    market._trade_cache[key] = (0.0, _trades())
    monkeypatch.setattr(market, "_schedule_trade_refresh", lambda *args: scheduled.append(args))

    result = market.load_trades("BTC", ["deribit"], "system", since=0)

    assert result.instrument.tolist() == ["BTC-30AUG26-60000-C"]
    assert len(scheduled) == 1


def test_disk_trade_cold_start_reads_only_latest_snapshot_then_refreshes(monkeypatch) -> None:
    scheduled: list[tuple[object, ...]] = []
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_schedule_trade_refresh", lambda *args: scheduled.append(args))
    market._trade_cache.clear()
    market._trade_history_floor.clear()

    result = market.load_trades("BTC", ["deribit"], "system", chain=_chain(), since=0)

    assert result.instrument.tolist() == ["BTC-30AUG26-60000-C"]
    assert len(scheduled) == 1


def test_market_flow_restart_uses_retained_raw_chain_without_rebuilding_catalog(monkeypatch) -> None:
    observed_at = pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=5)
    expiry = (observed_at + pd.Timedelta(days=30)).strftime("%Y-%m-%d")
    chain = _chain().assign(
        expiry=expiry, instrument="BTC-RETAINED-60000-C",
        timestamp=observed_at.isoformat(),
    )
    trades = _trades().assign(
        instrument="BTC-RETAINED-60000-C", timestamp=observed_at.isoformat(),
    )

    class Repository:
        def latest_frame(self, _layer, _exchange, dataset):
            return chain.copy() if dataset == "market_option_chain_raw" else trades.copy()

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(
        market, "load_market_chain_snapshot",
        lambda *_: pytest.fail("Flow must not rebuild the full chain on restart"),
    )
    market._market_snapshot_cache.clear()
    market._market_flow_cache.clear()

    snapshot, observed = market.load_market_flow_snapshot(
        ["deribit"], "system", int(observed_at.floor("D").timestamp() * 1000)
    )

    assert snapshot.state is market.DataState.PARTIAL_HISTORY
    assert snapshot.retained_venues == ("deribit",)
    assert snapshot.fresh_venues == ()
    assert snapshot.chain["instrument"].tolist() == ["BTC-RETAINED-60000-C"]
    assert observed["instrument"].tolist() == ["BTC-RETAINED-60000-C"]


def test_wider_trade_window_hydrates_retained_history_once(monkeypatch) -> None:
    key = ("BTC", ("deribit",))
    recent = _trades().assign(timestamp="2026-08-10T10:00:00Z")
    scheduled: list[tuple] = []
    market._trade_cache.clear()
    market._trade_history_floor.clear()
    market._trade_cache[key] = (market.monotonic(), recent)
    market._trade_history_floor[key] = int(pd.Timestamp("2026-08-09", tz="UTC").timestamp() * 1000)
    monkeypatch.setattr(market, "_schedule_trade_refresh", lambda *args: scheduled.append(args))

    since = int(pd.Timestamp("2026-08-01", tz="UTC").timestamp() * 1000)
    first = market.load_trades("BTC", ["deribit"], "system", since=since)
    second = market.load_trades("BTC", ["deribit"], "system", since=since)

    assert set(first.instrument) == {"BTC-30AUG26-60000-C"}
    assert set(second.instrument) == set(first.instrument)
    assert len(scheduled) == 1
    assert scheduled[0][-1] == since


def test_late_narrow_refresh_preserves_wider_cached_history(monkeypatch) -> None:
    key = ("BTC", ("deribit",))
    recent = _trades().assign(timestamp="2026-08-10T10:00:00Z")
    older = _trades().assign(timestamp="2026-08-06T10:00:00Z", instrument="BTC-OLDER")
    wide_floor = int(pd.Timestamp("2026-08-01", tz="UTC").timestamp() * 1000)
    narrow_floor = int(pd.Timestamp("2026-08-09", tz="UTC").timestamp() * 1000)
    market._trade_cache.clear()
    market._trade_history_floor.clear()
    market._trade_cache[key] = (market.monotonic(), pd.concat([recent, older], ignore_index=True))
    market._trade_history_floor[key] = wide_floor
    monkeypatch.setattr(market, "_refresh_trades_uncached", lambda *_args, **_kwargs: recent)

    market._refresh_trades_in_background(key, "BTC", ["deribit"], "system", None, narrow_floor)

    assert set(market._trade_cache[key][1].instrument) == {"BTC-30AUG26-60000-C", "BTC-OLDER"}
    assert market._trade_history_floor[key] == wide_floor


def test_chain_venues_are_fetched_concurrently(monkeypatch) -> None:
    class Repository:
        def latest_matching_frame(self, *_: object) -> pd.DataFrame: return pd.DataFrame()
        def write_raw(self, *_: object) -> None: pass
        def write_frame(self, *_: object) -> None: pass

    def fetch(exchange: str, symbol: str):
        sleep(0.12)
        return _chain().assign(exchange=exchange), [], 120.0

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_fetch_live_chain", fetch)
    monkeypatch.setattr(market.METADATA, "set_venue_status", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(market.METADATA, "record_coverage", lambda *_args, **_kwargs: None)
    started = monotonic()
    result = market._load_chain_uncached("BTC", ["deribit", "okx", "bybit"], "RAW", "system", 1.0)

    assert monotonic() - started < 0.3
    assert set(result.exchanges) == {"deribit", "okx", "bybit"}


@pytest.mark.parametrize("invalid", [pd.DataFrame(), pd.DataFrame({"instrument": ["bad"]})])
@pytest.mark.parametrize("retained", [False, True])
def test_chain_bad_venue_does_not_replace_storage_or_erase_valid_contributors(monkeypatch, invalid, retained):
    observed = pd.Timestamp.now(tz="UTC").isoformat()
    valid = _chain().assign(timestamp=observed, expiry="2027-11-30")
    writes = []

    class Repository:
        def write_raw(self, venue, *_args): writes.append((venue, "raw"))
        def write_frame(self, _layer, venue, *_args): writes.append((venue, "frame"))

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "cached_underlying_frame", lambda _repo, venue, *_args: valid.assign(exchange=venue) if retained and venue == "okx" else pd.DataFrame())
    monkeypatch.setattr(market, "_fetch_live_chain", lambda venue, _symbol: (valid if venue == "deribit" else invalid, [], 1.))
    monkeypatch.setattr(market, "persist_oi_volume_snapshots", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(market.METADATA, "record_coverage", lambda *_args, **_kwargs: None)
    result = market._load_chain_uncached("BTC", ["deribit", "okx"], "RAW", "system", 1., force_live=True)
    assert result.exchanges == (("deribit", "okx") if retained else ("deribit",))
    assert result.fresh_venues == ("deribit",)
    assert result.retained_venues == (("okx",) if retained else ())
    assert len(result.chain) == (2 if retained else 1)
    assert result.failures and all(venue != "okx" for venue, _ in writes)


def test_empty_network_chains_return_explicit_unavailability_not_expiry_keyerror(monkeypatch):
    class Repository:
        def write_raw(self, *_args): pytest.fail("Empty replies must not replace an existing snapshot")
        def write_frame(self, *_args): pytest.fail("Empty replies must not replace an existing snapshot")
    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "cached_underlying_frame", lambda *_args: pd.DataFrame())
    monkeypatch.setattr(market, "_fetch_live_chain", lambda *_args: (pd.DataFrame(), [], 1.))
    with pytest.raises(RuntimeError, match="No configured exchange returned an option chain"):
        market._load_chain_uncached("BTC", ["deribit"], "RAW", "system", 1.)


def test_chain_stop_finishes_accepted_venue_without_starting_more_writes(monkeypatch):
    from types import SimpleNamespace
    registry, writes = SimpleNamespace(stopping=False), []

    class Repository:
        def latest_matching_frame(self, *_args): return pd.DataFrame()
        def write_raw(self, venue, *_args): writes.append((venue, "raw"))
        def write_frame(self, _layer, venue, *_args):
            writes.append((venue, "frame"))
            registry.stopping = True

    monkeypatch.setattr(market, "CONNECTORS", registry)
    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_fetch_live_chain", lambda venue, _symbol: (
        _chain().assign(exchange=venue, timestamp=pd.Timestamp.now(tz="UTC").isoformat(), expiry="2027-11-30"), [], 1.))
    monkeypatch.setattr(market, "persist_oi_volume_snapshots", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(market.METADATA, "record_coverage", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(market.METADATA, "set_venue_status", lambda *_args, **_kwargs: None)

    result = market._load_chain_uncached("BTC", ["deribit", "okx", "bybit"], "RAW", "system", 1.)

    assert writes == [("deribit", "raw"), ("deribit", "frame")]
    assert result.exchanges == ("deribit",)
    assert len(result.chain) == 1


@pytest.mark.parametrize("reuse_cache", [False, True])
def test_chain_collection_releases_persisted_raw_replies_before_normalization(monkeypatch, reuse_cache):
    class Payload(dict):
        pass

    references, persisted, alive_at_concat = [], [], []

    class Repository:
        def latest_matching_frame(self, _layer, venue, *_args):
            return _chain().assign(exchange=venue, timestamp=observed, expiry="2026-11-30") if reuse_cache else pd.DataFrame()
        def write_raw(self, venue, _dataset, payload): persisted.append((venue, payload["venue"]))
        def write_frame(self, *_args): pass

    observed = pd.Timestamp.now(tz="UTC").isoformat()
    def fetch(venue, _symbol):
        payload = Payload(venue=venue)
        references.append(weakref.ref(payload))
        return _chain().assign(exchange=venue, timestamp=observed, expiry="2026-11-30"), payload, 1.

    concat = market._concat_observations
    def checked_concat(frames):
        alive_at_concat.append(any(reference() is not None for reference in references))
        return concat(frames)

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_fetch_live_chain", fetch)
    monkeypatch.setattr(market, "_concat_observations", checked_concat)
    monkeypatch.setattr(market, "persist_oi_volume_snapshots", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(market.METADATA, "record_coverage", lambda *_args, **_kwargs: None)

    snapshot = market._load_chain_uncached("BTC", ["deribit", "okx", "bybit"], "RAW", "system", 1.)

    assert alive_at_concat == [False], "Persisted JSON replies must not stay in completed Futures"
    assert len(references) == (0 if reuse_cache else 3) and all(reference() is None for reference in references)
    assert persisted == ([] if reuse_cache else [(venue, venue) for venue in ("deribit", "okx", "bybit")])
    assert snapshot.fresh_venues == ("bybit", "deribit", "okx")
    assert snapshot.chain.attrs["fresh_exchanges"] == snapshot.fresh_venues
    assert len(snapshot.chain) == 3 and not snapshot.failures
    assert snapshot.chain.open_interest.tolist() == [12, 12, 12]


def test_oi_history_records_fresh_venue_not_retained_fallback(monkeypatch) -> None:
    class Repository:
        def latest_matching_frame(self, _layer, exchange, _dataset, _column, _value):
            return _chain().assign(exchange="okx", timestamp="2026-01-01T00:00:00Z") if exchange == "okx" else pd.DataFrame()
        def write_raw(self, *_: object) -> None: pass
        def write_frame(self, *_: object) -> None: pass

    observed: list[tuple[str, bool]] = []
    def fetch(exchange: str, _symbol: str):
        if exchange == "okx":
            raise RuntimeError("unavailable")
        return _chain().assign(
            expiry="2027-08-30", timestamp=pd.Timestamp.now(tz="UTC").isoformat(),
        ), [], 1.0

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_fetch_live_chain", fetch)
    monkeypatch.setattr(market, "persist_oi_volume_snapshots", lambda frame, *, mode, venues: observed.append((venues[0], bool(frame["is_stale"].any()))))
    monkeypatch.setattr(market.METADATA, "record_coverage", lambda *_args, **_kwargs: None)
    result = market._load_chain_uncached("BTC", ["deribit", "okx"], "RAW", "system", 1.0)

    assert observed == [("deribit", False)]
    assert "okx" in result.exchanges
    assert result.failures


def test_live_flow_uses_fresh_venue_chain_before_global_publication(monkeypatch) -> None:
    monkeypatch.setattr(market, "_flow_chain_fragments", {})
    old = _chain().assign(timestamp="2026-08-25T00:00:00Z", bid_usd=10.0)
    fresh = _chain().assign(timestamp="2026-08-26T00:00:00Z", bid_usd=20.0)
    market._publish_flow_chain_fragment("deribit", "BTC", fresh)

    joined = market.flow_enrichment_chain(old, ["deribit"])
    assert joined.iloc[0]["bid_usd"] == 20.0
    assert market.flow_enrichment_chain(old, ["okx"]).iloc[0]["bid_usd"] == 10.0
    assert market.flow_enrichment_chain(fresh.assign(timestamp="2026-08-27T00:00:00Z", bid_usd=30.0), ["deribit"]).iloc[0]["bid_usd"] == 30.0


def test_live_flow_joins_missing_delta_contract_from_exact_retained_index(monkeypatch) -> None:
    monkeypatch.setattr(market, "_flow_chain_fragments", {})
    retained = _chain().assign(exchange="delta", instrument="C-XAUT-80000-140926", underlying="XAUT", open_interest=42)
    calls = []
    concatenations = []
    concat = pd.concat

    def counted_concat(frames, **kwargs):
        concatenations.append(1)
        return concat(frames, **kwargs)

    monkeypatch.setattr(pd, "concat", counted_concat)

    class Repository:
        def lookup_index_frame(self, layer, exchange, dataset, column, value):
            calls.append((layer, exchange, dataset, column, value))
            return retained

    monkeypatch.setattr(market, "MarketRepository", Repository)
    trades = retained[["exchange", "instrument", "underlying"]]
    result = market.flow_enrichment_chain(_chain(), ["delta"], trades)
    assert result.loc[result["exchange"].eq("delta"), "open_interest"].item() == 42
    assert calls == [("normalized", "delta", "option_chain", "underlying", "XAUT")]
    assert result.instrument.tolist() == ["C-XAUT-80000-140926"]
    assert not concatenations, "An unrelated base must not force a full-chain concatenation"


def test_flow_contract_overlay_works_on_distinct_keys_not_wide_prints(monkeypatch):
    base = _chain().assign(instrument="BTC-KNOWN")
    missing = base.assign(instrument="BTC-MISSING", bid_usd=42.)
    retained = pd.concat([base, missing, base.assign(instrument="BTC-UNRELATED")], ignore_index=True)
    trades = pd.concat([base, missing] * 40, ignore_index=True).assign(
        trade_id=[str(i) for i in range(80)], premium_usd=100.,
    )
    before = trades.copy(deep=True)
    index_lengths, grouped, lookups, refreshes = [], [], [], []
    from_arrays = pd.MultiIndex.from_arrays
    groupby = pd.DataFrame.groupby

    def measured_index(arrays, *args, **kwargs):
        index_lengths.append(len(arrays[0]))
        return from_arrays(arrays, *args, **kwargs)

    def measured_groupby(frame, by=None, *args, **kwargs):
        if by == ["exchange", "underlying"]:
            grouped.append((len(frame), frame.columns.tolist()))
        return groupby(frame, by, *args, **kwargs)

    class Repository:
        def lookup_index_frame(self, *args):
            lookups.append(args)
            return retained

    monkeypatch.setattr(pd.MultiIndex, "from_arrays", measured_index)
    monkeypatch.setattr(pd.DataFrame, "groupby", measured_groupby)
    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "schedule_flow_enrichment_refresh", lambda *args: refreshes.append(args))
    result = market.flow_enrichment_chain(base, ["deribit"], trades)

    assert index_lengths[0] == 2, "contract lookup must not index every repeated print"
    assert grouped == [(1, ["exchange", "instrument", "underlying"])]
    assert lookups == [("normalized", "deribit", "option_chain", "underlying", "BTC")]
    assert refreshes == [("deribit", "BTC")]
    assert set(result.instrument) == {"BTC-KNOWN", "BTC-MISSING"}
    assert result.loc[result.instrument.eq("BTC-MISSING"), "bid_usd"].item() == 42.
    pd.testing.assert_frame_equal(trades, before)


def test_flow_contract_overlay_preserves_distinct_legacy_text_keys(monkeypatch):
    retained = pd.concat([_chain().assign(instrument="1"), _chain().assign(instrument="1.0")], ignore_index=True)
    trades = pd.DataFrame({"exchange": ["deribit", "deribit"],
        "instrument": pd.Series([1, 1.0], dtype="object"), "underlying": ["BTC", "BTC"]})

    class Repository:
        def lookup_index_frame(self, *_):
            return retained

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "schedule_flow_enrichment_refresh", lambda *_: None)
    result = market.flow_enrichment_chain(_chain().iloc[:0], ["deribit"], trades)
    assert result.instrument.tolist() == ["1", "1.0"]


def test_live_flow_overlay_filters_exact_pairs_before_wide_concat(monkeypatch):
    base = _chain().assign(exchange="deribit", instrument="BTC-WANTED", timestamp="2026-08-25T00:00:00Z")
    unrelated = base.assign(instrument="BTC-UNRELATED")
    other_venue = base.assign(exchange="okx")
    fresh = base.assign(timestamp="2026-08-26T00:00:00Z", bid_usd=42.)
    fragments = pd.concat([fresh, unrelated, other_venue], ignore_index=True)
    original = pd.concat([base, unrelated, other_venue], ignore_index=True)
    before = original.copy(deep=True)
    monkeypatch.setattr(market, "_flow_chain_fragments", {("deribit", "BTC"): (market.monotonic(), fragments)})
    concatenated = []
    concat = market._concat_observations

    def measured_concat(frames):
        concatenated.extend((row.exchange, row.instrument) for frame in frames for row in frame.itertuples())
        return concat(frames)

    monkeypatch.setattr(market, "_concat_observations", measured_concat)
    result = market.flow_enrichment_chain(original, ["deribit"], pd.DataFrame([
        {"exchange": "DERIBIT", "instrument": "btc-wanted", "underlying": "BTC"},
    ]))
    assert concatenated == [("deribit", "BTC-WANTED"), ("deribit", "BTC-WANTED")]
    assert result.instrument.tolist() == ["BTC-WANTED"]
    assert result.bid_usd.item() == 42.
    pd.testing.assert_frame_equal(original, before)


def test_live_flow_overlay_keeps_the_contract_key_normalization_of_downstream_joins(monkeypatch):
    from types import SimpleNamespace
    from app.services.view_models import merge_contract_fields
    base = _chain().assign(exchange=" DERIBIT ", instrument=" btc-wanted ", bid_usd=43.)
    monkeypatch.setattr(market, "_flow_chain_fragments", {("deribit", "BTC"): (
        market.monotonic(), base.assign(instrument="BTC-UNRELATED"))})
    monkeypatch.setattr(market, "MarketRepository", lambda: SimpleNamespace(lookup_index_frame=lambda *_args: pd.DataFrame()))
    monkeypatch.setattr(market, "schedule_flow_enrichment_refresh", lambda *_args: None)
    trades = pd.DataFrame([{"exchange": "deribit", "instrument": "BTC-WANTED", "underlying": "BTC"}])
    result = merge_contract_fields(trades, market.flow_enrichment_chain(base, ["deribit"], trades))
    assert result.bid_usd.item() == 43.


@pytest.mark.parametrize("fragments", [False, True])
def test_live_flow_overlay_without_matching_contract_keeps_the_unenriched_trade(monkeypatch, fragments):
    from types import SimpleNamespace
    from app.services.view_models import merge_contract_fields
    base = _chain().assign(instrument="BTC-UNRELATED")
    monkeypatch.setattr(market, "_flow_chain_fragments", {("deribit", "BTC"): (
        market.monotonic(), base.copy())} if fragments else {})
    monkeypatch.setattr(market, "MarketRepository", lambda: SimpleNamespace(lookup_index_frame=lambda *_args: pd.DataFrame()))
    monkeypatch.setattr(market, "schedule_flow_enrichment_refresh", lambda *_args: None)
    trades = pd.DataFrame([{"exchange": "deribit", "instrument": "MISSING", "underlying": "BTC", "price": 5.}])
    result = market.flow_enrichment_chain(base, ["deribit"], trades)
    assert result.empty
    joined = merge_contract_fields(trades, result)
    pd.testing.assert_frame_equal(joined[trades.columns], trades)
    assert joined.drop(columns=list(trades.columns)).isna().all().all()


def test_binance_flow_uses_only_closed_spot_bars_and_schedules_missing_minute_history(monkeypatch) -> None:
    opening = pd.Timestamp.now(tz="UTC").floor("5min") - pd.Timedelta(minutes=5)
    candles = pd.DataFrame({"timestamp": [opening], "close": [78000.0]})
    scheduled = []

    class Snapshot:
        def __init__(self, frame):
            self.candles = frame
            self.source = "PUBLIC CACHE"

    monkeypatch.setattr(market, "load_public_candles_cache_first", lambda _root, interval, *_args, **_kwargs: Snapshot(pd.DataFrame() if interval == "1m" else candles))
    monkeypatch.setattr(market, "_schedule_candle_refresh", scheduled.append)
    monkeypatch.setattr(market, "_binance_spot_refresh_at", {})
    trades = pd.DataFrame({"exchange": ["binance"], "underlying": ["BTC"]})

    history = market._binance_flow_spot_history(trades)

    assert scheduled == [("BTC", "1m", 400)]
    assert history.iloc[0]["timestamp"] == opening + pd.Timedelta(minutes=5)
    assert history.iloc[0]["spot"] == 78000.0


@pytest.mark.parametrize("failure_stage", ["registry", "snapshot"])
def test_optional_binance_oi_failure_never_discards_observed_trades(monkeypatch, failure_stage):
    from app.data.connectors.base_connector import ConnectorError

    trades = _trades().assign(exchange="binance", open_interest=float("nan"),
                              price=9750., price_currency="USD", contract_multiplier=1.)
    before = trades.copy(deep=True)

    class Connector:
        def open_interest_snapshot(self, *_args):
            raise ConnectorError("closed")

    def public(_venue):
        if failure_stage == "registry":
            raise ConnectorError("stopping")
        return Connector()

    monkeypatch.setattr(market, "_public_connector", public)
    monkeypatch.setattr(market, "_binance_flow_spot_history", lambda _trades: pd.DataFrame())
    result = market.enrich_flow_trades(trades)
    assert len(result) == 1 and result.instrument.item() == trades.instrument.item()
    assert result.premium_usd.item() == 9750
    assert result.open_interest.isna().all()
    pd.testing.assert_frame_equal(trades, before)


@pytest.mark.parametrize("path", ["deribit", "binance_registry_failure", "binance_snapshot_failure"])
def test_flow_canonicalization_keeps_the_owned_notional_result_without_copying(monkeypatch, path):
    from app.data.connectors.base_connector import ConnectorError

    trades = pd.concat([_trades()] * 128, ignore_index=True).assign(
        exchange="deribit" if path == "deribit" else "binance", open_interest=float("nan"),
        price=9750., price_currency="USD", contract_multiplier=1.,
        received_timestamp="2026-10-03T00:00:00Z",
    )
    before = trades.copy(deep=True)
    notional = market.enrich_trade_notional
    copy = pd.DataFrame.copy
    owned = []

    def enrich(*args, **kwargs):
        result = notional(*args, **kwargs)
        owned.append(result)
        return result

    def copying(frame, *args, **kwargs):
        assert not any(frame is result for result in owned), (
            "Notional enrichment already owns its wide frame; normalization must not recopy it"
        )
        return copy(frame, *args, **kwargs)

    class Connector:
        def open_interest_snapshot(self, *_args):
            raise ConnectorError("closed")

    def connector(_venue):
        if path == "binance_registry_failure":
            raise ConnectorError("stopping")
        return Connector()

    monkeypatch.setattr(market, "_public_connector", connector)
    monkeypatch.setattr(market, "_binance_flow_spot_history", lambda _trades: pd.DataFrame())
    monkeypatch.setattr(market, "enrich_trade_notional", enrich)
    monkeypatch.setattr(pd.DataFrame, "copy", copying)
    result = market.enrich_flow_trades(trades)

    assert len(owned) == 1 and result is owned[0]
    assert len(result) == len(trades)
    assert result.premium_usd.eq(9750.).all()
    assert result.open_interest.isna().all()
    assert result.contract_id.notna().all()
    assert result.canonical_instrument_id.notna().all()
    pd.testing.assert_frame_equal(trades, before, check_exact=True)


def test_binance_flow_receives_eth_and_xrp_oi_without_waiting_for_chain_republication(monkeypatch) -> None:
    observed_at = pd.Timestamp("2026-09-19T17:00:00Z")
    requests = []

    class Connector:
        def open_interest_snapshot(self, root, expiries):
            requests.append((root, expiries))
            return {
                "ETH-260925-2500-C": (12.5, observed_at),
                "XRP-260925-1.5-P": (250.0, observed_at),
            }

    monkeypatch.setattr(market, "_public_connector", lambda _venue: Connector())
    monkeypatch.setattr(market, "_binance_flow_spot_history", lambda _trades: pd.DataFrame())
    trades = pd.DataFrame({
        "exchange": ["binance", "binance"],
        "underlying": ["ETH", "XRP"],
        "instrument": ["ETH-260925-2500-C", "XRP-260925-1.5-P"],
        "price": [10.0, 0.1],
        "size": [1.0, 2.0],
        "price_currency": ["USD", "USD"],
        "contract_multiplier": [1.0, 0.5],
        "timestamp": [observed_at, observed_at],
    })

    result = market.enrich_flow_trades(trades)

    assert result["open_interest"].tolist() == [12.5, 250.0]
    assert result["open_interest_underlying"].tolist() == [12.5, 125.0]
    assert result["open_interest_observed_at"].tolist() == [observed_at, observed_at]
    assert requests == [("ETH", {"260925"}), ("XRP", {"260925"})]


def test_chain_timeout_uses_stale_cache_without_waiting_for_slow_venue(monkeypatch) -> None:
    stale = _chain().assign(timestamp="2026-01-01T00:00:00Z")

    class Repository:
        def latest_matching_frame(self, *_: object) -> pd.DataFrame: return stale
        def write_raw(self, *_: object) -> None: pass
        def write_frame(self, *_: object) -> None: pass

    def fetch(_exchange: str, _symbol: str):
        sleep(0.5)
        return _chain(), [], 500.0

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_fetch_live_chain", fetch)
    monkeypatch.setattr(market.METADATA, "set_venue_status", lambda *_args, **_kwargs: None)
    started = monotonic()
    result = market._load_chain_uncached("BTC", ["deribit"], "RAW", "system", 0.05)

    assert monotonic() - started < 0.25
    assert result.chain.instrument.tolist() == ["BTC-30AUG26-60000-C"]
    assert result.failures and "request budget" in result.failures[0]


@pytest.mark.parametrize("failed_exchange", ("bit", "delta", "deribit"))
def test_trade_refresh_isolates_each_unavailable_venue(monkeypatch, failed_exchange: str) -> None:
    class Repository:
        def write_raw(self, *_: object) -> None: pass
        def write_frame(self, *_: object) -> None: pass
        def latest_frame(self, *_: object) -> pd.DataFrame: return pd.DataFrame()

    class Connector:
        raw_events: list[object] = []

        def __init__(self, exchange: str) -> None:
            self.exchange = exchange

        def get_option_chain(self, _symbol: str) -> pd.DataFrame:
            return _chain().assign(exchange=self.exchange)

        def get_trades(self, _symbol: str, since=None) -> pd.DataFrame:
            if self.exchange == failed_exchange:
                raise RuntimeError("venue unavailable")
            return _trades().assign(exchange=self.exchange)

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_public_connector", lambda exchange: Connector(exchange))

    trades = market._refresh_trades_uncached(
        "BTC", [failed_exchange, "okx"], "system", hydrate_history=False
    )

    assert trades.attrs["fresh_exchanges"] == ("okx",)
    assert trades.exchange.tolist() == ["okx"]


@pytest.mark.parametrize("enrichment_fails", [False, True])
def test_trade_refresh_persists_and_releases_raw_before_enrichment(monkeypatch, enrichment_fails):
    import json
    saved, payload_reference = [], []

    class Payload(dict): pass

    class Connector:
        raw_events = []

        def get_trades(self, _symbol):
            payload = Payload(id="observed", price=0.15)
            payload_reference.append(weakref.ref(payload))
            self.raw_events = [payload]
            return _trades()

    class Repository:
        def write_raw(self, venue, dataset, payload):
            saved.append((venue, dataset, json.dumps(payload, sort_keys=True)))

        def write_frame(self, *_): pass
        def latest_frame(self, *_): return pd.DataFrame()

    def enrich(trades, _chain):
        assert saved == [("deribit", "trades", '[{"id": "observed", "price": 0.15}]')]
        assert payload_reference[0]() is None, "Persisted RAW must not overlap the enrichment working set"
        if enrichment_fails:
            raise ValueError("invalid normalization input")
        return trades

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_public_connector", lambda _: Connector())
    monkeypatch.setattr(market, "enrich_flow_trades", enrich)
    monkeypatch.setattr(market, "_trade_cache", {})
    monkeypatch.setattr(market, "_latest_persisted_trades", lambda *_: pd.DataFrame())
    if enrichment_fails:
        with pytest.raises(RuntimeError, match="No configured exchange returned trades"):
            market._refresh_trades_uncached("BTC", ["deribit"], "test", chain=_chain(), hydrate_history=False)
    else:
        result = market._refresh_trades_uncached("BTC", ["deribit"], "test", chain=_chain(), hydrate_history=False)
        assert result.attrs["fresh_exchanges"] == ("deribit",)
    assert saved == [("deribit", "trades", '[{"id": "observed", "price": 0.15}]')]


@pytest.mark.parametrize("whole_window", [False, True])
@pytest.mark.parametrize("duplicate_index", [False, True])
def test_flow_scope_filters_before_copy_and_reuses_owned_sort_index(monkeypatch, whole_window, duplicate_index):
    now = pd.Timestamp("2026-10-03T08:00:00Z")
    source = pd.DataFrame({
        "exchange": ["deribit"] * 60,
        "instrument": ["BTC-30OCT26-80000-C" if i % 3 else "ETH-30OCT26-2000-P" for i in range(60)],
        "underlying": ["BTC" if i % 3 else "ETH" for i in range(60)],
        "timestamp": [now + pd.Timedelta(i, unit="s") for i in range(60)],
        "trade_id": [str(i) for i in range(60)], "price": [75.] * 60, "size": [1.] * 60,
        **{f"native_{i}": [f"fact-{i}"] * 60 for i in range(12)},
    }).iloc[::-1]
    if duplicate_index:
        source.index = [7] * len(source)
    source.attrs.update(window_complete=True, read_errors=(), partitions_read=2)
    before = source.copy()
    copy_frame = pd.DataFrame.copy
    full_copies = []

    def count_wide_copy(frame, *args, **kwargs):
        if len(frame) == len(source) and len(frame.columns) >= len(source.columns):
            full_copies.append(frame is source)
            assert whole_window, "Filtering a subset copies all unrequested rows first"
        return copy_frame(frame, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "copy", count_wide_copy)
    result = market._filter_trade_window(
        source, "ALL" if whole_window else "BTC", ["deribit"],
        0 if whole_window else int((now + pd.Timedelta(30, unit="s")).timestamp() * 1000), limit=None,
    )

    assert len(full_copies) <= 2, "Filtering/sort/reset recopies an already owned wide journal"
    expected = list(range(60)) if whole_window else [i for i in range(30, 60) if i % 3]
    assert result.trade_id.tolist() == [str(i) for i in expected]
    assert result.price.tolist() == [75.] * len(expected)
    assert result.index.equals(pd.RangeIndex(len(expected)))
    assert result.attrs == {**before.attrs, "heuristic_identity_rows": 0, "heuristic_identity_collisions": 0}
    assert set(before.columns).issubset(result.columns)
    result.loc[0, "price"] = 999.
    result.attrs["window_complete"] = False
    pd.testing.assert_frame_equal(source, before, check_exact=True)
    assert source.attrs == before.attrs


@pytest.mark.parametrize("with_revision", [False, True])
@pytest.mark.parametrize("duplicate_index", [False, True])
def test_flow_deduplication_reuses_the_owned_scoped_journal(monkeypatch, with_revision, duplicate_index):
    source = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-30OCT26-80000-C", "underlying": "BTC",
         "timestamp": "2026-10-02T11:00:00Z", "received_timestamp": "2026-10-02T11:00:01Z",
         "trade_id": "observed", "price": 75., "size": 1.},
        {"exchange": "deribit", "instrument": "BTC-30OCT26-80000-C", "underlying": "BTC",
         "timestamp": "2026-10-02T11:00:00Z", "received_timestamp": "2026-10-02T11:00:02Z",
         "trade_id": "observed" if with_revision else "second", "price": 80., "size": 2.},
        {"exchange": "deribit", "instrument": "BTC-30OCT26-80000-C", "underlying": "BTC",
         "timestamp": "2026-10-02T11:01:00Z", "received_timestamp": "2026-10-02T11:01:01Z",
         "trade_id": "distinct", "price": 100., "size": 3.},
    ], index=[7, 7, 7] if duplicate_index else [7, 8, 9])
    source.attrs.update(window_complete=True, read_errors=(), partitions_read=2)
    before = source.copy()
    deduplicate, copy_frame = market._deduplicate_trades, pd.DataFrame.copy
    owned = None

    def owned_deduplication(frame, **kwargs):
        nonlocal owned
        owned = frame
        assert owned is not source
        return deduplicate(frame, **kwargs)

    def reject_owned_copy(frame, *args, **kwargs):
        assert not (frame is owned and kwargs.get("deep", True) is True), (
            "Deduplication recopies the exclusively owned scoped journal"
        )
        return copy_frame(frame, *args, **kwargs)

    monkeypatch.setattr(market, "_deduplicate_trades", owned_deduplication)
    monkeypatch.setattr(pd.DataFrame, "copy", reject_owned_copy)
    result = market._filter_trade_window(source, "BTC", ["deribit"], 0, limit=None)

    assert result.price.tolist() == ([80., 100.] if with_revision else [75., 80., 100.])
    assert result["size"].tolist() == ([2., 3.] if with_revision else [1., 2., 3.])
    assert result.trade_id.tolist() == (["observed", "distinct"] if with_revision else ["observed", "second", "distinct"])
    assert result.index.equals(pd.RangeIndex(len(result)))
    assert result.attrs == {**before.attrs, "heuristic_identity_rows": 0, "heuristic_identity_collisions": 0}
    result.loc[0, "price"] = -1.
    pd.testing.assert_frame_equal(source, before, check_exact=True)
    assert source.attrs == before.attrs


def test_forced_chain_refresh_keeps_retained_rows_out_of_fresh_provenance(monkeypatch) -> None:
    class Repository:
        def write_raw(self, *_: object) -> None: pass
        def write_frame(self, *_: object) -> None: pass

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "cached_underlying_frame", lambda *_: _chain())
    monkeypatch.setattr(market, "_fetch_live_chain", lambda *_: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(market.METADATA, "set_venue_status", lambda *_args, **_kwargs: None)

    snapshot = market.refresh_chain_snapshot("BTC", ["deribit"], "RAW", "system")

    assert snapshot.chain.instrument.tolist() == ["BTC-30AUG26-60000-C"]
    assert snapshot.chain.attrs["fresh_exchanges"] == ()
    assert snapshot.failures


def test_foreground_chain_failure_does_not_mutate_global_venue_health(monkeypatch) -> None:
    class Repository:
        def latest_matching_frame(self, *_: object) -> pd.DataFrame: return pd.DataFrame()
        def write_raw(self, *_: object) -> None: pass
        def write_frame(self, *_: object) -> None: pass

    def fail(_exchange: str, _symbol: str):
        raise RuntimeError("underlying is not listed on this venue")

    mutations: list[tuple[object, ...]] = []
    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_fetch_live_chain", fail)
    monkeypatch.setattr(
        market.METADATA,
        "set_venue_status",
        lambda *args, **kwargs: mutations.append((*args, kwargs)),
    )

    with pytest.raises(RuntimeError):
        market._load_chain_uncached("HYPE", ["okx"], "RAW", "system", 0.5)

    assert mutations == []
