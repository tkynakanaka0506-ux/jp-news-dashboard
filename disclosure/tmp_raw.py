import json,os,re,collections
from disclosure import edinet,extract
from disclosure.build import DATA_FILE
key=os.environ["EDINET_API_KEY"]
I=[i for i in json.loads(DATA_FILE.read_text())["items"] if i["fixed"]]
names=collections.Counter()
for cat,n in (("holders",30),("buybacks",7),("events",21),("results",48)):
    for i in [i for i in I if i["cat"]==cat][:n]:
        try: rows=edinet.fetch_rows(i["id"],key)
        except Exception as e: print("ERR",i["id"],e); continue
        hit={}
        for r in rows:
            k=r.get("要素ID","");v=extract.clean(r.get("値")) or ""
            if re.search("Amend|Correct",k) or "訂正" in (r.get("項目名") or "") or ("CoverPage" not in k and re.match(r".{0,40}(?:訂正|提出理由)",v)):
                hit.setdefault(k.split(":")[-1]+"|"+(r.get("項目名") or ""),v[:500]); names[cat+" "+k.split(":")[-1]]+=1
        print("FIX",json.dumps({"id":i["id"],"c":i["company"],"cat":cat,"t":i["title"],"rows":len(rows),"hit":hit},ensure_ascii=False))
print("NAMES",names.most_common(60))
