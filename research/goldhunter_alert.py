#!/usr/bin/env python3
"""Five-minute GoldHunter Telegram research alert runner; no trade execution."""
from __future__ import annotations
import argparse, hashlib, json, os, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import numpy as np
import joblib
import pandas as pd
from goldhunter_predictor import FEATURES, calculate_features

DIRECTIONAL = [
    "ret5", "ret10", "ret15", "ret30", "ema9_slope5", "ema20_slope5",
    "ema50_slope5", "ema20_50_gap", "fudge_line_gap", "fudge_slope", "candle_body_pct", "close_location", "wick_rejection",
]
NON_DIRECTIONAL = [
    "er5", "er10", "er15", "er30", "er35", "atr14_pct", "range5_pct",
    "range15_pct", "range30_pct", "ticks5_log", "ticks15_log", "ticks_burst5", "ticks_burst15", "imbalance5", "imbalance15", "spread5", "spread_change5", "spread_relative", "spread_z20",
]


def read_baskets(path, max_snapshot_age_seconds=90, now=None):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "generated_at" not in raw or "baskets" not in raw:
        raise ValueError("Open-baskets JSON must contain generated_at and baskets.")
    generated = pd.Timestamp(raw["generated_at"])
    if generated.tzinfo is not None:
        raise ValueError("generated_at must use the same timezone-naive broker clock as the M1 CSV.")
    current = pd.Timestamp.now() if now is None else pd.Timestamp(now)
    if current.tzinfo is not None:
        raise ValueError("Runner clock must use the same timezone-naive broker clock as MT5 exports.")
    age_seconds = (current - generated).total_seconds()
    if age_seconds < -5 or age_seconds > max_snapshot_age_seconds:
        raise ValueError(f"Open-baskets snapshot is stale or future-dated ({age_seconds:.1f}s old).")
    rows = raw["baskets"]
    if not isinstance(rows, list):
        raise ValueError("Open-baskets 'baskets' field must be a list.")
    return rows


def make_snapshot_from_features(f, basket, decision_minutes=5, max_lateness_minutes=2, now=None, max_flow_lag_seconds=120):
    required = {"basket_id", "direction", "L1_open_time", "is_open"}
    missing = required.difference(basket)
    if missing:
        raise ValueError(f"Basket fields missing: {sorted(missing)}")
    if basket["is_open"] is not True:
        return None, None, "basket_not_open"
    direction = str(basket["direction"]).strip().lower()
    if direction not in ("buy", "sell"):
        raise ValueError("Basket direction must be buy or sell.")
    entry = pd.Timestamp(basket["L1_open_time"])
    if entry.tzinfo is not None:
        raise ValueError("Use timezone-naive timestamps in the same broker timezone for the basket JSON and M1 CSV.")
    decision = entry + pd.Timedelta(minutes=decision_minutes)
    current = pd.Timestamp.now() if now is None else pd.Timestamp(now)
    if current.tzinfo is not None:
        raise ValueError("Runner clock must use the same timezone-naive broker clock as MT5 exports.")
    if current < decision:
        return None, decision, "decision_time_not_reached"
    lateness = current - decision
    if lateness > pd.Timedelta(minutes=max_lateness_minutes):
        return None, decision, "decision_window_expired"
    latest_bar_open = f.iloc[-1]["dt"]
    if (current - latest_bar_open).total_seconds() > max_flow_lag_seconds:
        return None, decision, "flow_csv_stale"
    times = f["dt"].to_numpy()
    # M1 timestamps denote candle OPEN. A bar is only closed after the
    # next minute begins. Never use the bar currently forming.
    last_closed_open = current.floor("min") - pd.Timedelta(minutes=1)
    decision_cutoff = decision - pd.Timedelta(minutes=1)
    cutoff = min(last_closed_open, decision_cutoff)
    j = np.searchsorted(times, np.datetime64(cutoff), side="right") - 1
    if j < 0:
        return None, decision, "insufficient_history"
    candle = f.iloc[j]
    if candle["dt"] > cutoff:
        return None, decision, "unfinished_bar"
    age = decision - (candle["dt"] + pd.Timedelta(minutes=1))
    if age < pd.Timedelta(0) or age > pd.Timedelta(minutes=2):
        return None, decision, "stale_or_missing_m1_data"
    sign = 1 if direction == "buy" else -1
    row = {}
    for name in DIRECTIONAL:
        row[name + "_aligned"] = float(candle[name]) * sign
    for name in NON_DIRECTIONAL:
        row[name] = float(candle[name])
    x = pd.DataFrame([row], columns=FEATURES)
    if x.isna().any(axis=None):
        return None, decision, "feature_warmup_or_missing_value"
    return x, decision, None


def make_snapshot(flow, basket, decision_minutes=5, max_lateness_minutes=2, now=None, max_flow_lag_seconds=120):
    """Convenience wrapper for tests and one-off use."""
    features = calculate_features(flow)
    return make_snapshot_from_features(features, basket, decision_minutes, max_lateness_minutes, now, max_flow_lag_seconds)


