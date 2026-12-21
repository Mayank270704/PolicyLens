"""Application acceptance run: the 28-step scenario of the product brief, through the real web interface,
with the checks added by the functional-hardening pass (section association of identical submissions, concurrent
submissions, PII masking before analysis, malformed updates, empty states, recovery from an interrupted analysis).

    python scripts/verification/app_acceptance.py <empty work dir> [api_port=8140] [ui_port=8640]

What is real here:
  * The application is started exactly as a user starts it: `scripts/run_app.py` (authentication enforced,
    models from the local cache only, a fresh empty database in <work dir>/app.db), and stopped with
    Ctrl+Break, the console equivalent of Ctrl+C, so the launcher's own shutdown path runs.
  * Every user action is performed on the real Streamlit pages (frontend/app/main.py and its screens) with
    Streamlit's testing harness (AppTest): typing into the real forms, uploading files through the real
    uploaders, pressing the real buttons. The pages call the running API over HTTP, as in the browser. AppTest
    runs the page scripts in this process instead of rendering them in a browser, so layout and styling are
    not checked here; scripts/verification/app_browser_check.py covers the same pages in headless Chrome.
  * Analysis uses the real cached models (sentiment RoBERTa, stance TF-IDF/LogReg, MiniLM embeddings,
    HDBSCAN). Nothing is stubbed.

The API is also queried directly (requests) to check what the interface shows against the server's state,
and the SQLite file is opened read-only for duplicate and integrity checks.

Data: tests/fixtures/app/make_fixtures.py (synthetic: an invented policy and invented comments). The
evidence file <work dir>/evidence.json holds check names, pass/fail and counts only. Exit status 1 if any
check fails.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import psutil
import requests

REPO = Path(__file__).resolve().parents[2]
WORK = Path(sys.argv[1]).resolve()
API_PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8140
UI_PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 8640
DB = WORK / "app.db"
API = f"http://127.0.0.1:{API_PORT}"
MAIN = str(REPO / "frontend" / "app" / "main.py")
ADMIN, ADMIN_PW = "admin.one", "Acceptance-Pass-2026"
REVIEWER, REVIEWER_PW = "reviewer.one", "Reviewer-Pass-2026"

os.environ["POLICYLENS_API_URL"] = API  # the in-process pages talk to the launched API
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests" / "fixtures" / "app"))
import make_fixtures as fx  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

EV: dict = {"started": dt.datetime.now().isoformat(timespec="seconds"), "checks": [], "numbers": {}, "steps": {}}
STEP = {"n": 0}


def step(n: int, title: str) -> None:
    STEP["n"] = n
    EV["steps"][n] = title
    print(f"\n== Step {n}: {title}", flush=True)


def check(name: str, ok, detail="") -> bool:
    EV["checks"].append({"step": STEP["n"], "name": name, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"  [{detail}]" if detail not in ("", None) else ""), flush=True)
    return bool(ok)


def num(key: str, value):
    EV["numbers"][key] = value
    return value


def port_busy(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


# ---- the launcher ---------------------------------------------------------------------------------

class Launcher:
    def __init__(self) -> None:
        self.p: subprocess.Popen | None = None
        self.lines: list[str] = []
        self.children: list[int] = []

    def start(self, timeout: float = 300) -> bool:
        log = open(WORK / "run_app.log", "a", encoding="utf-8")
        log.write(f"\n---- start {dt.datetime.now().isoformat()} ----\n")
        self.lines = []
        self.p = subprocess.Popen(
            [sys.executable, "scripts/run_app.py", "--database-url", f"sqlite:///{DB.as_posix()}", "--api-port",
             str(API_PORT), "--ui-port", str(UI_PORT), "--no-browser"],
            cwd=REPO, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)

        def pump():
            for line in self.p.stdout:
                self.lines.append(line.rstrip())
                log.write(line)
                log.flush()
        threading.Thread(target=pump, daemon=True).start()
        deadline = time.time() + timeout
        while time.time() < deadline:
            if any("Press Ctrl+C" in line for line in self.lines):
                time.sleep(0.5)
                self.children = [c.pid for c in psutil.Process(self.p.pid).children(recursive=True)]
                return True
            if self.p.poll() is not None:
                return False
            time.sleep(0.5)
        return False

    def setup_code(self) -> str | None:
        for line in self.lines:
            m = re.search(r"SETUP CODE: ([0-9A-F]+)", line)
            if m:
                return m.group(1)
        return None

    def stop(self) -> tuple[int | None, list[int], float]:
        """Ctrl+Break to the launcher (as Ctrl+C in its console); returns (exit code, surviving children, seconds)."""
        t = time.time()
        if os.name == "nt":
            os.kill(self.p.pid, signal.CTRL_BREAK_EVENT)
        else:
            self.p.send_signal(signal.SIGINT)
        try:
            rc = self.p.wait(90)
        except subprocess.TimeoutExpired:
            rc = None
        time.sleep(1)
        alive = [pid for pid in self.children if psutil.pid_exists(pid) and psutil.Process(pid).status() != "zombie"]
        return rc, alive, round(time.time() - t, 1)


# ---- the web interface (AppTest on the real pages) ------------------------------------------------

CARRY = re.compile(r"^(token|user|pid|portal_open|portal_token_\d+|portal_receipt_\d+|x_imp_n|x_doc_upload_n)$")


class Browser:
    """One user's browser session: the session-state that survives page changes in the real app (sign-in
    token, selected consultation, portal state) is carried from page to page."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.state: dict = {}

    def open(self, page: str) -> AppTest:
        at = AppTest.from_file(MAIN, default_timeout=300)
        for k, v in self.state.items():
            at.session_state[k] = v
        at.switch_page(f"screens/{page}.py")
        at.run()
        return self.sync(at)

    def sync(self, at: AppTest) -> AppTest:
        items = dict(at.session_state.filtered_state)
        self.state = {k: v for k, v in items.items() if CARRY.match(k)}
        if at.exception:
            check(f"[{self.name}] page ran without an exception", False, at.exception[0].value[:300])
        return at

    def act(self, at: AppTest, widget) -> AppTest:
        widget.run()
        return self.sync(at)


def find(at: AppTest, kind: str, label: str, nth: int = 0):
    items = [x for x in getattr(at, kind) if getattr(x, "label", None) == label]
    if len(items) <= nth:
        raise LookupError(f"{kind} {label!r} not on page; labels: {[getattr(x, 'label', None) for x in getattr(at, kind)]}")
    return items[nth]


def texts(at: AppTest) -> str:
    parts = [e.value for e in at.title] + [e.value for e in at.markdown] + [e.value for e in at.caption]
    parts += [e.value for e in at.subheader] + [e.value for e in at.success] + [e.value for e in at.info]
    parts += [e.value for e in at.warning] + [e.value for e in at.error] + [e.label for e in at.expander]
    return "\n".join(str(p) for p in parts)


def title(at: AppTest) -> str:
    return at.title[0].value if at.title else ""


def errors(at: AppTest) -> list[str]:
    return [e.value for e in at.error]


def metric(at: AppTest, label: str):
    m = find(at, "metric", label)
    return m.value


# ---- direct checks (API + read-only database) -----------------------------------------------------

