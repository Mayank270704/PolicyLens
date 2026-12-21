"""The application in a real browser: headless Chrome driven over the DevTools protocol.

    python scripts/verification/app_browser_check.py <empty work dir> <source app database> [api_port] [ui_port]

Copies <source app database> (e.g. the app.db left by app_acceptance.py) into <work dir> with SQLite's
backup API (the source is opened read-only and never changed), starts scripts/run_app.py on the copy,
and in headless Chrome:
  * opens the public portal and the About page,
  * signs in through the real sign-in form (typing into the inputs, pressing the button),
  * visits every staff page through the sidebar navigation (a full page load would end the session, as in
    a real browser), opening each dashboard tab,
  * checks that no page shows a Python exception and records the browser console errors,
  * saves a screenshot of each page in <work dir>/screens/ for visual review.

Credentials: POLICYLENS_CHECK_USER / POLICYLENS_CHECK_PASSWORD (default: the accounts app_acceptance.py
creates). Chrome's profile, cache and temp files are kept inside <work dir>. Exit status 1 on any failure.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import requests
import websocket

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "verification"))
WORK = Path(sys.argv[1]).resolve()
SOURCE = Path(sys.argv[2]).resolve()
API_PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 8150
UI_PORT = int(sys.argv[4]) if len(sys.argv) > 4 else 8650
CDP_PORT = 9333
UI = f"http://127.0.0.1:{UI_PORT}"
USER = os.environ.get("POLICYLENS_CHECK_USER", "admin.one")
PASSWORD = os.environ.get("POLICYLENS_CHECK_PASSWORD", "Acceptance-Pass-2026")
CHROME_CANDIDATES = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                     r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                     shutil.which("chrome") or "", shutil.which("google-chrome") or "", shutil.which("chromium") or ""]
CHECKS: list[dict] = []


def check(name, ok, detail=""):
    CHECKS.append({"name": name, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"  [{detail}]" if detail not in ("", None) else ""), flush=True)


class Tab:
    def __init__(self, ws_url: str) -> None:
        self.ws = websocket.create_connection(ws_url, timeout=60, suppress_origin=True)
        self.n = 0
        self.console: list[str] = []

    def send(self, method: str, **params):
        self.n += 1
        my = self.n
        self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("method") == "Runtime.exceptionThrown":
                self.console.append(msg["params"]["exceptionDetails"].get("text", "")[:200])
            elif msg.get("method") == "Runtime.consoleAPICalled" and msg["params"].get("type") == "error":
                self.console.append(" ".join(str(a.get("value", ""))[:200] for a in msg["params"].get("args", [])))
            if msg.get("id") == my:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def js(self, expr: str):
        r = self.send("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(f"JS error: {r['exceptionDetails'].get('text')} in {expr[:120]}")
        return r.get("result", {}).get("value")

    def idle(self, timeout: float = 120, settle: float = 1.5) -> None:
        """Waits until Streamlit has finished running the page script (and the page is stable)."""
        deadline = time.time() + timeout
        time.sleep(0.8)
        quiet_since = None
        while time.time() < deadline:
            state = self.js("(document.querySelector('[data-testid=\"stApp\"]')||{}).dataset?.testScriptState || 'none'")
            running = self.js("!!document.querySelector('[data-testid=\"stStatusWidget\"] button, [data-testid=\"stSkeleton\"]')")
            if state != "running" and not running:
                quiet_since = quiet_since or time.time()
                if time.time() - quiet_since >= settle:
                    return
            else:
                quiet_since = None
            time.sleep(0.3)

    def shot(self, name: str) -> Path:
        h = self.js("Math.max(document.body.scrollHeight, document.querySelector('[data-testid=\"stMain\"]')?.scrollHeight || 0)")
        w, mobile = getattr(self, "width", 1440), getattr(self, "mobile", False)
        self.send("Emulation.setDeviceMetricsOverride", width=w, height=min(max(int(h or 1000), 900), 4000),
                  deviceScaleFactor=1, mobile=mobile)
        time.sleep(0.6)
        data = self.send("Page.captureScreenshot", format="png", captureBeyondViewport=True)["data"]
        self.send("Emulation.setDeviceMetricsOverride", width=w, height=1000 if not mobile else 844, deviceScaleFactor=1,
                  mobile=mobile)
        out = WORK / "screens" / f"{name}.png"
        out.write_bytes(base64.b64decode(data))
        return out

    def type_into(self, aria_label: str, text: str) -> None:
        ok = self.js(f"""(() => {{ const el = document.querySelector('input[aria-label="{aria_label}"]');
                         if (!el) return false; el.focus(); el.select(); return true; }})()""")
        if not ok:
            raise RuntimeError(f"input {aria_label!r} not found")
        self.send("Input.insertText", text=text)

    def click_button(self, label: str) -> None:
        ok = self.js(f"""(() => {{ const b = [...document.querySelectorAll('button')].find(b => b.innerText.trim() === {json.dumps(label)});
                         if (!b) return false; b.click(); return true; }})()""")
        if not ok:
            raise RuntimeError(f"button {label!r} not found")

    def nav(self, url_path: str) -> None:
        ok = self.js(f"""(() => {{ const a = [...document.querySelectorAll('[data-testid="stSidebarNav"] a, [data-testid="stSidebarNavLink"]')]
                         .find(a => (a.getAttribute('href') || '').replace(/\\/$/, '').endsWith('/{url_path}'));
                         if (!a) return false; a.click(); return true; }})()""")
        if not ok:
            raise RuntimeError(f"sidebar link to {url_path!r} not found")

    def nav_text(self, label: str) -> None:
        """The default page's link points at the site root, so it is found by its text."""
        ok = self.js(f"""(() => {{ const a = [...document.querySelectorAll('[data-testid="stSidebarNav"] a')]
                         .find(a => a.innerText.trim().split('\\n').pop().trim() === {json.dumps(label)});
                         if (!a) return false; a.click(); return true; }})()""")
        if not ok:
            raise RuntimeError(f"sidebar link {label!r} not found")

    def page_state(self) -> dict:
        return self.js("""(() => ({
            title: (document.querySelector('h1')||{}).innerText || '',
            exceptions: document.querySelectorAll('[data-testid="stException"]').length,
            errors: [...document.querySelectorAll('[data-testid="stAlertContentError"]')].map(e => e.innerText.slice(0, 160)),
            links: [...document.querySelectorAll('[data-testid="stSidebarNav"] a')].map(a => a.innerText.trim().split('\\n').pop().trim()),
            text: document.body.innerText.length,
            overflow: document.documentElement.scrollWidth - window.innerWidth
        }))()""")


