"""MyGov labelling sprint: a 250-item sample, blank A/B sheets, agreement, adjudicated labels, MuRIL vs zero-shot.

    # 1. sample the items and write blank sheets for annotators A and B (metadata only, no comment text)
    python -m ml.indian_stance.labelling_sprint prepare \
        --reuse-steward "%LOCALAPPDATA%/PolicyLens/steward_review/mygov_main_01_review_v3/steward_redactions.csv"
    # 2. a steward removes names and identifiers from the items in steward_needed.csv (MyGov condition 1) ...
    python -m ml.indian_stance.steward_review prepare --sheet <sprint>/steward_needed.csv --subset all --out-dir <dir>
    python -m ml.indian_stance.steward_review review --workbench <dir> --steward <initials>
    python -m ml.indian_stance.steward_review export --workbench <dir>
    #    ... and the approved texts are merged into one file covering every sprint item
    python -m ml.indian_stance.labelling_sprint merge-steward --exports <main_01 v3 export> <dir>/steward_redactions.csv
    #    (--corrections <export>: a later re-review whose text replaces the earlier approval of the same items)
    # 3. add the approved text to each blank sheet, one folder per annotator
    python -m ml.indian_stance.materialize_text --sheet <sprint>/mygov_sprint_250_annotator_A.csv \
        --out-dir data/annotations/indian/mygov_sprint_250_A_v1 --steward-redactions <merged file>
    #    (the same for B)
    # 4. A and B annotate independently with codebook v2 (docs/annotation/LABELLING_SPRINT_GUIDE.md), then validate
    # 5. once both sheets are filled: Cohen's kappa and the list of items to adjudicate
    python -m ml.indian_stance.labelling_sprint agree --a <A sheet> --b <B sheet>
    # 6. the adjudicator fills adjudication_sheet.csv; then the label file and MuRIL vs zero-shot
    python -m ml.indian_stance.labelling_sprint finetune --a <A sheet> --b <B sheet> --adjudication <filled sheet>

Sampling (fixed seed): the 49 pilot items are excluded; every non-Latin item (Devanagari, mixed, other) is
included; the rest is a proportional stratified sample of the Latin-script items by length band (tertiles of word
count) x whether the item is flagged (possible truncation, attachment or a duplicate group).

Evaluation (fixed before any label exists, nothing is tuned on the labels): grouped stratified k-fold over the
adjudicated labels. In each fold MuRIL (google/muril-base-cased, pinned revision) is fine-tuned on the training part
and predicts the held-out part; zero-shot (the project's multilingual NLI model) needs no training and is scored on
the same held-out items, as are a TF-IDF + logistic regression baseline and the majority class. Macro-F1 over the
four stance classes, pooled over folds, with a paired bootstrap CI for MuRIL minus zero-shot.

Privacy: sheets with text, steward files, adjudication sheets, label files and models stay local and gitignored
(or outside the repository and outside OneDrive). Commands print counts and item IDs only, never comment text.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Callable, Sequence

import numpy as np
import pandas as pd

import ml.pipeline  # noqa: F401  (sets USE_TF=0 / TRANSFORMERS_NO_TF=1 before transformers is imported)
from ml.indian_stance.annotation_schema import LABEL_FIELDS_COMMON, MYGOV_BATCH_FIELDS, STANCE_LABELS, is_deferred
from ml.indian_stance.common import REPO_ROOT, sha256_file, utc_now, write_csv, write_json

SPRINT = "sprint_250"
DEFAULT_N = 250
SEED = 20261213
ANNOTATION_ROOT = REPO_ROOT / "data" / "annotations" / "indian"
BATCH_ITEMS = ANNOTATION_ROOT / "mygov_batch_v2" / "mygov_batch_v2_items.csv"
SPRINT_DIR = ANNOTATION_ROOT / "mygov_sprint_250_v1"
AGREE_DIR = ANNOTATION_ROOT / "mygov_sprint_250_agreement_v1"
RESULTS_DIR = ANNOTATION_ROOT / "mygov_sprint_250_muril_v1"
SHEET_NAME = "mygov_sprint_250_annotator_{side}.csv"
PILOT_PHASE = "pilot_50"
SYNTHETIC_EXAMPLES = REPO_ROOT / "docs" / "annotation" / "STANCE_CODEBOOK_v2_EXAMPLES.csv"

MURIL_MODEL = "google/muril-base-cased"
MURIL_REVISION = "afd9f36c7923d54e97903922ff1b260d091d202f"  # pinned (feasibility gate 3)
# Fixed a priori; with ~250 labels there is no room for a tuning split.
MURIL_DEFAULTS = {"epochs": 4, "batch_size": 8, "learning_rate": 3e-5, "max_length": 128, "weight_decay": 0.01,
                  "warmup_fraction": 0.1, "freeze_word_embeddings": True, "class_weights": "balanced"}
FOLDS = 5
BOOTSTRAP = 1000


class SprintError(RuntimeError):
    pass


def _private_dir(path: Path) -> None:
    """Inside the repository a folder must be gitignored; outside it, not under OneDrive."""
    from ml.indian_stance.materialize_text import is_gitignored

    p = Path(path).resolve()
    if p.is_relative_to(REPO_ROOT):
        if not is_gitignored(p):
            raise SprintError(f"{p} is inside the repository but not gitignored; sprint files are private")
    elif "onedrive" in str(p).lower():
        raise SprintError(f"{p} is under OneDrive (cloud-synced); keep sprint files on this machine only")


# ---- 1. sampling and blank sheets -------------------------------------------------

def _largest_remainder(sizes: dict[str, int], k: int) -> dict[str, int]:
    total = sum(sizes.values())
    raw = {s: n * k / total for s, n in sizes.items()}
    out = {s: int(math.floor(v)) for s, v in raw.items()}
    for s in sorted(raw, key=lambda s: (-(raw[s] - out[s]), s))[: k - sum(out.values())]:
        out[s] += 1
    return out


def sample_items(items: pd.DataFrame, word_counts: dict[str, int], n: int = DEFAULT_N, seed: int = SEED) -> pd.DataFrame:
    """items: batch v2 item rows. word_counts: representative_comment_id -> words. Returns the sample with a
    `stratum` column, in a seeded random annotation order."""
    pool = items[items.legacy_annotation_batch != PILOT_PHASE].copy()
    pool["_words"] = pool.representative_comment_id.map(word_counts)
    if pool._words.isna().any():
        raise SprintError(f"{int(pool._words.isna().sum())} item(s) have no source text to measure")
    non_latin = pool.script_detected.str.lower() != "latin"
    must = pool[non_latin].copy()
    must["stratum"] = "non_latin|" + must.script_detected.str.lower()
    rest = pool[~non_latin].copy()
    k = n - len(must)
    if k < 0 or k > len(rest):
        raise SprintError(f"cannot draw {n} items: {len(must)} non-Latin items must be included and {len(rest)} "
                          "Latin-script items are available")
    band = pd.qcut(rest._words.rank(method="first"), 3, labels=["short", "medium", "long"]).astype(str)
    flagged = ((rest.possible_truncation == "True") | (rest.has_attachment == "True")
               | (rest.group_size.astype(int) > 1))
    rest["stratum"] = "latin|" + band + "|" + np.where(flagged, "flagged", "plain")
    quotas = _largest_remainder(rest.stratum.value_counts().to_dict(), k)
    rng = np.random.default_rng(seed)
    picked = []
    for s in sorted(quotas):
        ids = sorted(rest.item_id[rest.stratum == s])
        picked += list(rng.choice(ids, size=quotas[s], replace=False))
    sel = pd.concat([must, rest[rest.item_id.isin(picked)]]).sort_values("item_id").drop(columns="_words")
    sel = sel.iloc[rng.permutation(len(sel))].reset_index(drop=True)
    sel["sprint_order"] = range(1, len(sel) + 1)
    return sel


def read_approved_export(path: Path) -> dict[str, str]:
    """A steward_review export (item_id, redacted_text) whose export_manifest.json still matches it, so only
    texts a named steward approved, unchanged since, are reused."""
    from ml.indian_stance.materialize_text import NAMED_SIGNOFF_RE, STEWARD_COLUMNS

    path = Path(path)
    man_path = path.parent / "export_manifest.json"
    if not man_path.is_file():
        raise SprintError(f"{path}: no export_manifest.json beside it; only steward_review exports can be reused")
    man = json.loads(man_path.read_text(encoding="utf-8"))
    if man.get("sha256") != sha256_file(path):
        raise SprintError(f"{path}: file changed since the steward exported it (hash differs from export_manifest.json)")
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    if set(df.columns) != STEWARD_COLUMNS or df.item_id.duplicated().any():
        raise SprintError(f"{path}: expected unique item_id + redacted_text rows")
    out = {i: t for i, t in zip(df.item_id, df.redacted_text) if t.strip()}
    if any(NAMED_SIGNOFF_RE.search(t) for t in out.values()):
        raise SprintError(f"{path}: a text still carries a named sign-off")
    return out


def _merge_approvals(exports: Sequence[Path], ids: set[str]) -> tuple[dict[str, str], dict]:
    merged, per_file = {}, {}
    for p in exports:
        got = {k: v for k, v in read_approved_export(p).items() if k in ids}
        clash = sorted(k for k in got if k in merged and merged[k] != got[k])
        if clash:
            raise SprintError(f"{len(clash)} item(s) were approved with different text in two exports, e.g. {clash[:3]}")
        merged.update(got)
        per_file[str(p)] = len(got)
    return merged, per_file


def _blank_sheet(sel: pd.DataFrame) -> pd.DataFrame:
    sheet = pd.DataFrame({f: sel[f] if f in sel.columns else "" for f in MYGOV_BATCH_FIELDS})
    sheet["batch_version"] = "mygov_sprint_250_v1"
    sheet["legacy_annotation_batch"] = SPRINT  # the phase column materialize_text / agreement read
    sheet["annotation_order"] = sel.sprint_order.astype(str)
    for f in LABEL_FIELDS_COMMON + ["clause_referenced", "concern_type", "requested_action"]:
        sheet[f] = ""
    return sheet[MYGOV_BATCH_FIELDS]


def prepare(out_dir: Path = SPRINT_DIR, items_csv: Path = BATCH_ITEMS, source_root: Path | None = None,
            n: int = DEFAULT_N, seed: int = SEED, reuse_steward: Sequence[Path] = ()) -> dict:
    from ml.indian_stance.common import resolve_source_root

    _private_dir(out_dir)
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists; sprint folders are write-once. Use a new version name.")
    items = pd.read_csv(items_csv, dtype=str, keep_default_na=False)
    root = Path(source_root) if source_root else resolve_source_root(None)
    clean = pd.read_csv(root / "processed" / "mygov_comments_clean.csv", dtype=str, keep_default_na=False)
    words = {i: len(t.split()) for i, t in zip(clean.comment_id, clean.comment_text)}
    sel = sample_items(items, words, n, seed)
    approved, per_file = _merge_approvals(reuse_steward, set(sel.item_id))
    sheet = _blank_sheet(sel)
    need = sheet[~sheet.item_id.isin(approved)]

    out_dir.mkdir(parents=True)
    item_cols = [c for c in items.columns if c not in ("text_status",)] + ["stratum", "sprint_order"]
    write_csv(out_dir / "sprint_items.csv", sel[item_cols].to_dict("records"), item_cols)
    for side in ("A", "B"):
        write_csv(out_dir / SHEET_NAME.format(side=side), sheet.to_dict("records"), MYGOV_BATCH_FIELDS)
    write_csv(out_dir / "steward_needed.csv", need.to_dict("records"), MYGOV_BATCH_FIELDS)
    pool = items[items.legacy_annotation_batch != PILOT_PHASE]
    summary = {
        "items": len(sel), "seed": seed, "excluded_pilot_items": int((items.legacy_annotation_batch == PILOT_PHASE).sum()),
        "pool": len(pool), "scripts": sel.script_detected.value_counts().to_dict(),
        "non_latin_in_pool": int((pool.script_detected.str.lower() != "latin").sum()),
        "strata": sel.stratum.value_counts().sort_index().to_dict(),
        "pii_handling": sel.pii_handling.value_counts().to_dict(),
        "steward_text_reused": len(approved), "steward_text_reused_by_export": per_file,
        "steward_review_needed": len(need), "codebook": "docs/annotation/STANCE_CODEBOOK_v2.md (PROPOSED v2)",
        "annotation_started": False,
    }
    write_json(out_dir / "manifest.json", {
        "created_utc": utc_now(), "contains_comment_text": False, "summary": summary,
        "inputs": {"items": {"path": str(items_csv), "sha256": sha256_file(items_csv)}},
        "outputs": {p.name: sha256_file(p) for p in sorted(out_dir.glob("*.csv"))}})
    return {**summary, "out_dir": str(out_dir)}


def merge_steward(exports: Sequence[Path], sprint_dir: Path = SPRINT_DIR, out_dir: Path | None = None,
                  corrections: Sequence[Path] = ()) -> dict:
    """One steward file (item_id, redacted_text) covering every sprint item, for materialize_text. `corrections`:
    exports of a later steward review; their text replaces the earlier approval of the same items."""
    from ml.indian_stance.steward_review import check_storage

    ids = set(pd.read_csv(Path(sprint_dir) / "sprint_items.csv", dtype=str).item_id)
    merged, per_file = _merge_approvals(exports, ids)
    fixed, per_correction = _merge_approvals(corrections, ids)
    merged.update(fixed)
    missing = sorted(ids - set(merged))
    if missing:
        raise SprintError(f"approved steward text covers {len(merged)}/{len(ids)} sprint items; still needed e.g. "
                          f"{missing[:5]} (see steward_needed.csv)")
    out_dir = Path(out_dir or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PolicyLens" / "steward_review"
                   / "mygov_sprint_250_merged_v1")
    check_storage(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists; use a new folder name")
    out_dir.mkdir(parents=True)
    rows = [{"item_id": i, "redacted_text": merged[i]} for i in sorted(merged)]
    write_csv(out_dir / "steward_redactions.csv", rows, ["item_id", "redacted_text"])
    write_json(out_dir / "merge_manifest.json", {"created_utc": utc_now(), "contains_comment_text": True,
                                                  "do_not_share": True, "items": len(rows), "by_export": per_file,
                                                  "corrections_by_export": per_correction,
                                                  "sha256": sha256_file(out_dir / "steward_redactions.csv")})
    return {"items": len(rows), "by_export": per_file, "corrections_by_export": per_correction,
            "out": str(out_dir / "steward_redactions.csv")}


# ---- 2. agreement and the adjudication list ------------------------------------------

def _deferred_ids(paths: Sequence[Path]) -> set[str]:
    ids = set()
    for p in paths:
        df = pd.read_csv(p, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        ids |= {r["item_id"] for r in df.to_dict("records") if is_deferred(r)}
    return ids


def agree(a: Sequence[Path], b: Sequence[Path], out_dir: Path = AGREE_DIR, allow_partial: bool = False) -> dict:
    """Cohen's kappa (via ml.indian_stance.agreement) and the items an adjudicator must decide."""
    from ml.indian_stance.agreement import load_side, measure

    A, B = load_side(list(a), "A"), load_side(list(b), "B")
    deferred = _deferred_ids(a) | _deferred_ids(b)
    open_a = set(A.item_id[~A.annotated]) - deferred
    open_b = set(B.item_id[~B.annotated]) - deferred
    if (open_a or open_b) and not allow_partial:
        raise SprintError(f"sheets are not finished: A has {len(open_a)} and B {len(open_b)} item(s) with neither a "
                          "label nor a language deferral (use --allow-partial to measure anyway)")
    s = measure(list(a), list(b), out_dir)
    adj = pd.read_csv(Path(out_dir) / "adjudication_sheet.csv", dtype=str, keep_default_na=False)
    return {"agreement": s["agreement"], "coverage": s["coverage"],
            "adjudicate": adj[["item_id", "reason_for_adjudication"]].to_dict("records"),
            "deferred_need_language_reader": sorted(deferred),
            "adjudication_sheet": str(Path(out_dir) / "adjudication_sheet.csv")}


