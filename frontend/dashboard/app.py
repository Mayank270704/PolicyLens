"""PolicyLens reviewer dashboard (Streamlit).

    streamlit run frontend/dashboard/app.py     # API must be running; see POLICYLENS_API_URL
    python scripts/run_demo.py                  # starts API + dashboard with demo data

Every figure comes from the FastAPI review endpoints (backend/app/routers/review.py).
Model stance output is labelled PROVISIONAL everywhere it appears.
"""
from __future__ import annotations

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from frontend.dashboard.api_client import ApiError, PolicyLensClient  # noqa: E402
from frontend.dashboard.term_cloud import term_cloud_html  # noqa: E402

STANCE_ORDER = ["Support", "Oppose", "Neutral", "Unclear"]
STANCE_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"]  # reference categorical slots 1-4 (validated)
# Deliberately different hues from stance, so tone is never read as stance.
SENTIMENT_ORDER = ["Positive", "Neutral", "Negative"]  # positive pole, midpoint, negative pole
# Colour follows the class, never its position; this order validated as adjacent pairs.
SENTIMENT_COLOR = {"Positive": "#6a4ce2", "Neutral": "#f2a600", "Negative": "#ee7fac"}
PAGE_SIZE = 25
FILTER_KEYS = ("f_query", "f_stance", "f_sentiment", "f_group", "f_provisional")

st.set_page_config(page_title="PolicyLens · Reviewer dashboard", page_icon="🔎", layout="wide")


# ---- data access (cached briefly; the API is the source of truth) -----------

@st.cache_resource
def get_client() -> PolicyLensClient:
    return PolicyLensClient()


@st.cache_data(ttl=30, show_spinner=False)
def fetch(method: str, *args, **kwargs):
    return getattr(get_client(), method)(*args, **kwargs)


def api(method: str, *args, **kwargs):
    try:
        return fetch(method, *args, **kwargs)
    except ApiError as e:
        st.error(str(e))
        st.stop()


# ---- small helpers ------------------------------------------------------------

def pct(n: int, total: int) -> str:
    return f"{(100 * n / total):.0f}%" if total else "–"


def stance_badge(label: str | None, provisional: bool | None) -> str:
    if not label:
        return "—"
    return f"{label} (provisional)" if provisional else label


def bar_chart(df: pd.DataFrame, category: str, order: list[str], colors: list[str], title: str,
              opacity_field: str | None = None) -> alt.Chart:
    """Horizontal bars, one per category, direct-labelled with count and share."""
    total = df["count"].sum()
    totals = df.groupby(category, as_index=False)["count"].sum()
    totals["label"] = totals["count"].map(lambda n: f"{n}  ({pct(n, total)})")
    y = alt.Y(f"{category}:N", sort=order, title=None, axis=alt.Axis(labelFontSize=13, ticks=False, domain=False))
    x = alt.X("count:Q", title="Comments", stack="zero",
              axis=alt.Axis(grid=True, gridOpacity=0.35, tickMinStep=1, domain=False),
              scale=alt.Scale(domainMax=float(totals["count"].max()) * 1.25 if len(totals) else 1))
    color = alt.Color(f"{category}:N", scale=alt.Scale(domain=order, range=colors), legend=None)
    enc = {"y": y, "x": x, "color": color,
           "tooltip": [alt.Tooltip(f"{category}:N"), alt.Tooltip("count:Q", title="comments")]}
    if opacity_field:
        enc["opacity"] = alt.Opacity(f"{opacity_field}:N", scale=alt.Scale(domain=["Human-labelled", "Provisional (model)"], range=[1.0, 0.45]),
                                     legend=alt.Legend(title=None, orient="top"))
        enc["tooltip"].append(alt.Tooltip(f"{opacity_field}:N", title="source"))
        enc["order"] = alt.Order(f"{opacity_field}:N")
    bars = alt.Chart(df).mark_bar(cornerRadiusEnd=4, stroke="white", strokeWidth=2).encode(**enc)
    text = alt.Chart(totals).mark_text(align="left", dx=6, fontSize=12, color="#444").encode(
        y=alt.Y(f"{category}:N", sort=order), x="count:Q", text="label:N"
    )
    # Step sizing: each category gets a fixed 44px band (bar ~ 60% of it) whatever the container does.
    return (bars + text).properties(title=title, height=alt.Step(44)).configure_scale(bandPaddingInner=0.4)


