"""Block until the database schema is at least as new as this image's code (k8s init container)."""

import time

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from core.database import engine


def schema_ready(current: str | None, head: str, known: set[str]) -> bool:
    # A revision this image doesn't know means the database is ahead: we are an older image,
    # e.g. in a rollback, and waiting for it to go back would block forever.
    return current is not None and (current == head or current not in known)


def main() -> None:
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    head = script.get_current_head()
    known = {revision.revision for revision in script.walk_revisions()}
    while True:
        try:
            with engine.connect() as connection:
                current = MigrationContext.configure(connection).get_current_revision()
            state = f"schema at {current}, need {head}"
        except Exception as exc:
            current, state = None, f"database not reachable ({type(exc).__name__})"
        print(state, flush=True)
        if schema_ready(current, head, known):
            return
        time.sleep(3)


if __name__ == "__main__":
    main()
