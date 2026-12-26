"""旧ダッシュボードの分析(news_analyzer.py)で、Groqへの依頼が大きすぎてHTTP 413になる不具合の回帰テスト。

実測(2026-12-26): Googleニュースの長いURLをそのまま渡していたため、グループAが約11,400トークン、
グループBが約6,900トークンになり、両方とも413で失敗していた。
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import news_analyzer  # noqa: E402

NEWS_KEY = "タスク1: news_items"
US_KEY = "タスク3: us_news_items"
GROUP_B_KEY = "movers_items, tech_risk_items, theme_items"


def _rss(query, limit=10, **_kwargs):
    """実物と同じくらいの長さの見出し・URL(約195文字)を、1検索あたりlimit件返す。"""
    return [{
        "title": f"{query} {i}件目 " + "半導体関連株に買いが広がり日経平均が反発" * 2,
        "url": "https://news.google.com/rss/articles/" + f"{query}{i}".encode().hex()[:40].ljust(150, "x") + f"{i}?oc=5",
        "source": "テスト新聞オンライン",
        "time": "Sat, 26 Dec 2026 08:00:00 GMT",
    } for i in range(limit)]


def _data():
    return {
        "technical": [{
            "code": str(7000 + i), "name": f"テスト自動車工業{i}", "sector": "輸送用機器",
            "signal": "中立(やや弱気)", "ret_5d_pct": 6.82, "high_52w_dist_pct": 11.5,
        } for i in range(20)],
        "growth_candidates": [],
    }


def _http_error(code, body=b"", headers=None):
    return urllib.error.HTTPError("https://api.groq.com/", code, "error", headers or {}, io.BytesIO(body))


class _Response(io.BytesIO):
    def __init__(self, result):
        content = json.dumps(result, ensure_ascii=False)
        super().__init__(json.dumps({"choices": [{"message": {"content": content}}]}).encode())


class GroqSizeTest(unittest.TestCase):
    def setUp(self):
        self.prompts = []
        self.sleeps = []
        for patcher in (
            mock.patch.object(news_analyzer, "fetch_rss", _rss),
            mock.patch.object(news_analyzer.time, "sleep", self.sleeps.append),
            mock.patch.object(news_analyzer, "GROQ_MIN_INTERVAL_SEC", 0),
            mock.patch.object(news_analyzer, "_groq_waited_sec", 0.0, create=True),
            mock.patch.dict(os.environ, {"GROQ_API_KEY": "dummy", "GEMINI_API_KEY": ""}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _run(self, reply):
        """main()を動かし、書き戻されたdata.jsonとログを返す。reply(prompt)がGroqの返事になる。"""
        def urlopen(req, **_kwargs):
            prompt = json.loads(req.data)["messages"][0]["content"]
            self.prompts.append(prompt)
            return _Response(reply(prompt))

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            path.write_text(json.dumps(_data()), encoding="utf-8")
            log = io.StringIO()
            with mock.patch.object(news_analyzer.urllib.request, "urlopen", urlopen), \
                    mock.patch.object(sys, "argv", ["news_analyzer.py", "morning", str(path)]), \
                    contextlib.redirect_stderr(log):
                news_analyzer.main()
            return json.loads(path.read_text(encoding="utf-8")), log.getvalue()

    def _prompt(self, key):
        return next(p for p in self.prompts if key in p)

    def test_prompts_do_not_carry_long_urls_or_padding(self):
        self._run(lambda prompt: {})
        for key in (NEWS_KEY, US_KEY, GROUP_B_KEY):
            prompt = self._prompt(key)
            self.assertNotIn("news.google.com", prompt)
            self.assertNotIn('\n    "', prompt)  # 字下げの余白
            # 直す前はA=約20,000字、B=約13,000字。9,566字でも上限8000に対し8199で失敗した
            self.assertLess(len(prompt), 8000, key)

    def test_all_candidates_are_still_sent(self):
        """小さくするために候補を黙って減らしていないこと。"""
        self._run(lambda prompt: {})
        self.assertEqual(self._prompt(NEWS_KEY).count("件目"), 30)
        self.assertEqual(self._prompt(US_KEY).count("件目"), 18)
        self.assertEqual(self._prompt(GROUP_B_KEY).count("件目"), 18)

    def test_short_marks_are_restored_to_real_urls(self):
        def reply(prompt):
            if NEWS_KEY in prompt:
                return {"news_items": [{"title": "a", "url": "N8", "source": "s", "time": "t"},
                                       {"title": "b", "url": "N999", "source": "s", "time": "t"}]}
            if US_KEY in prompt:
                return {"us_news_items": [
                    {"ticker": "", "company": "c", "category": "upgrade", "headline": "h", "url": "U1"}]}
            return {}
        root, _ = self._run(reply)
        # N8は2番目の検索の2件目。候補に無いN999は、偽のリンクにせず捨てる
        self.assertEqual([n["url"] for n in root["overnight_news"]], [_rss("中東情勢 原油", limit=6)[1]["url"]])
        self.assertEqual(root["us_good_news"][0]["url"], _rss("US stocks earnings beat today", limit=6)[0]["url"])

    def test_one_failed_request_does_not_lose_the_other(self):
        """国内と米国株を分けて頼むので、片方が失敗しても、もう片方は残る。"""
        def reply(prompt):
            if NEWS_KEY in prompt:
                raise _http_error(413)
            if US_KEY in prompt:
                return {"us_news_items": [
                    {"ticker": "", "company": "c", "category": "upgrade", "headline": "h", "url": "U1"}]}
            return {}
        root, _ = self._run(reply)
        self.assertEqual(root["data_status"]["overnight_news"]["state"], "unavailable")
        self.assertEqual(root["data_status"]["us_good_news"]["state"], "updated")

    def test_unmatched_urls_are_reported_as_unavailable_not_empty(self):
        def reply(prompt):
            return {"news_items": [{"title": "a", "url": "?", "source": "s", "time": "t"}], "us_news_items": []}
        root, _ = self._run(reply)
        self.assertEqual(root["overnight_news"], [])
        self.assertEqual(root["data_status"]["overnight_news"]["state"], "unavailable")

    def test_413_is_not_resent_and_logs_only_the_numbers(self):
        body = b'{"error":{"message":"organization `org_secret` TPM: Limit 8000, Requested 11355, reduce"}}'
        calls = []

        def reply(prompt):
            calls.append(prompt)
            raise _http_error(413, body)
        root, log = self._run(reply)
        self.assertEqual(len(calls), len(set(calls)))
        self.assertIn("Limit 8000、Requested 11355", log)
        self.assertNotIn("org_secret", log)
        for field in ("overnight_news", "us_good_news", "movers_morning"):
            self.assertEqual(root["data_status"][field]["state"], "unavailable")

    def test_429_waits_as_told_and_then_succeeds(self):
        replies = [_http_error(429, headers={"Retry-After": "31"}), _Response({"ok": 1})]
        with mock.patch.object(news_analyzer.urllib.request, "urlopen", side_effect=replies), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(news_analyzer.call_groq("k", "p", {}), {"ok": 1})
        self.assertEqual(self.sleeps, [31])

    def test_total_wait_stays_within_the_step_time_limit(self):
        def reply(prompt):
            raise _http_error(429, headers={"Retry-After": "50"})
        self._run(reply)
        self.assertLessEqual(sum(self.sleeps), 130)


if __name__ == "__main__":
    unittest.main()
