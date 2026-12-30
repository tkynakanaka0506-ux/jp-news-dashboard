#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""開示レーダー(disclosure/・radar/)のテスト。ネット接続なしで動く。"""
import io
import json
import re
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

from newssite import statefile
from disclosure import archive, edinet, extract, history, verify, watch
from disclosure.build import JST, due, losses, update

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
        self.days, self.rows, self.broken, self.read, self.text = days, list(rows), set(broken), [], ""

    def list_documents(self, day, key):
        if day in self.broken:
            raise edinet.EdinetError("HTTP 500")
        return self.days.get(day, [])

    def fetch_rows(self, doc_id, key):
        self.read.append(doc_id)
        if doc_id in self.broken:
            raise edinet.EdinetError("HTTP 500")
        return self.rows

    def fetch_text(self, doc_id, key):
        if "text" in self.broken:
            raise edinet.EdinetError("HTTP 500")
        return self.text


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


def text_rows(**blocks):
    return [row(f"jpcrp_cor:{name}TextBlock", "", value) for name, value in blocks.items()]


BOARD = "AcquisitionsByResolutionOfBoardOfDirectorsMeeting"
TABLE = ("（２）【取締役会決議による取得の状況】2026年11月30日現在 区分株式数（株）価額の総額（円）取締役会（2026年８月５日）での決議状況"
         "（取得期間 2026年８月６日～2027年３月31日）{max}報告月における取得自己株式（取得日）{days}計－{month}"
         "報告月末現在の累計取得自己株式{total}自己株式取得の進捗状況（％）55.678.2（注）")


def buyback(limit="800,0001,200,000,000", days="11月２日4,6009,046,600 ", month="208,000454,496,000",
            total="444,900938,635,400"):
    return edinet.read_buyback(text_rows(**{BOARD: TABLE.format(max=limit, days=days, month=month, total=total)}))


class BuybackTest(unittest.TestCase):
    """表は区切りのない文字列で届く。書き方は2026年12月の実際の書類(56件)で確かめたもの。"""

    def test_joined_table_is_split_into_shares_and_yen(self):
        got = buyback()
        self.assertEqual(got["asof"], "2026-11-30")
        self.assertEqual(got["plans"], [{"from": "2026-08-06", "to": "2027-03-31", "max": [800000, 1200000000],
                                         "month": [208000, 454496000], "total": [444900, 938635400]}])

    def test_written_variations(self):
        for text, want in [("10,000,000(上限)50,000,000,000(上限)", [10000000, 50000000000]),
                           ("1,200,000株を上限とする5,000,000,000円を上限とする", [1200000, 5000000000]),
                           ("―――", [0, 0]), (" ――", [0, 0]), ("―00", [0, 0]), ("3001,357,300", [300, 1357300])]:
            self.assertEqual(extract.pair(extract.clean(text)), want, text)

    def test_ambiguous_or_missing_numbers_are_not_guessed(self):
        for text in ("", "123456", "1,2345,678x", "100200", "5,000"):
            self.assertIsNone(extract.pair(text), text)

    def test_numbers_that_contradict_each_other_are_dropped(self):
        self.assertIsNone(buyback(month="900,0002,000,000,000")["plans"][0]["month"])  # 1か月分が累計より多い
        self.assertIsNone(buyback(limit="1,0002,000,000")["plans"][0]["total"])  # 累計が上限を大きく超える

    def test_one_day_purchase_and_two_plans(self):
        one = TABLE.replace("2026年８月６日～2027年３月31日", "2026年11月10日").format(
            max="30,00086,340,000", days="", month="30,00086,340,000", total="30,00086,340,000")
        two = TABLE.format(max="800,0001,200,000,000", days="", month="－", total="444,900938,635,400")
        got = edinet.read_buyback(text_rows(**{BOARD: one + two}))["plans"]
        self.assertEqual([p["to"] for p in got], ["2027-03-31", "2026-11-10"])
        self.assertEqual(got[1]["from"], "2026-11-10")

    def test_other_ways_companies_write_the_same_table(self):
        # 2026-12-29の本番で読めなかった33件の書き方(三菱UFJ・キッコーマン・清水建設・日清製粉など)
        want = {"from": "2026-08-06", "to": "2027-03-31", "max": [800000, 1200000000],
                "month": [208000, 454496000], "total": [444900, 938635400]}
        text = TABLE.format(max="800,0001,200,000,000", days="", month="208,000454,496,000", total="444,900938,635,400")
        period = "（取得期間 2026年８月６日～2027年３月31日）"
        for old, new in [("累計取得自己株式", "累積取得自己株式"), ("での決議状況", "における決議状況"),
                         ("2027年３月31日）", "2027年３月31日。ただし、決算期（四半期を含む）末日を除く）"),
                         (period, "（取得期間 令和８年８月６日～令和９年３月31日）"), ("取得期間", "取得日"),
                         (period + "800,0001,200,000,000", "800,0001,200,000,000" + period)]:
            self.assertIn(old, text)
            self.assertEqual(edinet.read_buyback(text_rows(**{BOARD: text.replace(old, new)}))["plans"], [want], new)
        typo = edinet.read_buyback(text_rows(**{BOARD: text.replace("2027年３月31日", "20276年３月31日")}))["plans"][0]
        self.assertEqual(typo, {**want, "to": None})
        none = text.replace("計－208,000454,496,000", "－00").replace("444,900938,635,400", "00").replace("55.678.2", "")
        self.assertEqual(edinet.read_buyback(text_rows(**{BOARD: none}))["plans"], [{**want, "month": [0, 0], "total": [0, 0]}])

    def test_blank_limit_uses_the_written_progress(self):
        got = buyback(limit="")["plans"][0]
        self.assertEqual((got["max"], got["rate"]), (None, [55.6, 78.2]))

    def test_mismatch_with_the_written_progress_is_marked(self):
        self.assertNotIn("check", buyback()["plans"][0])
        self.assertTrue(buyback(total="244,900538,635,400")["plans"][0]["check"])

    def test_nothing_to_report_is_not_zero_yen(self):
        got = edinet.read_buyback(text_rows(**{BOARD: "該当事項はありません。"}))
        self.assertEqual((got["plans"], got["nothing"]), (None, True))
        broken = edinet.read_buyback(text_rows(**{BOARD: "2026年11月30日現在 想定していない書き方"}))
        self.assertEqual((broken["plans"], broken["nothing"]), (None, None))  # 読めないことと、記載なしを混ぜない

    def test_issued_shares_and_retired_shares(self):
        got = edinet.read_buyback(text_rows(
            HoldingOfTreasuryShares="報告月末日における保有状況株式数（株）発行済株式総数（自己株式を除く）18,791,215保有自己株式数341,329（注）",
            DisposalsOfTreasuryShares="消却の処分を行った取得自己株式（消却日） 11月12日42,600,0006,700,991,719計－42,600,0006,700,991,719合併、株式交換"))
        self.assertEqual((got["issued"], got["own"], got["retired"]), (18791215, 341329, [42600000, 6700991719]))


