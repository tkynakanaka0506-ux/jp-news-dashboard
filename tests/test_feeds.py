# -*- coding: utf-8 -*-
"""新着のRSS(disclosure/feeds.py)の検査。届いたRSSは後から直せないので、誤った内容を出さないことを確かめる。"""
import tempfile
import unittest
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

from disclosure import feeds, history


def item(doc_id, cat="holders", at="2026-12-25 10:00", detail=None, **extra):
    return {"id": doc_id, "cat": cat, "at": at, "title": "変更報告書", "filer": "A&B <投資>", "by": "E1", "fixed": False, "code": "1001",
            "company": "見本株式会社", "period": None, "detail": detail or {}, "state": "ok", **extra}


class FeedTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def build(self, items):
        return feeds.build(items, history.collect(items, self.folder / "none")[0], self.folder / "rss")

    def read(self, name):
        return ET.parse(self.folder / "rss" / f"{name}.xml").getroot().find("channel")

    def titles(self, name):
        return [e.text for e in self.read(name).findall("item/title")]

    def test_files_and_shape(self):
        self.build([item("S1", detail={"ratio": 6.2, "before": 5.1}), item("S2", "events", detail={"kind": "代表者の交代", "text": "交代"})])
        self.assertEqual({p.stem for p in (self.folder / "rss").iterdir()}, {"all", "holders", "buybacks", "events", "results", "1001"})
        self.assertEqual(len(self.titles("all")), 2)
        self.assertEqual(len(self.titles("1001")), 2)
        self.assertEqual(self.titles("holders"), ["大株主の動き｜見本株式会社（1001） A&B <投資> 5.10%→6.20%（+1.10）"])
        self.assertEqual(self.titles("results"), [])
        entry = self.read("holders").find("item")
        self.assertEqual(entry.find("guid").text, "edinet:S1")
        self.assertEqual(entry.find("guid").get("isPermaLink"), "false")
        self.assertTrue(entry.find("link").text.endswith("/radar/#c/1001/S1"))
        self.assertEqual(parsedate_to_datetime(entry.find("pubDate").text).isoformat(), "2026-12-25T10:00:00+09:00")
        # 説明文はHTMLとして読まれるので、名前の中の記号は二重に守る。出典も必ず付ける
        self.assertIn("A&amp;B &lt;投資&gt;", entry.find("description").text)
        self.assertIn("出典：EDINET", entry.find("description").text)

    def test_wait_is_left_out_until_read(self):
        self.build([item("S1", state="wait")])
        self.assertEqual(self.titles("all"), [])
        self.build([item("S1", detail={"ratio": 6.2})])
        self.assertEqual(self.titles("all"), ["大株主の動き｜見本株式会社（1001） A&B <投資> 6.20%（前回の記載なし）"])

    def test_withdrawn_shows_no_numbers_and_correction_says_so(self):
        gone = feeds.summary(item("S1", detail={"ratio": 8.63, "before": 4.4}, fixed=True, fix={"gone": True, "of": "2026-01-27"}))
        self.assertEqual(gone, "【取り下げ】2026年1月27日に出した書類の取り下げ")
        self.assertTrue(feeds.summary(item("S2", detail={"ratio": 7.5, "before": 6.2}, fixed=True, fix={"id": "S1"})).startswith("【訂正】"))

    def test_strange_or_missing_values_are_not_invented(self):
        for item_ in (item("S1", detail={"ratio": 640.0, "before": 5}), item("S2"), item("S3", "results"), item("S4", "buybacks"), item("S5", "events")):
            with self.subTest(item_["id"]):
                text = feeds.summary(item_)
                self.assertIn("書類で確かめてください", text)
                self.assertNotRegex(text, r"\d|None")
        self.assertIn("自動では読み取れない", feeds.summary(item("S6", state="none")))

    def test_numbers(self):
        plan = {"month": [5000, 8590400]}
        self.assertEqual(feeds.summary(item("S1", "buybacks", detail={"asof": "2026-11-30", "plans": [plan, plan]})), "11月に1,718万円を取得")
        self.assertEqual(feeds.summary(item("S1", "buybacks", detail={"asof": "2026-11-30", "plans": [{"month": [0, 0]}]})), "11月は買っていません")
        self.assertIn("書類で確かめて", feeds.summary(item("S1", "buybacks", detail={"asof": "2026-11-30", "plans": [{"month": None}]})))
        self.assertEqual(feeds.summary(item("S1", "results", title="半期報告書－第9期", detail={"sales": [8.2e9, 1], "profit": [-6.2e8, None]})),
                         "半期報告書 売上など82億円、純利益−6.2億円")
        self.assertEqual([feeds.yen(n) for n in (0, 9999, 1.2e12, 3.8237e10, 1e10)], ["0円", "9,999円", "1.2兆円", "382億円", "100億円"])

    def test_busy_day_is_never_cut_and_old_days_are(self):
        rows = [item(f"A{n:03}", at=f"2026-12-25 1{n % 8}:00") for n in range(300)] + [item("B1", at="2026-12-24 09:00"), item("C1", at="2026-12-23 09:00")]
        self.build(rows)
        self.assertEqual(len(self.titles("all")), 301)
        self.assertEqual(len(self.titles("1001")), feeds.PER_FIRM)

    def test_quiet_category_still_has_items(self):
        self.build([item(f"A{n}", "buybacks", at=f"2026-12-{n + 1:02} 10:00") for n in range(9)])
        self.assertEqual(len(self.titles("buybacks")), 9)

    def test_only_changed_files_are_written(self):
        rows = [item("S1"), item("S2", code="1002")]
        self.assertEqual(self.build(rows), 7)
        self.assertEqual(self.build(rows), 0)
        self.assertEqual(self.build(rows + [item("S3", code="1002", at="2026-12-25 11:00")]), 3)  # 全社・大株主・その会社

    def test_control_characters_do_not_break_the_file(self):
        self.build([item("S1", company="見本\x0b\x00株式会社\ufffe")])
        self.assertIn("見本株式会社", self.titles("all")[0])


if __name__ == "__main__":
    unittest.main()
