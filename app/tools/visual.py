"""ステップのビジュアル化。図解（SVG）と挿絵（画像）の2本立て。

なぜ2種類作るか:
    役割が違う。

    図解（SVG）は「何が起きているか」を示す。矢印・段階・対比といった
    因果関係を、文字を添えて正確に出せる。学習の本体はこちら。
    ベクターなので拡大しても文字が潰れない。生成も速く安い。

    挿絵（画像）は「何の話か」を一目で掴ませる。図解だけでは画面が
    記号的になりすぎて、記憶に残りにくい。雰囲気を作るのが役割。

    どちらか一方では足りない。図解だけだと味気なく、挿絵だけだと
    何を学ぶのかが分からない。

コスト管理:
    どちらも生成物はキャッシュし、同じノードで二度作らない。
    画像は秒課金ではないが、無防備に呼べば積み上がる。
    動画と同じく「取得」と「生成」を分け、明示操作でのみ生成する。

モデル:
    挿絵は gemini-3.1-flash-lite-image。**global エンドポイントでのみ利用可能**
    （us-central1 は 404）。実測 3.8〜5.1秒、JPEG 100KB前後。
    より高品質な gemini-3.1-flash-image もあるが 20秒 / PNG 1.5MB と重く、
    画面に並べる用途には過剰。
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path

from google import genai
from google.genai import types

from app import i18n, media_store, retry
from app.config import settings
from app.schemas import CurriculumNode

logger = logging.getLogger("curricushift.visual")

IMAGE_MODEL = "gemini-3.1-flash-lite-image"
IMAGE_LOCATION = "global"  # このモデルは global のみ

CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "media" / "visuals"
COST_LOG = CACHE_DIR.parent / "cost_log.jsonl"

# 画像1枚あたりの概算単価。モデルを変えたら更新すること。
IMAGE_USD_EACH = 0.02


# ---------------------------------------------------------------------------
# 図解（SVG）
# ---------------------------------------------------------------------------

DIAGRAM_PROMPT = """\
学習ステップ「%(title)s」を説明する図解を、SVG で1枚描いてください。

## ステップの内容

%(summary)s

## 図解の条件

- **仕組みを示してください。** 飾りや比喩の絵ではなく、何がどう変わるのかを
  段階・対比・矢印で表します。見ただけで因果が追える図にしてください。
- viewBox="0 0 800 460" の1枚。縦横比は変えないでください。
- 背景は塗らないでください（透明のまま）。ページ側の地色に載ります。
- 使う色は次の5つだけ。これ以外の色を使わないでください。
    文字      #e8ebed
    補助文字  #96a1aa
    線・枠    #3a444c
    強調      #4fd394
    対比      #5fc9d6
- 文字は 15px 以上。小さい注釈でも 13px を下回らないこと。読めない図は無意味です。
- font-family は指定しないでください（ページ側の書体を継承します）。
- 日本語のラベルを入れて構いません。むしろ入れてください。
- アニメーション、外部参照、script、image、foreignObject は使わないでください。

## 出力

