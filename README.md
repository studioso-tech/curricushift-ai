# CurricuShift AI

> Transforming messy knowledge streams into a living, self-mutating curriculum.

散らかった知識ストリーム（講義PDF・手書きノートの写真・音声メモ）を取り込み、ソクラテス式の
問いかけで学習者の前提知識を引き出しながら、カリキュラムを **DAG（有向非巡回グラフ）** として
構築し、対話のたびにその構造自体を組み替え続ける協調エージェント。

**Google All Things Agentic Hackathon** — The Collaborative Partner トラック応募作品。

---

## Status

Phase 1（基盤構築）進行中。詳細は「開発マスタスケジュール」を参照。

| Phase | 内容 | 状態 |
|---|---|---|
| 1 | 基盤構築（GCP設定・スキーマ・エージェント雛形） | 進行中 |
| 2 | マルチモーダル取り込み | 未着手 |
| 3 | Socratic対話・初期DAG生成 | 未着手 |
| 4 | DAGミューテーションエンジン（核心機能） | 未着手 |
| 5 | UI実装 | 未着手 |
| 6 | マルチモーダル拡張（Veo） | 未着手 |
| 7 | 統合テスト・本番検証 | 未着手 |
| 8 | 提出物作成 | 未着手 |
| 9 | 最終提出 | 未着手 |

---

## Architecture

```
[Messy Data Stream] (PDF / 画像 / 音声 / URL)
         │
         ▼
[1. Multimodal Synthesis]  ingest_multimodal()      … Gemini 大規模コンテキスト
         │
         ▼
[2. Socratic Partner Loop] socratic_probe()         … 前提知識・目的を逆質問
         │
         ▼
[3. DAG Mutation Engine]   mutate_graph()           … 構造化パッチをFirestoreへ差分コミット
         │
         ▼
[Firestore Realtime State] ⇄ [Interactive Roadmap UI]
```

### 技術スタック

| レイヤー | 採用技術 | 役割 |
|---|---|---|
| Agent Core | Gemini 3.5 | 資料の大規模コンテキスト処理、対話、グラフ構造のJSON出力 |
| Agent Framework | Google ADK (Agent Development Kit) | 対話ループ制御、ツール呼び出し、状態管理 |
| Backend | Cloud Run + FastAPI | ステートレスなエージェントAPI実行環境 |
| State Store | Cloud Firestore | DAG構造・ノード完了状態・ユーザープロファイルのリアルタイム同期 |
| Retrieval | Vertex AI Vector Search | 資料チャンクからの補足資料ピンポイント抽出 |

**設計上の中核**: カリキュラムを文字列やMarkdownではなく、状態を持つDAGとしてFirestoreに永続化し、
対話ターンごとに**差分パッチ**として部分更新する。ミューテーションはJSON Schemaで構造化出力を
強制するため、「エージェントが説明しただけで実際にはグラフが変わっていない」状態が起こらない。

---

## Data Model (Firestore)

| コレクション | 内容 |
|---|---|
| `users/{uid}` | 学習persona、フラストレーション検知回数、希望ペース |
| `curricula/{cid}` | カリキュラム本体（所有者・元資料・状態） |
| `curricula/{cid}/nodes/{nid}` | 学習ノード（タイトル・種別・難易度・前提条件・想定時間） |
| `curricula/{cid}/mutations/{mid}` | ミューテーション履歴（監査ログ・巻き戻し用） |

ノードをサブコレクションに分離しているのは、UI側がリアルタイムリスナーで**個々のノード変化だけ**を
購読し、グラフ全体を再取得せずに再描画するため。

スキーマ定義の実体は [`app/schemas.py`](app/schemas.py)。

---

## Setup

> TODO(Phase 8): 再現手順を実機で1から検証して確定する。以下は暫定。

### 1. 前提

- Python 3.11+
- `gcloud` CLI（認証済み）
- Google Cloud プロジェクト（課金有効）

### 2. GCP セットアップ

```powershell
# API 有効化・Firestore 作成
.\scripts\setup_gcp.ps1 -ProjectId <YOUR_PROJECT_ID>
```

### 3. ローカル実行

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env    # 値を埋める
uvicorn app.main:app --reload
```

### 4. Cloud Run デプロイ

```powershell
# TODO(Phase 7): デプロイ手順を確定
```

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

## Demo Scenarios

4本のシナリオで同一の変異エンジンが動作することを確認する（デモ動画では1本を採用）。

| # | ドメイン | 変異のトリガー |
|---|---|---|
| 1 | ADKマルチエージェント開発 | 技術的難易度への負荷 |
| 2 | 料理の暗黙知の体系化 | 学習目的の変化（理解→伝達） |
| 3 | 旅行商品の設計 | 外部の期日制約 |
| 4 | AIガバナンス | 知識源そのものの更新（エージェント自律） |

---

## License

TODO(Phase 8)
