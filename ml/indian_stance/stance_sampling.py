"""The MyGov items the sprint has not used: how many there are, and which to annotate next.

    python -m ml.indian_stance.stance_sampling inventory
    python -m ml.indian_stance.stance_sampling select --out-dir data/annotations/indian/mygov_next_v1

`select` draws two disjoint sets, in this order:
  evaluation   a proportional random sample (length x flagged), drawn first and blind to every label, so that scores
               on it describe the pool it came from
  enrichment   from what is left, items more likely to be Oppose or Unclear, for training only. Its class shares
               describe the selection rule, never public opinion
Of several near-duplicates only one is drawn; near-duplicates of already used or pilot items are left out.

Metadata and item ids only. Texts are compared in memory to find near-duplicates. No model is used and no label is
written. An older human label can raise an item's priority for enrichment; the reason goes to selection_log.csv,
which annotators must not see."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from ml.indian_stance.annotation_schema import MYGOV_BATCH_FIELDS
from ml.indian_stance.common import (SourceError, new_output_dir, resolve_source_root, sha256_file, utc_now, write_csv,
                                     write_json)
from ml.indian_stance.labelling_sprint import (BATCH_ITEMS, PILOT_PHASE, SprintError, _blank_sheet, _largest_remainder,
                                               _private_dir, read_approved_export)
from ml.indian_stance.stance_audit import LABELLED, decisions, near_duplicate_pairs
from ml.indian_stance.validate_annotations import read_csv

SEED = 20261220
N_EVALUATION, N_ENRICHMENT = 120, 60
HINT_LABELS = ("Oppose", "Unclear")


def _vc(s) -> dict[str, int]:
    return {str(k): int(v) for k, v in pd.Series(s, dtype=object).value_counts().sort_index().items()}


def add_strata(items: pd.DataFrame, words: dict[str, int]) -> pd.DataFrame:
    """Stratum = script | length tertile within the items given | flagged: the first sprint's definition."""
    out = items.copy()
    w = out.representative_comment_id.map(words)
    if w.isna().any():
        raise SprintError(f"{int(w.isna().sum())} item(s) have no source text to measure")
    latin = out.script_detected.str.lower() == "latin"
    band = pd.Series("", index=out.index, dtype=object)
    if latin.sum() >= 3:
        band[latin] = pd.qcut(w[latin].rank(method="first"), 3, labels=["short", "medium", "long"]).astype(str)
    flagged = (out.possible_truncation == "True") | (out.has_attachment == "True") | (out.group_size.astype(int) > 1)
    out["length_band"] = band
    out["stratum"] = [f"latin|{b}|{'flagged' if f else 'plain'}" if lat else f"non_latin|{s.lower()}"
                      for lat, b, f, s in zip(latin, band, flagged, out.script_detected)]
    return out


def remaining(items: pd.DataFrame, used: set[str]) -> pd.DataFrame:
    return items[(items.legacy_annotation_batch != PILOT_PHASE) & ~items.item_id.isin(used)].copy()


def inventory(items: pd.DataFrame, used: set[str], approved: set[str] = frozenset()) -> dict:
    """`items` carries the stratum column (add_strata)."""
    rem, main = remaining(items, used), items[items.legacy_annotation_batch != PILOT_PHASE]
    return {"annotation_pool": len(items), "source_comments_covered": int(items.group_size.astype(int).sum()),
            "pilot_items_excluded": len(items) - len(main), "main_items": len(main),
            "already_selected": int(main.item_id.isin(used).sum()), "remaining": len(rem),
            "remaining_by_script": _vc(rem.script_detected), "remaining_by_stratum": _vc(rem.stratum),
            "remaining_by_pii_handling": _vc(rem.pii_handling),
            "remaining_possible_truncation": int((rem.possible_truncation == "True").sum()),
            "remaining_with_attachment": int((rem.has_attachment == "True").sum()),
            "remaining_with_steward_approved_text": int(rem.item_id.isin(approved).sum()),
            "remaining_needing_steward_review": int((~rem.item_id.isin(approved)).sum()),
            "consultation_targets": int(items.stance_target.nunique())}


