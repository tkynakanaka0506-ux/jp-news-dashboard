"""生成AIの呼び出し(newssite/llm.py)の回帰テスト"""
import contextlib
import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import news_analyzer  # noqa: E402
from newssite import llm  # noqa: E402

# 提供が終わったモデル。使うと毎回HTTP 404になる
RETIRED = ("llama-3.3-70b-versatile",)


class LlmProviderTest(unittest.TestCase):
    def test_retired_model_is_not_used(self):
        # 実測バグ: 2026-08-16に提供が終わったモデルを使い続け、Groqが毎回404で失敗していた
        self.assertEqual(news_analyzer.GROQ_MODEL, llm.GROQ_MODEL)
        for path in ("newssite/llm.py", "news_analyzer.py"):
            source = (ROOT / path).read_text(encoding="utf-8")
            for name in RETIRED:
                self.assertNotIn(f'"{name}"', source, path)

    def _log_of(self, body):
        error = urllib.error.HTTPError("https://example.com", 404, "Not Found", {}, io.BytesIO(body))
        out = io.StringIO()
        with mock.patch.dict("os.environ", {"GROQ_API_KEY": "dummy", "GEMINI_API_KEY": ""}), \
                mock.patch.object(llm, "_post", side_effect=error), contextlib.redirect_stdout(out):
            self.assertIsNone(llm.call("p", {}))
        return out.getvalue()

    def test_log_says_why_the_call_failed(self):
        # 実測バグ: ログが「HTTP 404」だけで、モデルの提供終了だと分からなかった
        body = json.dumps({"error": {"message": "The model `x` does not exist"}}).encode()
        self.assertIn("HTTP 404: The model `x` does not exist", self._log_of(body))
        self.assertIn("HTTP 404\n", self._log_of(b"<html>"))


if __name__ == "__main__":
    unittest.main()
