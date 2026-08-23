# デモ動画 撮影指示書（ADK実行用）

**Wayfinder** / Google All Things Agentic Hackathon
撮影 = ADK（ブラウザ操作＋画面収録）／ 編集 = 手元（各カットとアーキ図を合成）

> この文書は**操作の指示書**である。ナレーション本文は
> 「2026_0821_Wayfinder デモ動画 シナリオ＆ナレーション」を参照。
> ここには「何をクリックし、何を待ち、何が出れば成功か」だけを書く。

---

## 0. 撮影前に必ず読む — 構成上の制約

### 制約1：事前生成物はノードIDに紐づく

図解・挿絵・概念動画は `media/visuals/{node_id}.svg` のようにIDで保存される。
**収録中にカリキュラムを作り直すと新しいIDが振られ、既存のキャッシュは一切効かない。**

現在キャッシュ済み（日本語版カリキュラムのID）:

```
n_protein_window   → 図解 / 挿絵 / 概念動画
n_mayo_emulsion    → 図解
```

英語で作り直すと、これらは**使えなくなる**。

### 制約2：Veo と音声は収録中に待てない

| 生成 | 所要 | 収録中に回せるか |
|---|---|---|
| 図解（SVG） | 約5秒 | **回せる。むしろ生で見せた方が良い** |
| 挿絵（画像） | 約4秒 | **回せる** |
| 概念動画（Veo） | **約66秒** | 回せない。事前生成が必須 |
| 音声ブリーフィング | **数分** | 回せない。事前生成が必須 |

### したがって、撮影は3段構えにする

```
[段階A] 素材づくり（カメラを回さない）
   └ 英語でカリキュラムを作り、Veo と音声を先に生成させる

[段階B] 本番カリキュラムでの収録（カット4〜9）
   └ 段階Aで作った状態のまま撮る。キャッシュが効く

[段階C] 取り込みの収録（カット1〜3）
   └ 別のカリキュラムIDを使い、空の状態から撮る
```

**段階Cを最後に回すのが要点。**先に取り込みを撮ると、段階Bのために
もう一度作り直すことになり、キャッシュがまた無効になる。

---

## 1. 環境の準備

### 1-1. ブラウザ

| 項目 | 値 | 理由 |
|---|---|---|
| ウィンドウ | **1440 × 900 以上** | 幅1100px未満だと右下の先生役マスコットが出ない |
| 表示倍率 | 100% | 文字サイズが台本の想定と変わる |
| URL | `https://curricushift-ey72bv777a-uc.a.run.app` | |
| 収録範囲 | ブラウザのウィンドウのみ | アドレスバー・ブックマークは映さない |

### 1-2. 生成上限を一時的に上げる

段階Aで Veo（$0.90）を含む生成を行うため、既定の上限に当たる。

```bash
gcloud run services update curricushift --region=us-central1 --project=curricushift-ai-249973 --update-env-vars=DAILY_USD_PER_SUBJECT=3,DAILY_USD_GLOBAL=3
```

**撮影後に必ず戻す**（`=1.00,=10.00`）。

### 1-3. Ollama を温める

採点の初回は135秒。カット5で引くと確実に事故になる。

```bash
ollama run gemma4:e4b
```

`>>>` が出たら **必ず一度 `ok` と打って返答させる**。表示だけではモデルは載っていない。
その後 `/bye` で抜けてよい（常駐は続く）。

---

## 2. 画面の要素一覧（ADKが参照する）

CSSセレクタと、英語表示での見える文字。**どちらでも特定できるようにしてある。**

> **本番画面（curricushift-00010-dcg）で全項目を実測して一致を確認済み**（2026-08-21）。
> ノード7個の状態で、Shift+クリックによる詳細パネルの表示、
> 各モードの文字、接続表示 `Firestore live` まで確認した。

