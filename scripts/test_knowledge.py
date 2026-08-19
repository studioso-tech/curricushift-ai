"""第3層（知識層）の合格判定スクリプト。

合格条件:
    1. 取り込み結果から語彙辞書が構築されること
    2. スロットが埋まり、ラチェットで後退しないこと
    3. ベクトル索引が作られ、ノードから根拠を引き当てられること
    4. 機械的なアンカー付与が働くこと（プロンプト任せにしない部分）

実行:
    .\\.venv\\Scripts\\python.exe scripts\\test_knowledge.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import local_tls  # noqa: E402

local_tls.apply()

from app import knowledge, retrieval  # noqa: E402
from app.demo_seed import cooking  # noqa: E402
from app.firestore_client import curriculum_ref  # noqa: E402
from app.schemas import IngestResult, LearningSlots  # noqa: E402

CID = "knowledge_test"
CACHE = ROOT / ".cache" / "ingest_result.json"


def main() -> int:
    ok = True

    if not CACHE.exists():
        print("取り込み結果のキャッシュがありません。先に test_phase3.py を実行してください。")
        return 1
    result = IngestResult.model_validate_json(CACHE.read_text(encoding="utf-8"))

    # --- 1. 語彙辞書 -----------------------------------------------------
    print("=" * 74)
    print("1. 語彙辞書の構築")
    print("=" * 74)
    book = knowledge.build_vocabulary(result)
    for e in book.entries:
        print("\n  学習者の言葉: 「%s」" % e.learner_term[:56])
        print("       出どころ: %s / %s" % (e.source_id, e.locator))
        print("      専門用語 : %s" % e.formal_term[:56])

    c1 = len(book.entries) > 0
    print("\n  [%s] 辞書が構築された（%d 件）" % ("OK" if c1 else "NG", len(book.entries)))
    ok &= c1

    # 学習者側と専門用語側が取り違えられていないか。
    # ノート・音声メモが専門用語側に来ていたら向きが逆。
    reversed_ = [e for e in book.entries
                 if any(h in e.source_id.lower() for h in ("book", "toc", "article"))]
    c1b = not reversed_
    print("  [%s] 学習者側と専門用語側の向きが正しい%s"
          % ("OK" if c1b else "NG",
             "" if c1b else "（%s が学習者側になっている）" % reversed_[0].source_id))
    ok &= c1b

    # --- 2. スロットのラチェット ------------------------------------------
    print()
    print("=" * 74)
    print("2. スロットのラチェット（一度埋まったら空に戻らない）")
    print("=" * 74)
    filled = LearningSlots(goal="感覚を科学で裏付ける", outcome="人に教える",
                           prior_level="実務経験あり", known_domains=["乳化"])
    # 分類器が再解釈して空を返した場合を模す
    regressed = LearningSlots(goal=None, outcome=None, prior_level=None, known_domains=[])
    merged = filled.merge(regressed)
    c2 = merged.goal == "感覚を科学で裏付ける" and merged.known_domains == ["乳化"]
    print("  埋まった状態 : goal=%s / known=%s" % (filled.goal, filled.known_domains))
    print("  空が返った後 : goal=%s / known=%s" % (merged.goal, merged.known_domains))
    print("  [%s] 後退していない" % ("OK" if c2 else "NG"))
    ok &= c2

    c2b = filled.is_ready() and not LearningSlots().is_ready()
    print("  [%s] 必須充足の判定が働く（未充足=%s）"
          % ("OK" if c2b else "NG", LearningSlots().missing()))
    ok &= c2b

    # --- 3. ベクトル索引と根拠の引き当て -----------------------------------
    print()
    print("=" * 74)
    print("3. ベクトル索引と根拠の引き当て")
    print("=" * 74)
    chunks = []
    seen = set()
    for cluster in result.clusters:
        for e in cluster.evidence:
            q = e.quote.strip()
            if len(q) >= 12 and q not in seen:
                seen.add(q)
                chunks.append(retrieval.Chunk(
                    chunk_id="c%03d" % len(chunks), text=q,
                    source_id=e.source_id, locator=e.locator))
    for x in result.cross_references:
        for e in (x.left, x.right):
            q = e.quote.strip()
            if len(q) >= 12 and q not in seen:
                seen.add(q)
                chunks.append(retrieval.Chunk(
                    chunk_id="c%03d" % len(chunks), text=q,
                    source_id=e.source_id, locator=e.locator))

    n = retrieval.index_chunks(CID, chunks[:20])
    print("  索引: %d 件" % n)

    _, _, nodes = cooking()
    node = next(n for n in nodes if n.node_id == "n_protein_window")
    hits = retrieval.search(CID, f"{node.title} {node.summary}", limit=3)
    print("\n  「%s」の根拠:" % node.title)
    for h in hits:
        print("    [%s / %s] %s" % (h.chunk.source_id, h.chunk.locator, h.chunk.text[:56]))

    c3 = len(hits) > 0
    print("\n  [%s] 根拠を引き当てられた（%d 件）" % ("OK" if c3 else "NG", len(hits)))
    ok &= c3

    # --- 4. 機械的なアンカー付与 ------------------------------------------
    print()
    print("=" * 74)
    print("4. 機械的なアンカー付与（プロンプト任せにしない部分）")
    print("=" * 74)
    _, _, fresh = cooking()
    before = sum(1 for n in fresh if "対応します" in (n.summary or ""))
    touched = knowledge.anchor_nodes(fresh, book)
    print("  付与前: %d 件 / 付与後: %d 件" % (before, touched))
    for n in fresh:
        if n.summary and "対応します" in n.summary:
            print("\n  %s" % n.title)
            print("    → %s" % n.summary.splitlines()[-1][:88])

    c4 = touched > 0
    print("\n  [%s] アンカーが付与された（%d ノード）" % ("OK" if c4 else "NG", touched))
    ok &= c4

    # 二重付与しないこと
    again = knowledge.anchor_nodes(fresh, book)
    c4b = again == 0
    print("  [%s] 再実行しても二重に付かない（%d 件）" % ("OK" if c4b else "NG", again))
    ok &= c4b

    # --- 後片付け --------------------------------------------------------
    for c in chunks[:20]:
        retrieval.chunks_ref(CID).document(c.chunk_id).delete()
    curriculum_ref(CID).delete()
    print("\ncleanup OK")

    print()
    print("第3層（知識層）判定: %s" % ("合格" if ok else "不合格"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
