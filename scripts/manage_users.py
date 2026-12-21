"""Manage PolicyLens staff accounts from the server's command line (no web access needed). Passwords
are read with a hidden prompt, never from the command line.

    python scripts/manage_users.py create-admin NAME        # first administrator, or another one
    python scripts/manage_users.py create-reviewer NAME
    python scripts/manage_users.py reset-password NAME      # also signs the account out everywhere
    python scripts/manage_users.py list

Uses backend/policylens_app.db unless --database-url / DATABASE_URL says otherwise.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _password() -> str:
    first = getpass.getpass("New password (at least 10 characters): ")
    if getpass.getpass("Repeat it: ") != first:
        raise SystemExit("The passwords do not match.")
    return first


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("create-admin", "create-reviewer", "reset-password", "list"))
    ap.add_argument("username", nargs="?")
    ap.add_argument("--database-url", default=None)
    args = ap.parse_args(argv)
    os.environ["DATABASE_URL"] = (args.database_url or os.environ.get("DATABASE_URL")
                                  or f"sqlite:///{(REPO_ROOT / 'backend' / 'policylens_app.db').as_posix()}")
    sys.path.insert(0, str(REPO_ROOT))
    from sqlalchemy import select

    from backend.app import database
    from backend.app.models.user import User
    from backend.app.services import audit
    from backend.app.services import auth as svc

    database.migrate(database.engine)
    with database.SessionLocal() as db:
        if args.command == "list":
            for u in db.execute(select(User).order_by(User.id)).scalars():
                print(f"{u.id:>4}  {u.username:<24} {u.role:<9} {'active' if u.is_active else 'disabled'}")
            return 0
        if not args.username:
            ap.error("a username is required")
        try:
            if args.command == "reset-password":
                user = db.execute(select(User).where(User.username == args.username.lower())).scalar_one_or_none()
                if user is None:
                    raise SystemExit(f"No account named '{args.username}'.")
                svc.set_password(db, user, _password())
                audit.record(db, "cli", "user.password_reset", target=user.username)
            else:
                role = "admin" if args.command == "create-admin" else "reviewer"
                user = svc.create_user(db, args.username, _password(), role)
                audit.record(db, "cli", "user.created", target=user.username, role=role)
            db.commit()
        except svc.AuthError as e:
            raise SystemExit(str(e))
        print(f"Done: {user.username} ({user.role}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
