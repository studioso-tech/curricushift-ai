"""レート制限（429）に当たったときの再試行。

なぜ要るか:
    Vertex AI は共有の枠で動いており、呼び続けると 429 RESOURCE_EXHAUSTED を返す。
    デモの収録中に実際に当たり、資料の取り込みが失敗した。
    審査員が続けて触ったときにも同じことが起きうる。

    1回落ちただけで「動かないプロダクト」に見えるのは損が大きい。
    少し待って掛け直せば、たいてい通る。

なぜ無制限に粘らないか:
    枠が本当に尽きているときに延々と待たせると、画面が固まったように見える。
    数回で諦め、呼び出し側に例外を返して、その旨を学習者へ伝える方がよい。

なぜ待ち時間を倍にしていくか:
    同時に落ちた複数の呼び出しが同じ間隔で再挑戦すると、また同時に殺到する。
    間隔を広げながら、少しばらつかせる。
"""

from __future__ import annotations

import logging
import random
import time
from typing import Callable, TypeVar

logger = logging.getLogger("curricushift.retry")

T = TypeVar("T")

MAX_ATTEMPTS = 4
BASE_WAIT = 2.0     # 秒。以降 2 → 4 → 8 と広げる
MAX_WAIT = 20.0


def _is_rate_limited(exc: Exception) -> bool:
    """429 かどうか。

    google-genai は例外クラスを細かく分けないため、文字列で見るしかない。
    コードだけで判定すると、別の 429 表現を取りこぼす。
    """
    text = str(exc)
    return "429" in text or "RESOURCE_EXHAUSTED" in text


def with_retry(fn: Callable[[], T], *, what: str = "生成") -> T:
    """429 のときだけ待って掛け直す。それ以外の失敗はそのまま投げる。

    Args:
        fn: 引数なしで呼べる形にして渡す。
        what: ログに出す名前。どの処理が詰まったか分かるようにする。
    """
    last: Exception | None = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            return fn()
        except Exception as exc:
            if not _is_rate_limited(exc):
                raise
            last = exc
            if attempt == MAX_ATTEMPTS - 1:
                break
            wait = min(MAX_WAIT, BASE_WAIT * (2 ** attempt))
            wait += random.uniform(0, wait * 0.3)   # 殺到を避けて散らす
            logger.warning("%s がレート制限に当たりました。%.1f 秒待って再試行 (%d/%d)",
                           what, wait, attempt + 2, MAX_ATTEMPTS)
            time.sleep(wait)

    logger.error("%s がレート制限のため %d 回とも失敗しました", what, MAX_ATTEMPTS)
    raise last  # type: ignore[misc]


def generate(client, *, what: str = "生成", **kwargs):
    """models.generate_content を 429 に強くして呼ぶ。

    呼び出し側は `_client().models.generate_content(...)` を
    `retry.generate(_client(), ...)` に置き換えるだけでよい。
    引数の並びには一切触らないので、置換で壊れる余地がない。
    """
    return with_retry(lambda: client.models.generate_content(**kwargs), what=what)


__all__ = ["with_retry", "generate", "MAX_ATTEMPTS"]
