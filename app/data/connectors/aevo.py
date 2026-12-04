"""Aevo credential-free options market-data connector."""
from __future__ import annotations

from time import monotonic
from typing import Callable

import pandas as pd

from app.core.capabilities import ConnectorCapabilities
from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, numeric, option_parts, utc_timestamp


class AevoConnector(BaseConnector):
    """Map Aevo's public REST and WebSocket APIs to the canonical schema.

    Aevo exposes marks, index prices and Greeks venue-wide, but contract-level
    open interest is not part of ``/markets``.  That field deliberately remains
    missing instead of distributing the venue aggregate across contracts.
    """

    exchange = "aevo"
    rest_url = "https://api.aevo.xyz"
    ws_url = "wss://ws.aevo.xyz"

    def __init__(self, _: dict[str, str] | None = None) -> None:
        super().__init__()
        self._market_cache: dict[str, tuple[float, list[dict]]] = {}

    @classmethod
    def capabilities(cls) -> ConnectorCapabilities:
        return ConnectorCapabilities(
            open_interest=False,
            contract_volume=False,
            candles=False,
            remote_history="venue-limited",
        )

    def _public(self, path: str, params: dict[str, str] | None = None) -> object:
        payload = self._get(f"{self.rest_url}{path}", params=params)
        if isinstance(payload, dict) and payload.get("error"):
            raise ConnectorError("Aevo returned an invalid public market-data response.")
        return payload

    @staticmethod
    def _rows(payload: object, key: str | None = None) -> list[dict]:
        if key and isinstance(payload, dict):
            payload = payload.get(key, [])
        if isinstance(payload, dict):
            return [payload]
        return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []

    def _markets(self, symbol: str | None = None) -> list[dict]:
        key = str(symbol or "ALL").upper()
        cached = self._market_cache.get(key)
        now = monotonic()
        if cached and now - cached[0] < 10.0:
            return cached[1]
        params = {"instrument_type": "OPTION"}
        if symbol:
            params["asset"] = symbol.upper()
        rows = self._rows(self._public("/markets", params))
        rows = [row for row in rows if str(row.get("instrument_type", "OPTION")).upper() == "OPTION"]
        self._market_cache[key] = (now, rows)
        return rows

    @staticmethod
    def _parts(item: dict, fallback: str = "") -> dict[str, object]:
        instrument = str(item.get("instrument_name") or "")
        parts = option_parts(instrument, str(item.get("underlying_asset") or fallback))
        expiry = item.get("expiry")
        if expiry not in (None, ""):
            parts["expiry"] = utc_timestamp(expiry).strftime("%Y%m%d")
        if pd.notna(numeric(item.get("strike"))):
            parts["strike"] = numeric(item.get("strike"))
        native_type = str(item.get("option_type") or "").upper()
        if native_type:
            parts["option_type"] = "C" if native_type.startswith("C") else "P" if native_type.startswith("P") else ""
        return parts

    def list_instruments(self) -> pd.DataFrame:
        rows = [{
            "exchange": self.exchange,
            "instrument": str(item.get("instrument_name") or ""),
            **self._parts(item),
            "quote_currency": str(item.get("quote_asset") or "USD").upper(),
            "settlement_currency": str(item.get("quote_asset") or "USD").upper(),
        } for item in self._markets() if bool(item.get("is_active", True))]
        columns = ["exchange", "instrument", "underlying", "expiry", "strike", "option_type", "quote_currency", "settlement_currency"]
        return pd.DataFrame(rows, columns=columns)

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        requested_expiry = str(expiry or "").replace("-", "")
        observed_at = utc_timestamp()
        rows: list[dict[str, object]] = []
        for item in self._markets(symbol):
            if not bool(item.get("is_active", True)):
                continue
            parts = self._parts(item, symbol)
            if requested_expiry and str(parts["expiry"]) != requested_expiry:
                continue
            greeks = item.get("greeks") if isinstance(item.get("greeks"), dict) else {}
            rows.append({
                "exchange": self.exchange,
                "instrument": str(item.get("instrument_name") or ""),
                **parts,
                "bid": float("nan"),
                "ask": float("nan"),
                "mark": numeric(item.get("mark_price")),
                "last": float("nan"),
                "mark_iv": iv_percent(greeks.get("iv"), "fraction"),
                "open_interest": float("nan"),
                "volume_24h": float("nan"),
                "underlying_price": numeric(item.get("index_price")),
                "contract_multiplier": 1.0,
                "timestamp": observed_at,
                "delta": numeric(greeks.get("delta")),
                "gamma": numeric(greeks.get("gamma")),
                "theta": numeric(greeks.get("theta")),
                "vega": numeric(greeks.get("vega")),
                "rho": numeric(greeks.get("rho")),
            })
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_underlying_quote(self, symbol: str) -> float | None:
        payload = self._public("/index", {"asset": symbol.upper()})
        row = payload if isinstance(payload, dict) else {}
        value = numeric(row.get("price"))
        return value if pd.notna(value) and value > 0 else None

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        payload = self._public("/options-history", {"asset": symbol.upper()})
        rows: list[dict[str, object]] = []
        for item in self._rows(payload):
            timestamp = utc_timestamp(item.get("created_timestamp"))
            if since is not None and int(timestamp.timestamp() * 1000) < int(since):
                continue
            instrument = str(item.get("instrument_name") or "")
            parts = option_parts(instrument, str(item.get("asset") or symbol))
            if item.get("expiry"):
                parts["expiry"] = utc_timestamp(item.get("expiry")).strftime("%Y%m%d")
            rows.append({
                "exchange": self.exchange,
                "trade_id": str(item.get("trade_id") or item.get("created_timestamp") or ""),
                "instrument": instrument,
                **parts,
                "price": numeric(item.get("avg_price")),
                "size": abs(numeric(item.get("amount"))),
                "side": str(item.get("side") or "").upper(),
                "mark_iv": iv_percent(item.get("iv"), "fraction"),
                "underlying_price": float("nan"),
                "timestamp": timestamp,
                "trade_type": str(item.get("order_type") or "").upper(),
            })
        return pd.DataFrame(rows) if rows else empty_trades()

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        # Aevo only publishes aggregate call/put OI through /statistics.  A
        # contract-level OI table cannot be constructed without inventing an
        # allocation, so this capability is explicitly unavailable.
        return pd.DataFrame(columns=["exchange", "instrument", "underlying", "expiry", "strike", "option_type", "open_interest", "timestamp"])

    def get_open_interest_aggregate(self, symbol: str) -> dict[str, object]:
        """Return the public venue total, never an invented contract allocation."""
        payload = self._public("/statistics", {"asset": symbol.upper(), "instrument_type": "OPTION"})
        observed = payload.get("open_interest") if isinstance(payload, dict) else None
        if not isinstance(observed, dict):
            raise ConnectorError("Aevo option open-interest total is unavailable")
        calls, puts, total = (numeric(observed.get(key)) for key in ("calls", "puts", "total"))
        if any(pd.isna(value) or value < 0 for value in (calls, puts, total)):
            raise ConnectorError("Aevo option open-interest total is incomplete")
        if abs(calls + puts - total) > max(0.01, total * 1e-6):
            raise ConnectorError("Aevo call/put open interest does not reconcile with its total")
        daily_volume = numeric(payload.get("daily_volume_contracts"))
        return {
            "venue": self.exchange, "underlying": symbol.upper(),
            "call_contracts": calls, "put_contracts": puts, "total_contracts": total,
            "daily_volume_contracts": daily_volume if pd.notna(daily_volume) and daily_volume >= 0 else None,
            "fetched_at": utc_timestamp().isoformat(),
        }

    def subscribe_orderbook(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(
            self.ws_url,
            {"op": "subscribe", "data": [f"orderbook:{symbol.upper()}"]},
            callback,
            heartbeat={"op": "ping"},
            heartbeat_interval=30.0,
        )

    def subscribe_trades(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(
            self.ws_url,
            {"op": "subscribe", "data": [f"trades:{symbol.upper()}"]},
            callback,
            heartbeat={"op": "ping"},
            heartbeat_interval=30.0,
        )
