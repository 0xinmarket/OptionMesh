import copy

import pandas as pd
import pytest

from app.services import vi_archive, volatility_delta as delta
from app.services.delta_mark_history import closed_candles
from app.services.volatility_history import RV_METHOD


def test_closed_candles_excludes_unclosed_future_and_rejects_conflicts():
    start = pd.Timestamp("2026-09-24", tz="UTC")
    end = start + pd.Timedelta(days=1)
    rows = [{"time": int(start.timestamp()), "close": 100}, {"time": int(end.timestamp()), "close": 200}]
    assert closed_candles(rows, start, end) == {int(start.timestamp()) + 900: 100}
    with pytest.raises(ValueError, match="Conflicting"):
        closed_candles(rows + [{"time": rows[0]["time"], "close": 101}], start, end)


def pilot():
    start = pd.Timestamp("2025-09-01", tz="UTC")
    rows = []
    for i in range(1, 2881):
        at = start + pd.Timedelta(minutes=15 * i)
        iv, rv = 40 + i % 96 / 100, 30 + (at - start).days / 100
        rows.append({"timestamp": at.isoformat(), "scope_id": "delta", "history_method": delta.METHOD,
                     "iv_atm": iv, "skew": 2., "skew_method": "MATCHED_25_DELTA", "realized_vol_30d": rv,
                     "realized_vol_method": RV_METHOD, "variance_risk_premium": (iv / 100)**2 - (rv / 100)**2,
                     "iv_rank": None, "iv_percentile": None})
    return {"version": delta.VERSION, "venue": "delta", "method": delta.METHOD, "days": 30,
            "from": start.isoformat(), "to": (start + pd.Timedelta(days=30)).isoformat(), "points": rows,
            "daily": [{"day": str((start + pd.Timedelta(days=i)).date()), "expiry": "2025-10-31T12:00:00Z",
                       "method": delta.METHOD, "version": delta.VERSION, "selected_contracts": ["C-BTC"]} for i in range(30)]}


def test_import_read_scopes_windows_restart_and_short_range(tmp_path):
    path = tmp_path / "pilot.json"
    vi_archive.write_json(path, pilot())
    root = tmp_path / "delta"
    publication = delta.import_pilot(path, root=root, cache_root=tmp_path, now="2025-10-01T12:00:00Z")
    assert len(publication["points"]) == 2880
    assert len(publication["rv_points"]) == 31
    assert publication["points"][18]["vol_of_vol"] is None
    assert publication["points"][19]["vol_of_vol"] is not None
    assert publication["points"][58]["regime"] is None
    assert publication["points"][59]["regime"] is not None
    assert publication["windows"]["iv_rank"]["observations"] == 30
    assert publication["points"][0]["iv_atm"] == pilot()["points"][0]["iv_atm"]
    raw = delta.history_payload("BTC", "RAW", ["delta"], "2025-09-01", "2025-10-01", root=root)
    agg = delta.history_payload("BTC", "AGGREGATED", ["bybit"], "2025-09-01", "2025-10-01", root=root)
    assert raw == agg
    assert raw["reconstruction"]["state"] == "COMPLETE"
    assert raw["research_only"] is False
    assert raw["coverage"]["iv_atm"]["valid_points"] == 2880
    assert raw["coverage"]["realized_vol_30d"]["cadence_seconds"] == 86400
    assert raw["coverage"]["crash_probability"]["valid_points"] == 0
    assert raw["current_reference"]["iv_rank"] is None
    short = delta.history_payload("BTC", "RAW", ["delta"], "2025-09-30", "2025-10-01", root=root)
    assert len(short["series"]["iv_atm"]) < len(raw["series"]["iv_atm"])
    assert short["series"]["vol_of_vol"][0]["value"] is not None
    assert delta.history_payload("BTC", "RAW", ["okx"], root=root)["reconstruction"]["state"] == "UNAVAILABLE"
    assert delta.history_payload("ETH", "AGGREGATED", [], root=root)["series"]["iv_atm"] == []
    from app.services.volatility_archive import _read_publication
    _read_publication.cache_clear()
    assert delta.history_payload("BTC", "RAW", ["delta"], "2025-09-01", "2025-10-01", root=root) == raw


