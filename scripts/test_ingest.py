"""Phase 2 の合格判定スクリプト。

合格条件:
    1. 画像・PDF・音声・テキストを同時に投入して IngestResult が返ること
    2. cross_references に vocabulary_gap=True の対応関係が1件以上あること
       （感覚的記述と科学用語が結びついたことの証明）
    3. その対応関係が、実際に別々の資料をまたいでいること

実行:
    .\\.venv\\Scripts\\python.exe scripts\\test_ingest.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import local_tls  # noqa: E402

local_tls.apply()

from app.tools.ingest import ingest_multimodal  # noqa: E402

SAMPLES = ROOT / "samples"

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


def main() -> int:
    print("投入する資料 (%d件):" % len(SOURCES))
    for p in SOURCES:
        print("  %-44s %8d bytes" % (p.relative_to(ROOT).as_posix(), p.stat().st_size))
    print()

    t0 = time.time()
    result = ingest_multimodal([str(p) for p in SOURCES])
    elapsed = time.time() - t0
    print("取り込み完了: %.1f 秒\n" % elapsed)

    print("=" * 72)
    print("トピッククラスタ (%d件)" % len(result.clusters))
    print("=" * 72)
    for c in result.clusters:
        print("\n[%s] %s" % (c.suggested_node_type.value, c.title))
        print("  %s" % c.summary)
        for e in c.evidence[:3]:
            print("    ← %s / %s" % (e.source_id, e.locator))

    print()
    print("=" * 72)
    print("資料間の対応関係 (%d件)" % len(result.cross_references))
    print("=" * 72)
    for x in result.cross_references:
        mark = "★語彙ギャップ" if x.vocabulary_gap else "  "
        print("\n%s %s" % (mark, x.relation))
        print("    L: [%s] %s" % (x.left.locator, x.left.quote[:60]))
        print("    R: [%s] %s" % (x.right.locator, x.right.quote[:60]))

    print()
    print("=" * 72)
    print("欠落 (%d件)" % len(result.gaps))
    print("=" * 72)
    for g in result.gaps:
        print("  ・%s" % g.description)

    print()
    print("=" * 72)
    print("学習者シグナル")
    print("=" * 72)
    for s in result.learner_signals:
        print("  ・%s" % s)

    # ---- 合格判定 -------------------------------------------------------
    print()
    print("=" * 72)
    print("判定")
    print("=" * 72)

    ok = True

    c1 = len(result.clusters) > 0
    print("  [%s] 1. IngestResult が返った（クラスタ %d件）" % ("OK" if c1 else "NG", len(result.clusters)))
    ok &= c1

    gaps = [x for x in result.cross_references if x.vocabulary_gap]
    c2 = len(gaps) > 0
    print("  [%s] 2. 語彙ギャップのある対応関係を検出（%d件）" % ("OK" if c2 else "NG", len(gaps)))
    ok &= c2

    crossed = [x for x in gaps if x.left.source_id != x.right.source_id]
    c3 = len(crossed) > 0
    print("  [%s] 3. その対応が別資料をまたいでいる（%d件）" % ("OK" if c3 else "NG", len(crossed)))
    ok &= c3

    print()
    print("Phase 2 判定: %s" % ("合格" if ok else "不合格"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
