#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""news.json から index.html(重要ニュース × 影響銘柄サイト)を生成する。

外部ライブラリもビルド工程も使わない素のHTML/CSS/JSを吐くだけなので、
デザインを変えたいときは下の CSS / テンプレート文字列を直接編集すればよい。
"""
import html
import json
import re
from datetime import datetime
from pathlib import Path

from . import statefile
from .config import JST

YAHOO_QUOTE = "https://finance.yahoo.co.jp/quote/{code}.T"

DIRECTION_CLASS = {"positive": "up", "negative": "down", "watch": "flat"}
DIRECTION_MARK = {"positive": "▲", "negative": "▼", "watch": "●"}
ORIGIN_CLASS = {"direct": "origin-direct", "llm": "origin-llm", "rule": "origin-rule"}


def esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def plain(label):
    """データ側のラベル先頭に付く絵文字を外す(画面では文字と光だけで示す)。"""
    return re.sub(r"^[^\w(「]+", "", label or "")


def lamp_html(importance):
    """重要度を、点いている段の数で示す。"""
    n = max(1, min(5, int(importance or 1)))
    return f'<span class="lamp" data-n="{n}" aria-hidden="true">{"<i></i>" * 5}</span>'


def stars(n):
    n = max(1, min(5, int(n or 1)))
    return "★" * n + "☆" * (5 - n)


def fmt_change(value):
    if value is None:
        return "", "flat"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "", "flat"
    cls = "up" if v > 0 else ("down" if v < 0 else "flat")
    return f"{v:+.2f}%", cls


def _relative(published_at, now):
    if not published_at:
        return ""
    try:
        dt = datetime.strptime(published_at, "%Y-%m-%d %H:%M").replace(tzinfo=JST)
    except ValueError:
        return esc(published_at)
    minutes = int((now - dt).total_seconds() // 60)
    if minutes < 1:
        return "たった今"
    if minutes < 60:
        return f"{minutes}分前"
    if minutes < 24 * 60:
        return f"{minutes // 60}時間前"
    return f"{minutes // (60 * 24)}日前"


LEVEL_LABEL = {"ok": "正常", "warn": "注意", "bad": "異常"}


def status_bar_html(data):
    """更新が正常かを示す帯(PC版・モバイル版で共通)。

    取得の成否は生成時に確定するが、更新が止まっているかどうかは生成側では
    分からない(止まると生成されないため)。data-generatedを閲覧時の時刻と
    比べ、FRESHNESS_JSが表示を書き換える。
    """
    if data.get("status") == "sample":
        return ""
    level = data.get("level", "ok")
    failed = (data.get("fetch_health") or {}).get("failed_sources", [])
    details = ""
    if failed:
        rows = "".join(f'<li>{esc(f["name"])}<span>{esc(f["error"])}</span></li>' for f in failed)
        details = (f'<details class="sb-more"><summary>取得できなかった情報源({len(failed)}件)</summary>'
                   f"<ul>{rows}</ul></details>")
    # 正常なときは低く保つ(失敗した情報源は下の一覧で開示する)
    message = "" if level == "ok" else f'<div class="sb-fetch">{esc(data.get("status_message", ""))}</div>'
    return f"""
  <div class="status-bar" data-generated="{esc(data.get('generated_iso', ''))}" data-fetch-level="{esc(level)}" data-level="{esc(level)}">
    <div class="sb-line"><span class="sb-label">{esc(LEVEL_LABEL.get(level, level))}</span>
      <span class="sb-fresh">最終更新 {esc(data.get('generated_at', ''))}</span></div>
    {message}
    {details}
  </div>"""


def empty_news_text(data):
    """ニュースが0件のときの説明。「無かった」と「取得できなかった」を区別する。"""
    if data.get("status") == "no_news":
        return "すべての情報源を確認しましたが、該当するニュースはありませんでした。"
    return ("今回はニュースを取得できませんでした。"
            "古い情報で判断してしまわないよう、前回取得した内容は表示していません。<br>"
            "次回の自動更新をお待ちください。")


def market_bar_html(market, market_status=None):
    if not market:
        if market_status == "unavailable":
            return ('<div class="market-bar"><span class="market-missing">'
                    '日経平均・ドル円などの市況は取得できませんでした</span></div>')
        return ""
    cells = []
    for m in market:
        text, cls = fmt_change(m.get("change_pct"))
        cells.append(
            f'<div class="ticker"><span class="ticker-label">{esc(m["label"])}</span>'
            f'<span class="ticker-value">{esc(m["value"])}</span>'
            f'<span class="ticker-change {cls}">{esc(text)}</span></div>'
        )
    return f'<div class="market-bar">{"".join(cells)}</div>'


def impact_chip_html(imp):
    cls = DIRECTION_CLASS.get(imp["direction"], "flat")
    mark = DIRECTION_MARK.get(imp["direction"], "●")
    return f"""
        <div class="chip {cls}" data-code="{esc(imp['code'])}">
          <button class="chip-head" type="button" data-filter-code="{esc(imp['code'])}" title="この銘柄に関係するニュースだけ表示">
            <span class="chip-mark">{mark}</span>
            <span class="chip-name">{esc(imp['name'])}</span>
            <span class="chip-code">{esc(imp['code'])}</span>
          </button>
          <button class="fav-star" type="button" data-fav-code="{esc(imp['code'])}"
                  title="お気に入り登録/解除" aria-label="{esc(imp['name'])}をお気に入りに登録/解除">☆</button>
        </div>"""


def impact_reason_html(imp):
    """影響銘柄1件の根拠。スコア類は表示専用で、銘柄判定には使っていない。"""
    origin = {"direct": "当事者", "llm": "AI補強", "rule": imp.get("theme", "")}.get(imp.get("origin"), "")
    tags = [(f'影響{imp.get("strength", "中")}', ""), (origin, "")]
    if imp.get("beneficiary_tier"):
        tags.append((imp["beneficiary_tier_label"], ""))
    if imp.get("revenue_horizon"):
        tags.append((imp["revenue_horizon_label"], "業績に出るまでの時期の目安"))
    if imp.get("policy_to_earnings_stage"):
        tags.append((imp["policy_to_earnings_stage"],
                     "政策発表→予算確保→受注→設備投資→売上→利益のどこまで来ていそうか"
                     "(政策の確度×業績到達時期の見積もりから推定。表示専用)"))
    if imp.get("policy_impact_score") is not None:
        tags.append((f'政策インパクト {imp["policy_impact_score"]}',
                     "政策実現度×受益距離×時間軸×感応度の合成スコア(表示専用、銘柄判定には使っていません)"))
    if imp.get("ai_capex_impact_score") is not None:
        tags.append((f'AI投資インパクト {imp["ai_capex_impact_score"]}',
                     "巨大テックのAI設備投資サイクルが強さの拠り所(政府政策ではなく企業投資が起点。表示専用)"))
    tags_html = "".join(f'<span title="{esc(tip)}">{esc(plain(text))}</span>' for text, tip in tags if text)
    return f"""
          <li><b>{esc(imp['name'])}</b>
            <span>{esc(imp.get('reason', ''))}<span class="tags">{tags_html}</span></span>
            <a href="{esc(YAHOO_QUOTE.format(code=imp['code']))}" target="_blank" rel="noopener">株価を見る</a></li>"""


def emergence_badge_html(obj):
    """[萌芽シグナル] news_card_html/cluster_htmlで共通のバッジ・ツール
    チップを組み立てる(判定はtheme_trends.py側の1箇所のみ、ここは表示
    のみ)。時間軸(初検知日・直近7/30/90日件数)・独立性(独立イベント数・
    情報源数)・情報源の種類(政府/企業/研究機関/国際機関/海外/メディア)・
    国際的な広がり(地域)・成長の経過(milestones)を、単一のスコアに
    合成せず、事実として並べて開示する(ブラックボックス化しない)。
    """
    # emergence_window_countsはtheme_trends.py内では整数キーだが、
    # news.jsonを経由すると(--render-onlyでの再読み込み時など)JSONの
    # 制約で文字列キーになる。どちらの経路でも壊れないよう両対応する。
    windows = obj.get("emergence_window_counts", {}) or {}

    def _window_count(d):
        return windows.get(d, windows.get(str(d)))

    lines = []
    first_seen = obj.get("emergence_first_seen")
    if first_seen:
        lines.append(f"初検知: {first_seen}")
    lines.append(
        f'独立イベント: {obj.get("emergence_event_count", 0)}件'
        f'(情報源{obj.get("emergence_source_count", 0)}件)'
    )
    window_text = " / ".join(
        f"{d}日:{_window_count(d)}件" for d in (7, 30, 90) if _window_count(d) is not None
    )
    if window_text:
        lines.append(f"直近 {window_text}")
    breakdown = obj.get("emergence_actor_type_breakdown", [])
    if breakdown:
        lines.append("情報源の種類: " + "、".join(f'{b["label"]}{b["count"]}' for b in breakdown))
    regions = obj.get("emergence_regions", [])
    if regions:
        lines.append("地域: " + "、".join(regions))
    milestones = obj.get("emergence_milestones", [])
    if milestones:
        lines.append("成長の経過: " + " → ".join(f'{m["date"]} {m["actor_type_label"]}' for m in milestones))
    lines.append("検出シグナル: " + "、".join(obj.get("emergence_signal_labels", [])))
    # 診断(2026-09-20ユーザー要望): 「なぜ0件/次の段階に届いていないのか」
    # を、判定条件(定数)そのものは変えずに開示する。missingが空(=既に
    # その時点で到達しうる最高段階に達している)場合は表示しない。
    diagnosis = obj.get("emergence_diagnosis") or {}
    missing = diagnosis.get("missing") or []
    if missing:
        lines.append(
            f'診断: 独立情報源 {diagnosis.get("source_count", 0)}/{diagnosis.get("required_sources", "?")}、'
            f'シグナル種別 {diagnosis.get("signal_count", 0)}/{diagnosis.get("required_signals", "?")}'
            f'({diagnosis.get("target_stage_label", "")}まで) → ' + "、".join(missing)
        )
    lines.append("将来重要になると予言するものではなく、観測できた事実を示すだけです")
    title = esc("\n".join(lines))
    stage = obj.get("emergence_stage")
    stage_label = plain(obj.get("emergence_stage_label")) or "観測中"
    return (
        f'<span class="emergence-badge" data-stage="{esc(stage or "watching")}" title="{title}">'
        f'{esc(stage_label)}</span>'
    )


def _short_date(iso_date):
    try:
        dt = datetime.strptime(iso_date, "%Y-%m-%d")
        return f"{dt.month}/{dt.day}"
    except (ValueError, TypeError):
        return iso_date or ""


def emergence_growth_html(obj):
    """[新興テーマの成長速度] (2026-09-20ユーザー要望)「初検知後、その
    テーマがどう育ってきたか」を、milestones(各情報源種別を最初に観測
    した日)の時系列として開示する。emergence_badge_html同様、単一の
    「成長スコア」や「将来有望度」には合成せず、観測できた生の件数
    (情報源の種類・地域・7/30/90日件数・直近何日で何種類増えたか)を
    並べるだけに留める(原則7参照)。milestonesが1件も無いテーマ(まだ
    どの情報源種別も観測されていない)では何も出さない。
    """
    milestones = obj.get("emergence_milestones") or []
    if not milestones:
        return ""
    windows = obj.get("emergence_window_counts", {}) or {}

    def _window_count(d):
        return windows.get(d, windows.get(str(d)))

    timeline_items = "".join(
        f'<li><span class="growth-date">{esc(_short_date(m["date"]))}</span>'
        f'<span class="growth-actor">{esc(m["actor_type_label"])}</span></li>'
        for m in milestones
    )
    window_text = " / ".join(
        f"{d}日:{_window_count(d)}件" for d in (7, 30, 90) if _window_count(d) is not None
    )
    regions = obj.get("emergence_regions") or []
    region_text = f"（{'、'.join(regions)}）" if regions else ""
    growth = obj.get("emergence_growth") or {}
    recent_note = ""
    if growth.get("recent_new_actor_types"):
        recent_note = (
            f'<p class="growth-recent">直近{esc(growth.get("window_days"))}日で情報源の種類が'
            f'{esc(growth["recent_new_actor_types"])}種類増えました'
            f'(全{esc(growth.get("total_actor_types", 0))}種類中。観測できた事実のみで、将来の重要度を示すものではありません)</p>'
        )
    return f"""
      <details class="emergence-growth">
        <summary>成長の経過を見る</summary>
        <p class="growth-first-seen">初検知: {esc(obj.get("emergence_first_seen", ""))}</p>
        <ul class="growth-timeline">{timeline_items}</ul>
        <p class="growth-stats">情報源 {esc(obj.get("emergence_actor_type_count", 0))}種類・
          地域 {esc(obj.get("emergence_region_count", 0))}地域{esc(region_text)}・
          直近 {esc(window_text)}</p>
        {recent_note}
      </details>"""


def verification_status_html(v):
    """[検証・開発ステータス] (2026-09-21ユーザー要望「今どこまで完成
    しているのか・データが十分に集まったのか・次のバックテスト段階へ
    進める状態になったのか、が一目で分かるようにボード上に自動表示
    してほしい」)。verification_status.pyが計算した値をテンプレートに
    当てはめるだけで、文言を手で書き換えることはしない(本番データに
    応じて自動的に変わる。ユーザー方針:「検証が終わった」という人間向け
    固定文言にしない)。新しい投資判断・スコア・予測は一切作らない。
    """
    if not v:
        return ""
    phase = v.get("phase")
    age_ge = v.get("age_ge", {})
    ms = v.get("milestones", {})

    if phase == "ready_for_backtest":
        headline = "萌芽テーマ検証：分析可能"
        lines = [
            "必要な追跡データが蓄積されました。",
            "これまでの初期シグナルと、その後のテーマ拡大・継続・消滅を比較できます。",
            "Backtest Ready",
        ]
    elif phase == "backtest_done":
        headline = "萌芽テーマ検証：バックテスト完了"
        lines = [
            "初期シグナルと、その後の展開を比較済みです。",
            "次回検証：データ追加後に自動更新",
        ]
    else:
        headline = "萌芽テーマ検証：データ蓄積中"
        lines = [
            f"初検知テーマ：{v.get('total_themes', 0)}件",
            f"30日以上追跡可能：{age_ge.get(30, 0)}件",
            f"7日追跡可能：{age_ge.get(7, 0)}件",
            "現在はデータ蓄積フェーズです。",
            "十分なデータが集まるまで判定ロジックは変更しません。",
        ]

    body_html = "".join(f'<p class="vs-line">{esc(l)}</p>' for l in lines)

    detail_lines = [
        f"テーマ総数: {v.get('total_themes', 0)}件",
        f"経過日数別: 7日以上 {age_ge.get(7, 0)}件 / 14日以上 {age_ge.get(14, 0)}件 / "
        f"30日以上 {age_ge.get(30, 0)}件 / 90日以上 {age_ge.get(90, 0)}件",
        f"独立情報源が複数あるテーマ: {v.get('multi_source_themes', 0)}件",
        f"成長履歴(milestones)が蓄積されているテーマ: {v.get('milestone_themes', 0)}件",
        f"バックテストに使える水準({v.get('trackable_min_days', '-')}日以上経過かつ意味のある信号あり): "
        f"{v.get('trackable_for_backtest', 0)}件 / 目標{v.get('min_trackable_themes_for_backtest', '-')}件",
        f"データ蓄積開始: {ms.get('accumulating', '-')}",
        f"分析可能(Backtest Ready)になった日: {ms.get('ready_for_backtest') or '(まだ)'}",
    ]
    if ms.get("backtest_done"):
        detail_lines.append(f"初回バックテスト完了日: {ms['backtest_done']}")
    detail_html = "".join(f'<div class="vs-detail-line">{esc(l)}</div>' for l in detail_lines)

    return f"""
  <div class="verify-status-panel" data-phase="{esc(phase)}">
    <div class="vs-headline"><span class="vs-headline-text">{esc(headline)}</span></div>
    {body_html}
    <details class="vs-more">
      <summary>詳細を見る</summary>
      {detail_html}
      <p class="vs-caveat">これは投資判断や将来予測ではなく、萌芽シグナルのデータ蓄積状況を可視化したものです。この表示にかかわらず判定ロジックは変更していません。</p>
    </details>
  </div>"""


def news_card_html(item, now):
    impacts = item.get("impacts", [])
    if impacts:
        chips = "".join(impact_chip_html(i) for i in impacts)
        reasons = "".join(impact_reason_html(i) for i in impacts)
        pos = sum(1 for i in impacts if i["direction"] == "positive")
        neg = sum(1 for i in impacts if i["direction"] == "negative")
        watch = sum(1 for i in impacts if i["direction"] == "watch")
        counts = []
        if pos:
            counts.append(f'<span class="up">▲ 追い風 {pos}</span>')
        if neg:
            counts.append(f'<span class="down">▼ 逆風 {neg}</span>')
        if watch:
            counts.append(f'<span class="flat">● 注目 {watch}</span>')
        impact_block = f"""
      <div class="impact-block">
        <div class="impact-head">影響が出うる銘柄 <span class="impact-counts">{" ".join(counts)}</span></div>
        <div class="chips">{chips}</div>
        <details class="quiet why"><summary>この銘柄が挙がった理由</summary><ul>{reasons}</ul></details>
      </div>"""
    else:
        impact_block = """
      <div class="impact-block empty">このニュースに対応する影響銘柄は、現在のルールでは特定できませんでした。</div>"""

    summary = f'<p class="summary">{esc(item["summary"])}</p>' if item.get("summary") else ""
    comment = (
        f'<p class="comment"><span class="comment-label">想定される波及</span>{esc(item["impact_comment"])}</p>'
        if item.get("impact_comment") else ""
    )
    # マクロ材料の伝播経路(第9優先改修②、ユーザー提案)。「なぜ今日のこの
    # ニュースが日本株に関係するのか」を小さな経路図として見せる。
    # transmission_chainはPRESENTATION LAYER専用の表示情報(rules.jsonの
    # themes[].transmission_chain由来)で、影響銘柄の判定には一切使わない。
    chain = item.get("transmission_chain")
    transmission_block = (
        f'<div class="transmission-chain" title="マクロ材料が日本株へ伝播する経路の一例。'
        f'実際の値動きを保証するものではありません">'
        + " → ".join(f'<span class="chain-step">{esc(step)}</span>' for step in chain)
        + "</div>"
    ) if chain else ""
    related = ""
    if item.get("related"):
        links = "".join(
            f'<li><a href="{esc(r["url"])}" target="_blank" rel="noopener">{esc(r["title"])}</a>'
            f'<span class="related-source">{esc(r.get("source", ""))}</span></li>'
            for r in item["related"]
        )
        related = f"""
      <details class="quiet related">
        <summary>同じ話題の他媒体 {len(item['related'])}件</summary>
        <ul>{links}</ul>
      </details>"""

    codes = " ".join(i["code"] for i in impacts)
    names = " ".join(i["name"] for i in impacts)
    search_blob = f"{item['title']} {item.get('source', '')} {' '.join(item.get('themes', []))} {codes} {names}"

    future_badge = (
        '<span class="badge" title="審議会・検討会・パブコメなど、報道になる前の一次情報らしき見出しです">'
        '先行情報</span>'
        if item.get("future_signal") else ""
    )
    maturity_score = item.get("policy_maturity")
    maturity_badge = (
        f'<span class="badge" data-maturity="{esc(maturity_score)}" '
        f'title="政策の進行段階(0=検討段階〜100=施策実施済み)。表示のみで銘柄判定には影響しません">'
        f'{esc(plain(item.get("policy_maturity_label", "")))} {esc(maturity_score)}</span>'
        if maturity_score is not None else ""
    )
    # ライフサイクル状態。NEW(初出)はほとんどの記事が該当し視覚ノイズに
    # なるため非表示にし、続報以降(UPDATE/MATURED/CLOSED)だけ明示する。
    lifecycle_state = item.get("policy_event_state")
    lifecycle_label = {"UPDATE": "続報", "MATURED": "制度成立", "CLOSED": "施策実施済み"}.get(lifecycle_state, "")
    lifecycle_badge = (
        f'<span class="badge" data-state="{esc(lifecycle_state)}" '
        f'title="同じ政策の続報を束ねて追跡した進行状況(表示のみで銘柄判定には影響しません)">'
        f'{esc(lifecycle_label)}</span>'
        if lifecycle_label else ""
    )
    novelty_badge = (
        f'<span class="badge" data-novelty="{esc(item.get("news_novelty"))}" '
        f'title="似た見出しが過去に記録されている、または複数媒体が同時報道済みです。'
        f'重要でも既に市場に知られている可能性があります(表示のみで銘柄判定には影響しません)">'
        f'{esc(item.get("news_novelty_label", ""))}</span>'
        if item.get("news_novelty") == "low" else ""
    )
    # 萌芽シグナル(theme_trends.py)。「重要になる」という予言ではなく、
    # 独立したシグナルが何種類観測できたかの事実だけをtitleに列挙する
    # (ブラックボックスにしない)。
    emergence_stage = item.get("emergence_stage")
    emergence_badge = emergence_badge_html(item) if emergence_stage else ""
    # ⑤ 一次情報/二次情報/市場解説。secondary(大多数)は無表示にして視覚的な
    # ノイズを避け、primary(信頼度を上げた)とcommentary(下げた)だけ明示する。
    source_tier = item.get("source_tier")
    source_tier_badge = (
        f'<span class="badge" '
        f'title="情報源の区分。政策インパクトスコアの信頼度に反映済み(一次情報=そのまま/'
        f'二次情報=×0.85/市場解説=×0.65)。表示のみでtheme/direction等の判定には影響しません">'
        f'{esc(item.get("source_tier_label", ""))}</span>'
        if source_tier in ("primary", "commentary") else ""
    )
    return f"""
    <article class="news-card" id="news-{esc(item['id'])}" data-category="{esc(item['category'])}" data-importance="{esc(item['importance'])}"
             data-codes="{esc(codes)}" data-search="{esc(search_blob)}" data-ts="{esc(item.get('published_at', ''))}"
             data-future="{'1' if item.get('future_signal') else '0'}"
             data-maturity="{esc(maturity_score) if maturity_score is not None else ''}">
      {lamp_html(item['importance'])}
      <div class="news-meta">
        <span class="stars" title="5段階中 {esc(item['importance'])}">重要度{esc(item['importance'])}</span>
        <span class="cat">{esc(item.get('category_label', ''))}</span>
        {emergence_badge}
        {future_badge}
        {maturity_badge}
        {lifecycle_badge}
        {novelty_badge}
        {source_tier_badge}
        <span class="time" data-ts="{int(item.get('published_ts') or 0)}">{esc(_relative(item.get('published_at'), now))}</span>
        <span class="source">{esc(item.get('source', ''))}</span>
        <button class="copy-link" type="button" data-url="{esc(item['url'])}" data-title="{esc(item['title'])}"
                title="リンクをコピー" aria-label="リンクをコピー">リンクをコピー</button>
      </div>
      <h3 class="news-title"><a href="{esc(item['url'])}" target="_blank" rel="noopener">{esc(item['title'])}</a></h3>
      {summary}
      {comment}
      <div class="insight-line"><span class="insight-label">重要度の根拠</span>{esc(item.get('importance_reason', ''))}</div>
      {transmission_block}
      {impact_block}
      {related}
    </article>"""


def ranking_html(rows):
    if not rows:
        return '<p class="empty">集計できる影響銘柄がありませんでした。</p>'
    out = []
    for i, row in enumerate(rows, 1):
        if row["score"] > 0:
            tone, label = "up", f"追い風 {row['positive']}件"
        elif row["score"] < 0:
            tone, label = "down", f"逆風 {row['negative']}件"
        else:
            tone, label = "flat", f"注目 {row['mentions']}件"
        details = "".join(
            f'<li class="{DIRECTION_CLASS.get(n["direction"], "flat")}">'
            f'<a href="{esc(n["url"])}" target="_blank" rel="noopener">{esc(n["title"])}</a></li>'
            for n in row.get("news", [])
        )
        out.append(f"""
      <div class="rank-row" data-code="{esc(row['code'])}">
        <div class="rank-line">
          <button class="rank-head" type="button" data-filter-code="{esc(row['code'])}"
                  title="この銘柄に関係するニュースだけ表示">
            <span class="rank-name">{esc(row['name'])}<span class="rank-code">{esc(row['code'])}</span></span>
            <span class="rank-badge {tone}">{esc(label)}</span>
            <span class="rank-mentions">{row['mentions']}本</span>
          </button>
          <button class="fav-star" type="button" data-fav-code="{esc(row['code'])}"
                  title="お気に入り登録/解除" aria-label="お気に入り登録/解除">☆</button>
          <button class="rank-toggle" type="button" aria-label="関連ニュースの見出しを開く"></button>
        </div>
        <ul class="rank-news">{details}</ul>
      </div>""")
    return "".join(out)


def cluster_html(clusters):
    """[つながっている材料] 見出しの文言は違っても同じテーマ(国・地域・資源・
    政策・規制など)を共有するニュースをまとめて表示する。ユーザー要望
    (2026-09-20)「一見異なる内容のニュースでも関連性を発見しやすくしたい」
    への対応。rank_html と同じ .rank-row/.rank-toggle 構造を再利用し、
    既存のJS(クリックで開閉)・CSSにそのまま乗る(新規実装を増やさない)。
    """
    if not clusters:
        return '<p class="empty">今回は複数ニュースにまたがる材料はありませんでした。</p>'
    out = []
    for i, c in enumerate(clusters, 1):
        stock_chips = "".join(
            f'<span class="{"up" if s["positive"] > s["negative"] else "down" if s["negative"] > s["positive"] else "flat"}" '
            f'title="{esc(s["name"])}: 追い風{s["positive"]}件・逆風{s["negative"]}件">'
            f'{esc(s["name"])}</span>'
            for s in c.get("stocks", [])[:5]
        )
        headlines = "".join(
            f'<li><a href="#news-{esc(m["id"])}">{esc(m["title"])}</a></li>'
            for m in c.get("members", [])
        )
        # 萌芽シグナルがまだ「新興/要監視」段階に届いていないテーマ型
        # クラスターにも、診断情報(emergence_diagnosis)がある限りは
        # ニュートラルな🔬チップで開示する(2026-09-20ユーザー要望:
        # 「0件だから何も見せない」ではなく、なぜ0件か検証できるようにする)。
        emergence_label = c.get("emergence_stage_label")
        has_diagnosis = bool(c.get("emergence_diagnosis"))
        emergence_badge = emergence_badge_html(c) if (emergence_label or has_diagnosis) else ""
        # [新興テーマの成長速度] (2026-09-20ユーザー要望)milestonesが
        # あるテーマ型クラスターだけ、初検知後の育ち方を時系列で開ける
        # ようにする(既存の"同じ話題の他媒体"と同じdetails展開パターン)。
        growth_block = emergence_growth_html(c)
        # [UI再設計 2026-09-21] 「この材料を見る」でニュース一覧側を
        # このクラスターの構成記事だけに絞り込む(ユーザー要望「関連材料
        # からニュース一覧へジャンプ」)。判定ロジックには関与せず、
        # 既存のmember idの一覧をdata属性で渡すだけ。
        member_ids = " ".join(esc(m["id"]) for m in c.get("members", []))
        out.append(f"""
      <div class="rank-row cluster-row">
        <div class="rank-line">
          <div class="rank-head">
            <span class="rank-name" title="{esc(c.get('connection_label', ''))}">{esc(c['label'])}{emergence_badge}</span>
            <span class="rank-mentions">{len(c['members'])}件</span>
          </div>
          <button class="rank-toggle" type="button" aria-label="関連ニュースの見出しを開く"></button>
        </div>
        <div class="cluster-stocks">{stock_chips}</div>
        <button class="see-in-feed" type="button" data-filter-ids="{member_ids}" data-label="{esc(c['label'])}">この材料のニュースを見る</button>
        <ul class="rank-news">{headlines}</ul>{growth_block}
      </div>""")
    head, rest = out[:5], out[5:]
    more = f'<details class="quiet"><summary>ほか{len(rest)}件の材料</summary>{"".join(rest)}</details>' if rest else ""
    return "".join(head) + more


def category_filter_html(categories, news):
    """[UI再設計 2026-09-21] テーマ数が増えても固定バーが画面を圧迫しない
    よう、「すべて」を除いてMAX_VISIBLE件を超える分は「その他」に畳む
    (ユーザー要望「テーマを探すために画面をスクロールしなくていい状態」)。
    判定ロジックには関与しない、表示順の調整のみ。
    """
    counts = {}
    for n in news:
        counts[n["category"]] = counts.get(n["category"], 0) + 1
    all_chip = ('<button class="filter-chip filter-chip-all is-active" type="button" data-category="all">すべて'
                f'<span class="chip-count">{len(news)}</span></button>')
    visible, overflow = [], []
    MAX_VISIBLE = 8
    for cat in categories:
        count = counts.get(cat["id"], 0)
        if not count:
            continue
        target, cls = (
            (visible, "filter-chip") if len(visible) < MAX_VISIBLE
            else (overflow, "filter-chip filter-chip-overflow")
        )
        target.append(
            f'<button class="{cls}" type="button" data-category="{esc(cat["id"])}">'
            f'{esc(cat["label"])}<span class="chip-count">{count}</span></button>'
        )
    more_btn = (
        '<button class="filter-chip filter-more" type="button" id="filterMoreToggle" aria-expanded="false">'
        f'その他 <span class="chip-count">{len(overflow)}</span></button>'
        if overflow else ""
    )
    return all_chip + "".join(visible) + more_btn + "".join(overflow)


CSS = (Path(__file__).resolve().parent / "style.css").read_text(encoding="utf-8")
# ページ全体の動き。最初の画面の点灯(HERO_JS)より後の、スクロールや操作への反応を受け持つ
MOTION_JS = "<script>\n" + (Path(__file__).resolve().parent / "motion.js").read_text(encoding="utf-8") + "</script>"

JS = r"""
<script>
(function(){
  var root = document.documentElement;
  try{ if(localStorage.getItem('news_theme') === 'light'){ root.setAttribute('data-theme','light'); } }catch(e){}

  var toggle = document.getElementById('themeToggle');
  toggle && toggle.addEventListener('click', function(){
    var light = root.getAttribute('data-theme') === 'light';
    if(light){ root.removeAttribute('data-theme'); } else { root.setAttribute('data-theme','light'); }
    try{ localStorage.setItem('news_theme', light ? 'dark' : 'light'); }catch(e){}
  });

  var main = document.querySelector('main');
  // [UI再設計 2026-09-21] 961px以上ではmain(ニュース一覧)自身が
  // overflow-y:autoで独立スクロールし、ページ(documentElement)は
  // 動かない。960px以下は従来通りページ全体がスクロールする
  // フォールバックのまま(main自身は内部スクロールを持たない)。
  // どちらの状態かをCSSに問い合わせず、実際にmainがスクロール可能に
  // なっているかで判定する(リサイズでbreakpointをまたいでも壊れない)。
  function scrollEl(){
    return (main && main.scrollHeight > main.clientHeight + 1) ? main : document.documentElement;
  }
  function scrollToList(){
    var list = document.querySelector('.controls');
    if(list){ window.scrollTo({ top: list.getBoundingClientRect().top + window.scrollY, behavior: 'smooth' }); }
  }
  function scrollToTop(){
    var el = scrollEl();
    if(el.scrollTo){ el.scrollTo({ top: 0, behavior: 'smooth' }); } else { el.scrollTop = 0; }
  }
  var cards = Array.prototype.slice.call(document.querySelectorAll('.news-card'));
  var searchInput = document.getElementById('searchInput');
  var minStars = document.getElementById('minStars');
  var sortSelect = document.getElementById('sortSelect');
  var favOnlyToggle = document.getElementById('favOnlyToggle');
  var futureOnlyToggle = document.getElementById('futureOnlyToggle');
  var noResult = document.getElementById('noResult');
  var activeFilter = document.getElementById('activeFilter');
  var activeFilterText = document.getElementById('activeFilterText');
  // memberIds: 「この材料を見る」で選んだクラスターの構成記事id集合。
  // ページをまたいで保存する対象ではない(その場限りの絞り込みのため
  // persist()には含めない)。
  var state = { category:'all', text:'', stars:0, code:'', sort:'new', favOnly:false, futureOnly:false, memberIds:null };

  var favorites = [];
  try{ favorites = JSON.parse(localStorage.getItem('fav_stocks') || '[]'); }catch(e){ favorites = []; }
  function isFav(code){ return favorites.indexOf(code) !== -1; }
  function syncFavButtons(){
    document.querySelectorAll('.fav-star').forEach(function(btn){
      var on = isFav(btn.dataset.favCode);
      btn.classList.toggle('is-fav', on);
      btn.textContent = on ? '★' : '☆';
    });
  }
  function toggleFav(code){
    var i = favorites.indexOf(code);
    if(i === -1){ favorites.push(code); } else { favorites.splice(i, 1); }
    try{ localStorage.setItem('fav_stocks', JSON.stringify(favorites)); }catch(e){}
    syncFavButtons();
    if(state.favOnly){ apply(); }
  }

  function persist(){
    try{
      localStorage.setItem('news_filters', JSON.stringify({
        category: state.category, stars: state.stars, text: state.text,
        sort: state.sort, favOnly: state.favOnly, futureOnly: state.futureOnly
      }));
    }catch(e){}
  }
  try{
    var saved = JSON.parse(localStorage.getItem('news_filters') || 'null');
    if(saved){
      state.category = saved.category || 'all';
      state.stars = saved.stars || 0;
      state.text = saved.text || '';
      state.sort = saved.sort || 'new';
      state.favOnly = !!saved.favOnly;
      state.futureOnly = !!saved.futureOnly;
    }
  }catch(e){}

  function apply(){
    var shown = 0;
    cards.forEach(function(card){
      var ok = true;
      if(state.category !== 'all' && card.dataset.category !== state.category){ ok = false; }
      if(ok && state.stars && parseInt(card.dataset.importance,10) < state.stars){ ok = false; }
      if(ok && state.code && (' ' + card.dataset.codes + ' ').indexOf(' ' + state.code + ' ') === -1){ ok = false; }
      if(ok && state.memberIds && !state.memberIds.has(card.id.replace(/^news-/, ''))){ ok = false; }
      if(ok && state.favOnly){
        var codes = (card.dataset.codes || '').split(/\s+/).filter(Boolean);
        ok = codes.some(isFav);
      }
      if(ok && state.futureOnly && card.dataset.future !== '1'){ ok = false; }
      if(ok && state.text){
        var blob = (card.dataset.search || '').toLowerCase();
        ok = state.text.split(/\s+/).every(function(w){ return !w || blob.indexOf(w) !== -1; });
      }
      card.style.display = ok ? '' : 'none';
      if(ok){ shown++; }
    });
    noResult.style.display = shown ? 'none' : 'block';
    if(state.code){
      activeFilter.classList.add('is-on');
      activeFilterText.textContent = '銘柄コード ' + state.code + ' に関係するニュースのみ表示中';
    } else if(state.memberIds){
      activeFilter.classList.add('is-on');
      activeFilterText.textContent = '「' + (state.memberLabel || 'この材料') + '」に関係するニュースのみ表示中';
    } else {
      activeFilter.classList.remove('is-on');
    }
    document.querySelectorAll('.see-in-feed').forEach(function(btn){
      btn.classList.toggle('is-active', !!state.memberIds && btn.dataset.active === '1');
    });
  }

  function sortCards(){
    if(!main){ return; }
    var arr = cards.slice();
    if(state.sort === 'importance'){
      arr.sort(function(a,b){ return parseInt(b.dataset.importance,10) - parseInt(a.dataset.importance,10); });
    } else {
      arr.sort(function(a,b){ return (b.dataset.ts||'').localeCompare(a.dataset.ts||''); });
    }
    arr.forEach(function(card){ main.insertBefore(card, noResult); });
  }

  var filterRow = document.querySelector('.filter-row');
  document.querySelectorAll('.filter-chip[data-category]').forEach(function(chip){
    var active = chip.dataset.category === state.category;
    chip.classList.toggle('is-active', active);
    // 復元した選択テーマが「その他」に畳まれている場合は、選べなくなら
    // ないよう最初から展開しておく(2026-09-21 UI再設計)。
    if(active && chip.classList.contains('filter-chip-overflow') && filterRow){
      filterRow.classList.add('is-expanded');
    }
    chip.addEventListener('click', function(){
      document.querySelectorAll('.filter-chip[data-category]').forEach(function(c){ c.classList.remove('is-active'); });
      chip.classList.add('is-active');
      state.category = chip.dataset.category;
      apply(); persist();
    });
  });
  var filterMoreToggle = document.getElementById('filterMoreToggle');
  filterMoreToggle && filterMoreToggle.addEventListener('click', function(){
    var open = filterRow.classList.toggle('is-expanded');
    filterMoreToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
  });
  if(searchInput){ searchInput.value = state.text; }
  if(minStars){ minStars.value = String(state.stars); }
  if(sortSelect){ sortSelect.value = state.sort; }
  if(favOnlyToggle){ favOnlyToggle.classList.toggle('is-active', state.favOnly); }
  if(futureOnlyToggle){ futureOnlyToggle.classList.toggle('is-active', state.futureOnly); }

  searchInput && searchInput.addEventListener('input', function(){
    state.text = searchInput.value.trim().toLowerCase();
    apply(); persist();
  });
  minStars && minStars.addEventListener('change', function(){
    state.stars = parseInt(minStars.value, 10) || 0;
    apply(); persist();
  });
  sortSelect && sortSelect.addEventListener('change', function(){
    state.sort = sortSelect.value;
    sortCards(); persist();
  });
  favOnlyToggle && favOnlyToggle.addEventListener('click', function(){
    state.favOnly = !state.favOnly;
    favOnlyToggle.classList.toggle('is-active', state.favOnly);
    apply(); persist();
  });
  futureOnlyToggle && futureOnlyToggle.addEventListener('click', function(){
    state.futureOnly = !state.futureOnly;
    futureOnlyToggle.classList.toggle('is-active', state.futureOnly);
    apply(); persist();
  });

  function flashCopied(btn){
    var original = btn.textContent;
    btn.textContent = 'コピーしました';
    btn.classList.add('is-copied');
    setTimeout(function(){ btn.textContent = original; btn.classList.remove('is-copied'); }, 1400);
  }
  function copyText(text){
    if(navigator.clipboard && navigator.clipboard.writeText){
      return navigator.clipboard.writeText(text);
    }
    var ta = document.createElement('textarea');
    ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    try{ document.execCommand('copy'); }catch(e){}
    document.body.removeChild(ta);
    return Promise.resolve();
  }

  document.addEventListener('click', function(ev){
    var favBtn = ev.target.closest ? ev.target.closest('.fav-star') : null;
    if(favBtn){ toggleFav(favBtn.dataset.favCode); return; }

    var copyBtn = ev.target.closest ? ev.target.closest('.copy-link') : null;
    if(copyBtn){
      copyText(copyBtn.dataset.title + ' ' + copyBtn.dataset.url).then(function(){ flashCopied(copyBtn); });
      return;
    }

    var rankToggle = ev.target.closest ? ev.target.closest('.rank-toggle') : null;
    if(rankToggle){ rankToggle.closest('.rank-row').classList.toggle('is-open'); return; }
    var btn = ev.target.closest ? ev.target.closest('[data-filter-code]') : null;
    if(btn){
      state.code = (state.code === btn.dataset.filterCode) ? '' : btn.dataset.filterCode;
      apply();
      scrollToList();
      return;
    }

    // [UI再設計 2026-09-21] 「この材料を見る」→ニュース一覧をこの
    // クラスターの構成記事だけに絞り込む(トグル式。同じボタンを再度
    // クリックすると解除)。既存の[data-filter-code]と同じ考え方だが、
    // 絞り込み対象が銘柄コード1つではなく記事id集合なのでstate.memberIdsを使う。
    var seeBtn = ev.target.closest ? ev.target.closest('[data-filter-ids]') : null;
    if(seeBtn){
      var wasActive = seeBtn.dataset.active === '1';
      document.querySelectorAll('.see-in-feed').forEach(function(b){ b.dataset.active = '0'; });
      if(wasActive){
        state.memberIds = null; state.memberLabel = '';
      } else {
        var ids = seeBtn.dataset.filterIds.split(/\s+/).filter(Boolean);
        state.memberIds = new Set(ids);
        state.memberLabel = seeBtn.dataset.label || 'この材料';
        seeBtn.dataset.active = '1';
      }
      apply();
      scrollToList();
      return;
    }
  });

  document.addEventListener('keydown', function(ev){
    var tag = document.activeElement ? document.activeElement.tagName : '';
    var typing = tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA';
    if(ev.key === '/' && !typing){
      ev.preventDefault();
      searchInput && searchInput.focus();
      return;
    }
    if(ev.key === 'Escape'){
      if(searchInput){ searchInput.value = ''; searchInput.blur(); }
      state.text = ''; state.code = ''; state.memberIds = null;
      apply(); persist();
    }
  });

  var clearBtn = document.getElementById('clearCode');
  clearBtn && clearBtn.addEventListener('click', function(){ state.code = ''; state.memberIds = null; apply(); });

  var backTop = document.getElementById('backTop');
  var scrollProgress = document.getElementById('scrollProgress');
  function onScroll(){
    var el = scrollEl();
    var top = (el === main) ? main.scrollTop : (window.scrollY || document.documentElement.scrollTop);
    backTop.classList.toggle('is-on', top > 600);
    if(scrollProgress){
      var scrollable = el.scrollHeight - el.clientHeight;
      scrollProgress.style.width = (scrollable > 0 ? (top / scrollable) * 100 : 0) + '%';
    }
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  main && main.addEventListener('scroll', onScroll, { passive: true });
  backTop.addEventListener('click', scrollToTop);

  syncFavButtons();
  sortCards();
  apply();
  onScroll();
})();

// ==================================================================
// モバイル専用UI（#mobile-app）のタブ切り替え・「詳細を見る」→PC版該当
// 記事へのジャンプ・テーマ切替(既存のthemeToggleボタンを叩くだけで
// 二重実装しない)。株ボード(jp-stock-dashboard)のscraper.mjsと
// 同じ実装パターン。
// ==================================================================
(function () {
  var TAB_KEY = 'news.mobileTab';

  window.mobileGoTo = function (screen, keepScroll) {
    document.querySelectorAll('#mobile-app .m-screen').forEach(function (el) {
      el.classList.toggle('is-active', el.dataset.screen === screen);
    });
    document.querySelectorAll('#mobile-app .m-tab').forEach(function (el) {
      el.classList.toggle('is-active', el.dataset.tab === screen);
    });
    try { sessionStorage.setItem(TAB_KEY, screen); } catch (e) { }
    // スクロールしているのはページ全体。戻さないと、次の画面が途中から始まる
    if (!keepScroll) window.scrollTo({ top: 0, behavior: 'instant' });
  };

  try {
    var savedTab = sessionStorage.getItem(TAB_KEY);
    if (savedTab) window.mobileGoTo(savedTab, true);
  } catch (e) { /* file:// で sessionStorage が使えない環境では諦める */ }

  window.mobileShowDesktop = function () {
    document.getElementById('mobile-app').style.display = 'none';
    document.getElementById('desktop-view').style.display = 'block';
    var back = document.getElementById('m-back-btn');
    if (back) back.style.display = 'block';
  };

  window.mobileShowMobile = function () {
    document.getElementById('mobile-app').style.display = '';
    document.getElementById('desktop-view').style.display = '';
    var back = document.getElementById('m-back-btn');
    if (back) back.style.display = 'none';
    window.scrollTo(0, 0);
  };

  window.mobileScrollToTop = function () {
    window.scrollTo(0, 0);
  };

  // 読み進めている間は隠し、戻ろうとしたときだけ出す(件数や開閉の印に重なるため)
  var lastY = 0;
  window.addEventListener('scroll', function () {
    var btn = document.getElementById('m-top-btn');
    if (!btn) return;
    var mobileApp = document.getElementById('mobile-app');
    var isMobileVisible = mobileApp && getComputedStyle(mobileApp).display !== 'none';
    btn.classList.toggle('is-visible', isMobileVisible && window.scrollY > 400 && window.scrollY < lastY);
    lastY = window.scrollY;
  }, { passive: true });

  window.mobileToggleTheme = function () {
    var toggle = document.getElementById('themeToggle');
    if (toggle) toggle.click();
  };

  // [UI再設計 2026-09-21] HOME上部の検索と、MATERIALSタブの「この材料/
  // 銘柄を見る」からのHOME絞り込み。デスクトップ側のstate/apply()とは
  // 別実装(モバイルはDOM構造が違うため)だが、考え方は同じ:
  // テキスト一致 or id/コード一致でm-news-rowの表示・非表示を切り替える。
  var mState = { text: '', ids: null, code: '', label: '' };
  var mSearchInput = document.getElementById('mSearchInput');
  var mActiveFilter = document.getElementById('mActiveFilter');
  var mActiveFilterText = document.getElementById('mActiveFilterText');
  var mNoResult = document.getElementById('mNoResult');

  function mApply() {
    var rows = document.querySelectorAll('#mNewsList .m-news-row');
    var shown = 0;
    rows.forEach(function (row) {
      var ok = true;
      if (ok && mState.ids && !mState.ids.has(row.id.replace(/^m-news-/, ''))) { ok = false; }
      if (ok && mState.code) {
        var codes = (row.dataset.mCodes || '').split(/\s+/).filter(Boolean);
        if (codes.indexOf(mState.code) === -1) { ok = false; }
      }
      if (ok && mState.text) {
        var blob = (row.dataset.mSearch || '').toLowerCase();
        ok = mState.text.split(/\s+/).every(function (w) { return !w || blob.indexOf(w) !== -1; });
      }
      row.style.display = ok ? '' : 'none';
      if (ok) shown++;
    });
    if (mNoResult) mNoResult.style.display = shown ? 'none' : 'block';
    if (mActiveFilter) {
      var on = !!(mState.ids || mState.code);
      mActiveFilter.classList.toggle('is-on', on);
      if (on && mActiveFilterText) { mActiveFilterText.textContent = '「' + mState.label + '」で絞り込み中'; }
    }
  }

  // 絞り込んだ結果は最初の画面の下にあるので、一覧の先頭まで進めて見せる
  function mShowList() {
    window.mobileGoTo('home');
    var bar = document.querySelector('#mobile-app .m-search-row');
    if (bar) window.scrollTo({ top: bar.getBoundingClientRect().top + window.scrollY, behavior: 'instant' });
  }

  mSearchInput && mSearchInput.addEventListener('input', function () {
    mState.text = mSearchInput.value.trim().toLowerCase();
    mApply();
  });
  var mClearFilter = document.getElementById('mClearFilter');
  mClearFilter && mClearFilter.addEventListener('click', function () {
    mState.ids = null; mState.code = ''; mState.label = '';
    mApply();
  });

  document.addEventListener('click', function (ev) {
    var seeBtn = ev.target.closest ? ev.target.closest('[data-m-filter-ids]') : null;
    if (seeBtn) {
      var ids = seeBtn.dataset.mFilterIds.split(/\s+/).filter(Boolean);
      mState.ids = new Set(ids); mState.code = ''; mState.label = seeBtn.dataset.mLabel || 'この材料';
      mApply();
      mShowList();
      return;
    }
    var codeBtn = ev.target.closest ? ev.target.closest('[data-m-filter-code]') : null;
    if (codeBtn) {
      mState.code = codeBtn.dataset.mFilterCode; mState.ids = null; mState.label = codeBtn.dataset.mLabel || mState.code;
      mApply();
      mShowList();
      return;
    }
  });

  // PWAインストール可否の必須条件（Service Worker登録実績）を満たす。
  // GitHub Pages配信(HTTPS)なので株ボードと違い実際にPush通知等も
  // 将来使える。登録失敗時は他の機能に影響しないよう例外を握りつぶす。
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('sw.js').catch(function () { });
  }
})();
</script>
"""

# 閲覧時の時刻と比べて「更新が止まっていないか」を示す。基準は
# docs/second-audit/08_MONITORING_RECOVERY.md。祝日はまだ判定できず、
# 平日として扱う(休場日の表は更新方式の見直しと一緒に入れる)。
FRESHNESS_JS = """
function newsElapsed(min){
  if(min < 60){ return min + '分'; }
  if(min < 1440){ return Math.floor(min / 60) + '時間' + (min % 60 ? (min % 60) + '分' : ''); }
  return Math.floor(min / 1440) + '日' + (Math.floor(min % 1440 / 60) ? Math.floor(min % 1440 / 60) + '時間' : '');
}
function newsFreshness(generatedMs, nowMs){
  var min = Math.max(0, Math.floor((nowMs - generatedMs) / 60000));
  var jst = new Date(nowMs + 9 * 3600000);  // 閲覧者の時間帯によらず日本時間で判定する
  var hm = jst.getUTCHours() * 60 + jst.getUTCMinutes();
  var md = (jst.getUTCMonth() + 1) * 100 + jst.getUTCDate();
  var day = jst.getUTCDay();
  var limit = [150, 300];                                         // 平日の時間外
  if(day === 0 || day === 6 || md === 1231 || md <= 103){ limit = [360, 720]; }  // 休場日
  else if(hm >= 555 && hm <= 945){ limit = [45, 90]; }            // 市場時間(8:30から最初の45分は猶予)
  if(min > limit[1]){
    return {level: 'bad', text: '最終更新から' + newsElapsed(min) + 'たっています。新しいニュースが載っていない可能性があります'};
  }
  if(min > limit[0]){ return {level: 'warn', text: '最終更新から' + newsElapsed(min) + '。更新が遅れています'}; }
  return {level: 'ok', text: min < 1 ? 'たった今更新' : newsElapsed(min) + '前に更新'};
}
"""

STATUS_BAR_JS = "<script>" + FRESHNESS_JS + """
(function(){
  var rank = {ok: 0, warn: 1, bad: 2}, label = {ok: '正常', warn: '注意', bad: '異常'};
  function refresh(){
    var now = Date.now();
    document.querySelectorAll('.status-bar[data-generated]').forEach(function(bar){
      var generated = Date.parse(bar.dataset.generated);
      if(isNaN(generated)){ return; }
      var fresh = newsFreshness(generated, now), fetched = bar.dataset.fetchLevel;
      var level = rank[fetched] > rank[fresh.level] ? fetched : fresh.level;
      bar.dataset.level = level;
      bar.querySelector('.sb-label').textContent = label[level];
      bar.querySelector('.sb-fresh').textContent = fresh.text;
    });
    document.querySelectorAll('.time[data-ts]').forEach(function(el){
      var ts = Number(el.dataset.ts);
      if(!ts){ return; }
      var min = Math.floor((now / 1000 - ts) / 60);
      el.textContent = min < 1 ? 'たった今' : min < 60 ? min + '分前'
        : min < 1440 ? Math.floor(min / 60) + '時間前' : Math.floor(min / 1440) + '日前';
    });
  }
  refresh();
  setInterval(refresh, 60000);
  document.addEventListener('visibilitychange', function(){ if(!document.hidden){ refresh(); } });
})();
</script>"""

# 最初の画面の動き。照明が手前から奥へ順に点き、光が奥へ抜けたあとに奥の面が
# 灯って見出しが現れる。1回だけ再生し、完成状態の画像に戻って止まる。
# 動きを減らす設定の人、WebGLが使えない環境、画像が間に合わない場合は、
# 完成状態をそのまま見せる。
HERO_TIMELINE_JS = """
var HERO_PEAK = [5.2, 3.0, 2.0, 1.65, 1.45, 1.35, 1.3, 1.25];
var HERO_END = 2.8;
function heroEase(x){ x = Math.max(0, Math.min(1, x)); return 1 - Math.pow(1 - x, 3); }
function heroLights(t){
  var out = [];
  for(var k = 0; k < 8; k++){
    var s = t - (0.12 + 1.3 * Math.pow(k / 7, 0.72));      // 奥へ行くほど間隔が詰まる
    if(s <= 0){ out.push(0); continue; }
    var rise = heroEase(s / 0.24), settle = Math.exp(-Math.max(0, s - 0.24) * 4.2);
    out.push(rise * (1 + (HERO_PEAK[k] - 1) * settle));    // 通り過ぎたら完成状態の明るさへ落ち着く
  }
  out.push(0.12 + 0.88 * heroEase((t - 0.3) / 1.9));       // 補助光
  if(t >= HERO_END){ out = out.map(function(){ return 1; }); }
  return {lights: out, door: heroEase((t - 1.5) / 0.7),
          text: [0, 1, 2].map(function(i){ return heroEase((t - 1.62 - i * 0.14) / 0.75); })};
}
"""

HERO_JS = "<script>" + HERO_TIMELINE_JS + """
(function(){
  var root = document.documentElement;
  if(!root.classList.contains('lights-off')){ return; }
  var stage = Array.prototype.filter.call(document.querySelectorAll('.hero-stage'), function(el){ return el.offsetParent; })[0];
  var started = false;
  function finish(){ root.classList.remove('lights-off'); }
  // 途中まで読み進めた位置で開かれたときは再生しない
  if(!stage || window.scrollY > 200){ finish(); return; }
  var limit = setTimeout(function(){ if(!started){ started = true; finish(); } }, 2500);
  var sheet = new Image();
  sheet.onerror = function(){ clearTimeout(limit); if(!started){ started = true; finish(); } };
  sheet.onload = function(){
    Promise.all([sheet.decode ? sheet.decode() : 0, stage.querySelector('img').decode()]).then(function(){
      if(started){ return; }
      started = true; clearTimeout(limit);
      try{ play(); }catch(e){ finish(); }
    }, function(){ sheet.onerror(); });
  };
  sheet.src = stage.dataset.lights;

  function play(){
    var canvas = document.createElement('canvas');
    canvas.width = sheet.naturalWidth / 3; canvas.height = sheet.naturalHeight / 3;
    var gl = canvas.getContext('webgl', {alpha: false, antialias: false, depth: false, powerPreference: 'low-power'});
    if(!gl || Math.max(sheet.naturalWidth, sheet.naturalHeight) > gl.getParameter(gl.MAX_TEXTURE_SIZE)){ finish(); return; }
    function shader(type, src){
      var s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if(!gl.getShaderParameter(s, gl.COMPILE_STATUS)){ throw new Error(gl.getShaderInfoLog(s)); }
      return s;
    }
    var prog = gl.createProgram();
    gl.attachShader(prog, shader(gl.VERTEX_SHADER,
      'attribute vec2 p; varying vec2 v; void main(){ v = vec2(p.x, 1.0 - p.y); gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }'));
    gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, [
      'precision highp float; varying vec2 v; uniform sampler2D sheet; uniform float k[9]; uniform vec2 size;',
      'float lamp(float i){',
      '  vec2 cell = vec2(mod(i, 3.0), floor(i / 3.0));',
      '  vec2 q = clamp(v, 0.5 / size, 1.0 - 0.5 / size);',
      '  return 6.0 * pow(texture2D(sheet, (cell + q) / 3.0).r, 2.8);',
      '}',
      'void main(){',
      '  float L = 0.0;',
      '  for(int i = 0; i < 9; i++){ L += k[i] * lamp(float(i)); }',
      '  float x = clamp((pow(1.0 - exp(-L * 1.15), 1.0 / 2.2) - 0.012) / 0.988, 0.0, 1.0);',
      '  x = x * x * 1.03 / (x + 0.03);',
      '  float n = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5;',
      '  x += n * 0.02 * (1.0 - x);',
      '  gl_FragColor = vec4(x * 0.965, x * 0.985 + 0.002, x + 0.006, 1.0);',
      '}'].join('\\n')));
    gl.linkProgram(prog);
    if(!gl.getProgramParameter(prog, gl.LINK_STATUS)){ throw new Error(gl.getProgramInfoLog(prog)); }
    gl.useProgram(prog);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
    var loc = gl.getAttribLocation(prog, 'p'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE],
     [gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR]].forEach(function(o){ gl.texParameteri(gl.TEXTURE_2D, o[0], o[1]); });
    gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.LUMINANCE, gl.LUMINANCE, gl.UNSIGNED_BYTE, sheet);
    gl.uniform2f(gl.getUniformLocation(prog, 'size'), canvas.width, canvas.height);
    var uK = gl.getUniformLocation(prog, 'k[0]');
    var door = stage.querySelector('.hero-door'), parts = stage.querySelectorAll('.hero-lead > *');

    function draw(t){
      var s = heroLights(t);
      gl.uniform1fv(uK, new Float32Array(s.lights));
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      door.style.setProperty('--lit', s.door.toFixed(4));
      parts.forEach(function(el, i){ el.style.opacity = s.text[Math.min(i, 2)].toFixed(4); });
    }
    draw(0);
    stage.insertBefore(canvas, door);
    // 縦長の画面では手前の2本が画面の外にあるので、見える枠が点く少し前から始める
    var time = stage.closest('.hero-sp') ? 0.42 : 0, last = 0, stopped = false;
    function end(){
      if(stopped){ return; }
      stopped = true; draw(HERO_END); finish();
      canvas.style.opacity = 0;                             // 同じ絵の静止画像へ溶け込ませる
      setTimeout(function(){
        canvas.remove(); door.style.removeProperty('--lit');
        parts.forEach(function(el){ el.style.opacity = ''; });
        var lose = gl.getExtension('WEBGL_lose_context'); if(lose){ lose.loseContext(); }
      }, 700);
    }
    canvas.addEventListener('webglcontextlost', end);
    function frame(now){
      if(stopped){ return; }
      // 読み込み中に画面が固まっても、途中が飛ばないように1コマの進みを抑える
      time += last ? Math.min(0.05, (now - last) / 1000) : 0; last = now;
      if(time >= HERO_END){ end(); return; }
      draw(time); requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }
})();
</script>"""

DISCLAIMER = (
    "本サイトは Google ニュースの公開RSSで集めた見出しを、あらかじめ定義したキーワードルール"
    "(および任意で生成AI)で機械的に分類・関連付けした<b>情報提供のみを目的としたページ</b>です。"
    "「影響が出うる銘柄」は、過去の一般的な連想関係にもとづく機械的な推定であり、"
    "<b>実際にその銘柄の株価が動くことを保証・予想するものではありません。投資助言でもありません。</b>"
    "見出しの解釈には誤りが含まれることがあります。必ずリンク先の原文と実際の株価をご自身で確認し、"
    "投資判断はご自身の責任で行ってください。"
)


# ==================================================================
# モバイル専用UI（PWA・3画面構成、ユーザー方針2026-09-19。
# 株ボード(jp-stock-dashboard)と同じ「サイバーネオン×ミニマルガラス」
# デザイン言語に揃える。判定ロジック・データは一切新規計算せず、
# build_html()が既に持っているnews/categories/ranking等をそのまま
# 参照するだけ（PC版とモバイル版で表示内容が食い違わないようにするため）。
# 「詳細を見る」は、desktop側の該当<article id="news-${id}">まで
# スクロールする形にして、同じ記事をモバイル用に二重に作り込まない。
# ==================================================================

MOBILE_TAB_ICONS = {
    "home": '<svg class="m-tab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">'
            '<path d="M4 11.5 12 4l8 7.5" stroke-linecap="round" stroke-linejoin="round"/>'
            '<path d="M6 10v9h12v-9" stroke-linecap="round" stroke-linejoin="round"/>'
            '<path d="M10 19v-5h4v5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    "category": '<svg class="m-tab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">'
                '<rect x="3.5" y="3.5" width="7" height="7" rx="1.4"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.4"/>'
                '<rect x="3.5" y="13.5" width="7" height="7" rx="1.4"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.4"/></svg>',
    "settings": '<svg class="m-tab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">'
                '<circle cx="12" cy="12" r="3.2"/>'
                '<path d="M12 3.5v2.4M12 18.1v2.4M20.5 12h-2.4M5.9 12H3.5M17.7 6.3l-1.7 1.7M8 16l-1.7 1.7M17.7 17.7 16 16M8 8 6.3 6.3" stroke-linecap="round"/></svg>',
    "materials": '<svg class="m-tab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">'
                 '<circle cx="6" cy="7" r="2.6"/><circle cx="18" cy="7" r="2.6"/><circle cx="12" cy="18" r="2.6"/>'
                 '<path d="M8.3 8.6 10 15.5M15.7 8.6 14 15.5" stroke-linecap="round"/></svg>',
}

# セクション見出しのアイコン（絵文字廃止・ユーザー要望2026-09-19。株ボードと
# 同じライン画SVGパターンで統一する）。
def mobile_cluster_row(c):
    """[つながっている材料] 見出しは違っても同じテーマを共有する複数ニュースを
    その場で展開して見せる(mobile_news_rowと同じ展開式カードの流儀)。"""
    stock_chips = "".join(
        f'<span class="m-cluster-stock">{esc(s["name"])}</span>'
        for s in c.get("stocks", [])[:4]
    )
    members = "".join(
        f'<div class="m-impact-item m-cluster-item">'
        f'<a class="name" href="{esc(m["url"])}" target="_blank" rel="noopener">{esc(m["title"])}</a></div>'
        for m in c.get("members", [])
    )
    # 2026-09-20実測差異修正: デスクトップのcluster_htmlは、まだemerging/
    # watchに届いていないテーマ型クラスターにも診断チップ(🔬観測中)と
    # 成長の経過パネルを出すようにしたのに、モバイル側だけemergence_stage_label
    # 有無だけで判定したままになっていて、同じテーマがモバイルでは
    # 何も見えないという抜け漏れがあった。<details>と違い<button>展開式
    # なので、成長パネルは既存の展開エリア(.m-impact-panel)に含める。
    emergence_label = c.get("emergence_stage_label")
    has_diagnosis = bool(c.get("emergence_diagnosis"))
    chip_label = plain(emergence_label) or ("観測中" if has_diagnosis else "")
    chip_stage = c.get("emergence_stage") or ("watching" if has_diagnosis else "")
    emergence_chip = (
        f'<span class="m-emergence-chip" data-stage="{esc(chip_stage)}">{esc(chip_label)}</span>'
        if chip_label else ""
    )
    growth_block = emergence_growth_html(c)
    # [UI再設計 2026-09-21] MATERIALSタブから「この材料を見る」でHOMEの
    # ニュース一覧を絞り込む(デスクトップのsee-in-feedと同じ考え方)。
    member_ids = " ".join(esc(m["id"]) for m in c.get("members", []))
    return f"""
  <div class="m-row m-news-row">
    <button class="m-row-head" type="button" onclick="this.closest('.m-news-row').classList.toggle('is-expanded')">
      <div class="m-row-main">
        <span class="m-row-cat">{esc(c.get('category_label', ''))}{emergence_chip}</span>
        <span class="m-row-title">{esc(c['label'])}</span>
        <span class="m-row-sub">{len(c.get('members', []))}件のニュース{stock_chips}</span>
      </div>
      <svg class="m-row-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 9l6 6 6-6" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </button>
    <div class="m-impact-panel">
      <button class="see-in-feed m-see-in-feed" type="button" data-m-filter-ids="{member_ids}" data-m-label="{esc(c['label'])}">この材料のニュースを見る</button>
      {members}
      {growth_block}
    </div>
  </div>"""


def mobile_news_row(item):
    stars_n = max(1, min(5, int(item.get("importance") or 1)))
    impacts = item.get("impacts", [])
    pos = sum(1 for i in impacts if i["direction"] == "positive")
    neg = sum(1 for i in impacts if i["direction"] == "negative")
    watch = sum(1 for i in impacts if i["direction"] == "watch")
    counts_html = "".join([
        f'<span class="up">▲ 追い風 {pos}</span>' if pos else "",
        f'<span class="down">▼ 逆風 {neg}</span>' if neg else "",
        f'<span class="flat">● 注目 {watch}</span>' if watch else "",
    ])
    if impacts:
        impact_items = "".join(
            f'<div class="m-impact-item {DIRECTION_CLASS.get(i["direction"], "flat")}">'
            f'<span class="mark">{DIRECTION_MARK.get(i["direction"], "●")}</span>'
            f'<span class="name">{esc(i["name"])}</span>'
            f'<span class="code">{esc(i["code"])}</span></div>'
            for i in impacts
        )
    else:
        impact_items = '<p class="m-empty-sm">影響が出うる銘柄は現在のルールでは特定できませんでした</p>'
    emergence_label = item.get("emergence_stage_label")
    emergence_chip = (
        f'<span class="m-emergence-chip" data-stage="{esc(item.get("emergence_stage"))}">{esc(plain(emergence_label))}</span>'
        if emergence_label else ""
    )
    # [UI再設計 2026-09-21] HOME上部の検索・材料/銘柄からの絞り込みで
    # 対象を特定するためのid・検索用テキスト(既存のdesktop版news-cardの
    # data-search/idと同じ考え方をモバイル側にも持たせるだけ)。
    codes = " ".join(i["code"] for i in impacts)
    names = " ".join(i["name"] for i in impacts)
    search_blob = esc(f"{item['title']} {item.get('source', '')} {codes} {names}")
    return f"""
  <div class="m-row m-news-row" id="m-news-{esc(item['id'])}" data-m-codes="{esc(codes)}" data-m-search="{search_blob}" data-importance="{stars_n}">
    {lamp_html(stars_n)}
    <button class="m-row-head" type="button" onclick="this.closest('.m-news-row').classList.toggle('is-expanded')">
      <div class="m-row-main">
        <span class="m-row-cat"><span>重要度{stars_n}</span><span>{esc(item.get('category_label', ''))}</span><span class="time" data-ts="{int(item.get('published_ts') or 0)}">{esc(item.get('published_at', ''))}</span>{emergence_chip}</span>
        <span class="m-row-title">{esc(item['title'])}</span>
        <span class="m-row-sub">{counts_html}</span>
      </div>
      <svg class="m-row-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 9l6 6 6-6" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </button>
    <div class="m-impact-panel">
      {impact_items}
      <a class="m-row-link" href="{esc(item['url'])}" target="_blank" rel="noopener">元記事を読む</a>
    </div>
  </div>"""


def mobile_app_html(data, now):
    news = data.get("news", [])
    categories = data.get("categories", [])
    ranking = data.get("stock_ranking", [])[:10]

    # [UI再設計 2026-09-21] HOMEはニュース一覧そのものを主役にする
    # (旧: 重要度上位5件のみ→つながっている材料→材料が集まっている銘柄、
    # という縦積みで窮屈だった。後者2つはMATERIALSタブへ分離した)。
    high_importance = [n for n in news if (n.get("importance") or 0) >= 4]

    counts = {}
    for n in news:
        counts[n["category"]] = counts.get(n["category"], 0) + 1
    category_sections = "".join(
        f"""
    <div class="m-cat-group">
      <h3 class="m-cat-h3">{esc(cat['label'])}<span class="m-cat-count">{counts[cat['id']]}件</span></h3>
      <div class="m-list">
        {''.join(mobile_news_row(n) for n in news if n['category'] == cat['id'])}
      </div>
    </div>"""
        for cat in categories if counts.get(cat["id"])
    )

    ranking_rows = "".join(f"""
  <button type="button" class="m-row m-rank-row m-rank-row-btn" data-m-filter-code="{esc(row['code'])}" data-m-label="{esc(row['name'])}">
    <div class="m-row-main">
      <span class="m-rank" data-top="{i + 1 if i + 1 <= 3 else 0}">{i + 1}</span>
      <span class="m-row-title">{esc(row['name'])}<span class="m-code-chip">{esc(row['code'])}</span></span>
    </div>
    <span class="m-chg {'up' if row['score'] > 0 else 'down' if row['score'] < 0 else 'flat'}">{row['mentions']}件</span>
  </button>""" for i, row in enumerate(ranking))

    cluster_rows = "".join(mobile_cluster_row(c) for c in data.get("clusters", []))

    generated_at = esc(data.get("generated_at", ""))
    header = f"""
  <header class="m-topbar">
    <div class="m-brand">重要ニュース × 影響銘柄</div>
    <div class="m-updated">{generated_at[5:]} 更新</div>
  </header>"""

    return f"""
