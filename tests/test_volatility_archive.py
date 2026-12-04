import copy
import json

import numpy as np
import pandas as pd
import pytest

from app.services import vi_archive, volatility_archive as archive
from app.services.greeks import black_scholes

DAY = pd.Timestamp("2026-09-06", tz="UTC")


def batch(day=DAY, symbol="BTC"):
    return {"method": archive.METHOD, "symbol": symbol, "day": str(day.date()), "status": "validated", "sha256": "a" * 64,
            "points": [{"timestamp": (day + pd.Timedelta(minutes=15 * index)).isoformat(), "scope_id": archive.scope_id(symbol),
                        "history_method": archive.METHOD, "iv_atm": 40 + index / 100, "skew": 2., "skew_method": "MATCHED_25_DELTA",
                        "crash_probability": .1, "spot_observed_ms": int((day + pd.Timedelta(minutes=15 * index)).timestamp() * 1000)}
                       for index in range(1, 97)]}


def test_quarter_hour_book_replay_never_uses_future_or_broken_updates():
    start = int(DAY.timestamp() * 1000)
    def event(second, action="snapshot"):
        return json.dumps({"instId": "ETH", "ts": start + second * 1000, "action": action, "bids": [[".01", "1"]], "asks": [[".02", "1"]]})
    points, reasons = vi_archive.sample_book([event(850), event(901, "update"), event(1750, "update"), event(2700)], "ETH", start, cadence_ms=900000)
    assert points[start + 900000]["observed_ms"] == start + 850000
    assert start + 1800000 not in points
    assert points[start + 2700000]["observed_ms"] == start + 2700000
    assert reasons["event_gap_without_sequence"]


def test_midpoint_inversion_independent_of_mark_iv_and_missing_quotes():
    source = pd.DataFrame([{"expiry": "E", "dte": 30., "underlying_price": 100., "strike": 100., "option_type": side, "mark_iv": 50.} for side in ("C", "P")])
    model = black_scholes(source)
    quotes = source.assign(mark_iv=999., bid_usd=model.theo, ask_usd=model.theo)
    result = archive.midpoint_iv_frame(quotes, DAY)
    assert result.mark_iv.tolist() == pytest.approx([50., 50.])
    assert quotes.mark_iv.tolist() == [999., 999.]
    assert archive.midpoint_iv_frame(quotes.drop(columns="bid_usd"), DAY).empty
    assert archive.midpoint_iv_frame(quotes.assign(bid_usd=np.nan), DAY).empty


def test_day_validation_rejects_duplicate_future_price_wrong_method_and_symbol():
    original = batch()
    assert archive.valid_batch(original, str(DAY.date()), "BTC")
    assert not archive.valid_batch(original, str(DAY.date()), "ETH")
    for modify in (lambda b: b["points"].__setitem__(1, b["points"][0]),
                   lambda b: b["points"][0].update(spot_observed_ms=b["points"][0]["spot_observed_ms"] + 1),
                   lambda b: b["points"][0].update(history_method="MARK_IV")):
        value = copy.deepcopy(original)
        modify(value)
        assert not archive.valid_batch(value, str(DAY.date()), "BTC")


def test_atomic_publication_quota_retains_previous_snapshot(tmp_path):
    path = tmp_path / "history.json"
    vi_archive.write_json(path, {"points": [1]})
    with pytest.raises(RuntimeError, match="quota"):
        vi_archive.write_json(path, {"points": [1, 2]}, max_bytes=1)
    assert vi_archive.read_json(path) == {"points": [1]}
    assert not list(tmp_path.glob("*.tmp"))


def test_publish_range_reuses_full_windows_and_keeps_nulls_and_rights(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "COMMERCIAL_APPROVED", False)
    root = tmp_path / "btc"
    vi_archive.write_json(root / "days" / "2026-09-06.json", batch())
    prices = [{"timestamp": (DAY - pd.Timedelta(days=50) + pd.Timedelta(days=index)).isoformat(), "spot": 100 + index + index % 3} for index in range(54)]
    vi_archive.write_json(root / "prices.json", {"points": prices})
    now = DAY + pd.Timedelta(days=4)
    publication = archive.publish(root, "BTC", now)
    assert publication["windows"]["vol_of_vol"]["observations"] == 20
    assert publication["windows"]["regime"]["observations"] == 60
    assert publication["points"][-1]["iv_rank"] is None
    assert publication["points"][-1]["variance_risk_premium"] is not None
    monkeypatch.setenv("OPTIONMESH_VOLATILITY_ARCHIVE_RESEARCH", "1")
    short = archive.history_payload("BTC", "RAW", ["okx"], DAY + pd.Timedelta(hours=23), now, root=tmp_path)
    long = archive.history_payload("BTC", "AGGREGATED", ["okx"], DAY, now, root=tmp_path)
    assert len(short["series"]["vol_of_vol"]) < len(long["series"]["vol_of_vol"])
    assert short["series"]["vol_of_vol"][0]["value"] is not None
    assert short["coverage"]["realized_vol_30d"]["cadence_seconds"] == 86400
    assert short["scope_id"] == long["scope_id"]
    assert "Select OKX" in archive.history_payload("BTC", "RAW", ["bybit"], root=tmp_path)["limitation"]
    assert archive.history_payload("SOL", "RAW", ["okx"], root=tmp_path)["reconstruction"]["state"] == "UNAVAILABLE"
    monkeypatch.delenv("OPTIONMESH_VOLATILITY_ARCHIVE_RESEARCH")
    blocked = archive.history_payload("BTC", "RAW", ["okx"], root=tmp_path)
    assert not blocked["series"]["iv_atm"]
    assert "rights" in blocked["limitation"]


def test_rank_never_uses_future_or_multivenue_iv():
    at = DAY + pd.Timedelta(hours=1)
    model = black_scholes(pd.DataFrame([{"timestamp": at.isoformat(), "expiry": "E", "dte": 30., "exchange": "okx",
                                       "underlying_price": 100., "strike": 100., "option_type": "C", "mark_iv": 50.}]))
    model["bid_usd"] = model.theo
    model["ask_usd"] = model.theo
    publication = {"points": [{"timestamp": (DAY - pd.Timedelta(days=252 - i)).isoformat(), "iv_atm": 20 + i / 10} for i in range(252)]}
    publication["points"].append({"timestamp": (DAY + pd.Timedelta(days=1)).isoformat(), "iv_atm": 499.})
    result = archive.current_reference({"updated_at": at.isoformat(), "records": model.to_dict("records")}, "BTC", publication)
    assert result["iv_rank_sessions"] == 252
    assert result["iv_rank"] == pytest.approx(100.)
    assert archive.current_reference({"updated_at": at.isoformat(), "records": model.assign(exchange="bybit").to_dict("records")}, "BTC", publication)["iv_rank"] is None