LAW = "金融商品取引法第24条の５第４項及び企業内容等の開示に関する内閣府令第19条第２項第９号の規定に基づき、本臨時報告書を提出するものであります。"


class EventTest(unittest.TestCase):
    def event(self, reason="", **blocks):
        return edinet.read_event(text_rows(ReasonForFiling="１【提出理由】 " + reason, **blocks))

    def test_kind_comes_from_the_official_item_name(self):
        got = self.event("当社は、契約を締結しましたので、" + LAW, FinancialCovenants="（3）債務の元本の額 24,910百万円 弁済期限")
        self.assertEqual((got["kind"], got["text"]), ("借り入れの条件", "元本249億1,000万円の借り入れに、財務の条件が付いた"))

    def test_legal_boilerplate_is_removed(self):
        got = self.event("当社は、2026年12月22日開催の取締役会において、本社を移転することについて決議いたしましたので、" + LAW)
        self.assertEqual(got["text"], "本社を移転することを決議しました")
        self.assertEqual(got["kind"], "その他")
        self.assertIsNone(edinet.read_event([])["text"])

    def test_shareholder_change_shows_who_and_how_much(self):
        body = ("(1)当該異動に係る主要株主の名称主要株主でなくなるもの 三菱商事株式会社 (2)当該異動の前後における当該主要株主の"
                "所有議決権の数及びその総株主等の議決権に対する割合 所有議決権の数総株主等の議決権に対する割合"
                "異動前(2026年９月30日)56,812個15.21％異動後０個0.00％")
        self.assertEqual(self.event("", ChangesInMajorShareholder=body)["text"],
                         "三菱商事株式会社が主要株主でなくなった(15.21%→0.00%)")

    def test_subsidiary_direction(self):
        body = ("特定子会社の名称、住所 ① 名称 ：株式会社オコジョ ② 住所 ：東京都 (2) 総株主等の議決権に対する割合 "
                "異動前{0} 異動後{1} (3)")
        tag = "ChangesInParentCompaniesOrSpecifiedSubsidiaries"
        for before, after, want in (("：－", "：100％", "株式会社オコジョが子会社になる(議決権100%)"),
                                    ("：100％", "：－％", "株式会社オコジョが子会社でなくなる(議決権100%→0%)")):
            self.assertEqual(self.event("", **{tag: body.format(before, after)})["text"], want)

    def test_rejected_proposal_is_flagged_but_boilerplate_is_not(self):
        body = "第１号議案 定款一部変更の件 第２号議案 取締役５名選任の件 {}"
        plain = self.event("", ResolutionOfShareholdersMeeting=body.format("決議事項の可決又は否決が明らかになったため"))
        self.assertEqual((plain["kind"], plain["text"], plain["flag"]), ("総会の結果", "定款一部変更、取締役5名選任", None))
        lost = self.event("", ResolutionOfShareholdersMeeting=body.format("第２号議案804,94546.90否決"))
        self.assertEqual(lost["flag"], "否決された議案あり")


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

    def test_items_read_in_an_old_way_are_read_again_once(self):
        # 自社株買いは以前、中身を読まずに"none"で保存していた。読み方を変えても取り込み済みの分が古いまま残らないこと
        api = FakeApi({"2026-12-28": [doc("B1", "220"), doc("H1", "350"), doc("B2", "220", csvFlag="0")]})
        state = run({}, api)
        for i in state["items"]:
            if i["id"] != "B2":
                i.pop("v")
                i["state"] = "none" if i["id"] == "B1" else "ok"
        api.read.clear()
        again = run(run(state, api), api)
        self.assertEqual(sorted(api.read), ["B1", "H1"])  # 2回更新しても、読み直しは1回ずつ
        self.assertEqual({i["id"]: i["state"] for i in again["items"]}, {"B1": "ok", "H1": "ok", "B2": "none"})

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

    def test_page_tells_unread_from_nothing_bought(self):
        page = (ROOT / "radar/index.html").read_text(encoding="utf-8")
        for text in ("は買っていません", "買い付けの金額を読み取れませんでした", "中身を読み取り中です", "中身を読み取れませんでした"):
            self.assertIn(text, page)

    def test_page_motion_is_safe_and_light(self):
        page = (ROOT / "radar/index.html").read_text(encoding="utf-8")
        # 数え上げるのは件数だけ。金額や比率の途中の値を、本当の値と見間違えさせない
        calls = re.findall(r"(?<!function )\bcount\(([^;]+?)\);", page)
        self.assertEqual(sorted(calls), ["hub.querySelector('b'),n,first?900:450", "num,all.length", "v,hit"])
        self.assertIn("prefers-reduced-motion:reduce", page[:page.index("</style>")])
        self.assertIn("calm.matches", page[page.index("function rise("):page.index("function count(")])
        self.assertIn("new IntersectionObserver", page)  # 見えていないときは回転を止める
        self.assertNotRegex(page, r"<script[^>]+src=")  # 外部の部品を読み込まない

    def test_dial_regroups_and_opens_the_real_document(self):
        page = (ROOT / "radar/index.html").read_text(encoding="utf-8")
        jump = page[page.index("function jump("):page.index("// 見えていないときは回転を止める")]
        # 絞り込みや検索で隠れていても、押した点の書類が必ず一覧に出る
        for part in ("!keep(i)", "'すべて'", "$('q').value=''", "opened.add(i.id)"):
            self.assertIn(part, jump)
        # 分類を選んだときの件数は、実際のデータから数える
        self.assertIn("data.items.filter(i=>i.cat===mode).length", page)

    def test_dial_images_exist_and_selection_color_is_not_a_change_color(self):
        page = (ROOT / "radar" / "index.html").read_text(encoding="utf-8")
        for name in ("core.webp", "core-lights.webp", "core-aura.webp"):
            self.assertIn(name, page)
            path = ROOT / "radar" / name
            self.assertEqual(path.read_bytes()[8:12], b"WEBP")
            self.assertLess(path.stat().st_size, 200_000)
        # 分類や選択の色に、増減の緑・赤や注意の琥珀を使わない
        self.assertIn(".sel{--c:var(--hot)", page)
        # スマホの小さな計器(幅138px)でも、4桁の件数が中央の円(幅の約35%)に収まる大きさにする
        self.assertLessEqual(int(re.search(r"\.hub b\{font-size:(\d+)px", page)[1]) * 2.6, 138 * .35)
        # 題名は文字のまま持ち、既製の書体で組む。標準の書体で一瞬出さない(display=block)
        self.assertIn('<h1><span class="kj">開示</span><span class="kn">レーダー</span></h1>', page)
        self.assertRegex(page, r"IBM\+Plex\+Sans\+JP:wght@700&display=block")
        lockup = page[page.index("/* 題名のロゴ"):page.index(".lead{margin-top")]
        self.assertNotIn("text-shadow", lockup)  # 文字をぼかして光らせない(漢字が潰れる)
        self.assertNotIn("infinite", lockup)  # 動くのは開いたときの一度だけ
        # 更新が止まっているのに LIVE と出さない
        self.assertIn("body:has(.status[data-s=bad]) .strip i{display:none}", lockup)
        # オーラは文字より後ろ(前に出すと会社の件数や更新時刻の色が濁る)
        self.assertRegex(page, r"\.dial \.aura\{z-index:-1;")
        # オーラの明るい所を、一定の速さで回さない(「回ってるだけ」と言われた)
        flow = page[page.index("const FLOW="):page.index("function breathe(")]
        self.assertIn("float glow(vec2 d,float k)", flow)
        self.assertNotRegex(flow, r"turn\([^;]*\bt\s*[*)]")
        # 太すぎる文字を使わない(素人っぽく見える)
        self.assertLessEqual(max(map(int, re.findall(r"font(?:-weight)?:(\d00)\b", page))), 700)
        for name in ("holders", "buybacks", "events", "results"):
            self.assertNotIn(f"--{name}:", page)
        # 数字と一覧は灯りの演出を待たずに読める
        self.assertEqual(set(re.findall(r"\.lit \.([a-z]+)", page)), {"aura", "glow", "sweep", "arc", "wire", "lines"})

    def test_hud_parts_avoid_plain_boxes_and_do_not_stick_on_touch(self):
        page = (ROOT / "radar" / "index.html").read_text(encoding="utf-8")
        css = page[:page.index("</style>")]
        # 普通の角丸や、全周を均等に光らせる枠を戻さない(「AIっぽい管理画面」と言われた原因)
        self.assertNotRegex(css, r"border-radius:(?!0|50%)")
        self.assertNotRegex(css, r"[;{]border:1px solid")
        # 指で触ったあとに光が残らないよう、六角の板と行のhoverはカーソルのある機器だけにする
        outside = re.sub(r"@media\(hover:hover\)\{.*\n", "", css)
        self.assertNotRegex(outside, r"\.hex:hover|\.item:hover|button:hover>")
        # パネルの枠はaugmented-ui。外のサイトから読み込まず同梱し、著作権の表示を残す(BSD-2-Clause)
        self.assertIn('<link rel="stylesheet" href="augmented-ui.min.css">', page)
        self.assertIn("Copyright (c) James0x57", (ROOT / "radar/augmented-ui.min.css").read_text(encoding="utf-8"))
        self.assertIn("BSD 2-Clause", (ROOT / "radar/augmented-ui.LICENSE.txt").read_text(encoding="utf-8"))
        # 飾りの英字は読み上げない
        self.assertIn("tag.setAttribute('aria-hidden','true')", page)
        for part in ('<div class="over" aria-hidden="true">', '<div class="under" aria-hidden="true">'):
            self.assertIn(part, page)

    def test_plus_is_red_and_minus_is_green(self):
        # 日本の株式の慣習に合わせる(利用者の希望)。動作状態の緑=正常・赤=停止は別の意味なので変えない
        page = (ROOT / "radar" / "index.html").read_text(encoding="utf-8")
        self.assertIn("--plus:var(--red);--minus:var(--emerald);", page)
        self.assertIn(".up{color:var(--plus)!important}.down{color:var(--minus)!important}", page)
        self.assertIn("holders:[[1,'plus'],[2,'minus'],", page)
        self.assertIn("results:[[1,'plus'],[2,'minus']]", page)
        self.assertIn(".status[data-s=ok]{--k:var(--emerald)}", page)

    def test_status_does_not_claim_to_be_fine_when_data_is_missing(self):
        page = (ROOT / "radar/index.html").read_text(encoding="utf-8")
        status = page[page.index("function status()"):page.index("function notice(")]
        for word in ("OFFLINE", "DELAYED", "PARTIAL", "OPERATIONAL"):
            self.assertIn(word, status)
        self.assertIn("data.fetched_at", status)

    def test_company_page_opens_by_url_and_returns_to_the_same_place(self):
        page = (ROOT / "radar/index.html").read_text(encoding="utf-8")
        # 会社ページの目印(#c/コード)が、分類の目印(#holders など)とぶつからない
        self.assertIn("location.hash.match(/^#c\\/([0-9A-Z]{4})(?:\\/([0-9A-Z]+))?$/)", page)
        route = page[page.index("function route()"):page.index("const TITLE=")]
        for part in ("left=scrollY", "scrollTo(0,left)", "document.title=TITLE"):
            self.assertIn(part, route)
        # スマホ用の「分類は1つずつ」「計器の内訳を隠す」指定が、会社ページまで隠していた(2026-12-29)
        phone = page[page.index("@media(max-width:719px)"):page.index("@media(prefers-reduced-motion:reduce)")]
        self.assertIn("main>section{display:none}main>section.on{display:block}", phone)
        self.assertNotRegex(phone, r"(?<!main>)section\{display:none|(?m:^ \.stat,)|(?<!main )\.head h2,")
        # 会社名と星は、行を開くボタンの外に置く(ボタンの中にボタンを入れない)
        self.assertIn("face.append(b)", page)
        self.assertIn("a.href='#c/'+i.code", page)
        # 隠れている一覧と会社ページで、同じ書類の部品の番号(id)が重ならない
        self.assertIn("fold.id=(firm?'f-':'d-')+i.id", page)
        self.assertIn("if(!data||firm)return;", page)

    def test_favorites_stay_in_this_browser(self):
        page = (ROOT / "radar/index.html").read_text(encoding="utf-8")
        part = page[page.index("// お気に入り: "):page.index("// 新着の受け取り(RSS)")]
        self.assertEqual(part.count("try{"), 2)  # 保存できない設定でも、画面は止めない
        self.assertNotRegex(part, r"fetch\(|sendBeacon|XMLHttp")
        self.assertEqual(len(re.findall(r"\bfetch\(", page)), 2)  # 通信はデータと会社別の履歴の読み込みだけ
        self.assertIn('href="rss/all.xml"', page)  # RSSリーダーがサイトのURLだけで見つけられるようにする
        # お気に入りだけを見ているとき、最初から選ばれている「総会の結果を除く」で隠さない
        self.assertIn("(q||favOnly)&&c==='events'", page)
        self.assertIn("登録はこのブラウザの中にだけ保存されます", part)

    def test_workflow_does_not_force_push_or_publish_from_a_pr(self):
        yml = (ROOT / ".github/workflows/radar.yml").read_text(encoding="utf-8")
        self.assertNotRegex(yml, r"push[^\n]*(--force|-f\b)")
        publish = yml[yml.index("- name: 公開"):]
        self.assertIn("github.event_name != 'pull_request'", publish)
        self.assertNotIn("group: update-dashboard", yml)  # ニュースの更新の順番待ちに入り込まない
        self.assertTrue(re.search(r"git add radar/data\.json radar/history radar/rss disclosure/archive\n", publish))


