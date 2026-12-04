from app.data.connectors.aevo import AevoConnector
from app.data.connectors.binance import BinanceConnector
from app.data.connectors.bullish import BullishConnector
from app.data.connectors.bybit import BybitConnector
from app.data.connectors.coincall import CoinCallConnector
from app.data.connectors.delta import DeltaConnector
from app.data.connectors.delta_global import DeltaGlobalConnector
from app.data.connectors.deribit import DeribitConnector
from app.data.connectors.derive import DeriveConnector
from app.data.connectors.gate import GateConnector
from app.data.connectors.okx import OKXConnector
from app.data.connectors.paradex import ParadexConnector
from app.data.connectors.thalex import ThalexConnector

CONNECTOR_TYPES = {
    "deribit": DeribitConnector,
    "okx": OKXConnector,
    "bybit": BybitConnector,
    "binance": BinanceConnector,
    "gate": GateConnector,
    "delta": DeltaConnector,
    "delta_global": DeltaGlobalConnector,
    "derive": DeriveConnector,
    # Legacy archives still use this capability descriptor; MARKET_EXCHANGES excludes collection/selection.
    "aevo": AevoConnector,
    "paradex": ParadexConnector,
    "coincall": CoinCallConnector,
    "bullish": BullishConnector,
    "thalex": ThalexConnector,
}
