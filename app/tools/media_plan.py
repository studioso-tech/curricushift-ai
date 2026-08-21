"""この学習者に、このステップをどう見せるかを決める。

なぜ要るか:
    はじめは「概念ノードなら動画」「安いから図解」と、単価と種別で決めていた。
    次に内容を見るようにした。しかしそれでも足りない。

    **内容の性質だけでは「この人にどう学ばせるか」は決まらない。**
    実践先行の人と理論先行の人に同じ図を出していては、持っている情報を
    使っていないのと同じ。落とした要点が「機構」なのか「実物のイメージ」
    なのかでも、必要な形は違う。

    システムは既にその人を知っている。persona、前提知識、その人自身の
    語彙、どの要点を落としたか、何を忘れたか。それを判断に流す。

判断の軸:
    まず、静止画で足りるか動きが要るか。

    温度の窓、しきい値、対比、依存関係 —— これらは**関係**であって、
    時間とともに変わるものではない。図解の方が正確で、拡大しても読める。

    乳化が壊れて戻る、熱が中心へ伝わる、音が変わっていく —— これらは
    **時間そのものが中身**である。静止画に描くと「前」と「後」の2枚になり、
    その間で何が起きたかが最も大事なのに、そこが抜け落ちる。

    後者だけが動画を要する。

    そのうえで、**同じ内容でも人によって要る形が変わる**。
    手を動かして覚える人には、順を追って「やってみせる」形が効く。
    原理から入る人には、関係を一望できる図が効く。
    実物を知らない人には、まず何の話かを見せないと話が入らない。

なぜ理由を書かせるか:
    「動画が良さそう」で選べてしまうと、ほぼ全部が動画になる。
    **静止画では何が伝わらないのか**を言わせることで、
    言えないものは選べなくなる。
"""

from __future__ import annotations

import logging
from functools import lru_cache

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app import i18n, retry
from app.config import settings
from app.firestore_client import curriculum_ref
from app.schemas import CurriculumNode

logger = logging.getLogger("curricushift.media_plan")


class MediaPlan(BaseModel):
    """このステップに用意する形。"""

    # 既定値を与えない。optional にするとモデルが省略してくる。
    diagram: bool = Field(description="機構や関係を図で示すべきか")
    illustration: bool = Field(description="何の話かを掴ませる絵が要るか")
    video: bool = Field(description="時間による変化そのものが中身で、動きが要るか")
    video_reason: str = Field(
        description="動画が要る場合、静止画では何が伝わらないのかを1文で。"
                    "要らない場合は空文字。",
    )


PROMPT = """\
学習ステップ「%(title)s」の理解に、どの形の資料が要るかを決めてください。

## ステップの内容

%(summary)s

## 判断の軸

**静止画で足りるか、動きが要るか。**これだけです。

- **図解（diagram）** — 機構・関係・しきい値・対比・依存関係を示す。
  時間とともに変わらないものは、図の方が正確で、拡大しても読めます。
  ほとんどのステップで有用です。

- **挿絵（illustration）** — 何を扱っているのかを一目で掴ませる絵。
  実物や場面を知らないと話が入ってこないステップで有用です。
  すでに図解で十分伝わる抽象的な内容には要りません。

- **動画（video）** — **時間による変化そのものが中身**のときだけ。
  「壊れて、戻る」「じわじわ伝わる」「だんだん変わる」のように、
  途中経過が理解の本体になっているもの。

## 動画を選ぶときの条件

**静止画では何が伝わらないのかを video_reason に1文で書いてください。**
書けないなら、それは動画を要しません。

「動きがあると分かりやすい」は理由になりません。
「変化の途中が見えないと、なぜそうなるのかが分からない」なら理由になります。

前後2枚の静止画で足りるものは、動画ではありません。
"""


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


def _ref(curriculum_id: str):
    return curriculum_ref(curriculum_id).collection("state").document("media_plan")


def load_all(curriculum_id: str) -> dict[str, MediaPlan]:
    snap = _ref(curriculum_id).get()
    if not snap.exists:
        return {}
    return {k: MediaPlan(**v) for k, v in (snap.to_dict() or {}).items()}