class Api:
    def __init__(self) -> None:
        self.token = None

    def login(self, user=ADMIN, pw=ADMIN_PW) -> None:
        r = requests.post(f"{API}/auth/login", json={"username": user, "password": pw}, timeout=30)
        r.raise_for_status()
        self.token = r.json()["token"]

    def get(self, path, **kw):
        return requests.get(f"{API}{path}", headers={"Authorization": f"Bearer {self.token}"} if self.token else {},
                            timeout=60, **kw)

    def post(self, path, **kw):
        return requests.post(f"{API}{path}", headers={"Authorization": f"Bearer {self.token}"} if self.token else {},
                             timeout=60, **kw)

    def patch(self, path, **kw):
        return requests.patch(f"{API}{path}", headers={"Authorization": f"Bearer {self.token}"} if self.token else {},
                              timeout=60, **kw)


def q(sql: str, *args):
    con = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True, timeout=30)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def counts(pid: int) -> dict:
    one = lambda sql: q(sql, pid)[0][0]  # noqa: E731
    return {
        "comments": one("select count(*) from comments where policy_document_id=?"),
        "submissions": one("select coalesce(sum(multiplicity),0) from comments where policy_document_id=?"),
        "sentiment_predictions": one("select count(*) from sentiment_predictions s join comments c on c.id=s.comment_id "
                                     "where c.policy_document_id=?"),
        "stance_predictions": one("select count(*) from stance_predictions s join comments c on c.id=s.comment_id "
                                  "where c.policy_document_id=? and s.source='model'"),
        "concern_groups": one("select count(*) from concern_groups where policy_document_id=?"),
        "clustering_runs": one("select count(distinct model_version_id) from concern_groups where policy_document_id=?"),
        "import_runs": one("select count(*) from import_runs where policy_document_id=?"),
        "analysis_jobs": one("select count(*) from analysis_jobs where policy_document_id=?"),
        "contacts": one("select count(*) from submitter_contacts k join comments c on c.id=k.comment_id "
                        "where c.policy_document_id=?"),
    }


def wait_job(api: Api, browser: Browser, pid: int, timeout: float = 1800) -> tuple[dict, list]:
    """Re-renders the Analysis page while the job runs (as its 2-second live panel does) and records what
    the page showed; returns the finished job and the observed (stage, status, progress text) states."""
    seen: list = []
    deadline = time.time() + timeout
    job = None
    while time.time() < deadline:
        at = browser.open("analysis")
        page = texts(at)
        prog = [getattr(p, "proto", None) for p in at.get("progress")]
        prog_text = [getattr(p, "text", "") for p in prog if p is not None]
        live = "This panel updates every 2 seconds" in page
        jobs = api.get(f"/policies/{pid}/analysis-jobs").json()
        job = jobs[0] if jobs else None
        state = tuple((s["name"], s["status"]) for s in job["stages"]) if job else ()
        if not seen or seen[-1][0] != state or prog_text:
            seen.append((state, live, prog_text))
        if job and job["status"] not in ("queued", "running"):
            return job, seen
        time.sleep(1.5)
    return job, seen


# ---- the scenario ----------------------------------------------------------------------------------

def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    if DB.exists():
        print(f"{DB} already exists: this run needs a fresh database. Use an empty work folder.")
        return 2
    for port in (API_PORT, UI_PORT):
        if port_busy(port):
            print(f"port {port} is in use")
            return 2
    files = fx.write_all(WORK)
    pdf, csv1, csv2 = files["pdf"].read_bytes(), files["csv"].read_bytes(), files["csv2"].read_bytes()
    app = Launcher()
    api = Api()
    try:
        scenario(app, api, pdf, csv1, csv2)
    except Exception as e:  # noqa: BLE001 -- recorded as a failure, the app is still stopped below
        import traceback
        traceback.print_exc()
        check(f"scenario ran to the end (stopped at step {STEP['n']})", False, f"{type(e).__name__}: {e}"[:400])
    finally:
        if app.p is not None and app.p.poll() is None:
            rc, alive, _ = app.stop()
            for pid in alive:
                psutil.Process(pid).kill()
        failures = [c for c in EV["checks"] if not c["ok"]]
        EV["finished"] = dt.datetime.now().isoformat(timespec="seconds")
        EV["summary"] = {"checks": len(EV["checks"]), "passed": len(EV["checks"]) - len(failures),
                         "failed": [f"step {c['step']}: {c['name']}" for c in failures]}
        (WORK / "evidence.json").write_text(json.dumps(EV, indent=2, default=str), encoding="utf-8")
        print(f"\n{EV['summary']['passed']}/{EV['summary']['checks']} checks passed")
        for f in EV["summary"]["failed"]:
            print("  FAILED:", f)
    return 1 if failures or not EV["checks"] else 0


