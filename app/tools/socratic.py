"""ツール2: ソクラテス式の逆質問生成。

Phase 3 で実装。

設計方針:
    一般的な「学習目標を教えてください」ではなく、ingest_multimodal が見つけた
    具体的な事実を根拠にした質問を生成する。ここが「受動的なRAGチャットボット」
    との分岐点になる。
"""

from __future__ import annotations


def socratic_probe(
    curriculum_id: str,
    topic_clusters: dict,
    chat_history: list[str],
) -> dict:
    """前提知識・目的を引き出す逆質問を1〜2個生成する。

    Args:
        curriculum_id: 対象カリキュラムのID。
        topic_clusters: ingest_multimodal の返り値。
        chat_history: これまでの対話履歴。同じ質問の繰り返しを避けるために使う。

    Returns:
        質問文と、その質問の根拠になった資料上の箇所。
        例: {"questions": [{"text": ..., "evidence": [...]}]}
    """
    raise NotImplementedError("Phase 3 で実装")


__all__ = ["socratic_probe"]
