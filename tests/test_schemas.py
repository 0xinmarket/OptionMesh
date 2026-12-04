import pandas as pd
import pytest
from io import BytesIO

from app.data.schemas import add_dte, canonical_contract_ids, canonicalize_observations, enrich_trade_notional, enrich_usd_notional, expiry_timestamp, expiry_to_dte, iv_percent, normalize_expiry, timestamp_ns_series, utc_timestamp


@pytest.mark.parametrize("with_chain", [False, True])
def test_owned_trade_notional_reuses_frame_with_identical_results(monkeypatch, with_chain):
    original = pd.DataFrame({
        "exchange": ["delta", "deribit"], "instrument": ["BTC-C", "BTC-P"],
        "timestamp": ["2026-10-03T08:00:00Z"] * 2, "price": [100., .01],
        "size": [2., -3.], "price_currency": ["USD", "UNDERLYING"],
        "contract_multiplier": [.1, 1.], "underlying_price": [None, 80_000.],
        "trade_id": pd.Series([9007199254740993, 9007199254740994], dtype="int64"),
    }, index=[0, 1])
    original.attrs["window_complete"] = True
    chain = pd.DataFrame({"exchange": ["delta", "deribit"], "instrument": ["BTC-C", "BTC-P"],
        "timestamp": ["2026-10-03T08:01:00Z"] * 2, "underlying_price": [81_000., 81_000.],
        "price_currency": ["USD", "UNDERLYING"], "contract_multiplier": [.1, 1.]}) if with_chain else None
    expected = enrich_trade_notional(original, chain)
    owned = original.copy(deep=True)
    copy = pd.DataFrame.copy

    def no_owner_copy(frame, *args, **kwargs):
        assert frame is not owned, "The caller already owns this complete journal"
        return copy(frame, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "copy", no_owner_copy)
    result = enrich_trade_notional(owned, chain, copy=False)
    assert result is owned
    pd.testing.assert_frame_equal(result, expected, check_exact=True)
    assert result.attrs == expected.attrs
    assert original.columns.tolist() == ["exchange", "instrument", "timestamp", "price", "size",
        "price_currency", "contract_multiplier", "underlying_price", "trade_id"]
    assert result.premium_usd.tolist() == [20., 2400.]


@pytest.mark.parametrize("with_chain", [False, True])
@pytest.mark.parametrize("index_kind", ["range", "offset", "duplicate"])
def test_trade_enrichment_releases_temporary_columns_without_wide_frame_copies(monkeypatch, with_chain, index_kind):
    trades = pd.DataFrame({
        "trade_id": ["a", "b"], "exchange": ["delta", "delta"],
        "instrument": ["BTC-C", "BTC-C"], "timestamp": ["2026-10-02T08:00:00Z"] * 2,
        "price": [100., 100.], "size": [2., 2.], "contract_multiplier": [.1, float("nan")],
        "price_currency": ["USD", ""], "underlying_price": [float("nan")] * 2,
    }).assign(**{f"retained_{index}": f"native-{index}" for index in range(12)})
    if index_kind == "offset":
        trades.index = [21, 35]
    elif index_kind == "duplicate":
        trades.index = [21, 21]
    trades.attrs["window_complete"] = True
    original_trades = trades.copy(deep=True)
    chain = pd.DataFrame({"exchange": ["delta"], "instrument": ["BTC-C"],
        "timestamp": ["2026-10-02T07:59:00Z"], "underlying_price": [84_000.],
        "contract_multiplier": [.2], "price_currency": ["USD"]}) if with_chain else None
    original_chain = chain.copy(deep=True) if chain is not None else None
    copies = []
    drop = pd.DataFrame.drop
    merge = pd.DataFrame.merge

    def merge_keys_only(frame, *args, **kwargs):
        assert "trade_id" not in frame, "contract metadata join copies the whole trade frame"
        return merge(frame, *args, **kwargs)

    def track_drop(frame, *args, **kwargs):
        columns = kwargs.get("columns", [])
        if "trade_id" in frame and any(str(column).endswith("_chain") or str(column).startswith(("_notional_", "_contract_spot_")) for column in columns):
            copies.append(list(columns))
        return drop(frame, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "drop", track_drop)
    monkeypatch.setattr(pd.DataFrame, "merge", merge_keys_only)
    result = enrich_trade_notional(trades, chain)
    assert copies == []
    assert result.trade_id.tolist() == ["a", "b"]
    assert result.premium_usd.iloc[0] == 20.
    if with_chain:
        assert result.premium_usd.iloc[1] == 40.
        assert result.index.tolist() == [0, 1]
        assert result.attrs == {}
    else:
        assert pd.isna(result.premium_usd.iloc[1])
        assert result.index.equals(trades.index)
        assert result.attrs == trades.attrs
    assert all(result[f"retained_{index}"].eq(f"native-{index}").all() for index in range(12))
    assert not any(str(column).startswith(("_notional_", "_contract_spot_", "_trade_spot_")) for column in result)
    pd.testing.assert_frame_equal(trades, original_trades)
    if chain is not None:
        pd.testing.assert_frame_equal(chain, original_chain)


