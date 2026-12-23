# OpenEval on Kubernetes

A complete deployment that runs on your own machine or a free CI runner: OpenEval, a self-hosted
model, queue-based autoscaling and distributed tracing. No cloud account, API key or paid service.

```
 browser ──▶ frontend (2)          ┌──▶ postgres
    │                              │
    └─────▶ backend (2) ──▶ redis ──▶ worker (1..N) ──▶ llama-server
               │            ▲  queue "evals"  │         (OpenAI-compatible, CPU)
               │            │ length          │
               │          KEDA ──scales──▶    │
               └────── OTLP spans ──▶ jaeger ◀┘
```

## Run it

You need docker, [kind](https://kind.sigs.k8s.io) and kubectl. CI runs it on a machine with 4 CPUs and 16 GB of memory,
where building and deploying takes about 6 minutes.

```bash
infra/k8s/up.sh                       # create the cluster, build, deploy; rerun after code changes
python3 infra/k8s/e2e.py              # optional: the checks CI runs
kind delete cluster --name openeval   # remove everything
```

UI: http://localhost:3000, API: http://localhost:8000/docs, traces: http://localhost:16686.
In the UI, start an eval run with target model `openai/qwen2.5-0.5b-instruct`.

To watch autoscaling, queue a few dozen runs and keep this open:

```bash
kubectl -n openeval get pods -l app=openeval-worker --watch
```

## Layout

| Path | Contents |
|---|---|
| `infra/k8s/base` | OpenEval, Postgres, Redis, the migration Job and the KEDA scaling rule |
| `infra/k8s/overlays/kind` | Local images, throwaway credentials, llama-server, Jaeger, localhost ports |
| `infra/k8s/up.sh`, `e2e.py` | Deploy, and check the deployment |

Kustomize rather than Helm: there is one application and few differences between environments, and plain
YAML with patches is easier to read than templates. For a real cluster, add an overlay that sets the two
image names and provides the `openeval-secrets` Secret (`infra/k8s/secret.example.yaml` lists the keys).

## How it works, and why

### Migrations

`docker compose` runs `alembic upgrade head` in the API container. With two API replicas that is a race: both
would try to alter the same tables. So a **Job** migrates once per deploy, and an init container in every API and
worker pod waits until the schema is new enough (`backend/wait_for_migrations.py`).

During a rolling update old pods keep serving on the new schema. Migrations therefore have to be
backward compatible: add a column in one release, stop using the old one, drop it in a later release. The
waiting script also accepts a schema *newer* than the image, or a rollback would never start.

### Autoscaling workers with KEDA

A worker mostly waits for a model to answer, so its CPU is low even when hundreds of jobs are waiting.
Kubernetes' own autoscaler looks at CPU or memory; [KEDA](https://keda.sh) feeds it the length of the Redis
list `evals` instead. Details that decide whether this works:

- **Prefetch.** By default a Celery worker reserves 4 jobs per process. Those leave the Redis list, so KEDA sees a
  shorter queue than there is, and new pods find nothing to do. Hence `--prefetch-multiplier=1`. One job per
  worker is still reserved ahead.
- **One job per pod** (`--concurrency=1`), so a replica is a known amount of capacity.
- **Removing a worker without losing work.** On SIGTERM Celery stops taking jobs, hands back the reserved one and
  finishes the current one. `terminationGracePeriodSeconds: 600` gives it time. A run that needs longer than
  that is killed and stays in `running`; Celery acknowledges a job when it starts, so it isn't retried.
- **`cooldownPeriod` does nothing here.** It only applies when scaling to zero. From N to 1 the HPA's
  `stabilizationWindowSeconds` decides.
- **The Redis address is fully qualified**, because KEDA looks it up from its own namespace.

### Security settings

The namespace enforces the `restricted` Pod Security Standard: the API server refuses pods that run as root,
keep Linux capabilities or allow privilege escalation. All containers also have a read-only root filesystem, with
an `emptyDir` where something must be written.

### Health checks

- API: a startup probe tolerates slow imports, then readiness and liveness call `/health`. That endpoint doesn't
  check the database, on purpose for liveness: restarting the API doesn't fix a database.
- Worker: it has no port, and `celery inspect ping` imports the application on every check. Instead the worker
  touches a file on each Celery heartbeat and the probe checks its age.

### Tracing

One eval run is one trace, across two services and a queue:

```
openeval-api     POST /api/evals
openeval-api       publish workers.tasks.run_eval_job
openeval-worker      run workers.tasks.run_eval_job
openeval-worker        chat openai/qwen2.5-0.5b-instruct     one per dataset row
```

A trace crosses processes only if its id travels along. Over HTTP that is the `traceparent` header; the API puts
the same value in the Celery message headers and the worker continues from it (`backend/core/tracing.py`).

It is **off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set**; the Render and docker compose deployments don't set it.
Spans carry the route, status, model name, token counts and error *type*. They never carry prompts, completions, keys,
URLs or error messages. The ready-made FastAPI and Celery instrumentations would leak here: they record full URLs (the
progress stream has a login token in its query string) and exception messages (SQLAlchemy puts the row
values in those). `backend/tests/test_tracing.py` and the e2e test check for leaks.

This is separate from OpenEval's own trace feature, which stores prompts because showing them is its purpose.

### Self-hosted model

[llama.cpp](https://github.com/ggml-org/llama.cpp)'s `llama-server` serves Qwen2.5-0.5B-Instruct (Apache 2.0) on CPU
behind an OpenAI-compatible API. An init container downloads the file once to a volume and checks its SHA-256.

LiteLLM sends every `openai/<model>` call to `OPENAI_API_BASE`, here llama-server. So in this overlay no such
call can reach the paid API. To use both side by side, use LiteLLM's `hosted_vllm/<model>` prefix with
`HOSTED_VLLM_API_BASE` for the local one.

A 0.5B model is fine as something to evaluate. It is too small to be a useful *judge*: with it, prefer the
deterministic metrics (`exact_match`, `f1`, ...).

## Serving benchmark

`bench/serving_bench.py` measures any OpenAI-compatible server. `.github/workflows/serving-benchmark.yml` runs it against
llama-server for three quantizations (fewer bits per weight, so a smaller file) of the same model. Full tables, generated
from the raw JSON in `bench/results/`: **[bench/RESULTS.md](../bench/RESULTS.md)**.

**Main result: the smallest file was not the best choice.** `q4_k_m` got fewer tasks right than `q8_0` and served fewer
tokens per second under load, on both CPU types GitHub happened to assign.

| At 4 concurrent requests | fp16 | q8_0 | q4_k_m |
|---|---|---|---|
| File size | 1266 MB | 675 MB | 491 MB |
| Total tokens/s, AMD EPYC 9V74 ([run](https://github.com/siddharthgaur1/openeval/actions/runs/51133995052), committed) | 55.3 | 63.4 | 59.3 |
| Total tokens/s, Intel Xeon 6975P-C ([run](https://github.com/siddharthgaur1/openeval/actions/runs/51128684546)) | 55.4 | 116.9 | 69.2 |
| Tasks solved of 100, AMD / Intel | 91 / 91 | 91 / 91 | 81 / 84 |

- **Hardware changes the ranking's margins.** `q8_0` is far ahead on the Intel machine and barely on the AMD one. The Intel
  CPU has AMX instructions for 8-bit matrix multiplication and the AMD one doesn't, which would explain it, but this
  wasn't profiled. Benchmark on the machine you will use. The workflow keeps all quantizations on one runner for this reason.
- **Batching helps up to the number of slots.** From 1 to 4 clients total throughput rises. At 8 it stays flat, because the
  server has 4 slots: the rest queue, which shows up as time to first token (about 1.7 s to 5.7 s for `q8_0` on AMD).
- **Quality.** The `q4_k_m` loss is mostly in the instruction-following tasks. On AMD the difference to fp16 is
  unlikely to be chance (p = 0.006); on Intel it is less clear (p = 0.065). The score differs by CPU, probably because
  different kernels round differently.

How it measures, and what to be careful about:

- Every request gets a unique prefix, or the server's prompt cache would make the time to first token look much better.
- Output length is fixed for speed tests, or a quantization that talks more would look slower.
- Three repeats per quantization, in alternating order. Repeats agree on the answers, since temperature is 0; that makes
  the quality score repeatable, not more certain.
- Runners are shared virtual machines with 4 vCPUs, and the client uses some of that CPU. Read the differences, not the
  absolute numbers.
- 100 short tasks written for this repo, one 0.5B model, one llama.cpp version. This says nothing about larger models,
  which usually lose less from quantization.
- The Intel numbers come from that run's log. Its raw JSON is not in this repo.

**GPU:** `bench/vllm_t4_NOT_YET_RUN.ipynb` runs the same script against vLLM on a free Colab or Kaggle T4. Nobody has run it
yet, so there are no GPU results.

## What CI checks

`.github/workflows/k8s-e2e.yml` runs `up.sh` and `e2e.py` on a fresh kind cluster, then deploys a second time. It fails
unless an eval run completes through llama-server, its trace links both services down to one model call
per row and contains none of the prompts, and KEDA adds and removes workers with every queued run completing.

From [one run](https://github.com/siddharthgaur1/openeval/actions/runs/51133994525), 40 eval runs of 10 rows each:

| Seconds | Waiting jobs | Workers (ready) | Finished |
|---|---|---|---|
| 0 | 38 | 1 (1) | 0 |
| 7 | 35 | 1 (1) | 3, then a busy worker is terminated |
| 10 | 36 | 3 (0) | 4 |
| 20 | 30 | 3 (3) | 4 |
| 47 | 0 | 3 (3) | 34 |
| 53 | 0 | 3 (3) | 40 |
| 72 | 0 | 1 (1) | 40 |

The queue grows from 35 to 36 because the terminated worker hands back the job it had reserved, while it still
finishes the one it was running.

## Limitations

- Postgres and Redis are single instances without backups, passwords on Redis or network policies. Use managed
  ones for real data.
- No Ingress or TLS, and no autoscaling of the API or of llama-server, which all workers share.
- Jaeger keeps traces in memory only, and every request is sampled.
- `/metrics` of each API pod covers that pod only; worker counters aren't exported in this setup, because
  the shared directory docker compose uses for them doesn't exist across pods.
- The `kind` image tag never changes, so a rollback there means rebuilding. Use immutable tags elsewhere.
- Tested on single-node kind with Kubernetes 1.32 only, not on a managed cluster.
