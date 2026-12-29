#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""読み取り結果の確認用(開発用)。読めた割合と見本を出す。ファイルは書き換えない。

  python3 -m disclosure.sample
"""
import collections
import json
import os

from disclosure import edinet
from disclosure.build import DATA_FILE

FIELDS = {"holders": ["ratio", "before", "purpose"], "events": ["kind", "text"],
          "results": ["sales", "operating", "profit"], "buybacks": ["plans", "issued", "own"]}


def main():
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    for cat, fields in FIELDS.items():
        rows = [i for i in data["items"] if i["cat"] == cat]
        ok = [i for i in rows if i["state"] == "ok"]
        print(f"\n## {cat} {len(rows)}件 読み取り済み{len(ok)}件 会社名なし{sum(not i['company'] for i in ok)}"
              f" コードなし{sum(not i['code'] for i in ok)}", {f: sum(f in i["detail"] for i in ok) for f in fields})
        print(collections.Counter(i["title"][:14] for i in rows).most_common(5))
        for i in (ok or rows)[:6]:
            print(json.dumps({k: i[k] for k in ("id", "company", "code", "title", "filer", "detail")}, ensure_ascii=False)[:420])
        poor = [i for i in ok if any(f not in i["detail"] for f in fields)][:3]
        for i in poor or ([i for i in rows if i["state"] == "none"][:1] if not ok else []):
            print("-- 読めない項目がある書類:", i["id"], i["title"], [f for f in fields if f not in i["detail"]])
            key = os.environ.get("EDINET_API_KEY")
            if key:
                try:
                    seen = {r.get("要素ID", ""): r for r in reversed(edinet.fetch_rows(i["id"], key))}
                    for name, r in list(seen.items())[::-1]:
                        if name.endswith(("DEI", "CoverPage")) or (r.get("値") or "－") == "－":
                            continue
                        print("  ", name, "|", r.get("コンテキストID"), "|", (r.get("値") or "")[:50].replace("\n", " "))
                except edinet.EdinetError as e:
                    print("  ", e)


if __name__ == "__main__":
    main()
