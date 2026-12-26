#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""今回の更新がうまくいったかを、取得結果にもとづいて判定する。

ニュースの判定(重要度・銘柄)には関与しない。status.jsonと画面の表示、
dev.py monitor が使う。

status:
  updated      取得できた
  partial      取得できたが、情報源の一部が失敗した(載っていないニュースがありうる)
  no_news      すべての情報源を確認したうえで、該当するニュースが無かった
  unavailable  取得できなかった
level: ok(正常) / warn(注意) / bad(異常)
"""
import os

WARN_RATE = 0.2
BAD_RATE = 0.5


def summarize_feeds(health):
    """rss.collect()が記録したフィードごとの成否を集計する。"""
    if not health:
        return None

    def count(kind, failed_only=False):
        return sum(1 for h in health if h["kind"] == kind and not (failed_only and h["ok"]))

    return {
        "total": len(health),
        "failed": sum(1 for h in health if not h["ok"]),
        "news_total": count("news"),
        "news_failed": count("news", True),
        "official_total": count("official"),
        "official_failed": count("official", True),
        "failed_sources": [
            {"name": h["name"], "kind": h["kind"], "error": h["error"]} for h in health if not h["ok"]
        ],
    }


def _rate(failed, total):
    return failed / total if total else 0.0


def judge(news_count, health):
    """(status, level, 画面に出す説明) を返す。

    healthがNone(サンプル生成など、取得していない場合)は失敗とみなさない。
    一部の省庁は恒常的に失敗しているため、少数の失敗は警告にせず説明文で示す。
    """
    failed = health["failed"] if health else 0
    total = health["total"] if health else 0
    if news_count == 0:
        if health and failed == 0:
            return "no_news", "warn", "すべての情報源を確認しましたが、該当するニュースはありませんでした。"
        return "unavailable", "bad", "ニュースを取得できませんでした。"

    news_rate = _rate(health["news_failed"], health["news_total"]) if health else 0.0
    rate = max(news_rate, _rate(failed, total))
    if rate >= WARN_RATE:
        return (
            "partial", "bad" if rate >= BAD_RATE else "warn",
            f"情報源{total}件のうち{failed}件を取得できませんでした。"
            "載っていない重要ニュースがある可能性があります。",
        )
    if health and _rate(health["official_failed"], health["official_total"]) >= BAD_RATE:
        return "partial", "warn", f"省庁など一次情報{health['official_failed']}件を取得できませんでした。"
    message = f"{news_count}件のニュースを取得しました。"
    if failed:
        message += f"情報源{total}件のうち{failed}件は取得できませんでした。"
    return "updated", "ok", message


def build_status(data, previous, duration_sec):
    """status.jsonの中身。news.jsonと違い、監視に必要な項目だけを小さく持つ。

    ジョブ自体が失敗した回は公開に至らないため、ここには数えられない。
    その場合はgenerated_atが古いままになるので、画面と監視は経過時間で気づく。
    """
    level = data.get("level", "ok")
    good = level != "bad"
    now = data["generated_iso"]
    return {
        "schema_version": 1,
        "generated_at": now,
        "status": data["status"],
        "level": level,
        "status_message": data["status_message"],
        "last_good_at": now if good else previous.get("last_good_at"),
        "consecutive_failures": 0 if good else int(previous.get("consecutive_failures") or 0) + 1,
        "news_count": data["counts"]["news"],
        "fetch_health": data.get("fetch_health"),
        "market_status": data.get("market_status"),
        "llm_status": data.get("llm_status"),
        "duration_sec": round(duration_sec, 1),
        "trigger": os.environ.get("GITHUB_EVENT_NAME") or "local",
        "run_number": os.environ.get("GITHUB_RUN_NUMBER"),
    }
