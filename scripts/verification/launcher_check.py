"""Exercise scripts/run_demo.py for real: occupied port, first run on a COPY of the old demo DB (migration +
offline analysis + both servers), second run (no duplicate work), child-crash shutdown, fresh DB +
--skip-analysis. Never touches backend/policylens_demo.db itself.

    python scripts/verification/launcher_check.py <work_dir>
"""
from __future__ import annotations

import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import requests

REPO = Path(__file__).resolve().parents[2]
WORK = Path(sys.argv[1]); WORK.mkdir(parents=True, exist_ok=True)
API_PORT, UI_PORT = 8020, 8520
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail != "" else ""), flush=True)
    if not ok:
        fails.append(name)


def port_busy(p):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", p)) == 0


def launch(*extra):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    p = subprocess.Popen([sys.executable, "scripts/run_demo.py", "--no-browser", "--api-port", str(API_PORT),
                          "--ui-port", str(UI_PORT), *extra], cwd=REPO, env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    lines: list[str] = []
    threading.Thread(target=lambda: [lines.append(l.rstrip()) for l in p.stdout], daemon=True).start()
    return p, lines


def wait_ready(p, lines, timeout=600):
    t = time.time()
    while time.time() - t < timeout:
        if any("Press Ctrl+C" in l for l in lines):
            return True
        if p.poll() is not None:
            return False
        time.sleep(1)
    return False


def child(p, needle):
    return next(c for c in psutil.Process(p.pid).children(recursive=True) if needle in " ".join(c.cmdline()))


def counts(db):
    c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    out = {t: c.execute(f"select count(*) from {t}").fetchone()[0]
           for t in ("comments", "sentiment_predictions", "stance_predictions", "concern_groups", "summaries")}
    out["alembic"] = c.execute("select version_num from alembic_version").fetchone()[0]
    c.close()
    return out


db = WORK / "demo_copy.db"
for f in WORK.glob("demo_copy*"):
    f.unlink()
shutil.copy2(REPO / "backend/policylens_demo.db", db)
before = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True).execute("select count(*) from comments").fetchone()[0]
url = f"sqlite:///{db.as_posix()}"

# 1. occupied port
blocker = socket.socket(); blocker.bind(("127.0.0.1", API_PORT)); blocker.listen()
p, lines = launch("--database-url", url, "--offline")
rc = p.wait(60); time.sleep(0.5)
blocker.close()
check("occupied port -> clean error, exit 2", rc == 2 and any("already in use" in l for l in lines), (rc, lines[-1:]))
check("occupied port -> DB untouched (no migration yet)", not list(WORK.glob("demo_copy.pre-migration-*")))

# 2. first run on the old-schema copy
t0 = time.time()
p, lines = launch("--database-url", url, "--offline")
ok = wait_ready(p, lines)
check("first run ready (API + dashboard)", ok, f"{time.time() - t0:.0f}s; last: {lines[-3:]}")
if ok:
    api = f"http://127.0.0.1:{API_PORT}"
    check("API /health", requests.get(f"{api}/health").status_code == 200)
    check("Swagger /docs", requests.get(f"{api}/docs").status_code == 200)
    check("dashboard /_stcore/health", requests.get(f"http://127.0.0.1:{UI_PORT}/_stcore/health").status_code == 200)
    check("dashboard page served", requests.get(f"http://127.0.0.1:{UI_PORT}/").status_code == 200)
    for path in ("/policies/1/concern-groups", "/policies/1/review/overview", "/policies/1/review/clusters",
                 "/review/comments/1", "/policies/1/report"):
        check(f"migrated demo DB {path} 200", requests.get(api + path).status_code == 200)
    check("migration backup created", len(list(WORK.glob("demo_copy.pre-migration-*.db"))) == 1)
    c1 = counts(db)
    check("comments preserved", c1["comments"] == before, (c1["comments"], before))
    analysis = [l for l in lines if l.startswith("[policy") or l.startswith("[demo]")]
    print("   " + "\n   ".join(analysis))
    # 4. child crash -> launcher shuts down the other child
    uv, sl = child(p, "uvicorn"), child(p, "streamlit")
    uv.kill()
    rc = p.wait(60)
    time.sleep(2)
    check("API crash -> launcher exits 1", rc == 1 and any("a server exited" in l for l in lines), rc)
    check("API crash -> dashboard child stopped", not psutil.pid_exists(sl.pid) or sl.status() == psutil.STATUS_ZOMBIE)
    check("ports released", not port_busy(API_PORT) and not port_busy(UI_PORT))

# 3. second run: nothing duplicated
p, lines = launch("--database-url", url, "--offline")
ok = wait_ready(p, lines)
check("second run ready", ok)
if ok:
    c2 = counts(db)
    check("second run: no duplicate rows", c2 == c1, (c1, c2))
    check("second run reuses existing policy", any("using existing policy" in l for l in lines))
    check("second run: no new backup", len(list(WORK.glob("demo_copy.pre-migration-*.db"))) == 1)
    sl = child(p, "streamlit"); uv = child(p, "uvicorn")
    sl.kill(); rc = p.wait(60); time.sleep(2)
    check("dashboard crash -> launcher exits, API stopped", rc == 1 and not port_busy(API_PORT))

# 5. fresh DB, --skip-analysis
fresh = WORK / "fresh.db"; fresh.unlink(missing_ok=True)
p, lines = launch("--database-url", f"sqlite:///{fresh.as_posix()}", "--skip-analysis", "--offline")
ok = wait_ready(p, lines, 180)
check("fresh DB + --skip-analysis ready", ok)
if ok:
    c = counts(fresh)
    check("fresh DB seeded, stamped at head, no predictions", c["comments"] > 0 and c["sentiment_predictions"] == 0
          and c["alembic"] == c1["alembic"], c)
    child(p, "uvicorn").kill(); p.wait(60); time.sleep(2)
check("all ports released at end", not port_busy(API_PORT) and not port_busy(UI_PORT))
print(f"\n{'OK' if not fails else 'FAILED: ' + ', '.join(fails)}")
sys.exit(1 if fails else 0)
