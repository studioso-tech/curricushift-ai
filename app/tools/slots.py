"""学習スロットの分析。

設計思想は「手戻りのない情報を引き出す」こと。
不完全な情報でカリキュラムを作ると、学習者が即座に「違う」と言って作り直しになる。
埋まるまで作らない。

重要な性質:
    スロットの充足は単調増加ではない。分類器は文脈を得るたびに再解釈するため、
    一度埋まった項目が次の分析で空と判定されることがある。
    素直に上書きすると永久に未充足のままループする。
    そのため統合は必ずラチェット方式（LearningSlots.merge）で行う。

一度に全部訊かないこと:
    3件以上の質問を並べると、学習者は答える前に離脱する。
    未充足のスロットを1〜2件ずつ訊き、埋まったら止める。
"""

from __future__ import annotations

from functools import lru_cache

from google import genai
from google.genai import types

from app import i18n
from app import retry
from app.config import settings
from app.schemas import IngestResult, LearningSlots, QAPair

PROMPT = """\
学習者について現時点で分かっていることを、資料と会話から抽出してください。

## 抽出する項目

- goal          何のために学ぶのか
- outcome       学習の出口。自分の実践のためか、人に教えるためか、資格のためか
- prior_level   前提知識の水準
- time_budget   使える時間
- deadline      期日があるか
- known_domains 既に習得済みで、学習経路から外してよい分野

## 厳守事項

**推測で埋めないでください。** 資料や会話に根拠がない項目は null（配列なら空）のままに
してください。埋まっていない項目は、この後の逆質問で学習者本人に確認します。
推測で埋めると、確認されないまま誤った前提でカリキュラムが組まれます。

資料の分析結果から読み取れることは使って構いません。たとえば
「人に説明できない」と繰り返し書かれていれば outcome の手がかりになります。

## 資料の分析結果

%(analysis)s

## これまでの逆質問と回答

%(qa)s
"""


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


def analyze_slots(
    ingest_result: IngestResult | None,
    qa_pairs: list[QAPair],
    lang: str = i18n.DEFAULT,
) -> LearningSlots:
    """資料と会話から、現時点で埋まっているスロットを抽出する。

    返り値をそのまま採用してはいけない。必ず既存のスロットと
    LearningSlots.merge で統合すること（ラチェット）。

    Args:
        ingest_result: 資料の分析結果。**None を許す。**
            資料を渡す前のヒヤリング段階では、会話だけが手がかりになる。
    """
    qa_text = (
        "\n\n".join(f"Q: {p.question}\nA: {p.answer}" for p in qa_pairs)
        if qa_pairs
        else "（まだ回答はありません）"
    )
    # 資料が無いときは「無い」と明示する。空の JSON を渡すと、
    # モデルは読めなかったのか中身が空だったのかを区別できない。
    analysis = (
        ingest_result.model_dump_json(indent=2, exclude_none=True)
        if ingest_result is not None
        else "（資料はまだ渡されていません。会話だけが手がかりです）"
    )
    prompt = PROMPT % {
        "analysis": analysis,
        "qa": qa_text,
    } + i18n.output_directive(lang)

    response = retry.generate(
        _client(), what="学習スロットの分析",
        
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=LearningSlots,
            temperature=0.1,
        ),
    )
    parsed = response.parsed
    if isinstance(parsed, LearningSlots):
        return parsed
    return LearningSlots.model_validate_json(response.text)


__all__ = ["analyze_slots"]
