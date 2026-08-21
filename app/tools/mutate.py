"""ツール3: DAG ミューテーションエンジン（Phase 4・本プロジェクトの核心）。

設計方針:
    1. 返り値を MutationPatch（JSON Schema）に強制する。
       自由記述を許すと「説明しただけで実際にはグラフが変わっていない」という
       デモ事故が起きる。構造化出力で構造的に防ぐ。

    2. 宣言した mutation_type と中身の整合を検査する。
       NODE_SPLIT と言いながら new_nodes が空、というパッチは無意味。
       スキーマだけでは防げないので明示的に検査する。

    3. **適用後**のグラフを検証してから書き込む。
       パッチ単体が正しくても、既存グラフと合成した結果に閉路が生まれることがある。
       検証は必ず合成後の全ノードに対して行う。

    4. Firestore へは差分だけを書く。グラフ全体の再書き込みはしない。

    5. UI 側の描画トリガーは MutationResult.mutated と Firestore の書き込みイベント。
       エージェントの説明文は描画に一切影響させない。
"""

from __future__ import annotations

import uuid
from functools import lru_cache

from google import genai
from google.genai import types

from app import graph, i18n
from app import knowledge as knowledge_layer
from app import retry
from app.config import settings
from app.firestore_client import (
    get_curriculum,
    get_user,
    list_nodes,
    record_mutation,
    save_nodes,
    user_ref,
)
from app.schemas import (
    CurriculumNode,
    MutationPatch,
    MutationRecord,
    MutationResult,
    MutationTrigger,
    MutationType,
    NodeStatus,
)

MAX_REPAIR_ATTEMPTS = 1

# PROMOTE_PRIORITY で繰り上げたノードに与える優先度。
# 既存ノードは 0 起点のトポロジカル順で採番されるため、負値なら確実に先頭へ来る。
_PROMOTED_PRIORITY = -1000


PROMPT = """\
あなたは学習カリキュラムの協調パートナーです。
学習者の発話を受けて、カリキュラム（有向非巡回グラフ）を書き換えるか判断してください。

## 現在のカリキュラム

%(graph)s

## 学習者の発話

「%(utterance)s」

（発話が空の場合、判断の根拠は下の「観測された根拠」の節にあります。
　発話が無いことを理由に NO_CHANGE を返さないでください。）

## 判断

発話に以下のシグナルがあれば、対応するミューテーションを発行してください。

| シグナル | 例 | ミューテーション |
|---|---|---|
| 負荷 | 難しすぎる、心が折れそう、細かすぎる、分量が多い | NODE_SPLIT |
| 退屈・逸脱 | 理論はいい、実践を早く、順番を変えたい | PREREQ_REWIRE |
| 既存知識の表明 | その分野は専門だ、実務でやっている、説明不要 | DEMOTE_TO_REFERENCE |
| 外部制約 | 締切、出発日、来週まで、期日が決まった | PROMOTE_PRIORITY |
| 目的の変化 | 人に教えたい、資料にしたい、使い道が変わった | NODE_SPLIT または PREREQ_REWIRE |

**どのシグナルも無ければ NO_CHANGE を返してください。**
相槌・感想・単なる質問に対して構造を変えてはいけません。
無理に変更を捏造すると、学習者の足元でグラフが暴れることになります。
NO_CHANGE のときは trigger に none を指定してください。
実在しないトリガーを選ぶと、履歴に事実と異なる記録が残ります。

## 各ミューテーションの作り方

**NODE_SPLIT**
- source_node_id に分割対象を指定します。
- new_nodes に、段階を踏んだ2つ以上のノードを作ります。
  1つ目はより易しい入口（concept）、2つ目でその先（hands_on / theory）という順にします。
- deprecated_node で元ノードを reference_only に落とします。
- rewired_edges で、新ノードから元ノードの後続へ辺をつなぎ直します。

**DEMOTE_TO_REFERENCE**
- deprecated_node で対象を reference_only にします。
- **難易度を下げるのではなく、学習経路から外すこと。** これが重要です。
- そのノードを前提にしていた後続がある場合、rewired_edges で別の前提につなぎ替えます。

**PROMOTE_PRIORITY**
- promoted_node_ids に、繰り上げるノードを列挙します。
- 期日制約の場合、「その時点でしか取得できない情報か」を基準に選んでください。
  難易度や興味で選んではいけません。

**PREREQ_REWIRE**
- rewired_edges に、適用後に存在すべき辺を列挙します。from が to の前提になります。
- 経路から外すノードがあれば deprecated_node も併用します。

## 厳守事項

- 存在しない node_id を参照しないでください。新設するノードは new_nodes に必ず含めます。
- **循環参照を作らないでください。** A の前提が B で B の前提が A、は成立しません。
- rationale には、何をどう変えたかを学習者向けに1〜2文で書いてください。
  「変更しました」だけでは不十分です。どのノードをどうしたかを書いてください。
- 学習者の学習特性が読み取れた場合のみ persona_update を設定してください。
"""