def test_rejected_import_keeps_old_publication_and_respects_quota(tmp_path, monkeypatch):
    path, root = tmp_path / "pilot.json", tmp_path / "delta"
    vi_archive.write_json(root / "btc" / "history.json", {"previous": True})
    original = pilot()
    for change in (lambda r: r["points"].__setitem__(1, copy.deepcopy(r["points"][0])),
                   lambda r: r.update(venue="deribit"),
                   lambda r: r["points"][0].update(iv_atm=True),
                   lambda r: r["points"][0].update(variance_risk_premium=0),
                   lambda r: r["points"][0].update(iv_rank=50),
                   lambda r: r["daily"][0].update(error="archive failed")):
        bad = copy.deepcopy(original)
        change(bad)
        vi_archive.write_json(path, bad)
        with pytest.raises(ValueError):
            delta.import_pilot(path, root=root, cache_root=tmp_path, now="2025-10-01")
        assert vi_archive.read_json(root / "btc" / "history.json") == {"previous": True}
    vi_archive.write_json(path, original)
    with pytest.raises(ValueError, match="future"):
        delta.import_pilot(path, root=root, cache_root=tmp_path, now="2025-09-30")
    monkeypatch.setattr(delta, "remaining_budget", lambda _: 1)
    with pytest.raises(RuntimeError, match="quota"):
        delta.import_pilot(path, root=root, cache_root=tmp_path, now="2025-10-01")
    assert vi_archive.read_json(root / "btc" / "history.json") == {"previous": True}
    assert not list(root.rglob("*.tmp"))
    monkeypatch.setattr(delta, "COMMERCIAL_APPROVED", False)
    assert delta.history_payload("BTC", "RAW", ["delta"], root=root)["reconstruction"]["state"] == "UNAVAILABLE"


def test_partial_recent_catch_up_merges_without_future_points_or_losing_the_pilot(tmp_path, monkeypatch):
    path, root = tmp_path / "pilot.json", tmp_path / "delta"
    vi_archive.write_json(path, pilot())
    previous = delta.import_pilot(path, root=root, cache_root=tmp_path, now="2025-10-01T12:15:00Z")
    class Probe:
        bytes = 10
        index_symbol = ".DEXBTUSD"
        def delta_day(self, day, end):
            return {"expiry": "2025-10-31T12:00:00Z", "selected_contracts": ["C-BTC"],
                    "points": [{"timestamp": at.isoformat(), "iv_atm": 40., "skew": 2., "skew_method": "MATCHED_25_DELTA"}
                               for at in pd.date_range(day + pd.Timedelta(minutes=15), end, freq="15min")]}
        def candles(self, symbol, start, end, resolution):
            return [{"time": int(at.timestamp()), "close": 100 + i + i % 3}
                    for i, at in enumerate(pd.date_range(start, end.floor("D"), freq="D"))]
    monkeypatch.setattr(delta, "DeltaMarkHistoryClient", Probe)
    result = delta.catch_up_recent(root=root, cache_root=tmp_path, now="2025-10-01T12:20:00Z")
    assert result["state"] == "COMPLETE"
    saved = vi_archive.read_json(root / "btc/history.json")
    assert len(saved["points"]) == 2880 + 49
    assert saved["points"][:2880] == previous["points"]
    assert pd.to_datetime(saved["points"][-1]["timestamp"], utc=True) == pd.Timestamp("2025-10-01T12:15:00Z")
    assert saved["windows"]["iv_rank"]["observations"] == 31
    assert not (root / "btc/recent-import.json").exists()
    assert delta.catch_up_recent(root=root, cache_root=tmp_path, now="2025-10-01T12:20:00Z", probe=Probe())["stage"] == "UP TO DATE"


def test_recent_failure_preserves_validated_publication_and_requires_explicit_long_resume(tmp_path):
    path, root = tmp_path / "pilot.json", tmp_path / "delta"
    vi_archive.write_json(path, pilot())
    delta.import_pilot(path, root=root, cache_root=tmp_path, now="2025-10-01T12:00:00Z")
    before = (root / "btc/history.json").read_bytes()
    class Broken:
        def delta_day(self, *_):
            raise ValueError("closed marks unavailable")
    result = delta.catch_up_recent(root=root, cache_root=tmp_path, now="2025-10-01T12:00:00Z", probe=Broken())
    assert result["state"] == "FAILED"
    assert (root / "btc/history.json").read_bytes() == before
    assert delta.catch_up_recent(root=root, cache_root=tmp_path, now="2025-10-05T12:00:00Z", probe=Broken())["state"] == "PAUSED"
    assert (root / "btc/history.json").read_bytes() == before


def test_eth_pilot_cannot_contaminate_btc_publication(tmp_path):
    path = tmp_path / "pilot.json"
    report = pilot()
    report["symbol"] = "ETH"
    vi_archive.write_json(path, report)
    with pytest.raises(ValueError, match="Unsupported"):
        delta.import_pilot(path, root=tmp_path / "delta", cache_root=tmp_path, now="2025-10-01")