def alert_key(basket_id, decision):
    raw = f"{basket_id}|{decision.isoformat()}|checkpoint".encode()
    return hashlib.sha256(raw).hexdigest()


def classify_score(blue_score, blue_threshold=0.5, red_threshold=0.5):
    """Return BLUE, RED, or SKIP using fixed thresholds set before evaluation."""
    if not (0.0 <= red_threshold <= 1.0 and 0.0 <= blue_threshold <= 1.0):
        raise ValueError("BLUE/RED thresholds must be between 0 and 1.")
    if red_threshold > blue_threshold:
        raise ValueError("RED threshold cannot exceed BLUE threshold.")
    if blue_score >= blue_threshold:
        return "BLUE"
    if blue_score <= red_threshold:
        return "RED"
    return "SKIP"


def format_alert(basket, decision, blue_score, blue_threshold=0.5, red_threshold=0.5, checkpoint=5):
    classification = classify_score(blue_score, blue_threshold, red_threshold)
    label = {"BLUE": "BLUE WATCH", "RED": "RED WATCH", "SKIP": "NO TRADE SIGNAL / SKIP"}[classification]
    return (
        f"GoldHunter {label}\nPredicted master outcome: {classification}\nBasket: {basket['basket_id']}\n"
        f"Master direction: {str(basket['direction']).upper()}\n"
        f"Checkpoint: L1 + {checkpoint} minute(s)\n"
        f"Decision time: {decision:%Y-%m-%d %H:%M:%S}\n"
        f"Raw BLUE ranking score: {blue_score:.4f}\n"
        f"RED threshold: {red_threshold:.4f} | BLUE threshold: {blue_threshold:.4f}\n\n"
        "Research alert only. Score is not calibrated probability and is not a 90% signal; it is not validated. "
        "No order is placed or recommended."
    )


def send_telegram(message, token, chat_id):
    if not token or not chat_id:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in the local environment.")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = json.dumps({"chat_id": chat_id, "text": message, "disable_web_page_preview": True}).encode()
    req = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=15) as response:
            result = json.loads(response.read().decode())
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"Telegram request failed: {exc}") from exc
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram rejected the alert."))


def load_state(path):
    p = Path(path)
    return set(json.loads(p.read_text()).get("sent", [])) if p.exists() else set()


def save_state(path, sent):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps({"sent": sorted(sent)}, indent=2))
    tmp.replace(p)



def validate_model_metadata(metadata, decision_minutes, event_time_column):
    """Fail closed when a model is used at the wrong forecast checkpoint."""
    required = {"decision_minutes", "event_time_column", "features", "status"}
    missing = required.difference(metadata)
    if missing:
        raise ValueError(f"Model metadata missing required fields: {sorted(missing)}; retrain with the current pipeline.")
    if int(metadata["decision_minutes"]) != int(decision_minutes):
        raise ValueError(
            f"Checkpoint mismatch: model was trained for L1+{metadata['decision_minutes']}m, "
            f"but runner requested L1+{decision_minutes}m."
        )
    if metadata["event_time_column"] != event_time_column:
        raise ValueError(
            f"Event timestamp mismatch: model uses {metadata['event_time_column']}, "
            f"runner requested {event_time_column}."
        )
    if metadata["features"] != FEATURES:
        raise ValueError("Model feature schema does not match this alert runner; retrain the model.")
    if metadata["status"] != "EXPERIMENTAL_RESEARCH_ONLY":
        raise ValueError("Model metadata status is not approved for this research runner.")


def load_checked_model(model_path, metadata_path, decision_minutes, event_time_column):
    metadata = json.loads(Path(metadata_path).read_text(encoding="utf-8"))
    validate_model_metadata(metadata, decision_minutes, event_time_column)
    return joblib.load(model_path)



