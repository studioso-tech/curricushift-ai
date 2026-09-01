"""英語版の音声メモを Gemini TTS で生成する。

日本語版 make_audio_memo.py の英語対応。生成先は samples/en/audio/。

口ごもりや言い直しを残しているのは、整った読み上げでは
「書き起こされていない音声を扱えているか」の検証にならないため。
デモでも、きれいなナレーションより現実の録音に近い方が説得力がある。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\make_audio_memo_en.py
"""

from __future__ import annotations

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
        "Okay so, I'm cooking chicken breast right now. The surface is going white, and... "
        "how many seconds do I wait from here. I never know. "
        "Last time I waited too long and it came out dry, and the time before that it was underdone. "
        "This call I'm making — it should be explainable with temperature, I think, "
        "but I can't put it into words myself.",
    ),
    (
        "memo_02_teaching.wav",
        "Note to self, from class earlier. Something I couldn't answer. "
        "A student asked me, why is it that sous-vide doesn't go wrong. "
        "And I know that it doesn't go wrong, but I couldn't explain why. "
        "It has to be the same reasoning as what I already do by feel. I just can't say it.",
    ),
]


def save_wav(path: Path, pcm: bytes, rate: int = 24000) -> None:
    """Gemini TTS が返す生 PCM（16bit mono）を WAV として書き出す。"""
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm)


def main() -> int:
    client = genai.Client(
        vertexai=True,
        project=settings.project_id,
        location=settings.genai_location,
    )
    out_dir = ROOT / "samples" / "en" / "audio"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("英語の音声メモを生成中...")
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
        pcm = resp.candidates[0].content.parts[0].inline_data.data
        out = out_dir / filename
        save_wav(out, pcm)
        secs = len(pcm) / 2 / 24000
        print("  %-44s %8d bytes  %.1f 秒"
              % (out.relative_to(ROOT).as_posix(), out.stat().st_size, secs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
