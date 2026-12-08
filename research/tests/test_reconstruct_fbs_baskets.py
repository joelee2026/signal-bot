import unittest
import pandas as pd

from reconstruct_fbs_baskets import reconstruct


def positions():
    return pd.DataFrame([
        {"open_time": pd.Timestamp("2026-05-13 01:00:00"), "ticket": "101", "symbol": "XAUUSD",
         "direction": "buy", "volume": 0.02, "open_price": 4700.0,
         "close_time": pd.Timestamp("2026-05-13 01:10:00"), "close_price": 4705.0,
         "commission": 0.0, "swap": 0.0, "profit": 10.0},
        {"open_time": pd.Timestamp("2026-05-13 01:03:00"), "ticket": "102", "symbol": "XAUUSD",
         "direction": "buy", "volume": 0.02, "open_price": 4702.0,
         "close_time": pd.Timestamp("2026-05-13 01:10:00"), "close_price": 4705.0,
         "commission": 0.0, "swap": 0.0, "profit": -2.0},
        {"open_time": pd.Timestamp("2026-05-13 02:00:00"), "ticket": "103", "symbol": "XAUUSD",
         "direction": "sell", "volume": 0.02, "open_price": 4710.0,
         "close_time": pd.Timestamp("2026-05-13 02:05:00"), "close_price": 4705.0,
         "commission": 0.0, "swap": 0.0, "profit": 5.0},
    ])


def orders():
    return pd.DataFrame([
        {"order": "102", "comment": "grid_101"},
        {"order": "103", "comment": ""},
    ])


class ReconstructFbsBasketsTests(unittest.TestCase):
    def test_links_child_to_parent_and_aggregates_net_result(self):
        model, audit, standalone = reconstruct(positions(), orders())
        self.assertEqual(len(model), 1)
        row = model.iloc[0]
        self.assertEqual(row["basket_id"], "101")
        self.assertEqual(row["position_count"], 2)
        self.assertEqual(row["grid_count"], 1)
        self.assertEqual(row["net_profit"], 8.0)
        self.assertEqual(row["basket_outcome"], "MASTER_WIN")
        self.assertEqual(row["first_grid_time"], pd.Timestamp("2026-05-13 01:03:00"))
        self.assertEqual(len(audit), 1)
        self.assertEqual(standalone["ticket"].tolist(), ["103"])

    def test_direction_mismatch_fails_closed(self):
        p = positions()
        p.loc[p["ticket"] == "102", "direction"] = "sell"
        with self.assertRaisesRegex(ValueError, "inconsistent directions"):
            reconstruct(p, orders())

    def test_one_child_cannot_reference_two_parents(self):
        p = positions()
        o = pd.DataFrame([
            {"order": "102", "comment": "grid_101"},
            {"order": "102", "comment": "grid_103"},
        ])
        with self.assertRaisesRegex(ValueError, "multiple parents"):
            reconstruct(p, o)


if __name__ == "__main__":
    unittest.main()