def _clusters(ids, pairs) -> dict[str, str]:
    root = {i: i for i in ids}

    def find(x):
        while root[x] != x:
            x = root[x]
        return x
    for a, b in pairs:
        a, b = sorted((find(a), find(b)))
        root[b] = a
    return {i: find(i) for i in ids}


def priority(r, hints: dict[str, str]) -> tuple[int, list[str]]:
    """(tier, reasons); tier 0 first. These are guesses about where rare classes may be, to be checked against the
    labels they bring in."""
    why = [name for name, yes in (("earlier_label_oppose_or_unclear", hints.get(r.item_id) in HINT_LABELS),
                                  ("possible_truncation", r.possible_truncation == "True"),
                                  ("long", r.length_band == "long")) if yes]
    return (0 if "earlier_label_oppose_or_unclear" in why else 1 if why else 2), why


def check_disjoint(ev: pd.DataFrame, en: pd.DataFrame, used: set[str], pairs) -> None:
    a, b = set(ev.item_id), set(en.item_id)
    near = any((x in a and y in b | used) or (y in a and x in b | used) for x, y in pairs)
    if a & b or (a | b) & used or near or set(ev.normalised_text_sha256) & set(en.normalised_text_sha256):
        raise SprintError("overlap between the evaluation set, the enrichment set or used items")


