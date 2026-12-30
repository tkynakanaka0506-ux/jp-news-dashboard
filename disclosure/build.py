#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""開示レーダーのデータ(radar/data.json)を更新する。画面(radar/index.html)はこれを読むだけ。

  python3 -m disclosure.build            # EDINETから取得して更新(EDINET_API_KEYが必要)
  python3 -m disclosure.build --due      # 今更新が必要かを run=true/false で出す(timer.ymlが使う)
"""
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from disclosure import archive, edinet, feeds, history
from newssite import statefile

JST = timezone(timedelta(hours=9))
DATA_FILE = Path(__file__).resolve().parent.parent / "radar" / "data.json"
LOSS_LIMIT = .1         # 前回読めた項目が、これを超えて消えたら公開しない
KEEP_DAYS = 14          # 画面に残す日数
KEEP_BUYBACKS = 35      # 自社株買いの報告は月に1回(翌月15日まで)なので、長めに残す
DETAILS_PER_RUN = 600   # 1回に中身を読む書類の数。残りは次の回に回す
MAX_TRIES = 3
GAP = 0.3               # EDINETへの問い合わせの間隔(秒)
OPENS, CLOSES = 9 * 60 + 20, 18 * 60 + 10  # 更新する時間帯(0時からの分)


def at_minute(now, minutes):
    return now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=minutes)


def keep_days(cat):
    return KEEP_BUYBACKS if cat == edinet.BUYBACKS else KEEP_DAYS


def due(now, generated_at):
    """平日9:20〜18:10に、前回から50分以上たっていれば更新する。"""
    now = now.astimezone(JST)
    if now.weekday() >= 5 or not OPENS <= now.hour * 60 + now.minute <= CLOSES:
        return False
    try:
        return now - datetime.fromisoformat(generated_at) >= timedelta(minutes=50)
    except (TypeError, ValueError):
        return True


def correction(api, item, key, sleep):
    """訂正書類の本文。何度か取れなければ、数字だけでも出す(直した箇所は空のまま)。"""
    sleep(GAP)
    try:
        return api.fetch_text(item["id"], key)
    except edinet.EdinetError:
        if item.get("tries", 0) + 1 < MAX_TRIES:
            raise
        return ""


def update(state, key, now, api=edinet, sleep=time.sleep, limit=DETAILS_PER_RUN):
    """前回の内容に新しい提出を足す。取得できなかった日は前回の分を残し、errorsに載せる。"""
    today = now.astimezone(JST).date()
    days = [(today - timedelta(days=n)).isoformat() for n in range(KEEP_BUYBACKS)]

    def shown(item):
        return (item.get("at") or "")[:10] in days[:keep_days(item["cat"])]

    items = {i["id"]: edinet.refresh(i) for i in state.get("items", []) if shown(i)}
    done = {d for d in state.get("done", []) if d in days}  # 日付が変わってから取り終えた日
    done -= {i["at"][:10] for i in items.values() if "by" not in i}  # 提出者の番号を持つ前に取り込んだ日は、一覧を取り直す
    errors = []

    for day in days:
        if day in done:
            continue
        try:
            docs = api.list_documents(day, key)
        except edinet.EdinetError as e:
            errors.append(f"{day}の一覧: {e}")
            continue
        for doc in docs:
            item = edinet.to_item(doc)
            if item is None:
                items.pop(doc.get("docID"), None)  # 取り下げられた書類
            elif item["id"] in items:
                items[item["id"]]["by"] = item["by"]
            elif shown(item):
                items[item["id"]] = item
        if day != days[0]:
            done.add(day)
        sleep(GAP)

    ordered = sorted(items.values(), key=lambda i: (i.get("at") or "", i["id"]), reverse=True)
    failures = 0
    for item in [i for i in ordered if i["state"] == "wait"][:limit]:
        try:
            rows = api.fetch_rows(item["id"], key)
            text = correction(api, item, key, sleep) if item["fixed"] else None
            edinet.fill(item, rows)
            if item["fixed"]:
                edinet.note_fix(item, rows, text, {i["id"]: i["at"] for i in ordered})
            item.pop("tries", None)
            failures = 0
        except edinet.EdinetError as e:
            failures += 1
            item["tries"] = item.get("tries", 0) + 1
            if item["tries"] >= MAX_TRIES:
                item["state"] = "error"
            if failures >= 5:
                errors.append(f"書類の中身: {e}")
                break
        sleep(GAP)

    stamp = now.astimezone(JST).isoformat(timespec="seconds")
    return {
        "generated_at": stamp,
        # 一覧を取れた最後の時刻。失敗が続くと、generated_atだけが新しくなって気づけないため分ける
        "fetched_at": state.get("fetched_at") if any(days[0] in e for e in errors)
        else stamp,
        # 一覧も中身も失敗なく取れた最後の時刻。停止のお知らせ(watch.py)が使う
        "ok_at": state.get("ok_at") if errors else stamp,
        "errors": errors, "done": sorted(done), "items": ordered,
    }


def losses(before, after):
    """前回は読めていたのに、今回まとめて消えたもの。読み方の直しで、別の書類の数字を壊したときに気づくため。"""
    now, found = {i["id"]: i for i in after["items"]}, []
    today = datetime.fromisoformat(after["generated_at"]).date()
    for cat in edinet.READING:
        first = (today - timedelta(days=keep_days(cat) - 1)).isoformat()
        old = [i for i in before.get("items", []) if i["cat"] == cat and i["state"] == "ok" and i["at"][:10] >= first]
        checks = {"書類": ([i["id"] for i in old], lambda i: i in now)}
        for name in sorted({k for i in old for k in i["detail"]}):
            checks[name] = ([i["id"] for i in old if i["detail"].get(name) and i["id"] in now], lambda i, n=name: now[i]["detail"].get(n))
        for name, (had, still) in checks.items():
            gone = [i for i in had if not still(i)]
            if len(gone) > max(3, len(had) * LOSS_LIMIT):
                found.append(f"{cat}の{name}が{len(had)}件中{len(gone)}件で消えた(例 {'、'.join(gone[:3])})")
    return found


def main():
    now = datetime.now(JST)
    state = statefile.load_json(DATA_FILE, {})
    if "--due" in sys.argv:
        print(f"run={'true' if due(now, state.get('generated_at')) else 'false'}")
        return 0
    key = os.environ.get("EDINET_API_KEY", "").strip()
    if not key:
        print("::error::EDINET_API_KEY がありません", file=sys.stderr)
        return 1
    result = update(state, key, now, limit=int(os.environ.get("RADAR_LIMIT") or DETAILS_PER_RUN))
    lost = losses(statefile.load_json(DATA_FILE, {}), result)  # stateはupdateが書き換えるので、読み直して比べる
    if lost and os.environ.get("RADAR_ACCEPT") != "true":
        for text in lost:
            print(f"::error::公開を止めました。{text}", file=sys.stderr)
        return 1
    statefile.save_json(DATA_FILE, result, separators=(",", ":"))
    saved = archive.save(result["items"], result["done"])
    collected = history.collect(result["items"])
    print(f"[radar] 蓄積: {saved}日分を保存、会社別の履歴: {history.build(result['items'], collected=collected)}社分を更新、"
          f"RSS: {feeds.build(result['items'], collected[0])}本を更新")
    for e in result["errors"]:
        print(f"::warning::{e}")
    for cat in (edinet.HOLDERS, edinet.BUYBACKS, edinet.EVENTS, edinet.RESULTS):
        rows = [i for i in result["items"] if i["cat"] == cat]
        states = {s: sum(i["state"] == s for i in rows) for s in ("ok", "wait", "none", "error")}
        print(f"[radar] {cat}: {len(rows)}件 {states}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