REPAIR_SUFFIX = """\

## 前回のパッチに問題がありました

以下を修正して、もう一度出力してください。

%(issues)s
"""


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


# ---------------------------------------------------------------------------
# 検査
# ---------------------------------------------------------------------------


def validate_patch_shape(patch: MutationPatch, current_ids: set[str]) -> list[str]:
    """宣言した mutation_type と中身の整合を検査する。

    スキーマは「型が正しいこと」しか保証しない。
    NODE_SPLIT と宣言しながら new_nodes が空、というパッチは型としては妥当だが
    意味が無い。ここで弾く。
    """
    problems: list[str] = []
    mt = patch.mutation_type

    if mt is MutationType.NO_CHANGE:
        if patch.new_nodes or patch.rewired_edges or patch.promoted_node_ids or patch.deprecated_node:
            problems.append("NO_CHANGE なのに変更内容が含まれています")
        return problems

    if mt is MutationType.NODE_SPLIT:
        if len(patch.new_nodes) < 2:
            problems.append(
                f"NODE_SPLIT には new_nodes が2つ以上必要です（現在 {len(patch.new_nodes)} 件）"
            )
        if not patch.source_node_id:
            problems.append("NODE_SPLIT には source_node_id が必要です")

    if mt is MutationType.DEMOTE_TO_REFERENCE and not patch.deprecated_node:
        problems.append("DEMOTE_TO_REFERENCE には deprecated_node が必要です")

    if mt is MutationType.PROMOTE_PRIORITY and not patch.promoted_node_ids:
        problems.append("PROMOTE_PRIORITY には promoted_node_ids が必要です")

    if mt is MutationType.PREREQ_REWIRE and not patch.rewired_edges:
        problems.append("PREREQ_REWIRE には rewired_edges が必要です")

    # 参照先の存在チェック（新設ノードも参照可能とみなす）
    known = current_ids | {n.node_id for n in patch.new_nodes}
    for ref, label in (
        [(patch.source_node_id, "source_node_id")] if patch.source_node_id else []
    ) + (
        [(patch.deprecated_node.node_id, "deprecated_node")] if patch.deprecated_node else []
    ) + [
        (nid, "promoted_node_ids") for nid in patch.promoted_node_ids
    ] + [
        (e.from_id, "rewired_edges.from") for e in patch.rewired_edges
    ] + [
        (e.to, "rewired_edges.to") for e in patch.rewired_edges
    ]:
        if ref not in known:
            problems.append(f"{label} が存在しないノードを参照しています: {ref}")

    return problems


# ---------------------------------------------------------------------------
# 適用
# ---------------------------------------------------------------------------


def apply_patch(
    current: list[CurriculumNode], patch: MutationPatch
) -> tuple[list[CurriculumNode], set[str]]:
    """パッチを現在のノード集合に合成する（Firestore には書かない）。

    Returns:
        (適用後のノード一覧, 変更されたノードIDの集合)
    """
    by_id = {n.node_id: n.model_copy(deep=True) for n in current}
    changed: set[str] = set()

    # 1. 新設ノード
    for draft in patch.new_nodes:
        by_id[draft.node_id] = CurriculumNode(
            node_id=draft.node_id,
            title=draft.title,
            type=draft.type,
            difficulty=draft.difficulty,
            prerequisite_ids=list(draft.prerequisite_ids),
            estimated_minutes=draft.estimated_minutes,
            summary=draft.summary,
        )
        changed.add(draft.node_id)

    # 2. 経路から外すノード
    if patch.deprecated_node:
        dep = patch.deprecated_node
        node = by_id.get(dep.node_id)
        if node:
            node.status = dep.new_status
            node.prerequisite_ids = list(dep.prerequisite_ids)
            changed.add(dep.node_id)

        # 参照資料に落ちたノードは、他ノードの前提から外す。
        # ここを忘れると「必須経路から外したはずのノードが後続をブロックし続ける」
        # という、UI 上は分からない致命的な状態になる。
        if dep.new_status is NodeStatus.REFERENCE_ONLY:
            for other in by_id.values():
                if dep.node_id in other.prerequisite_ids:
                    other.prerequisite_ids = [
                        p for p in other.prerequisite_ids if p != dep.node_id
                    ]
                    changed.add(other.node_id)

    # 3. 依存辺の張り替え（from が to の前提になる）
    for edge in patch.rewired_edges:
        target = by_id.get(edge.to)
        if target and edge.from_id not in target.prerequisite_ids:
            target.prerequisite_ids.append(edge.from_id)
            changed.add(edge.to)

    # 4. 優先度の繰り上げ
    for nid in patch.promoted_node_ids:
        node = by_id.get(nid)
        if node:
            node.priority = _PROMOTED_PRIORITY
            changed.add(nid)

    return list(by_id.values()), changed


