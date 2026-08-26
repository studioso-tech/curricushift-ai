"""撮った素材とナレーションを1本の動画に組み立てる。

**音声が主、映像が従。**

    映像に合わせて原稿を削ると、伝えたいことが先に削れる。
    ナレーションの長さを測り、映像をその長さに合わせる。
    待ち時間の早送りは自由に効くので、ずれは映像側で吸収できる。

    各場面は「動かせない区間」と「伸縮する区間」に分けてある。
    伸縮区間の速さは、**その場面の音声の長さから逆算**する。
    台本の秒数を手で書くと、撮り直すたびに全部ずれる。

詰めてよい場所と、詰めてはいけない場所:

    待っている時間      早送りしてよい。待ちは中身ではない
    静止している時間    切ってよい。同じ絵が続くだけ
    **変異の瞬間**      触らない。ここが主張そのもの
    **語彙の橋**        触らない。第3層が目に見える唯一の場所

場面1と2を1つにした理由:
    別々に撮ったが、カット1の全編とカット2の冒頭が**同じ画面**だった。
    どちらも「まだ地図が無い」状態で、犬と挨拶文が出ているだけ。
    通しで見ると同じ絵が30秒続く。カット1を落とし、カット2に場面1の
    ナレーションを乗せる。失われる画は無い。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\assemble_demo.py            # 組み立てる
    .\\.venv\\Scripts\\python.exe scripts\\assemble_demo.py --plan     # 尺だけ確認
    .\\.venv\\Scripts\\python.exe scripts\\assemble_demo.py --silent   # 音声なしで作る
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import wave
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CUTS = ROOT / "media/demo_takes/cuts_final"
NARR = ROOT / "media/demo_takes/narration"
WORK = ROOT / "media/demo_takes/_assemble"
OUT = ROOT / "media/demo_takes/wayfinder_demo_en.mp4"

# YouTube 用の 16:9 版。収録は 1440x900（16:10）なので、そのまま上げると
# 黒帯が自動で付く。帯を**画面と同じ色**にして、意図した余白に見せる。
# 中身は縮めない。文字が読めなくなるほうが損。
OUT_169 = ROOT / "media/demo_takes/wayfinder_demo_en_1080p.mp4"
PAD_COLOR = "0x14171a"      # app/static/style.css の --bg と同じ

# ナレーションの再生速度。決めているのは scripts/make_narration.py 側。
# 話速は音声の話なので、そちらに持たせて、ここは合わせるだけにする。
# 二箇所に数字を置くと、片方だけ直して食い違う。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_narration import PLAYBACK_TEMPO as NARRATION_TEMPO  # noqa: E402



@dataclass
class Segment:
    """素材から切り出す一区間。

    start / end は素材の中の秒。負の数は末尾からの位置。
    素材は撮り直すたびに尺が変わるので、「最後の6秒（＝語彙の橋）」のように
    **中身に紐づけた指定**でないと持たない。

    speed が None のとき、その区間は「伸縮する区間」になる。
    場面全体が音声の長さに収まるよう、速さを逆算する。
    """

    start: float = 0.0
    end: float | None = None
    speed: float | None = 1.0
    note: str = ""


@dataclass
class Piece:
    """完成尺での1場面。"""

    name: str
    source: str                         # 素材のファイル名。画像なら .png
    # 対応する台本の場面番号。1つの映像に複数の場面の語りが乗ることがある。
    # 場面1と2は同じ画面の上で語られるので、1つの映像に2つ載せる。
    narration: tuple[int, ...] = ()
    segments: list[Segment] = field(default_factory=list)
    fixed_seconds: float | None = None  # 音声が無い場面の尺
    # 静止画を複数枚めくる場合の、2枚目以降と配分比。
    #
    # 場面8は構成図1枚を45秒映していたが、それだけでは「図を描いた」以上の
    # ことを示せない。実際に Google Cloud で動いている画面を続けて出す。
    # 構成図には読む時間が要るので、比率で長めに割り当てる。
    stills: list[str] = field(default_factory=list)
    still_weights: list[float] = field(default_factory=list)


PLAN: list[Piece] = [
    # 冒頭に「場面5の見せ場を3秒だけ先出しする」案を入れていたが、外した。
    #
    # 意図は、静止した開始画面から始めずに動きで掴むこと。しかし通しで見ると、
    # **本編がまだ何も説明していないうちに結論の画が出る**。何が起きたのか
    # 分からないまま次へ行くので、掴みにならず、単に頭に別の絵が挟まる。
    #
    # 開始画面の静けさは、場面1の語り（「計画は変わらない」）と合っている。
    # そこから始めてよい。
    # 場面1と2。カット1は落とし、ここが冒頭になる。
    Piece("01_02_open_ingest", "cut_02_ingest.mp4", (1, 2),
          segments=[
              Segment(0, 13, 1.0, "開始画面〜資料を渡すところ"),
              Segment(13, -6, None, "読み込みの待ち。ここで尺を吸収する"),
              Segment(-6, None, 1.0, "**語彙の橋。触らない**"),
          ]),

    Piece("03_build", "cut_03_build.mp4", (3,),
          segments=[
              # 音声が 22 秒に対し素材は 43 秒。守る区間を広く取ると、
              # 残りが 4 倍を超えて何をしているか読めなくなる。
              # ここは「答えて、地図ができる」だけなので、頭と尻を短くする。
              Segment(0, 4, 1.0, "橋が残っている間"),
              Segment(4, -7, None, "逆質問への回答。ここで吸収"),
              Segment(-7, None, 1.0, "地図が描かれる瞬間は等速"),
          ]),

    Piece("04_speech", "cut_04_mutation_speech.mp4", (4,),
          segments=[
              Segment(0, -9, None, "入力するところ"),
              Segment(-9, None, 1.0, "**発話による変異。触らない**"),
          ]),

    Piece("05_quiz", "cut_05_mutation_quiz.mp4", (5,),
          segments=[
              Segment(0, -10, None, "問題・解答・採点。ここで吸収"),
              Segment(-10, None, 1.0, "**答案による変異。触らない**"),
          ]),

    Piece("06_forgetting", "cut_06_mutation_forgetting.mp4", (6,),
          segments=[
              Segment(0, -12, None, "カードを忘れるまで"),
              Segment(-12, None, 1.0, "**忘却による再浮上。触らない**"),
          ]),

    Piece("07_multimodal", "cut_07_multimodal.mp4", (7,),
          segments=[Segment(0, None, None, "1枚あたりの長さで調整")]),

    # 構成図のあと、実際に動いている Google Cloud の画面を続けて出す。
    # 「図の通りに作った」ではなく「図の通りに動いている」を示すため。
    # ナレーションは Cloud Run → Firestore の順に触れるので、画面もその順で並べる。
    Piece("08_architecture", "cut_08_architecture.png", (8,),
          segments=[Segment(0, None, 1.0, "静止画。音声の長さぶん映す")],
          stills=[
              "../gcp_shots/gcp_1_cloudrun_revisions.png",
              "../gcp_shots/gcp_2_cloudrun_logs.png",
              "../gcp_shots/gcp_3_firestore_nodes.png",
              "../gcp_shots/gcp_4_firestore_vocabulary.png",
          ],
          # 構成図は情報量が多く読む時間が要る。実画面は一目で伝わるので短くてよい。
          still_weights=[2.6, 1.0, 1.0, 1.0, 1.0]),

    Piece("09_closing", "cut_09_closing.mp4", (9,),
          segments=[Segment(0, None, None, "最終形の地図。動きが無いので伸ばせる")]),
]


# --- 計測 -------------------------------------------------------------------

def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def narration_path(num: int) -> Path:
    return NARR / f"{num:02d}.wav"


def narration_seconds(nums) -> float:
    """速度調整**後**の合計の長さ。映像を合わせる先はこちら。"""
    total = 0.0
    for num in nums:
        p = narration_path(num)
        if not p.exists():
            continue
        with wave.open(str(p), "rb") as f:
            total += f.getnframes() / f.getframerate() / NARRATION_TEMPO
    return total


# 収録の頭に入る「まだ描かれていない」区間を切るための判定。
#
# 実測（cut_02）: ブラウザの空白ページ 235 → 暗いが中身なし 38.5 → 描画後 48.0。
# 中身が無い区間も**明るさは安定している**ので、安定しただけでは判定できない。
# 中身が描かれると明るくなるので、**最終的な明るさに達した時刻**を使う。
BLANK_PAGE_Y = 150.0        # これより明るければ、まだ空白ページ
READY_TOLERANCE = 1.5       # 最終的な明るさとの許容差
READY_SEARCH_SECONDS = 6.0  # この間に描き終わらない収録は想定しない


def _brightness_series(src: Path, seconds: float):
    """先頭 seconds 秒の明るさを [(時刻, 明るさ), …] で返す。"""
    out = subprocess.run(
        ["ffmpeg", "-v", "info", "-i", str(src), "-t", str(seconds),
         "-vf", "fps=5,signalstats,metadata=print:key=lavfi.signalstats.YAVG",
         "-f", "null", "-"],
        capture_output=True, text=True)
    series, t = [], 0.0
    for line in (out.stderr or "").splitlines():
        if "pts_time:" in line:
            try:
                t = float(line.split("pts_time:")[1].split()[0])
            except (IndexError, ValueError):
                pass
        elif "YAVG=" in line:
            try:
                series.append((t, float(line.split("YAVG=")[1].strip())))
            except (IndexError, ValueError):
                pass
    return series


def first_ready(src: Path) -> float:
    """画面が描き終わった最初の時刻を探す。

    収録は**ページを開いた瞬間から**始まるので、頭に空白ページが入る。
    そこにナレーションが乗ると、語り出しが空白の上で始まる（実際にそうなった）。

    秒数を手で書くと撮り直すたびにずれるので、明るさから当てる。
    **空白ページで始まっていない収録には触らない。**判定を外して切りすぎるより、
    切らないほうが安全。
    """
    series = _brightness_series(src, READY_SEARCH_SECONDS)
    if not series or series[0][1] <= BLANK_PAGE_Y:
        return 0.0                      # 最初から描かれている

    settled = series[-1][1]             # 描き終わったあとの明るさ

    # **空白ページを先に抜ける。**白い空白は最終値より明るいので、
    # 素朴に「最終値に達した最初の時刻」を探すと 0 秒目で当たってしまう。
    for t, y in series:
        if y > BLANK_PAGE_Y:
            continue
        if y >= settled - READY_TOLERANCE:
            return round(t, 2)
    return 0.0

def resolve(t: float | None, total: float) -> float:
    if t is None:
        return total
    return total + t if t < 0 else t


def target_of(piece: Piece) -> float:
    if piece.fixed_seconds is not None:
        return piece.fixed_seconds
    return narration_seconds(piece.narration)


def head_offset(src: Path) -> float:
    """この素材で捨てるべき先頭。一度測ったら覚えておく。"""
    if src not in _HEAD_CACHE:
        _HEAD_CACHE[src] = first_ready(src)
    return _HEAD_CACHE[src]


_HEAD_CACHE: dict[Path, float] = {}


def flex_speed(piece: Piece, raw: float, head: float = 0.0):
    """伸縮区間の速さを、音声の長さから逆算する。

    Returns:
        (伸縮区間の速さ, [(区間, 開始, 終了), …])
    """
    spans = []
    fixed = 0.0
    flex_raw = 0.0
    for seg in piece.segments:
        a, b = resolve(seg.start, raw), resolve(seg.end, raw)
        # 先頭からの指定は、描き終わった時点を 0 とみなす。
        # 末尾からの指定（負の数）は動かさない。中身に紐づいているため。
        if seg.start is not None and seg.start >= 0:
            a += head
        if seg.end is not None and seg.end >= 0:
            b += head
        if b - a <= 0.05:
            continue
        spans.append((seg, a, b))
        if seg.speed is None:
            flex_raw += b - a
        else:
            fixed += (b - a) / seg.speed

    target = target_of(piece)
    if flex_raw <= 0 or target <= 0:
        return 1.0, spans

    room = target - fixed
    if room <= 0.4:
        # 動かせない区間だけで音声より長い。原稿か素材を見直す合図。
        print(f"  ★ {piece.name}: 触れない区間だけで {fixed:.1f} 秒あり、"
              f"音声 {target:.1f} 秒に収まらない")
        return 8.0, spans
    return max(0.25, flex_raw / room), spans


# --- 組み立て ---------------------------------------------------------------

def build_piece(piece: Piece):
    src = CUTS / piece.source
    if not src.exists():
        raise SystemExit(f"素材が無い: {src}")

    dest = WORK / f"{piece.name}.mp4"
    target = target_of(piece)

    # 静止画は、音声の長さぶんの動画にする。
    if src.suffix.lower() == ".png":
        secs = max(2.0, target)
        images = [src] + [(CUTS / s).resolve() for s in piece.stills]
        missing = [p for p in images if not p.exists()]
        if missing:
            raise SystemExit(f"静止画が無い: {[str(p) for p in missing]}")

        weights = piece.still_weights or [1.0] * len(images)
        if len(weights) != len(images):
            raise SystemExit(
                f"{piece.name}: 静止画 {len(images)} 枚に対し配分が {len(weights)} 個")
        unit = secs / sum(weights)

        parts = []
        for i, (img, w) in enumerate(zip(images, weights)):
            part = WORK / f"{piece.name}_still{i}.mp4"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-loop", "1", "-i", str(img),
                 "-t", f"{unit * w:.2f}",
                 "-vf", "scale=1440:900:force_original_aspect_ratio=decrease,"
                        "pad=1440:900:(ow-iw)/2:(oh-ih)/2:color=black,fps=25",
                 "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "20",
                 str(part), "-y"], check=True)
            parts.append(part)

        if len(parts) == 1:
            parts[0].replace(dest)
            return dest, secs

        listing = WORK / f"{piece.name}_stills.txt"
        listing.write_text(
            "".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0",
             "-i", str(listing), "-c", "copy", str(dest), "-y"], check=True)
        return dest, secs

    raw = duration(src)
    head = head_offset(src)
    speed, spans = flex_speed(piece, raw, head)

    parts = []
    for i, (seg, a, b) in enumerate(spans):
        sp = speed if seg.speed is None else seg.speed
        part = WORK / f"{piece.name}_{i}.mp4"
        # 切り出しも速度もフィルタ内で行う。
        #
        # -ss / -to で切ってから setpts で遅くすると、-to が**出力側の時刻**と
        # 解釈されて、遅くしたぶんが切り戻される。締めの場面を 8.4 秒から
        # 18 秒へ伸ばしたつもりが 8.4 秒のままだった（実測）。
        # trim を filter に入れれば、この曖昧さが消える。
        vf = f"trim=start={a:.3f}:end={b:.3f},setpts=(PTS-STARTPTS)/{sp:.4f}"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(src), "-vf", vf,
             "-an", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
             "-r", "25", str(part), "-y"], check=True)
        parts.append(part)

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

    return dest, duration(dest)


def build_narration(made):
    """場面ごとの音声を、映像の位置に合わせて1本にする。

    足りない分は無音で埋める。**音声を伸ばして合わせない。**
    伸ばすと話速が場面ごとに変わり、聴いていて落ち着かない。
    """
    have = [n for p, _ in made for n in p.narration if narration_path(n).exists()]
    if not have:
        print("  ナレーションが無いので無音のままにする")
        return None

    parts = []
    for i, (piece, secs) in enumerate(made):
        part = WORK / f"aud_{i:02d}.wav"
        srcs = [narration_path(n) for n in piece.narration if narration_path(n).exists()]

        if not srcs:
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi",
                 "-i", "anullsrc=r=24000:cl=mono", "-t", f"{secs:.2f}",
                 str(part), "-y"], check=True)
            parts.append(part)
            continue

        # 1つの映像に複数の場面の語りが乗る場合は、先につないでから速度を変える。
        # 場面ごとに速度を変えると、同じ画面の上で話速が変わって落ち着かない。
        if len(srcs) == 1:
            joined = srcs[0]
        else:
            jl = WORK / f"aud_{i:02d}_src.txt"
            jl.write_text("".join("file '" + q.as_posix() + "'\n" for q in srcs),
                          encoding="utf-8")
            joined = WORK / f"aud_{i:02d}_src.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0",
                            "-i", str(jl), "-c", "copy", str(joined), "-y"], check=True)

        subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(joined),
             "-filter:a", f"atempo={NARRATION_TEMPO},apad",
             "-t", f"{secs:.2f}", "-ar", "24000", "-ac", "1",
             str(part), "-y"], check=True)
        parts.append(part)

    lst = WORK / "audio.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    out = WORK / "narration.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(out), "-y"], check=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true", help="尺の見積もりだけ出す")
    ap.add_argument("--silent", action="store_true", help="ナレーションを乗せない")
    args = ap.parse_args()

    WORK.mkdir(parents=True, exist_ok=True)

    print(f"{'場面':<20}{'素材':>8}{'音声':>8}{'完成':>8}   伸縮")
    print("-" * 74)

    plan_rows, total_out = [], 0.0
    for piece in PLAN:
        src = CUTS / piece.source
        if not src.exists():
            print(f"  ★ 素材が無い: {piece.source}")
            continue
        target = target_of(piece)
        if src.suffix.lower() == ".png":
            raw, est, sp = 0.0, max(2.0, target), 1.0
        else:
            raw = duration(src)
            sp, spans = flex_speed(piece, raw, head_offset(src))
            est = sum((b - a) / (sp if s.speed is None else s.speed) for s, a, b in spans)
        rate = "-" if abs(sp - 1.0) < 0.01 else f"{sp:.2f} 倍"
        print(f"{piece.name:<20}{raw:7.1f}s{target:7.1f}s{est:7.1f}s   {rate}")
        plan_rows.append((piece, est))
        total_out += est

    print("-" * 74)
    print(f"{'合計':<20}{'':>8}{'':>8}{total_out:7.1f}s   "
          f"= {int(total_out // 60)}分{int(total_out % 60):02d}秒")

    if args.plan:
        return 0

    print("\n組み立て中…")
    made, files = [], []
    for piece, _ in plan_rows:
        dest, secs = build_piece(piece)
        print(f"  {piece.name:<20}{secs:6.1f}s")
        made.append((piece, secs))
        files.append(dest)

    lst = WORK / "video.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in files), encoding="utf-8")
    silent = WORK / "video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(silent), "-y"], check=True)

    if args.silent:
        shutil.copy(str(silent), str(OUT))
    else:
        print("\nナレーションを乗せる…")
        audio = build_narration(made)
        if audio is None:
            shutil.copy(str(silent), str(OUT))
        else:
            subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(silent), "-i", str(audio),
                 "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                 "-shortest", str(OUT), "-y"], check=True)

    final = duration(OUT)
    size = OUT.stat().st_size // 1024 // 1024
    print(f"\n{OUT}")
    print(f"  {final:.1f} 秒 = {int(final // 60)}分{int(final % 60):02d}秒 / {size} MB")

    # YouTube 用の 16:9 版。1920x1080 に収め、余白は画面と同じ色で埋める。
    print("\n16:9 版を書き出す…")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(OUT),
         "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,"
                f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color={PAD_COLOR}",
         "-c:v", "libx264", "-crf", "19", "-preset", "slow", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", str(OUT_169), "-y"], check=True)
    print(f"{OUT_169}")
    print(f"  {duration(OUT_169):.1f} 秒 / "
          f"{OUT_169.stat().st_size // 1024 // 1024} MB / 1920x1080")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
