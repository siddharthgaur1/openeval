import pytest
from fastapi.testclient import TestClient

import main
from core import db_status


@pytest.mark.parametrize(
    "message, reason",
    [
        ('could not translate host name "db.example" to address', "host name not found"),
        ('FATAL: password authentication failed for user "owner"', "user name or password refused"),
        ("ERROR: Your project has exceeded the compute time quota.", "provider quota used up"),
        ('connection to server at "db.example" failed: timeout expired', "no answer in time"),
        ("something new about db.example", "cannot connect"),
    ],
)
def test_the_reason_never_repeats_the_drivers_message(message, reason):
    assert db_status.describe(Exception(message)) == reason


def test_an_unreachable_database_is_reported(monkeypatch):
    monkeypatch.setattr(db_status.settings, "database_url", "postgresql://owner:hunter2@127.0.0.1:1/x")
    assert db_status.database_problem() == "connection refused"


def test_a_malformed_url_is_reported(monkeypatch):
    monkeypatch.setattr(db_status.settings, "database_url", "not a url")
    assert db_status.database_problem() == "cannot connect"


@pytest.mark.parametrize("database, redis", [("connection refused", None), (None, "host name not found")])
def test_ready_needs_both_services_while_health_needs_neither(monkeypatch, database, redis):
    client = TestClient(main.app)
    monkeypatch.setattr(main, "database_problem", lambda: database)
    monkeypatch.setattr(main, "redis_problem", lambda: redis)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": database or "ok", "redis": redis or "ok"}
    assert client.get("/health").status_code == 200


def test_ready_when_both_answer(monkeypatch):
    monkeypatch.setattr(main, "database_problem", lambda: None)
    monkeypatch.setattr(main, "redis_problem", lambda: None)
    response = TestClient(main.app).get("/ready")
    assert (response.status_code, response.json()) == (200, {"status": "ok", "database": "ok", "redis": "ok"})