@pytest.mark.parametrize("index_kind", ["range", "offset", "duplicate"])
@pytest.mark.parametrize("needs_metadata", [False, True])
def test_trade_notional_joins_only_missing_contract_metadata(monkeypatch, index_kind, needs_metadata):
    trades = pd.DataFrame({
        "exchange": ["delta"] * 4, "instrument": ["BTC-C", "BTC-P", "UNKNOWN", "BTC-C"],
        "timestamp": ["2026-10-03T08:00:00Z"] * 4, "price": [10., 4., 3., .01],
        "size": [2., -4., 2., 1.], "contract_multiplier": [1., .5, float("nan"), 1.],
        "price_currency": ["USD", " ", "USD", "UNDERLYING"],
        "underlying_price": [80_000.] * 4, "spot_source": ["trade_payload"] * 4,
        "spot_observed_at": ["2026-10-03T08:00:00Z"] * 3 + ["2026-10-03T08:00:01Z"],
        "native_detail": ["keep"] * 4,
    })
    if not needs_metadata:
        trades = trades.iloc[[0, 3]].copy()
    trades.index = list(range(len(trades))) if index_kind == "range" else ([17] * len(trades) if index_kind == "duplicate" else list(range(17, 17 + len(trades))))
    original = trades.copy(deep=True)
    chain = pd.DataFrame({
        "exchange": ["DELTA", "DELTA"], "instrument": ["BTC-C", "BTC-P"],
        "price_currency": ["USD", "USD"], "contract_multiplier": [9., 9.],
        "underlying_price": [99_999., 99_999.], "timestamp": ["2026-10-03T08:01:00Z"] * 2,
    })
    merge = pd.DataFrame.merge
    matched_rows = []

    def check_join(frame, *args, **kwargs):
        if "_notional_exchange_key" in frame:
            matched_rows.append(len(frame))
            assert len(frame) == (2 if needs_metadata else 0), "Already documented facts were expanded against the chain again"
        return merge(frame, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "merge", check_join)
    result = enrich_trade_notional(trades, chain)
    assert matched_rows == [2 if needs_metadata else 0]
    assert result.index.tolist() == list(range(len(result)))
    assert result.premium_usd.iloc[0] == 20.  # Native multiplier, not the current chain's 9.
    assert pd.isna(result.premium_usd.iloc[-1])  # Future spot remains inadmissible.
    if needs_metadata:
        assert result.premium_usd.iloc[1] == 8.
        assert pd.isna(result.premium_usd.iloc[2])  # Unknown contract stays unknown.
    assert result.native_detail.eq("keep").all()
    pd.testing.assert_frame_equal(trades, original, check_exact=True)


def test_option_expiry_parsers_support_exchange_formats() -> None:
    now = pd.Timestamp("2024-01-01", tz="UTC")
    assert expiry_to_dte("30AUG24", now) > 200
    assert expiry_to_dte("240830", now) > 200
    assert expiry_to_dte("20240830", now) > 200


@pytest.mark.parametrize("value", ["30OCT26", "261030", "20261030", "2026-10-30"])
def test_october_tokens_are_date_only_at_eight_utc(value):
    assert expiry_timestamp(value) == pd.Timestamp("2026-10-30T08:00:00Z")


def test_explicit_settlement_preserves_non_default_hour_and_offset():
    assert expiry_timestamp("2026-10-30 10:15:00+02:00") == pd.Timestamp("2026-10-30T08:15:00Z")
    assert expiry_timestamp("2026-10-30T12:00:00Z") == pd.Timestamp("2026-10-30T12:00:00Z")


