"""The public demo's read-only guest: one shared user and a project of sample data.

The traces are generated. The two eval runs are real: qwen2.5:1.5b on Ollama answered these
eight questions with both prompts on 2026-12-25, and the answers below are what it said.
"""

import random
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.security import hash_password
from models.dataset import Dataset, DatasetRow
from models.eval import EvalResult, EvalRun
from models.experiment import Experiment
from models.organization import Membership, Organization
from models.project import Project
from models.prompt import PromptTemplate
from models.trace import Trace
from models.user import User
from services.eval_service import run_eval_row
from services.organization_service import get_default_project

# Users can choose their email but not their id, so only _seed can create this account.
GUEST_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")

# (question, expected answer, shop policy)
_QA = [
    ("How long do I have to return an item?", "30 days", "Items can be returned within 30 days of delivery."),
    ("Which payment methods do you accept?", "UPI, cards and net banking", "We accept UPI, credit and debit cards, and net banking."),
    ("How do I change my delivery address?", "Open the order and choose Edit address before it ships", "Until an order ships, open it and choose Edit address."),
    ("When will my refund arrive?", "Within 5 working days", "Refunds reach your account within 5 working days."),
    ("Do you deliver on Sundays?", "No", "We deliver Monday to Saturday."),
    ("Is there a fee for cash on delivery?", "Yes, 40 rupees", "Cash on delivery costs 40 rupees per order."),
    ("Can I cancel after the order ships?", "No, but you can return it", "Orders cannot be cancelled after shipping. You can return them instead."),
    ("How do I contact support?", "Chat in the app from 9 am to 9 pm", "Support is available by chat in the app, 9 am to 9 pm."),
]
_POLICY = "\n\nShop policy: " + " ".join(policy for _, _, policy in _QA) + "\nQuestion: $input"
_METRICS = ["exact_match", "f1", "rouge_l"]
_RUNS = [
    {
        "name": "support-v1",
        "status": "staging",
        "template": "Answer the customer in one short sentence." + _POLICY,
        "answers": [
            "You have 30 days to return an item.",
            "We accept UPI, credit and debit cards, and net banking.",
            "You can change your delivery address by editing the order before it ships.",
            "Your refund will reach your account within 5 working days.",
            "We deliver Monday to Saturday.",
            "There is a fee of 40 rupees for cash on delivery.",
            "Orders cannot be cancelled after shipping.",
            "You can contact support through chat in the app, available from 9 am to 9 pm.",
        ],
        # Only the percentiles of this run were kept, so its rows have no latency.
        "latencies": [0] * 8,
        "percentiles": (1158, 2424, 2873),
    },
    {
        "name": "support-v2",
        "status": "production",
        "template": "Reply with only the answer, no more than eight words." + _POLICY,
        "answers": [
            "30 days.",
            "UPI, credit/debit cards, net banking.",
            "Edit address after order ships.",
            "Within 5 working days.",
            "No, delivery is Monday to Saturday.",
            "Yes, 40 rupees per order.",
            "No, orders cannot be canceled after shipping.",
            "Chat in app, 9 am to 9 pm.",
        ],
        "latencies": [2700, 1700, 843, 707, 886, 1000, 934, 1100],
        "percentiles": (984, 2400, 2700),
    },
]
# (model, typical latency in ms, $ per 1k prompt tokens, $ per 1k completion tokens, share of calls)
_MODELS = [
    ("openai/gpt-4o-mini", 900, 0.00015, 0.0006, 6),
    ("anthropic/claude-haiku-4-5", 1100, 0.001, 0.005, 4),
    ("ollama/llama3.2", 3800, 0, 0, 3),
    ("groq/llama-3.3-70b", 420, 0.00059, 0.00079, 3),
]


def ensure_guest(db: Session) -> User:
    """The guest user, created with its sample project on first use. Commits."""
    if not db.query(User.id).filter(User.id == GUEST_ID).first():
        try:
            _seed(db)
            db.commit()
        except IntegrityError:  # another request created the guest first
            db.rollback()
    # The lock stops two requests from both moving the dates.
    guest = db.query(User).filter(User.id == GUEST_ID).with_for_update().one()
    _keep_recent(db, get_default_project(db, guest))
    db.commit()
    return guest


