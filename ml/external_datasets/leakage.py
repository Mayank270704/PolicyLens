"""Overlap between official splits. Confirmed leakage (the same model input on both sides) is reported apart from
overlap that is only suspicious (same text about another target, near-duplicates, shared authors) or by design
(shared questions and topics)."""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations

from .schema import Record, flag, is_valid
from .textnorm import text_key

HELD_OUT = {"trial": "validation", "valid": "validation", "test": "test", "test_a": "test", "test_b": "test"}


def analyse(records: list[Record]) -> dict:
    by_split: dict[str, list[Record]] = defaultdict(list)
    for r in records:
        if r.split:
            by_split[r.split].append(r)
    if not by_split:
        return {"official_splits": False}
    key = {r.record_id: text_key(r.original_text or "") for r in records}

    def views(rs):
        v = {"pair": defaultdict(list), "text": defaultdict(list), "near": defaultdict(list), "author": defaultdict(list)}
        for r in rs:
            if key[r.record_id]:
                v["pair"][r.target_id, key[r.record_id]].append(r)
                v["text"][key[r.record_id]].append(r)
            if r.source_metadata.get("near_duplicate_group"):
                v["near"][r.source_metadata["near_duplicate_group"]].append(r)
            if r.source_metadata.get("author"):
                v["author"][r.source_metadata["author"]].append(r)
        return v
    view = {s: views(rs) for s, rs in by_split.items()}
    out = {}
    for a, b in combinations(by_split, 2):
        va, vb = view[a], view[b]

        def side(name, keep=lambda r, others: True):
            common = va[name].keys() & vb[name].keys()
            left = {r.record_id for k in common for r in va[name][k] if keep(r, vb[name][k])}
            right = {r.record_id for k in common for r in vb[name][k] if keep(r, va[name][k])}
            return common, left, right
        common, pa, pb = side("pair")
        conflict = sum(len({r.original_stance_label for r in va["pair"][k] + vb["pair"][k]}) > 1 for k in common)
        same_author = sum(bool({r.source_metadata.get("author") for r in va["pair"][k]} - {None}
                               & {r.source_metadata.get("author") for r in vb["pair"][k]}) for k in common)
        _, ta, tb = side("text", lambda r, others: any(o.target_id != r.target_id for o in others))
        _, na, nb = side("near")
        authors, aa, ab = side("author")
        ta_, tb_ = ({r.target_id for r in by_split[s]} for s in (a, b))
        topics = [{r.topic for r in by_split[s]} - {None} for s in (a, b)]
        out[f"{a}|{b}"] = {
            "confirmed_leakage": {"definition": "same target and normalised text in both splits", "groups": len(common),
                                  f"records_{a}": len(pa), f"records_{b}": len(pb), "groups_with_different_labels": conflict,
                                  "groups_of_three_words_or_fewer": sum(len(k[1].split()) <= 3 for k in common),
                                  **({"groups_sharing_an_author": same_author} if va["author"] else {})},
            "suspicious": {"same_text_other_target": {f"records_{a}": len(ta - pa), f"records_{b}": len(tb - pb)},
                           "near_duplicate_only": {f"records_{a}": len(na - pa), f"records_{b}": len(nb - pb)},
                           **({"shared_authors": {"authors": len(authors), f"records_{a}": len(aa), f"records_{b}": len(ab)}}
                              if va["author"] else {})},
            "by_design": {"shared_targets": len(ta_ & tb_), "targets_only_in_" + b: len(tb_ - ta_),
                          "shared_topics": len(topics[0] & topics[1])},
        }
    ids = Counter(r.source_record_id for r in records if r.source_record_id)
    by_id = defaultdict(set)
    for r in records:
        by_id[r.source_record_id].add(r.split)
    return {"official_splits": True, "split_sizes": {s: len(v) for s, v in by_split.items()},
            "ids_in_more_than_one_split": sum(len(by_id[i]) > 1 for i in ids), "pairs": out}


def assign_eligibility(records: list[Record], may_train: bool = True) -> dict[str, tuple[str, list[str]]]:
    """record id -> (status, reasons). Official held-out records are only ever reserved; a training record that
    overlaps them is the side that is dropped. Nothing is moved between splits. `may_train` is False for a dataset whose
    processing rights are unresolved: it then has no candidates at all."""
    held_pair, held_near = set(), set()
    for r in records:
        if HELD_OUT.get(r.split or ""):
            held_pair.add((r.target_id, text_key(r.original_text or "")))
            held_near.add(r.source_metadata.get("near_duplicate_group"))
    held_near.discard(None)
    seen: set = set()
    out = {}
    for r in records:
        role = HELD_OUT.get(r.split or "")
        k = (r.target_id, text_key(r.original_text or ""))
        if not is_valid(r):
            res = ("excluded_invalid", [f for f in r.quality_flags])
        elif role:
            res = (f"reserved_{role}", [])
        elif k in held_pair:
            res = ("excluded_overlaps_held_out", ["confirmed_leakage"])
        elif r.source_metadata.get("near_duplicate_group") in held_near:
            res = ("excluded_overlaps_held_out", ["near_duplicate_of_held_out"])
        elif {"conflicting_duplicate_labels", "near_duplicate_label_conflict"} & set(r.quality_flags):
            res = ("needs_review", ["duplicate_texts_with_different_labels"])
        elif "legacy_encoding_non_ascii" in r.quality_flags or "replacement_character" in r.quality_flags:
            res = ("needs_review", ["damaged_characters"])
        elif k in seen:
            res = ("surplus_duplicate", [])
        else:
            res = ("train_candidate" if r.split else "unsplit_candidate", [])
            seen.add(k)
        if not may_train and res[0] != "excluded_invalid":
            res = ("blocked_by_rights", [])
        out[r.record_id] = res
    return out
