# CurricuShift AI

> Transforming messy knowledge streams into a living, self-mutating curriculum.

散らかった知識ストリーム（講義PDF・手書きノートの写真・音声メモ）を取り込み、ソクラテス式の
問いかけで学習者の前提知識を引き出しながら、カリキュラムを **DAG（有向非巡回グラフ）** として
構築し、対話のたびにその構造自体を組み替え続ける協調エージェント。

**Google All Things Agentic Hackathon** — The Collaborative Partner トラック応募作品。

---

## Status

Phase 9（最終提出）進行中。詳細は「開発マスタスケジュール」を参照。

| Phase | 内容 | 状態 |
|---|---|---|
| 1 | 基盤構築（GCP設定・スキーマ・エージェント雛形） | 完了 |
| 2 | マルチモーダル取り込み・検索層 | 完了 |
| 3 | Socratic対話・初期DAG生成 | 完了 |
| 4 | DAGミューテーションエンジン（核心機能） | 完了 |
| 5 | UI実装（DAG可視化・チャット・リアルタイム同期） | 完了 |
| 6 | マルチモーダル拡張（Veo） | 完了 |
| 7 | 統合テスト・本番検証 | 完了 |
| 8 | 提出物作成（アーキテクチャ図・収録手順・README） | 完了 |
| 9 | 最終提出（デモ動画撮影・Devpost提出） | 進行中 |

---

## Architecture

図版: [`docs/architecture.svg`](docs/architecture.svg)

```
[Messy Input] PDF / 手書きノートの写真 / 音声メモ / 記事
         │
         ▼
[1] ingest_multimodal()        資料「間」の対応関係を抽出（個々の要約は返さない）
         │
         ▼
[2] socratic_probe()           資料上の根拠を必ず持つ逆質問を最大2件
         │
         ▼
[3] build_initial_curriculum() 回答を構造に反映した初期DAGを生成
         │
         ▼
[4] mutate_graph()             発話のシグナルでグラフ構造そのものを書き換える  ★核心
         │
         ▼  形式検査 → 参照検査 → 合成後の閉路・空グラフ検査
[Firestore] curricula/{cid}/nodes  ──on_snapshot──▶ SSE ──▶ [Roadmap UI]
```

UI の再描画は **Firestore の書き込みイベントだけ**が駆動する。チャット応答では一切
描画しない。したがって画面でノードが動いたこと自体が、状態が書き換わった証拠になる。

### 技術スタック

| レイヤー | 採用技術 | 役割 |
|---|---|---|
| Agent Core | Gemini 3.7 Flash | 資料の大規模コンテキスト処理、対話、グラフ構造のJSON出力 |
| Agent Framework | Google ADK (Agent Development Kit) | 対話ループ制御、ツール呼び出し、状態管理 |
| Backend | Cloud Run + FastAPI | ステートレスなエージェントAPI実行環境 |
| State Store | Cloud Firestore | DAG構造・ノード完了状態・ユーザープロファイルのリアルタイム同期 |
| Retrieval | Firestore ネイティブ・ベクトル検索 + gemini-embedding-2 | 資料チャンクからの補足資料ピンポイント抽出 |
| Concept Video | Veo 3.1 Fast | 抽象概念ノードの解説アニメーション自動生成 |
| 資料生成（開発用） | Gemini 2.5 Flash TTS | テスト用の音声メモ生成 |

ハッカソン要件は「Gemini 3.5 以上」。`models.list()` で実機確認したところ
`gemini-3.5-pro` は存在せず、3.5 以上は flash 系のみだったため、最新の
`gemini-3.7-flash` を採用している。

検索は当初 Vertex AI Vector Search を予定していたが、インデックス・エンドポイントの
常時起動により待機中も課金が発生する。ハッカソン期間中ずっと立てておくとクレジットを
圧迫し、デモ本番前に枯渇するリスクがあるため、待機コストがゼロの Firestore
ネイティブ・ベクトル検索を採用した。`app/retrieval.py` の `search()` は
バックエンドに依存しないため、必要なら差し替えられる。

