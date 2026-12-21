"""Reviewer analytics workspace for the selected consultation: overview, sentiment, stance, concern
discovery, keywords and policy sections. Every number comes from the API (services/review.py), which the
reports use too, so the two always agree. Model stance is labelled provisional wherever it appears."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.app import state, ui
from frontend.app.views.explorer import explore_group, open_comment
from frontend.dashboard.charts import (SENTIMENT_COLOR, SENTIMENT_ORDER, STANCE_COLORS, STANCE_ORDER, bar_chart,
                                       stance_bucket_caption)
from frontend.dashboard.term_cloud import term_cloud_html


def page() -> None:
    api = state.client()
    pid = state.selected_pid()
    if pid is None:
        ui.header("Dashboard", eyebrow="Analytics")
        ui.empty("There are no consultations yet.",
                 "Administrators: create one under Manage → Consultations." if state.is_admin() else None)
        return
    c = state.call(api.consultation, pid)
    ov = state.call(api.overview, pid)
    status = state.call(api.analysis_status, pid, quiet=True)
    if not c or not ov:
        return
    ui.header(c["title"], c.get("description"), eyebrow=f"Consultation #{pid}")
    ui.show_badges(ui.badge(c["status"]), ui.kv("Public feedback", "open" if c["accepting_feedback"] else "not accepting"),
                   *([ui.kv("Jurisdiction", c["jurisdiction"])] if c.get("jurisdiction") else []))
    _freshness_banner(status, ov)

    tabs = st.tabs(["Overview", "Sentiment", "Stance", "Concerns", "Keywords", "Policy sections"])
    with tabs[0]:
        _overview(ov, status)
    with tabs[1]:
        _sentiment(api, pid, ov)
    with tabs[2]:
        _stance(api, pid, ov)
    with tabs[3]:
        _concerns(api, pid)
    with tabs[4]:
        _keywords(api, pid, ov)
    with tabs[5]:
        _sections(api, pid)


def _freshness_banner(status, ov) -> None:
    if not status:
        return
    f, active = status["freshness"], status["active_job"]
    if active:
        st.info(f"Analysis run #{active['id']} is {active['status']}. Figures update when it finishes "
                "(see the Analysis page for live progress).", icon=":material/sync:")
    elif ov["total_comments"] and f["never_analysed"]:
        st.warning("These comments have not been analysed yet. "
                   + ("Run the analysis on the Analysis page." if state.is_admin() else "Ask an administrator to run it."))
    elif f["stale"]:
        reasons = f.get("stale_reasons") or ["Comments or the policy document changed after the last run."]
        st.warning("Some results are out of date. Figures below cover only what has been analysed.\n\n"
                   + "\n".join(f"- {r}" for r in reasons))


# ---- overview --------------------------------------------------------------------------

def _overview(ov: dict, status) -> None:
    n, stance, sent, cl = ov["total_comments"], ov["stance"], ov["sentiment"], ov["clusters"]
    if n == 0:
        ui.empty("No feedback yet.", "Comments arrive through the public portal or a dataset import.")
        return
    k = st.columns(4)
    k[0].metric("Distinct comments", f"{n:,}", border=True, help="Identical texts are counted once here.")
    k[1].metric("Total submissions", f"{ov['total_submissions']:,}", border=True,
                help="Counts every submission, including identical texts submitted more than once.")
    k[2].metric("Concern clusters", cl["count"] if cl["available"] else "—", border=True,
                help=f"Latest clustering run. {cl['noise_comment_count']} comment(s) fit no cluster; "
                     f"{cl['off_topic_comment_count']} set aside as off-topic." if cl["available"] else "Not clustered yet.")
    last = (status or {}).get("last_finished_job")
    k[3].metric("Last analysis", ui.when(last["finished_at"], False) if last and last.get("finished_at") else "never",
                border=True, help=f"Run #{last['id']}: {last['status']}" if last else None)
    c = st.columns(4)
    c[0].metric("Sentiment coverage", ui.pct(sent["scored_count"], n), border=True,
                help=f"{sent['scored_count']} of {n} comments have a sentiment score.")
    assigned = sum(stance["distribution"].values())
    reviewed = sum(stance["human_distribution"].values())
    provisional = sum(stance["provisional_distribution"].values())
    c[1].metric("Stance processed", ui.pct(n - stance["pending_count"], n), border=True,
                help="Includes labels, exclusions and requests for review. This measures processing coverage.")
    c[2].metric("Stance assigned", f"{assigned:,} / {n:,}", border=True,
                help="Includes any historical Unclear labels. Human decisions take precedence.")
    c[3].metric("Needs review", stance.get("needs_review_count", 0), border=True)
    st.caption(f"Assigned by a person · {reviewed:,}   |   Provisional model labels · {provisional:,}   |   "
               f"Excluded · {sum(stance['exclusion_distribution'].values()):,}   |   Pending · {stance['pending_count']:,}")

    left, right = st.columns(2, gap="large")
    with left:
        _sentiment_chart(sent, "Sentiment (tone)")
    with right:
        _stance_chart(stance)
    if ov.get("languages"):
        with st.expander("Languages recorded"):
            st.dataframe(pd.DataFrame([{"Language": k, "Comments": v} for k, v in ov["languages"].items()]),
                         hide_index=True)
            st.caption("As given by the citizen or the imported dataset; 'unknown' when not provided. Not auto-detected.")
    if last:
        with st.expander(f"Last analysis run #{last['id']} · {last['status']}"):
            for s in last["stages"]:
                st.markdown(f"- **{s.get('title', s['name'])}** — {s['status']}"
                            + (f": {s['message']}" if s.get("message") else ""))


def _sentiment_chart(sent: dict, title: str) -> None:
    st.subheader(title)
    if not sent["available"]:
        st.info("No sentiment scores yet.")
        return
    labels = [lab for lab in SENTIMENT_ORDER if lab in sent["labels"]]
    df = pd.DataFrame([{"sentiment": lab, "count": sent["distribution"].get(lab, 0)} for lab in labels])
    st.altair_chart(bar_chart(df, "sentiment", labels, [SENTIMENT_COLOR[lab] for lab in labels],
                              f"Comments by sentiment (n = {sent['scored_count']})"), width="stretch")


def _stance_chart(stance: dict) -> None:
    st.subheader("Stance" + (" — provisional" if stance["provisional"] else ""))
    if not stance["available"]:
        st.info("No stance labels or predictions yet.")
        return
    rows = []
    for lab in STANCE_ORDER:
        if stance["human_distribution"].get(lab):
            rows.append({"stance": lab, "count": stance["human_distribution"][lab], "source": "Human-labelled"})
        if stance["provisional_distribution"].get(lab):
            rows.append({"stance": lab, "count": stance["provisional_distribution"][lab], "source": "Provisional (model)"})
    if not rows:
        st.info("No comment has a stance label: " + stance_bucket_caption(stance))
        return
    n = sum(stance["distribution"].values())
    st.altair_chart(bar_chart(pd.DataFrame(rows), "stance", STANCE_ORDER, STANCE_COLORS,
                              f"Comments by stance (n = {n})", opacity_field="source"), width="stretch")
    st.caption(stance_bucket_caption(stance))


# ---- sentiment ---------------------------------------------------------------------------

def _filter_row(api, pid: int, prefix: str, ov: dict, exclude: str) -> dict:
    """Cluster / language / stance-or-sentiment filters; returns API filter params."""
    clusters = state.call(api.clusters, pid, quiet=True) or {"clusters": []}
    groups = {g["id"]: g for g in clusters["clusters"]}
    cols = st.columns(3)
    f: dict = {}
    gid = cols[0].selectbox("Concern group", [None, *groups], key=f"x_{prefix}_group",
                            format_func=lambda g: "All" if g is None else f"#{g} · {(groups[g]['label'] or 'no distinctive terms')[:40]}")
    lang = cols[1].selectbox("Language", [None, *ov.get("languages", {})], key=f"x_{prefix}_lang",
                             format_func=lambda v: "All" if v is None else v)
    if exclude == "sentiment":
        st_f = cols[2].selectbox("Stance", [None, *STANCE_ORDER], key=f"x_{prefix}_stance",
                                 format_func=lambda v: "All" if v is None else v)
        f["stance"] = st_f
    else:
        se_f = cols[2].selectbox("Sentiment", [None, *SENTIMENT_ORDER], key=f"x_{prefix}_sent",
                                 format_func=lambda v: "All" if v is None else v)
        f["sentiment"] = se_f
    f["group_id"], f["language"] = gid, lang
    return {k: v for k, v in f.items() if v not in (None, "")}


def _counts(api, pid: int, field: str, labels: list[str], filters: dict) -> tuple[dict, int]:
    """Exact counts per label under the filters, from the comment search endpoint's totals."""
    out = {}
    for lab in labels:
        body = state.call(api.comments, pid, page=1, page_size=1, **filters, **{field: lab}, quiet=True)
        out[lab] = body["total"] if body else 0
    base = state.call(api.comments, pid, page=1, page_size=1, **filters, quiet=True)
    return out, base["total"] if base else 0


