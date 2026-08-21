"""添付が本当に成立するかだけを確かめる実験。

ADK の収録が全滅した原因は「資料が一度も添付されなかった」ことだった。
画面には最後まで「まだカリキュラムがありません。先に資料を渡してください」
と出ていた。そこで、他を一切やらずに添付だけを切り出して確かめる。

確かめること:
    1. EN への切り替えが本当に効いているか
    2. set_input_files が staged 一覧に反映されるか
    3. 送信後に取り込みが始まるか

実行:
    .\\.venv\\Scripts\\python.exe scripts\\probe_upload.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://curricushift-ey72bv777a-uc.a.run.app"
CID = "probe"

FILES = [
    ROOT / "samples/en/notes/note_01_stirfry.png",
    ROOT / "samples/en/notes/note_02_mayo.png",
    ROOT / "samples/en/notes/note_03_steak.png",
    ROOT / "samples/en/books/cooking_science_toc.pdf",
    ROOT / "samples/en/articles/low_temp_cooking.md",
    ROOT / "samples/en/notes/failure_memo.txt",
    ROOT / "samples/en/audio/memo_01_chicken.wav",
    ROOT / "samples/en/audio/memo_02_teaching.wav",
]


def main() -> int:
    missing = [f for f in FILES if not f.exists()]
    if missing:
        print("★ 資料が見つからない:", missing)
        return 1
    print("資料 %d 点、すべて存在" % len(FILES))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{BASE}/?c={CID}", wait_until="load", timeout=120_000)

        # 起動処理（言語適用・グラフ取得・SSE接続）が終わるのを待つ。
        # ここを待たずに触ると、切り替えが後から上書きされる。
        page.wait_for_selector("#conn.conn-on", timeout=60_000)
        print("接続:", page.inner_text("#conn"))

        # --- 1. EN への切り替え -------------------------------------------
        page.click('.lang-toggle button[data-lang="en"]')
        page.wait_for_function(
            "() => document.querySelector('.lang-toggle button[data-lang=\\'en\\']')"
            ".classList.contains('is-active')",
            timeout=10_000,
        )
        print("言語:", page.evaluate("currentLang()"),
              "/ 入力欄:", page.get_attribute("#input", "placeholder"))

        # --- 2. 学習テーマ --------------------------------------------------
        page.fill("#input", "I want to explain my cooking instincts to my students")
        page.click("#send")
        # 資料を求める応答（ドロップ枠）が出るまで待つ
        page.wait_for_selector(".drop-invite, #log .msg.agent", timeout=60_000)
        page.wait_for_timeout(2000)

        # --- 3. 添付 --------------------------------------------------------
        page.set_input_files("#picker", [str(f) for f in FILES])
        # staged 一覧に8件並ぶことを確認する。ここが 0 なら添付できていない。
        page.wait_for_function(
            "() => document.querySelectorAll('#staged li').length === 8",
            timeout=20_000,
        )
        staged = page.eval_on_selector_all("#staged li", "els => els.map(e => e.textContent.trim())")
        print("添付できた数:", len(staged))
        for s in staged:
            print("   ", s[:60])

        # --- 4. 送信して取り込みが始まるか ----------------------------------
        page.click("#send")
        page.wait_for_selector(".msg.user .attachments", timeout=20_000)
        print("送信後、会話欄に添付が並んだ:",
              page.eval_on_selector_all(".msg.user .attachments *", "e => e.length") or "確認可")

        # 逆質問が返るまで（50〜90秒）
        try:
            page.wait_for_function(
                "() => [...document.querySelectorAll('#log .msg.agent .body')]"
                ".some(e => /\\?/.test(e.textContent))",
                timeout=180_000,
            )
            bodies = page.eval_on_selector_all(
                "#log .msg.agent .body", "els => els.map(e => e.textContent.trim())")
            print("\n取り込み成功。最後のエージェント発言:")
            print("   ", bodies[-1][:200])
        except Exception as exc:
            print("★ 逆質問が返らなかった:", exc)
            print("   最後の発言:", page.eval_on_selector_all(
                "#log .msg.agent .body", "els => els.map(e => e.textContent.trim())")[-1][:200])
            browser.close()
            return 1

        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
