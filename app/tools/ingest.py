"""ツール1: マルチモーダル資料の一括取り込み。

Phase 2 で実装。現時点はシグネチャとドキュメントのみ確定。

設計方針:
    生データを直接エージェント本体へ流さない。この関数の内部で
    トピッククラスタに要約してから返す2段構成にすることで、
    資料が増えてもエージェントのコンテキストが破綻しないようにする。
"""

from __future__ import annotations


def ingest_multimodal(curriculum_id: str, source_uris: list[str]) -> dict:
    """散らかった資料群を横断的に読み込み、トピッククラスタを返す。

    個々の資料を要約するのではなく、資料「間」の関連性・矛盾・偏りを抽出することが
    このツールの役割。単一資料の要約に留めると、本プロジェクトの差別化が消える。

    Args:
        curriculum_id: 対象カリキュラムのID。
        source_uris: PDF・画像・音声などのURI一覧。種別は拡張子とMIMEから判定する。

    Returns:
        トピッククラスタと、資料横断で見つかった関連性の一覧。
        例: {"clusters": [...], "cross_references": [...], "gaps": [...]}
    """
    raise NotImplementedError("Phase 2 で実装")


__all__ = ["ingest_multimodal"]
