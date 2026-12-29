#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""過去1年分の取り込み。何時間もかかるため、途中で止まる・通信が切れる・ほかの更新と重なる場面を実際に起こして確かめる。"""
import http.client
import json
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from disclosure import archive, backfill, edinet

ROOT = Path(__file__).resolve().parent.parent


def doc(doc_id, day, kind="350", **extra):
    return {"docID": doc_id, "docTypeCode": kind, "submitDateTime": f"{day} 10:00", "docDescription": "変更報告書", "filerName": "投資",
            "edinetCode": "E1", "secCode": None, "csvFlag": "1", "withdrawalStatus": "0", **extra}


class Api:
    """days: {日付: 書類}。brokenの書類は常に失敗。downがTrueの間は全部失敗。"""

    def __init__(self, days, broken=(), crash=None):
        self.days, self.broken, self.crash, self.down, self.read, self.calls = days, set(broken), crash, False, [], 0

    def list_documents(self, day, key):
        self.calls += 1
        if self.down:
            raise edinet.EdinetError("HTTP 503")
        return self.days.get(day, [])

    def fetch_rows(self, doc_id, key):
        self.calls += 1
        if doc_id == self.crash:
            self.crash = None
            raise KeyboardInterrupt  # 実行環境が突然止まったときの代わり
        if self.down or doc_id in self.broken:
            raise edinet.EdinetError("HTTP 503")
        self.read.append(doc_id)
        return [{"要素ID": "x:SecurityCodeOfIssuer", "コンテキストID": "c", "値": "10010"}]

    def fetch_text(self, doc_id, key):
        return ""


class BackfillTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder, self.time, self.saves = Path(temp.name), 0.0, 0

    def sleep(self, seconds):
        self.time += seconds

    def save(self):
        self.saves += 1

    def state(self, first="2026-12-12", last="2026-12-15"):
        state = backfill.load_state(date(2026, 12, 29), self.folder)
        return state if (self.folder / "backfill.json").exists() else {**state, "from": first, "to": last}

    def run_it(self, api, minutes=600, **kw):
        with mock.patch("builtins.print"):
            return backfill.run(self.state(**kw), "k", minutes, api, self.sleep, lambda: self.time, self.folder, self.save)

    def rows(self, day):
        return archive.load(self.folder / day[:7] / f"{day}.jsonl")

    def test_range_is_one_year_and_does_not_move_when_the_date_changes(self):
        first = backfill.load_state(date(2026, 12, 29), self.folder)
        self.assertEqual((first["from"], first["to"]), ("2025-12-29", "2026-12-15"))
        backfill.save_state(first, self.folder)
        self.assertEqual(backfill.load_state(date(2027, 1, 3), self.folder), first)

    def test_reads_only_holders_from_new_to_old_and_keeps_what_is_there(self):
        archive.save([{"id": "B0", "cat": "buybacks", "at": "2026-12-14 09:00", "state": "ok"}], ["2026-12-14"], self.folder)
        api = Api({"2026-12-14": [doc("H1", "2026-12-14"), doc("R1", "2026-12-14", "120", secCode="10010")], "2026-12-15": [doc("H2", "2026-12-15")]})
        self.assertTrue(self.run_it(api))
        self.assertEqual(api.read, ["H2", "H1"])
        self.assertEqual(set(self.rows("2026-12-14")), {"B0", "H1"})

    def test_sudden_stop_resumes_without_reading_twice(self):
        api = Api({"2026-12-15": [doc(f"A{n}", "2026-12-15") for n in range(4)], "2026-12-14": [doc(f"B{n}", "2026-12-14") for n in range(4)]}, crash="B2")
        with self.assertRaises(KeyboardInterrupt):
            self.run_it(api)
        self.assertTrue(self.run_it(api))
        self.assertEqual(sorted(api.read), sorted(f"{c}{n}" for c in "AB" for n in range(4)))
        self.assertEqual(len(self.rows("2026-12-14")), 4)

    def test_time_limit_continues_in_the_next_run(self):
        days = {f"2026-12-{d}": [doc(f"D{d}", f"2026-12-{d}")] for d in (12, 13, 14, 15)}
        api = Api(days)
        self.assertFalse(self.run_it(api, minutes=1 / 60))
        self.assertLess(len(api.read), 4)
        self.assertTrue(self.run_it(api))
        self.assertEqual(sorted(api.read), ["D12", "D13", "D14", "D15"])

    def test_outage_rests_and_then_continues_without_losing_the_day(self):
        api = Api({"2026-12-15": [doc("A", "2026-12-15")]})
        api.down = True

        def sleep(seconds):
            self.time += seconds
            if self.time > 3000:
                api.down = False
        self.sleep = sleep
        self.assertTrue(self.run_it(api))
        self.assertEqual(api.read, ["A"])
        self.assertLess(api.calls, 40)  # 止まっている間、何度も問い合わせない

    def test_long_outage_stops_with_an_error_and_keeps_the_day_pending(self):
        api = Api({"2026-12-15": [doc("A", "2026-12-15")]})
        api.down = True
        with self.assertRaises(backfill.Trouble):
            self.run_it(api)
        self.assertEqual(self.state()["done"], [])
        self.assertFalse((self.folder / "2026-12").exists())  # 取得失敗を「書類なし」として残さない

    def test_one_broken_document_is_recorded_and_does_not_stop_the_rest(self):
        api = Api({"2026-12-15": [doc("X", "2026-12-15"), doc("A", "2026-12-15")]}, broken=["X"])
        self.assertTrue(self.run_it(api))
        self.assertEqual({k: v["state"] for k, v in self.rows("2026-12-15").items()}, {"X": "error", "A": "ok"})
        self.assertIn("X", self.state()["bad"])

    def test_document_that_recovers_is_read_at_the_end(self):
        api = Api({"2026-12-15": [doc("X", "2026-12-15")], "2026-12-12": [doc("A", "2026-12-12")]}, broken=["X"])
        original = api.fetch_rows
        api.fetch_rows = lambda i, k: (api.broken.clear() if i == "A" else None, original(i, k))[1]
        self.assertTrue(self.run_it(api))
        self.assertEqual(self.rows("2026-12-15")["X"]["state"], "ok")
        self.assertEqual(self.state()["bad"], {})

    def test_saves_every_twenty_minutes(self):
        self.sleep = lambda seconds: setattr(self, "time", self.time + seconds * 3000)
        self.run_it(Api({}), minutes=10 ** 6)
        self.assertGreaterEqual(self.saves, 2)

    def test_correction_gets_the_date_of_the_document_read_later(self):
        archive.save([{"id": "A", "at": "2026-12-01 10:00"}], ["2026-12-01"], self.folder)
        archive.save([{"id": "B", "at": "2026-12-15 10:00", "fix": {"id": "A"}}], ["2026-12-15"], self.folder)
        backfill.link_fixes(self.folder)
        self.assertEqual(self.rows("2026-12-15")["B"]["fix"], {"id": "A", "of": "2026-12-01"})

    def test_cut_connection_is_an_edinet_error(self):
        # 受信の途中で切れるとHTTPExceptionになり、OSErrorだけを見ていると処理全体が落ちる
        with mock.patch("urllib.request.urlopen", side_effect=http.client.IncompleteRead(b"")):
            with self.assertRaises(edinet.EdinetError):
                edinet._get("/x", {}, "k")