| 要素 | セレクタ | 見える文字（EN） |
|---|---|---|
| 言語切替（英語へ） | `.lang-toggle button[data-lang="en"]` | `EN` |
| 最初から | `#reset` | `Start over` |
| 接続表示 | `#conn` | `Firestore live`（緑） |
| 入力欄 | `#input` | placeholder: `Type a message, or attach your materials` |
| 送信 | `#send` | `Send` |
| 添付（クリップ） | `#attach` | title: `Attach materials` |
| **ファイル入力（隠し）** | `#picker` | — |
| 表示モード：地図 | `#stage-mode button[data-mode="map"]` | `Map` |
| 表示モード：スライド | `#stage-mode button[data-mode="slide"]` | `Slides` |
| 表示モード：復習 | `#stage-mode button[data-mode="cards"]` | `Review`（**注**: 残数バッジを含み `Review 4` のように見える。文字で拾うなら「前方一致」にすること） |
| 復習の残数バッジ | `#due-badge` | 数字 |
| 音声を聴く | `#briefing` | `Listen to today's steps` |
| 地図のノード | `#canvas .node` | ステップ名 |
| 差分カード（変異時） | `#diff` | 変更の説明 |
| 先生役マスコット | `#tutor` | （画像） |
| カリキュラム名 | `#cur-title` | 未作成なら `No curriculum yet` |
| スライド送り | `.slide .nav-btn[data-step="1"]` | `›` |
| 図解を作る | `.slide-actions button` | `Create the diagram` |
| 挿絵を作る | `.slide-actions button` | `Create the illustration` |
| カードをめくる | `#cards [data-card="flip"]` | `Show the answer` |
| 忘れた | `#cards [data-rate="forgot"]` | `Forgot` |
| 覚えていた | `#cards [data-rate="knew"]` | `Knew it` |

### 詳細パネル（ノードを Shift+クリックで開く）

| 要素 | 見える文字（EN） |
|---|---|
| 理解度チェックを開く | `Check your understanding` |
| 答案の入力欄 | placeholder: `Explain it in your own words` |
| 採点する | `Grade this` |
| 採点中 | `Grading…` |
| 結果（部分正解） | `Almost there` |
| 落とした要点 | `Points you missed` |
| 採点者 | `graded by vertex-gemma` |
| **変異の告知** | `Your answers changed the curriculum` |
| 詳細を閉じる | `Close` |

**詳細パネル内のボタン（実測・上から）**: `Check your understanding` / `Close`。
会話欄側には `This part is too hard` / `I already know this` / `A deadline came up` /
`My goal changed` の申告ボタンがある（カット4で使ってもよい）。

---

## 3. ADKへの操作上の注意（ここを外すと撮影が止まる）

### 3-1. 添付は「クリック」ではなく「ファイルを直接入れる」

`#attach` をクリックするとOSのファイル選択ダイアログが開く。**これはブラウザ自動化から操作できない。**
隠しファイル入力に直接セットすること。

```
setInputFiles('#picker', [
  'samples/en/notes/note_01_stirfry.png',
  'samples/en/notes/note_02_mayo.png',
  'samples/en/notes/note_03_steak.png',
  'samples/en/books/cooking_science_toc.pdf',
  'samples/en/articles/low_temp_cooking.md',
  'samples/en/notes/failure_memo.txt',
  'samples/en/audio/memo_01_chicken.wav',
  'samples/en/audio/memo_02_teaching.wav',
])
```

画面上は添付が並んで見えるので、**クリップを押す動作だけ演技として撮り、
実際のファイル投入は裏で行う**のでもよい。

### 3-2. 「Start over」は確認ダイアログが出る

`#reset` を押すと `confirm()` が出る。**自動で受諾する設定が必要。**
受諾しないと処理が進まず、待ち続けることになる。

### 3-3. ノードのクリックは2種類ある

| 操作 | 起きること |
|---|---|
| 普通にクリック | **スライド表示**へ切り替わる |
| **Shift+クリック** | **詳細パネル**が開く（理解度チェックはここ） |

カット5では **Shift+クリック** を使うこと。

### 3-4. 待ち方は「時間」ではなく「画面の変化」で

秒数で待つと、遅い日に取りこぼす。次の条件で待つこと。

| 待つもの | 条件 | 目安 |
|---|---|---|
| 取り込み完了 | 会話欄に逆質問（選択肢ではないエージェント発言）が出る | 50〜90秒 |
| カリキュラム生成 | `#canvas .node` が1つ以上出現 | 20〜35秒 |
| 変異の完了 | `#diff` が `hidden` でなくなる | 5〜10秒 |
| クイズ出題 | 設問テキストが出る | 8〜15秒 |
| 採点完了 | `graded by` が出る | 4〜10秒 |
| 変異（採点由来） | `Your answers changed the curriculum` が出る | 採点後さらに15〜25秒 |
| 図解生成 | `.slide-visual svg` が出現 | 4〜8秒 |
| カード生成 | `.cards-pos` に `1 / 4` が出る | 8〜15秒 |

---

# 段階A：素材づくり（カメラは回さない）

**目的**: 英語のカリキュラムを作り、Veo と音声を先に生成しておく。