<div id="mobile-app">
  <div class="m-screens">
    <section class="m-screen is-active" data-screen="home">
      <div class="m-bleed">{hero_html(data, now, "sp", header)}</div>
      {status_bar_html(data)}
      <div class="m-search-row">
        <input id="mSearchInput" type="search" placeholder="キーワード・銘柄名で絞り込み" class="m-search-input">
        <span class="m-active-filter" id="mActiveFilter">
          <span id="mActiveFilterText"></span>
          <button id="mClearFilter" type="button">解除</button>
        </span>
      </div>
      <h2 class="m-h2">ニュース一覧<span class="m-h2-count">{len(news)}件</span></h2>
      <div class="m-list" id="mNewsList">
        {''.join(mobile_news_row(n) for n in news) if news else f'<p class="m-empty">{empty_news_text(data)}</p>'}
      </div>
      <p class="m-empty" id="mNoResult" style="display:none">条件に一致するニュースはありません。絞り込みを緩めてください。</p>
    </section>

    <section class="m-screen" data-screen="materials">
      <h2 class="m-h2">つながっている材料</h2>
      <div class="m-list">
        {cluster_rows if cluster_rows else '<p class="m-empty">今回は複数ニュースにまたがる材料はありません</p>'}
      </div>

      <h2 class="m-h2">材料が集まっている銘柄</h2>
      <div class="m-list">
        {ranking_rows if ranking_rows else '<p class="m-empty">集計できる影響銘柄がありません</p>'}
      </div>

      <h2 class="m-h2">サマリー</h2>
      <div class="m-stat-row">
        <div class="m-stat"><span class="m-stat-n">{len(news)}</span><span class="m-stat-l">ニュース</span></div>
        <div class="m-stat"><span class="m-stat-n">{len(high_importance)}</span><span class="m-stat-l">重要度4以上</span></div>
        <div class="m-stat"><span class="m-stat-n">{data.get('counts', {}).get('stocks', 0)}</span><span class="m-stat-l">影響銘柄</span></div>
      </div>
      <h2 class="m-h2">検証の進み具合</h2>
      {verification_status_html(data.get("verification_status"))}
    </section>

    <section class="m-screen" data-screen="category">
      <h2 class="m-h2">カテゴリ別</h2>
      {category_sections if category_sections else '<p class="m-empty">表示できるカテゴリがありません</p>'}
    </section>

    <section class="m-screen" data-screen="settings">
      <h2 class="m-h2">設定</h2>
      <div class="m-settings-row"><span>最終更新</span><span>{generated_at}</span></div>
      <div class="m-settings-row"><span>ニュース件数</span><span>{len(news)}件</span></div>
      <button class="m-cta" onclick="mobileToggleTheme()">明暗を切り替え</button>
      <button class="m-cta" onclick="mobileShowDesktop()" style="margin-top:10px">PC版を表示</button>
      <p class="m-note">お気に入り、並べ替え、重要度での絞り込みは、PC版の画面で使えます。</p>
    </section>
  </div>

  <nav class="m-tabbar">
    <button class="m-tab is-active" data-tab="home" onclick="mobileGoTo('home')">{MOBILE_TAB_ICONS['home']}<i>ニュース</i></button>
    <button class="m-tab" data-tab="materials" onclick="mobileGoTo('materials')">{MOBILE_TAB_ICONS['materials']}<i>材料</i></button>
    <button class="m-tab" data-tab="category" onclick="mobileGoTo('category')">{MOBILE_TAB_ICONS['category']}<i>分類</i></button>
    <button class="m-tab" data-tab="settings" onclick="mobileGoTo('settings')">{MOBILE_TAB_ICONS['settings']}<i>設定</i></button>
  </nav>