def _sentiment(api, pid: int, ov: dict) -> None:
    sent = ov["sentiment"]
    if not sent["available"]:
        ui.empty("No sentiment scores yet.", "Run the analysis to score comments with the pretrained sentiment model.")
        return
    st.caption(f"Model: `{', '.join(sent['model_names'])}`. {sent['note']} The model was trained on English tweets: long, "
               "formal or Hindi/Hinglish comments are outside its training domain, so treat it as a reading aid.")
    filters = _filter_row(api, pid, "sent", ov, exclude="sentiment")
    labels = [lab for lab in SENTIMENT_ORDER if lab in sent["labels"]]
    if filters:
        counts, total = _counts(api, pid, "sentiment", labels + ["pending"], filters)
        dist = {k: counts[k] for k in labels}
        pending = counts["pending"]
    else:
        dist, total, pending = sent["distribution"], ov["total_comments"], sent["pending_count"]
    scored = sum(dist.values())
    df = pd.DataFrame([{"sentiment": lab, "count": dist.get(lab, 0)} for lab in labels])
    st.altair_chart(bar_chart(df, "sentiment", labels, [SENTIMENT_COLOR[lab] for lab in labels],
                              f"Comments by sentiment (n = {scored})"), width="stretch")
    st.dataframe(pd.DataFrame([{"Sentiment": lab, "Comments": dist.get(lab, 0), "% of scored": ui.pct(dist.get(lab, 0), scored)}
                               for lab in labels] + [{"Sentiment": "Not scored yet", "Comments": pending, "% of scored": ""}]),
                 hide_index=True)
    st.caption(f"{total} comment(s) match the filters; percentages are of the {scored} with a score. "
               f"Mean confidence of the chosen label (all comments): {sent['mean_label_score']:.2f} — uncalibrated.")


