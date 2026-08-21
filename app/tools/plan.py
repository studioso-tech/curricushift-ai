"""ツール4: 初期カリキュラム（DAG）の生成（Phase 3）。

設計方針:
    生成された構造は必ず app.graph の検証を通してから Firestore に書く。
    LLM は善意で循環参照（A の前提が B、B の前提が A）を作ることがあり、
    無検証で永続化すると「次に何を学ぶか」が決定不能になって製品として破綻する。

    検証に落ちた場合は例外にせず、修正指示を添えて1度だけ再生成させる。
    デモの最中に落ちるより、静かに直る方が良い。
"""

from __future__ import annotations

import uuid
from functools import lru_cache

from google import genai
from google.genai import types

from app import graph, i18n
from app import retry
from app.config import settings
from app.firestore_client import list_nodes, nodes_ref, save_curriculum, save_nodes
from app.schemas import (
    Curriculum,
    CurriculumNode,
    CurriculumStatus,
    IngestResult,
    InitialCurriculumPlan,
    LearningSlots,
    QAPair,
    SourceDocument,
    VocabularyBook,
)

MAX_REPAIR_ATTEMPTS = 1


PROMPT = """\
あなたは学習カリキュラム設計の専門家です。
学習者の資料の分析結果と、逆質問への回答が揃いました。これをもとに
学習カリキュラムを **DAG（有向非巡回グラフ）** として設計してください。

## 最重要の制約

学習者の回答を構造に反映してください。
教科書的な順序（基礎理論 → 応用 → 実践）をそのまま返すことは禁止です。

たとえば学習者が「理論より先に手を動かしたい」と答えたなら、
理論ノードは薄くし、手を動かすノードを前に置いてください。
「その分野は専門だ」と答えたなら、該当するノードは作らないでください。
難易度を下げるのではなく、構造そのものを変えてください。

ordering_rationale には、学習者の回答のどの部分を根拠にこの順序にしたのかを
具体的に書いてください。回答を引用してください。

## ノード設計の指針

- 各ノードは 15〜45 分で終わる粒度にしてください。数時間かかるノードは分割します。
- prerequisite_ids には、そのノードを始める前に必ず終えているべきノードだけを
  入れてください。「あると望ましい」程度のものは入れないでください。
  前提が多すぎるグラフは学習者を動けなくします。
- **循環参照を絶対に作らないでください。** A の前提が B で、B の前提が A、
  という関係は成立しません。
- 存在しない node_id を prerequisite_ids に書かないでください。
- node_id は英数字とアンダースコアのみ、内容が分かる短い名前にしてください。
- 資料の分析で見つかった「学習者が説明できない」と書いている箇所には、
  それに答えるノードを必ず用意してください。

## ノードの種別

- concept    : 直感的理解・アナロジー
- theory     : 数式・形式的定義
- hands_on   : 手を動かす実装・実践
- project    : 統合的な実践課題
- application: 学んだ内容を学習者自身の実務に照らす点検
- quiz       : 理解度確認

## 資料の分析結果

%(analysis)s

## 逆質問と学習者の回答

%(qa)s
"""

REPAIR_SUFFIX = """\

## 前回の生成に問題がありました

以下の不整合を修正して、もう一度出力してください。

%(issues)s
"""


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


def _generate(prompt: str) -> InitialCurriculumPlan:
    response = retry.generate(
        _client(), what="カリキュラム生成",
        
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=InitialCurriculumPlan,
            temperature=0.3,
        ),
    )
    parsed = response.parsed
    if isinstance(parsed, InitialCurriculumPlan):
        return parsed
    return InitialCurriculumPlan.model_validate_json(response.text)


def build_initial_curriculum(
    ingest_result: IngestResult,
    qa_pairs: list[QAPair],
    lang: str = i18n.DEFAULT,
    vocabulary: VocabularyBook | None = None,
    slots: LearningSlots | None = None,
) -> InitialCurriculumPlan:
    """資料の分析結果と逆質問への回答から、初期 DAG を生成する。

    生成物は app.graph の検証を通す。不整合があれば修正指示を付けて再生成する。

    Args:
        lang: 出力言語（ja / en）。ノード名や順序の根拠がこの言語で生成される。

    Raises:
        ValueError: 再生成しても不整合が解消しない場合。
    """
    analysis = ingest_result.model_dump_json(indent=2, exclude_none=True)
    qa_text = "\n\n".join(f"Q: {p.question}\nA: {p.answer}" for p in qa_pairs)

    # 第3層（知識層）からの供給。学習者自身の語彙と、分かっている前提。
    knowledge = ""
    if slots:
        knowledge += slots.prompt_block()
    if vocabulary:
        knowledge += vocabulary.prompt_block()

    prompt = (
        PROMPT % {"analysis": analysis, "qa": qa_text}
        + knowledge
        + i18n.output_directive(lang)
    )

    plan = _generate(prompt)

    for _ in range(MAX_REPAIR_ATTEMPTS):
        issues = graph.find_issues(plan.nodes)
        if not issues:
            return plan
        detail = "\n".join(f"- [{i.kind}] {i.detail}" for i in issues)
        plan = _generate(prompt + REPAIR_SUFFIX % {"issues": detail})

    issues = graph.find_issues(plan.nodes)
    if issues:
        raise ValueError(
            "生成された構造の不整合が解消しませんでした:\n"
            + "\n".join(f"- [{i.kind}] {i.detail}" for i in issues)
        )
    return plan


def persist_curriculum(
    plan: InitialCurriculumPlan,
    *,
    owner_uid: str,
    sources: list[SourceDocument] | None = None,
    curriculum_id: str | None = None,
    replace: bool = True,
) -> tuple[str, list[CurriculumNode]]:
    """初期 DAG を Firestore に永続化する。

    ノードの priority はトポロジカル順序で採番する。UI はこの値で
    ノードを並べるため、実行のたびに順序が揺れないことが重要。

    Args:
        replace: 既存ノードのうち、新しい計画に含まれないものを削除する。
            既定で True。これを怠ると、同じ curriculum_id で作り直したときに
            前回のノードが残留してグラフが混ざる（実際に、7ノードのカリキュラムを
            5ノードで作り直したら12ノードになる事故が起きた）。

    Returns:
        (curriculum_id, 書き込んだノード一覧)
    """
    cid = curriculum_id or f"c_{uuid.uuid4().hex[:12]}"

    order = graph.topological_order(plan.nodes)
    rank = {nid: i for i, nid in enumerate(order)}

    nodes = [
        CurriculumNode(
            node_id=d.node_id,
            title=d.title,
            type=d.type,
            difficulty=d.difficulty,
            prerequisite_ids=d.prerequisite_ids,
            estimated_minutes=d.estimated_minutes,
            summary=d.summary,
            priority=rank.get(d.node_id, 999),
        )
        for d in plan.nodes
    ]

    save_curriculum(
        Curriculum(
            curriculum_id=cid,
            owner_uid=owner_uid,
            title=plan.title,
            goal=plan.goal,
            source_documents=sources or [],
            status=CurriculumStatus.ACTIVE,
        )
    )

    if replace:
        keep = {n.node_id for n in nodes}
        for existing in list_nodes(cid):
            if existing.node_id not in keep:
                nodes_ref(cid).document(existing.node_id).delete()

    save_nodes(cid, nodes)
    return cid, nodes


__all__ = ["build_initial_curriculum", "persist_curriculum", "MAX_REPAIR_ATTEMPTS"]
