"""実測バグ(2026-12-27): 旧ダッシュボードのAIの返事で、項目がオブジェクトでなく文字列になり、
織り込み済みリスクの判定を反映できなかった('str' object has no attribute 'get')。"""
import contextlib
import io
import json
import unittest
import urllib.error
from unittest import mock

import news_analyzer as na


def reply(content):
    body = json.dumps({"choices": [{"message": {"content": json.dumps(content)}}]}).encode()
    res = mock.MagicMock()
    res.__enter__.return_value.read.return_value = body
    return res


class GroqStrictTest(unittest.TestCase):
    def setUp(self):
        self.prompts = []

    def _call(self, *results, schema=na.GROUP_B_SCHEMA):
        sent = []

        def urlopen(req, **_):
            data = json.loads(req.data)
            sent.append(data["response_format"])
            self.prompts.append(data["messages"][0]["content"])
            r = results[len(sent) - 1]
            if isinstance(r, Exception):
                raise r
            return r

        with mock.patch.object(na.urllib.request, "urlopen", side_effect=urlopen), \
                mock.patch.object(na.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
            return na.call_groq("k", "p", schema), sent

    def test_reply_shape_is_enforced(self):
        _, sent = self._call(reply({"tech_risk_items": []}))
        self.assertTrue(sent[0]["json_schema"]["strict"])
        item = sent[0]["json_schema"]["schema"]["properties"]["tech_risk_items"]["items"]
        self.assertEqual(item["type"], "object")
        self.assertIs(item["additionalProperties"], False)

    def test_unknown_values_may_stay_empty(self):
        # 見出しに無い騰落率などを、AIに無理に埋めさせない
        got, sent = self._call(reply({"movers_items": [{"name": "A", "reason": "r", "change_pct": None}]}))
        movers = sent[0]["json_schema"]["schema"]["properties"]["movers_items"]["items"]["properties"]
        self.assertEqual(movers["change_pct"]["type"], ["number", "null"])
        self.assertEqual(movers["name"]["type"], "string")
        self.assertEqual(got, {"movers_items": [{"name": "A", "reason": "r"}]})

    def test_falls_back_when_the_strict_format_is_refused(self):
        refused = urllib.error.HTTPError("https://example.com", 400, "Bad Request", {}, io.BytesIO(b"{}"))
        got, sent = self._call(refused, reply({"tech_risk_items": []}))
        self.assertEqual(sent[1], {"type": "json_object"})
        self.assertEqual(got, {"tech_risk_items": []})

    def test_open_ended_formats_keep_the_old_way(self):
        # IRトーン評価などは項目名を書式に書いていない。strictにすると中身が空になる
        schema = {"type": "OBJECT", "properties": {"assessments": {"type": "ARRAY", "items": {"type": "OBJECT"}}}}
        _, sent = self._call(reply({"assessments": [{"tone": "positive"}]}), schema=schema)
        self.assertEqual(sent, [{"type": "json_object"}])

    def test_bare_list_is_put_back_into_its_frame(self):
        # 実測(2026-12-27): 米国株だけ、枠を省いた一覧が返り、「'list' object has no attribute 'get'」で0件になった
        body = json.dumps({"error": {"message": "schema refused", "code": "x"}}).encode()
        refused = urllib.error.HTTPError("https://example.com", 400, "Bad Request", {}, io.BytesIO(body))
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            got, _ = self._call(refused, reply([{"headline": "h"}]), schema=na.US_NEWS_SCHEMA)
        self.assertEqual(got, {"us_news_items": [{"headline": "h"}]})
        self.assertIn("schema refused", log.getvalue())
        with self.assertRaises(ValueError):   # 項目が複数あると、どれの一覧か決められない
            na._as_object([], na.GROUP_B_SCHEMA)

    def test_strict_request_asks_for_null_instead_of_omitting_keys(self):
        # 実測(run 1379): 指示文の「省略してよい」に従ってキーが省かれ、書式に合わずHTTP 400になった
        refused = urllib.error.HTTPError("https://example.com", 400, "Bad Request", {}, io.BytesIO(b"{}"))
        self._call(refused, reply({"tech_risk_items": []}))
        self.assertIn(na.STRICT_NOTE, self.prompts[0])
        self.assertNotIn(na.STRICT_NOTE, self.prompts[1])   # 従来の頼み方では省略してよい

    def test_does_not_resend_after_too_large(self):
        large = urllib.error.HTTPError("https://example.com", 413, "Payload Too Large", {}, io.BytesIO(b"{}"))
        with self.assertRaises(urllib.error.HTTPError):
            self._call(large)


if __name__ == "__main__":
    unittest.main()
