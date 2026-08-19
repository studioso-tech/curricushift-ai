"""Cloud Run 上で動く FastAPI エントリポイント。

ステートレスに保ち、状態はすべて Firestore 側へ寄せる（疎結合構成）。

リアルタイム配信の設計:
    UI の再描画は **Firestore の実際の書き込みイベントだけ** が駆動する。
    エージェントの応答文は描画に一切影響させない。

    こうしておくと「エージェントが『変更しました』と言ったのにグラフが動かない」
    という状態が原理的に起こらない。逆に言えば、画面でノードが動いたことが
    そのまま Firestore が書き換わった証拠になる。

    Firestore の on_snapshot はバックグラウンドスレッドでコールバックする。
    そこから asyncio のキューへ受け渡し、SSE でブラウザへ流す。
"""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import local_tls

# Google のクライアントを import する前に呼ぶ必要がある
local_tls.apply()

from app import i18n  # noqa: E402
from app.config import settings  # noqa: E402
from app.firestore_client import (  # noqa: E402
    curriculum_ref,
    get_curriculum,
    list_nodes,
    nodes_ref,
    save_curriculum,
    save_nodes,
)
from app.graph_view import build_view  # noqa: E402
from app.schemas import (  # noqa: E402
    Curriculum,
    CurriculumStatus,
    IngestResult,
    QAPair,
)
from app.tools.mutate import mutate_graph  # noqa: E402

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="CurricuShift AI",
    description="散らかった知識ストリームを自己変異するカリキュラムへ変える協調エージェント",
    version="0.5.0",
)


# ---------------------------------------------------------------------------
# ヘルスチェック
# ---------------------------------------------------------------------------


@app.get("/api/healthz")
def healthz() -> dict:
    """ヘルスチェック。設定の読み込み確認も兼ねる。

    パスが `/healthz` ではなく `/api/healthz` なのは意図的。
    Cloud Run のフロントエンド（GFE）が `/healthz` を横取りしており、
    リクエストがコンテナに一度も到達せず Google の 404 ページが返る。
    ローカルでは正常に動くため、本番へ出して初めて分かる。
    """
    return {
        "status": "ok",
        "project": settings.project_id or "(unset)",
        "location": settings.location,
        "model": settings.gemini_model,
    }


# ---------------------------------------------------------------------------
# グラフ取得
# ---------------------------------------------------------------------------


def _build(curriculum_id: str) -> tuple[dict, bool]:
    """グラフのビューと、カリキュラムが存在するかを返す。"""
    curriculum = get_curriculum(curriculum_id)
    nodes = list_nodes(curriculum_id)
    view = build_view(nodes, title=curriculum.title if curriculum else "")
    view["curriculum_id"] = curriculum_id
    view["goal"] = curriculum.goal if curriculum else None
    return view, bool(curriculum or nodes)


def _view(curriculum_id: str) -> dict:
    """存在しなければ 404。単発取得用。"""
    view, exists = _build(curriculum_id)
    if not exists:
        raise HTTPException(status_code=404, detail=f"カリキュラム {curriculum_id} が見つかりません")
    return view


def _view_or_empty(curriculum_id: str) -> dict:
    """存在しなくても空のビューを返す。ストリーム用。

    SSE の中で 404 を投げると、レスポンス送信開始後の例外になって
    ASGI ごとクラッシュし、ブラウザ側は ERR_INCOMPLETE_CHUNKED_ENCODING で切れる。
    デモは「まだカリキュラムが無い状態」で画面を開くところから始まるため、
    ここで落ちるのは致命的。空を返して購読を維持し、投入されたら
    on_snapshot が発火して自然に埋まるようにする。
    """
    view, _ = _build(curriculum_id)
    return view


@app.get("/api/curricula/{curriculum_id}/graph")
def get_graph(curriculum_id: str) -> dict:
    """UI の初期描画用にグラフ全体を返す。"""
    return _view(curriculum_id)


# ---------------------------------------------------------------------------
# リアルタイム配信（Firestore on_snapshot → SSE）
# ---------------------------------------------------------------------------


