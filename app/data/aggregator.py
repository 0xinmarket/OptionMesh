"""Cross-exchange aggregation; input records are already canonical."""
from __future__ import annotations

import pandas as pd

from app.data.schemas import add_dte, deduplicate_trade_events, expiry_timestamp, normalize_expiry
from app.services.gex import calculate_exposures


_LIVE_SECONDS = 120.0
_STALE_SECONDS = 600.0


def forward_contract_terms(frame: pd.DataFrame) -> pd.Series:
    """Keep futures-style quote/settlement conventions economically distinct."""
    forward = frame.get("pricing_basis", pd.Series("", index=frame.index)).eq("FORWARD_PREMIUM")
    terms = [frame.get(field, pd.Series("", index=frame.index)).fillna("").astype(str).str.upper()
             for field in ("quote_currency", "settlement_currency", "settlement_style")]
    return (terms[0] + "|" + terms[1] + "|" + terms[2]).where(forward, "")


def _contract_group_keys(frame: pd.DataFrame) -> list[str]:
    keys = ["underlying", "expiry", "strike", "option_type"]
    # Forward and upfront premiums are economically different contracts even
    # at the same strike/expiry. Legacy datasets retain their original keys.
    if "pricing_basis" in frame:
        keys.append("pricing_basis")
    if "_forward_contract_terms" in frame:
        keys.append("_forward_contract_terms")
    return keys


def _admissible_numeric(values: pd.Series, column: str = "") -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
    if column in {"bid", "ask", "mark", "last", "bid_usd", "ask_usd", "mark_usd", "last_usd", "bid_iv", "ask_iv", "mark_iv", "underlying_price", "contract_multiplier"}:
        return numeric.where(numeric.gt(0))
    if column in {"open_interest", "volume_24h", "open_interest_underlying", "volume_underlying", "oi_notional_usd", "volume_notional_usd", "premium_notional_usd", "previous_open_interest", "previous_open_interest_underlying", "previous_volume_24h", "previous_oi_notional_usd", "comparable_open_interest", "comparable_open_interest_underlying", "comparable_oi_notional_usd"}:
        return numeric.where(numeric.ge(0))
    return numeric


def _positive_min(values: pd.Series) -> float:
    numeric = _admissible_numeric(values)
    valid = numeric.loc[numeric.gt(0)]
    return float(valid.min()) if not valid.empty else float("nan")


def _positive_max(values: pd.Series) -> float:
    numeric = _admissible_numeric(values)
    valid = numeric.loc[numeric.gt(0)]
    return float(valid.max()) if not valid.empty else float("nan")


def _positive_median(values: pd.Series) -> float:
    numeric = _admissible_numeric(values)
    valid = numeric.loc[numeric.gt(0)]
    return float(valid.median()) if not valid.empty else float("nan")


def _sum(values: pd.Series) -> float:
    return float(_admissible_numeric(values).sum(min_count=1))


def _median(values: pd.Series) -> float:
    numeric = _admissible_numeric(values).dropna()
    return float(numeric.median()) if not numeric.empty else float("nan")


