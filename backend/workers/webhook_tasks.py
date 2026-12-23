import json
import logging

import httpx

from core.config import settings
from core.database import SessionLocal
from models.webhook import Webhook
from services.webhook_service import BlockedWebhookURL, public_address, sign_payload
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def _post(url: str, body: bytes, headers: dict) -> None:
    extensions = {}
    if not settings.webhook_allow_private_urls:
        # Connect to the address that was checked. Looking the name up again could give another one.
        parsed = httpx.URL(url)
        address = public_address(url)
        headers = {**headers, "Host": parsed.netloc.decode()}
        extensions = {"sni_hostname": parsed.host}
        url = parsed.copy_with(host=address)
    # Redirects are not followed (httpx's default), so they can't lead back inside either.
    with httpx.Client(timeout=10.0, trust_env=False) as client:
        client.post(url, content=body, headers=headers, extensions=extensions).raise_for_status()


@celery_app.task(name="workers.webhook_tasks.deliver_webhook", bind=True, max_retries=3, default_retry_delay=30)
def deliver_webhook(self, webhook_id: str, payload: dict):
    db = SessionLocal()
    try:
        webhook = db.query(Webhook).filter(Webhook.id == webhook_id).first()
        if not webhook or not webhook.is_active:
            return

        body = json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"}
        if webhook.secret:
            headers["X-OpenEval-Signature"] = sign_payload(webhook.secret, body)

        try:
            _post(webhook.url, body, headers)
        except BlockedWebhookURL as exc:
            logger.warning("Webhook %s not delivered: %s", webhook_id, exc)  # retrying can't help
        except (httpx.HTTPError, OSError) as exc:
            raise self.retry(exc=exc)
    finally:
        db.close()
