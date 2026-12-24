import time
from datetime import datetime

from litellm import RateLimitError, completion, completion_cost

from core.database import SessionLocal
from core.metrics import eval_jobs_total
from core.rate_limits import wait_out_rate_limits
from core.redis import publish_progress
from core.tracing import llm_span, record_usage
from models.dataset import Dataset
from models.eval import EvalResult, EvalRun
from models.prompt import PromptTemplate
from services.eval_service import render_prompt, run_eval_row, summarize_run
from services.webhook_service import build_payload, eval_run_events, webhooks_for_event
from workers.celery_app import celery_app
from workers.webhook_tasks import deliver_webhook

ROW_MAX_RETRIES = 1

# Keyed by exception name. The messages themselves can hold keys or host names.
FAILURE_REASONS = {
    "NotFoundError": "model not found, it may have been retired",
    "AuthenticationError": "the provider refused the API key, or none is set",
    "RateLimitError": "the provider's rate limit or quota is used up",
    "APIConnectionError": "the provider is not reachable",
    "Timeout": "the provider did not answer in time",
    "BadRequestError": "the provider rejected the request",
}


def failure_reason(exc: Exception) -> str:
    name = type(exc).__name__
    return FAILURE_REASONS.get(name, name)


def _run_single_row(*, eval_run: EvalRun, template, row):
    prompt = render_prompt(template, row.input)

    def call_target():
        # Timed here so that waiting for a rate limit doesn't count as the model's latency.
        start = time.perf_counter()
        with llm_span(eval_run.target_model, "target") as span:
            response = completion(model=eval_run.target_model, messages=[{"role": "user", "content": prompt}])
            record_usage(span, response)
        return response, (time.perf_counter() - start) * 1000

    response, latency_ms = wait_out_rate_limits(call_target)
    output = response.choices[0].message.content or ""
    try:
        cost = completion_cost(completion_response=response)
    except Exception:
        cost = 0.0
    scores, score_details = run_eval_row(judge_model=eval_run.judge_model, metrics=eval_run.metrics, row=row, output=output)
    return EvalResult(
        eval_run_id=eval_run.id,
        dataset_row_id=row.id,
        output=output,
        scores=scores,
        score_details=score_details,
        latency_ms=latency_ms,
        cost_usd=cost,
    )


@celery_app.task(name="workers.tasks.run_eval_job", bind=True, max_retries=2)
def run_eval_job(self, eval_run_id: str):
    db = SessionLocal()
    try:
        eval_run = db.query(EvalRun).filter(EvalRun.id == eval_run_id).first()
        if not eval_run:
            return

        dataset = db.query(Dataset).filter(Dataset.id == eval_run.dataset_id).first()
        template = (
            db.query(PromptTemplate).filter(PromptTemplate.id == eval_run.prompt_template_id).first()
            if eval_run.prompt_template_id
            else None
        )

        eval_run.status = "running"
        eval_run.total_rows = len(dataset.rows)
        eval_run.completed_rows = 0
        eval_run.failed_rows = 0
        first_failure = None
        db.commit()
        publish_progress(str(eval_run.id), {"status": "running", "total_rows": eval_run.total_rows, "completed_rows": 0, "failed_rows": 0})

        for row in dataset.rows:
            attempt = 0
            while True:
                try:
                    result = _run_single_row(eval_run=eval_run, template=template, row=row)
                    db.add(result)
                    eval_run.completed_rows += 1
                    break
                except Exception as exc:
                    attempt += 1
                    # A rate limit was already waited for, and a second try would spend even more of it.
                    if attempt > ROW_MAX_RETRIES or isinstance(exc, RateLimitError):
                        db.add(EvalResult(eval_run_id=eval_run.id, dataset_row_id=row.id, error=str(exc)))
                        eval_run.failed_rows += 1
                        first_failure = first_failure or failure_reason(exc)
                        break
            db.commit()
            publish_progress(
                str(eval_run.id),
                {
                    "status": "running",
                    "total_rows": eval_run.total_rows,
                    "completed_rows": eval_run.completed_rows,
                    "failed_rows": eval_run.failed_rows,
                },
            )

        eval_run.summary = summarize_run(db, eval_run)
        eval_run.status = "completed" if eval_run.failed_rows < eval_run.total_rows else "failed"
        if first_failure:
            eval_run.error = f"{eval_run.failed_rows} of {eval_run.total_rows} rows failed. First failure: {first_failure}"
        eval_run.finished_at = datetime.utcnow()
        eval_jobs_total.labels(status=eval_run.status).inc()
        db.commit()
        publish_progress(
            str(eval_run.id),
            {"status": eval_run.status, "total_rows": eval_run.total_rows, "completed_rows": eval_run.completed_rows, "failed_rows": eval_run.failed_rows, "summary": eval_run.summary},
        )

        for event in eval_run_events(eval_run):
            for webhook in webhooks_for_event(db, eval_run.project_id, event):
                deliver_webhook.delay(str(webhook.id), build_payload(event, eval_run))
    finally:
        db.close()