SVG のコードだけを返してください。説明文もコードフェンスも不要です。
`<svg ...>` で始まり `</svg>` で終わる文字列だけを出力してください。
"""


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


@lru_cache(maxsize=1)
def _image_client() -> genai.Client:
    # 画像モデルは global エンドポイントのみ
    return genai.Client(vertexai=True, project=settings.project_id, location=IMAGE_LOCATION)


def _safe(node_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", node_id)


def diagram_path(node_id: str) -> Path:
    return CACHE_DIR / f"{_safe(node_id)}.svg"


def image_path(node_id: str) -> Path:
    return CACHE_DIR / f"{_safe(node_id)}.jpg"


# 保管庫での置き場所。ローカルの都合とは分けておく。
def _diagram_key(node_id: str) -> str:
    return f"diagram/{_safe(node_id)}.svg"


def _image_key(node_id: str) -> str:
    return f"illustration/{_safe(node_id)}.jpg"


def have_diagram(node_id: str) -> bool:
    """図解が使えるか。**手元に無ければ保管庫から引く。**

    ここを単なる .exists() にしていたため、インスタンスが入れ替わると
    「作ってあるのに無い」と判定され、作り直し（＝再課金）になっていた。
    """
    return media_store.ensure_local(_diagram_key(node_id), diagram_path(node_id))


def have_image(node_id: str) -> bool:
    return media_store.ensure_local(_image_key(node_id), image_path(node_id))


# SVG に混ぜてはいけない要素。生成物をそのまま画面へ挿すので、
# 実行される可能性のあるものと外部参照は落とす。
_FORBIDDEN = re.compile(
    r"<\s*(script|foreignObject|image|iframe|use|animate\w*)\b[^>]*>.*?<\s*/\s*\1\s*>"
    r"|<\s*(script|foreignObject|image|iframe|use|animate\w*)\b[^>]*/?>",
    re.IGNORECASE | re.DOTALL,
)
_ON_ATTR = re.compile(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.IGNORECASE)


def sanitize_svg(raw: str) -> str:
    """生成された SVG を画面に載せられる形に整える。

    生成物は外部が書いた文字列として扱う。そのまま innerHTML に入れる以上、
    実行されうる要素と属性は落としておく。
    """
    text = raw.strip()

    # コードフェンスが付いてくることがある
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

    m = re.search(r"<svg\b.*?</svg\s*>", text, re.IGNORECASE | re.DOTALL)
    if not m:
        raise ValueError("SVG を取り出せませんでした")
    svg = m.group(0)

    svg = _FORBIDDEN.sub("", svg)
    svg = _ON_ATTR.sub("", svg)
    # 外部参照を残さない
    svg = re.sub(r"(href|xlink:href)\s*=\s*(\"|')(?!#)[^\"']*\2", "", svg, flags=re.IGNORECASE)
    return svg


def generate_diagram(node: CurriculumNode, lang: str = i18n.DEFAULT, *, force: bool = False) -> tuple[Path, bool]:
    """ステップの図解を作る（キャッシュ優先）。

    Returns:
        (SVGファイルのパス, キャッシュ命中か)
    """
    out = diagram_path(node.node_id)
    # 手元に無くても、他のインスタンスが作ったものが保管庫にあるかもしれない。
    if not force and have_diagram(node.node_id):
        return out, True

    prompt = DIAGRAM_PROMPT % {
        "title": node.title,
        "summary": node.summary or "（要約なし）",
    } + i18n.output_directive(lang)

    response = retry.generate(
        _client(), what="図解の生成",
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.4),
    )
    svg = sanitize_svg(response.text or "")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out.write_text(svg, encoding="utf-8")
    media_store.keep(_diagram_key(node.node_id), out, "image/svg+xml")
    return out, False


# ---------------------------------------------------------------------------
# 挿絵（画像）
# ---------------------------------------------------------------------------

IMAGE_BRIEF_PROMPT = """\
学習ステップ「%(title)s」の挿絵を作るための、英語の画像生成プロンプトを1つ書いてください。

## ステップの内容

%(summary)s

## 条件

- 図解ではなく**挿絵**です。仕組みの説明は別の図が担うので、ここは
  「何の話か」が一目で伝わる絵にしてください。
- 文字は入れないでください（画像に描かれた文字は崩れます）。
- 人物は入れないでください。
- 次の画風を必ず含めてください:
  "flat vector illustration, dark charcoal background (#14171a),
   mint green and cyan accents, thin precise lines, generous negative space,
   calm and scientific, no text, no people"
- 出力はプロンプト文字列だけ。前置きも引用符も不要です。
"""


def _log_cost(node_id: str, kind: str, usd: float, elapsed: float) -> None:
    """COST ログ。累計も残す。動画と同じ形式で1本にまとめる。"""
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
        "model": IMAGE_MODEL,
        "kind": kind,
        "estimated_usd": round(usd, 4),
        "cumulative_usd": round(total, 4),
        "elapsed_seconds": round(elapsed, 1),
    }
    with COST_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    logger.warning(
        "COST image node=%s ≈ $%.3f (累計 $%.2f, %.1f秒)", node_id, usd, total, elapsed
    )


def generate_illustration(node: CurriculumNode, *, force: bool = False) -> tuple[Path, bool]:
    """ステップの挿絵を作る（キャッシュ優先）。

    Returns:
        (画像ファイルのパス, キャッシュ命中か)
    """
    import time

    out = image_path(node.node_id)
    if not force and have_image(node.node_id):
        return out, True

    started = time.time()

    # 画像モデルへ渡す指示は英語で書かせる。日本語のまま渡すより安定する。
    brief = retry.generate(
        _client(), what="挿絵の指示文",
        model=settings.gemini_model,
        contents=IMAGE_BRIEF_PROMPT % {
            "title": node.title,
            "summary": node.summary or "(no summary)",
        },
        config=types.GenerateContentConfig(temperature=0.6),
    ).text or ""

    response = retry.generate(
        _image_client(), what="挿絵の生成",
        model=IMAGE_MODEL,
        contents=brief.strip(),
        config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]),
    )
    part = next(
        (p for p in response.candidates[0].content.parts if getattr(p, "inline_data", None)),
        None,
    )
    if part is None:
        raise RuntimeError("画像が返りませんでした")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out.write_bytes(part.inline_data.data)
    media_store.keep(_image_key(node.node_id), out, "image/jpeg")
    _log_cost(node.node_id, "illustration", IMAGE_USD_EACH, time.time() - started)
    return out, False


__all__ = [
    "IMAGE_MODEL",
    "IMAGE_LOCATION",
    "IMAGE_USD_EACH",
    "diagram_path",
    "image_path",
    "have_diagram",
    "have_image",
    "sanitize_svg",
    "generate_diagram",
    "generate_illustration",
]
