#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ニュースサイト生成の主要ロジックのテスト。

  python3 -m unittest discover -s tests -v

ネットワークには接続せず、RSS取得部分はローカルのXML文字列に差し替えて検証する。
"""
import io
import json
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from newssite import (  # noqa: E402
    analyze, impact as impact_mod, infra_monitor, render, rss, stocks as stocks_mod,
    theme_trend_history, theme_trend_monitor, theme_trends, verification_status,
)
from newssite.config import JST  # noqa: E402


class _FrozenDatetime(datetime):
    """rss.collect()が参照するdatetime.now()を固定するテスト用サブクラス。

    make_rss()のpubDateはSep 2026にハードコードされており、これをそのまま
    max_age_hours(既定48h)のフィルタに通すには「今」も同じ時点に固定する
    必要がある(そうしないと実行日が進むにつれ記事が古すぎると判定され、
    テストが実行日依存でいつか壊れるタイムボムになる)。
    """
    _frozen_now = datetime(2026, 9, 13, 1, 0, tzinfo=JST)

    @classmethod
    def now(cls, tz=None):
        return cls._frozen_now.astimezone(tz) if tz else cls._frozen_now

RSS_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
{items}
</channel></rss>"""

ITEM_TEMPLATE = """<item>
  <title>{title} - {source}</title>
  <link>{link}</link>
  <pubDate>{pub}</pubDate>
  <source url="https://example.com">{source}</source>
</item>"""


def make_rss(entries):
    items = "\n".join(
        ITEM_TEMPLATE.format(title=t, source=s, link=l, pub="Sat, 13 Sep 2026 00:00:00 GMT")
        for t, s, l in entries
    )
    return RSS_TEMPLATE.format(items=items).encode("utf-8")


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


class RssTest(unittest.TestCase):
    def test_fetch_parses_and_strips_source_suffix(self):
        payload = make_rss([("日銀が追加利上げを決定", "日本経済新聞", "https://example.com/a")])
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(payload)):
            items = rss.fetch("dummy", "policy", 2)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "日銀が追加利上げを決定")
        self.assertEqual(items[0]["source"], "日本経済新聞")
        self.assertEqual(items[0]["feed_category"], "policy")
        self.assertIsNotNone(items[0]["published"])

    def test_fetch_does_not_raise_on_error(self):
        # 失敗はNone。空リスト(取得できて0件)とは区別する(test_operational_status.py参照)
        with mock.patch("urllib.request.urlopen", side_effect=OSError("boom")):
            self.assertIsNone(rss.fetch("dummy"))
            self.assertEqual(rss.collect([("q1", "policy", 1)]), [])

    def test_collect_merges_duplicate_topics(self):
        payload = make_rss([
            ("日銀が追加利上げを決定 政策金利0.75%へ", "A社", "https://example.com/1"),
            ("日銀が追加利上げを決定 市場は上昇", "B社", "https://example.com/2"),
            ("訪日客が過去最高を更新", "C社", "https://example.com/3"),
        ])
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: FakeResponse(payload)), \
                mock.patch("newssite.rss.datetime", _FrozenDatetime):
            items = rss.collect([("q1", "policy", 2)])
        self.assertEqual(len(items), 2)
        merged = items[0]
        self.assertEqual(len(merged["related"]), 1)
        self.assertEqual(merged["related"][0]["source"], "B社")

    def test_collect_drops_old_articles(self):
        payload = make_rss([("古いニュース", "A社", "https://example.com/old")])
        payload = payload.replace(b"Sat, 13 Sep 2026 00:00:00 GMT", b"Mon, 01 Jan 2001 00:00:00 GMT")
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: FakeResponse(payload)):
            self.assertEqual(rss.collect([("q1", "policy", 1)], max_age_hours=24), [])

    # ---- ⑤ 一次情報/二次情報/市場解説(source_tier) ----------

    def test_fetch_tags_secondary_by_default(self):
        payload = make_rss([("日銀が追加利上げを決定", "日本経済新聞", "https://example.com/a")])
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(payload)):
            items = rss.fetch("dummy")
        self.assertEqual(items[0]["source_tier"], "secondary")

    def test_fetch_tags_commentary_for_known_commentary_outlets(self):
        payload = make_rss([("トヨタの上方修正をどう読むか", "東洋経済オンライン", "https://example.com/a")])
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(payload)):
            items = rss.fetch("dummy")
        self.assertEqual(items[0]["source_tier"], "commentary")

    def test_fetch_direct_always_tags_primary(self):
        rdf = (
            '<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<item><title>省庁の発表</title><link>https://example.com/gov</link></item></rdf:RDF>'
        ).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(rdf)):
            items = rss.fetch_direct("https://example.com/rss", "経済産業省")
        self.assertEqual(items[0]["source_tier"], "primary")


class SourceTierScoreTest(unittest.TestCase):
    """⑤ policy_impact_scoreへの信頼度反映(compute_policy_impact_score)。"""

    def _entry(self):
        return {"beneficiary_tier": "direct", "revenue_horizon": "0-3m", "strength": "大"}

    def test_primary_source_does_not_discount(self):
        base = impact_mod.compute_policy_impact_score(self._entry(), 100, None)
        primary = impact_mod.compute_policy_impact_score(self._entry(), 100, "primary")
        self.assertEqual(primary, base)

    def test_secondary_source_discounts_score(self):
        base = impact_mod.compute_policy_impact_score(self._entry(), 100, None)
        secondary = impact_mod.compute_policy_impact_score(self._entry(), 100, "secondary")
        self.assertLess(secondary, base)
        self.assertEqual(secondary, round(base * 0.85))

    def test_commentary_source_discounts_more_than_secondary(self):
        base = impact_mod.compute_policy_impact_score(self._entry(), 100, None)
        secondary = impact_mod.compute_policy_impact_score(self._entry(), 100, "secondary")
        commentary = impact_mod.compute_policy_impact_score(self._entry(), 100, "commentary")
        self.assertLess(commentary, secondary)
        self.assertEqual(commentary, round(base * 0.65))

    def test_unknown_source_tier_does_not_discount(self):
        """source_tier不明(テスト等)なら従来通り割り引かない(勝手に不信を疑わない)。"""
        base = impact_mod.compute_policy_impact_score(self._entry(), 100, None)
        unknown = impact_mod.compute_policy_impact_score(self._entry(), 100, "something_new")
        self.assertEqual(unknown, base)

    def test_direction_theme_tier_untouched_by_source_tier(self):
        """FACTUAL LAYERには一切影響しない(スコアの数値だけが変わる)。"""
        entry = self._entry()
        snapshot = dict(entry)
        impact_mod.compute_policy_impact_score(entry, 100, "commentary")
        self.assertEqual(entry, snapshot, "compute_policy_impact_scoreがimpact_entryを書き換えてはいけない")


class PolicyToEarningsStageTest(unittest.TestCase):
    """② 政策→業績距離の厳密化。既存のpolicy_maturityとrevenue_horizonの
    組み合わせだけで判定する(新しいキーワード判定は増やさない)。"""

    def test_none_maturity_returns_none(self):
        self.assertIsNone(impact_mod.policy_to_earnings_stage(None, "0-3m"))

    def test_early_maturity_is_policy_announcement_regardless_of_horizon(self):
        for maturity in (20, 25, 35):  # 検討・議論・審議会
            for horizon in ("0-3m", "1-3y", None):
                self.assertEqual(impact_mod.policy_to_earnings_stage(maturity, horizon), "政策発表")

    def test_mid_maturity_is_bill_stage(self):
        for maturity in (45, 60):  # パブコメ・法案提出
            self.assertEqual(impact_mod.policy_to_earnings_stage(maturity, "0-3m"), "法案化")

    def test_high_maturity_is_budget_secured(self):
        for maturity in (75, 85):  # 法案成立・予算成立
            self.assertEqual(impact_mod.policy_to_earnings_stage(maturity, "0-3m"), "予算確保")

    def test_implemented_maturity_uses_horizon_to_pick_downstream_stage(self):
        self.assertEqual(impact_mod.policy_to_earnings_stage(100, "0-3m"), "受注")
        self.assertEqual(impact_mod.policy_to_earnings_stage(100, "3-6m"), "設備投資")
        self.assertEqual(impact_mod.policy_to_earnings_stage(100, "6-12m"), "売上寄与")
        self.assertEqual(impact_mod.policy_to_earnings_stage(100, "1-3y"), "利益寄与")

    def test_implemented_maturity_without_horizon_falls_back_to_implementation_label(self):
        self.assertEqual(impact_mod.policy_to_earnings_stage(100, None), "施策実施")
        self.assertEqual(impact_mod.policy_to_earnings_stage(100, "unknown-bucket"), "施策実施")


class ImpactTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = impact_mod.load()
        cls.master = stocks_mod.load()

    def _item(self, title, **kw):
        base = {"title": title, "feed_weight": 1, "feed_category": "market",
                "related": [], "feed_categories": ["market"]}
        base.update(kw)
        return base

    def test_theme_keyword_and_exclusion(self):
        weak = [t["id"] for t in impact_mod.match_themes("円安が進行、1ドル158円台", self.rules)]
        self.assertIn("yen_weak", weak)
        self.assertNotIn("yen_strong", weak)
        both = [t["id"] for t in impact_mod.match_themes("円安から円高に転換", self.rules)]
        self.assertNotIn("yen_weak", both)

    def test_and_condition_keyword(self):
        # "日銀 利上げ" は AND 条件。両方含む見出しだけ一致する。
        hit = [t["id"] for t in impact_mod.match_themes("日銀が利上げを決定", self.rules)]
        self.assertIn("boj_hike", hit)
        miss = [t["id"] for t in impact_mod.match_themes("日銀総裁が記者会見", self.rules)]
        self.assertNotIn("boj_hike", miss)

    # ニュースボードに「マクロ材料→市場→セクター→個別銘柄」の伝播経路を
    # 取り込む改修の①段階(ユーザー提案)。FRB/FOMCのタカ派材料を、既存の
    # boj_hike(日銀)と同じ「テーマ→impacts」の1段階の仕組みでまず追加する。
    def test_fed_hawkish_theme_matches_frb_headline_not_boj(self):
        hit = [t["id"] for t in impact_mod.match_themes("FRBが利上げを決定、パウエル議長はタカ派姿勢を強調", self.rules)]
        self.assertIn("fed_hawkish", hit)
        self.assertNotIn("boj_hike", hit)  # 日銀のキーワードを含まないため誤帰属しない

    def test_fed_hawkish_theme_excludes_boj_headline(self):
        # "日銀"を含む見出しはexcludeでfed_hawkishとして誤帰属しない
        # (見出しに"FRB"を含まないため、そもそもAND条件で一致しないが、
        # 万一将来キーワードが緩んだ場合の回帰防止としてexclude自体も確認する)。
        miss = [t["id"] for t in impact_mod.match_themes("日銀とFRBが金融政策を議論", self.rules)]
        self.assertNotIn("fed_hawkish", miss)

    def test_fed_hawkish_affects_growth_and_semiconductor_themes(self):
        # 「グロース」「半導体/半導体製造装置/AI」への影響銘柄が実際に
        # 引ける(東京エレクトロン・アドバンテスト・レーザーテック等、
        # ユーザー例示の銘柄がstocks.jsonのテーマタグ経由で拾えること)。
        item = self._item("FOMCが利上げを決定、米金利は高止まりの見通し")
        themes = impact_mod.match_themes(item["title"], self.rules)
        theme_ids = [t["id"] for t in themes]
        self.assertIn("fed_hawkish", theme_ids)
        impacts = impact_mod.affected_stocks(item, themes, self.rules, self.master, max_items=20)
        codes = {i["code"] for i in impacts}
        self.assertTrue({"8035", "6857", "6920"} & codes, "東京エレクトロン/アドバンテスト/レーザーテックのいずれも影響銘柄に出ていません")
        for i in impacts:
            if i.get("theme_id") == "fed_hawkish":
                self.assertEqual(i["direction"], "negative")  # 「下がる」と断定せず「圧迫されやすい」旨はreason側で表現

    def test_fed_hawkish_growth_impact_is_primary_tier_semiconductor_is_secondary(self):
        # 「FRB→金利→グロース(1段階目)→半導体/AI(2段階目)」という伝播の
        # 距離感を、新しい仕組みを作らず既存のbeneficiary_tier
        # (direct/primary/secondary/peripheral)でそのまま表現する。
        theme = next(t for t in self.rules.themes if t["id"] == "fed_hawkish")
        tier_by_theme = {}
        for rule in theme["impacts"]:
            for name in rule["themes"]:
                tier_by_theme[name] = rule.get("beneficiary_tier")
        self.assertEqual(tier_by_theme["グロース"], "primary")
        self.assertEqual(tier_by_theme["半導体"], "secondary")

    def test_importance_rises_with_keyword_and_coverage(self):
        plain = self._item("東証、小幅続伸で取引を終える")
        big = self._item("日銀が追加利上げを決定、長期金利は上昇",
                         related=[{}, {}], feed_weight=2, feed_categories=["policy", "market"])
        plain_score, _ = impact_mod.score_importance(plain, impact_mod.match_themes(plain["title"], self.rules), self.rules)
        big_score, reason = impact_mod.score_importance(big, impact_mod.match_themes(big["title"], self.rules), self.rules)
        self.assertLess(plain_score, big_score)
        self.assertEqual(big_score, 5)
        self.assertIn("利上げ", reason)

    def test_affected_stocks_cover_both_directions(self):
        item = self._item("日銀が追加利上げを決定、長期金利は上昇")
        themes = impact_mod.match_themes(item["title"], self.rules)
        impacts = impact_mod.affected_stocks(item, themes, self.rules, self.master, max_items=8)
        directions = {i["direction"] for i in impacts}
        self.assertIn("positive", directions)
        self.assertIn("negative", directions)
        banks = [i for i in impacts if i["code"] == "8306"]
        self.assertEqual(banks[0]["direction"], "positive")
        self.assertTrue(all(i["reason"] for i in impacts))

    def test_named_company_becomes_direct_impact(self):
        item = self._item("トヨタ自動車、通期予想を上方修正 過去最高益へ")
        themes = impact_mod.match_themes(item["title"], self.rules)
        impacts = impact_mod.affected_stocks(item, themes, self.rules, self.master)
        self.assertEqual(impacts[0]["code"], "7203")
        self.assertEqual(impacts[0]["origin"], "direct")
        self.assertEqual(impacts[0]["direction"], "positive")

    def test_named_company_negative_headline(self):
        item = self._item("日産自動車、通期予想を下方修正 赤字転落へ")
        impacts = impact_mod.affected_stocks(item, [], self.rules, self.master)
        self.assertEqual(impacts[0]["code"], "7201")
        self.assertEqual(impacts[0]["direction"], "negative")

    def test_all_rule_themes_resolve_to_real_stocks(self):
        """rules.json の themes タグが stocks.json に存在することを保証する。"""
        for theme in self.rules.themes:
            for rule in theme.get("impacts", []):
                targets = self.master.by_themes(rule.get("themes", []))
                codes = [c for c in rule.get("codes", []) if c in self.master.by_code]
                self.assertTrue(
                    targets or codes,
                    f"テーマ {theme['id']} の impacts が1銘柄も解決できません: {rule.get('themes')}",
                )

    def test_all_theme_categories_exist(self):
        for theme in self.rules.themes:
            self.assertIn(theme["category"], self.rules.category_label, theme["id"])

    def test_geopolitics_headline_also_surfaces_safe_haven_gold_as_another_angle(self):
        # ユーザー要望(2026-09-20): コロナ禍で金(ゴールド)の価値が上がったように、
        # 地政学ニュースは「直接の影響銘柄」とは別角度で、安全資産(金)にも
        # 資金が向かいやすいという波及がある。この「別角度」の視点を
        # 地政学系テーマの影響銘柄にも反映する。
        item = self._item("イスラエルとイランの緊張が高まる、軍事衝突の懸念")
        themes = impact_mod.match_themes(item["title"], self.rules)
        self.assertIn("middle_east", [t["id"] for t in themes])
        impacts = impact_mod.affected_stocks(item, themes, self.rules, self.master, max_items=8)
        gold_etf = [i for i in impacts if i["code"] == "1540"]
        self.assertTrue(gold_etf, "地政学リスクの見出しで安全資産(金ETF 1540)が影響銘柄に出ていません")
        self.assertEqual(gold_etf[0]["direction"], "positive")

    def test_rare_earth_export_curb_headline_hits_dependent_and_countermeasure_stocks(self):
        # ユーザー要望(2026-09-20)「レアアースの内容は取得できているか」への
        # 対応。中国のレアアース輸出規制は2026年に日本企業へ実際に影響が
        # 出ている話題(信越化学工業が輸出規制報道で下落、双日・住友金属鉱山は
        # 権益確保・供給網の脱中国依存を進めている、と報じられている)。
        item = self._item("中国、レアアースの対日輸出規制を強化")
        themes = impact_mod.match_themes(item["title"], self.rules)
        self.assertIn("rare_earth", [t["id"] for t in themes])
        impacts = impact_mod.affected_stocks(item, themes, self.rules, self.master, max_items=8)
        by_code = {i["code"]: i for i in impacts}
        self.assertIn("4063", by_code, "レアアース輸出規制で信越化学工業(部材調達への逆風)が出ていません")
        self.assertEqual(by_code["4063"]["direction"], "negative")
        countermeasure = [i for i in impacts if i["code"] in ("2768", "5713")]
        self.assertTrue(countermeasure, "レアアース輸出規制で供給網対応銘柄(双日/住友金属鉱山)が出ていません")
        self.assertEqual(countermeasure[0]["direction"], "positive")

    def test_ukraine_headline_treats_safe_haven_direction_as_watch_not_fixed(self):
        # ukraine_russiaは「停戦」報道もありうるテーマなので、安全資産への
        # 資金シフトも(資源エネルギー・防衛と同様に)方向固定にせず、
        # 見出しの語調(headline_sentiment)に従うwatchにする。
        theme = next(t for t in self.rules.themes if t["id"] == "ukraine_russia")
        safe_haven_rule = next(r for r in theme["impacts"] if r["themes"] == ["安全資産"])
        self.assertEqual(safe_haven_rule["direction"], "watch")


class AnalyzeTest(unittest.TestCase):
    def test_stock_ranking_aggregates_direction(self):
        news = [
            {"title": "n1", "url": "u1", "importance": 5,
             "impacts": [{"code": "8306", "name": "三菱UFJ", "sector": "銀行", "direction": "positive", "reason": "r"}]},
            {"title": "n2", "url": "u2", "importance": 3,
             "impacts": [{"code": "8306", "name": "三菱UFJ", "sector": "銀行", "direction": "negative", "reason": "r"}]},
        ]
        rows = analyze.stock_ranking(news)
        self.assertEqual(rows[0]["code"], "8306")
        self.assertEqual(rows[0]["mentions"], 2)
        self.assertEqual(rows[0]["positive"], 1)
        self.assertEqual(rows[0]["negative"], 1)
        self.assertEqual(rows[0]["score"], 5 - 3)

    # build_theme_clusters: ユーザー要望(2026-09-20)「一見異なる内容の
    # ニュースでも、関連する企業・業界・資源・国地域・政策・規制などに
    # 共通点がある場合、自動的に関連付けたい」への対応。見出しの文言が
    # 違っても、既存のtheme判定(theme_ids)が同じなら束ねる。
    def test_build_theme_clusters_groups_news_sharing_a_theme_id(self):
        rules = impact_mod.load()
        news = [
            {"id": "n1", "title": "日銀が追加利上げを決定", "url": "u1", "importance": 5, "source": "A",
             "theme_ids": ["boj_hike"],
             "impacts": [{"code": "8306", "name": "三菱UFJ", "direction": "positive", "theme_id": "boj_hike"}]},
            {"id": "n2", "title": "日銀、利上げ観測強まる 市場は身構え", "url": "u2", "importance": 3, "source": "B",
             "theme_ids": ["boj_hike"],
             "impacts": [{"code": "8411", "name": "みずほ", "direction": "positive", "theme_id": "boj_hike"}]},
            {"id": "n3", "title": "無関係な話題", "url": "u3", "importance": 1, "source": "C",
             "theme_ids": [], "impacts": []},
        ]
        clusters = analyze.build_theme_clusters(news, rules)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0]["theme_id"], "boj_hike")
        self.assertEqual(len(clusters[0]["members"]), 2)
        self.assertNotIn("n3", clusters[0]["member_ids"])
        codes = {s["code"] for s in clusters[0]["stocks"]}
        self.assertEqual(codes, {"8306", "8411"})

    def test_build_theme_clusters_ignores_themes_with_only_one_member(self):
        # 単独ニュースを「材料」として見せても情報過多になるだけなので、
        # 同じテーマが2件以上そろって初めてクラスターとして出す。
        rules = impact_mod.load()
        news = [{"id": "n1", "title": "t", "url": "u1", "importance": 1, "source": "A",
                 "theme_ids": ["boj_hike"], "impacts": []}]
        self.assertEqual(analyze.build_theme_clusters(news, rules), [])

    def test_build_theme_clusters_allows_one_news_item_in_multiple_clusters(self):
        # ユーザー要望(2026-09-20)「一つのニュースが複数のテーマに影響する
        # 場合にも柔軟に対応してほしい」。Union-Findのような相互排他な
        # 統合はせず、1件のニュースが複数クラスターに重複して入ることを
        # 固定する(実測: レアアース輸出規制の見出しはsemi_regulationと
        # rare_earthの両方にヒットする。ALLOWED_KEYWORD_OVERLAPS参照)。
        rules = impact_mod.load()
        shared = {"id": "n1", "title": "半導体規制とレアアース規制が同時発表", "url": "u1", "importance": 5, "source": "A",
                  "theme_ids": ["semi_regulation", "rare_earth"], "impacts": []}
        other_semi = {"id": "n2", "title": "対中規制強化", "url": "u2", "importance": 3, "source": "B",
                      "theme_ids": ["semi_regulation"], "impacts": []}
        other_rare = {"id": "n3", "title": "レアアース確保策", "url": "u3", "importance": 3, "source": "C",
                      "theme_ids": ["rare_earth"], "impacts": []}
        clusters = analyze.build_theme_clusters([shared, other_semi, other_rare], rules)
        theme_ids = {c["theme_id"] for c in clusters}
        self.assertEqual(theme_ids, {"semi_regulation", "rare_earth"})
        for c in clusters:
            self.assertIn("n1", c["member_ids"], f"{c['theme_id']}クラスターにn1が重複所属していません")

    # build_material_clusters: ユーザー要望(2026-09-20)「単純なテーマ一致
    # だけでは見つけられないニュース同士の実質的なつながりも発見したい」
    # への対応。テーマが違っても、企業・業界・資源/サプライチェーンタグが
    # 重なっていれば実質的につながっているとみなす。
    def test_build_material_clusters_finds_company_connection_across_different_themes(self):
        # 4063信越化学工業は、テーマの異なる2件のニュースに登場する
        # (政策系ニュースの間接影響と、レアアース規制の直接影響)。
        # テーマが違うのでbuild_theme_clustersでは束ねられないが、
        # 同じ企業に複数方向から影響しているという実質的なつながりがある。
        master = stocks_mod.load()
        rules = impact_mod.load()
        news = [
            {"id": "n1", "title": "日銀が追加利上げを決定", "url": "u1", "importance": 5, "source": "A",
             "theme_ids": ["boj_hike"],
             "impacts": [{"code": "4063", "name": "信越化学工業", "sector": "化学", "direction": "watch", "theme_id": "boj_hike"}]},
            {"id": "n2", "title": "中国がレアアース輸出を規制", "url": "u2", "importance": 4, "source": "B",
             "theme_ids": ["rare_earth"],
             "impacts": [{"code": "4063", "name": "信越化学工業", "sector": "化学", "direction": "negative", "theme_id": "rare_earth"}]},
        ]
        clusters = analyze.build_material_clusters(news, rules, master)
        company = [c for c in clusters if c["connection_type"] == "company"]
        self.assertTrue(company, "同じ企業(信越化学工業)によるクラスターが見つかりません")
        self.assertEqual(set(company[0]["member_ids"]), {"n1", "n2"})

    def test_build_material_clusters_finds_sector_connection_across_different_companies(self):
        # 4063信越化学工業(化学)と4005住友化学(化学)は別企業・別テーマだが、
        # 同じ業種(化学)に波及している。
        master = stocks_mod.load()
        rules = impact_mod.load()
        news = [
            {"id": "n1", "title": "t1", "url": "u1", "importance": 3, "source": "A", "theme_ids": [],
             "impacts": [{"code": "4063", "name": "信越化学工業", "sector": "化学", "direction": "watch", "theme_id": None}]},
            {"id": "n2", "title": "t2", "url": "u2", "importance": 3, "source": "B", "theme_ids": [],
             "impacts": [{"code": "4005", "name": "住友化学", "sector": "化学", "direction": "watch", "theme_id": None}]},
        ]
        clusters = analyze.build_material_clusters(news, rules, master)
        sector = [c for c in clusters if c["connection_type"] == "sector"]
        self.assertTrue(sector, "同じ業界(化学)によるクラスターが見つかりません")
        self.assertEqual(set(sector[0]["member_ids"]), {"n1", "n2"})

    def test_build_material_clusters_finds_supply_chain_tag_connection(self):
        # 4063信越化学工業(sector:化学)と3436 SUMCO(sector:金属製品)は
        # 業種は別だが、どちらもstocks.json上「半導体材料」タグを持つ。
        # サプライチェーン上の実質的なつながりとして拾う。
        master = stocks_mod.load()
        rules = impact_mod.load()
        news = [
            {"id": "n1", "title": "t1", "url": "u1", "importance": 3, "source": "A", "theme_ids": [],
             "impacts": [{"code": "4063", "name": "信越化学工業", "sector": "化学", "direction": "watch", "theme_id": None}]},
            {"id": "n2", "title": "t2", "url": "u2", "importance": 3, "source": "B", "theme_ids": [],
             "impacts": [{"code": "3436", "name": "SUMCO", "sector": "金属製品", "direction": "watch", "theme_id": None}]},
        ]
        clusters = analyze.build_material_clusters(news, rules, master)
        supply = [c for c in clusters if c["connection_type"] == "supply_chain" and c["label"].startswith("半導体材料")]
        self.assertTrue(supply, "半導体材料タグによるサプライチェーンのつながりが見つかりません")
        self.assertEqual(set(supply[0]["member_ids"]), {"n1", "n2"})
        sector = [c for c in clusters if c["connection_type"] == "sector"]
        self.assertFalse(sector, "業種が異なる(化学/金属製品)のに業界クラスターが出ています")

    def test_build_material_clusters_excludes_non_substantive_tags(self):
        # 「主力」「円安メリット」は財務特性ラベルであって資源・サプライ
        # チェーン上の実質的なつながりではないため、これだけを理由に
        # クラスターを作らない(NON_SUBSTANTIVE_STOCK_TAGS)。
        master = stocks_mod.load()
        rules = impact_mod.load()
        # 7203トヨタ自動車と4063信越化学工業はどちらも「主力」タグを
        # 持つが、業種・他タグに共通点は無い。
        news = [
            {"id": "n1", "title": "t1", "url": "u1", "importance": 3, "source": "A", "theme_ids": [],
             "impacts": [{"code": "7203", "name": "トヨタ自動車", "sector": "自動車", "direction": "watch", "theme_id": None}]},
            {"id": "n2", "title": "t2", "url": "u2", "importance": 3, "source": "B", "theme_ids": [],
             "impacts": [{"code": "4063", "name": "信越化学工業", "sector": "化学", "direction": "watch", "theme_id": None}]},
        ]
        clusters = analyze.build_material_clusters(news, rules, master)
        labels = [c["label"] for c in clusters]
        self.assertFalse(any("主力" in label for label in labels), f"「主力」タグでクラスターが作られています: {labels}")

    def test_build_material_clusters_does_not_duplicate_an_identical_theme_cluster(self):
        # 企業クラスターの構成員集合が既存のテーマクラスターと完全に
        # 同じなら、同じ2件を2回見せることになるため出さない。
        master = stocks_mod.load()
        rules = impact_mod.load()
        news = [
            {"id": "n1", "title": "日銀が追加利上げを決定", "url": "u1", "importance": 5, "source": "A",
             "theme_ids": ["boj_hike"],
             "impacts": [{"code": "8306", "name": "三菱UFJ", "sector": "銀行", "direction": "positive", "theme_id": "boj_hike"}]},
            {"id": "n2", "title": "日銀、利上げ観測強まる", "url": "u2", "importance": 3, "source": "B",
             "theme_ids": ["boj_hike"],
             "impacts": [{"code": "8306", "name": "三菱UFJ", "sector": "銀行", "direction": "positive", "theme_id": "boj_hike"}]},
        ]
        clusters = analyze.build_material_clusters(news, rules, master)
        member_sets = [frozenset(c["member_ids"]) for c in clusters]
        self.assertEqual(
            len(member_sets), len(set(member_sets)),
            "同じ構成員集合のクラスターが重複して出ています",
        )
        self.assertEqual([c["connection_type"] for c in clusters], ["theme"])

    def test_market_snapshot_reads_existing_data_json(self, ):
        import tempfile
        payload = {"generated_at": datetime.now(JST).strftime("%Y-%m-%d %H:%M"),
                   "nikkei225": {"value": "41,000.00", "change_pct": 1.2, "asof": "15:00"},
                   "fx": {"value": "", "change_pct": None},
                   "us_market": {"sp500": {"value": "6,000", "change_pct": -0.4}}}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(payload, f)
            path = f.name
        rows = analyze.market_snapshot(path)
        labels = [r["label"] for r in rows]
        self.assertIn("日経平均", labels)
        self.assertIn("S&P500", labels)
        self.assertNotIn("ドル円", labels)  # 値が空のものは出さない

    def test_market_snapshot_missing_file(self):
        self.assertEqual(analyze.market_snapshot("/nonexistent/data.json"), [])


