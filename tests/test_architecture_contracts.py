from app.core.config import EXPERIMENTAL_EXCHANGES, MARKET_EXCHANGES
from app.data.connectors import CONNECTOR_TYPES
from app.data.connectors.base_connector import BaseConnector


def test_every_configured_venue_has_one_connector_implementation() -> None:
    configured = set(MARKET_EXCHANGES + EXPERIMENTAL_EXCHANGES)
    # Preserve the legacy descriptor for historical field semantics, not live discovery.
    assert configured == set(CONNECTOR_TYPES) - {"aevo"}
    assert "aevo" not in configured
    assert all(issubclass(connector, BaseConnector) for connector in CONNECTOR_TYPES.values())
