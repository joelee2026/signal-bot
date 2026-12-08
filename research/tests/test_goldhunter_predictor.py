import unittest
import numpy as np
import pandas as pd

from goldhunter_predictor import build_dataset, calculate_features, wilson_interval


class GoldHunterPredictorTests(unittest.TestCase):
    def synthetic_flow(self):
        times = pd.date_range("2026-06-01 11:00:00", periods=100, freq="min")
        close = 2300 + np.arange(100) * 0.15 + np.sin(np.arange(100) / 3) * 0.2
        return pd.DataFrame({
            "time": times.strftime("%Y.%m.%d %H:%M"),
            "open": close - 0.05,
            "high": close + 0.2,
            "low": close - 0.2,
            "close": close,
            "ticks": np.full(100, 100),
            "upticks": np.full(100, 55),
            "downticks": np.full(100, 45),
            "buyflag": np.full(100, 100),
            "sellflag": np.full(100, 100),
            "avg_spread": np.full(100, 0.30),
        })

    def synthetic_basket(self, outcome="MASTER_WIN", direction="buy"):
        return pd.DataFrame([{
            "basket_id": 1,
            "L1_open_time": "2026-06-01 11:50:00",
            "first_grid_time": "2026-06-01 11:55:00",
            "direction": direction,
            "basket_outcome": outcome,
            "basket_duration_min": 20.0,
        }])

    def test_zero_minute_entry_uses_only_previous_completed_bar(self):
        dataset = build_dataset(self.synthetic_flow(), self.synthetic_basket(), minutes=0)
        self.assertEqual(len(dataset), 1)
        self.assertEqual(dataset.iloc[0]["decision_dt"], pd.Timestamp("2026-06-01 11:50:00"))
        self.assertEqual(dataset.iloc[0]["feature_dt"], pd.Timestamp("2026-06-01 11:49:00"))
        self.assertEqual(dataset.iloc[0]["event_time_column"], "L1_open_time")

    def test_completed_minute_bar_is_used(self):
        dataset = build_dataset(self.synthetic_flow(), self.synthetic_basket(), minutes=5)
        self.assertEqual(len(dataset), 1)
        # Decision is 11:55; the 11:54 candle is the last fully closed candle.
        self.assertEqual(dataset.iloc[0]["decision_dt"], pd.Timestamp("2026-06-01 11:55:00"))
        self.assertEqual(dataset.iloc[0]["feature_dt"], pd.Timestamp("2026-06-01 11:54:00"))

    def test_outcome_and_direction_are_aligned(self):
        win = build_dataset(self.synthetic_flow(), self.synthetic_basket("MASTER_WIN"), minutes=5)
        loss = build_dataset(self.synthetic_flow(), self.synthetic_basket("MASTER_LOSS"), minutes=5)
        self.assertEqual(int(win.iloc[0]["y"]), 1)
        self.assertEqual(int(loss.iloc[0]["y"]), 0)

    def test_er_feature_exists_and_is_bounded(self):
        features = calculate_features(self.synthetic_flow())
        values = features["er35"].dropna()
        self.assertTrue(len(values) > 0)
        self.assertTrue(((values >= 0) & (values <= 1)).all())

    def test_basket_closed_before_decision_is_excluded(self):
        early = self.synthetic_basket()
        early.loc[0, "basket_id"] = 1
        early.loc[0, "basket_duration_min"] = 2.0
        still_open = self.synthetic_basket()
        still_open.loc[0, "basket_id"] = 2
        still_open.loc[0, "basket_duration_min"] = 20.0
        baskets = pd.concat([early, still_open], ignore_index=True)
        dataset = build_dataset(self.synthetic_flow(), baskets, minutes=5)
        self.assertEqual(dataset["basket_id"].tolist(), [2])

    def test_missing_outcome_is_rejected(self):
        baskets = self.synthetic_basket()
        baskets.loc[0, "basket_outcome"] = None
        with self.assertRaises(ValueError):
            build_dataset(self.synthetic_flow(), baskets, minutes=5)

    def test_wilson_interval(self):
        low, high = wilson_interval(66, 100)
        self.assertLessEqual(low, 0.66)
        self.assertGreaterEqual(high, 0.66)

    def test_first_grid_event_timestamp_is_used(self):
        dataset = build_dataset(
            self.synthetic_flow(), self.synthetic_basket(),
            minutes=0, event_time_column="first_grid_time"
        )
        self.assertEqual(len(dataset), 1)
        self.assertEqual(dataset.iloc[0]["open_dt"], pd.Timestamp("2026-06-01 11:55:00"))
        self.assertEqual(dataset.iloc[0]["decision_dt"], pd.Timestamp("2026-06-01 11:55:00"))
        self.assertEqual(dataset.iloc[0]["feature_dt"], pd.Timestamp("2026-06-01 11:54:00"))
        self.assertEqual(dataset.iloc[0]["event_time_column"], "first_grid_time")

    def test_candle_tick_and_spread_proxy_features_exist(self):
        features = calculate_features(self.synthetic_flow())
        for column in ["candle_body_pct", "close_location", "wick_rejection", "ticks_burst5", "spread_relative"]:
            self.assertIn(column, features.columns)
        self.assertTrue(features["close_location"].dropna().between(-1, 1).all())

if __name__ == "__main__":
    unittest.main()
