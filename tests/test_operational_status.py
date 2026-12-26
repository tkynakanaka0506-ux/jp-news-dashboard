#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「止まっているのに正常に見える」を防ぐ仕組みの回帰テスト。

背景(2026-12-26の監査):
  - 11/16にGoogle Newsの35フィードがすべて失敗したが、省庁の4件だけで
    「4件のニュースを取得しました」と正常扱いになった。
  - 状態ファイルが壊れていると、警告なしで空から始めて上書きしていた。
  - AI補強は全回失敗していたのに「補強を含みます」と表示していた。
  - 画面の「○分前」は生成時の固定文字で、更新が止まっても変わらなかった。

ネットワークには接続しない。
"""
import importlib
import io
import json
import shutil
import ssl
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_news_site  # noqa: E402
from newssite import (  # noqa: E402
    analyze, backtest, catalyst_export, infra_monitor, llm, ops_status, policy_lifecycle,
    render, rss, statefile, theme_trend_history, theme_trends, verification_status,
)
from newssite.config import JST  # noqa: E402


def _rss(titles):
    now = datetime.now(JST).strftime("%a, %d %b %Y %H:%M:%S +0900")
    items = "".join(
        f"<item><title>{t}</title><link>https://example.com/{abs(hash(t))}</link>"
        f"<pubDate>{now}</pubDate><source>テスト媒体</source></item>" for t in titles
    )
    return f"<rss><channel>{items}</channel></rss>".encode("utf-8")


def _response(raw):
    res = mock.MagicMock()
    res.__enter__.return_value = io.BytesIO(raw)
    return res


def _http_error(code):
    return urllib.error.HTTPError("https://example.com", code, "x", {}, None)


class _TempDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)


class FeedOutcomeTest(unittest.TestCase):
    """取得失敗と「該当なし」を取り違えないこと。"""

    def test_fetch_failure_is_none_but_empty_feed_is_empty_list(self):
        with mock.patch("urllib.request.urlopen", side_effect=_http_error(429)):
            self.assertIsNone(rss.fetch("q"))
            self.assertIsNone(rss.fetch_direct("https://example.com/rss", "財務省"))
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: _response(_rss([]))):
            self.assertEqual(rss.fetch("q"), [])
            self.assertEqual(rss.fetch_direct("https://example.com/rss", "財務省"), [])

    def test_html_error_page_with_status_200_is_a_failure(self):
        page = b"<html><body>Sorry</body></html>"
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: _response(page)):
            self.assertIsNone(rss.fetch("q"))
            self.assertIsNone(rss.fetch_direct("https://example.com/rss", "財務省"))

    def test_rdf_and_atom_roots_are_accepted(self):
        rdf = (b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
               b'xmlns="http://purl.org/rss/1.0/"></rdf:RDF>')
        atom = b'<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
        for raw in (rdf, atom):
            with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: _response(raw)):
                self.assertEqual(rss.fetch_direct("https://example.com/rss", "財務省"), [])

    def test_collect_reports_each_feed(self):
        def fake(req, **kwargs):
            if "example.com" in req.full_url:
                raise _http_error(403)
            return _response(_rss(["日銀が利上げを決定"]))

        health = []
        with mock.patch("urllib.request.urlopen", side_effect=fake):
            items = rss.collect([("日銀", "policy", 2)],
                                direct_feeds=[("https://example.com/rss", "経済産業省", "japan", 2)],
                                health=health)
        self.assertEqual(len(items), 1)
        by_name = {h["name"]: h for h in health}
        self.assertEqual(by_name["日銀"], {"name": "日銀", "kind": "news", "ok": True, "count": 1, "error": None})
        self.assertEqual(by_name["経済産業省"],
                         {"name": "経済産業省", "kind": "official", "ok": False, "count": 0, "error": "HTTP 403"})


def _health(news_ok, news_failed, official_ok=19, official_failed=0):
    def rows(kind, ok, failed):
        return ([{"name": f"{kind}{i}", "kind": kind, "ok": True, "count": 3, "error": None} for i in range(ok)]
                + [{"name": f"{kind}x{i}", "kind": kind, "ok": False, "count": 0, "error": "HTTP 429"}
                   for i in range(failed)])
    return ops_status.summarize_feeds(rows("news", news_ok, news_failed) + rows("official", official_ok, official_failed))


class JudgeTest(unittest.TestCase):
    def check(self, news, health, status, level):
        got_status, got_level, message = ops_status.judge(news, health)
        self.assertEqual((got_status, got_level), (status, level), message)
        return message

    def test_all_media_feeds_failed_is_not_reported_as_normal(self):
        """11/16の実例: 報道35件が全滅、省庁の4件だけ取れた。"""
        message = self.check(4, _health(0, 35, 17, 2), "partial", "bad")
        self.assertIn("37件を取得できませんでした", message)

    def test_everything_failed(self):
        self.check(0, _health(0, 35, 0, 19), "unavailable", "bad")

    def test_zero_news_with_some_failures_is_not_called_no_news(self):
        self.check(0, _health(34, 1), "unavailable", "bad")

    def test_zero_news_with_all_feeds_confirmed_is_no_news(self):
        self.check(0, _health(35, 0), "no_news", "warn")

    def test_thresholds(self):
        self.check(40, _health(35, 0), "updated", "ok")
        self.check(40, _health(29, 6), "updated", "ok")      # 報道17%
        self.check(40, _health(28, 7), "partial", "warn")    # 報道20%
        self.check(40, _health(18, 17), "partial", "warn")   # 報道49%
        self.check(40, _health(17, 18), "partial", "bad")    # 報道51%
        self.check(40, _health(35, 0, 9, 10), "partial", "warn")  # 省庁の過半数

    def test_a_few_failures_stay_normal_but_are_disclosed(self):
        """経産省・消費者庁は恒常的に失敗している。毎回警告にはしないが、隠さない。"""
        message = self.check(40, _health(35, 0, 17, 2), "updated", "ok")
        self.assertIn("2件は取得できませんでした", message)

    def test_no_health_information_is_not_treated_as_failure(self):
        self.check(3, None, "updated", "ok")


class StateFileTest(_TempDirTest):
    """「ファイルが無い」と「壊れている」を区別し、壊れたものを上書きしないこと。"""

    BROKEN = {
        "empty": b"", "truncated": b'{"active": {"a": ', "null": b"null", "list": b"[]",
        "cut_multibyte": '{"active": {"日本'.encode("utf-8")[:-1],
    }
    LOADERS = (
        ("policy", policy_lifecycle._load_registry),
        ("theme", theme_trends._load_registry),
        ("verification", verification_status._load_status_file),
    )

    def test_missing_file_starts_empty(self):
        missing = self.tmp / "none.json"
        self.assertEqual(policy_lifecycle._load_registry(missing), {"active": {}, "_seq": {}})
        self.assertEqual(theme_trends._load_registry(missing), {"themes": {}})
        self.assertEqual(verification_status._load_status_file(missing), {"milestones": {}})

    def test_broken_file_raises_instead_of_starting_empty(self):
        path = self.tmp / "s.json"
        for name, loader in self.LOADERS:
            for label, raw in self.BROKEN.items():
                with self.subTest(loader=name, broken=label):
                    path.write_bytes(raw)
                    with self.assertRaises(statefile.StateFileError):
                        loader(path)
                    self.assertEqual(path.read_bytes(), raw)

    def test_failed_write_keeps_the_previous_content(self):
        path = self.tmp / "s.json"
        path.write_text('{"old": 1}', encoding="utf-8")
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                statefile.save_json(path, {"new": 2})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"old": 1})
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["s.json"], "一時ファイルが残っている")

    def test_unserializable_data_keeps_the_previous_content(self):
        path = self.tmp / "s.json"
        path.write_text('{"old": 1}', encoding="utf-8")
        with self.assertRaises(TypeError):
            statefile.save_json(path, {"new": object()})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"old": 1})

    def test_append_keeps_existing_rows_even_after_an_interrupted_line(self):
        path = self.tmp / "log.jsonl"
        path.write_text('{"a": 1}\n{"a": 2', encoding="utf-8")
        statefile.append_jsonl(path, [{"a": 3}])
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], '{"a": 1}')
        self.assertEqual(json.loads(lines[-1]), {"a": 3})


class BuildTest(_TempDirTest):
    """analyze.build()を一時ディレクトリで通しで動かす。本番のデータには触れない。"""

    def setUp(self):
        super().setUp()
        self.paths = {
            "policy": self.tmp / "policy.json", "theme": self.tmp / "theme.json",
            "verify": self.tmp / "verify.json", "history": self.tmp / "history.jsonl",
            "events": self.tmp / "events.jsonl", "signals": self.tmp / "signals.json",
        }
        # 既定引数はdefの時点で固定されるため、REGISTRY_PATHの差し替えでは効かない。
        # 既定引数そのものを差し替える。
        for func, path in (
            (policy_lifecycle._load_registry, "policy"), (policy_lifecycle._save_registry, "policy"),
            (theme_trends._load_registry, "theme"), (theme_trends._save_registry, "theme"),
            (theme_trend_history.record_snapshot, "history"), (theme_trend_history.load_snapshots, "history"),
        ):
            self._patch(func, "__defaults__", (self.paths[path],))
        self._patch(verification_status.record_and_get_status, "__defaults__", (None, None, True, self.paths["verify"]))
        self._patch(backtest, "EVENTS_LOG_PATH", self.paths["events"])
        self._patch(catalyst_export, "EXPORT_PATH", self.paths["signals"])
        self._patch(analyze, "FEEDS", [("q1", "policy", 2), ("q2", "policy", 2)])
        self._patch(analyze, "GOV_FEEDS", [])
        self.live_before = self._live_state()

    def _patch(self, target, name, value):
        p = mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def _live_state():
        return {p.name: (p.stat().st_mtime_ns, p.stat().st_size) for p in (ROOT / "newssite" / "data").glob("*.json*")}

    def tearDown(self):
        self.assertEqual(self._live_state(), self.live_before, "本番の状態ファイルを書き換えた")

    def _build(self, urlopen, **kwargs):
        with mock.patch("urllib.request.urlopen", side_effect=urlopen):
            return analyze.build(data_json_path=str(self.tmp / "data.json"), **{"use_llm": False, **kwargs})

    @staticmethod
    def _ok(*args, **kwargs):
        return _response(_rss(["防衛費の増額を閣議決定", "日銀が追加利上げを決定"]))

    def test_state_is_saved_and_existing_rows_survive_the_next_build(self):
        self._build(self._ok)
        for name, path in self.paths.items():
            self.assertTrue(path.exists() and path.stat().st_size, f"{name} が保存されていない")
        first = self.paths["events"].read_text(encoding="utf-8")
        self.assertTrue(first)

        self._build(lambda *a, **k: _response(_rss(["米国が半導体の輸出規制を強化"])))
        second = self.paths["events"].read_text(encoding="utf-8")
        self.assertTrue(second.startswith(first), "前回の行が消えた")
        self.assertGreater(len(second), len(first))
        registry = json.loads(self.paths["policy"].read_text(encoding="utf-8"))
        self.assertGreater(len(registry["active"]), 1)

    def test_partial_failure_is_visible_in_the_result_and_the_signals(self):
        def half(req, **kwargs):
            if "q1" in req.full_url:
                raise _http_error(429)
            return self._ok()

        data = self._build(half)
        self.assertEqual((data["status"], data["level"]), ("partial", "bad"))
        self.assertEqual(data["fetch_health"]["failed_sources"], [{"name": "q1", "kind": "news", "error": "HTTP 429"}])
        signals = json.loads(self.paths["signals"].read_text(encoding="utf-8"))
        self.assertEqual(signals["source_status"], "partial")

    def test_total_failure_is_distinguished_from_no_news(self):
        def down(*args, **kwargs):
            raise OSError("network down")

        self.assertEqual(self._build(down)["status"], "unavailable")
        self.assertEqual(self._build(lambda *a, **k: _response(_rss([])))["status"], "no_news")

    def test_broken_registry_stops_the_build_and_is_left_untouched(self):
        self.paths["policy"].write_bytes(b'{"active": ')
        with self.assertRaises(statefile.StateFileError):
            self._build(self._ok)
        self.assertEqual(self.paths["policy"].read_bytes(), b'{"active": ')

    def test_llm_is_reported_only_when_it_was_actually_applied(self):
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "dummy", "GROQ_API_KEY": ""}):
            with mock.patch.object(llm, "enrich", return_value=None):
                failed = self._build(self._ok, use_llm=True)
            with mock.patch.object(llm, "enrich", return_value={"items": [{"id": "unknown", "summary": "x"}]}):
                unmatched = self._build(self._ok, use_llm=True)
            with mock.patch.object(llm, "enrich", side_effect=lambda items, _:
                                   {"items": [{"id": items[0]["id"], "summary": "要約"}]}):
                applied = self._build(self._ok, use_llm=True)
        self.assertEqual((failed["llm_used"], failed["llm_status"]), (False, "failed"))
        self.assertEqual((unmatched["llm_used"], unmatched["llm_status"]), (False, "failed"))
        self.assertEqual((applied["llm_used"], applied["llm_status"]), (True, "applied"))
        self.assertEqual(self._build(self._ok)["llm_status"], "off")


class MarketSnapshotTest(_TempDirTest):
    """旧系(Java)が失敗して前回のdata.jsonが残っていても、古い市況を出さないこと。"""

    NOW = datetime(2026, 12, 25, 10, 0, tzinfo=JST)

    def _rows(self, generated_at):
        path = self.tmp / "data.json"
        path.write_text(json.dumps({"generated_at": generated_at, "fx": {"value": "157.4"}}), encoding="utf-8")
        return analyze.market_snapshot(path, now=self.NOW)

    def test_only_values_from_this_run_are_used(self):
        self.assertEqual(len(self._rows("2026-12-25 09:55")), 1)
        self.assertEqual(self._rows("2026-12-25 09:30"), [])
        self.assertEqual(self._rows("2026-12-24 10:00"), [])
        self.assertEqual(self._rows(None), [])


class StatusJsonTest(_TempDirTest):
    def _data(self, level="ok", status="updated"):
        return {"generated_iso": "2026-12-25T10:00:00+09:00", "status": status, "level": level,
                "status_message": "m", "fetch_health": None, "llm_status": "off", "market": [],
                "counts": {"news": 3}}

    def test_failures_are_counted_and_last_good_time_is_kept(self):
        first = ops_status.build_status(self._data(), {}, 12.3)
        self.assertEqual((first["consecutive_failures"], first["last_good_at"]), (0, "2026-12-25T10:00:00+09:00"))
        bad = dict(self._data("bad", "unavailable"), generated_iso="2026-12-25T10:30:00+09:00")
        second = ops_status.build_status(bad, first, 1)
        third = ops_status.build_status(bad, second, 1)
        self.assertEqual((third["consecutive_failures"], third["last_good_at"]), (2, "2026-12-25T10:00:00+09:00"))
        self.assertEqual(ops_status.build_status(self._data("warn"), third, 1)["consecutive_failures"], 0)

    def test_entrypoint_writes_status_json(self):
        out = {k: self.tmp / f"{k}" for k in ("news.json", "index.html", "status.json")}
        data = dict(__import__("newssite.sample", fromlist=["x"]).sample_data(), status="updated", level="ok",
                    fetch_health=None, llm_status="off", market_status="ok")
        with mock.patch.object(analyze, "build", return_value=data):
            code = build_news_site.main(["--news-json", str(out["news.json"]), "--out", str(out["index.html"]),
                                         "--status-json", str(out["status.json"])])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out["status.json"].read_text(encoding="utf-8"))["status"], "updated")

    def test_monitor_does_not_call_a_fresh_but_broken_update_normal(self):
        self.assertEqual(infra_monitor.classify_status(10)[0], "🟢")
        self.assertEqual(infra_monitor.classify_status(10, {"level": "bad", "status_message": "x"})[0], "🔴")
        self.assertEqual(infra_monitor.classify_status(10, {"level": "warn", "status_message": "x"})[0], "🟡")
        self.assertEqual(infra_monitor.classify_status(500, {"level": "ok"})[0], "🔴")


class StatusBarHtmlTest(unittest.TestCase):
    BASE = {"generated_iso": "2026-12-25T10:00:00+09:00", "generated_at": "2026-12-25 10:00",
            "news": [], "categories": [], "counts": {}, "market": []}

    def _html(self, **kw):
        return render.build_html(dict(self.BASE, **kw))

    def test_failed_sources_are_listed_on_desktop_and_mobile(self):
        html = self._html(status="partial", level="bad", status_message="情報源に<失敗>あり",
                          fetch_health={"failed_sources": [{"name": "経済産業省", "kind": "official", "error": "HTTP 403"}]})
        self.assertEqual(html.count('data-fetch-level="bad"'), 2)
        self.assertEqual(html.count("経済産業省"), 2)
        self.assertIn("情報源に&lt;失敗&gt;あり", html)

    def test_empty_page_explains_the_reason(self):
        self.assertIn("ニュースを取得できませんでした", self._html(status="unavailable", level="bad"))
        no_news = self._html(status="no_news", level="warn")
        self.assertIn("該当するニュースはありませんでした", no_news)
        self.assertNotIn("今回はニュースを取得できませんでした", no_news)

    def test_outdated_interval_text_is_gone(self):
        self.assertNotIn("15分おき", self._html(status="unavailable"))

    def test_missing_market_data_is_disclosed(self):
        self.assertIn("市況は取得できませんでした", self._html(market_status="unavailable"))
        self.assertNotIn("市況は取得できませんでした", self._html(market_status="ok"))

    def test_sample_page_has_no_freshness_warning(self):
        self.assertNotIn("data-generated=", self._html(status="sample"))

    def test_old_news_json_without_new_fields_still_renders(self):
        self.assertIn("data-generated=", self._html(status="updated", status_message="ok"))


@unittest.skipUnless(shutil.which("node"), "nodeが無い環境では画面JSの動作確認を省略")
class FreshnessJsTest(unittest.TestCase):
    """閲覧時に現在時刻と比べる処理を、実際にJavaScriptとして動かす。"""

    @classmethod
    def setUpClass(cls):
        # (最終更新, 閲覧時刻, 期待) 2026-12-25は金曜、12-26は土曜
        cls.cases = [
            ("2026-12-25T10:00", "2026-12-25T10:45", "ok"),
            ("2026-12-25T10:00", "2026-12-25T10:46", "warn"),
            ("2026-12-25T10:00", "2026-12-25T11:30", "warn"),
            ("2026-12-25T10:00", "2026-12-25T11:31", "bad"),
            ("2026-12-25T06:07", "2026-12-25T08:29", "ok"),    # 時間外142分
            ("2026-12-25T06:30", "2026-12-25T08:59", "ok"),    # 寄り付き直後は時間外の基準
            ("2026-12-25T07:40", "2026-12-25T09:15", "bad"),   # 9:15以降は市場時間の基準
            ("2026-12-25T15:00", "2026-12-25T17:31", "warn"),
            ("2026-12-25T15:00", "2026-12-25T20:01", "bad"),
            ("2026-12-26T06:00", "2026-12-26T11:59", "ok"),    # 土曜
            ("2026-12-26T06:00", "2026-12-26T12:01", "warn"),
            ("2026-12-26T06:00", "2026-12-26T18:01", "bad"),
            ("2026-12-31T09:00", "2026-12-31T11:00", "ok"),    # 大納会の翌日=休場
            ("2026-12-25T10:05", "2026-12-25T10:00", "ok"),    # 閲覧端末の時計が遅れている
        ]
        payload = [[int(datetime.fromisoformat(a).replace(tzinfo=JST).timestamp() * 1000),
                    int(datetime.fromisoformat(b).replace(tzinfo=JST).timestamp() * 1000)] for a, b, _ in cls.cases]
        script = render.FRESHNESS_JS + (
            f"\nconsole.log(JSON.stringify({json.dumps(payload)}.map(function(c){{return newsFreshness(c[0],c[1]);}})));"
        )
        # 閲覧者の時間帯に左右されないことも確かめるため、日本以外で動かす
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True,
                             env={"TZ": "America/New_York", "PATH": __import__("os").environ["PATH"]}).stdout
        cls.results = json.loads(out)

    def test_levels(self):
        for (generated, viewed, expected), got in zip(self.cases, self.results):
            with self.subTest(generated=generated, viewed=viewed):
                self.assertEqual(got["level"], expected, got)

    def test_text_tells_elapsed_time(self):
        self.assertIn("1時間31分", self.results[3]["text"])


class LegacyTlsTest(unittest.TestCase):
    """旧系もcertifiの有無にかかわらず証明書を検証すること(APIキーを送る通信のため)。"""

    def test_certificates_are_always_verified(self):
        for name in ("news_analyzer", "notify_line"):
            with self.subTest(module=name), mock.patch.dict(sys.modules, {"certifi": None}):
                sys.modules.pop(name, None)
                try:
                    context = importlib.import_module(name)._get_ssl_context()
                finally:
                    sys.modules.pop(name, None)
                self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
                self.assertTrue(context.check_hostname)


if __name__ == "__main__":
    unittest.main()
