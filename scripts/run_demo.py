"""One command to run the PolicyLens reviewer demo.

    python scripts/run_demo.py

What it does:
  1. Uses a separate demo database (backend/policylens_demo.db) so your dev
     database is never touched. Pass --database-url to point elsewhere.
  2. On first run, creates the demo policy and imports the synthetic comments
     in data/sample/demo_policy_comments.csv (or --csv FILE).
  3. Runs the analysis pipeline (ml/pipeline/analyze_policy.py): PII check,
     pretrained sentiment, provisional stance, clusters and summaries. The first
     run downloads the pretrained sentiment model (~270 MB) unless --offline.
  4. Starts the FastAPI API and the Streamlit dashboard, and stops both on Ctrl+C.

Options: --reset (rebuild the demo DB), --skip-analysis, --offline,
--api-port, --ui-port, --no-browser. See README "Running the reviewer demo".
"""
from __future__ import annotations

import argparse
import csv
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_DB = REPO_ROOT / "backend" / "policylens_demo.db"
DEMO_CSV = REPO_ROOT / "data" / "sample" / "demo_policy_comments.csv"
DEMO_TITLE = "Northvale Draft Active Travel Plan (synthetic demo)"
DEMO_DESCRIPTION = (
    "Fictional policy with synthetic public comments, for demonstrating the reviewer dashboard. "
    "No real consultation is represented."
)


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


def seed(csv_path: Path, title: str) -> int:
    """Create the demo policy and import comments if it does not exist yet.
    Returns the policy id. Must run after DATABASE_URL is set."""
    from sqlalchemy import select

    from backend.app import database
    from backend.app.models.policy import PolicyDocument
    from backend.app.services.bulk_import import import_comments_csv

    database.init_db()
    db = database.SessionLocal()
    try:
        policy = db.execute(select(PolicyDocument).where(PolicyDocument.title == title)).scalars().first()
        if policy is not None:
            print(f"[demo] using existing policy #{policy.id}: {title}")
            return policy.id
        policy = PolicyDocument(title=title, description=DEMO_DESCRIPTION if csv_path == DEMO_CSV else None,
                                jurisdiction="Fictional" if csv_path == DEMO_CSV else None)
        db.add(policy)
        db.commit()
        with csv_path.open(newline="", encoding="utf-8-sig") as f:
            report = import_comments_csv(db, policy.id, csv.DictReader(f), source_label=csv_path.name)
        print(f"[demo] created policy #{policy.id}; imported {report.created_count} comment(s), "
              f"merged {report.incremented_count} duplicate(s), {report.error_count} error(s)")
        return policy.id
    finally:
        db.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--database-url", default=f"sqlite:///{DEMO_DB.as_posix()}")
    ap.add_argument("--csv", type=Path, default=DEMO_CSV,
                    help="comments CSV (original_text, source_dataset, source_record_id[, language])")
    ap.add_argument("--title", default=None, help="policy title for --csv (default: the demo title)")
    ap.add_argument("--reset", action="store_true", help="delete the demo database first")
    ap.add_argument("--skip-analysis", action="store_true")
    ap.add_argument("--offline", action="store_true", help="never download models; skip steps whose model is not cached")
    ap.add_argument("--api-port", type=int, default=8000)
    ap.add_argument("--ui-port", type=int, default=8501)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(line_buffering=True)  # progress lines appear immediately even when redirected

    if args.reset:
        if args.database_url != f"sqlite:///{DEMO_DB.as_posix()}":
            ap.error("--reset only deletes the default demo database")
        DEMO_DB.unlink(missing_ok=True)
        print(f"[demo] removed {DEMO_DB.relative_to(REPO_ROOT)}")
    if not args.csv.is_file():
        ap.error(f"CSV not found: {args.csv}")
    for port, flag in ((args.api_port, "--api-port"), (args.ui_port, "--ui-port")):
        if not port_free(port):
            ap.error(f"port {port} is already in use; pick another with {flag}")

    env = {**os.environ, "DATABASE_URL": args.database_url, "PYTHONPATH": str(REPO_ROOT),
           "POLICYLENS_API_URL": f"http://127.0.0.1:{args.api_port}", "USE_TF": "0", "TRANSFORMERS_NO_TF": "1"}
    os.environ.update({"DATABASE_URL": args.database_url})
    sys.path.insert(0, str(REPO_ROOT))

    policy_id = seed(args.csv.resolve(), args.title or (DEMO_TITLE if args.csv == DEMO_CSV else args.csv.stem))

    if not args.skip_analysis:
        cmd = [sys.executable, "-m", "ml.pipeline.analyze_policy", "--policy-id", str(policy_id)]
        if not args.offline:
            cmd.append("--allow-download")
            print("[demo] analysing comments (the first run may download the ~270 MB sentiment model)...")
        if subprocess.run(cmd, cwd=REPO_ROOT, env=env).returncode != 0:
            print("[demo] analysis failed; starting the dashboard with whatever is stored")

    procs: list[subprocess.Popen] = []
    try:
        api = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(args.api_port)],
            cwd=REPO_ROOT, env=env,
        )
        procs.append(api)
        if not wait_for(f"http://127.0.0.1:{args.api_port}/health", 60, api):
            print("[demo] the API did not start; see the output above")
            return 1
        ui = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", str(REPO_ROOT / "frontend" / "dashboard" / "app.py"),
             "--server.port", str(args.ui_port), "--server.address", "127.0.0.1", "--server.headless", "true",
             "--browser.gatherUsageStats", "false"],
            cwd=REPO_ROOT, env=env,
        )
        procs.append(ui)
        ui_url = f"http://127.0.0.1:{args.ui_port}"
        if not wait_for(f"{ui_url}/_stcore/health", 90, ui):
            print("[demo] the dashboard did not start; see the output above")
            return 1
        print(f"\n[demo] API docs:   http://127.0.0.1:{args.api_port}/docs")
        print(f"[demo] Dashboard:  {ui_url}\n[demo] Press Ctrl+C to stop.\n")
        if not args.no_browser:
            webbrowser.open(ui_url)
        while all(p.poll() is None for p in procs):
            time.sleep(1)
        print("[demo] a server exited; shutting down")
        return 1
    except KeyboardInterrupt:
        print("\n[demo] stopping...")
        return 0
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    sys.exit(main())
