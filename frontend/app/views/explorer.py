"""Comment explorer: search, filter and page through the consultation's comments and open any comment's
full analysis, prediction history and source. Text shown is the PII-redacted display text."""
from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st

from frontend.app import nav, state, ui
from frontend.dashboard.charts import SENTIMENT_ORDER, STANCE_FILTER_NAMES, STANCE_ORDER, stance_badge

PAGE_SIZE = 25
KEYS = ("x_fx_query", "x_fx_stance", "x_fx_source", "x_fx_sent", "x_fx_group", "x_fx_lang")


def explore_group(group_id: int) -> None:
    """Open the Feedback page filtered to one concern group."""
    for k in KEYS:
        st.session_state.pop(k, None)
    st.session_state["x_fx_group"] = group_id
    st.session_state["x_fx_page"] = 1
    st.switch_page(nav.PAGES["feedback"])


def _clear() -> None:
    for k in KEYS:
        st.session_state.pop(k, None)
    st.session_state["x_fx_page"] = 1


def page() -> None:
    api = state.client()
    pid = state.selected_pid()
    ui.header("Feedback", "Search and read every comment with its analysis and source.", eyebrow="Analytics")
    if pid is None:
        ui.empty("Create or select a consultation first.")
        return
    ov = state.call(api.overview, pid)
    clusters = state.call(api.clusters, pid, quiet=True) or {"clusters": []}
    if not ov:
        return
    if ov["total_comments"] == 0:
        ui.empty("This consultation has no comments yet.")
        return
    groups = {g["id"]: g for g in clusters["clusters"]}
    if st.session_state.get("x_fx_group") not in (None, *groups):
        st.session_state["x_fx_group"] = None

    with st.container(border=True):
        r1 = st.columns([0.4, 0.2, 0.2, 0.2])
        r1[0].text_input("Search text", key="x_fx_query", placeholder="all words must appear, e.g. fee small")
        r1[1].selectbox("Stance", [None, *STANCE_ORDER, "needs_review", "excluded", "pending"], key="x_fx_stance",
                        format_func=lambda v: "Any" if v is None else STANCE_FILTER_NAMES.get(v, v))
        r1[2].selectbox("Stance source", [None, "true", "false"], key="x_fx_source",
                        format_func=lambda v: {None: "Any", "true": "Model (provisional)", "false": "Human"}[v])
        r1[3].selectbox("Sentiment", [None, *SENTIMENT_ORDER, "pending"], key="x_fx_sent",
                        format_func=lambda v: "Any" if v is None else v)
        r2 = st.columns([0.4, 0.2, 0.2, 0.2], vertical_alignment="bottom")
        r2[0].selectbox("Concern group", [None, *groups], key="x_fx_group",
                        format_func=lambda g: "Any" if g is None else f"#{g} · {(groups[g]['label'] or 'no distinctive terms')[:50]} ({groups[g]['size']})")
        r2[1].selectbox("Language", [None, *ov.get("languages", {})], key="x_fx_lang",
                        format_func=lambda v: "Any" if v is None else v)
        r2[3].button("Clear filters", on_click=_clear, width="stretch")
    filters = {"q": st.session_state.get("x_fx_query") or None, "stance": st.session_state.get("x_fx_stance"),
               "provisional": st.session_state.get("x_fx_source"), "sentiment": st.session_state.get("x_fx_sent"),
               "group_id": st.session_state.get("x_fx_group"), "language": st.session_state.get("x_fx_lang")}
    sig = repr(sorted(filters.items(), key=lambda x: x[0]))
    if st.session_state.get("x_fx_sig") != sig:
        st.session_state["x_fx_sig"], st.session_state["x_fx_page"] = sig, 1
    pg = int(st.session_state.get("x_fx_page", 1))
    body = state.call(api.comments, pid, page=pg, page_size=PAGE_SIZE, **filters)
    if not body:
        return
    if pg > body["total_pages"]:
        st.session_state["x_fx_page"] = pg = 1
        body = state.call(api.comments, pid, page=1, page_size=PAGE_SIZE, **filters)
    st.markdown(f"**{body['total']:,}** matching comment(s) of {ov['total_comments']:,}. Select a row to open it.")
    if not body["items"]:
        ui.empty("No comments match these filters.")
        return
    df = pd.DataFrame(body["items"])
    df["Stance"] = [stance_badge(s, p) for s, p in zip(df["stance"], df["stance_provisional"])]
    df["Group"] = df["group_id"].map(lambda g: f"#{int(g)}" if pd.notna(g) else "—")
    event = st.dataframe(
        df, hide_index=True, on_select="rerun", selection_mode="single-row", key=f"x_fx_table_{pid}_{pg}",
        column_order=["id", "snippet", "Stance", "sentiment", "sentiment_score", "Group", "language", "multiplicity",
                      "source_dataset", "pii_flagged"],
        column_config={
            "id": st.column_config.NumberColumn("ID", width="small"),
            "snippet": st.column_config.TextColumn("Comment", width="large"),
            "sentiment": st.column_config.TextColumn("Sentiment"),
            "sentiment_score": st.column_config.NumberColumn("Tone conf.", format="%.2f"),
            "language": st.column_config.TextColumn("Lang.", width="small"),
            "multiplicity": st.column_config.NumberColumn("Copies", width="small", help="Identical submissions"),
            "source_dataset": st.column_config.TextColumn("Source"),
            "pii_flagged": st.column_config.CheckboxColumn("PII", width="small", help="Contact details were masked"),
        }, width="stretch",
    )
    p1, p2, p3 = st.columns([0.2, 0.6, 0.2], vertical_alignment="center")
    if p1.button("← Previous", disabled=pg <= 1, width="stretch"):
        st.session_state["x_fx_page"] = pg - 1
        st.rerun()
    p2.html(f"<div style='text-align:center' class='pl-muted'>Page {pg} of {body['total_pages']}</div>")
    if p3.button("Next →", disabled=pg >= body["total_pages"], width="stretch"):
        st.session_state["x_fx_page"] = pg + 1
        st.rerun()
    rows = event.selection.rows if event and event.selection else []
    if rows:
        st.divider()
        render_comment(int(df.iloc[rows[0]]["id"]))


