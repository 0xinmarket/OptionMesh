from __future__ import annotations

from typing import Callable

import pandas as pd

from app.core.capabilities import ConnectorCapabilities
from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, normalize_expiry, numeric, option_parts, utc_timestamp


class DeriveConnector(BaseConnector):
    exchange = "derive"
    rest_url = "https://api.derive.xyz/v3/public"
    ws_url = "wss://api.derive.xyz/v3/ws"

    @classmethod
    def capabilities(cls) -> ConnectorCapabilities:
        return ConnectorCapabilities(trades=True, candles=False, remote_history="venue-limited")

    def _rpc(self, method: str, body: dict[str, object]) -> object:
        payload = self._post_public(f"{self.rest_url}/{method}", body)
        if not isinstance(payload, dict) or payload.get("error"):
            raise ConnectorError("Derive returned an invalid public market-data response.")
        return payload.get("result", {})

    def _instruments(self, currency: str | None = None) -> list[dict]:
        # v3 removed get_instruments; full paginated definitions avoid one call per contract.
        base: dict[str, object] = {"expired": False, "instrument_type": "option", "page_size": 1000}
        if currency:
            base["currency"] = currency
        instruments: dict[str, dict] = {}
        for page in range(1, 121):
            result = self._rpc("get_all_instruments", {**base, "page": page})
            if not isinstance(result, dict) or not isinstance(result.get("instruments"), list):
                raise ConnectorError("Derive instrument page is invalid")
            count = int(result.get("pagination", {}).get("num_pages", 1))
            if count > 120:
                raise ConnectorError("Derive catalogue exceeds page budget; refusing a partial catalogue")
            rows = result["instruments"]
            if not rows and page < count:
                raise ConnectorError("Derive instrument page is incomplete")
            for item in rows:
                name = item.get("instrument_name") if isinstance(item, dict) else None
                if not name or (name in instruments and instruments[name] != item):
                    raise ConnectorError("Derive instrument identity is missing or conflicting")
                instruments[name] = item
            if page >= count:
                return list(instruments.values())
        raise ConnectorError("Derive catalogue pagination did not finish")

    @staticmethod
    def _parts(item: dict) -> dict[str, object]:
        details = item.get("option_details") if isinstance(item.get("option_details"), dict) else {}
        expiry = utc_timestamp(details.get("expiry")).isoformat() if details.get("expiry") else ""
        return {
            "underlying": str(item.get("base_currency", "")).upper(),
            "expiry": expiry,
            "source_expiry": details.get("expiry"),
            "strike": numeric(details.get("strike")),
            "option_type": str(details.get("option_type", "")).upper(),
        }

    def list_instruments(self) -> pd.DataFrame:
        rows = [{
            "exchange": self.exchange,
            "instrument": str(item.get("instrument_name", "")),
            **self._parts(item),
            "quote_currency": str(item.get("quote_currency", "")),
            "settlement_currency": str(item.get("quote_currency", "")),
        } for item in self._instruments()]
        frame = pd.DataFrame(rows, columns=["exchange", "instrument", "underlying", "expiry", "source_expiry", "strike", "option_type", "quote_currency", "settlement_currency"])
        frame.attrs["coverage_complete"] = True
        return frame

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        instruments = [item for item in self._instruments(symbol.upper()) if item.get("is_active")]
        if expiry:
            instruments = [item for item in instruments if normalize_expiry(self._parts(item)["expiry"]) == normalize_expiry(expiry)]
        grouped: dict[str, list[dict]] = {}
        for item in instruments:
            grouped.setdefault(utc_timestamp(self._parts(item)["expiry"]).strftime("%Y%m%d"), []).append(item)
        rows: list[dict[str, object]] = []
        for expiry_code, metadata in grouped.items():
            tickers_result = self._rpc("get_tickers", {"instrument_type": "option", "currency": symbol.upper(), "expiry_date": expiry_code})
            tickers = tickers_result.get("tickers", {}) if isinstance(tickers_result, dict) else {}
            for item in metadata:
                name = str(item.get("instrument_name", ""))
                ticker = tickers.get(name, {}) if isinstance(tickers, dict) else {}
                if not isinstance(ticker, dict):
                    continue
                pricing = ticker.get("option_pricing") if isinstance(ticker.get("option_pricing"), dict) else {}
                stats = ticker.get("stats") if isinstance(ticker.get("stats"), dict) else {}
                open_interest = ticker.get("open_interest")
                if isinstance(open_interest, dict):
                    open_interest = sum(numeric(row.get("current_open_interest")) for values in open_interest.values() if isinstance(values, list) for row in values if isinstance(row, dict))
                elif open_interest is None:
                    open_interest = stats.get("oi")
                rows.append({
                    "exchange": self.exchange,
                    "instrument": name,
                    **self._parts(item),
                    # get_tickers uses the provider's compact wire keys while
                    # get_ticker returns the expanded names. Support both.
                    "bid": numeric(ticker.get("best_bid_price") or ticker.get("b")),
                    "ask": numeric(ticker.get("best_ask_price") or ticker.get("a")),
                    "mark": numeric(ticker.get("mark_price") or ticker.get("M") or pricing.get("mark_price") or pricing.get("m")),
                    "last": float("nan"),
                    "mark_iv": iv_percent(pricing.get("iv") or pricing.get("i"), "fraction"),
                    "bid_iv": iv_percent(pricing.get("bi"), "fraction"),
                    "ask_iv": iv_percent(pricing.get("ai"), "fraction"),
                    "native_delta": numeric(pricing.get("d")), "native_gamma": numeric(pricing.get("g")),
                    "native_vega": numeric(pricing.get("v")), "native_theta": numeric(pricing.get("t")),
                    "forward_price_native": numeric(pricing.get("f")),
                    "discount_factor_native": numeric(pricing.get("df")),
                    "bid_size": numeric(ticker.get("B")), "ask_size": numeric(ticker.get("A")),
                    "quote_currency": item.get("quote_currency", ""),
                    "settlement_currency": item.get("quote_currency", ""),
                    "open_interest": numeric(open_interest),
                    # Derive's compact ticker keys are not the expanded schema
                    # names shown in the reference. "c" is contract volume;
                    # "v" is 24h USD notional and must not be multiplied by
                    # spot a second time during canonical enrichment.
                    "volume_24h": numeric(stats.get("contract_volume") if stats.get("contract_volume") is not None else stats.get("c")),
                    "underlying_price": numeric(ticker.get("index_price") or ticker.get("I")),
                    "contract_multiplier": 1.0,
                    "timestamp": utc_timestamp(ticker.get("timestamp") or ticker.get("t")),
                    "timestamp_source": "DERIVE_SNAPSHOT_TIME" if ticker.get('timestamp') is not None or ticker.get('t') is not None else 'LOCAL_RECEIVED_TIME',
                })
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        until = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000)
        start = since if since is not None else until - 86_400_000
        body: dict[str, object] = {
            "currency": symbol.upper(),
            "instrument_type": "option",
            "from_timestamp": int(start), "to_timestamp": until,
            "page": 1,
            "page_size": 1000,
            "batch_status": "Settled",
        }
        rows: list[dict[str, object]] = []
        for page in range(1, 21):
            result = self._rpc("get_trade_history", {**body, "page": page})
            if not isinstance(result, dict):
                raise ConnectorError("Derive returned an invalid trade-history page")
            trades = [item for item in result.get("trades", []) if isinstance(item, dict)]
            for item in trades:
                instrument = str(item.get("instrument_name", ""))
                parts = option_parts(instrument, symbol)
                rows.append({
                    "exchange": self.exchange,
                    "trade_id": str(item.get("trade_id", "")),
                    "instrument": instrument,
                    **parts,
                    "price": numeric(item.get("trade_price")),
                    "size": abs(numeric(item.get("trade_amount"))),
                    "side": str(item.get("direction", "")).upper(),
                    "mark_iv": float("nan"),
                    "underlying_price": numeric(item.get("index_price")),
                    "timestamp": utc_timestamp(item.get("timestamp")),
                    "_liquidity_role": str(item.get("liquidity_role", "")),
                })
            pagination = result.get("pagination", {}) if isinstance(result.get("pagination"), dict) else {}
            num_pages = int(pagination.get("num_pages", page))
            if num_pages > 20:
                raise ConnectorError("Derive trade history exceeds 20 pages; refusing a partial window")
            if not trades and page < num_pages:
                raise ConnectorError("Derive returned an empty incomplete trade-history page")
            if page >= num_pages or not trades:
                break
        if not rows:
            frame = empty_trades()
            frame.attrs.update(coverage_complete=False, coverage_start_ms=start, coverage_end_ms=until,
                               coverage_reason="SETTLED_BATCHES_ONLY")
            return frame
        frame = pd.DataFrame(rows)
        # Public history contains maker and taker legs for the same execution.
        # Keep the taker observation so side classification is unambiguous and
        # volume is never doubled.
        frame["_taker"] = frame["_liquidity_role"].eq("taker")
        frame = frame.sort_values("_taker").drop_duplicates("trade_id", keep="last")
        frame = frame.drop(columns=["_liquidity_role", "_taker"]).reset_index(drop=True)
        # Settled history can lag live trades: it is not proof of the entire interruption.
        frame.attrs.update(coverage_complete=False, coverage_start_ms=start, coverage_end_ms=until,
                           coverage_reason="SETTLED_BATCHES_ONLY")
        return frame

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        columns = [column for column in ("exchange", "instrument", "underlying", "expiry", "strike", "option_type", "open_interest", "timestamp") if column in chain]
        return chain[columns]

    def subscribe_orderbook(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(self.ws_url, {"method": "subscribe", "params": {"channels": [f"ticker_slim.{symbol}.1000"]}}, callback)

    def subscribe_trades(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(self.ws_url, {"method": "subscribe", "params": {"channels": [f"trades.option.{symbol.upper()}"]}}, callback)
