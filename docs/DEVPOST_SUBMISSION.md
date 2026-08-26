# Devpost 応募内容（案）

All Things Agentic Hackathon / プロジェクトID 1149053
このファイルは**入力用の原稿**です。Devpost の各欄にそのまま貼れる形で並べてあります。

---

## 1. Project overview

### Project name（60字以内）

```
Wayfinder
```

### Elevator pitch（200字以内）

```
Every study plan is written once and never changes again. Wayfinder rebuilds the plan from what your answers reveal — before you can put it into words.
```

151 字。

---

## 2. Project details

### Video demo link

```
https://www.youtube.com/watch?v=9ZUPGWITCVk
```

3分49秒。2026-08-26 に撮り直した版。**旧版（`69tnYPXPT0s`）は非公開にしてある。**
差し替えの理由は次の3点。

- ヒヤリング先行フロー（テーマ→出口→前提知識→資料の有無）に画面が変わっていた
- 場面8に GCP の実画面（Cloud Run のリビジョンとログ、Firestore の nodes と vocabulary）を追加
- 採点者の表示が `vertex-gemma` になり、ナレーションの「Grading runs on Gemma 4」と一致した
  （旧版は Vertex の共有枠が 429 で混雑し `gemini` へ落ちていた）

### "Try it out" links

```
https://curricushift-ey72bv777a-uc.a.run.app
https://github.com/studioso-tech/curricushift-ai
```

### Built with（タグ）

```
google-adk, gemini, gemma, veo, cloud-run, firestore, vertex-ai,
python, fastapi, server-sent-events, pydantic, playwright, google-cloud
```

### About the project（Markdown）

```markdown
## The problem

Every learning tool gives you a plan. A course outline. A study roadmap.
A curriculum. And then it never changes again — no matter what happens to
you while you follow it. You get lost, and the map stays the same.

Tools that *do* test you — including the best of them — report a score and
stop there. The quiz measures. The plan does not move.

## What Wayfinder does

Wayfinder takes whatever material you actually have — a PDF chapter, a photo
of handwritten notes, a voice memo you never played back — mixed and
unsorted. It reads across all of it at once and finds where **your** words
and the **book's** words describe the same thing:

    "judge doneness by how it pushes back"  ⇄  Contraction ranges of myosin and actin
    "if it splits, add another yolk"        ⇄  Lecithin as a surfactant

Then it builds a directed graph — not a list — where each step knows what it
depends on and why it sits where it sits.

**And then the plan keeps moving.** Three different signals rewrite it:

| Signal | What it reads | Example |
|---|---|---|
| What you say | your own words | "this part is too hard" |
| **What you reveal** | **quiz answers, forgotten cards** | **you missed 3 specific points** |
| Where you head | pace vs deadline, mastery across the path | you are 40% over budget |

The second one is the point. Grading runs on **Gemma 4** and does not return
a score — it returns *which ideas you missed*. That alone is enough to split a
step into an easier entry point and the harder part behind it.

Because saying "this is too hard" requires knowing that it is.
**Most people don't know yet. Their answers know first.**

The same loop runs on time itself: forget two spaced-repetition cards and the
step you already finished is promoted back to the front of the path. Not
because you asked. Because forgetting is evidence too.

## How we built it

Four layers, one engine.

- **L1 Dialogue** — `ingest_multimodal` reads every format at once, then asks
  back only what the materials cannot answer.
- **L2 Logic** — `mutate_graph()` is the single mutation engine. All three
  signals feed it. Every mutation is a schema-validated patch, checked for
  broken references and cycles **on the merged graph** before it is written.
  A failing patch is repaired, never written.
- **L3 Knowledge** — a vocabulary book built from the learner's own material,
  plus Firestore-native KNN retrieval. Every generated step is anchored back
  to a real quote — matched in code, not merely requested in a prompt.
- **L4 Output** — the agent decides the medium per step. Not by unit price: a
  relationship is a diagram; a change over time is a clip. To choose video it
  must state what a still cannot convey. If it cannot, it does not get video.

**Google ADK on Cloud Run, stateless.** All state lives in Firestore,
including the 1536-dim vector index — we rejected Vertex AI Vector Search on
cost, because an idle endpoint bills whether or not anyone is learning.
The browser subscribes to Firestore through SSE, so **the screen only redraws
when Firestore actually changes.** The agent cannot claim a change it did not
make.

Grading falls back across three backends — local Gemma 4 → Vertex MaaS →
Gemini — and the screen shows **which one actually answered**, not the one we
hoped would.

Every paid call reserves budget **before** it runs, per learner and overall,
in a Firestore transaction. A cost ledger, not an afterthought.

## Challenges we ran into

**The agent lied in its own history.** When we let the model pick the
mutation trigger, it wrote "the learner said it was hard" for mutations
nobody had spoken about. We now keep speech and observed evidence in separate
prompt sections and set the trigger from the caller's fact, not the model's
choice.

**Two gates disagreed.** The judgment layer decided a hands-on step needed
video; a much older type-based rule inside the generator rejected it and
returned 500. We had built the deciding layer and left the old rule in place.
The judgment now lives in exactly one place.

**Generated media evaporated.** Diagrams and illustrations were written to
the container's local disk. With `min-instances=0`, a few idle minutes wiped
them — and the cost ledger meant the learner would be **charged again** for
the same diagram. They now persist to Cloud Storage with local disk as a
cache in front.

**The product's key moment was invisible.** The mutation — the whole thesis —
showed up as a step counter ticking from 9 to 10 and one line of 12px text.
We found this by looking at recorded frames, not by reading code. The map now
dims, the changed steps glow, and the panel names the evidence:
*"from your answers — before you said a word."*

## What we learned

Inspecting rendered frames — not trusting "it completed" reports — is what
found five real defects. Every one of them passed its tests.

And a design rule we now believe: **a condition that assumes it will be
resolved will run away when it isn't.** Our checkpoint layer kept trimming
the curriculum because trimming did not fix the deadline overrun. It needed a
cooldown, not a better threshold.

## What's next

Per-learner cost caps are in place; the next step is charging generation to
the learner (IAP credits or bring-your-own-key) so the system can be handed
to someone other than its author without the author paying for their study.
```