def active_filters() -> dict:
    s = st.session_state
    return {
        "q": s.get("f_query") or None,
        "stance": s.get("f_stance") or None,
        "sentiment": s.get("f_sentiment") or None,
        "group_id": s.get("f_group"),
        "provisional": {"Model (provisional) only": "true", "Human only": "false"}.get(s.get("f_provisional") or ""),
    }


def show_cluster_comments(group_id: int) -> None:
    for k in FILTER_KEYS:
        st.session_state[k] = None if k != "f_query" else ""
    st.session_state["f_group"] = group_id
    st.session_state["page"] = 1
    st.session_state["jump_notice"] = f"Showing comments in cluster #{group_id}. Open the Search & comments tab."


def clear_filters() -> None:
    for k in FILTER_KEYS:
        st.session_state[k] = None if k != "f_query" else ""
    st.session_state["page"] = 1


# ---- drill-down -----------------------------------------------------------------

def render_comment_detail(comment_id: int) -> None:
    d = api("comment_detail", comment_id)
    st.markdown(f"#### Comment #{d['id']}")
    if d["text_is_redacted"]:
        st.caption("Contact details were redacted by the PII heuristic. A clean scan does not mean a comment is anonymous.")
    st.markdown(f"> {d['text']}")

    rs = d["resolved_stance"]
    sent = d["sentiment_history"][-1] if d["sentiment_history"] else None
    c1, c2, c3 = st.columns(3)
    c1.metric("Stance", stance_badge((rs or {}).get("label") or (rs or {}).get("exclusion_code"), (rs or {}).get("provisional")) if rs else "Pending")
    c2.metric("Sentiment (tone)", f"{sent['label']} · {sent['score']:.2f}" if sent else "Not scored")
    c3.metric("Cluster", ("Off-topic" if d["group"].get("is_off_topic") else
                          f"#{d['group']['id']}" + (" (noise)" if d["group"]["is_noise"] else "")) if d["group"] else "—")
    if d["provisional_stance_note"]:
        st.warning(d["provisional_stance_note"], icon="⚠️")

    meta = [("Language", d["language"]), ("Identical submissions", d["multiplicity"]),
            ("Validation", d["validation_status"]), ("PII flagged", "yes" if d["pii_flagged"] else "no")]
    if d["source"]:
        meta += [("Source dataset", d["source"]["source_dataset"]), ("Source record", d["source"]["source_record_id"])]
    st.table(pd.DataFrame([(k, str(v)) for k, v in meta], columns=["Field", "Value"]).set_index("Field"))

    if d["group"] and d["group"]["summary_text"]:
        rank = d["group"]["representative_rank"]
        with st.expander(f"Cluster #{d['group']['id']} summary" + (f" — this comment is representative #{rank}" if rank else "")):
            st.markdown(d["group"]["summary_text"])
    if d["stance_history"]:
        with st.expander(f"Stance history ({len(d['stance_history'])})"):
            st.dataframe(pd.DataFrame([{
                "when": h["created_at"][:19].replace("T", " "), "label": h["label"] or h["exclusion_code"],
                "source": h["source"], "provisional": h["provisional"], "by": h["annotator_or_model_ref"],
                "notes": h["notes"],
            } for h in d["stance_history"]]), hide_index=True)
    if d["sentiment_history"]:
        with st.expander(f"Sentiment history ({len(d['sentiment_history'])})"):
            st.dataframe(pd.DataFrame(d["sentiment_history"]), hide_index=True)


@st.dialog("Comment detail", width="large")
def comment_dialog(comment_id: int) -> None:
    render_comment_detail(comment_id)


# ---- page -------------------------------------------------------------------------

client = get_client()
if not client.health():
    st.title("PolicyLens reviewer dashboard")
    st.error(f"The PolicyLens API is not reachable at `{client.base_url}`.")
    st.markdown("Start everything with `python scripts/run_demo.py`, or start the API with "
                "`uvicorn backend.app.main:app` and set `POLICYLENS_API_URL` if it runs elsewhere.")
    st.stop()

