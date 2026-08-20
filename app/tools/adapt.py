"""採点結果をカリキュラムへ還す環。

これが無いと何が困るか:
    採点して点数を返すだけなら、学習者が自分で「難しい」と気づいて、
    自分で言葉にして、自分で申告するまで、カリキュラムは動かない。
    しかし「難しい」と言えるのは、難しいと自覚できた人だけである。
    つまずきの多くは自覚に先立って採点結果として現れる。

    ここでその差を埋める。学習者が言う前に、答案から検出する。

発火の条件（重要）:
    1問間違えるたびに構造を書き換えてはいけない。
    学習者の足元でグラフが暴れると、何を学んでいるのか分からなくなる。
    証拠が溜まってから動く。

    - 初回で要点を全部落とした → 1回で十分な証拠とみなす
    - 部分的な取りこぼし → 2回目の取りこぼしで動く
    - 一度対応したノードは繰り返し分割しない

    根拠は履歴として残す。あとから「なぜこの分割が起きたか」を辿れる。
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from app import i18n
from app.firestore_client import curriculum_ref
from app.schemas import MutationResult, MutationTrigger

logger = logging.getLogger("curricushift.adapt")

# 部分的な取りこぼしで動くまでの回数。
# 1 にすると1問のミスで構造が変わり、落ち着いて学べない。
MISS_STREAK_TO_ADAPT = 2


class GradeRecord(BaseModel):
    """1回分の採点結果。判断に必要な数だけ持つ。"""

    node_id: str
    question: str
    covered: int
    missing: int
    missing_points: list[str] = Field(default_factory=list)

    @property
    def total(self) -> int:
        return self.covered + self.missing


class QuizHistory(BaseModel):
    records: list[GradeRecord] = Field(default_factory=list)
    # 既に構造で対応したノード。同じノードを何度も分割しないための記録。
    adapted_node_ids: list[str] = Field(default_factory=list)


def _ref(curriculum_id: str):
    return curriculum_ref(curriculum_id).collection("state").document("quiz_history")


def load_history(curriculum_id: str) -> QuizHistory:
    snap = _ref(curriculum_id).get()
    if not snap.exists:
        return QuizHistory()
    return QuizHistory(**snap.to_dict())


def save_history(curriculum_id: str, history: QuizHistory) -> None:
    _ref(curriculum_id).set(history.model_dump(mode="json"))


def should_adapt(history: QuizHistory, node_id: str) -> bool:
    """このノードについて、構造を書き換えるだけの証拠が揃ったか。

    「揃ったか」であって「間違えたか」ではない。ここを緩めると
    学習者が一度つまずいただけでカリキュラムが作り替わる。
    """
    if node_id in history.adapted_node_ids:
        return False

    mine = [r for r in history.records if r.node_id == node_id]
    if not mine:
        return False

    latest = mine[-1]
    if latest.missing == 0:
        return False

    # 要点を1つも押さえられていない答案は、それだけで十分な証拠。
    # ここを待つと、まったく歯が立たない学習者を2周させることになる。
    if latest.total > 0 and latest.covered == 0:
        return True

    return sum(1 for r in mine if r.missing > 0) >= MISS_STREAK_TO_ADAPT


def evidence_block(history: QuizHistory, node_id: str, node_title: str, lang: str) -> str:
    """採点結果を、ミューテーション判断のための根拠として文章化する。

    発話と混ぜずに独立した節として渡す。混ぜると
    「学習者がそう言った」という事実でない記録が履歴に残る。
    """
    mine = [r for r in history.records if r.node_id == node_id]
    attempts = len(mine)
    missed: list[str] = []
    for r in mine:
        for p in r.missing_points:
            if p not in missed:
                missed.append(p)

    if i18n.normalize(lang) == "en":
        return f"""

## Observed evidence (not something the learner said)

The learner attempted the comprehension check for "{node_title}" {attempts} time(s)
and repeatedly failed to cover these points:

{chr(10).join(f"- {p}" for p in missed)}

This is a load signal detected from the learner's answers, before they said anything.
Treat it as such: issue a NODE_SPLIT on this node.

Build the FIRST new node so that it directly teaches the missed points above,
at an easier entry level. Do not simply restate the original node in shorter words —
the learner already failed at that level. Name the missed points in its summary.
"""

    return f"""

## 観測された根拠（学習者の発話ではありません）

学習者は「{node_title}」の理解度チェックに {attempts} 回取り組み、
以下の要点を繰り返し押さえられませんでした。

{chr(10).join(f"- {p}" for p in missed)}

これは学習者が何かを言う前に、答案から検出された負荷シグナルです。
そのように扱い、このノードに対して NODE_SPLIT を発行してください。

1つ目の新ノードは、上に挙げた落とした要点そのものを、より易しい入口として
扱うように作ってください。元のノードを短く言い換えただけでは意味がありません
（学習者はその水準で既につまずいています）。落とした要点を summary に明記してください。
"""


def record_and_maybe_adapt(
    curriculum_id: str,
    node_id: str,
    node_title: str,
    question: str,
    covered: list[str],
    missing: list[str],
    lang: str = i18n.DEFAULT,
) -> MutationResult | None:
    """採点結果を記録し、証拠が揃っていればカリキュラムを書き換える。

    Returns:
        書き換えた場合は MutationResult。動かなかった場合は None。
        None は失敗ではなく「まだ動く時ではない」を意味する。
    """
    from app.tools.mutate import mutate_graph

    history = load_history(curriculum_id)
    history.records.append(
        GradeRecord(
            node_id=node_id,
            question=question,
            covered=len(covered),
            missing=len(missing),
            missing_points=list(missing),
        )
    )

    if not should_adapt(history, node_id):
        save_history(curriculum_id, history)
        return None

    # 先に印を付けてから書き換える。書き換えの途中で落ちても、
    # 同じノードで何度も分割が走り続けることは避けたい。
    history.adapted_node_ids.append(node_id)
    save_history(curriculum_id, history)

    block = evidence_block(history, node_id, node_title, lang)
    try:
        result = mutate_graph(
            curriculum_id,
            user_utterance="",
            lang=lang,
            evidence=block,
            forced_trigger=MutationTrigger.QUIZ_FAILURE,
        )
    except Exception as exc:
        # 採点そのものは成功している。ここで例外を投げると、
        # 学習者から見れば「採点が壊れた」ことになる。
        logger.warning("採点由来のミューテーションに失敗: %s", exc)
        return None

    return result if result.mutated else None


__all__ = [
    "GradeRecord",
    "QuizHistory",
    "load_history",
    "save_history",
    "should_adapt",
    "record_and_maybe_adapt",
]
