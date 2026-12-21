"""init_db/migrate: fresh databases, databases made by create_all before migrations ran at startup (the
synthetic demo DB lacked concern_groups.is_off_topic and every concern endpoint returned 500), idempotency,
and that the migration chain builds exactly the schema the models declare."""
from __future__ import annotations

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from backend.app.database import _alembic_config, _head_revision, migrate
from backend.app.models.base import Base


def _engine(path):
    return create_engine(f"sqlite:///{path.as_posix()}")


def _revision(eng):
    with eng.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def _diff(eng):
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn), Base.metadata)


def _build_at(eng, revision):
    """A database at `revision` built by the real migrations, then stripped of alembic_version, which is
    what a create_all database of that era looks like."""
    with eng.begin() as conn:
        command.upgrade(_alembic_config(conn), revision)
    with eng.begin() as conn:
        conn.execute(text("DROP TABLE alembic_version"))


def test_fresh_database_is_created_and_stamped_at_head(tmp_path):
    eng = _engine(tmp_path / "fresh.db")
    result = migrate(eng)
    assert result["action"] == "created"
    assert _revision(eng) == result["revision"]
    assert _diff(eng) == []
    assert migrate(eng)["action"] == "current"


def test_migration_chain_matches_the_models(tmp_path):
    eng = _engine(tmp_path / "chain.db")
    with eng.begin() as conn:
        command.upgrade(_alembic_config(conn), "head")
    assert _diff(eng) == []


def test_legacy_database_without_off_topic_column_is_backed_up_and_upgraded(tmp_path):
    db = tmp_path / "legacy.db"
    eng = _engine(db)
    _build_at(eng, "c4e1a7d2f9b3")
    with eng.begin() as conn:
        conn.execute(text("INSERT INTO policy_documents (title, created_at) VALUES ('Fictional policy', '2026-01-01')"))
        conn.execute(text("INSERT INTO model_versions (component, name, version_string, config, created_at) "
                          "VALUES ('concern_grouping', 'kmeans', 'v1', '{}', '2026-01-01')"))
        conn.execute(text("INSERT INTO concern_groups (policy_document_id, model_version_id, method, "
                          "hyperparameters, size, is_noise, created_at) "
                          "VALUES (1, 1, 'kmeans', '{}', 3, 0, '2026-01-01')"))

    result = migrate(eng)

    assert result["action"] == "upgraded" and result["from"] == "c4e1a7d2f9b3"
    assert "is_off_topic" in {c["name"] for c in inspect(eng).get_columns("concern_groups")}
    with eng.connect() as conn:
        assert conn.execute(text("SELECT size, is_off_topic FROM concern_groups")).all() == [(3, 0)]
    backups = list(tmp_path.glob("legacy.pre-migration-c4e1a7d2f9b3-*.db"))
    assert [str(b) for b in backups] == [result["backup"]]
    assert "is_off_topic" not in {c["name"] for c in inspect(_engine(backups[0])).get_columns("concern_groups")}
    assert _diff(eng) == []
    assert migrate(eng)["action"] == "current"


def test_each_legacy_schema_is_recognised(tmp_path):
    for rev in ("91d0b35d3fb2", "b0dbe0834556", "c4e1a7d2f9b3", "d7a3c9e15b20", "e8f2a6b41c07", "f3b9d1c4a2e6"):
        eng = _engine(tmp_path / f"{rev}.db")
        _build_at(eng, rev)
        assert migrate(eng)["from"] == rev
        assert _diff(eng) == []


def test_legacy_database_already_at_head_is_only_stamped(tmp_path):
    eng = _engine(tmp_path / "head.db")
    Base.metadata.create_all(eng)
    with eng.connect() as conn:
        head = _head_revision(_alembic_config(conn))
    assert migrate(eng) == {"action": "stamped", "revision": head}
    assert _revision(eng) == head
    assert list(tmp_path.glob("*.pre-migration-*")) == []


def test_lifecycle_migration_keeps_rows_and_restricts_mygov_text(tmp_path):
    """e8f2a6b41c07 -> head on a database holding a contact row and MyGov-sourced comments: rows survive,
    every existing policy becomes a draft, the MyGov policy is text-restricted, and one comment can now
    hold contact details for two submissions."""
    eng = _engine(tmp_path / "pre_lifecycle.db")
    _build_at(eng, "e8f2a6b41c07")
    with eng.begin() as conn:
        for pid, title in ((1, "Synthetic"), (2, "Restricted source")):
            conn.execute(text("INSERT INTO policy_documents (id, title, created_at) VALUES (:i, :t, '2026-01-01')"),
                         {"i": pid, "t": title})
        for cid, pid, ds in ((1, 1, "synthetic_csv"), (2, 2, "mygov_godl_india_2016")):
            conn.execute(text("INSERT INTO comments (id, policy_document_id, original_text, normalized_text, "
                              "normalized_text_hash, language, multiplicity, validation_status, pii_flagged, created_at) "
                              "VALUES (:c, :p, 'x', 'x', :h, 'en', 1, 'pending', 0, '2026-01-01')"),
                         {"c": cid, "p": pid, "h": f"h{cid}"})
            conn.execute(text("INSERT INTO comment_source_metadata (comment_id, source_dataset, source_record_id, "
                              "created_at) VALUES (:c, :d, :c, '2026-01-01')"), {"c": cid, "d": ds})
        conn.execute(text("INSERT INTO submitter_contacts (comment_id, email, consent_to_contact, created_at) "
                          "VALUES (1, 'a@example.org', 1, '2026-01-01')"))

    result = migrate(eng)

    assert result["action"] == "upgraded" and result["from"] == "e8f2a6b41c07"
    with eng.begin() as conn:
        assert conn.execute(text("SELECT id, status, text_export_restricted FROM policy_documents ORDER BY id")).all() \
            == [(1, "draft", 0), (2, "draft", 1)]
        assert conn.execute(text("SELECT comment_id, email, submission_ref FROM submitter_contacts")).all() \
            == [(1, "a@example.org", None)]
        conn.execute(text("INSERT INTO submitter_contacts (comment_id, email, consent_to_contact, submission_ref, "
                          "created_at) VALUES (1, 'b@example.org', 1, 'r2', '2026-01-02')"))
        assert conn.execute(text("SELECT count(*) FROM submitter_contacts WHERE comment_id = 1")).scalar() == 2
    assert _diff(eng) == []