---

## 3. Additional info

| 項目 | 記入内容 |
|---|---|
| Submitter Type | **Individuals**（個人。チームメイトなし） |
| Country of residence | Japan |
| Which Category | **Collaborative Partner** |
| Project start date | **08-19-26**（GCP構築・Phase 1 着手日） |
| Code repo URL | `https://github.com/studioso-tech/curricushift-ai` |
| Reproducible Testing instructions in README? | **現状 No。README 仕上げ後に Yes** |
| Hosted project URL | `https://curricushift-ey72bv777a-uc.a.run.app` |
| Testing instructions（非公開） | 下記参照 |
| Google SDK | **Agent Development Kit (ADK)**、Google GenAI SDK |
| Google Cloud Services | **Cloud Run、Firestore** |
| Architecture diagram | `media/demo_takes/cuts_final/cut_08_architecture.png` |
| Google AI Models | Gemini 3.7 Flash / Gemma 4 / Veo 3.1 Fast / gemini-3.1-flash-lite-image / gemini-3.1-flash-tts-preview |
| Startup Excellence | **応募しない**（法人資格が無いため要件を満たさない） |
| 記事リンク（任意） | 未公開 |
| SNS 投稿（任意） | 未投稿 `#AllThingsAgentic Hackathon` |

### Testing instructions（審査員向け・非公開欄）

```
No credentials needed — the app is publicly reachable.

  https://curricushift-ey72bv777a-uc.a.run.app

Fastest path to the core behaviour (about 3 minutes):

1. Open the URL. Switch to EN with the toggle at the top right.
2. Type a learning goal, then attach the sample materials from
   `samples/en/` in the repo (mixed PDF / images / .wav / .txt — hand them
   over unsorted, that is the point). Ingestion takes 50-90 seconds.
3. When the map appears, Shift+click any step and choose
   "Check your understanding".
4. Answer badly on purpose — "I am not sure" is enough — and grade it.
   Say nothing else. Do not tell the agent you are struggling.
5. Close the overlay. The map dims and the changed steps glow, with the
   reason named: "from your answers — before you said a word."

The step counter and the graph both change because Firestore changed.
Nothing on screen is drawn from the agent's reply text.

To see the forgetting signal instead, open "Review", flip two cards from the
same step and press "Forgot" on both.
```

---

## 4. Devpost フォームの入力状況

**このファイルは原稿。実際に入力済みかどうかは、この節で管理する。**
会話で決めたことをここへ書き戻さないと、次に読んだとき「要判断」のまま見えて
同じことを訊き直すことになる（実際にそうなった）。

| ページ | 状態 |
|---|---|
| Project overview | **保存済み** |
| Project details | **保存済み**。ただし動画URLは旧版のはずなので `9ZUPGWITCVk` へ差し替えが要る |
| Additional info | **未完了**。接続断で入力が失われたまま。上の表を見ながら再入力する |

### 残っている作業

1. **動画URLの差し替え** — `https://www.youtube.com/watch?v=9ZUPGWITCVk`
2. **Additional info の再入力** — 上の「3. Additional info」の表のとおり
3. **画像のアップロード** — `media/submission/wayfinder_thumbnail.png`（1350x900、3:2）と
   `wayfinder_architecture.png`
4. **最終 Submit**
5. 旧動画 `69tnYPXPT0s` の削除（現在は非公開。新版の公開確認済みなので削除可）

### 解決済み（2026-08-26）

- ~~**動画に GCP 画面が無い**~~ → 場面8に Cloud Run とFirestore の実画面を4枚挿入
- ~~**README の再現手順**~~ → Quickstart（Prerequisites 〜 Deploy）が揃っている。「Yes」でよい
- ~~**リポジトリの共有**~~ → リポジトリは Public。個別共有は不要
- ~~**採点者の表示がナレーションと食い違う**~~ → `vertex-gemma` で撮り直し済み
