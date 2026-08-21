"""デモ動画（英語版）用の「散らかった資料」を生成する。

日本語版 make_fixtures.py の英語対応。生成先は samples/en/ 配下で、
日本語版はそのまま残す。収録言語で差し替えるだけにするため。

翻訳ではなく作り直しである理由:
    このデモの肝は「学習者自身の言葉」と「教科書の言葉」が同じ現象を
    別語彙で指していることを、エージェントが見つけられるかにある。
    日本語をそのまま訳すと、この語彙のずれが薄れてしまう。

    そこで英語でも意図的にずらしてある。例:

        ノート側（学習者の言葉）  "when the sizzle turns to crackling, kill the heat"
        目次側（教科書の言葉）    "Water evaporation and the temperature plateau"

    どちらも「水分が飛び切ったこと」を指しているが、語としては全く重ならない。
    キーワード検索では結びつかず、意味で読まないと対応が取れない。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\make_fixtures_en.py
"""

from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples" / "en"

# 手書き風の細字。英語なので CJK フォントは要らない。
FONT_HANDWRITE = r"C:\Windows\Fonts\segoesc.ttf"    # Segoe Script
FONT_FALLBACK = r"C:\Windows\Fonts\calibri.ttf"


def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in (FONT_HANDWRITE, FONT_FALLBACK):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


# ---------------------------------------------------------------------------
# 1. 手書きのレシピノート（写真を模した画像）
# ---------------------------------------------------------------------------

NOTE_PAGES = [
    (
        "note_01_stirfry.png",
        [
            "Sep 14   stir-fry",
            "",
            "- high heat. pan must be properly preheated",
            "- when the sound changes, kill the heat",
            "  (sizzling -> crackling)",
            "- if water pools, it's ruined. no way back",
            "",
            "* timing is pure feel. can't explain it",
        ],
    ),
    (
        "note_02_mayo.png",
        [
            "Mar 2   homemade mayo",
            "",
            "- oil slowly at first, faster later",
            "- if it splits, add another yolk to save it",
            "  -> no idea why that brings it back",
            "",
            "- seems to split more on cold days",
        ],
    ),
    (
        "note_03_steak.png",
        [
            "Nov 8   steak",
            "",
            "- out of the fridge 30 min before",
            "- flip the moment the surface colour turns",
            "- judge doneness by how it pushes back",
            "  soft -> rare",
            "  springy -> medium",
            "",
            "* never used a thermometer",
        ],
    ),
]


def make_note_image(filename: str, lines: list[str]) -> Path:
    """手書きノートを撮影した写真を模した画像。

    行ごとに傾き・位置ずれ・濃淡を与える。OCR が完璧に通らない状態を作るのが目的で、
    きれいなテキスト画像では「多様な資料を読める」ことの検証にならない。
    """
    rng = random.Random(hash(filename) & 0xFFFF)
    W, H = 900, 1200

    img = Image.new("RGB", (W, H), (246, 243, 233))   # わずかにクリーム＝紙の地色
    draw = ImageDraw.Draw(img)
    for y in range(150, H - 80, 58):
        draw.line([(70, y), (W - 70, y)], fill=(214, 220, 228), width=2)

    font = _font(33)
    y = 120
    for line in lines:
        if not line:
            y += 58
            continue
        layer = Image.new("RGBA", (W, 70), (0, 0, 0, 0))
        ldraw = ImageDraw.Draw(layer)
        ink = (38 + rng.randint(-8, 8), 42 + rng.randint(-8, 8), 60 + rng.randint(-8, 8))
        ldraw.text((88 + rng.randint(-4, 4), 8), line, font=font, fill=ink)
        layer = layer.rotate(rng.uniform(-0.7, 0.7), resample=Image.BICUBIC, expand=False)
        img.paste(layer, (0, y), layer)
        y += 58

    # 撮影時の陰り
    shade = Image.new("L", (W, H), 0)
    sdraw = ImageDraw.Draw(shade)
    for i in range(H):
        sdraw.line([(0, i), (W, i)], fill=int(18 * i / H))
    img = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), img, shade.point(lambda v: v // 2))

    out = SAMPLES / "notes" / filename
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=88)
    return out


# ---------------------------------------------------------------------------
# 2. 調理科学の本の目次（PDF）
# ---------------------------------------------------------------------------
#
# ノート側とは語彙を重ねない。同じ現象を、学術側の言葉だけで書く。

