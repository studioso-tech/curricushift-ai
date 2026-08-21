"""フラッシュカードと、忘却によるノードの再浮上。

なぜ単体の暗記機能にしないか:
    カードを配って正誤を記録するだけなら、既存の暗記アプリと変わらない。
    このシステムの主張は「学習者の状態に合わせて構造が変わる」ことなので、
    カードもその環に乗せる。

    忘れているという事実は、そのノードがまだ身についていないという証拠であり、
    学習経路を組み替える根拠になる。

なぜ採点に LLM を使わないか:
    フラッシュカードの評価は学習者の自己申告（覚えていた／あやふや／忘れた）で足りる。
    答えを見て自分で判定するのがカードの作法であり、モデルに採点させると
    待ち時間と費用が増えるだけで精度は上がらない。

    生成だけ Gemini が担う。

間隔反復:
    SM-2 を簡略化したもの。正解が続けば間隔が伸び、忘れると 0 に戻る。
    厳密な心理学的再現より、「忘れた回数が溜まったら再浮上する」という
    観測できる挙動の方が重要なので、パラメータは意図的に単純にしてある。
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app import i18n
from app import retry
from app.config import settings
from app.firestore_client import curriculum_ref
from app.schemas import CurriculumNode, MutationResult, MutationTrigger

logger = logging.getLogger("curricushift.cards")

# 1ノードあたりのカード枚数。多いと1ノードの復習で息切れする。
CARDS_PER_NODE = 4

# 「忘れた」がこの回数に達したノードを学習経路へ戻す。
# 1回で戻すと、一度うっかり忘れただけでカリキュラムが動いてしまう。
LAPSES_TO_RESURFACE = 2

# 忘れた直後にもう一度出すまでの間隔（日）。同日中に一度は再会させる。
RELEARN_INTERVAL = 10 / (60 * 24)

EASE_MIN = 1.3


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Flashcard(BaseModel):
    """1枚のカードと、その定着状態。"""

    card_id: str = ""
    node_id: str = ""
    front: str = ""
    back: str = ""

    # --- 間隔反復の状態 ---------------------------------------------------
    ease: float = 2.5
    interval_days: float = 0.0
    reps: int = 0
    lapses: int = 0
    due_at: str = ""  # ISO8601。空なら未学習＝即時出題。

    def is_due(self, now: datetime | None = None) -> bool:
        if not self.due_at:
            return True
        now = now or _now()
        try:
            return datetime.fromisoformat(self.due_at) <= now
        except ValueError:
            return True


class CardDeck(BaseModel):
    cards: list[Flashcard] = Field(default_factory=list)
    # 忘却を根拠に再浮上させたノード。同じノードを何度も繰り上げない。
    resurfaced_node_ids: list[str] = Field(default_factory=list)


class _CardDraft(BaseModel):
    """モデルに返させる形。

    定着状態まで含んだ Flashcard をそのまま schema にすると、
    生成の対象でないフィールド（ease, due_at 等）まで埋めさせることになる。
    出力させるのは問いと答えだけにする。
    """

    front: str = Field(description="問い。1文で。")
    back: str = Field(description="答え。1〜2文で。丸暗記ではなく理由が分かる書き方で。")


class _Generated(BaseModel):
    # 既定値を与えない。optional にするとモデルが丸ごと省略してくる。
    cards: list[_CardDraft]


def _ref(curriculum_id: str):
    return curriculum_ref(curriculum_id).collection("state").document("cards")


def load_deck(curriculum_id: str) -> CardDeck:
    snap = _ref(curriculum_id).get()
    if not snap.exists:
        return CardDeck()
    return CardDeck(**snap.to_dict())


def save_deck(curriculum_id: str, deck: CardDeck) -> None:
    _ref(curriculum_id).set(deck.model_dump(mode="json"))


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


GEN_PROMPT = """\
学習ノード「%(title)s」について、記憶の定着を確認するフラッシュカードを %(count)d 枚作ってください。

## ノードの内容

%(summary)s

## カードの作り方

- front は問い、back は答えです。
- **用語の意味を問うカードばかりにしないでください。**「〜とは何か」だけを並べると、
  言葉を覚えただけで理解した気になります。
  「なぜそうなるか」「Aが変わるとBはどうなるか」を少なくとも半分は入れてください。
