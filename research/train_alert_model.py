#!/usr/bin/env python3
"""Train local experimental CatBoost classifier for GoldHunter research alerts."""
import argparse, json
from pathlib import Path
import joblib
import pandas as pd
from catboost import CatBoostClassifier
from goldhunter_predictor import FEATURES

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset", required=True)
    p.add_argument("--model-out", default="models/goldhunter_catboost.joblib")
    p.add_argument("--metadata-out", default="models/goldhunter_catboost.metadata.json")
    a = p.parse_args()
    d = pd.read_csv(a.dataset, parse_dates=["open_dt", "close_dt"])
    missing = set(FEATURES + ["y", "open_dt", "close_dt"]).difference(d.columns)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")
    if d["y"].nunique() != 2 or d[FEATURES].isna().any(axis=None):
        raise ValueError("Need both labels and a complete feature matrix.")
    model = CatBoostClassifier(
        iterations=140, depth=4, learning_rate=.025, l2_leaf_reg=8,
        loss_function="Logloss", verbose=False, thread_count=1, random_seed=42)
    model.fit(d[FEATURES], d["y"])
    mp, jp = Path(a.model_out), Path(a.metadata_out)
    mp.parent.mkdir(parents=True, exist_ok=True)
    jp.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, mp)
    metadata = {
        "model": "CatBoostClassifier",
        "target": "MASTER_WIN=BLUE; MASTER_LOSS=RED",
        "training_rows": int(len(d)),
        "blue_rate": float(d["y"].mean()),
        "max_training_entry_time": d["open_dt"].max().isoformat(),
        "features": FEATURES,
        "event_time_column": str(d["event_time_column"].dropna().iloc[0]) if "event_time_column" in d.columns and d["event_time_column"].nunique() == 1 else None,
        "decision_minutes": float((pd.to_datetime(d["decision_dt"]) - pd.to_datetime(d["open_dt"])).dt.total_seconds().median() / 60) if "decision_dt" in d.columns and "open_dt" in d.columns else None,
        "raw_score_is_calibrated_probability": False,
        "status": "EXPERIMENTAL_RESEARCH_ONLY",
        "precision_90_validated": False,
        "selection_note": "November 2026 was used during model comparison and is not an untouched holdout.",
        "default_rule": "BLUE if raw score >= 0.5 else RED; WATCH alert only"
    }
    if metadata["event_time_column"] is None:
        raise ValueError("Dataset must contain exactly one event_time_column; rebuild it with goldhunter_predictor.py.")
    jp.write_text(json.dumps(metadata, indent=2))
    print(json.dumps(metadata, indent=2))

if __name__ == "__main__":
    main()
