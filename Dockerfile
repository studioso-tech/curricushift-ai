# CurricuShift AI — Cloud Run 用イメージ
#
# 設計上の注意:
#   - certs/ は COPY しない。ローカル開発機の TLS 傍受対策は Cloud Run では不要で、
#     app/local_tls.py はバンドル不在時に自動で no-op になる。
#   - media/ は同梱する。Veo で生成済みの概念解説動画を、デプロイ直後から
#     再生できるようにするため（審査員が触ってすぐ動く状態にする）。

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 依存を先に入れてレイヤーキャッシュを効かせる
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY media/ ./media/

# Cloud Run は PORT を渡してくる。ローカルでは 8080 を既定にする。
ENV PORT=8080

# SSE を長時間つないだままにするため、graceful shutdown に上限を置く。
# これが無いとインスタンス終了が待たされ、リビジョン切替が遅くなる。
CMD exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port ${PORT} \
    --timeout-graceful-shutdown 5
