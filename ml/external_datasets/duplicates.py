"""Duplicate texts, conflicting labels, and near-duplicate clusters."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Hashable, Iterable

from ml.indian_stance.common import sha256_text

from .schema import Record, flag
from .textnorm import masked_key, text_key

MIN_NEAR_TOKENS = 5


def groups(records: Iterable[Record], key: Callable[[Record], Hashable]) -> dict[Hashable, list[Record]]:
    """Groups of two or more; a falsy key (no text) is never a duplicate."""
    g = defaultdict(list)
    for r in records:
        k = key(r)
        if k:
            g[k].append(r)
    return {k: v for k, v in g.items() if len(v) > 1}


def _labels(rs: Iterable[Record]) -> set[str]:
    return {r.original_stance_label for r in rs if r.original_stance_label}


def _summary(g: dict[Hashable, list[Record]]) -> dict:
    return {"groups": len(g), "records": sum(map(len, g.values())), "surplus_records": sum(len(v) - 1 for v in g.values())}


def near_pairs(items: list[tuple[str, frozenset[str]]], threshold: float) -> list[tuple[str, str]]:
    """All pairs with Jaccard >= threshold, by prefix filtering (exact, no sampling)."""
    items = [(i, s) for i, s in items if len(s) >= MIN_NEAR_TOKENS]
    df = Counter(t for _, s in items for t in s)
    order = sorted(items, key=lambda x: (len(x[1]), x[0]))
    index: dict[str, list[int]] = defaultdict(list)
    out = []
    for n, (i, s) in enumerate(order):
        toks = sorted(s, key=lambda t: (df[t], t))
        prefix = toks[: len(s) - _ceil(threshold * len(s)) + 1]
        for c in sorted({m for t in prefix for m in index[t]}):
            j, o = order[c]
            if len(o) >= threshold * len(s) and len(s & o) / len(s | o) >= threshold:
                out.append((j, i))
        for t in prefix:
            index[t].append(n)
    return out


def _ceil(x: float) -> int:
    return int(-(-round(x, 9) // 1))


class _Union:
    def __init__(self):
        self.p: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def join(self, a: str, b: str) -> None:
        a, b = sorted((self.find(a), self.find(b)))
        self.p[b] = a


def analyse(records: list[Record], threshold: float, block: Callable[[Record], Hashable] = lambda r: r.target_id) -> dict:
    """Sets `duplicate_group` (same normalised text), `source_metadata.near_duplicate_group` (same target and same or
    nearly the same text; the unit to keep together in any future split) and the conflict flags."""
    by_exact = groups(records, lambda r: r.original_text)
    keys = {id(r): text_key(r.original_text or "") for r in records}
    masks = {id(r): masked_key(r.original_text or "") for r in records}
    by_norm = groups(records, lambda r: keys[id(r)])
    by_pair = groups(records, lambda r: keys[id(r)] and (r.target_id, keys[id(r)]))
    by_mask = groups(records, lambda r: len(masks[id(r)].split()) >= MIN_NEAR_TOKENS and (r.target_id, masks[id(r)]))
    for k, rs in by_norm.items():
        for r in rs:
            r.duplicate_group = f"{r.source_dataset}:dup:{sha256_text(k)[:16]}"
            flag(r, "duplicate_text")
    conflicts = {k: v for k, v in by_pair.items() if len(_labels(v)) > 1}
    for rs in conflicts.values():
        for r in rs:
            flag(r, "conflicting_duplicate_labels")

    u = _Union()
    for rs in (*by_pair.values(), *by_mask.values()):
        for r in rs[1:]:
            u.join(rs[0].record_id, r.record_id)
    blocks = defaultdict(list)
    for r in records:
        blocks[block(r)].append((r.record_id, frozenset(masks[id(r)].split())))
    n_pairs = 0
    for items in blocks.values():
        for a, b in near_pairs(items, threshold):
            n_pairs += 1
            u.join(a, b)
    near = groups(records, lambda r: r.record_id in u.p and u.find(r.record_id))
    near_conflicts = 0
    for root, rs in near.items():
        conflict = len(_labels(rs)) > 1
        near_conflicts += conflict
        for r in rs:
            r.source_metadata["near_duplicate_group"] = f"near:{root}"
            if conflict:
                flag(r, "near_duplicate_label_conflict")
    return {"exact_text": _summary(by_exact), "normalized_text": _summary(by_norm),
            "normalized_text_and_target": _summary(by_pair),
            "conflicting_label_groups": {**_summary(conflicts), "definition": "same target and normalised text, different stance"},
            "same_text_different_target_groups": sum(len({r.target_id for r in v}) > 1 for v in by_norm.values()),
            "near_duplicates": {"jaccard": threshold, "pairs": n_pairs, **_summary(near),
                                "largest_group": max(map(len, near.values()), default=0), "groups_with_different_labels": near_conflicts,
                                "definition": "same target; mentions, URLs, punctuation and a leading RT ignored"}}