</div>
<button id="m-back-btn" onclick="mobileShowMobile()">{MOBILE_TAB_ICONS['home']}モバイル表示に戻る</button>
<button id="m-top-btn" onclick="mobileScrollToTop()" aria-label="上へ戻る">
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 19V6M6 11l6-6 6 6" stroke-linecap="round" stroke-linejoin="round"/></svg>
</button>"""


def hero_story(news):
    """最初の画面に置く1件。重要度がいちばん高いもののうち、最も新しいもの。"""
    return max(news, key=lambda n: (n.get("importance") or 0, n.get("published_ts") or 0), default=None)


def hero_html(data, now, kind, header, foot=""):
    """最初の画面(黒い回廊)。奥の面の縁の色は、そのニュースの影響の向きを示す。

    kindは"pc"(横長)か"sp"(縦長)。画像はassets/に置く(作り方はdesign/README.md)。
    """
    story = hero_story(data.get("news", []))
    direction = ""
    if story:
        impacts = story.get("impacts", [])
        pos = [i["name"] for i in impacts if i["direction"] == "positive"]
        neg = [i["name"] for i in impacts if i["direction"] == "negative"]
        names, cls, label = (pos, "up", "▲ 追い風") if len(pos) >= len(neg) else (neg, "down", "▼ 逆風")
        direction = {"up": "positive", "down": "negative"}[cls] if names else ""
        # スマホは枠が狭いので1社だけ。--nは1行に収まる文字の大きさを決めるための文字数
        lead_names = names[:1 if kind == "sp" else 2]
        rest = f"<span> ほか{len(names) - len(lead_names)}銘柄</span>" if len(names) > len(lead_names) else ""
        impact = (f'<span class="hero-impact" style="--n:{max(map(len, lead_names))}"><b class="{cls}">{label}</b>{"、".join(f"<span>{esc(x)}</span>" for x in lead_names)}{rest}</span>'
                  if names else "")
        length = len(story["title"])
        size = "l" if length <= 28 else "m" if length <= 46 else "s"
        lead = f"""
      <a class="hero-lead" href="{esc(story['url'])}" target="_blank" rel="noopener">
        <span class="hero-note"><span>重要度が最も高いニュース</span><span class="time" data-ts="{int(story.get('published_ts') or 0)}">{esc(_relative(story.get('published_at'), now))}</span><span>{esc(story.get('source', ''))}</span></span>
        <span class="hero-title" data-size="{size}">{esc(story['title'])}</span>
        {impact}
      </a>"""
    else:
        lead = f'<p class="hero-lead">{empty_news_text(data)}</p>'
    size_attr = 'width="1600" height="1000"' if kind == "pc" else 'width="800" height="1300"'
    return f"""