- back は1〜2文で完結させてください。カードは一瞬で答え合わせできることが要件です。
  長い説明が必要な問いは、カードに向いていません。分割してください。
- back には理由まで書いてください。結論だけだと、思い出せなかったときに学べません。
- **同じことを問う言い換えを並べないでください。** 1枚ごとに違う角度から問うこと。
  ノードの要約が短いときほどこれが起きます。角度を変える手がかりは下の資料にあります。
- **このノードと下の資料に書かれている範囲だけ**から作ってください。
  そこにない数値や条件を答えにすると、学習者は教わっていないことで詰まります。
"""

# 学習者自身の資料から引いた該当箇所。第3層（知識層）の出口。
#
# これが無いと、要約が1文しかないノードで「同じ問いの言い換えが4枚」になる。
# 実測で起きた。カードは中身の量に対して枚数が多いので、供給が要る。
EVIDENCE_BLOCK = """
## あなたの資料の該当箇所（ここから角度の違う問いを作れます）

%(evidence)s
"""


def _evidence_for(curriculum_id: str, node: CurriculumNode) -> str:
    """このノードに対応する、学習者の資料上の箇所を引く。

    引けなくても生成は続ける。資料が無いカリキュラムでもカードは作れるべきで、
    ここで例外を投げると復習機能ごと使えなくなる。
    """
    from app import retrieval

    query = f"{node.title} {node.summary or ''}".strip()
    try:
        hits = retrieval.search(curriculum_id, query, limit=3)
    except Exception as exc:
        logger.warning("カード生成の根拠検索に失敗: %s", exc)
        return ""

    if not hits:
        return ""

    lines = []
    for h in hits:
        where = f"{h.chunk.source_id}（{h.chunk.locator}）" if h.chunk.locator else h.chunk.source_id
        lines.append(f"- {where}: {h.chunk.text.strip()[:400]}")
    return EVIDENCE_BLOCK % {"evidence": "\n".join(lines)}


def generate_cards(
    node: CurriculumNode, lang: str = i18n.DEFAULT, curriculum_id: str = ""
) -> list[Flashcard]:
    """ノードのカードを作る（Gemini）。"""
    prompt = GEN_PROMPT % {
        "title": node.title,
        "summary": node.summary or "（要約なし）",
        "count": CARDS_PER_NODE,
    }
    if curriculum_id:
        prompt += _evidence_for(curriculum_id, node)
    prompt += i18n.output_directive(lang)

    response = retry.generate(
        _client(), what="フラッシュカードの生成",
        
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_Generated,
            temperature=0.4,
        ),
    )
    parsed = response.parsed
    gen = parsed if isinstance(parsed, _Generated) else _Generated.model_validate_json(response.text)

    cards: list[Flashcard] = []
    for i, c in enumerate(gen.cards[:CARDS_PER_NODE]):
        # ID は内容から決める。作り直しても同じ問いなら定着状態を引き継げる。
        digest = hashlib.sha1(f"{node.node_id}:{c.front}".encode()).hexdigest()[:12]
        cards.append(
            Flashcard(card_id=digest, node_id=node.node_id, front=c.front, back=c.back)
        )
    return cards


def ensure_cards(
    curriculum_id: str, node: CurriculumNode, lang: str = i18n.DEFAULT
) -> list[Flashcard]:
    """このノードのカードを返す。無ければ作って保存する。

    キャッシュ優先。押すたびに生成すると、同じ問いに別の定着状態が生まれ、
    間隔反復が意味を失う。
    """
    deck = load_deck(curriculum_id)
    mine = [c for c in deck.cards if c.node_id == node.node_id]
    if mine:
        return mine

    fresh = generate_cards(node, lang=lang, curriculum_id=curriculum_id)
    known = {c.card_id for c in deck.cards}
    deck.cards.extend(c for c in fresh if c.card_id not in known)
    save_deck(curriculum_id, deck)
    return [c for c in deck.cards if c.node_id == node.node_id]


def due_cards(curriculum_id: str, limit: int = 20) -> list[Flashcard]:
    """いま復習すべきカード。期限の早い順。"""
    now = _now()
    due = [c for c in load_deck(curriculum_id).cards if c.is_due(now)]
    due.sort(key=lambda c: (c.due_at or "", c.card_id))
    return due[:limit]


def _schedule(card: Flashcard, rating: str) -> None:
    """自己申告を受けて、次に出す時期を決める（SM-2 の簡略版）。"""
    if rating == "forgot":
        card.lapses += 1
        card.reps = 0
        card.ease = max(EASE_MIN, card.ease - 0.2)
        card.interval_days = RELEARN_INTERVAL
    elif rating == "hard":
        card.reps += 1
        card.ease = max(EASE_MIN, card.ease - 0.15)
        card.interval_days = max(1.0, card.interval_days * 1.2)
    else:  # knew
        card.reps += 1
        if card.interval_days < 1.0:
            card.interval_days = 1.0
        elif card.interval_days < 6.0:
            card.interval_days = 6.0
        else:
            card.interval_days *= card.ease

    card.due_at = (_now() + timedelta(days=card.interval_days)).isoformat()


def _should_resurface(deck: CardDeck, node_id: str) -> bool:
    """忘却を根拠にこのノードを学習経路へ戻すか。"""
    if node_id in deck.resurfaced_node_ids:
        return False
    lapsed = sum(1 for c in deck.cards if c.node_id == node_id and c.lapses > 0)
    return lapsed >= LAPSES_TO_RESURFACE


def _evidence(deck: CardDeck, node_title: str, node_id: str, lang: str) -> str:
    forgotten = [
        c.front for c in deck.cards if c.node_id == node_id and c.lapses > 0
    ]
    if i18n.normalize(lang) == "en":
        return f"""

