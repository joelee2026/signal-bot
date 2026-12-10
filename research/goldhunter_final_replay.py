#!/usr/bin/env python3
"""Frozen-model forward replay for GoldHunter BLUE/RED. No training or order execution."""
from __future__ import annotations
import argparse
from pathlib import Path
import sys
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, classification_report

# Prefer the current 32-feature predictor in the project root. The research/ copy
# may be an older 25-feature revision and must not be used for this frozen model.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
import goldhunter_predictor as gh

DIRECTIONAL = [
    "ret5", "ret10", "ret15", "ret30", "ema9_slope5", "ema20_slope5",
    "ema50_slope5", "ema20_50_gap", "fudge_line_gap", "fudge_slope",
    "candle_body_pct", "close_location", "wick_rejection",
]
NON_DIRECTIONAL = [
    "er5", "er10", "er15", "er30", "er35", "atr14_pct",
    "range5_pct", "range15_pct", "range30_pct", "ticks5_log",
    "ticks15_log", "ticks_burst5", "ticks_burst15", "imbalance5",
    "imbalance15", "spread5", "spread_change5", "spread_relative", "spread_z20",
]

def load_flow(path):
    raw = pd.read_csv(path)
    if "time" not in raw and "time_utc" in raw:
        raw = raw.rename(columns={"time_utc": "time"})
    required = ["time", "open", "high", "low", "close", "ticks",
                "upticks", "downticks", "avg_spread"]
    missing = [c for c in required if c not in raw.columns]
    if missing:
        raise ValueError(f"M1 CSV missing required columns: {missing}. Found: {raw.columns.tolist()}")
    # Normalize timestamps to UTC before feature calculation.
    raw["time"] = pd.to_datetime(raw["time"], utc=True, errors="coerce")
    f = gh.calculate_features(raw)
    f["dt"] = pd.to_datetime(f["dt"], utc=True, errors="coerce")
    f = f.dropna(subset=["dt"]).sort_values("dt").drop_duplicates("dt").reset_index(drop=True)
    if f.empty:
        raise ValueError("No valid M1 timestamps after feature calculation.")
    # Keep timestamp search on a sorted UTC DatetimeIndex; avoid integer-array
    # search against a potentially mismatched timezone representation.
    f = f.set_index("dt", drop=False)
    return f

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--flow", required=True)
    p.add_argument("--baskets", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--out", default="dec9_dec10_predictions.csv")
    p.add_argument("--decision-minutes", type=int, default=5)
    p.add_argument("--blue-threshold", type=float, default=0.50)
    p.add_argument("--red-threshold", type=float, default=0.50)
    a = p.parse_args()

    model = joblib.load(a.model)
    metadata_path = Path(a.model).with_suffix(".metadata.json")
    if not metadata_path.exists():
        raise FileNotFoundError(f"Required model metadata is missing: {metadata_path}. Refusing to score an unverified model.")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if int(float(metadata.get("decision_minutes", -1))) != a.decision_minutes:
        raise ValueError(f"Checkpoint mismatch: model metadata says L1+{metadata.get('decision_minutes')}m, replay requested L1+{a.decision_minutes}m.")
    if metadata.get("event_time_column") != "L1_open_time":
        raise ValueError(f"Event-time mismatch: model was trained on {metadata.get('event_time_column')}, but this replay file only supplies L1_open_time. Refusing invalid comparison.")
    if metadata.get("features") != list(gh.FEATURES):
        raise ValueError("Model metadata feature list does not exactly match the local 32-feature predictor.")
    if metadata.get("classes") != {"0": "RED", "1": "BLUE"}:
        raise ValueError(f"Unexpected class mapping in model metadata: {metadata.get('classes')}")
    if list(getattr(model, "classes_", [])) != [0, 1]:
        raise ValueError(f"Unexpected model class order: {getattr(model, 'classes_', None)}; expected [0=RED, 1=BLUE].")
    features = list(getattr(model, "feature_names_in_", gh.FEATURES))
    if len(features) != 32 or features != list(gh.FEATURES):
        raise ValueError("Model feature schema does not exactly match local goldhunter_predictor.FEATURES. Refusing to score.")
    f = load_flow(a.flow)
    b = pd.read_csv(a.baskets)
    required = ["basket_id", "L1_open_time", "L1_close_time", "direction", "basket_outcome"]
    missing = [c for c in required if c not in b.columns]
    if missing:
        raise ValueError(f"Basket replay file missing columns: {missing}")
    b["open_dt"] = pd.to_datetime(b["L1_open_time"], utc=True, errors="coerce")
    b["close_dt"] = pd.to_datetime(b["L1_close_time"], utc=True, errors="coerce")
    b = b.dropna(subset=["open_dt", "close_dt"]).copy()
    f_times = f.index
    print(f"Feed rows after feature calculation: {len(f)} | {f_times.min()} -> {f_times.max()}")
    def normalize_outcome(value):
        value = str(value).strip().upper()
        mapping = {
            "MASTER_WIN": "BLUE", "WIN": "BLUE", "BLUE": "BLUE",
            "MASTER_LOSS": "RED", "LOSS": "RED", "RED": "RED",
        }
        return mapping.get(value, value)

    rows = []
    for r in b.itertuples(index=False):
        decision = r.open_dt + pd.Timedelta(minutes=a.decision_minutes)
        if r.close_dt <= decision:
            rows.append({"basket_id": str(r.basket_id), "decision_utc": decision.isoformat(),
                         "actual": r.basket_outcome, "prediction": "SKIP",
                         "reason": "basket_closed_by_checkpoint"})
            continue
        cutoff = decision - pd.Timedelta(minutes=1)
        j = int(f_times.searchsorted(cutoff, side="right")) - 1
        if j < 0:
            rows.append({"basket_id": str(r.basket_id), "decision_utc": decision.isoformat(),
                         "actual": r.basket_outcome, "prediction": "SKIP", "reason": "no_completed_bar"})
            continue
        candle = f.iloc[j]
        age = decision - (candle["dt"] + pd.Timedelta(minutes=1))
        if age < pd.Timedelta(0) or age > pd.Timedelta(minutes=2):
            rows.append({"basket_id": str(r.basket_id), "decision_utc": decision.isoformat(),
                         "actual": r.basket_outcome, "prediction": "SKIP", "reason": "stale_or_missing_m1"})
            continue
        direction = str(r.direction).strip().lower()
        if direction not in ("buy", "sell"):
            rows.append({"basket_id": str(r.basket_id), "decision_utc": decision.isoformat(),
                         "actual": r.basket_outcome, "prediction": "SKIP", "reason": "invalid_direction"})
            continue
        sign = 1 if direction == "buy" else -1
        xrow = {}
        for name in DIRECTIONAL:
            xrow[name + "_aligned"] = float(candle[name]) * sign
        for name in NON_DIRECTIONAL:
            xrow[name] = float(candle[name])
        x = pd.DataFrame([xrow], columns=features).replace([np.inf, -np.inf], np.nan)
        if x.isna().any(axis=None):
            rows.append({"basket_id": str(r.basket_id), "decision_utc": decision.isoformat(),
                         "actual": r.basket_outcome, "prediction": "SKIP", "reason": "feature_warmup_or_missing"})
            continue
        score = float(model.predict_proba(x)[:, 1][0])
        if score >= a.blue_threshold:
            pred = "BLUE"
        elif score <= a.red_threshold:
            pred = "RED"
        else:
            pred = "SKIP"
        rows.append({"basket_id": str(r.basket_id), "decision_utc": decision.isoformat(),
                     "feature_bar_utc": candle["dt"].isoformat(), "direction": direction,
                     "blue_score": score, "actual": normalize_outcome(r.basket_outcome),
                     "prediction": pred, "reason": ""})

    out = pd.DataFrame(rows)
    out.to_csv(a.out, index=False)
    eligible = out[out["reason"] != "basket_closed_by_checkpoint"].copy()
    covered = eligible[~eligible["reason"].isin(["no_completed_bar", "stale_or_missing_m1"])].copy()
    valid = out[out["prediction"].isin(["BLUE", "RED"])].copy()
    valid["correct"] = valid["prediction"] == valid["actual"]
    print(f"Saved: {Path(a.out).resolve()}")
    print(f"Total baskets: {len(out)}")
    print(f"Closed by L1+{a.decision_minutes}m checkpoint (not eligible): {(out['reason']=='basket_closed_by_checkpoint').sum()}")
    print(f"Eligible at checkpoint: {len(eligible)}")
    print(f"Eligible with usable feed/bar: {len(covered)}")
    print(f"Predicted: {len(valid)} | SKIP: {len(out)-len(valid)}")
    if len(valid):
        print("Prediction distribution:", valid["prediction"].value_counts().to_dict())
        print("Actual distribution:", valid["actual"].value_counts().to_dict())
        print("Score range:", f"{valid['blue_score'].min():.6f} -> {valid['blue_score'].max():.6f}")
    print("All scored rows (basket, actual, prediction, BLUE score):")
    print(out.loc[out["blue_score"].notna(), ["basket_id", "actual", "prediction", "blue_score"]].to_string(index=False))
    if len(valid):
        print(f"Accuracy on issued predictions: {valid['correct'].mean():.1%} ({int(valid['correct'].sum())}/{len(valid)})")
        print(f"BLUE precision: {(valid.loc[valid.prediction=='BLUE','actual']=='BLUE').mean() if (valid.prediction=='BLUE').any() else float('nan'):.1%}")
        print(f"RED precision: {(valid.loc[valid.prediction=='RED','actual']=='RED').mean() if (valid.prediction=='RED').any() else float('nan'):.1%}")
        print("Actual labels:", valid["actual"].value_counts(dropna=False).to_dict())
        print("Prediction labels:", valid["prediction"].value_counts(dropna=False).to_dict())
        print("Confusion matrix [actual BLUE, RED] x [predicted BLUE, RED]:")
        if valid["actual"].isin(["BLUE", "RED"]).any():
            print(confusion_matrix(valid["actual"], valid["prediction"], labels=["BLUE","RED"]))
            print(classification_report(valid["actual"], valid["prediction"], labels=["BLUE","RED"], zero_division=0))
        else:
            print("ERROR: replay outcome labels are not BLUE/RED; inspect source basket_outcome values.")
    print("SKIP reasons:")
    print(out.loc[out.prediction=="SKIP","reason"].value_counts().to_string())

if __name__ == "__main__":
    main()
