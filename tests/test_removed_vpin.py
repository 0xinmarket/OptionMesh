from __future__ import annotations

import sqlite3
import sys

from app import api
from app.data.local_market_store import LocalMarketStore


def test_removed_vpin_has_no_runtime_routes_or_fresh_storage(tmp_path) -> None:
    assert "app.services.vpin_radar" not in sys.modules
    assert not hasattr(api, "VPIN_RADAR")
    assert not any("vpin" in route.path.lower() for route in api.app.routes)
    assert not any("vpin" in capability.lower() for capability in api.API_CAPABILITIES)
    store = LocalMarketStore(tmp_path)
    with sqlite3.connect(store.path) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"candles", "contract_state", "contract_changes"} <= tables
    assert not any("vpin" in table.lower() for table in tables)
    with sqlite3.connect(store.path) as connection:
        connection.execute("CREATE TABLE vpin_checkpoints (marker TEXT)")
        connection.execute("INSERT INTO vpin_checkpoints VALUES ('retained')")
    LocalMarketStore(tmp_path)
    with sqlite3.connect(store.path) as connection:
        assert connection.execute("SELECT marker FROM vpin_checkpoints").fetchone() == ("retained",)
