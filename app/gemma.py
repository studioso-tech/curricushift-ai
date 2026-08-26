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
import threading
from functools import lru_cache

logger = logging.getLogger("curricushift.gemma")

VERTEX_MODEL = "gemma-4-26b-a4b-it-maas"
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gemma4:e4b")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")

# 採点のような短い判定を想定した上限。伸ばすと待ち時間がそのまま伸びる。
MAX_OUTPUT_TOKENS = 512

# ローカル呼び出しの待ち時間の上限。
#
# ウォーム後は3〜8秒で返る。冷えていると 8.9GB の展開で2分以上かかることがある。
# ここを長く取ると「ローカルが冷えているだけ」でユーザーを2分待たせてしまう
# （実測: 120秒待ってから Vertex へ切り替わり、合計137秒かかった）。
# 短く切ってクラウドへ逃がす方が体感がよい。ウォームアップは別途行う。
OLLAMA_TIMEOUT_SEC = 25

# ウォームアップ時だけは待つ。ここで載せておけば以後が速い。
OLLAMA_WARMUP_TIMEOUT_SEC = 300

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


def _generate_ollama(
    prompt: str, *, temperature: float, json_mode: bool, timeout: float = OLLAMA_TIMEOUT_SEC
) -> str:
    import json as _json
    import urllib.request

    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": temperature, "num_predict": MAX_OUTPUT_TOKENS},
        # モデルをメモリに留めておく時間。既定は5分で、間が空くと再展開になる。
        "keep_alive": "30m",
    }
    if json_mode:
        payload["format"] = "json"

    req = urllib.request.Request(
        f"{OLLAMA_HOST}/api/generate",
        data=_json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return _json.load(res).get("response", "")


# 429 に当たったときの待ち時間（秒）。要素数＋1 が試行回数になる。
#
# 1.5秒×1回では足りなかった。混雑は数秒続くことがあり、実際に収録中
# （2026-08-26）に "The request queue is full" で Gemini まで落ちた。
# 諦めが早いと、安い Gemma で済む判定を毎回 Gemini に払うことになる。
#
# 採点は学習者が答えを書き終えた後の処理で、数秒の上乗せは許容できる。
# 上限を長く取りすぎると待たせるだけなので、合計 10.5 秒で切る。
_VERTEX_429_BACKOFF_SEC = (1.5, 3.0, 6.0)


def _generate_vertex(prompt: str, *, temperature: float, json_mode: bool) -> str:
    """Vertex AI MaaS の Gemma。

    MaaS は共有枠のため 429（throttled / queue is full）が混ざる。
    間を空けながら数回叩き直す。ここで粘るほど Gemini への転落が減る。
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
    for attempt in range(len(_VERTEX_429_BACKOFF_SEC) + 1):
        try:
            response = _vertex_client().models.generate_content(
                model=VERTEX_MODEL, contents=prompt, config=config
            )
            return response.text or ""
        except Exception as exc:  # 429 は文字列で判定するしかない
            last = exc
            if "429" not in str(exc) and "RESOURCE_EXHAUSTED" not in str(exc):
                raise
            if attempt < len(_VERTEX_429_BACKOFF_SEC):
                wait = _VERTEX_429_BACKOFF_SEC[attempt]
                logger.warning(
                    "Gemma MaaS が混雑（429）。%.1f秒待って再試行します（%d回目）。",
                    wait, attempt + 1,
                )
                time.sleep(wait)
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


# ウォームアップの進行状態。"cold" | "warming" | "warm" | "failed"
#
# 二重起動を防ぐために状態を持つ。ウォームアップの契機は複数ある
# （起動時・クイズ出題時）ので、素直に書くと 8.9GB の読み込みが
# 同時に走る。Ollama 側は直列化するため二重に時間を食うだけで得がない。
_warm_state = "cold"
_warm_lock = threading.Lock()


def warm_state() -> str:
    """今のウォームアップ状態。ログや画面表示用。"""
    return _warm_state


def warmup(*, background: bool = False) -> None:
    """Ollama にモデルを載せておく。

    初回呼び出しは 8.9GB の展開で 135秒かかる（実測）。ウォーム後は 3〜8秒。
    採点の最中に初回を引くと事故になるので、その手前で空打ちして温める。

    何度呼んでも安全。既に温まっている、あるいは別のスレッドが温めている
    間は即座に返る。
    """
    global _warm_state

    if backend() != "ollama":
        return

    with _warm_lock:
        # 失敗後は再挑戦させる。Ollama を後から起動した場合に拾えるように。
        if _warm_state in ("warming", "warm"):
            return
        _warm_state = "warming"

    def _run() -> None:
        global _warm_state
        try:
            _generate_ollama(
                "ok", temperature=0.0, json_mode=False, timeout=OLLAMA_WARMUP_TIMEOUT_SEC
            )
            _warm_state = "warm"
            logger.info("Ollama をウォームアップしました（%s）", OLLAMA_MODEL)
        except Exception as exc:
            _warm_state = "failed"
            logger.warning("Ollama のウォームアップに失敗: %s", exc)

    if background:
        # デーモンにして、温め切る前にサーバーを止めても抜けられるようにする
        threading.Thread(target=_run, name="gemma-warmup", daemon=True).start()
    else:
        _run()


def generate_with_backend(
    prompt: str, *, temperature: float = 0.1, json_mode: bool = False
) -> tuple[str, str]:
    """Gemma に短い判定を投げ、(応答, 実際に応答したバックエンド) を返す。

    Ollama（ローカル） → Vertex AI MaaS → Gemini の順に落ちる。

    「実際に応答した方」を返すのが要点。呼び出し前に backend() を読んで
    それを記録すると、フォールバックが起きたときに画面へ嘘が出る
    （ローカルが落ちて Vertex が答えたのに「ollama で採点」と表示される）。
    """
    global _warm_state

    # 読み込み中に本番の依頼を投げても、Ollama 側で順番待ちになるだけで
    # 結局その分待たされる。温まるまではクラウドへ回す方が速い。
    if backend() == "ollama" and _warm_state != "warming":
        try:
            out = _generate_ollama(prompt, temperature=temperature, json_mode=json_mode)
            _warm_state = "warm"
            return out, "ollama"
        except Exception as exc:
            logger.warning("Ollama 呼び出しに失敗、Vertex へ切り替えます: %s", exc)
            _warm_state = "cold"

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
    "generate_with_backend",
    "backend",
    "warmup",
    "warm_state",
    "VERTEX_MODEL",
    "OLLAMA_MODEL",
    "OLLAMA_HOST",
    "MAX_OUTPUT_TOKENS",
]