class EventReadingTest(unittest.TestCase):
    """元の書類との照合(2026-12-29、出来事470件)で見つかった読み違いを、二度と出さない。"""

    def read(self, tag, body, reason="当社は、下記のとおり報告するものであります。"):
        rows = [row("jpcrp-esr_cor:ReasonForFilingTextBlock", "FilingDateInstant", reason), row(f"jpcrp-esr_cor:{tag}TextBlock", "FilingDateInstant", body)]
        return edinet.read_event(rows)

    def test_wrong_tag_does_not_decide_the_kind(self):
        got = self.read("ChangeInIndependentAuditors", "第1号議案 剰余金の処分の件 配当 第2号議案 取締役10名選任の件",
                        "2026年12月23日開催の当社第72期定時株主総会において、決議事項が決議されましたので、提出するものであります。")
        self.assertEqual((got["kind"], got["text"]), ("総会の結果", "剰余金の処分、取締役10名選任"))

    def test_leader_names_and_role_changes(self):
        got = self.read("ChangesInRepresentativeDirectors", "代表取締役でなくなる者氏名(生年月日)所有株式数平井 良典(1959年8月19日生)取締役"
                        "代表取締役2027年3月30日49,640株倉田 英之(1961年11月11日生)―代表取締役16,095株")
        self.assertEqual(got["text"], "平井 良典が代表を退任、倉田 英之が代表を退任")
        got = self.read("ChangesInRepresentativeDirectors", "1 新任代表取締役 新たに代表取締役になる者氏名(生年月日)いちかわ しんじ市川 伸二(1979年9月28日)代表取締役社長8,000株"
                        " 2 役職変更となる代表取締役氏名(生年月日)のぐち かずてる野口 和輝(1970年1月2日)代表取締役会長")
        self.assertEqual(got["text"], "市川 伸二が代表に就任、野口 和輝は代表のまま役職を変更")

    def test_impact_shows_both_gain_and_loss(self):
        got = self.read("EventWithSignificantEffectsOnFinancialPosition", "(2)当該事象の内容 補助金を受領しました。(3)当該事象の損益に与える影響額 "
                        "2027年3月期の個別決算において国庫補助金3,207百万円を特別利益として、固定資産圧縮損2,626百万円を特別損失として計上します。")
        self.assertTrue(got["text"].startswith("国庫補助金 32億700万円(単体)、固定資産圧縮損 26億2,600万円(単体)"), got["text"])

    def test_impact_amounts_in_mixed_units_and_order(self):
        tag = "EventWithSignificantEffectsOnFinancialPosition"
        for body, expected in (("契約損失引当金戻入額489億7百万円を特別利益に計上", "契約損失引当金戻入額 489億700万円"),
                               ("退職給付信託返還益約162億円を特別利益に計上", "退職給付信託返還益 162億円"),
                               ("1,268百万円の関係会社株式売却益を計上", "関係会社株式売却益 12億6,800万円")):
            self.assertTrue(self.read(tag, "当該事象の損益に与える影響額 " + body)["text"].startswith(expected), body)

    def test_no_effect_on_group_is_said_only_when_written(self):
        tag = "EventWithSignificantEffectsOnFinancialPosition"
        body = "当該事象の損益に与える影響額 個別決算において、受取配当金600百万円を営業外収益に計上します。"
        self.assertNotIn("影響なし", self.read(tag, body)["text"])
        self.assertIn("連結の業績には影響なし", self.read(tag, body + "なお、連結損益への影響はありません。")["text"])

    def test_loan_amounts_and_breached_conditions(self):
        tag = "FinancialCovenants"
        for body, expected in (("(変更前)借入金額800百万円(変更後)借入金額775百万円", "元本7億7,500万円の借り入れに、財務の条件が付いた"),
                               ("既存借入額3,000百万円を返済し、新たに9,500百万円の借入", "元本95億円の借り入れに、財務の条件が付いた"),
                               ("社債の発行価額の総額 200,000,000円", "2億円の社債に、財務の条件が付いた"),
                               ("借入金額 500百万円 (4) 財務上の特約に定める事由の発生があった場合の内容", "財務の条件に触れる事由が発生した(元本5億円の借り入れ)")):
            self.assertEqual(self.read(tag, body, "財務上の特約が付された契約について報告します。")["text"], expected)

    def test_auditor_without_predecessor_and_without_staff_names(self):
        tag = "ChangeInIndependentAuditors"
        self.assertEqual(self.read(tag, "選任する監査公認会計士等の名称あおい監査法人 (2)当該異動の年月日")["text"], "あおい監査法人を選任")
        self.assertEqual(self.read(tag, "1 選任する監査公認会計士等の名称あおい監査法人 公認会計士 丸木 章道2 退任する監査公認会計士等の名称"
                                        "監査法人やまぶき 公認会計士 森田 正俊 (2)当該異動の年月日")["text"], "監査法人やまぶきからあおい監査法人へ")

    def test_long_text_is_cut_at_a_comma(self):
        self.assertEqual(extract.cut("あ" * 80 + "、" + "い" * 80, 100), "あ" * 80 + "…")

    def test_ifrs_sales_are_read(self):
        rows = [row("jpigp_cor:NetSalesIFRS", "CurrentYearDuration", "28292933000"), row("jpigp_cor:NetSalesIFRS", "Prior1YearDuration", "20000000000")]
        self.assertEqual(edinet.read_results(rows)["sales"], [28292933000, 20000000000])


