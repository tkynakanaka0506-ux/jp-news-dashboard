#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""取り込んだ書類を、消さずに日ごとのファイルへ残す(disclosure/archive/年-月/年-月-日.jsonl、1行1件)。

画面用のradar/data.jsonは直近の分だけを持つ。こちらは推移を見せる機能のための材料で、画面はまだ読まない。
一覧を取り終えた日だけを、内容が変わったときだけ書く。毎時間同じファイルを書き直して履歴を太らせないため。
"""
import json
from pathlib import Path

from newssite import statefile

FOLDER = Path(__file__).resolve().parent / "archive"


def load(path):
    """{書類番号: 1件}。壊れた行があれば、空とみなして上書きせずに止める。"""
    if not path.exists():
        return {}
    try:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        return {r["id"]: r for r in rows}
    except (ValueError, KeyError, TypeError) as e:
        raise statefile.StateFileError(f"{path.name} が壊れています({e})。上書きせずに中止します。") from e


def save(items, days, folder=FOLDER):
    """daysの分を保存し、書き換えたファイルの数を返す。前に保存した書類は、itemsに無くても残す。"""
    by_day = {}
    for item in items:
        by_day.setdefault((item.get("at") or "")[:10], {})[item["id"]] = {k: v for k, v in item.items() if k != "tries"}
    written = 0
    for day in days:
        path = Path(folder) / day[:7] / f"{day}.jsonl"
        old = load(path)
        merged = {**old, **by_day.get(day, {})}
        if merged != old:
            rows = sorted(merged.values(), key=lambda i: (i["at"], i["id"]))
            statefile.write_text(path, "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows))
            written += 1
    return written
