#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自動更新ワークフロー(.github/workflows/update.yml)の動作テスト。

設定語が書いてあるかどうかではなく、push手順をYAMLから取り出して
使い捨てのgitリポジトリで実際に動かし、「mainに何が残るか」を確かめる。

背景(2026-12-26): concurrencyで直列化しただけでは状態ファイルの巻き戻りを
防げなかった。actions/checkoutは既定で「起動時点のコミット」を取るため、
待機していた実行は、先の実行がpushする前の状態から始まり、そのまま上書き
する。文字列の有無だけを見るテストは、この穴に気づけなかった。

ネットワークには接続しない(ローカルのbareリポジトリだけを使う)。
"""
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "update.yml"
STATE_FILE = "newssite/data/backtest_events.jsonl"


def _workflow_lines():
    """コメント行を除いたワークフロー(コメントアウトされた設定を有効と誤認しない)。"""
    return [line for line in WORKFLOW.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")]


def _top_level_block(key):
    lines = _workflow_lines()
    start = lines.index(f"{key}:")
    block = []
    for line in lines[start + 1:]:
        if line and not line.startswith(" "):
            break
        block.append(line)
    return "\n".join(block)


def _steps():
    """jobs.update.steps を、stepごとの文字列のリストで返す。"""
    lines = _workflow_lines()
    steps = []
    for line in lines[lines.index("    steps:") + 1:]:
        if line.startswith("      - "):
            steps.append([])
        if steps:
            steps[-1].append(line)
    return ["\n".join(step) for step in steps]


def _find_step(needle):
    found = [i for i, step in enumerate(_steps()) if needle in step]
    if len(found) != 1:
        raise AssertionError(f"{needle!r} を含むstepが1つではありません: {found}")
    return found[0]


def _run_script(step):
    return textwrap.dedent(step.split("run: |\n", 1)[1])


class UpdateWorkflowPushTest(unittest.TestCase):
    """push手順を実際に実行し、mainに残る内容を確かめる。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        # 開発者自身のgit設定や、git hookから起動された場合のGIT_DIR等を持ち込まない
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com",
        )
        self.origin = self.tmp / "origin.git"
        self._git(self.tmp, "init", "-q", "--bare", str(self.origin))
        self._git(self.origin, "symbolic-ref", "HEAD", "refs/heads/main")
        self._git(self.origin, "config", "uploadpack.allowAnySHA1InWant", "true")

        push_step = _steps()[_find_step("git push")]
        self.push_script = _run_script(push_step)
        seed = self._init_repo("seed")
        for name in re.findall(r'^\s*"([^"$]+\.jsonl?|[^"$]+\.html)"$', self.push_script, re.M):
            self._write(seed / name, "{}\n")
        self._write(seed / STATE_FILE, "row0\n")
        self._write(seed / "code.py", "v1\n")
        self._git(seed, "add", ".")
        self._git(seed, "commit", "-qm", "seed")
        self._git(seed, "push", "-q", "origin", "main")

    # --- 部品 ---------------------------------------------------------
    def _git(self, cwd, *args):
        return subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, check=True, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ).stdout

    @staticmethod
    def _write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _init_repo(self, name):
        repo = self.tmp / name
        self._git(self.tmp, "init", "-q", str(repo))
        self._git(repo, "symbolic-ref", "HEAD", "refs/heads/main")
        self._git(repo, "remote", "add", "origin", self.origin.as_uri())
        return repo

    def _main_sha(self):
        return self._git(self.origin, "rev-parse", "main").strip()

    def _main_file(self, name):
        return self._git(self.origin, "show", f"main:{name}")

    def _checkout(self, name, event_sha):
        """actions/checkoutの再現。refの指定が無ければ起動時点のSHAを取る。"""
        step = _steps()[_find_step("actions/checkout@")]
        ref = re.search(r"^\s+ref:\s*(\S+)\s*$", step, re.M)
        target = f"refs/heads/{ref.group(1)}" if ref else event_sha
        repo = self._init_repo(name)
        self._git(repo, "fetch", "-q", "--depth=1", "origin", f"+{target}:refs/remotes/origin/main")
        self._git(repo, "checkout", "-q", "-B", "main", "refs/remotes/origin/main")
        return repo

    def _generate(self, repo, row):
        """ビルドの代わり。履歴に1行足し、生成物を書き換える。"""
        with (repo / STATE_FILE).open("a", encoding="utf-8") as f:
            f.write(row + "\n")
        self._write(repo / "news.json", f'{{"by": "{row}"}}\n')

    def _push(self, repo):
        # GitHub Actionsの既定シェルと同じ -e 付きで実行する
        return subprocess.run(
            ["bash", "-e", "-c", self.push_script], cwd=repo, env=self.env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )

    def _human_push(self, name, path, text):
        repo = self.tmp / name
        self._git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        self._write(repo / path, text)
        self._git(repo, "commit", "-qam", "human")
        self._git(repo, "push", "-q", "origin", "main")

    # --- 動作 ---------------------------------------------------------
    def test_queued_run_keeps_rows_added_by_the_run_before_it(self):
        """同じ時点で起動した2本を順に実行しても、両方の追記が残ること。"""
        event_sha = self._main_sha()
        for row in ("run1", "run2"):
            repo = self._checkout(row, event_sha)
            self._generate(repo, row)
            result = self._push(repo)
            self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self._main_file(STATE_FILE).split(), ["row0", "run1", "run2"])

    def test_state_edited_during_a_run_is_not_silently_reverted(self):
        """実行中に人が状態ファイルを直したら、上書きせず失敗すること。"""
        repo = self._checkout("run", self._main_sha())
        self._generate(repo, "run")
        self._human_push("human", STATE_FILE, "repaired\n")
        result = self._push(repo)
        self.assertNotEqual(result.returncode, 0, "人の修正を上書きして成功扱いになった")
        self.assertIn("::error::", result.stdout)
        self.assertEqual(self._main_file(STATE_FILE), "repaired\n")

    def test_code_pushed_during_a_run_is_kept_and_the_update_succeeds(self):
        """実行中にコードだけが変わった場合は、両方を残して成功すること。"""
        repo = self._checkout("run", self._main_sha())
        self._generate(repo, "run")
        self._human_push("human", "code.py", "v2\n")
        result = self._push(repo)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self._main_file("code.py"), "v2\n")
        self.assertEqual(self._main_file(STATE_FILE).split(), ["row0", "run"])

    def test_commit_landing_just_before_push_is_not_erased(self):
        """fetchからpushまでの間に入った人のコミットを消さず、失敗すること。"""
        repo = self._checkout("run", self._main_sha())
        self._generate(repo, "run")
        human = self.tmp / "human"
        self._git(self.tmp, "clone", "-q", str(self.origin), str(human))
        self._write(human / "code.py", "v2\n")
        self._git(human, "commit", "-qam", "human")
        # 手順内のgit commit直後(=fetch後、push前)に人のpushを割り込ませる
        hook = repo / ".git" / "hooks" / "post-commit"
        self._write(hook, "#!/bin/sh\nunset $(env | sed -n 's/^\\(GIT_[A-Z_]*\\)=.*/\\1/p')\n"
                          f"git -C '{human}' push -q origin main\n")
        hook.chmod(0o755)
        result = self._push(repo)
        self.assertEqual(self._main_file("code.py"), "v2\n", "人のコミットが消えた")
        self.assertNotEqual(result.returncode, 0)

    def test_missing_file_is_not_published_as_an_empty_file(self):
        """無いファイルを0バイトで作って公開しないこと(次回の読み込みで壊れたデータになる)。"""
        repo = self._checkout("run", self._main_sha())
        self._generate(repo, "run")
        (repo / "status.json").unlink()
        result = self._push(repo)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("::warning::", result.stdout)
        self.assertEqual(self._main_file("status.json"), "{}\n")
        self.assertEqual(self._main_file(STATE_FILE).split(), ["row0", "run"])

    def test_failed_legacy_step_restores_its_files_and_keeps_the_news(self):
        """旧系が途中で失敗したら、書きかけのdata.jsonを捨て、ニュースは公開すること。"""
        repo = self._checkout("run", self._main_sha())
        self._generate(repo, "run")
        self._write(repo / "data.json", "half-written")
        step = _steps()[_find_step("git checkout -- data.json dashboard.html")]
        restore = subprocess.run(["bash", "-e", "-c", _run_script(step)], cwd=repo, env=self.env,
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(restore.returncode, 0, restore.stdout)
        self.assertIn("::warning::", restore.stdout)
        self.assertEqual(self._push(repo).returncode, 0)
        self.assertEqual(self._main_file("data.json"), "{}\n")
        self.assertIn("run", self._main_file("news.json"))

    def test_push_is_skipped_when_nothing_changed(self):
        before = self._main_sha()
        result = self._push(self._checkout("run", before))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self._main_sha(), before)


