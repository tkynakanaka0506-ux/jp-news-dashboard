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
    return text if not text or len(text) <= limit else text[:limit].rstrip("、 ") + "…"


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
    ("監査法人の交代", r"監査公認会計士等の異動"),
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
    kind = kind or next((name for name, pattern in WORDS if re.search(pattern, reason or "")), None)
    writer = SUMMARIES.get(kind)
    text = (writer(body, reason) if writer else None) or shorten(reason)
    flag = "否決された議案あり" if kind == "総会の結果" and re.search(r"(?<!又は)(?<!または)(?<![・、/])否決", body + (reason or "")) else None
    return {"kind": kind or "その他", "text": cut(text, 100), "flag": flag}


def shorten(text, limit=90):
    """決まり文句(根拠の法律・略称の説明・開催日など)を除き、最初の文を短くする。"""
    if not text:
        return None
    text = re.sub(r"[。、]?\s*以下、?(?:総称して)?「[^」]*」と(?:いいます|いう|総称します|総称する)。?", "", text)
    text = re.sub(r"\((?:以下|注)[^()]*(?:\([^()]*\)[^()]*)*\)", "", text)
    text = re.sub(r"「?金融商品取引法」?第.*?(?:もの|こと|次第)で(?:あります|す)。?", "", text)
    text = re.sub(DATE + r"(?:付|開催)?の?(?:臨時|定例)?(?:当社)?(?:の)?取締役会(?:決議)?(?:において|に(?:て|おきまして))、?", "", text)
    text = re.sub(r"(?:当社|弊社)(?:は|が)、?\s*", "", text, count=1)
    text = re.sub(r"(?:いた|致)しま", "しま", text)
    text = re.sub(r"(?:について|ことを|旨を?)?決議しました(?:ので|ため|ことに伴い)?、?\s*$", "を決議しました。", text)
    text = re.sub(r"(?:ました|であります|ます)?(?:ので|ため)、?\s*$", lambda m: "ました。" if "ました" in m[0] else "。", text)
    text = re.sub(r"(?<=[るうくすつぬぶむ])を決議しました", "ことを決議しました", re.sub(r"ことを決議", "を決議", text))
    text = re.sub(r"^[\d\s.()]+(?=[^\d年月])", "", text).strip("、 。")
    first = re.sub(r"\(\s*\)|^本日、", "", text.split("。")[0])
    # 「〜するため、」のような前置きは、後ろに本題が残るときだけ省く
    rest = re.sub(r"^.{12,}?(?:ため|ことから|目的として|目的に|一環として)、", "", first)
    first = re.sub(r"当社(?:が|の|は、?)", "", rest if len(rest) >= 14 else first)
    first = re.sub(r"(?:見込み)であります$", "見込み", re.sub(r"(?:こと)となりました$", "ことになった", first))
    return cut(first, limit) if len(first) >= 8 else None


def _name(text, label):
    """「商号 : ○○」「② 名称 ○○」のような欄の中身。見出しの「商号、本店の…」は飛ばす。"""
    m = re.search(label + r"(?!、|及び|又は|,)\s*:?\s*(.{2,40}?)\s*\d?\s*(?:\(?\d\)|本店|本社|住所|所在地|代表者|資本|$)", text)
    return m[1].strip(" :、") if m else None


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
            parts.append(cut(name, 50) + end)
    rates = re.findall(r"異動前.{0,60}?(\d{1,3}\.\d+)\s*%.{0,12}?異動後.{0,60}?(\d{1,3}\.\d+)\s*%", body)
    if len(parts) == 1 and len(rates) == 1:
        parts[0] += f"({rates[0][0]}%→{rates[0][1]}%)"
    return "。".join(parts) or None


