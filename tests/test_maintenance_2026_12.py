"""2026-12-26の点検で直した項目の再発防止テスト。"""
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from newssite import config, infra_monitor, llm

ROOT = Path(__file__).resolve().parent.parent


class MaintenanceTest(unittest.TestCase):
    def test_actions_run_on_node24(self):
        # 実測: Node 20で動く古い部品が、GitHub側で廃止の対象になっていた
        minimum = {"checkout": 5, "setup-python": 6, "setup-java": 5}
        yml = (ROOT / ".github/workflows/update.yml").read_text(encoding="utf-8")
        used = re.findall(r"uses: actions/([\w-]+)@v(\d+)", yml)
        self.assertEqual({n for n, _ in used}, set(minimum))
        for name, version in used:
            self.assertGreaterEqual(int(version), minimum[name], name)

    def test_docs_do_not_send_people_to_the_retired_mac(self):
        # 実測: 廃止したMacの操作手順(launchctl)が、現在の手順として残っていた
        text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertNotIn("launchctl", text)
        self.assertIn("NewsWatchdog", text)

    def test_prompt_keeps_the_stage_written_in_the_headline(self):
        # 実測: 「公布」という見出しが、要約で「改正案を公布」に変わっていた
        self.assertIn("言い換えて意味を変えない", llm.PROMPT_HEADER)

    def test_meti_is_also_searched_through_news(self):
        # 実測: 経産省の公式RSSがHTTP 403で、経産省の話題を拾う経路がほぼ無かった
        self.assertTrue(any(q.startswith("経済産業省") for q, _, _ in config.FEEDS))

    def test_windows_watchdog_log_is_counted(self):
        path = infra_monitor.watchdog_log_path({"LOCALAPPDATA": "/x"})
        self.assertEqual(path, Path("/x/stock-dashboard/logs/jp-news-watchdog.log"))
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "w.log"
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            log.write_text(f"{now} ⏰ 最終更新から31分 → 更新を起動しました\n", encoding="utf-8")
            self.assertEqual(infra_monitor.watchdog_status(log)["dispatch_count_24h"], 1)


if __name__ == "__main__":
    unittest.main()