@pytest.mark.parametrize("value", [
    pd.Timestamp("2026-10-30T12:15:00.123456789Z"),
    "2026-10-30T14:15:00.123456789+02:00",
    "2026-10-30 12:15:00.123456789",
])
def test_explicit_settlement_uses_scalar_timestamp_without_series_inference(monkeypatch, value):
    def no_series_parser(*_args, **_kwargs):
        raise AssertionError("already explicit timestamp should not infer an array format")
    monkeypatch.setattr(pd, "to_datetime", no_series_parser)
    assert expiry_timestamp(value) == pd.Timestamp("2026-10-30T12:15:00.123456789Z")


def test_add_dte_adds_market_ready_column() -> None:
    result = add_dte(pd.DataFrame({"expiry": ["30AUG24"]}))
    assert "dte" in result


def test_add_dte_shares_one_utc_cutoff_across_rows(monkeypatch) -> None:
    from app.data import schemas
    clocks = []
    original = schemas.expiry_to_dte
    def observe(expiry, now):
        clocks.append(now)
        return original(expiry, now)
    monkeypatch.setattr(schemas, "expiry_to_dte", observe)
    result = add_dte(pd.DataFrame({"expiry": ["30AUG29", "31AUG29", "30AUG29"]}))
    assert len(clocks) == 2
    assert clocks[0] is clocks[1]
    assert result.dte.iloc[0] == result.dte.iloc[2]
    naive = pd.Timestamp("2026-10-02T08:00:00")
    assert expiry_to_dte("2026-10-03", naive) == 1.


@pytest.mark.parametrize("categorical", [False, True])
def test_batch_expiry_mapping_matches_scalar_clock_and_native_fallback(categorical):
    now = pd.Timestamp("2026-10-02T08:00:00Z")
    values = ["30OCT26", "2026-10-30T12:00:00Z", "bad", None, float("nan"),
              pd.Timestamp("2026-10-30T08:00:00Z"), 1793361600000, "2026-10-01", "2026-10-30"] * 3
    frame = pd.DataFrame({"expiry": ["2026-10-30"] * len(values), "source_expiry": values},
                         index=list(range(len(values)))[::-1])
    if categorical:
        frame["source_expiry"] = frame["source_expiry"].astype("category")
    source = frame.copy(deep=True)
    expiry = frame.source_expiry.where(frame.source_expiry.map(expiry_timestamp).notna(), frame.expiry)
    expected = source.assign(dte=expiry.map(lambda value: expiry_to_dte(value, now)))
    pd.testing.assert_frame_equal(add_dte(frame, now=now), expected)
    pd.testing.assert_frame_equal(frame, source)


def test_add_dte_empty_preserves_scalar_schema():
    frame = pd.DataFrame({"expiry": pd.Series([], dtype="object")})
    expected = frame.assign(dte=frame.expiry.map(lambda value: expiry_to_dte(value)))
    pd.testing.assert_frame_equal(add_dte(frame), expected)


def test_add_dte_accepts_an_empty_untyped_cohort_without_mutating_it():
    frame = pd.DataFrame()
    result = add_dte(frame)
    assert result.empty and "dte" in result
    assert frame.columns.empty


def test_add_dte_rejects_nonempty_cohort_without_expiry_explicitly():
    with pytest.raises(ValueError, match="expiry"):
        add_dte(pd.DataFrame({"instrument": ["unverified"]}))


@pytest.mark.parametrize("column", ["expiry", "source_expiry"])
@pytest.mark.parametrize("values", [[20261030, 20261030.0], [1793361600000., "1793361600000.0"], ["bad", ["bad"]]])
def test_distinct_expiry_mapping_does_not_coalesce_different_scalar_types(values, column):
    now = pd.Timestamp("2026-10-02T08:00:00Z")
    for ordered in (values, values[::-1]):
        frame = pd.DataFrame({"expiry": ["2026-11-01"] * 4, column: pd.Series(ordered * 2, dtype="object")})
        expiry = frame.expiry
        if column == "source_expiry":
            expiry = frame.source_expiry.where(frame.source_expiry.map(expiry_timestamp).notna(), expiry)
        expected = frame.assign(dte=expiry.map(lambda value: expiry_to_dte(value, now)))
        pd.testing.assert_frame_equal(add_dte(frame, now=now), expected)


def test_dte_preserves_same_day_and_clamps_expired_contracts() -> None:
    now = pd.Timestamp("2026-08-09T00:00:00Z")
    assert expiry_to_dte("20260809", now) == 8 / 24
    assert expiry_to_dte("2026-08-09T10:00:00Z", now) == 10 / 24
    assert expiry_to_dte("20260808", now) == 0
    assert expiry_timestamp("20260809") == pd.Timestamp("2026-08-09T08:00:00Z")
    assert expiry_timestamp("2026-08-09T10:00:00Z") == pd.Timestamp("2026-08-09T10:00:00Z")


