"""Leakage-safe alignment for optional external gold-market feeder snapshots.

Input CSVs must already be aggregated into timestamped snapshots/bars.
This module does not download data or infer aggressor side from quote changes.
"""
from __future__ import annotations

from pathlib import Path
import argparse
import pandas as pd

DUKASCOPY_ALLOWED = {
    "quote_count", "spread", "mid_return_1m", "mid_range_1m",
    "indicative_volume", "quote_rate"
}
GC_ALLOWED = {
    "trade_count", "trade_volume", "buy_volume", "sell_volume",
    "delta", "bid_depth", "ask_depth", "microprice", "book_spread"
}


def load_feeder(path: str | Path, source: str, timestamp_column: str = "time") -> pd.DataFrame:
    if source not in {"dukascopy", "gc"}:
        raise ValueError("source must be 'dukascopy' or 'gc'")
    raw = pd.read_csv(path)
    if timestamp_column not in raw:
        raise ValueError(f"Missing timestamp column: {timestamp_column}")
    allowed = DUKASCOPY_ALLOWED if source == "dukascopy" else GC_ALLOWED
    present = [c for c in raw.columns if c in allowed]
    if not present:
        raise ValueError(f"No recognized {source} fields found. Allowed fields: {sorted(allowed)}")
    out = raw[[timestamp_column] + present].copy()
    out["source_timestamp"] = pd.to_datetime(out[timestamp_column], utc=True, errors="coerce")
    out = out.dropna(subset=["source_timestamp"]).drop(columns=[timestamp_column])
    for col in present:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.rename(columns={c: f"ext_{source}_{c}" for c in present})
    out = out.sort_values("source_timestamp").drop_duplicates("source_timestamp", keep="last")
    return out.reset_index(drop=True)


def align_feeder(decisions: pd.DataFrame, feeder: pd.DataFrame,
                 decision_column: str = "decision_dt", max_age_seconds: int = 120) -> pd.DataFrame:
    """As-of join; never uses a feeder snapshot later than the decision."""
    if decision_column not in decisions:
        raise ValueError(f"Missing decision column: {decision_column}")
    if "source_timestamp" not in feeder:
        raise ValueError("Feeder must contain source_timestamp")
    left = decisions.copy()
    left["_original_order"] = range(len(left))
    left["_decision_utc"] = pd.to_datetime(left[decision_column], utc=True, errors="coerce")
    right = feeder.copy()
    right["source_timestamp"] = pd.to_datetime(right["source_timestamp"], utc=True, errors="coerce")
    left = left.dropna(subset=["_decision_utc"]).sort_values("_decision_utc")
    right = right.dropna(subset=["source_timestamp"]).sort_values("source_timestamp")
    merged = pd.merge_asof(
        left, right, left_on="_decision_utc", right_on="source_timestamp",
        direction="backward", tolerance=pd.Timedelta(seconds=max_age_seconds)
    )
    merged["ext_feeder_age_seconds"] = (
        merged["_decision_utc"] - merged["source_timestamp"]
    ).dt.total_seconds()
    merged["ext_feeder_available"] = merged["source_timestamp"].notna()
    return (merged.sort_values("_original_order")
            .drop(columns=["_original_order", "_decision_utc"])
            .reset_index(drop=True))


def main():
    parser = argparse.ArgumentParser(description="Prepare a leakage-safe external feeder join.")
    parser.add_argument("--decisions", required=True, help="CSV containing decision_dt and existing predictor rows")
    parser.add_argument("--feeder", required=True, help="Timestamped, pre-aggregated external feeder CSV")
    parser.add_argument("--source", choices=["dukascopy", "gc"], required=True)
    parser.add_argument("--timestamp-column", default="time")
    parser.add_argument("--max-age-seconds", type=int, default=120)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    if args.max_age_seconds < 0:
        raise SystemExit("--max-age-seconds must be non-negative")
    decisions = pd.read_csv(args.decisions)
    feeder = load_feeder(args.feeder, args.source, args.timestamp_column)
    result = align_feeder(decisions, feeder, max_age_seconds=args.max_age_seconds)
    result.to_csv(args.out, index=False)
    print(f"Rows: {len(result)}")
    print(f"Feeder coverage: {result['ext_feeder_available'].mean():.1%}")
    print("Note: output is a research join, not a trained or validated predictor.")


if __name__ == "__main__":
    main()