def _leader(body, reason):
    text = re.sub(r"氏名\s*\(生年月日\)|(?:新|旧)?役職名|異動年月日|所有(?:する)?株式?数", " ", body)
    parts, leaving = [], False
    pattern = r"(でなくなる者|退任する|退任)|(新たに代表[^ ]{0,6}(?:に|と)なる者|(?<!なく)なる者)|([^\s\d(),、。:]{1,8} ?[^\s\d(),、。:]{1,8}) ?\((?:19|20)\d\d年"
    for m in re.finditer(pattern, text):
        if m[1]:
            leaving = True
        elif m[2]:
            leaving = False
        else:
            parts.append(m[3].strip() + ("が代表を退任" if leaving else "が代表に就任"))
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
    value = r"(?:[\d,]+\s*個|-\s*個)?\s*([\d.]+(?=\s*%)|[-―—](?=\s*%?))"
    m = re.search(r"議決権に対する割合[^異]{0,8}異動前[^\d\-―—]{0,3}" + value + r"\s*%?\s*(?:\([^)]*\))?\s*異動後[^\d\-―—]{0,3}" + value, body)
    if not m:
        return f"{name}({what})の異動"
    before, after = [0 if not re.match(r"\d", v) else float(v) for v in m.groups()]
    if not before and after:
        return f"{name}が{what}になる(議決権{after:g}%)"
    if before and not after:
        return f"{name}が{what}でなくなる(議決権{before:g}%→0%)"
    return f"{name}({what})の議決権が{before:g}%→{after:g}%"


def yen(number_text, unit):
    """「24,910百万円」→「249億1,000万円」。書いてある金額の単位をそろえるだけ。"""
    value = round(float(number_text.replace(",", "")) * {"円": 1, "千円": 1e3, "百万円": 1e6, "億円": 1e8}[unit])
    if value < 10000:
        return f"{value:,}円"
    oku, man = divmod(value // 10000, 10000)
    return (f"{oku:,}億" if oku else "") + (f"{man:,}万" if man else "") + "円"


def _loan(body, reason):
    amount = re.search(r"元本の額(?!及び|並びに|、)\D{0,14}?([\d,.]+)\s*(百万円|億円|千円|円)", body)
    return f"元本{yen(*amount.groups())}の借り入れに、財務の条件が付いた" if amount else "財務の条件が付いた借り入れについての報告"


def _impact(body, reason):
    m = re.search(r"事象の内容\s*:?\s*(.+)", body)
    text = shorten(re.split(r"\s*(?:\(\d\)|\d\.)\s*当該事象の(?:連結)?損益", m[1])[0]) if m else None
    money = re.search(r"([一-龥ァ-ヶー]{2,18}(?:損失|利益|損|益))(?:\([^)]*\))?(?:として|は|を|が|:)?、?\s*(?:約\s*)?([\d,]+)\s*(百万円|千円|億円)", body)
    if money:
        text = f"{money[1]} {yen(money[2], money[3])}。{cut(text, 55) if text else ''}"
    return text


def _stock(body, reason):
    m = re.search(r"(第\s*\d+(?:-\d+)?\s*回(?:[ァ-ヶー・]+としての)?新株予約権)", body)
    n = re.search(r"普通株式\s*([\d,]{3,})\s*株", body)
    count = f"({n[1]}株)" if n else ""
    if m:
        return f"{m[1].replace(' ', '')}を発行" + count.replace("(", "(対象")
    return "譲渡制限付株式の割り当て" + count if "譲渡制限付株式" in (reason or "") + body else None


def _merge(body, reason):
    text = body[:40] + (reason or "")
    way = next((w for w in ("株式移転", "株式交換", "株式交付", "吸収合併", "新設合併", "合併", "会社分割", "吸収分割", "新設分割", "事業の譲渡", "事業譲渡", "事業の譲受") if w in text), None)
    name = _name(body, "商号")
    return f"{way}。相手は{name}" + ("など" if len(re.findall("商号(?!、)", body)) > 1 else "") if way and name else None


def _audit(body, reason):
    new = re.search(r"(?:選任|就任)する監査公認会計士等の(?:名称|氏名又は名称)\s*(.{3,40}?)\s*(?:\(?\d\)?\s*)?(?:退任する|\()", body)
    old = re.search(r"退任する監査公認会計士等の(?:名称|氏名又は名称)\s*(.{3,40}?)\s*(?:\(\d\)|(?:\d\s*)?(?:選任|就任)する|$)", body)
    return f"{old[1]}から{new[1]}へ" if new and old else None


def _credit(body, reason):
    name = _name(body, "名称")
    return f"{name}への債権に、取り立て不能・遅延のおそれ" if name else None


SUMMARIES = {"総会の結果": _meeting, "主要株主の異動": _major, "代表者の交代": _leader, "会社の買収": _target("を子会社にする"),
             "親会社・子会社の異動": _group, "借り入れの条件": _loan, "業績への影響": _impact, "株式・新株予約権": _stock,
             "合併・再編": _merge, "監査法人の交代": _audit, "債権の取り立て不能": _credit}