def _keep_recent(db: Session, project: Project) -> None:
    """Move the sample traces forward once a day, so "today" and "this week" are never empty."""
    traces = db.query(Trace).filter(Trace.project_id == project.id)
    age = datetime.now(timezone.utc) - traces.with_entities(func.max(Trace.created_at)).scalar()
    if age > timedelta(days=1):
        traces.update({Trace.created_at: Trace.created_at + age}, synchronize_session=False)


def _seed(db: Session) -> None:
    # Nobody knows this password: the only way in is POST /auth/guest. The random email cannot clash with a real account.
    guest = User(id=GUEST_ID, email=f"guest-{secrets.token_hex(8)}@example.com", hashed_password=hash_password(secrets.token_urlsafe(32)))
    org = Organization(name="Sample shop")
    db.add_all([guest, org])
    db.flush()
    project = Project(organization_id=org.id, name="support-bot")
    db.add_all([Membership(organization_id=org.id, user_id=guest.id, role="viewer"), project])
    db.flush()
    owner = {"user_id": guest.id, "project_id": project.id}

    now = datetime.now(timezone.utc)
    rng = random.Random(4)
    for i in range(140):
        model, base_ms, prompt_price, completion_price, _ = rng.choices(_MODELS, [m[4] for m in _MODELS])[0]
        question, answer, _ = rng.choice(_QA)
        prompt_tokens, completion_tokens = rng.randint(180, 1400), rng.randint(40, 420)
        failed = rng.random() < 0.05
        db.add(
            Trace(
                **owner,
                name="support-answer",
                model=model,
                prompt=question,
                response="" if failed else answer,
                latency_ms=30000 if failed else round(base_ms * rng.lognormvariate(0, 0.45)),
                prompt_tokens=prompt_tokens,
                completion_tokens=0 if failed else completion_tokens,
                cost_usd=0 if failed else round((prompt_tokens * prompt_price + completion_tokens * completion_price) / 1000, 6),
                error="Timeout: no response after 30 s" if failed else None,
                tags={"sample": True},
                created_at=now - timedelta(days=14 * rng.random() * rng.random()) if i else now,
            )
        )

    dataset = Dataset(**owner, name="support-questions")
    db.add(dataset)
    db.flush()
    rows = [DatasetRow(dataset_id=dataset.id, input=q, expected_output=a, context=c, tags={}) for q, a, c in _QA]
    db.add_all(rows)
    db.flush()

    run_ids = []
    for version, recorded in enumerate(_RUNS, start=1):
        prompt = PromptTemplate(
            **owner, name="support-answer", version=version, template=recorded["template"], variables=["input"], status=recorded["status"]
        )
        db.add(prompt)
        db.flush()
        scores = [run_eval_row(judge_model="", metrics=_METRICS, row=row, output=answer)[0] for row, answer in zip(rows, recorded["answers"])]
        p50, p95, p99 = recorded["percentiles"]
        run = EvalRun(
            **owner,
            dataset_id=dataset.id,
            prompt_template_id=prompt.id,
            name=recorded["name"],
            target_model="ollama/qwen2.5:1.5b",
            judge_model="ollama/qwen2.5:1.5b",
            metrics=_METRICS,
            status="completed",
            total_rows=len(rows),
            completed_rows=len(rows),
            summary={
                "row_count": len(rows),
                "failed_row_count": 0,
                "avg_scores": {m: sum(s[m] for s in scores) / len(scores) for m in _METRICS},
                "total_cost_usd": 0,
                "p50_latency_ms": p50,
                "p95_latency_ms": p95,
                "p99_latency_ms": p99,
            },
            finished_at=now,
        )
        db.add(run)
        db.flush()
        run_ids.append(run.id)
        for row, answer, score, latency in zip(rows, recorded["answers"], scores, recorded["latencies"]):
            db.add(EvalResult(eval_run_id=run.id, dataset_row_id=row.id, output=answer, scores=score, score_details={}, latency_ms=latency))

    db.add(Experiment(**owner, name="shorter answers", baseline_run_id=run_ids[0], run_ids=[str(r) for r in run_ids]))
