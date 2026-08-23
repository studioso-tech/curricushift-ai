"""デモ動画の収録。ADK はこれを実行するだけでよい。

なぜスクリプトを渡すのか:
    最初は散文の指示書を渡したが、収録は全滅した。資料が一度も添付されず、
    画面には最後まで「まだカリキュラムがありません」と出ていた。
    言語も日本語のままだった。

    原因は**起動処理の完了を待たずに操作を始めていた**こと。
    この画面は読み込み後に、言語の適用・グラフの取得・SSE の接続を
    非同期で行う。その最中に言語ボタンを押しても、後から上書きされる。

    散文だと、こうした「待つべき瞬間」が読み手の解釈に委ねられる。
    実行できる形にして渡せば解釈の余地が消える。

三段構えにしている理由:
    図解・挿絵・概念動画はノードIDに紐づく。収録中にカリキュラムを
    作り直すとIDが変わり、事前生成したものが一切使えなくなる。
    Veo は66秒、音声は数分かかり、収録中には待てない。

        段階A  カメラを回さず英語のカリキュラムを作り、重い生成を先に済ませる
        段階B  その状態のまま カット4〜9 を撮る（キャッシュが効く）
        段階C  別IDで、空の状態から カット1〜3 を撮る

    段階Cを最後に回す。先に撮ると作り直しになる。

実行:
    .\\.venv\\Scripts\\python.exe scripts\\record_demo.py           # 全部
    .\\.venv\\Scripts\\python.exe scripts\\record_demo.py --phase a # 素材づくりだけ
    .\\.venv\\Scripts\\python.exe scripts\\record_demo.py --cut 5   # カット5だけ撮り直す

失敗したら:
    途中で例外を投げて止まる。**黙って悪いテイクを作らない**ことを優先している。
    メッセージにどの前提が崩れたかを書いてあるので、それを直してから再実行する。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# HTTP を直接叩く箇所があるため、Google のクライアントを触る前に通す。
# ブラウザ側は自前の証明書ストアを使うので影響しないが、
# Python からの呼び出しは Norton の傍受で落ちる（実際に落ちた）。
from app import local_tls  # noqa: E402

local_tls.apply()
BASE = "https://curricushift-ey72bv777a-uc.a.run.app"
OUT = ROOT / "media" / "demo_takes" / "cuts_final"

CID_MAIN = "demo"      # 段階A・B。作り込んだ状態を保つ
CID_TAKE = "take_a"    # 段階C。空から撮る

VIEW = {"width": 1440, "height": 900}   # 1100px 未満だと先生役マスコットが出ない

FILES = [
    "samples/en/notes/note_01_stirfry.png",
    "samples/en/notes/note_02_mayo.png",
    "samples/en/notes/note_03_steak.png",
    "samples/en/books/cooking_science_toc.pdf",
    "samples/en/articles/low_temp_cooking.md",
    "samples/en/notes/failure_memo.txt",
    "samples/en/audio/memo_01_chicken.wav",
    "samples/en/audio/memo_02_teaching.wav",
]

TOPIC = "I want to explain my cooking instincts to my students"
# ヒヤリング（出口・前提知識）— 資料を渡す前に訊かれる2問。
# 選択肢は押さず自由記述で答える。定型文だと後段のカリキュラムが浅くなる
# （answer_probes と同じ理由）。
OUTCOME_ANSWER = "I want to teach this to my students, not just get better at it myself."
PRIOR_LEVEL_ANSWER = ("I've been cooking by feel for years, but I can't explain the science "
                      "behind why any of it works.")
ANSWER_1 = ("I teach a small cooking class. I want to explain the science behind the timing "
            "I judge by feel, so my students can reproduce it without years of practice.")
ANSWER_2 = ("No formal food science background. I learn by doing, so I would rather start "
            "with something I can try in the kitchen than with theory.")
UTTERANCE = ("This theory section is too heavy and I am about to give up. "
             "Please break it down.")
BAD_ANSWER = "I am not sure. I have never really thought about why."


# ---------------------------------------------------------------------------
# 土台
# ---------------------------------------------------------------------------

def fail(msg: str) -> None:
    """前提が崩れたら止める。悪いテイクを黙って作るより良い。"""
    raise SystemExit(f"\n★ 中断: {msg}\n")


def boot(page: Page, cid: str) -> None:
    """画面を開き、**起動処理が終わるまで待つ**。

    ここが今回の失敗の核心だった。読み込み直後は言語の適用もグラフの取得も
    終わっていない。その最中に操作すると、後から上書きされて無かったことになる。
    接続表示が点灯したら、起動処理は一巡している。
    """
    page.goto(f"{BASE}/?c={cid}", wait_until="load", timeout=120_000)
    page.wait_for_selector("#conn.conn-on", timeout=90_000)
    # Web フォントが届く前に撮ると、文字がカードからはみ出したまま映る。
    # 画面側でも待つようにしたが、収録側でも念のため確認する。
    page.wait_for_function("() => document.fonts.status === 'loaded'", timeout=30_000)
    page.wait_for_timeout(1200)


def to_english(page: Page) -> None:
    """英語表示にする。切り替わったことを確認するまで戻らない。"""
    if page.evaluate("currentLang()") != "en":
        page.click('.lang-toggle button[data-lang="en"]')
    page.wait_for_function("() => currentLang() === 'en'", timeout=15_000)
    ph = page.get_attribute("#input", "placeholder") or ""
    if "Type a message" not in ph:
        fail(f"英語に切り替わっていない（入力欄: {ph!r}）")


def type_slowly(page: Page, selector: str, text: str, delay: int = 32) -> None:
    """1文字ずつ打つ。貼り付けは画として味気ない。"""
    page.click(selector)
    page.fill(selector, "")
    page.type(selector, text, delay=delay)


def close_overlay(page: Page) -> None:
    """開いているオーバーレイを閉じる。

    詳細パネルや音声プレイヤーはオーバーレイで出る。開いたままだと
    背後のボタンへのクリックが全部そこで止まる（実際に段階Aがこれで落ちた）。
    """
    if page.locator(".overlay").count() == 0:
        return
    btn = page.locator('.overlay button:has-text("Close")')
    if btn.count():
        btn.first.click()
    else:
        page.keyboard.press("Escape")
    page.wait_for_selector(".overlay", state="detached", timeout=8000)


def wait_settled(page: Page, timeout: int) -> None:
    """処理が終わるまで待つ。

    「エージェントの発言が増えたか」で待つと、処理中に出る『考え中』の
    吹き出しを新しい応答と取り違えて即座に返ってしまう（実際にそうなり、
    取り込みのカットが19秒で終わった）。**考え中が消えたこと**で判定する。
    """
    page.wait_for_selector(".msg .body.thinking", timeout=15_000)   # 始まった
    page.wait_for_selector(".msg .body.thinking", state="detached", timeout=timeout)
    page.wait_for_timeout(1200)


def click_choice(page: Page, label: str) -> None:
    """ヒヤリングの選択肢ボタンを押す。文言ではなく完全一致で探す。

    資料の有無（intake_materials）は選択肢を押さないと自由記述が
    「資料なしで組む」に倒れてしまうため、ここだけは必ずクリックで通す。
    """
    page.evaluate(
        """(want) => {
            const b = [...document.querySelectorAll('#log .choices button')]
                .filter(x => !x.disabled).find(x => x.textContent === want);
            if (!b) throw new Error('選択肢が見つからない: ' + want);
            b.click();
        }""",
        label,
    )


def node_count(page: Page) -> int:
    return page.eval_on_selector_all("#canvas .node", "els => els.length")


def agent_texts(page: Page) -> list[str]:
    return page.eval_on_selector_all(
        "#log .msg.agent .body", "els => els.map(e => e.textContent.trim())")


def wait_agent_contains(page: Page, needle: str, timeout: int) -> None:
    page.wait_for_function(
        "n => [...document.querySelectorAll('#log .msg.agent .body')]"
        ".some(e => e.textContent.includes(n))",
        arg=needle, timeout=timeout)


# ---------------------------------------------------------------------------
# 段階A：素材づくり（カメラを回さない）
# ---------------------------------------------------------------------------

def phase_a(browser) -> None:
    print("\n=== 段階A：英語のカリキュラムを作り、重い生成を先に済ませる ===")

    missing = [f for f in FILES if not (ROOT / f).exists()]
    if missing:
        fail(f"資料が見つからない: {missing}\n"
             f"   scripts\\make_fixtures_en.py と make_audio_memo_en.py を先に実行してください")

    subprocess.run([str(ROOT / ".venv/Scripts/python.exe"),
                    str(ROOT / "scripts/demo_reset.py")], check=True)

    page = new_page(browser.new_context(viewport=VIEW))
    boot(page, CID_MAIN)
    to_english(page)

    if node_count(page) != 0:
        fail("カリキュラムが残っている。demo_reset.py が効いていない")

    print("  学習テーマを入力…")
    type_slowly(page, "#input", TOPIC, delay=0)
    page.click("#send")
    page.wait_for_timeout(1800)

    print("  出口（学習の目的）に回答…")
    page.wait_for_function("() => !document.querySelector('#input').disabled", timeout=30_000)
    type_slowly(page, "#input", OUTCOME_ANSWER, delay=0)
    page.click("#send")
    page.wait_for_timeout(1800)

    print("  前提知識に回答…")
    page.wait_for_function("() => !document.querySelector('#input').disabled", timeout=30_000)
    type_slowly(page, "#input", PRIOR_LEVEL_ANSWER, delay=0)
    page.click("#send")
    page.wait_for_timeout(1800)

    print("  資料ありを選択…")
    click_choice(page, "I have some material")
    page.wait_for_timeout(1200)

    print("  資料8点を添付…")
    page.set_input_files("#picker", [str(ROOT / f) for f in FILES])
    page.wait_for_function("() => document.querySelectorAll('#staged li').length === 8",
                           timeout=25_000)
    page.click("#send")

    print("  取り込み中（50〜90秒）…")
    wait_settled(page, 300_000)

    print("  逆質問に回答…")
    answer_probes(page)

    print("  カリキュラム生成中…")
    n = node_count(page)
    print(f"  ノード {n} 個")
    if n < 5:
        fail(f"ノードが {n} 個しかない。取り込みが足りていない可能性がある")

    page.context.close()
    pregenerate()
    print("=== 段階A 完了。この状態は壊さないこと ===")


def answer_probes(page: Page, rounds: int = 4) -> None:
    """逆質問に答え、カリキュラムが立ち上がるまで続ける。

    質問が何問返るかは決まっていない。実測で2問のこともあれば3問のこともあり、
    しかも**2問目以降は「考え中」が出ないことがある**。回数や表示を前提にすると
    そこで崩れる（実際に、答え終わる前に打ち込んで生成に至らなかった）。

    そこで「ノードが出るまで、訊かれたら答える」だけの作りにしてある。

    選択肢は押さず、必ず自分の文で答える。選択肢は定型文なので、
    生成されるカリキュラムが浅くなる。
    """
    answers = [ANSWER_1, ANSWER_2,
               "Around ten hours a week. No fixed deadline, but sooner is better.",
               "Start wherever you think is most useful."]

    for i in range(rounds):
        if node_count(page) > 0:
            return
        page.wait_for_function("() => !document.querySelector('#input').disabled",
                               timeout=120_000)
        before = page.eval_on_selector_all("#log .msg.agent .body:not(.thinking)",
                                           "els => els.length")
        type_slowly(page, "#input", answers[min(i, len(answers) - 1)], delay=0)
        page.click("#send")

        # 「新しい応答が出た」か「ノードが出た」かのどちらかを待つ。
        # 考え中の吹き出しは出ないことがあるので、当てにしない。
        try:
            page.wait_for_function(
                "n => document.querySelectorAll('#canvas .node').length > 0"
                " || document.querySelectorAll('#log .msg.agent .body:not(.thinking)').length > n",
                arg=before, timeout=240_000)
        except Exception:
            pass
        page.wait_for_timeout(3000)

    if node_count(page) == 0:
        fail(f"逆質問に{rounds}回答えてもカリキュラムが立ち上がらなかった。"
             f"最後の応答: {agent_texts(page)[-1][:120] if agent_texts(page) else '(なし)'}")


def pregenerate() -> None:
    """重い生成を先に済ませる。

    画面を操作せず HTTP で直接叩く。事前生成は「ファイルが出来ていること」が
    目的で、操作の見た目は要らない。UI 経由だとオーバーレイの開閉や
    ボタンの出現待ちが絡み、本質でないところで失敗する（実際に失敗した）。
    """
    import json
    import urllib.error
    import urllib.request

    api = f"{BASE}/api/curricula/{CID_MAIN}"
    hdr = {"X-Wayfinder-User": "prep-phase-a"}

    def call(path: str, timeout: int) -> int:
        req = urllib.request.Request(api + path, headers=hdr)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status
        except urllib.error.HTTPError as e:
            # 本文をそのまま print すると、日本語のエラー文で端末の文字コードに
            # 当たって**表示側が落ちる**。原因を知りたい場面で原因が消えるので、
            # 端末に出せる文字だけに落としてから出す。
            body = e.read()[:300].decode("utf-8", "replace")
            safe = body.encode(sys.stdout.encoding or "utf-8", "replace")                        .decode(sys.stdout.encoding or "utf-8", "replace")
            print(f"    ! {path.split('?')[0]} -> HTTP {e.code} {safe}")
            return e.code

    with urllib.request.urlopen(urllib.request.Request(api + "/graph", headers=hdr),
                                timeout=90) as r:
        nodes = json.load(r)["nodes"]
    ordered = [n for n in nodes if n.get("order")]
    ordered.sort(key=lambda n: n["order"])
    if not ordered:
        fail("事前生成: ノードが無い")

    # **判断を先に確定させる。**
    #
    # 以前はここで先頭ノードの動画を決め打ちで作っていた。エージェントが
    # 「このステップは静止画で足りる」と判断すると 400 で落ちる。実際落ちた。
    #
    # さらに悪いことに、判断が保存される前に生成を頼むと、その場で判断し直され、
    # 保存された判断と食い違う。先に /media_plan を叩いて確定させてから作る。
    print("    どの形が要るかの判断…")
    req = urllib.request.Request(api + "/media_plan?lang=en", headers=hdr)
    with urllib.request.urlopen(req, timeout=600) as r:
        plans = json.load(r).get("plans", {})

    # 図解と挿絵は多めに作る。スライドで1枚しか出せないと物足りない。
    # 図解は $0.005、挿絵は $0.02。5ステップぶんでも $0.13 で収まる。
    for node in ordered[:5]:
        nid = node["id"]
        plan = plans.get(nid, {})
        if plan.get("diagram", True):
            print(f"    図解 {node['title'][:40]}…")
            call(f"/nodes/{nid}/diagram?generate=true&lang=en", 180)
        if plan.get("illustration", True):
            print("    挿絵 …")
            call(f"/nodes/{nid}/illustration?generate=true", 180)

    # 動画は**エージェントが要ると言ったステップだけ**。
    # 判断に従わせることが、この仕組みの主張そのものでもある。
    wants = [n for n in ordered if plans.get(n["id"], {}).get("video")]
    if not wants:
        print("    ★ どのステップも動画を要さないと判断された。カット7は静止画で構成する")
    for node in wants[:1]:
        print(f"    概念動画（Veo・約66秒） {node['title'][:34]}…")
        print(f"      理由: {plans[node['id']].get('video_reason','')[:90]}")
        call(f"/nodes/{node['id']}/video?generate=true", 420)

    print("    音声ブリーフィング（数分）…")
    call("/briefing?generate=true&lang=en", 900)

    with urllib.request.urlopen(urllib.request.Request(api + "/visuals", headers=hdr),
                                timeout=90) as r:
        vis = json.load(r)
    made = {k: v for k, v in vis.items() if any(v.values())}
    print(f"    生成済み: {len(made)} ステップ")
    for k, v in made.items():
        print("      ", k[:34], {a: b for a, b in v.items() if b})
    if not made:
        fail("事前生成: 何も作られなかった。生成上限に当たっている可能性がある")


# ---------------------------------------------------------------------------
# 収録の枠組み
# ---------------------------------------------------------------------------

def new_page(ctx):
    """英語で立ち上がるページを作る。

    開いてから切り替えると、その数秒が日本語のまま映る。
    実際にカット4〜9の冒頭が日本語で撮れていた。
    画面は localStorage の値を見て起動するので、開く前に入れておけば
    最初から英語で立ち上がり、切替の通知も出ない。
    """
    ctx.add_init_script("localStorage.setItem('curricushift.lang','en')")
    return ctx.new_page()


def record(browser, name: str, cid: str, body) -> Path:
    """1カットを撮る。body(page) の中身が収録される。"""
    tmp = OUT / f"_tmp_{name}"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)

    ctx = browser.new_context(viewport=VIEW, record_video_dir=str(tmp),
                              record_video_size=VIEW)
    page = new_page(ctx)
    started = time.time()
    ready = 0.0
    try:
        boot(page, cid)
        to_english(page)
        # 録画はページを作った瞬間から始まっている。ここまでは
        # 「Connecting…」「No curriculum yet」の空画面なので、後で切り落とす。
        ready = time.time() - started
        body(page)
    finally:
        ctx.close()   # ここで初めて webm が書き出される

    webm = next(tmp.glob("*.webm"), None)
    if webm is None:
        fail(f"{name}: 動画が書き出されなかった")

    mp4 = OUT / f"{name}.mp4"
    trim = ["-ss", f"{ready + 0.2:.2f}"] if ready > 0.5 else []
    subprocess.run(["ffmpeg", "-v", "error", "-y", *trim, "-i", str(webm),
                    "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                    "-pix_fmt", "yuv420p", str(mp4)], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"  {name}.mp4  {mp4.stat().st_size // 1024} KB  実時間 {time.time()-started:.0f} 秒")
    return mp4


def record_and_split(browser) -> None:
    """カット2＋3を1本で撮り、境目で2つに割る。

    続き物なので1セッションで撮る必要があるが、編集では別カットとして
    扱いたい。撮ってから ffmpeg で割る。
    """
    tmp = OUT / "_tmp_0203"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)

    ctx = browser.new_context(viewport=VIEW, record_video_dir=str(tmp),
                              record_video_size=VIEW)
    page = new_page(ctx)
    try:
        boot(page, CID_TAKE)
        to_english(page)
        boundary = cut_02_03(page)
    finally:
        ctx.close()

    webm = next(tmp.glob("*.webm"), None)
    if webm is None:
        fail("カット2/3: 動画が書き出されなかった")

    # 収録開始から操作開始までのずれ（起動待ちのぶん）を足す
    offset = 3.0
    cut_at = boundary + offset
    for name, args in (
        ("cut_02_ingest", ["-t", f"{cut_at:.2f}"]),
        ("cut_03_build", ["-ss", f"{cut_at:.2f}"]),
    ):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(webm), *args,
                        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                        "-pix_fmt", "yuv420p", str(OUT / f"{name}.mp4")], check=True)
        f = OUT / f"{name}.mp4"
        print(f"  {name}.mp4  {f.stat().st_size // 1024} KB")
    shutil.rmtree(tmp, ignore_errors=True)



# ---------------------------------------------------------------------------
# 各カット
# ---------------------------------------------------------------------------

def cut_04(page: Page) -> None:
    """発話による変異。見せるのは会話ではなく地図の動き。"""
    if node_count(page) == 0:
        fail("カット4: カリキュラムが無い。段階Aを先に実行すること")
    page.wait_for_timeout(2500)
    type_slowly(page, "#input", UTTERANCE)
    page.click("#send")
    page.wait_for_selector("#diff:not(.hidden)", timeout=60_000)
    page.wait_for_timeout(6000)


def cut_05(page: Page) -> None:
    """答案による変異。★最重要。

    理解度チェックは詳細パネルにある。**Shift+クリックでないと開かない。**
    普通のクリックはスライド表示に切り替わるだけで、ここで多くが躓く。
    """
    if node_count(page) == 0:
        fail("カット5: カリキュラムが無い。段階Aを先に実行すること")
    page.wait_for_timeout(2000)

    page.locator("#canvas .node").first.click(modifiers=["Shift"])
    page.wait_for_selector('button:has-text("Check your understanding")', timeout=20_000)
    page.click('button:has-text("Check your understanding")')

    page.wait_for_selector('textarea[placeholder="Explain it in your own words"]',
                           timeout=60_000)
    page.wait_for_timeout(1500)
    ta = page.locator('textarea[placeholder="Explain it in your own words"]').first
    ta.click()
    ta.type(BAD_ANSWER, delay=28)

    page.click('button:has-text("Grade this")')
    page.wait_for_selector("text=graded by", timeout=90_000)

    by = page.locator("text=graded by").first.inner_text()
    if "ollama" in by:
        fail(f"カット5: {by!r} と出ている。本番ではなくローカルに繋がっている")
    print(f"    採点者: {by}")

    # ここが本番。答案から変異が起きるまで待つ。
    try:
        page.wait_for_selector("text=Your answers changed the curriculum", timeout=120_000)
    except Exception:
        fail("カット5: 変異が起きなかった。答案が良すぎたか、既にこのステップは"
             "対応済み（同じステップは二度は分割されない）。別のステップで撮り直すこと")

    # 採点結果を読む間。
    page.wait_for_timeout(4500)
    # 覆いを取ると、その裏で起きていた変異が地図の上で光る。
    close_overlay(page)
    # 見せ場は 11 秒。途中で切ると、何が変わったのか読めないまま終わる。
    page.wait_for_selector("#diff:not(.hidden)", timeout=15_000)
    page.wait_for_timeout(12_000)


def cut_06(page: Page) -> None:
    """忘却による再浮上。★最重要。

    同じステップのカードを2枚忘れる必要がある。カードは1ステップ4枚まとめて
    作られるので、先頭から2枚に「忘れた」を付ければ条件を満たす。
    """
    if node_count(page) == 0:
        fail("カット6: カリキュラムが無い")
    close_overlay(page)
    page.click('#stage-mode button[data-mode="cards"]')
    page.wait_for_timeout(2500)

    make = page.locator('#cards .cards-note button')
    if make.count():
        make.first.click()
        page.wait_for_function(
            "() => /\\d+\\s*\\/\\s*\\d+/.test(document.querySelector('#cards .cards-pos')"
            "?.textContent || '')", timeout=90_000)
    page.wait_for_timeout(1500)

    for i in (1, 2):
        flip = page.locator('#cards [data-card="flip"]')
        if not flip.count() or not flip.first.is_visible():
            fail(f"カット6: {i}枚目でカードが出ていない")
        flip.first.click()
        page.wait_for_timeout(2200)
        page.locator('#cards [data-rate="forgot"]').first.click()
        if i == 1:
            page.wait_for_timeout(3000)

    # 2枚目で再浮上が起きる
    try:
        wait_agent_contains(page, "back on the path", 120_000)
    except Exception:
        fail("カット6: 再浮上が起きなかった。2枚が別ステップのカードだった可能性がある。"
             "復習画面の見出し（ステップ名）が同じか確認すること")

    # 忘れたカードから経路が変わる瞬間。ここも地図の上で光る。
    page.wait_for_selector("#diff:not(.hidden)", timeout=15_000)
    page.wait_for_timeout(12_000)


def cut_07(page: Page) -> None:
    """出力の多様さ。**生成済みのステップだけ**を見せる。

    位置（1番目、2番目…）で選ぶと、変異でカリキュラムが組み替わった後に
    未生成のステップへ行き着く。実際にそうなり、図解の代わりに
    「Create the diagram」ボタンが映った。
    どのステップに何があるかはサーバーが持っているので、それを見て選ぶ。

    以前は「図解と挿絵の両方が揃ったステップ」だけを対象にしていた。
    しかし**それはエージェントの判断と食い違う。**判断層は多くのステップに
    「図解だけでよい」と決める。両方揃うのは、実物のイメージが無いと
    話が入らないステップに限られる。

    揃っているものを探すのではなく、**持っているものが多い順**に見せる。
    ステップごとに形が違うこと自体が、この場面で見せたいことでもある。
    """
    close_overlay(page)

    ready = page.evaluate("""async () => {
        const r = await fetch(`/api/curricula/${CID}/visuals`);
        const v = await r.json();
        return Object.entries(v)
          .map(([id, a]) => [id, (a.diagram?1:0) + (a.illustration?1:0) + (a.video?1:0)])
          .filter(([, n]) => n > 0)
          .sort((x, y) => y[1] - x[1])
          .map(([id]) => id);
    }""")
    if not ready:
        fail("カット7: 資料が1つも生成されていない。段階Aの事前生成をやり直すこと")
    print(f"    見せるステップ {len(ready)} 件（持っている資料が多い順）")

    page.click('#stage-mode button[data-mode="slide"]')
    page.wait_for_timeout(1200)

    for i, nid in enumerate(ready[:4]):
        moved = page.evaluate("""(id) => {
            const list = slideNodes();
            const at = list.findIndex(n => n.id === id);
            if (at < 0) return false;
            setStageMode('slide', { index: at });
            return true;
        }""", nid)
        if not moved:
            continue
        page.wait_for_selector(".slide-visual svg", timeout=20_000)
        if page.locator('.slide-actions button:has-text("Create the")').count():
            fail(f"カット7: {nid} に未生成の要素がある")
        page.wait_for_timeout(6000 if i == 0 else 4500)

    if page.locator("#briefing").is_visible():
        page.click("#briefing")
        page.wait_for_timeout(6000)
        close_overlay(page)


def cut_09(page: Page) -> None:
    """締め。操作せず地図を見せる。"""
    close_overlay(page)
    page.click('#stage-mode button[data-mode="map"]')
    page.wait_for_timeout(9000)


def cut_01(page: Page) -> None:
    """問題提起。オープニングは 2.6 秒表示される仕様。

    boot() が接続待ちをするため、オープニングは既に消えている。
    そこで**この関数の中で読み込み直し**、消える瞬間から撮る。
    """
    if node_count(page) > 0:
        fail("カット1: カリキュラムが残っている。Start over で消してから撮ること")
    page.reload(wait_until="load")
    page.wait_for_timeout(21_000)


def cut_02_03(page: Page) -> float:
    """資料の取り込みとカリキュラム生成を **1本で** 撮る。

    逆質問の状態は画面側（pendingQuestions）にあり、サーバーには無い。
    カットごとに新しいセッションを開くと、答えるべき質問が失われる。
    実際に、別々に撮ろうとしてカット3が3分待って落ちた。

    Returns:
        カット2とカット3の境目（この動画の先頭からの秒数）。
        あとで ffmpeg で2本に割る。
    """
    if node_count(page) > 0:
        fail("カット2/3: カリキュラムが残っている。take_a を空にしてから撮ること")

    start = time.time()

    type_slowly(page, "#input", TOPIC)
    page.click("#send")
    page.wait_for_timeout(1800)

    # ヒヤリング2問（出口・前提知識）。資料の話をする前にここを通る。
    # 編集では取り込み待ちと同じ「早送りで畳む」区間に含める——
    # ナレーションは資料を渡す場面に合わせて別トラックで当てるので、
    # ここが伸びても尺の同期は崩れない。
    page.wait_for_function("() => !document.querySelector('#input').disabled", timeout=30_000)
    type_slowly(page, "#input", OUTCOME_ANSWER)
    page.click("#send")
    page.wait_for_timeout(1800)

    page.wait_for_function("() => !document.querySelector('#input').disabled", timeout=30_000)
    type_slowly(page, "#input", PRIOR_LEVEL_ANSWER)
    page.click("#send")
    page.wait_for_timeout(1800)

    click_choice(page, "I have some material")
    page.wait_for_timeout(1200)

    page.click("#attach")          # クリップを押す動作を画に残す
    page.wait_for_timeout(600)
    page.set_input_files("#picker", [str(ROOT / f) for f in FILES])
    page.wait_for_function("() => document.querySelectorAll('#staged li').length === 8",
                           timeout=25_000)
    page.wait_for_timeout(3500)    # 8点並んだ状態を見せる

    page.click("#send")
    wait_settled(page, 300_000)    # 取り込み完了（逆質問が返る）
    page.wait_for_timeout(5000)

    boundary = time.time() - start   # ここまでがカット2

    answer_probes(page)
    n = node_count(page)
    if n < 5:
        fail(f"カット3: ノードが {n} 個しかない")
    page.wait_for_timeout(9000)
    return boundary


CUTS = {
    4: ("cut_04_mutation_speech", CID_MAIN, cut_04),
    5: ("cut_05_mutation_quiz", CID_MAIN, cut_05),
    6: ("cut_06_mutation_forgetting", CID_MAIN, cut_06),
    7: ("cut_07_multimodal", CID_MAIN, cut_07),
    9: ("cut_09_closing", CID_MAIN, cut_09),
    1: ("cut_01_opening", CID_TAKE, cut_01),
}


def phase_c_prepare() -> None:
    """段階Cは空から撮る。take_a を消しておく。"""
    sys.path.insert(0, str(ROOT))
    from app import local_tls
    local_tls.apply()
    from app.firestore_client import purge_curriculum
    purge_curriculum(CID_TAKE)
    print(f"  {CID_TAKE} を空にした")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["a", "b", "c", "all"], default="all")
    ap.add_argument("--cut", type=int, choices=sorted(CUTS))
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        if args.cut:
            name, cid, fn = CUTS[args.cut]
            print(f"\n=== カット{args.cut} を撮り直す ===")
            record(browser, name, cid, fn)
            browser.close()
            return 0

        if args.phase in ("a", "all"):
            phase_a(browser)

        if args.phase in ("b", "all"):
            print("\n=== 段階B：本番カリキュラムで収録（カット4,5,6,7,9）===")
            for i in (4, 5, 6, 7, 9):
                name, cid, fn = CUTS[i]
                print(f"  カット{i} …")
                record(browser, name, cid, fn)

        if args.phase in ("c", "all"):
            print("\n=== 段階C：空の状態から収録（カット1,2,3）===")
            phase_c_prepare()
            print("  カット1 …")
            record(browser, "cut_01_opening", CID_TAKE, cut_01)
            print("  カット2＋3（1本で撮って後で割る）…")
            record_and_split(browser)

        browser.close()

    print(f"\n完了。出力先: {OUT}")
    print("撮影後は生成上限を戻すこと（DAILY_USD_PER_SUBJECT=1.00, DAILY_USD_GLOBAL=10.00）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
