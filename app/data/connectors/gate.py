from __future__ import annotations

from math import isfinite
from time import monotonic
from typing import Callable

import pandas as pd

from app.core.capabilities import ConnectorCapabilities
from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, numeric, positive_or_one, utc_timestamp


class GateConnector(BaseConnector):
    """Gate options public REST/WebSocket connector.

    Gate option symbols use ``BTC_USDT-YYYYMMDD-STRIKE-C`` rather than the
    hyphen-only convention used by the original four venues, so parsing stays
    local to this adapter.
    """

    exchange = "gate"
    rest_url = "https://api.gateio.ws/api/v4"
    ws_url = "wss://op-ws.gateio.live/v4/ws"

    def __init__(self, _: dict[str, str] | None = None) -> None:
        super().__init__()
        self._volume_cache: dict[str, tuple[float, dict[str, float]]] = {}

    @classmethod
    def capabilities(cls) -> ConnectorCapabilities:
        return ConnectorCapabilities(candles=False)

    @staticmethod
    def _parts(name: object, fallback: str = "") -> dict[str, object]:
        values = str(name or "").upper().split("-")
        underlying = values[0].split("_")[0] if values else fallback.upper()
        try:
            strike = float(values[-2])
        except (IndexError, ValueError):
            strike = float("nan")
        return {
            "underlying": underlying or fallback.upper(),
            "expiry": values[-3] if len(values) >= 4 else "",
            "strike": strike,
            "option_type": values[-1] if values and values[-1] in {"C", "P"} else "",
        }

    def _public(self, path: str, params: dict[str, str] | None = None) -> list[dict]:
        payload = self._get(f"{self.rest_url}{path}", params=params)
        if not isinstance(payload, list):
            raise ConnectorError("Gate returned an unexpected public market-data response.")
        return [item for item in payload if isinstance(item, dict)]

    @staticmethod
    def trade_side(item: dict) -> str:
        for field in ("side", "role"):
            side = str(item.get(field) or "").upper()
            if side in {"BUY", "SELL", "ASK", "BID"}:
                return side
        size = numeric(item.get("size"))
        return "BUY" if size > 0 else "SELL" if size < 0 else ""

    def _underlying(self, symbol: str) -> str:
        wanted = symbol.upper()
        values = self._public("/options/underlyings")
        names = [str(item.get("name", "")) for item in values]
        return next((name for name in names if name.split("_")[0].upper() == wanted), f"{wanted}_USDT")

    def _observed_24h_volumes(self, underlying: str) -> dict[str, float]:
        cached = self._volume_cache.get(underlying)
        if cached and monotonic() - cached[0] < 60:
            return cached[1]
        end = int(pd.Timestamp.now(tz="UTC").timestamp())
        start = end - 24 * 3600
        trades = self.get_historical_trades(underlying.split("_")[0], start, end, max_pages=20)
        volumes = trades.groupby("instrument")["size"].sum().to_dict() if not trades.empty else {}
        self._volume_cache[underlying] = (monotonic(), volumes)
        return volumes

    def get_historical_trades(
        self, symbol: str, since: int, until: int, *, max_pages: int = 40,
    ) -> pd.DataFrame:
        """Return one complete public option-trade window or fail closed."""
        underlying = self._underlying(symbol)
        start = int(since / 1000) if since > 10_000_000_000 else int(since)
        end = int(until / 1000) if until > 10_000_000_000 else int(until)
        rows: list[dict[str, object]] = []
        seen: set[tuple[str, str]] = set()
        for page_number in range(max_pages):
            page = self._public("/options/trades", {
                "underlying": underlying, "from": str(start), "to": str(end),
                "limit": "1000", "offset": str(page_number * 1000),
            })
            for trade in page:
                contract = str(trade.get("contract") or trade.get("name") or "")
                trade_id = str(trade["id"]) if trade.get("id") is not None else ""
                observed = numeric(trade.get("create_time"))
                size = numeric(trade.get("size"))
                identity = (contract, trade_id)
                if (
                    not contract.startswith(f"{underlying}-") or not trade_id
                    or not isfinite(observed) or not start <= observed <= end
                    or not isfinite(size) or identity in seen
                ):
                    raise ConnectorError("Gate historical option trades are incomplete or malformed")
                seen.add(identity)
                rows.append({
                    "exchange": self.exchange, "trade_id": trade_id, "instrument": contract,
                    **self._parts(contract, symbol), "price": numeric(trade.get("price")),
                    "size": abs(size), "side": self.trade_side(trade),
                    "mark_iv": float("nan"), "timestamp": utc_timestamp(trade.get("create_time_ms") or observed),
                })
            if len(page) < 1000:
                frame = pd.DataFrame(rows) if rows else empty_trades()
                frame.attrs.update(coverage_complete=True, coverage_start_ms=start * 1000, coverage_end_ms=end * 1000)
                return frame
        raise ConnectorError("Gate historical option trades exceeded page budget; refusing a partial window")

    def list_instruments(self) -> pd.DataFrame:
        rows: list[dict[str, object]] = []
        for item in self._public("/options/underlyings"):
            underlying = str(item.get("name", ""))
            if not underlying:
                continue
            for contract in self._public("/options/contracts", {"underlying": underlying}):
                name = str(contract.get("name", ""))
                rows.append({
                    "exchange": self.exchange,
                    "instrument": name,
                    **self._parts(name, underlying),
                    "quote_currency": underlying.split("_")[-1],
                    "settlement_currency": underlying.split("_")[-1],
                })
        frame = pd.DataFrame(rows, columns=["exchange", "instrument", "underlying", "expiry", "strike", "option_type", "quote_currency", "settlement_currency"])
        frame.attrs["coverage_complete"] = True
        return frame

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        underlying = self._underlying(symbol)
        contracts = self._public("/options/contracts", {"underlying": underlying})
        metadata = {str(item.get("name")): item for item in contracts}
        try:
            observed_volumes = self._observed_24h_volumes(underlying)
        except ConnectorError:
            observed_volumes = None
        rows: list[dict[str, object]] = []
        for item in self._public("/options/tickers", {"underlying": underlying}):
            name = str(item.get("name", ""))
            parts = self._parts(name, symbol)
            if expiry and parts["expiry"] != expiry:
                continue
            contract = metadata.get(name, {})
            rows.append({
                "exchange": self.exchange,
                "instrument": name,
                **parts,
                "bid": numeric(item.get("bid1_price")),
                "ask": numeric(item.get("ask1_price")),
                "mark": numeric(item.get("mark_price")),
                "last": numeric(item.get("last_price")),
                "mark_iv": iv_percent(item.get("mark_iv"), "fraction"),
                "bid_iv": iv_percent(item.get("bid_iv"), "fraction"),
                "ask_iv": iv_percent(item.get("ask_iv"), "fraction"),
                "delta": numeric(item.get("delta")),
                "gamma": numeric(item.get("gamma")),
                "open_interest": numeric(item.get("position_size")),
                "volume_24h": observed_volumes.get(name, 0.0) if observed_volumes is not None else float("nan"),
                "volume_24h_basis": "public_rest_trades_24h" if observed_volumes is not None else "unavailable",
                "underlying_price": numeric(item.get("underlying_price") or item.get("index_price")),
                "contract_multiplier": positive_or_one(contract.get("multiplier")),
                "timestamp": utc_timestamp(),
                "timestamp_source": "LOCAL_RECEIVED_TIME",
            })
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        if since is not None:
            return self.get_historical_trades(symbol, since, int(pd.Timestamp.now(tz="UTC").timestamp()) * 1000, max_pages=20)
        underlying = self._underlying(symbol)
        entries = self._public("/options/trades", {"underlying": underlying, "limit": "100"})
        rows: list[dict[str, object]] = []
        for item in entries:
            name = str(item.get("contract") or item.get("name") or "")
            native_size = numeric(item.get("size"))
            observed_side = self.trade_side(item)
            rows.append({
                "exchange": self.exchange,
                "instrument": name,
                **self._parts(name, symbol),
                "trade_id": str(item['id']) if item.get('id') is not None else "",
                "price": numeric(item.get("price")),
                "size": abs(native_size),
                "side": observed_side,
                "mark_iv": float("nan"),
                "timestamp": utc_timestamp(item.get("create_time_ms") or item.get("create_time")),
            })
        frame = pd.DataFrame(rows) if rows else empty_trades()
        frame.attrs['coverage_complete'] = False
        return frame

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        columns = [column for column in ("exchange", "instrument", "underlying", "expiry", "strike", "option_type", "open_interest", "timestamp") if column in chain]
        return chain[columns]

    def subscribe_orderbook(self, symbol: str, callback: Callable[[dict], None]):
        subscription = {"time": int(pd.Timestamp.now(tz="UTC").timestamp()), "channel": "options.order_book", "event": "subscribe", "payload": [symbol, "20", "0"]}
        return self._websocket(self.ws_url, subscription, callback)

    def subscribe_trades(self, symbol: str, callback: Callable[[dict], None]):
        subscription = {"time": int(pd.Timestamp.now(tz="UTC").timestamp()), "channel": "options.trades", "event": "subscribe", "payload": [symbol]}
        return self._websocket(self.ws_url, subscription, callback)
