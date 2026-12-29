#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""開示レーダー(disclosure/・radar/)のテスト。ネット接続なしで動く。"""
import io
import json
import re
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

from disclosure import edinet
from disclosure.build import JST, due, update

ROOT = Path(__file__).resolve().parent.parent
HEAD = ["要素ID", "項目名", "コンテキストID", "相対年度", "連結・個別", "期間・時点", "ユニットID", "単位", "値"]


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=JST)


def row(element, context, value, name=""):
    return dict(zip(HEAD, [element, name, context, "", "", "", "", "", value]))


def doc(doc_id="S1", kind="180", **extra):
    return {"docID": doc_id, "docTypeCode": kind, "secCode": "72030", "filerName": "テスト株式会社",
            "submitDateTime": "2026-12-28 15:00", "docDescription": "臨時報告書", "csvFlag": "1",
            "withdrawalStatus": "0", "periodEnd": None, **extra}


class FakeApi:
    def __init__(self, days, rows=(), broken=()):
        self.days, self.rows, self.broken, self.read = days, list(rows), set(broken), []

    def list_documents(self, day, key):
        if day in self.broken:
            raise edinet.EdinetError("HTTP 500")
        return self.days.get(day, [])

    def fetch_rows(self, doc_id, key):
        self.read.append(doc_id)
        if doc_id in self.broken:
            raise edinet.EdinetError("HTTP 500")
        return self.rows


def run(state, api, now="2026-12-28T16:00:00", **kw):
    return update(state, "k", at(now), api=api, sleep=lambda s: None, **kw)


class ListTest(unittest.TestCase):
    def test_error_in_a_200_response_is_not_an_empty_day(self):
        for body in ({"StatusCode": 401, "message": "Access denied"}, {"metadata": {"status": "400"}}):
            with self.assertRaises(edinet.EdinetError):
                edinet.list_documents("2026-12-28", "k", get=lambda *a: json.dumps(body).encode())
        ok = json.dumps({"metadata": {"status": "200"}, "results": []}).encode()
        self.assertEqual(edinet.list_documents("2026-12-28", "k", get=lambda *a: ok), [])

    def test_four_categories(self):
        kinds = {k: (edinet.to_item(doc(kind=k)) or {}).get("cat") for k in ("350", "220", "180", "120", "160", "030")}
        self.assertEqual(kinds, {"350": "holders", "220": "buybacks", "180": "events",
                                 "120": "results", "160": "results", "030": None})

    def test_unlisted_and_withdrawn_are_skipped(self):
        self.assertIsNone(edinet.to_item(doc(secCode=None)))
        self.assertIsNone(edinet.to_item(doc(withdrawalStatus="2")))

    def test_holder_code_is_not_mistaken_for_the_target_company(self):
        item = edinet.to_item(doc(kind="350", secCode="86040", filerName="大株主証券"))
        self.assertIsNone(item["code"])
        self.assertIsNone(item["company"])


