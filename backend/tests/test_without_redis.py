"""What still works when Redis is gone, as when a free provider deletes an idle database."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
import redis
from fastapi import HTTPException

import core.redis
from api import evals as evals_api
from schemas.eval import EvalRunCreate
from services import rate_limit


@pytest.fixture
def no_redis(monkeypatch):
    client = redis.Redis.from_url("redis://:hunter2@127.0.0.1:1/0")
    monkeypatch.setattr(core.redis, "redis_client", client)
    monkeypatch.setattr(rate_limit, "redis_client", client)


def test_requests_are_allowed(no_redis):
    assert rate_limit.check_rate_limit("user-1", limit=5, window_seconds=60) == (True, 5)


@pytest.mark.parametrize(
    "error, reason",
    [
        (redis.ConnectionError("Error -2 connecting to db.example:6379. Name or service not known."), "host name not found"),
        (redis.ConnectionError("Error 111 connecting to db.example:6379."), "cannot connect"),
        (redis.TimeoutError("Timeout connecting to db.example"), "no answer in time"),
        (redis.AuthenticationError("WRONGPASS for db.example"), "password refused"),
    ],
)
def test_the_reason_never_repeats_the_clients_message(monkeypatch, error, reason):
    monkeypatch.setattr(core.redis, "redis_client", MagicMock(ping=MagicMock(side_effect=error)))
    assert core.redis.redis_problem() == reason


def test_a_new_eval_run_is_refused_and_not_saved(no_redis, monkeypatch):
    monkeypatch.setattr(evals_api, "check_project_role", MagicMock())
    monkeypatch.setattr(evals_api, "check_quota", MagicMock())
    db = MagicMock()
    payload = EvalRunCreate(dataset_id=uuid4(), name="run", target_model="m", metrics=["exact_match"])
    with pytest.raises(HTTPException) as exc_info:
        evals_api.create_eval_run(payload, db=db, current_user=MagicMock())
    assert exc_info.value.status_code == 503
    db.add.assert_not_called()