class RenderTest(unittest.TestCase):
    def setUp(self):
        from newssite.sample import sample_data
        self.data = sample_data()
        self.html = render.build_html(self.data)

    def test_html_contains_news_and_impacts(self):
        self.assertIn("重要ニュース × 影響銘柄", self.html)
        self.assertIn("日銀、追加利上げを決定", self.html)
        self.assertIn("影響が出うる銘柄", self.html)
        self.assertIn("data-code=\"8306\"", self.html)
        self.assertIn("finance.yahoo.co.jp/quote/8306.T", self.html)

    def test_html_contains_theme_clusters_section(self):
        # ユーザー要望(2026-09-20)「情報同士のつながりが見える情報分析
        # ボードにしてほしい」。sample_dataにはrare_earthテーマで2件の
        # ニュースが重なるよう仕込んである(newssite/sample.py参照)ので、
        # デスクトップ・モバイルどちらにもクラスター名が出ることを固定する。
        self.assertIn("つながっている材料", self.html)
        self.assertIn("レアアース・重要鉱物の輸出規制", self.html)
        self.assertIn("双日", self.html)

    def test_mobile_cluster_row_shows_diagnosis_chip_and_growth_panel_like_desktop(self):
        # 実測の抜け漏れ修正(2026-09-20): デスクトップのcluster_htmlは
        # emerging/watch未到達のテーマ型クラスターにも🔬観測中チップと
        # 成長パネルを出すようにしたが、mobile_cluster_rowだけ
        # emergence_stage_label有無のみで判定したままで、モバイルでは
        # 同じテーマが何も見えなくなっていた。デスクトップと同じ条件で
        # 出ることを固定する。
        c = {
            "label": "テストテーマ", "category_emoji": "📰", "category_label": "市況",
            "members": [{"id": "n1", "title": "見出し", "url": "https://example.com"}],
            "stocks": [],
            "emergence_stage_label": "",
            "emergence_diagnosis": {
                "target_stage": "emerging", "target_stage_label": "🔎 新興テーマ",
                "source_count": 1, "required_sources": 2,
                "signal_count": 1, "required_signals": 2,
                "missing": ["情報源があと1件必要", "シグナル種別があと1種類必要"],
            },
            "emergence_milestones": [{"date": "2026-09-20", "actor_type_label": "複数メディア"}],
            "emergence_first_seen": "2026-09-20",
            "emergence_actor_type_count": 1, "emergence_region_count": 0,
            "emergence_regions": [], "emergence_window_counts": {7: 1, 30: 1, 90: 1},
            "emergence_growth": {"window_days": 14, "recent_new_actor_types": 1, "total_actor_types": 1},
        }
        html_fragment = render.mobile_cluster_row(c)
        self.assertIn("観測中", html_fragment)
        self.assertIn("成長の経過を見る", html_fragment)

    def test_mobile_emergence_chip_carries_data_stage_for_visual_distinction(self):
        # 実測の抜け漏れ修正(2026-09-20): デスクトップの.emergence-badgeは
        # data-stage="watching"を薄い色にして「新興/要監視」と見分けが
        # つくようにしているが、モバイルの.m-emergence-chipにはdata-stage
        # 属性自体が無く、CSSで区別できていなかった(3種類が全部同じ見た目
        # になっていた)。モバイル側にもdata-stageを付与し、CSSにも
        # data-stage="watching"用のルールがあることを固定する。
        c = {
            "label": "テストテーマ", "category_emoji": "📰", "category_label": "市況",
            "members": [], "stocks": [],
            "emergence_stage_label": "", "emergence_stage": None,
            "emergence_diagnosis": {"missing": ["x"]},
        }
        html_fragment = render.mobile_cluster_row(c)
        self.assertIn('data-stage="watching"', html_fragment)

        item = {"category_emoji": "📰", "category_label": "市況", "emergence_stage_label": "👀 要監視テーマ",
                "emergence_stage": "watch", "importance": 3, "impacts": [], "title": "t", "url": "https://x",
                "source": "s", "published_at": "", "id": "n1", "themes": []}
        item_html = render.mobile_news_row(item)
        self.assertIn('data-stage="watch"', item_html)

        self.assertIn('.m-emergence-chip[data-stage="watching"]', render.CSS)

    def test_html_emergence_badge_tooltip_discloses_actor_types_and_growth_history(self):
        # ユーザー要望(2026-09-20)「本当に異なる情報源・出来事からテーマ
        # が広がっているのかを正確に把握したい」「なぜテーマが検出された
        # のか説明可能にする」。ツールチップに情報源の種類の内訳・地域・
        # 成長の経過(milestones)が実際に出ることを固定する(ブラック
        # ボックス化しない)。
        self.assertIn("emergence-badge", self.html)
        self.assertIn("独立イベント", self.html)
        self.assertIn("情報源の種類", self.html)
        self.assertIn("成長の経過", self.html)
        self.assertIn("将来重要になると予言するものではなく", self.html)
        # 実測バグ再発防止: analyze.pyのフィールド名(emergence_signal_labels)
        # とrender.pyの参照名(旧: emergence_signals)がズレて、検出シグナル
        # の行が常に空文字になっていた。「検出シグナル: 」の直後に必ず
        # 何か(全角読点区切りのラベル)が来ることを固定する。
        match = re.search(r"検出シグナル: ([^\n]+)", self.html)
        self.assertIsNotNone(match, "検出シグナル行が見つかりません")
        self.assertTrue(match.group(1).strip(), "検出シグナルの中身が空です(analyze.pyとrender.pyのフィールド名不一致の再発防止)")

    def test_emergence_badge_shows_neutral_diagnosis_chip_when_stage_not_reached(self):
        # 2026-09-20ユーザー要望: 「0件だから正常」で終わらせず、テーマが
        # まだemerging/watchに届いていない場合も、なぜ届いていないかを
        # ツールチップで確認できるようにする(ユーザー向けの見た目は
        # 既存デザインのまま、詳細はツールチップに留める)。
        obj = {
            "emergence_stage": None,
            "emergence_stage_label": "",
            "emergence_event_count": 1,
            "emergence_source_count": 1,
            "emergence_signal_labels": ["政府・省庁の一次情報"],
            "emergence_diagnosis": {
                "target_stage": "emerging", "target_stage_label": "🔎 新興テーマ",
                "source_count": 1, "required_sources": 2,
                "signal_count": 2, "required_signals": 2,
                "missing": ["情報源があと1件必要"],
            },
        }
        html_fragment = render.emergence_badge_html(obj)
        self.assertIn('data-stage="watching"', html_fragment)
        self.assertIn("観測中", html_fragment)
        self.assertIn("独立情報源 1/2", html_fragment)
        self.assertIn("シグナル種別 2/2", html_fragment)
        self.assertIn("情報源があと1件必要", html_fragment)

    def test_emergence_badge_omits_diagnosis_line_once_target_reached(self):
        # missingが空(=その時点で到達しうる最高段階に達している)なら、
        # 冗長な診断行は出さない。
        obj = {
            "emergence_stage": "watch", "emergence_stage_label": "👀 要監視テーマ",
            "emergence_event_count": 3, "emergence_source_count": 2,
            "emergence_signal_labels": ["政府・省庁の一次情報"],
            "emergence_diagnosis": {
                "target_stage": "watch", "target_stage_label": "👀 要監視テーマ",
                "source_count": 2, "required_sources": 2,
                "signal_count": 3, "required_signals": 3, "missing": [],
            },
        }
        html_fragment = render.emergence_badge_html(obj)
        self.assertNotIn("診断:", html_fragment)

    def test_emergence_growth_html_renders_timeline_and_recent_note(self):
        # 2026-09-20ユーザー要望「新興テーマの成長速度」。単一スコアでは
        # なく、milestonesの時系列・情報源/地域の種類数・7/30/90日件数・
        # 直近何日で何種類増えたかを並べて開示することを固定する。
        obj = {
            "emergence_first_seen": "2026-09-20",
            "emergence_milestones": [
                {"date": "2026-09-20", "actor_type_label": "研究機関・大学"},
                {"date": "2026-09-24", "actor_type_label": "日本政府・省庁"},
                {"date": "2026-09-27", "actor_type_label": "海外政府・当局"},
            ],
            "emergence_actor_type_count": 3,
            "emergence_region_count": 2,
            "emergence_regions": ["日本", "米国"],
            "emergence_window_counts": {7: 2, 30: 3, 90: 3},
            "emergence_growth": {"window_days": 14, "recent_new_actor_types": 2, "total_actor_types": 3},
        }
        html_fragment = render.emergence_growth_html(obj)
        self.assertIn("成長の経過を見る", html_fragment)
        self.assertIn("9/20", html_fragment)
        self.assertIn("研究機関・大学", html_fragment)
        self.assertIn("9/27", html_fragment)
        self.assertIn("情報源 3種類", html_fragment)
        self.assertIn("地域 2地域", html_fragment)
        self.assertIn("7日:2件", html_fragment)
        self.assertIn("直近14日で情報源の種類が2種類増えました", html_fragment)
        self.assertNotIn("将来性", html_fragment)

    def test_emergence_growth_html_empty_without_milestones(self):
        self.assertEqual(render.emergence_growth_html({}), "")

    def test_html_escapes_dangerous_text(self):
        data = dict(self.data)
        data["news"] = [dict(self.data["news"][0], title='<script>alert(1)</script>', summary='"><img>')]
        html_text = render.build_html(data)
        self.assertNotIn("<script>alert(1)</script>", html_text)
        self.assertIn("&lt;script&gt;", html_text)

    def test_empty_news_renders_placeholder(self):
        data = dict(self.data, news=[], stock_ranking=[], counts={"news": 0, "high_importance": 0, "stocks": 0})
        html_text = render.build_html(data)
        self.assertIn("ニュースを取得できませんでした", html_text)

    def test_stars(self):
        self.assertEqual(render.stars(5), "★★★★★")
        self.assertEqual(render.stars(2), "★★☆☆☆")
        self.assertEqual(render.stars(0), "★☆☆☆☆")

    def test_desktop_scrolls_as_one_page(self):
        # 最初の画面(回廊)から一覧まで続けて読めるよう、ページ全体を1本で
        # スクロールさせる。一覧だけが独立スクロールする以前の形に戻すと、
        # 最初の画面が高さを占めたまま一覧が狭い枠に押し込まれる。
        self.assertNotRegex(render.CSS, r"#desktop-view\{[^}]*(overflow:hidden|height:100vh)")
        self.assertNotRegex(render.CSS, r"(^|[}\s])main\{[^}]*overflow")

    def _hero(self, news):
        return render.hero_html({"news": news}, datetime.now(JST), "pc", "")

    def _story(self, title, importance, ts, direction="negative"):
        return {"title": title, "importance": importance, "published_ts": ts, "url": "https://example.com/",
                "published_at": "2026-12-26 09:00", "source": "S",
                "impacts": [{"name": "<銘柄>", "code": "1", "direction": direction}]}

    def test_hero_shows_the_newest_of_the_most_important(self):
        html = self._hero([self._story("新しいが軽い", 1, 300), self._story("重要で古い", 4, 100),
                           self._story("重要で新しい", 4, 200)])
        self.assertIn("重要で新しい", html)
        self.assertNotIn("重要で古い", html)
        self.assertNotIn("新しいが軽い", html)

    def test_hero_colour_follows_the_direction_and_escapes_names(self):
        for direction in ("positive", "negative"):
            html = self._hero([self._story("t", 4, 1, direction)])
            self.assertIn(f'data-direction="{direction}"', html)
            self.assertIn("&lt;銘柄&gt;", html)
        self.assertIn('data-direction=""', self._hero([self._story("t", 4, 1, "watch")]))

    def test_hero_without_news_explains_why(self):
        self.assertIn("ニュースを取得できませんでした", self._hero([]))

    def test_hero_images_exist(self):
        # 画像を入れ忘れると、公開ページの最初の画面が欠ける
        root = Path(render.__file__).resolve().parents[1]
        for name in re.findall(r'src="(assets/[^"]+)"', self.html):
            self.assertTrue((root / name).is_file(), name)
        self.assertEqual(self.html.count('src="assets/hero-'), 2)

    def test_footer_is_inside_main_not_a_sibling_of_layout(self):
        # 実測バグ2026-09-21: <footer>が.controls/.layoutと同じ.wrap直下の
        # 兄弟要素になっており、flexレイアウトで.layoutの高さを奪っていた
        # (footerだけで約259px)。<footer>は<main>の最後の子(#noResultの後)
        # に移し、ニュース一覧と一緒にスクロールして消える形にした。
        # </aside>より後に<footer>が来る(=.layout/.wrapの外に出た)ことが
        # 再発したら検出できるよう、footerが#noResultより後・</main>より
        # 前にあることを固定する。
        no_result_pos = self.html.index('id="noResult"')
        footer_pos = self.html.index("<footer>")
        main_close_pos = self.html.index("</main>")
        self.assertLess(no_result_pos, footer_pos)
        self.assertLess(footer_pos, main_close_pos)


