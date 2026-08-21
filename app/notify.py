"""台帳の外部への写し ― Google スプレッドシートへの記載と、メール通知。

ホームページ側の「受信箱」と同じ考え方にしてある。
起きたことがスプレッドシートに1行ずつ積まれ、節目でメールが届く。

設計上の判断:

1件ごとにメールを送らない:
    生成のたびにメールを出すと、1日で数十通になり、本当に見るべき通知が
    埋もれる。メールは「閾値を越えたとき」だけにして、明細はシートで見る。
    受信箱を無意味にしないための線引き。

メールは既定で送らない:
    RESEND_API_KEY と ADMIN_EMAIL が両方そろって初めて送信する。
    未設定なら send_mail は何もせず False を返す。
    販売しないうちは通知が要らないため、設定しないことが既定の状態。

シートは写しであって正ではない:
    正は Firestore。シートへの書き込みが失敗しても、生成も課金記録も止めない。
    通知の都合で本業を落とすことがあってはならない。

認証:
    Cloud Run のサービスアカウントで Sheets API を呼ぶ。
    対象のスプレッドシートを、そのサービスアカウントのメールアドレスに対して
    **編集者として共有**しておく必要がある。共有を忘れると 403 になる。
"""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("curricushift.notify")

SHEET_ID = os.getenv("COST_SHEET_ID", "")
SHEET_RANGE = os.getenv("COST_SHEET_RANGE", "A:H")  # シート名を書かない＝先頭シート

RESEND_URL = "https://api.resend.com/emails"
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "")
MAIL_FROM = os.getenv("MAIL_FROM", "Wayfinder <onboarding@resend.dev>")

# 全体の1日上限に対して、この割合を越えたら知らせる。
# 100% だけだと「止まってから気づく」ことになるので、手前でも一度出す。
ALERT_RATIOS = (0.5, 1.0)

_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def _access_token() -> str:
    import google.auth
    from google.auth.transport.requests import Request

    creds, _ = google.auth.default(scopes=_SCOPES)
    creds.refresh(Request())
    return creds.token


def append_row(entry: dict[str, Any]) -> bool:
    """1件をスプレッドシートへ追記する。

    Returns:
        書けたら True。設定が無い、または失敗したら False（例外は投げない）。
    """
    if not SHEET_ID:
        return False

    row = [
        entry.get("at", ""),
        entry.get("day", ""),
        entry.get("subject", ""),
        entry.get("kind", ""),
        entry.get("usd", 0),
        entry.get("curriculum_id", ""),
        entry.get("node_id", ""),
        entry.get("detail", ""),
    ]
    url = (
        f"https://sheets.googleapis.com/v4/spreadsheets/{SHEET_ID}"
        f"/values/{urllib.parse.quote(SHEET_RANGE)}:append"
        "?valueInputOption=USER_ENTERED&insertDataOption=INSERT_ROWS"
    )
    req = urllib.request.Request(
        url,
        data=json.dumps({"values": [row]}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {_access_token()}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return res.status == 200
    except Exception as exc:
        logger.warning("スプレッドシートへの追記に失敗: %s", exc)
        return False


def send_mail(subject: str, body: str) -> bool:
    """Resend でメールを送る。ホームページ側と同じ経路。"""
    if not RESEND_API_KEY or not ADMIN_EMAIL:
        return False

    payload = {
        "from": MAIL_FROM,
        "to": [ADMIN_EMAIL],
        "subject": subject,
        "text": body,
    }
    req = urllib.request.Request(
        RESEND_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return res.status in (200, 201)
    except Exception as exc:
        logger.warning("メール送信に失敗: %s", exc)
        return False


def _alert_ref(day: str, ratio: float):
    from app.firestore_client import get_client

    return get_client().collection("ledger").document(day) \
        .collection("alerts").document(f"r{int(ratio * 100)}")


def maybe_alert(latest_subject: str = "") -> None:
    """閾値を越えていたら、その日に一度だけ知らせる。

    同じ閾値で何度も送らないよう、送った記録を Firestore に残す。
    ここを省くと、上限に張り付いた日に数十通届く。
    """
    from app import ledger

    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    state = ledger.usage(day)
    total = state["total_usd"]
    cap = state["global_cap_usd"]
    if cap <= 0:
        return

    for ratio in ALERT_RATIOS:
        if total < cap * ratio:
            continue
        ref = _alert_ref(day, ratio)
        try:
            if ref.get().exists:      # 送信済み
                continue
            ref.set({"sent_at": datetime.now(timezone.utc).isoformat(), "total_usd": total})
        except Exception as exc:
            logger.warning("通知状態の記録に失敗: %s", exc)
            continue

        top = "\n".join(
            f"  {s['subject'][:24]}  ${s['usd']:.3f}" for s in state["top_subjects"][:5]
        )
        reached = "上限に達しました" if ratio >= 1.0 else f"上限の{int(ratio * 100)}%を超えました"
        send_mail(
            f"[Wayfinder] 本日の生成コストが{reached}（${total:.2f} / ${cap:.2f}）",
            f"""本日（{day} UTC）の生成コストが{reached}。

  合計      ${total:.2f}
  上限      ${cap:.2f}
  利用者数  {state['subject_count']}

使用の多い順:
{top or '  （なし）'}

上限に達している場合、新しい生成は受け付けていません。
続ける必要があれば、環境変数 DAILY_USD_GLOBAL を上げて再デプロイしてください。

明細はスプレッドシートに1行ずつ記録されています。
""",
        )


__all__ = ["append_row", "send_mail", "maybe_alert", "SHEET_ID", "ADMIN_EMAIL"]
