import logging

import pytest

from app.data.connectors.paradex import ParadexConnector


@pytest.mark.parametrize("payload", [
    {"e": "trade", "s": "BTC-250926-70000-C"},
    {"topic": "publicTrade.BTC", "data": [{"i": "BTC-250926-70000-C"}]},
    {"arg": {"channel": "trades"}, "data": [{"instId": "BTC-USD-250926-70000-C"}]},
    {"event": "update", "channel": "options.ul_trades", "result": [{"contract": "BTC-250926-70000-C"}]},
    {"method": "subscription", "params": {"data": {"market": "BTC-250926-70000-C"}}},
    {"type": "trades", "sy": "BTCUSD"},
])
def test_websocket_recognizes_supported_market_payload_shapes(payload) -> None:
    assert ParadexConnector._ws_is_market_message(payload)


def test_websocket_failure_backoff_is_shared_and_logs_once_per_window(monkeypatch, caplog) -> None:
    connector = ParadexConnector({})
    moments = iter((10.0, 10.1, 10.1, 11.0, 11.0, 11.1))
    monkeypatch.setattr("app.data.connectors.base_connector.monotonic", lambda: next(moments))
    monkeypatch.setattr("app.data.connectors.base_connector.random.uniform", lambda *_args: 1.0)

    with caplog.at_level(logging.WARNING, logger="app.data.connectors.base_connector"):
        connector._ws_record_failure(OSError("handshake failed"))
        connector._ws_record_failure(OSError("handshake failed"))

    assert [record.message for record in caplog.records] == ["paradex WebSocket failure (OSError)"]
    assert connector._ws_retry_wait() == pytest.approx(0.9)
    assert connector._ws_retry_wait() == 0.0
    assert connector._ws_retry_wait() == pytest.approx(1.0)

    connector._ws_record_failure(OSError("handshake failed"))

    assert connector._ws_reconnect_attempts == 2
    assert connector._ws_failure_backoff_seconds == 2.0


def test_websocket_real_message_resets_shared_failure_state(monkeypatch) -> None:
    connector = ParadexConnector({})
    connector._ws_record_failure(OSError("handshake failed"))
    connector._ws_retry_at = 0.0
    received: list[dict] = []
    backoffs_after_ack: list[float] = []

    class Socket:
        connected = True

    class WebSocketApp:
        def __init__(self, _url, **callbacks) -> None:
            self.sock = Socket()
            self.callbacks = callbacks

        def send(self, _message: str) -> None:
            pass

        def run_forever(self, **_kwargs) -> None:
            self.callbacks["on_open"](self)
            self.callbacks["on_message"](self, '{"jsonrpc": "2.0", "result": null, "id": 1}')
            backoffs_after_ack.append(connector._ws_failure_backoff_seconds)
            self.callbacks["on_message"](
                self,
                '{"method": "subscription", "params": {"channel": "trades.BTC", "data": {"id": "1"}}}',
            )
            connector._ws_stop.set()

    monkeypatch.setattr("app.data.connectors.base_connector.websocket.WebSocketApp", WebSocketApp)
    thread = connector._websocket("wss://example.invalid", {"method": "subscribe"}, received.append)
    thread.join(timeout=1.0)

    assert not thread.is_alive()
    assert backoffs_after_ack == [1.0]
    assert received[-1] == {
        "method": "subscription",
        "params": {"channel": "trades.BTC", "data": {"id": "1"}},
    }
    assert connector._ws_failure_backoff_seconds == 0.0
    assert connector._ws_reconnect_attempts == 0
    assert connector.websocket_status()["last_error"] is None


def test_websocket_failure_circuit_is_connector_local() -> None:
    failing = ParadexConnector({})
    unaffected = ParadexConnector({})

    failing._ws_record_failure(OSError("handshake failed"))

    assert failing._ws_retry_wait() > 0
    assert unaffected._ws_retry_wait() == 0.0


def test_rejected_market_payloads_do_not_reset_health_and_logs_are_bounded(monkeypatch, caplog):
    connector = ParadexConnector({})
    errors_seen = []
    clock = [10.0]
    monkeypatch.setattr("app.data.connectors.base_connector.monotonic", lambda: clock[0])

    class Socket:
        connected = True

    class WebSocketApp:
        def __init__(self, url, **callbacks):
            self.sock, self.callbacks = Socket(), callbacks

        def send(self, message):
            pass

        def run_forever(self, **kwargs):
            self.callbacks["on_open"](self)
            for _ in range(100):
                self.callbacks["on_message"](self, '{"data":{"reject":true}}')
            errors_seen.append(connector.websocket_status()["last_error"])
            clock[0] = 71.0
            self.callbacks["on_message"](self, '{"data":{"reject":true}}')
            self.callbacks["on_message"](self, '{"data":{"valid":true}}')
            errors_seen.append(connector.websocket_status()["last_error"])
            connector._ws_stop.set()

    def accept(payload):
        if payload["data"].get("reject"):
            raise ValueError("invalid quote")

    monkeypatch.setattr("app.data.connectors.base_connector.websocket.WebSocketApp", WebSocketApp)
    with caplog.at_level(logging.WARNING, logger="app.data.connectors.base_connector"):
        worker = connector._websocket("wss://example.invalid", {}, accept)
        worker.join(2)
    assert not worker.is_alive()
    assert "invalid quote" in errors_seen[0] and errors_seen[1] is None
    summaries = [r.message for r in caplog.records if "callback rejected" in r.message]
    assert len(summaries) == 2
    assert "100 message(s)" in summaries[1]
