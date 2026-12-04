"""Exchange-neutral market-data connector contract."""
from __future__ import annotations

import json
import logging
import random
import threading
from datetime import datetime, timezone
from abc import ABC, abstractmethod
from contextlib import contextmanager
from time import monotonic
from typing import Callable
from urllib.parse import urlsplit

import pandas as pd
import requests
import websocket

from app.core.config import APP_CONFIG
from app.core.capabilities import ConnectorCapabilities

LOG = logging.getLogger(__name__)
_SENSITIVE_PARAMETER_NAMES = frozenset({
    "api_key", "apikey", "api-secret", "client_id", "client_secret",
    "passphrase", "secret", "secret_key", "signature", "timestamp",
})


class ConnectorError(RuntimeError):
    pass


class BaseConnector(ABC):
    exchange: str

    def __init__(self, _: dict[str, str] | None = None) -> None:
        self.session = requests.Session()
        self.raw_events: list[dict[str, object]] = []
        self._ws_stop = threading.Event()
        self._ws_lock = threading.RLock()
        self._ws_apps: set[websocket.WebSocketApp] = set()
        self._ws_connected_apps: set[websocket.WebSocketApp] = set()
        self._ws_threads: set[threading.Thread] = set()
        self._ws_state = "STOPPED"
        self._ws_connected_at: str | None = None
        self._ws_last_message_at: str | None = None
        self._ws_last_activity_at: str | None = None
        self._ws_last_ping_at: str | None = None
        self._ws_last_pong_at: str | None = None
        self._ws_pong_count = 0
        self._ws_last_error: str | None = None
        self._ws_last_close_code: int | None = None
        self._ws_last_close_reason: str | None = None
        self._ws_reconnect_attempts = 0
        self._ws_failure_backoff_seconds = 0.0
        self._ws_retry_at = 0.0
        self._ws_retry_trial = False
        self._ws_last_failure_log: tuple[str, float] | None = None
        self._ws_callback_log_at = float("-inf")
        self._ws_callback_errors = 0
        self._ws_disconnect_count = 0
        self._ws_last_disconnect_at: str | None = None
        self._ws_total_connections = 0
        self._ws_subscription_states: dict[object, dict[str, object]] = {}
        self._request_scope = threading.local()

    @contextmanager
    def request_deadline(self, deadline: float):
        previous = getattr(self._request_scope, 'deadline', None)
        self._request_scope.deadline = deadline
        try:
            yield
        finally:
            self._request_scope.deadline = previous

    def _request_timeout(self) -> float:
        deadline = getattr(self._request_scope, 'deadline', None)
        remaining = deadline - monotonic() if deadline is not None else APP_CONFIG.request_timeout_seconds
        if remaining <= 0:
            raise ConnectorError(f'{self.exchange.title()} request budget expired before the next HTTP request.')
        return min(APP_CONFIG.request_timeout_seconds, remaining)

    @classmethod
    def capabilities(cls) -> ConnectorCapabilities:
        return ConnectorCapabilities()

    def request_stop(self) -> None:
        self._ws_stop.set()
        with self._ws_lock:
            self._ws_state = "STOPPED"

    def close(self) -> None:
        self.request_stop()
        deadline = monotonic() + 2.0
        with self._ws_lock:
            apps = list(self._ws_apps)
            threads = list(self._ws_threads)
        for app in apps:
            try:
                # Send CLOSE, but do not multiply the peer's three-second
                # acknowledgement wait across every managed subscription.
                app.close(timeout=0)
            except Exception:
                LOG.debug("Unable to close %s WebSocket cleanly", self.exchange)
        for thread in threads:
            if thread is not threading.current_thread():
                thread.join(timeout=max(0.0, deadline - monotonic()))
        self.session.close()

    def websocket_status(self) -> dict[str, object]:
        """Return transport state without exposing subscription payloads."""
        with self._ws_lock:
            self._ws_threads = {thread for thread in self._ws_threads if thread.is_alive()}
            workers = len(self._ws_threads)
            connected_apps = {
                app for app in self._ws_connected_apps
                if getattr(getattr(app, "sock", None), "connected", True)
            }
            self._ws_connected_apps = connected_apps
            connections = len(connected_apps)
            subscriptions = [self._ws_subscription_states.get(app, {}) for app in connected_apps]
            confirmed = bool(subscriptions) and all(item.get("confirmed") for item in subscriptions)
            if self._ws_stop.is_set():
                state = "STOPPED"
            elif workers and connections == workers:
                state = "CONNECTED"
            elif connections:
                state = "DEGRADED"
            elif workers:
                state = "RECONNECTING" if self._ws_state == "RECONNECTING" else "CONNECTING"
            else:
                state = "STOPPED"
            return {
                "state": state,
                "connected_at": self._ws_connected_at,
                "last_message_at": self._ws_last_message_at,
                "last_activity_at": self._ws_last_activity_at,
                "last_ping_at": self._ws_last_ping_at,
                "last_pong_at": self._ws_last_pong_at,
                "pong_count": self._ws_pong_count,
                "connections": connections,
                "workers": workers,
                "reconnect_attempts": self._ws_reconnect_attempts,
                "disconnect_count": self._ws_disconnect_count,
                "last_disconnect_at": self._ws_last_disconnect_at,
                "total_connections": self._ws_total_connections,
                "subscriptions_confirmed": confirmed,
                "subscription_state": "CONFIRMED" if confirmed else "REQUESTED" if connections else "DISCONNECTED",
                "last_error": self._ws_last_error,
                "last_close_code": self._ws_last_close_code,
                "last_close_reason": self._ws_last_close_reason,
            }

    def list_instruments(self) -> pd.DataFrame:
        """Discover listed option instruments without requiring credentials."""
        raise NotImplementedError

    def list_assets(self) -> tuple[str, ...]:
        frame = self.list_instruments()
        if frame.empty or "underlying" not in frame.columns:
            return ()
        return tuple(sorted(frame["underlying"].dropna().astype(str).str.upper().unique()))

    def get_underlying_quote(self, symbol: str) -> float | None:
        """Return a public underlying/index price when the venue exposes one.

        The generic fallback derives a median from the public option chain.
        Connectors with a lightweight index endpoint override this method so
        the top-bar ticker never requires a full catalog refresh.
        """
        frame = self.get_option_chain(symbol)
        if frame.empty or "underlying_price" not in frame.columns:
            return None
        values = pd.to_numeric(frame["underlying_price"], errors="coerce").dropna()
        values = values.loc[values.gt(0)]
        return float(values.median()) if not values.empty else None

    def drain_raw_events(self) -> list[dict[str, object]]:
        """Transfer one immutable batch while concurrent producers keep recording."""
        with self._ws_lock:
            events, self.raw_events = self.raw_events, []
        return events

    def _get(self, url: str, *, params: dict[str, str] | None = None, headers: dict[str, str] | None = None, record_raw: bool = True) -> object:
        if self._ws_stop.is_set():
            raise ConnectorError(f"{self.exchange.title()} connector is closed.")
        try:
            response = self.session.get(url, params=params, headers=headers, timeout=self._request_timeout())
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as error:
            # RequestException can echo a signed/private query string. Do not send
            # that material to the UI or logs where it could expose a credential.
            raise ConnectorError(f"{self.exchange.title()} request failed ({type(error).__name__}).") from error
        # Only unequivocally public responses may enter the Raw lake. This is
        # deliberately enforced here as well as by each private call site, so a
        # later connector cannot accidentally persist auth headers, signatures,
        # timestamps, or URL query strings in the immutable Raw lake.
        has_sensitive_params = any(str(name).lower() in _SENSITIVE_PARAMETER_NAMES for name in (params or {}))
        is_public_raw_event = record_raw and not headers and not has_sensitive_params and not urlsplit(url).query
        if is_public_raw_event:
            with self._ws_lock:
                self.raw_events.append({"url": url, "params": params or {}, "received_at": pd.Timestamp.now(tz="UTC").isoformat(), "payload": payload})
        return payload

    def _post_public(self, url: str, body: dict[str, object]) -> object:
        """POST a credential-free public RPC and retain its immutable payload."""
        if self._ws_stop.is_set():
            raise ConnectorError(f"{self.exchange.title()} connector is closed.")
        try:
            response = self.session.post(url, json=body, timeout=self._request_timeout())
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as error:
            raise ConnectorError(f"{self.exchange.title()} request failed ({type(error).__name__}).") from error
        with self._ws_lock:
            self.raw_events.append({
                "url": url,
                "body": body,
                "received_at": pd.Timestamp.now(tz="UTC").isoformat(),
                "payload": payload,
            })
        return payload

    def _ws_retry_wait(self) -> float:
        """Claim a connector-wide retry slot after a transport failure."""
        with self._ws_lock:
            if not self._ws_failure_backoff_seconds:
                return 0.0
            now = monotonic()
            wait = self._ws_retry_at - now
            if wait > 0:
                return wait
            # Let only one sharded worker make the next attempt immediately.
            self._ws_retry_trial = True
            self._ws_retry_at = now + self._ws_failure_backoff_seconds
            return 0.0

    def _ws_record_failure(self, error: object) -> None:
        """Open the shared circuit and coalesce repeated failure logs."""
        with self._ws_lock:
            now = monotonic()
            if self._ws_retry_trial or now >= self._ws_retry_at:
                self._ws_reconnect_attempts += 1
                self._ws_failure_backoff_seconds = min(
                    max(1.0, self._ws_failure_backoff_seconds * 2), 300.0,
                )
                self._ws_retry_at = now + self._ws_failure_backoff_seconds * random.uniform(0.8, 1.2)
            self._ws_retry_trial = False
            self._ws_state = "RECONNECTING"
            self._ws_last_error = f"{type(error).__name__}: {str(error)[:180]}"
            signature = type(error).__name__
            last_log = self._ws_last_failure_log
            if last_log and last_log[0] == signature and now < last_log[1]:
                return
            self._ws_last_failure_log = (signature, self._ws_retry_at)
            LOG.warning("%s WebSocket failure (%s)", self.exchange, signature)

    def _ws_reset_failures(self) -> None:
        with self._ws_lock:
            self._ws_reconnect_attempts = 0
            self._ws_failure_backoff_seconds = 0.0
            self._ws_retry_at = 0.0
            self._ws_retry_trial = False
            self._ws_last_failure_log = None
            if not str(self._ws_last_error or "").startswith("protocol:"):
                self._ws_last_error = None

    def _ws_acknowledge(self, socket: object, payload: dict) -> None:
        """Confirm only the request/channel actually acknowledged, not a pong."""
        state = self._ws_subscription_states.get(socket)
        if state is None:
            return
        messages = state['messages']
        result = payload.get('result')
        for key, request in messages.items():
            request_id = request.get('id', request.get('req_id'))
            response_id = payload.get('id', payload.get('req_id'))
            matched_id = request_id is not None and response_id is not None and str(request_id) == str(response_id)
            acknowledged = False
            if self.exchange == 'okx':
                if payload.get('event') == 'subscribe' and payload.get('arg') in request.get('args', []):
                    state['channels'].add(json.dumps(payload['arg'], sort_keys=True))
                acknowledged = all(json.dumps(arg, sort_keys=True) in state['channels'] for arg in request.get('args', []))
            elif self.exchange == 'bybit':
                acknowledged = payload.get('op') == 'subscribe' and payload.get('success') is True and (matched_id or len(messages) == 1)
                if payload.get('type') == 'COMMAND_RESP' and payload.get('success') is True:
                    data = payload.get('data') if isinstance(payload.get('data'), dict) else {}
                    state['channels'].update(data.get('successTopics', []))
                    acknowledged = bool(request.get('args')) and set(request['args']).issubset(state['channels'])
            elif self.exchange == 'bullish':
                acknowledged = matched_id and isinstance(result, dict) and str(result.get('responseCode')) == '200'
            elif self.exchange == 'gate':
                acknowledged = payload.get('event') == 'subscribe' and payload.get('channel') == request.get('channel') and isinstance(result, dict) and result.get('status') == 'success'
            elif self.exchange in {'deribit', 'derive', 'paradex'}:
                acknowledged = matched_id and 'result' in payload and not payload.get('error')
            elif self.exchange == 'thalex':
                expected = request.get('params', {}).get('channels', [])
                acknowledged = (matched_id and not payload.get('error') and bool(expected)
                                and isinstance(result, list) and set(expected).issubset(result))
            elif self.exchange == 'binance':
                acknowledged = matched_id and 'result' in payload and result is None
            elif self.exchange in {'delta', 'delta_global'} and payload.get('type') == 'subscriptions':
                channels = payload.get('channels', [])
                acknowledged = all(any(channel.get('name') == expected.get('name') and set(expected.get('symbols', [])).issubset(channel.get('symbols', [])) for channel in channels if isinstance(channel, dict)) for expected in request.get('payload', {}).get('channels', []))
            if acknowledged:
                state['acks'].add(key)
        state['confirmed'] = set(messages).issubset(state['acks'])
        if state['confirmed'] and str(self._ws_last_error or '').startswith('protocol:'):
            self._ws_last_error = None

    @staticmethod
    def _ws_protocol_error(payload: dict) -> object | None:
        error = payload.get('error')
        if payload.get('success') is False:
            error = payload.get('ret_msg') or payload.get('retMsg') or 'subscription rejected'
        data = payload.get('data')
        if payload.get('type') == 'COMMAND_RESP' and isinstance(data, dict) and data.get('failTopics'):
            error = 'subscription topics rejected'
        result = payload.get('result')
        if isinstance(result, dict) and result.get('responseCode') is not None and str(result['responseCode']) != '200':
            error = result.get('responseMessage') or f"responseCode={result['responseCode']}"
        if error is None and str(payload.get('event') or payload.get('type') or '').lower() == 'error':
            error = payload.get('msg') or payload.get('message') or payload.get('reason') or 'protocol error'
        return error

    def _ws_callback_failure(self, error: Exception) -> None:
        with self._ws_lock:
            self._ws_last_error = f"callback {type(error).__name__}: {str(error)[:180]}"
            self._ws_callback_errors += 1
            now = monotonic()
            if now - self._ws_callback_log_at < 60:
                return
            failures = self._ws_callback_errors
            self._ws_callback_errors = 0
            self._ws_callback_log_at = now
        LOG.warning("%s WebSocket callback rejected %s message(s): %s; repeats coalesced for 60s",
                    self.exchange, failures, self._ws_last_error, exc_info=True)

    @staticmethod
    def _ws_is_market_message(payload: dict[str, object]) -> bool:
        """Recognize payload-bearing market updates while ignoring control frames."""
        if str(payload.get("event") or "").lower() in {
            "subscribe", "subscribed", "unsubscribe", "unsubscribed", "ping", "pong", "heartbeat",
        }:
            return False
        data = payload.get("data")
        params = payload.get("params")
        result = payload.get("result")
        notification = payload.get("notification")
        return (
            isinstance(data, (dict, list)) and bool(data)
            or isinstance(params, dict) and isinstance(params.get("data"), (dict, list)) and bool(params["data"])
            or str(payload.get("event") or "").lower() == "update" and isinstance(result, (dict, list)) and bool(result)
            or bool(payload.get("e") and payload.get("s"))
            or str(payload.get("type") or "").lower() in {"trades", "all_trades"} and bool(payload.get("sy") or payload.get("symbol") or payload.get("trades"))
            or str(payload.get("channel_name") or "").startswith("ticker.") and isinstance(notification, dict) and bool(notification)
        )

    def update_websocket_subscriptions(self, messages: list[dict], desired: list[dict]) -> None:
        """Update an existing shard and its reconnect payload; keep one sender."""
        with self._ws_lock:
            previous = list(messages)
            messages[:] = desired
            apps = [app for app in self._ws_connected_apps if getattr(app, '_optionmesh_messages', None) is messages]
            for app in apps:
                state = self._ws_subscription_states[app]
                expected = {json.dumps(message, sort_keys=True): message for message in desired}
                state['acks'].intersection_update(expected)
                state['messages'] = expected
                state['confirmed'] = set(expected).issubset(state['acks'])
                removed = [message for message in previous if message not in desired]
                added = [message for message in desired if message not in previous]
                changes = []
                for message in removed:
                    if self.exchange == 'okx':
                        changes.append({**message, 'op': 'unsubscribe'})
                    elif self.exchange in {'paradex', 'derive'}:
                        changes.append({**message, 'method': 'unsubscribe', 'id': f"remove{message['id']}"})
                app._optionmesh_pending.extend([*changes, *added])
                app._optionmesh_wake.set()

    def _websocket(
        self,
        url: str,
        subscription: dict[str, object] | list[dict[str, object]],
        callback: Callable[[dict], None],
        *,
        heartbeat: dict[str, object] | str | None = None,
        heartbeat_interval: float = 20.0,
        subscription_interval: float = 0.0,
    ) -> threading.Thread:
        """Run a public subscription with connector-wide bounded reconnects."""

        def run() -> None:
            while not self._ws_stop.is_set():
                if (retry_wait := self._ws_retry_wait()) > 0:
                    self._ws_stop.wait(retry_wait)
                    continue
                failure_recorded = False

                def record_failure(error: object) -> None:
                    nonlocal failure_recorded
                    if failure_recorded:
                        return
                    failure_recorded = True
                    self._ws_record_failure(error)

                with self._ws_lock:
                    self._ws_state = "CONNECTING"
                def on_open(socket: websocket.WebSocketApp) -> None:
                    now = datetime.now(timezone.utc).isoformat()
                    with self._ws_lock:
                        self._ws_state = "CONNECTED"
                        self._ws_connected_apps.add(socket)
                        self._ws_connected_at = now
                        self._ws_last_activity_at = now
                        self._ws_total_connections += 1
                    messages = subscription if isinstance(subscription, list) else [subscription]
                    with self._ws_lock:
                        socket._optionmesh_messages = messages
                        socket._optionmesh_pending = list(messages)
                        socket._optionmesh_wake = threading.Event()
                        self._ws_subscription_states[socket] = {
                            'messages': {json.dumps(message, sort_keys=True): message for message in messages},
                            'acks': set(), 'channels': set(), 'confirmed': False,
                        }

                    def send_subscriptions() -> None:
                        """Pace subscriptions without blocking socket I/O.

                        ``websocket-client`` invokes ``on_open`` on the same
                        thread that receives frames and protocol pings.  A
                        venue such as Paradex can require hundreds of
                        instrument subscriptions; sleeping in this callback
                        prevented the client from answering the server ping and
                        forced a reconnect before setup completed.
                        """

                        while not self._ws_stop.is_set() and socket.sock and socket.sock.connected:
                            with self._ws_lock:
                                message = socket._optionmesh_pending.pop(0) if socket._optionmesh_pending else None
                                if message is None:
                                    socket._optionmesh_wake.clear()
                            if message is None:
                                socket._optionmesh_wake.wait(.5)
                                continue
                            try:
                                socket.send(json.dumps(message))
                            except Exception as error:
                                with self._ws_lock:
                                    self._ws_last_error = f"subscription {type(error).__name__}: {str(error)[:160]}"
                                return
                            if subscription_interval > 0 and self._ws_stop.wait(subscription_interval):
                                return

                    if len(messages) == 1 and subscription_interval <= 0:
                        # The ordinary one-message case is immediate and keeps
                        # deterministic connection semantics for small feeds.
                        socket.send(json.dumps(messages[0]))
                        socket._optionmesh_pending.clear()
                    else:
                        # Never hold the receive loop while a large catalogue
                        # is subscribed. This thread is connection-local and
                        # exits as soon as the socket closes or the connector
                        # stops.
                        threading.Thread(
                            target=send_subscriptions,
                            daemon=True,
                            name=f"{self.exchange}-ws-subscriptions",
                        ).start()
                    if heartbeat:
                        def send_heartbeat() -> None:
                            while not self._ws_stop.wait(max(5.0, heartbeat_interval)):
                                try:
                                    if not socket.sock or not socket.sock.connected:
                                        return
                                    socket.send(heartbeat if isinstance(heartbeat, str) else json.dumps(heartbeat))
                                    with self._ws_lock:
                                        self._ws_last_ping_at = datetime.now(timezone.utc).isoformat()
                                except Exception as error:
                                    with self._ws_lock:
                                        self._ws_last_error = f"heartbeat {type(error).__name__}: {str(error)[:160]}"
                                    return
                        threading.Thread(
                            target=send_heartbeat,
                            daemon=True,
                            name=f"{self.exchange}-ws-heartbeat",
                        ).start()

                def on_message(_: websocket.WebSocketApp, message: str) -> None:
                    now = datetime.now(timezone.utc).isoformat()
                    with self._ws_lock:
                        self._ws_last_activity_at = now
                    if message == "pong":
                        with self._ws_lock:
                            self._ws_last_message_at = now
                            self._ws_last_pong_at = now
                            self._ws_pong_count += 1
                        return
                    try:
                        decoded = json.loads(message)
                        if isinstance(decoded, dict):
                            with self._ws_lock:
                                self._ws_last_message_at = now
                                # Transport-level CONNECTED is insufficient:
                                # exchanges can accept the handshake and then
                                # reject a channel or subscription. Surface
                                # those protocol failures in the shared health
                                # payload instead of reporting a false healthy
                                # feed to every frontend module.
                                protocol_error = self._ws_protocol_error(decoded)
                                if protocol_error is not None:
                                    self._ws_last_error = f"protocol: {str(protocol_error)[:180]}"
                                    self._ws_subscription_states[_]['confirmed'] = False
                                    self._ws_subscription_states[_]['acks'].clear()
                                    self._ws_subscription_states[_]['channels'].clear()
                                else:
                                    self._ws_acknowledge(_, decoded)
                            callback(decoded)
                            if protocol_error is None and self._ws_is_market_message(decoded):
                                self._ws_reset_failures()
                    except Exception as error:
                        self._ws_callback_failure(error)

                def on_ping(_: websocket.WebSocketApp, __: bytes) -> None:
                    now = datetime.now(timezone.utc).isoformat()
                    with self._ws_lock:
                        self._ws_last_activity_at = now
                        self._ws_last_ping_at = now

                def on_pong(_: websocket.WebSocketApp, __: bytes) -> None:
                    now = datetime.now(timezone.utc).isoformat()
                    with self._ws_lock:
                        self._ws_last_activity_at = now
                        self._ws_last_pong_at = now
                        self._ws_pong_count += 1

                def on_error(_: websocket.WebSocketApp, error: object) -> None:
                    record_failure(error)

                def on_close(_: websocket.WebSocketApp, code: int | None, reason: str | None) -> None:
                    with self._ws_lock:
                        self._ws_connected_apps.discard(app)
                        self._ws_subscription_states.pop(app, None)
                        self._ws_disconnect_count += 1
                        self._ws_last_disconnect_at = datetime.now(timezone.utc).isoformat()
                        self._ws_last_close_code = code
                        self._ws_last_close_reason = str(reason or "")[:180] or None
                        if not self._ws_stop.is_set():
                            self._ws_state = "RECONNECTING"

                app = websocket.WebSocketApp(
                    url,
                    on_open=on_open,
                    on_message=on_message,
                    on_error=on_error,
                    on_close=on_close,
                    on_ping=on_ping,
                    on_pong=on_pong,
                )
                with self._ws_lock:
                    if self._ws_stop.is_set():
                        break
                    self._ws_apps.add(app)
                try:
                    app.run_forever(ping_interval=20, ping_timeout=10)
                except Exception as error:
                    # websocket-client may raise before invoking on_error (for
                    # example DNS/proxy/TLS setup failures). Never let that
                    # terminate the process-level subscription worker.
                    record_failure(error)
                finally:
                    with self._ws_lock:
                        self._ws_apps.discard(app)
                        self._ws_connected_apps.discard(app)
                        self._ws_subscription_states.pop(app, None)
                if self._ws_stop.is_set():
                    break
                if not failure_recorded:
                    record_failure(ConnectionError("WebSocket closed"))
            with self._ws_lock:
                if self._ws_stop.is_set():
                    self._ws_state = "STOPPED"
                self._ws_threads.discard(threading.current_thread())

        thread = threading.Thread(target=run, daemon=True, name=f"{self.exchange}-ws")
        with self._ws_lock:
            if self._ws_stop.is_set():
                raise ConnectorError(f"{self.exchange.title()} connector is closed.")
            self._ws_threads.add(thread)
            thread.start()
        return thread

    @abstractmethod
    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame: ...

    @abstractmethod
    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame: ...

    @abstractmethod
    def get_open_interest(self, symbol: str) -> pd.DataFrame: ...

    @abstractmethod
    def subscribe_orderbook(self, symbol: str, callback: Callable[[dict], None]) -> threading.Thread: ...

    @abstractmethod
    def subscribe_trades(self, symbol: str, callback: Callable[[dict], None]) -> threading.Thread: ...
