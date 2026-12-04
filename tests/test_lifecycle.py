from __future__ import annotations

from threading import Event
from time import monotonic
import asyncio
from types import SimpleNamespace

import pytest

from app import api
from app.data.connectors.manager import ConnectorManager


@pytest.fixture(autouse=True)
def isolated_connectors(monkeypatch):
    monkeypatch.setattr(api, "CONNECTORS", ConnectorManager())
    monkeypatch.setattr(api.MarketRepository, "_retention_stop", Event(), raising=False)
    monkeypatch.setattr(api, "_desktop_shutdown_complete", Event())
    monkeypatch.setattr(api, "_desktop_shutdown_requested", Event())


def test_shutdown_waits_for_active_chain_history_before_confirming(monkeypatch):
    from threading import Semaphore, Thread

    entered, release, stopped = Event(), Event(), Event()
    monkeypatch.setattr(api, "_chain_build_slots", Semaphore(1))
    monkeypatch.setattr(api, "_signal_market_services_stop", lambda: None)
    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "close", lambda: None)
    monkeypatch.setattr(api.CONNECTORS, "close_all", lambda: None)
    monkeypatch.setattr(api.MARKET_COLLECTOR, "stop", lambda **_: None)
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "close", lambda **_: None)
    monkeypatch.setattr(api, "wait_for_market_refreshes", lambda **_: None)

    def history():
        entered.set()
        assert release.wait(1)

    def shutdown():
        api._shutdown_market_services(timeout=1.)
        stopped.set()

    build = Thread(target=api._run_chain_view_job, args=(history,))
    build.start()
    assert entered.wait(1)
    closer = Thread(target=shutdown)
    closer.start()
    try:
        assert not stopped.wait(.05), "A closed UI must not acknowledge unfinished historical writes"
    finally:
        release.set()
        build.join(1)
        closer.join(1)
    assert stopped.is_set() and not build.is_alive() and not closer.is_alive()


def test_desktop_shutdown_cannot_request_server_exit_before_durable_drain(monkeypatch):
    calls = []
    def fail():
        calls.append("drain")
        raise RuntimeError("writer still owns pending facts")
    monkeypatch.setattr(api, "_shutdown_market_services", fail)
    monkeypatch.setattr(api, "_signal_market_services_stop", lambda: None)
    monkeypatch.setattr(api.app.state, "request_shutdown", lambda: calls.append("exit"), raising=False)
    with pytest.raises(RuntimeError, match="pending facts"):
        api._request_desktop_shutdown()
    assert calls == ["drain"] and not api._desktop_shutdown_complete.is_set()
    monkeypatch.setattr(api, "_shutdown_market_services", lambda: calls.append("recovered"))
    api._request_desktop_shutdown()
    assert calls == ["drain", "recovered", "exit"] and api._desktop_shutdown_complete.is_set()


def test_failed_desktop_drain_returns_explicit_error_without_exit(monkeypatch):
    monkeypatch.setattr(api, "_require_desktop_capability", lambda *_: None)
    monkeypatch.setattr(api, "_request_desktop_shutdown", lambda: (_ for _ in ()).throw(OSError("private/path")))
    with pytest.raises(api.HTTPException) as caught:
        asyncio.run(api.desktop_shutdown_route())
    assert caught.value.status_code == 503
    assert "pending facts are retained" in caught.value.detail
    assert "private/path" not in caught.value.detail


def test_idle_candle_subscriber_yields_to_shutdown_without_fifteen_second_wait(monkeypatch):
    closed = []
    monkeypatch.setattr(api, "_require_websocket_session", lambda _: None)
    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "subscribe", lambda *_: SimpleNamespace(close=lambda: closed.append("subscription")))
    class Socket:
        async def accept(self, **_): pass
        async def send_json(self, _): pass
        async def close(self, **kwargs): closed.append(kwargs["code"])
    async def scenario():
        stream = asyncio.create_task(api.realtime_candle_stream(Socket(), "BTC", "5m"))
        await asyncio.sleep(.02)
        api._desktop_shutdown_requested.set()
        await asyncio.wait_for(stream, timeout=.6)
    asyncio.run(scenario())
    assert closed == [1001, "subscription"]


def test_shutdown_signals_retention_before_factual_checkpoint(monkeypatch):
    seen = []
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "request_stop",
                        lambda: seen.append(api.MarketRepository._retention_stop.is_set()))
    api._signal_market_services_stop()
    assert seen == [True], "Background deletion must yield to the final durable writer"


def test_shutdown_stops_rest_producer_before_final_tape_flush(monkeypatch) -> None:
    calls: list[str] = []

    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "close", lambda: calls.append("candles"))
    monkeypatch.setattr(api.MARKET_COLLECTOR, "stop", lambda **_: calls.append("collector"))
    monkeypatch.setattr(api, "wait_for_market_refreshes", lambda **_: calls.append("background"))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "request_stop", lambda: None)
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "close", lambda **_kwargs: calls.append("tape"))
    monkeypatch.setattr(api.CONNECTORS, "close_all", lambda: calls.append("connectors"))

    api._shutdown_market_services()

    assert calls == ["candles", "connectors", "collector", "tape", "background"]


