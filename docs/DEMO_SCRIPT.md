# デモ動画 シナリオ＆ナレーション

**Wayfinder** / Google All Things Agentic Hackathon — The Collaborative Partner
目標尺 **4分00秒**。収録は ADK、編集は手元。

---

## この台本の設計方針

審査配点は **Innovation & Operational Utility 40% / Architectural Discipline & Tech Stack 30% /
Demo & Production Readiness 30%**。4分は短いので、**どの場面がどの配点を取りに行くか**を
先に決めてある。迷ったらこの表に戻る。

| 場面 | 尺 | 主に狙う配点 | 落としてはいけない一点 |
|---|---|---|---|
| 0. 冒頭 | 0:00–0:03 | — | 結論の断片を先に見せ、最初の3秒で動かす |
| 1. 問題提起 | 0:03–0:22 | Innovation | 「計画は変わらない」という当たり前を疑わせる |
| 2. 資料の取り込み | 0:22–0:52 | Multimodal UX | 散らかった実物を、混ぜたまま渡せる |
| 3. カリキュラム生成 | 0:52–1:15 | Innovation | 順序に**理由**がある（DAG＋根拠） |
| 4. 発話による変異 | 1:15–1:42 | Innovation / Architecture | 画面が動くのは Firestore が書き換わった証拠 |
| **5. 答案による変異** | **1:42–2:22** | **Innovation（核心）** | **学習者が何も言っていないのに構造が変わる** |
| **6. 忘却による再浮上** | **2:22–2:50** | **Innovation（核心）** | **時間の経過そのものがシグナルになる** |
| 7. 出力の多様さ | 2:50–3:12 | Multimodal UX | 図解・挿絵・動画・音声が同じ知識から出る |
| 8. アーキテクチャ | 3:12–3:58 | Architecture | 4層／3段フォールバック／構造化出力／**コスト台帳** |
| 9. 締め | 3:58–4:00 | Production Readiness | 公開URLで今すぐ触れる |

**5と6が本命。**ここだけは尺を削らない。削るなら 2 と 7 を先に詰める。

> **審査員が「他と違う」と判断する一文**
> Other tools test you and report a score. **Wayfinder rebuilds the plan from what your
> answers reveal — before you can put it into words.**

---

## 収録前チェック

`docs/DEMO_RUNBOOK.md` の準備を先に済ませること。特に次の3点。

1. **Ollama を温める** — 採点の初回は135秒。収録中に引くと確実に事故になる
2. **図解・挿絵・動画・音声を先に生成しておく** — キャッシュ済みなら即時表示
3. **`scripts\demo_reset.py --seed` で初期化** — テイクごとに必ず実行

英語版で撮るため、**画面は EN に切り替えてから収録**する。資料も英語のものを使う。

---

# シナリオ（場面 × 操作 × ナレーション）

---

## 0. 冒頭の3秒 —— 先に結論を見せる

**素材**: 場面5の見せ場から3秒（地図が沈み、変わったステップが光る瞬間）

音声なし。効果音のみ。文字を1行だけ重ねる。

```
from your answers — before you said a word
```

**なぜ要るか**: 場面1は22秒あるが、その間**画面が一度も動かない**。
マスコットと挨拶文が静止したままで、3秒後と20秒後が同じ絵になっている。
ナレーションは良くても、最初の20秒に動きが無い動画は最後まで見てもらえない。

結論の断片を先に置き、「これは何だったのか」を抱えたまま場面1へ入る。
場面5で同じ絵に戻ったとき、**あれはこれだったのか**と繋がる。

**編集**: 場面5の完成尺から切り出して先頭へ置く。**同じ素材を2回使う**のは
意図的で、繰り返しが伏線として働く。

---

## 1. 問題提起 — 0:03〜0:22

**画面**: オープニング（マスコットが大きく出る画面、2.6秒）→ そのまま静止

**操作**: なし。ブラウザを開いた直後の状態を撮る

> **EN**
> Every learning tool gives you a plan.
> A course outline. A study roadmap. A curriculum.
> And then it never changes again — no matter what happens to you while you follow it.
> You get lost, and the map stays the same.
> This is Wayfinder. Its map redraws itself.

**JA（内容解説）**
どの学習ツールも計画をくれる。講座の目次、学習ロードマップ、カリキュラム。
そして**それは二度と変わらない**。学ぶ側に何が起きようとも。
迷っても地図はそのまま。—— Wayfinder は、地図の方が描き直される。

