"""One command to run the PolicyLens reviewer demo (an optional, synthetic-data testing launcher).
The real application is started with `python scripts/run_app.py`.

    python scripts/run_demo.py

What it does:
  1. Uses a separate demo database (backend/policylens_demo.db) so your dev
     database is never touched. Pass --database-url to point elsewhere.
  2. On first run, creates the demo policy and imports the synthetic comments
     in data/sample/demo_policy_comments.csv (or --csv FILE).
  3. Runs the analysis pipeline (ml/pipeline/analyze_policy.py): PII check,
     pretrained sentiment, provisional stance, clusters and summaries. The first
     run downloads the pretrained sentiment model (~500 MB) unless --offline.
  4. Starts the FastAPI API and the Streamlit dashboard, and stops both on Ctrl+C.

Real data: --mygov loads the MyGov GODL consultation comments from your local
Indian source root instead of the synthetic CSV, into its own database
(backend/policylens_mygov.db). LOCAL USE ONLY -- see ml/pipeline/sources.py
and docs/annotation/MYGOV_PERMISSION_CLEARANCE.md.

Options: --reset (rebuild the selected database), --skip-analysis, --offline,
--api-port, --ui-port, --no-browser. See README "Running the reviewer demo".
"""
from __future__ import annotations

import argparse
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
MYGOV_EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MYGOV_STANCE_MODEL = "zeroshot"  # see the comment at DEFAULT_STANCE_MODEL in ml/pipeline/stance.py
MYGOV_DB = REPO_ROOT / "backend" / "policylens_mygov.db"  # real data stays out of the synthetic demo DB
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


