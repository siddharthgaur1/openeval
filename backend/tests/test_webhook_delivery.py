import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.config import settings
from services.webhook_service import BlockedWebhookURL, public_address, sign_payload
from workers import webhook_tasks
from workers.celery_app import celery_app


@pytest.fixture
def receiver():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append((dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(port=server.server_port, received=received)
    server.shutdown()
    server.server_close()


def _deliver(monkeypatch, url):
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(url=url, secret="s", is_active=True)
    monkeypatch.setattr(webhook_tasks, "SessionLocal", lambda: db)
    webhook_tasks.deliver_webhook.run("wh-1", {"event": "eval.completed"})


@pytest.mark.parametrize("task", ["workers.tasks.run_eval_job", "workers.webhook_tasks.deliver_webhook"])
def test_every_task_goes_to_the_queue_the_worker_reads(task):
    assert celery_app.amqp.router.route({}, task)["queue"].name == "evals"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/x",
        "http://localhost:6379/",
        "http://10.0.0.5/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://2130706433/",
        "file:///etc/passwd",
        "not a url",
    ],
)
def test_private_and_malformed_urls_are_refused(url):
    with pytest.raises(BlockedWebhookURL):
        public_address(url)


def test_a_private_url_is_never_called(monkeypatch, receiver):
    _deliver(monkeypatch, f"http://127.0.0.1:{receiver.port}/hook")
    assert receiver.received == []


def test_delivery_is_signed_and_goes_to_the_address_that_was_checked(monkeypatch, receiver):
    # The name does not exist, so this only works if delivery uses the checked address.
    monkeypatch.setattr(webhook_tasks, "public_address", lambda url: "127.0.0.1")
    _deliver(monkeypatch, f"http://hooks.invalid:{receiver.port}/hook")
    [(headers, body)] = receiver.received
    assert headers["Host"] == f"hooks.invalid:{receiver.port}"
    assert headers["X-OpenEval-Signature"] == sign_payload("s", body)


def test_private_urls_can_be_allowed_when_self_hosting(monkeypatch, receiver):
    monkeypatch.setattr(settings, "webhook_allow_private_urls", True)
    _deliver(monkeypatch, f"http://127.0.0.1:{receiver.port}/hook")
    assert len(receiver.received) == 1


def test_a_name_with_any_private_address_is_refused(monkeypatch):
    found = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 80)) for ip in ("93.184.216.34", "10.0.0.1")]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_, **__: found)
    with pytest.raises(BlockedWebhookURL):
        public_address("http://example.com/")
