"""Reports and downloads.

Every figure comes from the same functions the reviewer dashboard uses (services/review.py):
- stance per comment: the latest human label if one exists, otherwise the latest model prediction
  (provisional); exclusion codes are counted separately; pending = no stance at all;
- sentiment per comment: the latest sentiment model's prediction;
- concern groups: the latest clustering run only, with noise and off-topic groups reported separately
  and never counted as clusters.
Denominators: "comments" are distinct texts; "submissions" count identical texts submitted more than once
(multiplicity). Every distribution in a report is over distinct comments, as on the dashboard.

Text: reports and exports carry comment text (always the PII-redacted display form, never the raw
original) only when the consultation is not text-export-restricted. For a restricted consultation (e.g.
local-only MyGov research data) they carry ids, counts and model output only, and say so.

CSV: every cell that a spreadsheet could read as a formula (starting with = + - @, tab or carriage return)
is prefixed with an apostrophe (OWASP CSV-injection guidance).
"""
from __future__ import annotations

import csv
import io
import json
import textwrap
from datetime import datetime, timezone
from html import escape
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.comment import Comment
from backend.app.models.policy import PolicyDocument
from backend.app.services import analysis_jobs
from backend.app.services import review as rv
from backend.app.services.section_analysis import explicit_sections, section_breakdown

REPORT_VERSION = "1.0"
DISCLAIMERS = [
    "Stance figures marked provisional come from models that have not been validated against adjudicated human "
    "labels. Use them to triage reading, not as findings.",
    "Sentiment is the tone of a comment from a pretrained English model (trained on tweets). It is not the "
    "comment's position on the policy, and long, formal or non-English comments are outside its training domain.",
    "Concern groups are built from text embeddings only; stance is never an input. Summaries are extractive: they "
    "quote representative comments word for word and add no generated claims.",
    "The PII check masks email addresses and phone-number-like patterns only. It does not anonymise comments.",
]
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value) -> str:
    if value is None:
        return ""
    s = str(value)
    return "'" + s if s.startswith(_FORMULA_START) else s