def write_mt5_signal_file(path, basket, decision, score, classification,
                           red_threshold, blue_threshold, checkpoint, model_name):
    """Atomically publish the latest signal for the MT5 bridge in MQL5/Files."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    signal_id = alert_key(basket["basket_id"], decision)
    fields = {
        "id": signal_id,
        "symbol": basket.get("symbol", "XAUUSD"),
        "basket_id": basket["basket_id"],
        "direction": str(basket["direction"]).upper(),
        "checkpoint": str(int(checkpoint)),
        "signal": classification,
        "blue_score": f"{score:.8f}",
        "red_threshold": f"{red_threshold:.8f}",
        "blue_threshold": f"{blue_threshold:.8f}",
        "decision_time": decision.strftime("%Y-%m-%d %H:%M:%S"),
        "model": model_name,
        "status": "EXPERIMENTAL_RESEARCH_ONLY",
    }
    payload = "\n".join(f"{key}={value}" for key, value in fields.items()) + "\n"
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(payload, encoding="ascii")
    tmp.replace(p)



class FlowFeatureCache:
    """Keep the expensive feature matrix in memory; recompute only when the CSV changes."""
    def __init__(self):
        self._signature = None
        self._features = None

    def get(self, path):
        p = Path(path)
        stat = p.stat()
        signature = (stat.st_mtime_ns, stat.st_size)
        if signature != self._signature:
            # Parse and calculate once per file update, not on every polling cycle.
            raw = pd.read_csv(p)
            self._features = calculate_features(raw)
            self._signature = signature
        if self._features is None or self._features.empty:
            raise ValueError("M1 flow file contains no usable candles.")
        return self._features


def run_once(args, model=None, feature_cache=None):
    feature_cache = feature_cache or FlowFeatureCache()
    features = feature_cache.get(args.flow)
    current = pd.Timestamp.now()
    baskets = read_baskets(args.open_baskets, now=current)
    if model is None:
        model = load_checked_model(args.model, args.metadata, args.decision_minutes, args.event_time_column)
    sent, new_count = load_state(args.sent_state), 0
    for basket in baskets:
        snapshot, decision, reason = make_snapshot_from_features(
            features, basket, args.decision_minutes, args.max_lateness_minutes, current, args.max_flow_lag_seconds
        )
        if reason:
            print(f"[SKIP] {basket.get('basket_id', '?')}: {reason}")
            continue
        key = alert_key(basket["basket_id"], decision)
        if key in sent:
            continue
        score = float(model.predict_proba(snapshot[FEATURES])[:, 1][0])
        classification = classify_score(score, args.blue_threshold, args.red_threshold)
        if classification == "SKIP" and not args.alert_skips:
            print(f"[SKIP] {basket['basket_id']}: score {score:.4f} is between thresholds.")
            sent.add(key)
            save_state(args.sent_state, sent)
            continue
        message = format_alert(
            basket, decision, score, args.blue_threshold, args.red_threshold, args.decision_minutes
        )
        print(message, "\n" + "-" * 40)
        if args.dry_run:
            # Dry-run previews must not publish files or mark alerts as delivered.
            new_count += 1
            continue
        delivered = False
        if args.mt5_signal_file:
            write_mt5_signal_file(
                args.mt5_signal_file, basket, decision, score, classification,
                args.red_threshold, args.blue_threshold, args.decision_minutes,
                Path(args.model).name
            )
            delivered = True
        token, chat_id = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
        if token or chat_id:
            send_telegram(message, token, chat_id)
            delivered = True
        if not delivered:
            raise RuntimeError("No alert destination configured. Set --mt5-signal-file or both Telegram environment variables.")
        sent.add(key)
        # Persist after each successful destination write/send so a later failure cannot replay it.
        save_state(args.sent_state, sent)
        new_count += 1
    return new_count


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--flow", required=True, help="Live append-only M1 flow CSV")
    p.add_argument("--open-baskets", required=True, help="Current open baskets JSON export")
    p.add_argument("--model", required=True, help="Local model from train_alert_model.py")
    p.add_argument("--metadata", help="Matching model metadata JSON; defaults to model filename with .metadata.json suffix")
    p.add_argument("--event-time-column", default="L1_open_time", help="Must match the timestamp used to train the model")
    p.add_argument("--sent-state", default="goldhunter_alert_state.json")
    p.add_argument("--decision-minutes", type=int, default=5)
    p.add_argument("--blue-threshold", type=float, default=0.5,
                   help="Frozen BLUE cutoff selected on training data only.")
    p.add_argument("--red-threshold", type=float, default=0.5,
                   help="Frozen RED cutoff selected on training data only.")
    p.add_argument("--alert-skips", action="store_true",
                   help="Also send Telegram messages for scores in the SKIP band.")
    p.add_argument("--mt5-signal-file",
                   help="Optional local path to the MT5 Common\\Files or terminal MQL5/Files signal bridge file.")
    p.add_argument("--poll-seconds", type=float, default=1.0)
    p.add_argument("--max-lateness-minutes", type=int, default=2,
                   help="Reject a decision if M1 data has advanced this far beyond its five-minute checkpoint")
    p.add_argument("--max-flow-lag-seconds", type=int, default=120,
                   help="Reject an M1 CSV whose newest row timestamp is this old")
    p.add_argument("--once", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    if args.metadata is None:
        args.metadata = str(Path(args.model).with_suffix(".metadata.json"))
    if (args.decision_minutes < 0 or args.poll_seconds < 0.2 or args.max_lateness_minutes < 0
            or args.max_flow_lag_seconds < 1 or not (0 <= args.red_threshold <= args.blue_threshold <= 1)):
        raise SystemExit("Require decision-minutes >= 0, poll-seconds >= 0.2 and max-flow-lag > 0, max-lateness >= 0, and 0 <= RED threshold <= BLUE threshold <= 1.")
    print("GoldHunter research alert running; no orders will be placed.")
    model = load_checked_model(args.model, args.metadata, args.decision_minutes, args.event_time_column)
    feature_cache = FlowFeatureCache()
    while True:
        try:
            count = run_once(args, model=model, feature_cache=feature_cache)
            if count:
                print(f"[ALERT] {count} new basket(s)")
        except FileNotFoundError as exc:
            print(f"[WAIT] input not found: {exc}")
        except (ValueError, json.JSONDecodeError, pd.errors.ParserError, RuntimeError) as exc:
            print(f"[ERROR] {exc}")
        if args.once:
            break
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    main()