@app.get("/api/curricula/{curriculum_id}/stream")
async def stream_graph(curriculum_id: str, request: Request) -> StreamingResponse:
    """ノードの変化を Server-Sent Events で流す。

    Firestore の on_snapshot は別スレッドから呼ばれるため、
    call_soon_threadsafe で asyncio のキューへ渡す。
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str] = asyncio.Queue()

    def on_snapshot(col_snapshot, changes, read_time) -> None:  # noqa: ANN001
        # ここは Firestore のバックグラウンドスレッド。
        # 重い処理はせず、ビューを組んでキューへ渡すだけにする。
        try:
            payload = json.dumps(_view_or_empty(curriculum_id), ensure_ascii=False)
        except Exception as exc:  # 表示層の失敗で購読ごと死なせない
            payload = json.dumps({"error": str(exc)}, ensure_ascii=False)
        loop.call_soon_threadsafe(queue.put_nowait, payload)

    watch = nodes_ref(curriculum_id).on_snapshot(on_snapshot)

    async def events():
        try:
            # 接続直後に現在の状態を1度流す（初期描画のため）
            yield f"data: {json.dumps(_view_or_empty(curriculum_id), ensure_ascii=False)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    # 中継プロキシに切られないための keep-alive
                    yield ": keep-alive\n\n"
                    continue
                yield f"data: {payload}\n\n"
        finally:
            watch.unsubscribe()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# 対話（ミューテーション）
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    utterance: str
    lang: str = i18n.DEFAULT


@app.post("/api/curricula/{curriculum_id}/chat")
def chat(curriculum_id: str, body: ChatRequest) -> dict:
    """学習者の発話を受け、必要ならグラフを書き換える。

    グラフの再描画はこのレスポンスではなく、Firestore の書き込みイベントを
    受けた SSE 側が行う。ここで返すのは表示用のメッセージだけ。
    """
    if not body.utterance.strip():
        raise HTTPException(status_code=400, detail="発話が空です")

    result = mutate_graph(curriculum_id, body.utterance, lang=i18n.normalize(body.lang))
    return {
        "mutated": result.mutated,
        "message": result.message,
        "mutation_type": result.patch.mutation_type.value,
        "trigger": result.patch.trigger.value,
        "node_count_before": result.node_count_before,
        "node_count_after": result.node_count_after,
        "changed_node_ids": result.changed_node_ids,
    }


# ---------------------------------------------------------------------------
# 資料の取り込みと初期カリキュラム生成
# ---------------------------------------------------------------------------


def _ingest_state_ref(curriculum_id: str):
    """取り込み結果の一時保存先。カリキュラム本体とは分ける。"""
    return curriculum_ref(curriculum_id).collection("state").document("ingest")


@app.post("/api/curricula/{curriculum_id}/ingest")
async def ingest(
    curriculum_id: str,
    files: list[UploadFile] = File(...),
    lang: str = Form(i18n.DEFAULT),
) -> dict:
    """散らかった資料を一括で受け取り、資料間の構造を抽出して逆質問を返す。

    ここがプロダクトの入口。個々の資料を要約するのではなく、
    資料「間」の対応関係（語彙が違うために検索では結びつかないもの）を見つけ、
    それを根拠にした逆質問を返す。

    取り込み結果はこの後の初期カリキュラム生成で使うため、
    サーバー側に一時保持する（ステートレスを保つため Firestore へ置く）。
    """
    from app.tools.ingest import ingest_multimodal
    from app.tools.socratic import socratic_probe

    if not files:
        raise HTTPException(status_code=400, detail="資料が1件も送られていません")

    tmpdir = Path(tempfile.mkdtemp(prefix="curricushift_"))
    paths: list[str] = []
    try:
        for upload in files:
            name = Path(upload.filename or "unnamed").name
            dest = tmpdir / name
            dest.write_bytes(await upload.read())
            paths.append(str(dest))

        lang = i18n.normalize(lang)
        result = ingest_multimodal(paths, lang=lang)
        probe = socratic_probe(result, lang=lang)

        # 取り込み結果を Firestore に置いて、次のリクエストで拾えるようにする。
        # Cloud Run はリクエストごとに別インスタンスになりうるため、
        # プロセス内メモリに持たせてはいけない。
        #
        # カリキュラム本体ではなく別ドキュメントに置くのは、
        # ingest_result が大きく、Curriculum のスキーマ外だから。
        # 本体に混ぜると save_curriculum のたびに巨大な JSON を書き直すことになる。
        _ingest_state_ref(curriculum_id).set(
            {
                "result": result.model_dump(mode="json"),
                "source_names": [Path(p).name for p in paths],
            }
        )
        save_curriculum(
            Curriculum(
                curriculum_id=curriculum_id,
                owner_uid="demo_user",
                title="（生成中）",
                status=CurriculumStatus.DRAFT,
            )
        )

        return {
            "curriculum_id": curriculum_id,
            "source_count": len(paths),
            "clusters": len(result.clusters),
            "cross_references": [
                {
                    "relation": x.relation,
                    "left": {"source": x.left.source_id, "locator": x.left.locator, "quote": x.left.quote},
                    "right": {"source": x.right.source_id, "locator": x.right.locator, "quote": x.right.quote},
                    "vocabulary_gap": x.vocabulary_gap,
                }
                for x in result.cross_references
            ],
            "learner_signals": result.learner_signals,
            "questions": [
                {
                    "id": q.question_id,
                    "text": q.text,
                    "options": q.answer_options,
                    "evidence": [
                        {"source": e.source_id, "locator": e.locator, "quote": e.quote}
                        for e in q.evidence
                    ],
                }
                for q in probe.questions
            ],
        }
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


class BuildRequest(BaseModel):
    answers: list[dict]  # [{"question": "...", "answer": "..."}]
    lang: str = i18n.DEFAULT


@app.post("/api/curricula/{curriculum_id}/build")
def build(curriculum_id: str, body: BuildRequest) -> dict:
    """逆質問への回答を受けて、初期カリキュラム（DAG）を生成し永続化する。"""
    from app.tools.plan import build_initial_curriculum, persist_curriculum

    snap = _ingest_state_ref(curriculum_id).get()
    data = snap.to_dict() if snap.exists else None
    if not data or "result" not in data:
        raise HTTPException(
            status_code=400,
            detail="先に資料を取り込んでください（/ingest）",
        )

    ingest_result = IngestResult(**data["result"])
    qa = [QAPair(question=a.get("question", ""), answer=a.get("answer", "")) for a in body.answers]

    plan = build_initial_curriculum(ingest_result, qa, lang=i18n.normalize(body.lang))
    _, nodes = persist_curriculum(
        plan, owner_uid="demo_user", curriculum_id=curriculum_id
    )

    return {
        "curriculum_id": curriculum_id,
        "title": plan.title,
        "goal": plan.goal,
        "persona": plan.persona.value,
        "ordering_rationale": plan.ordering_rationale,
        "node_count": len(nodes),
    }


# ---------------------------------------------------------------------------
# 概念解説動画（Veo）
# ---------------------------------------------------------------------------


@app.get("/api/curricula/{curriculum_id}/nodes/{node_id}/video")
def get_concept_video(curriculum_id: str, node_id: str, generate: bool = False):
    """ノードの概念解説動画を返す。

    Veo は秒課金なので、既定では **生成しない**。キャッシュがあれば返し、
    無ければ 404 と「生成可能かどうか」を返すだけにする。
    実際に生成するのは generate=true を明示したときだけ。

    UI 側のボタンを押した瞬間に課金が走る作りにしないための分離。
    """
    from app.tools.illustrate import cached_path, generate_concept_video, is_illustratable

    path = cached_path(node_id)
    if path.exists():
        return FileResponse(str(path), media_type="video/mp4")

    node = next((n for n in list_nodes(curriculum_id) if n.node_id == node_id), None)
    if node is None:
        raise HTTPException(status_code=404, detail=f"ノード {node_id} が見つかりません")

    if not generate:
        raise HTTPException(
            status_code=404,
            detail="この概念の解説動画はまだ生成されていません",
            headers={"X-Illustratable": "1" if is_illustratable(node) else "0"},
        )

    if not is_illustratable(node):
        raise HTTPException(
            status_code=400,
            detail=f"種別 {node.type.value} のノードは動画生成の対象外です",
        )

    video = generate_concept_video(node)
    return FileResponse(str(video.path), media_type="video/mp4")


@app.get("/api/curricula/{curriculum_id}/videos")
def list_concept_videos(curriculum_id: str) -> dict:
    """どのノードに動画があるか（および生成可能か）を返す。

    UI はこれを見て、再生ボタンを出すか生成ボタンを出すかを決める。
    """
    from app.tools.illustrate import cached_path, is_illustratable

    out = {}
    for node in list_nodes(curriculum_id):
        out[node.node_id] = {
            "available": cached_path(node.node_id).exists(),
            "illustratable": is_illustratable(node),
        }
    return out


# ---------------------------------------------------------------------------
# デモ用のシード
# ---------------------------------------------------------------------------


class SeedRequest(BaseModel):
    scenario: str = "cooking"


@app.post("/api/curricula/{curriculum_id}/seed")
def seed(curriculum_id: str, body: SeedRequest) -> dict:
    """デモ用のカリキュラムを投入し直す（何度でも実行できる）。

    実際の取り込みパイプライン（ingest → probe → build）は 50 秒前後かかるため、
    UI の動作確認やデモのリハーサルではこちらを使う。
    """
    from app.demo_seed import SCENARIOS

    if body.scenario not in SCENARIOS:
        raise HTTPException(
            status_code=400,
            detail=f"未知のシナリオ: {body.scenario}（利用可能: {', '.join(SCENARIOS)}）",
        )

    title, goal, nodes = SCENARIOS[body.scenario]()

    for existing in list_nodes(curriculum_id):
        nodes_ref(curriculum_id).document(existing.node_id).delete()

    save_curriculum(
        Curriculum(
            curriculum_id=curriculum_id,
            owner_uid="demo_user",
            title=title,
            goal=goal,
            status=CurriculumStatus.ACTIVE,
        )
    )
    save_nodes(curriculum_id, nodes)
    return {"curriculum_id": curriculum_id, "node_count": len(nodes), "scenario": body.scenario}


@app.delete("/api/curricula/{curriculum_id}")
def delete_curriculum(curriculum_id: str) -> dict:
    """デモ後の後片付け。"""
    deleted = 0
    for node in list_nodes(curriculum_id):
        nodes_ref(curriculum_id).document(node.node_id).delete()
        deleted += 1
    curriculum_ref(curriculum_id).delete()
    return {"deleted_nodes": deleted}


# ---------------------------------------------------------------------------
# 静的ファイル（UI）。API ルートより後に mount する。
# ---------------------------------------------------------------------------

if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
