#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公式RSSに不正な文字が混ざっていても読めることの回帰テスト。

2026-12-26: 消費者庁のRSSが「not well-formed (invalid token): line 82」で毎回読めなかった。
"""
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from newssite import rss  # noqa: E402


def feed(title, link="https://example.com/1", declaration='<?xml version="1.0" encoding="UTF-8"?>'):
    return (f"{declaration}<rss version=\"2.0\"><channel><title>t</title>"
            f"<item><title>{title}</title><link>{link}</link></item></channel></rss>")


class BrokenXmlTest(unittest.TestCase):
    def fetch(self, raw):
        self.errors = {}
        self.out = io.StringIO()
        with mock.patch("newssite.rss.urllib.request.urlopen") as urlopen, \
                contextlib.redirect_stdout(self.out):
            urlopen.return_value.__enter__.return_value.read.return_value = raw
            return rss.fetch_direct("https://example.com/rss", "消費者庁", errors=self.errors)

    def assert_item(self, raw, title, url="https://example.com/1"):
        items = self.fetch(raw)
        self.assertIsNotNone(items, self.out.getvalue())
        self.assertEqual([(i["title"], i["url"]) for i in items], [(title, url)])
        self.assertEqual(self.errors, {})

    def test_control_characters_are_removed(self):
        self.assert_item(feed("食品の\x0b回収\x00に\x1fついて\uffff").encode("utf-8"), "食品の回収について")

    def test_bare_ampersands_are_escaped(self):
        self.assert_item(feed("Q&A & 注意 &amp; &#65;", "https://example.com/?a=1&b=2").encode("utf-8"),
                         "Q&A & 注意 & A", "https://example.com/?a=1&b=2")

    def test_ampersand_in_cdata_is_kept_as_is(self):
        self.assert_item(feed("<![CDATA[Q&A &amp;]]>", "https://example.com/?a=1&b=2").encode("utf-8"),
                         "Q&A &amp;", "https://example.com/?a=1&b=2")

    def test_undeclared_utf8_is_not_garbled(self):
        self.assert_item(feed("消費者庁 Q&A", declaration="").encode("utf-8"), "消費者庁 Q&A")

    def test_broken_shift_jis_is_repaired(self):
        self.assert_item(feed("総務省\x0b Q&A", declaration='<?xml version="1.0" encoding="Shift_JIS"?>')
                         .encode("shift_jis"), "総務省 Q&A")

    def test_readable_feeds_do_not_go_through_repair(self):
        with mock.patch("newssite.rss._repair_xml", side_effect=AssertionError("補正は不要")):
            self.assert_item(feed("Q&amp;A").encode("utf-8"), "Q&A")
            self.assert_item(feed("総務省", declaration='<?xml version="1.0" encoding="Shift_JIS"?>')
                             .encode("shift_jis"), "総務省")

    def test_unrepairable_feed_is_still_a_failure(self):
        whole = feed("Q&A").encode("utf-8")
        for raw in (whole[:-20], feed("5 < 6").encode("utf-8"), b"", b"<html><body>a & b</body></html>"):
            with self.subTest(raw=raw[-30:]):
                self.assertIsNone(self.fetch(raw))
                self.assertEqual(self.errors, {"消費者庁": "内容を読み取れません"})

    def test_log_tells_which_kind_was_repaired(self):
        self.fetch(feed("a\x0bb & c").encode("utf-8"))
        self.assertIn("制御文字1件(U+000B)、裸の&1件", self.out.getvalue())


if __name__ == "__main__":
    unittest.main()