**設計上の中核**: カリキュラムを文字列やMarkdownではなく、状態を持つDAGとしてFirestoreに永続化し、
対話ターンごとに**差分パッチ**として部分更新する。ミューテーションはJSON Schemaで構造化出力を
強制するため、「エージェントが説明しただけで実際にはグラフが変わっていない」状態が起こらない。

---

## Data Model (Firestore)

| コレクション | 内容 |
|---|---|
| `users/{uid}` | 学習persona、フラストレーション検知回数、希望ペース |
| `curricula/{cid}` | カリキュラム本体（所有者・元資料・目的・状態） |
| `curricula/{cid}/nodes/{nid}` | 学習ノード（タイトル・種別・状態・難易度・前提条件・想定時間・優先度） |
| `curricula/{cid}/chunks/{id}` | 資料チャンクと埋め込みベクトル（1536次元） |
| `curricula/{cid}/mutations/{mid}` | ミューテーション履歴（監査ログ・巻き戻し用） |
| `curricula/{cid}/state/ingest` | 取り込み結果の一時保持（本体スキーマを汚さないため分離） |

ノードをサブコレクションに分離しているのは、UI側がリアルタイムリスナーで**個々のノード変化だけ**を
購読し、グラフ全体を再取得せずに再描画するため。

スキーマ定義の実体は [`app/schemas.py`](app/schemas.py)。

---

## Setup

> Phase 1 時点で実機検証済み。Phase 8 でクリーンな環境から再検証して確定する。

### 1. 前提

- Python 3.11+
- `gcloud` CLI（認証済み）
- Google Cloud プロジェクト（課金有効）

### 2. GCP セットアップ

```powershell
# API 有効化（Cloud Run / Firestore / Vertex AI 他）と Firestore データベース作成
.\scripts\setup_gcp.ps1 -ProjectId <YOUR_PROJECT_ID>
gcloud auth application-default login
gcloud auth application-default set-quota-project <YOUR_PROJECT_ID>
```

### 3. ローカル実行

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env    # GOOGLE_CLOUD_PROJECT を埋める

# TLS 傍受を行うアンチウイルスが入っている環境のみ（無ければ自動でスキップされる）
.\scripts\make_ca_bundle.ps1

.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

`curl http://localhost:8000/api/healthz` で設定の読み込みを確認できる。

### 4. Cloud Run デプロイ

```powershell
# 初回のみ: Artifact Registry のリポジトリを作る
gcloud artifacts repositories create curricushift `
  --repository-format=docker --location=us-central1 --project=<PROJECT_ID>

