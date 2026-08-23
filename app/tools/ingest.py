"""ツール1: マルチモーダル資料の一括取り込み（Phase 2）。

設計方針:
    1. 個々の資料を要約しない。
       要約を返した時点で「資料が読めるチャットボット」に退化する。
       返すのは資料「間」の構造（クラスタ・対応関係・欠落）だけ。

    2. 生データを直接エージェント本体へ流さない。
       この関数の内部で構造化された IngestResult に畳んでから返す2段構成にすることで、
       資料が増えてもエージェントのコンテキストが破綻しない。

    3. 語彙のズレを明示的に探させる。
       手書きノートの「音が変わったら火を止める」と書籍目次の「タンパク質の変性温度」は
       同じ現象を指すが、単純なキーワード検索では絶対に結びつかない。
       この種の対応関係の発見が、受動的な RAG との決定的な差になる。
"""

from __future__ import annotations

import logging
import mimetypes
from functools import lru_cache
from pathlib import Path

from google import genai
from google.genai import types

from app import i18n
from app import retry
from app.config import settings
from app.schemas import IngestResult, SourceKind

logger = logging.getLogger("curricushift.ingest")

# 拡張子から資料種別へのマッピング
_KIND_BY_SUFFIX: dict[str, SourceKind] = {
    ".pdf": SourceKind.PDF,
    ".png": SourceKind.IMAGE,
    ".jpg": SourceKind.IMAGE,
    ".jpeg": SourceKind.IMAGE,
    ".webp": SourceKind.IMAGE,
    ".wav": SourceKind.AUDIO,
    ".mp3": SourceKind.AUDIO,
    ".m4a": SourceKind.AUDIO,
    ".mp4": SourceKind.VIDEO,
    ".mov": SourceKind.VIDEO,
    ".txt": SourceKind.TEXT,
    ".md": SourceKind.TEXT,
}

# インラインで送る上限。これを超える資料は GCS 経由に切り替える（Phase 7 で対応）。
_INLINE_LIMIT_BYTES = 15 * 1024 * 1024


PROMPT = """\
あなたは学習カリキュラム設計の専門家です。ある学習者が手元に持っている、
形式のバラバラな資料をすべて渡します。

## あなたの仕事ではないこと

各資料を要約することではありません。資料ごとの要約は一切不要です。

## あなたの仕事

資料を横断して読み、以下の3つを見つけてください。

### 1. トピッククラスタ (clusters)
複数の資料にまたがってまとまる主題。1つの資料だけに出てくる話題は、
学習の中心にはなりにくいので優先度を下げてください。
各クラスタには、根拠となった資料の箇所を evidence として必ず付けてください。

### 2. 資料間の対応関係 (cross_references)
**これが最も重要です。**
異なる資料が、異なる語彙で同じ現象を指している箇所を探してください。

たとえば、走り書きのメモに感覚的な表現で書かれていることと、
専門書の目次に学術用語で書かれていることが、実は同じ現象を指している場合があります。
語彙が全く違うため、キーワード検索では絶対に結びつきません。
そういう対応関係こそを見つけてください。見つけたら vocabulary_gap を true にします。

学習者本人が「説明できない」「分からない」と書いている箇所と、
専門書側にその答えがある箇所の対応は、特に価値が高いので必ず拾ってください。

### 3. 欠落 (gaps)
資料側に答えが無い論点、または学習者が繰り返し同じ失敗をしている箇所。

### 4. 学習者のシグナル (learner_signals)
資料全体から読み取れる学習者の傾向を、短い文で挙げてください。
（例:「感覚で正しく判断できているが言語化できていない」）

## 注意

- evidence の locator には、ページ番号・音声の時刻・ファイル名など、
  後から人間が確認できる位置情報を入れてください。
- quote には該当箇所の短い引用を入れてください。捏造は絶対にしないでください。
- 資料に書かれていないことを推測で補わないでください。

以下が学習者の資料です。ファイル名も手がかりにしてください。
"""


def _detect_kind(path: Path) -> SourceKind:
    return _KIND_BY_SUFFIX.get(path.suffix.lower(), SourceKind.TEXT)