class DevToolTest(unittest.TestCase):
    """開発用コマンド(dev.py)の検査機能。"""

    def _check(self):
        import argparse
        import contextlib
        import dev
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = dev.cmd_check(argparse.Namespace(verbose=False))
        return code, buf.getvalue()

    def test_check_passes_on_current_data(self):
        code, out = self._check()
        self.assertEqual(code, 0, out)
        self.assertIn("整合性チェックOK", out)

    def test_check_detects_unknown_theme_tag(self):
        import dev
        rules = impact_mod.load()
        rules.themes[0]["impacts"][0]["themes"] = ["存在しないタグ"]
        with mock.patch.object(impact_mod, "load", return_value=rules):
            code, out = self._check()
        self.assertEqual(code, 1)
        self.assertIn("存在しないタグ", out)

    def test_check_detects_duplicate_code(self):
        master = stocks_mod.load()
        master.stocks.append(dict(master.stocks[0]))
        with mock.patch.object(stocks_mod, "load", return_value=master):
            code, out = self._check()
        self.assertEqual(code, 1)
        self.assertIn("重複", out)

    def test_monitor_heartbeat_round_trip(self):
        # 2026-09-21ユーザー要望「③'監視そのものが止まっていないか。
        # 少なくともdev.py monitorについて最後に正常に動いたのはいつか
        # くらいは分かるようにしておく」。cmd_monitor全体はgh/curlに
        # 依存するため、切り出した純粋関数(_read_heartbeat/
        # _write_heartbeat)だけを単体テストする。
        import tempfile
        import dev

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "heartbeat.txt"
            self.assertIsNone(dev._read_heartbeat(path), "初回は記録が無いはず")
            dev._write_heartbeat(path, "2026-09-21 12:00:00")
            self.assertEqual(dev._read_heartbeat(path), "2026-09-21 12:00:00")
            dev._write_heartbeat(path, "2026-09-21 12:30:00")
            self.assertEqual(
                dev._read_heartbeat(path), "2026-09-21 12:30:00",
                "2回目の実行では前回の値を上書きして最新の完走時刻を記録するはず",
            )


class CIConfigTest(unittest.TestCase):
    """CI(GitHub Actions)側の設定ファイルの回帰テスト。

    実測バグ(2026-09-20発見、複数回再発): newssite/data/
    policy_event_registry.jsonが.github/workflows/update.ymlのgit reset
    --hard→退避復元→git addのどこにも含まれておらず、CIの実行のたびに
    空の登録簿へリセットされていた。調査の過程でbacktest_events.jsonl・
    policy_catalyst_signals.jsonにも同じ穴が見つかった――ファイルが
    増えるたびに退避・復元・git addの3箇所に書き足す必要があり、1箇所
    でも書き忘れると再発する構造だったため、PERSISTENT_STATE_FILES
    という単一の配列にまとめ、退避→reset→復元→addをループで一括処理
    する形に統一した(2026-09-20ユーザー要望「永続化対象ファイルの管理を
    一元化」)。新しいレジストリ/履歴ファイルはこの配列に1行足すだけで
    よいことを、このテストで固定する。
    """

    PERSISTENT_DATA_FILES = (
        "policy_event_registry.json",
        "theme_trend_registry.json",
        "backtest_events.jsonl",
        "policy_catalyst_signals.json",
        "theme_trend_history.jsonl",
        "verification_status.json",
    )

    def _workflow_text(self):
        path = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "update.yml"
        return path.read_text(encoding="utf-8")

    def _persistent_state_files_block(self):
        text = self._workflow_text()
        start = text.index("PERSISTENT_STATE_FILES=(")
        return text[start:text.index(")", start)]

    def test_there_is_exactly_one_workflow_definition(self):
        """実測バグ(2026-12-26発見): リポジトリ直下に update.yml の古い
        コピーが残っており、内容が .github/workflows/update.yml と大きく
        食い違っていた(15分おきの旧cron、PERSISTENT_STATE_FILES 一元化
        より前の個別cp/mv方式)。どこからも参照されていないのに、
        CIを直そうとした人がそちらを編集してしまう罠だったため削除した。"""
        root = Path(__file__).resolve().parent.parent
        self.assertFalse(
            (root / "update.yml").exists(),
            "リポジトリ直下に update.yml のコピーがある。"
            "CI定義は .github/workflows/update.yml の1つだけに保つこと",
        )

    def test_registries_are_listed_in_the_single_persistent_files_array(self):
        block = self._persistent_state_files_block()
        for name in self.PERSISTENT_DATA_FILES:
            self.assertIn(
                f"newssite/data/{name}", block,
                f"{name} がPERSISTENT_STATE_FILESに登場しません"
                "(退避・復元・git addがループ化されているため、ここに無いと3箇所とも欠落する)",
            )

    def test_persistence_is_centralized_not_scattered_per_file(self):
        # 「都度直す」への逆戻り防止: 個別ファイル名を並べたcp/mv/git addの
        # 羅列に戻すと、また同じ「1箇所書き忘れ」事故が起きる。ループで
        # 一括処理する構造(単一の配列を展開してgit addする形)が
        # 維持されていることを固定する。
        text = self._workflow_text()
        self.assertIn("ALL_PERSISTED_FILES", text)
        self.assertIn('for f in "${ALL_PERSISTED_FILES[@]}"; do', text)
        self.assertIn('git add "${FOUND_FILES[@]}"', text)
        self.assertNotIn(
            "git add data.json news.json index.html dashboard.html \\", text,
            "個別ファイル名を並べたgit addに戻っています(一元化が崩れています)",
        )

    # 人間が編集するマスタデータ(CIが実行時に書き込むものではない)。
    # これ以外のnewssite/data/*.json*は「CIが実行のたびに書き込む=
    # 日をまたいで永続化が必要」とみなし、PERSISTENT_STATE_FILESへの
    # 登場を機械的に要求する。
    HUMAN_EDITED_DATA_FILES = {"stocks.json", "rules.json"}

    def test_every_runtime_data_file_is_registered_for_persistence(self):
        # 「新しいファイルを追加したこと自体をPERSISTENT_STATE_FILESへの
        # 追加を忘れる」という、今回何度も再発した事故そのものを、個別の
        # ファイル名を覚えておかなくても機械的に検出できるようにする。
        # newssite/data/配下に新しい.json(l)を追加したのに、この配列へ
        # 追加し忘れた場合、このテストが失敗して気づける。
        data_dir = Path(__file__).resolve().parent.parent / "newssite" / "data"
        block = self._persistent_state_files_block()
        for path in sorted(data_dir.glob("*.json*")):
            if path.name in self.HUMAN_EDITED_DATA_FILES:
                continue
            self.assertIn(
                f"newssite/data/{path.name}", block,
                f"newssite/data/{path.name} がPERSISTENT_STATE_FILESに登場しません"
                "(CIのgit reset --hardで退避されず消える再発防止。人間が編集するマスタ"
                "データならHUMAN_EDITED_DATA_FILESに追加してください)",
            )


