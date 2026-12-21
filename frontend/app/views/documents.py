"""Policy documents: upload (administrators), version history, extraction status and a preview of the
extracted text and sections."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.app import state, ui


def page() -> None:
    api = state.client()
    pid = state.selected_pid()
    ui.header("Policy documents", "Upload the policy text citizens will read and analysis will use as context.",
              eyebrow="Manage")
    if pid is None:
        ui.empty("Create or select a consultation first.")
        return
    c = state.call(api.consultation, pid)
    if c is None:
        return
    st.caption(f"Consultation #{pid} · {c['title']}")

    if state.is_admin():
        with st.container(border=True):
            st.markdown("**Upload a new version**")
            st.caption("PDF (text-based), TXT or HTML, up to 20 MB. Each upload is kept as a new version; earlier versions "
                       "are never overwritten. Scanned (image-only) PDFs are not supported: there is no OCR.")
            n = st.session_state.get("x_doc_upload_n", 0)  # a new key empties the uploader after an upload
            f = st.file_uploader("Policy document", type=["pdf", "txt", "html", "htm"], key=f"x_doc_upload_{pid}_{n}",
                                 label_visibility="collapsed")
            if f is not None and st.button("Upload and extract text", type="primary", icon=":material/upload:"):
                with st.spinner("Extracting text and sections…"):
                    res = state.call(api.upload_document, pid, f.name, f.getvalue())
                if res:
                    if res["status"] == "processed":
                        state.flash("success", f"Version {res['version_number']} processed: {res['character_count']:,} "
                                               f"characters, {res['sections_created']} section(s) found.")
                    else:
                        state.flash("error", f"Version {res['version_number']} could not be processed: {res['error']}")
                    st.session_state[f"x_doc_version_{pid}"] = res["version_id"]
                    st.session_state["x_doc_upload_n"] = n + 1
                    st.rerun()

    versions = state.call(api.document_versions, pid) or []
    if not versions:
        ui.empty("No document uploaded yet.", "Citizens will see only the description until a document is uploaded.")
        return
    st.subheader("Versions")
    current = next((v for v in versions if v["status"] == "processed"), None)
    if current:
        st.caption(f"Version {current['version_number']} is the current document: it is shown to citizens and used as "
                   "context by the analysis (off-topic detection, section inference).")
    df = pd.DataFrame([{"Version": v["version_number"], "File": v["original_filename"], "Format": v["file_format"],
                        "Status": v["status"].capitalize(), "Characters": v["character_count"],
                        "Sections": v["section_count"], "Uploaded": ui.when(v["ingested_at"]),
                        "Error": v.get("processing_error") or ""} for v in versions])
    st.dataframe(df, hide_index=True, width="stretch")

    ids = [v["id"] for v in versions]
    labels = {v["id"]: f"Version {v['version_number']} · {v['original_filename']} ({v['status']})" for v in versions}
    default = st.session_state.get(f"x_doc_version_{pid}")
    chosen = st.selectbox("Preview version", ids, index=ids.index(default) if default in ids else 0,
                          format_func=labels.get, key=f"x_doc_preview_{pid}")
    d = state.call(api.document_version, pid, chosen)
    if not d:
        return
    if d["status"] != "processed":
        st.error(f"Text extraction failed: {d.get('processing_error') or 'unknown reason'}")
        return
    t1, t2 = st.tabs([f"Sections ({len(d['sections'])})", "Full extracted text"])
    with t1:
        if not d["sections"]:
            st.info("No sections were identified.")
        for s in d["sections"]:
            with st.expander(s["section_label"]):
                st.text(s["section_text"])
        st.caption("Sections are found by a heading heuristic (numbered clauses, 'Section/Article/Clause N', markdown "
                   "headings). A document without such headings becomes one 'Whole document' section.")
    with t2, st.container(height=520, border=True):
        st.text(d["text"])
