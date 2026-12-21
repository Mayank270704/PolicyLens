"""Aggregate audit of a labelled MyGov stance sheet, and of what its labels can support.

    python -m ml.indian_stance.stance_audit --out reports/indian_stance_dataset_audit_v1.json

Everything is read-only and everything it returns is a count: no comment text, rationale, item id or annotator id.
`assert_aggregate_only` checks that before the JSON is written. The label rules are those of annotation_schema and
the provenance rules those of validate_annotations; passing them says the sheet is well formed, not that a label is
right. Lists of items go to private files instead (ml.indian_stance.annotation_review)."""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

from ml.indian_stance import annotation_schema as S
from ml.indian_stance.common import (REPO_ROOT, SourceError, jaccard, norm_text, resolve_source_root, sha256_file,
                                     sha256_text, token_set, write_json)
from ml.indian_stance.validate_annotations import check_provenance, check_structure, read_csv

ANNOTATIONS = REPO_ROOT / "data" / "annotations" / "indian"
SPRINT_SHEET = ANNOTATIONS / "mygov_sprint_250_v1" / "mygov_sprint_250_annotator_A.csv"
SPRINT_ITEMS = ANNOTATIONS / "mygov_sprint_250_v1" / "sprint_items.csv"
LABELLED = ANNOTATIONS / "mygov_sprint_250_A_v1" / "mygov_sprint_250_annotator_A_labelled.csv"

NEAR_DUPLICATE = 0.8                 # token-set Jaccard, the project's threshold
# Planning rules, not laws of statistics: below them a per-class score is too imprecise to act on.
MIN_TEST_PER_CLASS = 30              # 95% interval of about +/-17 points for a recall near 50%
MIN_TRAIN_PER_CLASS = 50             # before fine-tuning a transformer is worth the compute
TEST_FRACTION = 0.15                 # ml.indian_stance.splits default
HUMAN, AI, UNKNOWN = "HUMAN_INDEPENDENT", "AI_ASSISTED", "UNKNOWN"
METHODS = (HUMAN, AI, UNKNOWN)


class UnsupportedDesign(ValueError):
    """The labels cannot support the requested evaluation."""


class PrivacyError(RuntimeError):
    pass


# ---- descriptive counts ------------------------------------------------------------------------------------------

def decisions(df: pd.DataFrame) -> pd.Series:
    return pd.Series([s or (f"EXCLUDE:{e}" if e else "") for s, e in zip(df.stance.str.strip(), df.exclusion_code.str.strip())],
                     index=df.index, dtype=str)


def counts(s, order=()) -> dict[str, int]:
    c = Counter("(blank)" if str(v).strip() == "" else str(v).strip() for v in s)
    return {**{k: c.pop(k, 0) for k in order}, **dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))}


def shares(c: dict[str, int]) -> dict[str, float]:
    n = sum(c.values())
    return {k: round(100 * v / n, 2) if n else 0.0 for k, v in c.items()}


def cross(a, b) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for (x, y), n in sorted(Counter(zip(map(str, a), map(str, b))).items()):
        out.setdefault(x or "(blank)", {})[y or "(blank)"] = n
    return out


def stance_counts(df: pd.DataFrame) -> dict[str, int]:
    """The four classes, always all four. Any other value is an invalid label and is not counted here."""
    c = Counter(df.stance.str.strip())
    return {k: c.get(k, 0) for k in S.STANCE_LABELS}


def imbalance(c: dict[str, int]) -> dict:
    n = sum(c.values())
    present = {k: v for k, v in c.items() if v}
    if not n:
        return {"labelled": 0, "missing_classes": list(c), "majority_class": None}
    top = max(present, key=present.get)
    p = present[top] / n
    return {"labelled": n, "missing_classes": [k for k, v in c.items() if not v], "majority_class": top,
            "majority_to_smallest_present_class": round(present[top] / min(present.values()), 2),
            "share_of_two_largest": round(sum(sorted(c.values())[-2:]) / n, 4),
            "majority_baseline": {"accuracy": round(p, 4), "macro_f1_all_classes": round(2 * p / (1 + p) / len(c), 4)}}