class UpdateWorkflowStructureTest(unittest.TestCase):
    """実行してみることができない設定を、コメントを除いて確かめる。"""

    def test_runs_are_serialized_with_a_fixed_group(self):
        block = _top_level_block("concurrency")
        group = re.search(r"^  group:\s*(.+?)\s*$", block, re.M)
        self.assertIsNotNone(group, "concurrency.group がない")
        self.assertNotIn("${{", group.group(1),
                         "groupが実行ごとに変わると直列化されない")
        self.assertRegex(block, r"(?m)^  cancel-in-progress:\s*false\s*$",
                         "走行中の実行を打ち切る設定になっている")

    def test_job_has_a_short_timeout(self):
        """既定は360分。直列化しているので、1本のハングが後続をすべて止める。"""
        match = re.search(r"(?m)^    timeout-minutes:\s*(\d+)\s*$", "\n".join(_workflow_lines()))
        self.assertIsNotNone(match, "ジョブに timeout-minutes がない")
        minutes = int(match.group(1))
        # 実測の最大は約3.6分。短すぎて正常な実行を切らず、市場時間の次の枠(30分)までに空ける
        self.assertGreaterEqual(minutes, 10)
        self.assertLessEqual(minutes, 20)

    def test_tests_run_before_push(self):
        tests = _find_step("python3 -m unittest discover -s tests")
        push = _find_step("git push")
        self.assertLess(tests, push)
        self.assertNotIn("continue-on-error", _steps()[tests])
        self.assertNotRegex(_steps()[tests], r"(?m)^\s+if:")

    def test_news_is_generated_before_the_legacy_dashboard(self):
        self.assertLess(_find_step("python3 build_news_site.py"), _find_step("python3 news_analyzer.py"))

    def test_legacy_failures_do_not_stop_the_news(self):
        """旧ダッシュボードの失敗でニュース更新を止めない(実例: 2026-10-23、Mavenの
        取得失敗で5.6時間更新が止まった)。"""
        steps = _steps()
        legacy = [_find_step(n) for n in (
            "actions/setup-java@", "mvn -q -B package", "java -jar", "python3 news_analyzer.py",
            "python3 render_dashboard.py", "python3 notify_line.py")]
        total = 0
        for i in legacy:
            with self.subTest(step=steps[i].splitlines()[0]):
                self.assertRegex(steps[i], r"(?m)^        continue-on-error: true$")
                minutes = re.search(r"(?m)^        timeout-minutes: (\d+)$", steps[i])
                self.assertIsNotNone(minutes, "旧系のstepに上限時間がない")
                total += int(minutes.group(1))
        job = int(re.search(r"(?m)^    timeout-minutes: (\d+)$", "\n".join(_workflow_lines())).group(1))
        self.assertLessEqual(total + 5, job, "旧系がすべて時間切れになると、公開前にジョブごと打ち切られる")
        # ニュース側は失敗を隠さない
        for needle in ("python3 build_news_site.py", "git push"):
            self.assertNotIn("continue-on-error", steps[_find_step(needle)])

    def test_legacy_steps_do_not_run_on_leftover_data(self):
        """Javaが失敗したとき、前回のdata.jsonで分析やLINE通知をしないこと。"""
        steps = _steps()
        for needle, required in (("python3 news_analyzer.py", "steps.java.outcome == 'success'"),
                                 ("python3 render_dashboard.py", "steps.analyzer.outcome == 'success'"),
                                 ("python3 notify_line.py", "steps.legacy_html.outcome == 'success'")):
            self.assertIn(f"if: {required}", steps[_find_step(needle)])
        for step_id, needle in (("java", "java -jar"), ("analyzer", "python3 news_analyzer.py"),
                                ("legacy_html", "python3 render_dashboard.py")):
            self.assertIn(f"        id: {step_id}\n", steps[_find_step(needle)] + "\n")


if __name__ == "__main__":
    unittest.main()
