#!/usr/bin/env python3
"""Chronological model search for five-minute GoldHunter BLUE/RED prediction.

Reads the eligible feature CSV produced by goldhunter_predictor.py.
The latest month is frozen as a final comparison fold. No trade execution.
"""
import argparse
import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from sklearn.ensemble import (
    ExtraTreesClassifier, RandomForestClassifier,
    HistGradientBoostingClassifier, GradientBoostingClassifier,
)
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import (
    roc_auc_score, average_precision_score, accuracy_score,
    precision_score, recall_score,
)
from lightgbm import LGBMClassifier
from catboost import CatBoostClassifier

warnings.filterwarnings("ignore")


def model_specs(features):
    momentum = [c for c in features if c.startswith("ret")]
    return {
        "ExtraTrees_all": (
            lambda: ExtraTreesClassifier(
                n_estimators=140, min_samples_leaf=15, max_features=.8,
                class_weight="balanced", random_state=42, n_jobs=1),
            features),
        "RandomForest_all": (
            lambda: RandomForestClassifier(
                n_estimators=140, min_samples_leaf=12, max_features=.8,
                class_weight="balanced_subsample", random_state=42, n_jobs=1),
            features),
        "HistGradient_all": (
            lambda: HistGradientBoostingClassifier(
                max_iter=140, learning_rate=.04, max_leaf_nodes=12,
                l2_regularization=5, random_state=42),
            features),
        "GradientBoost_all": (
            lambda: GradientBoostingClassifier(
                n_estimators=110, learning_rate=.03, max_depth=2,
                min_samples_leaf=25, subsample=.8, random_state=42),
            features),
        "LightGBM_all": (
            lambda: LGBMClassifier(
                n_estimators=140, learning_rate=.025, num_leaves=10, max_depth=4,
                min_child_samples=35, subsample=.8, colsample_bytree=.8,
                reg_lambda=8, verbosity=-1, n_jobs=1, random_state=42),
            features),
        "CatBoost_all": (
            lambda: CatBoostClassifier(
                iterations=140, depth=4, learning_rate=.025, l2_leaf_reg=8,
                loss_function="Logloss", verbose=False, thread_count=1, random_seed=42),
            features),
        "Logistic_all": (
            lambda: make_pipeline(
                StandardScaler(),
                LogisticRegression(C=.2, class_weight="balanced", max_iter=1500)),
            features),
        "ExtraTrees_momentum": (
            lambda: ExtraTreesClassifier(
                n_estimators=140, min_samples_leaf=15, max_features=1.0,
                class_weight="balanced", random_state=42, n_jobs=1),
            momentum),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, help="Eligible feature CSV")
    parser.add_argument("--out", default="iteration_results")
    parser.add_argument("--min-dev-signals", type=int, default=15)
    args = parser.parse_args()

    ds = pd.read_csv(args.dataset, parse_dates=["open_dt", "close_dt"])
    required = {"month", "open_dt", "close_dt", "y", "basket_id"}
    missing = required.difference(ds.columns)
    if missing:
        raise ValueError(f"Missing required dataset fields: {sorted(missing)}")

    features = [c for c in ds.columns if c.endswith("_aligned") or c in {
        "er5", "er10", "er15", "er30", "er35", "atr14_pct",
        "range5_pct", "range15_pct", "range30_pct",
        "ticks5_log", "ticks15_log", "imbalance5", "imbalance15",
        "spread5", "spread_change5",
    }]
    if not features:
        raise ValueError("No model features found")

    months = sorted(ds.month.astype(str).unique())
    if len(months) < 4:
        raise ValueError("Need at least four chronological months")
    final_month, dev_months = months[-1], months[1:-1]
    specs = model_specs(features)
    prediction_parts, metric_rows = [], []

    # Each month is scored only by a model trained on earlier baskets whose
    # labels had already resolved before that test month (plus a five-minute purge).
    with threadpool_limits(limits=1):
        for name, (factory, columns) in specs.items():
            print(f"Fitting {name}", flush=True)
            for month in dev_months + [final_month]:
                test = ds[ds.month.astype(str) == month].copy()
                test_start = test.open_dt.min()
                train_cutoff = test_start - pd.Timedelta(minutes=5)
                train = ds[
                    (ds.open_dt < test_start) & (ds.close_dt < train_cutoff)
                ].copy()
                if len(train) < 100 or test.y.nunique() < 2:
                    continue
                model = factory()
                model.fit(train[columns], train.y)
                score = model.predict_proba(test[columns])[:, 1]
                predicted = (score >= .5).astype(int)
                metric_rows.append({
                    "model": name, "month": month, "train_n": len(train),
                    "test_n": len(test), "auc": roc_auc_score(test.y, score),
                    "average_precision": average_precision_score(test.y, score),
                    "accuracy_at_50": accuracy_score(test.y, predicted),
                    "blue_precision_at_50": precision_score(
                        test.y, predicted, zero_division=0),
                    "blue_recall_at_50": recall_score(
                        test.y, predicted, zero_division=0),
                })
                prediction_parts.append(pd.DataFrame({
                    "model": name, "month": month,
                    "basket_id": test.basket_id.to_numpy(),
                    "actual": test.y.to_numpy(), "blue_score": score,
                }))

    predictions = pd.concat(prediction_parts, ignore_index=True)
    predictions["confidence"] = np.maximum(
        predictions.blue_score, 1 - predictions.blue_score)
    metrics = pd.DataFrame(metric_rows)
    dev = predictions[predictions.month.isin(dev_months)].copy()
    holdout = predictions[predictions.month == final_month].copy()

    # Freeze one-sided BLUE/RED thresholds on development OOF predictions only.
    # At least min-dev-signals are required to avoid tiny-sample "90%" claims.
    frozen_rows = []
    for name, group in dev.groupby("model"):
        for klass, label in [(1, "BLUE"), (0, "RED")]:
            conf = (group.blue_score if klass == 1 else 1-group.blue_score).to_numpy()
            correct = (group.actual.to_numpy() == klass).astype(int)
            order = np.argsort(-conf)
            sorted_conf, sorted_correct = conf[order], correct[order]
            cumulative = np.cumsum(sorted_correct) / np.arange(1, len(order)+1)
            indices = np.where(
                (np.arange(1, len(order)+1) >= args.min_dev_signals)
                & (cumulative >= .90)
            )[0]
            if len(indices):
                i = int(indices[-1])
                frozen_rows.append({
                    "model": name, "predicted_class": label,
                    "threshold": float(sorted_conf[i]),
                    "development_n": i+1,
                    "development_coverage": float((i+1)/len(group)),
                    "development_precision": float(cumulative[i]),
                })
    frozen = pd.DataFrame(frozen_rows)

    holdout_rows = []
    for _, row in frozen.iterrows():
        group = holdout[holdout.model == row.model]
        conf = group.blue_score if row.predicted_class == "BLUE" else 1-group.blue_score
        selected = group[conf >= row.threshold]
        if selected.empty:
            continue
        target = 1 if row.predicted_class == "BLUE" else 0
        correct = int((selected.actual == target).sum())
        n = len(selected)
        p = correct/n
        z = 1.959963984540054
        den = 1 + z*z/n
        centre = (p + z*z/(2*n))/den
        half = z*np.sqrt(p*(1-p)/n + z*z/(4*n*n))/den
        holdout_rows.append({
            "model": row.model, "predicted_class": row.predicted_class,
            "threshold": row.threshold, "development_n": int(row.development_n),
            "development_precision": row.development_precision,
            "holdout_selected": n, "holdout_coverage": n/len(group),
            "holdout_correct": correct, "holdout_precision": p,
            "holdout_wilson95_low": max(0, centre-half),
            "holdout_wilson95_high": min(1, centre+half),
        })

    dev_rank = (
        metrics[metrics.month.isin(dev_months)]
        .groupby("model")
        .agg(dev_mean_auc=("auc", "mean"), dev_sd_auc=("auc", "std"),
             dev_mean_ap=("average_precision", "mean"),
             dev_mean_accuracy=("accuracy_at_50", "mean"))
        .reset_index().sort_values("dev_mean_auc", ascending=False)
    )
    holdout_metrics = (
        metrics[metrics.month == final_month].sort_values("auc", ascending=False)
    )
    output = Path(args.out)
    output.mkdir(parents=True, exist_ok=True)
    predictions.to_csv(output/"oof_model_scores.csv", index=False)
    metrics.to_csv(output/"monthly_model_metrics.csv", index=False)
    dev_rank.to_csv(output/"development_model_ranking.csv", index=False)
    frozen.to_csv(output/"frozen_90pct_thresholds.csv", index=False)
    pd.DataFrame(holdout_rows).to_csv(
        output/"holdout_selective_precision.csv", index=False)
    holdout_metrics.to_csv(output/"holdout_model_comparison.csv", index=False)
    summary = {
        "dataset_n": int(len(ds)), "feature_n": len(features),
        "development_months": dev_months, "holdout_month": final_month,
        "development_prediction_rows": int(len(dev)),
        "holdout_prediction_rows": int(len(holdout)),
        "models_tested": list(specs),
        "minimum_development_signals": args.min_dev_signals,
        "qualifying_90pct_thresholds": int(len(frozen)),
        "status": (
            "90 percent precision not reached with the configured minimum sample"
            if frozen.empty else "Review frozen threshold results on holdout"
        ),
    }
    (output/"summary.json").write_text(json.dumps(summary, indent=2))
    print("\nDEVELOPMENT RANKING\n", dev_rank.to_string(index=False))
    print("\nFINAL MONTH COMPARISON\n", holdout_metrics.to_string(index=False))
    print("\nFROZEN 90% THRESHOLDS\n", frozen.to_string(index=False))
    print("\nSUMMARY\n", json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
