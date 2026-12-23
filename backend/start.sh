#!/bin/bash
set -e

alembic upgrade head

# Free Render plans don't offer a separate Background Worker service, so the API and the
# Celery worker share this container. serve.py keeps them within the plan's 512MB, and
# ends the container when either one stops, so that Render restarts it.
exec python serve.py
