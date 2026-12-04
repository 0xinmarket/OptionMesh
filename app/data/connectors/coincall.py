"""CoinCall public REST options. Discovery is driven by the native catalogue."""
from __future__ import annotations

from math import isfinite
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from random import uniform
from threading import RLock
from time import monotonic
from urllib.parse import quote

import pandas as pd

from app.core.capabilities import ConnectorCapabilities
from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, normalize_expiry, numeric, utc_timestamp


def _finite(value: object, *, minimum: float | None = None) -> float:
    number = numeric(value)
    return number if isfinite(number) and (minimum is None or number >= minimum) else float('nan')


class CoinCallConnector(BaseConnector):
    exchange = 'coincall'
    rest_url = 'https://api.coincall.com'

    def __init__(self, _: dict[str, str] | None = None) -> None:
        super().__init__()
        self._catalog_lock = RLock()
        self._config_cache: tuple[float, dict] | None = None
        self._instruments_cache: dict[str, tuple[float, list[dict]]] = {}
        self._index_cache: tuple[float, dict[str, float], pd.Timestamp] | None = None
        self._retry_at = 0.0
        self._failures = 0

    @classmethod
    def capabilities(cls) -> ConnectorCapabilities:
        # Recent per-contract prints lack a documented unique event ID. Do not
        # advertise complete trade delivery or anonymous option sockets yet.
        return ConnectorCapabilities(public_websocket=False, trades=False,
                                     contract_volume=False, candles=False,
                                     remote_history='not-verified')

    def _public(self, path: str, *, expected: type = list) -> object:
        if monotonic() < self._retry_at:
            raise ConnectorError('CoinCall public API retry is in backoff.')
        try:
            payload = self._get(self.rest_url + path)
        except ConnectorError as error:
            self._failures += 1
            delay = min(300.0, 15.0 * 2 ** min(self._failures - 1, 5)) * uniform(.8, 1.2)
            response = getattr(error.__cause__, 'response', None)
            header = response.headers.get('Retry-After') if response is not None else None
            if header:
                try:
                    seconds = float(header)
                except ValueError:
                    try:
                        seconds = (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds()
                    except (TypeError, ValueError, OverflowError):
                        seconds = 0.0
                if isfinite(seconds):
                    delay = max(delay, seconds)
            self._retry_at = monotonic() + max(0.0, delay)
            raise
        if not isinstance(payload, dict) or payload.get('code') != 0:
            code = payload.get('code') if isinstance(payload, dict) else 'invalid'
            raise ConnectorError(f'CoinCall public response failed (code {code}).')
        data = payload.get('data')
        if not isinstance(data, expected):
            raise ConnectorError('CoinCall returned malformed public market data.')
        self._failures = 0
        return data

    def _config(self) -> dict[str, dict]:
        with self._catalog_lock:
            if self._config_cache and monotonic() - self._config_cache[0] < 300:
                return self._config_cache[1]
            data = self._public('/open/public/config/v1', expected=dict)
            config = data.get('optionConfig')
            if not isinstance(config, dict) or any(
                not isinstance(value, dict) or not value.get('base') for value in config.values()
            ):
                raise ConnectorError('CoinCall option configuration is incomplete.')
            self._config_cache = (monotonic(), config)
            # Bound metadata to the currently configured universe.
            assets = {str(value['base']).upper() for value in config.values()}
            self._instruments_cache = {key: value for key, value in self._instruments_cache.items() if key in assets}
            return config

    def _instruments(self, asset: str, *, refresh: bool = False) -> list[dict]:
        with self._catalog_lock:
            cached = self._instruments_cache.get(asset)
            if cached and not refresh and monotonic() - cached[0] < 300:
                return cached[1]
            data = self._public('/open/option/getInstruments/' + quote(asset, safe=''))
            names = set()
            for item in data:
                if not isinstance(item, dict):
                    raise ConnectorError('CoinCall instrument catalogue is malformed.')
                name = item.get('symbolName')
                if (not name or name in names or item.get('baseCurrency') != asset
                    or str(name).split('-')[-1] not in {'C', 'P'}
                    or not isfinite(_finite(item.get('strike'), minimum=1e-12))
                    or not item.get('expirationTimestamp')):
                    raise ConnectorError('CoinCall instrument identity is incomplete or duplicated.')
                try:
                    utc_timestamp(item['expirationTimestamp'])
                except (ValueError, TypeError, OverflowError) as error:
                    raise ConnectorError('CoinCall instrument expiration is invalid.') from error
                names.add(name)
            self._instruments_cache[asset] = (monotonic(), data)
            return data

    def _indexes(self) -> tuple[dict[str, float], pd.Timestamp]:
        with self._catalog_lock:
            if self._index_cache and monotonic() - self._index_cache[0] < 5:
                return self._index_cache[1], self._index_cache[2]
            data = self._public('/open/futures/market/symbol/v1')
            indexes = {}
            for item in data:
                if not isinstance(item, dict) or not item.get('symbol'):
                    raise ConnectorError('CoinCall index catalogue is malformed.')
                if item['symbol'] in indexes:
                    raise ConnectorError('CoinCall index catalogue contains duplicate symbols.')
                indexes[item['symbol']] = _finite(item.get('indexPrice'), minimum=1e-12)
            received = utc_timestamp()
            # Native ts is instrument creation time in the observed response,
            # not index observation time. Keep receipt provenance explicit.
            self._index_cache = (monotonic(), indexes, received)
            return indexes, received

    def get_underlying_quote(self, symbol: str) -> float | None:
        indexes, _ = self._indexes()
        matching = [indexes.get(index, float('nan')) for index, settings in self._config().items()
                    if str(settings['base']).upper() == symbol.upper()]
        valid = [value for value in matching if isfinite(value)]
        return float(pd.Series(valid).median()) if valid else None

    @staticmethod
    def _identity(item: dict) -> dict[str, object]:
        return {'instrument': item['symbolName'], 'underlying': item['baseCurrency'],
                'expiry': utc_timestamp(item['expirationTimestamp']).isoformat(),
                'strike': numeric(item['strike']), 'option_type': item['symbolName'].split('-')[-1]}

    def list_instruments(self) -> pd.DataFrame:
        rows = []
        # No BTC/ETH whitelist, no first-page or first-N truncation. These
        # endpoints return complete lists (no pagination parameter documented).
        config = self._config()
        for asset in sorted({str(settings['base']).upper() for settings in config.values()}):
            for item in self._instruments(asset):
                index = item['symbolName'].split('-')[0]
                settings = config.get(index)
                if settings is None or str(settings['base']).upper() != asset:
                    raise ConnectorError('CoinCall contract has no matching index configuration.')
                rows.append({'exchange': self.exchange, **self._identity(item),
                             'native_index': index, 'is_active': item.get('isActive'),
                             'quote_currency': settings.get('settle'),
                             'settlement_currency': settings.get('settle')})
        frame = pd.DataFrame(rows, columns=['exchange', 'instrument', 'underlying', 'expiry',
                                          'strike', 'option_type', 'native_index', 'is_active',
                                          'quote_currency', 'settlement_currency'])
        frame.attrs['coverage_complete'] = True
        return frame

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        asset = symbol.upper()
        indexes = [(index, config) for index, config in self._config().items()
                   if str(config['base']).upper() == asset]
        rows = []
        for index, settings in indexes:
            instruments = {item['symbolName']: item for item in self._instruments(asset)
                           if item['symbolName'].startswith(index + '-')}
            if not instruments:
                continue  # Configured but not listed is not a failing market request.
            indexes, index_received = self._indexes()
            data = self._public('/open/option/get/v1/' + quote(index, safe=''))
            received = utc_timestamp()
            entries = []
            for cell in data:
                if not isinstance(cell, dict):
                    raise ConnectorError('CoinCall option chain is malformed.')
                for side in ('callOption', 'putOption'):
                    entry = cell.get(side)
                    if entry is not None:
                        if not isinstance(entry, dict):
                            raise ConnectorError('CoinCall option quote is malformed.')
                        entries.append(entry)
            names = [entry.get('symbol') for entry in entries]
            if len(set(names)) != len(names):
                raise ConnectorError('CoinCall option chain contains duplicate instruments.')
            if set(names) - instruments.keys():
                instruments = {item['symbolName']: item for item in self._instruments(asset, refresh=True)
                               if item['symbolName'].startswith(index + '-')}
            for item in entries:
                native = instruments.get(item.get('symbol'))
                if (native is None or item.get('baseToken') != asset
                    or item.get('endTime') != native['expirationTimestamp']
                    or numeric(item.get('strike')) != numeric(native['strike'])):
                    raise ConnectorError('CoinCall quote and contract identity disagree.')
                identity = self._identity(native)
                if native.get('isActive') is False or utc_timestamp(native['expirationTimestamp']) <= received:
                    continue
                if expiry and normalize_expiry(identity['expiry']) != normalize_expiry(expiry):
                    continue
                row = {'exchange': self.exchange, **identity,
                       'native_index': index,
                       'native_instrument_id': str(item.get('optionId') or ''),
                       'price_currency': 'USD', 'quote_currency': settings.get('settle'),
                       'settlement_currency': settings.get('settle'),
                       # OI/amounts are already denominated in baseCurrency, not
                       # minimum-order-size lots. Factor 1 is a unit conversion.
                       'contract_multiplier': 1.0, 'quantity_unit': 'UNDERLYING',
                       'multiplier_source': 'COINCALL_BASE_CURRENCY_QUANTITY',
                       'open_interest': _finite(item.get('openInterest'), minimum=0),
                       'volume_24h': _finite(item.get('volume24h'), minimum=0),
                       'source_volume': _finite(item.get('volume'), minimum=0),
                       'volume_24h_basis': 'native_volume24h' if item.get('volume24h') is not None else 'unavailable_period',
                       # Native underlyingPrice differs by expiry (forward).
                       # Do not use it as the common spot/index for notionals.
                       'underlying_price': indexes.get(index, float('nan')),
                       'forward_price_native': _finite(item.get('underlyingPrice'), minimum=1e-12),
                       'index_received_timestamp': index_received,
                       'underlying_price_source': 'COINCALL_PUBLIC_INDEX',
                       'timestamp': received, 'received_timestamp': received,
                       'timestamp_source': 'LOCAL_RECEIVED_TIME', 'iv_method': 'VENUE_MARK_IV',
                       'greeks_source': 'COINCALL_MARK',
                       'bid_size': _finite(item.get('bidSize'), minimum=0),
                       'ask_size': _finite(item.get('askSize'), minimum=0)}
                for target, field in [('bid', 'bid'), ('ask', 'ask'), ('mark', 'markPrice'), ('last', 'lastPrice')]:
                    row[target] = _finite(item.get(field), minimum=1e-12)
                for target, field in [('mark_iv', 'markIv'), ('bid_iv', 'bidIv'), ('ask_iv', 'askIv')]:
                    row[target] = _finite(item.get(field), minimum=1e-12) * 100
                for greek in ('delta', 'gamma', 'vega', 'theta', 'rho'):
                    row[greek] = _finite(item.get(greek))
                rows.append(row)
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        return chain[[column for column in ('exchange', 'instrument', 'underlying', 'expiry',
                      'strike', 'option_type', 'open_interest', 'contract_multiplier', 'timestamp') if column in chain]]

    def get_orderbook(self, instrument: str) -> dict:
        book = self._public('/open/option/order/orderbook/v1/' + quote(instrument, safe=''), expected=dict)
        if book.get('symbol') != instrument:
            raise ConnectorError('CoinCall orderbook instrument disagrees with the request.')
        prices = {}
        for side in ('bids', 'asks'):
            levels = book.get(side)
            if not isinstance(levels, list) or any(
                not isinstance(level, dict)
                or not isfinite(_finite(level.get('price'), minimum=1e-12))
                or not isfinite(_finite(level.get('size'), minimum=0))
                for level in levels
            ):
                raise ConnectorError('CoinCall orderbook contains invalid levels.')
            prices[side] = [numeric(level['price']) for level in levels if numeric(level['size']) > 0]
        if prices['bids'] and prices['asks'] and max(prices['bids']) > min(prices['asks']):
            raise ConnectorError('CoinCall orderbook is crossed; its snapshot is not usable.')
        return book

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        raise ConnectorError('CoinCall complete anonymous option-trade delivery is not verified.')

    def subscribe_orderbook(self, symbol: str, callback):
        raise ConnectorError('CoinCall anonymous option WebSocket is not verified; use public REST.')

    def subscribe_trades(self, symbol: str, callback):
        raise ConnectorError('CoinCall anonymous option WebSocket is not verified; use public REST.')