def _renumber_priority(nodes: list[CurriculumNode], promoted: set[str]) -> None:
    """トポロジカル順で priority を採番し直す。

    繰り上げ指定されたノードは負値のまま据え置き、UI 上で確実に先頭へ来るようにする。
    """
    order = graph.topological_order(nodes)
    rank = {nid: i for i, nid in enumerate(order)}
    for node in nodes:
        if node.node_id in promoted:
            continue
        node.priority = rank.get(node.node_id, 999)


# ---------------------------------------------------------------------------
# 生成 → 検証 → 適用
# ---------------------------------------------------------------------------


_PERSONA_GUIDE = {
    "practice_first": "手を動かしてから理解する学習者です。分割するなら実装・実践を先に置き、"
                      "理論はその裏付けとして後ろに回してください。",
    "theory_first": "原理を押さえてから進む学習者です。分割するなら概念の整理を先に置いてください。",
    "visual": "図解で理解する学習者です。抽象概念のノードには、図で示せる切り口を優先してください。",
    "teaching_oriented": "人に説明することを前提に学ぶ学習者です。分割や再配線をするとき、"
                         "最後が「人に説明できる状態」に向かう並びを保ってください。",
}


def _persona_block(curriculum_id: str) -> str:
    """学習persona を実際に生成へ効かせる。

    判定して保存するだけでは意味がない。構造の作り方に反映して初めて
    「学習者の考え方に適応する」と言える。
    """
    curriculum = get_curriculum(curriculum_id)
    if not curriculum:
        return ""
    profile = get_user(curriculum.owner_uid)
    if not profile:
        return ""
    guide = _PERSONA_GUIDE.get(profile.learning_persona.value)
    if not guide:
        return ""
    return f"\n\n## この学習者の学び方\n\n{guide}"


def _render_graph(nodes: list[CurriculumNode]) -> str:
    try:
        order = graph.topological_order(nodes)
    except ValueError:
        order = [n.node_id for n in nodes]
    by_id = {n.node_id: n for n in nodes}

    lines = []
    for nid in order:
        n = by_id[nid]
        prereq = ", ".join(n.prerequisite_ids) if n.prerequisite_ids else "なし"
        lines.append(
            f"- {n.node_id} | {n.title} | 種別={n.type.value} | 難易度={n.difficulty.value} "
            f"| 状態={n.status.value} | 想定={n.estimated_minutes or '-'}分 | 前提={prereq}"
        )
    return "\n".join(lines)


def _generate(prompt: str) -> MutationPatch:
    response = retry.generate(
        _client(), what="カリキュラムの変異",
        
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=MutationPatch,
            temperature=0.2,
        ),
    )
    parsed = response.parsed
    if isinstance(parsed, MutationPatch):
        return parsed
    return MutationPatch.model_validate_json(response.text)


def _force(patch: MutationPatch, trigger: MutationTrigger | None) -> None:
    """発話以外が起点のとき、trigger を呼び出し側の事実で上書きする。

    モデルに選ばせると発話由来のトリガー（user_frustration_signal 等）を
    選んでしまい、誰も何も言っていないのに「学習者が難しいと言った」と
    履歴に残る。起点を知っているのは呼び出し側なので、そちらを優先する。
    """
    if trigger is not None and patch.mutation_type is not MutationType.NO_CHANGE:
        patch.trigger = trigger


