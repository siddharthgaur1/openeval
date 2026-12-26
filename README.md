# OpenEval

[![CI](https://github.com/siddharthgaur1/openeval/actions/workflows/ci.yml/badge.svg)](https://github.com/siddharthgaur1/openeval/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688)
![Next.js](https://img.shields.io/badge/Next.js-15-black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1)
![Celery](https://img.shields.io/badge/Celery-5-37814A)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Self-hosted LangSmith/Helicone alternative: trace every LLM call, version prompts and
datasets, run RAG/LLM-judge evals against any provider, and block regressions in CI —
one `docker compose up`, no vendor lock-in. Also runs on
[Kubernetes with autoscaling workers and a self-hosted model](#kubernetes-tracing-and-a-self-hosted-model).

![Walkthrough of the live OpenEval app](docs/screenshots/walkthrough.gif)

*A local instance, captured 2026-12-25. The 140 traces are generated sample data. The two eval runs are real: `qwen2.5:1.5b` on Ollama answered 8 support questions with two versions of a prompt.*

## Live Demo

- App: **https://openeval-frontend.onrender.com**
- API: **https://openeval-backend.onrender.com**

Hosted on Render's free tier, so an idle backend has to cold-start: on 2026-09-13 the first `/health` request took between 1.5 and 4 minutes to answer. Later requests are fast.

[`uptime.yml`](.github/workflows/uptime.yml) checks both every six hours and opens an issue labelled `demo-down` if either stays silent for 8 minutes. GitHub pauses scheduled workflows after 60 days without repository activity, so re-enable it in the Actions tab if that happens.

**Explore the demo** on the login page opens a sample project without an account. It is read-only: the traces are generated, and the two eval runs are real. To send your own traces, register; accounts are stored in a live Postgres database. On your own server the guest view is off unless you set `DEMO_GUEST=true`.

## Screenshots

| Overview dashboard | Trace explorer |
|---|---|
| ![Overview dashboard](docs/screenshots/overview.png) | ![Trace explorer with filters and cost/latency stats](docs/screenshots/traces.png) |

| Eval runs | Comparing two prompt versions |
|---|---|
| ![Eval run form with its metric checkboxes, and two finished runs](docs/screenshots/eval-runs.png) | ![Experiment comparison with per-metric and per-row score changes against the baseline](docs/screenshots/experiment.png) |

The eval form offers 17 of the 24 built-in metrics: all but the 7 `trajectory_*` ones, which score agent-trajectory JSON rather than a plain completion.

## Architecture

```
                       ┌────────────────┐
   Your app  ───SDK───▶│  FastAPI API   │───────┐
   (or OTLP) ──trace───▶│  (backend/)    │       │
                       └───────┬────────┘       │
                               │                 ▼
                        ┌──────▼──────┐   ┌─────────────┐
                        │  PostgreSQL │   │    Redis     │
                        │ traces,     │   │ job queue /  │
                        │ datasets,   │   │ cache        │
                        │ evals       │   └──────┬──────┘
                        └─────────────┘          │
                                           ┌──────▼───────┐
                                           │ Celery worker │
                                           │ (evaluators:  │
                                           │ faithfulness, │
                                           │ relevance,    │
                                           │ hallucination,│
                                           │ exact/F1)     │
                                           │ via LiteLLM   │
                                           └───────────────┘
                               ▲
                        ┌──────┴────────┐
                        │  Next.js UI   │
                        │ (frontend/)   │
                        └───────────────┘
```

## Quickstart

```bash
cd infra
cp .env.example .env   # fill in JWT_SECRET; leave provider keys empty to stay local-only
docker compose up --build
```

- API: http://localhost:8000 (docs at `/docs`)
- UI: http://localhost:3000

Run migrations (done automatically by the `backend` container on startup, or manually):

```bash
docker compose exec backend alembic upgrade head
```

Register a user and mint an API key:

```bash
curl -X POST localhost:8000/api/auth/register -d '{"email":"you@example.com","password":"pw"}' -H 'Content-Type: application/json'
# -> {"access_token": "..."}

curl -X POST localhost:8000/api/auth/api-keys -H "Authorization: Bearer <access_token>" \
  -d '{"name":"local-dev"}' -H 'Content-Type: application/json'
# -> {"key": "oe_...", ...}  save this, it's shown once
```

## SDK usage

```bash
pip install "openeval-client @ git+https://github.com/siddharthgaur1/openeval#subdirectory=backend/sdk"
```

```python
from openeval_client import OpenEvalClient

client = OpenEvalClient(api_key="oe_...", base_url="http://localhost:8000")

response = client.completion(
    model="ollama/llama3",           # any LiteLLM-supported model: openai/gpt-4o, anthropic/claude-..., ollama/llama3, gemini/...
    messages=[{"role": "user", "content": "Hello!"}],
    tags={"env": "dev", "feature": "chat"},
)
```

Every call is auto-logged: prompt, response, latency, token counts, cost, model, tags —
visible immediately in the Traces dashboard.

## Running an eval

1. Upload a dataset (CSV or JSONL with `input` / `expected_output` / `context` columns — see
   `evals/sample_qa.jsonl`). For RAG metrics, `context` can hold multiple retrieved chunks by
   separating them with a `\n---\n` line; otherwise the whole field is treated as one chunk.
   ```bash
   curl -X POST "localhost:8000/api/datasets/upload?name=sample-qa" \
     -H "Authorization: Bearer oe_..." -F "file=@evals/sample_qa.jsonl"
   ```
2. Trigger a run:
   ```bash
   curl -X POST localhost:8000/api/evals -H "Authorization: Bearer oe_..." -H 'Content-Type: application/json' -d '{
     "dataset_id": "<dataset-id>",
     "target_model": "ollama/llama3",
     "metrics": ["exact_match", "f1", "answer_relevance", "faithfulness", "hallucination"]
   }'
   ```
3. Watch progress in the Eval Runs dashboard, or poll `GET /api/evals/{id}`.

Compare two runs and detect regressions:
```bash
curl -X POST localhost:8000/api/evals/compare -H "Authorization: Bearer oe_..." -d '{"run_ids": ["<baseline>", "<candidate>"]}'
```

## LangChain / LangGraph / raw OpenAI client integrations

```python
# LangChain and LangGraph (LangGraph runs on LangChain's callback system, so this
# covers both - pass the handler as a callback anywhere a chain/graph accepts one)
from openeval_client import OpenEvalClient
from openeval_client.integrations.langchain import OpenEvalCallbackHandler

handler = OpenEvalCallbackHandler(OpenEvalClient(api_key="oe_..."), tags={"env": "prod"})
llm.invoke("hello", config={"callbacks": [handler]})
```

```python
# Already have an openai.OpenAI() client and don't want to change call sites:
from openeval_client.integrations.openai import patch_openai_client
patch_openai_client(my_openai_client, OpenEvalClient(api_key="oe_..."))
```

For these, install `openeval-client[langchain]` or `openeval-client[openai]` in the command
[above](#sdk-usage). The package is not on PyPI; `openeval-sdk` there is an unrelated project.

## Zero-code tracing (LiteLLM proxy)

Don't want to touch app code at all? Point any OpenAI-compatible client at the bundled
LiteLLM proxy instead of the real provider, and every call is traced automatically:

```bash
cd infra
docker compose --profile proxy up -d litellm-proxy   # off by default, opt-in via --profile
```

```python
import openai
client = openai.OpenAI(base_url="http://localhost:4000/v1", api_key="anything")
client.chat.completions.create(model="gpt-4o-mini", messages=[{"role": "user", "content": "hi"}])
# ^ traced to OpenEval with zero code changes beyond the base_url
```

Requires `OPENEVAL_API_KEY` (and your real provider key) set in `infra/.env`; see
`infra/litellm-proxy/`.

## More: experiments, webhooks, analytics, playground

- **Experiments**: `POST /api/experiments` groups eval runs with a pinned baseline; `GET
  /api/experiments/{id}/compare` returns metric deltas, per-row diffs, and Welch's t-test
  significance per metric vs. the baseline.
- **Webhooks**: `POST /api/webhooks` registers a URL for `eval.completed`,
  `eval.regression_detected`, or `eval.passed` (HMAC-signed via `X-OpenEval-Signature` if you
  set a `secret`). Fired automatically when an eval run finishes or a compare call detects a
  regression. URLs that point at a private address are refused, because users choose them; set
  `WEBHOOK_ALLOW_PRIVATE_URLS=true` when self-hosting if you need that.
- **Live progress**: `GET /api/evals/{id}/status` is a Server-Sent Events stream of row-by-row
  eval progress (`completed_rows`/`failed_rows`/`total_rows`), shown as a progress bar in the
  eval run detail page.
- **Analytics**: `GET /api/analytics/cost`, `/latency`, `/usage` — cost by model/day with a
  naive monthly projection, p50/p95/p99 latency by model, usage by tag.
- **Prompt playground & promotion**: `POST /api/prompts/{version_id}/playground` renders a
  prompt version against any model without saving anything; `POST
  /api/prompts/{version_id}/promote` atomically marks one version `production` and demotes the
  previous production version to `staging`.
- **Rate limiting**: every authenticated request is checked against a Redis sliding-window
  limit (`rate_limit_per_minute` in `.env`, default 120/min per user).
- **Organizations/Projects/RBAC**: `POST /api/organizations` (creator becomes `owner`),
  invite members with a role (`owner`/`admin`/`member`/`viewer`), create projects under an
  org. `api/rbac.py:require_role(...)` is a reusable dependency for project-scoped routes. What each role and API-key scope can do: [docs/rbac.md](docs/rbac.md).
  Each project also has a monthly trace/eval-run quota (`trace_quota_per_month` /
  `eval_run_quota_per_month`, defaults 1M / 1K); `api/rbac.py:check_quota(...)` counts rows
  created since the 1st of the current UTC month and returns 429 once a project hits its
  limit — enforced on trace ingestion and eval-run creation.
  Members are managed with `PATCH` / `DELETE /api/organizations/{id}/members/{membership_id}`.
  Only an `owner` can grant or revoke `owner` (invite, promote, demote, remove); admins can invite
  admins and manage members and viewers but can't demote or remove another admin; anyone can leave; the
  last owner can't be demoted or removed (409).
- **Human annotation**: `POST /api/annotations/assign` queues a trace for a reviewer,
  `POST /api/annotations/queue/{id}/submit` records their scores, `POST /api/annotations/kappa`
  computes Cohen's kappa between two annotators on a criterion, `POST /api/annotations/export`
  turns annotations into a new dataset.
- **More metrics**: `semantic_similarity` (local sentence-transformers embeddings, no API
  calls), `json_validity`, `regex_match`, `bleu`, `rouge_l` — all deterministic/local, on top
  of the original 5.
- **RAGAS/DeepEval-backed metrics**: `faithfulness`, `answer_relevance`, and `hallucination`
  are now backed by real `deepeval` metric implementations (`FaithfulnessMetric`,
  `AnswerRelevancyMetric`, `HallucinationMetric`) instead of hand-rolled prompts, plus four
  new metrics: `context_precision` / `context_recall` (DeepEval's `ContextualPrecisionMetric`
  / `ContextualRecallMetric` — the same algorithms RAGAS implements), and
  `context_entity_recall` / `noise_robustness` (RAGAS-only metrics with no DeepEval
  equivalent, implemented as DeepEval `GEval` rubrics matching RAGAS's published
  definitions) — plus `toxicity`, `coherence`, `conciseness` LLM-as-judge metrics
  (`ToxicityMetric` / `GEval`). All run against `judge_model` via a small
  `evaluators/deepeval_llm.py` adapter (`LiteLLMDeepEvalModel`), so any litellm-supported
  provider works, not just OpenAI. **Real `ragas` itself could not be installed**: `ragas`
  0.4.x hard-imports `langchain_community.chat_models.vertexai`, a module removed when
  `langchain-community` hit 0.4 (a legacy langchain-0.3-era dependency chain), while this
  project's `litellm`/`instructor` need `openai>=2.20` — no combination of package versions
  satisfies both, so `deepeval` (which has no such conflict and covers most of the same
  ground) is used instead.
- **Trajectory metrics**: score the *sequence of steps* an agent took, not just its final
  answer — `trajectory_task_completion`, `trajectory_tool_selection` (tool-choice F1, with
  forbidden tools halving the score), `trajectory_step_efficiency`, `trajectory_error_recovery`,
  `trajectory_budget_adherence`, `trajectory_loop_detection` (all deterministic/local), plus
  `trajectory_reasoning` (GEval judge). They use the ordinary evaluator interface: `output` is
  the agent's recorded run as JSON (`steps`, `terminal_state`, token/cost/time totals) and
  `expected_output` is the task spec as JSON (`expected_tools`, `optimal_steps`, `budget`,
  `success_assertions`, ...) — the same field-reinterpretation `regex_match` already uses, so
  no schema change was needed. See `evaluators/trajectory.py` for both shapes.
- **Synthetic dataset generation**: `POST /api/datasets/{id}/generate` uses the dataset's own
  rows as seeds and an LLM to produce `variation` (realistic paraphrases) or `adversarial`
  (edge cases / prompt injection) rows as a new dataset version.
- **LangChain / LangGraph / OpenAI client integrations**: see "LangChain / LangGraph / raw
  OpenAI client integrations" above.
- **Zero-code tracing via LiteLLM proxy**: see "Zero-code tracing" above.
- **Self-monitoring**: backend exposes `GET /metrics` (Prometheus format) via
  `prometheus-fastapi-instrumentator` — request latency/count by route, plus custom counters
  in `core/metrics.py` (`openeval_traces_ingested_total`, `openeval_llm_cost_usd_total`,
  `openeval_eval_jobs_total`). `docker compose --profile monitoring up` brings up Prometheus +
  Grafana (pre-provisioned dashboards in `infra/grafana/dashboards/`) + Flower (Celery task
  monitoring UI at :5555).

## Kubernetes, tracing and a self-hosted model

![Replay of autoscaling on Kubernetes: 40 evals queue up, workers go from one to three and back, one is killed mid-job and nothing is lost](docs/demo/demo.gif)

<sub>Replay of a [recorded CI run](https://github.com/siddharthgaur1/openeval/actions/runs/51133994525) with its real timings, sped up 5x. [Video](docs/demo/demo.mp4) · Regenerate with `node docs/demo/render.js`.</sub>

One command runs everything on a local [kind](https://kind.sigs.k8s.io) cluster, with no cloud account, API key or
paid service:

```bash
infra/k8s/up.sh   # needs docker, kind, kubectl
```

- **Kustomize deployment** of API, worker, frontend, Postgres and Redis: non-root, read-only filesystems, probes,
  and migrations in a Job that the other pods wait for.
- **KEDA** scales the workers on queue length. In [this CI run](https://github.com/siddharthgaur1/openeval/actions/runs/51133994525)
  40 queued eval runs took the workers from 1 to 3 and back. One worker was terminated mid-job and no run was lost.
- **OpenTelemetry**: one trace follows an eval run from the API through Celery to each model call, viewable in Jaeger.
  Off by default, and never contains prompts, completions or keys.
- **llama.cpp** serves the model on CPU, used through LiteLLM like any other provider.
- **Serving benchmark** (`bench/`): time to first token, throughput, latency under load and accuracy for three
  quantizations of one model. The smallest file was neither the fastest under load nor as accurate: [results](bench/RESULTS.md). The [vLLM GPU notebook](bench/vllm_t4_NOT_YET_RUN.ipynb) has
  not been run yet.
- **Structured output and quantization** (`bench/extraction_bench.py`): on 60 synthetic extraction tasks, enforcing a JSON
  schema made no measurable difference, because Qwen2.5 1.5B already returned the right shape when asked. 8-bit weights matched fp16
  at over twice the speed. 4-bit got fewer names and amounts right and was slower than 8-bit on this CPU: [results](bench/EXTRACTION.md).
- **Can the `hallucination` judge be trusted?** (`bench/judge_reliability.py`): with two small local judges and 60 answers labelled by
  people, neither beat simply calling the longer answer hallucinated, and reordering the passages flipped 10 of 59 and 13 of 43
  verdicts. Most of those hallucinations are invented details, which this metric does not look for: [results](bench/JUDGE.md).

`.github/workflows/k8s-e2e.yml` deploys all of it and asserts on the outcomes. How it works and why it is built this
way: [docs/KUBERNETES.md](docs/KUBERNETES.md).

## CI/CD integration

`.github/actions/run-eval` is a composite GitHub Action that triggers an eval run against a
pinned dataset, polls until it finishes, comments the results on the PR, and fails the job
if the run doesn't complete or a score misses its threshold:

```yaml
- uses: ./.github/actions/run-eval
  with:
    # ...
    fail-below: f1>=0.8,faithfulness>=0.7,hallucination<=0.2
```

A metric with a threshold but no score fails too. Thresholds are absolute, not relative to a
previous run. See `.github/workflows/eval-on-pr.yml` for wiring; set repo vars
`OPENEVAL_API_URL`, `OPENEVAL_DATASET_ID`, `OPENEVAL_TARGET_MODEL`, `OPENEVAL_FAIL_BELOW` and
secret `OPENEVAL_API_KEY`. This repo has none of them set, so that workflow is skipped here:
the gate's logic is covered by `backend/tests/test_action_gate.py`, not by a live eval on each PR.

## Cost

The default judge model is `ollama/llama3` (local, free) so a fresh install never calls a
paid API. Point `target_model` / `judge_model` at `openai/...`, `anthropic/...`, etc. only
when you've supplied your own provider key in `infra/.env`.

## Project structure

See top of this repo for `backend/` (FastAPI + Celery + SDK), `frontend/` (Next.js),
`infra/` (docker-compose, Kubernetes, Prometheus scrape config), `bench/` (LLM serving benchmark),
`evals/` (example datasets), `.github/` (CI + PR eval action).

## Why I built it this way

- **LiteLLM everywhere a model gets called** (evals, SDK tracing, zero-code proxy) instead of
  an OpenAI-only client. Provider is a config string, not a code path — swapping
  `openai/gpt-4o` for `ollama/llama3` or `anthropic/claude-*` needs no code change, which is
  the whole point of an eval platform not locking you into one vendor.
- **`judge_model` defaults to a local Ollama model, not GPT-4.** An eval platform that quietly
  bills your OpenAI account on `docker compose up` is a bad first impression. Point it at a
  paid provider explicitly once you've supplied your own key.
- **DeepEval instead of RAGAS for RAG/LLM-judge metrics**, even though RAGAS was the original
  target: real `ragas` 0.4.x hard-imports `langchain_community.chat_models.vertexai`, a module
  removed when `langchain-community` hit 0.4, while this project's `litellm`/`instructor` need
  `openai>=2.20` — no combination of package versions resolves both. Rather than vendor a
  patched fork or freeze the rest of the stack to a legacy langchain, DeepEval covers the same
  ground (including RAGAS-equivalent contextual precision/recall) with no such conflict. The
  two metrics with no DeepEval equivalent (`context_entity_recall`, `noise_robustness`) are
  implemented as GEval rubrics matching RAGAS's published definitions instead of skipping them.
- **Celery for eval runs, not a background `asyncio.Task`.** Eval jobs can run hundreds of rows
  against a real LLM API and take minutes; that needs to survive an API process restart and be
  independently scalable (see `infra/k8s/base/worker.yaml`), which a request-scoped async task
  doesn't give you.
- **SSE for eval progress, not WebSockets.** Progress is one-directional (server → client) and
  HTTP-cacheable/proxy-friendly; a full-duplex socket buys nothing here for real cost.
- **Every resource scoped to a project from the start** (`api/rbac.py:check_project_role`)
  rather than bolted onto a single-tenant schema later — multi-tenancy retrofits are where
  authorization bugs live, so traces/datasets/prompts/evals were designed against
  organization → project → role from the first migration that needed them.

## What's scaffolded vs. stubbed

Built and working: ingestion (SDK + LangChain/LangGraph + OpenAI-client-patch + LiteLLM-proxy
zero-code tracing + minimal OTLP/HTTP JSON endpoint), dataset upload/versioning/synthetic
generation, eval engine (24 built-in metrics, several backed by real RAGAS-equivalent/DeepEval
implementations, + custom-metric hook), prompt versioning +
playground + promotion, experiments with significance testing, webhooks, cost/latency
analytics, human annotation queue with Cohen's kappa, organizations/projects/RBAC (every
resource — traces, datasets, prompts, eval runs, experiments, annotations — is scoped to a
project and every route checks the caller's role via `require_role`/`check_project_role`),
Redis rate limiting, SSE eval progress, Prometheus self-monitoring (including the Celery
worker's own counters, via `PROMETHEUS_MULTIPROC_DIR` multiprocess mode — see
`core/metrics.py`/`main.py`) + Grafana dashboards, JWT + scoped (read/write/admin) API key
auth, trace feedback (thumbs up/down + comment), bulk trace-to-dataset export, and a
server-side-filterable trace list (model/full-text search/error/latency/cost/date range, not
just whatever the current page happens to contain).

Frontend (Next.js, `frontend/app/`): login/register, an overview dashboard (traces
today/week, error rate, cost trend, top models, recent runs), a searchable/filterable trace
explorer with inline feedback, dataset management (create/upload/synthetic generation/row
viewer), prompt management (versioning, promote-to-production, playground, unified diff
between versions), eval run creation + live SSE progress, experiment comparison (metric
deltas, significance markers, per-row regressions), an annotation queue (assignee/annotator
pickers backed by `GET /organizations/{id}/members`, not raw user IDs) + Cohen's kappa
calculator, cost/latency analytics charts, and a Settings page to create/revoke scoped API
keys.

The Kubernetes deployment (see above) is tested end to end on kind, but has no backups, Ingress, TLS or
network policies: see its [limitations](docs/KUBERNETES.md#limitations). The prompt diff
viewer/synthetic-data UI use small dependency-free implementations (a line-diff and manual
JSON forms) rather than Monaco/react-diff-viewer from the original spec — swap in later if
richer editing is worth the added JS payload.

## Testing

```bash
cd backend
pytest   # unit tests for evaluators, stats, eval_service — mocked judge calls, no API cost
```