policies = api("policies")
if not policies:
    st.title("PolicyLens reviewer dashboard")
    st.info("No policies in the database yet. `python scripts/run_demo.py` loads a synthetic demo policy.")
    st.stop()

with st.sidebar:
    st.header("PolicyLens")
    policy = st.selectbox("Policy", policies, format_func=lambda p: f"#{p['id']} · {p['title']}")
    pid = policy["id"]
    if st.session_state.get("_pid") != pid:  # filters belong to one policy
        clear_filters()
        st.session_state["_pid"] = pid

    st.subheader("Filters")
    st.caption("Apply to the word cloud and the comment search.")
    st.text_input("Search text", key="f_query", placeholder="e.g. parking")
    st.selectbox("Stance", [None, *STANCE_ORDER, "excluded", "pending"], key="f_stance", placeholder="Any",
                 format_func=lambda v: "Any" if v is None else v)
    st.selectbox("Stance source", [None, "Model (provisional) only", "Human only"], key="f_provisional", placeholder="Any",
                 format_func=lambda v: "Any" if v is None else v)
    st.selectbox("Sentiment", [None, *SENTIMENT_ORDER, "pending"], key="f_sentiment", placeholder="Any",
                 format_func=lambda v: "Any" if v is None else v)
    clusters_body = api("clusters", pid)
    group_options = [None] + [c["id"] for c in clusters_body["clusters"]]
    group_labels = {c["id"]: f"#{c['id']} · {c['label']} ({c['size']})" for c in clusters_body["clusters"]}
    if st.session_state.get("f_group") not in group_options:
        st.session_state["f_group"] = None
    st.selectbox("Cluster", group_options, key="f_group", placeholder="Any", format_func=lambda v: "Any" if v is None else group_labels[v])
    st.button("Clear filters", on_click=clear_filters, width="stretch")
    if st.button("Refresh data", width="stretch"):
        fetch.clear()
        st.rerun()
    st.caption(f"API: `{client.base_url}`")

ov = api("overview", pid)
stance, sentiment, clusters = ov["stance"], ov["sentiment"], ov["clusters"]

st.title(policy["title"])
if policy.get("description"):
    st.caption(policy["description"])

k1, k2, k3, k4 = st.columns(4)
k1.metric("Distinct comments", ov["total_comments"], border=True)
k2.metric("Total submissions", ov["total_submissions"], border=True,
          help="Counts identical texts submitted more than once.")
k3.metric("Concern clusters", clusters["count"] if clusters["available"] else "—", border=True,
          help=(f"{clusters['noise_comment_count']} comment(s) fit no cluster; "
                f"{clusters.get('off_topic_comment_count', 0)} set aside as off-topic (low similarity to the policy text)."
                if clusters["available"] else None))
k4.metric("Human stance labels", stance["human_labelled_count"], border=True,
          help="Comments whose stance comes from a human annotator rather than the provisional model.")

if stance["provisional"]:
    st.warning(
        f"**Stance is provisional.** {stance['provisional_count']} of {ov['total_comments']} comments carry a stance "
        f"predicted by `{', '.join(stance['model_refs'])}`, which has not been validated against adjudicated human "
        "labels. Treat stance figures as a triage aid, not as findings.",
        icon="⚠️",
    )

if st.session_state.get("jump_notice"):
    st.info(st.session_state.pop("jump_notice"))

tab_overview, tab_clusters, tab_cloud, tab_search = st.tabs(
    ["Overview", f"Clusters ({clusters['count']})", "Word cloud", "Search & comments"]
)