| # | 操作 | 完了条件 |
|---|---|---|
| A-1 | `demo_reset.py`（**--seed を付けない**）を実行 | 「投入なし」と表示 |
| A-2 | `?c=demo` を開き、`EN` に切り替え | 画面が英語 |
| A-3 | 学習テーマを入力: `I want to explain my cooking instincts to my students` | **出口**を訊かれる |
| A-3a | 自由文で回答: `I want to teach this to my students, not just get better at it myself.` | **前提知識**を訊かれる |
| A-3b | 自由文で回答: `I've been cooking by feel for years, but I can't explain the science behind why any of it works.` | 「資料はありますか」を訊かれる |
| A-3c | ボタン `I have some material` を押す（自由文で答えると資料なし経路に倒れる） | 資料を求める応答 |
| A-4 | 英語資料8点を投入（3-1参照） | 逆質問が2問出る |
| A-5 | 逆質問に回答（下記「回答文」参照） | ノードが7〜8個描かれる |
| A-6 | **ステップ1をスライドで開き、図解と挿絵を生成** | 両方表示される |
| A-7 | **ステップ1の詳細から概念動画を生成**（約66秒） | 動画が再生できる |
| A-8 | **`Listen to today's steps` を押して音声を生成**（数分） | 再生できる |
| A-9 | この状態を**壊さない**。以降リセット禁止 | |

### A-5 の回答文（そのまま貼る）

> 逆質問は毎回文言が変わる。趣旨が合っていればよい。

1問目（目的・到達点を訊かれたら）:
```
I teach a small cooking class. I want to be able to explain the science behind
the timing I judge by feel, so my students can reproduce it without years of practice.
```

2問目（前提知識・進め方を訊かれたら）:
```
No formal food science background. I learn by doing, so I would rather start with
something I can try in the kitchen than with theory.
```

---

# 段階B：本番カリキュラムでの収録（カット4〜9）

段階Aの状態のまま、`?c=demo` で撮る。

---

## カット B-1 ／ 出力ファイル `cut_04_mutation_speech.mp4`
### 対応：シナリオ 場面4（発話による変異）／ 尺 27秒

**前提**: 地図表示。ノードが7〜8個。差分カードは出ていない。

**収録開始** → 以下を実行

| # | 操作 |
|---|---|
| 1 | 地図全体が見える状態で 2秒静止 |
| 2 | `#input` に `This theory section is too heavy and I am about to give up. Please break it down.` と入力（**1文字ずつ打つ**。貼り付けは味気ない） |
| 3 | `#send` をクリック |
| 4 | `#diff` が出るまで待つ（5〜10秒） |
| 5 | 差分カードとノードの動きを 5秒撮る |

**成功の確認**
- `#diff` にステップ数の変化（例 `7 → 9`）が出ている
- 地図のノードが増えている、または並びが変わっている
- **変わらないノードが沈み、変わったノードだけが浮かんでいる**

**撮り直す条件**
- `#diff` が出ない（変異が起きなかった）→ 文言を変えて再試行
- ノードが1つも動かない

**収録終了**

---

## カット B-2 ／ `cut_05_mutation_quiz.mp4` ★最重要
### 対応：場面5（答案による変異）／ 尺 40秒

**前提**: 地図表示。差分カードは消えている（7秒で自動的に消える）。

| # | 操作 |
|---|---|
| 1 | 任意のステップを **Shift+クリック**（詳細パネルが開く） |
| 2 | `Check your understanding` をクリック |
| 3 | 設問が出るまで待つ（8〜15秒） |
| 4 | 答案欄に `I am not sure. I have never really thought about why.` と入力 |
| 5 | `Grade this` をクリック |
| 6 | `graded by vertex-gemma` が出るまで待つ |
| 7 | **`Your answers changed the curriculum` が出るまで待つ**（さらに15〜25秒） |
| 8 | 詳細パネルを閉じる（自動で地図に戻る） |
| 9 | 組み替わった地図を 5秒撮る |

**成功の確認（すべて必要）**
- `Points you missed` に落とした要点が並んでいる
- `graded by vertex-gemma` と表示（**Vertex側で採点された証拠**）
- `Your answers changed the curriculum` と変更理由が出ている
- 地図に**新しいステップが増えている**
- 元のステップが参照資料（薄い表示）に落ちている

**撮り直す条件**
- `graded by ollama` と出た → 本番ではなくローカルに繋がっている。URLを確認
- 変異が起きない → 答案が良すぎた。もっと的外れに答える
- `Points you missed` が空 → 採点が失敗している

**編集の指示**: **この40秒は等速。早送りしない。**待ち時間も含めて見せる。

---

