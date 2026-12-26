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
            self.assertIsNone(llm.call("p", {"type": "OBJECT"}))
        return out.getvalue()

    def test_log_says_why_the_call_failed(self):
        # 実測バグ: ログが「HTTP 404」だけで、モデルの提供終了だと分からなかった
        body = json.dumps({"error": {"message": "The model `x` does not exist"}}).encode()
        self.assertIn("HTTP 404: The model `x` does not exist", self._log_of(body))
        self.assertIn("HTTP 404\n", self._log_of(b"<html>"))

    def test_groq_is_asked_with_a_strict_schema(self):
        # 実測バグ: json_objectの指定では返事の形式が崩れ、HTTP 400で0件になる更新が続いた
        sent = {}

        def post(_url, body, _headers):
            sent.update(body)
            return {"choices": [{"message": {"content": '{"items": []}'}}]}

        with mock.patch.object(llm, "_post", side_effect=post):
            llm.call_groq("dummy", "p", llm.ENRICH_SCHEMA)
        self.assertEqual(sent["response_format"]["type"], "json_schema")
        self.assertTrue(sent["response_format"]["json_schema"]["strict"])

        def check(node):
            self.assertEqual(node["type"], node["type"].lower())
            if node["type"] == "object":
                self.assertIs(node["additionalProperties"], False)
                self.assertEqual(node["required"], list(node["properties"]))
                for child in node["properties"].values():
                    check(child)
            if node["type"] == "array":
                check(node["items"])
        check(sent["response_format"]["json_schema"]["schema"])
        self.assertEqual(llm.ENRICH_SCHEMA["type"], "OBJECT")   # Gemini用の書式は変えない

    def test_broken_format_is_asked_again(self):
        body = json.dumps({"error": {"message": "Failed to generate JSON", "code": "json_validate_failed",
                                     "failed_generation": '{"items": [{"id": "n0"'}}).encode()
        error = urllib.error.HTTPError("https://example.com", 400, "Bad Request", {}, io.BytesIO(body))
        good = {"choices": [{"message": {"content": '{"items": [1]}'}}]}
        out = io.StringIO()
        with mock.patch.dict("os.environ", {"GROQ_API_KEY": "dummy", "GEMINI_API_KEY": ""}), \
                mock.patch.object(llm, "_post", side_effect=[error, good]), contextlib.redirect_stdout(out):
            self.assertEqual(llm.call("p", {"type": "OBJECT"}), {"items": [1]})
        self.assertIn("崩れた返事は22文字", out.getvalue())


class EnrichAllItemsTest(unittest.TestCase):
    """実測バグ: 14件頼んだのに先頭の2件しか返らず、足りないまま「成功」と扱っていた"""

    NEWS = [{"id": f"n{i}", "title": f"見出し{i}"} for i in range(14)]

    def _enrich(self, replies):
        asked = []

        def call(prompt, _schema):
            asked.append([n["id"] for n in self.NEWS if f'"{n["id"]}"' in prompt])
            self.assertIn(f"itemsには{len(asked[-1])}件すべて", prompt)
            ids = replies[len(asked) - 1](asked[-1])
            return None if ids is None else {"items": [{"id": i, "summary": "要約"} for i in ids]}

        out = io.StringIO()
        with mock.patch.object(llm, "call", side_effect=call), contextlib.redirect_stdout(out):
            result = llm.enrich(self.NEWS, [])
        return asked, [e["id"] for e in (result or {}).get("items", [])], out.getvalue()

    def test_asks_again_only_for_the_missing_items(self):
        asked, got, log = self._enrich([lambda ids: ids[:2], lambda ids: ids])
        self.assertEqual([len(a) for a in asked], [14, 12])
        self.assertEqual(got, [n["id"] for n in self.NEWS])
        self.assertIn("14件中14件", log)

    def test_one_call_is_enough_when_all_items_return(self):
        self.assertEqual(len(self._enrich([lambda ids: ids])[0]), 1)

    def test_stops_at_the_limit_and_reports_the_shortage(self):
        asked, got, log = self._enrich([lambda ids: ids[:2]] * 9)
        self.assertEqual((len(asked), len(got)), (llm.MAX_ROUNDS, 6))
        self.assertIn("14件中6件", log)

    def test_keeps_what_it_has_when_a_later_call_fails(self):
        self.assertEqual(self._enrich([lambda ids: ids[:2], lambda ids: None])[1], ["n0", "n1"])

    def test_unknown_ids_do_not_cause_endless_requests(self):
        asked, got, _ = self._enrich([lambda ids: ["unknown"]] * 9)
        self.assertEqual((len(asked), got), (1, []))


if __name__ == "__main__":
    unittest.main()
