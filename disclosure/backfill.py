#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""過去1年分の大株主の書類を、disclosure/archive に足す(.github/workflows/backfill.yml が使う)。

新しい日から古い日へ、1日ずつ進む。途中で止まっても、もう一度動かせば続きから始まる。
- 読み終えた日は archive/backfill.json に残す。日の途中で止まっても、読めた書類は残して読み直さない
- 問い合わせは1件ずつ、いつもの更新と同じ間隔。失敗したら間を空けてやり直し、続けて失敗したら10分休む
- 20分ごとにmainへ保存する。画面用の radar/ には触らないので、1時間ごとの更新とぶつからない

  python3 -m disclosure.backfill [--minutes 330] [--only 2026-06-15,2025-12-29(試すだけ。保存を送らない)]
"""
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from disclosure import archive, edinet
from disclosure.build import GAP, JST, KEEP_DAYS
from newssite import statefile

DAYS = 365
WAITS = (5, 30, 120)      # 1件の失敗を、間を空けてやり直す秒数
GIVE_UP = 3               # 続けてこの数の書類が失敗したら休む。同じ書類がこの回数失敗したら後回しにする
REST = 600                # 休む秒数
MAX_RESTS = 12            # 1件も読めないまま休んだ回数の上限(約2時間)
SAVE_EVERY = 20 * 60
ROOT = Path(__file__).resolve().parent.parent


class Trouble(RuntimeError):
    """EDINETから続けて取得できない。休んでから、同じ所をやり直す。"""


def load_state(today, folder=archive.FOLDER):
    """始めと終わりの日は最初に決めて変えない。日付が変わっても範囲がずれないようにするため。"""
    state = statefile.load_json(Path(folder) / "backfill.json", {})
    return state or {"from": (today - timedelta(days=DAYS)).isoformat(),
                     "to": (today - timedelta(days=KEEP_DAYS)).isoformat(), "done": [], "bad": {}}


def save_state(state, folder=archive.FOLDER):
    statefile.save_json(Path(folder) / "backfill.json", {**state, "done": sorted(state["done"])}, separators=(",", ":"))


def pending(state):
    first, day = date.fromisoformat(state["from"]), date.fromisoformat(state["to"])
    while day >= first:
        if day.isoformat() not in state["done"]:
            yield day.isoformat()
        day -= timedelta(days=1)


def persist(work, sleep):
    """失敗したら間を空けてやり直す。それでもだめなら、最後の失敗を返す。"""
    for wait in (*WAITS, None):
        sleep(GAP)
        try:
            return work(), None
        except Exception as e:  # 1件の変わった書類で、5時間の取り込み全体を止めない
            if wait is None or not isinstance(e, edinet.EdinetError):
                return None, e
            sleep(wait)


def read(item, key, api, sleep):
    rows = api.fetch_rows(item["id"], key)
    text = None
    if item["fixed"]:
        sleep(GAP)
        text = api.fetch_text(item["id"], key)
    edinet.fill(item, rows)
    if item["fixed"]:
        edinet.note_fix(item, rows, text, {})
    return True


def one_day(day, state, key, api=edinet, sleep=time.sleep, folder=archive.FOLDER, last=False):
    """1日分を読んで残し、新しく読めた数を返す。続けて失敗したら、読めた分を残してTroubleにする。"""
    docs, error = persist(lambda: api.list_documents(day, key), sleep)
    if error:
        raise Trouble(f"{day}の一覧: {error}")
    old = archive.load(Path(folder) / day[:7] / f"{day}.jsonl")
    items, count, streak = [], 0, 0
    try:
        for item in filter(None, map(edinet.to_item, docs)):
            have, tried = old.get(item["id"]), state["bad"].get(item["id"], 0)
            if item["cat"] != edinet.HOLDERS or have and have["state"] != "error" and have.get("v") == item["v"]:
                continue
            if item["state"] == "wait" and (tried < GIVE_UP or last):
                _, error = persist(lambda: read(item, key, api, sleep), sleep)
                if error:
                    state["bad"][item["id"]] = tried + 1
                    print(f"::warning::{item['id']} を読めません: {type(error).__name__} {error}")
                    streak += 1
                    if streak >= GIVE_UP:
                        raise Trouble(f"{day}の書類: {error}")
                    if have and have["detail"]:
                        continue  # 前に読めた値を、失敗で消さない
                    item.update(state="error", detail={})
                else:
                    state["bad"].pop(item["id"], None)
                    count, streak = count + 1, 0
            elif item["state"] == "wait":
                item["state"] = "error"
            items.append(item)
    finally:
        archive.save(items, [day], folder)
    return count


def link_fixes(folder=archive.FOLDER):
    """訂正の「いつの書類か」を、書類の番号から埋める。新しい日から読むため、訂正を読んだ時点では元の書類がまだ無い。"""
    days = {p: archive.load(p) for p in sorted(Path(folder).glob("*/*.jsonl"))}
    at = {i["id"]: i["at"][:10] for rows in days.values() for i in rows.values()}
    for path, rows in days.items():
        changed = []
        for item in rows.values():
            fix = item.get("fix") or {}
            if not fix.get("of") and at.get(fix.get("id"), "9999") <= item["at"][:10]:
                fix["of"] = at[fix["id"]]
                changed.append(item)
        archive.save(changed, [path.stem] if changed else [], folder)


def publish(root=ROOT, sleep=time.sleep):
    """読めた分をmainへ送る。ほかの更新と重なったら積み直す。"""
    def git(*args, check=True):
        return subprocess.run(["git", *args], cwd=root, check=check, capture_output=True, text=True)
    git("add", "disclosure/archive")
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        return False
    git("commit", "-m", "Add past disclosures")
    for n in range(1, 6):
        if git("push", "origin", "HEAD:main", check=False).returncode == 0:
            return True
        git("pull", "--rebase", "origin", "main")
        sleep(n * 3)
    raise RuntimeError("mainへ保存できません。もう一度動かすと、前に保存した所から続きます")


def run(state, key, minutes, api=edinet, sleep=time.sleep, clock=time.monotonic, folder=archive.FOLDER, save=publish):
    """時間が来るまで進める。全部終わればTrue、続きがあればFalse。2時間休んでも読めなければTroubleのまま止める。"""
    end, saved, rests, total = clock() + minutes * 60, clock(), 0, 0

    def keep():
        save_state(state, folder)
        save()

    def attempt(day):
        """成功するまで同じ日をやり直す。時間切れならFalse。"""
        nonlocal rests, total, saved
        while clock() < end:
            try:
                count = one_day(day, state, key, api, sleep, folder)
                total, rests = total + count, 0
                print(f"[backfill] {day} {count}件 (この回の合計{total}件)", flush=True)
                return True
            except Trouble as e:
                rests += 1
                print(f"::warning::{e}。{REST // 60}分休みます({rests}回目)", flush=True)
                keep()
                saved = clock()
                if rests >= MAX_RESTS:
                    raise
                sleep(REST)
        return False

    for day in list(pending(state)):
        if not attempt(day):
            keep()
            return False
        state["done"].append(day)
        if clock() - saved > SAVE_EVERY:
            keep()
            saved = clock()
    # 後回しにした書類を、最後にもう1度だけ読む
    if state["bad"] and not state.get("retried"):
        state["retried"] = True
        for path in sorted(Path(folder).glob("*/*.jsonl")):
            if any(i["id"] in state["bad"] for i in archive.load(path).values()):
                try:
                    one_day(path.stem, state, key, api, sleep, folder, last=True)
                except Trouble as e:
                    print(f"::warning::{e}")
    link_fixes(folder)
    keep()
    return True


def option(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    key = os.environ.get("EDINET_API_KEY", "").strip()
    if not key:
        print("::error::EDINET_API_KEY がありません", file=sys.stderr)
        return 1
    state = load_state(datetime.now(JST).date())
    only = option("--only")
    if only:
        for day in only.split(","):
            print(f"[backfill] 試し {day}: {one_day(day, state, key)}件")
        return 0
    try:
        finished = run(state, key, float(option("--minutes", 330)))
    except Trouble as e:
        print(f"::error::EDINETから読めない状態が続いたため止めました。もう一度動かすと続きから始まります。{e}", file=sys.stderr)
        return 1
    print(f"[backfill] {'完了' if finished else '時間切れ。続きは次の回'} 残り{len(list(pending(state)))}日、読めなかった書類{len(state['bad'])}件")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"finished={'true' if finished else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
