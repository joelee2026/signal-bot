import tempfile
import unittest
from pathlib import Path

from mt5_master_export_adapter import parse_snapshot


class MasterExportAdapterTests(unittest.TestCase):
    def write_csv(self, text):
        tmp = tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False)
        tmp.write(text)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink, missing_ok=True)
        return tmp.name

    def test_reconstructs_root_and_grid_child_from_comment_export(self):
        path = self.write_csv(
            "SNAPSHOT;1796751885;2;1796751885\n"
            "2200903951;9001;XAUUSD;1;0.02000000;3779.14000000;1982;1796751780;;0;0;2200903951\n"
            "2200904499;9002;XAUUSD;1;0.02000000;3780.79000000;1982;1796751786;grid_2200903951;1;2200903951;2200903951\n"
        )
        result = parse_snapshot(path)
        self.assertEqual(len(result["baskets"]), 1)
        basket = result["baskets"][0]
        self.assertEqual(basket["basket_id"], "2200903951")
        self.assertEqual(basket["direction"], "sell")
        self.assertEqual(basket["grid_tickets"], ["2200904499"])
        self.assertEqual(basket["grid_position_count"], 1)
        self.assertTrue(basket["is_open"])

    def test_fails_closed_if_grid_parent_is_missing(self):
        path = self.write_csv(
            "SNAPSHOT;1796751885;1;1796751885\n"
            "2200904499;9002;XAUUSD;1;0.02000000;3780.79000000;1982;1796751786;grid_2200903951;1;2200903951;2200903951\n"
        )
        with self.assertRaisesRegex(ValueError, "missing/non-root root 2200903951"):
            parse_snapshot(path)

    def test_rejects_snapshot_count_mismatch(self):
        path = self.write_csv("SNAPSHOT;1796751885;2;1796751885\n")
        with self.assertRaisesRegex(ValueError, "count mismatch"):
            parse_snapshot(path)


if __name__ == "__main__":
    unittest.main()
