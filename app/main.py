"""Cloud Run 上で動く FastAPI エントリポイント。

ステートレスに保ち、状態はすべて Firestore 側へ寄せる（疎結合構成）。
"""

from __future__ import annotations

from fastapi import FastAPI

from app.config import settings

app = FastAPI(
    title="CurricuShift AI",
    description="散らかった知識ストリームを自己変異するカリキュラムへ変える協調エージェント",
    version="0.1.0",
)


@app.get("/healthz")
def healthz() -> dict:
    """Cloud Run のヘルスチェック用。設定の読み込み確認も兼ねる。"""
    return {
        "status": "ok",
        "project": settings.project_id or "(unset)",
        "location": settings.location,
        "model": settings.gemini_model,
    }


# TODO(Phase 3): POST /curricula        資料投入 → 逆質問 → 初期DAG生成
# TODO(Phase 4): POST /curricula/{cid}/chat   発話 → ミューテーション適用
# TODO(Phase 5): GET  /curricula/{cid}/graph  グラフ取得（UI初期描画用）