class FixTest(unittest.TestCase):
    """訂正書類の「いつの書類の、どこを直したか」。文は2026年12月の実際の書類から(会社名は省略)。"""

    def test_listed_places_and_original_date(self):
        self.assertEqual(extract.read_fix("1【有価証券報告書の訂正報告書の提出理由】 2026年12月17日に提出いたしました第50期有価証券報告書の"
            "「関係会社の状況」において記載漏れがありました。2【訂正事項】 第一部 企業情報 第1 企業の概況 4 関係会社の状況 "
            "3【訂正箇所】 訂正箇所は下線を付して表示しております。(訂正前) 注記 貸借対照表"),
            {"text": "関係会社の状況", "of": "2026-12-17"})

    def test_board_date_is_not_taken_as_the_original_date(self):
        got = extract.read_fix("【臨時報告書の訂正報告書の提出理由】 当社は、2026年12月1日開催の取締役会において決議し、臨時報告書を提出しました。"
                               "2【訂正事項】 (7)提出会社が取得する手取金の総額並びに使途ごとの内容 3【訂正箇所】")
        self.assertEqual(got, {"text": "調達額と使い道"})

    def test_document_without_a_list_uses_headings_before_each_quote(self):
        got = extract.read_fix("2026年11月26日付けで提出した臨時報告書を訂正します。【訂正箇所】 2.新株予約権の発行数 (訂正前) 7,044個 (訂正後) 6,814個 "
                               "3.新株予約権の発行価格 (訂正前) 未定 (訂正後) 1円 発行価額の総額 (訂正前) 未定 (訂正後) 2円")
        self.assertEqual(got["text"], "発行数、発行価格、発行の総額")

    def test_words_inside_a_long_heading_are_not_reported(self):
        # 実例: 見出しの引用の奥にある「代表者の氏名、事業の内容」を、直した所として出していた
        got = extract.read_fix("【訂正箇所】 訂正箇所は下線を付して表示しております。(訂正前) (1)本株式移転において、提出会社の他に株式移転完全子会社となる会社が"
                               "ある場合における当該他の株式移転完全子会社となる会社についての事項 商号、代表者の役職氏名、事業の内容 (訂正後) 同じ")
        self.assertEqual(got, {})

    def test_holder_report(self):
        got = extract.read_fix("【訂正事項】 訂正される報告書名 変更報告書 No.3 訂正される報告書の報告義務発生日 2026年12月17日 訂正箇所 下記参照 "
                               "(訂正前) 第2【提出者に関する事項】 (5)【最近60日間の取得又は処分の状況】 2026年12月14日 新株予約権 (訂正後) 省略", True)
        self.assertEqual(got, {"text": "最近60日の売買"})  # 売買の日や基準日を、提出日と取り違えない

    def test_quoted_headings_and_withdrawal(self):
        # 実例: 1つ目の引用(最近60日)を見落とし、2つ目だけを出していた
        got = extract.read_fix("【訂正事項】 訂正箇所 以下のとおり。(訂正前) 第2【提出者に関する事項】 1【提出者(大量保有者)/1】 (5)【最近60日間の取得又は処分の状況】 数量 "
                               "(訂正後) 省略 (訂正前) 第2【提出者に関する事項】 (7)【保有株券等の取得資金】 1【取得資金の内訳】 0 (訂正後) 1", True)
        self.assertEqual(got, {"text": "最近60日の売買、取得の資金"})
        # 理由の文の「保有割合が増加」を、直した欄と取り違えない
        got = extract.read_fix("【訂正事項】 訂正箇所 表紙 <訂正前> 提出書類 変更報告書 No.1 変更報告書提出事由 株券等保有割合が1%以上増加したため <訂正後> 省略", True)
        self.assertEqual(got, {"text": "報告書の番号、提出の理由"})
        got = extract.read_fix("【訂正事項】 訂正箇所 記載事項訂正のため、取り下げ", True)
        self.assertEqual(got, {"gone": True})

    def test_html_reader_skips_audit_report_and_full_text(self):
        body = io.BytesIO()
        with zipfile.ZipFile(body, "w") as z:
            z.writestr("XBRL/PublicDoc/0101010.htm", "<title>x</title><p>2【訂正事項】</p>&nbsp;沿革")
            z.writestr("XBRL/PublicDoc/0000000_header_ixbrl.htm", "全文")
            z.writestr("XBRL/AuditDoc/0000001.htm", "監査")
        text = edinet.fetch_text("S1", "k", get=lambda *a: body.getvalue())
        self.assertEqual(extract.clean(text), "2【訂正事項】 沿革")

    def test_original_document_date_wins_and_numbers_survive_a_missing_text(self):
        rows = [row("jpdei_cor:IdentificationOfDocumentSubjectToAmendmentDEI", "FilingDateInstant", "S1")]
        api = FakeApi({"2026-12-28": [doc("S2", "190")], "2026-12-25": [doc(submitDateTime="2026-12-25 15:00")]}, rows)
        api.text = "2026年12月24日に提出した臨時報告書 【訂正事項】 沿革 【訂正箇所】"
        got = {i["id"]: i for i in run({}, api)["items"]}
        self.assertEqual(got["S2"]["fix"], {"text": "沿革", "of": "2026-12-25", "id": "S1"})
        self.assertNotIn("fix", got["S1"])
        api.broken, state = {"text"}, {}
        for _ in range(3):
            state = run(state, api)
        self.assertEqual([(i["state"], i.get("fix")) for i in state["items"] if i["id"] == "S2"], [("ok", {"of": "2026-12-25", "id": "S1"})])

    def test_page_shows_the_correction_first(self):
        page = (ROOT / "radar/index.html").read_text(encoding="utf-8")
        self.assertIn("if(i.fixed)face.append(fixed(i));body(i,face)", page)
        self.assertIn("if(i.fix?.gone)i.detail={}", page)  # 取り下げた書類の比率を、有効な数字のように出さない
        self.assertIn("const end=i.period||i.title.match(", page)  # 何期も並ぶ訂正で、どの期かが分かる