def annotate_chain_freshness(
    chain: pd.DataFrame,
    *,
    now: pd.Timestamp | None = None,
    stale_after_seconds: float = _STALE_SECONDS,
) -> pd.DataFrame:
    if chain.empty or "timestamp" not in chain.columns:
        return chain.copy()
    result = chain.copy()
    observed_now = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="UTC")
    if observed_now.tzinfo is None:
        observed_now = observed_now.tz_localize("UTC")
    else:
        observed_now = observed_now.tz_convert("UTC")
    timestamps = pd.to_datetime(result["timestamp"], errors="coerce", utc=True)
    result["row_age_seconds"] = (observed_now - timestamps).dt.total_seconds().clip(lower=0)
    result["is_stale"] = result["row_age_seconds"].isna() | result["row_age_seconds"].gt(stale_after_seconds)
    result["row_freshness"] = "EMPTY"
    result.loc[result["row_age_seconds"].le(_LIVE_SECONDS), "row_freshness"] = "FRESH"
    result.loc[
        result["row_age_seconds"].gt(_LIVE_SECONDS) & result["row_age_seconds"].le(stale_after_seconds),
        "row_freshness",
    ] = "DELAYED"
    result.loc[result["is_stale"], "row_freshness"] = "STALE"
    group_columns = [column for column in ("exchange", "underlying") if column in result.columns]
    if group_columns:
        grouped = [result[column] for column in group_columns]
        result["source_last_seen_at"] = timestamps.groupby(grouped).transform("max")
    else:
        result["source_last_seen_at"] = timestamps
    result["source_age_seconds"] = (observed_now - result["source_last_seen_at"]).dt.total_seconds().clip(lower=0)
    result["source_is_stale"] = result["source_age_seconds"].isna() | result["source_age_seconds"].gt(stale_after_seconds)
    return result


def _venue_list(values: pd.Series) -> str:
    clean = values.dropna().astype(str).str.strip().str.lower()
    return ", ".join(sorted(value for value in clean.unique() if value))


def _venue_list_for_numeric(frame: pd.DataFrame, column: str) -> str:
    if column not in frame or "exchange" not in frame:
        return ""
    numeric = _admissible_numeric(frame[column], column)
    return _venue_list(frame.loc[numeric.notna(), "exchange"])


def _quote_venue(frame: pd.DataFrame, column: str, *, best: str) -> str:
    if column not in frame or "exchange" not in frame:
        return ""
    numeric = _admissible_numeric(frame[column], column)
    valid = frame.loc[numeric.gt(0)].copy()
    if valid.empty:
        return ""
    valid["_quote_value"] = numeric.loc[valid.index]
    sort_columns = ["_quote_value"]
    sort_columns.extend(
        name for name in ("timestamp", "exchange", "instrument", "settlement_currency")
        if name in valid
    )
    valid = valid.sort_values(sort_columns, kind="mergesort", na_position="first")
    row = valid.iloc[-1] if best == "max" else valid.iloc[0]
    return str(row.get("exchange") or "").lower()


