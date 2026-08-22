"""撮った素材を1本の動画に組み立てる。

なぜ台本でなく数字で持つか:
    切り出す位置と速さを毎回手で探していると、撮り直すたびにやり直しになる。
    素材は何度も撮り直す（実際に何度も撮り直した）。**どこをどう詰めるか**を
    表として残しておけば、素材が変わっても同じ判断を当て直せる。

尺の考え方:
    目標 4分00秒。素材は6分を超えるので、100秒以上詰める必要がある。

    詰めてよい場所と、詰めてはいけない場所がある。

        待っている時間      早送りしてよい。待ちは中身ではない
        静止している時間    切ってよい。同じ絵が続くだけ
        **変異の瞬間**      触らない。ここが主張そのもの
        **語彙の橋**        触らない。第3層が目に見える唯一の場所

    早送りは 1.0 のまま残す区間と分けて指定する。全体を一律に速めると、
    見せ場まで速くなって何が起きたか読めなくなる。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\assemble_demo.py            # 組み立てる
    .\\.venv\\Scripts\\python.exe scripts\\assemble_demo.py --plan     # 尺だけ確認
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CUTS = ROOT / "media/demo_takes/cuts_final"
WORK = ROOT / "media/demo_takes/_assemble"
OUT = ROOT / "media/demo_takes/wayfinder_demo_en.mp4"

# 静止画（アーキテクチャ図）を何秒映すか
ARCH_SECONDS = 40.0


@dataclass
class Segment:
    """素材から切り出す一区間。

    start / end は素材の中の秒。end が None なら最後まで。
    speed は 1.0 で等速、2.0 で倍速。
    """

    start: float = 0.0
    end: float | None = None
    speed: float = 1.0
    note: str = ""


@dataclass
class Piece:
    """完成尺での1場面。"""

    name: str
    source: str                       # 素材のファイル名。画像なら .png
    segments: list[Segment] = field(default_factory=list)
    target: float = 0.0               # 目安の尺（秒）。確認用
    protect: bool = False             # 詰めてはいけない場面


# --- 構成 -------------------------------------------------------------------
#
# 場面0 は場面5の見せ場から切り出す。**同じ素材を2回使う**のは意図的で、
# 冒頭で結論の断片を見せ、場面5で回収する。場面1は22秒あるが画面が一度も
# 動かないため、そこへいきなり入ると最初の20秒で離脱される。
PLAN: list[Piece] = [
    Piece("00_cold_open", "cut_05_mutation_quiz.mp4", target=3.0, protect=True,
          # 覆いが載っている間は見せ場が見えない。取れてから 43 秒地点で
          # 地図が沈む。**実際に映っている場所**を測って決めること。
          segments=[Segment(-10.0, -7.0, note="変異の瞬間だけ。音声なし")]),

    Piece("01_problem", "cut_01_opening.mp4", target=14.0,
          segments=[Segment(0, 14, note="静止しているので前半だけ")]),

    Piece("02_ingest", "cut_02_ingest.mp4", target=26.0,
          segments=[
              Segment(0, 12, 1.0, "資料を渡すところは等速"),
              Segment(12, -6, 9.0, "読み込みの待ちは畳む"),
              Segment(-6, None, 1.0, "**語彙の橋。ここは触らない**"),
          ]),

    Piece("03_build", "cut_03_build.mp4", target=22.0,
          segments=[
              Segment(0, 8, 1.0, "橋が残っている間"),
              Segment(8, -8, 4.2, "逆質問への回答は畳む"),
              Segment(-8, None, 1.0, "地図が描かれる瞬間は等速"),
          ]),

    Piece("04_speech", "cut_04_mutation_speech.mp4", target=24.0, protect=True,
          segments=[Segment(0, None, 1.1, "ほぼ等速")]),

    Piece("05_quiz", "cut_05_mutation_quiz.mp4", target=48.0, protect=True,
          segments=[
              Segment(0, 6, 2.0, "問題が出るまでは畳む"),
              Segment(6, None, 1.0, "**答案から変異まで。触らない**"),
          ]),

    Piece("06_forgetting", "cut_06_mutation_forgetting.mp4", target=34.0, protect=True,
          segments=[
              Segment(0, 5, 2.0, "カードが出るまで"),
              Segment(5, None, 1.0, "**忘却から再浮上まで。触らない**"),
          ]),

    Piece("07_multimodal", "cut_07_multimodal.mp4", target=22.0,
          segments=[Segment(0, None, 1.55, "1枚あたりを短く")]),

    Piece("08_architecture", "cut_08_architecture.png", target=ARCH_SECONDS,
          segments=[Segment(0, ARCH_SECONDS, note="静止画。ナレーションに合わせる")]),

    Piece("09_closing", "cut_09_closing.mp4", target=7.0,
          segments=[Segment(0, 7, note="最終形の地図")]),
]


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def resolve(t: float | None, total: float) -> float:
    """負の数は末尾からの位置とみなす。

    素材の尺は撮り直すたびに変わる。末尾からの指定にしておけば、
    「最後の6秒」のような**中身に紐づいた指定**が撮り直しに耐える。
    """
    if t is None:
        return total
    return total + t if t < 0 else t


def build_piece(piece: Piece) -> tuple[Path, float]:
    """1場面を組み立てて、出来たファイルと尺を返す。"""
    src = CUTS / piece.source
    if not src.exists():
        raise SystemExit(f"素材が無い: {src}")

    dest = WORK / f"{piece.name}.mp4"

    # 静止画は、指定秒数の動画にする。
    if src.suffix.lower() == ".png":
        secs = piece.segments[0].end or ARCH_SECONDS
        subprocess.run(
            ["ffmpeg", "-v", "error", "-loop", "1", "-i", str(src), "-t", str(secs),
             "-vf", "scale=1440:900,fps=25", "-pix_fmt", "yuv420p",
             "-c:v", "libx264", "-crf", "20", str(dest), "-y"], check=True)
        return dest, secs

    total = duration(src)
    parts: list[Path] = []
    made = 0.0

    for i, seg in enumerate(piece.segments):
        a = resolve(seg.start, total)
        b = resolve(seg.end, total)
        if b - a <= 0.05:
            continue
        part = WORK / f"{piece.name}_{i}.mp4"
        # -ss を -i の前に置くと速いが、キーフレームに寄る。
        # 見せ場の頭がずれると台無しなので、後ろに置いて正確に切る。
        cmd = ["ffmpeg", "-v", "error", "-i", str(src), "-ss", f"{a:.2f}",
               "-to", f"{b:.2f}"]
        if abs(seg.speed - 1.0) > 0.01:
            cmd += ["-filter:v", f"setpts=PTS/{seg.speed}"]
        cmd += ["-an", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
                str(part), "-y"]
        subprocess.run(cmd, check=True)
        parts.append(part)
        made += (b - a) / seg.speed

    if not parts:
        raise SystemExit(f"{piece.name}: 切り出せる区間が無い")

    if len(parts) == 1:
        shutil.move(str(parts[0]), str(dest))
    else:
        lst = WORK / f"{piece.name}.txt"
        lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts),
                       encoding="utf-8")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0",
                        "-i", str(lst), "-c", "copy", str(dest), "-y"], check=True)
        for p in parts:
            p.unlink(missing_ok=True)

    return dest, made


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true", help="尺の見積もりだけ出す")
    args = ap.parse_args()

    WORK.mkdir(parents=True, exist_ok=True)

    print(f"{'場面':<18}{'素材':>8}{'完成':>8}   方針")
    print("-" * 78)

    rows, total_src, total_out = [], 0.0, 0.0
    for piece in PLAN:
        src = CUTS / piece.source
        if not src.exists():
            print(f"  ★ 素材が無い: {piece.source}")
            continue
        raw = ARCH_SECONDS if src.suffix.lower() == ".png" else duration(src)

        est = sum(
            max(0.0, resolve(s.end, raw) - resolve(s.start, raw)) / s.speed
            for s in piece.segments
        )
        mark = " ★" if piece.protect else "  "
        print(f"{piece.name:<18}{raw:7.1f}s{est:7.1f}s{mark} {piece.segments[0].note}")
        for s in piece.segments[1:]:
            print(f"{'':<18}{'':>8}{'':>8}   {s.note}")
        rows.append((piece, est))
        total_src += raw
        total_out += est

    print("-" * 78)
    print(f"{'合計':<18}{total_src:7.1f}s{total_out:7.1f}s"
          f"   = {int(total_out // 60)}分{int(total_out % 60):02d}秒")
    diff = total_out - 240
    print(f"{'目標 4分00秒との差':<18}{'':>8}{diff:+7.1f}s")
    print("★ は詰めてはいけない場面")

    if args.plan:
        return 0

    print("\n組み立て中…")
    made: list[tuple[Path, float]] = []
    for piece, _ in rows:
        dest, secs = build_piece(piece)
        print(f"  {piece.name:<18}{secs:6.1f}s")
        made.append((dest, secs))

    lst = WORK / "all.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p, _ in made),
                   encoding="utf-8")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(OUT), "-y"], check=True)

    final = duration(OUT)
    print(f"\n{OUT}")
    print(f"  {final:.1f} 秒 = {int(final // 60)}分{int(final % 60):02d}秒 / "
          f"{OUT.stat().st_size // 1024 // 1024} MB")
    if final > 245:
        print("  ★ 4分を超えている。PLAN の speed を上げて詰めること")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
