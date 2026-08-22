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
from app.tools.audio import _client  # noqa: E402

SCRIPT = ROOT / "docs/DEMO_SCRIPT.md"
OUT_DIR = ROOT / "media/demo_takes/narration"

HEADING = "# ナレーション全文（英語・読み上げ用）"

# アプリ内の音声ブリーフィングとは**別に決める**。
# あちらは通勤中に聴くもの、こちらは4分間の集中視聴。用途が違えば合う声も違う。
# 以前は audio.py の設定をそのまま引き継いでいて、選び直していなかった。
#
# 一覧（models.list）には 2.5 系しか出ないが、直接指定すれば通る。
TTS_MODEL = "gemini-3.1-flash-tts-preview"
VOICE = "Leda"

# 完成尺での再生速度。**話速の決定は音声側が持つ。**
#
# スタイル指示で 135-145 wpm と頼んだところ、素の合成が平均 129 wpm になった。
# 1.12 倍で試聴してもらい、**もう少し速くてよい**との判断で 1.17 倍にした。
# 平均 151 wpm。通常の会話（150 wpm 程度）と同じ速さになる。
#
# 速度をかけるほど不自然になるので、素に近いほどよい。
# 以前（2.5・Charon）は 107 wpm で、4分に収めるだけで 1.25 倍が要った。
# 声とスタイル指示を変えたことで、**同じ尺をより自然な速度で**話せている。
PLAYBACK_TEMPO = 1.17

# 試聴用に、場面の間に置く無音の長さ。
# 詰めて並べると場面の切れ目が分からず、通しの印象がつかめない。
PREVIEW_GAP = 0.8

# 読み手への指示。原稿そのものではないので、音声には乗せない。
# 話速をここで指定しているので、**後段で速度を変える必要が減る**。
# 速度をかけるほど不自然になるので、素の話速で合わせるほうがよい。
STYLE = (
    "Grounded and authentic, like a trusted mentor guiding you.\n"
    "- Pace: Steady, measured, and unhurried (around 135-145 WPM) with natural, "
    "intentional pauses between key ideas.\n"
    "- Pitch & Resonance: Slightly lower pitch with a rich, warm resonance. "
    "Clear low-end warmth.\n"
    "- Delivery: Intimate, clear storytelling cadence. No rushing, no exaggerated "
    "enthusiasm\u2014pure clarity and quiet authority.\n"
    "\nRead the following narration for a product demo video. "
    "Do not read any markup.\n\n"
)

def _rate_of(part) -> int:
    """返ってきた音声の標本化周波数を、mime_type から読む。

    決め打ちにすると、モデルを替えたときに**再生が速く・高くなる**。
    音として明らかに壊れるが、書き出すまで気づかない類の壊れ方をする。
    """
    m = re.search(r"rate=(\d+)", getattr(part, "mime_type", "") or "")
    return int(m.group(1)) if m else 24000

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


def narration_wav(num: int) -> Path:
    return OUT_DIR / f"{num:02d}.wav"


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
    part = response.candidates[0].content.parts[0].inline_data
    pcm = part.data
    rate = _rate_of(part)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm)
    txt.write_text(script, encoding="utf-8")

    secs = wav_seconds(out)
    words = len(script.split())
    print(f"  {num}: {secs:5.1f} 秒  {words:4d} 語  "
          f"{words / secs * 60:5.1f} wpm  {rate} Hz  （合成 {time.time() - started:.0f} 秒）")
    return out

def build_preview() -> Path | None:
    """全場面を1本にして、**動画に乗せる前に聴けるようにする。**

    映像に載せてしまうと、直したいときに組み立てからやり直しになる。
    声・話速・読み間違いは音だけで分かるので、先にここで確かめる。

    完成尺と同じ速度で書き出す。素の速度で聴いても、実際の聞こえ方は分からない。
    """
    import subprocess

    nums = sorted(int(p.stem) for p in OUT_DIR.glob("*.wav") if p.stem.isdigit())
    if not nums:
        print("★ 合成された音声が無い")
        return None

    parts = []
    for n in nums:
        sped = OUT_DIR / f"_p{n:02d}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(narration_wav(n)),
                        "-filter:a", f"atempo={PLAYBACK_TEMPO}",
                        "-ar", "24000", "-ac", "1", str(sped), "-y"], check=True)
        gap = OUT_DIR / f"_g{n:02d}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi",
                        "-i", "anullsrc=r=24000:cl=mono", "-t", str(PREVIEW_GAP),
                        str(gap), "-y"], check=True)
        parts += [sped, gap]

    lst = OUT_DIR / "_preview.txt"
    lst.write_text("".join("file " + chr(39) + q.as_posix() + chr(39) + chr(10)
                           for q in parts), encoding="utf-8")
    joined = OUT_DIR / "_preview.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(joined), "-y"], check=True)
    out = OUT_DIR / "narration_preview.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(joined),
                    "-b:a", "160k", str(out), "-y"], check=True)
    for q in parts:
        q.unlink(missing_ok=True)

    secs = wav_seconds(joined)
    print(f"\n{out}")
    print(f"  {secs:.0f} 秒 = {int(secs // 60)}分{int(secs % 60):02d}秒 / "
          f"{len(nums)} 場面（間に {PREVIEW_GAP} 秒の無音）")
    print("  完成尺と同じ速度。ここで良ければ assemble_demo.py で動画に乗せる。")
    return out

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", type=int)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--preview-only", action="store_true",
                    help="合成せず、既にある音声から試聴用だけ作る")
    args = ap.parse_args()

    if args.preview_only:
        return 0 if build_preview() else 1

    blocks = load_blocks()
    if not blocks:
        print("★ 台本から原稿を取り出せなかった")
        return 1

    nums = [args.only] if args.only else sorted(blocks)
    print(f"ナレーションを合成する（{len(nums)} 場面 / {TTS_MODEL} / 声 {VOICE}）")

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

    # **動画に乗せる前に、音だけで確かめる。**
    # 映像に載せてしまうと、直したいときに組み立てからやり直しになる。
    build_preview()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