# ---- 3. MuRIL fine-tuning vs zero-shot ----------------------------------------------------

def folds_for(labels: Sequence[str], groups: Sequence[str], k: int = FOLDS, seed: int = SEED) -> list[np.ndarray]:
    """Held-out index arrays: grouped (duplicate texts never straddle folds) and stratified by label."""
    import warnings

    from sklearn.model_selection import StratifiedGroupKFold

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # "least populated class has fewer than k members": reported instead
        sgk = StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=seed)
        return [test for _, test in sgk.split(np.zeros(len(labels)), list(labels), list(groups))]


def class_warnings(labels: Sequence[str], groups: Sequence[str], k: int) -> list[str]:
    """Classes with fewer independent groups than folds: some fold trains or is scored without them."""
    out = []
    for lab in STANCE_LABELS:
        n = len({g for x, g in zip(labels, groups) if x == lab})
        if n < k:
            out.append(f"{lab}: {n} independent item(s) for {k} folds; its scores, and macro-F1, are not meaningful")
    return out


def macro_f1(y_true, y_pred) -> float:
    from sklearn.metrics import f1_score

    return float(f1_score(y_true, y_pred, labels=list(STANCE_LABELS), average="macro", zero_division=0))


def per_class_f1(y_true, y_pred) -> dict[str, float]:
    from sklearn.metrics import f1_score

    v = f1_score(y_true, y_pred, labels=list(STANCE_LABELS), average=None, zero_division=0)
    return {lab: round(float(x), 4) for lab, x in zip(STANCE_LABELS, v)}


