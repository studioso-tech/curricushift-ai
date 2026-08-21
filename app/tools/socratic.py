"""ツール2: ソクラテス式の逆質問生成（Phase 3）。

設計方針:
    「あなたの学習目標を教えてください」は逆質問ではない。それは入力欄の言い換えであり、
    エージェントが資料を読んだ証拠が何もない。

    ここで生成すべきは「あなたの資料のこの箇所とこの箇所は、語彙は違うが同じ現象を
    指している。どちらの方向で進めたいか」という、資料を読んだ者にしか作れない問い。
    そのため質問には必ず evidence（資料上の具体的な箇所）を持たせる。

    質問は最大2件。3件以上並べると学習者は答える前に離脱する。
    「最も構造を左右する問い」だけを選ばせる。
"""

from __future__ import annotations

from functools import lru_cache

from google import genai
from google.genai import types

from app import i18n
from app import retry
from app.config import settings
from app.schemas import IngestResult, ProbeResult

MAX_QUESTIONS = 2


PROMPT = """\
あなたは学習カリキュラム設計の専門家です。
学習者の手持ち資料を横断的に読み終えたところで、これから設計に入ります。

設計を始める前に、学習者へ投げる**逆質問**を作ってください。

## 絶対に避けること

「学習目標を教えてください」「どこから始めたいですか」のような、
資料を読んでいなくても書ける質問。これは入力欄の言い換えにすぎず、
学習者に「こいつは自分の資料を読んでいない」と伝わります。

## 作るべき質問

資料を読んだ者にしか作れない質問です。以下のいずれかの形を取ります。

1. 資料間で見つかった対応関係を示し、どちらの方向で進めたいかを訊く
   例:「あなたのメモの『(具体的な記述)』と、書籍の『(専門用語)』は同じ現象を
       指しています。感覚を裏付ける方向と、体系的に学ぶ方向のどちらを優先しますか」

2. 学習者が繰り返しつまずいている箇所を指摘し、その原因の切り分けを訊く

3. 資料から推測した学習者の状態を確認する
   例:「資料を見る限り〜のように見えますが、合っていますか」

## 今わかっていないこと（これを埋める質問を優先する）

%(missing)s

上に挙がっている項目は、資料からは読み取れなかったものです。
**これらを埋める質問を最優先で作ってください。**
既に分かっている項目を訊き直してはいけません。学習者は同じことを二度訊かれます。

## 制約

- 質問は最大 %(max)d 件。最も構造を左右する問いだけに絞ってください。
- 各質問には evidence を必ず付けてください。空にしないでください。
- evidence の quote は資料に実在する記述だけを使い、捏造しないでください。
- answer_options には、想定される回答を短い選択肢の形で挙げてください。
  学習者がタイプせずに選べる粒度にしてください。
- intent には、その質問でカリキュラム構造の何を決めたいのかを書いてください。
  これは学習者には見せません。
- 質問文は日本語で、簡潔に。前置きや挨拶は不要です。

## 資料の分析結果

%(analysis)s
"""


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


_SLOT_LABELS = {
    "goal": "何のために学ぶのか（学習の目的）",
    "outcome": "学習の出口（自分の実践のためか、人に教えるためか）",
    "prior_level": "前提知識の水準",
    "time_budget": "使える時間",
    "deadline": "期日の有無",
}


def socratic_probe(
    ingest_result: IngestResult,
    lang: str = i18n.DEFAULT,
    slots: LearningSlots | None = None,
) -> ProbeResult:
    """資料の分析結果をもとに、前提知識・目的を引き出す逆質問を生成する。

    Args:
        ingest_result: ingest_multimodal の返り値。
        lang: 出力言語（ja / en）。
        slots: 現時点で埋まっている学習スロット。未充足の項目を優先して訊く。
            渡さない場合は必須3項目すべてを未充足として扱う。

    Returns:
        ProbeResult。質問は最大 2 件で、それぞれ資料上の根拠を持つ。
    """
    slots = slots or LearningSlots()
    missing = slots.missing()
    # 必須が埋まっていれば、任意項目のうち構造に効くものを訊く
    if not missing:
        missing = [k for k in ("deadline", "time_budget") if not getattr(slots, k)]

    missing_text = (
        "\n".join(f"- {_SLOT_LABELS.get(k, k)}" for k in missing)
        if missing
        else "（必要な情報は揃っています。確認のための質問は不要です）"
    )

    analysis = ingest_result.model_dump_json(indent=2, exclude_none=True)
    prompt = (
        PROMPT % {"max": MAX_QUESTIONS, "analysis": analysis, "missing": missing_text}
        + slots.prompt_block()
        + i18n.output_directive(lang)
    )

    response = retry.generate(
        _client(), what="逆質問の生成",
        
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ProbeResult,
            temperature=0.3,
        ),
    )

    parsed = response.parsed
    result = parsed if isinstance(parsed, ProbeResult) else ProbeResult.model_validate_json(response.text)
    result.questions = result.questions[:MAX_QUESTIONS]
    return result


__all__ = ["socratic_probe", "MAX_QUESTIONS"]