**狙い**: 「カリキュラムは静的なもの」という前提を、最初の20秒で疑わせる。
ここで引っかからないと、以降の変異が「便利機能」に見えてしまう。

---

## 2. 資料の取り込み — 0:22〜0:52

**画面**: 会話欄。クリップから複数ファイルを添付 → 送信 → 逆質問が返る

**操作**: PDF・写真・音声メモ・手書きノートを**混ぜたまま**一度に投げる

> **EN**
> I hand it what I actually have. A PDF chapter. A photo of my handwritten notes.
> A voice memo I recorded while working. Mixed, unsorted, in whatever form they came in.
> Gemini 3.7 Flash reads across all of them at once — and finds where my own words
> and the textbook's words describe the same thing.
> Then it asks me what the materials can't tell it.

**JA（内容解説）**
手元にある実物をそのまま渡す。PDF、手書きノートの写真、作業中に録った音声メモ。
種類も順序もばらばらのまま。Gemini 3.7 Flash が**横断して**読み、
「自分の言葉」と「教科書の言葉」が同じものを指している箇所を見つける。
そのうえで、資料からは読み取れないことだけを訊き返してくる。

**狙い（Multimodal UX）**: 「対応形式が多い」ではなく「**分類せずに渡せる**」ことを見せる。
逆質問が**資料で埋まらなかった項目だけ**を突いている点に触れると、
スロット機構（第2層）の存在が伝わる。

**編集**: 取り込みは実測50〜90秒。**ここは早送りで畳む。**進行バーは残す。

ただし**最後の語彙の橋は等速で見せる**。取り込みが終わると、左の面いっぱいに
読み取った対応関係が1本ずつ架かる。

```
YOUR WORDS                          THE BOOK'S WORDS
the push-back you feel in the pan ⇄ myosin contraction
when the hiss turns to crackling  ⇄ Leidenfrost transition
```

**資料を分類せずに渡しただけで、自分の言い方と専門用語が結びついた**ことの証拠。
第3層（知識層）が何をしているかは、ここでしか目に見えない。

---

## 3. カリキュラム生成 — 0:52〜1:15

**画面**: 左に DAG が描かれる。ステップ数・所要分・依存の矢印

**操作**: 逆質問に答える → 生成

> **EN**
> What comes back isn't a list. It's a directed graph.
> Each step knows what it depends on, and why it sits where it sits.
> It put hands-on practice first — because I said I learn by doing,
> and because the exam I named puts forty-five percent of its marks there.
> The reasoning is written down, not implied.

**JA（内容解説）**
返ってくるのは箇条書きではなく**有向グラフ**。各ステップが前提を知っていて、
なぜその位置なのかを持っている。実践を先に置いたのは、
「手を動かして覚える」と答えたからであり、挙げた試験の配点の45%がそこにあるから。
**順序の根拠が文章として残る**。

**狙い（Innovation）**: 「AIが目次を作った」で終わらせない。
**依存関係**と**根拠**があることが、後の変異が意味を持つ前提になる。

---

## 4. 発話による変異 — 1:15〜1:42

**画面**: 「This chapter is too hard」と入力 → 地図が動く → 差分カードが出る

**操作**: 会話欄に負荷のシグナルを書いて送信

> **EN**
> Now I tell it something.
> Watch the map — not the chat.
> The step splits into an easier entry point and the harder part behind it.
> The old step drops out of the path, and everything downstream is rewired.
> And this is important: the screen only redraws when Firestore actually changes.
> The agent cannot claim a change it did not make.

**JA（内容解説）**
何かを伝える。**見るべきはチャットではなく地図**。
ステップが「易しい入口」と「その先」に分割され、元のステップは経路から外れ、
後続の依存が張り替わる。
そして重要な点 —— **画面が再描画されるのは、Firestore が実際に書き換わったときだけ**。
エージェントが「変更しました」と言っただけでは画面は1ミリも動かない。

**狙い（Architecture）**: ここで「言っただけ」と「やった」の区別を明示する。
審査員はデモの誇張を最も警戒する。**構造的に嘘がつけない**設計だと示すのが効く。

---

## 5. 答案による変異 ★核心 — 1:42〜2:22

**画面**: 理解度チェック → わざと的外れな答え → 採点 → 覆いを閉じる →
**地図が沈み、変わったステップだけが光る**