def paired_bootstrap(y, p1, p2, n: int = BOOTSTRAP, seed: int = SEED) -> dict:
    """Macro-F1(p1) - macro-F1(p2), resampling items with replacement."""
    y, p1, p2 = map(np.asarray, (y, p1, p2))
    rng = np.random.default_rng(seed)
    d = []
    for _ in range(n):
        i = rng.integers(0, len(y), len(y))
        d.append(macro_f1(y[i], p1[i]) - macro_f1(y[i], p2[i]))
    return {"difference": round(macro_f1(y, p1) - macro_f1(y, p2), 4),
            "ci95": [round(float(np.percentile(d, 2.5)), 4), round(float(np.percentile(d, 97.5)), 4)],
            "share_positive": round(float(np.mean(np.asarray(d) > 0)), 4), "resamples": n}


class MurilFineTuner:
    """Plain PyTorch fine-tuning of a BERT-style encoder with a 4-class head (no Trainer/accelerate needed).
    The word-embedding matrix (152M of MuRIL's 238M parameters) is frozen by default: it cuts optimizer memory
    by ~2.4 GB on CPU and leaves less to overfit with a few hundred labels."""

    def __init__(self, model_name: str = MURIL_MODEL, revision: str | None = MURIL_REVISION,
                 allow_download: bool = False, seed: int = SEED, **params):
        self.model_name, self.revision, self.allow_download, self.seed = model_name, revision, allow_download, seed
        self.params = {**MURIL_DEFAULTS, **params}
        self._tok = None
        self.model = None

    def _kw(self) -> dict:
        kw = {"local_files_only": not self.allow_download}
        if self.revision and not Path(self.model_name).is_dir():
            kw["revision"] = self.revision
        return kw

    def tokenizer(self):
        if self._tok is None:
            from transformers import AutoTokenizer

            self._tok = AutoTokenizer.from_pretrained(self.model_name, **self._kw())
        return self._tok

    def fit(self, texts: Sequence[str], labels: Sequence[str]) -> "MurilFineTuner":
        import torch
        from transformers import AutoModelForSequenceClassification, get_linear_schedule_with_warmup

        p = self.params
        torch.manual_seed(self.seed)
        rng = np.random.default_rng(self.seed)
        lab2id = {lab: i for i, lab in enumerate(STANCE_LABELS)}
        y = torch.tensor([lab2id[x] for x in labels])
        self.model = AutoModelForSequenceClassification.from_pretrained(
            self.model_name, num_labels=len(STANCE_LABELS), id2label=dict(enumerate(STANCE_LABELS)), label2id=lab2id,
            **self._kw())
        if p["freeze_word_embeddings"]:
            self.model.get_input_embeddings().weight.requires_grad = False
        counts = np.bincount(y.numpy(), minlength=len(STANCE_LABELS))
        w = np.where(counts > 0, len(y) / (len(STANCE_LABELS) * np.maximum(counts, 1)), 0.0)
        loss_fn = torch.nn.CrossEntropyLoss(weight=torch.tensor(w, dtype=torch.float) if p["class_weights"] else None)
        trainable = [q for q in self.model.parameters() if q.requires_grad]
        opt = torch.optim.AdamW(trainable, lr=p["learning_rate"], weight_decay=p["weight_decay"])
        steps = p["epochs"] * math.ceil(len(y) / p["batch_size"])
        sched = get_linear_schedule_with_warmup(opt, int(p["warmup_fraction"] * steps), steps)
        tok = self.tokenizer()
        self.model.train()
        for _ in range(p["epochs"]):
            order = rng.permutation(len(y))
            for s in range(0, len(order), p["batch_size"]):
                idx = order[s : s + p["batch_size"]]
                enc = tok([texts[i] for i in idx], truncation=True, max_length=p["max_length"], padding=True,
                          return_tensors="pt")
                loss = loss_fn(self.model(**enc).logits, y[idx])
                loss.backward()
                torch.nn.utils.clip_grad_norm_(trainable, 1.0)
                opt.step()
                sched.step()
                opt.zero_grad()
        return self

    def predict(self, texts: Sequence[str]) -> list[str]:
        import torch

        tok = self.tokenizer()
        self.model.eval()
        out = []
        with torch.no_grad():
            for s in range(0, len(texts), 32):
                enc = tok(list(texts[s : s + 32]), truncation=True, max_length=self.params["max_length"], padding=True,
                          return_tensors="pt")
                out += [STANCE_LABELS[i] for i in self.model(**enc).logits.argmax(-1).tolist()]
        return out

    def save(self, out: Path) -> None:
        self.model.save_pretrained(out)
        self.tokenizer().save_pretrained(out)