def holding(doc_id, at, ratio, before=None, on=None, by="E1", **extra):
    return {"id": doc_id, "cat": "holders", "at": at, "filer": "テスト投資", "by": by, "code": "1001", "state": "ok",
            "detail": {k: v for k, v in (("ratio", ratio), ("before", before), ("on", on)) if v is not None}, **extra}


class HistoryTest(unittest.TestCase):
    def test_points_are_placed_on_the_day_the_ratio_changed(self):
        # 実例(2026-12-25): 6回分の変更を1分おきに出した株主。提出日で並べると、推移が1点に潰れる
        got = history.trends([holding("A", "2026-12-25 16:07", 19.85, 19.99, "2026-10-01"), holding("B", "2026-12-25 16:12", 16.58, 19.85, "2026-12-20")])
        self.assertEqual(got[0]["points"], [["2026-10-01", 19.85], ["2026-12-20", 16.58]])
        self.assertEqual(got[0]["start"], 19.99)

    def test_missing_report_between_two_is_marked(self):
        # 実例(2026-12-30): 4.86%の次に集めた報告は「前回8.17%→7.65%」。1つ前と比べると、減ったのに「増」と出る
        rows = [holding("A", "2026-03-05 10:00", 4.86, 5.24, "2026-02-27"), holding("B", "2026-08-20 11:00", 7.65, 8.17, "2026-08-14")]
        self.assertEqual(history.trends(rows)[0]["gaps"], {1: 8.17})
        rows[1]["detail"]["before"] = 4.86
        self.assertNotIn("gaps", history.trends(rows)[0])

    def test_reports_of_the_same_day_are_not_a_gap(self):
        rows = [holding("A", "2026-03-05 10:00", 10, 11, "2026-03-01"), holding("B", "2026-03-06 10:00", 9, 10, "2026-03-05"), holding("C", "2026-03-06 10:01", 8, 9, "2026-03-05")]
        self.assertNotIn("gaps", history.trends(rows)[0])

    def test_a_date_after_the_filing_is_a_typo(self):
        self.assertEqual(history.trends([holding("A", "2026-12-25 16:07", 5, on="2027-12-20")])[0]["points"], [["2026-12-25", 5]])

    def test_collection_start_is_when_every_category_is_complete(self):
        with tempfile.TemporaryDirectory() as d:
            history.build([holding("A", "2026-12-16 10:00", 5), {**holding("B", "2026-11-25 10:00", None), "cat": "buybacks"}], Path(d) / "h", Path(d))
            self.assertEqual(json.loads((Path(d) / "h/1001.json").read_text(encoding="utf-8"))["since"], "2026-12-16")

    def test_corrections_replace_and_withdrawals_remove(self):
        a, b = holding("A", "2026-12-01 10:00", 10, on="2026-11-30"), holding("B", "2026-12-02 10:00", 9, on="2026-11-30", fix={"id": "A"})
        c = holding("C", "2026-12-03 10:00", 8, on="2026-11-30", fix={"id": "A"})
        self.assertEqual(history.trends([a, b, c])[0]["points"], [["2026-11-30", 8]])
        # 訂正だけの取り下げは元の値に戻し、元の書類の取り下げは推移から消す
        self.assertEqual(history.trends([a, b, holding("D", "2026-12-04 10:00", 9, fix={"id": "B", "gone": True})])[0]["points"], [["2026-11-30", 10]])
        self.assertEqual(history.trends([a, b, holding("D", "2026-12-04 10:00", 9, fix={"id": "A", "gone": True})]), [])

    def test_same_holder_is_followed_by_number_not_by_name(self):
        rows = [holding("A", "2026-01-05 10:00", 5), {**holding("B", "2026-12-05 10:00", 6), "filer": "新しい社名"}, holding("C", "2026-12-06 10:00", 7, by="E2")]
        self.assertEqual([(t["name"], len(t["points"])) for t in history.trends(rows)], [("テスト投資", 1), ("新しい社名", 2)])

    def test_file_has_old_documents_and_is_written_only_when_changed(self):
        with tempfile.TemporaryDirectory() as d:
            archive.save([holding("A", "2025-01-05 10:00", 5)], ["2025-01-05"], Path(d) / "a")
            new = [holding("B", "2026-12-05 10:00", 6), {**holding("X", "2026-12-05 10:00", 6), "code": "../x"}]
            self.assertEqual(history.build(new, Path(d) / "h", Path(d) / "a"), 1)
            self.assertEqual(history.build(new, Path(d) / "h", Path(d) / "a"), 0)
            got = json.loads((Path(d) / "h/1001.json").read_text(encoding="utf-8"))
            self.assertEqual(([i["id"] for i in got["items"]], got["since"]), (["B", "A"], "2025-01-05"))

    def test_old_items_get_the_holder_number_by_reading_the_list_again(self):
        api = FakeApi({"2026-12-25": [doc(submitDateTime="2026-12-25 15:00", edinetCode="E9")]})
        state = run({}, api)
        state["items"][0].pop("by")
        self.assertEqual(run(state, api)["items"][0]["by"], "E9")
        self.assertEqual(api.read, ["S1"])  # 中身は読み直さない


