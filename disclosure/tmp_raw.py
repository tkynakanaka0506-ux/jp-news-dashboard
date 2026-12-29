import os,re
from disclosure import edinet,extract,verify
key=os.environ["EDINET_API_KEY"]
for d in ("S100ZQXS","S100ZLXT","S100ZP8L"):
    t=verify.pdf_text(d,key); i=t.find("提出理由"); print("FIX",d,len(t),t[i:i+1800])
for r in edinet.fetch_rows("S100ZQXS",key):
    if re.search("NetSales|OperatingIncome",r.get("要素ID","")): print("TAG",r["要素ID"],r["コンテキストID"],r["値"][:30])
for r in edinet.fetch_rows("S100ZPO8",key):
    if "ReasonFor" in r.get("要素ID",""): print("RSU",r["値"][:300])