def zero_shot_predictor(allow_download: bool = False) -> Callable[[Sequence[str]], list[str]]:
    from ml.pipeline.sources import MYGOV_TITLE
    from ml.pipeline.stance import load_stance_classifier, stance_target_from_title

    target = stance_target_from_title(MYGOV_TITLE)
    clf = load_stance_classifier("zeroshot", target=target, allow_download=allow_download)
    return lambda texts: [r.label for r in clf.predict_batch([(t, target, "") for t in texts])]


def tfidf_baseline(train_x, train_y, test_x, seed: int = SEED) -> list[str]:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    pipe = make_pipeline(TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True),
                         LogisticRegression(class_weight="balanced", max_iter=5000, random_state=seed))
    return list(pipe.fit(list(train_x), list(train_y)).predict(list(test_x)))


def evaluate(labels: pd.DataFrame, make_finetuner: Callable[[], MurilFineTuner],
             zero_shot: Callable[[Sequence[str]], list[str]], k: int = FOLDS, seed: int = SEED,
             scripts: dict[str, str] | None = None, log: Callable[[str], None] = print) -> tuple[dict, pd.DataFrame]:
    """labels: item_id, text, stance, text_group_id. Returns (aggregate report, out-of-fold predictions without text)."""
    texts, y = labels.text.tolist(), labels.stance.tolist()
    folds = folds_for(y, labels.text_group_id.tolist(), k, seed)
    warnings_ = class_warnings(y, labels.text_group_id.tolist(), k)
    for w in warnings_:
        log(f"[WARNING] {w}")
    oof = pd.DataFrame({"item_id": labels.item_id, "gold": y, "fold": -1, "muril": "", "zero_shot": "",
                        "tfidf_lr": "", "majority": ""})
    t0 = time.time()
    zs = zero_shot(texts)
    zs_seconds = time.time() - t0
    oof["zero_shot"] = zs
    fold_seconds = []
    for f, test in enumerate(folds):
        train = np.setdiff1d(np.arange(len(y)), test)
        tx, ty = [texts[i] for i in train], [y[i] for i in train]
        t0 = time.time()
        model = make_finetuner().fit(tx, ty)
        oof.loc[test, "muril"] = model.predict([texts[i] for i in test])
        fold_seconds.append(round(time.time() - t0, 1))
        oof.loc[test, "tfidf_lr"] = tfidf_baseline(tx, ty, [texts[i] for i in test], seed)
        oof.loc[test, "majority"] = pd.Series(ty).mode().iloc[0]
        oof.loc[test, "fold"] = f
        log(f"fold {f + 1}/{len(folds)}: {len(train)} train / {len(test)} held out, {fold_seconds[-1]}s, "
            f"MuRIL macro-F1 {macro_f1(oof.gold[test], oof.muril[test]):.3f}, "
            f"zero-shot {macro_f1(oof.gold[test], oof.zero_shot[test]):.3f}")
    models = ["muril", "zero_shot", "tfidf_lr", "majority"]
    report = {
        "n_labels": len(y), "folds": len(folds), "seed": seed, "class_warnings": warnings_,
        "label_distribution": pd.Series(y).value_counts().reindex(STANCE_LABELS, fill_value=0).astype(int).to_dict(),
        "models": {m: {"macro_f1": round(macro_f1(oof.gold, oof[m]), 4),
                       "accuracy": round(float((oof.gold == oof[m]).mean()), 4),
                       "per_class_f1": per_class_f1(oof.gold, oof[m]),
                       "fold_macro_f1": [round(macro_f1(oof.gold[oof.fold == f], oof[m][oof.fold == f]), 4)
                                         for f in range(len(folds))]} for m in models},
        "muril_minus_zero_shot": paired_bootstrap(oof.gold, oof.muril, oof.zero_shot, seed=seed),
        "timing_seconds": {"zero_shot_all_items": round(zs_seconds, 1), "muril_per_fold": fold_seconds},
    }
    if scripts:
        sc = oof.item_id.map(scripts).fillna("unknown").str.lower()
        report["by_script"] = {s: {"n": int((sc == s).sum()),
                                   **{f"{m}_correct": int(((oof.gold == oof[m]) & (sc == s)).sum()) for m in models}}
                               for s in sorted(set(sc))}
    return report, oof