def seed(source, restricted: bool = False) -> int:
    """Create the policy and import its comments if it does not exist yet.
    Returns the policy id. Must run after DATABASE_URL is set. `restricted` marks the policy
    text_export_restricted (local-only data: no comment text in any download or report)."""
    from sqlalchemy import select

    from backend.app import database
    from backend.app.documents.ingestion import ingest_policy_document
    from backend.app.models.policy import PolicyDocument, PolicyDocumentVersion
    from backend.app.services.bulk_import import import_comments_csv

    database.init_db()
    db = database.SessionLocal()
    try:
        policy = db.execute(select(PolicyDocument).where(PolicyDocument.title == source.title)).scalars().first()
        if policy is not None:
            print(f"[demo] using existing policy #{policy.id}: {source.title}")
        else:
            policy = PolicyDocument(title=source.title, description=source.description,
                                    jurisdiction=source.jurisdiction, source_url=source.source_url,
                                    text_export_restricted=restricted)
            db.add(policy)
            db.commit()
            report = import_comments_csv(db, policy.id, source.rows, source_label=source.source_label)
            print(f"[demo] created policy #{policy.id}; imported {report.created_count} comment(s), "
                  f"merged {report.incremented_count} duplicate(s), {report.error_count} error(s)")
        has_text = db.execute(select(PolicyDocumentVersion.id)
                              .where(PolicyDocumentVersion.policy_document_id == policy.id)).first() is not None
        if source.policy_text and not has_text:
            result = ingest_policy_document(db, policy.id, source.policy_text_filename or "policy.txt",
                                            source.policy_text.encode("utf-8"))
            print(f"[demo] stored the policy text ({len(source.policy_text)} chars, "
                  f"{result.sections_created} section(s), {result.status.value}) for off-topic detection")
        return policy.id
    finally:
        db.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--database-url", default=None,
                    help="default: backend/policylens_demo.db, or backend/policylens_mygov.db with --mygov")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--csv", type=Path, default=None,
                     help="comments CSV (original_text, source_dataset, source_record_id[, language])")
    src.add_argument("--mygov", action="store_true",
                     help="load the real MyGov GODL consultation comments (local use only) instead of the synthetic CSV")
    ap.add_argument("--mygov-root", type=Path, default=None,
                    help="Indian source root containing processed/mygov_comments_clean.csv "
                         "(default: POLICYLENS_INDIAN_SOURCE_ROOT)")
    ap.add_argument("--title", default=None, help="policy title for --csv (default: the file name)")
    ap.add_argument("--reset", action="store_true", help="delete the selected default database first")
    ap.add_argument("--skip-analysis", action="store_true")
    ap.add_argument("--offline", action="store_true", help="never download models; skip steps whose model is not cached")
    ap.add_argument("--api-port", type=int, default=8000)
    ap.add_argument("--ui-port", type=int, default=8501)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(line_buffering=True)  # progress lines appear immediately even when redirected

    default_db = MYGOV_DB if args.mygov else DEMO_DB
    if args.reset:
        if args.database_url is not None:
            ap.error("--reset only deletes the default database; drop --database-url")
        default_db.unlink(missing_ok=True)
        print(f"[demo] removed {default_db.relative_to(REPO_ROOT)}")
    args.database_url = args.database_url or f"sqlite:///{default_db.as_posix()}"
    if args.csv is not None and not args.csv.is_file():
        ap.error(f"CSV not found: {args.csv}")
    for port, flag in ((args.api_port, "--api-port"), (args.ui_port, "--ui-port")):
        if not port_free(port):
            ap.error(f"port {port} is already in use; pick another with {flag}")

    # Dev auth mode: the demo's read-only dashboard has no sign-in, so the demo API treats requests without a
    # token as an administrator. Demo/test use only, on synthetic or local data; the real application
    # (scripts/run_app.py) always enforces sign-in.
    env = {**os.environ, "DATABASE_URL": args.database_url, "PYTHONPATH": str(REPO_ROOT),
           "POLICYLENS_API_URL": f"http://127.0.0.1:{args.api_port}", "USE_TF": "0", "TRANSFORMERS_NO_TF": "1",
           "DISABLE_SAFETENSORS_CONVERSION": "true", "POLICYLENS_AUTH_MODE": "dev"}
    if args.offline:  # every loader already uses local_files_only; this also stops any Hub call by a library
        env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    os.environ.update({"DATABASE_URL": args.database_url})
    sys.path.insert(0, str(REPO_ROOT))

    from ml.pipeline.sources import SourceNotFound, load_csv_source, load_mygov_source

    if args.mygov:
        try:
            source = load_mygov_source(args.mygov_root)
        except SourceNotFound as e:
            ap.error(str(e))
        st = source.stats
        # MyGov comments mix English, Hinglish and Devanagari: an English-only embedder isolates
        # the Devanagari ones by script rather than topic. An explicit setting still wins.
        if not os.environ.get("POLICYLENS_EMBEDDING_MODEL"):
            env["POLICYLENS_EMBEDDING_MODEL"] = MYGOV_EMBEDDING_MODEL
        if not os.environ.get("POLICYLENS_STANCE_MODEL"):
            env["POLICYLENS_STANCE_MODEL"] = MYGOV_STANCE_MODEL
        print(f"[demo] embeddings: {env.get('POLICYLENS_EMBEDDING_MODEL')}; "
              f"stance: {env['POLICYLENS_STANCE_MODEL']} (provisional)")
        if not source.policy_text:
            print("[demo] consultation page not found under <root>/mygov_consultations; no off-topic group")
        print(f"[demo] MyGov GODL comments: {st['loaded']} loaded, {st['excluded_signoff_or_mention']} left out "
              f"(named sign-off / mention), {st['redacted']} with contact details redacted. LOCAL USE ONLY: "
              "do not share comment text, screenshots or the database.")
    elif args.csv is not None:
        source = load_csv_source(args.csv, args.title or args.csv.stem)
    else:
        source = load_csv_source(DEMO_CSV, DEMO_TITLE, DEMO_DESCRIPTION, "Fictional")
    policy_id = seed(source, restricted=args.mygov)

    if not args.skip_analysis:
        cmd = [sys.executable, "-m", "ml.pipeline.analyze_policy", "--policy-id", str(policy_id)]
        if not args.offline:
            cmd.append("--allow-download")
            print("[demo] analysing comments (the first run may download the ~500 MB sentiment model)...")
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
