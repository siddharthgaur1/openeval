#!/bin/bash
set -e

# Without a limit, an unreachable database leaves this container waiting in silence. With one,
# it exits with the reason in the log and the platform starts it again. libpq reads the variable.
export PGCONNECT_TIMEOUT="${PGCONNECT_TIMEOUT:-15}"

echo "start.sh: connecting to the database and applying migrations"
alembic upgrade head
echo "start.sh: starting the API and the worker"

# Free Render plans don't offer a separate Background Worker service, so the API and the
# Celery worker share this container. serve.py keeps them within the plan's 512MB. It
# restarts the worker if that stops, and ends the container if the API does.
exec python serve.py
