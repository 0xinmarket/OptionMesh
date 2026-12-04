from __future__ import annotations

from threading import Event
from time import monotonic, sleep

import pandas as pd

from app.services.collector import MarketCollector


def test_stop_after_completed_native_pages_does_not_republish_the_closing_tape(tmp_path, monkeypatch):
    import app.services.collector as module
    from types import SimpleNamespace

    durable, published = [], []
    monkeypatch.setattr(module, "load_public_quotes", lambda: None)
    monkeypatch.setattr(module, "publish_market_chain_observations", lambda *_a: published.append("chain"))
    monkeypatch.setattr(module, "publish_market_flow_observations", lambda *_a, **_k: published.append("tape"))

    def collect(symbol, *_a):
        durable.append(symbol)
        trades = pd.DataFrame({"exchange": ["deribit"], "timestamp": [pd.Timestamp.now(tz="UTC")]})
        trades.attrs["fresh_exchanges"] = ("deribit",)
        return SimpleNamespace(chain=pd.DataFrame({"instrument": [symbol]})), trades

    collector = MarketCollector(symbols=("BTC",), venues=("deribit",), startup_delay_seconds=0,
                                collect=collect, writer_lock_path=tmp_path / "collector.lock")

    def completed(futures):
        yield next(iter(futures))
        collector.request_stop()  # The source page is accepted before the final shared publication.

    monkeypatch.setattr(module, "as_completed", completed)
    collector._run()
    assert durable == ["BTC"] and published == []
    assert collector.status()["last_success"].keys() == {"BTC"}


def test_collector_timeout_keeps_writer_lock_until_worker_really_stops(tmp_path, monkeypatch) -> None:
    from app.data.file_lock import InterProcessFileLock
    import app.services.collector as collector_module
    entered, release = Event(), Event()
    monkeypatch.setattr(collector_module, "load_public_quotes", lambda: None)

    def collect(*args):
        entered.set()
        assert release.wait(2)
        return object()

    path = tmp_path / "collector.lock"
    collector = MarketCollector(symbols=("BTC",), venues=("venue",), startup_delay_seconds=0,
                                collect=collect, writer_lock_path=path)
    contender = InterProcessFileLock(path)
    collector.start()
    try:
        assert entered.wait(1)
        collector.stop(timeout=0.001)
        assert collector._thread.is_alive()
        assert collector.status()["writer"] is True
        assert contender.acquire(timeout=0) is False
    finally:
        release.set()
        collector.stop(timeout=2)
        contender.release()
    assert collector.status()["writer"] is False
    assert contender.acquire(timeout=0) is True
    contender.release()


def test_collector_stop_does_not_start_queued_symbol_or_post_cycle_work(tmp_path, monkeypatch) -> None:
    import app.services.collector as collector_module
    entered = {symbol: Event() for symbol in ("BTC", "ETH", "SOL")}
    release, post_cycle = Event(), Event()
    monkeypatch.setattr(collector_module, "load_public_quotes", lambda: None)

    def collect(symbol, *args):
        entered[symbol].set()
        assert release.wait(2)
        return object()

    collector = MarketCollector(symbols=("BTC", "ETH", "SOL"), venues=("venue",),
                                startup_delay_seconds=0, collect=collect,
                                writer_lock_path=tmp_path / "collector.lock", after_cycle=post_cycle.set)
    collector.start()
    try:
        assert entered["BTC"].wait(1) and entered["ETH"].wait(1)
        collector.stop(timeout=0.001)
    finally:
        release.set()
        collector.stop(timeout=2)
    assert not entered["SOL"].is_set()
    assert not post_cycle.is_set()


def test_default_collector_protects_the_initial_interactive_window(tmp_path) -> None:
    collector = MarketCollector(
        symbols=("BTC",),
        venues=("deribit",),
        writer_lock_path=tmp_path / "collector.lock",
    )

    assert collector.startup_delay_seconds >= 15.0
    assert collector.max_foreground_deferral_seconds >= 30.0


