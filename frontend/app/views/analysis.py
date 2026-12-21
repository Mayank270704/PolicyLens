"""Analysis: run the real pipeline from the browser, follow its stages live, see past runs, what is
stale, and which models this installation can use."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.app import state, ui


def page() -> None:
    api = state.client()
    pid = state.selected_pid()
    ui.header("Analysis", "Sentiment, provisional stance, concern groups and summaries, computed on this machine.",
              eyebrow="Manage")
    if pid is None:
        ui.empty("Create or select a consultation first.")
        return
    c = state.call(api.consultation, pid)
    if c is None:
        return
    st.caption(f"Consultation #{pid} · {c['title']}")
    _live(pid)
    _history(api, pid)
    _models(api)


@st.fragment(run_every=2.0)
def _live(pid: int) -> None:
    """Re-renders every 2 s, so a running job's stages update without reloading the page."""
    api = state.client()
    s = state.call(api.analysis_status, pid, quiet=True)
    if s is None:
        st.warning("Could not read the analysis status.")
        return
    f, active = s["freshness"], s["active_job"]
    was_active = st.session_state.get(f"x_active_job_{pid}")
    st.session_state[f"x_active_job_{pid}"] = active["id"] if active else None
    if was_active and not active:
        st.rerun()  # the run just finished: refresh the whole page (history, figures elsewhere)
    st.subheader("Current state")
    k = st.columns(4)
    n = f["comment_count"]
    k[0].metric("Comments", n, border=True)
    k[1].metric("With sentiment", f"{f['sentiment_scored']} ({ui.pct(f['sentiment_scored'], n)})", border=True)
    k[2].metric("With stance", f"{f['stance_predicted']} ({ui.pct(f['stance_predicted'], n)})", border=True)
    k[3].metric("In latest clustering", f"{f['clustered']} ({ui.pct(f['clustered'], n)})", border=True)
    if n == 0:
        st.info("This consultation has no comments yet. Collect feedback on the public portal or import a dataset.")
    elif f["never_analysed"]:
        st.warning("Not analysed yet.")
    elif f["stale"]:
        reasons = f.get("stale_reasons") or ["comments or the policy document changed after the last run."]
        st.warning("Results are out of date:\n\n" + "\n".join(f"- {r}" for r in reasons)
                   + "\n\nRun the analysis again; completed work is kept and only what is missing is computed.")
    else:
        st.success(f"Results are up to date (latest clustering {ui.when(f['clustering_run_at'])})."
                   if f["clustering_run_at"] else
                   "Results are up to date. There are too few comments to form concern groups (at least 6 are needed).")

    if active:
        _job_panel(active, live=True)
    elif state.is_admin():
        left, right = st.columns([0.3, 0.7], vertical_alignment="center")
        force = right.checkbox("Rebuild concern groups even if up to date", key=f"x_force_{pid}")
        if left.button("Run analysis", type="primary", icon=":material/play_arrow:", width="stretch", disabled=n == 0):
            res = state.call(api.start_analysis, pid, force)
            if res:
                st.rerun()  # a full rerun: valid whether or not this click arrived in a fragment rerun
        if not s["model_downloads_allowed"]:
            st.caption("Models are used from the local cache only (no downloads). A step whose model is not cached is "
                       "skipped and reported; nothing is substituted for it.")
    else:
        st.caption("Only administrators can start an analysis run.")
    if not active and s["last_finished_job"]:
        _job_panel(s["last_finished_job"], live=False)


def _job_panel(job: dict, live: bool) -> None:
    with st.container(border=True):
        head = f"Run #{job['id']}"
        ui.show_badges(f"<b>{head}</b>", ui.badge(job["status"]), ui.kv("Requested by", job["requested_by"]),
                       ui.kv("Started", ui.when(job.get("started_at"))),
                       ui.kv("Finished", ui.when(job.get("finished_at"))) if job.get("finished_at") else "")
        for stg in job["stages"]:
            cols = st.columns([0.28, 0.14, 0.58], vertical_alignment="center")
            cols[0].markdown(f"**{stg.get('title', stg['name'])}**")
            cols[1].html(ui.badge(stg["status"]))
            msg = stg.get("message") or ""
            if stg["status"] == "running" and stg.get("total"):
                cols[2].progress(min(1.0, (stg.get("done") or 0) / stg["total"]),
                                 text=f"{stg.get('done') or 0} of {stg['total']} comments")
            else:
                cols[2].caption(msg or ("in progress…" if stg["status"] == "running" else ""))
        if job.get("error"):
            st.error(job["error"])
        if live:
            st.caption("This panel updates every 2 seconds. You can leave this page; the run continues on the server.")


def _history(api, pid: int) -> None:
    jobs = state.call(api.analysis_jobs, pid) or []
    st.subheader("Run history")
    if not jobs:
        ui.empty("No analysis has been run for this consultation.")
        return
    rows = []
    for j in jobs:
        st_by = {s["name"]: s["status"] for s in j["stages"]}
        rows.append({"Run": j["id"], "Status": j["status"], "Requested": ui.when(j["created_at"]), "By": j["requested_by"],
                     "Comments": j.get("comment_count"), "Validation": st_by.get("validate"), "Sentiment": st_by.get("sentiment"),
                     "Stance": st_by.get("stance"), "Groups": st_by.get("clusters"),
                     "Finished": ui.when(j.get("finished_at"))})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _models(api) -> None:
    info = state.call(api.system_info, quiet=True)
    if not info:
        return
    with st.expander("Models used by this installation"):
        st.dataframe(pd.DataFrame([{"Component": m["component"], "Model": m["model"],
                                    "Available here": "yes" if m["available"] else "NO", "Kind": m["kind"],
                                    "If unavailable": m["if_unavailable"]} for m in info["models"]]),
                     hide_index=True, width="stretch")
        st.caption("Availability is checked in the local model cache without loading the models. Stance is always "
                   "labelled provisional: the stance models have not been validated against adjudicated human labels.")
