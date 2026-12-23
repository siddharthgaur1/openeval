"""Say whether the database answers, in words that are safe to show publicly.

`python -m core.db_status` prints the status and exits 1 if it does not (see start.sh).
"""

import sys

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from core.config import settings

# The driver's message can hold the host and user name, so only these descriptions leave here.
REASONS = [
    ("could not translate host name", "host name not found"),
    ("authentication failed", "user name or password refused"),
    ("quota", "provider quota used up"),
    ("endpoint", "the provider refused the endpoint (disabled or deleted)"),
    ("does not exist", "database or role does not exist"),
    ("connection refused", "connection refused"),
    ("timeout expired", "no answer in time"),
    ("timed out", "no answer in time"),
    ("too many connections", "too many connections"),
    ("ssl", "secure connection failed"),
]


def describe(error: Exception) -> str:
    message = str(error).lower()
    return next((reason for pattern, reason in REASONS if pattern in message), "cannot connect")


def database_problem() -> str | None:
    """None if the database answers a query, otherwise a short reason."""
    try:
        # Its own connection, so the answer never waits for a free one in the API's pool.
        engine = create_engine(settings.database_url, poolclass=NullPool, connect_args={"connect_timeout": 10})
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, ValueError) as exc:
        return describe(exc)
    return None


if __name__ == "__main__":
    problem = database_problem()
    print(f"database: {problem or 'ok'}", flush=True)
    sys.exit(1 if problem else 0)