> 画面には根拠が名指しで出る。ナレーションと同じことを、画面も言っている。
>
> ```
> STRUCTURE CHANGED
> from your answers — before you said a word
> Split into smaller steps
> 9 steps → 10 steps
> ```
>
> この一行が場面5の主役。**言っていないのに変わった**ことが、
> 音声を消しても伝わる状態にしてある。

**操作**: ステップを開き、クイズに「I'm not sure」と答えて採点

> **EN**
> Here is what makes this different.
> I take a comprehension check. I answer badly — and I say nothing else.
> No complaint. No request. I don't tell it I'm struggling.
> Grading runs on Gemma 4. It doesn't return a score — it returns *which ideas I missed*.
> And that is enough. The curriculum rebuilds itself.
> A new step appears that teaches exactly the points I failed to reach.
> Because saying "this is too hard" requires knowing that it is.
> Most people don't know yet. Their answers know first.

**JA（内容解説）**
**ここが他と違うところ。**
理解度チェックを受け、わざと的外れに答える。そして**それ以外は何も言わない**。
不満も要望も伝えない。困っているとも言わない。
採点は Gemma 4。返すのは点数ではなく**どの要点を落としたか**。
それだけで十分で、カリキュラムが組み替わる。
落とした要点そのものを扱う易しいステップが新設される。

**なぜこれが効くのか** ——「難しすぎる」と言えるのは、難しいと**自覚できた人だけ**。
多くの人はまだ気づいていない。**答案の方が先に知っている。**

**狙い（Innovation 40%の本丸／Collaborative Partner 部門）**:
ここが「協働するパートナー」の定義そのもの。
指示待ちではなく、**言葉になる前の兆候を読んで先に動く**。
NotebookLM のクイズやフラッシュカードは測るだけで、資料もカリキュラムも変わらない。
その対比を審査員が自分で思いつく形にしておく。

**編集**: 採点は3.5〜8秒（ウォーム後）、見せ場は**11秒**。**ここは畳まず等速で見せる。**
一番の見せ場を早送りしない。

見せ場が長いのは意図的。**予期していない変化ほど、読む時間が要る**ため、
自分で言って変えた場合（場面4）の7秒より長く出るようにしてある。

---

## 6. 忘却による再浮上 ★核心 — 2:22〜2:50

**画面**: 復習（フラッシュカード）→「忘れた」を2枚 → **ステップが先頭に繰り上がる**

> 場面5と同じ形で、根拠だけが違う。**同じ機構に別の証拠が乗っている**ことが
> 画面の作りで分かる。
>
> ```
> STRUCTURE CHANGED
> from the cards you are forgetting
> Moved up in priority
> ```

**操作**: 復習モード → 答えを見る →「Forgot」を2回

> **EN**
> The same loop runs on time itself.
> Spaced-repetition cards. I forget two of them.
> The step I already finished comes back — promoted to the front of the path.
> Not because I asked. Because forgetting is evidence too.
> One signal for what I don't understand. One for what I no longer retain.
> Both rewrite the same graph.

**JA（内容解説）**
同じ環が**時間**に対しても回る。間隔反復のカードで2枚忘れる。
**一度終えたステップが、学習経路の先頭に戻ってくる。**
頼んだからではない。**忘れたという事実もまた証拠**だから。
「分かっていない」ことのシグナルと、「保てなくなった」ことのシグナル。
どちらも同じグラフを書き換える。

**狙い**: 5 と対になる。**理解の欠落と記憶の減衰**という2種類の証拠が、
同じ変異機構に乗っていることを示す。設計の一貫性は Architecture の評価にも効く。

---

## 7. 出力の多様さ — 2:50〜3:12

**画面**: スライド表示。図解（SVG）→ 挿絵 → 概念解説動画 → 音声ブリーフィング

**操作**: スライドに切り替え、生成済みのものを順に見せる

> **EN**
> The same knowledge comes out in whatever form fits.
> Diagrams drawn as vectors, so the labels stay readable at any size.
> Illustrations for recognition. Concept clips from Veo.
> An audio briefing for the walk to work.
> None of it is decoration — it all comes from the same graph.

**JA（内容解説）**
同じ知識が、場面に合う形で出てくる。
**ベクターの図解**（拡大しても文字が潰れない）、掴みのための**挿絵**、
Veo による**概念解説クリップ**、通勤中に聴ける**音声ブリーフィング**。
どれも飾りではなく、すべて同じグラフから生成されている。

**狙い（Best Multimodal UX）**: 入力だけでなく**出力もマルチモーダル**であることを示す。
「同じグラフから」と言い切るのが要点。バラバラの機能の寄せ集めに見せない。