def test_collector_warms_every_symbol_and_stops_cleanly(tmp_path) -> None:
    calls: list[tuple[str, tuple[str, ...], str, int | None]] = []

    def collect(symbol: str, venues: list[str], session: str, since: int | None):
        calls.append((symbol, tuple(venues), session, since))
        return object()

    collector = MarketCollector(
        symbols=("btc", "eth"), venues=("venue",), interval_seconds=60,
        startup_delay_seconds=0, collect=collect,
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.start()
    deadline = monotonic() + 2
    while len(calls) < 2 and monotonic() < deadline:
        sleep(0.01)
    collector.stop()

    assert [call[0] for call in calls] == ["BTC", "ETH"]
    assert all(call[1] == ("venue",) and call[2] == "collector" for call in calls)
    assert all(isinstance(call[3], int) for call in calls)
    assert collector.status()["running"] is False
    assert set(collector.status()["last_success"]) == {"BTC", "ETH"}


def test_collector_isolates_symbol_failures(tmp_path) -> None:
    calls: list[str] = []

    def collect(symbol: str, venues: list[str], session: str, since: int | None):
        calls.append(symbol)
        if symbol == "BTC":
            raise RuntimeError("provider unavailable")
        return object()

    collector = MarketCollector(
        symbols=("BTC", "ETH"), venues=("venue",), interval_seconds=60,
        startup_delay_seconds=0, collect=collect,
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.start()
    deadline = monotonic() + 2
    while len(calls) < 2 and monotonic() < deadline:
        sleep(0.01)
    collector.stop()
    status = collector.status()

    assert calls == ["BTC", "ETH"]
    assert status["last_error"] == {"BTC": "RuntimeError"}
    assert "ETH" in status["last_success"]


def test_collector_supervisor_restarts_after_cycle_level_failure(tmp_path) -> None:
    collector = MarketCollector(
        symbols=(), venues=("venue",), interval_seconds=60,
        startup_delay_seconds=0, collect=lambda *_: object(),
        writer_lock_path=tmp_path / "collector.lock",
    )
    attempts: list[int] = []

    def failing_loop() -> None:
        attempts.append(len(attempts) + 1)
        raise RuntimeError("cycle publication failed")

    collector._run = failing_loop  # type: ignore[method-assign]
    collector.start()
    deadline = monotonic() + 2.5
    while len(attempts) < 2 and monotonic() < deadline:
        sleep(0.01)
    collector.stop()

    status = collector.status()
    assert len(attempts) >= 2
    assert status["supervisor_restarts"] >= 2
    assert status["last_fatal_error"] == "RuntimeError"
    assert status["last_fatal_error_detail"] == "cycle publication failed"


def test_collector_schedules_bounded_full_universe_refresh(tmp_path) -> None:
    scheduled: list[tuple[tuple[str, ...], str, int]] = []

    collector = MarketCollector(
        symbols=(), venues=("deribit", "bybit"), interval_seconds=60,
        startup_delay_seconds=0, collect=lambda *_: object(),
        schedule_universe=lambda venues, session, since: scheduled.append((tuple(venues), session, since)),
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.start()
    deadline = monotonic() + 2
    while not scheduled and monotonic() < deadline:
        sleep(0.01)
    collector.stop()

    assert scheduled
    assert scheduled[0][0] == ("deribit", "bybit")
    assert scheduled[0][1] == "collector"
    assert isinstance(scheduled[0][2], int)


def test_universe_starts_before_slowest_priority_symbol_finishes(tmp_path) -> None:
    release_slow = Event()
    slow_started = Event()
    universe_started = Event()

    def collect(symbol: str, *_: object) -> object:
        if symbol == "ETH":
            slow_started.set()
            release_slow.wait(2)
        return object()

    collector = MarketCollector(
        symbols=("BTC", "ETH"), venues=("deribit",), interval_seconds=60,
        startup_delay_seconds=0, collect=collect,
        schedule_universe=lambda *_: universe_started.set(),
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.start()
    try:
        assert slow_started.wait(1)
        assert universe_started.wait(1)
        assert "ETH" not in collector.status()["last_success"]
    finally:
        release_slow.set()
        collector.stop()


def test_collector_reports_observation_time_and_actual_venues(tmp_path) -> None:
    trades = pd.DataFrame({
        "exchange": ["okx", "derive"],
        "timestamp": ["2026-08-14T18:00:00Z", "2026-08-14T18:01:00Z"],
    })
    trades.attrs["fresh_exchanges"] = ("okx", "derive")
    collector = MarketCollector(
        symbols=("BTC",), venues=("okx", "derive"), interval_seconds=60,
        startup_delay_seconds=0, collect=lambda *_: (object(), trades),
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.start()
    deadline = monotonic() + 2
    while "BTC" not in collector.status()["last_success"] and monotonic() < deadline:
        sleep(0.01)
    collector.stop()
    status = collector.status()
    assert status["last_observed_at"]["BTC"] == "2026-08-14T18:01:00+00:00"
    assert status["observed_venues"]["BTC"] == ["derive", "okx"]
    assert status["observed_rows"]["BTC"] == 2


def test_collector_does_not_report_retained_fallback_as_fresh(tmp_path) -> None:
    retained = pd.DataFrame({
        "exchange": ["deribit"],
        "timestamp": ["2026-08-14T18:00:00Z"],
    })
    collector = MarketCollector(
        symbols=("BTC",),
        venues=("deribit",),
        interval_seconds=60,
        startup_delay_seconds=0,
        collect=lambda *_: (object(), retained),
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.start()
    deadline = monotonic() + 1
    while "BTC" not in collector.status()["last_error"] and monotonic() < deadline:
        sleep(0.01)
    collector.stop()

    status = collector.status()
    assert status["last_error"] == {"BTC": "RuntimeError"}
    assert status["last_success"] == {}


def test_collector_does_not_publish_retained_chain_as_fresh(tmp_path, monkeypatch) -> None:
    published: list[pd.DataFrame] = []
    monkeypatch.setattr(
        "app.services.collector.publish_market_chain_observations",
        lambda _venues, frames: published.extend(frames),
    )
    chain = pd.DataFrame({"exchange": ["deribit"], "instrument": ["BTC-30AUG26-65000-C"]})
    chain.attrs["fresh_exchanges"] = ()

    class Snapshot:
        pass

    snapshot = Snapshot()
    snapshot.chain = chain
    collector = MarketCollector(
        symbols=("BTC",), venues=("deribit",), interval_seconds=60,
        startup_delay_seconds=0, collect=lambda *_: (snapshot, pd.DataFrame()),
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.start()
    deadline = monotonic() + 1
    while "BTC" not in collector.status()["last_error"] and monotonic() < deadline:
        sleep(0.01)
    collector.stop()

    assert not published
    assert collector.status()["last_success"] == {}


def test_collector_publishes_fresh_chain_when_tape_is_quiet(tmp_path, monkeypatch) -> None:
    published: list[pd.DataFrame] = []
    monkeypatch.setattr(
        "app.services.collector.publish_market_chain_observations",
        lambda _venues, frames: published.extend(frames),
    )

    class Snapshot:
        chain = pd.DataFrame({
            "exchange": ["deribit"],
            "underlying": ["BTC"],
            "instrument": ["BTC-30AUG26-65000-C"],
        })

    collector = MarketCollector(
        symbols=("BTC",), venues=("deribit",), interval_seconds=60,
        startup_delay_seconds=0,
        collect=lambda *_: (Snapshot(), pd.DataFrame()),
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.start()
    deadline = monotonic() + 2
    while "BTC" not in collector.status()["last_success"] and monotonic() < deadline:
        sleep(0.01)
    collector.stop()

    assert collector.status()["last_error"] == {}
    assert published and published[0].iloc[0]["exchange"] == "deribit"


def test_frontend_polling_cannot_starve_collection(tmp_path) -> None:
    calls: list[str] = []

    collector = MarketCollector(
        symbols=("BTC",),
        venues=("deribit",),
        interval_seconds=60,
        startup_delay_seconds=0,
        foreground_quiet_seconds=60,
        max_foreground_deferral_seconds=0.05,
        collect=lambda symbol, *_: calls.append(symbol) or object(),
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.note_foreground_activity()
    collector.start()
    deadline = monotonic() + 1
    while not calls and monotonic() < deadline:
        collector.note_foreground_activity()
        sleep(0.01)
    collector.stop()

    assert calls == ["BTC"]


def test_long_tail_cannot_starve_priority_collection(tmp_path, monkeypatch) -> None:
    import app.services.collector as collector_module

    entered = Event()
    monkeypatch.setattr(collector_module, "load_public_quotes", lambda: None)
    monkeypatch.setattr(collector_module, "multi_asset_refresh_status", lambda: {"running": True})
    collector = MarketCollector(
        symbols=("BTC",), venues=("deribit",), startup_delay_seconds=0,
        max_foreground_deferral_seconds=0.05,
        collect=lambda *_: entered.set() or object(),
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.start()
    try:
        assert entered.wait(1), "A slow long-tail job must not postpone priority quotes indefinitely"
    finally:
        collector.stop()


def test_collector_uses_rest_only_for_fallback_and_reconciliation(tmp_path, monkeypatch) -> None:
    calls: list[tuple[str, ...]] = []
    acknowledgements: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        "app.services.collector.publish_market_chain_observations", lambda *_args: None
    )
    monkeypatch.setattr(
        "app.services.collector.publish_market_flow_observations",
        lambda *_args, **_kwargs: None,
    )

    class Snapshot:
        chain = pd.DataFrame({
            "exchange": ["deribit"],
            "underlying": ["BTC"],
            "instrument": ["BTC-30AUG26-65000-C"],
        })

    def collect(_symbol, _venues, _session, _since, *, trade_exchanges):
        calls.append(tuple(trade_exchanges))
        trades = pd.DataFrame({
            "exchange": ["deribit"],
            "timestamp": ["2026-08-16T10:00:00Z"],
        })
        trades.attrs["fresh_exchanges"] = ("deribit",)
        trades.attrs["checked_exchanges"] = ("deribit", "bit")
        trades.attrs['trade_coverage'] = {'deribit': {'complete': True, 'since': _since, 'until': _since + 1000}}
        return Snapshot(), trades

    collector = MarketCollector(
        symbols=("BTC",),
        venues=("deribit", "bybit", "bit"),
        interval_seconds=60,
        startup_delay_seconds=0,
        collect=collect,
        hybrid_trade_routing=True,
        delivery_plan=lambda _venues: {
            "websocket_primary_venues": ["deribit", "bybit"],
            "rest_fallback_venues": ["bit"],
            "reconciliation_venues": ["deribit"],
            "rest_trade_venues": ["bit", "deribit"],
            "generation_by_venue": {'deribit': 1},
            "gap_revision_by_venue": {'deribit': 0},
        },
        acknowledge_reconciliation=lambda venues: acknowledgements.append(tuple(venues)),
        writer_lock_path=tmp_path / "collector.lock",
    )
    collector.start()
    deadline = monotonic() + 2
    while not calls and monotonic() < deadline:
        sleep(0.01)
    collector.stop()

    assert calls == [("bit", "deribit")]
    assert len(acknowledgements) == 1
    proof = acknowledgements[0][0]
    assert proof['venue'] == 'deribit' and proof['underlying'] == 'BTC'
    assert proof['complete'] is True and proof['generation'] == 1 and proof['gap_revision'] == 0
    assert collector.status()["trade_delivery"]["websocket_primary_venues"] == [
        "deribit",
        "bybit",
    ]