class ThemeTrendsTest(unittest.TestCase):
    """theme_trends.py: 萌芽シグナル検知の回帰テスト。

    ユーザー要望(2026-09-20)「『ビッグニュースになる可能性が高い』を最初から
    予言させる設計にはしない方がいい。代わりに『先行シグナルが何個
    集まっているか』を検出する」に基づく設計を固定する。
    """

    def setUp(self):
        self.rules = impact_mod.load()

    def _item(self, **kw):
        base = {
            "id": "n1", "title": "t", "source": "テスト媒体1", "theme_ids": ["boj_hike"], "impacts": [],
            "related": [], "source_tier": None, "future_signal": False,
            "policy_maturity": None, "category": "policy",
        }
        base.update(kw)
        return base

    def test_detect_signals_reads_only_already_computed_fields(self):
        item = self._item(
            source_tier="primary", future_signal=True,
            impacts=[{"origin": "direct"}], related=[{"title": "x"}],
        )
        signals = theme_trends.detect_signals(item, self.rules)
        self.assertEqual(
            signals,
            {"gov_source", "gov_policy", "corporate", "multi_source"},
        )

    def test_detect_signals_rd_patent_capex_keywords(self):
        rd = theme_trends.detect_signals(self._item(title="新技術の研究開発が進展"), self.rules)
        self.assertIn("rd", rd)
        patent = theme_trends.detect_signals(self._item(title="新方式で特許を取得"), self.rules)
        self.assertIn("patent", patent)
        capex = theme_trends.detect_signals(self._item(title="新工場建設で増産へ"), self.rules)
        self.assertIn("capex", capex)

    def test_detect_signals_foreign_category(self):
        signals = theme_trends.detect_signals(self._item(category="geopolitics"), self.rules)
        self.assertIn("foreign", signals)
        signals_jp = theme_trends.detect_signals(self._item(category="japan"), self.rules)
        self.assertNotIn("foreign", signals_jp)

    def test_emerging_requires_new_theme_and_at_least_two_signals(self):
        registry = {"themes": {}}
        # 1件目: 新規テーマだがシグナルが1種類・情報源も1つだけ→まだemergingにしない
        news = [self._item(id="n1", title="日銀が利上げ", source="経済産業省", source_tier="primary")]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        self.assertIsNone(stages["boj_hike"]["stage"])

        # 2件目: 別の情報源(双日)からcapexシグナルが加わり、
        # シグナル種別2つ・独立した情報源2つがそろう
        news2 = [self._item(id="n2", title="関連企業が新工場建設で増産へ", source="双日")]
        stages2 = theme_trends.record_and_classify(registry, news2, self.rules, "2026-09-20")
        self.assertEqual(stages2["boj_hike"]["stage"], "emerging")
        self.assertEqual(stages2["boj_hike"]["signal_count"], 2)
        self.assertEqual(stages2["boj_hike"]["source_count"], 2)

    def test_watch_stage_for_old_theme_with_three_or_more_signals_from_independent_sources(self):
        # 初出から日数が経ちすぎている(EMERGING_MAX_DAYSを超える)テーマは
        # emergingにはしないが、シグナルが3種類以上・かつ独立した
        # (別の情報源による)裏付けが2件以上そろえばwatchにする。
        registry = {
            "themes": {
                "boj_hike": {"first_seen": "2026-01-01", "occurrences": 1, "events": []},
            }
        }
        news = [
            self._item(id="n1", title="関連企業が新工場建設で増産へ", source="経済産業省", source_tier="primary"),
            self._item(id="n2", title="日銀の動向を注視", source="双日", future_signal=True, impacts=[{"origin": "direct"}]),
        ]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        self.assertEqual(stages["boj_hike"]["stage"], "watch")
        self.assertGreaterEqual(stages["boj_hike"]["signal_count"], 3)
        self.assertEqual(stages["boj_hike"]["event_count"], 2)
        self.assertEqual(stages["boj_hike"]["source_count"], 2)

    def test_same_source_reporting_twice_does_not_count_as_independent(self):
        # ②独立性の核心: 記事(item_id)が異なっても、情報源(source)が
        # 同じなら(例: 同じ省庁が2回発表)、独立した裏付けとしては1件
        # にしかならない。記事数と独立した情報源の数を混同しない。
        registry = {"themes": {"boj_hike": {"first_seen": "2026-01-01", "occurrences": 1, "events": []}}}
        news = [
            self._item(id="n1", title="関連企業が新工場建設で増産へ", source="経済産業省", source_tier="primary"),
            self._item(id="n2", title="経産省、追加の検討を表明", source="経済産業省",
                       future_signal=True, source_tier="primary"),
        ]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        self.assertEqual(stages["boj_hike"]["event_count"], 2, "記事自体は2件のはず")
        self.assertEqual(stages["boj_hike"]["source_count"], 1, "情報源は同じ省庁1つのはず")
        self.assertIsNone(
            stages["boj_hike"]["stage"],
            "情報源が同じ(経済産業省)なのに独立した複数シグナルとしてwatch/emergingになっています",
        )

    def test_single_article_with_many_signal_words_does_not_count_as_independent(self):
        # ②独立性: 1本の記事が政府一次情報・研究開発・特許・設備投資・
        # 関連企業発表を全部満たしていても、裏付けは1件(item_id1つ)しか
        # 無いので、シグナル種別が3つ以上そろっていてもwatchにはしない。
        registry = {"themes": {"boj_hike": {"first_seen": "2026-01-01", "occurrences": 1, "events": []}}}
        news = [self._item(
            id="n1", title="関連企業が研究開発と特許取得、新工場建設で増産へ",
            source_tier="primary", impacts=[{"origin": "direct"}],
        )]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        self.assertGreaterEqual(stages["boj_hike"]["signal_count"], 3, "シグナル種別自体は複数検出されているはず")
        self.assertEqual(stages["boj_hike"]["event_count"], 1)
        self.assertIsNone(
            stages["boj_hike"]["stage"],
            "1本の記事だけなのに、複数の独立したシグナルが集まったかのようにwatchになっています",
        )

    def test_window_counts_reflect_recent_concentration(self):
        # ③加速: 直近7/30/90日でそれぞれ独立イベント数を分けて出す
        # (単一の伸び率スコアには合成しない)。
        registry = {"themes": {"boj_hike": {"first_seen": "2026-08-01", "occurrences": 1, "events": [
            {"date": "2026-08-05", "item_id": "old1", "source": "経済産業省",
             "signals": ["gov_source"], "actor_types": ["government_jp"], "regions": [], "origin_region": "日本"},
        ]}}}
        news = [self._item(id="new1", title="関連企業が新工場建設で増産へ", source_tier="primary")]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        wc = stages["boj_hike"]["window_counts"]
        self.assertEqual(wc[7], 1)  # 直近7日はnew1のみ
        self.assertEqual(wc[90], 2)  # 90日以内はold1+new1

    def test_regions_track_international_spread(self):
        # ④国際的な広がり: 見出しに含まれる国・地域名から、何か国・地域
        # からシグナルが上がっているかを数える。
        registry = {"themes": {"boj_hike": {"first_seen": "2026-09-20", "occurrences": 1, "events": []}}}
        news = [
            self._item(id="n1", title="経済産業省が方針を検討", source_tier="primary"),
            self._item(id="n2", title="米商務省が新たな輸出規制を発表", source_tier="primary"),
        ]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        self.assertEqual(set(stages["boj_hike"]["regions"]), {"日本", "米国"})
        self.assertEqual(stages["boj_hike"]["region_count"], 2)

    def test_actor_types_expose_which_kind_of_source_not_just_a_count(self):
        # ②'情報源の種類の可視化: 「メディア5件」なのか「政府+企業+研究
        # 機関+海外+メディア」なのかで意味が違う、という指摘への対応。
        # 件数だけでなく、どの種類の主体から発生したかを開示する。
        registry = {"themes": {"boj_hike": {"first_seen": "2026-09-20", "occurrences": 1, "events": []}}}
        news = [
            self._item(id="n1", title="経済産業省が検討", source="経済産業省", source_tier="primary"),
            self._item(id="n2", title="米商務省が発表", source="ロイター"),
            self._item(id="n3", title="関連企業が新工場建設で増産へ", source="双日", impacts=[{"origin": "direct"}]),
            self._item(id="n4", title="東京大学が研究成果を発表", source="日本経済新聞"),
            self._item(id="n5", title="IAEAが声明を発表", source="共同通信"),
        ]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        info = stages["boj_hike"]
        self.assertEqual(
            set(info["actor_type_labels"]),
            {"日本政府・省庁", "海外政府・当局", "関連企業", "研究機関・大学", "国際機関"},
        )

    def test_origin_region_confident_for_named_agency_or_primary_source_otherwise_unknown(self):
        # ④地域情報(発信元): 機関名が見出しに明示されている場合、または
        # GOV_FEED経由(source_tier=primary)の場合だけ発信元を確定する。
        # 単なる国名の言及だけでは、その国が主体か対象か判別できないため
        # 「不明」のままにする(推測で埋めない)。
        jp_gov = self._item(title="経済産業省が方針を決定", source_tier="primary")
        self.assertEqual(theme_trends.detect_origin_region(jp_gov), "日本")

        us_gov = self._item(title="米商務省が新たな輸出規制を発表")
        self.assertEqual(theme_trends.detect_origin_region(us_gov), "米国")

        ambiguous = self._item(title="台湾情勢を巡り中国が反発")  # 主体か対象か不明
        self.assertIsNone(theme_trends.detect_origin_region(ambiguous))

    def test_milestones_persist_after_events_decay(self):
        # ⑤成長履歴: milestonesは、対応するeventがSIGNAL_WINDOW_DAYSの
        # 経過でeventsから間引かれた後も、削除・上書きされずに残り続ける
        # (「最初に検知した時点」を後から検証できるようにするため)。
        old_date = theme_trends._shift_date("2026-09-20", -(theme_trends.SIGNAL_WINDOW_DAYS + 5))
        registry = {
            "themes": {
                "boj_hike": {
                    "first_seen": old_date,
                    "occurrences": 1,
                    "events": [{
                        "date": old_date, "item_id": "old1", "source": "経済産業省",
                        "signals": ["gov_source"], "actor_types": ["government_jp"],
                        "regions": [], "origin_region": "日本",
                    }],
                    "milestones": {"government_jp": old_date},
                },
            }
        }
        news = [self._item(id="n1", title="日銀が追加利上げを検討", source="テスト媒体2", future_signal=True)]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        self.assertEqual(stages["boj_hike"]["event_count"], 1, "古いeventは間引かれ、今回の1件だけが残るはず")
        milestone_types = {m["actor_type_label"] for m in stages["boj_hike"]["milestones"]}
        self.assertIn(
            "日本政府・省庁", milestone_types,
            "eventsから間引かれた後もmilestones(成長履歴)には残り続けるべきです",
        )

    def test_milestones_record_new_actor_type_the_first_time_it_appears(self):
        registry = {"themes": {"boj_hike": {"first_seen": "2026-09-01", "occurrences": 1, "events": []}}}
        news1 = [self._item(id="n1", title="経済産業省が検討", source="経済産業省", source_tier="primary")]
        theme_trends.record_and_classify(registry, news1, self.rules, "2026-09-01")

        news2 = [self._item(id="n2", title="関連企業が新工場建設で増産へ", source="双日",
                             impacts=[{"origin": "direct"}])]
        stages = theme_trends.record_and_classify(registry, news2, self.rules, "2026-09-10")
        milestones = {m["actor_type_label"]: m["date"] for m in stages["boj_hike"]["milestones"]}
        self.assertEqual(milestones.get("日本政府・省庁"), "2026-09-01")
        self.assertEqual(milestones.get("関連企業"), "2026-09-10")

    def test_growth_counts_how_many_actor_types_recently_appeared(self):
        # 2026-09-20ユーザー要望「新興テーマの成長速度」: 全何種類の情報源
        # のうち直近RECENT_GROWTH_WINDOW_DAYS日以内に新たに加わったのは
        # 何種類かを、単一スコアに合成せず生の件数として出すことを固定する。
        old_date = theme_trends._shift_date("2026-09-20", -(theme_trends.RECENT_GROWTH_WINDOW_DAYS + 10))
        registry = {
            "themes": {
                "fusion": {
                    "first_seen": old_date, "occurrences": 5, "events": [],
                    "milestones": {"research": old_date, "government_jp": old_date},
                },
            }
        }
        news = [self._item(
            id="n1", title="関連企業が発表", source="双日", theme_ids=["fusion"], impacts=[{"origin": "direct"}],
        )]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        growth = stages["fusion"]["growth"]
        self.assertEqual(growth["window_days"], theme_trends.RECENT_GROWTH_WINDOW_DAYS)
        self.assertEqual(growth["total_actor_types"], 3, "research/government_jp(既存) + corporate(今回)")
        self.assertEqual(growth["recent_new_actor_types"], 1, "直近で新たに増えたのはcorporateの1種類だけのはず")

    def test_growth_is_zero_when_no_new_actor_type_recently_appeared(self):
        # 全部が昔からの情報源種別なら、直近の新規追加数は0(=無理に
        # 「増えている」と言わない)。
        old_date = theme_trends._shift_date("2026-09-20", -(theme_trends.RECENT_GROWTH_WINDOW_DAYS + 10))
        registry = {
            "themes": {
                "fusion": {
                    "first_seen": old_date, "occurrences": 5, "events": [],
                    "milestones": {"research": old_date},
                },
            }
        }
        news = [self._item(id="n1", title="研究が進展", theme_ids=["fusion"])]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        self.assertEqual(stages["fusion"]["growth"]["recent_new_actor_types"], 0)

    def test_research_and_international_org_signals(self):
        research = self._item(title="東京大学の研究グループが新技術を開発")
        self.assertIn("research", theme_trends.detect_actor_types(research, self.rules))
        intl = self._item(title="IAEAが新たな安全基準を発表")
        self.assertIn("international_org", theme_trends.detect_actor_types(intl, self.rules))

    def test_backward_compatible_with_registry_written_by_older_schema(self):
        # 実測バグ再発防止: 本番のtheme_trend_registry.jsonには、
        # source/actor_types/origin_regionを追加する前のスキーマで書かれた
        # イベント(item_id/date/signals/regionsのみ)が既に残っている。
        # 新しいコードでこの登録簿を読み込んでもKeyErrorで落ちず、
        # 欠けている情報は「無し」として安全に扱われることを固定する。
        registry = {
            "themes": {
                "boj_hike": {
                    "first_seen": "2026-09-20",
                    "occurrences": 1,
                    "events": [
                        {"date": "2026-09-20", "item_id": "old1", "signals": ["multi_source"], "regions": []},
                    ],
                },
            }
        }
        news = [self._item(id="n2", title="日銀が利上げを検討", source="双日", future_signal=True)]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        info = stages["boj_hike"]
        self.assertEqual(info["event_count"], 2)
        self.assertEqual(info["source_count"], 1, "スキーマ移行前のイベントはsource不明のため独立情報源には数えない")

    def test_legacy_event_gets_enriched_when_same_item_reappears(self):
        # 実測バグ再発防止(本番調査2026-09-20): スキーマ移行前に記録された
        # イベント(source/actor_types欠落)は、原則1(1記事=1独立イベント)
        # によりitem_idが同じなら新規イベント追加はされない。しかし
        # そのままだとイベント自体が永久にsource不明のまま凍結され、
        # 現在のコードなら分かるはずの情報源が90日間ずっと独立性判定に
        # 寄与できなくなる(本番のjp_politics等で実際に確認)。イベント数を
        # 増やさずに欠けている情報だけをその場で補完することを固定する。
        registry = {
            "themes": {
                "jp_politics": {
                    "first_seen": "2026-09-20",
                    "occurrences": 1,
                    "events": [
                        {"date": "2026-09-20", "item_id": "old1", "source": "",
                         "signals": ["gov_source"], "actor_types": [], "regions": [], "origin_region": None},
                    ],
                },
            }
        }
        news = [self._item(
            id="old1", title="金融庁が発表", source="金融庁", source_tier="primary",
            theme_ids=["jp_politics"],
        )]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        info = stages["jp_politics"]
        self.assertEqual(info["event_count"], 1, "同じitem_idの再出現は新規イベントにしない")
        self.assertEqual(info["source_count"], 1, "旧イベントのsourceがその場で補完されるはず")
        event = registry["themes"]["jp_politics"]["events"][0]
        self.assertEqual(event["source"], "金融庁")
        self.assertEqual(event["actor_types"], ["government_jp"])

    def test_enrich_event_fills_any_empty_field_generically_not_by_field_name(self):
        # 2026-09-20ユーザー要望: 「今後もデータの鮮度を維持する仕組み」を
        # 個別フィールドの決め打ちではなく一般化して固定する。将来
        # _ENRICHABLE_EVENT_FIELDSに新フィールドを足しても、同じ
        # 「既存が空なら補完・既存が値ありなら上書きしない」規則が
        # そのまま働くことをここで検証する。
        existing = {
            "date": "2026-09-20", "item_id": "old1", "source": "",
            "signals": [], "actor_types": [], "regions": [], "origin_region": None,
        }
        fresh = {
            "source": "経済産業省", "signals": {"gov_source"},
            "actor_types": {"government_jp"}, "regions": {"日本"}, "origin_region": "日本",
        }
        newly_known = theme_trends._enrich_event(existing, fresh)
        self.assertEqual(existing["source"], "経済産業省")
        self.assertEqual(existing["signals"], ["gov_source"])
        self.assertEqual(existing["actor_types"], ["government_jp"])
        self.assertEqual(existing["regions"], ["日本"])
        self.assertEqual(existing["origin_region"], "日本")
        self.assertEqual(newly_known, {"government_jp"})

    def test_enrich_event_never_overwrites_a_field_that_already_has_a_value(self):
        # 転載・二次報道などで後から不完全な情報が来ても、既に確定している
        # 値(最初に判明したsource等)を薄める方向には絶対に書き換えない。
        existing = {
            "date": "2026-09-20", "item_id": "old1", "source": "経済産業省",
            "signals": ["gov_source"], "actor_types": ["government_jp"],
            "regions": ["日本"], "origin_region": "日本",
        }
        fresh = {
            "source": "双日", "signals": {"capex"},
            "actor_types": {"corporate"}, "regions": {"米国"}, "origin_region": "米国",
        }
        newly_known = theme_trends._enrich_event(existing, fresh)
        self.assertEqual(existing["source"], "経済産業省")
        self.assertEqual(existing["actor_types"], ["government_jp"])
        self.assertEqual(existing["origin_region"], "日本")
        self.assertEqual(newly_known, set(), "既に値があるフィールドはmilestonesにも反映しない")

    def test_diagnosis_explains_which_condition_is_unmet(self):
        # 2026-09-20ユーザー要望: 「独立情報源 1/2、シグナル 3/2 →
        # 情報源があと1つ必要」のように、なぜemerging/watchにならないのか
        # 判定条件を変えずに説明できることを固定する。
        registry = {"themes": {}}
        news = [
            self._item(id="n1", title="関連企業が新工場建設で増産へ", source="経済産業省",
                       source_tier="primary", future_signal=True, impacts=[{"origin": "direct"}]),
        ]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        diag = stages["boj_hike"]["diagnosis"]
        self.assertIsNone(stages["boj_hike"]["stage"])
        self.assertEqual(diag["source_count"], 1)
        self.assertEqual(diag["required_sources"], theme_trends.MIN_INDEPENDENT_SOURCES)
        self.assertEqual(diag["target_stage"], "emerging")
        self.assertIn("情報源があと1件必要", diag["missing"])
        self.assertFalse(any("シグナル" in m for m in diag["missing"]), "シグナル種別は既に条件を満たしているはず")

    def test_diagnosis_targets_watch_not_emerging_for_old_theme(self):
        # is_new_theme=Falseのテーマにemergingの必要数(ハードルが低い方)を
        # 見せると、到達不可能な目標を示すことになるため、必ずwatchを
        # 「次に目指す段階」として説明することを固定する。
        registry = {
            "themes": {"boj_hike": {"first_seen": "2026-01-01", "occurrences": 1, "events": []}},
        }
        news = [self._item(id="n1", title="日銀が動向を注視", source="経済産業省", source_tier="primary")]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        diag = stages["boj_hike"]["diagnosis"]
        self.assertEqual(diag["target_stage"], "watch")
        self.assertEqual(diag["required_signals"], theme_trends.WATCH_MIN_SIGNALS)

    def test_first_seen_is_never_overwritten(self):
        # ⑤前段階の保存: 一度記録したfirst_seenは、その後何度呼んでも
        # 上書きしない(後から「何日前に検知していたか」を検証できるように)。
        registry = {"themes": {"boj_hike": {"first_seen": "2026-08-01", "occurrences": 3, "events": []}}}
        news = [self._item(id="n1", title="日銀が動向を注視")]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        self.assertEqual(stages["boj_hike"]["first_seen"], "2026-08-01")

    def test_signals_decay_after_window_without_reinforcement(self):
        # SIGNAL_WINDOW_DAYSを超えて再確認されなかったシグナルは、
        # 「今も生きている根拠」から外れる(過去1回きりの言及で永久に
        # 要監視のままになることを防ぐ)。
        old_date = theme_trends._shift_date("2026-09-20", -(theme_trends.SIGNAL_WINDOW_DAYS + 5))
        registry = {
            "themes": {
                "boj_hike": {
                    "first_seen": "2026-01-01",
                    "occurrences": 5,
                    "events": [
                        {"date": old_date, "item_id": "old1", "source": "経済産業省",
                         "signals": ["gov_source", "gov_policy"], "actor_types": ["government_jp"],
                         "regions": [], "origin_region": "日本"},
                        {"date": old_date, "item_id": "old2", "source": "双日",
                         "signals": ["capex"], "actor_types": ["corporate"], "regions": [], "origin_region": None},
                    ],
                },
            }
        }
        news = [self._item(id="n1", title="日銀が動向を注視", source_tier=None)]
        stages = theme_trends.record_and_classify(registry, news, self.rules, "2026-09-20")
        self.assertEqual(stages["boj_hike"]["signal_count"], 0)
        self.assertIsNone(stages["boj_hike"]["stage"])

    def test_best_stage_for_theme_ids_prefers_emerging_over_watch(self):
        info = {
            "a": {"stage": "watch", "stage_label": "👀 要監視テーマ", "signal_count": 3, "signal_labels": []},
            "b": {"stage": "emerging", "stage_label": "🔎 新興テーマ", "signal_count": 2, "signal_labels": []},
        }
        best = theme_trends.best_stage_for_theme_ids(["a", "b"], info)
        self.assertEqual(best["stage"], "emerging")