def render_report(r: dict, header: dict) -> str:
    L = ["# MyGov labelling sprint: MuRIL fine-tuning vs zero-shot", "",
         f"Adjudicated labels: **{r['n_labels']}** {r['label_distribution']}; {r['folds']}-fold grouped stratified "
         f"cross-validation (seed {r['seed']}). MuRIL `{header['muril_model']}` @ `{header['muril_revision']}`, "
         f"fixed hyperparameters {header['muril_params']}.", "",
         *[f"> **Too few examples.** {w}." for w in r.get("class_warnings", [])], "",
         "| Model | Macro-F1 | Accuracy | F1 Support | F1 Oppose | F1 Neutral | F1 Unclear | Macro-F1 per fold |",
         "|---|---|---|---|---|---|---|---|"]
    names = {"muril": "MuRIL (fine-tuned)", "zero_shot": "Zero-shot mDeBERTa", "tfidf_lr": "TF-IDF + LR",
             "majority": "Majority class"}
    for m, v in r["models"].items():
        pc = v["per_class_f1"]
        L.append(f"| {names[m]} | {v['macro_f1']:.3f} | {v['accuracy']:.3f} | {pc['Support']:.3f} | {pc['Oppose']:.3f} "
                 f"| {pc['Neutral']:.3f} | {pc['Unclear']:.3f} | {', '.join(f'{x:.2f}' for x in v['fold_macro_f1'])} |")
    d = r["muril_minus_zero_shot"]
    L += ["", f"MuRIL minus zero-shot macro-F1: **{d['difference']:+.3f}**, paired bootstrap 95% CI {d['ci95']} "
          f"({d['resamples']} resamples; MuRIL ahead in {d['share_positive']:.0%})."]
    if "by_script" in r:
        L += ["", "Correct predictions by script: " + "; ".join(
            f"{s} n={v['n']}: MuRIL {v['muril_correct']}, zero-shot {v['zero_shot_correct']}" for s, v in r["by_script"].items())]
    L += ["", "_Aggregates only. Labels are double-annotated and adjudicated (codebook v2, proposed); a few hundred "
          "items from one consultation give wide intervals. Neither model's output becomes a finding._", ""]
    return "\n".join(L)


