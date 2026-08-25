"""第3層（知識層）。

この層が無いと、カリキュラムは「一般的に正しいが、この学習者には他人事」の
教材になる。学習者自身の言葉と、その根拠になる資料上の箇所を保持し、
生成のたびに参照させるのがここの役割。

構成:
    1. 学習者語彙辞書  — 学習者の言い方 ↔ 専門用語の対応
    2. 学習スロット    — カリキュラムを作る前に埋まっているべき情報
    3. 根拠の引き当て  — ノードに対応する資料上の箇所（retrieval 経由）

設計上の教訓（既存プロダクトでの実測）:
    プロンプトに「必ずこう書け」と指示しても適用率は100%にならない。
    「絶対厳守」と書いても守られない。**コード側で機械的に処理する方が確実**。
    そのためこの層は「プロンプトへの供給」と「生成後の機械的な付与」の
    二段構えにしてある。
"""

from __future__ import annotations

import re

from app import i18n
from app.firestore_client import curriculum_ref
from app.schemas import (
    CurriculumNode,
    IngestResult,
    LearningSlots,
    VocabularyBook,
    VocabularyEntry,
)

# 語彙辞書に採用する対応関係の上限。
# 多すぎるとプロンプトを圧迫し、かえって効かなくなる。
MAX_ENTRIES = 40


# ---------------------------------------------------------------------------
# 永続化
# ---------------------------------------------------------------------------


def _state(curriculum_id: str, name: str):
    return curriculum_ref(curriculum_id).collection("state").document(name)


def save_vocabulary(curriculum_id: str, book: VocabularyBook) -> None:
    _state(curriculum_id, "vocabulary").set(book.model_dump(mode="json"))


def load_vocabulary(curriculum_id: str) -> VocabularyBook:
    snap = _state(curriculum_id, "vocabulary").get()
    if not snap.exists:
        return VocabularyBook()
    return VocabularyBook(**snap.to_dict())


def save_slots(curriculum_id: str, slots: LearningSlots) -> None:
    _state(curriculum_id, "slots").set(slots.model_dump(mode="json"))


def load_slots(curriculum_id: str) -> LearningSlots:
    snap = _state(curriculum_id, "slots").get()
    if not snap.exists:
        return LearningSlots()
    return LearningSlots(**snap.to_dict())


def save_quiz(curriculum_id: str, quiz) -> None:
    """出題したクイズを保存する。

    採点のたびに設問を作り直すと、Gemini の出力が揺れて文言が変わり、
    画面に出ている設問と違うものを基準に採点してしまう（実測）。
    出題時点のものをそのまま引けるようにしておく。
    """
    _state(curriculum_id, "quiz_cache").set(
        {quiz.node_id: quiz.model_dump(mode="json")}, merge=True
    )


def load_quiz(curriculum_id: str, node_id: str):
    from app.tools.quiz import Quiz

    snap = _state(curriculum_id, "quiz_cache").get()
    if not snap.exists:
        return None
    data = (snap.to_dict() or {}).get(node_id)
    if data is None:
        return None
    return Quiz(**data)


# ---------------------------------------------------------------------------
# 辞書の構築
# ---------------------------------------------------------------------------


def build_vocabulary(result: IngestResult) -> VocabularyBook:
    """取り込み結果から語彙辞書を組み立てる。

    vocabulary_gap が立っている対応関係だけを採る。語彙が同じものは
    辞書にする意味がない（検索で引けるため）。

    どちらが「学習者の言葉」でどちらが「専門用語」かは、
    出どころで判断する。書籍・記事・目次の側が専門用語、
    ノートや音声メモの側が学習者の言葉になる。
    """
    entries: list[VocabularyEntry] = []

    for x in result.cross_references:
        if not x.vocabulary_gap:
            continue
        learner, formal = _orient(x.left, x.right)
        if not learner.quote.strip() or not formal.quote.strip():
            continue
        entries.append(
            VocabularyEntry(
                learner_term=learner.quote.strip(),
                formal_term=formal.quote.strip(),
                source_id=learner.source_id,
                locator=learner.locator,
                note=x.relation,
            )
        )

    # 同じ learner_term は先勝ちで1件に絞る
    seen: set[str] = set()
    unique: list[VocabularyEntry] = []
    for e in entries:
        key = e.learner_term
        if key in seen:
            continue
        seen.add(key)
        unique.append(e)

    return VocabularyBook(entries=unique[:MAX_ENTRIES])


# 専門的な資料であることを示すファイル名の手がかり
_FORMAL_HINTS = ("book", "toc", "textbook", "paper", "article", "spec", "doc", "guide")
_LEARNER_HINTS = ("note", "memo", "photo", "img", "scan", "wav", "mp3", "m4a", "voice")