def rate_interval(k: int, n: int) -> list[float]:
    """Exact (Clopper-Pearson) 95% interval for a share."""
    from scipy.stats import beta

    return [round(float(beta.ppf(0.025, k, n - k + 1)), 5) if k else 0.0,
            round(float(beta.ppf(0.975, k + 1, n - k)), 5) if k < n else 1.0]


# ---- consistency and duplicates ----------------------------------------------------------------------------------

def consistency(df: pd.DataFrame, original: pd.DataFrame) -> dict:
    """The labelled sheet against the blank sheet it was made from: same items, same order, same metadata."""
    a, b = df.drop_duplicates("item_id").set_index("item_id"), original.set_index("item_id")
    common = [i for i in b.index if i in a.index]
    cols = [c for c in S.MYGOV_ITEM_FIELDS if c not in ("item_id", "text_status")]  # text_status changes by design
    changed = {c: int((a.loc[common, c] != b.loc[common, c]).sum()) for c in cols}
    changed = {c: n for c, n in changed.items() if n}
    return {"items_expected": len(b), "items_missing": len(b) - len(common), "items_added": len(a.index.difference(b.index)),
            "same_order": df.item_id.tolist() == original.item_id.tolist(), "metadata_values_changed": changed,
            "ok": len(common) == len(b) == len(df) and not changed}


def duplicate_groups(df: pd.DataFrame) -> dict:
    """Items with the same normalised source text, and whether their decisions agree."""
    d = decisions(df)
    g = [d[ix] for ix in df.groupby("normalised_text_sha256").groups.values() if len(ix) > 1]
    return {"groups": len(g), "items": sum(map(len, g)), "groups_with_conflicting_labels": sum(len(set(x) - {""}) > 1 for x in g),
            "items_standing_for_several_submissions": int((pd.to_numeric(df.group_size, errors="coerce").fillna(1) > 1).sum())}


def near_duplicate_pairs(texts: dict[str, str], threshold: float = NEAR_DUPLICATE) -> list[tuple[str, str]]:
    toks = [(i, token_set(norm_text(t))) for i, t in sorted(texts.items())]
    toks = [(i, t) for i, t in toks if t]
    return [(a, b) for n, (a, x) in enumerate(toks) for b, y in toks[n + 1:]
            if min(len(x), len(y)) >= threshold * max(len(x), len(y)) and jaccard(x, y) >= threshold]


def earlier_labels(df: pd.DataFrame, earlier: pd.DataFrame) -> dict:
    """Same items labelled before, under an older procedure. A consistency signal, not inter-annotator agreement."""
    from sklearn.metrics import cohen_kappa_score

    now, old = decisions(df).set_axis(df.item_id), decisions(earlier).set_axis(earlier.item_id)
    ids = [i for i in old.index if old[i] and now.get(i, "")]
    if not ids:
        return {"shared_items": 0}
    a, b = old[ids], now[ids]
    both = a.isin(S.STANCE_LABELS) & b.isin(S.STANCE_LABELS)
    return {"earlier_labels": counts(old[old != ""]), "shared_items": len(ids), "same_decision": int((a == b).sum()),
            "kappa_decisions": round(float(cohen_kappa_score(a, b)), 3) if len(set(a) | set(b)) > 1 else None,
            "both_gave_a_stance": int(both.sum()), "same_stance": int((a == b)[both].sum()),
            "earlier_to_current": cross(a, b)}


# ---- what the labels support -------------------------------------------------------------------------------------

def wilson_half_width(n: int, p: float = 0.5, z: float = 1.96) -> float | None:
    return round(z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n), 3) if n else None


def groups_per_class(labels, groups, classes=S.STANCE_LABELS) -> dict[str, int]:
    return {c: len({g for lab, g in zip(labels, groups) if lab == c}) for c in classes}


