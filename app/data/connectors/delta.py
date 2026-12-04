from __future__ import annotations

from math import isfinite
from time import monotonic
from typing import Callable

import pandas as pd

from app.core.capabilities import ConnectorCapabilities
from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, numeric, positive_or_one, utc_timestamp, normalize_expiry


class DeltaConnector(BaseConnector):
    exchange = "delta"
    rest_url = "https://api.india.delta.exchange/v2"
    ws_url = "wss://public-socket.india.delta.exchange"

    def __init__(self, _: dict[str, str] | None = None) -> None:
        super().__init__()
        self._backoff_until = 0.0
        self._trade_offsets: dict[str, int] = {}

    @classmethod
    def capabilities(cls) -> ConnectorCapabilities:
        return ConnectorCapabilities(candles=True)

    def _response(self, path: str, params: dict[str, str] | None = None) -> dict:
        if monotonic() < self._backoff_until:
            raise ConnectorError("Delta Exchange public API is temporarily unavailable; retry is in backoff.")
        try:
            payload = self._get(f"{self.rest_url}{path}", params=params)
            if not isinstance(payload, dict) or payload.get("success") is False:
                raise ConnectorError("Delta Exchange returned an invalid public market-data response.")
        except ConnectorError:
            self._backoff_until = monotonic() + 60.0
            raise
        return payload

    def _public(self, path: str, params: dict[str, str] | None = None) -> object:
        return self._response(path, params).get("result", [])

    def _products(self) -> list[dict]:
        products: dict[str, dict] = {}
        cursors: set[str] = set()
        cursor = None
        for _ in range(120):
            params = {"contract_types": "call_options,put_options", "page_size": "100"}
            if cursor:
                params["after"] = cursor
            payload = self._response("/products", params)
            result = payload.get("result")
            if not isinstance(result, list):
                raise ConnectorError("Delta India catalogue page is invalid")
            for item in result:
                if isinstance(item, dict) and item.get("contract_type") in {"call_options", "put_options"}:
                    name = item.get("symbol")
                    if not name or (name in products and products[name] != item):
                        raise ConnectorError("Delta India catalogue identity is missing or conflicting")
                    products[name] = item
            next_cursor = payload.get("meta", {}).get("after")
            if next_cursor is None:
                return list(products.values())
            cursor = str(next_cursor)
            if not result or cursor in cursors:
                raise ConnectorError("Delta India catalogue cursor did not advance")
            cursors.add(cursor)
        raise ConnectorError("Delta India catalogue exceeded its page budget; no partial catalogue published")

    @staticmethod
    def _parts(product: dict, fallback: str = "") -> dict[str, object]:
        option_type = "C" if str(product.get("contract_type", "")).lower().startswith("call") else "P"
        asset = product.get("underlying_asset")
        underlying = str(asset.get("symbol", "") if isinstance(asset, dict) else asset or fallback).upper()
        settlement = product.get("settlement_time")
        expiry = utc_timestamp(settlement).isoformat() if settlement else ""
        return {"underlying": underlying, "expiry": expiry, "strike": numeric(product.get("strike_price")), "option_type": option_type}

    def list_instruments(self) -> pd.DataFrame:
        rows = []
        for product in self._products():
            symbol = str(product.get("symbol", ""))
            parts = self._parts(product)
            rows.append({
                "exchange": self.exchange,
                "instrument": symbol,
                **parts,
                "quote_currency": str(product.get("quoting_asset", {}).get("symbol", "") if isinstance(product.get("quoting_asset"), dict) else product.get("quoting_asset", "")),
                "settlement_currency": str(product.get("settling_asset", {}).get("symbol", "") if isinstance(product.get("settling_asset"), dict) else product.get("settling_asset", "")),
            })
        frame = pd.DataFrame(rows, columns=["exchange", "instrument", "underlying", "expiry", "strike", "option_type", "quote_currency", "settlement_currency"])
        frame.attrs["coverage_complete"] = True
        return frame

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        products = {str(item.get("symbol")): item for item in self._products()}
        tickers = self._public("/tickers")
        received = utc_timestamp()
        rows: list[dict[str, object]] = []
        for item in tickers if isinstance(tickers, list) else []:
            if not isinstance(item, dict) or str(item.get("contract_type", "")) not in {"call_options", "put_options"}:
                continue
            product = products.get(str(item.get("symbol", "")), {})
            parts = self._parts(product, str(item.get("underlying_asset_symbol", "")))
            matches_expiry = not expiry or normalize_expiry(parts["expiry"]) == normalize_expiry(expiry)
            if expiry and len(str(expiry)) <= 10:
                matches_expiry = normalize_expiry(parts["expiry"])[:10] == normalize_expiry(expiry)[:10]
            if parts["underlying"] != symbol.upper() or not matches_expiry:
                continue
            quotes = item.get("quotes") if isinstance(item.get("quotes"), dict) else {}
            greeks = item.get('greeks') if isinstance(item.get('greeks'), dict) else {}
            multiplier = numeric(item.get("contract_value") or product.get("contract_value"))
            multiplier = positive_or_one(multiplier)
            reported_volume = numeric(item.get("volume"))
            oi = numeric(item.get("oi_contracts"))
            if item.get("oi_contracts") is None:
                oi = numeric(item.get("oi")) / multiplier if isfinite(multiplier) else float("nan")
            rows.append({
                "exchange": self.exchange,
                "instrument": item.get("symbol", ""),
                **parts,
                "bid": numeric(quotes.get("best_bid")),
                "ask": numeric(quotes.get("best_ask")),
                "mark": numeric(item.get("mark_price")),
                "last": numeric(item.get("close")),
                "mark_iv": iv_percent(quotes.get("mark_iv"), "fraction"),
                "bid_iv": iv_percent(quotes.get('bid_iv'), 'fraction'),
                "ask_iv": iv_percent(quotes.get('ask_iv'), 'fraction'),
                "bid_size": numeric(quotes.get('bid_size')), "ask_size": numeric(quotes.get('ask_size')),
                **{'native_' + greek: numeric(greeks.get(greek)) for greek in ('delta', 'gamma', 'vega', 'theta', 'rho')},
                "open_interest": oi,
                # Delta's option ticker volume is already in underlying units;
                # the shared normalizer expects native contract counts.
                "volume_24h": reported_volume / multiplier if isfinite(reported_volume) and isfinite(multiplier) and multiplier > 0 else float("nan"),
                "volume_24h_basis": "delta_ticker_underlying_divided_by_multiplier",
                "underlying_price": numeric(item.get("spot_price")),
                "contract_multiplier": positive_or_one(multiplier),
                "timestamp": utc_timestamp(str(item.get("timestamp"))) if item.get("timestamp") is not None else received,
                "received_timestamp": received,
                "timestamp_source": "DELTA_TICKER_TIME" if item.get('timestamp') is not None else 'LOCAL_RECEIVED_TIME',
                "native_open_interest_underlying": numeric(item.get('oi')),
                "native_open_interest_contracts": numeric(item.get('oi_contracts')),
            })
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        products = [item for item in self._products() if self._parts(item)["underlying"] == symbol.upper()]
        rows: list[dict[str, object]] = []
        offset = self._trade_offsets.get(symbol.upper(), 0)
        selected = (products[offset:] + products[:offset])[:12]
        self._trade_offsets[symbol.upper()] = (offset + len(selected)) % max(1, len(products))
        for product in selected:
            instrument = str(product.get("symbol", ""))
            result = self._public(f"/trades/{instrument}")
            entries = result if isinstance(result, list) else result.get("trades", []) if isinstance(result, dict) else []
            for item in entries[:100]:
                if not isinstance(item, dict):
                    continue
                observed = utc_timestamp(str(item.get("timestamp") or item.get("time")))
                if since is not None and observed < utc_timestamp(since):
                    continue
                buyer = str(item.get("buyer_role") or "").lower()
                side = str(item.get("side") or "").upper()
                side = side if side in {"BUY", "SELL"} else "BUY" if buyer == "taker" else "SELL" if buyer == "maker" else ""
                quote = product.get("quoting_asset", {})
                rows.append({
                    "exchange": self.exchange,
                    "instrument": instrument,
                    **self._parts(product, symbol),
                    "trade_id": str(item["id"]) if item.get("id") is not None else str(item.get("trade_id") or ""),
                    "contract_multiplier": positive_or_one(product.get("contract_value")),
                    "price_currency": str(quote.get("symbol", "") if isinstance(quote, dict) else quote).upper(),
                    "price": numeric(item.get("price")),
                    "size": numeric(item.get("size")),
                    "side": side,
                    "mark_iv": float("nan"),
                    "timestamp": observed,
                })
        frame = pd.DataFrame(rows) if rows else empty_trades()
        frame.attrs.update(coverage_complete=False, contracts_checked=len(selected), contracts_available=len(products))
        return frame

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        columns = [column for column in ("exchange", "instrument", "underlying", "expiry", "strike", "option_type", "open_interest", "timestamp") if column in chain]
        return chain[columns]

    def subscribe_orderbook(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(self.ws_url, {"type": "subscribe", "payload": {"channels": [{"name": "ob_l2", "symbols": [symbol]}]}}, callback)

    def subscribe_trades(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(self.ws_url, {"type": "subscribe", "payload": {"channels": [{"name": "trades", "symbols": [symbol]}]}}, callback)