## Observed evidence (not something the learner said)

The learner previously worked through "{node_title}", but on spaced review they
failed to recall these points:

{chr(10).join(f"- {f}" for f in forgotten)}

Retention has decayed. Issue PROMOTE_PRIORITY on this node so it returns to the
active path, and set its status back to todo. Do not split it — the learner has
already seen this material; what they need is to meet it again, sooner.
"""
    return f"""

## 観測された根拠（学習者の発話ではありません）

学習者は以前「{node_title}」を学びましたが、間隔をあけた復習で
以下を思い出せませんでした。

{chr(10).join(f"- {f}" for f in forgotten)}

定着が落ちています。このノードに PROMOTE_PRIORITY を発行して学習経路へ戻し、
状態を todo に戻してください。分割はしないでください。学習者は既にこの内容に
触れています。必要なのは、もう一度、より早く出会い直すことです。
"""


def review(
    curriculum_id: str, card_id: str, rating: str, lang: str = i18n.DEFAULT
) -> tuple[Flashcard | None, MutationResult | None]:
    """1枚の自己申告を受け取り、必要ならノードを再浮上させる。

    Returns:
        (更新後のカード, 発火したミューテーション or None)
    """
    from app.tools.mutate import mutate_graph

    if rating not in ("forgot", "hard", "knew"):
        raise ValueError(f"不正な評価: {rating}")

    deck = load_deck(curriculum_id)
    card = next((c for c in deck.cards if c.card_id == card_id), None)
    if card is None:
        return None, None

    _schedule(card, rating)

    if not _should_resurface(deck, card.node_id):
        save_deck(curriculum_id, deck)
        return card, None

    # 先に印を付けてから書き換える。途中で落ちても繰り返し発火させない。
    deck.resurfaced_node_ids.append(card.node_id)
    save_deck(curriculum_id, deck)

    from app.firestore_client import list_nodes

    node = next((n for n in list_nodes(curriculum_id) if n.node_id == card.node_id), None)
    title = node.title if node else card.node_id

    try:
        result = mutate_graph(
            curriculum_id,
            user_utterance="",
            lang=lang,
            evidence=_evidence(deck, title, card.node_id, lang),
            forced_trigger=MutationTrigger.RETENTION_DECAY,
        )
    except Exception as exc:
        # 復習そのものは成立している。ここで投げると「復習が壊れた」ことになる。
        logger.warning("忘却由来のミューテーションに失敗: %s", exc)
        return card, None

    return card, (result if result.mutated else None)


__all__ = [
    "Flashcard",
    "CardDeck",
    "generate_cards",
    "ensure_cards",
    "due_cards",
    "review",
    "load_deck",
    "save_deck",
    "CARDS_PER_NODE",
]
