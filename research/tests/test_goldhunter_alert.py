import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import numpy as np
import pandas as pd

import goldhunter_alert as alert_module
from goldhunter_alert import (
    make_snapshot, alert_key, format_alert, read_baskets, validate_model_metadata, classify_score,
    write_mt5_signal_file, FlowFeatureCache
)
from goldhunter_predictor import FEATURES


class GoldHunterAlertTests(unittest.TestCase):
    def flow(self):
        # Last row is the currently forming 10:05 bar; at 10:05:30 the
        # completed 10:04 bar must be selected.
        t = pd.date_range("2026-12-08 09:00", periods=66, freq="min")
        c = 2300 + np.arange(len(t))*.1 + np.sin(np.arange(len(t))/4)*.2
        return pd.DataFrame({
            "time": t.strftime("%Y.%m.%d %H:%M"), "open": c-.05,
            "high": c+.2, "low": c-.2, "close": c, "ticks": 100,
            "upticks": 55, "downticks": 45, "buyflag": 100,
            "sellflag": 100, "avg_spread": .3,
        })

    def basket(self, **kw):
        b = {"basket_id":"GH-1","direction":"buy",
             "L1_open_time":"2026-12-08 10:00:00","is_open":True}
        b.update(kw)
        return b

    def test_last_fully_completed_m1_bar(self):
        x, decision, reason = make_snapshot(
            self.flow(), self.basket(), now=pd.Timestamp("2026-12-08 10:05:30")
        )
        self.assertIsNone(reason)
        self.assertEqual(decision, pd.Timestamp("2026-12-08 10:05"))
        self.assertEqual(x.shape[0], 1)

    def test_basket_already_closed_is_skipped(self):
        x, _, reason = make_snapshot(
            self.flow(), self.basket(is_open=False), now=pd.Timestamp("2026-12-08 10:05:30")
        )
        self.assertIsNone(x)
        self.assertEqual(reason, "basket_not_open")

    def test_decision_window_expires(self):
        x, _, reason = make_snapshot(
            self.flow(), self.basket(), now=pd.Timestamp("2026-12-08 10:08:00")
        )
        self.assertIsNone(x)
        self.assertEqual(reason, "decision_window_expired")

    def test_idempotency_key(self):
        t = pd.Timestamp("2026-12-08 10:05")
        self.assertEqual(alert_key("GH-1", t), alert_key("GH-1", t))
        self.assertNotEqual(alert_key("GH-1", t), alert_key("GH-2", t))

    def test_message_disclaims_probability_and_90_percent(self):
        msg = format_alert(self.basket(), pd.Timestamp("2026-12-08 10:05"), .71)
        self.assertIn("not calibrated", msg)
        self.assertIn("not a 90% signal", msg)

    def test_confidence_band_classification(self):
        self.assertEqual(classify_score(.80, .75, .25), "BLUE")
        self.assertEqual(classify_score(.20, .75, .25), "RED")
        self.assertEqual(classify_score(.50, .75, .25), "SKIP")

    def test_reject_overlapping_thresholds(self):
        with self.assertRaisesRegex(ValueError, "RED threshold cannot exceed BLUE threshold"):
            classify_score(.5, .4, .6)

    def test_skip_alert_mentions_checkpoint_and_thresholds(self):
        msg = format_alert(self.basket(), pd.Timestamp("2026-12-08 10:05"), .50,
                           blue_threshold=.75, red_threshold=.25, checkpoint=5)
        self.assertIn("NO TRADE SIGNAL / SKIP", msg)
        self.assertIn("L1 + 5 minute(s)", msg)
        self.assertIn("RED threshold: 0.2500", msg)

    def test_open_basket_snapshot_must_be_fresh(self):
        payload = {
            "generated_at": "2026-12-08 10:05:00",
            "baskets": [self.basket()]
        }
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "open_baskets.json"
            path.write_text(json.dumps(payload))
            rows = read_baskets(path, now=pd.Timestamp("2026-12-08 10:05:30"))
            self.assertEqual(rows[0]["basket_id"], "GH-1")
            with self.assertRaises(ValueError):
                read_baskets(path, now=pd.Timestamp("2026-12-08 10:10:00"))

    def test_model_metadata_rejects_wrong_checkpoint(self):
        metadata = {
            "decision_minutes": 5, "event_time_column": "L1_open_time",
            "features": FEATURES, "status": "EXPERIMENTAL_RESEARCH_ONLY"
        }
        with self.assertRaisesRegex(ValueError, "Checkpoint mismatch"):
            validate_model_metadata(metadata, 0, "L1_open_time")

    def test_model_metadata_rejects_wrong_event_timestamp(self):
        metadata = {
            "decision_minutes": 0, "event_time_column": "first_grid_time",
            "features": FEATURES, "status": "EXPERIMENTAL_RESEARCH_ONLY"
        }
        with self.assertRaisesRegex(ValueError, "Event timestamp mismatch"):
            validate_model_metadata(metadata, 0, "L1_open_time")

    def test_model_metadata_accepts_matching_checkpoint(self):
        metadata = {
            "decision_minutes": 0, "event_time_column": "L1_open_time",
            "features": FEATURES, "status": "EXPERIMENTAL_RESEARCH_ONLY"
        }
        validate_model_metadata(metadata, 0, "L1_open_time")

    def test_mt5_signal_file_is_written_atomically_with_expected_fields(self):
        basket = self.basket()
        decision = pd.Timestamp("2026-12-08 10:05")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "mt5" / "goldhunter_signal.txt"
            write_mt5_signal_file(path, basket, decision, .81, "BLUE", .25, .75, 5, "model.joblib")
            content = path.read_text(encoding="ascii")
            self.assertIn("signal=BLUE", content)
            self.assertIn("basket_id=GH-1", content)
            self.assertIn("checkpoint=5", content)
            self.assertIn("status=EXPERIMENTAL_RESEARCH_ONLY", content)
            self.assertFalse(path.with_suffix(".txt.tmp").exists())


    def test_flow_feature_cache_reuses_features_until_file_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "flow.csv"
            path.write_text("time,open,high,low,close,ticks,upticks,downticks,buyflag,sellflag,avg_spread\\n")
            cache = FlowFeatureCache()
            sentinel = pd.DataFrame({"dt": [pd.Timestamp("2026-12-08 10:00")]})
            with patch.object(alert_module, "calculate_features", return_value=sentinel) as calc:
                self.assertIs(cache.get(path), sentinel)
                self.assertIs(cache.get(path), sentinel)
                self.assertEqual(calc.call_count, 1)
                with path.open("a") as f:
                    f.write("2026.12.08 10:00,1,1,1,1,1,1,0,1,1,0.1\\n")
                self.assertIs(cache.get(path), sentinel)
                self.assertEqual(calc.call_count, 2)

    def test_zero_minute_checkpoint_uses_last_completed_bar(self):
        x, decision, reason = make_snapshot(
            self.flow(), self.basket(), decision_minutes=0,
            now=pd.Timestamp("2026-12-08 10:00:30")
        )
        self.assertIsNone(reason)
        self.assertEqual(decision, pd.Timestamp("2026-12-08 10:00"))
        self.assertEqual(x.shape, (1, len(FEATURES)))
        self.assertEqual(list(x.columns), FEATURES)


if __name__ == "__main__":
    unittest.main()
