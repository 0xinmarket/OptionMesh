"""Public OHLCV provider adapters.

Each adapter only translates one provider response into the canonical candle
schema. Caching, provider fallback order, and persistence stay in the market
orchestrator.
"""
from __future__ import annotations

from collections.abc import Callable

import pandas as pd

from app.services.market_frames import canonical_candles

JsonRequest = Callable[[str, dict[str, str]], object]

BYBIT_INTERVALS = {
    "1m": "1", "3m": "3", "5m": "5", "15m": "15", "30m": "30",
    "1h": "60", "2h": "120", "4h": "240", "6h": "360", "12h": "720",
    "1d": "D", "1w": "W",
}
OKX_INTERVALS = {
    "1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1h": "1H", "2h": "2H", "4h": "4H", "6h": "6H", "12h": "12H",
    "1d": "1D", "1w": "1W",
}
BINANCE_INTERVALS = {
    "1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1h": "1h", "2h": "2h", "4h": "4h", "6h": "6h", "12h": "12h",
    "1d": "1d", "1w": "1w",
}


def bybit_candles(symbol: str, interval: str, limit: int, request_json: JsonRequest, *, before: int | None = None, on_page=None) -> tuple[pd.DataFrame, list[object]]:
    rows: list[dict[str, object]] = []
    raw_pages: list[object] = []
    end: int | None = before
    while len(rows) < limit:
        page_size = min(1000, limit - len(rows))
        params = {"category": "spot", "symbol": f"{symbol}USDT", "interval": BYBIT_INTERVALS[interval], "limit": str(page_size)}
        if end is not None:
            params["end"] = str(end)
        payload = request_json("https://api.bybit.com/v5/market/kline", params)
        raw_pages.append(payload)
        if not isinstance(payload, dict) or payload.get("retCode") != 0:
            raise RuntimeError("Bybit returned an invalid candle response.")
        page = payload.get("result", {}).get("list", [])
        if not isinstance(page, list) or not page:
            break
        for item in page:
            if isinstance(item, list) and len(item) >= 6:
                rows.append(dict(zip(("timestamp", "open", "high", "low", "close", "volume"), item[:6])))
        earliest = min(int(item[0]) for item in page if isinstance(item, list) and item)
        if on_page is not None:
            on_page(canonical_candles(rows, symbol, interval, "BYBIT"))
        next_end = earliest - 1
        if end is not None and next_end >= end:
            break
        end = next_end
        if len(page) < page_size:
            break
    return canonical_candles(rows[:limit], symbol, interval, "BYBIT"), raw_pages


def okx_candles(symbol: str, interval: str, limit: int, request_json: JsonRequest, *, before: int | None = None, on_page=None) -> tuple[pd.DataFrame, list[object]]:
    rows: list[dict[str, object]] = []
    raw_pages: list[object] = []
    after: int | None = before
    while len(rows) < limit:
        page_size = min(300, limit - len(rows))
        params = {"instId": f"{symbol}-USDT", "bar": OKX_INTERVALS[interval], "limit": str(page_size)}
        if after is not None:
            params["after"] = str(after)
        payload = request_json("https://www.okx.com/api/v5/market/history-candles", params)
        raw_pages.append(payload)
        if not isinstance(payload, dict) or payload.get("code") != "0":
            raise RuntimeError("OKX returned an invalid candle response.")
        page = payload.get("data", [])
        if not isinstance(page, list) or not page:
            break
        for item in page:
            if isinstance(item, list) and len(item) >= 6:
                rows.append(dict(zip(("timestamp", "open", "high", "low", "close", "volume"), item[:6])))
        earliest = min(int(item[0]) for item in page if isinstance(item, list) and item)
        if on_page is not None:
            on_page(canonical_candles(rows, symbol, interval, "OKX"))
        if after is not None and earliest >= after:
            break
        after = earliest
        if len(page) < page_size:
            break
    return canonical_candles(rows[:limit], symbol, interval, "OKX"), raw_pages


def binance_candles(symbol: str, interval: str, limit: int, request_json: JsonRequest, *, before: int | None = None, on_page=None) -> tuple[pd.DataFrame, list[object]]:
    rows: list[dict[str, object]] = []
    raw_pages: list[object] = []
    end_time: int | None = before
    while len(rows) < limit:
        page_size = min(1000, limit - len(rows))
        params = {"symbol": f"{symbol}USDT", "interval": BINANCE_INTERVALS[interval], "limit": str(page_size)}
        if end_time is not None:
            params["endTime"] = str(end_time)
        payload = request_json("https://api.binance.com/api/v3/klines", params)
        raw_pages.append(payload)
        if not isinstance(payload, list) or not payload:
            break
        for item in payload:
            if isinstance(item, list) and len(item) >= 6:
                rows.append(dict(zip(("timestamp", "open", "high", "low", "close", "volume"), item[:6])))
        earliest = min(int(item[0]) for item in payload if isinstance(item, list) and item)
        if on_page is not None:
            on_page(canonical_candles(rows, symbol, interval, "BINANCE"))
        next_end = earliest - 1
        if end_time is not None and next_end >= end_time:
            break
        end_time = next_end
        if len(payload) < page_size:
            break
    return canonical_candles(rows[:limit], symbol, interval, "BINANCE"), raw_pages
