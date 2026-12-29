import json,os,concurrent.futures as cf
from disclosure import edinet
from disclosure.build import DATA_FILE
key=os.environ["EDINET_API_KEY"]
A=json.loads(DATA_FILE.read_text())["items"];sub={i["id"]:i["at"] for i in A}
def one(i):
    for n in range(3):
        try: return edinet.note_fix(i,edinet.fetch_rows(i["id"],key),edinet.fetch_text(i["id"],key),sub)
        except Exception as e: err=str(e)
    return {**i,"err":err}
with cf.ThreadPoolExecutor(4) as p:
    for d in p.map(one,[i for i in A if i["fixed"]]): print("FIX",json.dumps(d,ensure_ascii=False))