# -- overview -----------------------------------------------------------------------
with tab_overview:
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Stance" + (" — provisional" if stance["provisional"] else ""))
        if not stance["available"]:
            st.info("No stance labels or predictions yet.")
        else:
            rows = []
            for lab in STANCE_ORDER:
                if stance["human_distribution"].get(lab):
                    rows.append({"stance": lab, "count": stance["human_distribution"][lab], "source": "Human-labelled"})
                if stance["provisional_distribution"].get(lab):
                    rows.append({"stance": lab, "count": stance["provisional_distribution"][lab], "source": "Provisional (model)"})
            df = pd.DataFrame(rows)
            title = "Comments by stance" + (" (provisional model output)" if stance["provisional"] else "")
            st.altair_chart(bar_chart(df, "stance", STANCE_ORDER, STANCE_COLORS, title, opacity_field="source"), width="stretch")
            st.caption(
                f"Not yet labelled: {stance['pending_count']}. Excluded: {sum(stance['exclusion_distribution'].values())}. "
                "Stance is the comment's position on the policy, which is not the same as its tone."
            )
            with st.expander("Table view"):
                table = pd.DataFrame({
                    "Human-labelled": [stance["human_distribution"].get(lab, 0) for lab in STANCE_ORDER],
                    "Provisional (model)": [stance["provisional_distribution"].get(lab, 0) for lab in STANCE_ORDER],
                }, index=STANCE_ORDER)
                table["Total"] = table.sum(axis=1)
                st.dataframe(table)
    with right:
        st.subheader("Sentiment (tone)")
        if not sentiment["available"]:
            st.info("No sentiment scores yet. Run `python -m ml.pipeline.analyze_policy --policy-id "
                    f"{pid} --steps sentiment --allow-download`.")
        else:
            labels = [lab for lab in SENTIMENT_ORDER if lab in sentiment["labels"]]  # zero-count classes included
            df = pd.DataFrame([{"sentiment": lab, "count": sentiment["distribution"].get(lab, 0)} for lab in labels])
            st.altair_chart(bar_chart(df, "sentiment", labels, [SENTIMENT_COLOR[lab] for lab in labels],
                                      "Comments by sentiment"), width="stretch")
            caveat = ("This model has three classes, but it was trained on English tweets, so long, formal or "
                      "Hindi/Hinglish comments are outside its domain."
                      if "Neutral" in labels else
                      "This model has no Neutral class, so factual comments are forced into Positive or Negative.")
            st.caption(
                f"Pretrained model: `{', '.join(sentiment['model_names'])}`. {sentiment['note']} {caveat} "
                f"Mean confidence of the chosen label: {sentiment['mean_label_score']:.2f}."
            )
            with st.expander("Table view"):
                st.dataframe(df.set_index("sentiment"))

# -- clusters ----------------------------------------------------------------------
with tab_clusters:
    if not clusters_body["available"]:
        st.info("No clusters yet. Run `python -m ml.pipeline.analyze_policy --policy-id "
                f"{pid} --steps clusters`.")
    else:
        m = clusters_body["clustering_model"]
        st.caption(
            f"Clustering run `{m['name']}` ({m['config'].get('n_comments', '?')} comments). Clusters are built from text "
            "embeddings only: stance is never an input. Summaries are extractive: they quote the comments closest to "
            "each cluster's centre, word for word."
        )
        for c in clusters_body["clusters"]:
            if c["is_noise"]:
                title = f"Unassigned · {c['size']} comments that fit no cluster"
            elif c.get("is_off_topic"):
                title = f"Off-topic · {c['size']} comments with low similarity to the policy text"
            else:
                title = f"Cluster #{c['id']} · {c['label']} · {c['size']} comments"
            with st.expander(title, expanded=not c["is_noise"] and c is clusters_body["clusters"][0]):
                if c.get("is_off_topic"):
                    off = m["config"].get("offtopic") or {}
                    st.caption(
                        f"Set aside before clustering: each comment's best cosine similarity to any paragraph of the "
                        f"policy text is below {off.get('threshold', '?')}. The threshold is uncalibrated (no human "
                        "off-topic labels yet), so check this group before relying on it."
                    )
                if c["keywords"]:
                    st.markdown("**Key terms:** " + " · ".join(f"`{k}`" for k in c["keywords"]))
                if c["summary"]:
                    st.markdown("**Summary (extractive)**")
                    st.markdown(c["summary"]["text"])
                mix_cols = st.columns(2)
                if c["stance_mix"]:
                    mix_cols[0].markdown(
                        "**Stance mix" + (" (provisional)" if c["stance_mix_provisional"] else "") + ":** "
                        + ", ".join(f"{k} {v}" for k, v in sorted(c["stance_mix"].items(), key=lambda x: -x[1]))
                    )
                if c["sentiment_mix"]:
                    mix_cols[1].markdown("**Sentiment mix:** " + ", ".join(
                        f"{k} {v}" for k, v in sorted(c["sentiment_mix"].items(), key=lambda x: -x[1])))
                if c["representative_comments"]:
                    st.markdown("**Representative comments**")
                    for r in c["representative_comments"]:
                        a, b = st.columns([0.86, 0.14], vertical_alignment="center")
                        a.markdown(f"{r['rank']}. {r['snippet']}")
                        if b.button("Open", key=f"rep-{c['id']}-{r['comment_id']}", width="stretch"):
                            comment_dialog(r["comment_id"])
                st.button(f"Show all {c['size']} comments", key=f"all-{c['id']}",
                          on_click=show_cluster_comments, args=(c["id"],))