class PublishTest(unittest.TestCase):
    """本物のgitで、1時間ごとの更新が先にmainへ入った場面を起こす。"""

    def test_keeps_both_when_another_update_was_pushed_first(self):
        with tempfile.TemporaryDirectory() as d:
            def git(where, *args):
                return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=where, check=True, capture_output=True, text=True).stdout
            git(d, "init", "-q", "--bare", "-b", "main", "hub")
            git(d, "clone", "-q", "hub", "a")
            a, b = Path(d) / "a", Path(d) / "b"
            (a / "disclosure/archive").mkdir(parents=True)
            (a / "disclosure/archive/x.jsonl").write_text("1\n")
            git(a, "add", "-A"), git(a, "commit", "-qm", "first"), git(a, "push", "-q", "origin", "HEAD:main"), git(d, "clone", "-q", "hub", "b")
            (a / "radar.json").write_text("new")
            git(a, "add", "-A"), git(a, "commit", "-qm", "radar"), git(a, "push", "-q", "origin", "HEAD:main")
            git(b, "config", "user.name", "t"), git(b, "config", "user.email", "t@example.com")
            self.assertFalse(backfill.publish(b))  # 変更が無ければ何も送らない
            (b / "disclosure/archive/y.jsonl").write_text("2\n")
            self.assertTrue(backfill.publish(b, sleep=lambda s: None))
            self.assertEqual(set(git(d + "/hub", "ls-tree", "-r", "--name-only", "main").split()),
                             {"radar.json", "disclosure/archive/x.jsonl", "disclosure/archive/y.jsonl"})


class WorkflowTest(unittest.TestCase):
    def test_does_not_touch_the_hourly_update(self):
        yml = (ROOT / ".github/workflows/backfill.yml").read_text(encoding="utf-8")
        self.assertIn("group: backfill-", yml)
        self.assertNotIn("schedule:", yml)
        self.assertRegex(yml, r"if: github\.event_name != 'pull_request'\n        id: fill")
        self.assertNotIn("force", yml)
        self.assertLess(int(yml.split("--minutes ")[1].split()[0]) + 20, int(yml.split("timeout-minutes: ")[1].split()[0]) + 1)


if __name__ == "__main__":
    unittest.main()
