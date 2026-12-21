"""End-to-end acceptance run against a live API (real HTTP) on an isolated synthetic database.
Real cached models, HF offline. Prints and saves aggregate evidence only.

    python scripts/verification/e2e_acceptance.py <work_dir> <api_port>
"""
from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parents[2]
WORK = Path(sys.argv[1]); WORK.mkdir(parents=True, exist_ok=True)
PORT = int(sys.argv[2])
DB = WORK / "e2e.db"
API = f"http://127.0.0.1:{PORT}"
ENV = {**os.environ, "DATABASE_URL": f"sqlite:///{DB.as_posix()}", "PYTHONPATH": str(REPO), "USE_TF": "0",
       "TRANSFORMERS_NO_TF": "1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "PYTHONDONTWRITEBYTECODE": "1",
       # The API-level scenario predates sign-in; it runs the API in the documented dev mode (as run_demo.py does).
       # The signed-in application scenario is scripts/verification/app_acceptance.py.
       "POLICYLENS_AUTH_MODE": "dev"}
EVID: dict = {"checks": [], "failures": []}


def check(name, ok, detail=""):
    EVID["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
    if not ok:
        EVID["failures"].append(name)
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail else ""), flush=True)


def start_api():
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1",
                          "--port", str(PORT)], cwd=REPO, env=ENV, stdout=open(WORK / "api.log", "ab"),
                         stderr=subprocess.STDOUT)
    for _ in range(120):
        try:
            if requests.get(f"{API}/health", timeout=2).status_code == 200:
                return p
        except requests.RequestException:
            pass
        if p.poll() is not None:
            raise SystemExit("API exited at startup; see api.log")
        time.sleep(0.5)
    raise SystemExit("API did not become ready")


def stop(p):
    p.terminate()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()


def counts():
    c = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    q = lambda s: c.execute(s).fetchone()[0]
    out = {t: q(f"select count(*) from {t}") for t in (
        "comments", "sentiment_predictions", "stance_predictions", "concern_groups", "group_memberships",
        "representative_comments", "summaries", "evidence_references", "model_versions", "policy_sections")}
    out["dup_sentiment"] = q("select count(*) from (select comment_id, model_version_id from sentiment_predictions "
                             "group by 1,2 having count(*)>1)")
    out["dup_stance"] = q("select count(*) from (select comment_id, model_version_id from stance_predictions "
                          "group by 1,2 having count(*)>1)")
    out["evidence_outside_group"] = q(
        "select count(*) from evidence_references e join summaries s on s.id=e.summary_id "
        "where not exists (select 1 from group_memberships m where m.group_id=s.group_id and m.comment_id=e.comment_id)")
    out["fk_violations"] = len(c.execute("pragma foreign_key_check").fetchall())
    out["integrity"] = c.execute("pragma integrity_check").fetchone()[0]
    c.close()
    return out