class ScreenTestRunsTest(unittest.TestCase):
    def test_screen_test_always_runs_on_pull_requests_but_never_stops_the_news(self):
        radar = (ROOT / ".github/workflows/radar.yml").read_text(encoding="utf-8")
        self.assertRegex(radar, r"if: github\.event_name == 'pull_request'\n        env:\n          RADAR_BROWSER: '1'.*\n        run: python3 -m unittest tests\.test_radar_browser")
        self.assertIn("'tests/*radar*'", radar)
        self.assertNotIn("RADAR_BROWSER", (ROOT / ".github/workflows/update.yml").read_text(encoding="utf-8"))


class LossTest(unittest.TestCase):
    """読み方の直しで、別の書類の金額が消えたことがある。まとめて消えたら公開しない。"""

    def test_mass_loss_is_found_and_small_changes_are_not(self):
        before = {"items": [holding(f"H{n}", "2026-12-25 10:00", 5 + n) for n in range(40)]}
        after = json.loads(json.dumps({**before, "generated_at": "2026-12-28T16:00:00+09:00"}))
        for i in after["items"][:4]:
            i["detail"] = {}
        self.assertEqual(losses(before, after), [])
        for i in after["items"][:5]:
            i["detail"] = {}
        self.assertIn("ratioが40件中5件で消えた", losses(before, after)[0])
        self.assertIn("書類が40件中20件", losses(before, {**after, "items": after["items"][20:]})[0])

    def test_documents_that_left_the_window_are_not_losses(self):
        before = {"items": [holding(f"H{n}", "2026-12-01 10:00", 5) for n in range(40)]}
        self.assertEqual(losses(before, {"items": [], "generated_at": "2026-12-28T16:00:00+09:00"}), [])


