# Wayfinder

> **Read the signals. Change the course.**
> A curriculum that rewrites itself from evidence the learner has not yet put into words.

**[▶ Watch the 4-minute demo](https://www.youtube.com/watch?v=69tnYPXPT0s)** ·
**[Try it live](https://curricushift-ey72bv777a-uc.a.run.app)** ·
[Architecture diagram](docs/architecture.svg)

Built for the **Google All Things Agentic Hackathon** — *The Collaborative Partner* track.

> The repository, the Cloud Run service and the GCP project are still named
> `curricushift` — the product was renamed to Wayfinder late, and renaming live
> infrastructure days before a deadline buys nothing a judge can see.

---

## The problem

Every learning tool gives you a plan. A course outline. A study roadmap. A
curriculum. And then **it never changes again** — no matter what happens to you
while you follow it. You get lost, and the map stays the same.

Tools that *do* test you report a score and stop there. The quiz measures. The
plan does not move.

## What makes this different

Wayfinder rewrites the plan from **three** signals, and only one of them is
something the learner says out loud.

| Signal | What it reads | Trigger |
|---|---|---|
| What they say | "too hard", "already know this", a deadline | `user_frustration_signal` |
| **What they reveal** | **points missed in a quiz, cards forgotten** | **`quiz_failure_signal`, `retention_decay_signal`** |
| Where they head | pace vs deadline, mastery across the whole path | `direction_review` |

The second row is the point. Grading runs on **Gemma 4** and does not return a
score — it returns *which ideas were missed*. That alone splits a step into an
easier entry point and the harder part behind it.

Because saying "this is too hard" requires knowing that it is.
**Most people don't know yet. Their answers know first.**

The screen names the evidence when it changes:

```
STRUCTURE CHANGED
from your answers — before you said a word
Split into smaller steps
9 steps → 10 steps
```

---

## Architecture

![Architecture](docs/architecture.svg)

Four layers, one mutation engine.

| Layer | Module | Responsibility |
|---|---|---|
| **L1 Dialogue** | `app/tools/ingest.py`, `socratic.py`, `slots.py` | Reads every format at once; asks back only what the materials cannot answer |
| **L2 Logic** | `app/tools/mutate.py`, `adapt.py`, `direction.py`, `app/graph.py` | `mutate_graph()` — the only thing that changes the curriculum |
| **L3 Knowledge** | `app/knowledge.py`, `app/retrieval.py` | Learner vocabulary book + Firestore-native KNN |
| **L4 Output** | `app/tools/media_plan.py`, `visual.py`, `illustrate.py`, `audio.py`, `quiz.py`, `cards.py` | The agent picks the medium per step |

**Google ADK on Cloud Run, stateless.** All state lives in Firestore —
including the 1536-dim vector index. We rejected Vertex AI Vector Search on
cost: an idle endpoint bills whether or not anyone is learning.

The browser subscribes to Firestore through SSE, so **the screen only redraws
when Firestore actually changes.** The agent cannot claim a change it did not
make.

Grading falls back across three backends — local Gemma 4 → Vertex MaaS →
Gemini — and the UI shows **which one actually answered**.

Every paid call reserves budget **before** it runs, per learner and overall, in
a Firestore transaction (`app/ledger.py`).

### Tech stack

| Area | Choice |
|---|---|
| Agent framework | Google Agent Development Kit (ADK), Google GenAI SDK |
| Reasoning | Gemini 3.7 Flash (structured output via `response_schema`) |
| Grading | Gemma 4 — local Ollama → Vertex MaaS → Gemini fallback |
| Retrieval | Firestore native KNN, `gemini-embedding-2` (1536-dim) |
| Media | Veo 3.1 Fast, `gemini-3.1-flash-lite-image`, `gemini-3.1-flash-tts-preview` |
| Infrastructure | Cloud Run, Firestore, Cloud Storage, Cloud Build |
| Application | FastAPI, Pydantic v2, server-sent events, vanilla JS |

---

## Quickstart

Verified on a clean environment. Takes about 10 minutes, most of it waiting for
`gcloud`.

### 1. Prerequisites

- Python 3.11+
- `gcloud` CLI, authenticated
- A Google Cloud project with billing enabled

### 2. Google Cloud setup

```bash
gcloud services enable \
  run.googleapis.com firestore.googleapis.com aiplatform.googleapis.com \
  cloudbuild.googleapis.com artifactregistry.googleapis.com \
  storage.googleapis.com --project=YOUR_PROJECT_ID

gcloud firestore databases create --location=nam5 --project=YOUR_PROJECT_ID

gcloud auth application-default login
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
```

Windows users can run `.\scripts\setup_gcp.ps1 -ProjectId YOUR_PROJECT_ID`
instead, which does all of the above.

### 3. Run locally

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt   # Windows: .venv\Scripts\python.exe
cp .env.example .env                                   # fill in GOOGLE_CLOUD_PROJECT

.venv/bin/python -m uvicorn app.main:app --reload --timeout-graceful-shutdown 2
```

Check it came up:

```bash
curl http://localhost:8000/api/healthz
```

Open <http://localhost:8000>, switch the language toggle to **EN**, and hand it
the sample materials in [`samples/en/`](samples/en) — a PDF chapter, three
photographed notes, two voice memos and an article. **Hand them over unsorted.
That is the point.**

> `--timeout-graceful-shutdown` is not optional. A long-lived SSE connection
> stops uvicorn from shutting down at all without it.

### 4. Deploy to Cloud Run

```bash
gcloud artifacts repositories create curricushift \
  --repository-format=docker --location=us-central1 --project=YOUR_PROJECT_ID

SA="YOUR_PROJECT_NUMBER-compute@developer.gserviceaccount.com"
for ROLE in roles/datastore.user roles/aiplatform.user roles/storage.objectAdmin; do
  gcloud projects add-iam-policy-binding YOUR_PROJECT_ID \
    --member="serviceAccount:$SA" --role="$ROLE" --condition=None
done

IMG="us-central1-docker.pkg.dev/YOUR_PROJECT_ID/curricushift/app:v1"
gcloud builds submit --tag "$IMG" --project=YOUR_PROJECT_ID

gcloud run deploy curricushift --image="$IMG" \
  --region=us-central1 --project=YOUR_PROJECT_ID \
  --no-allow-unauthenticated \
  --timeout=3600 --min-instances=0 --max-instances=3 --memory=1Gi --cpu=1 \
  --set-env-vars="GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID" \
  --set-env-vars="GOOGLE_CLOUD_LOCATION=us-central1" \
  --set-env-vars="GOOGLE_GENAI_LOCATION=global" \
  --set-env-vars="GEMINI_MODEL=gemini-3.7-flash" \
  --set-env-vars="EMBEDDING_MODEL=gemini-embedding-2" \
  --set-env-vars="GOOGLE_GENAI_USE_VERTEXAI=TRUE" \
  --set-env-vars="FIRESTORE_DATABASE=(default)" \
  --set-env-vars="DAILY_USD_PER_SUBJECT=1.00" \
  --set-env-vars="DAILY_USD_GLOBAL=10.00"
```

`--timeout=3600` keeps SSE subscriptions alive; the 300-second default drops
them every five minutes.

**Repeat `--set-env-vars` per variable.** Windows PowerShell does not split a
comma-separated list, and the container fails to start with
`could not convert string to float`. We shipped that bug once.

To reach a private service:

```bash
gcloud run services proxy curricushift --region=us-central1 --project=YOUR_PROJECT_ID --port=8081
```

---

## Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | GCP project ID | — |
| `GOOGLE_CLOUD_LOCATION` | Region for Cloud Run / Vertex | `us-central1` |
| `GOOGLE_GENAI_LOCATION` | Gemini endpoint (`global` recommended) | `global` |
| `GEMINI_MODEL` | Reasoning model | `gemini-3.7-flash` |
| `EMBEDDING_MODEL` | Chunk embeddings | `gemini-embedding-2` |
| `FIRESTORE_DATABASE` | Firestore database name | `(default)` |
| `DAILY_USD_PER_SUBJECT` | Per-learner daily spend cap | `1.00` |
| `DAILY_USD_GLOBAL` | Global daily spend cap | `10.00` |
| `COST_SHEET_ID` | Optional Google Sheet mirroring the ledger | unset |

---

## Tests

Every check runs against **real infrastructure and real material**. No mocks —
the failures we care about only appear with a live model and a live database.

```bash
.venv/bin/python scripts/make_fixtures_en.py     # generate sample materials
.venv/bin/python scripts/make_audio_memo_en.py   # generate voice memos (TTS)

.venv/bin/python scripts/test_ingest.py          # cross-material correspondence
.venv/bin/python scripts/test_retrieval.py       # retrieval across a vocabulary gap
.venv/bin/python scripts/test_phase3.py          # probe → initial DAG → persistence
.venv/bin/python scripts/test_phase4.py          # four mutation triggers
```

---

## What we got wrong (and how it is guarded now)

These are the defects that shaped the design. Each one is recorded because the
fix is only meaningful next to the failure.

**Never give a required list field a default.** In Pydantic,
`Field(default_factory=list)` makes the field *optional* in the generated JSON
Schema — and the model then omits the most expensive field entirely. We got a
curriculum with a title, a rationale, and **zero nodes**, with
`finish_reason=STOP`.

**An empty graph passes cycle detection.** The empty set is acyclic. `find_issues`
in `app/graph.py` rejects it explicitly.

**Validate the merged graph, not the patch.** Every `node_id` in a patch can
exist and the patch can still create a cycle once applied (A→B→C already exists;
the patch adds C→A). `mutate_graph` validates after applying.

**"State changed but the screen didn't" is a real failure mode.**
`PROMOTE_PRIORITY` writes a new priority to Firestore, but a node with
prerequisites cannot move in the *dependency* layout. The agent said "moved to
the front" and nothing visibly moved. Dependencies are the vertical layers;
recommended order is a badge on the node. Two different things, drawn
differently.

**Give every enum a "nothing to do" member.** Without `MutationType.NO_CHANGE`
the model invents a mutation for a nod of agreement. Without
`MutationTrigger.NONE` it records a real-sounding trigger for a change it did
not make — and the audit log ends up containing a lie.

**Set the trigger from the caller's fact, not the model's choice.** When we let
the model pick, it wrote *"the learner said it was hard"* for mutations nobody
had spoken about.

**Judgment must live in one place.** The media-planning layer decided a
hands-on step needed video; an older type-based rule inside the generator
rejected it and returned 500. We had built the deciding layer and left the old
gate in place.

**Local disk is not storage on Cloud Run.** With `min-instances=0`, generated
diagrams vanished after a few idle minutes — and because generation is metered,
the learner would be **charged again** for the same diagram. Media now persists
to Cloud Storage with local disk as a cache in front (`app/media_store.py`).

**A condition that assumes it will be resolved runs away when it isn't.** The
checkpoint layer kept trimming the curriculum because trimming did not fix the
deadline overrun. It needed a cooldown, not a better threshold.

**Cloud Run intercepts `/healthz`.** The request never reaches the container.
Health checks live at `/api/healthz`.

**Unauthenticated access to a private Cloud Run service returns 404, not 403** —
indistinguishable from a failed deployment.

**Veo bills per second, so the UI cannot make it easy.** Video generation
returns 404 unless `generate=true` is passed explicitly, is cached per node,
is capped in duration, and appends an estimate to `media/cost_log.jsonl`.

---

## Repository layout

```
app/            FastAPI application and the agent
  tools/        ADK tools: ingest, probe, mutate, adapt, cards, media_plan, direction
  graph.py      DAG validation (schema → references → cycles, on the merged graph)
  ledger.py     Per-learner and global spend caps, reserved before each paid call
  media_store.py  Generated media persistence (Cloud Storage + local cache)
  static/       Single-page UI, Firestore-driven
docs/           Architecture diagram, demo script, submission notes
samples/en/     Deliberately messy English study material
scripts/        Setup, tests, demo recording and video assembly
```

---

## License

MIT — see [LICENSE](LICENSE).
