"""Drive the real Streamlit dashboard script with streamlit.testing.AppTest against a live API.

    python scripts/verification/dashboard_apptest.py <scenario> <api_url> [policy_id]
scenarios: analysed | api_down | empty | unanalysed
Prints PASS/FAIL lines; exits 1 on any failure.
"""
from __future__ import annotations

import os
import sys

import requests

SCEN, API = sys.argv[1], sys.argv[2]
os.environ["POLICYLENS_API_URL"] = API
from streamlit.testing.v1 import AppTest  # noqa: E402

from pathlib import Path
APP = str(Path(__file__).resolve().parents[2] / "frontend" / "dashboard" / "app.py")
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + f"[{SCEN}] {name}" + (f" -- {detail}" if detail != "" else ""), flush=True)
    if not ok:
        fails.append(name)


def texts(at, kind):
    return [e.value for e in getattr(at, kind)]


def run(at):
    at.run()
    check("no exception", not at.exception, [str(e.value)[:300] for e in at.exception])
    return at


at = AppTest.from_file(APP, default_timeout=120)

if SCEN == "api_down":
    run(at)
    check("shows API-unreachable error", any("not reachable" in t for t in texts(at, "error")), texts(at, "error"))

elif SCEN == "empty":
    run(at)
    check("shows no-policies info", any("No policies" in t for t in texts(at, "info")), texts(at, "info"))

elif SCEN == "unanalysed":
    pid = int(sys.argv[3])
    run(at)
    at.sidebar.selectbox[0].set_value(pid).run()
    check("policy switched", at.title[0].value == "Unanalysed fictional policy", at.title[0].value)
    info = " | ".join(texts(at, "info"))
    check("stance empty state", "No stance labels" in info, info[:300])
    check("sentiment empty state", "No sentiment scores" in info, info[:300])
    check("clusters empty state", "No clusters yet" in info, info[:300])
    ov = requests.get(f"{API}/policies/{pid}/review/overview").json()
    check("metric distinct comments == API", at.metric[0].value == str(ov["total_comments"]), (at.metric[0].value, ov["total_comments"]))

elif SCEN == "analysed":
    pid = int(sys.argv[3])
    run(at)
    ov = requests.get(f"{API}/policies/{pid}/review/overview").json()
    cl = requests.get(f"{API}/policies/{pid}/review/clusters").json()
    m = {x.label: x.value for x in at.metric}
    check("KPI distinct comments == API", m.get("Distinct comments") == str(ov["total_comments"]), m)
    check("KPI submissions == API", m.get("Total submissions") == str(ov["total_submissions"]))
    check("KPI clusters == API", m.get("Concern clusters") == str(ov["clusters"]["count"]))
    check("KPI human labels == API", m.get("Human stance labels") == str(ov["stance"]["human_labelled_count"]))
    check("provisional-stance warning shown", any("provisional" in w.lower() for w in texts(at, "warning")))
    tabs = [t.label for t in at.tabs]
    check("four tabs", len(tabs) == 4 and tabs[1] == f"Clusters ({ov['clusters']['count']})", tabs)
    exps = [e.label for e in at.expander]
    n_cluster_exp = sum(1 for e in exps if e.startswith(("Cluster #", "Unassigned", "Off-topic")))
    check("one expander per cluster", n_cluster_exp == len(cl["clusters"]), (n_cluster_exp, len(cl["clusters"])))
    md = " ".join(texts(at, "markdown"))
    first = next(c for c in cl["clusters"] if c["summary"])
    check("cluster summary text rendered from API", first["summary"]["text"][:60] in md)
    check("total matching comments shown", f"**{ov['total_comments']}** matching" in md)
    check("word cloud rendered", any("comment(s)" in c for c in texts(at, "caption")))
    check("search results table", len(at.dataframe) >= 1)

    # filter: stance
    at.sidebar.selectbox(key="f_stance").select("Oppose").run()
    n = requests.get(f"{API}/policies/{pid}/review/comments", params={"stance": "Oppose"}).json()["total"]
    check("stance filter count matches API", f"**{n}** matching" in " ".join(texts(at, "markdown")), n)
    # filter: sentiment + text
    at.sidebar.selectbox(key="f_stance").select(None)
    at.sidebar.selectbox(key="f_sentiment").select("Negative")
    at.sidebar.text_input(key="f_query").input("plots").run()
    n = requests.get(f"{API}/policies/{pid}/review/comments", params={"sentiment": "Negative", "q": "plots"}).json()["total"]
    md = " ".join(texts(at, "markdown"))
    check("sentiment+search filter count matches API", f"**{n}** matching" in md or (n == 0 and any("No comments match" in t for t in texts(at, "info"))), n)
    # clear filters
    at.sidebar.button[0].click().run()
    check("clear filters resets", f"**{ov['total_comments']}** matching" in " ".join(texts(at, "markdown")))
    # cluster drill-down button -> group filter
    gid = first["id"]
    at.button(key=f"all-{gid}").click().run()
    check("'Show all' sets cluster filter", at.session_state["f_group"] == gid, at.session_state["f_group"])
    check("jump notice shown", any(f"cluster #{gid}" in t for t in texts(at, "info")), texts(at, "info"))
    check("group-filtered count == cluster size", f"**{first['size']}** matching" in " ".join(texts(at, "markdown")))
    at.sidebar.button[0].click().run()
    # pagination
    nxt = next(b for b in at.button if b.label == "Next →")
    nxt.click().run()
    check("pagination next -> page 2", at.session_state["page"] == 2 and any("Page 2 of" in t for t in texts(at, "markdown")))
    # open comment by id
    cid = requests.get(f"{API}/policies/{pid}/review/comments", params={"page_size": 1}).json()["items"][0]["id"]
    at.number_input[0].set_value(cid).run()
    det = requests.get(f"{API}/review/comments/{cid}").json()
    md = " ".join(texts(at, "markdown"))
    check("comment detail opened", f"Comment #{cid}" in md)
    check("detail metrics", {"Stance", "Sentiment (tone)", "Cluster"} <= {x.label for x in at.metric})
    exps = [e.label for e in at.expander]
    check("stance + sentiment history expanders", any(e.startswith("Stance history") for e in exps)
          and any(e.startswith("Sentiment history") for e in exps), exps[-4:])
    check("evidence/summary expander for the comment's cluster", any(e.startswith(f"Cluster #{det['group']['id']} summary") for e in exps))
    # refresh
    next(b for b in at.sidebar.button if b.label == "Refresh data").click().run()
    check("refresh reruns cleanly", not at.exception)
    # missing comment id -> error, not crash
    at.number_input[0].set_value(9_999_999).run()
    check("missing comment id shows an error", any("404" in t for t in texts(at, "error")), texts(at, "error"))

print(f"[{SCEN}] {'OK' if not fails else 'FAILED: ' + ', '.join(fails)}")
sys.exit(1 if fails else 0)
