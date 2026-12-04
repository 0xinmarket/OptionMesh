"""Delta Global public options, isolated from Delta India's namespace/feed."""
from __future__ import annotations

from math import isfinite
from threading import RLock
from time import monotonic
from urllib.parse import quote

import pandas as pd

from app.core.capabilities import ConnectorCapabilities
from app.data.connectors.base_connector import ConnectorError
from app.data.connectors.delta import DeltaConnector
from app.data.schemas import empty_chain, empty_trades, iv_percent, normalize_expiry, numeric, utc_timestamp


def _finite(value: object, minimum: float | None = None) -> float:
    value = numeric(value)
    return value if isfinite(value) and (minimum is None or value >= minimum) else float('nan')


class DeltaGlobalConnector(DeltaConnector):
    exchange = 'delta_global'
    rest_url = 'https://api.delta.exchange/v2'
    # The India compact feed accepts the same aliases but different product IDs.
    ws_url = 'wss://socket.delta.exchange'

    def __init__(self, _: dict[str, str] | None = None) -> None:
        super().__init__()
        self._catalog_lock = RLock()
        self._catalog_cache: tuple[float, list[dict]] | None = None
        self._trade_offsets: dict[str, int] = {}

    @classmethod
    def capabilities(cls) -> ConnectorCapabilities:
        return ConnectorCapabilities(candles=False, remote_history='recent-prints; event-identity-venue-limited')

    def _response(self, path: str, params: dict[str, str] | None = None) -> dict:
        if monotonic() < self._backoff_until:
            raise ConnectorError('Delta Global public API retry is in backoff.')
        try:
            payload = self._get(self.rest_url + path, params=params)
            if not isinstance(payload, dict) or payload.get('success') is not True:
                raise ConnectorError('Delta Global returned an invalid public market-data response.')
        except ConnectorError as error:
            delay = 60.0
            response = getattr(error.__cause__, 'response', None)
            if response is not None:
                retry = _finite(response.headers.get('Retry-After'), 0)
                if isfinite(retry):
                    delay = max(delay, retry)
            self._backoff_until = monotonic() + delay
            raise
        return payload

    def _public(self, path: str, params: dict[str, str] | None = None) -> object:
        return self._response(path, params).get('result')

    def _products(self) -> list[dict]:
        with self._catalog_lock:
            if self._catalog_cache and monotonic() - self._catalog_cache[0] < 300:
                return self._catalog_cache[1]
            products: dict[str, dict] = {}
            names: dict[str, str] = {}
            cursors: set[str] = set()
            cursor = None
            for _ in range(120):
                params = {'contract_types': 'call_options,put_options', 'states': 'live,upcoming', 'page_size': '100'}
                if cursor is not None:
                    params['after'] = cursor
                payload = self._response('/products', params)
                rows, meta = payload.get('result'), payload.get('meta')
                if not isinstance(rows, list) or not isinstance(meta, dict) or 'after' not in meta:
                    raise ConnectorError('Delta Global catalogue pagination is incomplete.')
                for item in rows:
                    if (not isinstance(item, dict) or not item.get('symbol') or item.get('id') is None
                        or item.get('contract_type') not in {'call_options', 'put_options'}):
                        raise ConnectorError('Delta Global catalogue contains an invalid option identity.')
                    # Retain contract metadata, not asset network/config payloads.
                    native = {key: item.get(key) for key in (
                        'id', 'symbol', 'contract_type', 'state', 'strike_price', 'settlement_time',
                        'contract_value', 'contract_unit_currency', 'is_quanto', 'notional_type')}
                    for key in ('underlying_asset', 'quoting_asset', 'settling_asset'):
                        asset = item.get(key)
                        native[key] = {'symbol': asset.get('symbol')} if isinstance(asset, dict) else asset
                    identity, name = str(native['id']), str(native['symbol'])
                    parts = self._parts(native)
                    if native['state'] == 'live' and (not parts['underlying'] or not parts['expiry']
                                                     or not isfinite(_finite(parts['strike'], 1e-12))):
                        raise ConnectorError('Delta Global option contract metadata is incomplete.')
                    if (identity in products and products[identity] != native
                        or name in names and names[name] != identity):
                        raise ConnectorError('Delta Global catalogue contains conflicting contract identities.')
                    products[identity], names[name] = native, identity
                next_cursor = meta['after']
                if next_cursor is None:
                    result = sorted(products.values(), key=lambda item: str(item['symbol']))
                    self._catalog_cache = (monotonic(), result)
                    return result
                cursor = str(next_cursor)
                if not rows or cursor in cursors:
                    raise ConnectorError('Delta Global catalogue cursor did not advance.')
                cursors.add(cursor)
            raise ConnectorError('Delta Global catalogue exceeded its safety budget; no partial catalogue published.')

    def _identity(self, product: dict) -> dict:
        parts = self._parts(product)
        unit = str(product.get('contract_unit_currency') or '').upper()
        multiplier = _finite(product.get('contract_value'), 1e-12)
        if (unit != parts['underlying'] or product.get('is_quanto') is not False
            or product.get('notional_type') != 'vanilla'):
            multiplier = float('nan')
        return {**parts, 'instrument': product['symbol'],
                'native_instrument_id': str(product['id']), 'source_expiry': parts['expiry'],
                'contract_multiplier': multiplier, 'quantity_unit': 'CONTRACTS',
                'multiplier_source': 'DELTA_GLOBAL_BASE_CONTRACT_VALUE' if isfinite(multiplier) else 'UNVERIFIED',
                'quote_currency': self._asset(product.get('quoting_asset')),
                'settlement_currency': self._asset(product.get('settling_asset')),
                'contract_metadata_verified': bool(parts['underlying'] and parts['expiry']
                                                   and isfinite(_finite(parts['strike'], 1e-12))),
                'native_contract_state': product.get('state')}

    @staticmethod
    def _asset(asset: object) -> str:
        return str(asset.get('symbol') or '' if isinstance(asset, dict) else asset or '').upper()

    def list_instruments(self) -> pd.DataFrame:
        frame = pd.DataFrame([{'exchange': self.exchange, **self._identity(item)} for item in self._products()])
        frame.attrs['coverage_complete'] = True
        return frame

    def get_option_chain(self, symbol: str, expiry: str | None = None) -> pd.DataFrame:
        products = {item['symbol']: item for item in self._products()}
        tickers = self._public('/tickers', {'contract_types': 'call_options,put_options'})
        if not isinstance(tickers, list):
            raise ConnectorError('Delta Global tickers are malformed.')
        received = utc_timestamp()
        rows, seen = [], set()
        for item in tickers:
            if not isinstance(item, dict) or item.get('contract_type') not in {'call_options', 'put_options'}:
                raise ConnectorError('Delta Global option tickers contain an invalid record.')
            name = item.get('symbol')
            if name in seen:
                raise ConnectorError('Delta Global tickers contain duplicate instruments.')
            seen.add(name)
            product = products.get(name)
            if product is None:
                self._catalog_cache = None
                raise ConnectorError('Delta Global quote has no verified contract metadata; catalogue refresh required.')
            if item.get('product_id') is not None and str(item['product_id']) != str(product['id']):
                raise ConnectorError('Delta Global quote and native product ID disagree.')
            identity = self._identity(product)
            if identity['underlying'] != symbol.upper() or product['state'] != 'live':
                continue
            if not identity['expiry'] or utc_timestamp(identity['expiry']) <= received:
                continue
            if expiry:
                actual, requested = normalize_expiry(identity['expiry']), normalize_expiry(expiry)
                if (actual[:10] != requested[:10] if len(str(expiry)) <= 10 else actual != requested):
                    continue
            quotes = item.get('quotes') if isinstance(item.get('quotes'), dict) else {}
            multiplier = identity['contract_multiplier']
            volume = _finite(item.get('volume'), 0)
            oi = _finite(item.get('oi_contracts'), 0)
            if item.get('oi_contracts') is None and isfinite(multiplier):
                oi = _finite(item.get('oi'), 0) / multiplier
            timestamp = utc_timestamp(str(item['timestamp'])) if item.get('timestamp') is not None else received
            row = {'exchange': self.exchange, **identity, 'price_currency': identity['quote_currency'],
                   'open_interest': oi,
                   'volume_24h': volume / multiplier if isfinite(multiplier) else float('nan'),
                   'volume_24h_basis': 'delta_global_ticker_underlying_divided_by_multiplier',
                   'underlying_price': _finite(item.get('spot_price'), 1e-12),
                   'timestamp': timestamp, 'received_timestamp': received,
                   'timestamp_source': 'EXCHANGE_TIME' if item.get('timestamp') is not None else 'LOCAL_RECEIVED_TIME',
                   'iv_method': 'VENUE_MARK_IV', 'greeks_source': 'DELTA_GLOBAL_MARK',
                   'bid_size': _finite(quotes.get('bid_size'), 0), 'ask_size': _finite(quotes.get('ask_size'), 0)}
            for target, value in (('bid', quotes.get('best_bid')), ('ask', quotes.get('best_ask')),
                                  ('mark', item.get('mark_price')), ('last', item.get('close'))):
                row[target] = _finite(value, 1e-12)
            for target, field in (('mark_iv', 'mark_iv'), ('bid_iv', 'bid_iv'), ('ask_iv', 'ask_iv')):
                row[target] = iv_percent(quotes.get(field), 'fraction')
            greeks = item.get('greeks') if isinstance(item.get('greeks'), dict) else {}
            for greek in ('delta', 'gamma', 'theta', 'vega', 'rho'):
                row[greek] = _finite(greeks.get(greek))
            rows.append(row)
        return pd.DataFrame(rows) if rows else empty_chain()

    def get_open_interest(self, symbol: str) -> pd.DataFrame:
        chain = self.get_option_chain(symbol)
        return chain[[key for key in ('exchange', 'instrument', 'underlying', 'expiry', 'strike',
                     'option_type', 'open_interest', 'contract_multiplier', 'timestamp') if key in chain]]

    def get_orderbook(self, instrument: str) -> dict:
        book = self._public('/l2orderbook/' + quote(instrument, safe=''))
        if not isinstance(book, dict) or book.get('symbol') != instrument:
            raise ConnectorError('Delta Global orderbook identity disagrees with the request.')
        prices = {}
        for side in ('buy', 'sell'):
            levels = book.get(side)
            if not isinstance(levels, list) or any(
                not isinstance(level, dict) or not isfinite(_finite(level.get('price'), 1e-12))
                or not isfinite(_finite(level.get('size'), 0)) for level in levels
            ):
                raise ConnectorError('Delta Global orderbook contains invalid levels.')
            prices[side] = [_finite(level['price']) for level in levels if _finite(level['size']) > 0]
        if prices['buy'] and prices['sell'] and max(prices['buy']) > min(prices['sell']):
            raise ConnectorError('Delta Global orderbook is crossed.')
        return book

    def trade_frame(self, entries: list[dict], *, product: dict | None = None, since: int | None = None) -> pd.DataFrame:
        rows = []
        products = {item['symbol']: item for item in self._products()}
        for item in entries:
            if not isinstance(item, dict):
                raise ConnectorError('Delta Global trade contains an invalid record.')
            native = product or products.get(item.get('symbol'))
            if native is None or (item.get('symbol') is not None and item['symbol'] != native['symbol']):
                raise ConnectorError('Delta Global trade has no matching contract identity.')
            if item.get('product_id') is not None and str(item['product_id']) != str(native['id']):
                raise ConnectorError('Delta Global trade belongs to a different native product.')
            if item.get('timestamp') is None:
                raise ConnectorError('Delta Global trade has no factual timestamp.')
            timestamp = utc_timestamp(str(item['timestamp']))
            if since is not None and timestamp < utc_timestamp(since):
                continue
            price, size = _finite(item.get('price'), 1e-12), _finite(item.get('size'), 1e-12)
            if not isfinite(price) or not isfinite(size):
                raise ConnectorError('Delta Global trade contains an invalid price or quantity.')
            buyer = str(item.get('buyer_role') or '').lower()
            native_side = str(item.get('side') or '').upper()
            side = native_side if native_side in {'BUY', 'SELL'} else 'BUY' if buyer == 'taker' else 'SELL' if buyer == 'maker' else ''
            # Never mistake the timestamp for a native execution ID. Missing IDs
            # retain the existing explicit heuristic-identity diagnostics.
            rows.append({'exchange': self.exchange, **self._identity(native),
                         'trade_id': str(item['id'] if item.get('id') is not None else item.get('trade_id') or ''),
                         'price_currency': self._asset(native.get('quoting_asset')),
                         'price': price, 'size': size, 'side': side, 'timestamp': timestamp,
                         'mark_iv': float('nan')})
        return pd.DataFrame(rows) if rows else empty_trades()

    def get_trades(self, symbol: str, since: int | None = None) -> pd.DataFrame:
        products = [item for item in self._products() if self._parts(item)['underlying'] == symbol.upper()
                    and item['state'] == 'live' and utc_timestamp(item['settlement_time']) > utc_timestamp()]
        # ponytail: 16 REST contracts per poll; rotate across the FULL catalogue,
        # while the single all_trades socket covers all option contracts.
        with self._catalog_lock:
            offset = self._trade_offsets.get(symbol.upper(), 0)
            selected = (products[offset:] + products[:offset])[:16]
            self._trade_offsets[symbol.upper()] = (offset + len(selected)) % max(1, len(products))
        frames = []
        for product in selected:
            entries = self._public('/trades/' + quote(product['symbol'], safe=''))
            if not isinstance(entries, list):
                raise ConnectorError('Delta Global recent trades are malformed.')
            frames.append(self.trade_frame(entries, product=product, since=since))
        result = pd.concat(frames, ignore_index=True) if frames else empty_trades()
        result.attrs.update({'contracts_checked': len(selected), 'contracts_available': len(products),
                             'coverage_complete': False, 'event_identity': 'NATIVE_WHEN_AVAILABLE_ELSE_HEURISTIC'})
        return result

    def subscribe_trades(self, symbol: str, callback):
        return self._websocket(self.ws_url, {'type': 'subscribe', 'payload': {'channels': [
            {'name': 'all_trades', 'symbols': ['call_options', 'put_options']}]}}, callback)

    def websocket_trade_frame(self, payload: dict) -> pd.DataFrame:
        if not isinstance(payload, dict) or payload.get('type') not in {'all_trades', 'trades'}:
            return empty_trades()
        entries = payload.get('trades')
        if entries is None:
            entries = [payload]
        if not isinstance(entries, list):
            raise ConnectorError('Delta Global trade socket returned malformed executions.')
        rows = []
        for item in entries:
            if not isinstance(item, dict):
                raise ConnectorError('Delta Global socket execution is malformed.')
            row = dict(item)
            for native, compact in (('symbol', 'sy'), ('price', 'p'), ('size', 's'), ('timestamp', 't')):
                if native not in row and compact in row:
                    row[native] = row[compact]
            if 'buyer_role' not in row:
                row['buyer_role'] = {'t': 'taker', 'm': 'maker'}.get(str(row.get('r') or ''), '')
            rows.append(row)
        return self.trade_frame(rows)
