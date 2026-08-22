"""先生役の表情を、先に作り置きする。

なぜ作り置きか:
    学習中に都度生成してはいけない。動画は1本 $0.90 で約66秒、画像でも
    数秒かかる。答えるたびに待たされるなら、支援ではなく邪魔である。

    表情は数が知れている。**一度だけ作って、実行時は差し替えるだけ**にする。
    待ち時間ゼロ、追加費用ゼロ。ホームページで実績のあるやり方。

なぜ元の絵を渡すか:
    文章だけで指示すると、毛の色も眼鏡も白衣も少しずつ変わる。
    別の犬が出てきては、同じ先生に見えない。元の絵を渡して
    **同じ個体のまま姿勢だけ変える**よう指示する。

何に使うか:
    採点の結果に結びつける。得点ではなく「どの要点を押さえたか」に。
    根拠のない賞賛は、学習者に「これで通じた」と誤って学ばせる。
    喜ぶときは押さえた要点を、示すときは落とした要点を添える。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\make_mascot_poses.py
    .\\.venv\\Scripts\\python.exe scripts\\make_mascot_poses.py --only cheer
    .\\.venv\\Scripts\\python.exe scripts\\make_mascot_poses.py --force
"""

from __future__ import annotations

import argparse
import io
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import local_tls  # noqa: E402

local_tls.apply()

from google.genai import types  # noqa: E402

from app import retry  # noqa: E402
from app.tools.visual import IMAGE_MODEL, _image_client  # noqa: E402

SOURCE = ROOT / "app/static/mascot.png"
OUT_DIR = ROOT / "app/static/mascot"

# 抜くための背景色。キャラクターに使われていない色を選ぶ。
# 「透明にして」と頼むと、モデルは**市松模様を絵として描いてくる**。
# 透過チャンネルは付かず、灰色の格子が焼き込まれた画像が返る（実測）。
# 単色で出させて、こちらで抜くほうが確実。
CHROMA = (255, 0, 255)          # マゼンタ。白衣にも毛にも眼鏡にも無い色
CHROMA_TOLERANCE = 60           # これ以内の差はすべて背景とみなす

# 元の絵と揃えるための土台。ここを揺らすと別の犬になる。
BASE = (
    "Edit the attached illustration. Keep the SAME character exactly: the same "
    "cream-white Shih Tzu, the same round glasses, the same white lab coat, the "
    "same art style, the same line weight, the same colours. Full body, facing "
    "the viewer. Fill the ENTIRE background with flat solid pure magenta "
    "(#FF00FF) — a single uniform colour, no gradient, no checkerboard, no "
    "shadow on the background. Do not add text, speech bubbles, props, or "
    "background elements. Change ONLY the pose and expression:"
)

# 表情は「学習者の状態」に対応させる。飾りではなく、状態の表示である。
POSES: dict[str, str] = {
    # 要点を全部押さえた。素直に喜ぶ。
    "cheer": "standing upright with both front paws raised in celebration, "
             "eyes bright and happy, mouth open in a delighted smile, tail up",

    # 半分押さえた。「ここは取れている」を伝える。褒めすぎない。
    "nod": "nodding with a small approving smile, one front paw giving a gentle "
           "thumbs-up gesture, eyes calm and warm, standing relaxed",

    # 落とした。責めない。一緒に見る姿勢。
    "point": "holding an open book forward with both paws and looking at the "
             "viewer with a patient, encouraging expression, slightly leaning in "
             "as if about to explain something together",

    # 続けて押さえている。少し得意げ。
    "proud": "standing tall with chest out and front paws on hips, wearing a "
             "slightly smug confident grin, eyes half-closed with satisfaction",

    # 久しぶりに戻ってきた。出迎える。
    "welcome": "waving one front paw in greeting with a warm welcoming smile, "
               "head tilted slightly, the other paw holding a closed book",

    # 考えている・待っている。生成待ちのあいだの居場所。
    "think": "sitting down with one paw resting against the chin in a thoughtful "
             "pose, looking slightly upward, calm and patient expression",
}