def test_shutdown_prioritizes_socket_quiescence_and_factual_drain(monkeypatch) -> None:
    """A slow derived rebuild must not consume the factual writer's budget."""
    calls = []
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "request_stop", lambda: None)
    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "close", lambda: None)
    monkeypatch.setattr(api.CONNECTORS, "close_all", lambda: calls.append("sockets"))
    monkeypatch.setattr(api.MARKET_COLLECTOR, "stop", lambda **_: calls.append("collector"))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "close", lambda **_: calls.append("facts"))
    def derived(**_):
        assert calls == ["sockets", "collector", "facts"]
        calls.append("derived")
    monkeypatch.setattr(api, "wait_for_market_refreshes", derived)
    monkeypatch.setattr(api, "_run_shutdown_step", lambda _name, callback, _deadline: callback())
    api._shutdown_market_services()
    assert calls[-1] == "derived"


def test_slow_collector_preserves_factual_writer_shutdown_budget(monkeypatch) -> None:
    clock = [0.]
    monkeypatch.setattr(api, "perf_counter", lambda: clock[0])
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "request_stop", lambda: None)
    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "close", lambda: None)
    monkeypatch.setattr(api.CONNECTORS, "close_all", lambda: None)
    monkeypatch.setattr(api, "wait_for_market_refreshes", lambda **_: None)
    monkeypatch.setattr(api, "_run_shutdown_step", lambda _name, callback, _deadline: callback())

    def busy_collector(*, timeout):
        clock[0] += timeout

    def factual_writer(*, timeout):
        assert timeout >= 32., "A derived collector must not consume the factual drain deadline"

    monkeypatch.setattr(api.MARKET_COLLECTOR, "stop", busy_collector)
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "close", factual_writer)
    api._shutdown_market_services(timeout=35.)


def test_shutdown_attempts_remaining_services_after_exception(monkeypatch) -> None:
    calls: list[str] = []

    def broken_candles() -> None:
        calls.append("candles")
        raise RuntimeError("boom")

    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "close", broken_candles)
    monkeypatch.setattr(api.MARKET_COLLECTOR, "stop", lambda **_: calls.append("collector"))
    monkeypatch.setattr(api, "wait_for_market_refreshes", lambda **_: calls.append("background"))
    monkeypatch.setattr(api.CONNECTORS, "close_all", lambda: calls.append("connectors"))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "request_stop", lambda: None)
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "close", lambda **_kwargs: calls.append("tape"))

    with pytest.raises(RuntimeError, match="public spot candle hub"):
        api._shutdown_market_services()

    assert calls == ["candles", "connectors", "collector", "tape", "background"]


def test_shutdown_signals_collector_before_waiting_for_first_closer(monkeypatch) -> None:
    signaled = Event()
    connectors_signaled = Event()
    seen = []
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "request_stop", lambda: None)
    monkeypatch.setattr(api.MARKET_COLLECTOR, "request_stop", signaled.set)
    monkeypatch.setattr(api.CONNECTORS, "request_stop", connectors_signaled.set)

    def first_closer():
        seen.append(signaled.is_set() and connectors_signaled.is_set())

    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "close", first_closer)
    monkeypatch.setattr(api.MARKET_COLLECTOR, "stop", lambda **_: None)
    monkeypatch.setattr(api, "wait_for_market_refreshes", lambda **_: None)
    monkeypatch.setattr(api.CONNECTORS, "close_all", lambda: None)
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "close", lambda **kwargs: None)
    api._shutdown_market_services()
    assert seen == [True], "slow closers must not postpone producer stop"


def test_shutdown_global_deadline_bounds_blocked_closer_and_attempts_all(monkeypatch) -> None:
    calls: list[str] = []
    release = Event()
    attempted = {name: Event() for name in ("candles", "collector", "background", "connectors", "tape")}

    def blocked_candles() -> None:
        calls.append("candles")
        attempted["candles"].set()
        release.wait(timeout=1)

    def closer(name: str):
        def run(**_kwargs) -> None:
            calls.append(name)
            attempted[name].set()

        return run

    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "request_stop", lambda: calls.append("signal"))
    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "close", blocked_candles)
    monkeypatch.setattr(api.MARKET_COLLECTOR, "stop", closer("collector"))
    monkeypatch.setattr(api, "wait_for_market_refreshes", closer("background"))
    monkeypatch.setattr(api.CONNECTORS, "close_all", closer("connectors"))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "close", closer("tape"))

    try:
        started = monotonic()
        with pytest.raises(RuntimeError, match="not confirmed"):
            api._shutdown_market_services(timeout=0.05)
        elapsed = monotonic() - started
    finally:
        release.set()

    assert elapsed < 0.3
    assert calls[0] == "signal"
    assert all(event.wait(timeout=0.3) for event in attempted.values())