class ThemeTrendHistoryTest(unittest.TestCase):
    """theme_trend_history.py: 「監視」用スナップショットの回帰テスト
    (2026-09-20ユーザー要望「機能追加より監視」「今は判定を追加せず
    データを貯める段階でいい」)。判定条件には一切触れず、1日1テーマに
    つき1行だけ記録することだけを固定する。
    """

    def _tmp_path(self):
        import tempfile
        f = tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False)
        f.close()
        return Path(f.name)

    def test_records_one_row_per_theme_per_day(self):
        path = self._tmp_path()
        info = {"fusion": {"stage": "emerging", "signal_count": 2, "event_count": 2, "source_count": 2,
                            "actor_type_count": 1, "actor_type_breakdown": [], "region_count": 0,
                            "regions": [], "origin_regions": [], "first_seen": "2026-09-20",
                            "window_counts": {}, "milestones": [], "growth": {}}}
        n1 = theme_trend_history.record_snapshot(info, "2026-09-20", path=path)
        n2 = theme_trend_history.record_snapshot(info, "2026-09-20", path=path)
        self.assertEqual(n1, 1)
        self.assertEqual(n2, 0, "同じ日に2回ビルドしても2行目は書かないはず")
        rows = theme_trend_history.load_snapshots(path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["theme_id"], "fusion")
        self.assertEqual(rows[0]["stage"], "emerging")

    def test_records_new_row_for_a_different_day(self):
        path = self._tmp_path()
        info = {"fusion": {"stage": None, "signal_count": 1, "event_count": 1, "source_count": 1,
                            "actor_type_count": 0, "actor_type_breakdown": [], "region_count": 0,
                            "regions": [], "origin_regions": [], "first_seen": "2026-09-20",
                            "window_counts": {}, "milestones": [], "growth": {}}}
        theme_trend_history.record_snapshot(info, "2026-09-20", path=path)
        theme_trend_history.record_snapshot(info, "2026-09-21", path=path)
        rows = theme_trend_history.load_snapshots(path)
        self.assertEqual([r["day"] for r in rows], ["2026-09-20", "2026-09-21"])


