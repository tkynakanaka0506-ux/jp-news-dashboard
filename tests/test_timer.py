"""外部タイマーの合図から、更新が必要なときだけ動かす判断のテスト。

実測(2026-12-25): GitHubのscheduleは1日24回の予定に対し5回しか動かず、補う見張り役も
パソコンの電源が切れていると動かなかった。
"""
import re
import unittest
from datetime import datetime
from pathlib import Path

from newssite.timer import decide

ROOT = Path(__file__).resolve().parent.parent


def at(text):
    return datetime.fromisoformat(text + "+09:00")


class TimerTest(unittest.TestCase):
    def _run(self, now, last, status="completed"):
        return decide(at(now), last + "+09:00", status)[:2]

    def test_every_30_minutes_while_the_market_is_open(self):
        self.assertEqual(self._run("2026-12-28T09:32:00", "2026-12-28T09:03:30"), (True, "morning"))
        self.assertEqual(self._run("2026-12-28T09:32:00", "2026-12-28T09:10:00"), (False, "morning"))

    def test_every_two_hours_at_night_weekends_and_new_year(self):
        for day in ("2026-12-28T20", "2026-12-27T10", "2026-12-31T10", "2027-01-01T10"):
            self.assertEqual(self._run(f"{day}:02:00", f"{day}:00:00")[0], False, day)
            hour = int(day[-2:]) - 2
            self.assertEqual(self._run(f"{day}:02:00", f"{day[:-2]}{hour:02d}:03:30"), (True, "evening"), day)

    def test_does_not_overlap_a_running_update(self):
        for status in ("queued", "in_progress"):
            self.assertFalse(self._run("2026-12-28T09:32:00", "2026-12-28T01:00:00", status)[0])

    def test_unreadable_time_is_treated_as_stopped(self):
        for value in (None, "", "壊れた値"):
            self.assertTrue(decide(at("2026-12-28T09:32:00"), value, "completed")[0])

    def test_workflow_only_starts_the_update(self):
        yml = (ROOT / ".github/workflows/timer.yml").read_text(encoding="utf-8")
        self.assertIn("contents: read", yml)          # 公開ファイルは書き換えない
        self.assertNotIn("secrets.", yml)
        self.assertNotRegex(yml, r"(?m)^\s*schedule:")
        self.assertTrue(re.search(r"actions/checkout@v[5-9]", yml))


if __name__ == "__main__":
    unittest.main()
