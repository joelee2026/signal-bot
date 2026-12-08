import unittest
import numpy as np
import pandas as pd
from goldhunter_alert import make_snapshot, alert_key, format_alert

class GoldHunterAlertTests(unittest.TestCase):
    def flow(self):
        t = pd.date_range("2026-12-08 09:00", periods=110, freq="min")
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

    def test_last_completed_m1_bar(self):
        x, decision, reason = make_snapshot(self.flow(), self.basket())
        self.assertIsNone(reason)
        self.assertEqual(decision, pd.Timestamp("2026-12-08 10:05"))
        self.assertEqual(x.shape, (1, 25))

    def test_closed_basket_skipped(self):
        x, _, reason = make_snapshot(self.flow(), self.basket(is_open=False))
        self.assertIsNone(x)
        self.assertEqual(reason, "basket_not_open")

    def test_idempotency_key(self):
        t = pd.Timestamp("2026-12-08 10:05")
        self.assertEqual(alert_key("GH-1", t), alert_key("GH-1", t))
        self.assertNotEqual(alert_key("GH-1", t), alert_key("GH-2", t))

    def test_message_disclaims_probability_and_90_percent(self):
        msg = format_alert(self.basket(), pd.Timestamp("2026-12-08 10:05"), .71)
        self.assertIn("not calibrated", msg)
        self.assertIn("not a 90% signal", msg)

if __name__ == "__main__":
    unittest.main()
