"""出力言語の切り替え。

UI の文言を差し替えるだけでは不十分で、エージェントが生成する内容
（逆質問、カリキュラムのタイトル、ノード名、変更理由）も選択言語で
出させる必要がある。ここはその指示を組み立てる。

プロンプト本体は日本語のまま保つ。丁寧に書き込んだ指示を翻訳すると
ニュアンスが落ちるため、出力言語だけを明示的に上書きする方式にしている。
"""

from __future__ import annotations

DEFAULT = "ja"
SUPPORTED = ("ja", "en")


def normalize(lang: str | None) -> str:
    """未知の値は既定言語に落とす。"""
    if not lang:
        return DEFAULT
    code = lang.strip().lower().replace("_", "-").split("-")[0]
    return code if code in SUPPORTED else DEFAULT


# 出力言語の指示。プロンプト末尾に付ける。
#
# enum 値（NODE_SPLIT、concept など）は言語に関係なく固定である点を
# 明記しないと、英語出力時にモデルが enum まで英語らしく書き換えて
# スキーマ検証に落ちる。
_DIRECTIVES = {
    "ja": """

## 出力言語

学習者に見えるテキスト（タイトル、要約、質問文、選択肢、変更理由、説明）は
**すべて日本語**で書いてください。

ただし、以下は言語に関係なく指定された値をそのまま使ってください。
- 種別・難易度・ミューテーション種別などの列挙値（concept, theory, easy, NODE_SPLIT 等）
- node_id などの識別子（英数字とアンダースコアのみ）
""",
    "en": """

## Output language

Write ALL learner-facing text in **English**: titles, summaries, question text,
answer options, rationale, and explanations. Do not use Japanese in these fields,
even if the source materials are written in Japanese — read them in their original
language, but write your output in English.

The following are NOT translated and must keep their exact given values regardless
of output language:
- Enum values such as node type, difficulty, mutation type
  (concept, theory, hands_on, easy, medium, NODE_SPLIT, PREREQ_REWIRE, ...)
- Identifiers such as node_id (ASCII letters, digits and underscores only)

Quotes taken from the learner's own materials (the `quote` field in evidence and
cross references) must stay in the ORIGINAL language of the source document — they
are citations, not prose. Everything you write around them is English.
""",
}


def output_directive(lang: str | None) -> str:
    """プロンプト末尾に付ける出力言語の指示を返す。"""
    return _DIRECTIVES[normalize(lang)]


__all__ = ["DEFAULT", "SUPPORTED", "normalize", "output_directive"]