<div class="hero hero-{kind}">
  <div class="hero-stage" data-lights="assets/hero-{kind}-lights.webp">
    <img src="assets/hero-{kind}.webp" alt="" {size_attr} decoding="async">
    <div class="hero-door" data-direction="{direction}">{lead}</div>
  </div>
  {header}{foot}
</div>"""


def build_html(data):
    now = datetime.now(JST)
    news = data.get("news", [])
    categories = data.get("categories", [])
    counts = data.get("counts", {})

    cards = "".join(news_card_html(n, now) for n in news) or f'<p class="empty">{empty_news_text(data)}</p>'
    sample_banner = (
        '<div class="notice sample-banner"><b>これはサンプルデータで生成した表示確認用のページです。</b>'
        '掲載されている見出しは実際のニュースではありません。</div>'
        if data.get("status") == "sample" else ""
    )
    llm_note = (
        "見出しの要約・波及コメントは生成AIによる補強を含みます。"
        if data.get("llm_used") else
        "今回は生成AIによる補強なし(キーワードルールのみ)で生成しています。"
    )
    header = f"""
<header class="site">
  <h1>重要ニュース × 影響銘柄</h1>
  {market_bar_html(data.get('market', []), data.get('market_status'))}
  <button id="themeToggle" class="quiet-btn" type="button">明暗を切り替え</button>
