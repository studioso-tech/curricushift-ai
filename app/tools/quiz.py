"""理解度ミニクイズの出題と採点。

役割分担:
    出題は Gemini（学習者の資料とノードの文脈を読む必要がある）。
    採点は Gemma（短い判定を速く安く回す）。

    採点まで主力モデルで回すと、待ち時間もコストも過剰になる。
    軽量モデルへ逃がすのが素直で、構成としても説明が付く。

採点結果の使い道:
    「間違えた＝もう一度やる」で終わらせない。
    どこでつまずいたかは、そのままミューテーションのシグナルになる。
    採点で不正解が続くノードは、学習者が「難しい」と言う前に
    分割の候補として扱える。
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app import gemma, i18n
from app import retry
from app.config import settings
from app.schemas import CurriculumNode

logger = logging.getLogger("curricushift.quiz")

# 1ノードあたりの設問数。多いと学習者が答える前に閉じる。
QUESTION_COUNT = 3


class QuizQuestion(BaseModel):
    question_id: str
    text: str = Field(description="設問。1文で。")
    expected_points: list[str] = Field(
        description="正解に含まれているべき要点。採点はこれと突き合わせる。",
    )


class Quiz(BaseModel):
    node_id: str
    questions: list[QuizQuestion]


class GradeResult(BaseModel):
    correct: bool
    covered: list[str] = Field(default_factory=list, description="押さえられていた要点。")
    missing: list[str] = Field(default_factory=list, description="触れられていなかった要点。")
    feedback: str = ""
    graded_by: str = ""


GEN_PROMPT = """\
学習ノード「%(title)s」について、理解度を確認する設問を %(count)d 問作ってください。

## ノードの内容

%(summary)s

## 設問の作り方

- 用語を答えさせる問題にしないでください。「〜とは何か」は暗記の確認であって
  理解の確認になりません。
- 「なぜそうなるか」「その原理から何が言えるか」を自分の言葉で説明させてください。
- 学習者が自分の実務で遭遇する場面に引き付けてください。
- expected_points には、正解の説明に含まれているべき要点を2〜4個挙げてください。
  採点はこれと突き合わせます。曖昧な要点を書くと採点が揺れます。

## expected_points の書き方（重要）

- **このノードが教えている範囲だけ**から作ってください。ノードに書かれていない
  具体的な数値（温度・時間・比率）を要点に含めてはいけません。
  学習者は教わっていないことで不正解にされます。
- 1つの要点に複数の内容を詰め込まないでください。「AとBとCが起きる」は
  3つに分けます。まとめて書くと、部分的に正しい答えが全部×になります。
- 要点は「何が言えていれば理解したと言えるか」で書いてください。
  用語を使ったかどうかではありません。
"""

# 採点は総合判断させず、要点ごとの ○× に分解する。
# 軽量モデルに「全体として正しいか」を訊くと、機構を正しく説明できている答えでも
# 数値が欠けているだけで全滅判定になり、covered が空のまま返ってくる（実測）。
# 番号付きの判定に落とすと安定する。
GRADE_PROMPT = """\
Grade a learner's free-text answer, one point at a time.

Question:
%(question)s

Numbered points the answer should cover:
%(points)s

Learner's answer:
%(answer)s

For EACH numbered point, decide independently whether the learner's answer conveys
that idea. Judge the substance, not the wording:

- Different vocabulary for the same idea COUNTS as covered.
- Explaining a mechanism in the learner's own words COUNTS, even without technical terms.
- A missing exact number or temperature does NOT by itself make a point uncovered,
  unless the question specifically asked for the number.
- Only mark a point uncovered if the idea is genuinely absent or stated incorrectly.

Reply with JSON only, no other text:
{"covered_ids": [1, 2], "missing_ids": [3], "feedback": "one short sentence addressed to the learner"}

Put every point number into exactly one of the two lists.
Write "feedback" in %(lang_name)s, addressed to the learner as "you".
If some points are missing, the feedback should name what to add, not just say it is wrong.
"""

_LANG_NAME = {"ja": "Japanese", "en": "English"}


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


def generate_quiz(node: CurriculumNode, lang: str = i18n.DEFAULT) -> Quiz:
    """ノードの理解度確認クイズを作る（Gemini）。"""
    prompt = GEN_PROMPT % {
        "title": node.title,
        "summary": node.summary or "（要約なし）",
        "count": QUESTION_COUNT,
    } + i18n.output_directive(lang)

    response = retry.generate(
        _client(), what="クイズの出題",
        
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=Quiz,
            temperature=0.4,
        ),
    )
    parsed = response.parsed
    quiz = parsed if isinstance(parsed, Quiz) else Quiz.model_validate_json(response.text)
    quiz.node_id = node.node_id
    quiz.questions = quiz.questions[:QUESTION_COUNT]
    return quiz


def grade(question: QuizQuestion, answer: str, lang: str = i18n.DEFAULT) -> GradeResult:
    """学習者の答えを採点する（Gemma）。

    Gemma は response_schema に対応しないため JSON を指示で促す。
    崩れた出力が返ることを前提に、必ずパース失敗へ備える。
    """
    points = question.expected_points
    prompt = GRADE_PROMPT % {
        "question": question.text,
        "points": "\n".join(f"{i}. {p}" for i, p in enumerate(points, 1)),
        "answer": answer.strip() or "(no answer)",
        "lang_name": _LANG_NAME.get(i18n.normalize(lang), "Japanese"),
    }

    # 実際に応答したバックエンドを受け取る。呼び出し前の backend() を
    # 記録すると、フォールバックが起きたときに画面へ嘘が出る。
    raw, used = gemma.generate_with_backend(prompt, temperature=0.0, json_mode=True)

    data = _loads(raw)
    if data is None:
        # 採点そのものが落ちるより、判定を保留して学習者に伝える方がまし。
        logger.warning("採点結果を解釈できませんでした: %r", raw[:200])
        return GradeResult(
            correct=False,
            missing=list(points),
            feedback="採点結果を読み取れませんでした。もう一度お試しください。",
            graded_by=used,
        )

    covered_ids = _ids(data.get("covered_ids"), len(points))
    missing_ids = _ids(data.get("missing_ids"), len(points)) - covered_ids
    # どちらにも入らなかった要点は未達として扱う。取りこぼしを正解側へ寄せない。
    unjudged = set(range(1, len(points) + 1)) - covered_ids - missing_ids
    missing_ids |= unjudged

    return GradeResult(
        correct=not missing_ids,
        covered=[points[i - 1] for i in sorted(covered_ids)],
        missing=[points[i - 1] for i in sorted(missing_ids)],
        feedback=str(data.get("feedback", "")),
        graded_by=used,
    )


def _ids(value, count: int) -> set[int]:
    """1〜count の範囲の整数だけを拾う。文字列の "1" も受ける。"""
    out: set[int] = set()
    for x in value or []:
        try:
            n = int(str(x).strip())
        except (TypeError, ValueError):
            continue
        if 1 <= n <= count:
            out.add(n)
    return out


def _loads(raw: str) -> dict | None:
    """崩れた JSON からも拾えるだけ拾う。

    軽量モデルは前置き（"Here is the JSON:"）やコードフェンスを
    付けてくることがある。素直に json.loads だけだと落ちる。
    """
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


__all__ = [
    "QUESTION_COUNT",
    "QuizQuestion",
    "Quiz",
    "GradeResult",
    "generate_quiz",
    "grade",
]
