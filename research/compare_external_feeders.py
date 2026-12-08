#!/usr/bin/env python3
"""Matched-sample walk-forward comparison: FBS baseline vs external feeder features.

This evaluates only rows with usable observations for each feeder, so the
baseline and enhanced model see the exact same baskets within each comparison.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.metrics import roc_auc_score, average_precision_score

from goldhunter_predictor import FEATURES
from external_feeder import load_feeder, align_feeder

SOURCE_FIELDS = {
    "dukascopy": [
        "ext_dukascopy_quote_count", "ext_dukascopy_spread",
        "ext_dukascopy_mid_return_1m", "ext_dukascopy_mid_range_1m",
        "ext_dukascopy_indicative_volume", "ext_dukascopy_quote_rate",
    ],
    "gc": [
        "ext_gc_trade_count", "ext_gc_trade_volume", "ext_gc_buy_volume",
        "ext_gc_sell_volume", "ext_gc_delta", "ext_gc_bid_depth",
        "ext_gc_ask_depth", "ext_gc_microprice", "ext_gc_book_spread",
    ],
}


def evaluate_variant(ds: pd.DataFrame, variant: str, extra_features: list[str],
                     embargo_minutes: int = 5, min_train: int = 100) -> pd.DataFrame:
    required = FEATURES + extra_features + ["y", "month", "open_dt", "close_dt"]
    cohort = ds.dropna(subset=required).sort_values("open_dt").copy()
    rows = []
    months = sorted(cohort["month"].unique())
    columns_by_model = {"fbs_only": FEATURES, f"fbs_plus_{variant}": FEATURES + extra_features}
    for month in months[1:]:
        test = cohort[cohort["month"] == month].copy()
        if test.empty or test["y"].nunique() < 2:
            continue
        start = test["open_dt"].min()
        boundary = start - pd.Timedelta(minutes=embargo_minutes)
        train = cohort[(cohort["open_dt"] < start) & (cohort["close_dt"] < boundary)]
        if len(train) < min_train or train["y"].nunique() < 2:
            continue
        for model_name, columns in columns_by_model.items():
            model = ExtraTreesClassifier(
                n_estimators=220, min_samples_leaf=15, max_features=0.8,
                class_weight="balanced", random_state=42, n_jobs=-1
            )
            model.fit(train[columns], train["y"])
            p_blue = model.predict_proba(test[columns])[:, 1]
            p_red = 1.0 - p_blue
            red_cut = pd.Series(p_red).quantile(0.90)
            red_selected = test.loc[p_red >= red_cut, "y"]
            rows.append({
                "variant": variant, "model": model_name, "month": month,
                "train_n": len(train), "test_n": len(test),
                "feeder_coverage_in_raw_dataset": float(ds[extra_features].notna().all(axis=1).mean()),
                "blue_base_rate": float(test["y"].mean()),
                "auc_blue": float(roc_auc_score(test["y"], p_blue)),
                "average_precision_blue": float(average_precision_score(test["y"], p_blue)),
                "red_top10_n": int(len(red_selected)),
                "red_top10_precision": float((red_selected == 0).mean()),
            })
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--features", required=True, help="FBS features.csv from goldhunter_predictor.py")
    parser.add_argument("--dukascopy")
    parser.add_argument("--gc")
    parser.add_argument("--timestamp-column", default="time")
    parser.add_argument("--max-age-seconds", type=int, default=120)
    parser.add_argument("--embargo-minutes", type=int, default=5)
    parser.add_argument("--out", default="external_feeder_comparison")
    args = parser.parse_args()

    ds = pd.read_csv(args.features, parse_dates=["open_dt", "close_dt", "decision_dt"])
    results = []
    active_sources = []
    for source, path in (("dukascopy", args.dukascopy), ("gc", args.gc)):
        if not path:
            continue
        feeder = load_feeder(path, source, args.timestamp_column)
        # Keep previously joined feature columns but remove join metadata so
        # each subsequent as-of join has a single unambiguous timestamp key.
        ds = ds.drop(columns=["source_timestamp", "ext_feeder_age_seconds", "ext_feeder_available"], errors="ignore")
        ds = align_feeder(ds, feeder, max_age_seconds=args.max_age_seconds)
        columns = [c for c in SOURCE_FIELDS[source] if c in ds.columns]
        if not columns:
            raise SystemExit(f"No supported {source} fields found in feeder file.")
        if ds[columns].notna().sum().min() == 0:
            raise SystemExit(f"No usable {source} observations after timestamp alignment.")
        active_sources.append((source, columns))
        results.append(evaluate_variant(ds, source, columns, args.embargo_minutes))

    if len(active_sources) == 2:
        combined_columns = active_sources[0][1] + active_sources[1][1]
        results.append(evaluate_variant(ds, "dukascopy_plus_gc", combined_columns, args.embargo_minutes))

    if not results:
        raise SystemExit("Supply --dukascopy and/or --gc to run an external-feeder comparison.")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    combined = pd.concat(results, ignore_index=True)
    combined.to_csv(out / "matched_walkforward_comparison.csv", index=False)
    summary = (combined.groupby(["variant", "model"])
               [["auc_blue", "average_precision_blue", "red_top10_precision", "test_n"]]
               .mean().reset_index())
    summary.to_csv(out / "matched_walkforward_summary.csv", index=False)
    print(summary.to_string(index=False))
    print("\nInterpretation: compare fbs_only vs fbs_plus_* within each variant.")
    print("No uplift claim is valid unless the same month-level folds and matched rows are used.")


if __name__ == "__main__":
    main()