def test_expiry_normalization_preserves_native_provenance() -> None:
    assert normalize_expiry("9AUG26") == "2026-08-09"
    assert normalize_expiry("260809") == "2026-08-09"
    assert normalize_expiry("20260809") == "2026-08-09"
    assert normalize_expiry("2026-08-09T08:00:00Z") == "2026-08-09"
    frame = canonicalize_observations(pd.DataFrame([{"exchange": "deribit", "instrument": "BTC-9AUG26-100000-C", "expiry": "9AUG26"}]))
    assert frame.loc[0, "source_expiry"] == "9AUG26"
    assert frame.loc[0, "expiry"] == "2026-08-09"


@pytest.mark.parametrize("owned", [False, True])
@pytest.mark.parametrize("duplicate_index", [False, True])
def test_generated_contract_strings_share_objects_only_within_each_observation_frame(owned, duplicate_index):
    source = pd.DataFrame({
        "exchange": ["deribit", "deribit", "bybit", "deribit"] * 8,
        "instrument": ["BTC-C", "BTC-C", "ETH-P", "BTC-C"] * 8,
        "settlement_currency": ["BTC", "BTC", "USD", "USDC"] * 8,
        "received_timestamp": ["2026-10-03T00:00:00Z"] * 32,
    }, index=[17] * 32 if duplicate_index else range(32))
    source.attrs["window_complete"] = True
    before = source.copy(deep=True)
    expected_contracts = canonical_contract_ids(source)
    result = canonicalize_observations(source, copy=not owned)
    assert (result is source) is owned
    assert result.index.equals(before.index)
    assert result.attrs == before.attrs
    assert result.canonical_instrument_id.tolist() == ["deribit:BTC-C", "deribit:BTC-C", "bybit:ETH-P", "deribit:BTC-C"] * 8
    pd.testing.assert_series_equal(result.contract_id, expected_contracts.rename("contract_id"), check_exact=True)
    for column in ("canonical_instrument_id", "contract_id"):
        assert len({id(value) for value in result[column]}) == result[column].nunique(), (
            "Repeated contracts must not retain a newly allocated string for every trade"
        )
    if not owned:
        pd.testing.assert_frame_equal(source, before, check_exact=True)
    another = canonicalize_observations(before)
    assert result.contract_id.iloc[0] is not another.contract_id.iloc[0], "No global string cache"
    assert result.canonical_instrument_id.iloc[0] is not another.canonical_instrument_id.iloc[0]


def test_canonical_expiry_work_is_bounded_by_distinct_strings_per_call(monkeypatch):
    from collections import Counter
    from app.data import schemas

    calls = Counter()
    parse = schemas.expiry_timestamp
    source = pd.DataFrame({
        "expiry": ["2026-10-30"] * 64,
        "source_expiry": ["2026-10-30T12:00:00Z"] * 64,
        "received_timestamp": ["2026-10-03T00:00:00Z"] * 64,
    })
    original = source.copy(deep=True)

    def counted(value, *args):
        if isinstance(value, str):
            calls[value] += 1
        return parse(value, *args)

    monkeypatch.setattr(schemas, "expiry_timestamp", counted)
    first = schemas.canonicalize_observations(source)
    assert sum(calls.values()) <= 3, "Repeated settlement tokens are parsed once per trade"
    once = calls.copy()
    second = schemas.canonicalize_observations(source)
    assert calls == once + once, "Mapping must be local, not a persistent cache"
    pd.testing.assert_frame_equal(first, second, check_exact=True)
    pd.testing.assert_frame_equal(source, original, check_exact=True)
    assert first.expiry.tolist() == ["2026-10-30T12:00:00+00:00"] * 64