def _fresh_aggregation_frame(ordered: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    if "is_stale" not in ordered:
        return ordered
    stale = ordered["is_stale"].fillna(True)
    # Freshness is evaluated per canonical contract.  A globally fresh BTC
    # row must not make a stale-only ETH/SOL contract disappear from the
    # catalogue.  For each contract we exclude stale venue rows only when the
    # same contract also has at least one usable current row; otherwise the
    # stale-only contract is retained and explicitly marked by provenance.
    groupers = [ordered[column] for column in keys]
    has_current = (~stale).groupby(groupers, dropna=False).transform("any")
    return ordered.loc[(~stale) | (~has_current)].copy()


def _merge_provenance_column(base: pd.DataFrame, values: pd.DataFrame, keys: list[str], column: str, default: object) -> pd.DataFrame:
    if values.empty:
        result = base.copy()
        result[column] = default
        return result
    result = base.merge(values, on=keys, how="left")
    if column not in result:
        result[column] = default
    return result


def _venue_membership_frame(
    frame: pd.DataFrame,
    keys: list[str],
    mask: pd.Series,
    column: str,
) -> pd.DataFrame:
    if frame.empty or "exchange" not in frame:
        return pd.DataFrame(columns=[*keys, column])
    selected = frame.loc[mask.reindex(frame.index, fill_value=False), [*keys, "exchange"]].copy()
    if selected.empty:
        return pd.DataFrame(columns=[*keys, column])
    selected["_venue"] = selected["exchange"].dropna().astype(str).str.strip().str.lower().reindex(selected.index).fillna("")
    selected = selected.loc[selected["_venue"].ne("")]
    if selected.empty:
        return pd.DataFrame(columns=[*keys, column])
    selected = selected.drop_duplicates([*keys, "_venue"]).sort_values([*keys, "_venue"], kind="mergesort", na_position="first")
    grouped = selected.groupby(keys, dropna=False)
    # ponytail: canonical keys use native positions; keep pandas' sparse/category semantics.
    if selected[keys].isna().any().any() or any(
        isinstance(selected[key].dtype, pd.CategoricalDtype) for key in keys
    ):
        return grouped["_venue"].agg(", ".join).rename(column).reset_index()
    venues = selected["_venue"].to_numpy()
    return pd.Series(
        [", ".join(venues[positions]) for positions in grouped.indices.values()],
        index=grouped.size().index, name=column,
    ).reset_index()


def _numeric_venue_membership_frame(frame: pd.DataFrame, keys: list[str], source_column: str, output_column: str) -> pd.DataFrame:
    if source_column not in frame or "exchange" not in frame:
        return pd.DataFrame(columns=[*keys, output_column])
    numeric = _admissible_numeric(frame[source_column], source_column)
    return _venue_membership_frame(frame, keys, numeric.notna(), output_column)


def _quote_venue_frame(frame: pd.DataFrame, keys: list[str], source_column: str, output_column: str, *, best: str) -> pd.DataFrame:
    if source_column not in frame or "exchange" not in frame:
        return pd.DataFrame(columns=[*keys, output_column])
    numeric = _admissible_numeric(frame[source_column], source_column)
    tie_columns = [
        column for column in ("timestamp", "exchange", "instrument", "settlement_currency")
        if column in frame
    ]
    selected_columns = list(dict.fromkeys([*keys, "exchange", *tie_columns]))
    selected = frame.loc[numeric.gt(0), selected_columns].copy()
    if selected.empty:
        return pd.DataFrame(columns=[*keys, output_column])
    selected["_quote_value"] = numeric.loc[selected.index]
    selected = selected.sort_values(
        [*keys, "_quote_value", *tie_columns],
        kind="mergesort",
        na_position="first",
    )
    chosen = selected.drop_duplicates(keys, keep="last" if best == "max" else "first").copy()
    chosen[output_column] = chosen["exchange"].map(lambda value: str(value or "").lower())
    return chosen[[*keys, output_column]]


def _timestamp_extrema_frame(frame: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    if "timestamp" not in frame:
        return pd.DataFrame(columns=[*keys, "freshest_timestamp", "oldest_timestamp"])
    timestamps = frame[[*keys]].copy()
    timestamps["_timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)
    extrema = timestamps.groupby(keys, dropna=False)["_timestamp"].agg(
        freshest_timestamp="max",
        oldest_timestamp="min",
    ).reset_index()
    for column in ("freshest_timestamp", "oldest_timestamp"):
        extrema[column] = extrema[column].map(lambda value: value.isoformat() if pd.notna(value) else None)
    return extrema


def _provenance_frame(all_rows: pd.DataFrame, active_rows: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    if active_rows.empty:
        return pd.DataFrame()

    base = active_rows.groupby(keys, dropna=False).size().rename("active_row_count").reset_index()

    for output_column, source_column, best in (
        ("bid_venue", "bid_usd", "max"),
        ("ask_venue", "ask_usd", "min"),
    ):
        base = _merge_provenance_column(
            base,
            _quote_venue_frame(active_rows, keys, source_column, output_column, best=best),
            keys,
            output_column,
            "",
        )

    membership_columns: dict[bytes, str] = {}
    for output_column, source_column in (
        ("mark_venues", "mark_usd"),
        ("last_venues", "last_usd"),
        ("mark_iv_venues", "mark_iv"),
        ("spot_venues", "underlying_price"),
        ("oi_venues", "open_interest"),
        ("oi_underlying_venues", "open_interest_underlying"),
        ("volume_venues", "volume_underlying"),
        ("oi_notional_venues", "oi_notional_usd"),
        ("volume_notional_venues", "volume_notional_usd"),
        ("premium_venues", "premium_notional_usd"),
        ("gex_venues", "gex"),
        ("dex_venues", "dex"),
        ("vex_venues", "vex"),
        ("cex_venues", "cex"),
    ):
        if source_column not in active_rows or "exchange" not in active_rows:
            base[output_column] = ""
            continue
        mask = _admissible_numeric(active_rows[source_column], source_column).notna().to_numpy().tobytes()
        previous_column = membership_columns.get(mask)
        if previous_column is not None:
            base[output_column] = base[previous_column]
            continue
        base = _merge_provenance_column(
            base,
            _numeric_venue_membership_frame(active_rows, keys, source_column, output_column),
            keys,
            output_column,
            "",
        )
        membership_columns[mask] = output_column

    active_mask = pd.Series(True, index=active_rows.index)
    base = _merge_provenance_column(
        base,
        _venue_membership_frame(active_rows, keys, active_mask, "active_venues"),
        keys,
        "active_venues",
        "",
    )

    all_mask = pd.Series(True, index=all_rows.index)
    base = _merge_provenance_column(
        base,
        _venue_membership_frame(all_rows, keys, all_mask, "all_venues"),
        keys,
        "all_venues",
        "",
    )

    stale_mask = all_rows.get("is_stale", pd.Series(False, index=all_rows.index)).fillna(False)
    base = _merge_provenance_column(
        base,
        _venue_membership_frame(all_rows, keys, stale_mask, "stale_venues"),
        keys,
        "stale_venues",
        "",
    )

    all_counts = all_rows.groupby(keys, dropna=False).size().rename("row_count").reset_index()
    stale_counts = all_rows.loc[stale_mask].groupby(keys, dropna=False).size().rename("stale_row_count").reset_index()
    current_counts = all_rows.loc[~stale_mask].groupby(keys, dropna=False).size().rename("current_row_count").reset_index()
    for counts, column in (
        (current_counts, "current_row_count"),
        (stale_counts, "stale_row_count"),
        (all_counts, "row_count"),
    ):
        base = _merge_provenance_column(base, counts, keys, column, 0)
        base[column] = pd.to_numeric(base[column], errors="coerce").fillna(0).astype(int)

    base = _merge_provenance_column(
        base,
        _timestamp_extrema_frame(active_rows, keys),
        keys,
        "freshest_timestamp",
        None,
    )
    if "oldest_timestamp" not in base:
        base["oldest_timestamp"] = None

    if "row_age_seconds" in active_rows:
        ages = pd.to_numeric(active_rows["row_age_seconds"], errors="coerce")
        age_frame = active_rows[[*keys]].copy()
        age_frame["_row_age_seconds"] = ages
        max_age = age_frame.groupby(keys, dropna=False)["_row_age_seconds"].max().rename("max_row_age_seconds").reset_index()
        base = _merge_provenance_column(base, max_age, keys, "max_row_age_seconds", float("nan"))
    else:
        base["max_row_age_seconds"] = float("nan")

    for column in (
        "bid_venue", "ask_venue", "mark_venues", "last_venues", "mark_iv_venues",
        "spot_venues", "oi_venues", "oi_underlying_venues", "volume_venues", "oi_notional_venues",
        "volume_notional_venues", "premium_venues", "active_venues", "all_venues",
        "gex_venues", "dex_venues", "vex_venues", "cex_venues", "stale_venues",
    ):
        base[column] = base[column].fillna("")
    base["stale_aggregation_excluded"] = base["stale_row_count"].gt(0) & base["current_row_count"].gt(0)
    base["aggregate_is_stale"] = base["current_row_count"].eq(0)
    columns = [
        *keys,
        "bid_venue",
        "ask_venue",
        "mark_venues",
        "last_venues",
        "mark_iv_venues",
        "spot_venues",
        "oi_venues",
        "oi_underlying_venues",
        "volume_venues",
        "oi_notional_venues",
        "volume_notional_venues",
        "premium_venues",
        "gex_venues",
        "dex_venues",
        "vex_venues",
        "cex_venues",
        "active_venues",
        "all_venues",
        "stale_venues",
        "active_row_count",
        "current_row_count",
        "stale_row_count",
        "row_count",
        "freshest_timestamp",
        "oldest_timestamp",
        "max_row_age_seconds",
        "stale_aggregation_excluded",
        "aggregate_is_stale",
    ]
    return base[columns]


def _deduplicate_venue_contract_rows(frame: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    columns = set(frame.columns)
    dedup_keys = [column for column in ("exchange", "instrument", "settlement_currency", *keys) if column in columns]
    if not dedup_keys:
        return frame
    ordered = frame.copy()
    # A source can replay contradictory payloads with the same native identity
    # and timestamp. Hash complete rows only when the ordinary sort keys tie,
    # preserving the same deterministic selection without hashing every quote.
    volatile = {
        "dte", "row_age_seconds", "row_freshness", "is_stale",
        "source_last_seen_at", "source_age_seconds", "source_is_stale",
    }
    canonical_columns = sorted(
        str(column) for column in ordered.columns if str(column) not in volatile
    )
    sort_columns = [column for column in ("timestamp", "source_last_seen_at", "exchange", "instrument", "settlement_currency") if column in ordered.columns]
    tied = ordered.duplicated(sort_columns, keep=False) if sort_columns else pd.Series(True, index=ordered.index)
    ordered["_canonical_row_hash"] = pd.Series(0, index=ordered.index, dtype="uint64")
    if tied.any():
        canonical = ordered.loc[tied].reindex(columns=canonical_columns).copy()
        for column in canonical:
            canonical[column] = canonical[column].map(repr)
        ordered.loc[tied, "_canonical_row_hash"] = pd.util.hash_pandas_object(
            canonical, index=False, categorize=False
        ).astype("uint64")
    sort_columns.append("_canonical_row_hash")
    if sort_columns:
        ordered = ordered.sort_values(sort_columns, kind="mergesort", na_position="first")
    return ordered.drop_duplicates(dedup_keys, keep="last").drop(columns="_canonical_row_hash")


def _aggregation_ordered_rows(
    chain: pd.DataFrame,
    *,
    now: pd.Timestamp | None = None,
    stale_after_seconds: float = _STALE_SECONDS,
) -> pd.DataFrame:
    """Prepare the canonical source rows shared by aggregate and breakdowns."""
    if chain.empty:
        return chain.copy()
    keys = ["underlying", "expiry", "strike", "option_type"]
    if any(column not in chain for column in keys):
        return chain.iloc[:0].copy()
    observed_now = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="UTC")
    ordered = add_dte(chain, now=observed_now)
    if "pricing_basis" in ordered:
        ordered["pricing_basis"] = ordered["pricing_basis"].fillna("SPOT_PREMIUM").replace("", "SPOT_PREMIUM")
        forward = ordered["pricing_basis"].eq("FORWARD_PREMIUM")
        if forward.any() and "settlement_style" in ordered:
            # USDt-converted settlement and USDC settlement are not the same
            # contract, even after both quote values are expressed in USD.
            ordered["_forward_contract_terms"] = forward_contract_terms(ordered)
    expiry = ordered["expiry"]
    if "source_expiry" in ordered:
        native = ordered["source_expiry"]
        parsed = {value: expiry_timestamp(value) for value in {value for value in native if isinstance(value, str)}}
        valid = native.map(lambda value: parsed[value] if isinstance(value, str) and value in parsed else expiry_timestamp(value)).notna()
        expiry = native.where(valid, expiry)
    normalized = {value: normalize_expiry(value) for value in {value for value in expiry if isinstance(value, str)}}
    ordered["expiry"] = expiry.map(lambda value: normalized[value] if isinstance(value, str) and value in normalized else normalize_expiry(value))
    ordered = annotate_chain_freshness(ordered, now=observed_now, stale_after_seconds=stale_after_seconds)
    # A venue can occasionally return an instrument-family row (for example
    # ``BTC-USD`` on OKX) beside actual option contracts.  Such rows have no
    # expiry/strike and must never become synthetic ``BTC--nan-C`` contracts.
    strike = _admissible_numeric(ordered["strike"])
    valid_contract = (
        ordered["underlying"].notna() & ordered["underlying"].astype(str).str.strip().ne("")
        & ordered["expiry"].notna() & ordered["expiry"].astype(str).str.strip().ne("")
        & ordered["dte"].gt(0)
        & strike.gt(0)
        & ordered["option_type"].astype(str).str.upper().isin({"C", "P"})
    )
    ordered = ordered.loc[valid_contract].copy()
    if ordered.empty:
        return ordered
    for column in ("strike", "bid", "ask", "mark", "last", "bid_usd", "ask_usd", "mark_usd", "last_usd", "bid_iv", "ask_iv", "mark_iv", "underlying_price", "contract_multiplier", "open_interest", "volume_24h", "oi_notional_usd", "volume_notional_usd", "previous_open_interest", "previous_volume_24h", "previous_oi_notional_usd", "delta", "gamma", "vega", "theta", "vanna", "charm", "rho"):
        if column in ordered:
            ordered[column] = _admissible_numeric(ordered[column], column)
    sort_columns = [column for column in ("timestamp", "exchange", "instrument", "settlement_currency") if column in ordered.columns]
    if sort_columns:
        ordered = ordered.sort_values(sort_columns, kind="mergesort", na_position="first")
    return ordered


def aggregation_source_rows(
    chain: pd.DataFrame,
    *,
    now: pd.Timestamp | None = None,
    stale_after_seconds: float = _STALE_SECONDS,
) -> pd.DataFrame:
    """Return exactly the RAW rows contributing to an aggregate generation."""
    ordered = _aggregation_ordered_rows(chain, now=now, stale_after_seconds=stale_after_seconds)
    if ordered.empty:
        return ordered
    keys = _contract_group_keys(ordered)
    return _deduplicate_venue_contract_rows(_fresh_aggregation_frame(ordered, keys), keys)


def aggregate_option_chain(
    chain: pd.DataFrame,
    *,
    now: pd.Timestamp | None = None,
    stale_after_seconds: float = _STALE_SECONDS,
) -> pd.DataFrame:
    if chain.empty:
        return chain.copy()
    required = {"bid_usd", "ask_usd", "mark_usd", "last_usd", "oi_notional_usd", "volume_notional_usd"}
    missing = sorted(required.difference(chain.columns))
    if missing:
        raise ValueError("Option chain must be normalized with USD comparison fields before aggregation: " + ", ".join(missing))
    all_rows = _aggregation_ordered_rows(chain, now=now, stale_after_seconds=stale_after_seconds)
    if all_rows.empty:
        return all_rows
    keys = _contract_group_keys(all_rows)
    ordered = _deduplicate_venue_contract_rows(_fresh_aggregation_frame(all_rows, keys), keys)
    observed_greeks = ordered[[
        column for column in ("delta", "gamma", "vega", "theta", "vanna", "charm", "rho")
        if column in ordered
    ]].copy()
    ordered = calculate_exposures(ordered.drop(columns=["gex", "dex", "vex", "cex", "exposure_assumption"], errors="ignore"))
    for column in observed_greeks:
        forward = ordered.get("pricing_basis", pd.Series("", index=ordered.index)).eq("FORWARD_PREMIUM")
        ordered[column] = observed_greeks[column].where(~forward, observed_greeks[column].combine_first(ordered[column]))
    multiplier = pd.to_numeric(ordered.get("contract_multiplier", pd.Series(float("nan"), index=ordered.index)), errors="coerce")
    ordered["open_interest_underlying"] = pd.to_numeric(ordered.get("open_interest"), errors="coerce") * multiplier
    ordered["volume_underlying"] = pd.to_numeric(ordered.get("volume_24h"), errors="coerce") * multiplier
    ordered["premium_notional_usd"] = (
        pd.to_numeric(ordered.get("mark_usd"), errors="coerce").where(lambda values: values.gt(0))
        * ordered["volume_underlying"].where(ordered["volume_underlying"].ge(0))
    )
    forward = ordered.get("pricing_basis", pd.Series("", index=ordered.index)).eq("FORWARD_PREMIUM")
    if forward.any():
        ordered["forward_value_notional_usd"] = ordered["premium_notional_usd"].where(forward)
        ordered.loc[forward, "premium_notional_usd"] = float("nan")
    if "previous_open_interest" in ordered:
        comparable = pd.to_numeric(ordered["previous_open_interest"], errors="coerce").notna()
        ordered["comparable_open_interest"] = pd.to_numeric(ordered["open_interest"], errors="coerce").where(comparable)
        ordered["previous_open_interest_underlying"] = pd.to_numeric(ordered["previous_open_interest"], errors="coerce") * multiplier
        ordered["comparable_open_interest_underlying"] = ordered["open_interest_underlying"].where(comparable)
    if "previous_oi_notional_usd" in ordered:
        comparable_notional = pd.to_numeric(ordered["previous_oi_notional_usd"], errors="coerce").notna()
        ordered["comparable_oi_notional_usd"] = pd.to_numeric(ordered["oi_notional_usd"], errors="coerce").where(comparable_notional)
    sum_columns = [
        "open_interest", "volume_24h", "open_interest_underlying",
        "volume_underlying", "oi_notional_usd", "volume_notional_usd",
        "premium_notional_usd", "gex", "dex", "vex", "cex",
    ]
    if "forward_value_notional_usd" in ordered:
        sum_columns.append("forward_value_notional_usd")
    if "previous_open_interest" in ordered.columns:
        sum_columns.extend((
            "previous_open_interest", "comparable_open_interest",
            "previous_open_interest_underlying", "comparable_open_interest_underlying",
        ))
    if "previous_volume_24h" in ordered.columns:
        sum_columns.append("previous_volume_24h")
    if "previous_oi_notional_usd" in ordered.columns:
        sum_columns.extend(("previous_oi_notional_usd", "comparable_oi_notional_usd"))
    # Keep normalized subtotals; native amounts are addable only with one
    # verified conversion factor for the rows actually contributing that field.
    for column in ("open_interest", "volume_24h", "previous_open_interest",
                   "comparable_open_interest", "previous_volume_24h"):
        if column not in ordered:
            continue
        units = ordered[keys].assign(
            _factor=multiplier.where(ordered[column].notna()),
            _unknown=ordered[column].notna() & multiplier.isna(),
        ).groupby(keys, dropna=False)
        comparable_units = units["_factor"].transform("nunique").eq(1) & ~units["_unknown"].transform("max")
        ordered[column] = ordered[column].where(comparable_units)
    median_columns = ["underlying_price", "dte", *(
        greek for greek in ("delta", "gamma", "vega", "theta", "vanna", "charm", "rho")
        if greek in ordered.columns
    )]
    median_columns.extend(column for column in ("forward_price", "strike_model", "quote_usd_rate") if column in ordered)
    numeric_columns = list(dict.fromkeys([
        *sum_columns, *median_columns, "bid_usd", "ask_usd", "mark_usd", "mark_iv",
    ]))
    numeric_frame = ordered[[*keys, *numeric_columns]].copy()
    for column in numeric_columns:
        numeric_frame[column] = _admissible_numeric(numeric_frame[column], column)
    grouped = numeric_frame.groupby(keys, dropna=False)
    positive = numeric_frame[[*keys, "bid_usd", "ask_usd", "mark_usd", "mark_iv"]].copy()
    for column in ("bid_usd", "ask_usd", "mark_usd", "mark_iv"):
        positive[column] = positive[column].where(positive[column].gt(0))
    positive_grouped = positive.groupby(keys, dropna=False)
    result = pd.concat([
        grouped[sum_columns].sum(min_count=1),
        grouped[median_columns].median(),
        positive_grouped["bid_usd"].max().rename("best_bid"),
        positive_grouped["ask_usd"].min().rename("best_ask"),
        positive_grouped[["mark_usd", "mark_iv"]].median().rename(columns={"mark_usd": "mark"}),
        ordered.groupby(keys, dropna=False)["last_usd"].last().rename("last"),
        ordered.groupby(keys, dropna=False)["timestamp"].max().rename("timestamp"),
    ], axis=1).reset_index()
    provenance = _provenance_frame(all_rows, ordered, keys)
    if not provenance.empty:
        result = result.merge(provenance, on=keys, how="left")
    result["venues"] = result["active_venues"]
    # Some venue option tickers (notably a subset of OKX contracts) omit the
    # underlying index even though the same refresh contains a reliable spot on
    # other contracts.  RAW must preserve that omission, but an aggregated
    # contract should inherit the median same-underlying spot so downstream
    # Greeks and charts do not silently drop otherwise valid strikes.
    spot_by_underlying = ordered.groupby("underlying")["underlying_price"].agg(_positive_median)
    missing_spot = pd.to_numeric(result["underlying_price"], errors="coerce").le(0) | result["underlying_price"].isna()
    result.loc[missing_spot, "underlying_price"] = result.loc[missing_spot, "underlying"].map(spot_by_underlying)
    if "previous_open_interest" in result:
        result["oi_change"] = result["comparable_open_interest"] - result["previous_open_interest"]
        result["oi_change_underlying"] = result["comparable_open_interest_underlying"] - result["previous_open_interest_underlying"]
    if "previous_oi_notional_usd" in result:
        result["oi_notional_change_usd"] = result["comparable_oi_notional_usd"] - result["previous_oi_notional_usd"]
    result["instrument"] = result.apply(lambda row: f"{row.underlying}-{row.expiry}-{row.strike:g}-{row.option_type}", axis=1)
    if "pricing_basis" in result:
        separate = result["pricing_basis"].ne("SPOT_PREMIUM")
        result.loc[separate, "instrument"] += "-" + result.loc[separate, "pricing_basis"]
    if "_forward_contract_terms" in result:
        terms = result.pop("_forward_contract_terms")
        result["aggregation_contract_terms"] = terms
        result.loc[terms.ne(""), "instrument"] += "-" + terms.loc[terms.ne("")]
    result["exchange"] = "aggregated"
    result["bid"] = result.pop("best_bid")
    result["ask"] = result.pop("best_ask")
    result["bbo_crossed"] = result["bid"].gt(result["ask"]) & result["bid"].notna() & result["ask"].notna()
    result["quoted_spread_usd"] = result["ask"] - result["bid"]
    result["bid_usd"] = result["bid"]
    result["ask_usd"] = result["ask"]
    result["mark_usd"] = result["mark"]
    result["last_usd"] = result["last"]
    result["price_currency"] = "USD"
    result["aggregation_note"] = "Native OI/volume totals are unavailable for mixed or unknown quantity units; underlying and USD columns are normalized subtotals with their own contributors. Stale venue rows are excluded when current rows exist. Missing spot inherits the same-refresh median underlying spot."
    # A merged contract may have different venue multipliers.  Its USD notional
    # columns, rather than a fabricated multiplier, are authoritative.
    result["contract_multiplier"] = float("nan")
    return result


def aggregate_trades(trades: pd.DataFrame) -> pd.DataFrame:
    if trades.empty:
        return trades.copy()
    result = deduplicate_trade_events(trades)
    sort_columns = [column for column in ("timestamp", "exchange", "instrument", "trade_id", "event_id", "side") if column in result.columns]
    return result.sort_values(sort_columns, kind="mergesort").reset_index(drop=True) if sort_columns else result.reset_index(drop=True)
