#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EDINET API v2(金融庁)から書類の一覧と中身を取り、開示レーダーの1件に直す。

- キーは環境変数 EDINET_API_KEY。URLに入るため、例外やログにURLを出さない。
- 中身はXBRLをCSVに変換したZIP(type=5)から読む。読めない項目はNoneのままにし、推測で埋めない。
- CSVの読み方は jp-stock-dashboard の edinet.mjs(実データで確かめ済み)をもとにしている。
"""
import csv
import html
import http.client
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from disclosure.extract import clean, cut, read_buyback, read_event, read_fix

BASE = "https://api.edinet-fsa.go.jp/api/v2"
TIMEOUT = 30

HOLDERS, BUYBACKS, EVENTS, RESULTS = "holders", "buybacks", "events", "results"
CATEGORY_BY_TYPE = {
    "350": HOLDERS, "360": HOLDERS,                 # 大量保有報告書(変更報告書を含む)・訂正
    "220": BUYBACKS, "230": BUYBACKS,               # 自己株券買付状況報告書・訂正
    "180": EVENTS, "190": EVENTS,                   # 臨時報告書・訂正
    "120": RESULTS, "130": RESULTS,                 # 有価証券報告書・訂正
    "140": RESULTS, "150": RESULTS,                 # 四半期報告書・訂正
    "160": RESULTS, "170": RESULTS,                 # 半期報告書・訂正
}
# 読み取り方の版。中身の読み方を変えたら数字を上げると、取り込み済みの書類も読み直す
READING = {HOLDERS: 2, BUYBACKS: 3, EVENTS: 3, RESULTS: 2}
FIXES = 200  # 訂正書類の「何を直したか」の読み方の版(×100で上の版に足す)
CORRECTIONS = {"360", "230", "190", "130", "150", "170"}


class EdinetError(RuntimeError):
    """取得できなかった。「該当なし」とは区別する。"""


def _get(path, params, key):
    query = urllib.parse.urlencode({**params, "Subscription-Key": key})
    req = urllib.request.Request(f"{BASE}{path}?{query}", headers={"User-Agent": "disclosure-radar/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            return res.read()
    except urllib.error.HTTPError as e:
        raise EdinetError(f"HTTP {e.code}") from None
    except (urllib.error.URLError, http.client.HTTPException, OSError) as e:  # HTTPExceptionは、受信の途中で切れたとき
        raise EdinetError(f"通信エラー({type(getattr(e, 'reason', e)).__name__})") from None


def list_documents(day, key, get=_get):
    """その日に提出された書類の一覧。キーの誤りなどはHTTP 200のまま本文で返るため、本文の状態も見る。"""
    try:
        data = json.loads(get("/documents.json", {"date": day, "type": 2}, key))
    except ValueError:
        raise EdinetError("一覧の形式が想定と違います") from None
    status = str((data.get("metadata") or {}).get("status") or data.get("StatusCode") or data.get("statusCode") or "")
    if status != "200" or not isinstance(data.get("results"), list):
        raise EdinetError(f"一覧を取得できません(状態 {status or '不明'})")
    return data["results"]


def fetch_rows(doc_id, key, get=_get):
    """書類の中身をCSVの行(辞書)にして返す。監査報告書は読まない。"""
    body = get(f"/documents/{doc_id}", {"type": 5}, key)
    if not body.startswith(b"PK"):
        raise EdinetError("書類の中身を取得できません")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".csv") and "/jpaud" not in n]
            return [row for n in names for row in parse_csv(z.read(n))]
    except (zipfile.BadZipFile, UnicodeError, csv.Error):
        raise EdinetError("書類の中身を読めません") from None


def fetch_text(doc_id, key, get=_get):
    """訂正報告書の本文(画面表示用のHTML)を文字だけにして返す。直した理由と箇所はCSVに入っていない。"""
    body = get(f"/documents/{doc_id}", {"type": 1}, key)
    if not body.startswith(b"PK"):
        raise EdinetError("書類の本文を取得できません")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            # 監査報告書(AuditDoc)と、訂正後の全文(ixbrl)は読まない
            names = sorted(n for n in z.namelist() if "PublicDoc/" in n and n.lower().endswith((".htm", ".html"))
                           and "ixbrl" not in n)
            pages = [z.read(n).decode("utf-8", "replace") for n in names]
    except zipfile.BadZipFile:
        raise EdinetError("書類の本文を読めません") from None
    return html.unescape(re.sub(r"(?s)<(script|style|title)\b.*?</\1>|<[^>]+>", " ", " ".join(pages)))


def parse_csv(raw):
    csv.field_size_limit(10 ** 8)
    reader = csv.reader(io.StringIO(raw.decode("utf-16")), delimiter="\t")
    header = next(reader, None) or []
    return [dict(zip(header, r)) for r in reader if r]


def to_item(doc):
    """一覧の1件を、画面用の1件に直す。4カテゴリ以外・上場していない会社・取り下げはNone。"""
    category = CATEGORY_BY_TYPE.get(doc.get("docTypeCode"))
    if not category or str(doc.get("withdrawalStatus") or "0") != "0":
        return None
    if category != HOLDERS and not doc.get("secCode"):
        return None  # 投資信託など。大量保有は提出者が株主なので、対象の会社は中身から読む
    item = {
        "id": doc["docID"],
        "cat": category,
        "at": doc.get("submitDateTime"),
        "title": clean(doc.get("docDescription")),
        "filer": clean(doc.get("filerName")),
        "by": doc.get("edinetCode"),  # 提出者の番号。名前が変わっても同じ株主として追える
        "fixed": doc["docTypeCode"] in CORRECTIONS,
        "code": None if category == HOLDERS else short_code(doc.get("secCode")),
        "company": None if category == HOLDERS else clean(doc.get("filerName")),
        "period": doc.get("periodEnd"),
        "detail": {},
        "state": "wait" if str(doc.get("csvFlag")) == "1" else "none",
    }
    item["v"] = reading(item)
    return item


def reading(item):
    return READING[item["cat"]] + (FIXES if item["fixed"] else 0)


def refresh(item):
    """古い読み方で取り込んだ書類を、読み直しの列に戻す。"""
    if item.get("v", 1) != reading(item):
        # 自社株買いは以前、中身を読まずに"none"としていた
        if item["state"] in ("ok", "error") or item["cat"] == BUYBACKS:
            item["state"] = "wait"
            item.pop("tries", None)
        item["v"] = reading(item)
    return item


def fill(item, rows):
    """書類の中身から読めた項目をitemに足す。"""
    reader = {HOLDERS: read_holder, BUYBACKS: read_buyback, EVENTS: read_event, RESULTS: read_results}[item["cat"]]
    detail = reader(rows)
    if item["cat"] == HOLDERS:
        item["company"] = detail.pop("company")
        item["code"] = detail.pop("code")
    item["detail"] = {k: v for k, v in detail.items() if v is not None}
    item["state"] = "ok"
    return item


def note_fix(item, rows, text, submitted):
    """訂正書類に「いつの書類の、どこを直したか」を足す。submitted: {書類の番号: 提出日時}"""
    target = _first(rows, "IdentificationOfDocumentSubjectToAmendmentDEI")
    fix = read_fix(text, item["cat"] == HOLDERS)
    if target:
        fix["id"] = target  # 推移を出すとき、直す前の値と置き換えるため
    if submitted.get(target):
        fix["of"] = submitted[target][:10]
    if fix.get("of", "") > (item.get("at") or "")[:10]:
        del fix["of"]  # 訂正より後の日付は、読み違い
    item["fix"] = fix
    return item


def short_code(code):
    """証券コードは5桁で届く。末尾の1桁を落とした4桁が、ふだん使われるコード。"""
    code = clean(code) or ""
    return code[:4] if re.fullmatch(r"[0-9A-Z]{4,5}", code) and code[:4] != "0000" else None


def day(text):
    """2026-12-25 の形の日付だけを通す。"""
    return text if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text or "") else None


def number(text):
    try:
        return float((text or "").replace(",", ""))
    except ValueError:
        return None


def _values(rows, name):
    """要素名(接頭辞を除く)が一致する行の (コンテキスト, 値)。"""
    for r in rows:
        if r.get("要素ID", "").split(":")[-1] == name:
            value = (r.get("値") or "").strip()
            if value and value not in ("－", "-", "―"):
                yield r.get("コンテキストID", ""), value


def _first(rows, name):
    return next((clean(v) for _, v in _values(rows, name)), None)


def _ratio(rows, name):
    """共同保有の合計(内訳の付かない行)を使う。内訳しか無いときは、1人分だけなら採用する。"""
    found = [(c, number(v)) for c, v in _values(rows, name)]
    found = [(c, v) for c, v in found if v is not None]
    total = [v for c, v in found if "Member" not in c]
    values = total or [v for _, v in found]
    return round(values[0] * 100, 2) if values and (total or len(values) == 1) else None


def read_holder(rows):
    return {
        "company": _first(rows, "NameOfIssuer"),
        "code": short_code(_first(rows, "SecurityCodeOfIssuer")),
        "ratio": _ratio(rows, "HoldingRatioOfShareCertificatesEtc"),
        "before": _ratio(rows, "HoldingRatioOfShareCertificatesEtcPerLastReport"),
        # 比率が変わった日(報告義務発生日)。何回分もまとめて出す株主がいるため、提出日とは別に持つ
        "on": day(_first(rows, "DateWhenFilingRequirementAroseCoverPage")),
        "purpose": cut(_first(rows, "PurposeOfHolding"), 60),
    }


SALES = ["NetSalesSummaryOfBusinessResults", "RevenueIFRSSummaryOfBusinessResults",
         "RevenuesUSGAAPSummaryOfBusinessResults", "OperatingRevenue1SummaryOfBusinessResults",
         "OrdinaryIncomeSummaryOfBusinessResults", "GrossOperatingRevenueSummaryOfBusinessResults",
         "BusinessRevenueSummaryOfBusinessResults", "NetSales", "NetSalesIFRS", "RevenueIFRS"]
OPERATING = ["OperatingIncome", "OperatingProfitLossIFRS", "OperatingIncomeLossUSGAAPSummaryOfBusinessResults"]
PROFIT = ["ProfitLossAttributableToOwnersOfParentSummaryOfBusinessResults",
          "ProfitLossAttributableToOwnersOfParentIFRSSummaryOfBusinessResults",
          "NetIncomeLossAttributableToOwnersOfParentUSGAAPSummaryOfBusinessResults",
          "NetIncomeLossSummaryOfBusinessResults"]
PERIODS = [("CurrentYearDuration", "Prior1YearDuration"),   # 有価証券報告書
           ("InterimDuration", "Prior1InterimDuration"),    # 半期報告書
           ("CurrentYTDDuration", "Prior1YTDDuration")]     # 四半期報告書


def _pair(rows, names, suffix):
    for name in names:
        values = {}
        for context, value in _values(rows, name):
            values.setdefault(context, number(value))
        for now, before in PERIODS:
            if values.get(now + suffix) is not None:
                return [values[now + suffix], values.get(before + suffix)]
    return None


def read_results(rows):
    """[今回, 前年同期]の組。連結と単体は混ぜず、連結が無い会社だけ単体を使う。"""
    for basis, suffix in (("連結", ""), ("単体", "_NonConsolidatedMember")):
        found = {"sales": _pair(rows, SALES, suffix), "operating": _pair(rows, OPERATING, suffix),
                 "profit": _pair(rows, PROFIT, suffix)}
        if any(found.values()):
            return {**found, "basis": basis}
    return {}