@pytest.mark.parametrize("categorical", [False, True])
@pytest.mark.parametrize("native", [False, True])
def test_canonical_expiry_batch_preserves_scalar_types_and_native_fallback(categorical, native):
    values = ["30OCT26", "2026-10-30T12:00:00.123456789Z", "bad", None, float("nan"),
              pd.Timestamp("2026-10-30T08:00:00Z"), 1793361600000, 20261030, 20261030.0] * 3
    source = pd.DataFrame({
        "expiry": ["2026-10-30"] * len(values),
        "received_timestamp": ["2026-10-03T00:00:00Z"] * len(values),
    }, index=list(range(len(values)))[::-1])
    source["source_expiry" if native else "expiry"] = pd.Series(values, index=source.index, dtype="object")
    if categorical:
        source["source_expiry" if native else "expiry"] = source["source_expiry" if native else "expiry"].astype("category")
        if native:
            source["source_expiry"] = source["source_expiry"].cat.add_categories(["2026-10-30"])
    original = source.copy(deep=True)
    selected = source.get("source_expiry", source.expiry)
    selected = selected.where(selected.map(expiry_timestamp).notna(), source.expiry)
    expected_native = selected.map(lambda value: value if isinstance(value, str) else normalize_expiry(value))
    expected_expiry = expected_native.map(normalize_expiry)
    result = canonicalize_observations(source)
    pd.testing.assert_series_equal(result.source_expiry, expected_native.rename("source_expiry"), check_exact=True)
    pd.testing.assert_series_equal(result.expiry, expected_expiry.rename("expiry"), check_exact=True)
    pd.testing.assert_frame_equal(source, original, check_exact=True)


@pytest.mark.parametrize("native_unit", ["ms", "us", "ns"])
def test_mixed_native_settlements_round_trip_through_parquet(native_unit):
    settlement = pd.Timestamp("2026-10-30T12:15:00Z")
    epoch = settlement.value // {"ms": 1_000_000, "us": 1_000, "ns": 1}[native_unit]
    source = pd.DataFrame([
        {"exchange": "a", "instrument": "A", "expiry": "30OCT26", "timestamp": "2026-10-02T00:00:00Z"},
        {"exchange": "b", "instrument": "B", "expiry": epoch, "timestamp": "2026-10-02T00:00:00Z"},
    ])
    normalized = canonicalize_observations(source)
    buffer = BytesIO()
    normalized.to_parquet(buffer, index=False)
    restored = pd.read_parquet(BytesIO(buffer.getvalue()))
    assert restored.iloc[0].source_expiry == "30OCT26"
    assert expiry_timestamp(restored.iloc[1].source_expiry) == settlement
    assert expiry_timestamp(source.iloc[1].expiry) == settlement
    assert canonicalize_observations(restored).source_expiry.tolist() == restored.source_expiry.tolist()


def test_expiry_display_key_uses_utc_day_after_timezone_conversion():
    assert normalize_expiry("2026-10-31T20:00:00-12:00") == "2026-11-01"


def test_raw_contract_identity_keeps_settlement_books_separate() -> None:
    frame = pd.DataFrame([
        {
            "exchange": "deribit",
            "instrument": "BTC_USDC-10AUG26-65000-C",
            "settlement_currency": "USDC",
            "underlying": "BTC",
            "expiry": "10AUG26",
            "strike": 65_000,
            "option_type": "C",
        },
        {
            "exchange": "deribit",
            "instrument": "BTC_USDC-10AUG26-65000-C",
            "settlement_currency": "BTC",
            "underlying": "BTC",
            "expiry": "10AUG26",
            "strike": 65_000,
            "option_type": "C",
        },
    ])

    identities = canonical_contract_ids(frame)

    assert identities.tolist() == [
        "deribit|BTC_USDC-10AUG26-65000-C|USDC",
        "deribit|BTC_USDC-10AUG26-65000-C|BTC",
    ]
    assert identities.nunique() == 2


@pytest.mark.parametrize("duplicate_index", [False, True])
def test_contract_identity_only_builds_fallback_for_rows_without_an_instrument(monkeypatch, duplicate_index):
    from app.data import schemas

    source = pd.DataFrame({
        "exchange": ["Deribit"] * 3,
        "instrument": ["BTC-C", "ETH-P", ""],
        "settlement_currency": ["USD"] * 3,
        "underlying": [f"fallback:u{i}" for i in range(3)],
        "expiry": [f"fallback:e{i}" for i in range(3)],
        "strike": [f"fallback:k{i}" for i in range(3)],
        "option_type": [f"fallback:t{i}" for i in range(3)],
    }, index=[4, 4, 4] if duplicate_index else [7, 9, 13])
    before = source.copy()
    identity = schemas._identity_value
    fallback_values = []

    def normalized(value):
        if isinstance(value, str) and value.startswith("fallback:"):
            fallback_values.append(value)
        return identity(value)

    monkeypatch.setattr(schemas, "_identity_value", normalized)
    result = schemas.canonical_contract_ids(source)

    assert fallback_values == ["fallback:u2", "fallback:e2", "fallback:k2", "fallback:t2"], (
        "Native instrument rows must not allocate their unused fallback identity"
    )
    assert result.tolist() == ["deribit|BTC-C|USD", "deribit|ETH-P|USD",
                               "deribit|FALLBACK:U2|FALLBACK:E2|fallback:k2|FALLBACK:T2"]
    assert result.index.equals(source.index)
    pd.testing.assert_frame_equal(source, before, check_exact=True)


