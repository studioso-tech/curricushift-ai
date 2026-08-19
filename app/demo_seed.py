"""デモ用の初期カリキュラム。

実際の取り込みパイプライン（ingest → socratic_probe → build_initial_curriculum）は
50 秒前後かかる。UI の動作確認やデモのリハーサルで毎回それを待つのは現実的でないため、
Phase 3 が実際に生成した構造をそのまま定数として持っておく。

ここにあるのは「生成結果の記録」であって、生成ロジックの代替ではない。
デモ動画では実際の取り込みも見せる（4分の尺に収まることは Phase 2 で確認済み）。
"""

from __future__ import annotations

from app.schemas import CurriculumNode, Difficulty, NodeType


def cooking() -> tuple[str, str, list[CurriculumNode]]:
    """シナリオ2: 料理の暗黙知の体系化。

    Phase 3 の test_phase3.py が実際に生成した 7 ノード構成を採録したもの。
    「理論を一から学ぶ時間はない／最終的には教室で教える」という回答を反映し、
    教科書順ではなく実践している現象から入り、最後が指導用スクリプト作成になっている。
    """
    nodes = [
        CurriculumNode(
            node_id="n_mayo_emulsion", priority=0,
            title="マヨネーズの乳化破壊と再形成の原理",
            type=NodeType.CONCEPT, difficulty=Difficulty.EASY, estimated_minutes=30,
            summary="卵黄のレシチンが界面活性剤として働く仕組み。分離が不可逆な失敗ではない理由。",
        ),
        CurriculumNode(
            node_id="n_protein_window", priority=1,
            title="タンパク質変性と保水性の「温度窓」",
            type=NodeType.THEORY, difficulty=Difficulty.MEDIUM, estimated_minutes=35,
            summary="ミオシンとアクチンの収縮温度域の差が、火入れの成否を分ける窓を作る。",
        ),
        CurriculumNode(
            node_id="n_stirfry_sound", priority=2,
            title="炒め物の「音の変化」と水分蒸発のメカニズム",
            type=NodeType.CONCEPT, difficulty=Difficulty.EASY, estimated_minutes=25,
            summary="ジュージューからパチパチへの変化が示す、表面水分の消失。",
        ),
        CurriculumNode(
            node_id="n_low_temp_logic", priority=3,
            title="「なぜ低温調理は失敗しないのか」の言語化",
            type=NodeType.CONCEPT, difficulty=Difficulty.EASY, estimated_minutes=25,
            prerequisite_ids=["n_protein_window"],
            summary="熟練者が感覚で見切っていた窓を、時間軸方向に引き伸ばしている。",
        ),
        CurriculumNode(
            node_id="n_elasticity_science", priority=4,
            title="肉の弾力・色変化と筋原線維タンパク質",
            type=NodeType.CONCEPT, difficulty=Difficulty.MEDIUM, estimated_minutes=30,
            prerequisite_ids=["n_protein_window"],
            summary="指で押した反発の強さは、タンパク質収縮の進行度をそのまま反映している。",
        ),
        CurriculumNode(
            node_id="n_thickness_heat", priority=5,
            title="肉の厚み・熱容量と定量的な温度管理",
            type=NodeType.THEORY, difficulty=Difficulty.MEDIUM, estimated_minutes=35,
            prerequisite_ids=["n_elasticity_science"],
            summary="厚みが変われば同じ弾力でも中心温度が違う。感覚の限界と補正。",
        ),
        CurriculumNode(
            node_id="n_teaching_script", priority=6,
            title="料理教室向け：科学的解説スクリプトの実践作成",
            type=NodeType.APPLICATION, difficulty=Difficulty.HARD, estimated_minutes=45,
            prerequisite_ids=[
                "n_mayo_emulsion", "n_stirfry_sound",
                "n_low_temp_logic", "n_thickness_heat",
            ],
            summary="生徒の「なぜ」に答えられる説明の型を、自分の言葉で書き起こす。",
        ),
    ]
    return (
        "感覚的調理を科学で言語化する：料理指導者のための調理科学",
        "自分が感覚で行っている調理判断に科学的な裏付けを与え、"
        "料理教室で生徒の疑問に論理的に説明できるようになること。",
        nodes,
    )


SCENARIOS = {
    "cooking": cooking,
}

__all__ = ["SCENARIOS", "cooking"]