**編集**: 生成は事前に済ませておく。ここは**テンポよく**。1つ5秒程度で切る。

---

## 8. アーキテクチャ — 3:12〜3:58

**画面**: アーキテクチャ図（`docs/architecture.svg`）を全画面

**操作**: 画面収録ではなく静止画。ナレーションに合わせて要素をハイライト

> **EN**
> Under it: the Agent Development Kit on Cloud Run, stateless.
> All state lives in Firestore — including the vector index for retrieval,
> using its native nearest-neighbour search, so there is no idle cluster to pay for.
> Every mutation is a schema-validated patch, checked for cycles before it is written.
> Grading falls back across three backends — local Gemma, Vertex, then Gemini —
> and the screen always shows which one actually answered.
> Not the one we hoped would.
> And every paid call reserves budget before it runs — per user and overall.
> A cost ledger, not an afterthought.
> Two signals repair the route. A third asks whether the route still reaches the goal.

**JA（内容解説）**
基盤は Cloud Run 上の **ADK**、ステートレス。
状態はすべて **Firestore**。検索用のベクトル索引も Firestore のネイティブ近傍検索で持つため、
**待機中も課金されるクラスタを抱えない**。
変異は**スキーマ検証済みのパッチ**で、書き込む前に閉路検査を通す。
採点は**ローカル Gemma → Vertex → Gemini** の3段フォールバック。
そして画面には、**実際に応答したバックエンド**が出る。期待した方ではなく。
さらに、**課金の伴う処理はすべて、走る前に枠を確保する**。利用者ごとにも全体にも
1日の上限があり、コストは後付けの対処ではなく台帳として持っている。

**狙い（Architecture 30% ／ Best Architectural Design）**:
「使った技術の列挙」にしない。**なぜそう選んだか**を各項目に1つずつ付ける。
特に「Vertex Vector Search を採らずに Firestore の近傍検索にした」のはコスト判断であり、
Production Readiness にも同時に効く。

---

## 9. 締め — 3:45〜4:00

**画面**: 地図に戻る。公開URLをテロップで出す

> **EN**
> It's live. Not a prototype behind a login.
> Other tools test you and report a score.
> Wayfinder rebuilds the plan from what your answers reveal —
> before you can put it into words.
> That's what it means to have a partner.

**JA（内容解説）**
**すでに公開されている。**ログインの向こうの試作品ではない。
他のツールはあなたを試して点数を返す。
Wayfinder は、**あなたの答案が明かしたもの**から計画を作り直す。
あなたがそれを言葉にできるより先に。
—— それが「パートナーがいる」ということ。

**狙い（Production Readiness）**: 最後に必ず「今すぐ触れる」と言う。
URL をテロップで出し、READMEとリポジトリの共有先も併記する。

---

# ナレーション全文（英語・読み上げ用）

> 読み上げ速度 150 wpm 想定で約 3分58秒。**余裕は2秒しかない。**
> 間を取りたい場合は、下の「削り順」に従って場面7を詰めること。
> **太字は強く読む箇所**。カッコ内は読まない。

**(1 / 0:00)**
Every learning tool gives you a plan. A course outline. A study roadmap. A curriculum.
And then it **never changes again** — no matter what happens to you while you follow it.
You get lost, and the map stays the same.
This is Wayfinder. **Its map redraws itself.**

**(2 / 0:22)**
I hand it what I actually have. A PDF chapter. A photo of my handwritten notes.
A voice memo I recorded while working. **Mixed, unsorted**, in whatever form they came in.
Gemini 3.7 Flash reads across all of them at once — and finds where my own words
and the textbook's words describe the same thing.
Then it asks me what the materials can't tell it.

**(3 / 0:52)**
What comes back isn't a list. It's a **directed graph**.
Each step knows what it depends on, and **why it sits where it sits**.
It put hands-on practice first — because I said I learn by doing,
and because the exam I named puts forty-five percent of its marks there.
The reasoning is written down, not implied.

**(4 / 1:15)**
Now I tell it something. **Watch the map — not the chat.**
The step splits into an easier entry point and the harder part behind it.
The old step drops out of the path, and everything downstream is rewired.
And this is important: the screen only redraws when **Firestore actually changes**.
The agent **cannot claim a change it did not make**.

