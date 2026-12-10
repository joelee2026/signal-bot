#!/usr/bin/env python3
"""Compare GoldHunter L1 checkpoints with purged chronological validation.

Research only: no MT5 access, alert sending, or trade execution.
Uses the installed/root goldhunter_predictor.py as the single source of feature
and label construction. Each checkpoint is rebuilt from the same raw inputs.
The outer test month is never used to fit the model. Training baskets must
have closed before the test-month boundary minus the configured embargo.

Top-decile precision is a ranking diagnostic within each held-out month, not
a deployable threshold (the held-out scores define the decile).
"""
from __future__ import annotations

import argparse
from pathlib import Path
import json
import sys

# This script lives in <project>\\research. Prefer the project-root predictor
# over the older research/goldhunter_predictor.py module.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import goldhunter_predictor as gh


def make_models(seed: int):
    models = {
        "ExtraTrees": ExtraTreesClassifier(
            n_estimators=300, min_samples_leaf=15, max_features=0.8,
            class_weight="balanced", random_state=seed, n_jobs=-1,
        ),
        "RandomForest": RandomForestClassifier(
            n_estimators=300, min_samples_leaf=12, max_features=0.8,
            class_weight="balanced_subsample", random_state=seed, n_jobs=-1,
        ),
        "HistGradientBoosting": HistGradientBoostingClassifier(
            max_iter=160, learning_rate=0.04, max_leaf_nodes=15,
            l2_regularization=5.0, random_state=seed,
        ),
        "LogisticRegression": make_pipeline(
            StandardScaler(),
            LogisticRegression(C=0.25, class_weight="balanced", max_iter=2000,
                               random_state=seed),
        ),
    }
    try:
        from catboost import CatBoostClassifier
        models["CatBoost"] = CatBoostClassifier(
            iterations=250, depth=4, learning_rate=0.025, l2_leaf_reg=8,
            loss_function="Logloss", verbose=False, thread_count=1,
            random_seed=seed,
        )
    except Exception:
        pass
    return models


