"""Dataset import (administrators): upload a CSV, preview it, map its columns, import, review rejected
rows, and see the import history. The preview and the import both run on the server
(services/dataset_import.py), so what is previewed is exactly what is imported."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.app import state, ui

FIELDS = [
    ("text_column", "Comment text *", "The column holding each comment. Required."),
    ("record_id_column", "Record ID", "A unique id per row. Without one, a stable id is derived from the text, so "
                                      "re-importing the same file still skips every row already imported."),
    ("language_column", "Language", "Language code or name, up to 20 characters."),
    ("date_column", "Submission date", "Stored as given (up to 50 characters)."),
    ("section_column", "Policy section", "A section heading or number from the current policy document."),
]


def page() -> None:
    api = state.client()
    pid = state.selected_pid()
    ui.header("Data imports", "Import comments you collected elsewhere, from a CSV file with any column names.",
              eyebrow="Manage")
    if pid is None:
        ui.empty("Create or select a consultation first.")
        return
    c = state.call(api.consultation, pid)
    if c is None:
        return
    st.caption(f"Importing into consultation #{pid} · {c['title']}")

    n = st.session_state.get("x_imp_n", 0)
    f = st.file_uploader("CSV file", type=["csv", "tsv", "txt"], key=f"x_imp_file_{pid}_{n}",
                         help="UTF-8 or Windows/Latin-1; comma, semicolon, tab or pipe separated; first row = column names. "
                              "From Excel: File → Save As → CSV UTF-8.")
    if f is not None:
        _mapping(api, pid, f, n)
    result = st.session_state.get(f"x_imp_result_{pid}")
    if result:
        _result(result)
    _history(api, pid)


def _mapping(api, pid: int, f, n: int) -> None:
    cache_key = f"x_imp_preview_{pid}_{n}_{f.name}_{f.size}"
    if cache_key not in st.session_state:
        st.session_state[cache_key] = state.call(api.preview_dataset, pid, f.name, f.getvalue())
    prev = st.session_state[cache_key]
    if not prev:
        return
    st.subheader("1 · Preview")
    ui.show_badges(ui.kv("Rows", f"{prev['row_count']:,}"), ui.kv("Columns", len(prev["columns"])),
                   ui.kv("Encoding", prev["encoding"]), ui.kv("Separator", prev["delimiter"]))
    st.dataframe(pd.DataFrame(prev["sample_rows"], columns=prev["columns"]), hide_index=True, width="stretch")
    st.caption("First rows, cells shortened. Blank cells per column: " +
               ", ".join(f"{k} {v}" for k, v in prev["blank_counts"].items()))

    st.subheader("2 · Map columns")
    sugg = prev["suggested_mapping"]
    options = [""] + prev["columns"]
    mapping: dict[str, str] = {}
    cols = st.columns(len(FIELDS))
    for col, (field, label, help_text) in zip(cols, FIELDS):
        default = sugg.get(field) or ""
        mapping[field] = col.selectbox(label, options, index=options.index(default) if default in options else 0,
                                       key=f"x_map_{field}_{n}", help=help_text,
                                       format_func=lambda v: "— not in file —" if not v else v)
    mapping["dataset_label"] = st.text_input(
        "Dataset name", value=f.name.rsplit(".", 1)[0][:100], key=f"x_map_label_{n}",
        help="Recorded as each comment's source dataset. Keep the same name when re-importing the same data.")
    chosen = [v for k, v in mapping.items() if k != "dataset_label" and v]
    if len(chosen) != len(set(chosen)):
        st.error("Each file column can be mapped to one field only.")
        return
    if not mapping["text_column"]:
        st.warning("Choose the column that contains the comment text.")
        return

    st.subheader("3 · Import")
    if st.button(f"Import {prev['row_count']:,} rows", type="primary", icon=":material/upload:"):
        with st.spinner("Importing…"):
            res = state.call(api.import_dataset, pid, f.name, f.getvalue(), mapping)
        if res:
            st.session_state[f"x_imp_result_{pid}"] = res
            st.session_state["x_imp_n"] = n + 1
            st.rerun()


def _result(r: dict) -> None:
    st.subheader("Import result")
    m = st.columns(5)
    m[0].metric("Rows read", r["total_rows"], border=True)
    m[1].metric("New comments", r["created_count"], border=True)
    m[2].metric("Merged (identical text)", r["incremented_count"], border=True,
                help="Rows whose text matches an existing comment: counted as another submission of it.")
    m[3].metric("Already imported", r["skipped_already_imported_count"], border=True,
                help="Rows whose dataset + record id were imported before; skipped so nothing is duplicated.")
    m[4].metric("Rejected", r["error_count"], border=True)
    if r["errors"]:
        st.dataframe(pd.DataFrame(r["errors"]).rename(columns={"row_number": "Line", "message": "Problem",
                                                                "text_snippet": "Start of text"}),
                     hide_index=True, width="stretch")
        if r["error_count"] > len(r["errors"]):
            st.caption(f"Showing the first {len(r['errors'])} of {r['error_count']} rejected rows.")
    st.caption("New comments are not analysed yet: run the analysis on the Analysis page.")


def _history(api, pid: int) -> None:
    runs = state.call(api.import_runs, pid) or []
    st.subheader("Import history")
    if not runs:
        ui.empty("Nothing imported into this consultation yet.")
        return
    st.dataframe(pd.DataFrame([{
        "Run": r["id"], "When": ui.when(r["started_at"]), "File": r["source_label"], "By": r.get("requested_by") or "",
        "Type": r["import_type"], "Rows": r["total_rows"], "New": r["created_count"], "Merged": r["updated_count"],
        "Already imported": r["skipped_count"], "Rejected": r["error_count"],
        "Text column": ((r.get("options") or {}).get("mapping") or {}).get("text_column", ""),
    } for r in runs]), hide_index=True, width="stretch")
