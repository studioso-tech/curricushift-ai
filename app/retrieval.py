"""資料チャンクの埋め込みと検索（Phase 2）。

用途:
    学習中のノードに対して、手持ち資料の中から関連する箇所を即座に引き当てる。
    「この概念の根拠はあなたの資料のここ」と提示できるようにするための土台。

バックエンドの選択について:
    企画書では Vertex AI Vector Search を挙げているが、Vector Search は
    インデックス・エンドポイントを常時起動しておく必要があり、使っていない間も
    課金され続ける。ハッカソン期間中ずっと立てておくとクレジットを圧迫し、
    デモ本番前に枯渇するリスクがある。

    そのため通常運用は Firestore のネイティブ・ベクトル検索（KNN）を使う。
    こちらは読み書き課金のみで待機コストがゼロ。既に Firestore を状態ストアとして
    使っているため、構成もむしろ単純になる。

    search() のインターフェースは backend に依存しないので、デモ収録時だけ
    Vertex AI Vector Search を立てて差し替えることもできる（Phase 6/7 で判断）。

Firestore の制約:
    ベクトルフィールドは 2048 次元まで。gemini-embedding-2 の既定は 3072 次元なので
    output_dimensionality=1536 に落として使う。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache

from google import genai
from google.cloud.firestore_v1.base_vector_query import DistanceMeasure
from google.cloud.firestore_v1.vector import Vector
from google.genai import types

from app.config import settings
from app.firestore_client import curriculum_ref

SUBCOLLECTION_CHUNKS = "chunks"

# Firestore のベクトルフィールド上限（2048次元）に収めるため 1536 を使う
EMBEDDING_DIM = 1536

# チャンク分割の目安。日本語なので文字数ベース。
CHUNK_SIZE = 420
CHUNK_OVERLAP = 60


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    source_id: str
    locator: str


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    distance: float


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


# ---------------------------------------------------------------------------
# 分割と埋め込み
# ---------------------------------------------------------------------------


# 見出しとみなす行。Markdown・「第N章/節」・「1.2」形式に対応。
_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s+"
    r"|第\s*[0-9０-９一二三四五六七八九十百]+\s*[章節部編]"
    r"|\d+(?:\.\d+)+\s+)"
)


def _split_sections(text: str) -> list[tuple[str, str]]:
    """見出し行を境界にして (見出し, 本文) の列へ分ける。

    見出しを境界にするのは、見出しが前の節の本文と同じチャンクに混ざると
    埋め込みが節をまたいで濁り、検索が別の節を引き当ててしまうため。
    """
    sections: list[tuple[str, str]] = []
    heading = ""
    body: list[str] = []

    for line in text.splitlines():
        if line.strip() and _HEADING_RE.match(line):
            if heading or "".join(body).strip():
                sections.append((heading, "\n".join(body).strip()))
            heading = line.strip()
            body = []
        else:
            body.append(line)

    if heading or "".join(body).strip():
        sections.append((heading, "\n".join(body).strip()))
    return sections


def _split_by_sentence(body: str, size: int, overlap: int) -> list[str]:
    """本文を文単位でまとめ、size を超えない塊にする。

    文の途中で切ると埋め込みの意味が壊れるため、必ず文末（。！？改行）で切る。
    """
    sentences = [s for s in re.split(r"(?<=[。！？\n])", body) if s.strip()]
    pieces: list[str] = []
    buf = ""

    for sent in sentences:
        if buf and len(buf) + len(sent) > size:
            pieces.append(buf.strip())
            # 直前の末尾を重ねて文脈を保つ
            tail = buf[-overlap:] if overlap else ""
            buf = tail + sent
        else:
            buf += sent

    if buf.strip():
        pieces.append(buf.strip())
    return pieces


def chunk_text(text: str, source_id: str) -> list[Chunk]:
    """テキストを見出し単位＋文境界で分割する。

    各チャンクの先頭には所属する見出しを必ず付ける。これにより、
    節の後半だけを切り出したチャンクでも「何についての記述か」が
    埋め込みに残り、検索精度が保たれる。
    """
    chunks: list[Chunk] = []

    for heading, body in _split_sections(text):
        # 見出し分を差し引いた残りが本文に使える長さ
        avail = max(CHUNK_SIZE - len(heading) - 2, 120)
        pieces = _split_by_sentence(body, avail, CHUNK_OVERLAP) if body else [""]

        for piece in pieces:
            content = f"{heading}\n\n{piece}".strip() if heading else piece.strip()
            if not content:
                continue
            idx = len(chunks)
            digest = hashlib.sha1(
                f"{source_id}:{idx}:{content[:40]}".encode()
            ).hexdigest()[:16]
            locator = heading if heading else f"chunk {idx + 1}"
            chunks.append(
                Chunk(
                    chunk_id=digest,
                    text=content,
                    source_id=source_id,
                    locator=locator,
                )
            )
    return chunks


def embed(text: str, *, task_type: str = "RETRIEVAL_DOCUMENT") -> list[float]:
    """1件のテキストを埋め込む。

    gemini-embedding-2 は1リクエストにつき1件しか返さないため、逐次呼び出しになる。
    task_type は文書側と検索クエリ側で使い分けると精度が上がる。
    """
    resp = _client().models.embed_content(
        model=settings.embedding_model,
        contents=text,
        config=types.EmbedContentConfig(
            output_dimensionality=EMBEDDING_DIM,
            task_type=task_type,
        ),
    )
    return list(resp.embeddings[0].values)


# ---------------------------------------------------------------------------
# Firestore への格納と検索
# ---------------------------------------------------------------------------


def chunks_ref(curriculum_id: str):
    return curriculum_ref(curriculum_id).collection(SUBCOLLECTION_CHUNKS)


def index_chunks(curriculum_id: str, chunks: list[Chunk]) -> int:
    """チャンクを埋め込んで Firestore に格納する。

    Returns:
        格納した件数。
    """
    col = chunks_ref(curriculum_id)
    written = 0
    for chunk in chunks:
        col.document(chunk.chunk_id).set(
            {
                "text": chunk.text,
                "source_id": chunk.source_id,
                "locator": chunk.locator,
                "embedding": Vector(embed(chunk.text)),
            }
        )
        written += 1
    return written


def search(curriculum_id: str, query: str, *, limit: int = 5) -> list[SearchHit]:
    """学習中のノードなどを手がかりに、関連する資料箇所を引き当てる。"""
    query_vec = Vector(embed(query, task_type="RETRIEVAL_QUERY"))

    snapshots = chunks_ref(curriculum_id).find_nearest(
        vector_field="embedding",
        query_vector=query_vec,
        distance_measure=DistanceMeasure.COSINE,
        limit=limit,
        distance_result_field="_distance",
    ).get()

    hits: list[SearchHit] = []
    for snap in snapshots:
        d = snap.to_dict()
        hits.append(
            SearchHit(
                chunk=Chunk(
                    chunk_id=snap.id,
                    text=d["text"],
                    source_id=d["source_id"],
                    locator=d.get("locator", ""),
                ),
                distance=d.get("_distance", float("nan")),
            )
        )
    return hits


__all__ = [
    "Chunk",
    "SearchHit",
    "EMBEDDING_DIM",
    "chunk_text",
    "embed",
    "chunks_ref",
    "index_chunks",
    "search",
]