class ThemeTrendMonitorTest(unittest.TestCase):
    """theme_trend_monitor.py: ⑥同一ニュースの転載が別情報源として
    重複カウントされていないかの監視レポート(2026-09-20ユーザー要望
    「⑥は今後かなり重要」)。判定条件は変えず、読み取り専用で疑わしい
    ケースにフラグを立てるだけであることを固定する。
    """

    def test_flags_same_topic_reported_under_different_sources(self):
        registry = {
            "themes": {
                "fusion": {
                    "first_seen": "2026-09-20", "occurrences": 1,
                    "events": [
                        {"date": "2026-09-20", "item_id": "a", "source": "Yahoo!ニュース",
                         "title": "経産省、核融合の実証実験に追加支援を発表",
                         "signals": ["gov_source"], "actor_types": [], "regions": [], "origin_region": None},
                        {"date": "2026-09-20", "item_id": "b", "source": "livedoor NEWS",
                         "title": "経産省が核融合の実証実験に追加支援を発表",
                         "signals": ["gov_source"], "actor_types": [], "regions": [], "origin_region": None},
                    ],
                },
            }
        }
        flags = theme_trend_monitor.audit_repost_collisions(registry)
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]["theme_id"], "fusion")

    def test_does_not_flag_genuinely_different_stories(self):
        registry = {
            "themes": {
                "fusion": {
                    "first_seen": "2026-09-20", "occurrences": 1,
                    "events": [
                        {"date": "2026-09-20", "item_id": "a", "source": "経済産業省",
                         "title": "経産省が核融合の実証実験に追加支援を発表",
                         "signals": ["gov_source"], "actor_types": [], "regions": [], "origin_region": None},
                        {"date": "2026-09-24", "item_id": "b", "source": "東京大学",
                         "title": "東京大学の研究グループが新しいプラズマ閉じ込め方式を開発",
                         "signals": ["rd"], "actor_types": ["research"], "regions": [], "origin_region": None},
                    ],
                },
            }
        }
        flags = theme_trend_monitor.audit_repost_collisions(registry)
        self.assertEqual(flags, [])

    def test_does_not_flag_same_source_reporting_twice(self):
        # 情報源が同じなら、そもそも独立性判定に1件しか寄与しないので
        # 転載チェックの対象外(既存の②の仕組みで既に処理済み)。
        registry = {
            "themes": {
                "fusion": {
                    "first_seen": "2026-09-20", "occurrences": 1,
                    "events": [
                        {"date": "2026-09-20", "item_id": "a", "source": "経済産業省",
                         "title": "経産省が核融合の実証実験に追加支援を発表",
                         "signals": ["gov_source"], "actor_types": [], "regions": [], "origin_region": None},
                        {"date": "2026-09-24", "item_id": "b", "source": "経済産業省",
                         "title": "経産省、核融合の実証実験に追加支援を発表",
                         "signals": ["gov_source"], "actor_types": [], "regions": [], "origin_region": None},
                    ],
                },
            }
        }
        flags = theme_trend_monitor.audit_repost_collisions(registry)
        self.assertEqual(flags, [])

    def test_audit_milestone_regressions_finds_no_issue_when_monotonic(self):
        # ④milestones/first_seenが正しく蓄積されている(=増えるだけで
        # 減ったり書き換わったりしない)通常ケースでは、何も検出しない。
        rows = [
            {"theme_id": "fusion", "day": "2026-09-20", "first_seen": "2026-09-20",
             "milestones": [{"date": "2026-09-20", "actor_type_label": "研究機関・大学"}]},
            {"theme_id": "fusion", "day": "2026-09-24", "first_seen": "2026-09-20",
             "milestones": [
                 {"date": "2026-09-20", "actor_type_label": "研究機関・大学"},
                 {"date": "2026-09-24", "actor_type_label": "日本政府・省庁"},
             ]},
        ]
        self.assertEqual(theme_trend_monitor.audit_milestone_regressions(rows), [])

    def test_audit_milestone_regressions_flags_first_seen_change(self):
        rows = [
            {"theme_id": "fusion", "day": "2026-09-20", "first_seen": "2026-09-20", "milestones": []},
            {"theme_id": "fusion", "day": "2026-09-21", "first_seen": "2026-09-21", "milestones": []},
        ]
        flags = theme_trend_monitor.audit_milestone_regressions(rows)
        self.assertEqual(len(flags), 1)
        self.assertIn("first_seen", flags[0]["issue"])

    def test_audit_milestone_regressions_flags_milestone_date_or_disappearance_change(self):
        rows = [
            {"theme_id": "fusion", "day": "2026-09-20", "first_seen": "2026-09-20",
             "milestones": [{"date": "2026-09-20", "actor_type_label": "研究機関・大学"}]},
            {"theme_id": "fusion", "day": "2026-09-21", "first_seen": "2026-09-20",
             "milestones": [{"date": "2026-09-21", "actor_type_label": "研究機関・大学"}]},
            {"theme_id": "fusion", "day": "2026-09-22", "first_seen": "2026-09-20", "milestones": []},
        ]
        flags = theme_trend_monitor.audit_milestone_regressions(rows)
        issues = [f["issue"] for f in flags]
        self.assertTrue(any("日付が" in i for i in issues), issues)
        self.assertTrue(any("消失" in i for i in issues), issues)