def write_csv(header: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([csv_safe(h) for h in header])
    for r in rows:
        w.writerow([csv_safe(v) for v in r])
    return buf.getvalue()


def _iso(dt) -> Optional[str]:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


def text_allowed(policy: PolicyDocument) -> bool:
    return not policy.text_export_restricted


# ---- the canonical report ------------------------------------------------------------

def build_report(db: Session, policy_id: int) -> dict:
    policy = db.get(PolicyDocument, policy_id)
    include_text = text_allowed(policy)
    ov = rv.compute_overview(db, policy_id)
    cl = rv.compute_clusters(db, policy_id)
    fresh = analysis_jobs.freshness(db, policy_id)
    jobs = analysis_jobs.latest_jobs(db, policy_id, 20)
    last = next((j for j in jobs if j.status in analysis_jobs.FINISHED), None)
    sections = section_breakdown(db, policy_id)

    stance, sentiment, clusters = ov["stance"], ov["sentiment"], ov["clusters"]
    n = ov["total_comments"]
    missing = []
    if n == 0:
        missing.append("No comments have been collected or imported yet.")
    if not sentiment["available"]:
        missing.append("Sentiment has not been computed (no analysis run, or the sentiment model was unavailable).")
    elif sentiment["pending_count"]:
        missing.append(f"{sentiment['pending_count']} comment(s) have no sentiment yet (added after the last analysis).")
    if not stance["available"]:
        missing.append("No stance labels or predictions exist yet.")
    elif stance["pending_count"]:
        missing.append(f"{stance['pending_count']} comment(s) have no stance yet.")
    if not clusters["available"]:
        missing.append("No concern groups yet (no clustering run, or fewer than 6 comments).")
    elif fresh["unclustered_comments"]:
        missing.append(f"{fresh['unclustered_comments']} comment(s) were added after the latest clustering run.")
    if fresh["document_changed_since_clustering"]:
        missing.append("A newer policy document was uploaded after the latest clustering run.")
    if fresh.get("sentiment_outdated"):
        missing.append(f"{fresh['sentiment_outdated']} comment(s) have sentiment from a model other than the configured "
                       f"one ({fresh['configured_models']['sentiment']}); the next analysis run replaces it.")
    if fresh.get("stance_outdated"):
        missing.append(f"{fresh['stance_outdated']} comment(s) have stance from a model other than the configured one "
                       f"({fresh['configured_models']['stance']}); the next analysis run replaces it.")
    if last is not None:
        for s in last.stages or []:
            if s.get("status") in ("skipped", "failed"):
                missing.append(f"Last analysis run: {s.get('title', s['name'])} {s['status']} — {s.get('message', '')}")

    models = {"sentiment": sentiment["model_names"], "stance": stance["model_refs"],
              "clustering": None}
    if cl["clustering_model"]:
        m = cl["clustering_model"]
        models["clustering"] = {"name": m["name"], "embedding_model": m["config"].get("embedding_model"),
                                "method": m["config"].get("method"), "params": m["config"].get("params")}

    groups = []
    for c in cl["clusters"]:
        kind = "noise" if c["is_noise"] else "off_topic" if c["is_off_topic"] else "cluster"
        # Keywords are words taken from the comments, so an export-restricted consultation's downloads
        # leave them out too, and a group is named by its number instead of its top keywords.
        g = {"group_id": c["id"], "kind": kind,
             "label": c["label"] if include_text or kind != "cluster" else f"Group {c['id']}", "size": c["size"],
             "keywords": c["keywords"] if include_text else [],
             "stance_mix": c["stance_mix"], "stance_mix_provisional": c["stance_mix_provisional"],
             "sentiment_mix": c["sentiment_mix"],
             "evidence_comment_ids": (c["summary"] or {}).get("evidence_comment_ids", []),
             "representative_comment_ids": [r["comment_id"] for r in c["representative_comments"]]}
        if include_text:
            g["summary"] = (c["summary"] or {}).get("text")
            g["representative_excerpts"] = [{"comment_id": r["comment_id"], "rank": r["rank"], "excerpt": r["snippet"]}
                                            for r in c["representative_comments"]]
        groups.append(g)

    def dist(counts: dict, labels: list[str], denominator: int) -> list[dict]:
        return [{"label": lab, "count": counts.get(lab, 0),
                 "percent": round(100 * counts.get(lab, 0) / denominator, 1) if denominator else None} for lab in labels]

    stance_labels = ["Support", "Oppose", "Neutral", "Unclear"]
    stance_with = sum(stance["distribution"].values())
    sentiment_with = sentiment["scored_count"]
    return {
        "report_version": REPORT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "consultation": {
            "id": policy.id, "title": policy.title, "description": policy.description,
            "jurisdiction": policy.jurisdiction, "source": policy.source_url, "status": policy.status,
            "opens_at": _iso(policy.opens_at), "closes_at": _iso(policy.closes_at),
            "text_export_restricted": policy.text_export_restricted,
        },
        "comment_text_included": include_text,
        "analysis": {
            "last_run": None if last is None else {
                "job_id": last.id, "status": last.status, "finished_at": _iso(last.finished_at),
                "requested_by": last.requested_by,
                "stages": [{k: s.get(k) for k in ("name", "title", "status", "message")} for s in last.stages or []]},
            "models": models,
            "freshness": fresh,
        },
        "coverage": {
            "distinct_comments": n, "total_submissions": ov["total_submissions"],
            "sentiment_scored": sentiment["scored_count"], "sentiment_pending": sentiment["pending_count"],
            "stance_human_labelled": stance["human_labelled_count"],
            "stance_provisional_model": stance["provisional_count"], "stance_pending": stance["pending_count"],
            "stance_needs_review": stance.get("needs_review_count", 0),
            "clustered_in_latest_run": fresh["clustered"],
        },
        "sentiment": {
            "denominator": "distinct comments with a sentiment score",
            "scored": sentiment_with,
            "distribution": dist(sentiment["distribution"], sentiment["labels"], sentiment_with),
            "models": sentiment["model_names"], "note": sentiment["note"],
        },
        "stance": {
            "denominator": "distinct comments with a stance label (human or provisional model)",
            "with_label": stance_with,
            "provisional": stance["provisional"],
            "distribution": dist(stance["distribution"], stance_labels, stance_with),
            "human_distribution": stance["human_distribution"],
            "provisional_distribution": stance["provisional_distribution"],
            "exclusions": stance["exclusion_distribution"],
            "needs_review": stance.get("needs_review_count", 0),
            "review_reasons": stance.get("review_reason_distribution", {}),
            "pending": stance["pending_count"],
            "note": stance["note"],
        },
        "concern_groups": {
            "available": clusters["available"], "cluster_count": clusters["count"],
            "noise_comments": clusters["noise_comment_count"], "off_topic_comments": clusters["off_topic_comment_count"],
            "groups": groups,
        },
        "sections": {k: sections[k] for k in ("has_document", "current_document_version", "explicitly_linked",
                                              "inferred_linked", "not_linked", "multi_section_comments",
                                              "inference_note")}
                    | {"rows": [{"label": r["label"], "document_version": r["document_version"],
                                 "explicit_comments": r["explicit"]["comments"],
                                 "explicit_submissions": r["explicit"]["submissions"],
                                 "inferred_comments": r["inferred"]["comments"],
                                 "explicit_stance": r["explicit"]["stance"],
                                 "explicit_sentiment": r["explicit"]["sentiment"]} for r in sections["sections"]]},
        "missing_components": missing,
        "disclaimers": DISCLAIMERS + ([] if include_text else [
            "Comment text is omitted: this consultation is marked export-restricted (local-only data)."]),
    }


# ---- CSV exports -----------------------------------------------------------------------

def comments_csv(db: Session, policy_id: int) -> str:
    """One row per distinct comment with its resolved analysis. Text is the PII-redacted display text,
    and only for consultations that are not export-restricted."""
    policy = db.get(PolicyDocument, policy_id)
    include_text = text_allowed(policy)
    comments = list(db.execute(select(Comment).where(Comment.policy_document_id == policy_id)
                               .order_by(Comment.id)).scalars())
    ids = [c.id for c in comments]
    stances = rv.resolve_stances(db, ids)
    sentiments = rv.resolve_sentiments(db, ids)
    membership = rv.group_memberships(db, policy_id)
    # policy_section_id is the first submission's section; explicit_section_ids lists the sections of every
    # submission merged into this comment (identical text sent against several sections).
    explicit = explicit_sections(db, comments)
    header = ["comment_id", "submissions", "language", "source_dataset", "source_record_id", "submitted_at",
              "policy_section_id", "explicit_section_ids", "validation_status", "pii_flagged", "sentiment", "sentiment_score",
              "sentiment_model", "stance", "stance_source", "stance_provisional", "stance_by", "concern_group_id",
              "stance_review_reason"]
    if include_text:
        header.append("text_redacted")
    rows = []
    for c in comments:
        s, se, meta = stances.get(c.id), sentiments.get(c.id), c.source_metadata
        row = [c.id, c.multiplicity, c.language, meta.source_dataset if meta else "",
               meta.source_record_id if meta else "", meta.submitted_at if meta else "", c.policy_section_id or "",
               ";".join(str(sid) for sid in sorted(explicit.get(c.id, {}))),
               c.validation_status, c.pii_flagged, se.label if se else "", round(se.score, 4) if se else "",
               se.model_name if se else "",
               ("Needs review" if s.bucket == "needs_review" else s.label or f"Excluded: {s.exclusion_code}")
               if s else "", s.source if s else "",
               s.provisional if s else "", s.annotator_or_model_ref if s else "", membership.get(c.id, ""),
               (s.review_reason or "") if s else ""]
        if include_text:
            row.append(rv.display_text(c))
        rows.append(row)
    return write_csv(header, rows)


def sentiment_stance_csv(db: Session, policy_id: int) -> str:
    r = build_report(db, policy_id)
    rows = [["sentiment", d["label"], d["count"], d["percent"], r["sentiment"]["scored"], "", ""]
            for d in r["sentiment"]["distribution"]]
    for d in r["stance"]["distribution"]:
        rows.append(["stance", d["label"], d["count"], d["percent"], r["stance"]["with_label"],
                     r["stance"]["human_distribution"].get(d["label"], 0),
                     r["stance"]["provisional_distribution"].get(d["label"], 0)])
    for code, n in sorted(r["stance"]["exclusions"].items()):
        rows.append(["stance_exclusion", code, n, "", "", "", ""])
    for reason, n in sorted(r["stance"].get("review_reasons", {}).items()):
        rows.append(["stance_needs_review", reason, n, "", "", "", ""])
    rows.append(["stance", "Pending (no label)", r["stance"]["pending"], "", "", "", ""])
    return write_csv(["dimension", "label", "comments", "percent_of_denominator", "denominator",
                      "human_labelled", "provisional_model"], rows)


def concerns_csv(db: Session, policy_id: int) -> str:
    r = build_report(db, policy_id)
    include_text = r["comment_text_included"]
    header = ["group_id", "kind", "label", "size", "keywords", "stance_mix", "stance_mix_provisional",
              "sentiment_mix", "evidence_comment_ids", "representative_comment_ids"]
    if include_text:
        header.append("summary_extractive")
    rows = []
    for g in r["concern_groups"]["groups"]:
        row = [g["group_id"], g["kind"], g["label"], g["size"], "; ".join(g["keywords"]),
               json.dumps(g["stance_mix"], sort_keys=True), g["stance_mix_provisional"],
               json.dumps(g["sentiment_mix"], sort_keys=True), " ".join(map(str, g["evidence_comment_ids"])),
               " ".join(map(str, g["representative_comment_ids"]))]
        if include_text:
            row.append(g.get("summary") or "")
        rows.append(row)
    return write_csv(header, rows)


def _group_title(g: dict) -> str:
    return f"Group #{g['group_id']}" + (f": {g['label']}" if g["keywords"] and g["label"] else "")


# ---- printable HTML --------------------------------------------------------------------

_CSS = """
body{font-family:'Segoe UI',Arial,sans-serif;color:#1d2733;max-width:900px;margin:32px auto;padding:0 24px;line-height:1.45}
h1{font-size:24px;margin:0 0 4px;color:#14325c}h2{font-size:18px;margin:28px 0 8px;color:#14325c;border-bottom:2px solid #d5dde8;padding-bottom:4px}
h3{font-size:15px;margin:18px 0 6px}.meta{color:#4a5868;font-size:13px}table{border-collapse:collapse;width:100%;margin:8px 0;font-size:13px}
th,td{border:1px solid #d5dde8;padding:5px 8px;text-align:left;vertical-align:top}th{background:#eef2f7}
.note{background:#fff8e6;border-left:4px solid #e0a100;padding:8px 12px;font-size:13px;margin:8px 0}
.muted{color:#5d6b7a;font-size:12px}blockquote{margin:6px 0;padding:4px 10px;border-left:3px solid #9fb3cc;color:#2c3a48;font-size:13px}
@media print{body{margin:0}h2{page-break-after:avoid}.group{page-break-inside:avoid}}
"""


def _table(header: list[str], rows: list[list]) -> str:
    th = "".join(f"<th>{escape(str(h))}</th>" for h in header)
    trs = "".join("<tr>" + "".join(f"<td>{escape('' if v is None else str(v))}</td>" for v in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>"


def report_html(report: dict) -> str:
    c, cov = report["consultation"], report["coverage"]
    parts = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{escape(c['title'])} — PolicyLens report</title>"
             f"<style>{_CSS}</style></head><body>",
             f"<h1>{escape(c['title'])}</h1>",
             f"<div class='meta'>Consultation #{c['id']} · status {escape(c['status'])}"
             + (f" · {escape(c['jurisdiction'])}" if c.get("jurisdiction") else "")
             + f" · report generated {escape(report['generated_at'][:19].replace('T', ' '))} UTC</div>"]
    if c.get("description"):
        parts.append(f"<p>{escape(c['description'])}</p>")
    run = report["analysis"]["last_run"]
    parts.append("<h2>Coverage</h2>" + _table(["Measure", "Value"], [
        ["Distinct comments", cov["distinct_comments"]], ["Total submissions (incl. identical texts)", cov["total_submissions"]],
        ["Comments with sentiment", cov["sentiment_scored"]], ["Stance: human-labelled", cov["stance_human_labelled"]],
        ["Stance: provisional model", cov["stance_provisional_model"]], ["Stance: pending", cov["stance_pending"]],
        ["Stance: model asked for human review", cov.get("stance_needs_review", 0)],
        ["Comments in latest clustering run", cov["clustered_in_latest_run"]],
        ["Last analysis run", f"#{run['job_id']} {run['status']} at {run['finished_at'][:19].replace('T', ' ')}" if run and run.get("finished_at") else "none"],
    ]))
    m = report["analysis"]["models"]
    parts.append("<h3>Models</h3>" + _table(["Component", "Model"], [
        ["Sentiment", ", ".join(m["sentiment"]) or "—"], ["Stance (provisional)", ", ".join(m["stance"]) or "—"],
        ["Concern grouping", f"{m['clustering']['embedding_model']} + {m['clustering']['method']}" if m["clustering"] else "—"],
    ]))
    if report["missing_components"]:
        parts.append("<h3>Missing or incomplete analysis</h3><ul>" +
                     "".join(f"<li>{escape(x)}</li>" for x in report["missing_components"]) + "</ul>")
    se, st = report["sentiment"], report["stance"]
    parts.append(f"<h2>Sentiment (tone)</h2><p class='muted'>Percentages of {se['scored']} {escape(se['denominator'])}.</p>")
    parts.append(_table(["Sentiment", "Comments", "%"], [[d["label"], d["count"], d["percent"]] for d in se["distribution"]]))
    parts.append(f"<h2>Stance{' (provisional)' if st['provisional'] else ''}</h2>"
                 f"<p class='muted'>Percentages of {st['with_label']} {escape(st['denominator'])}. Pending: {st['pending']}. "
                 f"Excluded: {sum(st['exclusions'].values())}.</p>")
    parts.append(_table(["Stance", "Comments", "%", "Human-labelled", "Provisional (model)"],
                        [[d["label"], d["count"], d["percent"], st["human_distribution"].get(d["label"], 0),
                          st["provisional_distribution"].get(d["label"], 0)] for d in st["distribution"]]))
    if st["note"]:
        parts.append(f"<div class='note'>{escape(st['note'])}</div>")
    cg = report["concern_groups"]
    parts.append(f"<h2>Concern groups</h2><p class='muted'>{cg['cluster_count']} cluster(s) in the latest run; "
                 f"{cg['noise_comments']} comment(s) fit no cluster; {cg['off_topic_comments']} set aside as off-topic.</p>")
    for g in cg["groups"]:
        title = {"noise": "Unassigned (noise)", "off_topic": "Off-topic"}.get(g["kind"], _group_title(g))
        body = [f"<div class='group'><h3>{escape(title)} — {g['size']} comments</h3>"]
        if g["keywords"]:
            body.append(f"<div class='muted'>Key terms: {escape(', '.join(g['keywords']))}</div>")
        if g["stance_mix"]:
            body.append(f"<div class='muted'>Stance mix{' (provisional)' if g['stance_mix_provisional'] else ''}: "
                        + escape(", ".join(f"{k} {v}" for k, v in sorted(g["stance_mix"].items(), key=lambda x: -x[1]))) + "</div>")
        if g["sentiment_mix"]:
            body.append("<div class='muted'>Sentiment mix: " + escape(", ".join(
                f"{k} {v}" for k, v in sorted(g["sentiment_mix"].items(), key=lambda x: -x[1]))) + "</div>")
        if g.get("summary"):
            body.append(f"<p><b>Extractive summary</b> (evidence: comments {escape(', '.join(map(str, g['evidence_comment_ids'])))})</p>")
            body.append("".join(f"<blockquote>{escape(line)}</blockquote>" for line in g["summary"].split("\n") if line.strip()))
        elif g["evidence_comment_ids"]:
            body.append(f"<div class='muted'>Evidence comments: {escape(', '.join(map(str, g['evidence_comment_ids'])))}</div>")
        body.append("</div>")
        parts.append("".join(body))
    sec = report["sections"]
    if sec["has_document"]:
        parts.append(f"<h2>Feedback by policy section</h2><p class='muted'>{sec['explicitly_linked']} comment(s) linked "
                     f"explicitly, {sec['inferred_linked']} inferred, {sec['not_linked']} not linked"
                     + (f"; {sec['multi_section_comments']} comment(s) were submitted against more than one section and "
                        "count under each" if sec["multi_section_comments"] else "")
                     + f". {escape(sec['inference_note'])}</p>")
        parts.append(_table(["Section", "Doc version", "Explicitly linked", "Submissions", "Inferred"],
                            [[r["label"], r["document_version"], r["explicit_comments"], r["explicit_submissions"],
                              r["inferred_comments"]] for r in sec["rows"]]))
    parts.append("<h2>Limitations</h2><ul>" + "".join(f"<li>{escape(d)}</li>" for d in report["disclaimers"]) + "</ul>")
    parts.append("<p class='muted'>Generated by PolicyLens from the analysis stored in this installation. "
                 "Figures match the reviewer dashboard (same resolution rules and denominators).</p></body></html>")
    return "".join(parts)


# ---- PDF (matplotlib, already a dependency; no new library) -------------------------------

def report_pdf(report: dict) -> bytes:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    navy, grey = "#14325c", "#4a5868"
    lines: list[tuple[str, str]] = []  # (style, text)

    def add(style: str, text: str, width: int = 95) -> None:
        for i, chunk in enumerate(textwrap.wrap(text, width) or [""]):
            lines.append((style if i == 0 or style != "bullet" else "cont", chunk))

    c, cov = report["consultation"], report["coverage"]
    add("title", c["title"], 60)
    add("meta", f"Consultation #{c['id']} · status {c['status']} · generated {report['generated_at'][:19].replace('T', ' ')} UTC")
    if c.get("description"):
        add("body", c["description"])
    add("h2", "Coverage")
    for k, v in [("Distinct comments", cov["distinct_comments"]), ("Total submissions", cov["total_submissions"]),
                 ("Comments with sentiment", cov["sentiment_scored"]),
                 ("Stance: human / provisional / pending",
                  f"{cov['stance_human_labelled']} / {cov['stance_provisional_model']} / {cov['stance_pending']}"),
                 ("Stance: model asked for human review", cov.get("stance_needs_review", 0)),
                 ("Comments in latest clustering run", cov["clustered_in_latest_run"])]:
        add("body", f"{k}: {v}")
    m = report["analysis"]["models"]
    add("h2", "Models")
    add("body", f"Sentiment: {', '.join(m['sentiment']) or '—'}")
    add("body", f"Stance (provisional): {', '.join(m['stance']) or '—'}")
    add("body", "Concern grouping: " + (f"{m['clustering']['embedding_model']} + {m['clustering']['method']}" if m["clustering"] else "—"))
    if report["missing_components"]:
        add("h2", "Missing or incomplete analysis")
        for x in report["missing_components"]:
            add("bullet", f"• {x}")
    se, st = report["sentiment"], report["stance"]
    add("h2", "Sentiment (tone)")
    for d in se["distribution"]:
        add("body", f"{d['label']}: {d['count']} ({d['percent']}% of {se['scored']})")
    add("h2", "Stance" + (" (provisional)" if st["provisional"] else ""))
    for d in st["distribution"]:
        add("body", f"{d['label']}: {d['count']} ({d['percent']}% of {st['with_label']}) — human "
                    f"{st['human_distribution'].get(d['label'], 0)}, model {st['provisional_distribution'].get(d['label'], 0)}")
    add("body", f"Pending: {st['pending']}; excluded: {sum(st['exclusions'].values())}")
    cg = report["concern_groups"]
    add("h2", "Concern groups")
    add("meta", f"{cg['cluster_count']} cluster(s); {cg['noise_comments']} unassigned; {cg['off_topic_comments']} off-topic.")
    for g in cg["groups"]:
        title = {"noise": "Unassigned (noise)", "off_topic": "Off-topic"}.get(g["kind"], _group_title(g))
        add("h3", f"{title} — {g['size']} comments")
        if g["keywords"]:
            add("meta", "Key terms: " + ", ".join(g["keywords"]))
        if g.get("summary"):
            for ln in g["summary"].split("\n"):
                if ln.strip():
                    add("quote", ln.strip(), 100)
        if g["evidence_comment_ids"]:
            add("meta", "Evidence comments: " + ", ".join(map(str, g["evidence_comment_ids"])))
    add("h2", "Limitations")
    for d in report["disclaimers"]:
        add("bullet", f"• {d}")

    style = {"title": (16, navy, "bold", 0.34), "h2": (12.5, navy, "bold", 0.30), "h3": (10.5, "#1d2733", "bold", 0.24),
             "meta": (8.5, grey, "normal", 0.19), "body": (9.5, "#1d2733", "normal", 0.20),
             "bullet": (9, "#1d2733", "normal", 0.19), "cont": (9, "#1d2733", "normal", 0.19),
             "quote": (8.5, "#2c3a48", "italic", 0.18)}
    buf = io.BytesIO()
    with PdfPages(buf, metadata={"Title": f"PolicyLens report: {c['title']}", "Creator": "PolicyLens"}) as pdf:
        fig, y = None, 0.0
        page = 0

        def new_page():
            nonlocal fig, y, page
            if fig is not None:
                pdf.savefig(fig)
                plt.close(fig)
            page += 1
            fig = plt.figure(figsize=(8.27, 11.69))  # A4
            fig.text(0.07, 0.03, f"PolicyLens · {c['title'][:70]} · page {page}", fontsize=7, color=grey)
            y = 0.95

        new_page()
        for kind, text in lines:
            size, color, weight, step = style[kind]
            if kind in ("h2",):
                y -= 0.012
            if y < 0.07:
                new_page()
            fig.text(0.07 if kind not in ("cont", "quote") else 0.09, y, text, fontsize=size, color=color,
                     fontweight="bold" if weight == "bold" else "normal", fontstyle="italic" if weight == "italic" else "normal",
                     va="top")
            y -= step / 10 + 0.002
        # chart page: sentiment and stance bars, same counts as the tables
        pdf.savefig(fig)
        plt.close(fig)
        fig, axes = plt.subplots(2, 1, figsize=(8.27, 11.69))
        for ax, data, title, colors in (
            (axes[0], se["distribution"], f"Sentiment (n = {se['scored']})", ["#6a4ce2", "#f2a600", "#ee7fac"]),
            (axes[1], st["distribution"], f"Stance{' — provisional' if st['provisional'] else ''} (n = {st['with_label']})",
             ["#257de0", "#f47230", "#00b894", "#f2a600"]),
        ):
            labels = [d["label"] for d in data]
            counts = [d["count"] for d in data]
            ax.barh(labels[::-1], counts[::-1], color=colors[: len(labels)][::-1])
            for i, v in enumerate(counts[::-1]):
                ax.text(v, i, f" {v}", va="center", fontsize=9)
            ax.set_title(title, loc="left", color=navy, fontsize=12, fontweight="bold")
            ax.spines[["top", "right"]].set_visible(False)
            ax.set_xlabel("comments")
            if not counts or not any(counts):
                ax.text(0.5, 0.5, "no data yet", transform=ax.transAxes, ha="center", color=grey)
        fig.tight_layout(pad=3)
        pdf.savefig(fig)
        plt.close(fig)
    return buf.getvalue()
