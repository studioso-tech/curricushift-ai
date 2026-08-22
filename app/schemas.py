"""CurricuShift AI — Firestore データモデルとミューテーション・パッチのスキーマ定義。

このモジュールが本プロジェクトの設計上の中核。カリキュラムを「文字列」ではなく
「状態を持つDAG」として表現し、エージェントによる書き換えを JSON Schema で
拘束することで、LLM の自由記述に依存しない再現性を担保する。

Firestore コレクション構成:
    users/{uid}
    curricula/{cid}
    curricula/{cid}/nodes/{nid}
    curricula/{cid}/mutations/{mid}
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import ClassVar

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# 列挙型
# ---------------------------------------------------------------------------


class LearningPersona(str, Enum):
    """学習特性。セッションを通じてプロファイリングし、以後の構造生成に反映する。

    語彙はドメイン非依存にしてある。本プロダクトは開発・料理・旅行設計・
    ガバナンスなど分野を問わず使うため、"code_first" のような開発者前提の
    語彙を置くと、料理の学習者が "code_first" に分類されるような破綻が起きる。
    """

    PRACTICE_FIRST = "practice_first"      # 先に手を動かし、後から理屈を回収する
    THEORY_FIRST = "theory_first"          # 原理を押さえてから実践に入る
    VISUAL = "visual"                      # 図解・可視化で理解する
    TEACHING_ORIENTED = "teaching_oriented"  # 人に説明することを前提に学ぶ
    UNKNOWN = "unknown"


class NodeType(str, Enum):
    """学習ノードの種別。UI 上の見た目と、ミューテーション時の分割方針を決める。"""

    CONCEPT = "concept"        # 直感的理解・アナロジー
    THEORY = "theory"          # 数式・形式的定義
    HANDS_ON = "hands_on"      # 手を動かす実装
    PROJECT = "project"        # 統合的な実践課題
    APPLICATION = "application"  # 学習内容を自分の実務に照らす点検ノード
    QUIZ = "quiz"              # 理解度確認


class NodeStatus(str, Enum):
    """ノードの進行状態。

    REFERENCE_ONLY は「学習経路から外れたが参照はできる」状態で、
    DEMOTE_TO_REFERENCE ミューテーションの着地点。
    NEEDS_REVIEW は知識源の更新によって完了状態が巻き戻された状態。
    """

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    REFERENCE_ONLY = "reference_only"
    NEEDS_REVIEW = "needs_review"


class Difficulty(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class MutationType(str, Enum):
    """DAG に対して発行できる操作。Phase 4 で実装する4種を核とする。

    企画書 4章の定義に対応。デモシナリオ4本はすべてこの組み合わせで説明できる。
    """

    NODE_SPLIT = "NODE_SPLIT"                    # 1ノードを段階的な複数ノードへ分割
    PREREQ_REWIRE = "PREREQ_REWIRE"              # 前提条件の張り替え
    DEMOTE_TO_REFERENCE = "DEMOTE_TO_REFERENCE"  # 必須経路から参照資料へ格下げ
    PROMOTE_PRIORITY = "PROMOTE_PRIORITY"        # 優先度の繰り上げ

    # 構造を変える必要がない場合。
    # これを用意しないと、モデルは「何か変えなければ」と考えて
    # 不要なミューテーションを捏造する。相槌や質問に対して
    # グラフが暴れるのを防ぐための逃げ道。
    NO_CHANGE = "NO_CHANGE"


class MutationTrigger(str, Enum):
    """ミューテーションの発火要因。デモシナリオごとに異なる要因を実演する。"""

    USER_FRUSTRATION = "user_frustration_signal"    # 「難しすぎる」
    USER_GOAL_SHIFT = "user_goal_shift"             # 学習目的そのものの変化
    USER_PACE_REQUEST = "user_pace_request"         # 「実践を早く」
    DEADLINE_CONSTRAINT = "deadline_constraint"     # 外部の期日
    EXISTING_EXPERTISE = "existing_expertise"       # 既存知識の検出による剪定
    SOURCE_UPDATED = "source_updated"               # 知識源の更新（エージェント自律）

    # 理解度チェックの結果から、学習者が言葉にする前に検出したもの。
    # 「難しい」と言えるのは、難しいと自覚できた人だけ。
    # つまずきの多くは自覚の前に採点結果として現れる。
    QUIZ_FAILURE = "quiz_failure_signal"            # 同じノードで要点を落とし続けている
    RETENTION_DECAY = "retention_decay_signal"      # 一度身についた内容を忘れている

    # 個々のつまずきではなく、溜まったもの全体を見た判断。
    # ここまでの理解・定着・進み具合・期日を俯瞰し、
    # 「この道のままで目的に届くか」を問い直したときに立つ。
    DIRECTION_REVIEW = "direction_review"           # 節目の進路見直し

    # 変更が不要だった場合。これを用意しないと、NO_CHANGE のときにモデルが
    # 実在しないトリガー（例:「ペース変更要求」）を選んで履歴に嘘が残る。
    NONE = "none"


class CurriculumStatus(str, Enum):
    DRAFT = "draft"          # 資料投入済み・逆質問中
    ACTIVE = "active"        # 学習進行中
    ARCHIVED = "archived"


class SourceKind(str, Enum):
    """取り込む資料の種別。マルチモーダル取り込みの対象。"""

    PDF = "pdf"
    IMAGE = "image"          # 手書きノートの写真・板書
    AUDIO = "audio"          # 音声メモ
    VIDEO = "video"
    URL = "url"
    TEXT = "text"


# ---------------------------------------------------------------------------
# ドキュメント本体
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserProfile(BaseModel):
    """users/{uid}

    学習persona は「出題の難易度調整」ではなく「カリキュラム構造そのものの剪定」に
    使う点が本プロジェクトの差別化要素。
    """

    uid: str
    display_name: str | None = None
    learning_persona: LearningPersona = LearningPersona.UNKNOWN
    frustration_count: int = 0
    preferred_pace: str | None = None  # 例: "3週間で完了したい"
    known_domains: list[str] = Field(
        default_factory=list,
        description="既に習得済みの分野。該当ノードの剪定（Pruning）判断に使う。",
    )
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class SourceDocument(BaseModel):
    """取り込んだ元資料1件のメタデータ。

    checksum は Phase 4 の SOURCE_UPDATED 検知（知識源の更新によるノード自己失効）
    のために保持する。
    """

    source_id: str
    kind: SourceKind
    uri: str
    title: str | None = None
    checksum: str | None = None
    ingested_at: datetime = Field(default_factory=_utcnow)


class Curriculum(BaseModel):
    """curricula/{cid}"""

    curriculum_id: str
    owner_uid: str
    title: str
    goal: str | None = Field(
        default=None,
        description="ユーザーが Socratic 対話で言語化した学習目的。",
    )
    source_documents: list[SourceDocument] = Field(default_factory=list)
    status: CurriculumStatus = CurriculumStatus.DRAFT
    deadline: datetime | None = Field(
        default=None,
        description="外部の期日制約。DEADLINE_CONSTRAINT ミューテーションの根拠。",
    )
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class CurriculumNode(BaseModel):
    """curricula/{cid}/nodes/{nid}

    prerequisite_ids がグラフのエッジそのもの。DAG の非巡回性は
    書き込み時に検証する（Phase 4）。
    """

    node_id: str
    title: str
    type: NodeType
    status: NodeStatus = NodeStatus.TODO
    difficulty: Difficulty = Difficulty.MEDIUM
    prerequisite_ids: list[str] = Field(default_factory=list)
    estimated_minutes: int | None = None
    priority: int = Field(
        default=100,
        description="小さいほど先。PROMOTE_PRIORITY で書き換わる。",
    )
    summary: str | None = None
    source_refs: list[str] = Field(
        default_factory=list,
        description="根拠となる SourceDocument.source_id。SOURCE_UPDATED 時の波及範囲判定に使う。",
    )
    location_bound: bool = Field(
        default=False,
        description="その場所でしか取得できない情報か（旅行シナリオの優先度判定に使う）。",
    )
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


# ---------------------------------------------------------------------------
# 第3層（知識層）: 学習者語彙辞書
# ---------------------------------------------------------------------------


class VocabularyEntry(BaseModel):
    """学習者自身の言葉と、専門用語の対応。

    ingest_multimodal が見つける vocabulary_gap つきの対応関係を、
    使い捨てにせず辞書として永続化したもの。

    この辞書が「学習者自身の言葉で教材を書く」ことを支える。
    ただし専門用語を消すのではなく、両者を結びつけるのが目的である。
    学習者は専門用語を覚えたくて学んでいるのであって、
    専門用語を隠してしまっては学習が成立しない。
    """

    learner_term: str = Field(description="学習者が実際に使っている言い方。資料からの引用。")
    formal_term: str = Field(description="同じ現象を指す専門用語。")
    source_id: str = Field(description="learner_term の出どころ。")
    locator: str = Field(description="資料内の位置。")
    note: str | None = Field(
        default=None,
        description="両者がどう対応するかの一文。",
    )


class VocabularyBook(BaseModel):
    """curricula/{cid}/state/vocabulary

    学習が進むほど育つ。ミューテーションで新しい対応が見つかれば追記する。
    """

    entries: list[VocabularyEntry] = Field(default_factory=list)

    def prompt_block(self, limit: int = 24) -> str:
        """プロンプトへ差し込む辞書ブロック。

        空なら空文字を返す。辞書が無いのに見出しだけ出すと、
        モデルが存在しない対応を捏造しはじめる。
        """
        if not self.entries:
            return ""
        lines = [
            f"- 「{e.learner_term}」（{e.source_id} / {e.locator}） ＝ {e.formal_term}"
            for e in self.entries[:limit]
        ]
        return (
            "\n\n## 学習者自身の語彙\n\n"
            "この学習者は、専門用語を知らないまま同じ現象を自分の言葉で捉えています。\n"
            "ノード名や説明を書くとき、**専門用語だけで書かない**でください。\n"
            "学習者が実際に使っている言い方を併記し、「自分が既にやっていることの話だ」と\n"
            "分かるようにしてください。専門用語を隠す必要はありません。両方を結びつけます。\n\n"
            + "\n".join(lines)
        )


# ---------------------------------------------------------------------------
# 第3層（知識層）: 学習スロット
# ---------------------------------------------------------------------------


class LearningSlots(BaseModel):
    """カリキュラムを作る前に埋まっているべき情報。

    設計思想は「手戻りのない情報を引き出す」こと。
    不完全な情報でカリキュラムを作ると、学習者が即座に「違う」と言い、
    作り直しになる。埋まるまで作らない。

    ただし一度に全部訊かない。3件以上並べると答える前に離脱するため、
    未充足のものを1〜2件ずつ訊く。
    """

    goal: str | None = Field(default=None, description="何のために学ぶのか。")
    outcome: str | None = Field(
        default=None,
        description="学習の出口。自分の実践のためか、人に教えるためか、資格か。",
    )
    prior_level: str | None = Field(default=None, description="前提知識の水準。")
    time_budget: str | None = Field(default=None, description="使える時間。")
    deadline: str | None = Field(default=None, description="期日があるか。")
    known_domains: list[str] = Field(
        default_factory=list,
        description="既に習得済みで、学習経路から外してよい分野。",
    )

    # カリキュラムを作るのに最低限これだけは要る。
    # ClassVar を付けないと Pydantic がフィールドとして扱おうとして落ちる。
    REQUIRED: ClassVar[tuple[str, ...]] = ("goal", "outcome", "prior_level")

    def missing(self) -> list[str]:
        return [k for k in self.REQUIRED if not getattr(self, k)]

    def is_ready(self) -> bool:
        return not self.missing()

    def merge(self, other: "LearningSlots") -> "LearningSlots":
        """ラチェット方式で統合する。

        一度埋まったスロットは、後の分析で空と判定されても空に戻さない。
        分類器は文脈を得て再解釈するため充足は単調増加にならず、
        素直に上書きすると永久に未充足のままループする。
        """
        merged = self.model_copy(deep=True)
        for field in ("goal", "outcome", "prior_level", "time_budget", "deadline"):
            new = getattr(other, field)
            if new:
                setattr(merged, field, new)
        merged.known_domains = sorted(set(merged.known_domains) | set(other.known_domains))
        return merged

    def prompt_block(self) -> str:
        rows = [
            ("学習の目的", self.goal),
            ("学習の出口", self.outcome),
            ("前提知識の水準", self.prior_level),
            ("使える時間", self.time_budget),
            ("期日", self.deadline),
            ("既習分野", "、".join(self.known_domains) if self.known_domains else None),
        ]
        lines = [f"- {label}: {value or '（未把握）'}" for label, value in rows]
        return "\n\n## 学習者について分かっていること\n\n" + "\n".join(lines)


# ---------------------------------------------------------------------------
# Socratic 対話と初期カリキュラム生成（Phase 3）
# ---------------------------------------------------------------------------


class SocraticQuestion(BaseModel):
    """学習者に投げる逆質問。

    汎用チャットボットとの差は「根拠を持って訊く」ことにある。
    「学習目標を教えてください」ではなく「あなたの資料のここにこう書かれているが、
    これはどちらの意味か」と訊けるかどうか。そのため evidence を必須に近い扱いにする。
    """

    question_id: str
    text: str = Field(description="学習者に見せる質問文。1〜2文で簡潔に。")
    intent: str = Field(description="この質問で何を確かめたいのか（学習者には見せない）。")
    evidence: list[Evidence] = Field(
        default_factory=list,
        description="この質問の根拠になった資料上の箇所。空にしないこと。",
    )
    answer_options: list[str] = Field(
        default_factory=list,
        description="想定される回答の型。UI の選択肢としてそのまま提示できる粒度にする。",
    )


class ProbeResult(BaseModel):
    """socratic_probe の返り値。

    質問は最大2件に絞る。3件以上並べると学習者が答える前に離脱するため、
    「最も構造を左右する問い」だけを選ばせる。
    """

    # 既定値を与えない（必須フィールドにする）。理由は InitialCurriculumPlan.nodes を参照。
    questions: list[SocraticQuestion]


class QAPair(BaseModel):
    """逆質問と、それに対する学習者の回答。初期グラフ生成の入力になる。"""

    question: str
    answer: str


class InitialCurriculumPlan(BaseModel):
    """初期 DAG の生成結果。

    ノードの並びは学習者の回答を反映していなければならない。
    「実装は未経験」と答えたなら理論ノードを薄く、手を動かすノードを先に置く。
    回答を無視した教科書順を返した時点で、このプロダクトの価値は消える。
    """

    title: str = Field(description="カリキュラム全体のタイトル。")
    goal: str = Field(description="学習者の回答から言語化した学習目的。")

    # 既定値を与えてはいけない。
    # Pydantic で default_factory を付けると生成される JSON Schema 上で
    # そのフィールドが optional になり、モデルは最も生成コストの高い nodes を
    # 丸ごと省略してくる（実測: finish_reason=STOP のまま nodes キー自体が無い
    # レスポンスが返り、タイトルと根拠だけのカリキュラムが生成された）。
    # 構造化出力では「必ず出させたいフィールドに既定値を置かない」こと。
    nodes: list[NodeDraft]

    ordering_rationale: str = Field(
        description="なぜこの順序にしたのか。学習者の回答のどこを根拠にしたかを明記する。",
    )
    persona: LearningPersona = LearningPersona.UNKNOWN


# ---------------------------------------------------------------------------
# ミューテーション・パッチ
# ---------------------------------------------------------------------------


class NodeDraft(BaseModel):
    """ミューテーションで新規生成されるノード（永続化前）。"""

    node_id: str
    title: str
    type: NodeType
    difficulty: Difficulty = Difficulty.MEDIUM
    prerequisite_ids: list[str] = Field(default_factory=list)
    estimated_minutes: int | None = None
    summary: str | None = None


class DeprecatedNode(BaseModel):
    """必須経路から外されるノードの指定。"""

    node_id: str
    new_status: NodeStatus = NodeStatus.REFERENCE_ONLY
    prerequisite_ids: list[str] = Field(default_factory=list)


class Edge(BaseModel):
    """`from` は Python の予約語のため from_id とし、別名でJSON側の from に対応させる。"""

    from_id: str = Field(alias="from")
    to: str

    model_config = {"populate_by_name": True}


class MutationPatch(BaseModel):
    """mutate_graph() が返す構造化パッチ。

    これを JSON Schema としてツール出力に強制することで、
    「エージェントが自然言語で説明しただけで実際にはグラフが変わっていない」
    というデモ事故を構造的に防ぐ。

    企画書 4章の JSON 例と1:1で対応する。
    """

    mutation_type: MutationType
    trigger: MutationTrigger
    rationale: str = Field(
        description="学習者に提示する変更理由。1〜2文。何をどう変えたかを具体的に。",
    )

    # 以下のリストは既定値を与えず必須にする。
    # Phase 3 で、default_factory を付けたフィールドをモデルが丸ごと省略し、
    # 中身の無い成果物が返る事故が起きた。必須にしてもモデルは空配列を返せるので、
    # 「該当なし」の表現力は失われない。
    new_nodes: list[NodeDraft] = Field(
        description="NODE_SPLIT で新設するノード。該当しない場合は空配列。",
    )
    rewired_edges: list[Edge] = Field(
        description="適用後に存在すべき依存辺。from が to の前提になる。該当しなければ空配列。",
    )
    promoted_node_ids: list[str] = Field(
        description="PROMOTE_PRIORITY で先頭へ繰り上げるノード。該当しなければ空配列。",
    )

    source_node_id: str | None = None
    deprecated_node: DeprecatedNode | None = None
    persona_update: LearningPersona | None = None


class MutationResult(BaseModel):
    """mutate_graph の返り値。

    mutated が False のとき、Firestore は一切変更されていない。
    エージェントが「変更しました」と述べたのに mutated が False であれば、
    それは事実と異なる報告であり、UI 側はこの値だけを描画トリガーにする。
    """

    mutated: bool
    patch: MutationPatch
    message: str = Field(description="学習者に見せる短い説明。")
    node_count_before: int
    node_count_after: int
    changed_node_ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# マルチモーダル取り込みの結果（Phase 2）
# ---------------------------------------------------------------------------


class Evidence(BaseModel):
    """資料内の具体的な箇所。逆質問の根拠として提示するために保持する。

    「あなたの資料のここにこう書いてある」と言えるかどうかが、
    汎用チャットボットとの分岐点になるため、出典を必ず持たせる。
    """

    source_id: str
    locator: str = Field(description="ページ番号・時刻・行など、資料内での位置。")
    quote: str = Field(description="該当箇所の短い引用または要約。")


class TopicCluster(BaseModel):
    """複数の資料にまたがる1つの主題。

    資料ごとの要約ではなく、資料を横断してまとまる主題を単位にする。
    これが初期DAGのノード候補になる。
    """

    cluster_id: str
    title: str
    summary: str
    evidence: list[Evidence] = Field(default_factory=list)
    suggested_node_type: NodeType = NodeType.CONCEPT
    estimated_difficulty: Difficulty = Difficulty.MEDIUM


class CrossReference(BaseModel):
    """語彙が異なるために単純検索では結びつかない、資料間の対応関係。

    例: 手書きノートの「音が変わったら火を止める」（感覚的記述）と
        書籍目次の「タンパク質の変性温度」（科学的用語）は同じ現象を指す。

    この発見こそが受動的なRAGとの差であり、逆質問の材料になる。
    """

    cross_ref_id: str
    relation: str = Field(description="両者がどう対応するかの説明。1〜2文。")
    left: Evidence
    right: Evidence
    vocabulary_gap: bool = Field(
        default=False,
        description="語彙が全く異なるため単純なキーワード検索では結びつかない対応か。",
    )


class KnowledgeGap(BaseModel):
    """資料側に欠けている、または学習者が繰り返しつまずいている論点。"""

    gap_id: str
    description: str
    evidence: list[Evidence] = Field(default_factory=list)


class IngestResult(BaseModel):
    """ingest_multimodal の返り値。

    個々の資料の要約は含めない。含めると「要約を返すチャットボット」に退化するため、
    あくまで資料「間」の構造だけを返す。
    """

    # 既定値を与えない（必須フィールドにする）。
    # optional にするとモデルが生成コストの高いフィールドを丸ごと省略してくる。
    # 詳細は InitialCurriculumPlan.nodes のコメント参照。
    # 「必須」はキーの存在を要求するだけで、中身が空配列になることは許容される。
    clusters: list[TopicCluster]
    cross_references: list[CrossReference]
    gaps: list[KnowledgeGap]
    learner_signals: list[str] = Field(
        description="資料から読み取れる学習者の傾向（例:「感覚で判断し言語化できていない」）。",
    )


class MutationRecord(BaseModel):
    """curricula/{cid}/mutations/{mid}

    監査ログ兼、デモでの「巻き戻し」演出の材料。
    """

    mutation_id: str
    curriculum_id: str
    patch: MutationPatch
    user_utterance: str | None = Field(
        default=None,
        description="このミューテーションを引き起こしたユーザー発話。SOURCE_UPDATED の場合は None。",
    )
    applied_at: datetime = Field(default_factory=_utcnow)


__all__ = [
    "LearningPersona",
    "NodeType",
    "NodeStatus",
    "Difficulty",
    "MutationType",
    "MutationTrigger",
    "CurriculumStatus",
    "SourceKind",
    "UserProfile",
    "SourceDocument",
    "Curriculum",
    "CurriculumNode",
    "NodeDraft",
    "DeprecatedNode",
    "Edge",
    "MutationPatch",
    "MutationResult",
    "MutationRecord",
    "SocraticQuestion",
    "ProbeResult",
    "QAPair",
    "InitialCurriculumPlan",
    "Evidence",
    "TopicCluster",
    "CrossReference",
    "KnowledgeGap",
    "IngestResult",
]