def mutate_graph(
    curriculum_id: str,
    user_utterance: str,
    lang: str = i18n.DEFAULT,
    evidence: str = "",
    forced_trigger: MutationTrigger | None = None,
) -> MutationResult:
    """学習者の発話、または観測された根拠を起点に DAG を実際に書き換える。

    Args:
        curriculum_id: 対象カリキュラムのID。
        user_utterance: ミューテーションの契機となった学習者の発話。
        lang: 出力言語（ja / en）。新設ノード名と変更理由がこの言語で生成される。
        evidence: 発話以外の根拠（採点結果など）。発話と混ぜずに別節で渡す。
            混ぜると「学習者がそう言った」という事実でない記録が履歴に残る。
        forced_trigger: 根拠が発話でない場合の trigger。モデルに選ばせると
            発話由来のトリガーを選んでしまい、履歴に嘘が残る。

    Returns:
        MutationResult。mutated が False のとき Firestore は一切変更されていない。
    """
    current = list_nodes(curriculum_id)
    if not current:
        raise ValueError(f"カリキュラム {curriculum_id} にノードがありません")

    current_ids = {n.node_id for n in current}

    # 第3層（知識層）からの供給。
    # 新設するノードも学習者自身の言葉で書かれてほしいので、
    # ミューテーションにも辞書を渡す。初期生成のときだけ渡しても、
    # 分割で生まれたノードが専門用語だけの名前になってしまう。
    knowledge = knowledge_layer.load_slots(curriculum_id).prompt_block()
    book = knowledge_layer.load_vocabulary(curriculum_id)
    knowledge += book.prompt_block()
    knowledge += _persona_block(curriculum_id)

    prompt = (
        PROMPT % {"graph": _render_graph(current), "utterance": user_utterance}
        + evidence
        + knowledge
        + i18n.output_directive(lang)
    )

    def check(p: MutationPatch) -> tuple[list[str], list[CurriculumNode], set[str]]:
        """形式検査 → 適用 → 合成後グラフの検査。"""
        problems = validate_patch_shape(p, current_ids)
        if problems or p.mutation_type is MutationType.NO_CHANGE:
            return problems, [], set()
        merged, changed = apply_patch(current, p)
        # パッチ単体が正しくても、既存グラフと合成した結果に閉路が生まれうる。
        # 必ず合成後の全ノードを検証する。
        problems = [f"[{i.kind}] {i.detail}" for i in graph.find_issues(merged)]
        return problems, merged, changed

    patch = _generate(prompt)
    _force(patch, forced_trigger)
    problems, merged, changed = check(patch)

    for _ in range(MAX_REPAIR_ATTEMPTS):
        if not problems:
            break
        patch = _generate(
            prompt + REPAIR_SUFFIX % {"issues": "\n".join(f"- {p}" for p in problems)}
        )
        _force(patch, forced_trigger)
        problems, merged, changed = check(patch)

    if problems:
        raise ValueError("パッチの不整合が解消しませんでした:\n" + "\n".join(problems))

    # --- NO_CHANGE なら Firestore に触れない -------------------------------
    if patch.mutation_type is MutationType.NO_CHANGE:
        return MutationResult(
            mutated=False,
            patch=patch,
            message=patch.rationale,
            node_count_before=len(current),
            node_count_after=len(current),
            changed_node_ids=[],
        )

    # --- 差分を Firestore へ ----------------------------------------------
    # 新設ノードに、学習者自身の言葉を機械的に結びつける。
    # プロンプトで頼むだけでは適用率が100%にならないため、コード側でも通す。
    new_ids = {d.node_id for d in patch.new_nodes}
    if new_ids and book.entries:
        knowledge_layer.anchor_nodes([n for n in merged if n.node_id in new_ids], book, lang)

    _renumber_priority(merged, set(patch.promoted_node_ids))
    by_id = {n.node_id: n for n in merged}

    # 優先度の採番は全ノードに波及しうるので、変更があったものだけ書く
    original = {n.node_id: n for n in current}
    to_write = [
        n
        for n in merged
        if n.node_id in changed
        or n.node_id not in original
        or original[n.node_id].priority != n.priority
    ]
    save_nodes(curriculum_id, to_write)

    record_mutation(
        MutationRecord(
            mutation_id=f"m_{uuid.uuid4().hex[:12]}",
            curriculum_id=curriculum_id,
            patch=patch,
            user_utterance=user_utterance,
        )
    )

    # persona はカリキュラムではなく学習者に属する情報なので users/{uid} 側へ書く。
    # カリキュラム文書に書くとスキーマ外のフィールドが混入し、以後の読み戻しで壊れる。
    if patch.persona_update:
        curriculum = get_curriculum(curriculum_id)
        if curriculum:
            # uid も併せて書く。merge=True で persona だけ書くと、
            # 文書が先にできた場合に uid の無い文書が残り、読み戻しで落ちる。
            user_ref(curriculum.owner_uid).set(
                {
                    "uid": curriculum.owner_uid,
                    "learning_persona": patch.persona_update.value,
                },
                merge=True,
            )

    return MutationResult(
        mutated=True,
        patch=patch,
        message=patch.rationale,
        node_count_before=len(current),
        node_count_after=len(merged),
        changed_node_ids=sorted(changed),
    )


__all__ = [
    "mutate_graph",
    "apply_patch",
    "validate_patch_shape",
    "MAX_REPAIR_ATTEMPTS",
]