BOOK_TOC = [
    ("Chapter 1   Heat and Food: the basics", []),
    ("", ["1.1  Conduction, convection, radiation",
          "1.2  Water evaporation and the temperature plateau",
          "1.3  Specific heat and thermal mass"]),
    ("Chapter 2   Proteins", []),
    ("", ["2.1  Denaturation temperatures of proteins",
          "2.2  Contraction ranges of myosin and actin",
          "2.3  Changes in water-holding capacity on heating",
          "2.4  Conditions under which denaturation becomes irreversible"]),
    ("Chapter 3   Emulsions", []),
    ("", ["3.1  Lecithin as a surfactant",
          "3.2  Interfacial tension and droplet size",
          "3.3  Mechanisms of emulsion breakdown and recovery",
          "3.4  Why temperature affects stability"]),
    ("Chapter 4   Applying the science in teaching", []),
    ("", ["4.1  Translating tacit skill into language",
          "4.2  Explaining causes rather than steps",
          "4.3  Designing demonstrations that show the mechanism"]),
]


def make_toc_pdf() -> Path:
    out = SAMPLES / "books" / "cooking_science_toc.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)

    c = canvas.Canvas(str(out), pagesize=A4)
    width, height = A4

    c.setFont("Helvetica-Bold", 17)
    c.drawString(58, height - 78, "The Science of Cooking")
    c.setFont("Helvetica", 11)
    c.drawString(58, height - 100, "A practical guide for instructors  —  Table of Contents")

    y = height - 150
    for heading, items in BOOK_TOC:
        if heading:
            c.setFont("Helvetica-Bold", 12.5)
            c.drawString(58, y, heading)
            y -= 22
        for item in items:
            c.setFont("Helvetica", 11)
            c.drawString(82, y, item)
            y -= 18
        y -= 6
        if y < 90:
            c.showPage()
            y = height - 90
    c.save()
    return out


# ---------------------------------------------------------------------------
# 3. ブックマークしただけの記事（Markdown）
# ---------------------------------------------------------------------------

ARTICLE = """\
# Why sous-vide is so hard to get wrong

Title: Why sous-vide is so hard to get wrong
Source: (bookmarked, not yet read)

When we heat meat, two separate things happen at once. Proteins set as they
denature, and water is squeezed out as the meat loses its ability to hold it.

These two do not happen at the same temperature. Denaturation begins in the low
fifties Celsius, while the sharp loss of water-holding capacity comes a little
higher. Cooking over high heat rushes through both ranges at once, so the moment
"it is cooked" and the moment "it starts to dry out" are compressed into a few
seconds. What experienced cooks call feel is, in truth, the learned ability to
catch that narrow window.

Sous-vide is hard to get wrong because it stretches that window along the time
axis. Holding a steady temperature keeps the meat in a state where denaturation
proceeds but water loss does not.

So sous-vide is not really a new technique. It is the same window an expert
catches by feel, widened until anyone can work inside it.
"""

FAILURE_MEMO = """\
Failure log (added to as I go)

Jul 3   chicken breast - dry. I know I overcooked it. But where should I have stopped?
Jul 19  same again. Turned the heat down and it came out underdone. Can't find the middle.
Aug 2   mayo split. Cold day. Fixed it with another yolk but I don't know why, so I can't repeat it.
Aug 21  stir-fry went watery. Not enough heat? Cold pan? Can't tell the two apart.
Sep 14  steak - judged by springiness, still red inside. Thickness must change it.
Oct 5   in class I could only say "you kind of just know". The students didn't get it.
"""


def main() -> int:
    made: list[Path] = []
    for name, lines in NOTE_PAGES:
        made.append(make_note_image(name, lines))
    made.append(make_toc_pdf())

    art = SAMPLES / "articles" / "low_temp_cooking.md"
    art.parent.mkdir(parents=True, exist_ok=True)
    art.write_text(ARTICLE, encoding="utf-8")
    made.append(art)

    memo = SAMPLES / "notes" / "failure_memo.txt"
    memo.write_text(FAILURE_MEMO, encoding="utf-8")
    made.append(memo)

    print("英語版の資料を生成しました（音声は make_audio_memo_en.py）:")
    for p in made:
        print("  %-46s %6d bytes" % (p.relative_to(ROOT), p.stat().st_size))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