def check_cv(labels, groups, k: int, classes=S.STANCE_LABELS) -> None:
    """Raises UnsupportedDesign unless every class can be in both the training and the test part of every fold."""
    labels, groups = list(labels), list(groups)
    if len(labels) != len(groups):
        raise UnsupportedDesign("labels and groups differ in length")
    if k < 2:
        raise UnsupportedDesign(f"k = {k}: cross-validation needs at least 2 folds")
    if k > len(set(groups)):
        raise UnsupportedDesign(f"k = {k} is more than the {len(set(groups))} independent group(s)")
    short = {c: n for c, n in groups_per_class(labels, groups, classes).items() if n < k}
    if short:
        raise UnsupportedDesign(f"{k} folds need at least {k} independent groups of every class; too few: "
                                + ", ".join(f"{c} {n}" for c, n in short.items()))


def feasibility(labels, groups, classes=S.STANCE_LABELS) -> dict:
    """Which evaluation designs the label counts allow. `possible`: it runs with every class on both sides of every
    split. `enough_items`: the counts also meet the planning rules above. Neither says anything about label quality."""
    labels, groups = list(labels), list(groups)
    per = groups_per_class(labels, groups, classes)
    low = min(per.values(), default=0)

    def cv(k: int) -> bool:
        try:
            check_cv(labels, groups, k, classes)
            return True
        except UnsupportedDesign:
            return False

    def design(possible: bool, need: int, why: str) -> dict:
        return {"possible": possible, "enough_items": possible and low >= need, "items_needed_per_class": need, "reason": why,
                "classes_below_need": [c for c in classes if per[c] < need]}
    scored = f"{MIN_TEST_PER_CLASS} scored items per class"
    return {
        "classes": list(classes), "independent_items_per_class": per, "largest_possible_k": low if low >= 2 else 0,
        "designs": {
            "train_validation_test_split": design(low >= 3, math.ceil(MIN_TEST_PER_CLASS / TEST_FRACTION),
                                                  f"{MIN_TEST_PER_CLASS} per class in a {TEST_FRACTION:.0%} test set"),
            "stratified_grouped_5_fold": design(cv(5), MIN_TEST_PER_CLASS, scored),
            "stratified_grouped_10_fold": design(cv(10), MIN_TEST_PER_CLASS, scored),
            "per_class_precision_recall_f1": design(low >= 2, MIN_TEST_PER_CLASS, scored),
            "transformer_fine_tuning": design(cv(5), math.ceil(MIN_TRAIN_PER_CLASS / 0.8),
                                              f"5 folds leave {MIN_TRAIN_PER_CLASS} training items per class"),
        },
        "per_class": {c: {"independent_items": n, "recall_95ci_half_width_if_all_scored": wilson_half_width(n),
                          "status": "absent" if not n else "not measurable" if n < 2
                          else "too imprecise" if n < MIN_TEST_PER_CLASS else "measurable"} for c, n in per.items()}}


# ---- who labelled, who reviewed ----------------------------------------------------------------------------------

def read_provenance(path: Path, ids) -> dict[str, str]:
    """item_id -> how the label was made, filled in by the annotator (annotation_review writes the blank form)."""
    df = read_csv(path)
    if not {"item_id", "annotation_method"} <= set(df.columns) or df.item_id.duplicated().any():
        raise UnsupportedDesign("the provenance file needs unique item_id rows and an annotation_method column")
    bad = set(df.annotation_method) - {*METHODS, ""}
    if bad:
        raise UnsupportedDesign(f"annotation_method must be one of {METHODS}; {len(bad)} other value(s) found")
    got = dict(zip(df.item_id, df.annotation_method))
    return {i: got.get(i) or UNKNOWN for i in ids}


