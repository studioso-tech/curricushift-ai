"""Phase 3 の合格判定スクリプト（E2E）。

資料投入 → 逆質問 → 学習者の回答 → 初期DAG生成 → Firestore書き込み まで通す。

合格条件:
    1. 逆質問が生成され、すべてに資料上の根拠(evidence)が付いていること
       根拠の無い質問は「学習目標を教えてください」と同じで、価値が無い
    2. 生成されたDAGに閉路・宙ぶらりんの前提・ID重複が無いこと
    3. 学習者の回答が構造に反映されていること
       （「実装から入りたい」と答えたのに理論ノードが先頭に来ていないか）
    4. Firestore に書き込め、読み戻せること

取り込み結果は .cache に保存し、2回目以降は再利用する（APIコスト削減）。
強制的に取り込み直す場合は --refresh を付ける。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\test_phase3.py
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
from app.firestore_client import curriculum_ref, list_nodes, nodes_ref  # noqa: E402
from app.schemas import IngestResult, NodeType, QAPair  # noqa: E402
from app.tools.ingest import ingest_multimodal  # noqa: E402
from app.tools.plan import build_initial_curriculum, persist_curriculum  # noqa: E402
from app.tools.socratic import socratic_probe  # noqa: E402

SAMPLES = ROOT / "samples"
CACHE = ROOT / ".cache" / "ingest_result.json"

SOURCES = [
    SAMPLES / "notes" / "note_01_stirfry.png",
    SAMPLES / "notes" / "note_02_mayo.png",
    SAMPLES / "notes" / "note_03_steak.png",
    SAMPLES / "notes" / "failure_memo.txt",
    SAMPLES / "books" / "cooking_science_toc.pdf",
    SAMPLES / "articles" / "low_temp_cooking.md",
    SAMPLES / "audio" / "memo_01_chicken.wav",
    SAMPLES / "audio" / "memo_02_teaching.wav",
]

# 学習者の回答。シナリオ2の設定に合わせる。
# 「理論を一から学ぶ時間はない／自分ができていることに科学的裏付けを与えたい」
ANSWER = (
    "前者です。理論を一から学ぶ時間はないので、自分がすでにできていることに"
    "科学的な裏付けを与えたい。あと最終的には料理教室で人に教えるので、"
    "説明の仕方まで含めて学びたいです。"
)


def load_ingest(refresh: bool) -> IngestResult:
    if CACHE.exists() and not refresh:
        print("取り込み結果をキャッシュから復元: %s" % CACHE.relative_to(ROOT))
        return IngestResult.model_validate_json(CACHE.read_text(encoding="utf-8"))

    print("資料を取り込み中 (%d件)..." % len(SOURCES))
    t0 = time.time()
    result = ingest_multimodal([str(p) for p in SOURCES])
    print("  完了: %.1f 秒" % (time.time() - t0))
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return result


def main() -> int:
    refresh = "--refresh" in sys.argv
    ingest = load_ingest(refresh)
    print("  クラスタ %d / 対応関係 %d / 欠落 %d\n"
          % (len(ingest.clusters), len(ingest.cross_references), len(ingest.gaps)))

    # --- 逆質問 ---------------------------------------------------------
    print("=" * 74)
    print("STEP 1  逆質問の生成")
    print("=" * 74)
    t0 = time.time()
    probe = socratic_probe(ingest)
    print("生成: %.1f 秒\n" % (time.time() - t0))

    for q in probe.questions:
        print("Q. %s" % q.text)
        print("   意図: %s" % q.intent)
        for e in q.evidence:
            print("   根拠: [%s / %s] %s" % (e.source_id, e.locator, e.quote[:52]))
        if q.answer_options:
            print("   選択肢: %s" % " / ".join(q.answer_options))
        print()

    # --- 学習者の回答 ---------------------------------------------------
    print("=" * 74)
    print("STEP 2  学習者の回答")
    print("=" * 74)
    print("A. %s\n" % ANSWER)
    qa = [QAPair(question=q.text, answer=ANSWER) for q in probe.questions[:1]]

    # --- 初期DAG生成 ----------------------------------------------------
    print("=" * 74)
    print("STEP 3  初期DAGの生成")
    print("=" * 74)
    t0 = time.time()
    plan = build_initial_curriculum(ingest, qa)
    print("生成: %.1f 秒\n" % (time.time() - t0))
    print("タイトル: %s" % plan.title)
    print("目的    : %s" % plan.goal)
    print("persona : %s" % plan.persona.value)
    print("\n順序の根拠:\n  %s\n" % plan.ordering_rationale)

    order = graph.topological_order(plan.nodes)
    by_id = {n.node_id: n for n in plan.nodes}
    print("学習順序 (%d ノード):" % len(plan.nodes))
    for i, nid in enumerate(order, 1):
        n = by_id[nid]
        prereq = ("← " + ", ".join(n.prerequisite_ids)) if n.prerequisite_ids else ""
        print("  %2d. [%-11s %-6s %3s分] %s  %s"
              % (i, n.type.value, n.difficulty.value,
                 n.estimated_minutes or "-", n.title, prereq))

    # --- Firestore 永続化 -----------------------------------------------
    print()
    print("=" * 74)
    print("STEP 4  Firestore への永続化")
    print("=" * 74)
    cid, nodes = persist_curriculum(plan, owner_uid="phase3_test_user",
                                    curriculum_id="phase3_test")
    back = list_nodes(cid)
    print("書き込み: %d ノード → 読み戻し: %d ノード" % (len(nodes), len(back)))

    # --- 判定 -----------------------------------------------------------
    print()
    print("=" * 74)
    print("判定")
    print("=" * 74)
    ok = True

    c1a = len(probe.questions) > 0
    c1b = all(len(q.evidence) > 0 for q in probe.questions)
    print("  [%s] 1a. 逆質問が生成された（%d件）" % ("OK" if c1a else "NG", len(probe.questions)))
    print("  [%s] 1b. 全ての質問に資料上の根拠が付いている" % ("OK" if c1b else "NG"))
    ok &= c1a and c1b

    issues = graph.find_issues(plan.nodes)
    c2 = not issues
    print("  [%s] 2.  DAGに不整合が無い%s"
          % ("OK" if c2 else "NG", "" if c2 else " → " + issues[0].detail))
    ok &= c2

    # ノード数の下限。空や極端に少ないグラフは「合格」に見えてしまうため明示的に弾く。
    c2b = len(plan.nodes) >= 3
    print("  [%s] 2b. ノードが十分に生成された（%d件、最低3件）"
          % ("OK" if c2b else "NG", len(plan.nodes)))
    ok &= c2b

    # 回答「理論を一から学ぶ時間はない」が構造に効いているか。
    # 先頭3ノードが全て theory なら、回答を無視した教科書順とみなす。
    head_types = [by_id[nid].type for nid in order[:3]]
    c3 = not all(t is NodeType.THEORY for t in head_types)
    print("  [%s] 3.  回答が構造に反映（先頭3ノード: %s）"
          % ("OK" if c3 else "NG", ", ".join(t.value for t in head_types)))
    ok &= c3

    c4 = len(back) == len(nodes) and len(back) > 0
    print("  [%s] 4.  Firestore へ書き込み・読み戻し成功" % ("OK" if c4 else "NG"))
    ok &= c4

    # --- 後片付け -------------------------------------------------------
    for n in back:
        nodes_ref(cid).document(n.node_id).delete()
    curriculum_ref(cid).delete()
    print("\ncleanup OK")

    print()
    print("Phase 3 判定: %s" % ("合格" if ok else "不合格"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
