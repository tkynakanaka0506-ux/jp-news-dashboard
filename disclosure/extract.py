#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文章や表の中から、自社株買いの数字と、出来事の種類・短い要約を抜き出す。

書いてある言葉と数字だけを使う。読み取れないときはNoneのままにし、推測で埋めない。
書き方の種類は、2026年12月の実際の書類(自社株買い56件・出来事157件)で確かめた。
"""
import re
import unicodedata


def clean(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip() if text else None


def cut(text, limit):
    """長すぎる文を、できるだけ読点の所で切る。"""
    if not text or len(text) <= limit:
        return text
    head = text[:limit]
    at = head.rfind("、")
    return (head[:at] if at >= limit * .6 else head.rstrip("、 ")) + "…"


def blocks(rows):
    """文章の項目 {接頭辞を除いた項目名: 整えた文}。"""
    found = {}
    for r in rows:
        name, value = r.get("要素ID", "").split(":")[-1], clean(r.get("値"))
        if name.endswith("TextBlock") and "CoverPage" not in name and value:
            found.setdefault(name, value)
    return found


# ---------------------------------------------------------------- 自社株買い

NUMBER = r"(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d{0,2}|0)"
DATE = r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"


def _iso(m):
    return f"{int(m[0]):04d}-{int(m[1]):02d}-{int(m[2]):02d}"


def pair(text):
    """「135,000200,000,000」のように、区切りなしで並んだ株数と金額を2つに分ける。

    3桁ごとのカンマを手がかりに、分け方が1通りに決まるときだけ採用する。「―」は0。
    """
    text = re.sub(r"\((?:上限|注)[^)]*\)|を?上限(?:とする)?|約|株|円|\*", " ", text or "")
    text = re.sub(r"[-−–—―ー─‐]+", " - ", text).strip()
    tokens = [t for t in text.split() if t != "-"]
    if not tokens:
        return [0, 0] if "-" in text else None
    if len(tokens) == 2 and all(re.fullmatch(NUMBER + r"|\d+", t) for t in tokens):
        return [int(t.replace(",", "")) for t in tokens]
    if len(tokens) != 1 or "-" in text.strip("- ") or re.fullmatch(NUMBER, tokens[0]):
        return None
    joined = tokens[0]
    if joined == "00":
        return [0, 0]  # 0株と0円
    if "," not in joined:
        return None  # 手がかりのカンマが無い
    ways = [(joined[:n], joined[n:]) for n in range(1, len(joined))
            if re.fullmatch(NUMBER, joined[:n]) and re.fullmatch(NUMBER, joined[n:])]
    return [int(v.replace(",", "")) for v in ways[0]] if len(ways) == 1 else None


def rates(text):
    """書類に書かれた進み具合「60.2762.10」「71.61%100.00%」を [株数の%, 金額の%] にする。"""
    text = re.sub(r"\s", "", text or "")
    ways = [m for m in (re.match(r"(\d{1,3}\.\d{%d})%%?(\d{1,3}\.\d{%d})(?![\d.])" % (n, n), text) for n in (1, 2)) if m]
    return [float(ways[0][1]), float(ways[0][2])] if len(ways) == 1 else None


def _plan(text):
    """決議1つ分: 枠(株数・金額)、報告月に買った分、これまでの累計。"""
    inside = r"(?:[^()]|\([^()]*\))*\)"
    m = re.search(r"\(取得(?:期間|日)[^\d]{0,4}" + DATE + r"(?P<rest>" + inside + r")", text)
    if not m:
        return None
    end = re.match(r"\s*(?:から|[~\-―]+)\s*(?:" + DATE + r")?", m["rest"])
    head = text[m.end():]
    head = re.split(r"報告[月日]における|\s\d{1,2}月", head)[0]
    middle, _, last = text.partition("報告月末現在の累")
    month = re.search(r".*計(.*)", middle) or re.search(r"\(取得日[^)]*\)([\s\-―0]*)$", middle)
    total, _, rate = re.sub(r"^[計積]取得自己株式", "", last).partition("自己株式取得の進捗状況")
    plan = {"from": _iso(m.groups()[:3]),
            # 終わりの日の書き間違い(「20206年」など)は、日付を出さずに残す
            "to": (_iso(end.groups()) if end[1] else None) if end else _iso(m.groups()[:3]),
            "max": pair(head) or pair(text[:m.start()]),  # 上限が期間の前に書かれることもある
            "month": pair(month[1]) if month else None, "total": pair(total)}
    # 読み違いを出さないための確かめ: 今月分が累計を超える、累計が枠を大きく超えるものは採用しない。
    # checkが付いたものは、書類の中の数字どうしが合わない。画面で書類を確かめるよう案内する
    for small, large, slack in (("month", "total", 1), ("total", "max", 1.02)):
        a, b = plan[small], plan[large]
        if a and b and any(x > y * slack for x, y in zip(a, b)):
            plan[small] = None
            plan["check"] = True
    written = rates(re.sub(r"^\s*\(%\)", "", rate))
    if written and not plan["max"]:
        plan["rate"] = written  # 上限が文字列に出てこない書類。書かれている進み具合だけを出す
    if written and plan["max"] and plan["total"] and any(
            limit and abs(part / limit * 100 - w) > 1 for part, limit, w in zip(plan["total"], plan["max"], written)):
        plan["check"] = True
    return plan if plan["max"] or plan["total"] else None


def read_buyback(rows):
    # 日付は「令和8年」と書く会社もある
    found = {k: re.sub(r"令和\s*(\d{1,2}|元)\s*年", lambda m: f"{2018 + (1 if m[1] == '元' else int(m[1]))}年", v)
             for k, v in blocks(rows).items()}
    plans, asof = [], None
    for name in ("AcquisitionsByResolutionOfBoardOfDirectorsMeetingTextBlock",
                 "AcquisitionsByResolutionOfShareholdersMeetingTextBlock"):
        text = found.get(name, "")
        m = re.search(DATE + r"\s*現在", text)
        asof = asof or (_iso(m.groups()) if m else None)
        plans += [p for p in (_plan(part) for part in re.split(r"(?:で|における|に)の?\s*決議状況", text)[1:]) if p]
    board = found.get("AcquisitionsByResolutionOfBoardOfDirectorsMeetingTextBlock", "")
    nothing = not plans and (not board or bool(re.search(r"該当(?:事項)?(?:は|が)?(?:ありません|なし|ございません)", board)))
    held = found.get("HoldingOfTreasurySharesTextBlock", "")
    m = re.search(r"発行済み?株式総数\s*(?:\([^)]*\))?\s*(" + NUMBER + r")\s*(?:株)?\s*保有自己株式数\s*(?:\([^)]*\))?\s*(" + NUMBER + ")", held)
    issued, own = [int(v.replace(",", "")) for v in m.groups()] if m else (None, None)
    gone = re.search(r"消却の処分を行った取得自己株式.*?計(.*?)合併", found.get("DisposalsOfTreasurySharesTextBlock", ""))
    gone = pair(gone[1]) if gone else None
    return {"asof": asof, "plans": sorted(plans, key=lambda p: p["to"] or "", reverse=True) or None,
            "issued": issued, "own": own, "retired": gone if gone and gone[0] else None,
            "nothing": nothing or None}


# ---------------------------------------------------------------- 重要な出来事

KINDS = [  # (書類に付いている公式の項目名, 種類)。上から順に、最初に合ったものを使う
    (r"ChangesInRepresentativeDirectors", "代表者の交代"),
    (r"ChangesInMajorShareholder", "主要株主の異動"),
    (r"DecisionOnAcquisitionOfSubsidiary", "会社の買収"),
    (r"DecisionOn", "合併・再編"),
    (r"FinancialCovenants", "借り入れの条件"),
    (r"ChangeInIndependentAuditors", "監査法人の交代"),
    (r"LikelihoodOfUncollectible", "債権の取り立て不能"),
    (r"ChangesInParentCompaniesOrSpecifiedSubsidiaries", "親会社・子会社の異動"),
    (r"EventWithSignificantEffects", "業績への影響"),
    (r"ResolutionOfShareholdersMeeting", "総会の結果"),
    (r"StockOption|Issue|Offering|Shares|Securities", "株式・新株予約権"),
]
WORDS = [  # 項目名で決まらないときに、提出理由の言葉で決める
    ("総会の結果", r"株主総会において.{0,60}決議"),
    ("代表者の交代", r"代表取締役の異動|代表執行役の異動"),
    ("主要株主の異動", r"主要株主.{0,20}異動"),
    ("借り入れの条件", r"財務上の特約"),
    ("監査法人の交代", r"監査公認会計士等の|会計監査人の(?:異動|概要)"),
    ("親会社・子会社の異動", r"特定子会社|親会社"),
    ("合併・再編", r"合併|会社分割|株式交換|株式移転|株式交付|事業譲"),
    ("株式・新株予約権", r"新株予約権|募集|売出し|譲渡制限付株式"),
    ("業績への影響", r"著しい影響"),
]


def read_event(rows):
    found = blocks(rows)
    reason = found.pop("ReasonForFilingTextBlock", None)
    if reason:
        reason = re.sub(r"^[\d\s.【\[(]*提出理由[】\])\s]*", "", reason)
    loan = re.search(r"財務上の特約", reason or "") and "借り入れの条件"
    kind, body = None, " ".join(found.values())
    for pattern, name in KINDS:
        hit = [v for k, v in found.items() if re.search(pattern, k)]
        if hit:
            kind, body = (loan if loan and name == "業績への影響" else name), hit[0]
            break
    said = next((name for name, pattern in WORDS if re.search(pattern, reason or "")), None)
    # 会社が項目名を付け間違えることがある(総会の結果に監査法人の交代の名前など)。中身に言葉が無ければ提出理由に従う
    own = dict(WORDS).get(kind)
    if not kind or (said and own and not re.search(own, (reason or "") + body)):
        kind = said
    if re.match(r".{0,20}子会社の?取得", body):
        kind = "会社の買収"  # 買収とその資金の借り入れなどを、1つの書類で報告している
    writer = SUMMARIES.get(kind)
    text = (writer(body, reason) if writer else None) or shorten(reason)
    flag = "否決された議案あり" if kind == "総会の結果" and re.search(r"(?<!又は)(?<!または)(?<![・、/])否決", body + (reason or "")) else None
    return {"kind": kind or "その他", "text": cut(text, 140), "flag": flag}


def shorten(text, limit=130):
    """決まり文句(根拠の法律・略称の説明・開催日など)を除き、最初の文を短くする。"""
    if not text:
        return None
    text = re.sub(r"\((?:以下|注)[^()]*(?:\([^()]*\)[^()]*)*\)", "", text)
    text = re.sub(r"[。、]?\s*以下、?(?:総称して)?「[^」]*」と(?:いいます|いう|総称します|総称する)。?", "", text)
    text = re.sub(r"「?金融商品取引法」?第.*?(?:もの|こと|次第)で(?:あります|す)。?", "", text)
    text = re.sub(DATE + r"(?:付|開催)?の?(?:臨時|定例)?(?:当社)?(?:の)?取締役会(?:決議)?(?:において|に(?:て|おきまして))、?", "", text)
    text = re.sub(r"(?:当社|弊社)(?:は|が)、?\s*", "", text, count=1)
    text = re.sub(r"(?:いた|致)しま", "しま", text)
    text = re.sub(r"(?:について|ことを|旨を?)?決議しました(?:ので|ため|ことに伴い)?、?\s*$", "を決議しました。", text)
    text = re.sub(r"(?:ました|であります|ます)?(?:ので|ため)、?\s*$", lambda m: "ました。" if "ました" in m[0] else "。", text)
    text = re.sub(r"(?<=[るうくすつぬぶむ])を決議し", "ことを決議し", re.sub(r"ことを決議", "を決議", text))
    text = re.sub(r"^[\d\s.()]+(?=[^\d年月])", "", text).strip("、 。")
    first = re.sub(r"\(\s*\)|^本日、|^当社の、?", "", text.split("。")[0]).lstrip("、 ")
    # 「〜するため、」のような前置きは、後ろに本題が残るときだけ省く
    rest = re.sub(r"^.{12,}?(?:ため|ことから|目的として|目的に|一環として)、", "", first)
    first = re.sub(r"当社(?:が|の|は、?)", "", rest if len(rest) >= 14 else first)
    first = re.sub(r"(?:見込み)であります$", "見込み", re.sub(r"(?:こと)となりました$", "ことになった", first))
    return cut(first, limit) if len(first) >= 8 else None


def alias(name, limit=30):
    """長い名前の後ろに付く、英語名や代理人のかっこ書きを省く。"""
    return re.sub(r"(?<=.)\s*\([^)]*\)?$", "", name) if len(name) > limit else name


def _name(text, label):
    """「商号 : ○○」「② 名称 ○○」のような欄の中身。見出しの「商号、本店の…」は飛ばす。"""
    m = re.search(label + r"(?!、|及び|又は|,)\s*:?\s*(.{2,80}?)\s*\d?\s*(?:\(?\d\)|本店|本社|住所|所在地|代表者|資本|$)", text)
    return alias(m[1].strip(" :、")) if m else None


def _meeting(body, reason):
    titles = []
    for m in re.finditer(r"第\s*\d+\s*号議案\s*:?\s*(.{2,60}?)の件", body):
        title = re.sub(r"\([^)]*\)|\(.*$", "", m[1]).strip(" 「")
        if title and title not in titles:
            titles.append(title)
    return "、".join(titles[:3]) + (f" ほか{len(titles) - 3}件" if len(titles) > 3 else "") if titles else None


def _major(body, reason):
    parts = []
    owners = [n.strip() for n in re.findall(r"(?:割合|%|\)|なるもの|なる者)\s*([^%]{2,60}?)\s*所有議決権の数", body)
              if "当該" not in n and "異動" not in n]
    for label, end in ((r"主要株主となる(?:もの|者)", "が主要株主になった"), (r"主要株主でなくなる(?:もの|者)", "が主要株主でなくなった")):
        m = re.search(label + r"\)?\s*:?\s*(?:1\.?\s*)?(?:名称|氏名)?\s*:?\s*(.{2,70}?)\s*(?:\(2\)|主要株主|2?\s*\(?所在地|$)", body)
        if m:
            name = m[1].strip()
            # 複数の人の名前が区切りなしで続くことがある。後ろの表の名前と突き合わせて分ける
            if len(owners) > 1 and "".join(owners).replace(" ", "") == name.replace(" ", ""):
                name = "、".join(owners)
            parts.append(cut(alias(name), 60) + end)
    rates = re.findall(r"異動前.{0,60}?(\d{1,3}\.\d+)\s*%.{0,12}?異動後.{0,60}?(\d{1,3}\.\d+)\s*%", body)
    if len(parts) == 1 and len(rates) == 1:
        parts[0] += f"({rates[0][0]}%→{rates[0][1]}%)"
    return "。".join(parts) or None


def _leader(body, reason):
    text = re.sub(r"氏名\s*\(生年月日\)|(?:新|旧)?役職名|異動年月日|所有(?:する)?株式?数|(?<=\d)\s*株(?!式)", " ", body)
    parts, leaving = [], False
    pattern = r"(役職(?:の)?(?:変更|異動)と?な?る?代表)|(でなくなる者|退任する|退任)|(新たに代表[^ ]{0,6}(?:に|と)なる者|(?<!なく)なる者)|([^\s\d(),、。:]{1,8} ?[^\s\d(),、。:]{1,8}) ?\((?:19|20)\d\d年"
    for m in re.finditer(pattern, text):
        if m[1]:
            leaving = None  # 代表のまま、肩書きだけが変わる人
        elif m[2]:
            leaving = True
        elif m[3]:
            leaving = False
        else:
            name = re.sub(r"^[ぁ-ん]+(?=[一-龥])", "", m[4].strip())  # 前に付いたふりがな
            parts.append(name + {None: "は代表のまま役職を変更", True: "が代表を退任", False: "が代表に就任"}[leaving])
    return "、".join(dict.fromkeys(parts)) or None


def _target(end):
    def write(body, reason):
        name = _name(body, "商号") or _name(body, "名称")
        return name + end if name else None
    return write


def _group(body, reason):
    parent = re.search(r"異動に係る親会社", body)
    name = _name(body, "商号") or _name(body, "名称")
    if not name:
        return None
    what = "親会社" if parent else "子会社"
    value = r"(?:[\d,]+\s*個|-\s*個)?\s*([\d.]+(?=\s*%)|[-−―—](?=\s*%?))"
    m = re.search(r"(議決権|出資の総額)に対する割合[^異]{0,8}異動前[^\d\-−―—]{0,3}" + value + r"\s*%?\s*(?:\([^)]*\))?\s*異動後[^\d\-−―—]{0,3}" + value, body)
    if not m:
        return f"{name}({what})の異動"
    share = "議決権" if m[1] == "議決権" else "出資"
    before, after = [0 if not re.match(r"\d", v) else float(v) for v in m.groups()[1:]]
    if not before and after:
        return f"{name}が{what}になる({share}{after:g}%)"
    if before and not after:
        return f"{name}が{what}でなくなる({share}{before:g}%→0%)"
    if before == after:
        return f"{name}({what})の異動({share}は{after:g}%のまま)"
    return f"{name}({what})の{share}が{before:g}%→{after:g}%"


MONEY = r"(?:([\d,]+)\s*億\s*)?([\d,.]*\d)\s*(百万円|万円|億円|千円|円)"  # 「489億7百万円」「24,910百万円」


def yen(oku_text, number_text, unit):
    """「24,910百万円」→「249億1,000万円」。書いてある金額の単位をそろえるだけ。"""
    value = round(float(number_text.replace(",", "")) * {"円": 1, "千円": 1e3, "万円": 1e4, "百万円": 1e6, "億円": 1e8}[unit]
                  + int((oku_text or "0").replace(",", "")) * 1e8)
    if value < 10000:
        return f"{value:,}円"
    oku, man = divmod(value // 10000, 10000)
    return (f"{oku:,}億" if oku else "") + (f"{man:,}万" if man else "") + "円"


def _loan(body, reason):
    # 今回の借り入れの額。書かれ方が違うので、はっきり書いてあるものから順に探す
    text = body[body.find("変更後)"):] if "変更後)" in body else body
    for label, what in ((r"元本の額(?!及び|並びに|、)\D{0,14}?", "借り入れ"), (r"新たに\s*", "借り入れ"), (r"借入金額\s*:?\s*", "借り入れ"),
                        (r"契約\s*\(総額\s*", "借り入れ枠"), (r"社債の(?:発行価額の)?総額\s*:?\s*", "社債"), (r"総額\s*:?\s*", "借り入れ")):
        found = re.findall(label + MONEY, text)
        if found:
            amount = ("元本" if what == "借り入れ" else "") + yen(*found[0]) + ("など" if len(set(found)) > 1 else "")
            break
    else:
        amount, what = "", "借り入れ"
    if re.search(r"特約に定める事由(?:の発生|が発生)", body + (reason or "")):
        return "財務の条件に触れる事由が発生した" + (f"({amount}の{what})" if amount else "")
    return f"{amount}の{what}に、財務の条件が付いた" if amount else "財務の条件が付いた借り入れについての報告"


ITEM = (r"(受取配当金|国庫補助金|和解金|[一-龥ァ-ヶー]{2,18}?(?:損失|利益|損|益|繰入額|戻入額))(?:収入)?(?!(?!約)[一-龥ァ-ヶー])"
        r"(?:\([^)]*\))?(?:として|は|を|が|:)?、?\s*(?:約\s*)?" + MONEY)


# 金額がどちらの決算のものか。「個別決算及び連結決算」のように並ぶときは両方なので、断りを付けない
BASIS = r"(?:個別|単体)(?:決算)?(?:及び|並びに|・|と)連結|連結(?:決算)?(?:及び|並びに|・|と)(?:個別|単体)|個別|単体|連結(?=決算|業績|財務|損益|[)\]])"


def _impact(body, reason):
    m = re.search(r"事象の内容\s*:?\s*(.+)", body)
    text = shorten(re.split(r"\s*(?:\(\d\)|\d\.)\s*当該事象の(?:連結|個別)?(?:及び個別)?損益", m[1])[0]) if m else None
    # 損益への影響の欄を先に見る。益と損の両方があるときに片方だけを出すと、逆の印象になるため並べる
    effect = body[body.rfind("損益に与える影響"):] if "損益に与える影響" in body else ""
    same = re.search(r"連結(?:業績|決算|損益|財務諸表)[^。]{0,30}影響は(?:ありません|ございません)", body)
    money = {}
    source = effect if re.search(ITEM, effect) else body
    for m in re.finditer(ITEM, source):
        scope = re.findall(BASIS, source[max(0, m.start() - 80):m.start()])
        alone = not same and scope and re.fullmatch("個別|単体", scope[-1])
        money.setdefault(m[1], yen(*m.groups()[1:]) + ("(単体)" if alone else ""))
    after = None if money else re.search(MONEY + r"の([一-龥ァ-ヶー]{2,18}?(?:損失|利益|損|益))(?![一-龥ァ-ヶー])", source)
    if after:  # 「1,268百万円の関係会社株式売却益」のように、金額が先に来る書き方
        money[after[4]] = yen(*after.groups()[:3])
    if len(money) > 1:  # 「特別利益」などの区分名は、具体的な名前があれば要らない
        money = {k: v for k, v in money.items() if not re.fullmatch(r"(?:特別|営業外)(?:利益|損失)", k)} or money
    if money:
        lines = "、".join(f"{k} {v}" for k, v in list(money.items())[:3]) + ("など" if len(money) > 3 else "")
        text = lines + (f"。{text}" if text and len(text) <= 70 else "")  # 途中で切れる長い説明は付けない
    if text and same:
        text += "(連結の業績には影響なし)"
    return text


def _stock(body, reason):
    m = re.search(r"(第\s*\d+(?:-\d+)?\s*回(?:[ァ-ヶー・]+としての)?新株予約権)", body)
    n = re.search(r"普通株式\s*([\d,]{3,})\s*株", body)
    count = f"({n[1]}株)" if n else ""
    if m:
        return f"{m[1].replace(' ', '')}を発行" + count.replace("(", "(対象")
    if "譲渡制限付株式" in (reason or "") + body:
        return "譲渡制限付株式の割り当て" + count
    if "株式ユニット" in (reason or ""):
        return "株式ユニット(将来、株式を受け取る権利)の付与" + count
    issued = re.search(r"発行数\s*(?:\([^)]*\))?\s*([\d,]{3,})\s*株", body)
    return f"株式を割り当て({issued[1]}株)" if issued else None


def _merge(body, reason):
    text = body[:40] + (reason or "")
    way = next((w for w in ("株式移転", "株式交換", "株式交付", "吸収合併", "新設合併", "合併", "会社分割", "吸収分割", "新設分割", "事業の譲渡", "事業譲渡", "事業の譲受") if w in text), None)
    name = _name(body, "商号")
    return f"{way}。相手は{name}" + ("など" if len(re.findall("商号(?!、)", body)) > 1 else "") if way and name else None


def _audit(body, reason):
    def auditor(verb):
        m = re.search(verb + r"する(?:監査公認会計士等|(?:一時)?会計監査人)の(?:概要\s*(?:\(?\d\)?)?\s*)?(?:名称|氏名又は名称)\s*:?\s*(.{3,40}?)\s*"
                      r"(?:\(\d\)|\d?\s*(?:所在地|(?:選任|就任|退任)する)|\(|$)", body)
        # 「○○監査法人 公認会計士 氏名」のように担当者が続くときは、法人の名前だけにする
        return re.split(r"(?<=.)\s*公認会計士 ", m[1])[0] if m else None
    new, old = auditor("(?:選任|就任)"), auditor("退任")
    return f"{old}から{new}へ" if new and old else f"{new}を選任" if new else f"{old}が退任" if old else None


def _credit(body, reason):
    name = _name(body, "名称")
    return f"{name}への債権に、取り立て不能・遅延のおそれ" if name else None


SUMMARIES = {"総会の結果": _meeting, "主要株主の異動": _major, "代表者の交代": _leader, "会社の買収": _target("を子会社にする"),
             "親会社・子会社の異動": _group, "借り入れの条件": _loan, "業績への影響": _impact, "株式・新株予約権": _stock,
             "合併・再編": _merge, "監査法人の交代": _audit, "債権の取り立て不能": _credit}


# ---- 訂正書類: いつの書類の、どこを直したか ----
# 書類にある欄の名前(左)と、画面での呼び方(右)。ここに無い名前は出さない(推測で埋めない)
PLACES = [(re.compile(p), name) for p, name in (
    (r"主要な経営指標等", "主な経営数字の推移"), (r"沿革", "沿革"), (r"事業の内容", "事業の内容"),
    (r"関係会社の状況", "関係会社の状況"), (r"従業員の状況", "従業員の状況"),
    (r"事業等のリスク", "事業のリスク"), (r"(?:重要な契約等|経営上の重要な契約)(?!の)", "重要な契約"),
    (r"財政状態、経営成績及びキャッシュ", "経営成績の説明"), (r"サステナビリティ", "サステナビリティ"),
    (r"設備の状況", "設備の状況"), (r"大株主の状況", "大株主の状況"), (r"役員の状況", "役員の状況"), (r"役員の報酬", "役員の報酬"),
    (r"コーポレート・ガバナンス", "企業統治"), (r"配当政策", "配当の方針"), (r"株式の保有状況", "株式の保有状況"),
    (r"貸借対照表(?!関係)|財政状態計算書", "貸借対照表"), (r"(?<!包括)(?<!及び包括)損益計算書(?!関係)", "損益計算書"),
    (r"キャッシュ・フロー計算書(?!関係)", "キャッシュ・フロー計算書"), (r"株当たり(?:情報|利益)", "1株あたりの数字"),
    (r"注記", "決算の注記"), (r"監査報告書|期中レビュー報告書", "監査報告書"), (r"提出会社の親会社等", "親会社の情報"),
    (r"発行済株式】|株式の総数等", "発行済株式の数"), (r"電話番号", "連絡先"),
    (r"内部統制報告", "内部統制"), (r"XBRLデータ", "データの形式"),
    (r"(?<!株式の)保有状況", "自己株式の保有数"), (r"処理状況", "自己株式の処分"), (r"取得状況", "自社株の取得状況"),
    (r"議決権の数、当該決議事項が可決", "議案の賛成・反対の数"), (r"決議事項の内容", "議案の内容"),
    (r"代表者の役職氏名", "代表者の役職・氏名"), (r"発行数", "発行数"), (r"発行価格", "発行価格"), (r"発行価額の総額", "発行の総額"),
    (r"行使に際して(?:出資|払い?込)", "行使の価格"), (r"割当ての対象者|勧誘の相手方", "割当ての相手"), (r"手取金の総額", "調達額と使い道"),
    (r"財務上の特約の内容", "借入の条件"), (r"当該特定子会社の議決権|総株主等の議決権に対する割合", "議決権の割合"),
    (r"異動の年月日|理由及びその年月日", "理由と日付"), (r"事象の発生年月日", "発生日"), (r"事象の内容", "出来事の内容"),
    (r"株式(?:交換|移転|交付)比率|割当ての内容", "割当ての内容"), (r"取得価額|取得対価", "取得額"),
)]
HOLDER_PLACES = [(re.compile(p), name) for p, name in (
    (r"保有割合(?!が)", "保有割合"), (r"発行済株式等?総数", "発行済株式の数"),
    (r"保有株券等の(?:内訳|数)|保有潜在株券", "保有株数の内訳"), (r"60日間", "最近60日の売買"), (r"取得資金", "取得の資金"),
    (r"担保契約", "担保などの契約"), (r"保有目的", "保有の目的"), (r"重要提案行為", "重要提案行為"),
    (r"共同保有者の総数", "共同保有者の数"), (r"委任状", "委任状の添付"), (r"報告書連番|【?提出書類】?|提出書類名|変更報告書No\s*正", "報告書の番号"),
    (r"根拠条文", "根拠の条文"), (r"報告義務発生日", "報告の基準日"), (r"変更報告書提出事由|提出事由", "提出の理由"), (r"【?提出先】?", "提出先"),
    (r"住所又は|所在地|住所", "住所"), (r"氏名又は名称|代表者氏名|代表者の?役職", "氏名・名称"), (r"事業内容", "事業内容"), (r"生年月日", "生年月日"),
    (r"添付書類", "添付書類"), (r"提出形態", "提出の形"), (r"提出者の概要】?(?!\s*[1-9]?\s*【)", "提出者の情報"),
    (r"証券コード", "証券コード"), (r"発行者の名称|発行者に関する事項", "対象の会社の情報"),
)]
SUBMITTED = re.compile(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日\s*(?:付|に)[^。年]{0,160}?提出")
HOLDER_SUBMITTED = re.compile(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日\s*(?:付け?(?:で|の)?|に)\s*提出")


def _places(text, table):
    """書類に出てくる順に、直した欄の名前を3つまで。"""
    found = sorted((m.start(), name) for pattern, name in table if (m := pattern.search(text)))
    names = [name for _, name in found]
    return "、".join(names[:3]) + ("ほか" if len(names) > 3 else "") if names else None


def read_fix(text, holder=False):
    """訂正報告書の本文から {of: 元の書類の提出日, text: 直した欄, gone: 取り下げか}。読めないものは入れない。"""
    text = clean(text) or ""
    head = re.search(r"【訂正(?:事項|内容|箇所)】", text)
    if not head:
        return {}
    reason, rest = text[:head.start()], text[head.end():]
    if holder and (m := re.search(r"訂正箇所", rest)):
        rest = rest[m.end():]
    table = HOLDER_PLACES if holder else PLACES
    listed = re.split(r"【訂正(?:箇所|内容)】", rest)
    parts = re.split(r"[(（]?訂正前[)）]?", rest)
    places = _places(listed[0] if len(listed) > 1 else parts[0], table)
    if not places or (len(listed) == 1 and not holder):
        # 直した欄の一覧が無い書類。「(訂正前)」のすぐ前の見出しと、引用の先頭にある見出しを、出てくる順に見る
        near = [listed[0][:1500] if len(listed) == 1 and len(parts) == 1 else parts[0][-150:]] + [p[-45:] for p in parts[1:]]
        seen = []
        for n, quote in enumerate(parts[1:]):
            heads = re.match(r"(?:[^【】]{0,20}【[^】]*】)*", quote)[0]
            last = heads[heads.rfind("【"):] if heads else ""
            seen += [near[n], last if _places(last, table) else heads or (quote[:70])]
        places = _places(" ／ ".join(seen or near), table)
    gone = bool(holder and re.search(r"取り?下げ", parts[0]))  # 訂正ではなく、前の書類を無かったことにする届け
    out = {"text": None if gone else places, "gone": gone}
    if m := (HOLDER_SUBMITTED if holder else SUBMITTED).search(parts[0] if holder else reason):
        out["of"] = f"{m[1]}-{int(m[2]):02}-{int(m[3]):02}"
    return {k: v for k, v in out.items() if v}
