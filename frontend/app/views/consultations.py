"""Consultation management: browse and search, create, edit metadata, publish and close. Reviewers see
the same page read-only."""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Optional

import pandas as pd
import streamlit as st

from frontend.app import state, ui


def _iso(d: Optional[date], t: time) -> Optional[str]:
    return datetime.combine(d, t, tzinfo=timezone.utc).isoformat() if d else None


def _date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).date()


def page() -> None:
    api = state.client()
    ui.header("Consultations", "Create consultations, manage their lifecycle and choose which one to analyse.",
              eyebrow="Manage")
    if state.is_admin():
        tab_list, tab_new = st.tabs(["All consultations", "Create a consultation"])
        with tab_list:
            _browse(api)
        with tab_new:
            _create(api)
    else:
        _browse(api)
    pid = state.selected_pid()
    if pid is not None:
        st.divider()
        _selected(api, pid)


def _browse(api) -> None:
    f1, f2 = st.columns([0.6, 0.4])
    q = f1.text_input("Search title, description or jurisdiction", key="x_cons_q")
    status = f2.selectbox("Status", ["", "draft", "published", "closed"], key="x_cons_status",
                          format_func=lambda s: "Any status" if not s else s.capitalize())
    items = state.call(api.policies, q=q or None, status=status or None) or []
    if not items:
        ui.empty("No consultations match." if (q or status) else "No consultations yet.",
                 None if (q or status) or not state.is_admin() else "Create one in the next tab.")
        return
    df = pd.DataFrame([{"ID": p["id"], "Title": p["title"], "Status": p["status"].capitalize(),
                        "Jurisdiction": p.get("jurisdiction") or "", "Opens": ui.when(p.get("opens_at"), False),
                        "Closes": ui.when(p.get("closes_at"), False), "Created": ui.when(p["created_at"], False)}
                       for p in reversed(items)])
    event = st.dataframe(df, hide_index=True, on_select="rerun", selection_mode="single-row", key="x_cons_table",
                         width="stretch")
    rows = event.selection.rows if event and event.selection else []
    if rows:
        chosen = int(df.iloc[rows[0]]["ID"])
        if chosen != state.selected_pid():
            state.select_pid(chosen)
            st.rerun()
    st.caption("Select a row to make it the current consultation (also selectable in the sidebar).")


def _create(api) -> None:
    with st.form("create_consultation", clear_on_submit=True):
        title = st.text_input("Title *", max_chars=500)
        description = st.text_area("Description", max_chars=10000,
                                   help="Shown to citizens on the public portal. Explain what is being consulted on.")
        c1, c2 = st.columns(2)
        jurisdiction = c1.text_input("Jurisdiction / issuing body", max_chars=200)
        source = c2.text_input("Source (URL or reference)", max_chars=2000)
        d1, d2 = st.columns(2)
        opens = d1.date_input("Feedback opens (optional)", value=None, format="DD/MM/YYYY")
        closes = d2.date_input("Feedback closes (optional)", value=None, format="DD/MM/YYYY",
                               help="Feedback is accepted until 23:59 UTC on this day.")
        restricted = st.checkbox("Keep comment text out of downloads and reports (export-restricted data)")
        go = st.form_submit_button("Create as draft", type="primary")
    if go:
        if not title.strip():
            st.error("A title is required.")
            return
        res = state.call(api.create_consultation, title=title, description=description or None,
                         jurisdiction=jurisdiction or None, source_url=source or None,
                         opens_at=_iso(opens, time(0, 0)), closes_at=_iso(closes, time(23, 59, 59)),
                         text_export_restricted=restricted)
        if res:
            state.select_pid(res["id"])
            state.flash("success", f"Draft consultation #{res['id']} created. Next: upload its policy document "
                                   "(Documents), then publish it here.")
            st.rerun()


def _selected(api, pid: int) -> None:
    c = state.call(api.consultation, pid)
    if c is None:
        return
    st.subheader(f"#{c['id']} · {c['title']}")
    ui.show_badges(ui.badge(c["status"]), ui.kv("Distinct comments", c["comment_count"]),
                   ui.kv("Submissions", c["submission_count"]), ui.kv("Document versions", c["document_count"]),
                   ui.kv("Public feedback", "open" if c["accepting_feedback"] else c["feedback_status"]))
    if c["text_export_restricted"]:
        st.caption("Export-restricted: comment text is left out of every download and report.")

    if state.is_admin():
        a1, a2, _ = st.columns([0.22, 0.22, 0.56])
        if c["status"] == "draft":
            if a1.button("Publish", type="primary", icon=":material/public:", width="stretch",
                         help="Make it visible on the public portal; feedback opens within its dates."):
                res = state.call(api.publish, pid)
                if res:
                    msg = "Published. Citizens can now see it on the public portal."
                    if res.get("warnings"):
                        msg += " Note: " + " ".join(res["warnings"])
                    state.flash("success", msg)
                    st.rerun()
        if c["status"] == "published":
            confirm = a2.checkbox("Confirm closing", key=f"x_close_confirm_{pid}",
                                  help="Closing is final: a closed consultation cannot be reopened.")
            if a1.button("Close consultation", icon=":material/lock:", width="stretch", disabled=not confirm):
                if state.call(api.close, pid):
                    state.flash("success", "Closed. Public feedback is no longer accepted.")
                    st.rerun()
        _edit(api, c)
    with st.expander("Lifecycle rules"):
        st.markdown("**Draft** → **Published** → **Closed**. Drafts are never public. A published consultation "
                    "accepts feedback between its opening and closing dates. Closing is final, so the comment set "
                    "stays stable for reporting. Administrators can import historical datasets in any state.")


def _edit(api, c: dict) -> None:
    with st.expander("Edit details"):
        with st.form(f"edit_{c['id']}"):
            title = st.text_input("Title", value=c["title"], max_chars=500)
            description = st.text_area("Description", value=c.get("description") or "", max_chars=10000)
            e1, e2 = st.columns(2)
            jurisdiction = e1.text_input("Jurisdiction / issuing body", value=c.get("jurisdiction") or "")
            source = e2.text_input("Source (URL or reference)", value=c.get("source_url") or "")
            closed = c["status"] == "closed"
            d1, d2 = st.columns(2)
            opens = d1.date_input("Feedback opens", value=_date(c.get("opens_at")), format="DD/MM/YYYY", disabled=closed)
            closes = d2.date_input("Feedback closes", value=_date(c.get("closes_at")), format="DD/MM/YYYY", disabled=closed)
            restricted = st.checkbox("Export-restricted (no comment text in downloads and reports)",
                                     value=c["text_export_restricted"])
            go = st.form_submit_button("Save changes", type="primary")
        if go:
            changes = {"title": title, "description": description or None, "jurisdiction": jurisdiction or None,
                       "source_url": source or None, "text_export_restricted": restricted}
            if not closed:
                changes["opens_at"] = _iso(opens, time(0, 0))
                changes["closes_at"] = _iso(closes, time(23, 59, 59))
            if state.call(api.update_consultation, c["id"], **changes):
                state.flash("success", "Changes saved.")
                st.rerun()