class InfraMonitorTest(unittest.TestCase):
    """infra_monitor.py: パイプライン基盤(GitHub Actions・ローカル
    watchdog・永続化ファイル)の稼働監視(2026-09-21ユーザー要望「機能
    追加より長期的な安定稼働の監視・再発防止を優先」)。ニュース判定・
    萌芽シグナル等の判定ロジックには一切触れない、読み取り専用の
    ロジックであることを固定する。
    """

    def test_classify_status_thresholds(self):
        self.assertEqual(infra_monitor.classify_status(30)[0], "🟢")
        self.assertEqual(infra_monitor.classify_status(120)[0], "🟡")
        self.assertEqual(infra_monitor.classify_status(200)[0], "🟠")
        self.assertEqual(infra_monitor.classify_status(500)[0], "🔴")
        self.assertEqual(infra_monitor.classify_status(None)[0], "🟠")

    def test_minutes_since_computes_elapsed_from_iso(self):
        now = datetime.now(JST)
        past = (now - timedelta(minutes=45)).isoformat()
        age = infra_monitor._minutes_since(past, now=now)
        self.assertAlmostEqual(age, 45, delta=1)

    def test_minutes_since_returns_none_for_missing_or_invalid(self):
        self.assertIsNone(infra_monitor._minutes_since(None))
        self.assertIsNone(infra_monitor._minutes_since("not-a-date"))

    def test_count_schedule_triggers_within_ignores_workflow_dispatch(self):
        # workflow_dispatch(手動発火・watchdogによる補完含む)は「本来の
        # cronが発火した回数」ではないため、実測トリガー数のカウントには
        # 含めない(想定と実測を正しく比較するため)。
        from newssite.infra_monitor import count_schedule_triggers_within
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        runs = [
            {"event": "schedule", "createdAt": now_iso},
            {"event": "workflow_dispatch", "createdAt": now_iso},
            {"event": "schedule", "createdAt": "2020-01-01T00:00:00Z"},  # 期間外
        ]
        self.assertEqual(count_schedule_triggers_within(runs, hours=24), 1)

    def test_count_schedule_triggers_within_returns_none_when_gh_unavailable(self):
        from newssite.infra_monitor import count_schedule_triggers_within
        self.assertIsNone(count_schedule_triggers_within(None, hours=24))

    def test_watchdog_status_parses_log_and_counts_recent_dispatches(self):
        import tempfile
        now = datetime.now()
        recent = (now - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
        old = (now - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")
        content = (
            f"{old} ⏰ 最終更新から999分経過(閾値180分)。GitHub Actionsのscheduleが未発火の可能性 → workflow_dispatchで補う\n"
            f"{old} ✅ workflow_dispatch成功\n"
            f"{recent} ⏰ 最終更新から200分経過(閾値180分)。GitHub Actionsのscheduleが未発火の可能性 → workflow_dispatchで補う\n"
            f"{recent} ✅ workflow_dispatch成功\n"
            f"{now.strftime('%Y-%m-%d %H:%M:%S')} ✅ 最終更新から10分。正常(閾値180分)\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8") as f:
            f.write(content)
            path = Path(f.name)
        status = infra_monitor.watchdog_status(path)
        self.assertTrue(status["log_found"])
        self.assertEqual(status["dispatch_count_24h"], 1, "10日前の発火は24hカウントに含めてはいけない")
        self.assertEqual(status["dispatch_count_7d"], 1, "10日前の発火は7dカウントに含めてはいけない")

    def test_watchdog_status_missing_log_reports_not_found(self):
        status = infra_monitor.watchdog_status(Path("/tmp/does-not-exist-jp-news-watchdog.log"))
        self.assertFalse(status["log_found"])

    def test_persistent_file_git_freshness_reports_none_for_untracked_path(self):
        # git履歴に存在しないファイルは「不明」として扱う(存在しない=
        # 異常、と決めつけない。新規追加直後で1回もコミットが無い場合等)。
        result = infra_monitor.persistent_file_git_freshness(files=("__definitely_not_a_real_file__.json",))
        self.assertIsNone(result["__definitely_not_a_real_file__.json"]["last_commit"])


class VerificationStatusTest(unittest.TestCase):
    """verification_status.py: 「検証・開発ステータス」パネルの回帰
    テスト(2026-09-21ユーザー要望「今どこまで完成しているのか・データが
    十分に集まったのか・次のバックテスト段階へ進める状態になったのか、が
    一目で分かるように」)。萌芽シグナルの判定条件(theme_trends.py)には
    一切関与しない、完全に別軸の集計であることを固定する。
    """

    def _row(self, theme_id, day, first_seen, source_count=0, milestones=None):
        return {
            "theme_id": theme_id, "day": day, "first_seen": first_seen,
            "source_count": source_count, "milestones": milestones or [],
        }

    def test_age_checkpoints_use_first_seen_not_just_elapsed_days_since_a_fixed_point(self):
        rows = [
            self._row("old_theme", "2026-08-01", "2026-06-01"),  # first_seenから112日
            self._row("new_theme", "2026-09-20", "2026-09-15"),  # first_seenから6日
        ]
        status = verification_status.compute_status(rows, today="2026-09-21")
        self.assertEqual(status["total_themes"], 2)
        self.assertEqual(status["age_ge"][90], 1, "old_themeだけ90日以上のはず")
        self.assertEqual(status["age_ge"][7], 1, "new_themeは7日未満なので含まれないはず")

    def test_meaningful_signal_required_not_just_elapsed_days(self):
        # ユーザー方針「単純に一定日数が経過しただけで判断しない。
        # バックテストに十分なデータが揃ったかという観点で判断する」。
        # 30日以上経過していても、独立情報源もmilestonesも無い(=単発の
        # 言及で終わった)テーマはtrackableに数えないことを固定する。
        rows = [self._row("stale_but_thin", "2026-08-01", "2026-07-01", source_count=1, milestones=[])]
        status = verification_status.compute_status(rows, today="2026-09-21")
        self.assertEqual(status["age_ge"][30], 1, "経過日数自体は30日以上のはず")
        self.assertEqual(status["trackable_for_backtest"], 0, "信号が薄いテーマはtrackableに数えないはず")

    def test_multi_source_theme_uses_peak_value_not_latest_snapshot(self):
        # 一時的に盛り上がって収束したテーマの実績を見落とさないよう、
        # 全期間の最大値(ピーク時)を採用することを固定する。
        rows = [
            self._row("spiked", "2026-08-01", "2026-07-01", source_count=3),
            self._row("spiked", "2026-08-15", "2026-07-01", source_count=1),  # 収束後
        ]
        status = verification_status.compute_status(rows, today="2026-09-21")
        self.assertEqual(status["multi_source_themes"], 1, "ピーク時のsource_count=3を見落としてはいけない")

    def test_phase_is_ready_for_backtest_once_enough_trackable_themes_exist(self):
        rows = [
            self._row(f"theme{i}", "2026-08-01", "2026-07-01", source_count=2, milestones=[{"date": "x"}])
            for i in range(5)
        ]
        status = verification_status.compute_status(rows, today="2026-09-21")
        self.assertEqual(status["trackable_for_backtest"], 5)
        self.assertEqual(status["phase"], "ready_for_backtest")

    def test_phase_stays_accumulating_below_minimum_theme_count(self):
        rows = [
            self._row(f"theme{i}", "2026-08-01", "2026-07-01", source_count=2, milestones=[{"date": "x"}])
            for i in range(4)  # MIN_TRACKABLE_THEMES_FOR_BACKTEST(5)未満
        ]
        status = verification_status.compute_status(rows, today="2026-09-21")
        self.assertEqual(status["phase"], "accumulating")

    def test_ready_for_backtest_milestone_is_never_overwritten_once_reached(self):
        # first_seenと全く同じ原則: 一度「分析可能」に到達した日付は、
        # その後trackable数が減っても絶対に上書きしない(いつ十分な
        # データが集まったかを後から追跡できるようにするため)。
        import os
        import tempfile
        fd, tmp_name = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        path = Path(tmp_name)
        path.unlink()  # 「まだ存在しない」状態から始める(_load_status_fileの初回パス)
        ready_rows = [
            self._row(f"theme{i}", "2026-08-01", "2026-07-01", source_count=2, milestones=[{"date": "x"}])
            for i in range(5)
        ]
        result1 = verification_status.record_and_get_status(
            ready_rows, today="2026-09-21", persist=True, status_path=path,
        )
        self.assertEqual(result1["milestones"].get("ready_for_backtest"), "2026-09-21")

        # 翌日、データが減って基準を割り込んでも、既に記録した日付は消えない
        result2 = verification_status.record_and_get_status(
            [], today="2026-09-22", persist=True, status_path=path,
        )
        self.assertEqual(
            result2["milestones"].get("ready_for_backtest"), "2026-09-21",
            "一度到達した日付が上書き/消失しています(first_seenと同じ不変性が壊れています)",
        )
        path.unlink(missing_ok=True)

    def test_accumulating_milestone_is_set_on_first_call(self):
        import os
        import tempfile
        fd, tmp_name = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        path = Path(tmp_name)
        path.unlink()
        result = verification_status.record_and_get_status([], today="2026-09-21", persist=True, status_path=path)
        self.assertEqual(result["milestones"].get("accumulating"), "2026-09-21")
        path.unlink(missing_ok=True)


class VerificationStatusHtmlTest(unittest.TestCase):
    """verification_status_html()(render.py): 本番データの数値に応じて
    文言が自動で変わることを固定する(ユーザー方針:「検証が終わった」の
    ような人間向け固定文言にしない)。
    """

    def test_returns_empty_string_when_no_status(self):
        self.assertEqual(render.verification_status_html(None), "")

    def test_accumulating_phase_shows_live_counts(self):
        v = {
            "phase": "accumulating", "total_themes": 12,
            "age_ge": {7: 9, 14: 6, 30: 4, 90: 0},
            "multi_source_themes": 3, "milestone_themes": 8,
            "trackable_for_backtest": 2, "trackable_min_days": 30,
            "min_trackable_themes_for_backtest": 5,
            "milestones": {"accumulating": "2026-09-21"},
        }
        html_fragment = render.verification_status_html(v)
        self.assertIn("データ蓄積中", html_fragment)
        self.assertIn("初検知テーマ：12件", html_fragment)
        self.assertIn("30日以上追跡可能：4件", html_fragment)
        self.assertIn("7日追跡可能：9件", html_fragment)
        self.assertIn("投資判断や将来予測ではなく", html_fragment, "免責文言が常に出ることを固定する")
        self.assertIn('data-phase="accumulating"', html_fragment)

    def test_ready_for_backtest_phase_shows_backtest_ready(self):
        v = {
            "phase": "ready_for_backtest", "total_themes": 20,
            "age_ge": {7: 20, 14: 18, 30: 12, 90: 5},
            "multi_source_themes": 10, "milestone_themes": 15,
            "trackable_for_backtest": 6, "trackable_min_days": 30,
            "min_trackable_themes_for_backtest": 5,
            "milestones": {"accumulating": "2026-09-21", "ready_for_backtest": "2026-11-01"},
        }
        html_fragment = render.verification_status_html(v)
        self.assertIn("Backtest Ready", html_fragment)
        self.assertIn("2026-11-01", html_fragment)
        self.assertIn('data-phase="ready_for_backtest"', html_fragment)

    def test_phase_text_is_not_a_hardcoded_human_written_sentence(self):
        # ユーザー方針「『検証が終わった』という人間向けの固定文言では
        # なく、実際の蓄積データに応じて状態が変化する仕組みにする」。
        # total_themesを変えると表示も追従することを固定する(=定数を
        # 埋め込んだだけの静的テンプレートになっていないことの確認)。
        base = {
            "phase": "accumulating", "age_ge": {7: 0, 14: 0, 30: 0, 90: 0},
            "multi_source_themes": 0, "milestone_themes": 0,
            "trackable_for_backtest": 0, "trackable_min_days": 30,
            "min_trackable_themes_for_backtest": 5, "milestones": {},
        }
        html_a = render.verification_status_html({**base, "total_themes": 3})
        html_b = render.verification_status_html({**base, "total_themes": 99})
        self.assertIn("初検知テーマ：3件", html_a)
        self.assertIn("初検知テーマ：99件", html_b)
        self.assertNotEqual(html_a, html_b)


class PriorTopicsTest(unittest.TestCase):
    """News Novelty(初出/続報/再報道)の過去照合インデックスの回帰テスト。

    実測バグ(2026-12-26): backtest_events.jsonl は「ニュース×銘柄」で
    1行なので同じ見出しが影響銘柄の数だけ重複して入る(実測18,776行の
    うちユニークは2,386件=87%が重複)。それを毎回のビルドで総当たり比較し、
    しかも比較のたびに過去見出し側の_bigrams()を作り直していたため、
    ニュース14件のビルドで1.74秒(全体の90%)をこの照合だけに使っていた。
    過去ログは毎回のビルドで増え続けるため、放置すると実行時間が履歴の
    長さに比例して伸び続ける構造だった。
    """

    def test_matches_is_identical_to_bruteforce_same_topic(self):
        """索引経由の判定が、従来の総当たり any(_same_topic(...)) と
        完全に同じ結果を返すこと(高速化で判定が変わっていないこと)。"""
        priors = [
            "日銀が追加利上げを決定政策金利は075へ",
            "半導体の対中輸出規制を米国が強化",
            "円安が進行し1ドル160円台",
            "トヨタが過去最高益を更新",
            "",
            "短い",
        ]
        prior_norms = [rss._normalize(t) for t in priors]
        index = rss.PriorTopics(prior_norms)
        queries = [
            "日銀が追加利上げを決定市場は上昇",      # 先頭一致で続報
            "半導体の対中輸出規制を米国が強化すると発表",  # 類似度で続報
            "日経平均が年初来高値を更新",            # どれとも似ていない
            "円安が進行し1ドル160円台に",
            "トヨタ",
            "",
            "短い",
        ]
        for q in queries:
            norm = rss._normalize(q)
            expected = any(rss._same_topic(norm, p) for p in prior_norms)
            self.assertEqual(index.matches(norm), expected, f"判定が変わった: {q!r}")

    def test_build_news_uses_the_index_instead_of_bruteforce(self):
        """build_news()が索引を使い、過去見出しのbigramを記事ごとに
        作り直さないこと。見出しが同じ行(影響銘柄の数だけある)も1回で済む。"""
        priors = [f"過去の政策ニュース番号{i}の見出し" for i in range(200)] * 8
        items = [{
            "id": f"n{i}", "title": f"まったく無関係な話題{i}", "url": f"https://example.com/{i}",
            "source": "テスト媒体", "published_at": "2026-12-26 09:00", "related": [],
            "feed_category": "japan", "feed_categories": ["japan"], "feed_weight": 1,
        } for i in range(10)]
        calls = []
        real_bigrams = rss._bigrams

        def counting_bigrams(text):
            calls.append(text)
            return real_bigrams(text)

        with mock.patch.object(analyze.backtest_mod, "load_prior_titles", return_value=priors), \
                mock.patch.object(rss, "_bigrams", counting_bigrams):
            news = analyze.build_news(raw_items=items, use_llm=False, persist_lifecycle=False)
        self.assertEqual(len(news), len(items))
        # 索引の構築200回 + 記事ごとに1回。総当たりなら 200×10×2 = 4,000回になる
        self.assertLessEqual(len(calls), 200 + len(items) + 10)

    def test_similarity_threshold_boundary(self):
        """類似度0.42ちょうどは同じ話題、わずかに下は別の話題であること。
        従来判定(_same_topic)と索引の両方で同じ境界を守る。"""
        def pair(shared):
            # 重複しない文字だけを使い、bigramの一致数を shared に固定する
            chars = [chr(0x4E00 + i) for i in range(80)]
            common = "".join(chars[:shared + 1])
            return "".join(chars[40:55]) + common, "".join(chars[60:74]) + common

        # 一致21/全体50 = 0.42、一致20/全体49 = 0.408
        for shared, expected in ((21, True), (20, False)):
            a, b = pair(shared)
            with self.subTest(shared=shared):
                self.assertEqual(rss._same_topic(a, b), expected)
                self.assertEqual(rss.PriorTopics([b]).matches(a), expected)

    def test_duplicate_priors_are_collapsed(self):
        """重複した過去見出しは索引の中で1件にまとめられること。"""
        norm = rss._normalize("日銀が追加利上げを決定")
        index = rss.PriorTopics([norm] * 50)
        self.assertEqual(len(index), 1)

    def test_bigrams_are_not_recomputed_per_comparison(self):
        """過去見出し側のbigramが「比較のたび」ではなく「索引の構築時に
        1回だけ」計算されること。計算量が (ニュース件数 × 過去見出し数)
        に戻る退行を機械的に検出する。"""
        prior_norms = [rss._normalize(f"政策ニュース番号{i}の見出しです") for i in range(200)]
        queries = [rss._normalize(f"まったく無関係な話題{i}") for i in range(20)]

        calls = []
        real_bigrams = rss._bigrams

        def counting_bigrams(text):
            calls.append(text)
            return real_bigrams(text)

        with mock.patch.object(rss, "_bigrams", counting_bigrams):
            index = rss.PriorTopics(prior_norms)
            for q in queries:
                index.matches(q)

        # 索引構築で200回 + 問い合わせごとに1回(20回) = 220回程度で済む。
        # 総当たりに戻ると 200 × 20 = 4,000回以上になる。
        self.assertLessEqual(
            len(calls), len(prior_norms) + len(queries) + 10,
            f"_bigrams の呼び出しが {len(calls)} 回。比較のたびに作り直していないか確認",
        )



if __name__ == "__main__":
    unittest.main()
