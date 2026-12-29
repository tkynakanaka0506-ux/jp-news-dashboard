import json,os,re,subprocess
from disclosure import edinet,extract,verify
key=os.environ["EDINET_API_KEY"]
I=json.loads(subprocess.run(["git","show","HEAD:radar/data.json"],capture_output=True,text=True).stdout)["items"]
SEEN=['S100ZR4M', 'S100ZR4J', 'S100ZR2P', 'S100ZR1F', 'S100ZR0Z', 'S100ZR0C', 'S100ZR00', 'S100ZQYX', 'S100ZQZI', 'S100ZQYP', 'S100ZQYK', 'S100ZQWL', 'S100ZQPP', 'S100ZQVN', 'S100ZQUU', 'S100ZQSF', 'S100ZQO5', 'S100ZQNE', 'S100ZQUL', 'S100ZQTZ', 'S100ZQTO', 'S100ZQTG', 'S100ZQS3', 'S100ZPX8', 'S100ZQI1', 'S100ZQNJ', 'S100ZQKU', 'S100ZQOC', 'S100ZQNA', 'S100ZQM5', 'S100ZQLY', 'S100ZQKN', 'S100ZQKW', 'S100ZQ7Y', 'S100ZQDD', 'S100ZQGW', 'S100ZQGH', 'S100ZQCI', 'S100ZQ8E', 'S100ZQBF', 'S100ZPY5', 'S100ZQB7', 'S100ZQ8V', 'S100ZQ9O', 'S100ZQ5X', 'S100ZQ45', 'S100ZQ54', 'S100ZQ2Z', 'S100ZQ46', 'S100ZPTK', 'S100ZPY9', 'S100ZOZG', 'S100ZOZ3', 'S100ZPWE', 'S100ZPZ7', 'S100ZOT9', 'S100ZPYE', 'S100ZPYD', 'S100ZP24', 'S100ZPL1', 'S100ZPGH', 'S100ZPWR', 'S100ZPKN', 'S100ZPKF', 'S100ZPS8', 'S100ZPQR', 'S100ZPMK', 'S100ZP7M', 'S100ZP6M', 'S100ZPIS', 'S100ZPEA', 'S100ZPIZ', 'S100ZPA9', 'S100ZP84', 'S100ZPG7', 'S100ZOZQ', 'S100ZOWU', 'S100ZP72', 'S100ZP5H', 'S100ZP5R', 'S100ZP4M', 'S100ZP2C', 'S100ZOWQ', 'S100ZOMT', 'S100ZOC9', 'S100ZOG6', 'S100ZP4V', 'S100ZP1S', 'S100ZP4N', 'S100ZP1X', 'S100ZP3D', 'S100ZP40', 'S100ZOYY', 'S100ZOPK', 'S100ZOSS', 'S100ZOSR', 'S100ZOL7', 'S100ZOC5', 'S100ZORG', 'S100ZORI', 'S100ZONZ', 'S100ZOJL', 'S100ZOQH', 'S100ZOOQ', 'S100ZOL1', 'S100ZOFG', 'S100ZOIG', 'S100ZOGO', 'S100ZOBE', 'S100ZNJQ', 'S100ZO6H', 'S100ZOE2', 'S100ZO1E', 'S100ZOBV', 'S100ZNJA']
for d in ("S100ZOG2","S100ZQFY","S100ZQGM"):
    t=verify.pdf_text(d,key)
    for m in list(re.finditer("直前の報告書",t))[-2:]: print("CTX",d,t[max(0,m.start()-120):m.end()+120])
for r in edinet.fetch_rows("S100ZPM0",key):
    if re.search("Revenue|Sales|OperatingRe",r.get("要素ID","")) and "CurrentYearDuration"==r.get("コンテキストID"): print("TAG",r["要素ID"],r["項目名"],r["値"][:30])
for d in ("S100ZQQQ","S100ZP8L","S100ZNKG","S100ZQCS","S100ZQVS"):
    t=verify.pdf_text(d,key); print("FIX",d,len(t),t[300:1500])
n=0
for i in I:
    if i["cat"]!="events" or i["state"]!="ok": continue
    try: rows=edinet.fetch_rows(i["id"],key)
    except Exception as e: print("ERR",i["id"],e); continue
    new=extract.read_event(rows); old=i["detail"]; n+=1
    if (new["text"],new["kind"],new["flag"])!=(old.get("text"),old.get("kind"),old.get("flag")):
        b=extract.blocks(rows)
        print("CHG",json.dumps({"id":i["id"],"c":i["company"],"seen":i["id"] in SEEN,"old":old,"new":new,"b":"" if i["id"] in SEEN else {k:v[:700] for k,v in b.items()}},ensure_ascii=False))
print("ALL",n)
