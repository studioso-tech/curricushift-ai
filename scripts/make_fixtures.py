"""デモ・テスト用の「散らかった資料」を生成する。

シナリオ2（料理の暗黙知の体系化）を題材に、意図的に形式のバラバラな資料を作る。

検証の核:
    手書きノート側の感覚的記述（「音が変わったら火を止める」）と、
    書籍目次側の科学用語（「タンパク質の変性温度」）は同じ現象を指しているが、
    語彙が全く違うため単純なキーワード検索では結びつかない。
    ingest_multimodal がこの対応関係を発見できるかどうかが Phase 2 の合格条件。

生成物は samples/ 配下。実行:
    .\.venv\Scripts\python.exe scripts\make_fixtures.py
"""

from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"

FONT_HANDWRITE = r"C:\Windows\Fonts\YuGothL.ttc"   # 細字＝手書きメモ風
FONT_PLAIN = r"C:\Windows\Fonts\meiryo.ttc"


# ---------------------------------------------------------------------------
# 1. 手書きレシピノートの写真（画像）
# ---------------------------------------------------------------------------

NOTE_PAGES = [
    (
        "note_01_stirfry.png",
        [
            "9/14  野菜炒め",
            "",
            "・強火。鍋はしっかり予熱",
            "・音が変わったら火を止める",
            "  （ジュージュー → パチパチ）",
            "・水が出たら失敗。戻せない",
            "",
            "※タイミングは感覚。人に説明できない",
        ],
    ),
    (
        "note_02_mayo.png",
        [
            "3/2  自家製マヨネーズ",
            "",
            "・油は最初ゆっくり、途中から早く",
            "・分離したら卵黄を足して立て直す",
            "  → なぜ戻るのか分からない",
            "",
            "・寒い日は分離しやすい気がする",
        ],
    ),
    (
        "note_03_steak.png",
        [
            "11/8  ステーキ",
            "",
            "・肉は冷蔵庫から出して30分",
            "・表面の色が変わる瞬間で返す",
            "・押した時の弾力で焼き加減を見る",
            "  やわらかい → レア",
            "  弾力が出る → ミディアム",
            "",
            "※温度計は使っていない",
        ],
    ),
]


def make_note_image(filename: str, lines: list[str]) -> Path:
    """手書きノートを撮影した写真を模した画像を生成する。

    行ごとに微妙な傾き・位置ずれ・濃淡を与え、紙をカメラで撮った状態に近づける。
    OCR が完璧に通らない状況を再現することが目的（きれいなテキストでは検証にならない）。
    """
    rng = random.Random(hash(filename) & 0xFFFF)
    W, H = 900, 1200

    # 紙の地色（わずかにクリーム、撮影時の色かぶりを模す）
    img = Image.new("RGB", (W, H), (246, 243, 233))
    draw = ImageDraw.Draw(img)

    # 罫線
    for y in range(150, H - 80, 58):
        draw.line([(70, y), (W - 70, y)], fill=(214, 220, 228), width=2)

    font = ImageFont.truetype(FONT_HANDWRITE, 34, index=0)

    y = 120
    for line in lines:
        if not line:
            y += 58
            continue
        # 1行ごとに別レイヤーへ描いて回転させる（手書きのばらつき）
        layer = Image.new("RGBA", (W, 70), (0, 0, 0, 0))
        ldraw = ImageDraw.Draw(layer)
        ink = (38 + rng.randint(-8, 8), 42 + rng.randint(-8, 8), 60 + rng.randint(-8, 8))
        ldraw.text((88 + rng.randint(-4, 4), 8), line, font=font, fill=ink)
        layer = layer.rotate(rng.uniform(-0.7, 0.7), resample=Image.BICUBIC, expand=False)
        img.paste(layer, (0, y), layer)
        y += 58

    # 撮影時の陰り（左上から右下へ薄く暗くなる）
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

BOOK_TOC = [
    ("第1章  熱と food の基礎", []),
    ("", ["1.1  伝導・対流・輻射", "1.2  水の蒸発と温度の頭打ち", "1.3  比熱と熱容量"]),
    ("第2章  タンパク質", []),
    (
        "",
        [
            "2.1  タンパク質の変性温度",
            "2.2  ミオシンとアクチンの収縮域",
            "2.3  加熱による保水性の変化",
            "2.4  変性が不可逆になる条件",
        ],
    ),
    ("第3章  乳化", []),
    (
        "",
        [
            "3.1  水と油はなぜ混ざらないか",
            "3.2  界面活性剤としてのレシチン",
            "3.3  乳化の破壊と再形成",
            "3.4  温度が乳化安定性に与える影響",
        ],
    ),
    ("第4章  メイラード反応とカラメル化", []),
    (
        "",
        [
            "4.1  反応が始まる温度域",
            "4.2  水分活性と褐変速度",
            "4.3  香気成分の生成経路",
        ],
    ),
    ("第5章  味覚と時間", []),
    ("", ["5.1  拡散と浸透圧", "5.2  塩の入るタイミング"]),
]