def eligibility(df: pd.DataFrame, b: pd.DataFrame | None = None, provenance: dict[str, str] | None = None) -> dict:
    """Project rule (agreement.build_labels, data_loader.load_labelled): a training label needs two annotators, and
    adjudication where they differ or either asked for review. An evaluation label additionally needs to be made
    without AI suggestions. Adjudicated items are counted by agreement.build_labels, not here."""
    d = decisions(df).set_axis(df.item_id)
    prov = provenance or {}
    rows = {r["item_id"]: r for r in df.to_dict("records")}
    valid = [i for i, r in rows.items() if r["stance"] in S.STANCE_LABELS and not S.validate_label_row(r, "mygov")]
    private = {i for i in valid if rows[i]["needs_review_reason"] == "PRIVACY"}
    review = {i for i in valid if rows[i]["needs_review"] == "yes"}
    second: set[str] = set()
    agreed: set[str] = set()
    if b is not None:
        bd, who = decisions(b).set_axis(b.item_id), dict(zip(b.item_id, b.annotator_id))
        second = {i for i in valid if bd.get(i, "") and who[i] and who[i] != rows[i]["annotator_id"]}
        flagged_b = set(b.item_id[b.needs_review == "yes"])
        agreed = {i for i in second if bd[i] == d[i]} - review - flagged_b
    human = {i for i in agreed if prov.get(i) == HUMAN}
    return {"valid_stance_labels": len(valid), "with_privacy_flag": len(private), "flagged_for_review": len(review),
            "provisional_single_annotator": {"items": len(set(valid) - review),
                                             "by_class": counts((d[i] for i in valid if i not in review), S.STANCE_LABELS)},
            "second_annotator_present": len(second), "needs_second_annotator": len(valid) - len(second),
            "training_eligible": len(agreed), "evaluation_eligible": len(human), "independently_verified_labels": len(human),
            "annotation_method": counts((prov.get(i, UNKNOWN) for i in rows), METHODS)}


def steward_evidence(workbenches, annotators: set[str]) -> dict:
    """Pace of the steward approvals; reads status, reviewer and time only. Decisions can be copied from an earlier
    review, so a fast pace is a question for the steward, not a verdict."""
    out = {}
    for p in workbenches:
        df = pd.read_csv(Path(p) / "review_workbench.csv", dtype=str, keep_default_na=False,
                         usecols=["item_id", "status", "reviewed_by", "reviewed_utc"])
        ok = df[df.status == "APPROVED"]
        t = pd.to_datetime(ok.reviewed_utc, errors="coerce", utc=True).dropna().sort_values()
        gap = t.diff().dt.total_seconds().dropna()
        out[Path(p).name] = {"items": len(df), "approved": len(ok), "reviewers": ok.reviewed_by.nunique(),
                             "reviewer_id_equals_annotator_id": bool(set(ok.reviewed_by) & annotators),
                             "approved_within_2_seconds_of_the_previous": int((gap <= 2).sum()),
                             "minutes_first_to_last": round((t.max() - t.min()).total_seconds() / 60, 1) if len(t) else None}
    return out


# ---- the audit ---------------------------------------------------------------------------------------------------

def assert_aggregate_only(stats, df: pd.DataFrame) -> None:
    leaves: list[str] = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                leaves.append(str(k))
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            leaves.append(x)
    walk(stats)
    blob = "\n".join(leaves)
    if set(df.item_id) & set(re.findall(r"[\w-]+", blob)) or (set(df.annotator_id) - {""}) & set(leaves):
        raise PrivacyError("the audit contains an item or annotator identifier")
    for col in ("display_text", "rationale"):
        if col in df.columns and any(len(t.strip()) >= 12 and t.strip() in blob for t in df[col]):
            raise PrivacyError(f"the audit contains {col}")


def _folder_check(sheet: Path, df: pd.DataFrame) -> dict:
    """The manifest beside the sheet: which listed files changed, and how far the handed-out sheet was filled in."""
    man = sheet.parent / "manifest.json"
    if not man.is_file():
        return {}
    listed = json.loads(man.read_text(encoding="utf-8")).get("outputs", {})
    out = {"labelled_file_listed_in_manifest": sheet.name in listed, "listed_files": {}}
    d = decisions(df).set_axis(df.item_id)
    for name, info in listed.items():
        p = sheet.parent / name
        out["listed_files"][name] = "missing" if not p.is_file() else "unchanged" if sha256_file(p) == info["sha256"] else "changed"
        if p.is_file() and p.suffix == ".csv" and name != sheet.name:
            w = read_csv(p)
            wd = decisions(w).set_axis(w.item_id)
            wd = wd[wd != ""]
            out["labels_in_handed_out_sheet"] = {"items": len(wd), "same_in_labelled_file": int((wd == d.reindex(wd.index)).sum())}
    return out


