import os
from pathlib import Path

from celery import Celery
from celery.signals import heartbeat_sent, worker_process_shutdown

from core.config import settings
from core.tracing import setup_celery

celery_app = Celery("openeval", broker=settings.redis_url, backend=settings.redis_url)
# Every task, webhooks included: workers are started with `-Q evals` and read nothing else.
celery_app.conf.task_routes = {"workers.*": {"queue": "evals"}}
celery_app.autodiscover_tasks(["workers"])
setup_celery()  # no-op unless OTEL_EXPORTER_OTLP_ENDPOINT is set


@heartbeat_sent.connect
def _touch_heartbeat_file(**kwargs):
    """Kubernetes probes read this file's age. A worker has no HTTP port to probe, and
    `celery inspect ping` would import the whole app on every check."""
    if path := os.environ.get("WORKER_HEARTBEAT_FILE"):
        Path(path).touch()


@worker_process_shutdown.connect
def _mark_prometheus_process_dead(pid, **kwargs):
    """Required for correct Prometheus multiprocess mode with Celery's prefork pool:
    without this, a dead worker subprocess's mmap'd metric file is left behind and
    double-counted (or stale) the next time a subprocess reuses that PID.
    """
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        multiprocess.mark_process_dead(pid)
