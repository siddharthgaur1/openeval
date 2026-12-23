from types import SimpleNamespace

import pytest
from celery import Celery
from celery.contrib.testing.worker import start_worker
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from core import tracing
from workers import tasks

SECRET = "sk-very-secret"


@pytest.fixture
def spans():
    exporter = InMemorySpanExporter()
    tracing.init_provider("test", SimpleSpanProcessor(exporter))
    yield exporter
    tracing.shutdown()


@pytest.fixture
def traced_celery(monkeypatch):
    """A real (in-memory broker) Celery round trip with the tracing signals connected."""
    from celery import signals

    connected = [
        (signals.before_task_publish, tracing._before_publish),
        (signals.task_prerun, tracing._task_prerun),
        (signals.task_postrun, tracing._task_postrun),
    ]
    for signal, handler in connected:
        signal.connect(handler, weak=False)
    yield Celery("test", broker="memory://", backend="cache+memory://")
    for signal, handler in connected:
        signal.disconnect(handler)


def _run_row(prompt, completion, monkeypatch):
    monkeypatch.setattr(tasks, "completion", completion)
    monkeypatch.setattr(tasks, "completion_cost", lambda **_: 0.0)
    eval_run = SimpleNamespace(id=None, target_model="openai/tiny", judge_model="openai/tiny", metrics=["exact_match"])
    row = SimpleNamespace(id=None, input=prompt, expected_output="ok", context=None)
    return tasks._run_single_row(eval_run=eval_run, template=None, row=row)


def _response(text):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=SimpleNamespace(prompt_tokens=7, completion_tokens=3),
    )


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    app = FastAPI()
    tracing.setup_api(app)

    assert app.user_middleware == []
    assert tracing._provider is None
    headers = {}
    tracing._before_publish(sender="t", headers=headers)
    assert headers == {}
    with tracing.llm_span("m", "target") as span:
        tracing.record_usage(span, _response("x"))
        assert not span.is_recording()


def test_sdk_disabled_wins_over_endpoint(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    assert tracing.enabled()
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")
    assert not tracing.enabled()


def test_one_trace_from_api_through_celery_to_llm(spans, traced_celery, monkeypatch):
    @traced_celery.task(name="job")
    def job():
        _run_row("the prompt", lambda **_: _response("the completion"), monkeypatch)

    app = FastAPI()
    app.add_middleware(tracing.TracingMiddleware)
    router = APIRouter(prefix="/evals")  # included under a prefix, as in main.py

    @router.post("/{eval_id}")
    def create(eval_id: str):
        job.delay().get(timeout=10)

    app.include_router(router, prefix="/api")

    with start_worker(traced_celery, pool="solo", perform_ping_check=False):
        response = TestClient(app).post("/api/evals/42", headers={"traceparent": f"00-{'a' * 32}-{'b' * 16}-01"})
    assert response.status_code == 200

    by_name = {s.name: s for s in spans.get_finished_spans()}
    server, publish, run, llm = (by_name[n] for n in ("POST /api/evals/{eval_id}", "publish job", "run job", "chat openai/tiny"))
    assert {format(s.context.trace_id, "032x") for s in by_name.values()} == {"a" * 32}
    assert publish.parent.span_id == server.context.span_id
    assert run.parent.span_id == publish.context.span_id
    assert llm.parent.span_id == run.context.span_id
    assert server.attributes["http.response.status_code"] == 200
    assert run.attributes["celery.state"] == "SUCCESS"
    assert llm.attributes["gen_ai.usage.input_tokens"] == 7
    assert llm.attributes["gen_ai.usage.output_tokens"] == 3


def test_spans_never_carry_prompts_completions_tokens_or_error_text(spans, monkeypatch):
    app = FastAPI()
    app.add_middleware(tracing.TracingMiddleware)

    @app.get("/stream/{item}")
    def stream(item: str):
        raise RuntimeError(f"INSERT ... parameters: {SECRET}")

    TestClient(app, raise_server_exceptions=False).get(
        f"/stream/{SECRET}?token={SECRET}", headers={"Authorization": f"Bearer {SECRET}"}
    )
    _run_row(SECRET, lambda **_: _response(SECRET), monkeypatch)

    def failing(**_):
        raise ValueError(f"bad key {SECRET}")

    with pytest.raises(ValueError):
        _run_row(SECRET, failing, monkeypatch)

    finished = spans.get_finished_spans()
    assert len(finished) == 3
    assert SECRET not in "".join(s.to_json() for s in finished)
    assert [s.attributes.get("error.type") for s in finished] == ["RuntimeError", None, "ValueError"]


def test_health_and_metrics_are_not_traced(spans):
    app = FastAPI()
    app.add_middleware(tracing.TracingMiddleware)
    app.get("/health")(lambda: "ok")
    TestClient(app).get("/health")
    assert spans.get_finished_spans() == ()