# ---- stance -----------------------------------------------------------------------------------

def _stance(api, pid: int, ov: dict) -> None:
    stance = ov["stance"]
    if not stance["available"]:
        ui.empty("No stance labels or predictions yet.")
        return
    if stance["provisional"]:
        st.warning(stance["note"] or "Stance is provisional model output.", icon=":material/warning:")
    filters = _filter_row(api, pid, "stance", ov, exclude="stance")
    if filters:
        counts, total = _counts(api, pid, "stance", STANCE_ORDER + ["needs_review", "excluded", "pending"], filters)
        human, _ = _counts(api, pid, "stance", STANCE_ORDER, {**filters, "provisional": "false"})
        dist = {k: counts[k] for k in STANCE_ORDER}
        prov = {k: dist[k] - human[k] for k in STANCE_ORDER}
        excluded, pending, review = counts["excluded"], counts["pending"], counts["needs_review"]
    else:
        dist, human, prov = stance["distribution"], stance["human_distribution"], stance["provisional_distribution"]
        excluded, pending = sum(stance["exclusion_distribution"].values()), stance["pending_count"]
        review = stance.get("needs_review_count", 0)
    with_label = sum(dist.values())
    rows = []
    for lab in STANCE_ORDER:
        if human.get(lab):
            rows.append({"stance": lab, "count": human[lab], "source": "Human-labelled"})
        if prov.get(lab):
            rows.append({"stance": lab, "count": prov[lab], "source": "Provisional (model)"})
    if rows:
        st.altair_chart(bar_chart(pd.DataFrame(rows), "stance", STANCE_ORDER, STANCE_COLORS,
                                  f"Comments by stance (n = {with_label})", opacity_field="source"), width="stretch")
    st.dataframe(pd.DataFrame([{"Stance": lab, "Total": dist.get(lab, 0), "% of labelled": ui.pct(dist.get(lab, 0), with_label),
                                "Human-labelled": human.get(lab, 0), "Provisional (model)": prov.get(lab, 0)}
                               for lab in STANCE_ORDER]), hide_index=True)
    st.caption(f"Needs human review (model undecided): {review}. Excluded (spam, off-topic, …): {excluded}. "
               f"Pending (not analysed): {pending}. Unclear is the historical four-class label. "
               "Human labels take precedence over model "
               f"predictions. Models: {', '.join(stance['model_refs']) or '—'}.")
    st.markdown("**Comment-level evidence**")
    pick = st.selectbox("Show comments with stance", STANCE_ORDER, key="x_stance_evidence")
    body = state.call(api.comments, pid, page=1, page_size=8, stance=pick, **filters) or {"items": [], "total": 0}
    if not body["items"]:
        st.caption("No comments with this stance under the filters.")
    for row in body["items"]:
        a, b = st.columns([0.86, 0.14], vertical_alignment="center")
        src = "human" if row["stance_source"] == "human" else "provisional model"
        a.markdown(f"<div class='pl-quote'>{_esc(row['snippet'])}<br><span class='pl-muted'>#{row['id']} · {src}"
                   f"{' · sentiment ' + row['sentiment'] if row.get('sentiment') else ''}</span></div>", unsafe_allow_html=True)
        if b.button("Open", key=f"x_stev_{row['id']}", width="stretch"):
            open_comment(row["id"])
    if body["total"] > len(body["items"]):
        st.caption(f"{body['total']} in total; see all on the Feedback page with the stance filter.")


