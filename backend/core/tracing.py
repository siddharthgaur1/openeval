"""Optional OpenTelemetry tracing: API request -> Celery task -> LLM call as one trace.

Off unless OTEL_EXPORTER_OTLP_ENDPOINT is set. While it is off no SDK is loaded, no
middleware is added and every helper below is a no-op, so deployments that don't ask
for tracing (Render, docker compose) are unaffected.

Hand-written instead of using the opentelemetry-instrumentation-* packages, because
their defaults leak what this app must not export:
  - the ASGI instrumentation records the full URL, and the SSE endpoint carries a JWT
    in `?token=`;
  - both the ASGI and Celery ones record exception messages, and SQLAlchemy puts bound
    parameters (i.e. prompts and completions) into its messages.
So spans carry only the attributes set here, and errors carry only the exception type.

The provider is private to this module, never registered globally: deepeval and litellm
also know how to write OTel spans, and a global provider would export theirs too.
"""

import os
from contextlib import contextmanager

from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode

_provider = None


def enabled() -> bool:
    return bool(os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")) and os.environ.get("OTEL_SDK_DISABLED", "").lower() != "true"


def init_provider(service_name: str, processor=None) -> None:
    """Call once per process. `processor` lets tests swap in an in-memory exporter."""
    global _provider
    from opentelemetry.sdk.resources import SERVICE_NAME, Resource
    from opentelemetry.sdk.trace import TracerProvider

    if processor is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        processor = BatchSpanProcessor(OTLPSpanExporter())
    # Resource.create also merges OTEL_RESOURCE_ATTRIBUTES (the k8s manifests put the pod name there).
    _provider = TracerProvider(resource=Resource.create({SERVICE_NAME: service_name}))
    _provider.add_span_processor(processor)


def shutdown() -> None:
    """Flush buffered spans; without this a pod being scaled down loses its last batch."""
    global _provider
    if _provider is not None:
        _provider.shutdown()
        _provider = None


@contextmanager
def span(name: str, kind: SpanKind = SpanKind.INTERNAL, attributes: dict | None = None, parent=None):
    """Record a span. An escaping exception marks it as an error by type name only."""
    if _provider is None:
        yield trace.INVALID_SPAN
        return
    tracer = _provider.get_tracer("openeval")
    with tracer.start_as_current_span(
        name, context=parent, kind=kind, attributes=attributes, record_exception=False, set_status_on_exception=False
    ) as current:
        try:
            yield current
        except Exception as exc:
            current.set_attribute("error.type", type(exc).__name__)
            current.set_status(Status(StatusCode.ERROR))
            raise


@contextmanager
def llm_span(model: str, purpose: str):
    """Span for one model call. Pass the response to `record_usage` for token counts."""
    attributes = {"gen_ai.operation.name": "chat", "gen_ai.request.model": model, "openeval.llm.purpose": purpose}
    with span(f"chat {model}", SpanKind.CLIENT, attributes) as current:
        yield current


def record_usage(current, response) -> None:
    usage = getattr(response, "usage", None)
    for attribute, field in (("gen_ai.usage.input_tokens", "prompt_tokens"), ("gen_ai.usage.output_tokens", "completion_tokens")):
        value = getattr(usage, field, None)
        if isinstance(value, int):
            current.set_attribute(attribute, value)


class TracingMiddleware:
    """Plain ASGI (not BaseHTTPMiddleware) so SSE responses keep streaming untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # Kubelet probes and Prometheus scrapes would drown out real traffic.
        if scope["type"] != "http" or scope["path"] in ("/health", "/metrics"):
            return await self.app(scope, receive, send)

        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        method = scope["method"]
        with span(method, SpanKind.SERVER, {"http.request.method": method}, propagate.extract(headers)) as current:

            async def traced_send(message):
                if message["type"] == "http.response.start":
                    current.set_attribute("http.response.status_code", message["status"])
                    if message["status"] >= 500:
                        current.set_status(Status(StatusCode.ERROR))
                await send(message)

            try:
                await self.app(scope, receive, traced_send)
            finally:
                # Known only after routing. The template ("/api/evals/{id}"), never the raw
                # path or query string.
                # For included routers FastAPI keeps the full template, prefix included, in its own
                # context; scope["route"] has only the router's part ("/evals/{id}").
                context = scope.get("fastapi", {}).get("effective_route_context")
                route = getattr(context or scope.get("route"), "path", None)
                if route:
                    current.update_name(f"{method} {route}")
                    current.set_attribute("http.route", route)


def setup_api(app) -> None:
    if enabled():
        init_provider("openeval-api")
        app.add_middleware(TracingMiddleware)
        app.router.add_event_handler("shutdown", shutdown)


def setup_celery() -> None:
    """Connect Celery signals. The message headers carry the W3C traceparent, which is what
    joins the API's trace to the worker's across Redis."""
    if not enabled():
        return
    from celery import signals

    signals.worker_process_init.connect(_worker_process_init, weak=False)
    signals.worker_process_shutdown.connect(_worker_process_shutdown, weak=False)
    signals.before_task_publish.connect(_before_publish, weak=False)
    signals.task_prerun.connect(_task_prerun, weak=False)
    signals.task_postrun.connect(_task_postrun, weak=False)


def _worker_process_init(**_):
    # Here rather than at import: the exporter's background thread doesn't survive the
    # fork that prefork does. (The solo pool sends this signal too.)
    init_provider("openeval-worker")


def _worker_process_shutdown(**_):
    shutdown()


def _before_publish(sender=None, headers=None, **_):
    with span(f"publish {sender}", SpanKind.PRODUCER, {"messaging.system": "redis"}):
        propagate.inject(headers)


def _task_prerun(task=None, task_id=None, **_):
    parent = propagate.extract({k: v for k in ("traceparent", "tracestate") if (v := task.request.get(k))})
    manager = span(f"run {task.name}", SpanKind.CONSUMER, {"messaging.message.id": task_id}, parent)
    task.request.otel_span = manager.__enter__()
    task.request.otel_manager = manager


def _task_postrun(task=None, state=None, **_):
    manager = getattr(task.request, "otel_manager", None)
    if manager is None:
        return
    task.request.otel_span.set_attribute("celery.state", state or "UNKNOWN")
    if state == "FAILURE":
        task.request.otel_span.set_status(Status(StatusCode.ERROR))
    manager.__exit__(None, None, None)
