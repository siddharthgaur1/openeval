from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from api.auth import guest_login, register
from api.deps import get_current_user
from api.organizations import invite_member
from core.config import settings
from models.user import User
from schemas.auth import UserCreate
from schemas.organization import InviteMemberRequest
from services.demo_service import _METRICS, _QA, _RUNS, GUEST_EMAIL
from services.eval_service import run_eval_row


def _call_as(monkeypatch, email, method):
    user = User(id=uuid4(), email=email, hashed_password="x")
    monkeypatch.setattr("api.deps._resolve_user", lambda token, db: (user, None))
    monkeypatch.setattr("api.deps.check_rate_limit", lambda *a, **k: (True, 0))
    request = MagicMock(method=method)
    return get_current_user(request=request, credentials=None, token="t", db=MagicMock())


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_guest_cannot_write(monkeypatch, method):
    with pytest.raises(HTTPException) as exc_info:
        _call_as(monkeypatch, GUEST_EMAIL, method)
    assert exc_info.value.status_code == 403


def test_guest_can_read_and_others_can_write(monkeypatch):
    assert _call_as(monkeypatch, GUEST_EMAIL, "GET").email == GUEST_EMAIL
    assert _call_as(monkeypatch, "u@example.org", "POST").email == "u@example.org"


def test_guest_login_is_off_by_default(monkeypatch):
    monkeypatch.setattr(settings, "demo_guest", False)
    with pytest.raises(HTTPException) as exc_info:
        guest_login(db=MagicMock())
    assert exc_info.value.status_code == 404


def test_nobody_can_register_as_the_guest():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    with pytest.raises(HTTPException) as exc_info:
        register(UserCreate(email=GUEST_EMAIL, password="x"), db=db)
    assert exc_info.value.status_code == 409


def test_guest_cannot_be_invited_to_another_organization():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.side_effect = [MagicMock(role="owner"), MagicMock(email=GUEST_EMAIL)]
    with pytest.raises(HTTPException) as exc_info:
        invite_member(uuid4(), InviteMemberRequest(email=GUEST_EMAIL, role="viewer"), db=db, current_user=MagicMock())
    assert exc_info.value.status_code == 404


@pytest.mark.parametrize(("run", "f1", "rouge_l"), [(0, 0.3205566, 0.3096870), (1, 0.453, 0.436)])
def test_recorded_answers_reproduce_the_original_scores(run, f1, rouge_l):
    scores = [
        run_eval_row(judge_model="", metrics=_METRICS, row=MagicMock(input=q, expected_output=a, context=c), output=answer)[0]
        for (q, a, c), answer in zip(_QA, _RUNS[run]["answers"], strict=True)
    ]
    assert sum(s["f1"] for s in scores) / 8 == pytest.approx(f1, abs=5e-4)
    assert sum(s["rouge_l"] for s in scores) / 8 == pytest.approx(rouge_l, abs=5e-4)
