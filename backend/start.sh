#!/bin/bash
set -e

# Without a limit, an unreachable database leaves this container waiting in silence.
# libpq reads the variable.
export PGCONNECT_TIMEOUT="${PGCONNECT_TIMEOUT:-15}"

echo "start.sh: connecting to the database"
if python -m core.db_status; then
  # A migration that fails still stops the container, so the platform keeps the old version.
  alembic upgrade head
else
  # Start anyway: the site then answers, /ready says what is wrong, and it recovers by itself.
  echo "start.sh: starting without the database, migrations will run once it answers"
  (
    until python -m core.db_status && alembic upgrade head; do sleep "${DB_RETRY_SECONDS:-60}"; done
    echo "start.sh: the database is back and up to date"
  ) &
fi
echo "start.sh: starting the API and the worker"

# Free Render plans don't offer a separate Background Worker service, so the API and the
# Celery worker share this container. serve.py keeps them within the plan's 512MB. It
# restarts the worker if that stops, and ends the container if the API does.
exec python serve.py
