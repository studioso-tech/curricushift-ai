"""デモ動画のナレーションを場面ごとに合成する。

なぜ場面ごとか:
    1本の長い音声にすると、映像と合わなくなったときに全部作り直しになる。
    場面ごとに持てば、**合わない場面だけ**直せる。映像も何度も撮り直した。

なぜ音声を先に作るか:
    映像に合わせて原稿を削ると、伝えたいことが先に削れる。
    **音声の長さを測ってから、映像をその長さに合わせる**方が順序として正しい。
    待ち時間の早送りは自由に効くので、映像側で吸収できる。

原稿:
    docs/DEMO_SCRIPT.md の「ナレーション全文（英語・読み上げ用）」から取る。
    台本を正とし、ここに文言を二重に持たない。二重に持つと必ずずれる。

    **太字の記号は読み上げに渡さない。** そのまま渡すと
    「アスタリスク アスタリスク」と読む。強調は台本の側の印であって、
    読み手への指示ではない。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\make_narration.py
    .\\.venv\\Scripts\\python.exe scripts\\make_narration.py --only 5
    .\\.venv\\Scripts\\python.exe scripts\\make_narration.py --force
"""

from __future__ import annotations

import argparse
import re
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
from app.tools.audio import SAMPLE_RATE, TTS_MODEL, VOICE, _client  # noqa: E402

SCRIPT = ROOT / "docs/DEMO_SCRIPT.md"
OUT_DIR = ROOT / "media/demo_takes/narration"

HEADING = "# ナレーション全文（英語・読み上げ用）"

# 読み手への指示。原稿そのものではないので、音声には乗せない。
STYLE = (
    "Read the following narration for a product demo video. "
    "Calm, confident, unhurried — a builder explaining their own work, "
    "not an advertisement. Do not read any markup.\n\n"
)


def load_blocks() -> dict[int, str]:
    """台本から場面ごとの原稿を取り出す。

    見出し `**(5 / 1:42)**` で区切られている。番号だけを鍵にする。
    時刻は編集で動くので、鍵にすると台本を触るたびに壊れる。
    """
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index(HEADING)
    end = text.index("# ナレーション全文（日本語", start)
    body = text[start:end]

    blocks: dict[int, str] = {}
    parts = re.split(r"^\*\*\((\d+)\s*/\s*[^)]*\)\*\*\s*$", body, flags=re.M)
    # parts = [前置き, 番号, 本文, 番号, 本文, …]
    for i in range(1, len(parts) - 1, 2):
        num = int(parts[i])
        raw = parts[i + 1]
        # 引用や区切りは原稿ではない
        raw = re.sub(r"^\s*>.*$", "", raw, flags=re.M)
        raw = raw.split("---")[0]
        # 強調の記号は読み上げに渡さない。そのまま渡すと記号を読む。
        raw = raw.replace("**", "")
        # カッコ内の注記は読まない、と台本に書いてある
        raw = re.sub(r"（[^）]*）", "", raw)
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if lines:
            blocks[num] = " ".join(lines)
    return blocks


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as f:
        return f.getnframes() / f.getframerate()


def synth(num: int, script: str, *, force: bool) -> Path | None:
    out = OUT_DIR / f"{num:02d}.wav"
    txt = OUT_DIR / f"{num:02d}.txt"
    if out.exists() and not force:
        print(f"  {num}: 既にある（{wav_seconds(out):.1f} 秒）")
        return out

    started = time.time()
    response = retry.generate(
        _client(), what=f"ナレーション {num}",
        model=TTS_MODEL,
        contents=STYLE + script,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE)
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
    txt.write_text(script, encoding="utf-8")

    print(f"  {num}: {wav_seconds(out):5.1f} 秒  "
          f"（{len(script.split())} 語 / 合成 {time.time() - started:.0f} 秒）")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", type=int)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    blocks = load_blocks()
    if not blocks:
        print("★ 台本から原稿を取り出せなかった")
        return 1

    nums = [args.only] if args.only else sorted(blocks)
    print(f"ナレーションを合成する（{len(nums)} 場面 / 声 {VOICE}）")

    total = 0.0
    for n in nums:
        if n not in blocks:
            print(f"  ★ 場面 {n} が台本に無い")
            continue
        try:
            p = synth(n, blocks[n], force=args.force)
            if p:
                total += wav_seconds(p)
        except Exception as exc:
            print(f"  ★ 場面 {n}: {exc}")
        time.sleep(3)   # 続けて叩くと枠に当たる

    print(f"\n合計 {total:.1f} 秒 = {int(total // 60)}分{int(total % 60):02d}秒")
    print(f"保存先 {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