## カット B-3 ／ `cut_06_mutation_forgetting.mp4` ★最重要
### 対応：場面6（忘却による再浮上）／ 尺 28秒

| # | 操作 |
|---|---|
| 1 | `Review` をクリック |
| 2 | カードが無ければ `Create cards for "..."` をクリック（8〜15秒） |
| 3 | `1 / 4` が出るのを確認 |
| 4 | `Show the answer` をクリック → 裏面が出る（1秒静止） |
| 5 | `Forgot` をクリック |
| 6 | 次のカードで `Show the answer` → `Forgot` |
| 7 | **`A step you were forgetting is back on the path` が出るまで待つ**（15〜25秒） |
| 8 | 自動で地図に戻る。繰り上がったステップを 5秒撮る |

**成功の確認**
- 2枚目の `Forgot` の後に、**自動的に地図表示へ切り替わる**
- 会話欄に `A step you were forgetting is back on the path` と理由が出ている
- 対象のステップが**学習経路の先頭に来ている**

**撮り直す条件**
- 2枚目で何も起きない → 同じステップのカードを2枚忘れていない可能性。カードのステップ名を確認

---

## カット B-4 ／ `cut_07_multimodal.mp4`
### 対応：場面7（出力の多様さ）／ 尺 22秒

**前提**: 段階Aで図解・挿絵・動画・音声を生成済み。**キャッシュで即時表示される。**

| # | 操作 |
|---|---|
| 1 | `Slides` をクリック |
| 2 | 図解（SVG）が大きく出た状態で 4秒 |
| 3 | 右上の挿絵に寄る（またはそのまま）4秒 |
| 4 | `›` で次のステップへ送る 3秒 |
| 5 | 概念動画を再生 5秒 |
| 6 | `Listen to today's steps` を押して音声を再生 4秒 |

**成功の確認**
- 図解の文字が**潰れずに読める**（ベクターであることの証明）
- どれも**待ち時間なく即座に**表示される
- 右下に先生役マスコットが立っている

**撮り直す条件**
- `Creating…` と出て待たされる → 事前生成ができていない。段階Aへ戻る

**編集の指示**: 1要素5秒程度でテンポよく切る。

---

## カット B-5 ／ `cut_09_closing.mp4`
### 対応：場面9（締め）／ 尺 8秒

| # | 操作 |
|---|---|
| 1 | `Map` に戻す |
| 2 | 地図全体をゆっくり 8秒撮る（操作しない） |

**編集の指示**: ここに公開URLをテロップで重ねる。

---

# 段階C：取り込みの収録（カット1〜3）

**別のカリキュラムID `?c=take_a` を使う。**段階Bの状態を壊さないため。

URL: `https://curricushift-ey72bv777a-uc.a.run.app/?c=take_a`

---

## カット C-1 ／ `cut_01_opening.mp4`
### 対応：場面1（問題提起）／ 尺 22秒

**前提**: `?c=take_a` にカリキュラムが無い状態（初回アクセスならそのまま）

| # | 操作 |
|---|---|
| 1 | **ページを読み込む瞬間から収録を開始** |
| 2 | オープニング（マスコットが大きく出る）が **2.6秒**表示され、フェードで消える |
| 3 | `Start from the conversation on the right` の画面のまま 15秒静止 |

**成功の確認**
- マスコットが**大きく**出てからフェードする（一瞬で消えたら失敗）
- 右上の `Firestore live` が**緑**
- 左上に `Wayfinder AI` と `Read the signals. Change the course.`

**撮り直す条件**
- マスコットが出ずにいきなり地図が出た → `?c=take_a` にカリキュラムが残っている。`Start over` を押す
- `Connecting…` のまま緑にならない → 再読み込み

---

## カット C-2 ／ `cut_02_ingest.mp4`
### 対応：場面2（資料の取り込み）／ 尺 30秒（実時間は50〜90秒。編集で早送り）

> **2026-08-23〜**: テーマ送信の直後は「資料を求める応答」ではなく、
> **出口・前提知識のヒヤリング2問**が先に挟まる。この2問に答えてから
> 初めて「資料はありますか」に進み、資料の添付フローに入る。