def finetune(a: Sequence[Path], b: Sequence[Path], adjudication: Path | None, out_dir: Path = RESULTS_DIR,
             allow_download: bool = False, k: int = FOLDS, save_model: Path | None = None,
             make_finetuner: Callable[[], MurilFineTuner] | None = None,
             zero_shot: Callable[[Sequence[str]], list[str]] | None = None, sprint_dir: Path = SPRINT_DIR,
             muril_params: dict | None = None, provenance: Sequence[Path] = ()) -> dict:
    from ml.indian_stance.agreement import build_labels
    from ml.indian_stance.common import new_output_dir
    from ml.indian_stance.data_loader import load_labelled

    _private_dir(out_dir)
    if save_model:
        _private_dir(save_model)
    out_dir = new_output_dir(out_dir)
    built = build_labels(list(a), list(b), adjudication, out_dir / "adjudicated_labels.csv",
                         provenance=tuple(provenance))
    labels = load_labelled(out_dir / "adjudicated_labels.csv").reset_index(drop=True)
    params = {**MURIL_DEFAULTS, **(muril_params or {})}
    make_finetuner = make_finetuner or (lambda: MurilFineTuner(allow_download=allow_download, **params))
    zero_shot = zero_shot or zero_shot_predictor(allow_download)
    items = Path(sprint_dir) / "sprint_items.csv"
    scripts = (dict(pd.read_csv(items, dtype=str)[["item_id", "script_detected"]].values) if items.is_file() else None)
    report, oof = evaluate(labels, make_finetuner, zero_shot, k=k, scripts=scripts)
    probe = make_finetuner()
    header = {"muril_model": probe.model_name, "muril_revision": probe.revision, "muril_params": probe.params}
    write_csv(out_dir / "oof_predictions.csv", oof.to_dict("records"), list(oof.columns))
    write_json(out_dir / "report.json", {"created_utc": utc_now(), **header, "labels": built, **report,
                                         "contains_comment_text": "adjudicated_labels.csv only"})
    (out_dir / "report.md").write_text(render_report(report, header), encoding="utf-8")
    if save_model:
        final = make_finetuner().fit(labels.text.tolist(), labels.stance.tolist())
        final.save(Path(save_model))
    return {**report, "out_dir": str(out_dir)}