class ArchiveTest(unittest.TestCase):
    """画面から消える前の書類を、消さずに残す(後から取り直すのは手間がかかる)。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "2026-12" / "2026-12-28.jsonl"

    def item(self, doc_id, state="ok"):
        return {"id": doc_id, "at": "2026-12-28 15:00", "state": state}

    def test_keeps_old_documents_and_updates_reread_ones(self):
        days = ["2026-12-28"]
        self.assertEqual(archive.save([self.item("A", "wait"), self.item("B")], days, self.folder), 1)
        archive.save([self.item("A")], days, self.folder)  # Bは画面のデータから消え、Aは読み直された
        self.assertEqual({k: v["state"] for k, v in archive.load(self.path).items()}, {"A": "ok", "B": "ok"})
        archive.save([], days, self.folder)
        self.assertEqual(len(archive.load(self.path)), 2)

    def test_writes_only_finished_days_and_only_when_changed(self):
        self.assertEqual(archive.save([self.item("A")], [], self.folder), 0)  # 取り終えていない日(今日)
        self.assertFalse(self.path.exists())
        archive.save([self.item("A")], ["2026-12-28"], self.folder)
        self.assertEqual(archive.save([self.item("A")], ["2026-12-28"], self.folder), 0)

    def test_broken_file_is_not_overwritten(self):
        self.path.parent.mkdir()
        self.path.write_text('{"id":"A"', encoding="utf-8")
        with self.assertRaises(statefile.StateFileError):
            archive.save([self.item("B")], ["2026-12-28"], self.folder)
        self.assertEqual(self.path.read_text(encoding="utf-8"), '{"id":"A"')


class WatchTest(unittest.TestCase):
    """本当に続けて止まったときだけ、1通だけ知らせる。"""

    def test_tells_only_after_three_hours_of_working_time(self):
        for now, updated, expected in (
                ("2026-12-28T13:00", "2026-12-28T11:10", "none"),   # 1回抜けただけ
                ("2026-12-28T14:09", "2026-12-28T11:10", "none"),
                ("2026-12-28T14:10", "2026-12-28T11:10", "open"),   # 3時間続けて届かない
                ("2026-12-28T12:00", "2026-12-25T18:00", "none"),   # 週明けの朝。土日の分は数えない
                ("2026-12-28T12:20", "2026-12-25T18:00", "open"),
                ("2026-12-28T23:50", "2026-12-28T17:20", "none"),   # 夜は更新しない時間
                ("2026-12-27T15:00", "2026-12-25T18:00", "none")):  # 日曜
            self.assertEqual(watch.decide(at(now), at(updated)), expected, now)

    def test_no_second_notice_and_closes_when_recovered(self):
        notice = at("2026-12-28T14:10")
        self.assertEqual(watch.decide(at("2026-12-29T15:00"), at("2026-12-28T11:10"), notice), "none")
        self.assertEqual(watch.decide(at("2026-12-28T15:00"), at("2026-12-28T14:55"), notice), "close")

    def test_failure_to_read_documents_does_not_count_as_an_update(self):
        class Broken:
            @staticmethod
            def list_documents(day, key):
                return [doc(f"S{n}{day}") for n in range(6)] if day == "2026-12-28" else []

            @staticmethod
            def fetch_rows(doc_id, key):
                raise edinet.EdinetError("HTTP 500")
        now = at("2026-12-28T15:00")
        before = {"ok_at": "2026-12-28T10:00:00+09:00"}
        self.assertEqual(update(before, "k", now, api=Broken, sleep=lambda s: None)["ok_at"], before["ok_at"])

    def test_workflow_sends_one_mail_and_does_not_comment(self):
        yml = (ROOT / ".github/workflows/timer.yml").read_text(encoding="utf-8")
        # 更新の起動とは別のジョブにする。起動が失敗しても確認は行い、書き込みの権限も混ぜない
        radar = yml[yml.index("\n  radar-watch:"):]
        self.assertIn("issues: write", radar)
        self.assertNotIn("actions: write", radar)
        self.assertIn("python3 -m disclosure.watch", radar)
        self.assertNotIn("/comments", radar)


class VerifyTest(unittest.TestCase):
    """元の書類のPDFとの照合が、違いを見逃さない。"""

    def test_results_need_the_previous_year_next_to_this_year(self):
        item = {"cat": edinet.RESULTS, "detail": {"sales": [5432100000.0, 4321000000.0], "operating": [-12345000.0, 1000000.0],
                                                  "profit": [1.0, None]}}
        text = "売上高 (千円) 4,321,000 5,432,100 営業利益又は営業損失(△) 1,000 ※1 △12,345"
        self.assertEqual([ok for _, ok, _ in verify.check(item, text)][:2], [True, True])
        self.assertFalse(verify.check(item, text.replace("5,432,100", "5,432,900"))[0][1])

    def test_holder_uses_the_last_total(self):
        item = {"cat": edinet.HOLDERS, "company": "A社", "code": "7203", "detail": {"ratio": 5.01}}
        text = "A社7203上記提出者の株券等保有割合(%)(V/(U+T)×100)2.00上記提出者の株券等保有割合(%)(V/(U+T)×100)5.01"
        self.assertTrue(all(ok for _, ok, _ in verify.check(item, text)))
        item["detail"]["ratio"] = 2.0
        self.assertFalse(verify.check(item, text)[0][1])
        # 実例(2026-12-28): 書類に「32.8」とあり、「32.80」と違うと誤って判定した
        item["detail"]["ratio"] = 32.8
        self.assertTrue(verify.check(item, "A社7203上記提出者の株券等保有割合(%)32.8")[0][1])


if __name__ == "__main__":
    unittest.main()
