from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import RLock
from time import monotonic
from typing import Iterable
from typing import Callable

import pandas as pd

from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, numeric, option_parts, utc_timestamp

_MAX_OPTION_UNDERLYING_PROBES = 192
_USDC_UNIVERSE_CATEGORIES = ("spot", "linear")
_USDC_UNIVERSE_CACHE_TTL_SECONDS = 300.0


class BybitConnector(BaseConnector):
    exchange = "bybit"
    rest_url = "https://api.bybit.com"
    ws_url = "wss://stream.bybit.com/v5/public/option"

    def __init__(self, config: dict[str, str] | None = None) -> None:
        super().__init__(config)
        self._usdc_public_underlyings_cache: tuple[float, tuple[str, ...]] | None = None
        self._usdc_public_underlyings_lock = RLock()

    def get_underlying_quote(self, symbol: str) -> float | None:
        entries = self._market("/v5/market/tickers", {"category": "spot", "symbol": f"{symbol.upper()}USDT"})
        value = numeric(entries[0].get("lastPrice")) if entries else float("nan")
        return float(value) if pd.notna(value) and value > 0 else None

    def _market(self, endpoint: str, params: dict[str, str]) -> list[dict]:
        payload = self._get(f"{self.rest_url}{endpoint}", params=params)
        if not isinstance(payload, dict) or payload.get("retCode") != 0:
            raise ConnectorError(f"Bybit market data error: {payload}")
        entries = payload.get("result", {}).get("list", [])
        if endpoint == "/v5/market/tickers" and params.get("category") == "option":
            received = utc_timestamp()
            return [{**item, "_response_time": payload.get("time"), "_received_time": received} for item in entries]
        return entries

    def _instrument_pages(self, base_coin: str | None = None) -> list[dict]:
        params = {"category": "option", "limit": "1000"}
        if base_coin:
            params["baseCoin"] = base_coin.upper()
        result: list[dict] = []
        cursor = ""
        seen_cursors: set[str] = set()
        while True:
            page_params = {**params, **({"cursor": cursor} if cursor else {})}
            payload = self._get(f"{self.rest_url}/v5/market/instruments-info", params=page_params)
            if not isinstance(payload, dict) or payload.get("retCode") != 0:
                raise ConnectorError("Bybit instrument discovery failed.")
            page = payload.get("result", {})
            result.extend(page.get("list", []))
            next_cursor = str(page.get("nextPageCursor", ""))
            if not next_cursor:
                break
            if next_cursor in seen_cursors or len(seen_cursors) >= 120:
                raise ConnectorError('Bybit instrument pagination did not finish; refusing a partial catalogue')
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return result

    def _instrument_info_pages(self, params: dict[str, str]) -> list[dict]:
        result: list[dict] = []
        cursor = ""
        seen_cursors: set[str] = set()
        while True:
            page_params = {**params, **({"cursor": cursor} if cursor else {})}
            payload = self._get(f"{self.rest_url}/v5/market/instruments-info", params=page_params)
            if not isinstance(payload, dict) or payload.get("retCode") != 0:
                raise ConnectorError("Bybit instrument discovery failed.")
            page = payload.get("result", {})
            result.extend(page.get("list", []))
            next_cursor = str(page.get("nextPageCursor", ""))
            if not next_cursor:
                break
            if next_cursor in seen_cursors or len(seen_cursors) >= 120:
                raise ConnectorError('Bybit instrument pagination did not finish; refusing a partial catalogue')
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return result

    def _usdc_public_underlyings(self) -> tuple[str, ...]:
        now = monotonic()
        with self._usdc_public_underlyings_lock:
            cached = self._usdc_public_underlyings_cache
            if cached is not None and cached[0] > now:
                return cached[1]
            underlyings: set[str] = set()
            for category in _USDC_UNIVERSE_CATEGORIES:
                params = {"category": category, "limit": "1000"}
                if category == "spot":
                    params["quoteCoin"] = "USDC"
                else:
                    params["settleCoin"] = "USDC"
                for item in self._instrument_info_pages(params):
                    base = str(item.get("baseCoin") or "").strip().upper()
                    quote = str(item.get("quoteCoin") or "").strip().upper()
                    settle = str(item.get("settleCoin") or "").strip().upper()
                    if not base or base in {"USD", "USDC", "USDT"}:
                        continue
                    if category == "spot" and quote != "USDC":
                        continue
                    if category != "spot" and settle != "USDC":
                        continue
                    underlyings.add(base)
            result = tuple(sorted(underlyings))
            self._usdc_public_underlyings_cache = (now + _USDC_UNIVERSE_CACHE_TTL_SECONDS, result)
            return result

    def _option_probe_universe(self, candidate_underlyings: Iterable[str]) -> tuple[str, ...]:
        try:
            bases = self._native_option_bases()
            self._catalogue_complete = True
            return bases
        except ConnectorError:
            self._catalogue_complete = False  # Legacy discovery is explicitly degraded.
        candidates = [
            str(value).strip().upper()
            for value in candidate_underlyings
            if str(value).strip()
        ]
        try:
            candidates.extend(self._usdc_public_underlyings())
        except ConnectorError:
            # The USDC universe is an exhaustiveness hint, not the catalogue
            # itself.  Preserve the historical candidate/default discovery path
            # when Bybit temporarily withholds spot/linear metadata.
            pass
        unique = tuple(dict.fromkeys(candidates))
        if len(unique) > _MAX_OPTION_UNDERLYING_PROBES:
            raise ConnectorError(
                "Bybit option discovery universe exceeds the safe probe limit "
                f"({_MAX_OPTION_UNDERLYING_PROBES}); refusing to truncate silently."
            )
        return unique

    def _native_option_bases(self) -> tuple[str, ...]:
        entries = self._market("/v5/market/option-base-coins", {})
        if any(not isinstance(item, dict) or not item.get("baseCoin") for item in entries):
            raise ConnectorError("Bybit native option catalogue is malformed")
        return tuple(sorted({str(item["baseCoin"]).upper() for item in entries
                             if str(item.get("hasSymbol", 1)) == "1"}))

    def list_instruments(self) -> pd.DataFrame:
        return self.list_instruments_for_underlyings(())

    def list_instruments_for_underlyings(
        self, candidate_underlyings: Iterable[str]
    ) -> pd.DataFrame:
        """Discover Bybit options for a dynamically supplied base universe.

        Bybit's public V5 endpoint defaults to BTC when ``baseCoin`` is
        omitted; paginating that response therefore cannot reveal ETH, SOL or
        any later option listing.  The global catalogue supplies the union of
        bases observed on the other option venues and in the persisted Bybit
        catalogue.  Probing those candidates is generic and avoids a hardcoded
        ticker whitelist while keeping the number of public requests bounded.
        """
        candidates = self._option_probe_universe(candidate_underlyings)
        pages = self._instrument_pages()
        discovered = {
            str(item.get("baseCoin") or str(item.get("symbol", "")).split("-")[0]).upper()
            for item in pages
            if item
        }
        pending = [candidate for candidate in candidates if candidate not in discovered]
        if pending:
            # Venue calls are independent. Four workers keep catalogue refresh
            # bounded without producing a burst large enough to threaten the
            # public market-data rate limit.
            with ThreadPoolExecutor(max_workers=min(4, len(pending))) as executor:
                futures = {
                    executor.submit(self._instrument_pages, candidate): candidate
                    for candidate in pending
                }
                for future in as_completed(futures):
                    try:
                        pages.extend(future.result())
                    except ConnectorError:
                        # A candidate may simply have no Bybit option market.
                        # Other candidates and the default BTC catalogue remain
                        # valid and must still be published.
                        self._catalogue_complete = False
                        continue
        rows = []
        for item in pages:
            instrument = str(item.get("symbol", ""))
            underlying = str(item.get("baseCoin") or instrument.split("-")[0]).upper()
            parts = option_parts(instrument, underlying)
            rows.append({"exchange": self.exchange, "instrument": instrument, **parts,
                         "source_expiry": item.get("deliveryTime"),
                         "quote_currency": str(item.get("quoteCoin", "")),
                         "settlement_currency": str(item.get("settleCoin", ""))})
        frame = pd.DataFrame(rows, columns=["exchange", "instrument", "underlying", "expiry", "source_expiry", "strike", "option_type", "quote_currency", "settlement_currency"])
        frame = frame.drop_duplicates("instrument", keep="last").reset_index(drop=True)
        frame.attrs["coverage_complete"] = getattr(self, "_catalogue_complete", False)
        frame.attrs["catalogue_basis"] = "BYBIT_OPTION_BASE_COINS" if frame.attrs["coverage_complete"] else "DEGRADED_CANDIDATE_PROBES"
        return frame

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        entries = self._market("/v5/market/tickers", {"category": "option", "baseCoin": symbol.upper()})
        instruments = self._instrument_pages(symbol)
        metadata = {
            str(item.get("symbol")): {
                "source_expiry": item.get("deliveryTime"),
                "quote_currency": str(item.get("quoteCoin", "")),
                "settlement_currency": str(item.get("settleCoin", "")),
            }
            for item in instruments
        }
        rows = []
        for item in entries:
            instrument = item.get("symbol", "")
            parts = option_parts(instrument, symbol)
            if expiry and parts["expiry"] != expiry:
                continue
            instrument_metadata = metadata.get(str(instrument), {})
            parts["source_expiry"] = instrument_metadata.get("source_expiry")
            received = item.get("_received_time", utc_timestamp())
            market_time = item.get("time") if item.get("time") is not None else item.get("_response_time")
            # V5 option quantities are base-coin amounts, not a count of minimum lots.
            rows.append({"exchange": self.exchange, "instrument": instrument, **parts, "bid": numeric(item.get("bid1Price")), "ask": numeric(item.get("ask1Price")), "mark": numeric(item.get("markPrice")), "last": numeric(item.get("lastPrice")), "mark_iv": iv_percent(item.get("markIv"), "fraction"), "bid_iv": iv_percent(item.get("bid1Iv"), "fraction"), "ask_iv": iv_percent(item.get("ask1Iv"), "fraction"), "delta": numeric(item.get("delta")), "open_interest": numeric(item.get("openInterest")), "volume_24h": numeric(item.get("volume24h")), "underlying_price": numeric(item.get("indexPrice")), "contract_multiplier": 1.0, "quantity_unit": "UNDERLYING", "quote_currency": instrument_metadata.get("quote_currency", ""), "settlement_currency": instrument_metadata.get("settlement_currency", ""), "timestamp": utc_timestamp(market_time) if market_time is not None else received, "received_timestamp": received, "timestamp_source": "BYBIT_ITEM_TIME" if item.get("time") is not None else "BYBIT_RESPONSE_TIME" if market_time is not None else "LOCAL_RECEIVED_TIME"})
            rows[-1].update({
                "native_gamma": numeric(item.get("gamma")), "native_vega": numeric(item.get("vega")),
                "native_theta": numeric(item.get("theta")),
                "underlying_price_native": numeric(item.get("underlyingPrice")),
                "bid_size": numeric(item.get("bid1Size")), "ask_size": numeric(item.get("ask1Size")),
                "turnover_24h_native": numeric(item.get("turnover24h")),
            })
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        entries = self._market("/v5/market/recent-trade", {"category": "option", "baseCoin": symbol.upper(), "limit": "100"})
        rows = []
        for item in entries:
            instrument = item.get("s") or item.get("symbol", "")
            parts = option_parts(instrument, symbol)
            rows.append({"exchange": self.exchange, "instrument": instrument, **parts,
                "trade_id": str(item.get("execId") or item.get("i") or ""), "cross_sequence": item.get("seq"),
                "price": numeric(item.get("p", item.get("price"))), "size": numeric(item.get("v", item.get("size"))),
                "contract_multiplier": 1.0, "quantity_unit": "UNDERLYING",
                "side": str(item.get("S") or item.get("side", "")).upper(),
                "mark_iv": iv_percent(item.get("mIv"), "fraction"), "trade_iv": iv_percent(item.get("iv"), "fraction"),
                "underlying_price": numeric(item.get("iP")), "timestamp": utc_timestamp(item.get("T", item.get("time")))})
        return pd.DataFrame(rows) if rows else empty_trades()

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        return chain[[column for column in ["exchange", "instrument", "underlying", "expiry", "strike", "option_type", "open_interest", "timestamp"] if column in chain]]

    def subscribe_orderbook(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(
            self.ws_url,
            {"op": "subscribe", "args": [f"orderbook.25.{symbol}"]},
            callback,
            heartbeat={"op": "ping"},
        )

    def subscribe_trades(self, symbol: str, callback: Callable[[dict], None]):
        return self._websocket(
            self.ws_url,
            {"op": "subscribe", "args": [f"publicTrade.{symbol}"]},
            callback,
            heartbeat={"op": "ping"},
        )