def render_comment(comment_id: int) -> None:
    d = state.call(state.client().comment_detail, comment_id)
    if not d:
        return
    st.markdown(f"#### Comment #{d['id']}")
    if d["text_is_redacted"]:
        st.caption("Contact details were masked by the PII check. A clean check does not mean a comment is anonymous.")
    st.markdown(f"<div class='pl-quote'>{escape(d['text'])}</div>", unsafe_allow_html=True)
    rs = d["resolved_stance"]
    sent = d["sentiment_history"][-1] if d["sentiment_history"] else None
    c = st.columns(3)
    c[0].metric("Stance", ("Needs review" if (rs or {}).get("needs_review") else
                           stance_badge((rs or {}).get("label") or (rs or {}).get("exclusion_code"),
                                        (rs or {}).get("provisional"))) if rs else "Pending (not analysed)")
    c[1].metric("Sentiment (tone)", f"{sent['label']} · {sent['score']:.2f}" if sent else "Not scored")
    g = d["group"]
    c[2].metric("Concern group", ("Off-topic" if g["is_off_topic"] else "Unassigned" if g["is_noise"] else f"#{g['id']}")
                if g else "—")
    if rs and rs.get("needs_review"):
        st.caption(f":mag: The model asked for human review ({rs.get('review_reason')})"
                   + (f"; its tentative stance was {rs['label']}." if rs.get("label") else "; it gave no stance."))
    if rs and rs.get("label") == "Unclear":
        st.caption("Unclear is the historical four-class label; it is kept as recorded.")
    if d["provisional_stance_note"]:
        st.caption(":warning: " + d["provisional_stance_note"])
    src = d["source"] or {}
    meta = [("Source dataset", src.get("source_dataset")), ("Source record", src.get("source_record_id")),
            ("Channel", src.get("collection_channel")), ("Submitted", src.get("submitted_at")),
            ("Stored", ui.when(d["created_at"])), ("Language", d["language"]),
            ("Identical submissions", d["multiplicity"]), ("Validation", d["validation_status"]),
            ("Policy section(s)", "; ".join(f"{x['label'][:60]} ({x['submissions']})" for x in d.get("sections") or [])
             or "none chosen")]
    st.dataframe(pd.DataFrame([(k, "" if v is None else str(v)) for k, v in meta], columns=["Traceability", "Value"]),
                 hide_index=True, width="stretch")
    if g and g.get("summary_text"):
        with st.expander(f"Group #{g['id']} summary" + (f" — this comment is representative #{g['representative_rank']}"
                                                        if g.get("representative_rank") else "")):
            st.markdown(g["summary_text"])
    if d["stance_history"]:
        with st.expander(f"Stance history ({len(d['stance_history'])})"):
            st.dataframe(pd.DataFrame([{"When": ui.when(h["created_at"]), "Label": h["label"] or h["exclusion_code"],
                                        "Source": h["source"], "Provisional": h["provisional"],
                                        "By": h["annotator_or_model_ref"], "Review": h.get("review_reason") or "",
                                        "Notes": h["notes"]} for h in d["stance_history"]]),
                         hide_index=True)
    if d["sentiment_history"]:
        with st.expander(f"Sentiment history ({len(d['sentiment_history'])})"):
            st.dataframe(pd.DataFrame([{"When": ui.when(h["created_at"]), "Label": h["label"], "Score": h["score"],
                                        "Model": h["model_name"], "Version": h["model_version"]}
                                       for h in d["sentiment_history"]]), hide_index=True)


@st.dialog("Comment", width="large")
def open_comment(comment_id: int) -> None:
    render_comment(comment_id)
