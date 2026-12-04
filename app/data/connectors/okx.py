from __future__ import annotations

from typing import Callable

import pandas as pd

from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, numeric, okx_contract_multiplier, option_parts, utc_timestamp


def _okx_quote_currency(item: dict) -> str:
    explicit = str(item.get("quoteCcy") or "").strip().upper()
    if explicit:
        return explicit
    for key in ("instFamily", "uly", "instId"):
        value = str(item.get(key) or "").strip().upper()
        if not value:
            continue
        parts = value.split("-")
        if len(parts) >= 2 and parts[1]:
            return parts[1].split("_", 1)[0]
    return ""


class OKXConnector(BaseConnector):
    exchange = "okx"
    rest_url = "https://www.okx.com"
    ws_url = "wss://ws.okx.com/ws/v5/public"

    def get_underlying_quote(self, symbol: str) -> float | None:
        entries = self._public("/api/v5/market/ticker", {"instId": f"{symbol.upper()}-USDT"})
        value = numeric(entries[0].get("last")) if entries else float("nan")
        return float(value) if pd.notna(value) and value > 0 else None

    def list_instruments(self) -> pd.DataFrame:
        underlying_groups = self._public("/api/v5/public/underlying", {"instType": "OPTION"})
        underlyings = [str(value) for group in underlying_groups if isinstance(group, list) for value in group]
        entries = [item for underlying in underlyings for item in self._public("/api/v5/public/instruments", {"instType": "OPTION", "uly": underlying})]
        rows = []
        for item in entries:
            instrument = str(item.get("instId", ""))
            underlying = str(item.get("uly") or item.get("instFamily") or instrument).split("-")[0].upper()
            parts = option_parts(instrument, underlying)
            rows.append({"exchange": self.exchange, "instrument": instrument, **parts,
                         "source_expiry": item.get("expTime"),
                         "contract_value": numeric(item.get("ctVal")),
                         "contract_size_multiplier": numeric(item.get("ctMult")),
                         "contract_value_currency": str(item.get("ctValCcy") or ""),
                         "contract_multiplier": okx_contract_multiplier(item.get("ctVal"), item.get("ctMult"), item.get("ctValCcy"), parts["underlying"]),
                         "quote_currency": _okx_quote_currency(item),
                         "settlement_currency": str(item.get("settleCcy", ""))})
        frame = pd.DataFrame(rows, columns=["exchange", "instrument", "underlying", "expiry", "source_expiry", "strike", "option_type", "contract_value", "contract_size_multiplier", "contract_value_currency", "contract_multiplier", "quote_currency", "settlement_currency"])
        frame.attrs["coverage_complete"] = True
        return frame

    def _public(self, path: str, params: dict[str, str]) -> list[dict]:
        payload = self._get(f"{self.rest_url}{path}", params=params)
        if not isinstance(payload, dict) or payload.get("code") != "0":
            raise ConnectorError(f"OKX market data error: {payload}")
        return payload.get("data", [])

    def _option_underlyings(self, symbol: str) -> list[str]:
        requested = symbol.upper()
        try:
            groups = self._public("/api/v5/public/underlying", {"instType": "OPTION"})
        except ConnectorError:
            return [f"{requested}-USD"]
        underlyings = [
            str(value) for group in groups if isinstance(group, list)
            for value in group
            if str(value).split("-")[0].upper() == requested
        ]
        return underlyings or [f"{requested}-USD"]

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        underlyings = self._option_underlyings(symbol)
        entries = [
            item for underlying in underlyings
            for item in self._public("/api/v5/market/tickers", {"instType": "OPTION", "uly": underlying})
        ]
        instruments = [
            item for underlying in underlyings
            for item in self._public("/api/v5/public/instruments", {"instType": "OPTION", "uly": underlying})
        ]
        metadata = {
            str(item.get("instId")): {
                "contract_multiplier": okx_contract_multiplier(item.get("ctVal"), item.get("ctMult"), item.get("ctValCcy"), option_parts(str(item.get("instId")), symbol)["underlying"]),
                "contract_value": numeric(item.get("ctVal")),
                "contract_size_multiplier": numeric(item.get("ctMult")),
                "contract_value_currency": str(item.get("ctValCcy") or ""),
                "source_expiry": item.get("expTime"),
                "inst_family": str(item.get("instFamily") or item.get("uly") or ""),
                "uly": str(item.get("uly") or ""),
                "quote_currency": _okx_quote_currency(item),
                "settlement_currency": str(item.get("settleCcy", "")),
            }
            for item in instruments
        }
        families = sorted({
            values["inst_family"] for values in metadata.values()
            if values["inst_family"]
        } or set(underlyings))
        # ``market/tickers`` is a price/volume snapshot and does not reliably
        # repeat option IV, mark, index price or OI.  Enrich it with the three
        # public option datasets designed for those fields.  Every enrichment
        # is best-effort so a regional endpoint issue never hides the book.
        def optional_public(path: str, params: dict[str, str]) -> list[dict]:
            try:
                return self._public(path, params)
            except ConnectorError:
                return []

        summaries = [
            item for family in families
            for item in optional_public("/api/v5/public/opt-summary", {"instFamily": family})
        ]
        open_interest = [
            item for family in families
            for item in optional_public("/api/v5/public/open-interest", {"instType": "OPTION", "instFamily": family})
        ]
        marks = [item for family in families for item in optional_public(
            "/api/v5/public/mark-price", {"instType": "OPTION", "instFamily": family})]
        index_rows = [
            item for underlying in underlyings
            for item in optional_public("/api/v5/market/index-tickers", {"instId": underlying})
        ]
        summary_by_instrument = {str(item.get("instId")): item for item in summaries}
        oi_by_instrument = {str(item.get("instId")): item for item in open_interest}
        mark_by_instrument = {str(item.get("instId")): item for item in marks}
        index_by_underlying = {str(item.get("instId")): numeric(item.get("idxPx")) for item in index_rows}
        rows = []
        for item in entries:
            instrument = item.get("instId", "")
            parts = option_parts(instrument, symbol)
            if expiry and parts["expiry"] != expiry:
                continue
            summary = summary_by_instrument.get(str(instrument), {})
            interest = oi_by_instrument.get(str(instrument), {})
            mark = mark_by_instrument.get(str(instrument), {})
            instrument_metadata = metadata.get(str(instrument), {})
            parts["source_expiry"] = instrument_metadata.get("source_expiry")
            underlying = str(instrument_metadata.get("uly") or summary.get("uly") or instrument_metadata.get("inst_family") or "").strip()
            rows.append({
                "exchange": self.exchange, "instrument": instrument, **parts,
                "bid": numeric(item.get("bidPx")), "ask": numeric(item.get("askPx")),
                "mark": numeric(mark.get("markPx")),
                "mark_observed_at": utc_timestamp(mark["ts"]) if mark.get("ts") is not None else pd.NaT,
                "mark_source": "OKX_MARK_PRICE" if mark else "UNAVAILABLE",
                "last": numeric(item.get("last")),
                "mark_iv": iv_percent(summary.get("markVol") or item.get("markVol"), "fraction"),
                "bid_iv": iv_percent(summary.get("bidVol"), "fraction"),
                "ask_iv": iv_percent(summary.get("askVol"), "fraction"),
                "delta": numeric(summary.get("delta")),
                "native_delta_bs": numeric(summary.get("deltaBS")),
                "native_gamma_bs": numeric(summary.get("gammaBS")),
                "native_vega_bs": numeric(summary.get("vegaBS")),
                "native_theta_bs": numeric(summary.get("thetaBS")),
                "forward_price_native": numeric(summary.get("fwdPx")),
                "iv_observed_at": utc_timestamp(summary["ts"]) if summary.get("ts") is not None else pd.NaT,
                "open_interest_observed_at": utc_timestamp(interest["ts"]) if interest.get("ts") is not None else pd.NaT,
                "open_interest": numeric(interest.get("oi", interest.get("openInterest", item.get("openInterest")))),
                "volume_24h": numeric(item.get("vol24h")),
                "underlying_price": numeric(summary.get("idxPx") or item.get("idxPx") or index_by_underlying.get(underlying)),
                "contract_multiplier": instrument_metadata.get("contract_multiplier", float("nan")),
                "contract_value": instrument_metadata.get("contract_value", float("nan")),
                "contract_size_multiplier": instrument_metadata.get("contract_size_multiplier", float("nan")),
                "contract_value_currency": instrument_metadata.get("contract_value_currency", ""),
                "quote_currency": instrument_metadata.get("quote_currency", ""),
                "settlement_currency": instrument_metadata.get("settlement_currency", ""),
                "timestamp": utc_timestamp(item.get("ts")),
            })
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        # OKX exposes an option-family endpoint. Querying the first instrument
        # in a chain (the old implementation) usually selected an illiquid
        # strike and made an active venue look empty.
        entries = [
            item for family in self._option_underlyings(symbol)
            for item in self._public("/api/v5/public/option-trades", {"instFamily": family})
        ]
        rows = []
        for item in entries:
            instrument = str(item.get("instId", ""))
            parts = option_parts(instrument, symbol)
            timestamp = utc_timestamp(item.get("ts"))
            if since is not None and int(timestamp.timestamp() * 1000) < since:
                continue
            rows.append({
                "exchange": self.exchange,
                "trade_id": str(item.get("tradeId", "")),
                "trade_event_kind": "PUBLIC_TRADE",
                "instrument": instrument,
                **parts,
                "price": numeric(item.get("px")),
                "size": numeric(item.get("sz")),
                "side": str(item.get("side", "")).upper(),
                "mark_iv": iv_percent(item.get("fillVol"), "fraction"),
                "underlying_price": numeric(item.get("idxPx")),
                "timestamp": timestamp,
            })
        return pd.DataFrame(rows) if rows else empty_trades()

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        return chain[[column for column in ["exchange", "instrument", "underlying", "expiry", "strike", "option_type", "open_interest", "timestamp"] if column in chain]]

    def subscribe_orderbook(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(self.ws_url, {"op": "subscribe", "args": [{"channel": "books5", "instId": symbol}]}, callback)

    def subscribe_trades(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(self.ws_url, {"op": "subscribe", "args": [{"channel": "option-trades", "instType": "OPTION", "instId": symbol}]}, callback,
                               heartbeat="ping", heartbeat_interval=20.0)