**(5 / 1:42)**
Here is what makes this different.
I take a comprehension check. I answer badly — **and I say nothing else**.
No complaint. No request. I don't tell it I'm struggling.
Grading runs on Gemma 4. It doesn't return a score — it returns **which ideas I missed**.
And that is enough. **The curriculum rebuilds itself.**
A new step appears that teaches exactly the points I failed to reach.
Because saying "this is too hard" requires knowing that it is.
**Most people don't know yet. Their answers know first.**

**(6 / 2:22)**
The same loop runs on **time** itself.
Spaced-repetition cards. I forget two of them.
The step I already finished **comes back** — promoted to the front of the path.
Not because I asked. Because **forgetting is evidence too**.
One signal for what I don't understand. One for what I no longer retain.
Both rewrite the same graph.

**(7 / 2:50)**
The same knowledge comes out in whatever form fits.
Diagrams drawn as vectors, so the labels stay readable at any size.
Illustrations for recognition. Concept clips from Veo.
An audio briefing for the walk to work.
None of it is decoration — **it all comes from the same graph**.

**(8 / 3:12)**
Under it: the **Agent Development Kit** on **Cloud Run**, stateless.
All state lives in **Firestore** — including the vector index for retrieval,
using its native nearest-neighbour search, so there is **no idle cluster to pay for**.
Every mutation is a **schema-validated patch**, checked for cycles before it is written.
Grading falls back across three backends — local Gemma, Vertex, then Gemini —
and the screen always shows **which one actually answered**. Not the one we hoped would.
And **every paid call reserves budget before it runs** — per user and overall.
A cost ledger, **not an afterthought**.
Two signals repair the route. **A third asks whether the route still reaches the goal.**

**(9 / 3:58)**
**It's live.** Not a prototype behind a login.
Other tools test you and report a score.
**Wayfinder rebuilds the plan from what your answers reveal — before you can put it into words.**
That's what it means to have a partner.

---

# ナレーション全文（日本語・内容解説）

> 英語版と1対1で対応。日本語版を撮る場合はこのまま使える。
> 説明用の資料としても、これだけ読めば内容が分かるようにしてある。

**(1)** どの学習ツールも計画をくれます。講座の目次、学習ロードマップ、カリキュラム。
そして**それは二度と変わりません**。学ぶ側に何が起きようとも。
迷っても、地図はそのまま。—— Wayfinder は、**地図の方が描き直されます**。

**(2)** 手元にある実物をそのまま渡します。PDFの章、手書きノートの写真、
作業中に録った音声メモ。**種類も順序もばらばらのまま**。
Gemini 3.7 Flash がそれらを横断して読み、
「自分の言葉」と「教科書の言葉」が同じものを指している箇所を見つけます。
そのうえで、資料からは読み取れないことだけを訊き返してきます。

**(3)** 返ってくるのは箇条書きではなく、**有向グラフ**です。
各ステップが前提を知っていて、**なぜその位置なのか**を持っています。
実践を先に置いたのは、「手を動かして覚える」と答えたからであり、
挙げた試験の配点の45%がそこにあるから。順序の根拠が文章として残ります。

**(4)** 何かを伝えてみます。**見るべきはチャットではなく地図**です。
ステップが「易しい入口」と「その先」に分割され、元のステップは経路から外れ、
後続の依存が張り替わります。
そして重要な点 ——**画面が再描画されるのは、Firestore が実際に書き換わったときだけ**。
エージェントが「変更しました」と言っただけでは、画面は動きません。

**(5)** **ここが他と違うところです。**
理解度チェックを受け、わざと的外れに答えます。そして**それ以外は何も言いません**。
不満も要望も伝えない。困っているとも言わない。
採点は Gemma 4。返すのは点数ではなく、**どの要点を落としたか**。
それだけで十分で、**カリキュラムが組み替わります**。
落とした要点そのものを扱う、易しいステップが新設されます。
「難しすぎる」と言えるのは、難しいと**自覚できた人だけ**。
**多くの人はまだ気づいていません。答案の方が先に知っています。**

**(6)** 同じ環が、**時間**に対しても回ります。
間隔反復のカードで、2枚忘れます。
**一度終えたステップが、学習経路の先頭に戻ってきます。**
頼んだからではありません。**忘れたという事実もまた証拠**だからです。
「分かっていない」ことのシグナルと、「保てなくなった」ことのシグナル。
どちらも同じグラフを書き換えます。

**(7)** 同じ知識が、場面に合う形で出てきます。
拡大しても文字が潰れないベクターの図解。掴みのための挿絵。
Veo による概念解説クリップ。通勤中に聴ける音声ブリーフィング。
どれも飾りではなく、**すべて同じグラフから**生成されています。

