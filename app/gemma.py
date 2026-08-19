"""Gemma 4 への薄いクライアント。2系統を自動で選ぶ。

なぜ Gemma を使うか:
    理解度クイズの採点のように「短く・速く・大量に」走る判定は、
    主力の Gemini で回すと待ち時間もコストも過剰になる。
    軽量モデルへ逃がすのが素直で、構成としても説明が付く。

なぜ2系統いるか:
    - Cloud Run 上では localhost に Ollama は居ない。Vertex AI MaaS を使う。
    - 開発機では Ollama がローカルに常駐している。こちらを使えばクラウドの
      枠を消費せず、レイテンシも小さい。

    どちらを使うかは環境で決まるので、呼び出し側は意識しない。

Vertex AI MaaS の注意:
    gemma-4-26b-a4b-it-maas は **global エンドポイントでのみ利用可能**。
    us-central1 を指定すると FAILED_PRECONDITION で弾かれる
    （「in region 'us-central1' is only available via global endpoint」）。
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache

logger = logging.getLogger("curricushift.gemma")

VERTEX_MODEL = "gemma-4-26b-a4b-it-maas"
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gemma4:e4b")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")

# 採点のような短い判定を想定した上限。伸ばすと待ち時間がそのまま伸びる。
MAX_OUTPUT_TOKENS = 512

# 明示指定: "ollama" | "vertex" | "auto"（既定）
BACKEND = os.getenv("GEMMA_BACKEND", "auto").lower()


@lru_cache(maxsize=1)
def _ollama_available() -> bool:
    """ローカルに Ollama が居て、目的のモデルが入っているか。

    起動していない環境で毎回タイムアウトを待つと体感が悪いので、
    プロセス内で一度だけ確かめて結果を使い回す。
    """
    if BACKEND == "vertex":
        return False
    try:
        import urllib.request
        import json as _json

        with urllib.request.urlopen(f"{OLLAMA_HOST}/api/tags", timeout=1.5) as res:
            names = [m.get("name", "") for m in _json.load(res).get("models", [])]
        # "gemma4:e4b" と "gemma4" のどちらの書き方でも拾う
        stem = OLLAMA_MODEL.split(":")[0]
        return any(n == OLLAMA_MODEL or n.split(":")[0] == stem for n in names)
    except Exception:
        return False


def backend() -> str:
    """実際に使うバックエンド名を返す。ログや画面表示用。"""
    if BACKEND in ("ollama", "vertex"):
        return BACKEND
    return "ollama" if _ollama_available() else "vertex"


@lru_cache(maxsize=1)
def _vertex_client():
    from google import genai

    from app.config import settings

    # Gemma の MaaS は global エンドポイントのみ
    return genai.Client(vertexai=True, project=settings.project_id, location="global")


def _generate_ollama(prompt: str, *, temperature: float, json_mode: bool) -> str:
    import json as _json
    import urllib.request

    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": temperature, "num_predict": MAX_OUTPUT_TOKENS},
    }
    if json_mode:
        payload["format"] = "json"

    req = urllib.request.Request(
        f"{OLLAMA_HOST}/api/generate",
        data=_json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as res:
        return _json.load(res).get("response", "")


def _generate_vertex(prompt: str, *, temperature: float, json_mode: bool) -> str:
    """Vertex AI MaaS の Gemma。

    MaaS は共有枠のため 429（throttled / queue is full）が混ざる。
    実測で 5回中1回。一度だけ間を置いて叩き直す。
    """
    import time

    from google.genai import types

    config = types.GenerateContentConfig(
        temperature=temperature,
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )
    if json_mode:
        # Gemma は response_schema に対応しないため、JSON は指示で促す。
        # 呼び出し側で必ずパース失敗に備えること。
        config.response_mime_type = "application/json"

    last: Exception | None = None
    for attempt in range(2):
        try:
            response = _vertex_client().models.generate_content(
                model=VERTEX_MODEL, contents=prompt, config=config
            )
            return response.text or ""
        except Exception as exc:  # 429 は文字列で判定するしかない
            last = exc
            if "429" not in str(exc) and "RESOURCE_EXHAUSTED" not in str(exc):
                raise
            if attempt == 0:
                logger.warning("Gemma MaaS が混雑（429）。1.5秒待って再試行します。")
                time.sleep(1.5)
    raise last  # type: ignore[misc]


def _generate_gemini(prompt: str, *, temperature: float, json_mode: bool) -> str:
    """最後の受け皿。Gemma が両方だめでも採点だけは通す。

    採点はデモの中で目に見える機能なので、ここで落とすと
    「実装したが動かない」に見える。主力モデルで確実に返す。
    """
    from google import genai
    from google.genai import types

    from app.config import settings

    client = genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )
    config = types.GenerateContentConfig(
        temperature=temperature, max_output_tokens=MAX_OUTPUT_TOKENS
    )
    if json_mode:
        config.response_mime_type = "application/json"
    response = client.models.generate_content(
        model=settings.gemini_model, contents=prompt, config=config
    )
    return response.text or ""


def warmup() -> None:
    """Ollama にモデルを載せておく。

    初回呼び出しは 8.9GB の展開で 135秒かかる（実測）。
    ウォーム後は 3〜8秒。デモの最中に初回を引くと事故になるため、
    起動時に空打ちして温めておく。
    """
    if backend() != "ollama":
        return
    try:
        _generate_ollama("ok", temperature=0.0, json_mode=False)
        logger.info("Ollama をウォームアップしました（%s）", OLLAMA_MODEL)
    except Exception as exc:
        logger.warning("Ollama のウォームアップに失敗: %s", exc)


def generate_with_backend(
    prompt: str, *, temperature: float = 0.1, json_mode: bool = False
) -> tuple[str, str]:
    """Gemma に短い判定を投げ、(応答, 実際に応答したバックエンド) を返す。

    Ollama（ローカル） → Vertex AI MaaS → Gemini の順に落ちる。

    「実際に応答した方」を返すのが要点。呼び出し前に backend() を読んで
    それを記録すると、フォールバックが起きたときに画面へ嘘が出る
    （ローカルが落ちて Vertex が答えたのに「ollama で採点」と表示される）。
    """
    if backend() == "ollama":
        try:
            return _generate_ollama(prompt, temperature=temperature, json_mode=json_mode), "ollama"
        except Exception as exc:
            logger.warning("Ollama 呼び出しに失敗、Vertex へ切り替えます: %s", exc)

    try:
        return _generate_vertex(prompt, temperature=temperature, json_mode=json_mode), "vertex-gemma"
    except Exception as exc:
        logger.warning("Gemma MaaS に到達できず、Gemini へ切り替えます: %s", exc)
        return _generate_gemini(prompt, temperature=temperature, json_mode=json_mode), "gemini"


def generate(prompt: str, *, temperature: float = 0.1, json_mode: bool = False) -> str:
    """バックエンド名が要らない場合の入口。"""
    return generate_with_backend(prompt, temperature=temperature, json_mode=json_mode)[0]


__all__ = [
    "generate",
    "backend",
    "VERTEX_MODEL",
    "OLLAMA_MODEL",
    "OLLAMA_HOST",
    "MAX_OUTPUT_TOKENS",
]