def test_repeated_contract_identity_normalizes_distinct_native_strings_once(monkeypatch):
    from app.data import schemas

    source = pd.DataFrame({
        "exchange": [" Deribit "] * 1000,
        "instrument": [" btc-c ", " eth-p "] * 500,
        "settlement_currency": [" usd "] * 1000,
        "quote_currency": [""] * 1000,
    }, index=[7] * 1000)
    before = source.copy(deep=True)
    identity, calls = schemas._identity_value, []
    def counted(value):
        calls.append(value)
        return identity(value)
    monkeypatch.setattr(schemas, "_identity_value", counted)

    result = schemas.canonical_contract_ids(source)

    assert result.tolist() == ["deribit|BTC-C|USD", "deribit|ETH-P|USD"] * 500
    assert result.index.equals(source.index)
    assert len(calls) == 5, "Repeated prints must not renormalize their contract strings per row"
    pd.testing.assert_frame_equal(source, before, check_exact=True)


@pytest.mark.parametrize("kind", ["object", "string", "category"])
def test_contract_identity_preserves_non_string_and_extension_semantics(kind):
    from app.data import schemas

    source = pd.DataFrame({
        "exchange": pd.Series([" Delta ", " Delta ", "DERIBIT"], dtype=kind),
        "instrument": pd.Series([" btc-c ", "BTC-C", "ETH-P"], dtype=kind),
        "settlement_currency": pd.Series(["", "USD", "BTC"], dtype=kind),
        "quote_currency": pd.Series(["USDC", "USDC", ""], dtype=kind),
    })
    if kind == "object":
        source.instrument = pd.Series([1, 1.0, [1, 2]], dtype=object)
    before = source.copy(deep=True)
    expected = ["delta|1|USDC", "delta|1.0|USD", "deribit|[1, 2]|BTC"] if kind == "object" else [
        "delta|BTC-C|USDC", "delta|BTC-C|USD", "deribit|ETH-P|BTC"]
    assert schemas.canonical_contract_ids(source).tolist() == expected
    pd.testing.assert_frame_equal(source, before, check_exact=True)


def test_usd_normalization_preserves_native_values_and_trade_multiplier() -> None:
    chain = pd.DataFrame([{"exchange": "deribit", "instrument": "BTC-30AUG24-60000-C", "bid": .1, "ask": .12, "mark": .11, "last": .11, "open_interest": 2., "volume_24h": 3., "contract_multiplier": .1, "underlying_price": 60000., "timestamp": "2024-08-29T10:00:00Z"}])
    normalized = enrich_usd_notional(chain, price_is_underlying=True)
    assert normalized.iloc[0].mark == .11
    assert normalized.iloc[0].mark_usd == 6600.
    assert normalized.iloc[0].oi_notional_usd == 12000.
    assert normalized.iloc[0].volume_notional_usd == pytest.approx(18000.)
    assert normalized.iloc[0].premium_notional_usd == pytest.approx(1980.)
    trades = pd.DataFrame([{"exchange": "deribit", "instrument": "BTC-30AUG24-60000-C", "price": .1, "size": 2., "timestamp": "2024-08-29T10:00:01Z"}])
    enriched = enrich_trade_notional(trades, normalized)
    assert enriched.iloc[0].premium_usd == 1200.

    signed_native = trades.assign(size=-2.)
    signed_enriched = enrich_trade_notional(signed_native, normalized)
    assert signed_enriched.iloc[0].premium_usd == 1200.


