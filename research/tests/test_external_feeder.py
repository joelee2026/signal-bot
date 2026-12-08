import unittest
import pandas as pd

from external_feeder import load_feeder, align_feeder


class ExternalFeederTests(unittest.TestCase):
    def test_asof_join_never_uses_future_data_and_rejects_stale(self):
        decisions = pd.DataFrame({
            "decision_dt": ["2026-06-01T11:50:00Z", "2026-06-01T11:55:00Z"]
        })
        feeder = pd.DataFrame({
            "source_timestamp": pd.to_datetime([
                "2026-06-01T11:49:00Z", "2026-06-01T11:51:00Z"
            ], utc=True),
            "ext_gc_delta": [10.0, 99.0]
        })
        result = align_feeder(decisions, feeder, max_age_seconds=120)
        self.assertEqual(result.loc[0, "ext_gc_delta"], 10.0)
        self.assertFalse(bool(result.loc[1, "ext_feeder_available"]))

    def test_loader_prefixes_known_fields_and_ignores_unknown(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gc.csv"
            pd.DataFrame({
                "time": ["2026-06-01T11:50:00Z"],
                "trade_volume": [123.0],
                "delta": [15.0],
                "unverified_signal": [999.0]
            }).to_csv(path, index=False)
            result = load_feeder(path, "gc")
        self.assertIn("ext_gc_trade_volume", result.columns)
        self.assertIn("ext_gc_delta", result.columns)
        self.assertNotIn("unverified_signal", result.columns)


if __name__ == "__main__":
    unittest.main()
