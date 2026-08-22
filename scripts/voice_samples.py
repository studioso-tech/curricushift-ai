"""ナレーションの声を聴き比べるための試作を作る。

なぜ要るか:
    最初のナレーションは声を選んでいなかった。アプリ内の音声ブリーフィング
    （通勤中に聴く用）の設定をそのまま引き継いだだけで、**4分間の集中視聴に
    合うか**は誰も確かめていない。用途が違えば合う声も違う。

    こちらでは音を聴けない。**選ぶのは人**なので、比べられる形で出す。

同じ一文で比べる:
    場面ごとに違う文で比べると、文の印象と声の印象が混ざる。
    締めの一文は、この動画で一番強く言いたいところなので、
    そこで差が出ない声は他でも出ない。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\voice_samples.py
    .\\.venv\\Scripts\\python.exe scripts\\voice_samples.py --model gemini-2.5-flash-tts
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import local_tls  # noqa: E402

local_tls.apply()

from google.genai import types  # noqa: E402

from app import retry  # noqa: E402
from app.tools.audio import SAMPLE_RATE, _client  # noqa: E402

OUT_DIR = ROOT / "media/demo_takes/voice_samples"

# 一覧（models.list）には出ないが、直接指定すれば通る。
DEFAULT_MODEL = "gemini-3.1-flash-tts-preview"

# 締めの一文。この動画で一番強く言いたいところ。
LINE = (
    "Other tools test you and report a score. "
    "Wayfinder rebuilds the plan from what your answers reveal "
    "— before you can put it into words. "
    "That's what it means to have a partner."
)

STYLE = (
    "Read this line for a product demo video. Calm, confident, unhurried — "
    "a builder explaining their own work, not an advertisement.\n\n"
)

# 声の候補。声質の傾向を添えるが、**最終的には聴いて決めること。**
# ここに書いた印象は、そう聞こえる保証ではない。
VOICES: dict[str, str] = {
    "Charon":   "現行。低め・落ち着いた",
    "Puck":     "明るめ・軽快",
    "Kore":     "はっきり・中性的",
    "Aoede":    "やわらかい",
    "Fenrir":   "太い・力強い",
    "Leda":     "澄んだ・若い",
    "Orus":     "落ち着いた・語り向き",
    "Zephyr":   "軽い・親しみ",
}


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as f:
        return f.getnframes() / f.getframerate()


def make(model: str, voice: str) -> Path | None:
    out = OUT_DIR / f"{voice}.wav"
    response = retry.generate(
        _client(), what=f"声の試作「{voice}」",
        model=model,
        contents=STYLE + LINE,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                )
            ),
        ),
    )
    pcm = response.candidates[0].content.parts[0].inline_data.data
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes(pcm)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    print(f"声の試作を作る（{len(VOICES)} 種 / {args.model}）")
    made: list[tuple[str, Path]] = []
    for voice, note in VOICES.items():
        try:
            p = make(args.model, voice)
            if p:
                print(f"  {voice:<10}{wav_seconds(p):5.1f} 秒   {note}")
                made.append((voice, p))
        except Exception as exc:
            print(f"  ! {voice}: {str(exc)[:90]}")
        time.sleep(3)   # 続けて叩くと枠に当たる

    if not made:
        return 1

    # 1本にまとめる。ファイルを開き直しながら比べるのは手数が多い。
    # 声の名前を読み上げてから本文に入るので、聴くだけで対応が分かる。
    print("\n聴き比べ用に1本へまとめる…")
    parts: list[Path] = []
    for voice, p in made:
        tag = OUT_DIR / f"_tag_{voice}.wav"
        try:
            r = retry.generate(
                _client(), what=f"見出し「{voice}」",
                model=args.model,
                contents=f"Say only this, flatly: {voice}.",
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                voice_name="Kore")
                        )
                    ),
                ),
            )
            pcm = r.candidates[0].content.parts[0].inline_data.data
            with wave.open(str(tag), "wb") as f:
                f.setnchannels(1)
                f.setsampwidth(2)
                f.setframerate(SAMPLE_RATE)
                f.writeframes(pcm)
            parts.append(tag)
        except Exception:
            pass          # 見出しが無くても順番で分かる
        parts.append(p)
        time.sleep(2)

    lst = OUT_DIR / "all.txt"
    lst.write_text("".join("file '" + q.as_posix() + "'\n" for q in parts),
                   encoding="utf-8")
    joined = OUT_DIR / "_compare.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(joined), "-y"], check=True)
    out = OUT_DIR / "voice_compare.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(joined),
                    "-b:a", "160k", str(out), "-y"], check=True)

    print(f"\n{out}")
    print(f"  {wav_seconds(joined):.0f} 秒 / 声の名前 → 本文 の順で {len(made)} 種")
    print("  順番: " + " / ".join(v for v, _ in made))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
