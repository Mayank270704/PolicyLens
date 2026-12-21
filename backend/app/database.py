"""SQLAlchemy engine/session setup. SQLite by default (zero external
service dependency, CPU-only, free) -- swappable to PostgreSQL later via
DATABASE_URL, per docs/architecture/DATA_MODEL.md's proposed migration
path, without any model code changes (SQLAlchemy abstracts the dialect).
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Generator
from contextlib import closing
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import REPO_ROOT, get_settings
from backend.app.models.base import Base

_settings = get_settings()

# timeout: seconds a connection waits for another's write lock (the analysis worker and the API write
# concurrently) before raising "database is locked".
_connect_args = {"check_same_thread": False, "timeout": 30} if _settings.database_url.startswith("sqlite") else {}
engine = create_engine(_settings.database_url, connect_args=_connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

log = logging.getLogger(__name__)

ALEMBIC_INI = REPO_ROOT / "alembic.ini"


def _alembic_config(connection):
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["connection"] = connection  # env.py runs on this connection and leaves logging alone
    return cfg


def _head_revision(cfg) -> str:
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(cfg).get_current_head()


def _legacy_revision(insp) -> str:
    """The migration a database made by Base.metadata.create_all (before init_db ran migrations) matches,
    read from the schema features each later migration adds."""
    tables = set(insp.get_table_names())
    if "comment_source_aliases" not in tables:
        return "91d0b35d3fb2"
    if "sentiment_predictions" not in tables:
        return "b0dbe0834556"
    if "is_off_topic" not in {c["name"] for c in insp.get_columns("concern_groups")}:
        return "c4e1a7d2f9b3"
    if not {"import_runs", "submitter_contacts"} <= tables:
        return "d7a3c9e15b20"
    if not {"users", "analysis_jobs"} <= tables:
        return "e8f2a6b41c07"
    if "policy_section_id" not in {c["name"] for c in insp.get_columns("comment_source_aliases")}:
        return "f3b9d1c4a2e6"
    if "review_reason" not in {c["name"] for c in insp.get_columns("stance_predictions")}:
        return "a4c7e2f9b1d3"
    return "a9c4e2f71d35"


def backup_sqlite(eng: Engine, label: str) -> Path | None:
    """Back up a file-backed SQLite database next to itself with SQLite's online backup API, which copies a
    transaction-consistent snapshot even while another connection is writing (a plain file copy can catch
    a half-written page or miss the -wal file). Returns the backup's path, or None if `eng` is not a
    file-backed SQLite database."""
    db = eng.url.database
    if eng.url.get_backend_name() != "sqlite" or not db or db == ":memory:" or not Path(db).is_file():
        return None
    src = Path(db)
    dst = src.with_name(f"{src.stem}.{label}-{datetime.now():%Y%m%d-%H%M%S}{src.suffix}")
    n = 1
    while dst.exists():  # two backups in the same second never overwrite each other
        dst = src.with_name(f"{src.stem}.{label}-{datetime.now():%Y%m%d-%H%M%S}-{n}{src.suffix}")
        n += 1
    with closing(sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)) as source, \
            closing(sqlite3.connect(dst)) as target:
        source.backup(target)
    return dst


def _backup_sqlite(eng: Engine, revision: str | None) -> Path | None:
    """Back up a file-backed SQLite database before migrating it. Returns the backup's path."""
    return backup_sqlite(eng, f"pre-migration-{revision or 'none'}")


def migrate(eng: Engine | None = None) -> dict:
    """Bring the database to the current schema.

    - empty database: create every table, then stamp the head revision;
    - database with an alembic_version: upgrade to head;
    - database made by create_all with no alembic_version (every database before this function existed):
      stamp the revision its schema matches, then upgrade to head.
    A file-backed SQLite database is copied next to itself before any upgrade."""
    from alembic import command
    from alembic.runtime.migration import MigrationContext

    eng = eng or engine
    with eng.connect() as conn:  # read-only detection
        head = _head_revision(_alembic_config(conn))
        current = MigrationContext.configure(conn).get_current_revision()
        insp = inspect(conn)
        app_tables = set(Base.metadata.tables) & set(insp.get_table_names())
        start = current or (_legacy_revision(insp) if app_tables else None)
    if start is None:
        with eng.begin() as conn:
            Base.metadata.create_all(bind=conn)
            command.stamp(_alembic_config(conn), head)
        return {"action": "created", "revision": head}
    if current == head:
        return {"action": "current", "revision": head}
    backup = _backup_sqlite(eng, start) if start != head else None  # before anything is written
    with eng.begin() as conn:
        cfg = _alembic_config(conn)
        if current is None:
            command.stamp(cfg, start)
        if start != head:
            command.upgrade(cfg, "head")
    if start == head:
        return {"action": "stamped", "revision": head}
    log.warning("database migrated %s -> %s (backup: %s)", start, head, backup)
    return {"action": "upgraded", "from": start, "revision": head, "backup": str(backup) if backup else None}


def init_db() -> None:
    """Create or migrate the database to the current schema (see migrate)."""
    migrate(engine)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
