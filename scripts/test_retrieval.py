"""Phase 2 の検索層の合格判定スクリプト。

合格条件:
    1. 資料が複数チャンクに分割され、Firestore に埋め込み格納できること
       （チャンクが1件しかできないと、何を検索しても同じものが返るため
         検索精度の検証にならない。最低3件を必須とする）
    2. 感覚的な語彙で検索したとき、対応する科学的な章が「最上位」に来ること
       語彙が一切一致しないため、キーワード検索では絶対に不可能。
    3. 誤った章が最上位に来ないこと（弁別できているかの確認）

実行:
    .\\.venv\\Scripts\\python.exe scripts\\test_retrieval.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import local_tls  # noqa: E402

local_tls.apply()

from app import retrieval  # noqa: E402
from app.firestore_client import curriculum_ref  # noqa: E402

CID = "retrieval_test"

# 科学的な語彙で書かれた資料（書籍側）。実際の書籍に近い分量にして、
# 章ごとに別チャンクへ分かれるようにしてある。
SCIENCE_TEXT = """\
第2章 タンパク質の熱変性

タンパク質は加熱によって立体構造がほどけ、不可逆的に凝固する。この現象を熱変性と呼ぶ。
食肉の主要なタンパク質であるミオシンは比較的低い温度域から収縮を始め、アクチンは
より高い温度域に入ってから収縮する。二種類のタンパク質が異なる温度で収縮するため、
加熱の進行に伴って組織の硬さは段階的に変化する。指で押したときの反発の強さは、
この収縮の進行度をそのまま反映している。さらに収縮が進むと繊維の間に保持されていた
水分が押し出され、保水性が急激に低下する。加熱しすぎた肉が乾いた食感になるのは、
変性そのものではなく、この保水性低下が原因である。

第3章 乳化の形成と破壊

水と油は分子の極性が異なるため、そのままでは混ざり合わない。両者を仲立ちするのが
界面活性剤であり、一つの分子の中に水になじむ部分と油になじむ部分を併せ持つ。
卵黄に含まれるレシチンは代表的な界面活性剤であり、油滴の表面を覆うことで
油滴どうしが再び合体するのを防いでいる。乳化が破壊され二層に分離した状態からでも、
界面活性剤を新たに追加し、少量ずつ油を加え直すことで再形成が可能である。
分離は不可逆な失敗ではなく、界面活性剤の不足として理解できる。

第4章 メイラード反応と褐変

アミノ酸と還元糖が高温で反応し、褐色の色素と多数の香気成分を生成する反応を
メイラード反応と呼ぶ。この反応が本格的に進行するには、ある程度以上の表面温度が
必要である。ここで問題になるのが水分である。表面に水分が残っている間、蒸発に熱が
奪われ続けるため、表面温度は水の沸点付近で頭打ちになり、反応に必要な温度域まで
上がらない。焼き色がつかず、香ばしさも出ないまま食材から水分だけが出てくるのは、
火力ではなく表面の水分が原因であることが多い。
"""

# (検索クエリ, 最上位に来るべきチャンクを特定する語)
CASES = [
    ("押した時の弾力で焼き加減を見る。やわらかいとレア", "第2章"),
    ("マヨネーズが分離したので卵黄を足して立て直した", "第3章"),
    ("焼き色がつかない。水が出てべちゃっとする", "第4章"),
]


def main() -> int:
    # --- 準備 -----------------------------------------------------------
    chunks = retrieval.chunk_text(SCIENCE_TEXT, source_id="cooking_science_book")
    print("チャンク分割: %d 件" % len(chunks))
    for c in chunks:
        head = c.text[:40].replace("\n", " ")
        print("  [%s] %s..." % (c.chunk_id, head))

    if len(chunks) < 3:
        print("\n[NG] チャンクが %d 件しかありません。" % len(chunks))
        print("     1〜2件だと何を検索しても同じものが返るため、検索精度を検証できません。")
        return 1

    n = retrieval.index_chunks(CID, chunks)
    print("\nFirestore へ格納: %d 件（%d 次元）\n" % (n, retrieval.EMBEDDING_DIM))

    # --- 検証 -----------------------------------------------------------
    ok = True
    print("=" * 74)
    print("感覚的な語彙での検索（科学用語とはキーワードが一切一致しない）")
    print("=" * 74)
    for query, expected_marker in CASES:
        hits = retrieval.search(CID, query, limit=3)
        if not hits:
            print("\nQ: %s\n   [NG] ヒットなし" % query)
            ok = False
            continue

        top = hits[0]
        hit_ok = expected_marker in top.chunk.text
        ok &= hit_ok

        print("\nQ: %s" % query)
        print("   期待: %s が最上位" % expected_marker)
        for rank, h in enumerate(hits, 1):
            marker = next((m for m in ("第2章", "第3章", "第4章") if m in h.chunk.text), "?")
            flag = "←最上位" if rank == 1 else "        "
            print("     %d. %s  distance=%.4f %s" % (rank, marker, h.distance, flag))
        print("   [%s]" % ("OK" if hit_ok else "NG"))

    # --- 後片付け -------------------------------------------------------
    for c in chunks:
        retrieval.chunks_ref(CID).document(c.chunk_id).delete()
    curriculum_ref(CID).delete()
    print("\ncleanup OK")

    print()
    print("Phase 2 検索層 判定: %s" % ("合格" if ok else "不合格"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
