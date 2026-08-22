"""生成した図解・挿絵・音声を、インスタンスの外に置く。

なぜ必要か:
    生成物はコンテナのローカルディスクに書いていた。Cloud Run は
    min-instances=0 なので、**数分アイドルするだけで消える**。
    デプロイでも消える。インスタンスが増えれば、同じ資料でも
    当たり外れが出る（キャッシュが共有されていないため）。

    実害はコストに出る。台帳で課金して図解を作り、数分後に消え、
    次に開いたときまた課金される。**払った人ほど損をする。**
    収録でも実際に全滅した（撮り直しの直前に消えていた）。

    動画だけは最初から GCS へ出していた。他も同じ場所へ揃える。

作り:
    ローカルディスクを手前のキャッシュ、GCS を正とする2段。

        読む: ローカルにあれば即返す → 無ければ GCS から引いて置く
        書く: ローカルへ書いて、GCS へも上げる

    同じインスタンスで2度目以降はローカルで済むので、速さは保つ。

GCS が使えないとき:
    ローカルだけで動く。生成そのものは止めない。
    保管に失敗したせいで学習が止まるのは、優先順位が逆である。
    消えやすくなるだけで、壊れはしない。
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from app.config import settings

logger = logging.getLogger("curricushift.media_store")

# 生成物の置き場。動画が既に使っている {project}-media を共有する。
BUCKET = f"{settings.project_id}-media"
PREFIX = "generated"


@lru_cache(maxsize=1)
def _bucket():
    """バケットの handle。使えなければ None。

    毎回作り直すと接続の確立で待たされる。1つを使い回す。
    """
    try:
        from google.cloud import storage

        return storage.Client(project=settings.project_id).bucket(BUCKET)
    except Exception as exc:
        logger.warning("保管庫が使えません（ローカルのみで動きます）: %s", exc)
        return None


def _blob_name(key: str) -> str:
    return f"{PREFIX}/{key}"


def fetch(key: str, dest: Path) -> bool:
    """保管庫から取り出して dest へ置く。

    Returns:
        置けたら True。無いか、保管庫が使えなければ False。
    """
    bucket = _bucket()
    if bucket is None:
        return False
    try:
        blob = bucket.blob(_blob_name(key))
        if not blob.exists():
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        blob.download_to_filename(str(dest))
        logger.info("保管庫から取り出しました: %s", key)
        return True
    except Exception as exc:
        # 取り出せなくても生成し直せる。学習は止めない。
        logger.warning("保管庫からの取り出しに失敗: %s (%s)", key, exc)
        return False


def store(key: str, src: Path, content_type: str = "") -> bool:
    """保管庫へ上げる。

    Returns:
        上がったら True。失敗しても呼び出し側は続行してよい。
    """
    bucket = _bucket()
    if bucket is None or not src.exists():
        return False
    try:
        blob = bucket.blob(_blob_name(key))
        blob.upload_from_filename(str(src), content_type=content_type or None)
        return True
    except Exception as exc:
        logger.warning("保管庫への保存に失敗: %s (%s)", key, exc)
        return False


def ensure_local(key: str, path: Path) -> bool:
    """path に実体があることを保証する。

    手元に無ければ保管庫から引く。これを生成の直前に呼べば、
    **他のインスタンスが作ったものを作り直さずに済む**。

    Returns:
        実体があれば True。
    """
    if path.exists():
        return True
    return fetch(key, path)


def keep(key: str, path: Path, content_type: str = "") -> None:
    """生成し終えたものを保管庫へ預ける。失敗しても黙って進む。"""
    store(key, path, content_type)


__all__ = ["ensure_local", "keep", "fetch", "store", "BUCKET"]