def copy_db(src: Path, dst: Path) -> None:
    with closing(sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)) as s, closing(sqlite3.connect(dst)) as d:
        s.backup(d)


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "screens").mkdir(exist_ok=True)
    db = WORK / "app.db"
    if db.exists():
        print(f"{db} exists: use an empty work folder")
        return 2
    copy_db(SOURCE, db)
    chrome = next((c for c in CHROME_CANDIDATES if c and Path(c).exists()), None)
    if not chrome:
        print("No Chrome/Edge found; the browser check cannot run.")
        return 2
    tmp = WORK / "tmp"
    tmp.mkdir(exist_ok=True)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    app = subprocess.Popen([sys.executable, "scripts/run_app.py", "--database-url", f"sqlite:///{db.as_posix()}",
                            "--api-port", str(API_PORT), "--ui-port", str(UI_PORT), "--no-browser"], cwd=REPO, env=env,
                           stdout=open(WORK / "run_app.log", "w", encoding="utf-8"), stderr=subprocess.STDOUT,
                           creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
    browser = None
    try:
        deadline = time.time() + 300
        while time.time() < deadline and "Press Ctrl+C" not in (WORK / "run_app.log").read_text(encoding="utf-8", errors="replace"):
            if app.poll() is not None:
                raise RuntimeError("the application did not start; see run_app.log")
            time.sleep(1)
        browser = subprocess.Popen(
            [chrome, "--headless=new", f"--remote-debugging-port={CDP_PORT}", f"--user-data-dir={WORK / 'chrome-profile'}",
             f"--disk-cache-dir={WORK / 'chrome-cache'}", "--no-first-run", "--no-default-browser-check",
             "--disable-crash-reporter", "--disable-breakpad", "--disable-extensions", "--window-size=1440,1000",
             "about:blank"], env={**env, "TEMP": str(tmp), "TMP": str(tmp)},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws_url = None
        for _ in range(60):
            try:
                targets = requests.get(f"http://127.0.0.1:{CDP_PORT}/json", timeout=2).json()
                ws_url = next(t["webSocketDebuggerUrl"] for t in targets if t["type"] == "page")
                break
            except Exception:  # noqa: BLE001 -- Chrome still starting
                time.sleep(0.5)
        if not ws_url:
            raise RuntimeError("could not connect to headless Chrome")
        tab = Tab(ws_url)
        tab.send("Page.enable")
        tab.send("Runtime.enable")
        tab.send("Emulation.setDeviceMetricsOverride", width=1440, height=1000, deviceScaleFactor=1, mobile=False)
        run(tab)
    except Exception as e:  # noqa: BLE001
        check("browser scenario ran to the end", False, f"{type(e).__name__}: {e}"[:300])
    finally:
        if browser:
            browser.kill()
            browser.wait(30)
        if app.poll() is None:
            if os.name == "nt":
                os.kill(app.pid, __import__("signal").CTRL_BREAK_EVENT)
            app.wait(90)
        shutil.rmtree(WORK / "chrome-profile", ignore_errors=True)
        shutil.rmtree(WORK / "chrome-cache", ignore_errors=True)
        failed = [c for c in CHECKS if not c["ok"]]
        (WORK / "browser_evidence.json").write_text(json.dumps({"checks": CHECKS}, indent=2), encoding="utf-8")
        print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed; screenshots in {WORK / 'screens'}")
    return 1 if failed or not CHECKS else 0


def visit(tab: Tab, name: str, expect_title: str | None = None) -> dict:
    tab.idle()
    s = tab.page_state()
    tab.shot(name)
    ok = s["exceptions"] == 0 and (expect_title is None or s["title"].strip() == expect_title)
    check(f"page '{name}' renders" + (f" ({expect_title})" if expect_title else ""), ok,
          {"title": s["title"], "exceptions": s["exceptions"], "errors": s["errors"][:2]})
    return s


def run(tab: Tab) -> None:
    tab.send("Page.navigate", url=UI)
    s = visit(tab, "01-portal", "Public consultations")
    check("public navigation shows only public pages and staff sign-in",
          set(s["links"]) <= {"Consultations", "About & privacy", "Staff sign-in"}, s["links"])
    tab.click_button("Read")  # the closed consultation opened from the list
    visit(tab, "02-portal-consultation")
    tab.nav("about")
    visit(tab, "03-about", "About PolicyLens and your privacy")
    tab.nav("signin")
    visit(tab, "04-signin", "Staff sign-in")
    tab.type_into("Username", USER)
    tab.type_into("Password", PASSWORD)
    tab.click_button("Sign in")
    s = visit(tab, "05-dashboard-overview")
    check("signed in: staff navigation shown", {"Dashboard", "Feedback", "Reports", "Consultations", "Documents",
                                                "Data imports", "Analysis", "Settings"} <= set(s["links"]), s["links"])
    for i, tab_name in enumerate(["Sentiment", "Stance", "Concerns", "Keywords", "Policy sections"], start=6):
        tab.js(f"""[...document.querySelectorAll('button[role="tab"]')].find(b => b.innerText.trim() === {json.dumps(tab_name)}).click()""")
        if tab_name == "Concerns":
            tab.js("""[...document.querySelectorAll('[data-testid="stExpander"] summary')].slice(0, 1).forEach(s => s.click())""")
        visit(tab, f"{i:02d}-dashboard-{tab_name.lower().replace(' ', '-')}")
    for i, (path, title) in enumerate([("feedback", "Feedback"), ("reports", "Reports"), ("manage", "Consultations"),
                                       ("documents", "Policy documents"), ("imports", "Data imports"),
                                       ("analysis", "Analysis"), ("settings", "Settings")], start=11):
        tab.nav(path)
        visit(tab, f"{i:02d}-{path}", title)
    check("no JavaScript errors in the console", not tab.console, tab.console[:3])

    # responsive layout: the same pages at phone width (390 x 844)
    tab.width, tab.mobile = 390, True
    tab.send("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
    narrow = {}
    for i, (path, title) in enumerate([("dashboard", None), ("feedback", "Feedback"), ("analysis", "Analysis"),
                                       ("reports", "Reports"), ("consultations", None)], start=21):
        # (the portal page keeps the consultation opened at the start of this session, so its heading varies)
        tab.nav_text("Dashboard") if path == "dashboard" else tab.nav(path)
        tab.idle()
        # on a phone the navigation menu is an overlay that stays open after a link is tapped; close it as a
        # user would, so the screenshot shows the page
        tab.js("""(() => { const sb = document.querySelector('[data-testid="stSidebar"]');
                  if (sb && sb.getAttribute('aria-expanded') === 'true') {
                    const b = document.querySelector('[data-testid="stSidebarCollapseButton"] button, [data-testid="stSidebarHeader"] button');
                    if (b) b.click(); } })()""")
        st_ = visit(tab, f"{i:02d}-narrow-{path}", title)
        narrow[path] = st_["overflow"]
    check("phone width: no page scrolls sideways (wide tables scroll inside their own frame)",
          all(v <= 1 for v in narrow.values()), narrow)


if __name__ == "__main__":
    sys.exit(main())