| # | 操作 |
|---|---|
| 1 | 選択肢ではなく `#input` に自分で入力する: `I want to explain my cooking instincts to my students` |
| 2 | `#send` |
| 3 | **出口**を訊かれる。選択肢は押さず `#input` に自分で入力: `I want to teach this to my students, not just get better at it myself.` → `#send` |
| 4 | **前提知識**を訊かれる。同じく自由文で入力: `I've been cooking by feel for years, but I can't explain the science behind why any of it works.` → `#send` |
| 5 | **「資料はありますか」**を訊かれる。ここは**必ずボタンを押す**（`I have some material`）——自由文で答えると資料なし経路に倒れる |
| 6 | **クリップ（`#attach`）を押す動作を撮る** |
| 7 | 英語資料8点を投入（3-1の方法） |
| 8 | 添付が会話欄に**8個並ぶ**のを撮る（**種類がばらばらなことが見えるように**） |
| 9 | `#send` |
| 10 | 逆質問が出るまで待つ（50〜90秒） |
| 11 | 逆質問を 5秒撮る |

**成功の確認**
- 添付一覧に **PNG・PDF・MD・TXT・WAV が混在**して見えている
- 逆質問が**2問**返っている
- 逆質問が資料の中身に触れている（例: `Your notes show ongoing kitchen trials...`）

**編集の指示（追加）**: 手順3〜5のヒヤリング2問は、取り込み待ちと同じ早送り区間に含めてよい。
ナレーションは資料を渡す場面に別トラックで当てるため、尺の同期には影響しない。

**撮り直す条件**
- エラーが出た → **エラー画面は編集で消せない。必ず撮り直す**

**編集の指示**: 待ち時間は早送りで畳む。**進行表示は残す**（何かが動いている感じを消さない）。

---

## カット C-3 ／ `cut_03_build.mp4`
### 対応：場面3（カリキュラム生成）／ 尺 23秒

| # | 操作 |
|---|---|
| 1 | 逆質問1問目に回答（段階A-5の回答文と同じ） |
| 2 | 2問目に回答 |
| 3 | `#canvas .node` が出るまで待つ（20〜35秒） |
| 4 | 地図が描かれる様子を 8秒撮る |
| 5 | 上部の `N steps` `N min` が出ているのを撮る |
| 6 | **順序の根拠（`ordering_rationale`）が書かれた応答**を 5秒撮る |

**成功の確認**
- ノードが**7個以上**、依存の矢印が引かれている
- 会話欄に**なぜその順序なのか**の説明文が出ている
- ステップ名が**英語**

---

# 4. 撮影後にやること

| # | 作業 |
|---|---|
| 1 | 生成上限を戻す（`DAILY_USD_PER_SUBJECT=1.00,DAILY_USD_GLOBAL=10.00`） |
| 2 | `?c=take_a` のデータを削除（`Start over` を押す） |
| 3 | 各カットのファイルを編集側へ渡す |

---

# 5. 編集側（Code）で行うこと

| 素材 | 用途 |
|---|---|
| `cut_01` 〜 `cut_09` | 本編 |
| `docs/architecture.svg` | **場面8（3:12〜3:52）で全画面表示**。静止画にナレーションを重ねる |
| ナレーション音声 | 別ドキュメントの英語原稿を読み上げ |

**つなぐ順序**

```
cut_01_opening → cut_02_ingest → cut_03_build → cut_04_mutation_speech
→ cut_05_mutation_quiz → cut_06_mutation_forgetting → cut_07_multimodal
→ [architecture.svg 静止画 40秒] → cut_09_closing
```

**尺の配分**（合計 4分00秒）

| カット | 尺 | 実時間 | 編集 |
|---|---|---|---|
| 01 | 22秒 | 22秒 | そのまま |
| 02 | 30秒 | 50〜90秒 | **早送りで畳む** |
| 03 | 23秒 | 30〜45秒 | 早送り |
| 04 | 27秒 | 15〜20秒 | 静止を足す |
| **05** | **40秒** | 40〜60秒 | **等速。触らない** |
| **06** | **28秒** | 30〜45秒 | **等速。触らない** |
| 07 | 22秒 | 25秒 | 軽く詰める |
| 08 | 40秒 | — | 静止画 |
| 09 | 8秒 | 8秒 | テロップ重ね |

**4分を超えたときの削り順**: 07 → 02 → 03 → 08。**05と06には手を付けない。**

---

# 6. 撮ってはいけないもの

- **エラー画面** — 待ち時間は編集で消せるが、エラーは消せない。出たら撮り直す
- **Ollama のコールドスタート** — 1-3 の準備を必ず実行
- **日本語が混じった英語画面** — `EN` に切り替えてから資料を投入すること。
  途中で切り替えると、既に生成された内容は日本語のまま残る
- **`graded by ollama`** — 本番ではなくローカルに繋がっている証拠
- **前のテイクの残骸** — カット1で地図が既に出ていたら、それは残骸
