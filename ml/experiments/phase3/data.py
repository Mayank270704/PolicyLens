"""Task loaders. Each returns a TaskData with fixed splits; labels keep their original meaning.

* vast     - Allaway and McKeown (2020) VAST, original CSVs. pro / con / neutral. Synthetic neutral pairs
             (type_idx 4) are kept out of the primary experiment and reported separately.
* semeval  - SemEval-2016 Task 6 stance, rows the Phase 1 audit marked train_candidate. FAVOR / AGAINST / NONE
             (NONE is not Neutral). Official test labels are never loaded.
* sentiment- the same tweets' sentiment annotation (POSITIVE / NEGATIVE / NEITHER), a separate task.
* xstance  - X-Stance (CC BY-NC 4.0), audit train_candidate vs reserved validation. FAVOR / AGAINST only.
* canada   - Canadian consultation pilot (single annotator), train / val. Support / Oppose / Neutral / Unclear.
             The historical 10,043-row labels are not used: they are not gold.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path

from ml.external_datasets.textnorm import text_key
from ml.indian_stance.common import REPO_ROOT

SEED = 20261221
EXTERNAL_ROOT = Path("M:/dataset/external")
AUDIT_ROOT = Path("M:/dataset/processed_external/external_audit_v1")

VAST_LABELS = ["pro", "con", "neutral"]
SEMEVAL_LABELS = ["FAVOR", "AGAINST", "NONE"]
SENTIMENT_LABELS = ["POSITIVE", "NEGATIVE", "NEITHER"]
XSTANCE_LABELS = ["FAVOR", "AGAINST"]
CANADA_LABELS = ["Support", "Oppose", "Neutral", "Unclear"]


class DataError(RuntimeError):
    pass


@dataclass(frozen=True)
class Example:
    uid: str
    text: str
    target: str
    label: str
    group: str = ""        # leakage unit: post, author or source record
    topic: str = ""        # topic identity for seen/unseen reporting
    seen: str = ""         # dataset-provided seen flag (VAST), "" when absent
    synthetic: bool = False
    language: str = ""
    aux: str = ""          # SemEval sentiment label: auxiliary task only, never a stance input at test time


@dataclass
class TaskData:
    name: str
    labels: list[str]
    train: list[Example]
    dev: list[Example]
    extra_eval: dict[str, list[Example]] = field(default_factory=dict)
    notes: dict = field(default_factory=dict)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _jsonl(path: Path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def dedupe(rows: list[Example]) -> tuple[list[Example], dict]:
    """One copy per (normalised text, normalised target); drop every copy of a pair whose labels disagree."""
    buckets: dict[tuple[str, str], list[Example]] = defaultdict(list)
    removed = {"empty": 0, "duplicates": 0, "conflicts": 0}
    for r in rows:
        key = text_key(r.text)
        if not key or not r.target.strip():
            removed["empty"] += 1
        else:
            buckets[(key, text_key(r.target))].append(r)
    out = []
    for copies in buckets.values():
        if len({c.label for c in copies}) > 1:
            removed["conflicts"] += len(copies)
        else:
            out.append(copies[0])
            removed["duplicates"] += len(copies) - 1
    return out, removed


# ---- VAST --------------------------------------------------------------------------------------------

VAST_CODES = {"0": "con", "1": "pro", "2": "neutral"}  # authors' data README


def _vast_rows(path: Path, split: str) -> list[Example]:
    rows = _read_csv(path)
    need = {"post", "new_topic", "topic_str", "label", "type_idx", "seen?"}
    if not rows or not need <= set(rows[0]):
        raise DataError(f"{path.name}: expected columns {sorted(need)}")
    out = []
    for i, r in enumerate(rows):
        kind = r["type_idx"].strip().removesuffix(".0")
        code = r["label"].strip().removesuffix(".0")
        if kind not in {"1", "2", "3", "4"} or code not in VAST_CODES:
            raise DataError(f"{path.name}: unknown type_idx or label code")
        # A synthetic neutral pair (type 4) joins a post with a topic borrowed from another pair; that topic is in
        # topic_str. Its new_topic is the post's own topic, whose real pro/con pair is a separate row.
        topic = r["topic_str"] if kind == "4" else r["new_topic"]
        out.append(Example(f"vast:{split}:{i}", r["post"], topic, VAST_CODES[code],
                           group="post:" + digest(text_key(r["post"])), topic=text_key(topic),
                           seen=r["seen?"].strip().removesuffix(".0"), synthetic=kind == "4", language="en"))
    return out


def load_vast(root: Path = EXTERNAL_ROOT, synthetic_train: bool = False) -> TaskData:
    train_all = _vast_rows(root / "vast" / "vast_train.csv", "train")
    dev_all = _vast_rows(root / "vast" / "vast_dev.csv", "dev")
    train, t_removed = dedupe([r for r in train_all if synthetic_train or not r.synthetic])
    dev, d_removed = dedupe([r for r in dev_all if not r.synthetic])
    synth_dev, _ = dedupe([r for r in dev_all if r.synthetic])
    return TaskData("vast", VAST_LABELS, train, dev, {"dev_synthetic_neutral": synth_dev}, notes={
        "raw": {"train": len(train_all), "dev": len(dev_all)},
        "synthetic_type4": {"train": sum(r.synthetic for r in train_all), "dev": sum(r.synthetic for r in dev_all)},
        "synthetic_in_train": synthetic_train,
        "removed": {"train": t_removed, "dev": d_removed},
        "licence": "No licence file in the authors' repository; used locally for research only, not redistributed.",
    })


# ---- SemEval-2016 ------------------------------------------------------------------------------------

_TWEET_NOISE = re.compile(r"https?://\S+|#semst\b|@\w+", re.I)


def clean_tweet(s: str) -> str:
    """Drop links, handles and the collection tag; keep stance-bearing hashtags."""
    return " ".join(_TWEET_NOISE.sub(" ", s).split())


def _audit(name: str, root: Path) -> list[tuple[dict, str]]:
    status = {r["record_id"]: r["status"] for r in _jsonl(root / name / "eligibility.jsonl")}
    return [(r, status[r["record_id"]]) for r in _jsonl(root / name / "records.jsonl")]


def internal_split(rows: list[Example], strata, fold: int = 0, k: int = 5) -> tuple[list[Example], list[Example]]:
    """Grouped, stratified 1-in-k hold-out of a training pool. Deterministic."""
    from sklearn.model_selection import StratifiedGroupKFold

    cv = StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=SEED)
    tr, te = list(cv.split(rows, [strata(r) for r in rows], [r.group for r in rows]))[fold]
    return [rows[i] for i in tr], [rows[i] for i in te]


def load_semeval(root: Path = AUDIT_ROOT, task: str = "stance") -> TaskData:
    """Primary dev is a fresh grouped 20% hold-out of the audited training pool (the 100 trial tweets were
    already reported in Phase 3A, so they are a secondary check only). Official tests stay locked."""
    pool, trial = [], []
    for r, status in _audit("semeval2016", root):
        if r["split"] not in {"train", "trial"}:
            continue  # test_a / test_b: locked, labels never read into an experiment
        label = r["original_stance_label"] if task == "stance" else r["original_sentiment_label"]
        text = clean_tweet(r["original_text"])
        ex = Example(r["record_id"], text, r["target"], label, group="txt:" + digest(text_key(text)),
                     topic=r["target_id"], language="en", aux=r["original_sentiment_label"] or "")
        if r["split"] == "train" and status == "train_candidate" and text:
            pool.append(ex)
        elif r["split"] == "trial" and status == "reserved_validation" and text:
            trial.append(ex)
    train, dev = internal_split(pool, lambda e: f"{e.topic}|{e.label}")
    labels = SEMEVAL_LABELS if task == "stance" else SENTIMENT_LABELS
    return TaskData("semeval" if task == "stance" else "sentiment", labels, train, dev,
                    {"trial_previously_reported": trial},
                    notes={"pool": len(pool), "dev_rule": "StratifiedGroupKFold k=5 fold 0, strata target|label, "
                           "groups normalised text", "official_tests": "locked (not loaded)"})


def leave_one_target_out(task: TaskData) -> dict[str, tuple[list[Example], list[Example]]]:
    pool = task.train + task.dev
    return {t: ([r for r in pool if r.topic != t], [r for r in pool if r.topic == t])
            for t in sorted({r.topic for r in pool})}


# ---- X-Stance ----------------------------------------------------------------------------------------

def load_xstance(root: Path = AUDIT_ROOT, noncommercial: bool = False) -> TaskData:
    if not noncommercial:
        raise DataError("X-Stance is CC BY-NC 4.0: pass --noncommercial to confirm non-commercial research use.")
    train, dev = [], []
    for r, status in _audit("xstance", root):
        ex = Example(r["record_id"], r["original_text"], r["target"], r["original_stance_label"],
                     group="author:" + str(r["source_metadata"].get("author")), topic=str(r["target_id"]),
                     language=r["language"] or "")
        if r["split"] == "train" and status == "train_candidate":
            train.append(ex)
        elif r["split"] == "valid" and status == "reserved_validation":
            dev.append(ex)
    return TaskData("xstance", XSTANCE_LABELS, train, dev, notes={
        "binary": True, "official_test": "locked (not loaded)", "licence": "CC BY-NC 4.0, (c) smartvote.ch"})


# ---- Canadian pilot ----------------------------------------------------------------------------------

def load_canada(project: Path = REPO_ROOT) -> TaskData:
    base = project / "data" / "processed"
    source = {r["unique_id"]: r["source_record_id"].strip()
              for r in _read_csv(base / "canonical_corpus" / "unique_texts_labeled.csv")}

    def get(split: str) -> list[Example]:
        out = []
        for i, r in enumerate(_read_csv(base / "stance_classification_splits" / f"{split}.csv")):
            ident = r["source_unique_id"]
            target = f"{r['policy_context']} {r['policy_section']}".strip()
            out.append(Example(f"canada:{split}:{i}", r["comment_text"], target, r["annotator_label"],
                               group=r["source_dataset"] + "|" + (source.get(ident) or ident),
                               topic=text_key(target), language="en"))
        return out

    train, dev = get("train"), get("val")
    if (len(train), len(dev)) != (175, 38):
        raise DataError("Unexpected Canadian split sizes")
    return TaskData("canada", CANADA_LABELS, train, dev, notes={
        "labels": "single-annotator pilot; not independently adjudicated", "test": "locked (37 rows, not loaded)",
        "historical_labels": "excluded: not gold"})


def with_rows(task: TaskData, train: list[Example], dev: list[Example], name: str | None = None) -> TaskData:
    return replace(task, train=train, dev=dev, name=name or task.name)