class ReadTest(unittest.TestCase):
    def test_zip_csv(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            text = "\r\n".join("\t".join(f'"{c}"' for c in r) for r in [HEAD, ["a:B", "", "C", "", "", "", "", "", "1\n2"]])
            z.writestr("XBRL_TO_CSV/jpcrp.csv", text.encode("utf-16"))
            z.writestr("XBRL_TO_CSV/jpaud.csv", text.encode("utf-16"))
        rows = edinet.fetch_rows("S1", "k", get=lambda *a: buf.getvalue())
        self.assertEqual([(r["要素ID"], r["値"]) for r in rows], [("a:B", "1\n2")])
        with self.assertRaises(edinet.EdinetError):
            edinet.fetch_rows("S1", "k", get=lambda *a: b'{"StatusCode":404}')

    def test_joint_holding_uses_the_total(self):
        name = "jplvh_cor:HoldingRatioOfShareCertificatesEtc"
        rows = [row(name, "FilingDateInstant_Holder1Member", "0.03"), row(name, "FilingDateInstant_Holder2Member", "0.04")]
        self.assertIsNone(edinet.read_holder(rows)["ratio"])  # 合計が無ければ推測しない
        self.assertEqual(edinet.read_holder(rows + [row(name, "FilingDateInstant", "0.07")])["ratio"], 7.0)
        self.assertEqual(edinet.read_holder(rows[:1])["ratio"], 3.0)

    def test_results_do_not_mix_consolidated_and_single(self):
        sales, profit = "jpcrp_cor:NetSalesSummaryOfBusinessResults", "jpcrp_cor:NetIncomeLossSummaryOfBusinessResults"
        single = [row(sales, "CurrentYearDuration_NonConsolidatedMember", "50"),
                  row(profit, "CurrentYearDuration_NonConsolidatedMember", "5")]
        both = single + [row(sales, "CurrentYearDuration", "100"), row(sales, "Prior1YearDuration", "80")]
        self.assertEqual(edinet.read_results(both), {"sales": [100, 80], "operating": None, "profit": None, "basis": "連結"})
        self.assertEqual(edinet.read_results(single)["basis"], "単体")

    def test_event_reason(self):
        rows = [row("jpcrp-esr_cor:ReasonForFilingTextBlock", "", "１【提出理由】 当社の代表取締役の異動がありましたので、報告する。")]
        got = edinet.read_event(rows)
        self.assertEqual(got["kind"], "代表者の交代")
        self.assertTrue(got["reason"].startswith("当社の"))
        self.assertIsNone(edinet.read_event([])["kind"])
        tagged = [row("jpcrp-esr_cor:ReasonForFilingTextBlock", "", "インドに子会社を設立することを決議した。"),
                  row("jpcrp-esr_cor:ChangesInParentCompaniesOrSpecifiedSubsidiariesTextBlock", "", "名称")]
        self.assertEqual(edinet.read_event(tagged)["kind"], "子会社の取得・異動")


class UpdateTest(unittest.TestCase):
    def test_failed_day_keeps_old_items_and_is_reported(self):
        first = run({}, FakeApi({"2026-12-28": [doc()]}))
        second = run(first, FakeApi({}, broken=["2026-12-28"]), "2026-12-28T17:00:00")
        self.assertEqual([i["id"] for i in second["items"]], ["S1"])
        self.assertEqual(len(second["errors"]), 1)
        self.assertEqual(second["fetched_at"], first["fetched_at"])

    def test_each_document_is_read_once(self):
        api = FakeApi({"2026-12-28": [doc()]})
        run(run({}, api), api, "2026-12-28T17:00:00")
        self.assertEqual(api.read, ["S1"])

    def test_unreadable_document_is_retried_then_marked(self):
        api, state = FakeApi({"2026-12-28": [doc()]}, broken=["S1"]), {}
        for _ in range(4):
            state = run(state, api)
        self.assertEqual(api.read, ["S1"] * 3)
        self.assertEqual(state["items"][0]["state"], "error")

    def test_yesterday_is_read_again_after_the_day_ends(self):
        api = FakeApi({"2026-12-28": []})
        state = run({}, api)
        self.assertNotIn("2026-12-28", state["done"])
        api.days["2026-12-28"] = [doc()]
        self.assertEqual(len(run(state, api, "2026-12-29T09:30:00")["items"]), 1)

    def test_old_and_withdrawn_items_leave(self):
        state = run({}, FakeApi({"2026-12-28": [doc()]}))
        gone = run(state, FakeApi({"2026-12-28": [doc(withdrawalStatus="2")]}))
        self.assertEqual(gone["items"], [])
        self.assertEqual(run(state, FakeApi({}), "2027-01-20T10:00:00")["items"], [])

    def test_monthly_buyback_reports_are_kept_longer(self):
        docs = {"2026-12-01": [doc("B1", "220"), doc("E1", "180")]}
        docs["2026-12-01"] = [{**d, "submitDateTime": "2026-12-01 10:00"} for d in docs["2026-12-01"]]
        self.assertEqual([i["id"] for i in run({}, FakeApi(docs))["items"]], ["B1"])

    def test_due(self):
        self.assertTrue(due(at("2026-12-28T10:30:00"), "2026-12-28T09:30:00+09:00"))
        self.assertFalse(due(at("2026-12-28T10:00:00"), "2026-12-28T09:30:00+09:00"))
        self.assertFalse(due(at("2026-12-28T22:00:00"), None))
        self.assertFalse(due(at("2026-12-27T10:30:00"), None))  # 日曜
        self.assertTrue(due(at("2026-12-28T10:30:00"), "壊れた値"))


class PublishTest(unittest.TestCase):
    def test_key_never_reaches_messages_or_public_files(self):
        with self.assertRaises(edinet.EdinetError) as c:
            original, edinet.BASE = edinet.BASE, "http://127.0.0.1:9"
            try:
                edinet._get("/x", {}, "SECRET-KEY")
            finally:
                edinet.BASE = original
        self.assertNotIn("SECRET-KEY", str(c.exception))
        self.assertNotIn("Subscription-Key", (ROOT / "radar/index.html").read_text(encoding="utf-8"))

    def test_page_shows_source_and_escapes_text(self):
        page = (ROOT / "radar/index.html").read_text(encoding="utf-8")
        self.assertIn("出典：", page)
        self.assertIn("をもとに", page)
        self.assertNotRegex(page, r"innerHTML|insertAdjacentHTML|document\.write")

    def test_page_does_not_show_impossible_ratio_as_fact(self):
        # 実例(2026-12-28): 書類の比率が314.55%。提出者の記入がおかしい値を、そのまま大きく出していた
        page = (ROOT / "radar/index.html").read_text(encoding="utf-8")
        self.assertIn("d.ratio>100||d.before>100", page)

    def test_workflow_does_not_force_push_or_publish_from_a_pr(self):
        yml = (ROOT / ".github/workflows/radar.yml").read_text(encoding="utf-8")
        self.assertNotRegex(yml, r"push[^\n]*(--force|-f\b)")
        publish = yml[yml.index("- name: 公開"):]
        self.assertIn("github.event_name != 'pull_request'", publish)
        self.assertNotIn("group: update-dashboard", yml)  # ニュースの更新の順番待ちに入り込まない
        self.assertTrue(re.search(r"git add radar/data\.json\n", publish))


if __name__ == "__main__":
    unittest.main()
