"""デモ収録用のリセット。

何テイクでも同じ初期状態から撮り直せるようにする。
収録中に前のテイクの残骸が残っていると、グラフが意図しない形で始まってしまう。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\demo_reset.py            # 空にする
    .\\.venv\\Scripts\\python.exe scripts\\demo_reset.py --seed     # 空にして初期カリキュラムを投入
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import local_tls  # noqa: E402

local_tls.apply()

from app.demo_seed import SCENARIOS  # noqa: E402
from app.firestore_client import (  # noqa: E402
    curriculum_ref,
    list_nodes,
    mutations_ref,
    nodes_ref,
    save_curriculum,
    save_nodes,
)
from app.schemas import Curriculum, CurriculumStatus  # noqa: E402

CID = "demo"


def wipe(curriculum_id: str) -> dict:
    """カリキュラム・ノード・履歴・取り込み結果をすべて消す。"""
    counts = {"nodes": 0, "mutations": 0, "chunks": 0, "state": 0}

    for node in list_nodes(curriculum_id):
        nodes_ref(curriculum_id).document(node.node_id).delete()
        counts["nodes"] += 1

    for snap in mutations_ref(curriculum_id).stream():
        mutations_ref(curriculum_id).document(snap.id).delete()
        counts["mutations"] += 1

    ref = curriculum_ref(curriculum_id)
    for sub, key in (("chunks", "chunks"), ("state", "state")):
        for snap in ref.collection(sub).stream():
            ref.collection(sub).document(snap.id).delete()
            counts[key] += 1

    ref.delete()
    return counts


def main() -> int:
    seed = "--seed" in sys.argv

    print("リセット対象: curricula/%s" % CID)
    counts = wipe(CID)
    print("  削除: ノード %d / 履歴 %d / チャンク %d / 取り込み結果 %d"
          % (counts["nodes"], counts["mutations"], counts["chunks"], counts["state"]))

    if seed:
        title, goal, nodes = SCENARIOS["cooking"]()
        save_curriculum(
            Curriculum(
                curriculum_id=CID,
                owner_uid="demo_user",
                title=title,
                goal=goal,
                status=CurriculumStatus.ACTIVE,
            )
        )
        save_nodes(CID, nodes)
        print("  投入: %d ノード（%s）" % (len(nodes), title))
    else:
        print("  投入なし（資料アップロードから始めるテイク用）")

    print("\n準備完了。ブラウザを再読み込みしてください。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
