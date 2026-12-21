"""scripts/backup_db.py: a consistent, verified copy that never overwrites, also while a writer is active."""
from __future__ import annotations

import importlib.util
import sqlite3
from contextlib import closing
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("backup_db", REPO / "scripts" / "backup_db.py")
backup_db = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup_db)


def _db(path: Path) -> Path:
    with closing(sqlite3.connect(path)) as c:
        c.execute("pragma journal_mode=wal")
        c.execute("create table t (id integer primary key, v text)")
        c.executemany("insert into t (v) values (?)", [(f"row {i}",) for i in range(500)])
        c.commit()
    return path


def test_backup_is_complete_verified_and_never_overwrites(tmp_path):
    src = _db(tmp_path / "app.db")
    a = backup_db.backup(src, tmp_path / "out")
    b = backup_db.backup(src, tmp_path / "out")
    assert a != b and a.exists() and b.exists()
    with closing(sqlite3.connect(a)) as c:
        assert c.execute("select count(*) from t").fetchone()[0] == 500


def test_backup_during_an_open_write_transaction_holds_only_committed_rows(tmp_path):
    src = _db(tmp_path / "app.db")
    writer = sqlite3.connect(src)
    try:
        writer.execute("begin immediate")
        writer.execute("insert into t (v) values ('uncommitted')")
        dst = backup_db.backup(src)
    finally:
        writer.rollback()
        writer.close()
    with closing(sqlite3.connect(dst)) as c:
        assert c.execute("select count(*) from t").fetchone()[0] == 500
        assert c.execute("pragma integrity_check").fetchone()[0] == "ok"


def test_cli_reports_a_missing_database(tmp_path, capsys):
    assert backup_db.main(["--database-url", f"sqlite:///{(tmp_path / 'none.db').as_posix()}"]) == 1
    assert "no database" in capsys.readouterr().out
