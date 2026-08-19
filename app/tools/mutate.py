"""ツール3: DAG ミューテーションエンジン（本プロジェクトの核心）。

Phase 4 で実装。全工程で最重要。

設計方針:
    1. 返り値を MutationPatch（JSON Schema）に強制する。
       自由記述を許すと「説明しただけで実際にはグラフが変わっていない」という
       デモ事故が起きるため、構造化出力で構造的に防ぐ。
    2. Firestore へは差分パッチとして書き込む。グラフ全体の再書き込みはしない。
    3. 書き込み前に DAG の非巡回性を検証する。
    4. UI 側の描画トリガーは「エージェントの説明文」ではなく
       「Firestore の実際の書き込みイベント」にする。
"""

from __future__ import annotations


def mutate_graph(
    curriculum_id: str,
    user_utterance: str,
) -> dict:
    """ユーザーの発話を起点に DAG を実際に書き換える。

    発火するミューテーション（企画書4章）:
        NODE_SPLIT           1ノードを段階的な複数ノードへ分割
        PREREQ_REWIRE        前提条件の張り替え
        DEMOTE_TO_REFERENCE  必須経路から参照資料へ格下げ
        PROMOTE_PRIORITY     優先度の繰り上げ

    Args:
        curriculum_id: 対象カリキュラムのID。
        user_utterance: ミューテーションの契機となったユーザー発話。

    Returns:
        適用した MutationPatch と、書き換え後のノード一覧。
    """
    raise NotImplementedError("Phase 4 で実装")


def validate_acyclic(nodes: list) -> bool:
    """prerequisite_ids が閉路を作っていないか検証する。

    Phase 4 で実装。ミューテーション適用前に必ず通す。
    """
    raise NotImplementedError("Phase 4 で実装")


__all__ = ["mutate_graph", "validate_acyclic"]