def audit(sheet: Path, original: Path | None = None, items: Path | None = None, earlier: Path | None = None,
          b: Path | None = None, provenance: Path | None = None, source_root: Path | None = None,
          workbenches=()) -> dict:
    before = {p: sha256_file(p) for p in map(Path, filter(None, (sheet, original, items, earlier, b, provenance)))}
    df = read_csv(sheet)
    missing = [c for c in S.MYGOV_BATCH_FIELDS if c not in df.columns]
    if missing:
        raise UnsupportedDesign(f"not a MyGov annotation sheet: missing column(s) {missing}")
    rows = df.to_dict("records")
    n, d, sc = len(df), decisions(df), stance_counts(df)
    invalid = [len(S.validate_label_row(r, "mygov")) for r in rows]
    labelled = df[df.stance.isin(S.STANCE_LABELS)]
    excl = counts(df.exclusion_code[df.exclusion_code != ""], S.EXCLUSION_CODES)
    feas = lambda classes: feasibility(labelled.stance, labelled.normalised_text_sha256, classes)
    out = {
        "schema_version": 1, "annotation_schema": S.SCHEMA_VERSION,
        "records": {"total": n, "unique_item_ids": df.item_id.nunique(), "with_a_decision": int((d != "").sum()),
                    "unannotated": sum(not S.is_annotated(r, "mygov") for r in rows), "valid_rows": sum(not x for x in invalid),
                    "invalid_rows": sum(bool(x) for x in invalid), "label_problems": sum(invalid),
                    "invalid_stance_values": int((~df.stance.isin([*S.STANCE_LABELS, ""])).sum()),
                    "structure_problems": len(check_structure(df, "mygov")) if n else 0},
        "stance": {"counts": sc, "percent_of_stance_labels": shares(sc),
                   "percent_of_all_items": {k: round(100 * v / n, 2) if n else 0.0 for k, v in sc.items()},
                   "share_of_all_items_95ci": {k: rate_interval(v, n) for k, v in sc.items()} if n else {},
                   "unclear_reasons": counts(df.unclear_reason[df.stance == "Unclear"])},
        "exclusions": {"total": sum(excl.values()), "counts": excl},
        "confidence": counts(df.confidence, S.CONFIDENCE_VALUES), "needs_review": counts(df.needs_review, S.NEEDS_REVIEW_VALUES),
        "review_reasons": counts(df.needs_review_reason[df.needs_review == "yes"], S.NEEDS_REVIEW_REASONS),
        "decision_by_confidence": cross(d, df.confidence),
        "decision_by_review_reason": cross(d, df.needs_review_reason.replace("", "none")),
        "script": {"counts": counts(df.script_detected), "decision_by_script": cross(d, df.script_detected),
                   "language": "not recorded; Latin script covers English, Romanised Hindi and others"},
        "concern_type": counts(df.concern_type), "decision_by_concern_type": cross(d, df.concern_type),
        "clause_referenced": {"items": int((~df.clause_referenced.str.lower().isin(["", "none"])).sum()),
                              "detected_automatically": int((~df.clause_numbers_detected.isin(["", "False"])).sum())},
        "decision_by_possible_truncation": cross(d, df.possible_truncation), "decision_by_attachment": cross(d, df.has_attachment),
        "imbalance": imbalance(sc), "duplicates": duplicate_groups(df),
        "feasibility_four_classes": feas(S.STANCE_LABELS), "feasibility_support_vs_neutral": feas(("Support", "Neutral")),
    }
    if original:
        out["consistency_with_blank_sheet"] = consistency(df, read_csv(original))
    if items:
        st = read_csv(items).set_index("item_id").stratum
        out["decision_by_sampling_stratum"] = cross(df.item_id.map(st).fillna("unknown"), d)
    out["annotation_folder"] = _folder_check(Path(sheet), df)
    if source_root:
        clean = read_csv(Path(source_root) / "processed" / "mygov_comments_clean.csv").set_index("comment_id").comment_text
        dd = d.set_axis(df.item_id)
        pairs = near_duplicate_pairs({i: clean[r] for i, r in zip(df.item_id, df.representative_comment_id) if r in clean.index})
        out["source_check"] = {"items_not_matching_source_text": len(check_provenance(df, "mygov", Path(source_root)))}
        out["near_duplicates"] = {"threshold": NEAR_DUPLICATE, "pairs": len(pairs),
                                  "pairs_with_different_labels": sum(dd[x] != dd[y] for x, y in pairs)}
        if "display_text" in df.columns:
            same = sum(sha256_text(norm_text(t)) == h for t, h in zip(df.display_text, df.normalised_text_sha256))
            out["source_check"] |= {"display_text_identical_to_source": same, "display_text_changed_by_redaction": n - same}
    if earlier:
        out["earlier_labels"] = earlier_labels(df, read_csv(earlier))
    out["eligibility"] = eligibility(df, read_csv(b) if b else None, read_provenance(provenance, df.item_id) if provenance else None)
    if workbenches:
        out["steward_review"] = steward_evidence(workbenches, set(df.annotator_id) - {""})
    out["inputs_sha256"] = {p.name: h for p, h in before.items()}
    if any(sha256_file(p) != h for p, h in before.items()):
        raise RuntimeError("an input changed during the audit")
    assert_aggregate_only(out, df)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sheet", type=Path, default=LABELLED)
    ap.add_argument("--original", type=Path, default=SPRINT_SHEET, help="the blank sheet the labelled one came from")
    ap.add_argument("--items", type=Path, default=SPRINT_ITEMS, help="sampling record with the stratum column")
    ap.add_argument("--earlier", type=Path, help="an older labelled sheet that shares items")
    ap.add_argument("--b", type=Path, help="annotator B's completed sheet")
    ap.add_argument("--provenance", type=Path, help="completed annotation_provenance.csv")
    ap.add_argument("--steward-workbench", type=Path, nargs="*", default=[])
    ap.add_argument("--source-root", type=Path)
    ap.add_argument("--no-source-check", action="store_true")
    ap.add_argument("--out", type=Path, help="new JSON file (never overwritten)")
    a = ap.parse_args(argv)
    try:
        root = None if a.no_source_check else resolve_source_root(a.source_root)
        res = audit(a.sheet, a.original, a.items, a.earlier, a.b, a.provenance, root, a.steward_workbench)
        if a.out:
            write_json(a.out, res)
    except (UnsupportedDesign, PrivacyError, SourceError, FileExistsError, FileNotFoundError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 -- a parser message could quote a row, so only its type is shown
        print(f"[ERROR] {type(e).__name__} (details withheld: the message may quote the data)", file=sys.stderr)
        return 2
    r, e = res["records"], res["eligibility"]
    print(f"items {r['total']}, invalid rows {r['invalid_rows']}, stance {res['stance']['counts']}, excluded {res['exclusions']['total']}")
    print(f"independently verified {e['independently_verified_labels']}, training-eligible {e['training_eligible']}, "
          f"evaluation-eligible {e['evaluation_eligible']}")
    for name, v in res["feasibility_four_classes"]["designs"].items():
        print(f"  {name}: {'enough items' if v['enough_items'] else 'possible, too few items' if v['possible'] else 'NOT POSSIBLE'}"
              + (f" (too few: {', '.join(v['classes_below_need'])})" if v["classes_below_need"] else ""))
    return 1 if r["invalid_rows"] or r["structure_problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