def analyze(tag):
    t = time.time()
    r = subprocess.run([sys.executable, "-m", "ml.pipeline.analyze_policy", "--policy-id", str(PID)], cwd=REPO,
                       env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [l for l in (r.stdout + r.stderr).splitlines() if l.startswith("[policy") or "Error" in l or "SKIPPED" in l]
    EVID[f"analysis_{tag}"] = {"returncode": r.returncode, "seconds": round(time.time() - t, 1), "log": lines}
    for l in lines:
        print("   ", l)
    return r.returncode


POLICY_TXT = """Riverbend Draft Community Allotments Policy (fictional)

1. Purpose
This draft policy sets out how the fictional Riverbend council will allocate community allotment plots, manage waiting lists and support new growers.

2. Allocation of plots
Plots will be allocated in order of the waiting list. Residents of Riverbend get priority. Half plots will be offered to new growers in their first year.

3. Fees and concessions
The annual rent for a full plot will rise to 120 credits. Concessions of fifty percent apply to pensioners, students and people receiving support payments.

4. Water and shared facilities
The council will install rainwater harvesting tanks on every site and close the mains water standpipes during summer drought orders.

5. Inspections and tenancy
Plots will be inspected twice a year. Tenants whose plots are uncultivated after two inspections will receive a notice to quit.
"""

COMMENTS = [
    "I strongly support offering half plots to new growers, it makes starting much less daunting.",
    "Raising the rent to 120 credits is far too steep for most families on the waiting list.",
    "The fifty percent concession for pensioners and students is fair and should stay.",
    "Rainwater tanks are a great idea but closing standpipes in summer will kill seedlings.",
    "Two inspections a year then a notice to quit is harsh for people who fall ill.",
    "Priority for Riverbend residents is right; outsiders take plots and rarely tend them.",
    "Please publish the waiting list position online so people know how long they will wait.",
    "My bus to work is always late, the timetable needs fixing.",
]


try:
    stop_list = []
    # ---- 1. start backend ----
    api = start_api(); stop_list.append(api)
    check("api health", requests.get(f"{API}/health").json() == {"status": "ok"})
    check("swagger /docs", requests.get(f"{API}/docs").status_code == 200)

    # ---- 2. create policy ----
    r = requests.post(f"{API}/policies", json={"title": "Riverbend Draft Community Allotments Policy (fictional)",
                                                "description": "Synthetic E2E acceptance policy", "jurisdiction": "Fictional"})
    check("create policy 201", r.status_code == 201, r.status_code)
    PID = r.json()["id"]
    check("get policy", requests.get(f"{API}/policies/{PID}").json()["id"] == PID)
    check("get missing policy 404", requests.get(f"{API}/policies/999999").status_code == 404)
    check("create policy invalid 422", requests.post(f"{API}/policies", json={}).status_code == 422)

    # ---- 3/4. upload documents, sections ----
    r = requests.post(f"{API}/policies/{PID}/documents", files={"file": ("riverbend.txt", POLICY_TXT.encode(), "text/plain")})
    check("upload txt 201", r.status_code == 201, json.dumps(r.json())[:200])
    secs = requests.get(f"{API}/policies/{PID}/sections", params={"page_size": 50}).json()
    check("sections identified (>=5)", secs["total"] >= 5, f"total={secs['total']}")
    sec_id = secs["items"][1]["id"]
    check("get one section", requests.get(f"{API}/policies/{PID}/sections/{sec_id}").status_code == 200)
    html = "<html><body><h1>Annex</h1><p>Section 6 Appeals: tenants may appeal a notice within 28 days.</p></body></html>"
    r = requests.post(f"{API}/policies/{PID}/documents", files={"file": ("annex.html", html.encode(), "text/html")})
    check("upload html 201", r.status_code == 201, r.status_code)
    r = requests.post(f"{API}/policies/{PID}/documents", files={"file": ("x.docx", b"PK\x03\x04junk", "application/octet-stream")})
    check("upload unsupported .docx rejected 4xx", 400 <= r.status_code < 500, f"{r.status_code} {r.text[:120]}")
    r = requests.post(f"{API}/policies/{PID}/documents", files={"file": ("empty.txt", b"", "text/plain")})
    check("upload empty file handled (no 500)", r.status_code < 500, f"{r.status_code} {r.text[:160]}")
    r = requests.post(f"{API}/policies/{PID}/documents", files={"file": ("bad.pdf", b"%PDF-1.4 not really", "application/pdf")})
    check("upload corrupt pdf handled (no 500)", r.status_code < 500, f"{r.status_code} {r.text[:160]}")
    # restore the real policy text as the latest version (used for off-topic detection)
    requests.post(f"{API}/policies/{PID}/documents", files={"file": ("riverbend.txt", POLICY_TXT.encode(), "text/plain")})

    # ---- 5. individual comments ----
    ids = []
    for i, t in enumerate(COMMENTS):
        r = requests.post(f"{API}/policies/{PID}/comments", json={"original_text": t, "language": "en",
                          "source_dataset": "e2e_synthetic", "source_record_id": f"e2e-{i}"})
        ids.append(r.json().get("id")); check(f"submit comment {i} 201", r.status_code == 201, r.status_code)
    r = requests.post(f"{API}/policies/{PID}/comments", json={"original_text": "  " + COMMENTS[0].upper() + "  ",
                      "language": "en", "source_dataset": "e2e_synthetic", "source_record_id": "e2e-dup"})
    EVID["duplicate_submit"] = {"status": r.status_code, "same_id": r.json().get("id") == ids[0],
                                "multiplicity": r.json().get("multiplicity")}
    check("near-duplicate submission merged into existing comment", r.json().get("id") == ids[0], EVID["duplicate_submit"])
    for name, body in {"blank text": {"original_text": "   ", "source_dataset": "x", "source_record_id": "y"},
                       "missing source": {"original_text": "hello"},
                       "text too long": {"original_text": "a" * 20001, "source_dataset": "x", "source_record_id": "z"}}.items():
        r = requests.post(f"{API}/policies/{PID}/comments", json=body)
        check(f"reject {name} 422", r.status_code == 422, r.status_code)
    check("comment to missing policy 404", requests.post(f"{API}/policies/999999/comments", json={
        "original_text": "x", "source_dataset": "x", "source_record_id": "x"}).status_code == 404)
    check("malformed JSON 422", requests.post(f"{API}/policies/{PID}/comments", data="{not json",
                                              headers={"content-type": "application/json"}).status_code == 422)
    check("get comment", requests.get(f"{API}/comments/{ids[1]}").status_code == 200)
    r = requests.post(f"{API}/comments/{ids[7]}/validate")
    check("validate comment", r.status_code == 200, json.dumps(r.json())[:160])

    # ---- 6/7. bulk import ----
    demo_csv = (REPO / "data/sample/demo_policy_comments.csv").read_bytes()
    r = requests.post(f"{API}/policies/{PID}/comments/bulk-import", files={"file": ("demo.csv", demo_csv, "text/csv")})
    b1 = r.json(); check("bulk import 201", r.status_code == 201, {k: b1.get(k) for k in ("created_count", "incremented_count", "error_count", "total_rows")})
    r = requests.post(f"{API}/policies/{PID}/comments/bulk-import", files={"file": ("demo.csv", demo_csv, "text/csv")})
    b2 = r.json(); EVID["bulk_reimport"] = {k: b2.get(k) for k in ("created_count", "incremented_count", "skipped_count", "error_count")}
    check("bulk re-import creates no new comments", b2.get("created_count") == 0, EVID["bulk_reimport"])
    bad = b"text,foo\nhello,1\n"
    r = requests.post(f"{API}/policies/{PID}/comments/bulk-import", files={"file": ("bad.csv", bad, "text/csv")})
    check("bulk CSV missing columns rejected 422", r.status_code == 422, f"{r.status_code} {r.text[:160]}")
    r = requests.post(f"{API}/policies/{PID}/comments/bulk-import", files={"file": ("bin.csv", b"\xff\xfe\x00\x00garbage", "text/csv")})
    check("bulk binary/non-CSV file rejected 422", r.status_code == 422, f"{r.status_code} {r.text[:160]}")
    r = requests.post(f"{API}/policies/{PID}/comments/bulk-import", files={"file": ("empty.csv", b"", "text/csv")})
    check("bulk empty file handled (no 500)", r.status_code < 500, f"{r.status_code} {r.text[:160]}")
    mixed = io.StringIO(); w = csv.writer(mixed); w.writerow(["source_record_id", "source_dataset", "language", "original_text"])
    w.writerow(["m1", "e2e_synthetic", "en", "Allotment sheds should be allowed on half plots."]); w.writerow(["m2", "e2e_synthetic", "en", ""])
    r = requests.post(f"{API}/policies/{PID}/comments/bulk-import", files={"file": ("mixed.csv", mixed.getvalue().encode(), "text/csv")})
    check("bulk partial: valid row kept, blank row reported", r.status_code == 201 and r.json().get("created_count") == 1 and r.json().get("error_count") == 1,
          {k: r.json().get(k) for k in ("created_count", "error_count")})
    check("import runs audited", requests.get(f"{API}/policies/{PID}/import-runs").json()["total"] >= 2)
    pre = requests.get(f"{API}/policies/{PID}/review/overview").json()
    EVID["before_analysis_overview"] = {k: pre.get(k) for k in ("total_comments", "total_submissions")}
    check("overview before analysis works (empty states)", "total_comments" in pre)

    # ---- 8-12. analysis with real cached models ----
    rc = analyze("first"); check("analysis run 1 exit 0", rc == 0)
    c1 = counts(); EVID["counts_after_run1"] = c1
    n = c1["comments"]
    check("sentiment for every comment", c1["sentiment_predictions"] == n, f"{c1['sentiment_predictions']}/{n}")
    check("stance for every comment", c1["stance_predictions"] == n, f"{c1['stance_predictions']}/{n}")
    check("clusters + summaries created", c1["concern_groups"] > 1 and c1["summaries"] > 0)
    check("every comment in exactly one group", c1["group_memberships"] == n, f"{c1['group_memberships']}/{n}")
    check("evidence comments belong to the summarised group", c1["evidence_outside_group"] == 0)
    check("db integrity + FKs", c1["integrity"] == "ok" and c1["fk_violations"] == 0)

    groups = requests.get(f"{API}/policies/{PID}/concern-groups", params={"page_size": 100}).json()
    check("concern-groups endpoint", groups["total"] == c1["concern_groups"], groups["total"])
    g = next(x for x in groups["items"] if not x["is_noise"] and not x.get("is_off_topic"))
    s = requests.get(f"{API}/concern-groups/{g['id']}/summary")
    sj = s.json(); sj = sj[0] if isinstance(sj, list) and sj else sj
    ev = sj.get("evidence") or sj.get("evidence_references") or sj.get("evidence_comment_ids") or []
    EVID["summary_shape"] = {"type": type(s.json()).__name__, "keys": sorted(sj.keys()), "n_evidence": len(ev)}
    check("group summary with evidence", s.status_code == 200 and len(ev) > 0, EVID["summary_shape"])
    check("group detail", requests.get(f"{API}/concern-groups/{g['id']}").status_code == 200)
    check("comment stance history", len(requests.get(f"{API}/comments/{ids[1]}/stance").json()) >= 1)

    # ---- 13-15. dashboard-facing endpoints, search, filters, detail ----
    ov = requests.get(f"{API}/policies/{PID}/review/overview").json()
    EVID["overview"] = {k: ov.get(k) for k in ("total_comments", "total_submissions", "stance", "sentiment")}
    check("overview totals match DB", ov["total_comments"] == n, ov["total_comments"])
    cl = requests.get(f"{API}/policies/{PID}/review/clusters").json()
    EVID["clusters"] = {"available": cl.get("available"), "model": (cl.get("clustering_model") or {}).get("name"),
                        "n": len(cl.get("clusters", [])), "off_topic": [c["size"] for c in cl.get("clusters", []) if c.get("is_off_topic")]}
    check("review clusters available", cl.get("available") is True, EVID["clusters"])
    terms = requests.get(f"{API}/policies/{PID}/review/terms", params={"top_n": 20}).json()
    check("term cloud terms", len(terms["terms"]) > 0)
    q = requests.get(f"{API}/policies/{PID}/review/comments", params={"q": "plots"}).json()
    check("search q=plots returns matches", q["total"] > 0, q["total"])
    tot = 0
    for lab in ("Support", "Oppose", "Neutral", "Unclear"):
        tot += requests.get(f"{API}/policies/{PID}/review/comments", params={"stance": lab}).json()["total"]
    check("stance filters partition comments", tot == n, f"{tot}/{n}")
    st_tot = sum(requests.get(f"{API}/policies/{PID}/review/comments", params={"sentiment": lab}).json()["total"]
                 for lab in ("Positive", "Neutral", "Negative"))
    check("sentiment filters partition comments", st_tot == n, f"{st_tot}/{n}")
    gq = requests.get(f"{API}/policies/{PID}/review/comments", params={"group_id": g["id"]}).json()
    check("group filter == group size", gq["total"] == g["size"], f"{gq['total']} vs {g['size']}")
    p1 = requests.get(f"{API}/policies/{PID}/review/comments", params={"page": 1, "page_size": 10}).json()
    p2 = requests.get(f"{API}/policies/{PID}/review/comments", params={"page": 2, "page_size": 10}).json()
    check("pagination disjoint pages", not ({x["id"] for x in p1["items"]} & {x["id"] for x in p2["items"]}) and p1["total_pages"] >= 2)
    check("bad filter value 422", requests.get(f"{API}/policies/{PID}/review/comments", params={"stance": "Bogus"}).status_code == 422)
    check("page_size over max 422", requests.get(f"{API}/policies/{PID}/review/comments", params={"page_size": 999}).status_code == 422)
    d = requests.get(f"{API}/review/comments/{ids[1]}").json()
    EVID["detail_keys"] = sorted(d.keys())
    EVID["detail_sample"] = {"n_stance_history": len(d.get("stance_history") or []), "n_sentiment_history": len(d.get("sentiment_history") or []),
                             "resolved_stance": d.get("resolved_stance"), "group": bool(d.get("group")), "provisional_note": bool(d.get("provisional_stance_note"))}
    check("comment detail has stance + sentiment history and group", len(d.get("stance_history") or []) >= 1 and len(d.get("sentiment_history") or []) >= 1 and d.get("group"), EVID["detail_sample"])
    check("missing comment detail 404", requests.get(f"{API}/review/comments/999999").status_code == 404)
    rt = requests.get(f"{API}/policies/{PID}/retrieve", params={"query": "water tanks", "top_k": 3})
    check("retrieval", rt.status_code == 200, rt.status_code)

    # ---- 16/17. analytics, report, export ----
    an = requests.get(f"{API}/policies/{PID}/analytics"); check("policy analytics", an.status_code == 200)
    check("global analytics", requests.get(f"{API}/analytics/summary").status_code == 200)
    rp = requests.get(f"{API}/policies/{PID}/report"); check("report", rp.status_code == 200 and rp.json()["total_comments"] == n)
    ex = requests.get(f"{API}/policies/{PID}/comments/export")
    rows = list(csv.DictReader(io.StringIO(ex.text)))
    check("CSV export has every comment", ex.status_code == 200 and len(rows) == n, f"{len(rows)}/{n}")
    EVID["export_columns"] = list(rows[0].keys()) if rows else []

    # ---- 20. repeat analysis: idempotency ----
    rc = analyze("second"); c2 = counts(); EVID["counts_after_run2"] = c2
    check("analysis run 2 exit 0", rc == 0)
    check("repeat analysis adds no predictions/groups", all(c2[k] == c1[k] for k in c1), {k: (c1[k], c2[k]) for k in c1 if c1[k] != c2[k]})
    check("no duplicate predictions", c2["dup_sentiment"] == 0 and c2["dup_stance"] == 0)

    # ---- 18/19. restart and persistence ----
    ov_before = requests.get(f"{API}/policies/{PID}/review/overview").json()
    stop(api); stop_list.remove(api)
    api = start_api(); stop_list.append(api)
    ov_after = requests.get(f"{API}/policies/{PID}/review/overview").json()
    check("restart preserves overview exactly", ov_before == ov_after)
    check("restart preserves clusters", requests.get(f"{API}/policies/{PID}/review/clusters").json()["clusters"] == cl["clusters"])
    # ---- incremental: a new comment after analysis ----
    r = requests.post(f"{API}/policies/{PID}/comments", json={"original_text": "Composting bays on every site would cut green waste a lot.",
                      "language": "en", "source_dataset": "e2e_synthetic", "source_record_id": "e2e-late"})
    check("late comment 201", r.status_code == 201)
    rc = analyze("incremental"); c3 = counts(); EVID["counts_after_incremental"] = c3
    check("incremental: exactly one new sentiment + stance", c3["sentiment_predictions"] == c2["sentiment_predictions"] + 1
          and c3["stance_predictions"] == c2["stance_predictions"] + 1, (c3["sentiment_predictions"], c3["stance_predictions"]))
    cl3 = requests.get(f"{API}/policies/{PID}/review/clusters").json()
    shown = sum(c["size"] for c in cl3["clusters"])
    check("re-clustered: latest run covers every comment once", shown == c3["comments"], f"{shown}/{c3['comments']}")
    check("overview after incremental", requests.get(f"{API}/policies/{PID}/review/overview").json()["total_comments"] == c3["comments"])
    EVID["policy_id"] = PID
finally:
    for p in stop_list:
        stop(p)
    (WORK / "evidence.json").write_text(json.dumps(EVID, indent=2, default=str), encoding="utf-8")
    print(f"\n{len(EVID['checks']) - len(EVID['failures'])}/{len(EVID['checks'])} checks passed; failures: {EVID['failures']}")
sys.exit(1 if EVID["failures"] or not EVID["checks"] else 0)