def throughput(n: int = 100, allow_download: bool = False, model_name: str = MURIL_MODEL) -> dict:
    """Feasibility gate 4: time one training pass and prediction on n SYNTHETIC codebook examples (no MyGov text)."""
    import psutil

    ex = pd.read_csv(SYNTHETIC_EXAMPLES, dtype=str, keep_default_na=False)
    ex = ex[ex.expected_stance.isin(STANCE_LABELS)]
    reps = -(-n // len(ex))
    texts = (ex.text.tolist() * reps)[:n]
    labels = (ex.expected_stance.tolist() * reps)[:n]
    proc = psutil.Process()
    m = MurilFineTuner(model_name=model_name, allow_download=allow_download, epochs=1)
    t0 = time.time()
    m.fit(texts, labels)
    train_s = time.time() - t0
    t0 = time.time()
    m.predict(texts)
    pred_s = time.time() - t0
    return {"examples": n, "train_seconds_per_epoch": round(train_s, 1), "predict_seconds": round(pred_s, 1),
            "rss_gb_after": round(proc.memory_info().rss / 2**30, 2),
            "ram_total_gb": round(psutil.virtual_memory().total / 2**30, 1), "params": m.params,
            "trainable_parameters": sum(p.numel() for p in m.model.parameters() if p.requires_grad),
            "total_parameters": sum(p.numel() for p in m.model.parameters())}


# ---- CLI ---------------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="sample the sprint items and write blank A/B sheets")
    p.add_argument("--out-dir", type=Path, default=SPRINT_DIR)
    p.add_argument("--items", type=Path, default=BATCH_ITEMS)
    p.add_argument("--source-root", type=Path, default=None)
    p.add_argument("--n", type=int, default=DEFAULT_N)
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--reuse-steward", type=Path, nargs="*", default=[],
                   help="steward_review exports whose approved text can be reused for sprint items")
    p = sub.add_parser("merge-steward", help="one steward file covering every sprint item")
    p.add_argument("--exports", type=Path, nargs="+", required=True)
    p.add_argument("--corrections", type=Path, nargs="*", default=[],
                   help="exports of a later re-review; they replace the earlier text of the same items")
    p.add_argument("--sprint-dir", type=Path, default=SPRINT_DIR)
    p.add_argument("--out-dir", type=Path, default=None)
    p = sub.add_parser("agree", help="Cohen's kappa and the adjudication list, once both sheets are filled")
    p.add_argument("--a", type=Path, nargs="+", required=True)
    p.add_argument("--b", type=Path, nargs="+", required=True)
    p.add_argument("--out-dir", type=Path, default=AGREE_DIR)
    p.add_argument("--allow-partial", action="store_true")
    p = sub.add_parser("finetune", help="adjudicated labels, then MuRIL vs zero-shot by cross-validation")
    p.add_argument("--a", type=Path, nargs="+", required=True)
    p.add_argument("--b", type=Path, nargs="+", required=True)
    p.add_argument("--adjudication", type=Path, default=None, help="the filled adjudication_sheet.csv")
    p.add_argument("--out-dir", type=Path, default=RESULTS_DIR)
    p.add_argument("--folds", type=int, default=FOLDS)
    p.add_argument("--allow-download", action="store_true")
    p.add_argument("--provenance", type=Path, nargs="*", default=[],
                   help="completed annotation_provenance.csv file(s); items not HUMAN_INDEPENDENT are left out")
    p.add_argument("--save-model", type=Path, default=None, help="also train on all labels and save (gitignored path)")
    p = sub.add_parser("throughput", help="time MuRIL on synthetic examples (feasibility gate 4)")
    p.add_argument("--n", type=int, default=100)
    p.add_argument("--allow-download", action="store_true")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.cmd == "prepare":
            res = prepare(args.out_dir, args.items, args.source_root, args.n, args.seed, args.reuse_steward)
        elif args.cmd == "merge-steward":
            res = merge_steward(args.exports, args.sprint_dir, args.out_dir, args.corrections)
        elif args.cmd == "agree":
            res = agree(args.a, args.b, args.out_dir, args.allow_partial)
            ag = res["agreement"]
            print(f"items annotated by both: {res['coverage']['items_both']}; kappa (decisions) "
                  f"{ag['cohen_kappa_decisions']} 95% CI {ag['cohen_kappa_decisions_95ci_bootstrap']}; kappa (stance "
                  f"only, n={ag['stance_only']['n_items']}) {ag['stance_only']['cohen_kappa']}")
            print(f"to adjudicate: {len(res['adjudicate'])} -> {res['adjudication_sheet']}")
            for r in res["adjudicate"]:
                print(f"  {r['item_id']}  {r['reason_for_adjudication']}")
            if res["deferred_need_language_reader"]:
                print(f"deferred (LANGUAGE), need a reader of the language: {res['deferred_need_language_reader']}")
            return 0
        elif args.cmd == "finetune":
            res = finetune(args.a, args.b, args.adjudication, args.out_dir, args.allow_download, args.folds, args.save_model,
                           provenance=args.provenance)
            print((Path(res["out_dir"]) / "report.md").read_text(encoding="utf-8"))
            return 0
        else:
            res = throughput(args.n, args.allow_download)
    except Exception as e:  # noqa: BLE001 -- report the refusal plainly
        if not isinstance(e, (SprintError, FileExistsError)) and e.__class__.__name__ not in (
                "AgreementError", "LabelValidationError", "ReviewError", "MaterializeError"):
            raise
        print(f"[REFUSED] {e}")
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