def _orient(left, right):
    """(学習者の言葉, 専門用語) の順に並べ替える。

    判定できないときは左を学習者側とみなす。取り込み時のプロンプトが
    「学習者本人が説明できないと書いている箇所」を左に置くよう促しているため、
    素朴だが実用上はこの既定で足りる。
    """
    def score(ev) -> int:
        name = (ev.source_id or "").lower()
        s = 0
        if any(h in name for h in _FORMAL_HINTS):
            s += 2
        if any(h in name for h in _LEARNER_HINTS):
            s -= 2
        return s

    return (left, right) if score(left) <= score(right) else (right, left)


# ---------------------------------------------------------------------------
# 機械的なアンカー付与
# ---------------------------------------------------------------------------


def _normalize(s: str) -> str:
    """比較用に記号と空白を落とす。表記ゆれで取りこぼさないため。"""
    return re.sub(r"[\s　、。，．・「」『』（）()\[\]【】:：]", "", s.lower())


def _anchor_text(hit: VocabularyEntry, lang: str) -> str:
    """追記する一文。カリキュラムの言語で書く。"""
    where = f"{hit.source_id}（{hit.locator}）" if hit.locator else hit.source_id
    if i18n.normalize(lang) == "en":
        where = f"{hit.source_id} ({hit.locator})" if hit.locator else hit.source_id
        return f'This matches "{hit.learner_term}" in your {where}.'
    return f"あなたの{where}の「{hit.learner_term}」に対応します。"


def anchor_nodes(
    nodes: list[CurriculumNode], book: VocabularyBook, lang: str = i18n.DEFAULT
) -> int:
    """各ノードに、対応する学習者自身の言葉を機械的に結びつける。

    プロンプトで「学習者の言葉を併記して」と頼むだけでは適用率が100%にならない
    （既存プロダクトで実測済み）。そこで生成後にコード側で照合し、
    ノードの summary 末尾へ根拠を追記する。

    ノードのタイトルを書き換えることはしない。専門用語を学ぼうとしている
    学習者からタイトルの専門用語を奪うのは、目的に反する。

    追記する文はカリキュラムの言語に合わせる。ここを日本語で固定していたため、
    英語のカリキュラムの要約末尾に日本語が混ざっていた（実地で発覚）。

    Returns:
        アンカーを付けたノードの数。
    """
    if not book.entries:
        return 0

    touched = 0
    for node in nodes:
        haystack = _normalize(f"{node.title} {node.summary or ''}")

        # 最も一致度の高い辞書エントリを採る。最初に当たったものではない。
        best: tuple[float, VocabularyEntry] | None = None
        for entry in book.entries:
            for token in _tokens(entry.formal_term):
                score = _match_score(_normalize(token), haystack)
                if score > 0 and (best is None or score > best[0]):
                    best = (score, entry)

        if best is None:
            continue
        hit = best[1]

        anchor = _anchor_text(hit, lang)
        if anchor in (node.summary or ""):
            continue
        node.summary = f"{node.summary}\n{anchor}" if node.summary else anchor
        touched += 1

    return touched


# 照合に必要な最短の共通部分列。これ未満は偶然の一致とみなす。
_MIN_MATCH = 4
# 語の長さに対して、どれだけ重なっていれば一致とみなすか。
_MATCH_RATIO = 0.4


def _match_score(token: str, haystack: str) -> float:
    """専門用語の断片が、ノードの文面にどれだけ含まれているか。

    完全一致では取りこぼす。実例:
        辞書側「ミオシンとアクチンの収縮域」
        ノード側「ミオシンとアクチンの収縮温度域の差が…」
    間に「温度」が入るだけで部分文字列としては一致しない。
    最長共通部分列で測れば拾える。

    Returns:
        0.0 なら不一致。大きいほど確からしい。
    """
    if len(token) < _MIN_MATCH or not haystack:
        return 0.0
    lcs = _longest_common_substring(token, haystack)
    threshold = max(_MIN_MATCH, len(token) * _MATCH_RATIO)
    return lcs / len(token) if lcs >= threshold else 0.0


def _longest_common_substring(a: str, b: str) -> int:
    """最長共通部分列の長さ。

    日本語は語の区切りが無く形態素解析を入れるほどでもないため、
    素朴な動的計画法で足りる。辞書は最大40件、ノードは数十件なので
    計算量は問題にならない。
    """
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def _tokens(formal_term: str) -> list[str]:
    """専門用語から照合に使う塊を取り出す。

    「2.1 タンパク質の変性温度 / 2.2 ミオシンとアクチンの収縮域」のような
    目次の断片が来るため、番号と区切りを外して語の塊にする。
    """
    cleaned = re.sub(r"[0-9０-９]+[.．][0-9０-９]*", " ", formal_term)
    parts = re.split(r"[/、,，。\s　・]+", cleaned)
    return [p for p in (p.strip() for p in parts) if p]


__all__ = [
    "MAX_ENTRIES",
    "save_vocabulary",
    "load_vocabulary",
    "save_slots",
    "load_slots",
    "build_vocabulary",
    "anchor_nodes",
]