# -- word cloud ---------------------------------------------------------------------
with tab_cloud:
    filters = active_filters()
    terms = api("terms", pid, top_n=80, **filters)
    applied = [f"{k}={v}" for k, v in filters.items() if v not in (None, "")]
    st.caption(
        f"Most frequent terms across {terms['comment_count']} comment(s)"
        + (f" matching {', '.join(applied)}" if applied else "")
        + ". Size shows how many comments use a term (each comment counts once). Common English and generic policy words are removed."
    )
    st.html(term_cloud_html(terms["terms"]))
    if terms["terms"]:
        with st.expander("Top 20 terms as a table"):
            st.dataframe(pd.DataFrame(terms["terms"][:20]).rename(columns={"term": "Term", "count": "Comments"}),
                         hide_index=True)

# -- search & drill-down ------------------------------------------------------------
with tab_search:
    filters = active_filters()
    page = int(st.session_state.get("page", 1))
    body = api("comments", pid, page=page, page_size=PAGE_SIZE, **filters)
    if page > body["total_pages"]:
        st.session_state["page"] = page = 1
        body = api("comments", pid, page=1, page_size=PAGE_SIZE, **filters)

    top_l, top_r = st.columns([0.7, 0.3], vertical_alignment="bottom")
    top_l.markdown(f"**{body['total']}** matching comment(s). Select a row to open it.")
    open_id = top_r.number_input("Open comment by ID", min_value=0, step=1, value=0,
                                 help="Enter a comment ID and press Enter")

    if body["items"]:
        df = pd.DataFrame(body["items"])
        df["stance_display"] = [stance_badge(s, p) for s, p in zip(df["stance"], df["stance_provisional"])]
        df["cluster"] = df["group_id"].map(lambda g: f"#{int(g)}" if pd.notna(g) else "—")
        event = st.dataframe(
            df,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key=f"results-{pid}-{page}",
            column_order=["id", "snippet", "stance_display", "sentiment", "sentiment_score", "cluster", "multiplicity", "pii_flagged"],
            column_config={
                "id": st.column_config.NumberColumn("ID", width="small"),
                "snippet": st.column_config.TextColumn("Comment", width="large"),
                "stance_display": st.column_config.TextColumn("Stance"),
                "sentiment": st.column_config.TextColumn("Sentiment"),
                "sentiment_score": st.column_config.NumberColumn("Tone conf.", format="%.2f"),
                "cluster": st.column_config.TextColumn("Cluster", width="small"),
                "multiplicity": st.column_config.NumberColumn("Copies", width="small"),
                "pii_flagged": st.column_config.CheckboxColumn("PII", width="small"),
            },
        )
        p1, p2, p3 = st.columns([0.2, 0.6, 0.2], vertical_alignment="center")
        if p1.button("← Previous", disabled=page <= 1, width="stretch"):
            st.session_state["page"] = page - 1
            st.rerun()
        p2.markdown(f"<div style='text-align:center'>Page {page} of {body['total_pages']}</div>", unsafe_allow_html=True)
        if p3.button("Next →", disabled=page >= body["total_pages"], width="stretch"):
            st.session_state["page"] = page + 1
            st.rerun()

        selected = event.selection.rows if event and event.selection else []
        target = int(open_id) if open_id else (int(df.iloc[selected[0]]["id"]) if selected else None)
        if target:
            st.divider()
            render_comment_detail(target)
    else:
        st.info("No comments match these filters.")
        if open_id:
            st.divider()
            render_comment_detail(int(open_id))