def save_all(curriculum_id: str, plans: dict[str, MediaPlan]) -> None:
    _ref(curriculum_id).set({k: v.model_dump(mode="json") for k, v in plans.items()})


def _learner_block(curriculum_id: str, node: CurriculumNode) -> str:
    """この学習者について分かっていることを、判断に渡す。

    内容だけで決めると、誰に対しても同じ形になる。
    持っている情報を使わないのは、知らないのと同じ。
    """
    from app import knowledge
    from app.firestore_client import get_user

    lines: list[str] = []

    profile = get_user("demo_user")
    if profile and profile.learning_persona:
        guide = _PERSONA_GUIDE.get(profile.learning_persona.value)
        if guide:
            lines.append(f"- 学び方: {guide}")

    slots = knowledge.load_slots(curriculum_id)
    if slots.prior_level:
        lines.append(f"- 前提知識: {slots.prior_level}")
    if slots.goal:
        lines.append(f"- 目的: {slots.goal}")

    # このステップで実際に落とした要点。何が足りていないかの直接の証拠。
    try:
        from app.tools import adapt

        missed: list[str] = []
        for rec in adapt.load_history(curriculum_id).records:
            if rec.node_id == node.node_id:
                missed.extend(rec.missing_points)
        if missed:
            lines.append("- このステップで押さえられなかった要点:")
            for m in dict.fromkeys(missed):
                lines.append(f"    ・{m}")
    except Exception:
        pass

    if not lines:
        return ""
    body = "\n".join(lines)
    return (
        "\n\n## この学習者について分かっていること\n\n"
        f"{body}\n\n"
        "上を踏まえて、**この人に効く形**を選んでください。\n"
        "落とした要点があるなら、それが伝わる形を優先します。\n"
    )


_PERSONA_GUIDE = {
    "practice_first": "手を動かしてから理解する人。順を追って「やってみせる」形が効く。",
    "theory_first": "原理を押さえてから進む人。関係を一望できる図が効く。",
    "visual": "図で理解する人。文章より図の情報量を厚くする。",
    "teaching_oriented": "人に説明することを前提に学ぶ人。"
                         "そのまま生徒に見せられる形が効く。",
}


def decide(node: CurriculumNode, lang: str = i18n.DEFAULT,
           curriculum_id: str = "") -> MediaPlan:
    """このステップを、この学習者にどう見せるかの判断。"""
    prompt = PROMPT % {
        "title": node.title,
        "summary": node.summary or "（要約なし）",
    }
    if curriculum_id:
        prompt += _learner_block(curriculum_id, node)
    prompt += i18n.output_directive(lang)

    response = retry.generate(
        _client(), what="資料の形の判断",
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=MediaPlan,
            temperature=0.2,
        ),
    )
    parsed = response.parsed
    plan = parsed if isinstance(parsed, MediaPlan) else MediaPlan.model_validate_json(response.text)

    # 理由を書けなかったものは動画にしない。
    # ここを緩めると、判断が「動画が良さそう」に流れて全部動画になる。
    if plan.video and len(plan.video_reason.strip()) < 12:
        logger.info("%s: 動画の理由が薄いので静止画にした（%r）",
                    node.node_id, plan.video_reason)
        plan.video = False
        plan.video_reason = ""

    return plan


def ensure(curriculum_id: str, nodes: list[CurriculumNode],
           lang: str = i18n.DEFAULT) -> dict[str, MediaPlan]:
    """未判断のステップだけ決めて保存する。

    一度決めたら変えない。開くたびに判断が揺れると、
    昨日あった動画が今日は無い、ということが起きる。
    """
    plans = load_all(curriculum_id)
    fresh = False
    for node in nodes:
        if node.node_id in plans:
            continue
        try:
            plans[node.node_id] = decide(node, lang=lang, curriculum_id=curriculum_id)
            fresh = True
        except Exception as exc:
            logger.warning("%s の判断に失敗: %s", node.node_id, exc)

    if fresh:
        save_all(curriculum_id, plans)
    return plans


__all__ = ["MediaPlan", "decide", "ensure", "load_all", "save_all"]
