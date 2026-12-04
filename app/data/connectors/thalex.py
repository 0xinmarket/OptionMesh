"""Public Thalex options: USD forward values, not upfront USDt premiums."""
from __future__ import annotations

from math import isfinite
from random import uniform
from threading import RLock
from time import monotonic

import pandas as pd

from app.core.capabilities import ConnectorCapabilities
from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, numeric, normalize_expiry, utc_timestamp


def _finite(value: object, minimum: float | None = None) -> float:
    number = numeric(value)
    return number if isfinite(number) and (minimum is None or number >= minimum) else float('nan')


class ThalexConnector(BaseConnector):
    exchange = 'thalex'
    rest_url = 'https://thalex.com/api/v2/public'
    ws_url = 'wss://thalex.com/ws/api/v2'

    def __init__(self, _: dict[str, str] | None = None) -> None:
        super().__init__()
        self._catalog_lock = RLock()
        self._catalog_cache: tuple[float, dict[str, dict]] | None = None
        self._ticks: dict[str, dict] = {}
        self._tick_thread = None
        self._subscription: dict = {}
        self._accepted_channels: set[str] = set()
        self._retry_at = 0.
        self._failures = 0

    @classmethod
    def capabilities(cls) -> ConnectorCapabilities:
        # Public prints have no event ID or replay cursor. Do not pretend a
        # rounded timestamp proves exactly-once flow or expose account routes.
        return ConnectorCapabilities(trades=False, candles=False,
                                     remote_history='public mark/index OHLC; not imported')

    def _public(self, method: str, params: dict | None = None):
        if monotonic() < self._retry_at:
            raise ConnectorError('Thalex public API retry is in backoff.')
        try:
            payload = self._get(f'{self.rest_url}/{method}', params=params)
        except ConnectorError as error:
            self._failures += 1
            delay = min(300., 15. * 2 ** min(self._failures - 1, 5)) * uniform(.8, 1.2)
            response = getattr(error.__cause__, 'response', None)
            if response is not None:
                retry = _finite(response.headers.get('Retry-After'), 0)
                if isfinite(retry):
                    delay = max(delay, retry)
            self._retry_at = monotonic() + delay
            raise
        if not isinstance(payload, dict) or payload.get('error') is not None or 'result' not in payload:
            raise ConnectorError('Thalex public response has no verified success result.')
        self._failures = 0
        return payload['result']

    @staticmethod
    def _identity(native: dict) -> dict:
        root = native['instrument_name'].split('-', 1)[0]
        known_size = root in {'BTC', 'ETH'} and native['underlying'] == root + 'USD'
        return {'instrument': native['instrument_name'], 'native_instrument_id': native['instrument_name'],
                'underlying': root, 'native_underlying': native['underlying'], 'native_product': native['product'],
                'expiry': utc_timestamp(native['expiration_timestamp']).isoformat(),
                'source_expiry': utc_timestamp(native['expiration_timestamp']).isoformat(),
                'strike': _finite(native['strike_price'], 1e-12),
                'option_type': 'C' if native['option_type'] == 'call' else 'P',
                'quote_currency': 'USD', 'settlement_currency': 'USDt',
                'settlement_style': 'FUTURES_STYLE_MARGINED_OPTION', 'pricing_basis': 'FORWARD_PREMIUM',
                'contract_multiplier': 1. if known_size else float('nan'),
                'contract_multiplier_source': 'THALEX_BTC_ETH_CONTRACT_SPEC' if known_size else 'UNAVAILABLE',
                'quote_usd_rate': 1., 'premium_style': 'FORWARD_VALUE_NOT_UPFRONT_PAYMENT'}

    def _catalogue(self) -> dict[str, dict]:
        with self._catalog_lock:
            if self._catalog_cache and monotonic() - self._catalog_cache[0] < 300:
                return self._catalog_cache[1]
            entries = self._public('instruments', {'instrument_type': 'options'})
            if not isinstance(entries, list):
                raise ConnectorError('Thalex option catalogue is malformed.')
            catalogue = {}
            for item in entries:
                if (not isinstance(item, dict) or item.get('type') != 'option'
                    or not item.get('instrument_name') or not item.get('underlying') or not item.get('product')
                    or item.get('option_type') not in {'call', 'put'} or item.get('base_currency') != 'USD'
                    or not isfinite(_finite(item.get('strike_price'), 1e-12))
                    or not isfinite(_finite(item.get('expiration_timestamp'), 1e-12))):
                    raise ConnectorError('Thalex option catalogue identity is incomplete.')
                name = item['instrument_name']
                root = name.split('-', 1)[0]
                if item['underlying'] != root + 'USD' or item['product'] != 'O' + item['underlying']:
                    raise ConnectorError('Thalex root, index and product identities disagree.')
                if name in catalogue:
                    raise ConnectorError('Thalex option catalogue contains duplicate identities.')
                try:
                    native_expiry = utc_timestamp(item['expiration_timestamp'])
                except (ValueError, TypeError, OverflowError) as error:
                    raise ConnectorError('Thalex native expiration is invalid.') from error
                if native_expiry.strftime('%Y-%m-%d') != item.get('expiry_date'):
                    raise ConnectorError('Thalex native expiration contradicts its date.')
                catalogue[name] = {field: item.get(field) for field in (
                    'instrument_name', 'underlying', 'product', 'type', 'option_type', 'strike_price',
                    'base_currency', 'expiration_timestamp', 'expiry_date', 'tick_size', 'volume_tick_size')}
            old = set(self._catalog_cache[1]) if self._catalog_cache else set()
            self._catalog_cache = (monotonic(), catalogue)
            self._ticks = {name: tick for name, tick in self._ticks.items() if name in catalogue}
            if old != set(catalogue) and self._subscription:
                self._subscription.update(self._command(catalogue))
                self._accepted_channels.clear()
                with self._ws_lock:
                    for socket in list(self._ws_apps):
                        if socket.url == self.ws_url:
                            socket.close(timeout=0)
            return catalogue

    def list_instruments(self) -> pd.DataFrame:
        frame = pd.DataFrame([{'exchange': self.exchange, **self._identity(item)}
                             for item in self._catalogue().values()])
        frame.attrs['coverage_complete'] = True
        return frame

    @staticmethod
    def _command(names) -> dict:
        return {'id': 1, 'method': 'public/subscribe', 'params': {'channels':
                ['instruments'] + [f'ticker.{name}.5000ms' for name in sorted(names)]}}

    @staticmethod
    def _ws_is_market_message(payload: dict) -> bool:
        return bool(payload.get('channel_name') and isinstance(payload.get('notification'), (dict, list)))

    def websocket_tick(self, payload: dict) -> None:
        rejected = payload.get('error') is not None
        if payload.get('id') == 1:
            accepted = payload.get('result')
            if not isinstance(accepted, list) or not set(self._subscription['params']['channels']) <= set(accepted):
                rejected = True
            else:
                self._accepted_channels = set(accepted)
        if rejected:
            with self._ws_lock:
                self._ws_last_error = 'Thalex public subscription was rejected or incomplete.'
                for socket in list(self._ws_apps):
                    if socket.url == self.ws_url:
                        socket.close(timeout=0)
            raise ConnectorError(self._ws_last_error)
        channel, tick = payload.get('channel_name', ''), payload.get('notification')
        if channel == 'instruments' and isinstance(tick, list):
            with self._catalog_lock:
                names = set(self._catalog_cache[1]) if self._catalog_cache else set()
                for change in tick:
                    if not isinstance(change, dict):
                        raise ConnectorError('Thalex instrument update is malformed.')
                    added, removed = change.get('added'), change.get('removed')
                    if ((isinstance(added, dict) and added.get('type') == 'option' and added.get('instrument_name') not in names)
                        or (isinstance(removed, dict) and removed.get('instrument_name') in names)):
                        # The existing poll reconciles metadata before resubscribing;
                        # no collector/socket is created per newly discovered root.
                        if self._catalog_cache:
                            self._catalog_cache = (0., self._catalog_cache[1])
            return
        if not channel.startswith('ticker.'):
            return
        name = channel[len('ticker.'):].rsplit('.', 1)[0]
        if not isinstance(tick, dict):
            raise ConnectorError('Thalex public ticker is malformed.')
        stamp = _finite(tick.get('mark_timestamp'), 1e-12)
        received = utc_timestamp()
        if not isfinite(stamp) or utc_timestamp(stamp) > received + pd.Timedelta(seconds=1):
            raise ConnectorError(f'Thalex ticker timestamp is invalid or in the future: native={stamp}, received={received}.')
        with self._catalog_lock:
            if not self._catalog_cache or name not in self._catalog_cache[1]:
                raise ConnectorError('Thalex ticker has no verified native identity.')
            old = self._ticks.get(name)
            if old and stamp < old['mark_timestamp']:
                return
            self._ticks[name] = {field: tick.get(field) for field in (
                'mark_timestamp', 'mark_price', 'forward', 'index', 'iv', 'delta',
                'open_interest', 'volume_24h', 'value_24h', 'best_bid_price', 'best_bid_amount',
                'best_ask_price', 'best_ask_amount', 'last_price')}
            self._ticks[name]['received_timestamp'] = received

    def subscribe_ticks(self):
        catalogue = self._catalogue()
        with self._catalog_lock:
            if self._tick_thread is not None and self._tick_thread.is_alive():
                return self._tick_thread
            if not catalogue:
                raise ConnectorError('Thalex has no listed options.')
            self._subscription.update(self._command(catalogue))
            self._accepted_channels.clear()
            self._tick_thread = self._websocket(self.ws_url, self._subscription, self.websocket_tick)
            return self._tick_thread

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        catalogue = self._catalogue()
        self.subscribe_ticks()
        now, rows = utc_timestamp(), []
        with self._catalog_lock:
            ticks = dict(self._ticks)
        for name, native in catalogue.items():
            identity = self._identity(native)
            if identity['underlying'] != symbol.upper() or utc_timestamp(identity['expiry']) <= now:
                continue
            if expiry and normalize_expiry(identity['expiry']) != normalize_expiry(expiry):
                continue
            tick = ticks.get(name)
            if not tick:
                continue  # Explicit partial snapshot while anonymous full ticks arrive.
            row = {'exchange': self.exchange, **identity, 'price_currency': 'USD',
                   'underlying_price': _finite(tick.get('index'), 1e-12),
                   'underlying_price_source': 'THALEX_MARKING_INDEX',
                   'forward_price_native': _finite(tick.get('forward'), 1e-12),
                   'forward_price': _finite(tick.get('forward'), 1e-12), 'strike_model': identity['strike'],
                   'timestamp': utc_timestamp(tick['mark_timestamp']),
                   'received_timestamp': tick['received_timestamp'], 'timestamp_source': 'NATIVE_MARK_TIMESTAMP',
                   'iv_method': 'VENUE_MARK_IV', 'mark_iv': iv_percent(tick.get('iv'), 'fraction'),
                   'open_interest': _finite(tick.get('open_interest'), 0),
                   'volume_24h': _finite(tick.get('volume_24h'), 0),
                   'native_value_24h': _finite(tick.get('value_24h'), 0),
                   'volume_24h_basis': 'THALEX_NATIVE_CONTRACTS_24H',
                   'native_delta': _finite(tick.get('delta')), 'greeks_source': 'THALEX_NATIVE_DELTA',
                   'settlement_conversion_applied': False}
            for target, field in (('bid', 'best_bid_price'), ('ask', 'best_ask_price'),
                                   ('mark', 'mark_price'), ('last', 'last_price'),
                                   ('bid_size', 'best_bid_amount'), ('ask_size', 'best_ask_amount')):
                row[target] = _finite(tick.get(field), 0)
            rows.append(row)
        frame = pd.DataFrame(rows) if rows else empty_chain()
        frame.attrs['coverage_complete'] = len(rows) == sum(self._identity(item)['underlying'] == symbol.upper()
            and utc_timestamp(item['expiration_timestamp']) > now
            and (not expiry or normalize_expiry(item['expiry_date']) == normalize_expiry(expiry))
            for item in catalogue.values())
        return frame

    def get_underlying_quote(self, symbol: str) -> float | None:
        value = self._public('index', {'underlying': symbol.upper() + 'USD'})
        price = _finite(value.get('price'), 1e-12) if isinstance(value, dict) else float('nan')
        return price if isfinite(price) else None

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        frame = self.get_option_chain(symbol)
        return frame[[field for field in ('exchange', 'instrument', 'underlying', 'expiry', 'strike',
                                          'option_type', 'open_interest', 'contract_multiplier', 'timestamp') if field in frame]]

    def get_orderbook(self, instrument: str) -> dict:
        if instrument not in self._catalogue():
            raise ConnectorError('Thalex book instrument is not in the verified catalogue.')
        book = self._public('book', {'instrument_name': instrument})
        if not isinstance(book, dict) or not isfinite(_finite(book.get('time'), 1e-12)):
            raise ConnectorError('Thalex book has no snapshot time.')
        prices = {}
        for side in ('bids', 'asks'):
            levels = book.get(side)
            if not isinstance(levels, list) or any(not isinstance(level, list) or len(level) < 2
                or not isfinite(_finite(level[0], 0)) or not isfinite(_finite(level[1], 0)) for level in levels):
                raise ConnectorError('Thalex book contains invalid levels.')
            prices[side] = [float(level[0]) for level in levels if float(level[1]) > 0]
        if prices['bids'] and prices['asks'] and max(prices['bids']) > min(prices['asks']):
            raise ConnectorError('Thalex book is crossed.')
        return {**book, 'instrument': instrument, 'continuity': 'REST_SNAPSHOT_ONLY_NO_SEQUENCE'}

    def subscribe_orderbook(self, symbol: str, callback):
        return self._websocket(self.ws_url, {'id': 2, 'method': 'public/subscribe',
            'params': {'channels': [f'book.{symbol}.none.5.1000ms']}}, callback)

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        frame = empty_trades()
        frame.attrs.update(coverage_complete=False, reason='PUBLIC_PRINTS_HAVE_NO_VERIFIED_EVENT_ID')
        return frame

    def subscribe_trades(self, symbol: str, callback):
        raise ConnectorError('Thalex public prints have no verified exactly-once event identity.')