def evaluate_checkpoint(flow: pd.DataFrame, baskets: pd.DataFrame, minutes: int,
                        embargo: int, min_train: int, seed: int):
    ds = gh.build_dataset(flow, baskets, minutes=minutes,
                          event_time_column="L1_open_time")
    if ds.empty:
        return ds, [], []
    months = sorted(ds["month"].astype(str).unique())
    rows, prediction_rows = [], []
    for month in months[1:]:
        test = ds[ds["month"].astype(str) == month].copy()
        if test.empty or test["y"].nunique() < 2:
            continue
        test_start = test["open_dt"].min()
        boundary = test_start - pd.Timedelta(minutes=embargo)
        train = ds[(ds["open_dt"] < test_start) &
                   (ds["close_dt"] < boundary)].copy()
        if len(train) < min_train or train["y"].nunique() < 2:
            continue
        y = test["y"].to_numpy(dtype=int)
        baseline = float(y.mean())
        for name, model in make_models(seed).items():
            try:
                model.fit(train[gh.FEATURES], train["y"].astype(int))
                score = model.predict_proba(test[gh.FEATURES])[:, 1]
                auc = float(roc_auc_score(y, score))
                ap = float(average_precision_score(y, score))
                k = max(1, int(np.ceil(len(score) * 0.10)))
                chosen = np.argsort(score)[-k:]
                top10_precision = float(y[chosen].mean())
                rows.append({
                    "checkpoint_minutes": minutes, "month": month,
                    "model": name, "train_n": len(train), "test_n": len(test),
                    "blue_rate": baseline, "auc": auc, "average_precision": ap,
                    "top10_n": k, "top10_blue_precision": top10_precision,
                    "top10_lift": top10_precision / baseline if baseline else np.nan,
                    "majority_red_accuracy": max(baseline, 1 - baseline),
                })
                for idx, s, actual in zip(test.index, score, y):
                    prediction_rows.append({
                        "checkpoint_minutes": minutes, "month": month,
                        "model": name, "source_index": int(idx),
                        "score_blue": float(s), "actual_blue": int(actual),
                    })
            except Exception as exc:
                rows.append({
                    "checkpoint_minutes": minutes, "month": month,
                    "model": name, "train_n": len(train), "test_n": len(test),
                    "error": repr(exc),
                })
    return ds, rows, prediction_rows


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--flow", required=True)
    ap.add_argument("--baskets", required=True)
    ap.add_argument("--out", default="checkpoint_sweep_results")
    ap.add_argument("--checkpoints", default="5,10,15")
    ap.add_argument("--embargo-minutes", type=int, default=5)
    ap.add_argument("--min-train", type=int, default=100)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    flow = pd.read_csv(args.flow)
    baskets = pd.read_excel(args.baskets, sheet_name="baskets")
    checkpoints = [int(x.strip()) for x in args.checkpoints.split(",") if x.strip()]
    if not checkpoints or any(x < 0 for x in checkpoints):
        raise SystemExit("Checkpoints must be non-negative integers.")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    all_rows, all_predictions, coverage = [], [], []
    for minutes in checkpoints:
        print(f"\n=== L1+{minutes} MINUTES ===", flush=True)
        ds, rows, preds = evaluate_checkpoint(
            flow, baskets, minutes, args.embargo_minutes, args.min_train, args.seed
        )
        ds.to_csv(out / f"features_L1plus{minutes}.csv", index=False)
        all_rows.extend(rows)
        all_predictions.extend(preds)
        coverage.append({
            "checkpoint_minutes": minutes,
            "feature_rows": int(len(ds)),
            "blue_rows": int(ds["y"].sum()) if len(ds) else 0,
            "red_rows": int((1 - ds["y"]).sum()) if len(ds) else 0,
            "blue_rate": float(ds["y"].mean()) if len(ds) else np.nan,
            "months": int(ds["month"].nunique()) if len(ds) else 0,
        })
        print(f"Feature rows={len(ds)} | BLUE rate={ds['y'].mean() if len(ds) else float('nan'):.3f}")
        if rows:
            print(pd.DataFrame(rows).to_string(index=False))
        else:
            print("No valid chronological folds for this checkpoint.")

    metrics = pd.DataFrame(all_rows)
    predictions = pd.DataFrame(all_predictions)
    pd.DataFrame(coverage).to_csv(out / "checkpoint_coverage.csv", index=False)
    metrics.to_csv(out / "checkpoint_monthly_metrics.csv", index=False)
    predictions.to_csv(out / "checkpoint_oos_predictions.csv", index=False)
    if not metrics.empty and "auc" in metrics:
        summary = (metrics.dropna(subset=["auc"])
                   .groupby(["checkpoint_minutes", "model"])
                   .agg(months=("month", "nunique"), test_rows=("test_n", "sum"),
                        mean_auc=("auc", "mean"), mean_ap=("average_precision", "mean"),
                        mean_top10_precision=("top10_blue_precision", "mean"),
                        mean_top10_lift=("top10_lift", "mean"))
                   .reset_index()
                   .sort_values(["mean_auc", "mean_top10_precision"], ascending=False))
        summary.to_csv(out / "checkpoint_model_summary.csv", index=False)
        print("\n=== SUMMARY (mean across chronological test months) ===")
        print(summary.to_string(index=False))
    metadata = {
        "purpose": "research_only_checkpoint_and_model_comparison",
        "target": "MASTER_WIN=BLUE; MASTER_LOSS=RED",
        "event_time_column": "L1_open_time",
        "checkpoints_minutes": checkpoints,
        "embargo_minutes": args.embargo_minutes,
        "feature_source": "goldhunter_predictor.FEATURES and build_dataset",
        "feature_count": len(gh.FEATURES),
        "top10_note": "Within-month ranking diagnostic only; not a deployable threshold.",
        "no_trading": True,
    }
    (out / "run_metadata.json").write_text(json.dumps(metadata, indent=2))
    print(f"\nSaved checkpoint sweep to {out.resolve()}")


if __name__ == "__main__":
    main()