def make_book_toc_pdf() -> Path:
    out = SAMPLES / "books" / "cooking_science_toc.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)

    pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
    pdfmetrics.registerFont(UnicodeCIDFont("HeiseiMin-W3"))

    c = canvas.Canvas(str(out), pagesize=A4)
    w, h = A4

    c.setFont("HeiseiKakuGo-W5", 20)
    c.drawString(60, h - 90, "調理の科学 — 現象から理解する")
    c.setFont("HeiseiMin-W3", 11)
    c.drawString(60, h - 115, "目次")
    c.line(60, h - 125, w - 60, h - 125)

    y = h - 165
    page_no = 12
    for heading, items in BOOK_TOC:
        if heading:
            c.setFont("HeiseiKakuGo-W5", 13)
            c.drawString(60, y, heading)
            y -= 26
        for item in items:
            c.setFont("HeiseiMin-W3", 11)
            c.drawString(84, y, item)
            c.drawRightString(w - 60, y, str(page_no))
            page_no += 7
            y -= 21
        y -= 6
        if y < 90:
            c.showPage()
            y = h - 90

    c.save()
    return out


# ---------------------------------------------------------------------------
# 3. Web記事のブックマーク（テキスト）
# ---------------------------------------------------------------------------

ARTICLE = """\
# 低温調理はなぜ「失敗しにくい」のか

タイトル: 低温調理はなぜ「失敗しにくい」のか
出典: (ブックマークのみ・未読)

肉を加熱するとき、私たちは二つの別々の現象を同時に起こしている。ひとつは
タンパク質が固まる変性であり、もうひとつは水分が押し出される保水性の低下である。

この二つは同じ温度で起きるわけではない。おおよそ50℃台の前半で変性が始まる一方、
保水性が大きく落ちるのはもう少し高い温度域に入ってからだ。従来の強火調理では
この二つの温度域を一気に通過してしまうため、「火が通った瞬間」と「パサつき始める瞬間」
の差がごく短い時間に圧縮される。熟練者が「感覚」と呼んでいるものの正体は、
この短い窓を経験的に見切る技術にほかならない。

低温調理が失敗しにくいのは、この窓を時間軸方向に引き伸ばしているからである。
温度を一定に保つことで、変性は進むが保水性の低下は進みにくい状態を長く維持できる。

つまり低温調理は「新しい技術」ではなく、熟練者が感覚で捉えていた窓を
誰にでも扱える幅に広げた、という理解が正確だろう。
"""


def make_article() -> Path:
    out = SAMPLES / "articles" / "low_temp_cooking.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(ARTICLE, encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# 4. 失敗メモ（テキスト・走り書き）
# ---------------------------------------------------------------------------

FAILURE_MEMO = """\
失敗メモ（随時追記）

7/3 鶏むね パサパサ。火を通しすぎた自覚あり。でもどこで止めれば良かったのか不明
7/19 同上。弱火にしたら今度は生っぽい。中間が分からない
8/2 マヨ 分離。気温低め。卵黄追加で復活したが理屈が分からず再現できない
8/21 炒め物 水が出た。火力が足りなかった？ 鍋が冷えていた？ 切り分けられない
9/14 ステーキ 弾力で判断したが中はまだ赤かった。厚みで変わるのでは
10/5 教室で「なんとなく分かる」としか説明できず。生徒に伝わらなかった
"""


def make_failure_memo() -> Path:
    out = SAMPLES / "notes" / "failure_memo.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(FAILURE_MEMO, encoding="utf-8")
    return out


# ---------------------------------------------------------------------------


def main() -> None:
    created: list[Path] = []
    for filename, lines in NOTE_PAGES:
        created.append(make_note_image(filename, lines))
    created.append(make_book_toc_pdf())
    created.append(make_article())
    created.append(make_failure_memo())

    print("生成した資料:")
    for p in created:
        print("  %-46s %8d bytes" % (p.relative_to(ROOT).as_posix(), p.stat().st_size))
    print()
    print("音声メモは scripts/make_audio_memo.py で別途生成する（Gemini TTS を使用）。")


if __name__ == "__main__":
    main()