def _esc(text: str) -> str:
    from html import escape
    return escape(text or "")


# ---- concerns -----------------------------------------------------------------------------------

def _topic_browser(api, pid: int) -> None:
    """Cross-language topic mentions are a separate, overlapping view of the comments."""
    data = state.call(api.terms, pid, top_n=1)
    if not data:
        return
    if "topics" not in data:
        st.info("Restart the updated API to browse multilingual topics.")
        return
    total = data["comment_count"]
    if not total:
        ui.empty("There are no comments to browse.")
        return
    matched = data["comments_with_topics"]
    unmatched = total - matched
    st.caption(f"{matched:,} of {total:,} comments match at least one topic. This view uses a small dictionary "
               "of English, Hindi and Hinglish terms. A comment can mention several topics. A missing match "
               "does not imply that a comment is off-topic.")
    options = {r["name"]: f"{r['name']} ({r['count']:,})" for r in data["topics"]}
    if options:
        st.dataframe(pd.DataFrame([{"Topic": r["name"], "Comments": r["count"],
                                    "Matched words": ", ".join(r["terms"])} for r in data["topics"]]),
                     hide_index=True, width="stretch")
    if unmatched:
        options["unmatched"] = f"No dictionary match ({unmatched:,})"
    topic = st.selectbox("Read comments by topic", list(options), format_func=options.get,
                         key=f"x_topic_{pid}")
    if not topic:
        return
    counts = {r["name"]: r["count"] for r in data["topics"]}
    page_count = max(1, (counts.get(topic, unmatched) + 7) // 8)
    page = 1
    if page_count > 1:
        page = st.number_input("Page", min_value=1, max_value=page_count, step=1,
                               key=f"x_topic_page_{pid}_{topic}_{page_count}")
    body = state.call(api.comments, pid, page=page, page_size=8, topic=topic)
    if not body:
        return
    for row in body["items"]:
        col, action = st.columns([0.84, 0.16], vertical_alignment="center")
        col.text(f"#{row['id']} · {row['language'] or 'Unknown'}  |  {row['snippet']}")
        if action.button("Open", key=f"x_topic_open_{pid}_{row['id']}", width="stretch"):
            open_comment(row["id"])


def _concerns(api, pid: int) -> None:
    mode = st.radio("Explore concerns", ["Similarity clusters", "Topics across languages"],
                    horizontal=True, key=f"x_topic_view_{pid}")
    if mode == "Topics across languages":
        _topic_browser(api, pid)
        return
    body = state.call(api.clusters, pid)
    if not body:
        return
    if not body["available"]:
        ui.empty("No concern groups yet.", "Groups are built by the analysis once there are at least 6 comments.")
        return
    m = body["clustering_model"]
    cfg = m["config"]
    st.caption(f"Latest clustering run: `{cfg.get('embedding_model')}` embeddings + {cfg.get('method')} "
               f"over {cfg.get('n_comments', '?')} comments. Groups come from text similarity only — stance is never an "
               "input. Summaries are extractive: they quote the comments nearest each group's centre, word for word, "
               "and list them as evidence.")
    st.caption("Group titles show up to two dictionary topics mentioned by at least two comments each, "
               "or the most distinctive words. The counts can overlap.")
    if cfg.get("embedding_model") == "tfidf-svd":
        st.warning("These groups used the documented TF-IDF + SVD fallback because the pretrained embedding model was "
                   "not available; they reflect shared words more than shared meaning.")
    clusters = [c for c in body["clusters"] if not c["is_noise"] and not c["is_off_topic"]]
    special = [c for c in body["clusters"] if c["is_noise"] or c["is_off_topic"]]
    for c in clusters:
        _cluster_card(c, cfg)
    if special:
        st.markdown("**Not grouped**")
        for c in special:
            _cluster_card(c, cfg)


def _cluster_card(c: dict, cfg: dict) -> None:
    if c["is_noise"]:
        title = f"Unassigned · {c['size']} comments that fit no group"
    elif c["is_off_topic"]:
        title = f"Off-topic · {c['size']} comments with low similarity to the policy text"
    else:
        title = f"Group #{c['id']} · {c['label'] or 'no distinctive terms'} · {c['size']} comments"
    with st.expander(title):
        if c["is_off_topic"]:
            off = cfg.get("offtopic") or {}
            st.caption(f"Set aside before grouping: best similarity to any policy paragraph below "
                       f"{off.get('threshold', '?')} (uncalibrated threshold).")
        if c["keywords"]:
            st.markdown("**Key terms:** " + " · ".join(f"`{k}`" for k in c["keywords"]))
        if c["summary"]:
            st.markdown("**Summary (extractive)** — evidence: " +
                        ", ".join(f"#{i}" for i in c["summary"]["evidence_comment_ids"]))
            for line in c["summary"]["text"].split("\n"):
                if line.strip():
                    st.markdown(f"<div class='pl-quote'>{_esc(line)}</div>", unsafe_allow_html=True)
        mix = st.columns(2)
        if c["stance_mix"]:
            mix[0].caption("Stance mix" + (" (provisional)" if c["stance_mix_provisional"] else "") + ": " +
                           ", ".join(f"{k} {v}" for k, v in sorted(c["stance_mix"].items(), key=lambda x: -x[1])))
        if c["sentiment_mix"]:
            mix[1].caption("Sentiment mix: " + ", ".join(f"{k} {v}" for k, v in sorted(c["sentiment_mix"].items(),
                                                                                    key=lambda x: -x[1])))
        if c["representative_comments"]:
            st.markdown("**Representative comments**")
            for r in c["representative_comments"]:
                a, b = st.columns([0.86, 0.14], vertical_alignment="center")
                a.markdown(f"{r['rank']}. {_esc(r['snippet'])}", unsafe_allow_html=True)
                if b.button("Open", key=f"x_rep_{c['id']}_{r['comment_id']}", width="stretch"):
                    open_comment(r["comment_id"])
        if st.button(f"Explore all {c['size']} comments", key=f"x_allc_{c['id']}"):
            explore_group(c["id"])


# ---- keywords ---------------------------------------------------------------------------------

def _keywords(api, pid: int, ov: dict) -> None:
    filters = _filter_row(api, pid, "kw", ov, exclude="sentiment")
    terms = state.call(api.terms, pid, top_n=80, **filters)
    if not terms:
        return
    covered = terms["comment_count"] - terms["comments_without_terms"]
    st.caption(f"{covered:,} of {terms['comment_count']:,} filtered comments contributed keywords. "
               "Word size reflects the number of distinct comments mentioning the term.")
    if not terms["terms"]:
        ui.empty("No keywords for these filters.")
        return
    st.html(term_cloud_html(terms["terms"]))
    left, right = st.columns([0.5, 0.5])
    left.dataframe(pd.DataFrame(terms["terms"]).rename(columns={"term": "Term", "count": "Comments"}),
                   hide_index=True, width="stretch")
    with right:
        st.info(terms.get("coverage_note") or "", icon=":material/translate:")
        if terms.get("comments_without_terms"):
            st.caption(f"{terms['comments_without_terms']} of {terms['comment_count']} comment(s) contributed no keyword "
                       "(for example, only filler words or an unsupported script).")


# ---- sections ---------------------------------------------------------------------------------

def _sections(api, pid: int) -> None:
    b = state.call(api.sections, pid)
    if not b:
        return
    if not b["has_document"] and not b["explicitly_linked"]:
        ui.empty("No policy document with sections has been uploaded for this consultation.")
        return
    k = st.columns(3)
    k[0].metric("Explicitly linked", b["explicitly_linked"], border=True,
                help="The citizen chose a section, or the imported dataset named one.")
    k[1].metric("Inferred by word overlap", b["inferred_linked"], border=True, help=b["inference_note"])
    k[2].metric("Not linked", b["not_linked"], border=True)
    rows = []
    for r in b["sections"]:
        e, i = r["explicit"], r["inferred"]
        rows.append({"Section": r["label"][:80], "Version": r["document_version"],
                     "Explicit": e["comments"], "Submissions": e.get("submissions", e["comments"]),
                     "Explicit stance": _mix(e["stance"]), "Explicit sentiment": _mix(e["sentiment"]),
                     "Inferred": i["comments"], "Inferred stance": _mix(i["stance"])})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    if b.get("multi_section_comments"):
        st.caption(f"{b['multi_section_comments']} comment(s) were submitted (as identical text) against more than "
                   "one section; they count under each of those sections. *Submissions* counts every submission.")
    st.caption(b["inference_note"] + (" Stance includes provisional model predictions." if b["stance_provisional"] else ""))


def _mix(d: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(d.items(), key=lambda x: -x[1])) if d else ""
