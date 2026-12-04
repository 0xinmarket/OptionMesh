"""Anonymous Bullish options; native forward premiums are NOT spot premiums."""
from __future__ import annotations

from math import isfinite
from random import uniform
from threading import RLock
from time import monotonic
from urllib.parse import quote

import pandas as pd

from app.core.capabilities import ConnectorCapabilities
from app.data.connectors.base_connector import BaseConnector, ConnectorError
from app.data.schemas import empty_chain, empty_trades, iv_percent, normalize_expiry, numeric, utc_timestamp


def _finite(value: object, minimum: float | None = None) -> float:
    number = numeric(value)
    return number if isfinite(number) and (minimum is None or number >= minimum) else float('nan')


class BullishConnector(BaseConnector):
    exchange = 'bullish'
    rest_url = 'https://api.exchange.bullish.com/trading-api'
    ws_url = 'wss://api.exchange.bullish.com/trading-api/v1/market-data/trades'

    def __init__(self, _: dict[str, str] | None = None) -> None:
        super().__init__()
        self._catalog_lock = RLock()
        self._catalog_cache: tuple[float, dict[str, dict]] | None = None
        self._index_cache: tuple[float, dict[str, dict]] | None = None
        self._ticks: dict[str, dict] = {}
        self._tick_offset: dict[str, int] = {}
        self._tick_thread = None
        self._tick_messages: list[dict] = []
        self._trade_messages: list[dict] = []
        self._retry_at = 0.0
        self._failures = 0

    @classmethod
    def capabilities(cls) -> ConnectorCapabilities:
        # Anonymous full-catalogue ticks verified; no candles or continuous
        # historical books are claimed.
        return ConnectorCapabilities(public_websocket=True, candles=False,
                                     remote_history='recent-prints; coverage-bounded')

    def _public(self, path: str, params: dict[str, str] | None = None,
                *, expected: type = list) -> object:
        if monotonic() < self._retry_at:
            raise ConnectorError('Bullish public API retry is in backoff.')
        try:
            payload = self._get(self.rest_url + path, params=params)
        except ConnectorError as error:
            self._failures += 1
            delay = min(300.0, 15.0 * 2 ** min(self._failures - 1, 5)) * uniform(.8, 1.2)
            response = getattr(error.__cause__, 'response', None)
            if response is not None:
                retry = _finite(response.headers.get('Retry-After'), 0)
                if isfinite(retry):
                    delay = max(delay, retry)
            self._retry_at = monotonic() + delay
            raise
        if not isinstance(payload, expected):
            raise ConnectorError('Bullish public market-data response is malformed.')
        self._failures = 0
        return payload

    def _markets(self) -> dict[str, dict]:
        with self._catalog_lock:
            if self._catalog_cache and monotonic() - self._catalog_cache[0] < 300:
                return self._catalog_cache[1]
            rows = self._public('/v1/markets', {'marketType': 'OPTION'})
            markets, ids = {}, set()
            for item in rows:
                if (not isinstance(item, dict) or not item.get('symbol')
                    or item.get('marketId') is None or item.get('marketType') != 'OPTION'
                    or item.get('optionType') not in {'CALL', 'PUT'}
                    or not item.get('underlyingBaseSymbol') or not item.get('expiryDatetime')
                    or not isfinite(_finite(item.get('optionStrikePrice'), 1e-12))):
                    raise ConnectorError('Bullish option catalogue identity is incomplete.')
                native_id, name = str(item['marketId']), str(item['symbol'])
                if name in markets or native_id in ids:
                    raise ConnectorError('Bullish option catalogue contains duplicate identities.')
                try:
                    utc_timestamp(item['expiryDatetime'])
                except (TypeError, ValueError, OverflowError) as error:
                    raise ConnectorError('Bullish native option expiration is invalid.') from error
                markets[name] = {key: item.get(key) for key in (
                    'symbol', 'marketId', 'underlyingBaseSymbol', 'underlyingQuoteSymbol',
                    'baseSymbol', 'quoteSymbol', 'expiryDatetime', 'optionStrikePrice',
                    'optionType', 'contractMultiplier', 'settlementAssetSymbol',
                    'marketEnabled', 'premiumCapRatio')}
                ids.add(native_id)
            # Whole non-paged native catalogue, not a BTC/ETH whitelist or maxItems=10.
            previous = set(self._catalog_cache[1]) if self._catalog_cache else set()
            self._catalog_cache = (monotonic(), markets)
            self._ticks = {name: tick for name, tick in self._ticks.items() if name in markets}
            if previous and previous != set(markets):
                # Reuse the managed reconnect loop with updated commands;
                # never add a socket per newly listed contract or root.
                if self._tick_messages:
                    self._tick_messages[:] = self._subscriptions('tick', markets)
                if self._trade_messages:
                    self._trade_messages[:] = self._subscriptions('anonymousTrades', markets)
                with self._ws_lock:
                    for socket in list(self._ws_apps):
                        if socket.url in (self.ws_url, self.ws_url.replace('/trades', '/tick')):
                            socket.close(timeout=0)
            return markets

    @staticmethod
    def _subscriptions(topic: str, names) -> list[dict]:
        return [{'jsonrpc': '2.0', 'type': 'command', 'method': 'subscribe',
                 'params': {'topic': topic, 'symbol': name}, 'id': str(i)}
                for i, name in enumerate(names, start=1)]

    @staticmethod
    def _identity(native: dict) -> dict:
        multiplier = _finite(native.get('contractMultiplier'), 1e-12)
        return {'instrument': native['symbol'], 'native_instrument_id': str(native['marketId']),
                'underlying': str(native['underlyingBaseSymbol']).upper(),
                'expiry': utc_timestamp(native['expiryDatetime']).isoformat(),
                'source_expiry': utc_timestamp(native['expiryDatetime']).isoformat(),
                'strike': _finite(native['optionStrikePrice'], 1e-12),
                'option_type': {'CALL': 'C', 'PUT': 'P'}[native['optionType']],
                'quote_currency': native.get('underlyingQuoteSymbol'),
                'settlement_currency': native.get('settlementAssetSymbol'),
                'contract_multiplier': multiplier, 'quantity_unit': 'CONTRACTS',
                'multiplier_source': 'BULLISH_NATIVE_MARKET' if isfinite(multiplier) else 'UNVERIFIED',
                'pricing_basis': 'FORWARD_PREMIUM',
                'settlement_style': 'FUTURES_STYLE_MARGINED_OPTION',
                'native_premium_cap_ratio': _finite(native.get('premiumCapRatio'), 0)}

    def list_instruments(self) -> pd.DataFrame:
        frame = pd.DataFrame([{'exchange': self.exchange, **self._identity(native),
                              'is_active': native.get('marketEnabled')}
                             for native in self._markets().values()])
        frame.attrs['coverage_complete'] = True
        return frame

    def _indexes(self) -> dict[str, dict]:
        with self._catalog_lock:
            if self._index_cache and monotonic() - self._index_cache[0] < 5:
                return self._index_cache[1]
            rows = self._public('/v1/index-prices')
            indexes = {}
            for row in rows:
                if not isinstance(row, dict) or not row.get('assetSymbol'):
                    raise ConnectorError('Bullish public index identity is malformed.')
                if row['assetSymbol'] in indexes:
                    raise ConnectorError('Bullish public index contains duplicate assets.')
                if row.get('updatedAtTimestamp') is None:
                    raise ConnectorError('Bullish index has no observation timestamp.')
                indexes[row['assetSymbol']] = {
                    'price': _finite(row.get('price'), 1e-12),
                    'timestamp': utc_timestamp(str(row['updatedAtTimestamp']))}
            self._index_cache = (monotonic(), indexes)
            return indexes

    def get_underlying_quote(self, symbol: str) -> float | None:
        value = self._indexes().get(symbol.upper(), {}).get('price', float('nan'))
        return value if isfinite(value) else None

    def _refresh_ticks(self, natives: list[dict]) -> None:
        # ponytail: eight REST ticks per poll; never mistake partial volume
        # coverage for a truncated catalogue. Shared tick stream can replace
        # this reconciliation budget once its anonymous option gate is proved.
        if not natives:
            return
        root = natives[0]['underlyingBaseSymbol']
        with self._catalog_lock:
            offset = self._tick_offset.get(root, 0)
            now = utc_timestamp()
            missing = [native for native in natives if native['symbol'] not in self._ticks
                       or (now - utc_timestamp(str(self._ticks[native['symbol']]['createdAtTimestamp']))).total_seconds() > 120]
            selected = (missing[offset:] + missing[:offset])[:8]
            self._tick_offset[root] = (offset + len(selected)) % len(natives)
        for native in selected:
            name = native['symbol']
            tick = self._public('/v1/markets/' + quote(name, safe='') + '/tick', expected=dict)
            if tick.get('symbol') != name:
                raise ConnectorError('Bullish tick has an invalid contract identity or timestamp.')
            self._accept_tick(tick)

    def _accept_tick(self, tick: dict) -> None:
        name = tick.get('symbol')
        with self._catalog_lock:
            if not self._catalog_cache or name not in self._catalog_cache[1] or tick.get('createdAtTimestamp') is None:
                raise ConnectorError('Bullish tick has an invalid contract identity or timestamp.')
            observed = utc_timestamp(str(tick['createdAtTimestamp']))
            if pd.isna(observed) or observed > utc_timestamp():
                raise ConnectorError(f'Bullish tick timestamp is invalid or future: observed={observed}, received={utc_timestamp()}.')
            previous = self._ticks.get(name)
            if previous and utc_timestamp(str(previous['createdAtTimestamp'])) >= observed:
                return
            # One compact latest tick per native catalogue instrument, not an
            # unbounded journal of stream messages.
            self._ticks[name] = {key: tick.get(key) for key in (
                'symbol', 'createdAtTimestamp', 'baseVolume', 'quoteVolume', 'otcBaseVolume')}

    def websocket_tick(self, payload: dict) -> None:
        result = payload.get('result') if isinstance(payload, dict) else None
        if isinstance(result, dict) and str(result.get('responseCode', 200)) != '200':
            raise ConnectorError('Bullish public tick subscription was rejected.')
        data = payload.get('data') if isinstance(payload, dict) else None
        if payload.get('dataType') == 'V1TATickerResponse':
            if not isinstance(data, dict):
                raise ConnectorError('Bullish socket tick is malformed.')
            self._accept_tick(data)

    def subscribe_ticks(self):
        markets = self._markets()
        with self._catalog_lock:
            if self._tick_thread is not None and self._tick_thread.is_alive():
                return self._tick_thread
            self._tick_messages[:] = self._subscriptions('tick', markets)
            if not self._tick_messages:
                raise ConnectorError('Bullish has no listed option instruments.')
            self._tick_thread = self._websocket(self.ws_url.replace('/trades', '/tick'), self._tick_messages,
                                               self.websocket_tick, subscription_interval=.05,
                                               heartbeat={'jsonrpc': '2.0', 'type': 'command', 'method': 'keepalivePing', 'id': '0'},
                                               heartbeat_interval=60)
            return self._tick_thread

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        root, received = symbol.upper(), utc_timestamp()
        markets = self._markets()
        natives = [native for native in markets.values()
                   if native['underlyingBaseSymbol'] == root and native.get('marketEnabled') is True
                   and utc_timestamp(native['expiryDatetime']) > received]
        if not natives:
            return empty_chain()
        ladder = self._public('/v1/option-ladder', {'baseSymbol': root})
        self._refresh_ticks(natives)
        indexes = self._indexes()
        received = utc_timestamp()
        index = indexes.get(root, {})
        rows, seen = [], set()
        for item in ladder:
            if not isinstance(item, dict) or not item.get('symbol'):
                raise ConnectorError('Bullish option ladder is malformed.')
            name = item['symbol']
            if name in seen:
                raise ConnectorError('Bullish option ladder contains a duplicate contract.')
            seen.add(name)
            native = markets.get(name)
            if (native is None or native['underlyingBaseSymbol'] != root
                or item.get('baseSymbol') != root or item.get('optionType') != native['optionType']
                or _finite(item.get('optionStrikePrice')) != _finite(native['optionStrikePrice'])
                or normalize_expiry(item.get('expiryDatetime')) != normalize_expiry(native['expiryDatetime'])
                or item.get('settlementAssetSymbol') != native.get('settlementAssetSymbol')):
                self._catalog_cache = None
                raise ConnectorError('Bullish quote has no matching native contract metadata.')
            identity = self._identity(native)
            if native.get('marketEnabled') is not True or utc_timestamp(identity['expiry']) <= received:
                continue
            if expiry and normalize_expiry(identity['expiry']) != normalize_expiry(expiry):
                continue
            fx_index = indexes.get(identity['quote_currency'], {})
            native_fx = fx_index.get('price', float('nan'))
            fx = 1.0 if str(identity['quote_currency']).upper() in {'USD', 'USDT', 'USDC'} else native_fx
            with self._catalog_lock:
                tick = dict(self._ticks.get(name, {}))
            tick_at = utc_timestamp(str(tick['createdAtTimestamp'])) if tick else pd.NaT
            fresh_tick = pd.notna(tick_at) and 0 <= (received - tick_at).total_seconds() <= 120
            row = {'exchange': self.exchange, **identity,
                   'underlying_price': index.get('price', float('nan')),
                   'underlying_price_source': 'BULLISH_PUBLIC_USD_INDEX',
                   'index_observed_at': index.get('timestamp', pd.NaT),
                   'quote_usd_rate': fx, 'quote_rate_observed_at': pd.NaT if identity['quote_currency'].upper() in {'USD', 'USDT', 'USDC'} else fx_index.get('timestamp', pd.NaT),
                   'native_quote_usd_rate': native_fx, 'conversion_basis': 'PRODUCT_FIXED_USD_PARITY',
                   'ladder_index_price_native': _finite(item.get('underlyingPrice'), 1e-12),
                   'forward_price_native': float('nan'), 'forward_price': float('nan'),
                   'model_unavailable_reason': 'BULLISH_FORWARD_NOT_VERIFIED',
                   'quality_flags': 'unverified_forward',
                   'strike_model': identity['strike'] * fx,
                   'price_currency': identity['quote_currency'],
                   'open_interest': _finite(item.get('openInterest'), 0),
                   'native_open_interest_usd': _finite(item.get('openInterestUSD'), 0),
                   'source_quantity': _finite(item.get('quantity'), 0),
                   'volume_24h': _finite(tick.get('baseVolume'), 0) if fresh_tick else float('nan'),
                   'native_quote_volume_24h': _finite(tick.get('quoteVolume'), 0) if fresh_tick else float('nan'),
                   'volume_24h_basis': 'BULLISH_TICK_BASE_24H' if fresh_tick else 'UNAVAILABLE',
                   'volume_observed_at': tick_at if fresh_tick else pd.NaT,
                   'bid_size': _finite(item.get('bidQuantity'), 0),
                   'ask_size': _finite(item.get('askQuantity'), 0),
                   'timestamp': received, 'received_timestamp': received,
                   'timestamp_source': 'LOCAL_RECEIVED_TIME', 'iv_method': 'VENUE_MARK_IV',
                   'greeks_source': 'UNAVAILABLE_UNVERIFIED_FORWARD',
                   'premium_style': 'FORWARD_VALUE_NOT_UPFRONT_PAYMENT'}
            for target, field in (('bid', 'bid'), ('ask', 'ask'), ('mark', 'markPrice'), ('last', 'last')):
                row[target] = _finite(item.get(field), 1e-12)
            for target, field, unit in (('mark_iv', 'impliedVolatility', 'fraction'),
                                        ('bid_iv', 'bidIVPercentage', 'percent'),
                                        ('ask_iv', 'askIVPercentage', 'percent')):
                row[target] = iv_percent(item.get(field), unit)
            greeks = item.get('greeks') if isinstance(item.get('greeks'), dict) else {}
            for greek in ('delta', 'gamma', 'theta', 'vega'):
                # Preserve forward-native facts separately. Model conversion
                # cannot silently relabel them as spot sensitivities.
                row['native_' + greek] = _finite(greeks.get(greek))
            rows.append(row)
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        return chain[[key for key in ('exchange', 'instrument', 'underlying', 'expiry', 'strike',
                     'option_type', 'open_interest', 'contract_multiplier', 'timestamp') if key in chain]]

    def get_orderbook(self, instrument: str) -> dict:
        book = self._public('/v1/markets/' + quote(instrument, safe='') + '/orderbook/hybrid', expected=dict)
        if book.get('symbol') != instrument or book.get('sequenceNumber') is None:
            raise ConnectorError('Bullish orderbook identity or sequence is missing.')
        prices = {}
        for side in ('bids', 'asks'):
            levels = book.get(side)
            if not isinstance(levels, list) or any(
                not isinstance(level, dict) or not isfinite(_finite(level.get('price'), 1e-12))
                or not isfinite(_finite(level.get('priceLevelQuantity'), 0)) for level in levels):
                raise ConnectorError('Bullish orderbook contains invalid levels.')
            prices[side] = [_finite(level['price']) for level in levels
                            if _finite(level['priceLevelQuantity']) > 0]
        if prices['bids'] and prices['asks'] and max(prices['bids']) > min(prices['asks']):
            raise ConnectorError('Bullish orderbook snapshot is crossed.')
        return book

    def trade_frame(self, entries: list[dict], since: int | None = None) -> pd.DataFrame:
        markets, rows = self._markets(), []
        for item in entries:
            if not isinstance(item, dict):
                raise ConnectorError('Bullish trade is malformed.')
            native = markets.get(item.get('symbol'))
            if native is None or item.get('tradeId') is None or item.get('createdAtTimestamp') is None:
                raise ConnectorError('Bullish trade has no verified identity or timestamp.')
            timestamp = utc_timestamp(str(item['createdAtTimestamp']))
            if since is not None and timestamp < utc_timestamp(since):
                continue
            price, size = _finite(item.get('price'), 0), _finite(item.get('quantity'), 1e-12)
            if not isfinite(price) or not isfinite(size):
                raise ConnectorError('Bullish trade price or quantity is invalid.')
            native_side = str(item.get('side') or '').upper()
            # Only an explicitly taker order proves aggressive orientation.
            side = native_side if item.get('isTaker') is True and native_side in {'BUY', 'SELL'} else ''
            # Only non-stable quotes require a preceding factual FX sample.
            with self._catalog_lock:
                fx = self._index_cache[1].get(native.get('underlyingQuoteSymbol'), {}) if self._index_cache else {}
            fx_at = fx.get('timestamp', pd.NaT)
            causal_fx = pd.notna(fx_at) and 0 <= (timestamp - fx_at).total_seconds() <= 120
            rows.append({'exchange': self.exchange, **self._identity(native),
                         'trade_id': str(item['tradeId']), 'price': price, 'size': size,
                         'price_currency': native.get('underlyingQuoteSymbol'),
                         'quote_usd_rate': 1.0 if str(native.get('underlyingQuoteSymbol')).upper() in {'USD', 'USDT', 'USDC'} else fx.get('price', float('nan')) if causal_fx else float('nan'),
                         'quote_rate_observed_at': fx_at if causal_fx and str(native.get('underlyingQuoteSymbol')).upper() not in {'USD', 'USDT', 'USDC'} else pd.NaT,
                         'side': side, 'native_side': native_side, 'native_is_taker': item.get('isTaker'),
                         'timestamp': timestamp, 'premium_style': 'FORWARD_VALUE_NOT_UPFRONT_PAYMENT'})
        return pd.DataFrame(rows) if rows else empty_trades()

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        entries = self._public('/v1/history/option-trades')
        if any(not isinstance(row, dict) or not row.get('symbol') for row in entries):
            raise ConnectorError('Bullish public option-trade history is malformed.')
        markets = self._markets()
        selected = [row for row in entries if isinstance(row, dict)
                    and row.get('symbol') in markets
                    and markets[row['symbol']]['underlyingBaseSymbol'] == symbol.upper()]
        frame = self.trade_frame(selected, since=since)
        frame.attrs.update({'coverage_complete': False, 'history_basis': 'LATEST_100_PUBLIC_OPTIONS',
                            'source_count': len(entries), 'event_identity': 'NATIVE_TRADE_ID',
                            'unmapped_instruments': tuple(sorted({row['symbol'] for row in entries
                                                                 if row['symbol'] not in markets}))})
        return frame

    def subscribe_orderbook(self, symbol: str, callback):
        return self._websocket(self.ws_url.replace('/trades', '/orderbook'),
                               {'jsonrpc': '2.0', 'type': 'command', 'method': 'subscribe',
                                'params': {'topic': 'l1Orderbook', 'symbol': symbol}, 'id': '1'}, callback,
                               heartbeat={'jsonrpc': '2.0', 'type': 'command', 'method': 'keepalivePing', 'id': '0'},
                               heartbeat_interval=60)

    def subscribe_trades(self, symbol: str | None, callback):
        markets = self._markets()
        names = [name for name, native in markets.items()
                 if symbol is None or native['underlyingBaseSymbol'] == symbol.upper()]
        self._trade_messages[:] = self._subscriptions('anonymousTrades', names)
        if not self._trade_messages:
            raise ConnectorError('Bullish has no listed option instruments for this root.')
        return self._websocket(self.ws_url, self._trade_messages, callback, subscription_interval=.05,
                               heartbeat={'jsonrpc': '2.0', 'type': 'command', 'method': 'keepalivePing', 'id': '0'},
                               heartbeat_interval=60)

    def websocket_trade_frame(self, payload: dict) -> pd.DataFrame:
        data = payload.get('data') if isinstance(payload, dict) else None
        if not isinstance(data, dict) or 'trades' not in data:
            return empty_trades()
        if not isinstance(data['trades'], list):
            raise ConnectorError('Bullish socket trade batch is malformed.')
        return self.trade_frame(data['trades'])
