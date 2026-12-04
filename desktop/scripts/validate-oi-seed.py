"""Reject commercial seeds that omit option underlyings in the bundled catalogs."""

import json
import hashlib
import re
import sys
from pathlib import Path

import pandas as pd
import pyarrow.parquet as parquet


def removed_venue_paths(root: Path) -> list[str]:
    """Exclude whole derived snapshots: subtracting a named contributor is not reversible."""
    excluded = []
    for layer in ("aggregated", "derived"):
        for path in (root / "latest" / layer / "all").glob("*/latest.parquet"):
            if re.match(r"vpin(?:[-_]|$)", path.parent.name, re.IGNORECASE):
                continue
            names = parquet.read_schema(path).names
            columns = [name for name in ("exchange", "venues", "source_exchanges", "contributing_venues") if name in names]
            if not columns:
                continue
            values = parquet.read_table(path, columns=columns).to_pydict()
            if any("aevo" in re.split(r"[,|\s\[\]'\"]+", str(value).lower())
                   for rows in values.values() for value in rows if value is not None):
                excluded.append(path.parent.relative_to(root).as_posix())
    return sorted(excluded)


def main(payload_root: Path) -> int:
    catalogs = list((payload_root / "latest/normalized").glob("*/instrument_catalog/latest.parquet"))
    if not catalogs:
        print("Commercial OI seed has no bundled option instrument catalogs.", file=sys.stderr)
        return 1
    discovered = set()
    for path in catalogs:
        frame = pd.read_parquet(path, columns=["underlying", "option_type"])
        options = frame[frame["option_type"].astype(str).str.upper().isin(("C", "P"))]
        discovered.update(options["underlying"].dropna().astype(str).str.upper())
    discovered.difference_update(("", "USD", "USDC", "USDT"))
    if not discovered:
        print("Commercial OI seed catalogs contain no option underlyings.", file=sys.stderr)
        return 1
    raw = pd.read_parquet(
        payload_root / "latest/derived/all/market_option_chain_raw/latest.parquet",
        columns=["underlying", "open_interest"],
    )
    raw_oi = pd.to_numeric(raw["open_interest"], errors="coerce")
    raw_covered = set(raw.loc[raw_oi.ge(0), "underlying"].dropna().astype(str).str.upper())
    missing_raw = discovered - raw_covered
    if missing_raw:
        print(f"Commercial OI RAW snapshot lacks observed OI for: {', '.join(sorted(missing_raw))}.", file=sys.stderr)
        return 1
    metadata = json.loads((payload_root / "latest/derived/all/market_option_chain_raw/metadata.json").read_text(encoding="utf-8"))
    raw_time = pd.Timestamp(int(metadata["latest_market_timestamp_ns"]), unit="ns", tz="UTC")
    views = list((payload_root / "runtime/views").glob("market-chain-*.json"))
    venues = sorted(path.parent.parent.name for path in catalogs)
    expected_keys = {}
    for mode in ("RAW", "AGGREGATED"):
        identity = "|".join(("market-chain", "ALL", mode, "OI", "oi-history-scope-v16-reference", "5000", *venues))
        expected_keys[mode] = "market-chain-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
    covered_modes = set()
    missing = discovered
    for path in views:
        try:
            view = json.loads(path.read_text(encoding="utf-8"))
            payload = view["payload"]
            if (view["read_model"]["schema_version"] != 2
                    or view["read_model"].get("key") not in expected_keys.values()
                    or "oi_source_coverage" not in payload):
                continue
            view_time = pd.Timestamp(payload["observed_at"])
            if abs(view_time.value - raw_time.value) > 5 * 60 * 1_000_000_000:
                continue
            covered = {str(row["underlying"]).upper() for row in payload["ticker_summaries"]}
            venues = sum(bool(row.get("oi_supported")) and row.get("oi_available", 0) > 0
                         for row in payload["oi_source_coverage"])
            missing = discovered - covered
            if not missing and venues >= 8:
                covered_modes.update(mode for mode, key in expected_keys.items() if view["read_model"]["key"] == key)
        except (KeyError, TypeError, ValueError, OSError):
            continue
    if len(covered_modes) == len(expected_keys):
        print(f"Commercial OI seed covers all {len(discovered)} discovered option underlyings in RAW and AGGREGATED.")
        return 0
    print(f"Commercial OI seed lacks current 5000-contract views for: {', '.join(sorted(expected_keys.keys() - covered_modes))}; missing underlyings: {', '.join(sorted(missing)) if views else ', '.join(sorted(discovered))}.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--removed-venue-paths":
        print(json.dumps(removed_venue_paths(Path(sys.argv[2]))))
    else:
        sys.exit(main(Path(sys.argv[1])))