def _mime_type(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(path.name)
    if guessed:
        return guessed
    return {
        SourceKind.PDF: "application/pdf",
        SourceKind.IMAGE: "image/png",
        SourceKind.AUDIO: "audio/wav",
        SourceKind.VIDEO: "video/mp4",
    }.get(_detect_kind(path), "text/plain")


# 日本語のテキストは UTF-8 とは限らない。
#
# Windows のメモ帳・Excel・多くの国産エディタは今も CP932（Shift_JIS）で保存する。
# UTF-8 決め打ちで読むと UnicodeDecodeError で取り込みごと落ちる（実測）。
# 学習者は「自分の手元の資料」を渡してくるのだから、こちらが合わせる。
#
# 順序に意味がある。utf-8-sig を先に見るのは BOM 付きを正しく扱うため。
# cp932 は日本語圏で最も多い。utf-16 は Excel の「Unicode テキスト」保存。
_TEXT_ENCODINGS = ("utf-8-sig", "cp932", "euc_jp", "utf-16")


def read_text_any(path: Path) -> str:
    """文字コードを決め打ちせずにテキストを読む。

    どれでも読めなかった場合でも例外にはしない。読めない文字を落としてでも
    中身を渡す方が、取り込み全体を失敗させるよりましである。
    """
    data = path.read_bytes()
    for enc in _TEXT_ENCODINGS:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue

    logger.warning(
        "%s の文字コードを判定できませんでした。読めない文字を置き換えて続行します。",
        path.name,
    )
    return data.decode("utf-8", errors="replace")


def _is_gcs_uri(source: str) -> bool:
    return source.startswith("gs://")


def _build_parts(paths: list[Path]) -> list[types.Part]:
    """資料をモデルへ渡す Part 列に変換する。

    ファイル名を直前のテキストとして添えるのは、モデルが evidence の locator に
    どの資料の話かを書けるようにするため。
    """
    parts: list[types.Part] = []
    for path in paths:
        kind = _detect_kind(path)
        label = f"\n--- 資料: {path.name} (種別: {kind.value}) ---"
        parts.append(types.Part.from_text(text=label))

        if kind is SourceKind.TEXT:
            parts.append(types.Part.from_text(text=read_text_any(path)))
            continue

        data = path.read_bytes()
        if len(data) > _INLINE_LIMIT_BYTES:
            raise ValueError(
                f"{path.name} が大きすぎます（{len(data)} bytes）。"
                "ブラウザから直接 GCS へアップロードしてください。"
            )
        parts.append(types.Part.from_bytes(data=data, mime_type=_mime_type(path)))
    return parts


def _build_gcs_parts(uris: list[str]) -> list[types.Part]:
    """ブラウザから GCS へ直送済みの資料を、そのまま Gemini に渡す。

    ここでダウンロードして _build_parts に回すと、直送した意味が消える
    （Cloud Run を経由しない、を破ってしまう）。URI のまま渡し、
    Gemini（Vertex AI 経由）に直接読ませる。
    """
    parts: list[types.Part] = []
    for uri in uris:
        name = Path(uri.rsplit("/", 1)[-1])
        kind = _detect_kind(name)
        label = f"\n--- 資料: {name.name} (種別: {kind.value}) ---"
        parts.append(types.Part.from_text(text=label))
        parts.append(types.Part.from_uri(file_uri=uri, mime_type=_mime_type(name)))
    return parts


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    """genai クライアントはプロセス内で使い回す。

    毎回生成すると、内部の httpx クライアントが呼び出し中に GC で閉じられ
    「Cannot send a request, as the client has been closed」で落ちる。
    """
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


def ingest_multimodal(
    source_paths: list[str],
    lang: str = i18n.DEFAULT,
    topic: str | None = None,
) -> IngestResult:
    """散らかった資料群を横断的に読み込み、資料「間」の構造を返す。

    Args:
        source_paths: PDF・画像・音声・テキストのパス一覧。種別は拡張子から判定する。
            "gs://" で始まる要素は、ブラウザから直送済みの資料として
            ダウンロードせずそのまま Gemini に渡す。
        lang: 出力言語（ja / en）。資料自体は元の言語のまま読む。
        topic: 学習者が最初に述べた学習テーマ。分かっていれば拾う対応関係を絞れる。

    Returns:
        IngestResult。クラスタ・資料間の対応関係・欠落・学習者シグナルを含む。
        個々の資料の要約は意図的に含めない。
    """
    gcs_uris = [p for p in source_paths if _is_gcs_uri(p)]
    paths = [Path(p) for p in source_paths if not _is_gcs_uri(p)]
    missing = [p for p in paths if not p.exists()]
    if missing:
        raise FileNotFoundError(f"資料が見つかりません: {[str(p) for p in missing]}")

    topic_block = (
        f"\n\n## 学習者が学びたいと言っていること\n\n{topic}\n\n"
        "この目的に効く対応関係を優先して拾ってください。\n"
        "ただし目的に無関係でも、学習者が「説明できない」と書いている箇所は必ず拾います。\n"
        "本人が気づいていない繋がりを見つけるのがこの工程の役割です。"
        if topic else ""
    )

    parts = [
        types.Part.from_text(text=PROMPT + topic_block + i18n.output_directive(lang)),
        *_build_parts(paths),
        *_build_gcs_parts(gcs_uris),
    ]

    response = retry.generate(
        _client(), what="資料の取り込み",
        
        model=settings.gemini_model,
        contents=[types.Content(role="user", parts=parts)],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=IngestResult,
            temperature=0.2,
        ),
    )

    parsed = response.parsed
    if isinstance(parsed, IngestResult):
        return parsed
    # response_schema 指定時も稀に文字列で返ることがあるため保険をかける
    return IngestResult.model_validate_json(response.text)


__all__ = ["ingest_multimodal"]
