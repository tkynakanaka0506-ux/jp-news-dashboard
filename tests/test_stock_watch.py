"""株ダッシュボードが止まったことを知らせる判断のテスト。

実測(2026-12-27): 株の更新は12/16から11日間止まっていたが、画面を開くまで誰も気づけなかった。
"""
import re
import unittest
from datetime import datetime
from pathlib import Path

from newssite.stock_watch import decide, updated_at

ROOT = Path(__file__).resolve().parent.parent


def at(text):
    return datetime.fromisoformat(text + "+09:00")


class StockWatchTest(unittest.TestCase):
    def test_tells_when_nothing_arrived_by_nine_pm_on_a_weekday(self):
        old = at("2026-12-25T15:50:00")
        self.assertEqual(decide(at("2026-12-28T21:00:30"), old), "open")
        self.assertEqual(decide(at("2026-12-28T12:00:30"), old), "none")
        self.assertEqual(decide(at("2026-12-28T20:30:00"), old), "none")
        self.assertEqual(decide(at("2026-12-28T21:00:30"), at("2026-12-28T09:10:00")), "none")

    def test_yesterdays_data_arriving_after_midnight_is_not_todays(self):
        self.assertEqual(decide(at("2026-12-29T21:00:30"), at("2026-12-29T00:40:00")), "open")

    def test_stays_quiet_on_weekends_and_new_year(self):
        for now in ("2026-12-27T21:30:00", "2026-12-31T21:30:00", "2027-01-01T21:30:00"):
            self.assertEqual(decide(at(now), at("2026-12-16T21:16:59")), "none", now)

    def test_one_notice_until_the_update_returns(self):
        notice = at("2026-12-28T12:00:40")
        self.assertEqual(decide(at("2026-12-29T13:00:00"), at("2026-12-25T15:50:00"), notice), "none")
        self.assertEqual(decide(at("2026-12-28T18:30:00"), at("2026-12-28T18:10:00"), notice), "close")

    def test_reads_the_time_on_the_page_and_never_guesses(self):
        self.assertEqual(updated_at("  更新 2026/12/16 21:16:59 ·"), at("2026-12-16T21:16:59"))
        self.assertEqual(updated_at("更新 2026/1/5 9:05:01 ·"), at("2026-01-05T09:05:01"))
        with self.assertRaises(ValueError):
            updated_at("<html>404</html>")

    def test_workflow_cannot_touch_files_and_separates_permissions(self):
        yml = (ROOT / ".github/workflows/timer.yml").read_text(encoding="utf-8")
        self.assertNotIn("contents: write", yml)
        check, stock = yml.split("\n  stock:\n")
        self.assertIn("actions: write", check)
        self.assertNotIn("issues: write", check)
        self.assertIn("issues: write", stock)
        self.assertNotIn("actions: write", stock)
        self.assertIn("github-actions[bot]", stock)   # 他の人が同じ題のIssueを作っても取り違えない
        self.assertIsNone(re.search(r"run: \|(?:\n {10}.*)*\$\{\{", stock))  # 値はenvで渡す


if __name__ == "__main__":
    unittest.main()
