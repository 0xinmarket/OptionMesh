from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import RLock
from typing import Callable

import pandas as pd

from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, numeric, option_parts, utc_timestamp


class BinanceConnector(BaseConnector):
    exchange = "binance"
    rest_url = "https://eapi.binance.com"
    # The current Options SDK routes public market streams through the
    # ``public`` path. Trade updates are asset-wide ``optionTrade`` streams
    # (for example ``btcusdt@optionTrade``), not per-contract ``@trade``
    # streams on the retired eoptions path.
    ws_url = "wss://fstream.binance.com/public/ws"

    def __init__(self, _: dict[str, str] | None = None) -> None:
        super().__init__()
        self._market_cache: dict[str, tuple[float, object]] = {}
        self._market_backoff_until: dict[str, float] = {}
        self._market_failure_count: dict[str, int] = {}
        self._market_cache_lock = RLock()
        self._oi_cache_lock = RLock()
        self._oi_cache: dict[tuple[str, str], tuple[float, dict[str, tuple[float, pd.Timestamp]]]] = {}
        self._oi_pending: set[tuple[str, str]] = set()
        self._oi_retry_after: dict[tuple[str, str], float] = {}
        self._oi_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="binance-option-oi")

    def request_stop(self) -> None:
        super().request_stop()
        with self._oi_cache_lock:
            self._oi_executor.shutdown(wait=False, cancel_futures=True)

    def _refresh_open_interest(self, key: tuple[str, str]) -> None:
        try:
            if self._ws_stop.is_set():
                return
            # Keep OI requests off the chain's critical path and off its shared
            # requests.Session: Binance requires one request per expiry.
            client = BinanceConnector({})
            try:
                payload = client._market(
                    "/eapi/v1/openInterest", {"underlyingAsset": key[0], "expiration": key[1]}
                )
            finally:
                client.close()
            rows = payload if isinstance(payload, list) else []
            values = {
                str(row["symbol"]): (numeric(row.get("sumOpenInterest")), utc_timestamp(row.get("timestamp")))
                for row in rows if isinstance(row, dict) and row.get("symbol")
            }
            with self._oi_cache_lock:
                self._oi_cache[key] = (time.monotonic(), values)
                self._oi_retry_after.pop(key, None)
        except (ConnectorError, KeyError, TypeError, ValueError):
            with self._oi_cache_lock:
                self._oi_retry_after[key] = time.monotonic() + 60.0
        finally:
            with self._oi_cache_lock:
                self._oi_pending.discard(key)

    def _cached_open_interest(self, symbol: str, expiries: set[str]) -> dict[str, tuple[float, pd.Timestamp]]:
        now = time.monotonic()
        values: dict[str, tuple[float, pd.Timestamp]] = {}
        with self._oi_cache_lock:
            for expiry in sorted(expiries):
                key = (symbol.upper(), expiry)
                cached = self._oi_cache.get(key)
                if cached:
                    values.update(cached[1])
                if not self._ws_stop.is_set() and (cached is None or now - cached[0] >= 300.0) and key not in self._oi_pending and now >= self._oi_retry_after.get(key, 0.0):
                    self._oi_pending.add(key)
                    self._oi_executor.submit(self._refresh_open_interest, key)
        return values

    def open_interest_snapshot(self, symbol: str, expiries: set[str]) -> dict[str, tuple[float, pd.Timestamp]]:
        """Return only reported contract OI; queue missing expiries without delaying prints."""
        current_date = datetime.now(timezone.utc).strftime("%y%m%d")
        return self._cached_open_interest(symbol, {date for date in expiries if len(date) == 6 and date.isdigit() and date >= current_date})

    def _cached_market(self, path: str, ttl_seconds: float) -> object:
        now = time.monotonic()
        with self._market_cache_lock:
            cached = self._market_cache.get(path)
            if cached and now - cached[0] < ttl_seconds:
                return cached[1]
            if now < self._market_backoff_until.get(path, 0.0):
                if cached:
                    return cached[1]
                raise ConnectorError("Binance public endpoint is temporarily throttled; waiting before retry.")
            try:
                value = self._market(path)
            except ConnectorError:
                failures = self._market_failure_count.get(path, 0) + 1
                self._market_failure_count[path] = failures
                self._market_backoff_until[path] = now + min(900.0, 60.0 * (2 ** (failures - 1)))
                if cached:
                    return cached[1]
                raise
            self._market_failure_count.pop(path, None)
            self._market_backoff_until.pop(path, None)
            # This clock belongs to the received payload, not each later cache read.
            if isinstance(value, list):
                received = utc_timestamp()
                value = [{**item, '_received_at': received} if isinstance(item, dict) else item for item in value]
            self._market_cache[path] = (now, value)
            return value

    def list_instruments(self) -> pd.DataFrame:
        exchange_info = self._cached_market("/eapi/v1/exchangeInfo", 300.0)
        entries = exchange_info.get("optionSymbols", exchange_info.get("symbols", [])) if isinstance(exchange_info, dict) else []
        rows = []
        for item in entries:
            instrument = str(item.get("symbol", ""))
            underlying = str(item.get("underlying") or item.get("underlyingAsset") or instrument.split("-")[0]).upper()
            parts = option_parts(instrument, underlying)
            rows.append({"exchange": self.exchange, "instrument": instrument, **parts,
                         "quote_currency": str(item.get("quoteAsset", "")),
                         "settlement_currency": str(item.get("settleAsset", item.get("quoteAsset", "")))})
        frame = pd.DataFrame(rows, columns=["exchange", "instrument", "underlying", "expiry", "strike", "option_type", "quote_currency", "settlement_currency"])
        frame.attrs["coverage_complete"] = True
        return frame

    def _market(self, path: str, params: dict[str, str] | None = None) -> object:
        payload = self._get(f"{self.rest_url}{path}", params=params)
        if isinstance(payload, dict) and payload.get("code") not in (None, 0):
            raise ConnectorError(f"Binance options market data error: {payload}")
        return payload

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        # Both endpoints return a venue-wide snapshot. Reuse that snapshot for
        # every requested underlying instead of spending the rate limit once
        # per asset (which can trigger Binance HTTP 418 bans).
        payload = self._cached_market("/eapi/v1/ticker", 60.0)
        marks_payload = self._cached_market("/eapi/v1/mark", 60.0)
        exchange_info = self._cached_market("/eapi/v1/exchangeInfo", 300.0)
        instruments = exchange_info.get("optionSymbols", exchange_info.get("symbols", [])) if isinstance(exchange_info, dict) else []
        multipliers = {
            str(item.get("symbol")): numeric(item.get("contractSize") or item.get("contractMultiplier") or item.get("unit"))
            for item in instruments
        }
        entries = payload if isinstance(payload, list) else []
        marks = marks_payload if isinstance(marks_payload, list) else []
        mark_by_instrument = {str(item.get("symbol")): item for item in marks}
        selected = [item for item in entries if str(item.get("symbol", "")).startswith(f"{symbol.upper()}-")]
        expiries = {option_parts(str(item["symbol"]), symbol)["expiry"] for item in selected}
        oi_by_instrument = self.open_interest_snapshot(symbol, expiries)
        rows = []
        for item in selected:
            instrument = item.get("symbol", "")
            if not instrument.startswith(f"{symbol.upper()}-"):
                continue
            parts = option_parts(instrument, symbol)
            if expiry and parts["expiry"] != expiry:
                continue
            mark = mark_by_instrument.get(str(instrument), {})
            oi, oi_at = oi_by_instrument.get(str(instrument), (float("nan"), pd.NaT))
            observed = utc_timestamp(item['time']) if item.get('time') is not None else item.get('_received_at', pd.NaT)
            rows.append({"exchange": self.exchange, "instrument": instrument, **parts, "bid": numeric(item.get("bidPrice")), "ask": numeric(item.get("askPrice")), "mark": numeric(mark.get("markPrice") or item.get("markPrice")), "last": numeric(item.get("lastPrice")), "mark_iv": iv_percent(mark.get("markIV") or item.get("markIV"), "fraction"), "open_interest": oi, "open_interest_observed_at": oi_at, "volume_24h": numeric(item.get("volume")), "underlying_price": numeric(mark.get("underlyingPrice") or item.get("underlyingPrice")), "contract_multiplier": multipliers.get(instrument, float("nan")), "price_currency": "USDT", "quote_currency": "USDT", "timestamp": observed,
                         "received_timestamp": item.get('_received_at', pd.NaT),
                         "timestamp_source": 'BINANCE_TICKER_TIME' if item.get('time') is not None else 'LOCAL_RECEIVED_TIME',
                         "iv_observed_at": utc_timestamp(mark['time']) if mark.get('time') is not None else mark.get('_received_at', pd.NaT)})
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        if chain.empty:
            return empty_trades()
        # Binance's endpoint is instrument-scoped. Sample the most actively
        # traded contracts instead of the first (lexicographic) chain row,
        # which can be expired or have no recent prints. The bounded fan-out
        # keeps rate-limit use predictable while covering both calls and puts.
        ranked = chain.copy()
        ranked["_volume"] = pd.to_numeric(ranked.get("volume_24h"), errors="coerce").fillna(0)
        ranked = ranked.sort_values("_volume", ascending=False)
        selected: list[str] = []
        for option_type in ("C", "P"):
            typed = ranked.loc[ranked["option_type"].astype(str).str.upper().eq(option_type)]
            selected.extend(typed["instrument"].dropna().astype(str).head(6).tolist())
        if not selected:
            selected = ranked["instrument"].dropna().astype(str).head(12).tolist()
        rows = []
        for instrument in dict.fromkeys(selected):
            try:
                payload = self._market("/eapi/v1/trades", {"symbol": instrument, "limit": "100"})
            except ConnectorError:
                continue
            for item in payload if isinstance(payload, list) else []:
                timestamp = utc_timestamp(item.get("time"))
                if since is not None and int(timestamp.timestamp() * 1000) < since:
                    continue
                parts = option_parts(instrument, symbol)
                rows.append({
                    "exchange": self.exchange,
                    "trade_id": str(item.get("id", "")),
                    "instrument": instrument,
                    **parts,
                    "price": numeric(item.get("price")),
                    "size": numeric(item.get("qty")),
                    "side": "BUY" if item.get("isBuyerMaker") is False else "SELL",
                    "mark_iv": float("nan"),
                    "timestamp": timestamp,
                })
        return pd.DataFrame(rows) if rows else empty_trades()

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        return chain[[column for column in ["exchange", "instrument", "underlying", "expiry", "strike", "option_type", "open_interest", "timestamp"] if column in chain]]

    def subscribe_orderbook(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(self.ws_url, {"method": "SUBSCRIBE", "params": [f"{symbol.lower()}@depth10@100ms"], "id": 1}, callback)

    def subscribe_trades(self, symbol: str, callback: Callable[[dict], None]):
        root = symbol.split("-")[0].lower()
        if not root.endswith("usdt"):
            root = f"{root}usdt"
        return self._websocket(
            self.ws_url,
            {"method": "SUBSCRIBE", "params": [f"{root}@optionTrade"], "id": 2},
            callback,
        )
