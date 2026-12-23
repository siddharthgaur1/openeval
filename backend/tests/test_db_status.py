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


def test_ready_follows_the_database_while_health_does_not(monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr(main, "database_problem", lambda: "connection refused")
    response = client.get("/ready")
    assert (response.status_code, response.json()) == (503, {"status": "unavailable", "database": "connection refused"})
    assert client.get("/health").status_code == 200
    monkeypatch.setattr(main, "database_problem", lambda: None)
    assert client.get("/ready").json() == {"status": "ok", "database": "ok"}
