from __future__ import annotations

from time import monotonic
from threading import RLock
from typing import Callable

import pandas as pd

from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, numeric, option_parts, positive_or_one, utc_timestamp


class DeribitConnector(BaseConnector):
    exchange = "deribit"
    rest_url = "https://www.deribit.com/api/v2"
    ws_url = "wss://www.deribit.com/ws/api/v2"

    def __init__(self, _: dict[str, str] | None = None) -> None:
        super().__init__()
        self._backoff_until = 0.0
        self._catalog_lock = RLock()
        self._catalog_cache: dict[tuple[str, str], tuple[float, list[dict]]] = {}

    def _public(self, method: str, **params: str) -> object:
        if monotonic() < self._backoff_until:
            raise ConnectorError("Deribit public API is temporarily unavailable; retry is in backoff.")
        try:
            payload = self._get(f"{self.rest_url}/public/{method}", params=params)
            if isinstance(payload, dict) and payload.get("error"):
                raise ConnectorError(f"Deribit error: {payload['error']}")
        except ConnectorError:
            if method != "ticker":
                self._backoff_until = monotonic() + 60.0
            raise
        return payload.get("result", []) if isinstance(payload, dict) else payload

    def _catalog(self, method: str, currency: str = "") -> list[dict]:
        key = (method, currency)
        with self._catalog_lock:
            cached = self._catalog_cache.get(key)
            if cached and monotonic() - cached[0] < 300:
                return cached[1]
            params = {"currency": currency, "kind": "option", "expired": "false"} if currency else {}
            result = self._public(method, **params)
            if not isinstance(result, list):
                raise ConnectorError(f"Deribit {method} returned an invalid catalogue")
            self._catalog_cache[key] = (monotonic(), result)
            return result

    def get_underlying_quote(self, symbol: str) -> float | None:
        result = self._public("get_index_price", index_name=f"{symbol.lower()}_usd")
        value = numeric(result.get("index_price")) if isinstance(result, dict) else float("nan")
        return float(value) if pd.notna(value) and value > 0 else None

    def _option_books_for_underlying(self, symbol: str) -> list[tuple[str, list[dict]]]:
        """Discover Deribit settlement books that list the requested option base."""
        requested = symbol.upper()
        currencies = self._catalog("get_currencies")
        available = [
            str(currency.get("currency", "")).upper()
            for currency in currencies if isinstance(currency, dict) and currency.get("currency")
        ]
        candidate_codes = [code for code in dict.fromkeys((requested, "USDC")) if code in available]
        errors: list[ConnectorError] = []
        succeeded = False
        books: list[tuple[str, list[dict]]] = []
        for code in candidate_codes:
            try:
                instruments = self._catalog("get_instruments", code)
            except ConnectorError as error:
                errors.append(error)
                continue
            succeeded = True
            matches = [
                item for item in instruments if isinstance(item, dict)
                and option_parts(item.get("instrument_name", ""), code)["underlying"] == requested
            ]
            if matches:
                books.append((code, matches))
        if not books:
            for code in available:
                if code in candidate_codes:
                    continue
                try:
                    instruments = self._catalog("get_instruments", code)
                except ConnectorError as error:
                    errors.append(error)
                    continue
                succeeded = True
                matches = [
                    item for item in instruments if isinstance(item, dict)
                    and option_parts(item.get("instrument_name", ""), code)["underlying"] == requested
                ]
                if matches:
                    books.append((code, matches))
        if errors and not succeeded:
            raise errors[-1]
        return books

    def list_instruments(self) -> pd.DataFrame:
        currencies = self._catalog("get_currencies")
        rows: list[dict[str, object]] = []
        complete = True
        for currency in currencies if isinstance(currencies, list) else []:
            code = str(currency.get("currency", "")).upper() if isinstance(currency, dict) else ""
            if not code:
                continue
            try:
                instruments = self._catalog("get_instruments", code)
            except ConnectorError:
                complete = False
                continue
            for item in instruments if isinstance(instruments, list) else []:
                instrument = str(item.get("instrument_name", ""))
                parts = option_parts(instrument, code)
                rows.append({"exchange": self.exchange, "instrument": instrument, **parts,
                             "source_expiry": item.get("expiration_timestamp"),
                             "quote_currency": str(item.get("quote_currency", "")),
                             "settlement_currency": str(item.get("settlement_currency", code))})
        frame = pd.DataFrame(rows, columns=["exchange", "instrument", "underlying", "expiry", "source_expiry", "strike", "option_type", "quote_currency", "settlement_currency"])
        frame.attrs["coverage_complete"] = complete
        return frame

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        requested = symbol.upper()
        entries: list[dict] = []
        instruments: list[dict] = []
        for currency, metadata in self._option_books_for_underlying(requested):
            try:
                summaries = self._public("get_book_summary_by_currency", currency=currency, kind="option")
            except ConnectorError:
                continue
            entries.extend(item for item in summaries if isinstance(item, dict))
            instruments.extend(metadata)
        metadata = {
            str(item.get("instrument_name")): {
                "contract_size": positive_or_one(item.get("contract_size")),
                "source_expiry": item.get("expiration_timestamp"),
                "quote_currency": str(item.get("quote_currency", "")),
                "settlement_currency": str(item.get("settlement_currency", "")),
            }
            for item in instruments
        }
        rows = []
        for item in entries:
            parts = option_parts(item.get("instrument_name", ""), symbol)
            if parts["underlying"] != requested:
                continue
            if expiry and parts["expiry"] != expiry:
                continue
            instrument = str(item.get("instrument_name", ""))
            instrument_metadata = metadata.get(instrument, {})
            parts["source_expiry"] = instrument_metadata.get("source_expiry")
            rows.append({"exchange": self.exchange, "instrument": instrument, **parts,
                "bid": numeric(item.get("bid_price")), "ask": numeric(item.get("ask_price")), "mark": numeric(item.get("mark_price")), "last": numeric(item.get("last")),
                "mark_iv": iv_percent(item.get("mark_iv"), "percent"), "open_interest": numeric(item.get("open_interest")), "volume_24h": numeric(item.get("volume")),
                # Deribit options OI/volume are already in base currency; contract_size converts amounts to contract counts.
                "contract_multiplier": 1.0, "quantity_unit": "UNDERLYING", "contract_size": instrument_metadata.get("contract_size", float("nan")),
                "quote_currency": instrument_metadata.get("quote_currency", ""), "settlement_currency": instrument_metadata.get("settlement_currency", ""),
                # Summary creation time dates this snapshot; retain its native clock.
                "underlying_price": numeric(item.get("underlying_price")),
                "underlying_index_native": item.get("underlying_index"),
                "timestamp": utc_timestamp(item["creation_timestamp"]) if item.get("creation_timestamp") is not None else utc_timestamp(),
                "timestamp_source": "DERIBIT_SUMMARY_TIME" if item.get("creation_timestamp") is not None else "LOCAL_RECEIVED_TIME"})
        if not rows:
            return empty_chain()
        chain = pd.DataFrame(rows).drop_duplicates(["exchange", "instrument"], keep="last").reset_index(drop=True)
        chain["delta"] = float("nan")
        activity = chain[["volume_24h", "open_interest"]].apply(pd.to_numeric, errors="coerce").fillna(0)
        active = chain.loc[activity.gt(0).any(axis=1)].copy()
        active[["volume_24h", "open_interest"]] = activity.loc[active.index]
        # ponytail: cap per-contract ticker calls at eight; use a venue stream for wider native-Greek coverage.
        for index, row in active.sort_values(["volume_24h", "open_interest"], ascending=False).head(8).iterrows():
            try:
                ticker = self._public("ticker", instrument_name=str(row["instrument"]))
            except ConnectorError:
                break  # The bulk chain remains usable when the optional Greek endpoint fails.
            if not isinstance(ticker, dict) or ticker.get("instrument_name") != row["instrument"]:
                continue
            greeks = ticker.get("greeks")
            if isinstance(greeks, dict):
                chain.at[index, "delta"] = numeric(greeks.get("delta"))
                for greek in ("gamma", "vega", "theta", "rho"):
                    chain.at[index, "native_" + greek] = numeric(greeks.get(greek))
            for target in ("bid_iv", "ask_iv"):
                chain.at[index, target] = iv_percent(ticker.get(target), "percent")
        return chain

    def get_trades(self, symbol: str, since: int | None = None, *, until: int | None = None) -> pd.DataFrame:
        until = until if until is not None else int(pd.Timestamp.now(tz="UTC").timestamp() * 1000)
        requested = symbol.upper()
        # Trade reconciliation must stay inside the live request budget.  The
        # native trade endpoints are keyed by settlement currency and already
        # return the instrument name, so a full instrument discovery pass is not
        # required before every gap fill.
        currencies = ["USDC"] if requested == "SOL" else [requested, "USDC"]
        currencies = list(dict.fromkeys(currencies))
        entries: list[dict] = []
        if since:
            for currency in currencies:
                end = until if until is not None else int(pd.Timestamp.now(tz="UTC").timestamp() * 1000)
                seen_ids: set[str] = set()
                for _ in range(100):
                    result = self._public(
                        "get_last_trades_by_currency_and_time",
                        currency=currency,
                        kind="option",
                        start_timestamp=str(since),
                        end_timestamp=str(end),
                        count="1000",
                        sorting="desc",
                    )
                    page = result.get("trades", []) if isinstance(result, dict) else []
                    page = [item for item in page if isinstance(item, dict)]
                    if not page:
                        if isinstance(result, dict) and result.get("has_more"):
                            raise ConnectorError(f"Deribit returned an empty incomplete trade page for {currency}")
                        break
                    unseen = [item for item in page if str(item.get("trade_id")) not in seen_ids]
                    seen_ids.update(str(item.get("trade_id")) for item in unseen)
                    entries.extend(unseen)
                    earliest = min(int(item.get("timestamp", end)) for item in page)
                    if not bool(result.get("has_more")):
                        break
                    if earliest <= since or earliest >= end or not unseen:
                        raise ConnectorError(f"Deribit trade pagination did not advance for {currency}; refusing a partial window")
                    # Keep the boundary millisecond: different trades can share it.
                    end = earliest
                else:
                    raise ConnectorError(
                        f"Deribit trade pagination exceeded 100 pages for {currency}; refusing a partial window"
                    )
        else:
            for currency in currencies:
                result = self._public("get_last_trades_by_currency", currency=currency, kind="option", count="1000")
                if isinstance(result, dict):
                    entries.extend(item for item in result.get("trades", []) if isinstance(item, dict))
        rows = []
        for item in entries:
            parts = option_parts(item.get("instrument_name", ""), symbol)
            if parts["underlying"] != requested:
                continue
            rows.append({"exchange": self.exchange, "instrument": item.get("instrument_name", ""), **parts, "trade_id": str(item.get("trade_id", "")), "trade_sequence": numeric(item.get("trade_seq")), "price": numeric(item.get("price")), "size": numeric(item.get("amount")), "contract_multiplier": 1.0, "quantity_unit": "UNDERLYING", "side": str(item.get("direction", "")).upper(), "mark_iv": iv_percent(item.get("iv"), "percent"), "underlying_price": numeric(item.get("index_price")), "timestamp": utc_timestamp(item.get("timestamp"))})
        frame = pd.DataFrame(rows) if rows else empty_trades()
        frame.attrs.update(coverage_complete=since is not None, coverage_start_ms=since, coverage_end_ms=until)
        return frame

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        return chain[[column for column in ["exchange", "instrument", "underlying", "expiry", "strike", "option_type", "open_interest", "timestamp"] if column in chain]]

    def subscribe_orderbook(self, symbol: str, callback: Callable[[dict], None]):
        channel = f"ticker.{symbol}.100ms"
        return self._websocket(self.ws_url, {"jsonrpc": "2.0", "id": 1, "method": "public/subscribe", "params": {"channels": [channel]}}, callback)

    def subscribe_trades(self, symbol: str, callback: Callable[[dict], None]):
        channel = f"trades.{symbol}.100ms"
        return self._websocket(self.ws_url, {"jsonrpc": "2.0", "id": 2, "method": "public/subscribe", "params": {"channels": [channel]}}, callback)