</header>"""
    foot = f"""
  <div class="hero-foot">
    {status_bar_html(data) or '<span></span>'}
    <div class="hero-counts"><span><b>{counts.get('news', 0)}</b>件のニュース</span>
      <span><b>{counts.get('high_importance', 0)}</b>件が重要度4以上</span>
      <span><b>{counts.get('stocks', 0)}</b>銘柄に影響の可能性</span></div>
  </div>"""

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="日本株に影響しうる重要ニュースと、その影響が出うる銘柄をまとめた自動更新サイト">
<meta name="theme-color" content="#010204">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="株ニュース">
<link rel="apple-touch-icon" href="apple-touch-icon.png">
<link rel="icon" href="icon-192.png">
<link rel="manifest" href="manifest.json">
<title>重要ニュース × 影響銘柄 | 日本株ニュースインパクト</title>
<script>try{{if(localStorage.getItem('news_theme')==='light'){{document.documentElement.setAttribute('data-theme','light');}}}}catch(e){{}}
if(window.matchMedia && !matchMedia('(prefers-reduced-motion: reduce)').matches){{document.documentElement.classList.add('lights-off');}}</script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=LINE+Seed+JP:wght@400;700;800&display=swap" rel="stylesheet">
<style>{CSS}</style>
</head>
<body>
{mobile_app_html(data, now)}
<div id="desktop-view">
<div class="scroll-progress" id="scrollProgress"></div>
{hero_html(data, now, "pc", header, foot)}

<div class="wrap">
  <div class="controls">
    <div class="filter-row">{category_filter_html(categories, news)}<button class="back-top" id="backTop" type="button">最初の画面へ戻る</button></div>
    <div class="search-row">
      <input id="searchInput" type="search" placeholder="キーワード・銘柄名・証券コードで絞り込み(例: 半導体 8035)">
      <select id="minStars">
        <option value="0">重要度すべて</option>
        <option value="3">重要度3以上</option>
        <option value="4">重要度4以上</option>
        <option value="5">重要度5のみ</option>
      </select>
      <select id="sortSelect">
        <option value="new">新着順</option>
        <option value="importance">重要度順</option>
      </select>
      <button id="favOnlyToggle" class="filter-chip fav-toggle" type="button">お気に入りのみ</button>
      <button id="futureOnlyToggle" class="filter-chip future-toggle" type="button">先行情報のみ</button>
      <span class="active-filter" id="activeFilter">
        <span id="activeFilterText"></span>
        <button id="clearCode" type="button">解除</button>
      </span>
    </div>
  </div>

  <div class="layout">
    <main>
      {sample_banner}
      <div class="notice">
        <b>投資助言ではありません。</b> 各ニュースの「影響が出うる銘柄」は、キーワードルールにもとづく
        機械的な関連付けであり、株価の値動きを保証するものではありません。{esc(llm_note)}
      </div>
      {cards}
      <p class="no-result" id="noResult">条件に一致するニュースはありません。絞り込みを緩めてください。</p>
      <footer>
        <p>{DISCLAIMER}</p>
        <p>情報源: Google ニュース RSS (news.google.com) / 株価リンク: Yahoo!ファイナンス。
          各情報の著作権は提供元に帰属します。</p>
        <p>以前のテクニカル指標つきデイトレードダッシュボードは
          <a href="dashboard.html">dashboard.html</a> に残しています。</p>
        <p>生成日時: {esc(data.get('generated_iso', ''))} ・ {esc(data.get('status_message', ''))}</p>
      </footer>
    </main>
    <aside class="side">
      <div class="panel">
        <h2>つながっている材料</h2>
        <p class="panel-desc">見出しが違っても、同じテーマに反応しているニュースをまとめています。</p>
        {cluster_html(data.get('clusters', []))}
      </div>
      <div class="panel">
        <h2>材料が集まっている銘柄</h2>
        <p class="panel-desc">影響銘柄として挙がった回数と方向です。銘柄を押すと、関係するニュースだけに絞り込みます。</p>
        {ranking_html(data.get('stock_ranking', []))}
      </div>
      <div class="panel">
        {verification_status_html(data.get("verification_status"))}
      </div>
      <div class="panel">
        <h2>このページの作り方</h2>
        <p class="panel-desc">
          Google ニュースRSSの見出しを収集 → 重複を束ねて重要度を採点 → キーワードルール
          (newssite/data/rules.json)で「影響が出うる銘柄」を紐づけ → このページを生成、という流れです。
          銘柄やルールは <code>newssite/data/stocks.json</code> と <code>newssite/data/rules.json</code> を
          編集するだけで変更できます。
        </p>
      </div>
    </aside>
  </div>
</div>
</div><!-- /#desktop-view -->
{HERO_JS}
{JS}
{STATUS_BAR_JS}
{MOTION_JS}
</body>
</html>
"""


def render_to_file(data, out_path):
    html_text = build_html(data)
    statefile.write_text(out_path, html_text)
    return html_text


def load_and_render(news_json_path, out_path):
    with open(news_json_path, encoding="utf-8") as f:
        data = json.load(f)
    return render_to_file(data, out_path)
