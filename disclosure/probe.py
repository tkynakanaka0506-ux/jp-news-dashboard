"""調べもの用(この枝だけ)。"""
import json, os
from disclosure import edinet
from disclosure.build import DATA_FILE
for i in json.loads(DATA_FILE.read_text(encoding="utf-8"))["items"]:
    d = i["detail"]
    if i["cat"] == "buybacks" and i["state"] == "ok" and ("issued" not in d or "plans" not in d or any(not p[k] for p in d["plans"] for k in ("max", "month", "total"))):
        rs = edinet.fetch_rows(i["id"], os.environ["EDINET_API_KEY"])
        print("BUY", json.dumps([i["id"], i["company"], {r["要素ID"].split(":")[-1]: r["値"] for r in rs if r["要素ID"].endswith("TextBlock")}], ensure_ascii=False))
