from __future__ import annotations

import pandas as pd

from app.services.exposure_history import exposure_scope_id, load_exposure_profiles, previous_profile


def _profile(timestamp: str, value: float) -> pd.DataFrame:
    return pd.DataFrame({
        "timestamp": [pd.Timestamp(timestamp)],
        "strike": [70_000.0],
        "value": [value],
    })


def test_previous_profile_selects_nearest_snapshot_not_newer_than_lookback() -> None:
    frames = [
        _profile("2026-08-12T12:00:00Z", 10.0),
        _profile("2026-08-12T12:10:00Z", 20.0),
        _profile("2026-08-12T12:20:00Z", 30.0),
    ]

    selected, compared_at = previous_profile(frames, "2026-08-12T12:31:00Z", 20)

    assert selected.iloc[0]["value"] == 20.0
    assert compared_at == "2026-08-12T12:10:00Z"


def test_previous_profile_is_unknown_until_a_factual_lookback_exists() -> None:
    selected, compared_at = previous_profile(
        [_profile("2026-08-12T12:25:00Z", 10.0)], "2026-08-12T12:30:00Z", 10
    )

    assert selected.empty
    assert compared_at is None


def test_previous_profile_rejects_another_scope() -> None:
    wrong = _profile("2026-08-12T12:10:00Z", 20.0).assign(scope_id="okx")
    right = _profile("2026-08-12T12:05:00Z", 10.0).assign(scope_id="deribit")
    selected, compared_at = previous_profile(
        [wrong, right], "2026-08-12T12:31:00Z", 20, scope_id="deribit"
    )
    assert selected.iloc[0]["value"] == 10.0
    assert compared_at == "2026-08-12T12:05:00Z"


def test_loaded_profiles_dedupe_generation_and_sort(monkeypatch) -> None:
    frames = [
        _profile("2026-08-12T12:10:00Z", 20.0).assign(generation_id="second"),
        _profile("2026-08-12T12:00:00Z", 10.0).assign(generation_id="first"),
        _profile("2026-08-12T12:10:00Z", 99.0).assign(generation_id="second"),
    ]
    calls: list[int] = []
    monkeypatch.setattr("app.services.exposure_history.MarketRepository", lambda: type("Repository", (), {
        "read_recent_frames": lambda *_args, **kwargs: (calls.append(kwargs["limit"]) or frames),
    })())

    loaded = load_exposure_profiles("BTC", "gamma")

    assert [frame["value"].iloc[0] for frame in loaded] == [10.0, 20.0]
    assert calls == [512]


def test_loaded_profiles_limits_after_deduplicating_recent_generations(monkeypatch) -> None:
    newest = _profile("2026-02-01T00:00:00Z", 999.0).assign(generation_id="latest")
    historical = [
        _profile((pd.Timestamp("2026-01-01T00:00:00Z") + pd.Timedelta(index, unit="min")).isoformat(), float(index)).assign(generation_id=str(index))
        for index in range(80)
    ]
    frames = [newest] * 100 + list(reversed(historical))
    calls: list[int] = []
    monkeypatch.setattr("app.services.exposure_history.MarketRepository", lambda: type("Repository", (), {
        "read_recent_frames": lambda *_args, **kwargs: (calls.append(kwargs["limit"]) or frames[:kwargs["limit"]]),
    })())

    loaded = load_exposure_profiles("BTC", "gamma")

    assert calls == [512]
    assert len(loaded) == 72
    assert loaded[-1]["value"].iloc[0] == 999.0


def test_exposure_scope_changes_with_venue_or_expiry() -> None:
    base = exposure_scope_id("BTC", "gamma", "RAW", ["deribit"], expiry=None, dte_max=3650)
    assert base != exposure_scope_id("BTC", "gamma", "RAW", ["okx"], expiry=None, dte_max=3650)
    assert base != exposure_scope_id("BTC", "gamma", "RAW", ["deribit"], expiry="E30", dte_max=3650)
