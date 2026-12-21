"""Inter-annotator agreement, adjudication sheet, and the verified training-label file.

    # 1. after BOTH annotators have finished the same batch (independently)
    python -m ml.indian_stance.agreement measure --a <A sheets...> --b <B sheets...> --out-dir <private folder>
    # 2. the adjudicator fills adjudication_sheet.csv (adjudicated_* columns + adjudicator_id)
    # 3. build the training file: agreed items + adjudicated items; exclusions are dropped
    python -m ml.indian_stance.agreement build-labels --a ... --b ... --adjudication <filled sheet> --out <labels.csv>

A "decision" is the stance label, or EXCLUDE:<code> when an exclusion code was used instead. Agreement is measured
on decisions (Cohen's kappa with a bootstrap 95% CI) and, separately, on the four stance classes where both gave one.
Items both annotators agreed on but either flagged needs_review = yes also go to adjudication.

Nothing here invents a label: every training row traces to two human annotations, plus a named adjudicator
where they disagreed. Outputs containing text must not be written where git could track them.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score, confusion_matrix

from ml.indian_stance.annotation_schema import EXCLUSION_CODES, STANCE_LABELS, UNCLEAR_REASONS, validate_label_row
from ml.indian_stance.common import REPO_ROOT, sha256_file, sha256_text, utc_now, write_csv, write_json
from ml.indian_stance.data_loader import HUMAN_LABEL_SOURCE, LabelValidationError, load_labelled
from ml.indian_stance.materialize_text import PHASE_COLUMN, is_gitignored

ADJ_COLUMNS = ["item_id", "reason_for_adjudication", "display_text",
               "a_decision", "a_unclear_reason", "a_confidence", "a_rationale",
               "b_decision", "b_unclear_reason", "b_confidence", "b_rationale",
               "adjudicated_stance", "adjudicated_exclusion_code", "adjudicated_unclear_reason", "adjudicator_id",
               "adjudication_note"]
LABEL_COLUMNS = ["item_id", "source", "text", "stance", "unclear_reason", "label_source", "adjudication_status",
                 "annotator_ids", "adjudicator_id", "text_group_id", "author_group_id", "split", "annotation_phase"]
BOOTSTRAP = 1000
SEED = 20261114


class AgreementError(RuntimeError):
    pass


def _private(path: Path) -> None:
    p = Path(path).resolve()
    if p.is_relative_to(REPO_ROOT) and not is_gitignored(p if p.suffix == "" else p.parent):
        raise AgreementError(f"{p} is inside the repository but not gitignored; annotation outputs are private")


def decision(r) -> str:
    return r["stance"] if r["stance"] else f"EXCLUDE:{r['exclusion_code']}"


def load_side(paths: list[Path], side: str) -> pd.DataFrame:
    if not paths:
        raise AgreementError(f"no sheets given for annotator side {side}")
    frames = [pd.read_csv(p, dtype=str, keep_default_na=False, encoding="utf-8-sig") for p in paths]
    df = pd.concat(frames, ignore_index=True)
    df = df.apply(lambda s: s.astype(str).str.strip())
    if df.item_id.duplicated().any():
        raise AgreementError(f"side {side}: item_id repeated across sheets, e.g. {sorted(set(df.item_id[df.item_id.duplicated()]))[:3]}")
    kind = df.source.iloc[0]
    bad = []
    for r in df.to_dict("records"):
        for p in validate_label_row(r, kind):
            bad.append(f"{r['item_id']}: {p}")
    if bad:
        raise AgreementError(f"side {side}: {len(bad)} invalid annotation(s); run validate_annotations first. "
                             f"First: {bad[:3]}")
    df["annotated"] = (df.stance != "") | (df.exclusion_code != "")
    df["decision"] = [decision(r) if a else "" for r, a in zip(df.to_dict("records"), df.annotated)]
    return df


def pair(a_paths, b_paths) -> tuple[pd.DataFrame, dict]:
    A, B = load_side(a_paths, "A"), load_side(b_paths, "B")
    ida = set(A.annotator_id[A.annotated]) - {""}
    idb = set(B.annotator_id[B.annotated]) - {""}
    if ida & idb:
        raise AgreementError(f"annotator_id {sorted(ida & idb)} appears on both sides; the two annotations must come "
                             "from different people")
    if A.source.nunique() != 1 or B.source.nunique() != 1 or A.source.iloc[0] != B.source.iloc[0]:
        raise AgreementError("both sides must be sheets of the same single source")
    m = A.merge(B, on="item_id", suffixes=("_a", "_b"))
    both = m[m.annotated_a & m.annotated_b].copy()
    if "display_text_a" in both.columns:
        diff = both.display_text_a.map(sha256_text) != both.display_text_b.map(sha256_text)
        if diff.any():
            raise AgreementError(f"{int(diff.sum())} item(s) show different text to A and B (e.g. "
                                 f"{both.item_id[diff].tolist()[:3]}); both must annotate the same redacted text")
    coverage = {"items_a": int(A.annotated.sum()), "items_b": int(B.annotated.sum()), "items_both": int(len(both)),
                "only_a": int((m.annotated_a & ~m.annotated_b).sum()), "only_b": int((~m.annotated_a & m.annotated_b).sum()),
                "annotators_a": sorted(ida), "annotators_b": sorted(idb)}
    return both, coverage


def _kappa(a, b) -> float | None:
    if len(a) == 0 or (len(set(a)) == 1 and set(a) == set(b)):
        return None  # undefined when one category only
    k = cohen_kappa_score(a, b)
    return None if np.isnan(k) else round(float(k), 4)


def _kappa_ci(a, b) -> list | None:
    a, b = np.asarray(a), np.asarray(b)
    if len(a) < 10:
        return None
    rng = np.random.default_rng(SEED)
    ks = []
    for _ in range(BOOTSTRAP):
        i = rng.integers(0, len(a), len(a))
        k = _kappa(a[i], b[i])
        if k is not None:
            ks.append(k)
    return [round(float(np.percentile(ks, 2.5)), 4), round(float(np.percentile(ks, 97.5)), 4)] if ks else None


def agreement_stats(both: pd.DataFrame) -> dict:
    a, b = both.decision_a.tolist(), both.decision_b.tolist()
    cats = sorted(set(a) | set(b), key=lambda c: (c.startswith("EXCLUDE"), STANCE_LABELS.index(c) if c in STANCE_LABELS else 9, c))
    specific = {}
    for c in cats:
        na, nb = a.count(c), b.count(c)
        agree = sum(1 for x, y in zip(a, b) if x == y == c)
        specific[c] = {"a_count": na, "b_count": nb, "agreed": agree,
                       "specific_agreement": round(2 * agree / (na + nb), 4) if na + nb else None}
    st = both[both.stance_a.isin(STANCE_LABELS) & both.stance_b.isin(STANCE_LABELS)]
    uu = both[(both.stance_a == "Unclear") & (both.stance_b == "Unclear")]
    return {"n_items": len(a), "observed_agreement": round(float(np.mean([x == y for x, y in zip(a, b)])), 4) if a else None,
            "cohen_kappa_decisions": _kappa(a, b), "cohen_kappa_decisions_95ci_bootstrap": _kappa_ci(a, b),
            "stance_only": {"n_items": int(len(st)), "cohen_kappa": _kappa(st.stance_a.tolist(), st.stance_b.tolist()),
                            "cohen_kappa_95ci_bootstrap": _kappa_ci(st.stance_a.tolist(), st.stance_b.tolist())},
            "unclear_reason_agreement_when_both_unclear": round(float((uu.unclear_reason_a == uu.unclear_reason_b).mean()), 4) if len(uu) else None,
            "per_category": specific,
            "confusion_a_rows_b_cols": {"labels_order": cats, "matrix": confusion_matrix(a, b, labels=cats).tolist() if a else []}}


def needs_adjudication(both: pd.DataFrame) -> pd.Series:
    disagree = both.decision_a != both.decision_b
    flagged = (both.needs_review_a == "yes") | (both.needs_review_b == "yes")
    return pd.Series(np.where(disagree, "DISAGREEMENT", np.where(flagged, "NEEDS_REVIEW_FLAG", "")), index=both.index)


def measure(a_paths, b_paths, out_dir: Path) -> dict:
    _private(out_dir)
    both, coverage = pair(a_paths, b_paths)
    if both.empty:
        raise AgreementError("no item has been annotated by both A and B yet")
    stats = agreement_stats(both)
    reason = needs_adjudication(both)
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists; agreement outputs are write-once")
    out_dir.mkdir(parents=True)
    sel = both[reason != ""]
    g = lambda col: sel[col] if col in sel.columns else ""
    adj = pd.DataFrame({"item_id": sel.item_id, "reason_for_adjudication": reason[reason != ""],
                        "display_text": g("display_text_a"),
                        "a_decision": sel.decision_a, "a_unclear_reason": sel.unclear_reason_a, "a_confidence": sel.confidence_a,
                        "a_rationale": sel.rationale_a, "b_decision": sel.decision_b, "b_unclear_reason": sel.unclear_reason_b,
                        "b_confidence": sel.confidence_b, "b_rationale": sel.rationale_b})
    for c in ADJ_COLUMNS[11:]:
        adj[c] = ""
    write_csv(out_dir / "adjudication_sheet.csv", adj[ADJ_COLUMNS].to_dict("records"), ADJ_COLUMNS)
    summary = {"created_utc": utc_now(), "coverage": coverage, "agreement": stats,
               "adjudication": {"items": int(len(adj)), "by_reason": adj.reason_for_adjudication.value_counts().to_dict()},
               "inputs": {"a": {str(p): sha256_file(p) for p in a_paths}, "b": {str(p): sha256_file(p) for p in b_paths}},
               "contains_text": "adjudication_sheet.csv only"}
    write_json(out_dir / "agreement.json", summary)
    (out_dir / "agreement.md").write_text(render_md(summary), encoding="utf-8")
    return summary


def render_md(s: dict) -> str:
    a, c = s["agreement"], s["coverage"]
    L = ["# Inter-annotator agreement", "", f"Items annotated by both: **{c['items_both']}** "
         f"(A only {c['only_a']}, B only {c['only_b']}). Annotators: A {c['annotators_a']}, B {c['annotators_b']}.", "",
         f"- Observed agreement (decisions): **{a['observed_agreement']}**",
         f"- Cohen's kappa (decisions): **{a['cohen_kappa_decisions']}**, bootstrap 95% CI {a['cohen_kappa_decisions_95ci_bootstrap']}",
         f"- Cohen's kappa (four stance classes, items where both gave a stance; n = {a['stance_only']['n_items']}): "
         f"**{a['stance_only']['cohen_kappa']}**, 95% CI {a['stance_only']['cohen_kappa_95ci_bootstrap']}",
         f"- Unclear-reason agreement when both said Unclear: {a['unclear_reason_agreement_when_both_unclear']}", "",
         "| Category | A | B | Agreed | Specific agreement |", "|---|---|---|---|---|"]
    L += [f"| {k} | {v['a_count']} | {v['b_count']} | {v['agreed']} | {v['specific_agreement']} |" for k, v in a["per_category"].items()]
    cm = a["confusion_a_rows_b_cols"]
    L += ["", "Confusion (rows = A, columns = B):", "", "| A \\ B | " + " | ".join(cm["labels_order"]) + " |",
          "|---" * (len(cm["labels_order"]) + 1) + "|"]
    L += [f"| {lab} | " + " | ".join(map(str, row)) + " |" for lab, row in zip(cm["labels_order"], cm["matrix"])]
    L += ["", f"Items sent to adjudication: {s['adjudication']['items']} {s['adjudication']['by_reason']}", "",
          "_Counts only. Small samples (e.g. a 49-item pilot) give wide intervals: use them to fix the codebook, "
          "not as a final reliability figure._", ""]
    return "\n".join(L)


def _validate_adjudication(r: dict) -> list[str]:
    st, ex, ur = r["adjudicated_stance"], r["adjudicated_exclusion_code"], r["adjudicated_unclear_reason"]
    p = []
    if bool(st) == bool(ex):
        p.append("exactly one of adjudicated_stance / adjudicated_exclusion_code")
    if st and st not in STANCE_LABELS:
        p.append(f"adjudicated_stance '{st}' not in {list(STANCE_LABELS)}")
    if ex and ex not in EXCLUSION_CODES:
        p.append(f"adjudicated_exclusion_code '{ex}' not in {list(EXCLUSION_CODES)}")
    if st == "Unclear" and ur not in UNCLEAR_REASONS:
        p.append("Unclear needs adjudicated_unclear_reason")
    if st != "Unclear" and ur:
        p.append("adjudicated_unclear_reason only with Unclear")
    if not r["adjudicator_id"]:
        p.append("adjudicator_id required")
    return p


def build_labels(a_paths, b_paths, adjudication, out: Path, exclude_phases=(), provenance=()) -> dict:
    """adjudication: None, one path, or a list of paths (one filled sheet per batch). provenance: completed
    annotation_provenance.csv file(s), one per annotator; an item any of them does not record as HUMAN_INDEPENDENT
    is left out."""
    _private(out)
    out = Path(out)
    if out.exists():
        raise FileExistsError(f"{out} already exists; label files are write-once")
    both, coverage = pair(a_paths, b_paths)
    reason = needs_adjudication(both)
    adj_paths = [] if not adjudication else [Path(p) for p in (adjudication if isinstance(adjudication, (list, tuple)) else [adjudication])]
    adj = {}
    for ap_ in adj_paths:
        sheet = pd.read_csv(ap_, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        if list(sheet.columns) != ADJ_COLUMNS:
            raise AgreementError(f"{ap_.name}: adjudication sheet columns changed; expected {ADJ_COLUMNS}")
        for r in sheet.apply(lambda s: s.astype(str).str.strip()).to_dict("records"):
            if r["item_id"] in adj:
                raise AgreementError(f"{r['item_id']} appears in more than one adjudication sheet")
            adj[r["item_id"]] = r
    need = set(both.item_id[reason != ""])
    missing = sorted(need - set(adj))
    problems = {i: _validate_adjudication(adj[i]) for i in need & set(adj)}
    problems = {k: v for k, v in problems.items() if v}
    if missing or problems:
        raise AgreementError(f"{len(missing)} item(s) needing adjudication are missing from the sheet and "
                             f"{len(problems)} are incomplete/invalid (e.g. {(missing + list(problems))[:3]}: "
                             f"{list(problems.values())[:1]}); every disagreement needs a human adjudication")
    source = both.source_a.iloc[0]
    phase_col = PHASE_COLUMN[source] + "_a"
    rows, dropped = [], {"excluded_by_code": 0, "excluded_phase": 0}
    not_human: set[str] = set()
    if provenance:
        from ml.indian_stance.stance_audit import HUMAN, UnsupportedDesign, read_provenance

        try:
            not_human = {i for p in provenance for i, m in read_provenance(Path(p), both.item_id).items() if m != HUMAN}
        except UnsupportedDesign as e:
            raise AgreementError(str(e)) from e
        dropped["not_recorded_as_independent"] = 0
    for r, why in zip(both.to_dict("records"), reason):
        if r["item_id"] in not_human:
            dropped["not_recorded_as_independent"] += 1
            continue
        if r.get(phase_col, "") in exclude_phases:
            dropped["excluded_phase"] += 1
            continue
        if why:
            j = adj[r["item_id"]]
            stance, ur, status, adjudicator = j["adjudicated_stance"], j["adjudicated_unclear_reason"], "adjudicated", j["adjudicator_id"]
        else:
            stance, ur, status, adjudicator = r["stance_a"], r["unclear_reason_a"], "agreed", ""
            if stance == "Unclear" and r["unclear_reason_a"] != r["unclear_reason_b"]:
                ur = ""  # both said Unclear for different reasons: keep the class, leave the reason unresolved
        if not stance:
            dropped["excluded_by_code"] += 1
            continue
        text = r.get("display_text_a", "")
        if not text.strip():
            raise AgreementError(f"{r['item_id']} has a stance but no display_text; labels need the text annotators saw")
        if source == "mygov":
            group, author, split = r["normalised_text_sha256_a"], "", ""
        else:
            group, author = r.get("masked_text_group_a") or sha256_text(text), r.get("author_pseudo_id_a", "")
            split = "locked_test" if r.get("study_split_a") == "test" else ""
        rows.append({"item_id": r["item_id"], "source": source, "text": text, "stance": stance, "unclear_reason": ur,
                     "label_source": HUMAN_LABEL_SOURCE, "adjudication_status": status,
                     "annotator_ids": f"{r['annotator_id_a']};{r['annotator_id_b']}", "adjudicator_id": adjudicator,
                     "text_group_id": group, "author_group_id": author, "split": split,
                     "annotation_phase": r.get(phase_col, "")})
    if not rows:
        raise AgreementError("no stance-labelled items to write")
    out.parent.mkdir(parents=True, exist_ok=True)
    write_csv(out, rows, LABEL_COLUMNS)
    try:
        load_labelled(out)  # the file must pass the same checks training applies
    except LabelValidationError:
        out.unlink()
        raise
    df = pd.DataFrame(rows)
    summary = {"created_utc": utc_now(), "output": str(out), "sha256": sha256_file(out), "rows": len(rows),
               "by_stance": df.stance.value_counts().reindex(STANCE_LABELS, fill_value=0).astype(int).to_dict(),
               "by_status": df.adjudication_status.value_counts().to_dict(), "dropped": dropped, "coverage": coverage,
               "inputs": {"a": {str(p): sha256_file(p) for p in a_paths}, "b": {str(p): sha256_file(p) for p in b_paths},
                          "adjudication": {str(p): sha256_file(p) for p in adj_paths},
                          "provenance": {str(p): sha256_file(Path(p)) for p in provenance}}}
    write_json(out.with_suffix(".manifest.json"), summary)
    return summary


# ---- label-only comparison: two files that each hold just item_id + one stance-label column ----------------
#
#   python -m ml.indian_stance.agreement compare-labels --a <A.csv> --a-label-col human_label \
#       --b <B.csv> --b-label-col stance --expect-n 49 --out reports/<name>.md [--note "..."]
#
# Reads ONLY item_id and the named label column (comment text is never loaded). Matches strictly on item_id;
# normalises letter case only; refuses duplicates, missing/extra IDs, blank or unknown labels. Does not
# adjudicate, does not modify inputs (hashes are checked before and after), writes aggregates only.

CANONICAL_STANCE = {lab.lower(): lab for lab in STANCE_LABELS}
THRESHOLD_NOTE = 0.6   # the project's suggested pilot rule of thumb (docs/ML_TRAINING_GUIDE.md), not a standard


def _display_path(p: Path) -> str:
    p = Path(p).resolve()
    la = os.environ.get("LOCALAPPDATA")
    if la and p.is_relative_to(Path(la).resolve()):
        return "%LOCALAPPDATA%\\" + str(p.relative_to(Path(la).resolve()))
    if p.is_relative_to(REPO_ROOT):
        return p.relative_to(REPO_ROOT).as_posix()
    return str(p)


def read_label_column(path: Path, label_col: str) -> tuple[pd.DataFrame, list[str]]:
    """Return (item_id + label frame, the file's header). Only those two columns are ever read."""
    path = Path(path)
    if not path.is_file():
        raise AgreementError(f"file not found: {path}")
    header = [str(c) for c in pd.read_csv(path, nrows=0, encoding="utf-8-sig").columns]
    missing = [c for c in ("item_id", label_col) if c not in header]
    if missing:
        raise AgreementError(f"{path.name} is missing required column(s) {missing}")
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig", usecols=["item_id", label_col])
    return df.rename(columns={label_col: "label"})[["item_id", "label"]], header


def _normalise_case(df: pd.DataFrame, side: str) -> tuple[pd.Series, list[str], int]:
    out, problems, changed = [], [], 0
    for item, v in zip(df.item_id, df.label):
        canon = CANONICAL_STANCE.get(v.lower())
        if canon is None:
            if v.strip() == "":
                why = "blank label"
            elif v.strip().lower() in CANONICAL_STANCE:
                why = "label has leading/trailing whitespace (only letter case is normalised)"
            else:
                why = f"'{v}' is not a stance label" if len(v) <= 20 else "value is not a stance label (long value not shown)"
            problems.append(f"{side} {item}: {why}")
        else:
            changed += canon != v
        out.append(canon)
    return pd.Series(out, index=df.index), problems, changed


def label_agreement(a: list[str], b: list[str]) -> dict:
    """Agreement statistics for two aligned lists of canonical stance labels (A = reference for P/R)."""
    labels = list(STANCE_LABELS)
    n = len(a)
    cm = confusion_matrix(a, b, labels=labels)            # rows = A, columns = B
    row, col, diag = cm.sum(axis=1), cm.sum(axis=0), np.diag(cm)
    po = float(diag.sum() / n)
    pe = float((row * col).sum() / n ** 2)
    kappa = _kappa(a, b)
    formula = round((po - pe) / (1 - pe), 4) if pe < 1 else None
    min_disagree = int(n - np.minimum(row, col).sum())
    po_max = 1 - min_disagree / n
    per_class = {}
    for i, lab in enumerate(labels):
        f1 = 2 * diag[i] / (row[i] + col[i]) if row[i] + col[i] else None
        per_class[lab] = {"a_count": int(row[i]), "b_count": int(col[i]), "agreed": int(diag[i]),
                          "specific_agreement": None if f1 is None else round(float(f1), 4),
                          "precision_b_vs_a": round(float(diag[i] / col[i]), 4) if col[i] else None,
                          "recall_b_vs_a": round(float(diag[i] / row[i]), 4) if row[i] else None,
                          "f1_b_vs_a": None if f1 is None else round(float(f1), 4)}
    defined = [v["f1_b_vs_a"] for v in per_class.values() if v["f1_b_vs_a"] is not None]
    pairs = [(x, y) for x, y in zip(a, b) if x != y]
    order = lambda t: tuple(labels.index(x) for x in t)
    directed = Counter(pairs)
    undirected = Counter(tuple(sorted(p, key=labels.index)) for p in pairs)
    return {
        "n": n, "observed_agreement": round(po, 4), "agreements": int(diag.sum()), "chance_agreement": round(pe, 4),
        "cohen_kappa": kappa,
        "kappa_formula_check": None if formula is None or kappa is None else abs(formula - kappa) < 1e-3,
        "cohen_kappa_95ci_bootstrap": _kappa_ci(a, b), "bootstrap": {"resamples": BOOTSTRAP, "seed": SEED,
                                                                    "method": "percentile, items resampled with replacement"},
        "kappa_max_given_marginals": round((po_max - pe) / (1 - pe), 4) if pe < 1 else None,
        "min_disagreements_given_marginals": min_disagree,
        "confusion_a_rows_b_cols": {"labels_order": labels, "matrix": cm.tolist()},
        "per_class": per_class, "mean_specific_agreement": round(float(np.mean(defined)), 4) if defined else None,
        "disagreements": {"total": len(pairs),
                          "a_to_b": [{"a": x, "b": y, "count": c} for (x, y), c in
                                     sorted(directed.items(), key=lambda kv: (-kv[1], order(kv[0])))],
                          "unordered": [{"pair": f"{x} / {y}", "count": c} for (x, y), c in
                                        sorted(undirected.items(), key=lambda kv: (-kv[1], order(kv[0])))]}}


def compare_labels(a_path: Path, a_col: str, b_path: Path, b_col: str, expect_n: int | None = None) -> dict:
    a_path, b_path = Path(a_path), Path(b_path)
    before = {"A": sha256_file(a_path) if a_path.is_file() else None, "B": sha256_file(b_path) if b_path.is_file() else None}
    A, a_header = read_label_column(a_path, a_col)
    B, b_header = read_label_column(b_path, b_col)
    problems = []
    for side, df in (("A", A), ("B", B)):
        if (df.item_id == "").any():
            problems.append(f"{side}: {int((df.item_id == '').sum())} row(s) with blank item_id")
        dup = sorted(set(df.item_id[df.item_id.duplicated(keep=False)]))
        if dup:
            problems.append(f"{side}: duplicate item_id(s) {dup[:5]}")
    only_a, only_b = sorted(set(A.item_id) - set(B.item_id)), sorted(set(B.item_id) - set(A.item_id))
    if only_a:
        problems.append(f"{len(only_a)} item_id(s) in A but not in B, e.g. {only_a[:5]}")
    if only_b:
        problems.append(f"{len(only_b)} item_id(s) in B but not in A, e.g. {only_b[:5]}")
    if problems:
        raise AgreementError("records cannot be matched strictly by item_id: " + "; ".join(problems))
    A["canon"], pa, ca = _normalise_case(A, "A")
    B["canon"], pb, cb = _normalise_case(B, "B")
    if pa or pb:
        raise AgreementError(f"{len(pa) + len(pb)} invalid label(s): " + "; ".join((pa + pb)[:6]))
    m = A.merge(B, on="item_id", suffixes=("_a", "_b"), validate="one_to_one").sort_values("item_id")
    if expect_n is not None and len(m) != expect_n:
        raise AgreementError(f"expected exactly {expect_n} matched items, found {len(m)}")
    stats = label_agreement(m.canon_a.tolist(), m.canon_b.tolist())
    after = {"A": sha256_file(a_path), "B": sha256_file(b_path)}
    if after != before:
        raise AgreementError("an input file changed while it was being read; results discarded")
    meta_cols = ("annotator_id", "confidence", "rationale", "unclear_reason", "exclusion_code")
    return {"created_utc": utc_now(), "inputs": {
                side: {"path": _display_path(p), "label_column": col, "rows": int(len(df)), "sha256": before[side],
                       "unchanged_after_analysis": before[side] == after[side], "columns_read": ["item_id", col],
                       "raw_label_values": df.label.value_counts().to_dict(), "case_normalised_rows": int(c),
                       "annotation_metadata_columns_present": [x for x in meta_cols if x in hdr]}
                for side, p, col, df, c, hdr in (("A", a_path, a_col, A, ca, a_header), ("B", b_path, b_col, B, cb, b_header))},
            "matching": {"matched_items": int(len(m)), "unique_ids_a": int(A.item_id.nunique()),
                         "unique_ids_b": int(B.item_id.nunique()), "missing_in_a": 0, "missing_in_b": 0,
                         "duplicates": 0, "item_ids": m.item_id.tolist()},
            "agreement": stats}


def _band(k: float | None) -> str:
    if k is None:
        return "undefined"
    if k < 0:
        return "poor (below chance)"
    for hi, name in ((0.20, "slight"), (0.40, "fair"), (0.60, "moderate"), (0.80, "substantial")):
        if k <= hi:
            return name
    return "almost perfect"


def _ids_compact(ids: list[str]) -> str:
    try:
        nums = [int(i.split("-")[1]) for i in ids]
        if nums == list(range(nums[0], nums[0] + len(nums))):
            return f"{ids[0]} … {ids[-1]} (contiguous, {len(ids)} IDs)"
    except (IndexError, ValueError):
        pass
    return ", ".join(ids)


def render_label_report(res: dict, title: str, notes: list[str] | None = None) -> str:
    g, A, B, mt = res["agreement"], res["inputs"]["A"], res["inputs"]["B"], res["matching"]
    k, ci = g["cohen_kappa"], g["cohen_kappa_95ci_bootstrap"]
    f = lambda v: "n/a" if v is None else f"{v:.3f}"
    L = [f"# {title}", "",
         "**Analysis only.** No label was changed, no disagreement was adjudicated, no model was trained. "
         "Aggregate figures only: no comment text, no item-level labels.", "",
         f"Generated {res['created_utc']} by `python -m ml.indian_stance.agreement compare-labels`.", "",
         "## 1. Inputs", "", "| | Annotator A | Annotator B |", "|---|---|---|",
         f"| File | `{A['path']}` | `{B['path']}` |",
         f"| Label column | `{A['label_column']}` | `{B['label_column']}` |",
         f"| Rows | {A['rows']} | {B['rows']} |",
         f"| SHA-256 | `{A['sha256']}` | `{B['sha256']}` |",
         f"| Unchanged after analysis | {'yes' if A['unchanged_after_analysis'] else 'NO'} | "
         f"{'yes' if B['unchanged_after_analysis'] else 'NO'} |",
         f"| Columns read | `item_id`, `{A['label_column']}` | `item_id`, `{B['label_column']}` |",
         f"| Raw label values | {A['raw_label_values']} | {B['raw_label_values']} |",
         f"| Rows whose letter case was normalised | {A['case_normalised_rows']} | {B['case_normalised_rows']} |", "",
         "## 2. Matching (strictly by `item_id`)", "",
         f"- Matched items: **{mt['matched_items']}**; unique IDs A {mt['unique_ids_a']}, B {mt['unique_ids_b']}; "
         f"missing in A {mt['missing_in_a']}, missing in B {mt['missing_in_b']}; duplicates {mt['duplicates']}.",
         f"- IDs: {_ids_compact(mt['item_ids'])}.",
         "- All labels are one of Support / Oppose / Neutral / Unclear after letter-case normalisation; "
         "no other mapping was applied.", "",
         "## 3. Headline agreement", "", "| Measure | Value |", "|---|---|",
         f"| Items | {g['n']} |",
         f"| Observed agreement | **{f(g['observed_agreement'])}** ({g['agreements']}/{g['n']}) |",
         f"| Chance agreement (from the two label distributions) | {f(g['chance_agreement'])} |",
         f"| Cohen's κ | **{f(k)}** |",
         f"| 95% CI for κ (bootstrap, {g['bootstrap']['resamples']} resamples, seed {g['bootstrap']['seed']}, "
         f"percentile) | **{'n/a' if ci is None else f'{ci[0]:.3f} to {ci[1]:.3f}'}** |",
         f"| Highest κ possible given each annotator's label frequencies (κ_max) | {f(g['kappa_max_given_marginals'])} |",
         f"| Mean per-class specific agreement (= macro-F1 of B against A) | {f(g['mean_specific_agreement'])} |", "",
         "## 4. Confusion matrix (rows = A, columns = B)", "",
         "| A \\ B | " + " | ".join(g["confusion_a_rows_b_cols"]["labels_order"]) + " | A total |",
         "|---" * (len(STANCE_LABELS) + 2) + "|"]
    cm = g["confusion_a_rows_b_cols"]["matrix"]
    for lab, r in zip(STANCE_LABELS, cm):
        L.append(f"| **{lab}** | " + " | ".join(str(v) for v in r) + f" | {sum(r)} |")
    L += ["| **B total** | " + " | ".join(str(sum(r[j] for r in cm)) for j in range(len(STANCE_LABELS))) + f" | {g['n']} |",
          "", "## 5. Per-class agreement", "",
          "Specific agreement = 2 × agreed / (A count + B count). Precision and recall treat A as the reference "
          "(swap them to treat B as the reference); F1 equals specific agreement and is symmetric.", "",
          "| Class | A count | B count | Agreed | Specific agreement | Precision (B vs A) | Recall (B vs A) | F1 |",
          "|---|---|---|---|---|---|---|---|"]
    for lab, v in g["per_class"].items():
        L.append(f"| {lab} | {v['a_count']} | {v['b_count']} | {v['agreed']} | {f(v['specific_agreement'])} | "
                 f"{f(v['precision_b_vs_a'])} | {f(v['recall_b_vs_a'])} | {f(v['f1_b_vs_a'])} |")
    d = g["disagreements"]
    L += ["", "## 6. Disagreements", "", f"Total: **{d['total']}** of {g['n']} items "
          f"({d['total'] / g['n']:.1%}). Not adjudicated.", "", "| A said | B said | Items |", "|---|---|---|"]
    L += [f"| {x['a']} | {x['b']} | {x['count']} |" for x in d["a_to_b"]]
    L += ["", "By pair, ignoring direction: " + "; ".join(f"{x['pair']}: {x['count']}" for x in d["unordered"]) + ".", "",
          f"At least {g['min_disagreements_given_marginals']} of the {d['total']} disagreements follow from the two "
          "annotators using the labels with different frequencies (the row and column totals differ); "
          "the rest come from different labels on items where the frequencies alone would allow agreement.", "",
          "## 7. Interpretation", ""]
    n = g["n"]
    L.append(f"- κ = {f(k)} is **{_band(k)}** agreement on the Landis & Koch (1977) descriptive scale "
             "(0.41–0.60 moderate, 0.61–0.80 substantial). These bands are conventions, not tests.")
    if ci is not None:
        L.append(f"- The 95% interval runs from {ci[0]:.3f} ({_band(ci[0])}) to {ci[1]:.3f} ({_band(ci[1])}). "
                 f"With {n} items the estimate is imprecise: the data are compatible with anything in that range.")
        if ci[0] >= THRESHOLD_NOTE:
            verdict = (f"the whole interval is at or above the project's suggested pilot threshold of κ ≥ {THRESHOLD_NOTE}")
        elif ci[1] < THRESHOLD_NOTE:
            verdict = (f"the whole interval is below the project's suggested pilot threshold of κ ≥ {THRESHOLD_NOTE}: "
                       "agreement is below that threshold")
        else:
            verdict = (f"the interval spans the project's suggested pilot threshold of κ ≥ {THRESHOLD_NOTE}, so this pilot "
                       "does **not** establish that agreement meets it" + (" (the point estimate is below it)"
                                                                           if k is not None and k < THRESHOLD_NOTE else ""))
        L.append(f"- Against the threshold: {verdict}.")
    if g["chance_agreement"] >= 0.3 and k is not None and g["observed_agreement"] - k >= 0.1:
        L.append(f"- Observed agreement ({f(g['observed_agreement'])}) is well above κ because chance agreement is "
                 f"high ({f(g['chance_agreement'])}): both annotators used some labels far more than others, so raw "
                 "percentage agreement overstates reliability.")
    L += ["- Use this pilot to revise the codebook at the confusion pairs in §6, then re-measure on new items. "
          "It is not a final reliability figure.", "", "## 8. Limitations", "",
          f"- Small sample ({n} items, one consultation). Per-class figures for rare classes rest on very few items.",
          "- Only the four stance labels were compared. Exclusion codes, `unclear_reason`, confidence and rationale "
          "were not part of either file's label column and are not assessed."]
    for side, v in (("A", A), ("B", B)):
        if not v["annotation_metadata_columns_present"]:
            L.append(f"- {side}'s file records no annotation metadata (annotator identity, confidence, rationale, "
                     "unclear reason or exclusion code). Who annotated, and whether the annotation was independent and "
                     "blind to the other annotator, cannot be verified from the file.")
    L += [f"- {x}" for x in (notes or [])]
    L.append("")
    return "\n".join(L)


def write_label_report(res: dict, out: Path, title: str, notes: list[str] | None = None) -> Path:
    out = Path(out)
    if out.exists():
        raise FileExistsError(f"{out} already exists; reports are write-once. Choose a new name.")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_label_report(res, title, notes), encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare-labels", help="agreement between two label columns (reads only item_id + label)")
    c.add_argument("--a", required=True)
    c.add_argument("--a-label-col", required=True)
    c.add_argument("--b", required=True)
    c.add_argument("--b-label-col", required=True)
    c.add_argument("--expect-n", type=int)
    c.add_argument("--out", required=True, help="aggregate-only Markdown report (write-once)")
    c.add_argument("--title", default="Inter-annotator agreement")
    c.add_argument("--note", action="append", default=[], help="context limitation to record in the report (repeatable)")
    for name in ("measure", "build-labels"):
        p = sub.add_parser(name)
        p.add_argument("--a", nargs="+", required=True, help="annotator A's finished sheet(s)")
        p.add_argument("--b", nargs="+", required=True, help="annotator B's finished sheet(s), same items")
        if name == "measure":
            p.add_argument("--out-dir", required=True)
        else:
            p.add_argument("--adjudication", nargs="*", default=[],
                           help="filled adjudication_sheet.csv file(s), one per batch (required if any item needs it)")
            p.add_argument("--out", required=True)
            p.add_argument("--exclude-phase", nargs="*", default=[], help="e.g. pilot_50 to leave pilot items out")
            p.add_argument("--provenance", nargs="*", default=[],
                           help="completed annotation_provenance.csv file(s); items not HUMAN_INDEPENDENT are left out")
    a = ap.parse_args(argv)
    if a.cmd == "compare-labels":
        try:
            res = compare_labels(Path(a.a), a.a_label_col, Path(a.b), a.b_label_col, a.expect_n)
            write_label_report(res, Path(a.out), a.title, a.note)
        except (AgreementError, FileExistsError, FileNotFoundError, ValueError) as e:
            print(f"[REFUSED] {e}", file=sys.stderr)
            return 2
        g = res["agreement"]
        print(json.dumps({"matched_items": res["matching"]["matched_items"], "observed_agreement": g["observed_agreement"],
                          "chance_agreement": g["chance_agreement"], "cohen_kappa": g["cohen_kappa"],
                          "ci95_bootstrap": g["cohen_kappa_95ci_bootstrap"], "kappa_max": g["kappa_max_given_marginals"],
                          "disagreements": g["disagreements"]["total"], "report": str(a.out),
                          "inputs_unchanged": all(v["unchanged_after_analysis"] for v in res["inputs"].values())}, indent=1))
        return 0
    A, B = [Path(p) for p in a.a], [Path(p) for p in a.b]
    try:
        if a.cmd == "measure":
            s = measure(A, B, Path(a.out_dir))
            print(json.dumps({"coverage": s["coverage"], "observed_agreement": s["agreement"]["observed_agreement"],
                              "cohen_kappa_decisions": s["agreement"]["cohen_kappa_decisions"],
                              "ci95": s["agreement"]["cohen_kappa_decisions_95ci_bootstrap"],
                              "adjudication": s["adjudication"]}, indent=1))
        else:
            s = build_labels(A, B, [Path(p) for p in a.adjudication], Path(a.out), tuple(a.exclude_phase),
                             tuple(a.provenance))
            print(json.dumps({k: s[k] for k in ("rows", "by_stance", "by_status", "dropped", "output")}, indent=1))
    except (AgreementError, LabelValidationError, FileExistsError, FileNotFoundError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