def test_binance_trade_notional_uses_only_preceding_factual_spot() -> None:
    trade = pd.DataFrame([{
        "exchange": "binance", "underlying": "BTC", "instrument": "BTC-30AUG26-60000-C",
        "timestamp": "2026-08-30T10:00:00Z", "price": .01, "size": 2.0,
    }])
    chain = pd.DataFrame([{
        "exchange": "binance", "instrument": "BTC-30AUG26-60000-C",
        "contract_multiplier": .1, "price_currency": "UNDERLYING", "underlying_price": 99_999.0,
    }])
    history = pd.DataFrame([{
        "underlying": "BTC", "timestamp": "2026-08-30T09:58:00Z", "spot": 60_000.0, "source": "BINANCE 1m",
    }])

    enriched = enrich_trade_notional(trade, chain, history).iloc[0]

    assert enriched.price_usd == pytest.approx(600.0)
    assert enriched.premium_usd == pytest.approx(120.0)
    assert enriched.spot_observed_at == pd.Timestamp("2026-08-30T09:58:00Z")
    assert enriched.spot_source == "BINANCE 1m"

    stale = enrich_trade_notional(trade, chain, history.assign(timestamp="2026-08-30T09:54:59Z")).iloc[0]
    assert pd.isna(stale.price_usd)
    assert pd.isna(stale.premium_usd)


def test_usd_trade_price_does_not_require_spot_but_premium_requires_multiplier() -> None:
    trade = pd.DataFrame([{"exchange": "aevo", "instrument": "BTC-C", "price": 12.0, "size": 2.0}])
    chain = pd.DataFrame([{
        "exchange": "aevo", "instrument": "BTC-C", "price_currency": "USD", "contract_multiplier": .5,
    }])

    enriched = enrich_trade_notional(trade, chain).iloc[0]

    assert enriched.price_usd == 12.0
    assert enriched.premium_usd == 12.0
    assert enriched.spot_source == ""


def test_native_trade_spot_carries_trade_payload_provenance() -> None:
    timestamp = "2026-08-30T10:00:00Z"
    trade = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-C", "timestamp": timestamp,
        "underlying_price": 60_000.0, "price": .01, "size": 1.0,
    }])
    chain = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-C", "price_currency": "UNDERLYING", "contract_multiplier": 1.0,
    }])

    enriched = enrich_trade_notional(trade, chain).iloc[0]

    assert enriched.spot_source == "trade_payload"
    assert enriched.spot_observed_at == pd.Timestamp(timestamp)


@pytest.mark.parametrize("field,value", [("price", float("inf")), ("price", -1.),
                                        ("size", float("inf")), ("contract_multiplier", float("inf")),
                                        ("contract_multiplier", -1.)])
def test_trade_premium_rejects_invalid_conversion_inputs(field, value):
    trade = pd.DataFrame([{"exchange": "delta", "instrument": "BTC-C", "price": 12.,
                           "size": 2., "price_currency": "USD", "contract_multiplier": .5,
                           field: value}])
    result = enrich_trade_notional(trade).iloc[0]
    assert pd.isna(result.premium_usd)
    assert result[field] == value  # Keep the native evidence, not the derived amount.


def test_unverified_cached_trade_amounts_are_retained_only_as_diagnostics():
    trade = pd.DataFrame([{"exchange": "deribit", "instrument": "BTC-C", "price": .01,
                           "size": 2., "timestamp": "2026-10-02T08:00:00Z", "underlying_price": 99_999.,
                           "price_usd": 999.99, "premium_usd": 1999.98}])
    result = enrich_trade_notional(trade).iloc[0]
    assert pd.isna(result.price_usd) and pd.isna(result.premium_usd)
    assert result.legacy_price_usd == 999.99 and result.legacy_premium_usd == 1999.98
    assert pd.isna(result.underlying_price) and result.spot_source == ""
    assert trade.iloc[0].premium_usd == 1999.98
    reloaded = enrich_trade_notional(pd.DataFrame([result])).iloc[0]
    assert reloaded.legacy_premium_usd == 1999.98


def test_cached_conversion_cannot_relabel_an_undated_spot_as_native():
    trade = pd.DataFrame([{"exchange": "deribit", "instrument": "BTC-C", "price": .01,
                           "size": 2., "timestamp": "2026-10-02T08:00:00Z", "underlying_price": 99_999.,
                           "price_currency": "UNDERLYING", "contract_multiplier": 1.,
                           "price_usd": 999.99, "premium_usd": 1999.98}])
    result = enrich_trade_notional(trade).iloc[0]
    assert pd.isna(result.price_usd) and pd.isna(result.premium_usd)
    assert result.spot_source != "trade_payload"


def test_utc_timestamp_accepts_exchange_millisecond_strings() -> None:
    assert utc_timestamp("1700000000000") == pd.Timestamp("2023-11-14T22:13:20Z")


