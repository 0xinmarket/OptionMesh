"""Paradex credential-free options market-data connector."""
from __future__ import annotations

from time import monotonic
from typing import Callable

import pandas as pd

from app.core.capabilities import ConnectorCapabilities
from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, numeric, option_parts, utc_timestamp


class ParadexConnector(BaseConnector):
    exchange = "paradex"
    rest_url = "https://api.prod.paradex.trade"
    ws_url = "wss://ws.api.prod.paradex.trade/v1"

    def __init__(self, _: dict[str, str] | None = None) -> None:
        super().__init__()
        self._cache: dict[str, tuple[float, list[dict]]] = {}

    @classmethod
    def capabilities(cls) -> ConnectorCapabilities:
        return ConnectorCapabilities(
            candles=False,
            remote_history="venue-limited",
        )

    def _public(self, path: str, params: dict[str, str] | None = None) -> object:
        payload = self._get(f"{self.rest_url}{path}", params=params)
        if not isinstance(payload, dict) or payload.get("error"):
            raise ConnectorError("Paradex returned an invalid public market-data response.")
        return payload

    @staticmethod
    def _results(payload: object) -> list[dict]:
        values = payload.get("results", []) if isinstance(payload, dict) else []
        return [row for row in values if isinstance(row, dict)] if isinstance(values, list) else []

    def _cached_results(self, key: str, path: str, params: dict[str, str] | None, ttl: float) -> list[dict]:
        cached = self._cache.get(key)
        now = monotonic()
        if cached and now - cached[0] < ttl:
            return cached[1]
        rows = self._results(self._public(path, params))
        self._cache[key] = (now, rows)
        return rows

    def _markets(self) -> list[dict]:
        return self._cached_results("markets", "/v1/markets", None, 300.0)

    def _summaries(self) -> list[dict]:
        return self._cached_results("summaries", "/v1/markets/summary", {"market": "ALL"}, 5.0)

    @staticmethod
    def _is_dated_option(item: dict) -> bool:
        kind = str(item.get("asset_kind") or "").upper()
        symbol = str(item.get("symbol") or "").upper()
        return kind == "OPTION" or (not kind and option_parts(symbol).get("option_type") in {"C", "P"})

    @staticmethod
    def _parts(item: dict, fallback: str = "") -> dict[str, object]:
        symbol = str(item.get("symbol") or "")
        parts = option_parts(symbol, str(item.get("base_currency") or fallback))
        expiry_at = item.get("expiry_at")
        if expiry_at not in (None, ""):
            parts["expiry"] = utc_timestamp(expiry_at).strftime("%Y%m%d")
            parts["source_expiry"] = expiry_at
        if pd.notna(numeric(item.get("strike_price"))):
            parts["strike"] = numeric(item.get("strike_price"))
        native_type = str(item.get("option_type") or "").upper()
        if native_type:
            parts["option_type"] = "C" if native_type.startswith("C") else "P" if native_type.startswith("P") else ""
        return parts

    def list_instruments(self) -> pd.DataFrame:
        rows = [{
            "exchange": self.exchange,
            "instrument": str(item.get("symbol") or ""),
            **self._parts(item),
            "quote_currency": str(item.get("quote_currency") or "USD").upper(),
            "settlement_currency": str(item.get("settlement_currency") or item.get("quote_currency") or "USD").upper(),
        } for item in self._markets() if self._is_dated_option(item)]
        columns = ["exchange", "instrument", "underlying", "expiry", "source_expiry", "strike", "option_type", "quote_currency", "settlement_currency"]
        frame = pd.DataFrame(rows, columns=columns)
        frame.attrs["coverage_complete"] = True
        return frame

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        metadata = {
            str(item.get("symbol") or ""): item
            for item in self._markets()
            if self._is_dated_option(item)
        }
        requested_expiry = str(expiry or "").replace("-", "")
        rows: list[dict[str, object]] = []
        for summary in self._summaries():
            instrument = str(summary.get("symbol") or "")
            item = metadata.get(instrument, summary)
            parts = self._parts(item, symbol)
            if str(parts["underlying"]).upper() != symbol.upper():
                continue
            if str(parts["option_type"]) not in {"C", "P"}:
                continue
            if requested_expiry and str(parts["expiry"]) != requested_expiry:
                continue
            greeks = summary.get("greeks") if isinstance(summary.get("greeks"), dict) else {}
            spot = numeric(summary.get("underlying_price"))
            volume_usd = numeric(summary.get("volume_24h"))
            # Paradex documents volume_24h as USD turnover, not base units.
            volume_underlying = volume_usd / spot if pd.notna(volume_usd) and volume_usd >= 0 and pd.notna(spot) and spot > 0 else float("nan")
            rows.append({
                "exchange": self.exchange,
                "instrument": instrument,
                **parts,
                "bid": numeric(summary.get("bid")),
                "ask": numeric(summary.get("ask")),
                "mark": numeric(summary.get("mark_price")),
                "last": numeric(summary.get("last_traded_price")),
                "mark_iv": iv_percent(summary.get("mark_iv"), "fraction"),
                "bid_iv": iv_percent(summary.get("bid_iv"), "fraction"),
                "ask_iv": iv_percent(summary.get("ask_iv"), "fraction"),
                "forward_price_native": numeric(summary.get("forward_rate")),
                "risk_free_rate_native": numeric(summary.get("risk_free_rate")),
                "open_interest": numeric(summary.get("open_interest")),
                "volume_24h": volume_underlying,
                "volume_reported_usd": volume_usd,
                "volume_24h_basis": "underlying_equivalent_from_reported_usd",
                "underlying_price": spot,
                "contract_multiplier": 1.0,
                "timestamp": utc_timestamp(summary.get("created_at")),
                "delta": numeric(greeks.get("delta") or summary.get("delta")),
                "gamma": numeric(greeks.get("gamma")),
                "theta": numeric(greeks.get("theta")),
                "vega": numeric(greeks.get("vega")),
                "rho": numeric(greeks.get("rho")),
                "vanna": numeric(greeks.get("vanna")),
                "volga": numeric(greeks.get("volga")),
            })
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_underlying_quote(self, symbol: str) -> float | None:
        prices = [
            numeric(row.get("underlying_price"))
            for row in self._summaries()
            if str(self._parts(row)["underlying"]).upper() == symbol.upper()
        ]
        valid = [value for value in prices if pd.notna(value) and value > 0]
        return float(pd.Series(valid).median()) if valid else None

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        if since is not None:
            return self.get_historical_trades(symbol, since, int(pd.Timestamp.now(tz="UTC").timestamp() * 1000))
        params = {"base_asset": symbol.upper(), "page_size": "1000"}
        if since is not None:
            params["start_at"] = str(since)
        return self._trade_frame(symbol, self._results(self._public("/v1/trades", params)))

    def get_historical_trades(self, symbol: str, since: int, until: int, *, max_pages: int = 20) -> pd.DataFrame:
        """Fetch a bounded, cursor-complete public trade window for offline backfill."""
        if since < 0 or until <= since or max_pages < 1:
            raise ValueError("Invalid Paradex historical trade window or page budget")
        params = {
            "base_asset": symbol.upper(), "page_size": "1000",
            "start_at": str(since), "end_at": str(until),
        }
        entries: list[dict] = []
        seen_cursors: set[str] = set()
        for _ in range(max_pages):
            payload = self._public("/v1/trades", params)
            page = self._results(payload)
            cursor = str(payload.get("next") or "") if isinstance(payload, dict) else ""
            if cursor and (not page or cursor in seen_cursors):
                raise ConnectorError("Paradex trade pagination stalled; refusing a partial window")
            entries.extend(page)
            if not cursor:
                break
            seen_cursors.add(cursor)
            params["cursor"] = cursor
        else:
            raise ConnectorError("Paradex trade history exceeded page budget; refusing a partial window")
        frame = self._trade_frame(symbol, entries)
        if frame.empty:
            frame.attrs.update(coverage_complete=True, coverage_start_ms=since, coverage_end_ms=until)
            return frame
        timestamps = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)
        if (
            frame["trade_id"].eq("").any()
            or timestamps.isna().any()
            or timestamps.lt(pd.to_datetime(since, unit="ms", utc=True)).any()
            or timestamps.gt(pd.to_datetime(until, unit="ms", utc=True)).any()
            or pd.to_numeric(frame["size"], errors="coerce").isna().any()
        ):
            raise ConnectorError("Paradex historical trades contain invalid identities, times or sizes")
        frame = frame.drop_duplicates(["trade_id"], keep="last").reset_index(drop=True)
        frame.attrs.update(coverage_complete=True, coverage_start_ms=since, coverage_end_ms=until)
        return frame

    def _trade_frame(self, symbol: str, entries: list[dict]) -> pd.DataFrame:
        rows: list[dict[str, object]] = []
        for item in entries:
            instrument = str(item.get("market") or "")
            parts = option_parts(instrument, symbol)
            if str(parts["option_type"]) not in {"C", "P"} or parts["underlying"] != symbol.upper():
                continue
            rows.append({
                "exchange": self.exchange,
                "trade_id": str(item.get("id") or ""),
                "instrument": instrument,
                **parts,
                "price": numeric(item.get("price")),
                "size": abs(numeric(item.get("size"))),
                "side": str(item.get("side") or "").upper(),
                "mark_iv": float("nan"),
                "underlying_price": float("nan"),
                "timestamp": utc_timestamp(item.get("created_at")),
                "trade_type": str(item.get("trade_type") or "").upper(),
            })
        return pd.DataFrame(rows) if rows else empty_trades()

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        columns = [column for column in ("exchange", "instrument", "underlying", "expiry", "strike", "option_type", "open_interest", "timestamp") if column in chain]
        return chain[columns]

    @staticmethod
    def _subscription(channel: str) -> dict[str, object]:
        return {"jsonrpc": "2.0", "method": "subscribe", "params": {"channel": channel}, "id": 1}

    def subscribe_orderbook(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(
            self.ws_url,
            self._subscription(f"order_book.{symbol.upper()}.snapshot@15@100ms"),
            callback,
            heartbeat={"jsonrpc": "2.0", "method": "heartbeat", "id": 99},
            heartbeat_interval=50.0,
        )

    def subscribe_trades(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(
            self.ws_url,
            self._subscription(f"trades.{symbol.upper()}"),
            callback,
            heartbeat={"jsonrpc": "2.0", "method": "heartbeat", "id": 99},
            heartbeat_interval=50.0,
        )
