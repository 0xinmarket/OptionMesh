from types import SimpleNamespace

import pandas as pd
import pytest

from app.services import market


@pytest.mark.parametrize("venue", ["deribit", "bybit"])
@pytest.mark.parametrize("complete", [False, None, True])
def test_partial_catalog_preserves_uncovered_contracts_and_factual_dates(monkeypatch, venue, complete):
    old = pd.DataFrame({"exchange": [venue] * 2,
                        "instrument": ["BTC-30OCT26-80000-C", "ETH-30OCT26-3000-P"],
                        "underlying": ["BTC", "ETH"], "expiry": ["20261030"] * 2,
                        "strike": [80000., 3000.], "option_type": ["C", "P"],
                        "catalog_observed_at": ["2026-10-27T12:00:00Z"] * 2})
    fresh = old.iloc[[0]].drop(columns="catalog_observed_at").copy()
    if complete is not None:
        fresh.attrs["coverage_complete"] = complete
    state = {"instrument_catalog": old}
    writes = []
    class Repository:
        def latest_frame(self, layer, exchange, dataset):
            return state.get(dataset, pd.DataFrame()).copy()
        def write_raw(self, *args): pass
        def write_frame(self, layer, exchange, dataset, frame, **kwargs):
            writes.append(kwargs)
            state[dataset] = frame.copy()
    connector = SimpleNamespace(list_instruments=lambda: fresh.copy(),
                                get_option_chain=lambda *_: pd.DataFrame(),
                                drain_raw_events=lambda: [])
    if venue == "bybit":
        connector.list_instruments_for_underlyings = lambda *_: fresh.copy()
    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_public_connector", lambda _: connector)
    snapshot = market._load_instrument_catalog_uncached([venue], "test")
    expected = {"BTC"} if complete is True else {"BTC", "ETH"}
    assert set(snapshot.instruments.underlying) == expected
    assert all(write["full_replace"] is (complete is True) for write in writes)
    if complete is not True:
        assert any("INCOMPLETE_INSTRUMENT_CATALOG" in text for text in snapshot.failures)
        assert snapshot.state != market.DataState.LIVE
        assert snapshot.instruments.set_index("underlying").loc["ETH", "catalog_observed_at"] == "2026-10-27T12:00:00Z"
        assert state["instrument_catalog"].attrs["coverage_complete"] is False
        persisted = market._persisted_instrument_catalog([venue])
        assert persisted and persisted.failures and persisted.state != market.DataState.LIVE
    else:
        assert not snapshot.failures
        assert snapshot.state == market.DataState.LIVE


def test_confirmed_empty_catalog_is_distinct_from_failed_discovery(monkeypatch):
    writes = []
    class Repository:
        def latest_frame(self, *_): return pd.DataFrame()
        def write_raw(self, *_): pass
        def write_frame(self, *args, **kwargs): writes.append((args[3], kwargs))
    frame = pd.DataFrame(columns=["exchange", "instrument", "underlying"])
    frame.attrs["coverage_complete"] = True
    connector = SimpleNamespace(list_instruments=lambda: frame,
                                get_option_chain=lambda *_: pd.DataFrame(), drain_raw_events=lambda: [])
    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_public_connector", lambda _: connector)
    snapshot = market._load_instrument_catalog_uncached(["deribit"], "test")
    assert snapshot.instruments.empty and not snapshot.failures
    assert writes[0][0].empty and writes[0][1]["full_replace"] is True
    def retained(layer, exchange, dataset):
        if dataset == "instrument_catalog": return writes[0][0]
        pytest.fail("A confirmed empty catalogue must not resurrect old option-chain rows")
    monkeypatch.setattr(Repository, "latest_frame", staticmethod(retained))
    assert market._persisted_instrument_catalog(["deribit"]) is None


def test_deribit_partial_currency_discovery_has_negative_completeness(monkeypatch):
    from app.data.connectors.deribit import DeribitConnector
    from app.data.connectors.base_connector import ConnectorError
    connector = DeribitConnector()
    def catalog(method, code=""):
        if method == "get_currencies": return [{"currency": "BTC"}, {"currency": "ETH"}]
        if code == "ETH": raise ConnectorError("unavailable")
        return [{"instrument_name": "BTC-30OCT26-80000-C", "expiration_timestamp": 1793347200000}]
    monkeypatch.setattr(connector, "_catalog", catalog)
    result = connector.list_instruments()
    assert not result.empty and result.attrs["coverage_complete"] is False
