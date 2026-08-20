"""Firestore アクセス層。

コレクション構成（企画書6章）:
    users/{uid}
    curricula/{cid}
    curricula/{cid}/nodes/{nid}
    curricula/{cid}/mutations/{mid}

ノードをサブコレクションに分離しているのは、UI 側がリアルタイムリスナーで
個々のノード変化だけを購読し、グラフ全体を再取得せずに再描画するため。
デモの「グラフがその場で動く」演出は、この購読設計がそのまま支えている。
"""

from __future__ import annotations

from functools import lru_cache

from google.cloud import firestore

from app.config import settings
from app.schemas import (
    Curriculum,
    CurriculumNode,
    MutationRecord,
    UserProfile,
)

COLLECTION_USERS = "users"
COLLECTION_CURRICULA = "curricula"
SUBCOLLECTION_NODES = "nodes"
SUBCOLLECTION_MUTATIONS = "mutations"


@lru_cache(maxsize=1)
def get_client() -> firestore.Client:
    """Firestore クライアント。プロセス内で使い回す。"""
    return firestore.Client(
        project=settings.project_id or None,
        database=settings.firestore_database,
    )


# ---------------------------------------------------------------------------
# 参照ヘルパー
# ---------------------------------------------------------------------------


def user_ref(uid: str):
    return get_client().collection(COLLECTION_USERS).document(uid)


def curriculum_ref(curriculum_id: str):
    return get_client().collection(COLLECTION_CURRICULA).document(curriculum_id)


def nodes_ref(curriculum_id: str):
    return curriculum_ref(curriculum_id).collection(SUBCOLLECTION_NODES)


def mutations_ref(curriculum_id: str):
    return curriculum_ref(curriculum_id).collection(SUBCOLLECTION_MUTATIONS)


# ---------------------------------------------------------------------------
# 読み書き
# ---------------------------------------------------------------------------


def _dump(model) -> dict:
    """Pydantic モデルを Firestore に書ける dict へ。Enum は値に落とす。"""
    return model.model_dump(mode="json", by_alias=True)


def save_user(profile: UserProfile) -> None:
    user_ref(profile.uid).set(_dump(profile), merge=True)


def get_user(uid: str) -> UserProfile | None:
    """users/{uid} を読む。

    uid はドキュメントIDから補う。merge=True の部分更新で先に文書ができると
    uid フィールドを持たない文書が生まれ、そのままでは検証に落ちる
    （実際に persona の部分更新で発生した）。IDは常に分かっているので、
    中身に無くても復元できる。
    """
    snap = user_ref(uid).get()
    if not snap.exists:
        return None
    return UserProfile(**{**snap.to_dict(), "uid": uid})


def save_curriculum(curriculum: Curriculum) -> None:
    curriculum_ref(curriculum.curriculum_id).set(_dump(curriculum), merge=True)


def get_curriculum(curriculum_id: str) -> Curriculum | None:
    snap = curriculum_ref(curriculum_id).get()
    return Curriculum(**snap.to_dict()) if snap.exists else None


def save_node(curriculum_id: str, node: CurriculumNode) -> None:
    nodes_ref(curriculum_id).document(node.node_id).set(_dump(node), merge=True)


def save_nodes(curriculum_id: str, nodes: list[CurriculumNode]) -> None:
    """複数ノードを一括書き込み。初期DAG生成時に使う。"""
    batch = get_client().batch()
    for node in nodes:
        batch.set(nodes_ref(curriculum_id).document(node.node_id), _dump(node), merge=True)
    batch.commit()


def list_nodes(curriculum_id: str) -> list[CurriculumNode]:
    return [CurriculumNode(**snap.to_dict()) for snap in nodes_ref(curriculum_id).stream()]


def record_mutation(record: MutationRecord) -> None:
    mutations_ref(record.curriculum_id).document(record.mutation_id).set(_dump(record))


# 1つのカリキュラムがぶら下げる子コレクション。
#
# ここに書き漏らすと「最初から」を押しても残る。実際に、
# フラッシュカードだけ消し忘れていたため、料理の学習を消して簿記を始めた
# 学習者の復習画面にマヨネーズの設問が出続けた。
SUBCOLLECTIONS = ("nodes", "mutations", "chunks", "state")


def purge_curriculum(curriculum_id: str) -> dict[str, int]:
    """カリキュラムに属するものを、子コレクションごと消す。

    Firestore は親ドキュメントを消しても子コレクションは残る。
    「最初から」が本当に最初からになるよう、明示的にたどって消す。

    Returns:
        コレクション名ごとの削除件数。
    """
    ref = curriculum_ref(curriculum_id)
    counts: dict[str, int] = {}
    for sub in SUBCOLLECTIONS:
        n = 0
        for snap in ref.collection(sub).stream():
            ref.collection(sub).document(snap.id).delete()
            n += 1
        counts[sub] = n
    ref.delete()
    return counts


__all__ = [
    "purge_curriculum",
    "SUBCOLLECTIONS",
    "get_client",
    "user_ref",
    "curriculum_ref",
    "nodes_ref",
    "mutations_ref",
    "save_user",
    "get_user",
    "save_curriculum",
    "get_curriculum",
    "save_node",
    "save_nodes",
    "list_nodes",
    "record_mutation",
]