# 初回のみ: 実行サービスアカウントに権限を付ける
#   （既定の Compute Engine SA を使う場合）
$sa = "<PROJECT_NUMBER>-compute@developer.gserviceaccount.com"
foreach ($role in @("roles/datastore.user","roles/aiplatform.user","roles/storage.objectAdmin")) {
  gcloud projects add-iam-policy-binding <PROJECT_ID> `
    --member="serviceAccount:$sa" --role=$role --condition=None
}

# ビルドとデプロイ
$img = "us-central1-docker.pkg.dev/<PROJECT_ID>/curricushift/app:v1"
gcloud builds submit --tag $img --project=<PROJECT_ID>

gcloud run deploy curricushift --image=$img `
  --region=us-central1 --project=<PROJECT_ID> `
  --no-allow-unauthenticated `
  --timeout=3600 --min-instances=0 --max-instances=3 --memory=1Gi --cpu=1 `
  --set-env-vars="GOOGLE_CLOUD_PROJECT=<PROJECT_ID>,GOOGLE_CLOUD_LOCATION=us-central1,GOOGLE_GENAI_LOCATION=global,GEMINI_MODEL=gemini-3.7-flash,EMBEDDING_MODEL=gemini-embedding-2,GOOGLE_GENAI_USE_VERTEXAI=TRUE,FIRESTORE_DATABASE=(default)"
```

`--timeout=3600` は SSE を長時間つないだままにするため。既定の 300 秒だと
リアルタイム購読が5分ごとに切れる。

`--no-allow-unauthenticated` で非公開にしている。認証なしで公開すると、
`/api/.../chat` が誰でも叩ける状態になり Gemini の課金が無防備になるため。
動作確認は認証付きのプロキシ経由で行う。

```powershell
gcloud run services proxy curricushift --region=us-central1 --project=<PROJECT_ID> --port=8081
# → http://127.0.0.1:8081 でアクセスできる
```

### 開発環境に関する注意

開発機に **Norton 等の SSL/TLS スキャン**が入っている場合、Google API への通信が
再署名され、gRPC（Firestore）と HTTPS（OAuth）が別々の理由で失敗する。
`scripts/make_ca_bundle.ps1` と [`app/local_tls.py`](app/local_tls.py) がこれを吸収する
（証明書検証は無効化していない。詳細はモジュールの docstring 参照）。
Cloud Run 上では `certs/` が存在しないため自動的に no-op になる。

---

## Environment Variables

`.env.example` を参照。

| 変数 | 用途 |
|---|---|
| `GOOGLE_CLOUD_PROJECT` | GCPプロジェクトID |
| `GOOGLE_CLOUD_LOCATION` | リージョン（既定: `us-central1`） |
| `GEMINI_MODEL` | 使用するGeminiモデルID |
| `FIRESTORE_DATABASE` | Firestoreデータベース名（既定: `(default)`） |

---

## Tests

各フェーズの合格判定は実インフラ・実資料に対して走らせる（モックを使わない）。

```powershell
.\.venv\Scripts\python.exe scripts\make_fixtures.py      # テスト資料の生成
.\.venv\Scripts\python.exe scripts\make_audio_memo.py    # 音声メモの生成（Gemini TTS）

.\.venv\Scripts\python.exe scripts\test_ingest.py        # Phase 2: 資料間の対応関係の検出
.\.venv\Scripts\python.exe scripts\test_retrieval.py     # Phase 2: 語彙が違っても引き当てられるか
.\.venv\Scripts\python.exe scripts\test_phase3.py        # Phase 3: 逆質問→初期DAG→永続化のE2E
.\.venv\Scripts\python.exe scripts\test_phase4.py        # Phase 4: 4シナリオの変異トリガー
```

`test_phase3.py` は取り込み結果を `.cache/` に保存して再利用する。
資料を変更したときは `--refresh` を付けて取り込み直す。

デモ収録の状態リセット:

```powershell
.\.venv\Scripts\python.exe scripts\demo_reset.py          # 空にする（資料投入から撮る）
.\.venv\Scripts\python.exe scripts\demo_reset.py --seed   # 初期カリキュラムを投入（変異だけ撮る）
```

収録手順は [`docs/DEMO_RUNBOOK.md`](docs/DEMO_RUNBOOK.md)。

### 実装上の落とし穴（記録）

**構造化出力で必ず出させたいフィールドに既定値を置かない。**
Pydantic で `Field(default_factory=list)` を付けると、生成される JSON Schema 上で
そのフィールドが optional になる。するとモデルは最も生成コストの高いフィールドを
丸ごと省略してくることがある。実際に `InitialCurriculumPlan.nodes` で発生し、
`finish_reason=STOP` のまま `nodes` キー自体が無いレスポンスが返って、
タイトルと根拠だけでノードが0件のカリキュラムが生成された。

**空のグラフは検証を素通りする。**
空集合は数学的には非巡回なので、閉路検出だけではノード0件のグラフを弾けない。
`app/graph.py` の `find_issues` は空グラフを明示的にエラーとして扱う。

**パッチ単体の検証では不十分。合成後のグラフを検証する。**
パッチに含まれる node_id が全て実在していても、既存グラフと合成した結果に
閉路が生まれることがある（例: 既に A→B→C がある状態で C→A の辺を足す）。
`mutate_graph` は必ず適用後の全ノードに対して `find_issues` を通す。

**「状態が変わったのに画面が変わらない」を疑う。**
`PROMOTE_PRIORITY` は Firestore の priority を確かに書き換えるが、
前提条件を持つノードは依存関係の層構造の上では動けない。層だけを描いていると
「最優先に繰り上げました」と言われて画面が一切変わらない、という
事実と表示の乖離が起きる（実際に発生した）。
依存関係は縦の層で、推奨着手順はノード上の番号バッジで、別々に見せる。
差分検出のシグネチャにも `order` を含める必要がある。

**SSE と `--reload` は相性が悪い。**
長時間つなぎっぱなしの SSE があると uvicorn の graceful shutdown が
「Waiting for connections to close」で止まり、リロードもサーバー停止もできなくなる。
`--timeout-graceful-shutdown` を必ず指定する。Cloud Run でもインスタンス終了が
遅延する要因になる。

**Veo は秒課金。押した瞬間に課金が走る作りにしない。**
動画生成 API は既定では生成せず、キャッシュがあれば返し、無ければ 404 を返す。
実際に生成するのは `generate=true` を明示したときだけ。
UI は「生成済みのノードにだけ再生ボタンを出す」ため、画面操作から
偶発的に課金が発生しない。加えて以下を守っている。

- 同じノードで二度生成しない（ローカルキャッシュ）
- 1リクエストの秒数上限（`MAX_DURATION_SECONDS`）
- 生成対象を抽象概念ノード（concept / theory）に限定
- 生成のたびに `media/cost_log.jsonl` へ概算費用と累計を追記

単価表 `VEO_USD_PER_SECOND` はモデル変更時に必ず更新すること。
放置すると概算費用が実費と乖離してログが意味を失う。

**Cloud Run では `/healthz` がフロントエンドに横取りされる。**
`/healthz` へのリクエストはコンテナに一度も到達せず、Google の 404 ページが返る
（Cloud Run のログにアクセス記録すら残らない）。ローカルでは正常に動くため、
本番へ出して初めて分かる。ヘルスチェックは `/api/healthz` に置いている。

**Cloud Run の未認証アクセスは 403 ではなく 404。**
`--no-allow-unauthenticated` のサービスに認証なしでアクセスすると、
サービスの存在を秘匿するため 404 が返る。デプロイ失敗と見分けが付きにくい。

**ユーザー資格情報では Cloud Run 用の ID トークンを作れない。**
`gcloud auth print-identity-token --audiences=<URL>` はサービスアカウントでないと
audience を指定できず、素の ID トークンは audience 不一致で弾かれる（やはり 404）。
`gcloud run services proxy` を使う。

**enum に「該当なし」を用意する。**
`MutationType.NO_CHANGE` が無いと、モデルは相槌に対しても「何か変えなければ」と
考えて不要なミューテーションを捏造する。同様に `MutationTrigger.NONE` が無いと、
変更していないのに実在するトリガー名（「ペース変更要求」等）が履歴に記録され、
監査ログに事実と異なる記述が残る。

## Demo Scenarios

4本のシナリオで同一の変異エンジンが動作することを確認する（デモ動画では1本を採用）。

| # | ドメイン | 変異のトリガー |
|---|---|---|
| 1 | ADKマルチエージェント開発 | 技術的難易度への負荷 |
| 2 | 料理の暗黙知の体系化 | 学習目的の変化（理解→伝達） |
| 3 | 旅行商品の設計 | 外部の期日制約 |
| 4 | AIガバナンス | 知識源そのものの更新（エージェント自律） |

---

## Documents

| 文書 | 内容 |
|---|---|
| [`docs/PROPOSAL.md`](docs/PROPOSAL.md) | 企画書。審査基準への対応、設計判断、変更理由 |
| [`docs/DEMO_RUNBOOK.md`](docs/DEMO_RUNBOOK.md) | デモ動画の収録手順（実測秒数入りの台本） |
| [`docs/architecture.svg`](docs/architecture.svg) | アーキテクチャ図 |

---

## License

MIT License. 詳細は [`LICENSE`](LICENSE) を参照。
