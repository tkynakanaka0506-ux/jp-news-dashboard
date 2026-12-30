#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新着のRSS radar/rss/ を作る。会社別(証券コード.xml)と、全社(all.xml)・4分類(holders.xmlなど)。

- 中身をまだ読めていない書類は入れない。RSSは一度届くと直せないため、読めてから出す
- 書類ごとの番号(guid)はEDINETの書類番号。サイトのURLが変わっても、同じ書類が二重に届かない
- 作った時刻は書かない。書くと、中身が同じでも毎時間すべてのファイルが変わる
"""
import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import format_datetime
from pathlib import Path

from disclosure import edinet
from newssite import statefile

FOLDER = Path(__file__).resolve().parent.parent / "radar" / "rss"
SITE = "https://tkynakanaka0506-ux.github.io/jp-news-dashboard/radar/"
LABELS = {edinet.HOLDERS: "大株主の動き", edinet.BUYBACKS: "自社株買い", edinet.EVENTS: "重要な出来事", edinet.RESULTS: "決算の数字"}
PER_FIRM = 20   # 会社別に載せる件数
DAYS = 2        # 全社・分類別は、書類が出た直近の日をまるごと載せる。件数で切ると、多い日に取りこぼす
LEAST = 30      # 少ない分類(自社株買いなど)でも、登録した時に中身があるように、最低でもこの件数は載せる
SOURCE = "出典：EDINET閲覧（提出）サイト（金融庁）の書類をもとに、開示レーダーが自動で抜き出して作成。誤りや抜けがあるため、必ず書類で確かめてください。"


def trim(value, digits):
    """1,234.50 → 1,234.5"""
    text = f"{value:,.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def yen(n):
    size, sign = abs(n), "−" if n < 0 else ""
    if size >= 1e12:
        return f"{sign}{trim(size / 1e12, 2)}兆円"
    if size >= 1e8:
        return f"{sign}{trim(size / 1e8, 0 if size >= 1e10 else 1)}億円"
    return f"{sign}{size:,.0f}円" if size < 1e4 else f"{sign}{size / 1e4:,.0f}万円"


def jp_date(day):
    return f"{int(day[:4])}年{int(day[5:7])}月{int(day[8:10])}日"


def holder(d, item):
    who, ratio, before = item.get("filer") or "", d.get("ratio"), d.get("before")
    if ratio is None or ratio > 100 or (before or 0) > 100:
        return f"{who} 比率は書類で確かめてください"
    if before is None:
        return f"{who} {ratio:.2f}%（前回の記載なし）"
    if abs(ratio - before) < .005:
        return f"{who} {ratio:.2f}%（前回と同じ）"
    return f"{who} {before:.2f}%→{ratio:.2f}%（{'+' if ratio > before else '−'}{abs(ratio - before):.2f}）"


def buyback(d, item):
    if not d.get("plans"):
        return "取締役会の決議による買い付けの記載なし" if d.get("nothing") else "買い付けの金額は書類で確かめてください"
    month = f"{int(d['asof'][5:7])}月" if d.get("asof") else "この月"
    known = [p for p in d["plans"] if p.get("month")]
    total = sum(p["month"][1] for p in known)
    if total > 0:
        return f"{month}に{yen(total)}を取得"
    return f"{month}は買っていません" if len(known) == len(d["plans"]) else f"{month}に買った額は書類で確かめてください"


def event(d, item):
    return "：".join(filter(None, (d.get("kind"), d.get("text")))) or "内容は書類で確かめてください"


def result(d, item):
    kind = re.split(r"[－-]", item.get("title") or "")[0].strip()
    values = [f"{name}{yen(d[k][0])}" for name, k in (("売上など", "sales"), ("営業利益", "operating"), ("純利益", "profit")) if d.get(k)]
    return " ".join(filter(None, (kind, "、".join(values) or "数字は書類で確かめてください")))


READERS = {edinet.HOLDERS: holder, edinet.BUYBACKS: buyback, edinet.EVENTS: event, edinet.RESULTS: result}


def summary(item):
    """1行の要点。訂正と取り下げは、新しい動きと見間違えないように先に書く。取り下げた書類の数字は出さない。"""
    fix = item.get("fix") or {}
    if fix.get("gone"):
        return f"【取り下げ】{jp_date(fix['of']) if fix.get('of') else '以前'}に出した書類の取り下げ"
    if item["state"] != "ok":
        text = f"{item.get('title') or ''} 自動では読み取れない書類です"
    else:
        text = READERS[item["cat"]](item.get("detail") or {}, item)
    return ("【訂正】" if item.get("fixed") else "") + text


def clean(text):
    """XMLに書けない文字を落とす。1文字でも混ざると、RSS全体が読めなくなる。"""
    return re.sub(r"[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text)


def entry(item):
    e = ET.Element("item")
    company = item.get("company") or "（対象の会社を読み取れていません）"
    code = f"（{item['code']}）" if item.get("code") else ""
    document = f"https://disclosure2.edinet-fsa.go.jp/WZEK0040.aspx?{item['id']},,"
    fix = item.get("fix") or {}
    lines = [html.escape(summary(item))]
    if item.get("fixed") and not fix.get("gone"):
        lines.append(html.escape(f"{jp_date(fix['of']) if fix.get('of') else '以前'}に出した書類の訂正です。" + (f"直した所：{fix['text']}" if fix.get("text") else "")))
    lines += [html.escape(f"{item.get('title') or '書類'}、{jp_date(item['at'])} {item['at'][11:16]}に提出"),
              f'<a href="{document}">EDINETで書類を開く</a>', html.escape(SOURCE)]
    for tag, value in (("title", f"{LABELS[item['cat']]}｜{company}{code} {summary(item)}"),
                       ("link", f"{SITE}#c/{item['code']}/{item['id']}" if item.get("code") else document),
                       ("description", "<br>".join(lines)),
                       ("category", LABELS[item["cat"]]),
                       ("pubDate", format_datetime(datetime.fromisoformat(item["at"] + "+09:00")))):
        ET.SubElement(e, tag).text = clean(value)
    ET.SubElement(e, "guid", isPermaLink="false").text = f"edinet:{item['id']}"
    return e


def feed(name, title, link, items):
    ET.register_namespace("atom", "http://www.w3.org/2005/Atom")
    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")
    for tag, value in (("title", f"{title}｜開示レーダー"), ("link", link), ("description", f"{title}の新しい書類。{SOURCE}"), ("language", "ja")):
        ET.SubElement(channel, tag).text = clean(value)
    ET.SubElement(channel, "{http://www.w3.org/2005/Atom}link", href=f"{SITE}rss/{name}.xml", rel="self", type="application/rss+xml")
    channel.extend(entry(i) for i in items)
    ET.indent(root, "")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def build(items, firms, folder=FOLDER):
    """items: 直近の書類。firms: {証券コード: 新しい順の書類}。変わったファイルだけを書き、その数を返す。"""
    ready = sorted((i for i in items if i["state"] != "wait"), key=lambda i: (i["at"], i["id"]), reverse=True)
    texts = {}
    for name, label in (("all", "全社の新着"), *((c, f"{label}（全社）") for c, label in LABELS.items())):
        rows = [i for i in ready if name in ("all", i["cat"])]
        days = sorted({i["at"][:10] for i in rows}, reverse=True)[:DAYS]
        texts[name] = feed(name, label, SITE if name == "all" else f"{SITE}#{name}", [i for n, i in enumerate(rows) if n < LEAST or i["at"][:10] in days])
    for code, rows in firms.items():
        rows = [i for i in rows if i["state"] != "wait"][:PER_FIRM]
        company = next((i["company"] for i in rows if i.get("company")), None) or f"証券コード {code}"
        texts[code] = feed(code, f"{company}（{code}）", f"{SITE}#c/{code}", rows)
    written = 0
    for name, text in texts.items():
        path = Path(folder) / f"{name}.xml"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            statefile.write_text(path, text)
            written += 1
    return written
