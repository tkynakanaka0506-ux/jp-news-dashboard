#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""株ダッシュボードの更新が止まっていないかを見る(.github/workflows/timer.ymlが使う)。

株の更新は利用者のWindowsが行うため、電源が切れていると何も知らせずに止まる。
平日の夜9時を過ぎてもその日の更新が届かなければIssueを作り、GitHubからメールで知らせる。
(正午だと、夜にパソコンをつける日は毎回届いてしまうため、2026-12-28に利用者の希望で変更)
知らせるのは1回だけ。更新が戻ったら閉じる。

  python3 -m newssite.stock_watch <開いているお知らせの作成時刻> <test>  →  action=open/close/none を出力
"""
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
NOTICE_HOUR = 21
PAGE_URL = "https://tkynakanaka0506-ux.github.io/jp-stock-dashboard/"


def updated_at(html):
    """ページに書かれた更新時刻。読めなければ例外(「止まっている」とも「正常」とも決めつけない)。"""
    m = re.search(r"更新 (\d{4}/\d{1,2}/\d{1,2} \d{1,2}:\d{2}:\d{2})", html)
    if not m:
        raise ValueError("更新時刻が見つかりません")
    return datetime.strptime(m.group(1), "%Y/%m/%d %H:%M:%S").replace(tzinfo=JST)


def decide(now, updated, notice_created=None):
    """お知らせを open(作る) / close(閉じる) / none(何もしない)。"""
    now = now.astimezone(JST)
    if notice_created:
        return "close" if updated > notice_created else "none"
    day_off = now.weekday() >= 5 or (now.month, now.day) in {(12, 31), (1, 1), (1, 2), (1, 3)}
    # 深夜に届いた前の日の分を、今日の分と数えない(今日の更新は朝7時から)
    arrived = updated >= now.replace(hour=7, minute=0, second=0, microsecond=0)
    return "none" if day_off or now.hour < NOTICE_HOUR or arrived else "open"


def main():
    created = sys.argv[1] if len(sys.argv) > 1 else ""
    test = len(sys.argv) > 2 and sys.argv[2] == "true"
    try:
        with urllib.request.urlopen(f"{PAGE_URL}?t={int(datetime.now().timestamp())}", timeout=20) as res:
            updated = updated_at(res.read().decode("utf-8"))
        notice = datetime.fromisoformat(created.replace("Z", "+00:00")) if created else None
    except (OSError, ValueError) as e:
        print(f"::warning::株の更新時刻を確認できません(次の合図で見直します): {e}", file=sys.stderr)
        print("action=none")
        return
    action = "open" if test and not notice else decide(datetime.now(JST), updated, notice)
    print(f"[stock_watch] {action}: 株の最終更新は{updated:%Y-%m-%d %H:%M}", file=sys.stderr)
    print(f"action={action}\nupdated={updated:%-m月%-d日 %H:%M}")


if __name__ == "__main__":
    main()
