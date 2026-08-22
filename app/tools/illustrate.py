"""ツール5: 抽象概念ノードの解説動画生成（Phase 6・Veo）。

狙い:
    「タンパク質の変性温度」「勾配降下法」のように、文章では掴みにくい
    抽象概念のノードに対して、5〜8秒の概念解説アニメーションを自動生成し、
    ロードマップに埋め込む。Best Multimodal UX 賞を正面から狙う機能。

コスト管理（必須要件）:
    Veo は動画1秒あたりの課金で、他のAPIと桁が違う。無防備に呼ぶと
    ハッカソン用のクレジットが一晩で溶ける。以下を必ず守る。

    1. 生成前にキャッシュを引く。同じノードで二度生成しない。
    2. 1リクエストあたりの秒数に上限を設ける。
    3. 生成のたびに COST ログを出し、概算費用と累計を残す。
    4. 生成対象を「抽象概念ノード」に限定する。実践・確認ノードには作らない。

    単価はモデル変更時に必ず更新すること。ここを放置すると、
    ログ上の概算費用が実費と乖離して意味を失う。
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from google import genai
from google.genai import types

from app import media_store
from app.config import settings
from app.schemas import CurriculumNode, NodeType

logger = logging.getLogger("curricushift.cost")

# --- コスト表 --------------------------------------------------------------
# Veo は生成する動画の秒数で課金される。モデルを変えたら必ずここも更新する。
# 概算用であり請求額そのものではない。桁を見誤らないための目安として置く。
VEO_USD_PER_SECOND: dict[str, float] = {
    "veo-3.1-lite-generate-001": 0.15,
    "veo-3.1-fast-generate-001": 0.15,
    "veo-3.1-generate-001": 0.40,
    "veo-3.0-fast-generate-001": 0.15,
    "veo-3.0-generate-001": 0.40,
    "veo-2.0-generate-001": 0.35,
}

VEO_MODEL = "veo-3.1-fast-generate-001"

# 1リクエストの上限。デモに必要な長さは 6〜8 秒で足りる。
MAX_DURATION_SECONDS = 8

# 動画を作る価値がある（＝文章では掴みにくい）ノード種別だけに限定する。
ILLUSTRATABLE_TYPES = {NodeType.CONCEPT, NodeType.THEORY}

CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "media" / "concept_videos"
COST_LOG = CACHE_DIR.parent / "cost_log.jsonl"

GCS_PREFIX = f"gs://{settings.project_id}-media/concept_videos"


@dataclass(frozen=True)
class ConceptVideo:
    node_id: str
    path: Path
    duration_seconds: int
    cached: bool
    estimated_usd: float


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    # Veo は global エンドポイントには無い。リージョナルを使う。
    return genai.Client(
        vertexai=True,
        project=settings.project_id,
        location=settings.location,
    )


def _safe(node_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", node_id)


def cached_path(node_id: str) -> Path:
    return CACHE_DIR / f"{_safe(node_id)}.mp4"


def _video_key(node_id: str) -> str:
    return f"video/{_safe(node_id)}.mp4"


def have_video(node_id: str) -> bool:
    """動画が使えるか。**手元に無ければ保管庫から引く。**

    1本 $0.90 かかる。インスタンスが入れ替わるたびに作り直していては、
    上限にも当たるし、払った人が損をする。
    """
    return media_store.ensure_local(_video_key(node_id), cached_path(node_id))


def is_illustratable(node: CurriculumNode) -> bool:
    """動画を作る価値があるノードか ―― **判断が無いときの予備**。

    以前はこれが唯一の門番だった。しかし種別で決め打ちするのは間違いだった。

        「乳化が壊れて、卵黄を足すと戻る」は hands_on だが、
        **壊れてから戻るまでの途中**が理解の本体であり、
        前後2枚の静止画では最も大事なところが抜け落ちる。

    実際にエージェントはこのステップに動画が要ると判断し、理由もこう書いた。

        Static before-and-after pictures cannot show the continuous textural
        transition as mechanical whisking gradually re-incorporates separated
        free oil into the fresh yolk's continuous phase.

    種別ではなく**内容と学習者**で決めるのが app/tools/media_plan.py の役目で、
    そちらの判断が優先される。ここはその判断がまだ無いときにだけ効く。
    """
    return node.type in ILLUSTRATABLE_TYPES


def build_prompt(node: CurriculumNode) -> str:
    """概念解説アニメーション用のプロンプトを組み立てる。

    実写ではなく図解アニメーションを指定するのは、
    学習用途では「何が起きているか」が読み取れることが最優先だから。
    実写映像は綺麗でも、概念の因果関係を示せない。
    """
    subject = node.title
    detail = node.summary or ""
    return (
        "A clean, minimal educational motion-graphics animation that explains "
        f"the concept: {subject}. {detail} "
        "Style: flat vector diagram on a dark charcoal background, "
        "soft mint-green and cyan accents, thin precise lines, "
        "smooth camera-less transitions, no text captions, no人物. "
        "The animation should show the underlying mechanism changing over time, "
        "not a static illustration. Scientific, calm, uncluttered."
    )


def _log_cost(node_id: str, model: str, seconds: int, usd: float, elapsed: float) -> None:
    """COST ログ。累計も出す。

    「1本いくらか」だけ見ていると累計を見失う。
    毎回の追記と累計をセットで残す。
    """
    COST_LOG.parent.mkdir(parents=True, exist_ok=True)

    total = usd
    if COST_LOG.exists():
        for line in COST_LOG.read_text(encoding="utf-8").splitlines():
            try:
                total += json.loads(line).get("estimated_usd", 0.0)
            except json.JSONDecodeError:
                continue

    record = {
        "node_id": node_id,
        "model": model,
        "seconds": seconds,
        "estimated_usd": round(usd, 4),
        "cumulative_usd": round(total, 4),
        "elapsed_seconds": round(elapsed, 1),
    }
    with COST_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    logger.warning(
        "COST veo node=%s model=%s %ds ≈ $%.2f (累計 $%.2f, 所要 %.0f秒)",
        node_id, model, seconds, usd, total, elapsed,
    )


def generate_concept_video(
    node: CurriculumNode,
    *,
    duration_seconds: int = 6,
    model: str = VEO_MODEL,
    force: bool = False,
) -> ConceptVideo:
    """抽象概念ノードの解説動画を生成する（キャッシュ優先）。

    Args:
        node: 対象ノード。concept / theory 以外は拒否する。
        duration_seconds: 生成する秒数。MAX_DURATION_SECONDS で頭打ち。
        model: Veo のモデルID。
        force: True でキャッシュを無視して再生成する。課金が発生するので既定は False。

    Note:
        **ここでは種別を見ない。**呼び出し側が既に判断を済ませている。

        以前はここでも種別を確かめていたため、判断層が「動画が要る」と決めた
        ステップでも、種別が合わなければ 500 で落ちた。門番が二重にあり、
        しかも片方が古い基準のままだったということ。
        判断は一箇所（media_plan）に置き、生成器は従う。
    """
    seconds = max(1, min(duration_seconds, MAX_DURATION_SECONDS))
    out = cached_path(node.node_id)

    if not force and have_video(node.node_id):
        return ConceptVideo(node.node_id, out, seconds, cached=True, estimated_usd=0.0)

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    client = _client()
    started = time.time()

    operation = client.models.generate_videos(
        model=model,
        prompt=build_prompt(node),
        config=types.GenerateVideosConfig(
            number_of_videos=1,
            duration_seconds=seconds,
            aspect_ratio="16:9",
            output_gcs_uri=f"{GCS_PREFIX}/{_safe(node.node_id)}/",
            generate_audio=False,
            person_generation="dont_allow",
        ),
    )

    while not operation.done:
        time.sleep(10)
        operation = client.operations.get(operation)

    if getattr(operation, "error", None):
        raise RuntimeError(f"Veo の生成に失敗しました: {operation.error}")

    videos = operation.response.generated_videos
    if not videos:
        raise RuntimeError("Veo が動画を返しませんでした")

    uri = videos[0].video.uri
    _download_gcs(uri, out)
    media_store.keep(_video_key(node.node_id), out, "video/mp4")

    elapsed = time.time() - started
    usd = seconds * VEO_USD_PER_SECOND.get(model, 0.40)
    _log_cost(node.node_id, model, seconds, usd, elapsed)

    return ConceptVideo(node.node_id, out, seconds, cached=False, estimated_usd=usd)


def _download_gcs(uri: str, dest: Path) -> None:
    """gs:// URI をローカルへ落とす。"""
    from google.cloud import storage

    if not uri.startswith("gs://"):
        raise ValueError(f"想定外のURIです: {uri}")
    bucket_name, _, blob_name = uri[5:].partition("/")
    client = storage.Client(project=settings.project_id)
    client.bucket(bucket_name).blob(blob_name).download_to_filename(str(dest))


__all__ = [
    "ConceptVideo",
    "generate_concept_video",
    "is_illustratable",
    "have_video",
    "cached_path",
    "build_prompt",
    "VEO_MODEL",
    "MAX_DURATION_SECONDS",
    "VEO_USD_PER_SECOND",
    "COST_LOG",
]
