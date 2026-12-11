"""カリキュラムの音声化。

用途:
    移動中やスキマ時間に、今日やる分を耳で確認できるようにする。
    画面を見られない場面でも学習の地図に触れられる。

設計:
    ノード名を読み上げるだけの機械的な音声にはしない。それなら画面を見た方が速い。
    「なぜこの順番なのか」「前のステップと何が繋がっているのか」を含む
    短い原稿を Gemini に書かせ、それを読み上げる。

コスト:
    TTS は文字数課金。原稿の長さに上限を設け、生成物はキャッシュする。
    カリキュラムが変わらない限り作り直さない。
"""

from __future__ import annotations

import hashlib
import logging
import wave
from functools import lru_cache
from pathlib import Path

from google import genai
from google.genai import types

from app import i18n, media_store, retry
from app.config import settings
from app.schemas import CurriculumNode

logger = logging.getLogger("curricushift.audio")

# gemini-3.1-flash-tts-preview is retired on 2027-02-28 (404 after that).
# 3.8 TTS is served only from the global location (GOOGLE_GENAI_LOCATION=global).
TTS_MODEL = "gemini-3.8-flash-tts"
VOICE = "Charon"
SAMPLE_RATE = 24000

# 原稿の上限。長い音声は最後まで聴かれない。
MAX_SCRIPT_CHARS = 900

# 読み上げる先頭ノード数
MAX_NODES = 4

CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "media" / "briefings"

SCRIPT_PROMPT = """\
学習者が移動中に聴く、%(seconds)d 秒ほどの短い音声原稿を書いてください。

## 今日取り組む分

%(nodes)s

## 原稿の条件

- 話し言葉で。読み上げたときに自然に聞こえることを最優先にしてください。
- ノード名を並べるだけにしないでください。それなら画面を見た方が速いです。
  **なぜこの順番なのか**、前のステップと何が繋がっているのかを一言添えてください。
- 箇条書き記号、見出し、括弧書きの補足は使わないでください。読み上げられません。
- 数字は読み方が一意になるよう書いてください（「35分」は可、「35-40」は不可）。
- %(chars)d 文字以内。
- 挨拶は一言まで。本題に早く入ってください。
"""


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        vertexai=settings.use_vertexai,
        project=settings.project_id,
        location=settings.genai_location,
    )


def _fingerprint(nodes: list[CurriculumNode], lang: str) -> str:
    """カリキュラムの内容から一意な鍵を作る。

    構造が変わらない限り作り直さないためのもの。
    タイトルと順序が同じなら同じ音声でよい。
    """
    seed = "|".join(f"{n.node_id}:{n.title}:{n.priority}" for n in nodes) + f"#{lang}"
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]


def cached_path(nodes: list[CurriculumNode], lang: str) -> Path:
    return CACHE_DIR / f"{_fingerprint(nodes, lang)}.wav"


def _audio_key(nodes: list[CurriculumNode], lang: str) -> str:
    return f"briefing/{_fingerprint(nodes, lang)}.wav"


def have_briefing(nodes: list[CurriculumNode], lang: str) -> bool:
    """音声が使えるか。手元に無ければ保管庫から引く。

    合成には数分かかる。作り直させるのは待たせるだけで意味がない。
    """
    return media_store.ensure_local(_audio_key(nodes, lang), cached_path(nodes, lang))


def _pcm_from_response(data: bytes) -> bytes:
    """TTS の返りから 16bit の PCM だけを取り出す。

    3.8 の TTS は生の PCM ではなく WAV で返す（頭に RIFF ヘッダ、末尾に C2PA の署名チャンク）。
    そのまま PCM として書くと、頭にクリック、末尾に大きなノイズが入る。data チャンクだけを使う。
    旧モデルのように生の PCM が来たときは、そのまま返す。
    """
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return data
    i = 12
    while i + 8 <= len(data):
        chunk_id = data[i:i + 4]
        size = int.from_bytes(data[i + 4:i + 8], "little")
        if chunk_id == b"data":
            pcm = data[i + 8:i + 8 + size]
            # 先頭 10ms を落とす（立ち上がりのクリック対策）
            return pcm[int(SAMPLE_RATE * 0.010) * 2:]
        i += 8 + size + (size % 2)
    raise ValueError("TTS の返りに data チャンクがありません")


def _save_wav(path: Path, pcm: bytes) -> None:
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes(pcm)


def write_script(nodes: list[CurriculumNode], lang: str = i18n.DEFAULT) -> str:
    """読み上げ原稿を書く。"""
    listing = "\n".join(
        f"- {n.title}（{n.estimated_minutes or '?'}分）"
        + (f" — {n.summary}" if n.summary else "")
        for n in nodes
    )
    prompt = SCRIPT_PROMPT % {
        "seconds": 60,
        "nodes": listing,
        "chars": MAX_SCRIPT_CHARS,
    } + i18n.output_directive(lang)

    response = retry.generate(
        _client(), what="音声の原稿",
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.6),
    )
    return (response.text or "").strip()[:MAX_SCRIPT_CHARS]


def build_briefing(
    nodes: list[CurriculumNode],
    lang: str = i18n.DEFAULT,
    *,
    force: bool = False,
) -> tuple[Path, str, bool]:
    """今日の分の音声ブリーフィングを作る（キャッシュ優先）。

    Returns:
        (音声ファイルのパス, 原稿, キャッシュ命中か)
    """
    # 参照資料は聴いても意味がないので外し、順序の先頭から数件だけ読む
    target = [n for n in nodes if n.status.value != "reference_only"]
    target.sort(key=lambda n: n.priority)
    target = target[:MAX_NODES]
    if not target:
        raise ValueError("読み上げるノードがありません")

    out = cached_path(target, lang)
    script_file = out.with_suffix(".txt")

    # 原稿も一緒に預ける。音声だけ戻っても、読み上げた内容が出せない。
    if not force and have_briefing(target, lang):
        media_store.ensure_local(_audio_key(target, lang) + ".txt", script_file)
        if script_file.exists():
            return out, script_file.read_text(encoding="utf-8"), True

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    script = write_script(target, lang)

    response = retry.generate(
        _client(), what="音声の合成",
        model=TTS_MODEL,
        contents=script,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE)
                )
            ),
        ),
    )
    pcm = _pcm_from_response(response.candidates[0].content.parts[0].inline_data.data)
    _save_wav(out, pcm)
    script_file.write_text(script, encoding="utf-8")
    media_store.keep(_audio_key(target, lang), out, "audio/wav")
    media_store.keep(_audio_key(target, lang) + ".txt", script_file, "text/plain")

    seconds = len(pcm) / 2 / SAMPLE_RATE
    logger.info("音声ブリーフィングを生成: %s（%.1f秒）", out.name, seconds)
    return out, script, False


__all__ = [
    "TTS_MODEL",
    "MAX_SCRIPT_CHARS",
    "MAX_NODES",
    "cached_path",
    "write_script",
    "build_briefing",
]
