#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抜き出した値を、元の書類のPDFと突き合わせる(開発用)。ファイルは書き換えない。

  python3 -m disclosure.verify [分類ごとの件数] [書類番号 ...]   # EDINET_API_KEYとpdftotextが必要

取り込みはデータ形式(CSV)から行っている。人が読むPDFという別の経路の値と比べるので、読み違いに気づける。
訂正書類のPDFには直した箇所しか載らないため、書類番号を指定したときだけ照合する。
"""
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import unicodedata

from disclosure import archive, edinet
from disclosure.build import DATA_FILE, GAP


def pdf_text(doc_id, key):
    body = edinet._get(f"/documents/{doc_id}", {"type": 2}, key)
    if not body.startswith(b"%PDF"):
        raise edinet.EdinetError("PDFを取得できません")
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(body)
        f.flush()
        out = subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True, check=True).stdout
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", out.decode("utf-8", "replace")))


def money(value):
    """PDFでの書かれ方の候補(千円・百万円・円、端数は切り捨てと四捨五入)。"""
    minus = "[△▲(-]*" if value < 0 else ""
    units = {f"{f(abs(value) / unit):,}" for unit in (1, 1e3, 1e6) for f in (int, round)}
    return "(?:" + "|".join(minus + re.escape(u) for u in sorted(units, key=len, reverse=True) if u != "0") + ")"


def check(item, text):
    """[(項目, 一致したか, PDF側の値や説明)]"""
    d, out, spaced = item["detail"], [], text
    text = text.replace(" ", "")
    if item["cat"] == edinet.HOLDERS:
        for name, label in (("ratio", r"上記提出者の株券等保有割合\(%\)"), ("before", r"直前の報告書に記載された")):
            found = re.findall(label + r"[^直]{0,40}?(\d+\.\d+|-)", text)
            if name in d:
                out.append((name, found[-1:] not in ([], ["-"]) and float(found[-1]) == d[name], f"{d[name]} / PDF {found[-4:]}"))
            elif found and found[-1] != "-":
                out.append((name, False, f"読めていない / PDF {found[-4:]}"))
        out.append(("company", re.sub(r"\s", "", item["company"] or "?") in text and (item["code"] or "?") in text, item["company"]))
    elif item["cat"] == edinet.BUYBACKS:
        numbers = [("issued", d.get("issued")), ("own", d.get("own"))]
        for n, p in enumerate(d.get("plans") or []):
            numbers += [(f"{k}{n}", v) for k in ("max", "month", "total") for v in p.get(k) or []]
        out = [(k, f"{v:,}" in text, v) for k, v in numbers if v]
    elif item["cat"] == edinet.RESULTS:
        for k in ("sales", "operating", "profit"):
            now, before = (d.get(k) or [None, None])
            if now is None:
                out.append((k, False, "読めていない"))
                continue
            # 前の年と今の年は、表の中で隣り合って並ぶ
            pattern = (money(before) + r"\)? (?:[※*(][^ ]{0,8} )*" if before else "") + money(now)
            out.append((k, bool(re.search(r"(?<![\d,])" + pattern + r"(?!,?\d)", spaced)), [now, before]))
    else:
        words = d.get("text") or "" if d.get("kind") != "総会の結果" else ""
        amount = r"(?:([\d,]+)億)?(?:([\d,]+)万)?円"  # 単位をそろえて出した金額は、元の単位の書き方で探す
        for oku, man in re.findall(amount, words):
            value = sum(int(n.replace(",", "") or 0) * unit for n, unit in ((oku or "0", 10 ** 8), (man or "0", 10 ** 4)))
            if value:
                found = re.search(money(value), text) or f"{oku}億" in text
                out.append((f"{value:,}円", bool(found), ""))
        out += [(w, w in text, "") for w in re.findall(r"\d[\d,.]*\d", re.sub(amount, " ", words))]
    return out


def main():
    key, count = os.environ["EDINET_API_KEY"], int(sys.argv[1]) if len(sys.argv) > 1 else 10
    named = set(sys.argv[2:])
    items = json.loads(DATA_FILE.read_text(encoding="utf-8"))["items"]
    if "--past" in named:  # あとから足した過去の書類だけを照合する
        recent = {i["id"] for i in items}
        items = [i for p in sorted(archive.FOLDER.glob("*/*.jsonl")) for i in archive.load(p).values()
                 if i["cat"] == edinet.HOLDERS and i["id"] not in recent]
    items = [i for i in items if i["state"] == "ok"]
    for cat in (edinet.HOLDERS, edinet.BUYBACKS, edinet.EVENTS, edinet.RESULTS):
        rows = [i for i in items if i["cat"] == cat]
        good = total = clean = seen = 0
        rest = [i for i in rows if i["id"] not in named and not i["fixed"]]
        for item in [i for i in rows if i["id"] in named] + random.Random(1).sample(rest, min(count, len(rest))):
            try:
                result = check(item, pdf_text(item["id"], key))
            except (edinet.EdinetError, subprocess.CalledProcessError) as e:
                print(f"-- {item['id']} 照合できません: {e}")
                continue
            seen += 1
            total += len(result)
            good += sum(ok for _, ok, _ in result)
            bad = [(k, v) for k, ok, v in result if not ok]
            clean += not bad
            if bad:
                print(f"-- 不一致 {item['id']} {item['company']} {item['title']} {bad}")
            time.sleep(GAP)
        print(f"## {cat}: 書類{seen}件のうち全項目一致{clean}件、項目{total}個のうち一致{good}個\n")


if __name__ == "__main__":
    main()