**(8)** 基盤は Cloud Run 上の **ADK**、ステートレスです。
状態はすべて **Firestore**。検索用のベクトル索引も Firestore のネイティブ近傍検索で持つため、
**待機中も課金されるクラスタを抱えません**。
変異は**スキーマ検証済みのパッチ**で、書き込む前に閉路検査を通します。
採点は**ローカル Gemma → Vertex → Gemini** の3段フォールバック。
画面には、**実際に応答したバックエンド**が表示されます。期待した方ではなく。
そして、**課金の伴う処理はすべて、走る前に枠を確保します。**
利用者ごとにも全体にも1日の上限があり、コストは後付けではなく台帳として持っています。
**2つのシグナルが道を直します。3つ目は、その道がまだ目的に届くかを問い直します。**

**(9)** **すでに公開されています。**ログインの向こうの試作品ではありません。
他のツールはあなたを試して、点数を返します。
**Wayfinder は、あなたの答案が明かしたものから計画を作り直します。
あなたがそれを言葉にできるより先に。**
—— それが「パートナーがいる」ということです。

---

# 尺が超えたときの削り順

短くする必要が出たら、**上から順に**削る。5と6には手を付けない。

1. **場面7（出力の多様さ）を22秒→12秒** — 図解と音声だけ残す
2. **場面2（取り込み）を30秒→20秒** — 早送りを強める
3. **場面3（生成）を23秒→15秒** — 根拠の読み上げを1文に
4. **場面8（アーキテクチャ）を33秒→25秒** — フォールバックの説明を1文に

**場面5と6で合計68秒**。ここを確保したまま4分に収める。

---

# 撮ってはいけないもの

- **失敗した生成のリテイク** — 事前生成で回避する。待ち時間は編集で消せても、
  エラー画面は消せない
- **Ollama のコールドスタート** — 135秒。準備手順を必ず実行する
- **日本語が混じった英語画面** — EN に切り替えてから、既存カリキュラムは英語で作り直す
- **前のテイクの残骸** — テイクごとに `demo_reset.py --seed`

---

# 英語版の資料（収録で使うもの）

`samples/en/` に生成済み。日本語版は `samples/` にそのまま残してある。

| ファイル | 種別 | 中身 |
|---|---|---|
| `notes/note_01_stirfry.png` | 手書きノートの写真 | 「音が変わったら火を止める（sizzling → crackling）」 |
| `notes/note_02_mayo.png` | 同上 | 「分離したら卵黄を足す。なぜ戻るのか分からない」 |
| `notes/note_03_steak.png` | 同上 | 「押し返す強さで焼き加減を見る。温度計は使わない」 |
| `books/cooking_science_toc.pdf` | 書籍の目次 | 「タンパク質の変性温度」「ミオシンとアクチンの収縮域」 |
| `articles/low_temp_cooking.md` | 未読の記事 | 低温調理がなぜ失敗しにくいか |
| `notes/failure_memo.txt` | 失敗メモ | 日付つきの失敗の記録 |
| `audio/memo_01_chicken.wav` | 音声メモ 21.0秒 | 調理中の独り言。言い直しを含む |
| `audio/memo_02_teaching.wav` | 音声メモ 19.2秒 | 教室で答えられなかった質問 |

**翻訳ではなく作り直してある。** このデモの肝は「学習者自身の言葉」と
「教科書の言葉」が同じ現象を別語彙で指していることをエージェントが見つける点にあり、
日本語をそのまま訳すと語彙のずれが薄れてしまう。

英語でも意図的にずらしてある。

| ノート側（学習者の言葉） | 目次側（教科書の言葉） |
|---|---|
| when the sizzle turns to crackling | Water evaporation and the temperature plateau |
| judge doneness by how it pushes back | Contraction ranges of myosin and actin |
| if it splits, add another yolk | Mechanisms of emulsion breakdown and recovery |

語としては1つも重ならない。キーワード検索では結びつかず、意味で読まないと
対応が取れない。**ここが取り込みの見せ場**なので、逆質問が返ってきたときに
「自分の言葉と教科書の言葉が結びついた」箇所を画面で指せるようにしておく。

作り直す場合:

```
.\.venv\Scripts\python.exe scripts\make_fixtures_en.py      # ノート・PDF・記事
.\.venv\Scripts\python.exe scripts\make_audio_memo_en.py    # 音声メモ（TTS）
```