def scenario(app: Launcher, api: Api, pdf: bytes, csv1: bytes, csv2: bytes) -> None:  # noqa: C901 -- one script
    step(0, "start the application on an empty database")
    check("launcher started both servers", app.start(), "\n".join(app.lines[-5:]))
    code = app.setup_code()
    check("first run printed a one-time setup code", bool(code))
    check("new database is empty (no consultation, no comment, no account)",
          q("select (select count(*) from policy_documents)+(select count(*) from comments)+(select count(*) from users)")[0][0] == 0)
    check("web interface answers", requests.get(f"http://127.0.0.1:{UI_PORT}/_stcore/health", timeout=10).status_code == 200)
    check("API bound to localhost only", all(c.laddr.ip == "127.0.0.1" for c in psutil.net_connections("tcp")
                                              if c.status == "LISTEN" and c.laddr.port in (API_PORT, UI_PORT)))

    # 1 --------------------------------------------------------------------------------------------
    step(1, "log in as an administrator")
    admin = Browser("admin")
    at = admin.open("signin")
    check("sign-in page offers first-administrator setup", title(at) == "Set up PolicyLens", title(at))
    find(at, "text_input", "Setup code").set_value("WRONGCODE")
    find(at, "text_input", "Administrator username").set_value(ADMIN)
    find(at, "text_input", "Display name (optional)").set_value("Acceptance Admin")
    find(at, "text_input", "Password").set_value(ADMIN_PW)
    find(at, "text_input", "Repeat password").set_value(ADMIN_PW)
    at = admin.act(at, find(at, "button", "Create administrator").click())
    check("a wrong setup code is refused", errors(at) and "token" not in admin.state, errors(at)[:1])
    find(at, "text_input", "Setup code").set_value(code)
    at = admin.act(at, find(at, "button", "Create administrator").click())
    check("administrator created through the setup form", admin.state.get("user", {}).get("role") == "admin")
    at = admin.open("settings")
    at = admin.act(at, find(at, "button", "Sign out").click())
    check("sign out from the sidebar", "token" not in admin.state)
    at = admin.open("signin")
    check("after setup the page is the normal sign-in form", title(at) == "Staff sign-in", title(at))
    find(at, "text_input", "Username").set_value(ADMIN)
    find(at, "text_input", "Password").set_value("not-the-password")
    at = admin.act(at, find(at, "button", "Sign in").click())
    check("a wrong password is refused with a generic message", errors(at) and "token" not in admin.state, errors(at)[:1])
    find(at, "text_input", "Password").set_value(ADMIN_PW)
    at = admin.act(at, find(at, "button", "Sign in").click())
    check("signed in through the sign-in form", admin.state.get("user", {}).get("username") == ADMIN)
    at = admin.open("dashboard")
    check("signed-in administrator sees the staff dashboard", "Dashboard" in texts(at) or "Create or select" in texts(at),
          title(at))
    api.login()

    # 2 --------------------------------------------------------------------------------------------
    step(2, "create two independent consultations")
    at = admin.open("manage")
    find(at, "text_input", "Title *").set_value(fx.POLICY_TITLE)
    find(at, "text_area", "Description").set_value("Synthetic consultation used by the acceptance run. Tell us what "
                                                   "you think of the proposed registration, filing, fee and appeal rules.")
    find(at, "text_input", "Jurisdiction / issuing body").set_value("Example Energy Board (fictional)")
    find(at, "text_input", "Source (URL or reference)").set_value("https://example.org/synthetic/solar-rules")
    find(at, "date_input", "Feedback closes (optional)").set_value(dt.date.today() + dt.timedelta(days=30))
    at = admin.act(at, find(at, "button", "Create as draft").click())
    pid_a = admin.state.get("pid")
    check("consultation A created as a draft from the form", pid_a is not None and "Draft consultation" in texts(at))
    find(at, "text_input", "Title *").set_value("Draft Public Library Opening Hours Guidelines, 2026")
    find(at, "text_area", "Description").set_value("Synthetic second consultation: proposed longer opening hours "
                                                   "for public libraries.")
    # AppTest does not apply the form's clear_on_submit, so every field is set (a browser shows an empty form)
    find(at, "text_input", "Jurisdiction / issuing body").set_value("City Library Board (fictional)")
    find(at, "text_input", "Source (URL or reference)").set_value("")
    find(at, "date_input", "Feedback closes (optional)").set_value(None)
    at = admin.act(at, find(at, "button", "Create as draft").click())
    pid_b = admin.state.get("pid")
    check("consultation B created as a separate draft", pid_b not in (None, pid_a), (pid_a, pid_b))
    pols = api.get("/policies").json()
    items = pols["items"] if isinstance(pols, dict) else pols
    check("API lists exactly two consultations, both draft",
          sorted((p["id"], p["status"]) for p in items) == sorted([(pid_a, "draft"), (pid_b, "draft")]))
    num("pid_a", pid_a), num("pid_b", pid_b)
    admin.state["pid"] = pid_b
    at = admin.open("dashboard")
    check("empty state: dashboard of a consultation without feedback says so", "No feedback yet." in texts(at)
          and not errors(at), errors(at)[:1])
    at = admin.open("analysis")
    run = [b for b in at.button if b.label == "Run analysis"]
    check("empty state: analysis page explains there are no comments, Run disabled",
          "has no comments yet" in texts(at) and run and run[0].disabled)
    at = admin.open("feedback")
    check("empty state: comment explorer renders without errors", not errors(at) and not at.exception, errors(at)[:1])
    admin.state["pid"] = pid_a

    # 3 --------------------------------------------------------------------------------------------
    step(3, "upload a text-based policy PDF")
    admin.state["pid"] = pid_a
    at = admin.open("documents")
    at.file_uploader[0].set_value(("scanned-looking.pdf", b"\x00\x01binary, not a PDF\x00" * 50, "application/pdf"))
    at = admin.act(at, at.file_uploader[0])
    at = admin.act(at, find(at, "button", "Upload and extract text").click())
    page = texts(at)
    check("an invalid file is reported with a meaningful error", "could not be processed" in page or bool(errors(at)),
          (errors(at) or [""])[0][:160])
    at.file_uploader[0].set_value(("community_solar_rules.pdf", pdf, "application/pdf"))
    at = admin.act(at, at.file_uploader[0])
    at = admin.act(at, find(at, "button", "Upload and extract text").click())
    page = texts(at)
    check("the PDF was processed: 5 sections found", "5 section(s) found" in page, [s.value for s in at.success][:1])

    # 4 --------------------------------------------------------------------------------------------
    step(4, "inspect extracted text and sections")
    at = admin.open("documents")
    tabs = [t.label for t in at.tabs]
    check("preview shows 5 sections", "Sections (5)" in tabs, tabs)
    labels = [e.label for e in at.expander]
    check("section headings extracted in order",
          [l for l in labels if l.startswith("Section ")] == [f"Section {i}. {t}" for i, t in enumerate(
              ["Short title and commencement", "Registration of cooperatives", "Annual filing requirements",
               "Fees and penalties", "Grievance redressal"], start=1)], labels)
    full = "\n".join(t.value for t in at.text)
    check("full extracted text present", "five hundred rupees for each day of delay" in full)
    versions = api.get(f"/policies/{pid_a}/documents").json()
    check("version history: failed v1 kept, processed v2 current",
          sorted((v["version_number"], v["status"]) for v in versions) == [(1, "failed"), (2, "processed")],
          [(v["version_number"], v["status"]) for v in versions])

    # 5 --------------------------------------------------------------------------------------------
    step(5, "publish consultation A")
    at = admin.open("manage")
    at = admin.act(at, find(at, "button", "Publish").click())
    check("publish confirmed in the interface", "Published." in texts(at), [s.value for s in at.success][:1])
    check("API status is published", api.get(f"/consultations/{pid_a}").json()["status"] == "published")
    bad = {"null export flag": {"text_export_restricted": None}, "null title": {"title": None},
           "status field": {"status": "draft"}, "unknown field": {"bogus": 1},
           "closing date in the past": {"closes_at": "2020-01-01T00:00:00Z"}}
    codes = {k: api.patch(f"/policies/{pid_a}", json=v).status_code for k, v in bad.items()}
    check("malformed consultation updates answer 422 (never 500), nothing changed",
          set(codes.values()) == {422} and api.get(f"/consultations/{pid_a}").json()["status"] == "published", codes)
    codes = {p: api.get(f"/policies/{pid_a}/{p}").status_code for p in ("sections?page=0", "import-runs?page_size=0",
                                                                         "concern-groups?page=-1")}
    check("invalid pagination answers 422", set(codes.values()) == {422}, codes)

    # 6 --------------------------------------------------------------------------------------------
    step(6, "open the public consultation portal (not signed in)")
    citizen = Browser("citizen")
    at = citizen.open("consultations")
    page = texts(at)
    check("portal lists the published consultation", fx.POLICY_TITLE in page)
    check("portal does not list the draft consultation", "Library Opening Hours" not in page)
    check("citizen navigation has no staff pages", "token" not in citizen.state)
    at = citizen.act(at, at.button(key=f"open-{pid_a}").click())
    page = texts(at)
    check("consultation page shows the 5 document sections", all(f"Section {i}." in page for i in range(1, 6)))
    check("privacy information shown", "How your feedback is used (privacy)" in page)

    # 7 --------------------------------------------------------------------------------------------
    step(7, "submit citizen feedback")
    pub = requests.get(f"{API}/public/consultations/{pid_a}", timeout=30).json()
    sec = {s["label"].split(".")[0]: s["id"] for s in pub["document"]["sections"]}
    receipts = []

    def submit(text, section=None, language="en", name="", email="", consent=False) -> AppTest:
        nonlocal at
        if any(b.label == "Submit another response" for b in at.button):
            at = citizen.act(at, find(at, "button", "Submit another response").click())
        # always set: AppTest keeps the previous submission's choice (a browser shows a fresh form)
        find(at, "selectbox", "Which part of the document is this about? (optional)").set_value(section)
        find(at, "text_area", "Your comments").set_value(text)
        find(at, "selectbox", "Language of your comment").set_value(language)
        find(at, "text_input", "Name").set_value(name)
        find(at, "text_input", "Email").set_value(email)
        find(at, "checkbox", "I agree that the consultation team may contact me about this feedback.").set_value(consent)
        at = citizen.act(at, find(at, "button", "Submit feedback").click())
        r = citizen.state.get(f"portal_receipt_{pid_a}")
        if r and r not in receipts:
            receipts.append(r)
        return at

    at = submit("Too short")
    check("blank/too-short feedback rejected in the form", errors(at) and not receipts, errors(at)[:1])
    at = submit("The appeal period of sixty days is fine but online appeals should be allowed too.",
                name="Synthetic Person", email="synthetic.person@example.org", consent=False)
    check("contact details without consent rejected", errors(at) and not receipts, errors(at)[:1])
    at = submit("The appeal period of sixty days is fine but online appeals should be allowed too.",
                section=sec["Section 5"], name="Synthetic Person", email="synthetic.person@example.org", consent=True)
    check("feedback with consented contact accepted, receipt shown", len(receipts) == 1
          and receipts[0]["reference"].startswith("PL-"), receipts[-1]["reference"] if receipts else None)
    at = submit("I strongly support the registration rules; ten households is a sensible minimum for a cooperative.",
                section=sec["Section 2"])
    at = submit("The registration fee should be reduced for small rural cooperatives, five thousand is too much.")
    check("three submissions accepted with distinct references", len({r["reference"] for r in receipts}) == 3)
    c = counts(pid_a)
    check("portal stored 3 comments and exactly 1 contact row", c["comments"] == 3 and c["contacts"] == 1, c)
    num("portal_receipts", len(receipts))

    # 8-10 -----------------------------------------------------------------------------------------
    step(8, "upload a CSV dataset")
    at = admin.open("imports")
    at.file_uploader[0].set_value(("community_solar_feedback.csv", csv1, "text/csv"))
    at = admin.act(at, at.file_uploader[0])
    page = texts(at)
    check("preview shows the file's rows and columns", "1 · Preview" in page and "2 · Map columns" in page)
    preview = at.session_state.filtered_state
    prev = next(v for k, v in preview.items() if k.startswith("x_imp_preview_"))
    check("preview: 52 rows, 5 columns, utf-8, comma", (prev["row_count"], len(prev["columns"]), prev["encoding"],
                                                         prev["delimiter"]) == (52, 5, "utf-8", ","),
          (prev["row_count"], len(prev["columns"]), prev["encoding"], prev["delimiter"]))
    num("suggested_mapping", prev["suggested_mapping"])
    check("suggested mapping found all five columns", prev["suggested_mapping"] == {
        "text_column": "Feedback Text", "record_id_column": "Ref No", "language_column": "Lang",
        "date_column": "Received On", "section_column": "Clause"}, prev["suggested_mapping"])

    step(9, "map the CSV columns")
    for label, col in (("Comment text *", "Feedback Text"), ("Record ID", "Ref No"), ("Language", "Lang"),
                       ("Submission date", "Received On"), ("Policy section", "Clause")):
        find(at, "selectbox", label).set_value(col)
    find(at, "text_input", "Dataset name").set_value("solar-feedback-batch1")
    at = admin.act(at, find(at, "selectbox", "Policy section"))
    check("mapping accepted, import button offered", any(b.label == "Import 52 rows" for b in at.button))

    step(10, "import the CSV")
    at = admin.act(at, find(at, "button", "Import 52 rows").click())
    runs = api.get(f"/policies/{pid_a}/import-runs").json()["items"]
    res = runs[0] if runs else {}
    check("import result: 52 read, 46 new, 2 merged, 4 rejected",
          (res.get("total_rows"), res.get("created_count"), res.get("updated_count"), res.get("error_count")) == (52, 46, 2, 4),
          {k: res.get(k) for k in ("total_rows", "created_count", "updated_count", "skipped_count", "error_count")})
    check("result metrics shown in the interface", metric(at, "New comments") == "46" and metric(at, "Rejected") == "4",
          (metric(at, "New comments"), metric(at, "Rejected")))
    c = counts(pid_a)
    check("database: 3 portal + 46 imported comments", c["comments"] == 49, c)
    sid4 = q("select count(*) from comments where policy_document_id=? and policy_section_id=?", pid_a, sec["Section 4"])[0][0]
    check("section column mapped onto the document's sections", sid4 > 0, sid4)
    pending = q("select count(*) from comments where policy_document_id=? and validation_status='pending'", pid_a)[0][0]
    hits = api.get(f"/policies/{pid_a}/review/comments", params={"q": "volunteer.treasurer"}).json()["total"]
    listing = api.get(f"/policies/{pid_a}/review/comments", params={"page_size": 200}).text
    terms = api.get(f"/policies/{pid_a}/review/terms").text
    check("before any analysis (46 comments not yet scanned): contact details masked in the list and word counts, "
          "and a masked email cannot be found by search",
          pending == 46 and hits == 0 and "volunteer.treasurer" not in listing and "9876543210" not in listing
          and "treasurer" not in terms, (pending, hits))
    ex = admin.open("feedback")  # its own variable: step 11 reads the import page's result below
    ex.text_input(key="x_fx_query").set_value("volunteer.treasurer@example.org")
    ex = admin.act(ex, ex.text_input(key="x_fx_query"))
    check("searching the explorer for a masked email finds nothing", "No comments match" in texts(ex)
          and "volunteer.treasurer" not in texts(ex))

    # 11 -------------------------------------------------------------------------------------------
    step(11, "invalid rows are reported per line")
    errs = {e["row_number"]: e["message"] for e in (res.get("errors") or [])}
    expect = {50: "blank", 51: "already appears", 52: "section", 53: "anguage"}  # file lines (header = line 1)
    check("4 rejected rows, each with its file line and reason",
          all(line in errs and word.lower() in errs[line].lower() for line, word in expect.items()), errs)
    check("rejected rows listed on the page", any(d for d in at.dataframe if "Problem" in getattr(d.value, "columns", [])))

    # 12 -------------------------------------------------------------------------------------------
    step(12, "re-import the same file: no duplicates")
    at = admin.open("imports")
    at.file_uploader[0].set_value(("community_solar_feedback.csv", csv1, "text/csv"))
    at = admin.act(at, at.file_uploader[0])
    for label, col in (("Comment text *", "Feedback Text"), ("Record ID", "Ref No"), ("Language", "Lang"),
                       ("Submission date", "Received On"), ("Policy section", "Clause")):
        find(at, "selectbox", label).set_value(col)
    find(at, "text_input", "Dataset name").set_value("solar-feedback-batch1")
    at = admin.act(at, find(at, "selectbox", "Policy section"))
    at = admin.act(at, find(at, "button", "Import 52 rows").click())
    again = api.get(f"/policies/{pid_a}/import-runs").json()["items"][0]
    check("re-import: 0 new, 48 already imported, 4 rejected",
          (again["created_count"], again["skipped_count"], again["error_count"]) == (0, 48, 4),
          {k: again[k] for k in ("created_count", "updated_count", "skipped_count", "error_count")})
    c2 = counts(pid_a)
    check("comment and submission counts unchanged", (c2["comments"], c2["submissions"]) == (c["comments"], c["submissions"]),
          (c, c2))
    check("both imports in the history (audit)", c2["import_runs"] == 2 and "Import history" in texts(at))
    num("counts_after_import", c2)

    # 13-14 ----------------------------------------------------------------------------------------
    step(13, "start the analysis from the interface")
    at = admin.open("analysis")
    check("analysis page shows 'not analysed yet'", "Not analysed yet." in texts(at))
    t0 = time.time()
    at = admin.act(at, find(at, "button", "Run analysis").click())
    jobs = api.get(f"/policies/{pid_a}/analysis-jobs").json()
    check("a job was created by the button", len(jobs) == 1 and jobs[0]["requested_by"] == ADMIN,
          [(j["id"], j["status"]) for j in jobs])
    dup = api.post(f"/policies/{pid_a}/analysis-jobs", json={})
    check("a second concurrent job for the same consultation is refused (409) or the first already finished",
          dup.status_code == 409 or api.get(f"/analysis-jobs/{jobs[0]['id']}").json()["status"] not in ("queued", "running"),
          dup.status_code)

    step(14, "observe progress")
    job, seen = wait_job(api, admin, pid_a)
    num("job1_seconds", round(time.time() - t0, 1))
    num("job1_observed_states", [[list(map(list, s)), live, p] for s, live, p in seen])
    check("progress observed while running (live panel and stage changes)",
          any(live for _, live, _ in seen) and len(seen) >= 2, f"{len(seen)} distinct states")
    check("job completed", job["status"] == "completed", (job["status"], job.get("error")))
    check("every stage completed", all(s["status"] == "completed" for s in job["stages"]),
          [(s["name"], s["status"]) for s in job["stages"]])
    num("job1_stages", [(s["name"], s["status"], s.get("message")) for s in job["stages"]])

    # 15 -------------------------------------------------------------------------------------------
    step(15, "real model inference happened")
    c = counts(pid_a)
    check("every comment has sentiment and stance", c["sentiment_predictions"] == c["comments"] == c["stance_predictions"], c)
    models = dict(q("select m.component, m.name from model_versions m"))
    mv = q("select distinct m.name from sentiment_predictions s join model_versions m on m.id=s.model_version_id")
    check("sentiment by the pretrained RoBERTa model", [r[0] for r in mv] == ["cardiffnlp/twitter-roberta-base-sentiment-latest"], mv)
    mv = q("select distinct m.name from stance_predictions s join model_versions m on m.id=s.model_version_id where s.source='model'")
    check("stance by the cached TF-IDF/LogReg model", len(mv) == 1 and "tfidf" in mv[0][0].lower(), mv)
    cfg = q("select m.config from concern_groups g join model_versions m on m.id=g.model_version_id "
            "where g.policy_document_id=? limit 1", pid_a)
    cfg = json.loads(cfg[0][0]) if cfg else {}
    check("concern groups embedded with MiniLM (not the fallback)", "MiniLM" in str(cfg.get("embedding_model")),
          cfg.get("embedding_model"))
    dist = dict(q("select s.label, count(*) from sentiment_predictions s join comments c on c.id=s.comment_id "
                  "where c.policy_document_id=? group by s.label", pid_a))
    scores = q("select min(s.score), max(s.score) from sentiment_predictions s join comments c on c.id=s.comment_id "
               "where c.policy_document_id=?", pid_a)[0]
    check("predictions vary (not a constant output)", len(dist) >= 2 and scores[1] - scores[0] > 0.1, (dist, scores))
    num("sentiment_distribution_A", dist)
    num("models", models)

    # 16 -------------------------------------------------------------------------------------------
    step(16, "inspect sentiment and stance on the dashboard")
    ov = api.get(f"/policies/{pid_a}/review/overview").json()
    at = admin.open("dashboard")
    check("dashboard distinct comments = API", metric(at, "Distinct comments") == f"{ov['total_comments']:,}",
          (metric(at, "Distinct comments"), ov["total_comments"]))
    check("dashboard total submissions = API", metric(at, "Total submissions") == f"{ov['total_submissions']:,}")
    check("sentiment coverage 100%", metric(at, "Sentiment coverage") == "100%", metric(at, "Sentiment coverage"))
    check("stance labelled provisional", metric(at, "Model stance (provisional)") == str(ov["stance"]["provisional_count"]))
    sent_tables = [d.value for d in at.dataframe if "Sentiment" in getattr(d.value, "columns", [])]
    ui_sent = {r["Sentiment"]: r["Comments"] for r in sent_tables[0].to_dict("records")} if sent_tables else {}
    check("sentiment table matches the database", all(ui_sent.get(k) == v for k, v in dist.items()), (ui_sent, dist))
    check("sentiment kept distinct from stance (separate tabs, separate label sets)",
          {"Sentiment", "Stance"} <= {t.label for t in at.tabs}
          and set(ov["sentiment"]["distribution"]) <= {"Positive", "Neutral", "Negative"}
          and set(ov["stance"]["distribution"]) <= {"Support", "Oppose", "Neutral", "Unclear"},
          (sorted(ov["sentiment"]["distribution"]), sorted(ov["stance"]["distribution"])))

    # 17 -------------------------------------------------------------------------------------------
    step(17, "concern groups, summaries and evidence")
    cl = api.get(f"/policies/{pid_a}/review/clusters").json()
    real = [g for g in cl["clusters"] if not g["is_noise"] and not g["is_off_topic"]]
    check("at least two concern groups", len(real) >= 2, len(real))
    check("each group has an extractive summary with evidence ids",
          all(g["summary"] and g["summary"]["evidence_comment_ids"] for g in real))
    ids_a = {r[0] for r in q("select id from comments where policy_document_id=?", pid_a)}
    check("evidence comes from this consultation's comments",
          all(set(g["summary"]["evidence_comment_ids"]) <= ids_a for g in real))
    cards = [e.label for e in at.expander if e.label.startswith("Group #")]
    check("dashboard shows one card per group", len(cards) == len(real), (len(cards), len(real)))
    check("latest clustering run covers every comment once", sum(g["size"] for g in cl["clusters"]) == ov["total_comments"])
    num("groups_A", [(g["size"], g["label"][:40]) for g in real])

    # 18 -------------------------------------------------------------------------------------------
    step(18, "search and filter comments")
    at = admin.open("feedback")
    at.text_input(key="x_fx_query").set_value("penalty")
    at = admin.act(at, at.text_input(key="x_fx_query"))
    api_n = api.get(f"/policies/{pid_a}/review/comments", params={"q": "penalty", "page_size": 1}).json()["total"]
    shown = re.search(r"\*\*(\d+)\*\* matching", texts(at))
    check("text search: page count = API count", shown and int(shown.group(1)) == api_n > 0, (shown and shown.group(1), api_n))
    at.selectbox(key="x_fx_stance").set_value("Oppose")
    at = admin.act(at, at.selectbox(key="x_fx_stance"))
    api_n2 = api.get(f"/policies/{pid_a}/review/comments", params={"q": "penalty", "stance": "Oppose", "page_size": 1}).json()["total"]
    shown = re.search(r"\*\*(\d+)\*\* matching", texts(at)) or re.search(r"No comments match", texts(at))
    check("search + stance filter: page = API", shown is not None and (
        (shown.lastindex and int(shown.group(1)) == api_n2) or (not shown.lastindex and api_n2 == 0)), (api_n2,))
    at = admin.act(at, find(at, "button", "Clear filters").click())
    at.selectbox(key="x_fx_lang").set_value("hi")
    at = admin.act(at, at.selectbox(key="x_fx_lang"))
    shown = re.search(r"\*\*(\d+)\*\* matching", texts(at))
    check("language filter finds the 3 Hindi comments", shown and int(shown.group(1)) == 3, shown and shown.group(1))

    # 19 -------------------------------------------------------------------------------------------
    step(19, "download reports")
    at = admin.open("reports")
    got = {}
    for kind, fmt in (("summary", "pdf"), ("summary", "html"), ("summary", "json"), ("sentiment-stance", "csv"),
                      ("concerns", "csv"), ("comments", "csv")):
        key = f"x_rep_{pid_a}_{kind}_{fmt}"
        at = admin.act(at, at.button(key=key + "_gen").click())
        got[(kind, fmt)] = at.session_state[key] if key in at.session_state else None
    check("all six downloads generated from the page", all(v for v in got.values()),
          {f"{k}.{f}": len(v or b"") for (k, f), v in got.items()})
    check("download buttons offered", len(at.get("download_button")) == 6, len(at.get("download_button")))
    rep = json.loads(got[("summary", "json")])
    check("PDF is a real PDF", got[("summary", "pdf")][:5] == b"%PDF-" and got[("summary", "pdf")].count(b"/Type /Page") >= 2)
    rep_dist = {d["label"]: d["count"] for d in rep["sentiment"]["distribution"] if d["count"]}
    check("report numbers = dashboard numbers", rep["coverage"]["distinct_comments"] == ov["total_comments"]
          and rep_dist == {k: v for k, v in ov["sentiment"]["distribution"].items() if v},
          (rep["coverage"]["distinct_comments"], rep_dist, ov["sentiment"]["distribution"]))
    rows = list(csv.DictReader(io.StringIO(got[("comments", "csv")].decode("utf-8-sig"))))
    check("comment-level CSV: one row per comment", len(rows) == ov["total_comments"], len(rows))
    blob = b"".join(got.values())
    check("no contact details in any download", b"synthetic.person@example.org" not in blob and b"Synthetic Person" not in blob)
    check("PII masked in downloads (email/phone from a comment)", b"volunteer.treasurer@example.org" not in blob
          and b"9876543210" not in blob)
    texts_col = [r.get("text_redacted") or "" for r in rows]
    check("formula-like comment neutralised in CSV", any(t.startswith("'=SUM") for t in texts_col)
          and not any(t.startswith("=") for t in texts_col))
    (WORK / "downloads").mkdir(exist_ok=True)
    for (kind, fmt), data in got.items():
        (WORK / "downloads" / f"policylens-{pid_a}-{kind}.{fmt}").write_bytes(data)

    # 20-22 ----------------------------------------------------------------------------------------
    step(20, "submit additional feedback")
    citizen = Browser("citizen-2")
    at = citizen.open("consultations")
    at = citizen.act(at, at.button(key=f"open-{pid_a}").click())
    receipts.clear()
    at = submit("Please allow cooperatives to pay the registration fee in instalments over two years.")
    at = submit("The annual return deadline should move to the end of the financial year plus six months.",
                section=sec["Section 3"])
    check("two more submissions accepted", len(receipts) == 2)
    token = uuid.uuid4().hex
    body = {"text": "A double-clicked submission must be counted only once by the server.", "submission_token": token}
    r1 = requests.post(f"{API}/public/consultations/{pid_a}/feedback", json=body, timeout=30).json()
    r2 = requests.post(f"{API}/public/consultations/{pid_a}/feedback", json=body, timeout=30).json()
    check("same submission sent twice is stored once", r1["reference"] == r2["reference"] and r2.get("duplicate_request"))

    same = "The member cap in this part is unclear and needs a worked example for small villages."
    receipts.clear()
    at = submit(same, section=sec["Section 2"])
    at = submit(same, section=sec["Section 4"])
    at = submit(same)
    check("identical text submitted three times (two sections, then none): three receipts", len(receipts) == 3,
          len(receipts))
    row = q("select id, multiplicity, policy_section_id from comments where policy_document_id=? and original_text=?",
            pid_a, same)
    alias_secs = q("select policy_section_id from comment_source_aliases where comment_id=? order by id", row[0][0]) if row else []
    check("stored once with 3 submissions; each submission keeps its own section",
          len(row) == 1 and row[0][1] == 3 and row[0][2] == sec["Section 2"]
          and [a[0] for a in alias_secs] == [sec["Section 4"], None], (row, alias_secs))
    detail = api.get(f"/review/comments/{row[0][0]}").json() if row else {}
    check("comment detail lists both sections", [(x["section_id"], x["submissions"]) for x in detail.get("sections", [])]
          == sorted([(sec["Section 2"], 1), (sec["Section 4"], 1)]), detail.get("sections"))
    by_sec = {r["section_id"]: r for r in api.get(f"/policies/{pid_a}/review/sections").json()["sections"]}
    sb = api.get(f"/policies/{pid_a}/review/sections").json()
    check("section breakdown counts it under both sections and once in the totals",
          sb["multi_section_comments"] >= 1 and sb["explicitly_linked"] + sb["inferred_linked"] + sb["not_linked"]
          == sb["comment_count"] and all(by_sec[s]["explicit"]["submissions"] >= 1 for s in (sec["Section 2"], sec["Section 4"])),
          {k: sb[k] for k in ("explicitly_linked", "inferred_linked", "not_linked", "multi_section_comments")})

    def burst(text, tokens):
        out, barrier = [], threading.Barrier(len(tokens))

        def one(tok):
            barrier.wait()
            r = requests.post(f"{API}/public/consultations/{pid_a}/feedback",
                              json={"text": text, "submission_token": tok}, timeout=60)
            out.append((r.status_code, r.json()))
        ts = [threading.Thread(target=one, args=(t,)) for t in tokens]
        [t.start() for t in ts]
        [t.join(120) for t in ts]
        return out
    text6 = "Six people sent this exact sentence at the same moment about the filing calendar."
    res6 = burst(text6, [uuid.uuid4().hex for _ in range(6)])
    m6 = q("select multiplicity from comments where policy_document_id=? and original_text=?", pid_a, text6)
    check("6 identical submissions at the same moment: all accepted, one comment, multiplicity 6",
          sorted(c for c, _ in res6) == [201] * 6 and m6 == [(6,)], ([c for c, _ in res6], m6))
    tok = uuid.uuid4().hex
    text3 = "One form sent three times at once by an impatient triple click on the submit button."
    res3 = burst(text3, [tok] * 3)
    m3 = q("select multiplicity from comments where policy_document_id=? and original_text=?", pid_a, text3)
    check("the same form sent 3 times at once: stored once, two duplicate receipts, one reference",
          sorted(c for c, _ in res3) == [201] * 3 and m3 == [(1,)] and sum(b["duplicate_request"] for _, b in res3) == 2
          and len({b["reference"] for _, b in res3}) == 1, ([c for c, _ in res3], m3))
    before = c
    c = counts(pid_a)
    check("6 new comments (3 + 1 merged + 1 + 1), nothing else changed", c["comments"] == before["comments"] + 6
          and c["contacts"] == before["contacts"], (before["comments"], c["comments"]))

    step(21, "re-run the analysis incrementally")
    at = admin.open("analysis")
    check("page says results are out of date", "Results are out of date" in texts(at))
    at = admin.act(at, find(at, "button", "Run analysis").click())
    job2, seen2 = wait_job(api, admin, pid_a)
    msgs = {s["name"]: s.get("message") or "" for s in job2["stages"]}
    check("second job completed", job2["status"] == "completed", job2["status"])
    check("only the 6 new comments were scored", msgs.get("sentiment", "").startswith("scored 6 comment(s)")
          and msgs.get("stance", "").startswith("6 PROVISIONAL"),
          (msgs.get("sentiment"), msgs.get("stance")))
    num("job2_stages", [(s["name"], s["status"], s.get("message")) for s in job2["stages"]])

    step(22, "no duplicates")
    after = counts(pid_a)
    check("one sentiment and one model stance per comment", after["sentiment_predictions"] == after["comments"]
          == after["stance_predictions"], after)
    dupes = q("select count(*) from (select comment_id, model_version_id, count(*) n from sentiment_predictions "
              "group by 1,2 having n>1)")[0][0]
    check("no comment scored twice by the same model", dupes == 0)
    dupes = q("select count(*) from (select policy_document_id, lower(trim(original_text)) t, count(*) n from comments "
              "group by 1,2 having n>1)")[0][0]
    check("no duplicate comment texts within a consultation", dupes == 0)
    check("new clustering run replaces the old one in every view", after["clustering_runs"] == 2 and
          sum(g["size"] for g in api.get(f"/policies/{pid_a}/review/clusters").json()["clusters"]) == after["comments"])
    num("counts_A_final", after)

    # 23 -------------------------------------------------------------------------------------------
    step(23, "the second consultation is independent")
    admin.state["pid"] = pid_b
    at = admin.open("manage")
    at = admin.act(at, find(at, "button", "Publish").click())
    check("B published without a document (warning shown)", "Published." in texts(at))
    at = admin.open("imports")
    at.file_uploader[0].set_value(("library_hours_feedback.csv", csv2, "text/csv"))
    at = admin.act(at, at.file_uploader[0])
    prev = next(v for k, v in at.session_state.filtered_state.items() if k.startswith("x_imp_preview_"))
    check("B's file read as Windows-1252, semicolon separated", (prev["encoding"], prev["delimiter"]) == ("cp1252", ";"),
          (prev["encoding"], prev["delimiter"]))
    check("suggested mapping found the text column", find(at, "selectbox", "Comment text *").value == "comment")
    at = admin.act(at, find(at, "button", "Import 10 rows").click())
    cb = counts(pid_b)
    check("B has its 10 comments", cb["comments"] == 10, cb)
    cafe = q("select count(*) from comments where policy_document_id=? and original_text like '%café%'", pid_b)[0][0]
    check("accented text decoded correctly", cafe == 1)
    at = admin.open("analysis")
    at = admin.act(at, find(at, "button", "Run analysis").click())
    job_b, _ = wait_job(api, admin, pid_b)
    check("B analysed", job_b["status"] == "completed", job_b["status"])
    check("A unchanged by B's import and analysis", counts(pid_a) == after, (after, counts(pid_a)))
    ov_b = api.get(f"/policies/{pid_b}/review/overview").json()
    check("B's dashboard counts only B", ov_b["total_comments"] == 10)
    hits = api.get(f"/policies/{pid_b}/review/comments", params={"q": "cooperative"}).json()["total"]
    check("searching B never returns A's comments", hits == 0, hits)
    ids_b = {r[0] for r in q("select id from comments where policy_document_id=?", pid_b)}
    clb = api.get(f"/policies/{pid_b}/review/clusters").json()
    check("B's groups contain only B's comments", all(set(g["summary"]["evidence_comment_ids"]) <= ids_b
                                                       for g in clb["clusters"] if g.get("summary")))
    at = admin.open("dashboard")
    check("dashboard follows the selected consultation", metric(at, "Distinct comments") == "10")

    snapshot = {"A": counts(pid_a), "B": counts(pid_b), "ov_A": api.get(f"/policies/{pid_a}/review/overview").json(),
                "audit": q("select count(*) from audit_events")[0][0], "users": q("select count(*) from users")[0][0]}

    # 24-25 ----------------------------------------------------------------------------------------
    step(24, "restart the application (while an analysis is running)")
    # 320 more synthetic comments for B, so its next analysis takes long enough to be stopped part-way
    places = ["the reading room", "the children's corner", "the study hall", "the computer room", "the reference desk",
              "the newspaper section", "the music library", "the local history room"]
    views = ["Please keep", "I would like", "It would help to keep", "Students need", "Working parents need",
             "Older readers would value", "Our reading group asks for", "Night-shift workers need"]
    times = ["open until ten at night", "open on Sunday mornings", "open during the exam weeks",
             "open through the lunch hour", "open on public holidays"]
    extra = [[f"{v} {p} {t}."] for v in views for p in places for t in times]
    buf = io.StringIO()
    csv.writer(buf).writerows([["comment"], *extra])
    r = api.post(f"/policies/{pid_b}/imports", files={"file": ("library_extra.csv", buf.getvalue().encode(), "text/csv")},
                 data={"text_column": "comment", "dataset_label": "library-extra"})
    check("320 more synthetic comments imported into B", r.status_code == 201 and r.json()["created_count"] == 320,
          r.text[:200])
    snapshot["B"] = counts(pid_b)
    admin.state["pid"] = pid_b
    at = admin.open("analysis")
    at = admin.act(at, find(at, "button", "Run analysis").click())
    job_run = api.get(f"/policies/{pid_b}/analysis-jobs").json()[0]
    deadline, sent = time.time() + 600, {}
    while time.time() < deadline:
        job_run = api.get(f"/analysis-jobs/{job_run['id']}").json()
        sent = next(s for s in job_run["stages"] if s["name"] == "sentiment")
        if job_run["status"] not in ("queued", "running") or (sent.get("done") or 0) > 0:
            break
        time.sleep(0.1)
    check("B's analysis is part-way through sentiment when the application is stopped",
          job_run["status"] == "running" and 0 < (sent.get("done") or 0) < (sent.get("total") or 0),
          (job_run["status"], sent.get("done"), sent.get("total")))
    rc, alive, secs = app.stop()
    check("clean stop for restart (exit 0, no server left running)", rc == 0 and not alive, (rc, alive, secs))
    check("ports released", not port_busy(API_PORT) and not port_busy(UI_PORT))
    check("restart", app.start())
    check("no setup code on restart (an account exists)", app.setup_code() is None)
    check("launcher reports the database is up to date", any("database is up to date" in l for l in app.lines))

    step(25, "data persisted")
    admin = Browser("admin-after-restart")
    at = admin.open("signin")
    find(at, "text_input", "Username").set_value(ADMIN)
    find(at, "text_input", "Password").set_value(ADMIN_PW)
    at = admin.act(at, find(at, "button", "Sign in").click())
    check("administrator can sign in after restart", admin.state.get("user", {}).get("username") == ADMIN)
    api.login()
    cb = counts(pid_b)
    check("counts identical after restart (B: comments, submissions, imports; its analysis was cut short)",
          counts(pid_a) == snapshot["A"] and all(cb[k] == snapshot["B"][k] for k in ("comments", "submissions", "import_runs")),
          (cb, snapshot["B"]))
    ov2 = api.get(f"/policies/{pid_a}/review/overview").json()
    check("dashboard figures identical after restart", ov2 == snapshot["ov_A"])
    admin.state["pid"] = pid_a
    at = admin.open("analysis")
    check("analysis history kept and up to date", "Results are up to date" in texts(at), title(at))
    hist = api.get(f"/policies/{pid_a}/analysis-jobs").json()
    check("both of A's jobs in the history", [j["status"] for j in hist] == ["completed", "completed"])

    # failure recovery: the job cut short by the restart
    jb = api.get(f"/analysis-jobs/{job_run['id']}").json()
    check("the job running at shutdown is marked interrupted, with a reason, and is not left running",
          jb["status"] == "interrupted" and "stopped" in (jb["error"] or "") and jb["finished_at"]
          and not any(s["status"] in ("running", "pending") for s in jb["stages"]), (jb["status"], jb["stages"]))
    fb = api.get(f"/policies/{pid_b}/analysis/status").json()
    check("B's results are reported out of date, with reasons", fb["freshness"]["stale"] and fb["active_job"] is None
          and fb["freshness"]["stale_reasons"] and fb["freshness"]["last_job_status"] == "interrupted",
          fb["freshness"].get("stale_reasons"))
    admin.state["pid"] = pid_b
    at = admin.open("analysis")
    check("analysis page shows why B is out of date", "Results are out of date" in texts(at)
          and any(r in texts(at) for r in fb["freshness"]["stale_reasons"]))
    at = admin.act(at, find(at, "button", "Run analysis").click())
    kept = fb["freshness"]["sentiment_scored"]
    check("work committed before the stop is kept (sentiment of new comments scored before the stop is still there)",
          kept > 10, (kept, fb["freshness"]["comment_count"]))
    job_b2, _ = wait_job(api, admin, pid_b)
    cb = counts(pid_b)
    msg = next(s.get("message") or "" for s in job_b2["stages"] if s["name"] == "sentiment")
    check("re-run after the interruption completes and covers every comment exactly once",
          job_b2["status"] == "completed" and not job_b2["result"]["stale"]
          and cb["sentiment_predictions"] == cb["comments"] == cb["stance_predictions"], (job_b2["status"], cb))
    check("the re-run scored only what the interrupted run had not", msg.startswith(f"scored {cb['comments'] - kept} comment(s)"),
          (msg, cb["comments"], kept))
    num("recovery_job_stages", [(s["name"], s["status"], s.get("message")) for s in job_b2["stages"]])
    admin.state["pid"] = pid_a

    # 26 -------------------------------------------------------------------------------------------
    step(26, "unauthorised users are blocked")
    anon = Browser("anonymous")
    for page in ("manage", "imports", "analysis", "dashboard", "feedback", "reports", "settings"):
        at = anon.open(page)
        if title(at) not in ("Public consultations",):
            check(f"anonymous user cannot open staff page '{page}'", False, title(at))
            break
    else:
        check("anonymous user is shown the public portal for every staff page", True)
    at = admin.open("settings")
    find(at, "text_input", "Username").set_value(REVIEWER)
    find(at, "selectbox", "Role").set_value("reviewer")
    find(at, "text_input", "Initial password").set_value(REVIEWER_PW)
    at = admin.act(at, find(at, "button", "Create account").click())
    check("reviewer account created in Settings", f"Account '{REVIEWER}' created." in texts(at))
    rev = Browser("reviewer")
    at = rev.open("signin")
    find(at, "text_input", "Username").set_value(REVIEWER)
    find(at, "text_input", "Password").set_value(REVIEWER_PW)
    at = rev.act(at, find(at, "button", "Sign in").click())
    rev.state["pid"] = pid_a
    at = rev.open("dashboard")
    check("reviewer can read the dashboard", metric(at, "Distinct comments") == f"{ov2['total_comments']:,}")
    at = rev.open("imports")
    check("reviewer cannot open Data imports", title(at) != "Data imports", title(at))
    at = rev.open("analysis")
    check("reviewer sees no Run button", not any(b.label == "Run analysis" for b in at.button)
          and "Only administrators can start an analysis run." in texts(at))
    at = rev.open("manage")
    check("reviewer sees no Publish/Close/Create controls",
          not any(b.label in ("Publish", "Close consultation", "Create as draft") for b in at.button))
    rapi = Api()
    rapi.login(REVIEWER, REVIEWER_PW)
    check("API: anonymous staff request -> 401", requests.get(f"{API}/policies", timeout=10).status_code == 401)
    check("API: reviewer creating a consultation -> 403", rapi.post("/policies", json={"title": "x"}).status_code == 403)
    check("API: reviewer starting analysis -> 403", rapi.post(f"/policies/{pid_a}/analysis-jobs", json={}).status_code == 403)
    check("API: reviewer importing -> 403", rapi.post(f"/policies/{pid_a}/imports", files={"file": ("a.csv", b"t\nx")},
                                                      data={"text_column": "t"}).status_code == 403)
    check("API: bad token -> 401", requests.get(f"{API}/policies", headers={"Authorization": "Bearer nope"},
                                                timeout=10).status_code == 401)

    # 27 -------------------------------------------------------------------------------------------
    step(27, "close a consultation; public submissions are rejected")
    at = admin.open("manage")
    at.checkbox(key=f"x_close_confirm_{pid_a}").check()
    at = admin.act(at, at.checkbox(key=f"x_close_confirm_{pid_a}"))
    at = admin.act(at, find(at, "button", "Close consultation").click())
    check("closed from the interface", api.get(f"/consultations/{pid_a}").json()["status"] == "closed")
    citizen = Browser("citizen-3")
    at = citizen.open("consultations")
    check("portal lists A under 'Not accepting feedback'", "Not accepting feedback (1)" in texts(at))
    at = citizen.act(at, at.button(key=f"open-{pid_a}").click())
    check("no feedback form on a closed consultation", not any(t.label == "Your comments" for t in at.text_area))
    r = requests.post(f"{API}/public/consultations/{pid_a}/feedback",
                      json={"text": "Submitting after the consultation closed.", "submission_token": uuid.uuid4().hex}, timeout=10)
    check("API refuses feedback for a closed consultation (409)", r.status_code == 409, r.status_code)
    check("closed consultation's data still readable", api.get(f"/policies/{pid_a}/review/overview").json()["total_comments"]
          == ov2["total_comments"])

    # 28 -------------------------------------------------------------------------------------------
    step(28, "shut down cleanly")
    rc, alive, secs = app.stop()
    check("launcher exited 0 after Ctrl+Break", rc == 0, rc)
    check("launcher printed its shutdown", any("[app] stopped" in l for l in app.lines))
    check("API and web servers stopped", not alive, alive)
    check("ports released", not port_busy(API_PORT) and not port_busy(UI_PORT))
    check("database integrity ok", q("pragma integrity_check")[0][0] == "ok")
    check("no foreign-key violations", q("pragma foreign_key_check") == [])
    num("shutdown_seconds", secs)
    log = (WORK / "run_app.log").read_text(encoding="utf-8", errors="replace")
    leaked = [s for s in ("five hundred rupees", "volunteer.treasurer", "synthetic.person@example.org", ADMIN_PW,
                          REVIEWER_PW, "Synthetic Person") if s in log]
    check("server log holds no comment text, contact details or passwords", not leaked, leaked)
    num("audit_events", q("select action, count(*) from audit_events group by action"))


if __name__ == "__main__":
    sys.exit(main())