def select(items: pd.DataFrame, used: set[str], pairs=(), n_eval: int = N_EVALUATION, n_enrich: int = N_ENRICHMENT,
           seed: int = SEED, hints: dict[str, str] | None = None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(evaluation, enrichment, aggregate report). `items` carries the stratum column."""
    hints, rem = hints or {}, remaining(items, used)
    inside = set(rem.item_id)
    cluster = _clusters(sorted(inside), [p for p in pairs if p[0] in inside and p[1] in inside])
    tainted = {cluster[a if a in inside else b] for a, b in pairs if (a in inside) != (b in inside)}
    rem["cluster"] = rem.item_id.map(cluster)
    clean = rem[~rem.cluster.isin(tainted)]
    one = clean.sort_values("item_id").drop_duplicates("cluster")
    if min(n_eval, n_enrich) < 0 or n_eval + n_enrich > len(one):
        raise SprintError(f"cannot draw {n_eval} + {n_enrich} items: {len(one)} independent items remain")
    rng = np.random.default_rng(seed)
    picked: list[str] = []
    if n_eval:
        for s, k in sorted(_largest_remainder(one.stratum.value_counts().to_dict(), n_eval).items()):
            picked += list(rng.choice(sorted(one.item_id[one.stratum == s]), size=k, replace=False))
    ev, left = one[one.item_id.isin(picked)], one[~one.item_id.isin(picked)].copy()
    pr = [priority(r, hints) for r in left.itertuples()]
    left["tier"], left["selection_reasons"] = [p for p, _ in pr], [";".join(w) or "random_fill" for _, w in pr]
    left["_r"] = rng.permutation(len(left))
    en = left.sort_values(["tier", "_r"]).head(n_enrich).drop(columns="_r")

    def order(d):
        d = d.sort_values("item_id").iloc[rng.permutation(len(d))].reset_index(drop=True)
        return d.assign(sprint_order=range(1, len(d) + 1))
    ev, en = order(ev), order(en)
    check_disjoint(ev, en, used, pairs)
    return ev, en, {
        "seed": seed, "remaining": len(rem), "left_out_near_duplicate_of_used_item": len(rem) - len(clean),
        "left_out_repeat_within_remaining": len(clean) - len(one), "available": len(one),
        "evaluation": {"items": len(ev), "by_stratum": _vc(ev.stratum), "pool_by_stratum": _vc(one.stratum),
                       "method": "proportional stratified random sample, drawn first; no label or hint used"},
        "enrichment": {"items": len(en), "by_stratum": _vc(en.stratum), "by_tier": _vc(en.tier),
                       "by_reason": _vc([x for w in en.selection_reasons for x in w.split(";")]),
                       "method": "priority tiers, random within a tier; training only, not representative"},
        "left_after_selection": len(one) - len(ev) - len(en)}


def load(items_csv: Path, used_sheet: Path, root: Path, exports=()) -> tuple[pd.DataFrame, set[str], list, set[str]]:
    items = read_csv(items_csv)
    text = read_csv(root / "processed" / "mygov_comments_clean.csv").set_index("comment_id").comment_text
    main = items.legacy_annotation_batch != PILOT_PHASE
    items = pd.concat([add_strata(items[main], {i: len(t.split()) for i, t in text.items()}),
                       items[~main].assign(stratum="pilot", length_band="")]).sort_index()
    pairs = near_duplicate_pairs({i: text[r] for i, r in zip(items.item_id, items.representative_comment_id)})
    return items, set(read_csv(used_sheet).item_id), pairs, {i for p in exports for i in read_approved_export(p)}


def write_selection(out: Path, ev: pd.DataFrame, en: pd.DataFrame, approved: set[str], extra: dict) -> None:
    for name, sel in (("evaluation", ev), ("enrichment", en)):
        sheet = _blank_sheet(sel)
        sheet["batch_version"], sheet["legacy_annotation_batch"] = f"{out.name}_{name}", name
        for side in "AB":
            write_csv(out / f"mygov_{name}_annotator_{side}.csv", sheet.to_dict("records"), MYGOV_BATCH_FIELDS)
        write_csv(out / f"mygov_{name}_steward_needed.csv", sheet[~sheet.item_id.isin(approved)].to_dict("records"), MYGOV_BATCH_FIELDS)
    write_csv(out / "selection_log.csv", [*ev.assign(set="evaluation", selection_reasons="random").to_dict("records"),
                                          *en.assign(set="enrichment").to_dict("records")],
              ["set", "item_id", "stratum", "selection_reasons", "representative_comment_id", "normalised_text_sha256"])
    write_json(out / "manifest.json", {"created_utc": utc_now(), "contains_comment_text": False, "annotation_started": False,
                                       **extra, "outputs": {p.name: sha256_file(p) for p in sorted(out.glob("*.csv"))}})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["inventory", "select"])
    ap.add_argument("--items", type=Path, default=BATCH_ITEMS)
    ap.add_argument("--selected", type=Path, default=LABELLED, help="sheet whose items are already used")
    ap.add_argument("--source-root", type=Path)
    ap.add_argument("--steward-export", type=Path, nargs="*", default=[])
    ap.add_argument("--hint-sheet", type=Path, help="older human-labelled sheet, used for enrichment priority only")
    ap.add_argument("--n-evaluation", type=int, default=N_EVALUATION)
    ap.add_argument("--n-enrichment", type=int, default=N_ENRICHMENT)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--out-dir", type=Path, help="select: new private folder")
    ap.add_argument("--report", type=Path, help="also write the aggregate JSON here (never overwritten)")
    a = ap.parse_args(argv)
    if a.cmd == "select" and not a.out_dir:
        ap.error("select needs --out-dir")
    try:
        items, used, pairs, approved = load(a.items, a.selected, resolve_source_root(a.source_root), a.steward_export)
        res = {"inventory": inventory(items, used, approved)}
        if a.cmd == "select":
            _private_dir(a.out_dir)
            hints = {}
            if a.hint_sheet:
                h = read_csv(a.hint_sheet)
                hints = dict(zip(h.item_id, decisions(h)))
            pilot = set(items.item_id[items.legacy_annotation_batch == PILOT_PHASE])
            ev, en, res["selection"] = select(items, used | pilot, pairs, a.n_evaluation, a.n_enrichment, a.seed, hints)
            write_selection(new_output_dir(a.out_dir), ev, en, approved,
                            {**res, "inputs": {p.name: sha256_file(p) for p in (a.items, a.selected, a.hint_sheet) if p}})
        if a.report:
            write_json(a.report, res)
    except (SprintError, SourceError, FileExistsError, FileNotFoundError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 -- a parser message could quote a row, so only its type is shown
        print(f"[ERROR] {type(e).__name__} (details withheld: the message may quote the data)", file=sys.stderr)
        return 2
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
