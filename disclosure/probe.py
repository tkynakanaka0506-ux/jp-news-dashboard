"""調べもの用(この枝だけ。本番には入れない)。"""
import collections, json, os, re
from concurrent.futures import ThreadPoolExecutor
from disclosure import edinet
from disclosure.build import DATA_FILE
key = os.environ["EDINET_API_KEY"]
items = json.loads(DATA_FILE.read_text(encoding="utf-8"))["items"]
def rows(i):
    try: return i, edinet.fetch_rows(i["id"], key)
    except edinet.EdinetError as e: return i, []
def text(v): return re.sub(r"[ \u3000]+", " ", v or "")
buy = [i for i in items if i["cat"] == "buybacks"]
ev = [i for i in items if i["cat"] == "events"]
with ThreadPoolExecutor(2) as ex:
    for i, rs in ex.map(rows, buy[::11]):
        blocks = {r["要素ID"].split(":")[-1]: text(r["値"])[:1500] for r in rs if r["要素ID"].endswith("TextBlock")}
        print("BUY", json.dumps([i["id"], i["company"], blocks], ensure_ascii=False))
    for i, rs in ex.map(rows, ev[::3]):
        blocks = {r["要素ID"].split(":")[-1]: text(r["値"])[:900] for r in rs if r["要素ID"].endswith("TextBlock") and "CoverPage" not in r["要素ID"]}
        print("EVT", json.dumps([i["id"], i["company"], blocks], ensure_ascii=False))
