"""調理中に録った音声メモを Gemini TTS で生成する。

ingest_multimodal の検証には「テキストに書き起こされていない音声」が必要。
実録音の代わりに TTS で作る。口ごもりや言い直しを含む口語にしてあるのは、
整った文章では音声を扱えているかの検証にならないため。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\make_audio_memo.py
"""

from __future__ import annotations

import struct
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import local_tls  # noqa: E402

local_tls.apply()

from google import genai  # noqa: E402
from google.genai import types  # noqa: E402

from app.config import settings  # noqa: E402

TTS_MODEL = "gemini-3.1-flash-tts-preview"

MEMOS = [
    (
        "memo_01_chicken.wav",
        "えーと、今、鶏むね肉を焼いてます。表面が白くなってきて……"
        "ここから何秒待つか、これがいつも分からない。"
        "前回は待ちすぎてパサパサになったし、その前は逆に生っぽかった。"
        "この判断、たぶん温度で説明できるはずなんだけど、自分では言葉にできてない。",
    ),
    (
        "memo_02_teaching.wav",
        "さっき教室で聞かれて、答えられなかったことのメモ。"
        "なんで低温調理だと失敗しないんですか、って質問。"
        "失敗しにくいのは知ってるけど、なんでかを説明できなかった。"
        "たぶん、自分がやってることと同じ理屈のはずなんだけど。",
    ),
]


def save_wav(path: Path, pcm: bytes, rate: int = 24000) -> None:
    """Gemini TTS が返す生 PCM（16bit mono）を WAV として書き出す。"""
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm)


def main() -> None:
    client = genai.Client(
        vertexai=True,
        project=settings.project_id,
        location=settings.genai_location,
    )
    out_dir = ROOT / "samples" / "audio"
    out_dir.mkdir(parents=True, exist_ok=True)

    for filename, text in MEMOS:
        resp = client.models.generate_content(
            model=TTS_MODEL,
            contents=text,
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                    )
                ),
            ),
        )
        part = resp.candidates[0].content.parts[0]
        pcm = part.inline_data.data
        out = out_dir / filename
        save_wav(out, pcm)
        secs = len(pcm) / 2 / 24000
        print("  %-40s %8d bytes  %.1f 秒" % (out.relative_to(ROOT).as_posix(), out.stat().st_size, secs))


if __name__ == "__main__":
    print("音声メモを生成中...")
    main()
