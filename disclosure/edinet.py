#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EDINET API v2(金融庁)から書類の一覧と中身を取り、開示レーダーの1件に直す。

- キーは環境変数 EDINET_API_KEY。URLに入るため、例外やログにURLを出さない。
- 中身はXBRLをCSVに変換したZIP(type=5)から読む。読めない項目はNoneのままにし、推測で埋めない。
- CSVの読み方は jp-stock-dashboard の edinet.mjs(実データで確かめ済み)をもとにしている。
"""
import csv
import io
import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile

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
    except (urllib.error.URLError, OSError) as e:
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
        "fixed": doc["docTypeCode"] in CORRECTIONS,
        "code": None if category == HOLDERS else short_code(doc.get("secCode")),
        "company": None if category == HOLDERS else clean(doc.get("filerName")),
        "period": doc.get("periodEnd"),
        "detail": {},
        "state": "wait" if str(doc.get("csvFlag")) == "1" else "none",
    }
    if category == BUYBACKS:
        item["state"] = "none"  # 金額は表の中にあり、まだ読み取らない
    return item


def fill(item, rows):
    """書類の中身から読めた項目をitemに足す。"""
    reader = {HOLDERS: read_holder, EVENTS: read_event, RESULTS: read_results}[item["cat"]]
    detail = reader(rows)
    if item["cat"] == HOLDERS:
        item["company"] = detail.pop("company")
        item["code"] = detail.pop("code")
    item["detail"] = {k: v for k, v in detail.items() if v is not None}
    item["state"] = "ok"
    return item


def clean(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip() if text else None


def short_code(code):
    """証券コードは5桁で届く。末尾の1桁を落とした4桁が、ふだん使われるコード。"""
    code = clean(code) or ""
    return code[:4] if re.fullmatch(r"[0-9A-Z]{4,5}", code) and code[:4] != "0000" else None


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
        "purpose": cut(_first(rows, "PurposeOfHolding"), 60),
    }


# 臨時報告書の提出理由に出てくる言葉。上から順に、最初に合ったものを使う
EVENT_KINDS = [
    ("総会の結果", r"議決権の?行使(の)?結果|決議事項が決議|株主総会において"),
    ("代表者の交代", r"代表取締役の異動|代表執行役の異動|代表者の異動"),
    ("主要株主の異動", r"主要株主(である.{0,20})?の異動|主要株主に異動|親会社の異動"),
    ("監査法人の交代", r"監査公認会計士等の異動"),
    ("子会社の取得・異動", r"特定子会社の異動|子会社取得|子会社の取得"),
    ("合併・再編", r"合併|会社分割|株式交換|株式移転|株式交付|事業譲"),
    ("株式の発行", r"新株予約権|募集|売出し|株式報酬|譲渡制限付株式"),
    ("業績への影響", r"財政状態.{0,30}経営成績.{0,40}影響|著しい影響"),
]

# 理由の文で決まらないときに使う、書類に付いている公式の項目名(実データで確認済みのもの)
EVENT_TAGS = {
    "ChangesInParentCompaniesOrSpecifiedSubsidiariesTextBlock": "子会社の取得・異動",
    "DecisionOnAcquisitionOfSubsidiaryTextBlock": "子会社の取得・異動",
}


def read_event(rows):
    reason = next((clean(r.get("値")) for r in rows
                   if "ReasonForFiling" in r.get("要素ID", "") or "提出理由" in (r.get("項目名") or "")), None)
    if reason:
        reason = re.sub(r"^[\d\s.【】\[\]()]*提出理由[】\]\s]*", "", reason)
    kind = next((name for name, pattern in EVENT_KINDS if re.search(pattern, reason or "")), None)
    kind = kind or next((name for tag, name in EVENT_TAGS.items() if _first(rows, tag)), None)
    return {"kind": kind, "reason": cut(reason, 160)}


SALES = ["NetSalesSummaryOfBusinessResults", "RevenueIFRSSummaryOfBusinessResults",
         "RevenuesUSGAAPSummaryOfBusinessResults", "OperatingRevenue1SummaryOfBusinessResults",
         "OrdinaryIncomeSummaryOfBusinessResults", "GrossOperatingRevenueSummaryOfBusinessResults",
         "BusinessRevenueSummaryOfBusinessResults", "NetSales"]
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


def cut(text, limit):
    return text if not text or len(text) <= limit else text[:limit].rstrip() + "…"
