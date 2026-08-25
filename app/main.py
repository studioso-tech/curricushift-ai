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
import logging
import uuid
from contextlib import asynccontextmanager, contextmanager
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

from app import i18n, knowledge, ledger  # noqa: E402
from app.config import settings  # noqa: E402
from app.firestore_client import (  # noqa: E402
    curriculum_ref,
    purge_curriculum,
    get_curriculum,
    list_nodes,
    nodes_ref,
    save_curriculum,
    save_nodes,
    save_user,
)
from app.graph_view import build_view  # noqa: E402
from app.schemas import (  # noqa: E402
    Curriculum,
    CurriculumStatus,
    IngestResult,
    QAPair,
    UserProfile,
)
from app.tools.mutate import mutate_graph  # noqa: E402
from app.tools.slots import analyze_slots  # noqa: E402

logger = logging.getLogger("curricushift.main")

STATIC_DIR = Path(__file__).resolve().parent / "static"

@asynccontextmanager
async def lifespan(_: FastAPI):
    """起動時にローカル Gemma を温めておく。

    background=True なので起動自体は止めない。Ollama が居ない環境
    （Cloud Run）では何もせず即座に返る。
    """
    from app import gemma

    gemma.warmup(background=True)
    yield


app = FastAPI(
    lifespan=lifespan,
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


# ---------------------------------------------------------------------------
# 課金の伴う処理の入口
# ---------------------------------------------------------------------------


def _subject(request: Request) -> str:
    """「誰の使用か」を決める。

    今は認証が無いので、画面が localStorage で持つ匿名IDを見る。
    無ければ接続元IPに落とす。IPは共有されることがあるので精度は落ちるが、
    IDを消して回る使い方に対してはこちらの方が効く。

    課金を導入する際は、ここを RevenueCat の app_user_id に差し替えれば足りる。
    """
    anon = request.headers.get("X-Wayfinder-User", "").strip()
    if anon:
        return f"anon:{anon[:64]}"
    fwd = request.headers.get("X-Forwarded-For", "")
    ip = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")
    return f"ip:{ip}"


@contextmanager
def spend(request: Request, kind: str, *, curriculum_id: str = "", node_id: str = ""):
    """枠を先に確保し、成功したら台帳へ記録する。

    生成してから記録すると、上限を越えた分を後追いで知ることになる。
    失敗した生成で利用者の枠を食わせないよう、例外時は必ず返す。
    """
    subject = _subject(request)
    try:
        amount = ledger.reserve(subject, kind)
    except ledger.BudgetExceeded as exc:
        # 429。使いすぎなのか全体が詰まっているのかで、画面の言い方が変わる。
        raise HTTPException(
            status_code=429,
            detail=(
                "本日の生成上限に達しました。明日またお試しください。"
                if exc.scope == "subject"
                else "本日の全体上限に達しました。時間をおいてお試しください。"
            ),
            headers={"X-Budget-Scope": exc.scope},
        ) from exc

    try:
        yield subject
    except Exception:
        ledger.release(subject, amount)
        raise
    ledger.record(subject, kind, amount, curriculum_id=curriculum_id, node_id=node_id)


@app.get("/api/usage")
def get_usage(request: Request, day: str | None = None) -> dict:
    """本日の使用状況。運用の確認と、画面に残量を出すため。"""
    return {"global": ledger.usage(day), "you": ledger.subject_usage(_subject(request), day)}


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


def _index_evidence(curriculum_id: str, result) -> int:
    """取り込み結果をベクトル索引へ流し込む。

    索引の対象は「資料からの引用（evidence の quote）」と「クラスタの要約」。
    どちらも出どころが分かる短文なので、後から「あなたの資料のここ」と
    示すのに使える。生の資料本文をそのまま入れないのは、
    画像・音声には本文が無く、扱いが揃わないため。

    埋め込みは1件ずつの API 呼び出しになるので、件数の上限を設ける。
    ここを無制限にすると取り込みが目に見えて遅くなる。
    """
    from app import retrieval

    MAX_CHUNKS = 40
    seen: set[str] = set()
    chunks: list[retrieval.Chunk] = []

    def add(text: str, source_id: str, locator: str) -> None:
        text = (text or "").strip()
        if len(text) < 12 or text in seen or len(chunks) >= MAX_CHUNKS:
            return
        seen.add(text)
        chunks.append(
            retrieval.Chunk(
                chunk_id=f"c{len(chunks):03d}",
                text=text,
                source_id=source_id or "unknown",
                locator=locator or "",
            )
        )

    for cluster in result.clusters:
        add(f"{cluster.title}\n{cluster.summary}", "cluster", cluster.cluster_id)
        for e in cluster.evidence:
            add(e.quote, e.source_id, e.locator)
    for x in result.cross_references:
        add(x.left.quote, x.left.source_id, x.left.locator)
        add(x.right.quote, x.right.source_id, x.right.locator)

    if not chunks:
        return 0
    try:
        return retrieval.index_chunks(curriculum_id, chunks)
    except Exception as exc:  # 索引が作れなくても本体は動くべき
        logging.getLogger("curricushift").warning("ベクトル索引の構築に失敗: %s", exc)
        return 0


class TopicRequest(BaseModel):
    topic: str
    lang: str = i18n.DEFAULT


@app.post("/api/curricula/{curriculum_id}/topic")
def set_topic(curriculum_id: str, body: TopicRequest) -> dict:
    """学習テーマを受け取る。会話の最初の一手。

    テーマは学習スロットの goal そのものなので、専用の入れ物を作らず
    goal を先に埋める。資料を読む前に目的が分かっていると、
    取り込みの時点で「何のための資料か」を踏まえて読める。

    ラチェットで統合するので、後の分析が空を返してもここで得た目的は消えない。
    """
    topic = body.topic.strip()
    if not topic:
        raise HTTPException(status_code=400, detail="学習テーマが空です")

    slots = knowledge.load_slots(curriculum_id)
    slots.goal = topic
    knowledge.save_slots(curriculum_id, slots)

    return {
        "curriculum_id": curriculum_id,
        "goal": slots.goal,
        "slots_missing": slots.missing(),
    }


class UploadSessionRequest(BaseModel):
    filename: str
    content_type: str = "application/octet-stream"


@app.post("/api/curricula/{curriculum_id}/upload-session")
def create_upload_session(curriculum_id: str, body: UploadSessionRequest, request: Request) -> dict:
    """大きな資料（音声など）を Cloud Run を経由せず GCS へ直送するための入口。

    Cloud Run のリクエストサイズ上限（32MB）は、経由させない限り回避できない。
    ここで発行するのはバケットへの一回限りの書き込み許可証（resumable upload
    session）で、ブラウザはこれを使って直接 GCS へ PUT する。
    """
    from app import media_store

    safe_name = Path(body.filename or "upload").name
    blob_name = f"{curriculum_id}/{uuid.uuid4().hex}_{safe_name}"
    session_uri = media_store.create_upload_session(
        blob_name, body.content_type, origin=request.headers.get("origin")
    )
    if session_uri is None:
        raise HTTPException(status_code=503, detail="アップロード用の保管庫が使えません")

    return {
        "upload_url": session_uri,
        "gcs_uri": f"gs://{media_store.BUCKET}/{media_store.UPLOAD_PREFIX}/{blob_name}",
        "filename": safe_name,
    }


@app.post("/api/curricula/{curriculum_id}/ingest")
async def ingest(
    curriculum_id: str,
    files: list[UploadFile] = File(default_factory=list),
    gcs_files: str = Form("[]"),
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

    try:
        gcs_items = json.loads(gcs_files) if gcs_files else []
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="gcs_files が不正な形式です")

    if not files and not gcs_items:
        raise HTTPException(status_code=400, detail="資料が1件も送られていません")

    tmpdir = Path(tempfile.mkdtemp(prefix="curricushift_"))
    paths: list[str] = []
    source_names: list[str] = []
    try:
        for upload in files:
            name = Path(upload.filename or "unnamed").name
            dest = tmpdir / name
            dest.write_bytes(await upload.read())
            paths.append(str(dest))
            source_names.append(name)

        # ブラウザから直接 GCS へ送った資料は URI だけを受け取る。
        # ここではダウンロードしない（すれば直送した意味が消える）。
        for item in gcs_items:
            paths.append(item["gcs_uri"])
            source_names.append(Path(item.get("filename", item["gcs_uri"])).name)

        lang = i18n.normalize(lang)

        # 先に学習テーマを受け取っていれば、資料を読む前に渡す。
        # 何のための資料かが分かっていると、拾うべき対応関係が絞れる。
        topic = knowledge.load_slots(curriculum_id).goal
        result = ingest_multimodal(paths, lang=lang, topic=topic)

        # --- 第3層（知識層）を構築する ---------------------------------
        # 語彙の対応関係を使い捨てにせず辞書として残す。
        # これがあると以後の生成が「学習者自身の言葉」で書かれる。
        book = knowledge.build_vocabulary(result)
        knowledge.save_vocabulary(curriculum_id, book)

        # 資料から読み取れる範囲でスロットを埋める。埋まらなかった項目を
        # 逆質問で狙う。ラチェットで統合し、後の分析で空に戻らないようにする。
        slots = knowledge.load_slots(curriculum_id).merge(
            analyze_slots(result, [], lang=lang)
        )
        knowledge.save_slots(curriculum_id, slots)

        # 根拠を引き当てられるようにベクトル索引を作る。
        indexed = _index_evidence(curriculum_id, result)

        probe = socratic_probe(result, lang=lang, slots=slots)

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
                "source_names": source_names,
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
            "vocabulary_entries": len(book.entries),
            "indexed_chunks": indexed,
            "slots_filled": [k for k in ("goal", "outcome", "prior_level",
                                         "time_budget", "deadline")
                             if getattr(slots, k)],
            "slots_missing": slots.missing(),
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

    # 資料が無くても組む。
    #
    # 以前はここで 400 を返していたため、手元に資料が無い学習者は
    # 会話が詰んで一歩も進めなかった（実地テストで判明）。
    # 資料が無ければ第3層（語彙の橋）は作れないが、
    # ヒヤリングで聞き取った目的・出口・前提水準だけでも道は引ける。
    # ズレは走りながら答案が直す。それがこのシステムの主機能でもある。
    ingest_result = (
        IngestResult(**data["result"]) if data and "result" in data else None
    )

    lang = i18n.normalize(body.lang)
    qa = [QAPair(question=a.get("question", ""), answer=a.get("answer", "")) for a in body.answers]

    # 目的すら分からない状態では、題材が決まらず DAG が一本も引けない。
    # 資料の有無に関わらず、これだけは要る。
    if ingest_result is None and not knowledge.load_slots(curriculum_id).goal:
        raise HTTPException(
            status_code=400,
            detail="何を学びたいかを先に教えてください",
        )

    # 回答を受けてスロットを取り直す。ラチェットで統合するので、
    # 分類器が再解釈して空を返しても、一度埋まった項目は消えない。
    slots = knowledge.load_slots(curriculum_id).merge(
        analyze_slots(ingest_result, qa, lang=lang)
    )
    knowledge.save_slots(curriculum_id, slots)

    book = knowledge.load_vocabulary(curriculum_id)

    plan = build_initial_curriculum(
        ingest_result, qa, lang=lang, vocabulary=book, slots=slots
    )
    _, nodes = persist_curriculum(
        plan, owner_uid="demo_user", curriculum_id=curriculum_id
    )

    # プロンプトへの供給だけでは適用率が100%にならないので、
    # 生成後にコード側で学習者自身の言葉を結びつける。
    anchored = knowledge.anchor_nodes(nodes, book, lang)
    if anchored:
        save_nodes(curriculum_id, nodes)

    # 判定した persona を保存して、以後のミューテーションに効かせる。
    # 保存するだけで使わないなら判定する意味がない。
    save_user(UserProfile(uid="demo_user", learning_persona=plan.persona,
                          known_domains=slots.known_domains))

    return {
        "curriculum_id": curriculum_id,
        "title": plan.title,
        "goal": plan.goal,
        "persona": plan.persona.value,
        "ordering_rationale": plan.ordering_rationale,
        "node_count": len(nodes),
        "anchored_nodes": anchored,
        "slots_missing": slots.missing(),
    }


# ---------------------------------------------------------------------------
# 理解度クイズ（出題 Gemini / 採点 Gemma）
# ---------------------------------------------------------------------------


@app.get("/api/curricula/{curriculum_id}/nodes/{node_id}/quiz")
def get_quiz(request: Request, curriculum_id: str, node_id: str, lang: str = i18n.DEFAULT) -> dict:
    """ノードの理解度確認クイズを出す。"""
    from app import gemma
    from app.tools.quiz import generate_quiz

    # 採点は Gemma が担う。ローカルの初回読み込みは 8.9GB の展開で2分以上
    # かかるので、出題した今のうちに裏で温めておく。学習者が答えを書き終える
    # までには必ず間があり、そこで読み込みを終わらせれば採点は待ち時間ゼロになる。
    # 二重には走らない（gemma.warmup は状態を持つ）。
    gemma.warmup(background=True)

    node = next((n for n in list_nodes(curriculum_id) if n.node_id == node_id), None)
    if node is None:
        raise HTTPException(status_code=404, detail=f"ノード {node_id} が見つかりません")

    with spend(request, "quiz", curriculum_id=curriculum_id, node_id=node_id):
        quiz = generate_quiz(node, lang=i18n.normalize(lang))
    # 採点時にこの設問・基準をそのまま引けるよう保存する。作り直すと
    # 文言が揺れて、画面の設問と違うものを基準に採点してしまう（実測）。
    knowledge.save_quiz(curriculum_id, quiz)
    # expected_points は答え合わせの基準なので学習者には返さない。
    # 返すと画面のソースを見れば答えが分かってしまう。
    return {
        "node_id": quiz.node_id,
        "node_title": node.title,
        "questions": [{"id": q.question_id, "text": q.text} for q in quiz.questions],
    }


class GradeRequest(BaseModel):
    question_text: str
    question_id: str = ""
    answer: str
    lang: str = i18n.DEFAULT


@app.post("/api/curricula/{curriculum_id}/nodes/{node_id}/grade")
def post_grade(curriculum_id: str, node_id: str, body: GradeRequest) -> dict:
    """答えを採点する。

    出題時に保存しておいた設問を question_id で引き当てる。作り直して
    テキスト一致で探すと、Gemini の出力の揺れで画面の設問と違うものを
    基準にしてしまう（実測）。保存が無い場合だけ、フォールバックとして
    作り直す。
    """
    from app.tools import adapt
    from app.tools.quiz import generate_quiz, grade

    node = next((n for n in list_nodes(curriculum_id) if n.node_id == node_id), None)
    if node is None:
        raise HTTPException(status_code=404, detail=f"ノード {node_id} が見つかりません")

    lang = i18n.normalize(body.lang)
    question = None
    cached = knowledge.load_quiz(curriculum_id, node_id)
    if cached is not None:
        question = next(
            (q for q in cached.questions if q.question_id == body.question_id), None
        )
    if question is None:
        quiz = generate_quiz(node, lang=lang)
        question = next(
            (q for q in quiz.questions if q.text == body.question_text), quiz.questions[0]
        )
    result = grade(question, body.answer, lang=lang)

    # --- 採点結果をカリキュラムへ還す ------------------------------------
    # ここが無いと、学習者が自分でつまずきを自覚して言葉にするまで
    # カリキュラムは動かない。答案から先に検出する。
    #
    # 証拠が足りなければ adaptation は None になる。1問のミスで
    # 構造が変わると、学習者の足元でグラフが暴れることになる。
    payload = result.model_dump(mode="json")
    adaptation = adapt.record_and_maybe_adapt(
        curriculum_id,
        node_id=node_id,
        node_title=node.title,
        question=question.text,
        covered=result.covered,
        missing=result.missing,
        lang=lang,
    )
    if adaptation is None:
        # つまずきが無くても、節目なら進路を見る。
        # 手当てだけでは「どこへ向かっているか」を誰も見ないままになる。
        adaptation = _maybe_review_direction(curriculum_id, lang)

    if adaptation is not None:
        # グラフの再描画は SSE 側が Firestore の書き込みを見て行う。
        # ここで返すのは、なぜ変わったかを学習者へ伝えるための文言だけ。
        payload["adaptation"] = {
            "mutated": True,
            "message": adaptation.message,
            "mutation_type": adaptation.patch.mutation_type.value,
            "trigger": adaptation.patch.trigger.value,
            "node_count_before": adaptation.node_count_before,
            "node_count_after": adaptation.node_count_after,
            "changed_node_ids": adaptation.changed_node_ids,
        }
    return payload


# ---------------------------------------------------------------------------
# ノードの根拠（ベクトル検索）
# ---------------------------------------------------------------------------


@app.get("/api/curricula/{curriculum_id}/nodes/{node_id}/evidence")
def get_evidence(curriculum_id: str, node_id: str, limit: int = 3) -> dict:
    """このノードの根拠になりそうな、学習者の資料上の箇所を返す。

    第3層（知識層）の出口。ノードが「一般論」ではなく
    「あなたの資料のここに書いてあること」だと示せる。
    """
    from app import retrieval

    node = next((n for n in list_nodes(curriculum_id) if n.node_id == node_id), None)
    if node is None:
        raise HTTPException(status_code=404, detail=f"ノード {node_id} が見つかりません")

    query = f"{node.title} {node.summary or ''}".strip()
    try:
        hits = retrieval.search(curriculum_id, query, limit=limit)
    except Exception as exc:
        logging.getLogger("curricushift").warning("根拠の引き当てに失敗: %s", exc)
        return {"node_id": node_id, "hits": []}

    return {
        "node_id": node_id,
        "hits": [
            {
                "source": h.chunk.source_id,
                "locator": h.chunk.locator,
                "text": h.chunk.text,
                "distance": round(h.distance, 4),
            }
            for h in hits
        ],
    }


# ---------------------------------------------------------------------------
# ステップのビジュアル（図解 SVG / 挿絵 画像）
# ---------------------------------------------------------------------------


def _find_node(curriculum_id: str, node_id: str):
    node = next((n for n in list_nodes(curriculum_id) if n.node_id == node_id), None)
    if node is None:
        raise HTTPException(status_code=404, detail=f"ノード {node_id} が見つかりません")
    return node


# ---------------------------------------------------------------------------
# フラッシュカード（間隔反復）と、忘却によるノードの再浮上
# ---------------------------------------------------------------------------


class ReviewRequest(BaseModel):
    card_id: str
    rating: str  # forgot | hard | knew
    lang: str = i18n.DEFAULT


@app.get("/api/curricula/{curriculum_id}/nodes/{node_id}/cards")
def get_cards(
    request: Request, curriculum_id: str, node_id: str,
    generate: bool = False, lang: str = i18n.DEFAULT,
) -> dict:
    """ステップのフラッシュカード。既定では生成しない。

    図解・挿絵・動画と同じ扱い。画面のクリックだけで課金が走らないようにする。
    """
    from app.tools import cards as cards_mod

    node = _find_node(curriculum_id, node_id)
    deck = cards_mod.load_deck(curriculum_id)
    mine = [c for c in deck.cards if c.node_id == node_id]
    if not mine:
        if not generate:
            raise HTTPException(status_code=404, detail="カードはまだ生成されていません")
        with spend(request, "cards", curriculum_id=curriculum_id, node_id=node_id):
            mine = cards_mod.ensure_cards(curriculum_id, node, lang=i18n.normalize(lang))

    # back（答え）も返す。カードは自分でめくって自己採点するものなので、
    # 答えを隠してサーバーへ問い合わせる作りにすると、めくるたびに待ちが入る。
    return {
        "node_id": node_id,
        "node_title": node.title,
        "cards": [c.model_dump(mode="json") for c in mine],
    }


@app.get("/api/curricula/{curriculum_id}/cards/due")
def get_due_cards(curriculum_id: str, limit: int = 20) -> dict:
    """いま復習すべきカード。ステップをまたいで集める。

    忘却は特定のステップの中では起きない。カリキュラム全体を見て、
    期限が来たものから出す。
    """
    from app.tools import cards as cards_mod

    titles = {n.node_id: n.title for n in list_nodes(curriculum_id)}

    # 今のカリキュラムに無いステップのカードは配らない。
    # 「最初から」で消し漏らしがあっても、別の学習の設問が紛れ込まないようにする
    # （実際に、料理を消して簿記を始めた画面へマヨネーズの設問が出た）。
    due = [c for c in cards_mod.due_cards(curriculum_id, limit=limit) if c.node_id in titles]
    live = [c for c in cards_mod.load_deck(curriculum_id).cards if c.node_id in titles]
    return {
        "count": len(due),
        "total": len(live),
        "cards": [
            {**c.model_dump(mode="json"), "node_title": titles[c.node_id]}
            for c in due
        ],
    }


@app.post("/api/curricula/{curriculum_id}/cards/review")
def post_review(curriculum_id: str, body: ReviewRequest) -> dict:
    """1枚の自己申告を受け取る。

    採点にモデルは使わない。答えを見て自分で判定するのがカードの作法であり、
    モデルに採点させても待ち時間と費用が増えるだけで精度は上がらない。

    忘れた回数が溜まったノードは、ここから学習経路へ戻る。
    """
    from app.tools import cards as cards_mod

    if body.rating not in ("forgot", "hard", "knew"):
        raise HTTPException(status_code=400, detail=f"不正な評価: {body.rating}")

    card, adaptation = cards_mod.review(
        curriculum_id, body.card_id, body.rating, lang=i18n.normalize(body.lang)
    )
    if card is None:
        raise HTTPException(status_code=404, detail=f"カード {body.card_id} が見つかりません")

    out = {
        "card_id": card.card_id,
        "lapses": card.lapses,
        "interval_days": round(card.interval_days, 3),
        "due_at": card.due_at,
    }
    if adaptation is None:
        # 忘れていなくても、節目なら進路を見る。
        adaptation = _maybe_review_direction(curriculum_id, i18n.normalize(body.lang))

    if adaptation is not None:
        out["adaptation"] = {
            "mutated": True,
            "message": adaptation.message,
            "mutation_type": adaptation.patch.mutation_type.value,
            "trigger": adaptation.patch.trigger.value,
            "node_id": card.node_id,
            "node_count_before": adaptation.node_count_before,
            "node_count_after": adaptation.node_count_after,
            "changed_node_ids": adaptation.changed_node_ids,
        }
    return out


def _maybe_review_direction(curriculum_id: str, lang: str):
    """節目なら進路を見直す。動く理由が無ければ何も起きない。

    採点やカードの評価のたびに呼ぶが、実際に動くのは根拠が溜まったときだけ。
    毎回動かすと学習者の足元でカリキュラムが揺れ続ける。
    """
    from app.tools import direction

    try:
        return direction.review(curriculum_id, lang=lang)
    except Exception as exc:
        logger.warning("進路の見直しに失敗: %s", exc)
        return None


@app.post("/api/curricula/{curriculum_id}/direction")
def post_direction(request: Request, curriculum_id: str, lang: str = i18n.DEFAULT) -> dict:
    """進路の見直しを明示的に求める。

    普段は採点やカードの評価のあとに、節目でだけ自動で走る。
    ここは「いま見てほしい」と頼むための入口。
    """
    from app.tools import direction

    snap = direction.gather(curriculum_id)
    with spend(request, "mutate", curriculum_id=curriculum_id):
        result = direction.review(curriculum_id, lang=i18n.normalize(lang), force=True)

    out = {
        "snapshot": {
            "total_steps": snap.total_steps,
            "done_steps": snap.done_steps,
            "remaining_minutes": snap.remaining_minutes,
            "clean_steps": snap.clean_steps,
            "struggled_steps": snap.struggled_steps,
            "lapsed_cards": snap.lapsed_cards,
            "events": snap.events,
            "days_left": snap.days_left,
            "weekly_minutes": snap.weekly_minutes,
        },
    }
    if result is not None:
        out["adaptation"] = {
            "mutated": True,
            "message": result.message,
            "mutation_type": result.patch.mutation_type.value,
            "trigger": result.patch.trigger.value,
            "node_count_before": result.node_count_before,
            "node_count_after": result.node_count_after,
            "changed_node_ids": result.changed_node_ids,
        }
    return out


@app.get("/api/curricula/{curriculum_id}/media_plan")
def get_media_plan(request: Request, curriculum_id: str, lang: str = i18n.DEFAULT) -> dict:
    """各ステップに、どの形の資料が要るかの判断を返す。

    単価で決めるのではなく、内容を見て決める。時間による変化そのものが
    中身のステップだけが動画を要し、それ以外は図解の方が正確に伝わる。

    判断は一度決めたら変えない。開くたびに揺れると、
    昨日あった動画が今日は無い、ということが起きる。
    """
    from app.tools import media_plan

    nodes = list_nodes(curriculum_id)
    if not nodes:
        return {"plans": {}}

    with spend(request, "media_plan", curriculum_id=curriculum_id):
        plans = media_plan.ensure(curriculum_id, nodes, lang=i18n.normalize(lang))

    return {"plans": {k: v.model_dump(mode="json") for k, v in plans.items()}}


@app.get("/api/curricula/{curriculum_id}/visuals")
def list_visuals(curriculum_id: str) -> dict:
    """どのステップに図解・挿絵・動画があるかをまとめて返す。

    画面はこれを見て「生成する」ボタンを出すか「表示する」を出すかを決める。
    """
    from app.tools.illustrate import have_video
    from app.tools.visual import have_diagram, have_image

    out = {}
    for node in list_nodes(curriculum_id):
        out[node.node_id] = {
            # .exists() で判定していたため、インスタンスが入れ替わると
            # 「作ってあるのに無い」ことになっていた。保管庫まで見る。
            "diagram": have_diagram(node.node_id),
            "illustration": have_image(node.node_id),
            "video": have_video(node.node_id),
        }
    return out


@app.get("/api/curricula/{curriculum_id}/nodes/{node_id}/diagram")
def get_diagram(
    request: Request, curriculum_id: str, node_id: str,
    generate: bool = False, lang: str = i18n.DEFAULT,
):
    """ステップの図解（SVG）。既定では生成しない。"""
    from app.tools.visual import diagram_path, generate_diagram, have_diagram

    path = diagram_path(node_id)
    have_diagram(node_id)          # 手元に無ければ保管庫から引いてくる
    if path.exists():
        return FileResponse(str(path), media_type="image/svg+xml")
    if not generate:
        raise HTTPException(status_code=404, detail="図解はまだ生成されていません")

    node = _find_node(curriculum_id, node_id)
    with spend(request, "diagram", curriculum_id=curriculum_id, node_id=node_id):
        out, _ = generate_diagram(node, lang=i18n.normalize(lang))
    return FileResponse(str(out), media_type="image/svg+xml")


@app.get("/api/curricula/{curriculum_id}/nodes/{node_id}/illustration")
def get_illustration(request: Request, curriculum_id: str, node_id: str, generate: bool = False):
    """ステップの挿絵（画像）。既定では生成しない。"""
    from app.tools.visual import generate_illustration, have_image, image_path

    path = image_path(node_id)
    have_image(node_id)
    if path.exists():
        return FileResponse(str(path), media_type="image/jpeg")
    if not generate:
        raise HTTPException(status_code=404, detail="挿絵はまだ生成されていません")

    node = _find_node(curriculum_id, node_id)
    with spend(request, "illustration", curriculum_id=curriculum_id, node_id=node_id):
        out, _ = generate_illustration(node)
    return FileResponse(str(out), media_type="image/jpeg")


# ---------------------------------------------------------------------------
# 概念解説動画（Veo）
# ---------------------------------------------------------------------------


@app.get("/api/curricula/{curriculum_id}/nodes/{node_id}/video")
def get_concept_video(request: Request, curriculum_id: str, node_id: str, generate: bool = False):
    """ノードの概念解説動画を返す。

    Veo は秒課金なので、既定では **生成しない**。キャッシュがあれば返し、
    無ければ 404 と「生成可能かどうか」を返すだけにする。
    実際に生成するのは generate=true を明示したときだけ。

    UI 側のボタンを押した瞬間に課金が走る作りにしないための分離。
    """
    from app.tools.illustrate import (
        cached_path,
        generate_concept_video,
        have_video,
        is_illustratable,
    )

    path = cached_path(node_id)
    have_video(node_id)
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

    # 動画が要るかは、種別ではなく内容で決めてある。
    # 時間による変化そのものが中身のステップだけが動画を要する。
    from app.tools import media_plan

    plan = media_plan.load_all(curriculum_id).get(node_id)
    allowed = plan.video if plan else is_illustratable(node)
    if not allowed:
        raise HTTPException(
            status_code=400,
            detail="このステップは静止画で足ります。動画が要るのは、"
                   "時間による変化そのものが中身のときだけです",
        )

    with spend(request, "veo", curriculum_id=curriculum_id, node_id=node_id):
        video = generate_concept_video(node)
    return FileResponse(str(video.path), media_type="video/mp4")


@app.get("/api/curricula/{curriculum_id}/videos")
def list_concept_videos(curriculum_id: str) -> dict:
    """どのノードに動画があるか（および生成可能か）を返す。

    UI はこれを見て、再生ボタンを出すか生成ボタンを出すかを決める。
    """
    from app.tools.illustrate import have_video, is_illustratable

    out = {}
    for node in list_nodes(curriculum_id):
        out[node.node_id] = {
            "available": have_video(node.node_id),
            "illustratable": is_illustratable(node),
        }
    return out


# ---------------------------------------------------------------------------
# 音声ブリーフィング（Cloud TTS）
# ---------------------------------------------------------------------------


@app.get("/api/curricula/{curriculum_id}/briefing")
def get_briefing(curriculum_id: str, lang: str = i18n.DEFAULT, generate: bool = False):
    """今日やる分の音声ブリーフィング。

    動画と同じく、既定では生成しない。キャッシュがあれば返し、
    無ければ 404。生成は generate=true を明示したときだけ。
    """
    from app.tools.audio import build_briefing, cached_path, have_briefing

    nodes = list_nodes(curriculum_id)
    if not nodes:
        raise HTTPException(status_code=404, detail="カリキュラムがありません")

    target = sorted(
        [n for n in nodes if n.status.value != "reference_only"],
        key=lambda n: n.priority,
    )[:4]
    if not target:
        raise HTTPException(status_code=404, detail="読み上げるステップがありません")

    lang = i18n.normalize(lang)
    path = cached_path(target, lang)
    if have_briefing(target, lang):
        return FileResponse(str(path), media_type="audio/wav")
    if not generate:
        raise HTTPException(status_code=404, detail="音声はまだ生成されていません")

    audio_path, _, _ = build_briefing(nodes, lang=lang)
    return FileResponse(str(audio_path), media_type="audio/wav")


@app.get("/api/curricula/{curriculum_id}/briefing/status")
def get_briefing_status(curriculum_id: str, lang: str = i18n.DEFAULT) -> dict:
    """音声が生成済みかどうかと、あれば原稿を返す。"""
    from app.tools.audio import cached_path, have_briefing

    nodes = list_nodes(curriculum_id)
    target = sorted(
        [n for n in nodes if n.status.value != "reference_only"],
        key=lambda n: n.priority,
    )[:4]
    if not target:
        return {"available": False, "script": None}

    lang = i18n.normalize(lang)
    available = have_briefing(target, lang)     # 保管庫まで見る
    path = cached_path(target, lang)
    script_file = path.with_suffix(".txt")
    return {
        "available": available,
        "script": script_file.read_text(encoding="utf-8") if script_file.exists() else None,
    }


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
    """「最初から」。カリキュラムに属するものを残らず消す。

    以前はノードとカリキュラム本体しか消しておらず、フラッシュカード・
    語彙辞書・資料の索引・クイズ履歴が残っていた。その結果、料理の学習を
    消して簿記を始めた学習者の復習画面に、マヨネーズの設問が出続けた。
    """
    counts = purge_curriculum(curriculum_id)
    return {"deleted": counts}


# ---------------------------------------------------------------------------
# 静的ファイル（UI）。API ルートより後に mount する。
# ---------------------------------------------------------------------------

class RevalidatingStatic(StaticFiles):
    """毎回サーバーへ問い合わせてから使わせる静的配信。

    Cache-Control を付けないと、ブラウザは経験則で勝手にキャッシュし、
    更新後も古い JS/CSS を再検証なしに使い続ける。実際にこれで
    「サーバーは新しいファイルを配信しているのに画面が変わらない」
    という状態が起きた。

    no-cache は「使うな」ではなく「使う前に必ず確認しろ」の意味。
    変わっていなければ 304 が返るだけなので転送量はほぼ増えない。
    """

    def file_response(self, *args, **kwargs):  # type: ignore[override]
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


if STATIC_DIR.exists():
    app.mount("/", RevalidatingStatic(directory=str(STATIC_DIR), html=True), name="static")