@pytest.mark.parametrize("value", [0, -1, 1700000000, 1700000000000, 1700000000000000,
    1700000000000000001, -1700000000000000, "1700000000000", "1700000000000000001",
    " -1700000000000 ", "2026-10-19T22:00:00.123456789Z",
    "2026-10-20T00:00:00.123456789+02:00", "2026-10-19 22:00:00.123456789"])
def test_scalar_clock_parser_matches_legacy_nanoseconds_without_vector_dispatch(monkeypatch, value):
    if isinstance(value, int):
        magnitude = abs(value)
        unit = "s" if magnitude < 1e11 else "ms" if magnitude < 1e14 else "us" if magnitude < 1e17 else "ns"
        expected = pd.to_datetime(value, unit=unit, utc=True)
    elif value.strip().lstrip("-").isdigit():
        digits = len(value.strip().lstrip("-"))
        unit = "s" if digits <= 10 else "ms" if digits <= 13 else "us" if digits <= 16 else "ns"
        expected = pd.to_datetime(int(value), unit=unit, utc=True)
    else:
        expected = pd.to_datetime(value, utc=True)
    monkeypatch.setattr(pd, "to_datetime", lambda *_a, **_k: pytest.fail("Scalar source clocks must not dispatch the vector parser"))
    actual = utc_timestamp(value)
    assert actual.value == expected.value and str(actual.tz) == "UTC"


@pytest.mark.parametrize("value", ["9999-10-19T22:00:00Z", "2026-02-30T00:00:00Z", 10**19])
def test_scalar_clock_parser_keeps_invalid_and_out_of_nanosecond_range_rejected(value):
    with pytest.raises((ValueError, OverflowError)):
        utc_timestamp(value)


def test_timestamp_ns_series_normalizes_millisecond_and_microsecond_dtypes() -> None:
    base = pd.Timestamp("2026-08-12T19:01:02.123456Z")
    ms = pd.Series([base]).astype("datetime64[ms, UTC]")
    us = pd.Series([base]).astype("datetime64[us, UTC]")

    assert timestamp_ns_series(ms).iloc[0] == pd.Timestamp("2026-08-12T19:01:02.123000Z").value
    assert timestamp_ns_series(us).iloc[0] == base.value


def test_iv_percent_rejects_exchange_missing_value_sentinels() -> None:
    assert iv_percent(.65, "fraction") == 65
    assert pd.isna(iv_percent(0, "percent"))
    assert pd.isna(iv_percent(999, "percent"))


def test_expiry_identity_preserves_nonstandard_native_settlements():
    from app.data.connectors.delta import DeltaConnector
    from app.data.aggregator import aggregate_option_chain
    parts = DeltaConnector._parts({"underlying_asset": {"symbol": "BTC"}, "contract_type": "call_options", "strike_price": 100,
                                  "settlement_time": "2026-10-30T12:00:00Z"})
    assert expiry_timestamp(parts["expiry"]) == pd.Timestamp("2026-10-30T12:00:00Z")
    base = {"exchange": "delta", "underlying": "BTC", "strike": 100., "option_type": "C", "mark_iv": 40., "bid": 2., "ask": 3., "mark": 2.5, "last": 2.5,
            "underlying_price": 100., "open_interest": 1., "volume_24h": 2., "contract_multiplier": 1., "timestamp": pd.Timestamp("2026-10-01T00:00:00Z")}
    frame = pd.DataFrame([{**base, "instrument": "eight", "expiry": "2026-10-30T08:00:00Z"},
                          {**base, "instrument": "twelve", "expiry": parts["expiry"]}])
    raw = canonicalize_observations(enrich_usd_notional(frame, False))
    assert raw.expiry.nunique() == 2
    result = aggregate_option_chain(raw, now=base["timestamp"])
    assert len(result) == 2
    assert sorted(result.dte) == pytest.approx([29 + 8 / 24, 29 + 12 / 24])


@pytest.mark.parametrize("unit,as_string", [(1_000_000, False), (1_000_000, True), (1_000, True), (1, True)])
def test_native_epoch_expiration_uses_units_without_losing_settlement(unit, as_string):
    settlement = pd.Timestamp("2026-10-30T12:00:00Z")
    epoch = settlement.value // unit
    value = str(epoch) if as_string else epoch  # numpy integers from persisted frames also matter.
    assert expiry_timestamp(value) == settlement
    assert normalize_expiry(value) == settlement.isoformat()
    assert normalize_expiry("261030") == normalize_expiry("20261030") == "2026-10-30"
