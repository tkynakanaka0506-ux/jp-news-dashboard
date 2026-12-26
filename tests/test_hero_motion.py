"""最初の画面の動き(照明が手前から奥へ点く)の回帰テスト"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from newssite import render, sample  # noqa: E402


@unittest.skipUnless(shutil.which("node"), "nodeが無い環境では省略")
class HeroTimelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = render.HERO_TIMELINE_JS + """
var out = []; for(var i = 0; i <= 200; i++){ out.push(heroLights(HERO_END * i / 200)); }
console.log(JSON.stringify(out));"""
        cls.frames = json.loads(subprocess.run(
            ["node", "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout)

    def _peak(self, k):
        values = [f["lights"][k] for f in self.frames]
        return values.index(max(values))

    def test_starts_dark_and_ends_in_the_finished_state(self):
        self.assertEqual(self.frames[0]["lights"][:8], [0] * 8)
        self.assertEqual(self.frames[0]["text"], [0, 0, 0])
        self.assertEqual(self.frames[-1], {"lights": [1] * 9, "door": 1, "text": [1, 1, 1]})
        # 完成状態へ切り替わる瞬間に明るさが飛ばない
        for before in self.frames[-2]["lights"]:
            self.assertAlmostEqual(before, 1, delta=0.03)

    def test_light_travels_from_front_to_back_and_speeds_up(self):
        peaks = [self._peak(k) for k in range(8)]
        gaps = [b - a for a, b in zip(peaks, peaks[1:])]
        self.assertTrue(all(g > 0 for g in gaps), peaks)
        self.assertGreater(gaps[0], gaps[-1] * 1.5)

    def test_each_light_rises_once_without_flicker(self):
        for k in range(9):
            values = [f["lights"][k] for f in self.frames]
            top = values.index(max(values))
            rising, falling = values[:top + 1], values[top:]
            self.assertEqual(rising, sorted(rising), k)
            self.assertEqual(falling, sorted(falling, reverse=True), k)

    def test_headline_appears_after_the_light_reaches_the_back(self):
        first = next(i for i, f in enumerate(self.frames) if f["text"][0] > 0)
        self.assertGreaterEqual(first, self._peak(6))


class HeroFallbackTest(unittest.TestCase):
    def setUp(self):
        self.html = render.build_html(sample.sample_data())

    def test_reduced_motion_shows_the_finished_state(self):
        # 消灯状態にするのは、動きを減らす設定で「ない」と確かめたときだけ
        self.assertRegex(self.html, r"!matchMedia\('\(prefers-reduced-motion: reduce\)'\)\.matches\)\{document\.documentElement\.classList\.add\('lights-off'\)")
        self.assertNotRegex(self.html, r'<html[^>]*lights-off')

    def test_page_and_builder_use_the_same_finish(self):
        # 仕上げの式がずれると、動きの最後に静止画へ切り替わる瞬間に明るさが飛ぶ
        builder = (ROOT / "design" / "corridor_composite.py").read_text(encoding="utf-8")
        for shader, python in (("exp(-L * 1.15)", "np.exp(-light * 1.15)"), ("1.0 / 2.2", "1 / 2.2"),
                               ("x * x * 1.03 / (x + 0.03)", "x * x * 1.03 / (x + .03)"),
                               ("6.0 * pow(", "np.clip(small, 0, 6) / 6"), (".r, 2.8)", "(1 / 2.8)")):
            self.assertIn(shader, render.HERO_JS)
            self.assertIn(python, builder)

    def test_light_sheets_exist(self):
        sheets = re.findall(r'data-lights="(assets/[^"]+)"', self.html)
        self.assertEqual(len(sheets), 2)
        for name in sheets:
            self.assertTrue((ROOT / name).is_file(), name)


class DisclosureMarkTest(unittest.TestCase):
    def test_open_close_mark_is_not_the_headwind_mark(self):
        # ▼は「逆風」の印。開閉の印に使うと、影響の向きと見分けがつかない
        html = render.build_html(sample.sample_data())
        for body in re.findall(r'<button class="rank-toggle"[^>]*>(.*?)</button>', html, re.S):
            self.assertEqual(body, "")
        self.assertIn("list-style:none", render.CSS.split("summary{", 1)[1].split("}", 1)[0])

    def test_back_to_top_does_not_float_over_the_list(self):
        rule = re.search(r"\n\.back-top\{([^}]*)\}", render.CSS).group(1)
        self.assertNotIn("position:fixed", rule)
        controls = render.build_html(sample.sample_data()).split('<div class="controls">', 1)[1].split('<div class="layout">', 1)[0]
        self.assertIn('id="backTop"', controls)


if __name__ == "__main__":
    unittest.main()
