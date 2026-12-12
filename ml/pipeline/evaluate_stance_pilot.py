"""Compare stance models with the two MyGov pilot annotators. Prints aggregates only.

    python -m ml.pipeline.evaluate_stance_pilot --models tfidf zeroshot

For each model it prints the same table used for the pilot review:
model vs annotator A, model vs annotator B, A vs B (accuracy, Cohen's kappa),
then the subset where A and B agree: model accuracy, the majority-class
baseline (always predict the subset's most common label), kappa, macro-F1
and the confusion matrix.

Decision rule (fixed before running): a model may become the provisional
default only if its accuracy on the agreed subset is strictly higher than the
majority-class baseline on that subset. With ~36 agreed items the margin is
small; a "beats" verdict is not evidence that the model is good.

Data: comment texts come from load_mygov_source (redacted, sign-offs/mentions
left out); labels from the two local review workbenches. No comment text,
item text or per-item label is printed: the MyGov clearance allows
aggregate-only reporting.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

LABELS = ["Support", "Oppose", "Neutral", "Unclear"]
REPO_ROOT = Path(__file__).resolve().parents[2]
ITEMS_CSV = REPO_ROOT / "data" / "annotations" / "indian" / "mygov_batch_v2" / "mygov_batch_v2_items.csv"


def _review_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "PolicyLens" / "steward_review"


def default_annotator_files() -> tuple[Path, Path]:
    base = _review_dir()
    return (base / "mygov_pilot_50_review_v1" / "review_workbench_labeled.csv",
            base / "mygov_pilot_50_review_v2" / "review_workbench_filled.csv")


def _norm(v) -> str:
    return str(v).strip().capitalize() if v is not None and str(v).strip() else ""


def load_pilot(a_csv: Path, b_csv: Path, items_csv: Path = ITEMS_CSV):
    """item_id, comment_id, A, B for every pilot item labelled by both annotators."""
    import pandas as pd

    a = pd.read_csv(a_csv, dtype=str)[["item_id", "human_label"]].rename(columns={"human_label": "A"})
    b = pd.read_csv(b_csv, dtype=str)[["item_id", "stance"]].rename(columns={"stance": "B"})
    items = pd.read_csv(items_csv, dtype=str)[["item_id", "representative_comment_id"]]
    df = a.merge(b, on="item_id").merge(items, on="item_id")
    df["A"], df["B"] = df.A.map(_norm), df.B.map(_norm)
    return df.rename(columns={"representative_comment_id": "comment_id"})[["item_id", "comment_id", "A", "B"]]


def pilot_table(a: list[str], b: list[str], model: list[str]) -> dict:
    """The comparison table as numbers. All three lists are aligned per item."""
    from collections import Counter

    from sklearn.metrics import cohen_kappa_score, confusion_matrix, f1_score

    def acc(x, y):
        return sum(p == q for p, q in zip(x, y)) / len(x) if x else float("nan")

    def kappa(x, y):
        return float(cohen_kappa_score(x, y, labels=LABELS)) if len(set(x) | set(y)) > 1 else float("nan")

    agreed = [(h, m) for h, other, m in zip(a, b, model) if h == other]
    human = [h for h, _ in agreed]
    pred = [m for _, m in agreed]
    majority_label, majority_n = Counter(human).most_common(1)[0] if human else (None, 0)
    return {
        "n": len(a),
        "model_vs_A": {"acc": acc(model, a), "kappa": kappa(a, model)},
        "model_vs_B": {"acc": acc(model, b), "kappa": kappa(b, model)},
        "A_vs_B": {"acc": acc(a, b), "kappa": kappa(a, b)},
        "agreed": {
            "n": len(agreed),
            "human_distribution": dict(Counter(human)),
            "model_distribution": dict(Counter(pred)),
            "model_acc": acc(pred, human),
            "majority_label": majority_label,
            "majority_acc": majority_n / len(human) if human else float("nan"),
            "kappa": kappa(human, pred),
            "macro_f1": float(f1_score(human, pred, labels=LABELS, average="macro", zero_division=0)) if human else float("nan"),
            "confusion": confusion_matrix(human, pred, labels=LABELS).tolist() if human else [],
        },
    }


def beats_majority(table: dict) -> bool:
    ag = table["agreed"]
    return ag["n"] > 0 and ag["model_acc"] > ag["majority_acc"]


def print_table(name: str, t: dict) -> None:
    ag = t["agreed"]
    print(f"\n=== {name} ===  (pilot items with text: {t['n']})")
    print(f"{'comparison':<22}{'accuracy':>10}{'kappa':>9}")
    for key, label in (("model_vs_A", "model vs A"), ("model_vs_B", "model vs B"), ("A_vs_B", "A vs B")):
        print(f"{label:<22}{t[key]['acc']:>10.3f}{t[key]['kappa']:>9.3f}")
    print(f"agreed subset n={ag['n']}  human {ag['human_distribution']}  model {ag['model_distribution']}")
    print(f"  model acc {ag['model_acc']:.3f} | majority baseline (always {ag['majority_label']}) "
          f"{ag['majority_acc']:.3f} | kappa {ag['kappa']:.3f} | macro-F1 {ag['macro_f1']:.3f}")
    print(f"  confusion, rows human / cols model {LABELS}:")
    for lab, row in zip(LABELS, ag["confusion"]):
        print(f"    {lab:<8} {row}")
    print(f"  beats majority baseline: {'YES' if beats_majority(t) else 'NO'}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", default=["tfidf", "zeroshot"], choices=["tfidf", "zeroshot"])
    ap.add_argument("--mygov-root", type=Path, default=None, help="default: POLICYLENS_INDIAN_SOURCE_ROOT")
    ap.add_argument("--annotator-a", type=Path, default=None)
    ap.add_argument("--annotator-b", type=Path, default=None)
    ap.add_argument("--target", default=None, help="zero-shot stance target (default: from the MyGov title)")
    ap.add_argument("--allow-download", action="store_true")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # the target contains an en dash

    from ml.pipeline.sources import MYGOV_TITLE, load_mygov_source
    from ml.pipeline.stance import ZEROSHOT_UNCLEAR_THRESHOLD, load_stance_classifier, stance_target_from_title

    da, db = default_annotator_files()
    pilot = load_pilot(args.annotator_a or da, args.annotator_b or db)
    texts = {r["source_record_id"]: r["original_text"] for r in load_mygov_source(args.mygov_root).rows}
    have = pilot[pilot.comment_id.isin(texts)].reset_index(drop=True)
    print(f"pilot items labelled by both annotators: {len(pilot)}; with loadable text: {len(have)} "
          f"(missing: {len(pilot) - len(have)}, left out as named sign-off/mention or blank)")
    target = args.target or stance_target_from_title(MYGOV_TITLE)
    a, b = have.A.tolist(), have.B.tolist()

    verdicts = {}
    for kind in args.models:
        clf = load_stance_classifier(kind, target=target, allow_download=args.allow_download)
        results = clf.predict_batch([(texts[cid], target if kind == "zeroshot" else "", "") for cid in have.comment_id])
        model = [r.label for r in results]
        table = pilot_table(a, b, model)
        print_table(f"{kind}  ({clf.model_name}, {clf.version_string})", table)
        verdicts[kind] = beats_majority(table)
        if kind == "zeroshot":
            print(f"  hypotheses target: {target!r}; Unclear below p={ZEROSHOT_UNCLEAR_THRESHOLD}")
            print("  threshold sensitivity (NOT used to choose the default; the threshold was fixed beforehand):")
            names = ["Support", "Oppose", "Neutral"]
            for t in (0.4, 0.5, 0.6):
                preds = []
                for p in clf.last_probabilities:
                    best = max(names, key=lambda k: p[k])
                    preds.append(best if p[best] >= t else "Unclear")
                ag = pilot_table(a, b, preds)["agreed"]
                print(f"    p<{t:.1f} -> Unclear: agreed-subset acc {ag['model_acc']:.3f}, kappa {ag['kappa']:.3f}, "
                      f"Unclear predicted {ag['model_distribution'].get('Unclear', 0)}")
    print("\nverdict (agreed-subset accuracy > majority baseline):",
          ", ".join(f"{k}: {'beats' if v else 'does not beat'}" for k, v in verdicts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
