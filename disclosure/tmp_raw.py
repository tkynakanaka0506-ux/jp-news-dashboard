import json,os,subprocess
from disclosure import edinet
from disclosure.build import DATA_FILE
key=os.environ["EDINET_API_KEY"]
print("CHROME",subprocess.run("which google-chrome chromium; google-chrome --version; node --version",shell=True,capture_output=True,text=True).stdout)
I=json.loads(DATA_FILE.read_text())["items"]
for i in [i for i in I if i["cat"]=="holders"][:260:26]+[i for i in I if i["code"]=="2134"][:3]:
    rows=edinet.fetch_rows(i["id"],key)
    print("RAW",i["id"],i["company"],i["at"],i["fixed"],[(r["要素ID"].split(":")[-1],r["コンテキストID"][:40],r["値"][:30]) for r in rows if ("Date" in r["要素ID"] or "EDINETCode" in r["要素ID"] or "TotalNumber" in r["要素ID"]) and r["値"].strip() not in ("","－")][:26])
d=edinet.list_documents("2026-12-25",key)
print("DOC",json.dumps([x for x in d if x.get("docTypeCode") in("350","360")][:3],ensure_ascii=False))
import collections
from datetime import date,timedelta
c=collections.Counter()
for day in ("2026-06-15","2026-03-10","2025-12-25","2024-12-25","2021-12-24"):
    L=[edinet.to_item(x) for x in edinet.list_documents(day,key)]
    print("PAST",day,collections.Counter((x["cat"],x["state"]) for x in L if x))
