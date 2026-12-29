import json,os,re,subprocess
from disclosure import edinet,extract,verify
from disclosure.build import DATA_FILE
key=os.environ["EDINET_API_KEY"]
I=json.loads(DATA_FILE.read_text())["items"]
for day,ids in {}.items(): pass
none=[i for i in I if i["state"]=="none"]
for day in sorted({i["at"][:10] for i in none}):
    for d in edinet.list_documents(day,key):
        if d["docID"] in {i["id"] for i in none}:
            print("NONE",json.dumps({k:d.get(k) for k in("docID","filerName","docDescription","csvFlag","xbrlFlag","pdfFlag","attachDocFlag","englishDocFlag","currentReportReason","ordinanceCode","formCode")},ensure_ascii=False))
            try: print("  PDF",verify.pdf_text(d["docID"],key)[:1500])
            except Exception as e: print("  ",e)
def weak(i):
    d=i["detail"];t=d.get("text") or "";k=d.get("kind")
    if k=="総会の結果":return False
    return not t or "…" in t or k in("その他","代表者の交代","業績への影響") or "の異動" in t[-4:] or "100%→100%" in t or "除きます" in t or "についての報告" in t or k=="監査法人の交代"
for i in I:
    if i["cat"]=="events" and i["state"]=="ok" and weak(i):
        b=extract.blocks(edinet.fetch_rows(i["id"],key))
        print("RAW",json.dumps({"id":i["id"],"c":i["company"],"d":i["detail"],"b":{k:v[:1300] for k,v in b.items()}},ensure_ascii=False))
