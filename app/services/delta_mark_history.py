"""Bounded reads of closed Delta model marks for the terminal's daily history."""
from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import pandas as pd
import requests

from app.data.schemas import utc_timestamp
from app.services.greeks import black_scholes, implied_volatility
from app.services.volatility import atm_iv, put_call_skew_details

DELTA = "https://api.india.delta.exchange/v2"


class DeltaMarkHistoryClient:
    def __init__(self, symbol="BTC"):
        if symbol not in ("BTC", "ETH", "SOL"):
            raise ValueError("Unsupported Delta pilot underlying")
        self.symbol = symbol
        self.index_symbol = {"BTC": ".DEXBTUSD", "ETH": ".DEETHUSD", "SOL": ".DESOLUSD"}[symbol]
        self.bytes = 0
        self.lock = Lock()
        self.catalogue = {}

    def account(self, size):
        with self.lock:
            self.bytes += size
            if self.bytes > 256 * 1024**2:
                raise RuntimeError("Pilot transfer ceiling reached (256 MiB)")

    def http(self, url, params):
        # No retries on invalid data; transient transport failures have two bounded retries.
        for attempt in range(3):
            try:
                with requests.get(url, params=params, timeout=(10, 30)) as response:
                    self.account(len(response.content))
                    if response.status_code in (429, 502, 503, 504) and attempt < 2:
                        time.sleep(1 + attempt)
                        continue
                    response.raise_for_status()
                    payload = response.json()
                if payload.get("error") or payload.get("success") is False:
                    raise ValueError(str(payload)[:200])
                return payload["result"]
            except (requests.Timeout, requests.ConnectionError):
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)

    def candles(self, symbol, start, end, resolution="15m"):
        rows = self.http(DELTA + "/history/candles", {"symbol": symbol, "resolution": resolution,
                        "start": int(start.timestamp()), "end": int(end.timestamp())})
        if len(rows) >= 2000:
            raise ValueError("Candle response possibly truncated")
        return rows

    def delta_products(self, expiry):
        key = expiry.strftime("%Y-%m-%d")
        if key not in self.catalogue:
            rows = self.http(DELTA + "/products", {"contract_types": "call_options,put_options",
                             "states": "live,expired", "expiry": key, "page_size": 1000})
            if len(rows) >= 1000:
                raise ValueError("Catalogue possibly truncated")
            self.catalogue[key] = [row for row in rows if row.get("underlying_asset", {}).get("symbol") == self.symbol
                                   and row.get("quoting_asset", {}).get("symbol") == "USD"
                                   and row.get("settling_asset", {}).get("symbol") == "USD"]
        return self.catalogue[key]

    def delta_day(self, day, end=None):
        end = min(end, day + pd.Timedelta(days=1)) if end is not None else day + pd.Timedelta(days=1)
        spots = closed_candles(self.candles(self.index_symbol, day, end), day, end)
        if not spots:
            raise ValueError("No closed index candle")
        # Choose the nearest historically listed Friday term, before inspecting option values.
        terms = []
        for expiry in pd.date_range(day + pd.Timedelta(days=14), day + pd.Timedelta(days=60), freq="W-FRI"):
            listed = [row for row in self.delta_products(expiry)
                      if utc_timestamp(row.get("launch_time")) <= day]
            if listed:
                actual = pd.Timestamp(listed[0]["settlement_time"])
                if any(pd.Timestamp(row["settlement_time"]) != actual for row in listed):
                    raise ValueError("Mixed settlements in catalogue cohort")
                terms.append((abs((actual - day).total_seconds() / 86400 - 30), actual, listed))
        if not terms:
            raise ValueError("No historically listed maturity in bounded universe")
        _, expiry, products = min(terms, key=lambda term: (term[0], term[1]))
        first_spot = spots[min(spots)]
        selected = {}
        for side in ("C", "P"):
            side_rows = [row for row in products if row["contract_type"] == ("call_options" if side == "C" else "put_options")]
            for ratio in (.75, .8125, .875, .9375, 1., 1.0625, 1.125, 1.1875, 1.25):
                if side_rows:
                    row = min(side_rows, key=lambda r: abs(float(r["strike_price"]) / first_spot - ratio))
                    selected[row["symbol"]] = row
        def load(row):
            return row, closed_candles(self.candles("MARK:" + row["symbol"], day, end), day, end)
        with ThreadPoolExecutor(max_workers=3) as pool:
            contracts = list(pool.map(load, selected.values()))
        output = []
        for checkpoint in checkpoints(day):
            if checkpoint > end:
                break
            rows = []
            spot = spots.get(int(checkpoint.timestamp()))
            for product, prices in contracts:
                price = prices.get(int(checkpoint.timestamp()))
                if spot and price is not None and utc_timestamp(product["launch_time"]) <= checkpoint:
                    rows.append(model_row("delta", product["symbol"], product["strike_price"],
                                          product["symbol"][0], expiry, checkpoint, spot, price))
            output.append(measure(rows, checkpoint))
        return {"points": output, "expiry": expiry.isoformat(), "selected_contracts": list(selected),
                "limitation": "Model marks, not bid/ask; intra-candle mark age is unknown; nearest listed term, not constant 30D"}


def finite(value):
    return value is not None and math.isfinite(float(value))


def checkpoints(day):
    return pd.date_range(day + pd.Timedelta(minutes=15), periods=96, freq="15min")


def closed_candles(rows, start, end):
    values = {}
    for row in rows:
        at, price = int(row["time"]) + 900, float(row["close"])
        if int(start.timestamp()) < at <= int(end.timestamp()) and finite(price) and price > 0:
            if at in values and values[at] != price:
                raise ValueError("Conflicting candle duplicate")
            values[at] = price
    return values


def model_row(venue, name, strike, side, expiry, at, spot, price):
    spot, strike = float(spot), float(strike)
    dte = (expiry - at).total_seconds() / 86400
    iv = implied_volatility(float(price), spot, strike, dte / 365, side, 0., 0.)
    if not finite(iv) or not 0 < iv < 500:
        return None
    return {"exchange": venue, "instrument": name, "expiry": expiry, "dte": dte, "strike": strike,
            "option_type": side, "underlying_price": spot, "mark_iv": iv}


def measure(rows, at):
    rows = [row for row in rows if row is not None]
    frame = black_scholes(pd.DataFrame(rows)) if rows else pd.DataFrame()
    iv = atm_iv(frame)
    skew, method = put_call_skew_details(frame)
    return {"timestamp": at.isoformat(), "contracts": len(rows), "iv_atm": iv if finite(iv) else None,
            "skew": skew if finite(skew) else None, "skew_method": method}
