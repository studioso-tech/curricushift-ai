"""利用者単位のコスト台帳と、1日あたりの上限。

なぜ必要か:
    生成にはお金がかかる。Veo の6秒動画1本が $0.90、挿絵が $0.02（実測）。
    上限が無いと、URL を知った誰かが動画を回し続けるだけで請求が伸びる。
    有料化する場合はさらに深刻で、**払った人ほど損失が増える**構造になる。

    そこで「誰が」「何に」「いくら使ったか」を記録し、使う前に上限を確認する。

三層で守る:
    1. 利用者ごとの1日上限   — 一人が使いすぎないようにする
    2. 全体の1日上限         — 何人来ても請求が青天井にならない最後の砦
    3. 記録                   — 後から誰が何に使ったか追える

    2 が本命。1 だけだと、識別子を変えられれば素通りする。

先に確保してから使う:
    生成してから記録すると、上限を越えた分を後追いで知ることになる。
    トランザクションで先に枠を確保し、失敗したら返す。

外部への写し:
    Firestore が正で、Google スプレッドシートは読むための写し。
    シートへの書き込みに失敗しても、生成も記録も止めない。
    通知のために本業を落とさない。
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from google.cloud import firestore

from app.firestore_client import get_client

logger = logging.getLogger("curricushift.ledger")

# --- 上限（USD / 日） -------------------------------------------------------
#
# Veo の6秒動画が $0.90 なので、利用者あたり $1.00 は「動画1本＋軽いものを一通り」。
# 全体 $10.00 は、最悪でも1日 1,500円程度に収まる水準。
# 収録や審査で足りなければ環境変数で上げる。
DAILY_USD_PER_SUBJECT = float(os.getenv("DAILY_USD_PER_SUBJECT", "1.00"))
DAILY_USD_GLOBAL = float(os.getenv("DAILY_USD_GLOBAL", "10.00"))

# --- 操作ごとの想定コスト（USD） -------------------------------------------
#
# veo / illustration は実測値（media/cost_log.jsonl）。
# それ以外はトークン数からの概算で、正確な実費ではない。
# 上限判定に使う数字なので、**迷ったら高めに置く**。安く見積もると素通りする。
ESTIMATES: dict[str, float] = {
    "veo": 0.90,           # 6秒。実測
    "illustration": 0.02,  # 実測
    "diagram": 0.005,
    "briefing": 0.05,
    "ingest": 0.05,
    "build": 0.03,
    "mutate": 0.02,
    "quiz": 0.010,
    "grade": 0.002,
    "cards": 0.010,
    "media_plan": 0.010,   # ステップ数ぶんの短い判断
}


def estimate(kind: str) -> float:
    return ESTIMATES.get(kind, 0.01)


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _day_ref(day: str):
    return get_client().collection("ledger").document(day)


class BudgetExceeded(Exception):
    """上限に達したので実行しない。

    scope は "subject"（その人が使いすぎ）か "global"（全体で使いすぎ）。
    どちらかで学習者への伝え方が変わるため、区別して持つ。
    """

    def __init__(self, scope: str, spent: float, cap: float):
        self.scope = scope
        self.spent = spent
        self.cap = cap
        super().__init__(f"{scope} の1日上限に達しました（${spent:.2f} / ${cap:.2f}）")


def reserve(subject: str, kind: str, usd: float | None = None) -> float:
    """使う前に枠を確保する。上限を越えていれば BudgetExceeded。

    Returns:
        確保した金額（USD）。解放や記録に使う。
    """
    amount = estimate(kind) if usd is None else usd
    day = _today()
    ref = _day_ref(day)
    db = get_client()

    @firestore.transactional
    def _txn(txn):
        snap = ref.get(transaction=txn)
        data = snap.to_dict() if snap.exists else {}
        total = float(data.get("total_usd", 0.0))
        subjects = data.get("subjects", {})
        mine = float(subjects.get(subject, 0.0))

        # 全体を先に見る。ここが最後の砦なので、個人の枠より優先して弾く。
        if total + amount > DAILY_USD_GLOBAL:
            raise BudgetExceeded("global", total, DAILY_USD_GLOBAL)
        if mine + amount > DAILY_USD_PER_SUBJECT:
            raise BudgetExceeded("subject", mine, DAILY_USD_PER_SUBJECT)

        subjects[subject] = mine + amount
        txn.set(ref, {"day": day, "total_usd": total + amount, "subjects": subjects})

    _txn(db.transaction())
    return amount


def release(subject: str, amount: float) -> None:
    """確保した枠を返す。生成が失敗したときに呼ぶ。

    失敗した生成でユーザーの枠を食わせない。ここを忘れると、
    エラーが続いた利用者ほど早く上限に達することになる。
    """
    ref = _day_ref(_today())
    db = get_client()

    @firestore.transactional
    def _txn(txn):
        snap = ref.get(transaction=txn)
        if not snap.exists:
            return
        data = snap.to_dict()
        subjects = data.get("subjects", {})
        subjects[subject] = max(0.0, float(subjects.get(subject, 0.0)) - amount)
        txn.set(ref, {
            "day": _today(),
            "total_usd": max(0.0, float(data.get("total_usd", 0.0)) - amount),
            "subjects": subjects,
        })

    try:
        _txn(db.transaction())
    except Exception as exc:  # 返却の失敗で本処理を壊さない
        logger.warning("枠の返却に失敗: %s", exc)


def record(
    subject: str,
    kind: str,
    usd: float,
    *,
    curriculum_id: str = "",
    node_id: str = "",
    detail: str = "",
) -> dict[str, Any]:
    """1件を台帳に残し、外部へ写す。"""
    day = _today()
    entry = {
        "at": datetime.now(timezone.utc).isoformat(),
        "day": day,
        "subject": subject,
        "kind": kind,
        "usd": round(usd, 6),
        "curriculum_id": curriculum_id,
        "node_id": node_id,
        "detail": detail,
    }
    try:
        _day_ref(day).collection("entries").add(entry)
    except Exception as exc:
        logger.warning("台帳への記録に失敗: %s", exc)

    # ここから先は「読むための写し」。落ちても本処理は続ける。
    try:
        from app import notify

        notify.append_row(entry)
        notify.maybe_alert(subject)
    except Exception as exc:
        logger.warning("外部への写しに失敗: %s", exc)

    return entry


def usage(day: str | None = None) -> dict[str, Any]:
    """その日の使用状況。画面と運用の確認用。"""
    day = day or _today()
    snap = _day_ref(day).get()
    data = snap.to_dict() if snap.exists else {}
    subjects = data.get("subjects", {})
    return {
        "day": day,
        "total_usd": round(float(data.get("total_usd", 0.0)), 4),
        "global_cap_usd": DAILY_USD_GLOBAL,
        "per_subject_cap_usd": DAILY_USD_PER_SUBJECT,
        "subject_count": len(subjects),
        "top_subjects": sorted(
            ({"subject": s, "usd": round(float(v), 4)} for s, v in subjects.items()),
            key=lambda x: -x["usd"],
        )[:10],
    }


def subject_usage(subject: str, day: str | None = None) -> dict[str, Any]:
    """その人の使用状況。残りいくら使えるかを画面に出すため。"""
    day = day or _today()
    snap = _day_ref(day).get()
    data = snap.to_dict() if snap.exists else {}
    spent = float(data.get("subjects", {}).get(subject, 0.0))
    return {
        "day": day,
        "spent_usd": round(spent, 4),
        "cap_usd": DAILY_USD_PER_SUBJECT,
        "remaining_usd": round(max(0.0, DAILY_USD_PER_SUBJECT - spent), 4),
    }


__all__ = [
    "BudgetExceeded",
    "reserve",
    "release",
    "record",
    "estimate",
    "usage",
    "subject_usage",
    "ESTIMATES",
    "DAILY_USD_PER_SUBJECT",
    "DAILY_USD_GLOBAL",
]
