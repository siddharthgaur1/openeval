"""What a user sees when the model behind an eval run is not usable."""

from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import main
from api import evals as evals_api
from workers import tasks


class NotFoundError(Exception):
    """Named like LiteLLM's, whose constructor differs between versions."""


def _run(monkeypatch, rows, run_row):
    run = SimpleNamespace(id=uuid4(), dataset_id=1, prompt_template_id=None, project_id=1, error=None, status="pending")
    db = MagicMock()
    db.query.return_value.filter.return_value.first.side_effect = [run, SimpleNamespace(rows=rows)]
    monkeypatch.setattr(tasks, "SessionLocal", lambda: db)
    monkeypatch.setattr(tasks, "publish_progress", lambda *a: None)
    monkeypatch.setattr(tasks, "summarize_run", lambda *a: {})
    monkeypatch.setattr(tasks, "eval_run_events", lambda *a: [])
    monkeypatch.setattr(tasks, "_run_single_row", run_row)
    tasks.run_eval_job.run(str(run.id))
    return run


def test_a_failed_run_says_why_without_the_providers_message(monkeypatch):
    def fail(**kwargs):
        raise NotFoundError("gone, sent with key hunter2")

    run = _run(monkeypatch, [SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())], fail)
    assert run.status == "failed"
    assert run.error == "2 of 2 rows failed. First failure: model not found, it may have been retired"


def test_a_run_without_failures_has_no_error(monkeypatch):
    run = _run(monkeypatch, [SimpleNamespace(id=uuid4())], lambda **kwargs: MagicMock())
    assert (run.status, run.error) == ("completed", None)


@pytest.mark.parametrize("name", ["NotFoundError", "AuthenticationError", "RateLimitError", "APIConnectionError", "Timeout", "BadRequestError"])
def test_the_known_failures_exist_in_litellm(name):
    import litellm

    assert issubclass(getattr(litellm, name), Exception)
    assert name in tasks.FAILURE_REASONS


def test_the_forms_get_the_configured_model(monkeypatch):
    monkeypatch.setattr(evals_api.settings, "judge_model", "groq/some-model")
    assert TestClient(main.app).get("/api/evals/default-model").json() == {"model": "groq/some-model"}
