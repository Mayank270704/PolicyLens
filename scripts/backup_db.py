"""Make a consistent backup copy of the PolicyLens SQLite database, while the application runs or not.

    python scripts/backup_db.py                         # backend/policylens_app.db -> backend/policylens_app.backup-<time>.db
    python scripts/backup_db.py --to D:/backups         # into another folder
    python scripts/backup_db.py --database-url sqlite:///path/to/other.db

It uses SQLite's online backup API, which copies a transaction-consistent snapshot even while the API is
writing (copying the .db file with the file manager can produce a corrupt copy, or miss changes still in the
-wal file). The copy is then checked with PRAGMA integrity_check. An existing file is never overwritten.

The backup holds everything in the database, including comment text, contact details given with consent and
password hashes: store it as carefully as the database itself.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_DB = REPO_ROOT / "backend" / "policylens_app.db"


def backup(src: Path, target_dir: Path | None = None) -> Path:
    if not src.is_file():
        raise FileNotFoundError(f"no database at {src}")
    folder = target_dir or src.parent
    folder.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    dst = folder / f"{src.stem}.backup-{stamp}{src.suffix}"
    n = 1
    while dst.exists():
        dst = folder / f"{src.stem}.backup-{stamp}-{n}{src.suffix}"
        n += 1
    with closing(sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=30)) as source, \
            closing(sqlite3.connect(dst)) as target:
        source.backup(target)
    with closing(sqlite3.connect(f"file:{dst.as_posix()}?mode=ro", uri=True)) as check:
        result = check.execute("pragma integrity_check").fetchone()[0]
    if result != "ok":
        raise RuntimeError(f"the backup at {dst} failed its integrity check: {result}")
    return dst


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--database-url", default=None, help="default: sqlite:///backend/policylens_app.db")
    ap.add_argument("--to", type=Path, default=None, help="folder for the copy (default: next to the database)")
    args = ap.parse_args(argv)
    if args.database_url:
        if not args.database_url.startswith("sqlite:///"):
            print("Only SQLite databases can be backed up with this script.")
            return 2
        src = Path(args.database_url[len("sqlite:///"):])
    else:
        src = APP_DB
    try:
        dst = backup(src.resolve(), args.to.resolve() if args.to else None)
    except (OSError, sqlite3.Error, RuntimeError) as e:
        print(f"backup failed: {e}")
        return 1
    print(f"backup written and verified: {dst} ({dst.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
