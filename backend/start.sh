#!/bin/bash
set -e

alembic upgrade head

# Free Render plans don't offer a separate Background Worker service, so the API and the
# Celery worker share this container. serve.py keeps them within the plan's 512MB. It
# restarts the worker if that stops, and ends the container if the API does.
exec python serve.py
