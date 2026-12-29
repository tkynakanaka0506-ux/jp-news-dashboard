import io,json,os,re,zipfile,html,urllib.request,concurrent.futures as cf
from disclosure.build import DATA_FILE
key=os.environ["EDINET_API_KEY"]
I=[i for i in json.loads(DATA_FILE.read_text())["items"] if i["fixed"]]
def one(i):
    try:
        with urllib.request.urlopen(f"https://api.edinet-fsa.go.jp/api/v2/documents/{i['id']}?type=1&Subscription-Key={key}",timeout=60) as r: raw=r.read()
        z=zipfile.ZipFile(io.BytesIO(raw)); names=[n for n in z.namelist() if n.lower().endswith((".htm",".html"))]
        t=""
        for n in sorted(names)[:3]:
            x=z.read(n).decode("utf-8","replace"); x=re.sub(r"(?s)<(script|style|title|ix:header).*?</\1>"," ",x)
            t+=f"\n<<{n.split('/')[-1]}>> "+re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",x)))[:2600]
        return {"id":i["id"],"c":i["company"],"cat":i["cat"],"t":i["title"],"kb":len(raw)//1024,"n":len(names),"text":t}
    except Exception as e: return {"id":i["id"],"err":str(e).replace(key,"*")}
with cf.ThreadPoolExecutor(4) as p:
    for d in p.map(one,I): print("FIX",json.dumps(d,ensure_ascii=False))
