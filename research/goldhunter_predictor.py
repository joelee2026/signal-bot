#!/usr/bin/env python3
"""
GoldHunter BLUE/RED predictor research pipeline.

Research-only: no trade execution.
Features are formed from completed M1 bars at or before the five-minute
decision point. Month-by-month walk-forward evaluation is used.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.metrics import roc_auc_score, average_precision_score

FEATURES = [
    "ret5_aligned", "ret10_aligned", "ret15_aligned", "ret30_aligned",
    "ema9_slope5_aligned", "ema20_slope5_aligned", "ema50_slope5_aligned",
    "ema20_50_gap_aligned", "er5", "er10", "er15", "er30", "er35",
    "fudge_line_gap_aligned", "fudge_slope_aligned", "atr14_pct",
    "range5_pct", "range15_pct", "range30_pct", "ticks5_log",
    "ticks15_log", "ticks_burst5", "ticks_burst15", "imbalance5", "imbalance15", "spread5", "spread_change5", "spread_relative", "spread_z20", "candle_body_pct_aligned", "close_location_aligned", "wick_rejection_aligned"
]

def wilson_interval(successes: int, total: int, z: float = 1.959963984540054):
    if total <= 0:
        return (np.nan, np.nan)
    p = successes / total
    den = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / den
    half = z * np.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def calculate_features(raw: pd.DataFrame) -> pd.DataFrame:
    f = raw.copy()
    f["dt"] = pd.to_datetime(f["time"], format="mixed", errors="coerce")
    f = f.dropna(subset=["dt", "open", "high", "low", "close"])
    f = f.sort_values("dt").drop_duplicates("dt", keep="last").reset_index(drop=True)
    c = f["close"].astype(float)

    for n in (5, 10, 15, 30, 35):
        f[f"ret{n}"] = c.pct_change(n)
        path = c.diff().abs().rolling(n).sum()
        f[f"er{n}"] = (c - c.shift(n)).abs() / path.replace(0, np.nan)
        f[f"range{n}_pct"] = (f["high"].rolling(n).max() - f["low"].rolling(n).min()) / c

    ema = {}
    for span in (9, 20, 50):
        ema[span] = c.ewm(span=span, adjust=False).mean()
        f[f"ema{span}_slope5"] = (ema[span] - ema[span].shift(5)) / c
    f["ema20_50_gap"] = (ema[20] - ema[50]) / c

    # Fudge-inspired ER-adaptive filter, calculated causally.
    # ER=abs(net displacement)/sum(abs(one-bar changes)); alpha=ER**2.
    # TrendPrice follows the source formula Close + (Close - bar midpoint).
    er = f["er35"].fillna(0).clip(0, 1)
    alpha = er.pow(2.0).to_numpy()
    trend_price = (c + (c - (f["high"] + f["low"]) / 2.0)).to_numpy()
    filt = np.full(len(f), np.nan)
    state = np.full(len(f), np.nan)
    slopes = np.zeros(len(f))
    for i in range(len(f)):
        if i == 0:
            state[i] = trend_price[i]
            filt[i] = state[i]
            continue
        a = float(alpha[i])
        state[i] = state[i - 1] + a * (trend_price[i] - state[i - 1])
        slopes[i] = state[i - 1] - state[i - 2] if i >= 2 else 0.0
        smoothed = slopes[max(0, i - 2):i + 1].mean()
        gain = -0.125 + 1.125 / (1.0 + a / 0.125)
        filt[i] = state[i] + gain * smoothed
    f["fudge_line_gap"] = (filt - c.to_numpy()) / c.to_numpy()
    f["fudge_slope"] = pd.Series(filt).diff(5).to_numpy() / c.to_numpy()

    prev = c.shift(1)
    true_range = pd.concat([
        f["high"] - f["low"], (f["high"] - prev).abs(), (f["low"] - prev).abs()
    ], axis=1).max(axis=1)
    f["atr14_pct"] = true_range.rolling(14).mean() / c
    candle_range = (f["high"] - f["low"]).replace(0, np.nan)
    body = f["close"] - f["open"]
    upper_wick = f["high"] - f[["open", "close"]].max(axis=1)
    lower_wick = f[["open", "close"]].min(axis=1) - f["low"]
    f["candle_body_pct"] = body / c
    f["close_location"] = ((f["close"] - f["low"]) / candle_range) * 2 - 1
    f["wick_rejection"] = (lower_wick - upper_wick) / candle_range
    ticks = pd.to_numeric(f["ticks"], errors="coerce").clip(lower=0)
    f["ticks5_log"] = np.log1p(ticks.rolling(5).sum())
    f["ticks15_log"] = np.log1p(ticks.rolling(15).sum())
    baseline_ticks = ticks.rolling(30, min_periods=15).mean()
    f["ticks_burst5"] = ticks.rolling(5).mean() / baseline_ticks.replace(0, np.nan)
    f["ticks_burst15"] = ticks.rolling(15).mean() / baseline_ticks.replace(0, np.nan)
    denom = (f["upticks"] + f["downticks"]).replace(0, np.nan)
    imbalance = (f["upticks"] - f["downticks"]) / denom
    f["imbalance5"] = imbalance.rolling(5).mean()
    f["imbalance15"] = imbalance.rolling(15).mean()
    spread = pd.to_numeric(f["avg_spread"], errors="coerce")
    f["spread5"] = spread.rolling(5).mean()
    spread_mean20 = spread.rolling(20, min_periods=10).mean()
    spread_std20 = spread.rolling(20, min_periods=10).std().replace(0, np.nan)
    f["spread_change5"] = f["spread5"] - spread.rolling(30).mean()
    f["spread_relative"] = f["spread5"] / spread_mean20.replace(0, np.nan)
    f["spread_z20"] = ((f["spread5"] - spread_mean20) / spread_std20).fillna(0.0)
    return f

def build_dataset(flow: pd.DataFrame, baskets: pd.DataFrame, minutes: int = 5, event_time_column: str = "L1_open_time") -> pd.DataFrame:
    f = calculate_features(flow)
    b = baskets.copy()
    b["open_dt"] = pd.to_datetime(b["L1_open_time"], errors="coerce")
    if event_time_column not in b.columns:
        raise ValueError(f"Missing event-time column: {event_time_column}")
    b["event_dt"] = pd.to_datetime(b[event_time_column], errors="coerce")
    b = b.dropna(subset=["open_dt", "event_dt"])
    if b["basket_outcome"].isna().any():
        raise ValueError("Missing basket_outcome labels; cannot train on incomplete labels.")
    if b["direction"].isna().any():
        raise ValueError("Missing basket direction; cannot orient directional market features.")
    outcome_values = set(b["basket_outcome"].astype(str).unique())
    unexpected = outcome_values.difference({"MASTER_WIN", "MASTER_LOSS"})
    if unexpected:
        raise ValueError(f"Unexpected basket_outcome labels: {sorted(unexpected)}")
    directions = set(b["direction"].dropna().astype(str).str.lower().unique())
    if not directions.issubset({"buy", "sell"}):
        raise ValueError(f"Unexpected basket directions: {sorted(directions)}")
    b["y"] = (b["basket_outcome"].astype(str) == "MASTER_WIN").astype(int)
    if "basket_duration_min" in b:
        duration = pd.to_numeric(b["basket_duration_min"], errors="coerce")
        b["close_dt"] = b["open_dt"] + pd.to_timedelta(duration, unit="m")
    elif "L1_close_time" in b:
        b["close_dt"] = pd.to_datetime(b["L1_close_time"], errors="coerce")
    else:
        raise ValueError("Need basket_duration_min or L1_close_time to purge unresolved training labels.")
    if b["close_dt"].isna().any():
        raise ValueError("Missing basket outcome-resolution time; cannot safely purge training labels.")
    times = f["dt"].to_numpy()
    rows = []
    for r in b.itertuples(index=False):
        target = pd.Timestamp(r.event_dt + pd.Timedelta(minutes=minutes))
        # A prediction at minute five is meaningful only while the basket
        # remains open. This is sample eligibility, never a model feature.
        if r.close_dt <= target:
            continue
        # CSV M1 timestamps mark candle OPEN. Only use a candle after its
        # complete one-minute interval has ended at/before the decision.
        cutoff = target - pd.Timedelta(minutes=1)
        j = np.searchsorted(times, np.datetime64(cutoff), side="right") - 1
        if j < 0 or j >= len(f):
            continue
        candle = f.iloc[j]
        bar_age = target - (candle["dt"] + pd.Timedelta(minutes=1))
        if bar_age < pd.Timedelta(0) or bar_age > pd.Timedelta(minutes=2):
            continue
        direction = 1 if str(r.direction).lower() == "buy" else -1
        row = {
            "open_dt": r.event_dt, "basket_open_dt": r.open_dt,
            "close_dt": r.close_dt, "event_time_column": event_time_column,
            "month": r.event_dt.strftime("%Y-%m"),
            "basket_id": getattr(r, "basket_id", None), "feature_dt": candle["dt"],
            "decision_dt": target, "y": int(r.y)
        }
        directional = [
            "ret5", "ret10", "ret15", "ret30", "ema9_slope5",
            "ema20_slope5", "ema50_slope5", "ema20_50_gap",
            "fudge_line_gap", "fudge_slope", "candle_body_pct", "close_location", "wick_rejection"
        ]
        for name in directional:
            value = candle[name]
            row[name + "_aligned"] = float(value) * direction
        for name in [
            "er5", "er10", "er15", "er30", "er35", "atr14_pct",
            "range5_pct", "range15_pct", "range30_pct", "ticks5_log",
            "ticks15_log", "ticks_burst5", "ticks_burst15", "imbalance5", "imbalance15", "spread5", "spread_change5", "spread_relative", "spread_z20"
        ]:
            row[name] = float(candle[name])
        rows.append(row)
    ds = pd.DataFrame(rows).replace([np.inf, -np.inf], np.nan)
    return ds.dropna(subset=FEATURES + ["y"]).sort_values("open_dt").reset_index(drop=True)

def walk_forward(ds: pd.DataFrame, embargo_minutes: int = 5):
    months = sorted(ds["month"].unique())
    metrics, permutations, ablations, predictions = [], [], [], []
    groups = {
        "ema_and_fudge": [x for x in FEATURES if x.startswith("ema") or x.startswith("fudge")],
        "candle_structure": [x for x in FEATURES if x.startswith("candle_") or x.startswith("close_location") or x.startswith("wick_")],
        "price_momentum": [x for x in FEATURES if x.startswith("ret")],
        "efficiency_ratio": [x for x in FEATURES if x.startswith("er")],
        "tick_features": [x for x in FEATURES if x.startswith("ticks") or x.startswith("imbalance")],
        "spread_liquidity_proxies": [x for x in FEATURES if x.startswith("spread")],
        "volatility": [x for x in FEATURES if x.startswith("atr") or x.startswith("range")],
        "spread": [x for x in FEATURES if x.startswith("spread")]
    }
    ablation_specs = {
        "all_features": FEATURES,
        "without_ema_trend": [x for x in FEATURES if x not in groups["ema_and_fudge"]],
        "without_momentum": [x for x in FEATURES if x not in groups["price_momentum"]],
        "without_efficiency_ratio": [x for x in FEATURES if x not in groups["efficiency_ratio"]],
        "without_candle_structure": [x for x in FEATURES if x not in groups["candle_structure"]],
        "without_tick_features": [x for x in FEATURES if x not in groups["tick_features"]],
        "ema_fudge_only": groups["ema_and_fudge"],
        "momentum_only": groups["price_momentum"],
    }
    rng = np.random.default_rng(20261208)
    for month in months[1:]:
        test = ds[ds["month"] == month].copy()
        test_start = test["open_dt"].min()
        boundary = test_start - pd.Timedelta(minutes=embargo_minutes)
        # Only train on baskets whose outcome had already closed before this fold.
        train = ds[(ds["open_dt"] < test_start) & (ds["close_dt"] < boundary)].copy()
        if len(train) < 100 or test["y"].nunique() < 2:
            continue
        model = ExtraTreesClassifier(
            n_estimators=220, min_samples_leaf=15, max_features=0.8,
            class_weight="balanced", random_state=42, n_jobs=-1
        )
        model.fit(train[FEATURES], train["y"])
        p = model.predict_proba(test[FEATURES])[:, 1]
        auc = roc_auc_score(test["y"], p)
        threshold = np.quantile(p, 0.90)
        selected = test.loc[p >= threshold, "y"]
        metrics.append({
            "month": month, "train_n": len(train), "n": len(test), "baseline_BLUE": test["y"].mean(),
            "auc": auc, "top10_n": len(selected), "top10_BLUE": selected.mean(),
            "average_precision": average_precision_score(test["y"], p),
            "top10_wilson95_low": wilson_interval(int(selected.sum()), len(selected))[0],
            "top10_wilson95_high": wilson_interval(int(selected.sum()), len(selected))[1]
        })
        for idx, prob, actual in zip(test.index, p, test["y"]):
            predictions.append({"month": month, "source_index": int(idx),
                                "blue_ranking_score": float(prob), "actual_BLUE": int(actual)})
        for group, columns in groups.items():
            shuffled = test[FEATURES].copy()
            shuffled.loc[:, columns] = shuffled[columns].to_numpy()[rng.permutation(len(shuffled)), :]
            drop = auc - roc_auc_score(test["y"], model.predict_proba(shuffled)[:, 1])
            permutations.append({"month": month, "group": group, "auc_drop": drop})
        for name, columns in ablation_specs.items():
            ablation_model = ExtraTreesClassifier(
                n_estimators=80, min_samples_leaf=15, max_features=0.8,
                class_weight="balanced", random_state=42, n_jobs=-1
            )
            ablation_model.fit(train[columns], train["y"])
            ablation_score = ablation_model.predict_proba(test[columns])[:, 1]
            ablations.append({"month": month, "model": name, "feature_count": len(columns),
                              "auc": roc_auc_score(test["y"], ablation_score)})
    return (pd.DataFrame(metrics), pd.DataFrame(permutations),
            pd.DataFrame(ablations), pd.DataFrame(predictions))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--flow", required=True)
    parser.add_argument("--baskets", required=True)
    parser.add_argument("--out", default="goldhunter_results")
    parser.add_argument("--decision-minutes", type=int, default=5)
    parser.add_argument("--event-time-column", default="L1_open_time", help="Prediction event timestamp column, e.g. first_grid_time")
    parser.add_argument("--embargo-minutes", type=int, default=5)
    args = parser.parse_args()
    if args.decision_minutes < 0:
        raise SystemExit("--decision-minutes must be zero or greater.")
    flow = pd.read_csv(args.flow)
    baskets = pd.read_excel(args.baskets, sheet_name="baskets")
    dataset = build_dataset(flow, baskets, args.decision_minutes, args.event_time_column)
    metrics, permutations, ablations, predictions = walk_forward(dataset, args.embargo_minutes)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    dataset.to_csv(out / "features.csv", index=False)
    metrics.to_csv(out / "walkforward_metrics.csv", index=False)
    permutations.to_csv(out / "heldout_group_permutation.csv", index=False)
    ablations.to_csv(out / "feature_ablation.csv", index=False)
    predictions.to_csv(out / "oos_ranking_scores.csv", index=False)
    print(f"Rows after feature warmup: {len(dataset)}")
    print(metrics.to_string(index=False))
    if not permutations.empty:
        print("\\nHeld-out group permutation AUC drop:")
        print(permutations.groupby("group")["auc_drop"].agg(["mean", "median", "count"]).sort_values("mean", ascending=False))
    if not ablations.empty:
        print("\\nFeature ablation mean monthly AUC:")
        print(ablations.groupby("model")["auc"].mean().sort_values(ascending=False))

if __name__ == "__main__":
    main()
