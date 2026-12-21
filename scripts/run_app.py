"""Start the PolicyLens application: API + web interface, on this computer only.

    python scripts/run_app.py

What it does:
  1. Opens (or creates, empty) the application database backend/policylens_app.db and brings it to the
     current schema; an older database is backed up next to itself before it is migrated. Nothing is
     seeded: no policy, no comments, no analysis results.
  2. If no staff account exists yet, prints a one-time SETUP CODE. Open the browser page, enter the code
     and create the first administrator (or run `python scripts/manage_users.py create-admin NAME`).
  3. Starts the API (authentication enforced) and the web interface on 127.0.0.1, waits until both
     answer, and opens the browser.
  4. Ctrl+C stops both. If either stops on its own, the other is stopped too.

Models are used from the local Hugging Face cache only; nothing is downloaded unless you pass
--allow-model-downloads. An analysis step whose model is not cached is skipped and reported.

The synthetic demo (scripts/run_demo.py) is separate and uses its own database.

Options: --database-url, --api-port (8000), --ui-port (8501), --no-browser, --allow-model-downloads,
--access-log (log request paths; off by default because search terms appear in them).
"""
from __future__ import annotations

import argparse
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_DB = REPO_ROOT / "backend" / "policylens_app.db"
APP_UI = REPO_ROOT / "frontend" / "app" / "main.py"
THEME = {"primaryColor": "#1f4e8c", "backgroundColor": "#ffffff", "secondaryBackgroundColor": "#f3f6fa",
         "textColor": "#1d2733", "base": "light"}


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def wait_for(url: str, timeout: float, proc: subprocess.Popen) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(0.5)
    return False


def prepare_database(database_url: str) -> tuple[dict, int]:
    """Create or migrate the database (with a backup before any migration); returns (result, accounts)."""
    os.environ["DATABASE_URL"] = database_url
    sys.path.insert(0, str(REPO_ROOT))
    from backend.app import database
    from backend.app.services.auth import user_count

    result = database.migrate(database.engine)
    with database.SessionLocal() as db:
        accounts = user_count(db)
    database.engine.dispose()
    return result, accounts


def stop(procs: list[subprocess.Popen]) -> None:
    for p in procs:
        if p.poll() is None:
            if os.name == "nt":
                p.send_signal(signal.CTRL_BREAK_EVENT)  # graceful on Windows (own process group)
            else:
                p.terminate()
    for p in procs:
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=5)


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--database-url", default=None, help=f"default: sqlite:///{APP_DB.relative_to(REPO_ROOT).as_posix()}")
    ap.add_argument("--api-port", type=int, default=8000)
    ap.add_argument("--ui-port", type=int, default=8501)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--allow-model-downloads", action="store_true",
                    help="let analysis download missing models from Hugging Face (several hundred MB each)")
    ap.add_argument("--access-log", action="store_true", help="log every API request path")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(line_buffering=True)
    # Ctrl+Break, a console close or a terminate request must also stop both servers: by default Python
    # ends at once on these (no `finally`), leaving the servers (own process groups) running.
    for name in ("SIGBREAK", "SIGTERM"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _interrupt)

    for port, flag in ((args.api_port, "--api-port"), (args.ui_port, "--ui-port")):
        if not port_free(port):
            print(f"[app] port {port} is already in use (is PolicyLens already running?). Stop that program or pick "
                  f"another port with {flag}.")
            return 2
    database_url = args.database_url or f"sqlite:///{APP_DB.as_posix()}"
    try:
        result, accounts = prepare_database(database_url)
    except Exception as e:  # noqa: BLE001 -- shown to the operator, nothing started yet
        print(f"[app] could not open or migrate the database: {type(e).__name__}: {e}")
        return 1
    action = {"created": "created a new, empty database", "current": "database is up to date",
              "stamped": "recorded the schema version of an existing database",
              "upgraded": f"migrated the database to the current schema (backup: {result.get('backup')})"}[result["action"]]
    print(f"[app] {database_url.split('///')[-1]}: {action}")

    env = {**os.environ, "DATABASE_URL": database_url, "PYTHONPATH": str(REPO_ROOT),
           "POLICYLENS_API_URL": f"http://127.0.0.1:{args.api_port}", "POLICYLENS_AUTH_MODE": "enforced",
           "USE_TF": "0", "TRANSFORMERS_NO_TF": "1", "DISABLE_SAFETENSORS_CONVERSION": "true"}
    env.pop("POLICYLENS_SETUP_TOKEN", None)
    if args.allow_model_downloads:
        env["POLICYLENS_ALLOW_MODEL_DOWNLOAD"] = "1"
    else:
        env.pop("POLICYLENS_ALLOW_MODEL_DOWNLOAD", None)
        env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    setup_code = None
    if accounts == 0:
        setup_code = secrets.token_hex(4).upper()
        env["POLICYLENS_SETUP_TOKEN"] = setup_code

    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    procs: list[subprocess.Popen] = []
    try:
        api_cmd = [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1",
                   "--port", str(args.api_port), "--workers", "1"]
        if not args.access_log:
            api_cmd.append("--no-access-log")
        api = subprocess.Popen(api_cmd, cwd=REPO_ROOT, env=env, **group)
        procs.append(api)
        if not wait_for(f"http://127.0.0.1:{args.api_port}/health", 90, api):
            print("[app] the API did not start; see the messages above")
            return 1
        ui_cmd = [sys.executable, "-m", "streamlit", "run", str(APP_UI), "--server.port", str(args.ui_port),
                  "--server.address", "127.0.0.1", "--server.headless", "true", "--browser.gatherUsageStats", "false",
                  "--server.maxUploadSize", "50", "--client.toolbarMode", "minimal"]
        ui_cmd += [x for k, v in THEME.items() for x in (f"--theme.{k}", v)]
        ui = subprocess.Popen(ui_cmd, cwd=REPO_ROOT, env=env, **group)
        procs.append(ui)
        url = f"http://127.0.0.1:{args.ui_port}"
        if not wait_for(f"{url}/_stcore/health", 90, ui):
            print("[app] the web interface did not start; see the messages above")
            return 1
        print(f"\n[app] PolicyLens is running: {url}")
        print(f"[app] API: http://127.0.0.1:{args.api_port}/docs  (local only)")
        if setup_code:
            print("\n[app] ============================================================")
            print(f"[app]   FIRST RUN - SETUP CODE: {setup_code}")
            print("[app]   Open the page above, choose 'Staff sign-in' and create the first")
            print("[app]   administrator with this code. It works once, only now.")
            print("[app] ============================================================")
        print("[app] Press Ctrl+C to stop.\n")
        if not args.no_browser:
            webbrowser.open(url)
        while all(p.poll() is None for p in procs):
            time.sleep(1)
        print("[app] a server stopped unexpectedly; shutting down")
        return 1
    except KeyboardInterrupt:
        print("\n[app] stopping...")
        return 0
    finally:
        stop(procs)
        print("[app] stopped")


if __name__ == "__main__":
    sys.exit(main())
