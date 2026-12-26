"""ページ全体の動き(newssite/motion.js)の回帰テスト"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import dev  # noqa: E402
from newssite import render, sample  # noqa: E402

SOURCE = (ROOT / "newssite" / "motion.js").read_text(encoding="utf-8")


@unittest.skipUnless(shutil.which("node"), "nodeが無い環境では省略")
class SlabRiseTest(unittest.TestCase):
    def rise(self, calls):
        script = SOURCE + f"\nconsole.log(JSON.stringify({json.dumps(calls)}.map(function(a){{ return motionRise.apply(null, a); }})));"
        return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout)

    def test_rises_with_scroll_and_stays_up(self):
        # 画面の高さ1000、石板は3000の位置。下端に入る2000から2240までで起き上がる
        values = self.rise([[y, 3000, 0, 1000, 9000] for y in range(1900, 2400, 20)])
        self.assertEqual(values, sorted(values))
        self.assertEqual((values[0], values[-1]), (0, 1))

    def test_nothing_stays_dark_at_the_bottom_of_the_page(self):
        # 実測バグ(株ダッシュボード): 一番下の行が起き上がりきらず、暗いまま読めなかった
        self.assertEqual(self.rise([[9000, top, 60, 1000, 9000] for top in (9700, 9900, 9990)]), [1, 1, 1])


class MotionSafetyTest(unittest.TestCase):
    def setUp(self):
        self.html = render.build_html(sample.sample_data())

    def test_motion_is_embedded_without_outside_libraries(self):
        self.assertIn(SOURCE, self.html)
        self.assertNotIn("</script", SOURCE.lower())
        self.assertNotRegex(self.html, r"<script[^>]+src=")

    def test_reduced_motion_stops_the_script_before_it_changes_anything(self):
        guard = SOURCE.index("(prefers-reduced-motion: reduce)")
        self.assertLess(guard, SOURCE.index("createElement"))
        self.assertLess(guard, SOURCE.index("addEventListener"))

    def test_reduced_motion_also_stops_pseudo_elements(self):
        # 実測バグ: :is()の中に::beforeを書いたため無効になり、奥の面の縁が明滅し続けた
        rule = re.search(r"@media\(prefers-reduced-motion:reduce\)\{([^{]+)\{", render.CSS).group(1)
        self.assertEqual(rule, "*,::before,::after")
        self.assertNotRegex(render.CSS, r":is\([^)]*::")

    def test_only_counts_are_animated_never_prices(self):
        # 途中の値を本当の指数や騰落率と見間違えるため、数え上げるのは件数だけ
        self.assertNotRegex(SOURCE, r"ticker|market-bar|m-chg")
        self.assertEqual(set(re.findall(r"(?:once|all)\('([^']+)'[^\n]*countUp", SOURCE)), {".m-stat-n", ".hero-counts b"})

    def test_page_content_is_visible_without_the_script(self):
        # 寝かせた姿はスクリプトの中だけで作る。CSS側で隠すと、動かない環境で読めなくなる
        for name in ("news-card", "m-row"):
            for body in re.findall(r"(?m)^\." + name + r"\{([^}]*)\}", render.CSS):
                self.assertNotRegex(body, r"opacity|visibility")


class MobileScreenChangeTest(unittest.TestCase):
    def test_next_screen_starts_from_the_top(self):
        # 実測バグ: スクロールしているのはページ全体なのに内側の箱だけ戻していたため、
        # タブを切り替えると次の画面が途中から始まった
        body = render.JS.split("window.mobileGoTo = function", 1)[1].split("};", 1)[0]
        self.assertIn("if (!keepScroll) window.scrollTo({ top: 0, behavior: 'instant' });", body)
        self.assertIn("window.mobileGoTo(savedTab, true)", render.JS)

    def test_filtered_result_is_brought_into_view(self):
        # 絞り込んだ一覧は最初の画面の下にある。先頭へ戻すだけでは結果が見えない
        for key in ("[data-m-filter-ids]", "[data-m-filter-code]"):
            handler = render.JS.split(f"closest('{key}')", 1)[1].split("return;", 1)[0]
            self.assertIn("mShowList();", handler)


class HeroFrameTest(unittest.TestCase):
    def test_long_company_name_does_not_widen_the_frame(self):
        # 実測バグ: 「三井住友フィナンシャルグループ」を1行に固定していたため、
        # スマホで見出しと銘柄名が奥の面の枠から最大65pxはみ出した
        self.assertIn(".hero-lead{min-width:0;", render.CSS)
        rule = re.search(r"\n\.hero-impact span\{([^}]*)\}", render.CSS).group(1)
        self.assertNotIn("nowrap", rule)
        # 狭いスマホの枠には1社だけ出し、残りは「ほか◯銘柄」にまとめる(件数は合わせて全銘柄になる)
        impacts = [{"name": n, "code": "1", "direction": "positive"} for n in ("長い名前の会社", "乙", "丙", "丁")]
        news = [{"title": "見出し", "url": "https://example.com", "importance": 5, "impacts": impacts}]
        now = render.datetime.now(render.JST)
        self.assertIn('style="--n:7"><b class="up">▲ 追い風</b><span>長い名前の会社</span><span> ほか3銘柄</span>',
                      render.hero_html({"news": news}, now, "sp", ""))
        self.assertIn("<span>乙</span><span> ほか2銘柄</span>", render.hero_html({"news": news}, now, "pc", ""))


class WatchTest(unittest.TestCase):
    def test_watch_notices_style_and_motion_changes(self):
        # 実測バグ: serve --watch が .css の保存に気づかず、プレビューが古いままだった
        source = Path(dev.__file__).read_text(encoding="utf-8")
        suffixes = re.search(r"p\.suffix in \(([^)]*)\)", source).group(1)
        for path in (ROOT / "newssite").glob("*.*"):
            if path.is_file():
                self.assertIn(f'"{path.suffix}"', suffixes, path.name)


if __name__ == "__main__":
    unittest.main()
