#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同じ政策の続報(9/1発表→9/3補助金対象→9/8正式決定)に、安定した
policy_event_id を割り当てる(政策ライフサイクル管理)。

[FACTUAL LAYER] policy_event_id は「これは同じ政策インスタンスの更新か、
別の政策か」という識別情報でしかない。ここでの判定結果を理由に
score/direction/primary_theme を書き換えたり、更新回数ぶんスコアを
加算したりしない(束ねることと強く評価することは別処理のまま)。

継続(=同じ policy_event_id)とみなす条件(両方満たす必要がある):
  - 直近の更新から LIFECYCLE_WINDOW_DAYS 日以内
  - 政策成熟度(policy_maturity)が退行していない(検討→パブコメ→法案成立…
    と進む方向のみ。どちらかがNone=成熟度キーワード不一致なら、判定材料が
    無いだけなので継続を妨げない)
どちらか崩れれば「別の政策」とみなし、新しい policy_event_id を発行する。

既知の限界: 同じテーマ・同じキーワードで、成熟度が退行せず、かつ
LIFECYCLE_WINDOW_DAYS 以内に発生した「本当に別の政策」はキーワードだけの
判定エンジンでは区別できない。誤って束ねる可能性が残ることは認識した上で、
少なくとも「日付が離れている」「話が後戻りしている」という明確な別物の
シグナルがあるケースだけは確実に分離する、という保守的な設計にしている。

ライフサイクル状態(ユーザー提案2026-09-13、実装済み):
「同じpolicy_event_idかどうか」に加えて、NEW(新規発表)/UPDATE(続報)/
MATURED(制度成立)/CLOSED(施策実施済み、またはLIFECYCLE_WINDOW_DAYS経過で
追跡終了)のライフサイクル状態をresolve_policy_event_id()の戻り値と
active[key]エントリに持たせる。①(織り込み済み検知)②(政策→業績距離)
③(競合比較)と連携しやすくなる(「今どの段階の政策か」を一目で示せる)。

状態の判定は impact.policy_to_earnings_stage() が使う政策成熟度の閾値と
揃えてある(<75=検討〜法案提出はNEW/UPDATE、75以上=法案成立・予算成立を
「制度成立」とみなしMATURED、100=施策実施済みをCLOSED)。CLOSEDはこの他に、
新しい続報が来ないままLIFECYCLE_WINDOW_DAYS経過した場合にもsweep_expired()
で遷移する(resolve_policy_event_id()は該当ニュースが来た時にしか呼ばれない
ため、無音のまま追跡終了するケースは毎回のパイプライン実行時に一括で
検知する必要がある。analyze.py参照)。
"""
from datetime import datetime
from pathlib import Path

from . import statefile

DATA_DIR = Path(__file__).resolve().parent / "data"
REGISTRY_PATH = DATA_DIR / "policy_event_registry.json"

LIFECYCLE_WINDOW_DAYS = 30

STATE_NEW = "NEW"
STATE_UPDATE = "UPDATE"
STATE_MATURED = "MATURED"
STATE_CLOSED = "CLOSED"

# impact.policy_to_earnings_stage()の閾値(<75=検討〜法案提出、100=施策実施済み)
# と揃えてある。
MATURED_THRESHOLD = 75
CLOSED_THRESHOLD = 100


def _derive_state(max_maturity, is_new):
    if max_maturity is not None and max_maturity >= CLOSED_THRESHOLD:
        return STATE_CLOSED
    if max_maturity is not None and max_maturity >= MATURED_THRESHOLD:
        return STATE_MATURED
    return STATE_NEW if is_new else STATE_UPDATE


def _load_registry(path=REGISTRY_PATH):
    data = statefile.load_json(path, {})
    data.setdefault("active", {})
    data.setdefault("_seq", {})
    return data


def _save_registry(registry, path=REGISTRY_PATH):
    statefile.save_json(path, registry, indent=1)


def _days_between(day_a, day_b):
    fmt = "%Y-%m-%d"
    return abs((datetime.strptime(day_b, fmt) - datetime.strptime(day_a, fmt)).days)


def _mint_id(theme_id, day, seq):
    return f"{theme_id}-{day.replace('-', '')}-{seq:02d}"


def resolve_policy_event_id(registry, theme_id, matched_keyword, maturity_score, title, day):
    """1件のニュース(の代表テーマ)に対して policy_event_id を解決する。

    registry はこの関数が破壊的に更新する(呼び出し側は同じ registry を
    使い回すこと)。戻り値は (policy_event_id, is_update, first_seen, state)。
    """
    active = registry.setdefault("active", {})
    key = f"{theme_id}||{matched_keyword or ''}"
    entry = active.get(key)

    if entry:
        gap_days = _days_between(entry["last_seen"], day)
        regressed = (
            maturity_score is not None
            and entry.get("max_maturity") is not None
            and maturity_score < entry["max_maturity"]
        )
        if gap_days <= LIFECYCLE_WINDOW_DAYS and not regressed:
            entry["last_seen"] = day
            entry["update_count"] = entry.get("update_count", 1) + 1
            if maturity_score is not None:
                entry["max_maturity"] = max(entry.get("max_maturity") or 0, maturity_score)
            entry.setdefault("titles", []).append(title)
            entry["titles"] = entry["titles"][-10:]
            entry["state"] = _derive_state(entry["max_maturity"], is_new=False)
            return entry["policy_event_id"], True, entry["first_seen"], entry["state"]

    seq = registry.setdefault("_seq", {})
    n = seq.get(theme_id, 0) + 1
    seq[theme_id] = n
    new_entry = {
        "policy_event_id": _mint_id(theme_id, day, n),
        "first_seen": day,
        "last_seen": day,
        "max_maturity": maturity_score,
        "update_count": 1,
        "titles": [title],
        "state": _derive_state(maturity_score, is_new=True),
    }
    active[key] = new_entry
    return new_entry["policy_event_id"], False, new_entry["first_seen"], new_entry["state"]


def sweep_expired(registry, today):
    """新しい続報が来ないままLIFECYCLE_WINDOW_DAYS経過したactiveエントリをCLOSEDにする。

    resolve_policy_event_id()は該当テーマのニュースが実際に来た時にしか
    呼ばれないため、無音のまま追跡終了するケースはここで検知する必要がある。
    毎回のパイプライン実行時に(該当ニュースの有無に関わらず)呼ぶ想定。
    """
    active = registry.setdefault("active", {})
    for entry in active.values():
        if entry.get("state") == STATE_CLOSED:
            continue
        if _days_between(entry["last_seen"], today) > LIFECYCLE_WINDOW_DAYS:
            entry["state"] = STATE_CLOSED
    return registry
