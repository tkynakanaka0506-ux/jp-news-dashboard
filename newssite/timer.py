#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""外部タイマーの合図を受けて、今ニュースの更新が必要かを決める(.github/workflows/timer.ymlが使う)。

GitHub Actionsのscheduleは予定の約2割しか動かないため、外部タイマーから30分おきに合図を送る。
合図は一定のまま、間隔の判断はここに置く。jp-stock-dashboardのnews_watchdog.mjsと同じ基準。

  python3 -m newssite.timer <最新の実行の状態>   →  run=true/false と mode=... を出力
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
STATUS_FILE = Path(__file__).resolve().parent.parent / "status.json"


def plan(now):
    """(更新から何分たったら動かすか, 実行モード)。祝日は平日と同じに扱う(更新が多い側に倒れるだけ)。"""
    now = now.astimezone(JST)
    closed = now.weekday() >= 5 or (now.month, now.day) in {(12, 31), (1, 1), (1, 2), (1, 3)}
    if not closed and 8 * 60 <= now.hour * 60 + now.minute <= 15 * 60 + 45:
        return 25, "morning"
    return 110, "evening"


def decide(now, generated_at, latest_run_status):
    """(動かすか, モード, 理由)。更新時刻が読めないときは、止まっているとみなして動かす。"""
    limit, mode = plan(now)
    if latest_run_status and latest_run_status != "completed":
        return False, mode, f"更新が動いています({latest_run_status})"
    try:
        age = int((now - datetime.fromisoformat(generated_at)).total_seconds() // 60)
    except (TypeError, ValueError):
        return True, mode, "前回の更新時刻を読めません"
    return age >= limit, mode, f"前回の更新から{age}分(基準{limit}分)"


def main():
    try:
        generated_at = json.loads(STATUS_FILE.read_text(encoding="utf-8")).get("generated_at")
    except (OSError, ValueError, AttributeError):
        generated_at = None
    run, mode, reason = decide(datetime.now(JST), generated_at, sys.argv[1] if len(sys.argv) > 1 else "")
    print(f"[timer] {'更新します' if run else '見送ります'}: {reason}", file=sys.stderr)
    print(f"run={'true' if run else 'false'}\nmode={mode}")


if __name__ == "__main__":
    main()