def make(name: str, instruction: str, *, force: bool) -> bool:
    """1枚作る。既にあれば作らない。

    Returns:
        新しく作ったら True、既にあってやめたら False。
    """
    out = OUT_DIR / f"{name}.png"
    if out.exists() and not force:
        print(f"  {name}: 既にある（--force で作り直し）")
        return False

    started = time.time()
    # 枠不足（429）で落ちる。6枚続けて作るとほぼ当たるので、待って繰り返す。
    response = retry.generate(
        _image_client(), what=f"表情「{name}」",
        model=IMAGE_MODEL,
        contents=[
            types.Part.from_bytes(data=SOURCE.read_bytes(), mime_type="image/png"),
            f"{BASE} {instruction}.",
        ],
        config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]),
    )
    part = next(
        (p for p in response.candidates[0].content.parts
         if getattr(p, "inline_data", None)),
        None,
    )
    if part is None:
        print(f"  ★ {name}: 画像が返らなかった")
        return False

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kept = _cut_background(part.inline_data.data, out)
    print(f"  {name}: {out.stat().st_size // 1024} KB  "
          f"残った絵 {kept:.0f}%  {time.time() - started:.1f} 秒")
    return True


def _cut_background(data: bytes, out: Path) -> float:
    """単色の背景を抜いて、透過 PNG にする。

    素朴に「背景色に近い画素を透明にする」だけでは足りない。輪郭は
    背景と混ざった中間色になっていて、そこは残るため、暗い画面の上で
    **マゼンタの縁取り**が出る（実測で出た）。

    そこで、透明にした範囲を1画素ぶん外へ広げてから境界をぼかす。
    絵がわずかに痩せるが、色の残りかすが出るより見た目は良い。

    Returns:
        透けずに残った画素の割合（%）。極端に低ければ抜きすぎを疑う。
    """
    from PIL import Image, ImageFilter

    im = Image.open(io.BytesIO(data)).convert("RGBA")
    r, g, b, _ = im.split()

    # 背景色との隔たり。チャンネルごとの差の最大を使う。
    # マゼンタなら「赤が高い・緑が低い・青が高い」ほど背景に近い。
    diff = ImageChops_max(
        ImageChops_absdiff(r, CHROMA[0]),
        ImageChops_absdiff(g, CHROMA[1]),
        ImageChops_absdiff(b, CHROMA[2]),
    )

    # 隔たりが小さいところを透明に。0/255 の二値にしてから広げる。
    alpha = diff.point(lambda v: 255 if v > CHROMA_TOLERANCE else 0)

    # 透明の範囲を外へ1画素広げる（＝絵を1画素削る）。
    # 混色でできた縁を、色ごと落とす。
    alpha = alpha.filter(ImageFilter.MinFilter(3))
    # 段差を残すと輪郭がギザギザになるので、わずかにぼかす。
    alpha = alpha.filter(ImageFilter.GaussianBlur(0.7))

    im.putalpha(alpha)
    im.save(out)

    hist = alpha.histogram()
    kept = sum(hist[128:])
    return kept / (im.size[0] * im.size[1]) * 100


def ImageChops_absdiff(band, value: int):
    """1チャンネルと定数の差の絶対値。"""
    return band.point(lambda v, c=value: abs(v - c))


def ImageChops_max(a, b, c):
    """3枚のうち各画素で最大のものを取る。"""
    from PIL import ImageChops

    return ImageChops.lighter(ImageChops.lighter(a, b), c)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=sorted(POSES))
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if not SOURCE.exists():
        print(f"★ 元の絵が無い: {SOURCE}")
        return 1

    names = [args.only] if args.only else list(POSES)
    print(f"表情を作る（{len(names)} 枚・1枚 $0.02 程度）")
    made = 0
    for n in names:
        try:
            made += make(n, POSES[n], force=args.force)
        except Exception as exc:
            # 1枚失敗しても残りは作る。全部作り直すのは無駄。
            print(f"  ★ {n}: {exc}")
        # 連続で叩くと枠に当たる。1枚ごとに少し空ける。
        time.sleep(6)
    print(f"新規 {made} 枚 / 保存先 {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
