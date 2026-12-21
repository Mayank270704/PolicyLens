# Database Migration Guide

Alembic (already installed; nothing new added) is configured at the repo
root (`alembic.ini`) with scripts under `backend/migrations/`. Migrations
always run against whatever `DATABASE_URL` the app itself would use —
`backend/migrations/env.py` reads it from
`backend.app.config.get_settings()`, the same function `backend/app/
database.py` uses, so there is exactly one source of truth for "which
database" regardless of whether you're running the app or a migration.

## Commands (run from the repo root)

```
# Apply all migrations up to the latest
alembic upgrade head

# Roll back the most recent migration
alembic downgrade -1

# Roll back everything (drops all tables)
alembic downgrade base

# See the current revision
alembic current

# See full history
alembic history

# Generate a new migration after changing a model in backend/app/models/
alembic revision --autogenerate -m "describe the change"
```

To target a non-default database, set `DATABASE_URL` first:
```
DATABASE_URL=postgresql://user:pass@localhost:5432/policylens alembic upgrade head
```

## Migration history

| Revision | Adds |
|---|---|
| `91d0b35d3fb2` | Initial schema (12 tables). |
| `b0dbe0834556` | `comment_source_aliases`. |
| `c4e1a7d2f9b3` | `sentiment_predictions`. |
| `d7a3c9e15b20` | `concern_groups.is_off_topic`. |
| `e8f2a6b41c07` | `import_runs`, `submitter_contacts` (if missing). |
| `f3b9d1c4a2e6` | Consultation lifecycle (`policy_documents.status`, `opens_at`, `closes_at`, `updated_at`, `text_export_restricted`); `import_runs.options`, `requested_by`; `users`, `auth_sessions`, `analysis_jobs`, `audit_events`; rebuilds `submitter_contacts` so one comment can have one contact row per submission. |
| `a4c7e2f9b1d3` (head) | `comment_source_aliases.policy_section_id` (FK `policy_sections.id`), `collection_channel`, `submitted_at`: a submission merged into an existing comment (identical text) keeps its own section, channel and date. Nullable columns only; existing aliases keep NULL (their section was not recorded before). |

`f3b9d1c4a2e6` and existing data: every existing consultation becomes `draft` (staff publish it deliberately; nothing
becomes public by itself), and every consultation holding MyGov comments (`source_dataset LIKE 'mygov%'`) is marked
`text_export_restricted`. The `submitter_contacts` rebuild uses Alembic batch mode (`recreate='always'`, with a
naming convention so SQLite's unnamed unique constraint can be dropped) and copies every row. Covered by
`tests/unit/test_database_migration.py::test_lifecycle_migration_keeps_rows_and_restricts_mygov_text` and by the
legacy-database loop in the same file (databases at every earlier revision, and pre-Alembic ones, upgrade to head).

## Verified upgrade/downgrade/data-preservation behavior

This exact sequence was run against SQLite during development (not a
one-time claim — reproducible with the commands above):

1. `alembic upgrade head` against a fresh database — succeeds, creates
   all 12 tables.
2. Inserted a `PolicyDocument` row via the ORM, with other data (a
   `Comment`, `CommentSourceMetadata`, a `StancePrediction`) attached —
   all constraints (mutual exclusivity, model-version requirement,
   dedup uniqueness) enforced correctly against the migrated schema, not
   just against tables created directly by `Base.metadata.create_all()`.
3. `alembic downgrade base` — drops every table cleanly; only
   `alembic_version` remains.
4. `alembic upgrade head` again — re-creates everything from scratch
   without error (confirms the migration is safely re-runnable).

**A second, additive migration** (adding a nullable `description` column
to `PolicyDocument`) was also generated and tested in isolation during
development to specifically verify **data preservation across a
non-destructive schema change**: a row inserted before the column existed
retained its other fields (`title`, `jurisdiction`) unchanged after
upgrading to add the column, and after downgrading to remove it again.
That throwaway migration was not kept in the shipped history (it existed
only to prove the mechanism), but the same pattern applies to any future
additive migration generated the normal way with `--autogenerate`.

## PostgreSQL

Not live-tested — no PostgreSQL server was available in this development
environment (see `docs/backend/DATABASE_COMPATIBILITY.md` for exactly
what was and wasn't verified, and how to complete live verification once
a server is available). The `psycopg2` driver is already installed.
Every type used in this schema was confirmed, by direct dialect
compilation, to render the same portable SQL on both dialects (after
fixing one real divergence — see `DATABASE_COMPATIBILITY.md` — native
PostgreSQL enum types were being generated where SQLite used plain
`VARCHAR`; both now use `VARCHAR` + `CHECK`).

## Preserving existing records

- Migrations never run `DROP TABLE` / `DROP COLUMN` except as an explicit
  `downgrade()` step for a column/table that migration itself added — a
  downgrade past the point where a table was introduced is the only way
  its data is removed, exactly as expected for any migration tool.
- No migration in this history alters or drops `original_text` or any
  other column this project treats as immutable.
- `init_db()` (`backend/app/database.py`, called at API startup, by
  `scripts/run_demo.py` and by `ml/pipeline/analyze_policy.py`) runs
  `migrate()`, which brings any database to the head revision:
  - empty database: `create_all`, then `alembic stamp head`;
  - database with an `alembic_version`: `alembic upgrade head`;
  - database made by `create_all` before migrations ran at startup (no
    `alembic_version`, e.g. the old synthetic demo database without
    `concern_groups.is_off_topic`): the revision its schema matches is
    detected from the features each later migration adds, stamped, and
    upgraded to head.
  Before any upgrade a file-backed SQLite database is copied next to
  itself as `<name>.pre-migration-<revision>-<timestamp>.db` (gitignored
  by `*.db`). Covered by `tests/unit/test_database_migration.py`, which
  also checks that the migration chain builds exactly the schema the
  models declare.
- `e8f2a6b41c07` adds `import_runs` and `submitter_contacts`, which had
  been added to the models without a migration (a chain-built database
  lacked them). It creates each table only if missing, so `create_all`
  databases and chain-built databases converge.

## Not yet done (known next step)

- `f3b9d1c4a2e6` is the first migration that changes a constraint (it drops a unique constraint by rebuilding
  `submitter_contacts` in batch mode). No migration yet changes a column's type; one that does (e.g. shrinking a
  `VARCHAR`) needs its own review and a data-preservation test before it is trusted on real data.

## Backups

Besides the automatic pre-migration copy, `python scripts/backup_db.py` makes a verified, transaction-consistent
copy at any time, also while the application runs (SQLite online backup API, then `PRAGMA integrity_check`).
