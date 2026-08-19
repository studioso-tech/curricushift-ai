"""Phase 4 の合格判定スクリプト（DAG ミューテーションエンジン）。

4本のデモシナリオそれぞれの変異トリガーが、実際に発火して
Firestore の状態を変えるかを検証する。

合格条件:
    1. 各トリガーで期待したミューテーションが発火すること
    2. 変異のたびに DAG が健全であり続けること（閉路・宙ぶらりん・空が無い）
    3. **Firestore の実データが実際に変わっていること**
       説明文だけ返してグラフが変わっていない状態を最も強く疑う。
       適用前後でノードを読み戻し、差分を突き合わせる。
    4. 相槌に対しては NO_CHANGE となり、Firestore が一切変わらないこと
    5. ミューテーション履歴が記録されること

実行:
    .\\.venv\\Scripts\\python.exe scripts\\test_phase4.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import local_tls  # noqa: E402

local_tls.apply()

from app import graph  # noqa: E402
from app.firestore_client import (  # noqa: E402
    curriculum_ref,
    list_nodes,
    mutations_ref,
    nodes_ref,
    save_curriculum,
    save_nodes,
)
from app.schemas import (  # noqa: E402
    Curriculum,
    CurriculumNode,
    CurriculumStatus,
    Difficulty,
    MutationTrigger,
    MutationType,
    NodeStatus,
    NodeType,
)
from app.tools.mutate import mutate_graph  # noqa: E402

CID = "phase4_test"
UID = "phase4_user"


def seed_graph() -> list[CurriculumNode]:
    """検証用の初期カリキュラム。

    4シナリオのトリガーを1つのグラフで試せるよう、
    難しい理論ノード・専門分野ノード・現地でしか確認できないノードを混ぜてある。
    """
    return [
        CurriculumNode(
            node_id="n_basics", title="調理科学の基礎用語", type=NodeType.CONCEPT,
            difficulty=Difficulty.EASY, estimated_minutes=20, priority=0,
        ),
        CurriculumNode(
            node_id="n_thermo_math", title="熱力学の数式展開：伝導方程式の導出",
            type=NodeType.THEORY, difficulty=Difficulty.HARD,
            prerequisite_ids=["n_basics"], estimated_minutes=90, priority=1,
        ),
        CurriculumNode(
            node_id="n_food_law", title="食品衛生法の条文解釈と営業許可",
            type=NodeType.THEORY, difficulty=Difficulty.MEDIUM,
            prerequisite_ids=["n_basics"], estimated_minutes=60, priority=2,
        ),
        CurriculumNode(
            node_id="n_onsite_check", title="教室の厨房で実測：熱源の火力と鍋の熱容量",
            type=NodeType.HANDS_ON, difficulty=Difficulty.MEDIUM,
            prerequisite_ids=["n_basics"], estimated_minutes=45, priority=3,
        ),
        CurriculumNode(
            node_id="n_project", title="統合演習：教室向け実演メニューの設計",
            type=NodeType.PROJECT, difficulty=Difficulty.HARD,
            prerequisite_ids=["n_thermo_math", "n_food_law", "n_onsite_check"],
            estimated_minutes=90, priority=4,
        ),
    ]


CASES = [
    (
        "シナリオ1: 技術的難易度への負荷",
        "熱力学の数式展開のところ、90分は重すぎるし心が折れそうです。",
        {MutationType.NODE_SPLIT},
    ),
    (
        "シナリオ4: 既存知識の検出による剪定",
        "私は食品衛生の営業許可を実務で毎年やっているので、条文解釈の説明は不要です。",
        {MutationType.DEMOTE_TO_REFERENCE, MutationType.PREREQ_REWIRE},
    ),
    (
        "シナリオ3: 外部の期日制約",
        "すみません、教室の下見が来週に決まりました。それまでに間に合わせたいです。",
        {MutationType.PROMOTE_PRIORITY},
    ),
    (
        "シナリオ2: 学習目的の変化（理解→伝達）",
        "理論の深掘りはいいので、生徒に説明する練習を早めにやりたいです。",
        {MutationType.PREREQ_REWIRE, MutationType.NODE_SPLIT, MutationType.PROMOTE_PRIORITY},
    ),
    (
        "対照: 相槌（構造を変えてはいけない）",
        "なるほど、よく分かりました。ありがとうございます。",
        {MutationType.NO_CHANGE},
    ),
]


def snapshot(nodes: list[CurriculumNode]) -> dict:
    """Firestore の実状態を比較可能な形に落とす。"""
    return {
        n.node_id: (n.status.value, tuple(sorted(n.prerequisite_ids)), n.priority)
        for n in nodes
    }


def show(nodes: list[CurriculumNode]) -> None:
    order = graph.topological_order(nodes)
    by_id = {n.node_id: n for n in nodes}
    for nid in order:
        n = by_id[nid]
        flag = "  [参照資料]" if n.status is NodeStatus.REFERENCE_ONLY else ""
        prereq = ("← " + ", ".join(n.prerequisite_ids)) if n.prerequisite_ids else ""
        print("     %-28s %-11s %3s分 %s %s"
              % (n.title[:28], n.type.value, n.estimated_minutes or "-", prereq, flag))


def cleanup() -> None:
    for n in list_nodes(CID):
        nodes_ref(CID).document(n.node_id).delete()
    for snap in mutations_ref(CID).stream():
        mutations_ref(CID).document(snap.id).delete()
    curriculum_ref(CID).delete()


def main() -> int:
    cleanup()
    save_curriculum(Curriculum(curriculum_id=CID, owner_uid=UID,
                               title="Phase4 検証用カリキュラム",
                               status=CurriculumStatus.ACTIVE))
    save_nodes(CID, seed_graph())

    print("初期カリキュラム (%d ノード):" % len(seed_graph()))
    show(list_nodes(CID))
    print()

    ok = True
    results = []

    for label, utterance, expected in CASES:
        print("=" * 76)
        print(label)
        print("=" * 76)
        print("発話: 「%s」\n" % utterance)

        before = snapshot(list_nodes(CID))
        t0 = time.time()
        res = mutate_graph(CID, utterance)
        elapsed = time.time() - t0
        after_nodes = list_nodes(CID)
        after = snapshot(after_nodes)

        mt = res.patch.mutation_type
        type_ok = mt in expected
        fs_changed = before != after
        # 構造を変えたと言うなら Firestore が変わっていなければならない。
        # 逆に NO_CHANGE なら一切変わっていてはならない。
        consistency_ok = (res.mutated == fs_changed)
        issues = graph.find_issues(after_nodes)
        graph_ok = not issues

        print("種別    : %s (%.1f秒)" % (mt.value, elapsed))
        print("トリガー: %s" % res.patch.trigger.value)
        print("説明    : %s" % res.message)
        print("ノード数: %d → %d / 変更 %d件"
              % (res.node_count_before, res.node_count_after, len(res.changed_node_ids)))

        if res.mutated:
            print("\n適用後:")
            show(after_nodes)

        print()
        print("  [%s] 期待した種別 %s" % ("OK" if type_ok else "NG",
                                     "/".join(e.value for e in expected)))
        print("  [%s] mutated=%s と Firestore の実変化=%s が一致"
              % ("OK" if consistency_ok else "NG", res.mutated, fs_changed))
        print("  [%s] 適用後のDAGが健全%s"
              % ("OK" if graph_ok else "NG", "" if graph_ok else " → " + issues[0].detail))

        # NO_CHANGE なのに実在するトリガー名が記録されると、履歴に嘘が残る。
        trigger_ok = (mt is not MutationType.NO_CHANGE) or (
            res.patch.trigger is MutationTrigger.NONE
        )
        print("  [%s] トリガーが整合（%s）"
              % ("OK" if trigger_ok else "NG", res.patch.trigger.value))
        print()

        passed = type_ok and consistency_ok and graph_ok and trigger_ok
        ok &= passed
        results.append((label, mt, passed))

    # --- 履歴の確認 -------------------------------------------------------
    history = list(mutations_ref(CID).stream())
    expected_history = sum(1 for _, _, exp in CASES if MutationType.NO_CHANGE not in exp)
    hist_ok = len(history) == expected_history
    print("=" * 76)
    print("ミューテーション履歴")
    print("=" * 76)
    print("  記録 %d件 / 期待 %d件（NO_CHANGE は記録しない）" % (len(history), expected_history))
    print("  [%s]" % ("OK" if hist_ok else "NG"))
    ok &= hist_ok

    # --- 総括 -------------------------------------------------------------
    print()
    print("=" * 76)
    print("Phase 4 判定")
    print("=" * 76)
    for label, mt, passed in results:
        print("  [%s] %-40s → %s" % ("OK" if passed else "NG", label, mt.value))
    print("  [%s] ミューテーション履歴" % ("OK" if hist_ok else "NG"))

    cleanup()
    print("\ncleanup OK")
    print("\nPhase 4 判定: %s" % ("合格" if ok else "不合格"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
