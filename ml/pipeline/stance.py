"""Provisional stance classifier (implements
backend.app.ml_interfaces.StanceClassifier) over a saved TF-IDF + Logistic
Regression run, models/stance/tfidf_logreg_v1 by default
(POLICYLENS_STANCE_MODEL_DIR overrides).

That run was trained on 175 single-annotator, non-adjudicated comments
(training_metadata.json: "gold_standard_claim": "NOT MADE"), so every
prediction it makes is stored with source="model" and is shown as
PROVISIONAL until human labels replace it. Confidence is left empty: an
uncalibrated LogReg on that little data is overconfident (the same rule as
ml/indian_stance/predict.py).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from backend.app.config import REPO_ROOT
from backend.app.ml_interfaces.stance_classifier import StanceClassifier, StancePredictionResult

DEFAULT_STANCE_MODEL_DIR = REPO_ROOT / "models" / "stance" / "tfidf_logreg_v1"
PROVISIONAL_NOTE = (
    "PROVISIONAL model prediction (trained on single-annotator, non-adjudicated labels); "
    "not human-validated."
)


class StanceModelUnavailable(RuntimeError):
    pass


class TfidfLogRegProvisionalStanceClassifier(StanceClassifier):
    def __init__(self, artifact_dir: Path | None = None):
        self.artifact_dir = Path(artifact_dir or os.environ.get("POLICYLENS_STANCE_MODEL_DIR", DEFAULT_STANCE_MODEL_DIR))
        if not self.artifact_dir.is_dir():
            raise StanceModelUnavailable(f"No stance model at {self.artifact_dir}")
        from ml.stance_classification.tfidf_logreg import TfidfLogRegStanceModel

        try:
            self._model = TfidfLogRegStanceModel.load(self.artifact_dir)  # verifies artifact SHA-256s
        except Exception as e:
            raise StanceModelUnavailable(f"Could not load stance model from {self.artifact_dir}: {e}") from e
        self.metadata = json.loads((self.artifact_dir / "training_metadata.json").read_text(encoding="utf-8"))
        self.version_string = self.artifact_dir.name
        self.model_name = self.artifact_dir.name
        self.source_data_hash = self.metadata.get("split_manifest_source_sha256")
        self.config = {"artifact_dir": self.artifact_dir.name, "provisional": True,
                       "gold_standard_claim": self.metadata.get("gold_standard_claim")}
        self.last_probabilities: list[dict[str, float]] = []

    def predict(self, comment_text: str, policy_context: str = "", policy_section: str = "") -> StancePredictionResult:
        return self.predict_batch([(comment_text, policy_context, policy_section)])[0]

    def predict_batch(self, items: list[tuple[str, str, str]]) -> list[StancePredictionResult]:
        labels = self._model.predict([text for text, _, _ in items])
        # confidence=0.0 is a placeholder required by the dataclass; it is not stored (see module docstring).
        return [StancePredictionResult(label, None, 0.0, self.version_string) for label in labels]


# ---- zero-shot multilingual NLI stance --------------------------------------------

DEFAULT_ZEROSHOT_MODEL = "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7"
# Fixed before evaluation (not tuned on the pilot items). {target} is the policy, e.g.
# "the draft Government Open Data Use License – India". English hypotheses work for
# Hindi premises: the model was trained on multilingual NLI.
ZEROSHOT_HYPOTHESES = {
    "Support": "The writer is in favour of {target}.",
    "Oppose": "The writer is against {target}.",
    "Neutral": "The writer neither supports nor opposes {target}.",
}
ZEROSHOT_UNCLEAR_THRESHOLD = 0.5  # top class probability below this -> Unclear


def zero_shot_decide(entailment_logits, labels: list[str], threshold: float = ZEROSHOT_UNCLEAR_THRESHOLD):
    """Softmax over the entailment logits of the candidate hypotheses (the
    standard single-label zero-shot rule). Returns (label, probabilities);
    the label is "Unclear" when no hypothesis reaches `threshold`."""
    import numpy as np

    z = np.asarray(entailment_logits, dtype=float)
    p = np.exp(z - z.max())
    p /= p.sum()
    probs = {lab: float(v) for lab, v in zip(labels, p)}
    best = max(probs, key=probs.get)
    return (best if probs[best] >= threshold else "Unclear"), probs


def stance_target_from_title(title: str) -> str:
    """'Northvale Draft Active Travel Plan (synthetic demo)' -> 'the Northvale Draft Active Travel Plan'."""
    import re

    core = re.sub(r"\s*\([^)]*\)\s*$", "", title).strip()
    return core if core.lower().startswith("the ") else f"the {core}"


ZEROSHOT_NOTE = (
    "PROVISIONAL zero-shot NLI prediction (no stance training data; not human-validated)."
)


class ZeroShotNliStanceClassifier(StanceClassifier):
    """Provisional stance from a multilingual NLI model, no stance training data.
    `policy_context` in each item is the stance target (falls back to `target`)."""

    def __init__(self, target: str | None = None, model_name: str | None = None, allow_download: bool = False,
                 threshold: float = ZEROSHOT_UNCLEAR_THRESHOLD, batch_size: int = 16):
        import ml.pipeline  # noqa: F401  (USE_TF=0 etc.)

        self.model_name = model_name or os.environ.get("POLICYLENS_ZEROSHOT_MODEL", DEFAULT_ZEROSHOT_MODEL)
        self.target, self.threshold, self.batch_size = target, threshold, batch_size
        try:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
            from transformers.utils import logging as hf_logging

            hf_logging.set_verbosity_error()
            self._tok = AutoTokenizer.from_pretrained(self.model_name, local_files_only=not allow_download)
            self._model = AutoModelForSequenceClassification.from_pretrained(
                self.model_name, local_files_only=not allow_download)
        except Exception as e:
            hint = "" if allow_download else " (not in the local cache; rerun with --allow-download)"
            raise StanceModelUnavailable(f"Could not load zero-shot model {self.model_name}{hint}: {e}") from e
        self._model.eval()
        self._torch = torch
        label2id = {k.lower(): v for k, v in self._model.config.label2id.items()}
        if "entailment" not in label2id:
            raise StanceModelUnavailable(f"{self.model_name} has no 'entailment' label; not an NLI model")
        self._entail = label2id["entailment"]
        self.revision = getattr(self._model.config, "_commit_hash", None) or "unknown"
        import hashlib

        # Predictions depend on the target wording, so it is part of the version.
        target_hash = hashlib.sha256((target or "").encode("utf-8")).hexdigest()[:8]
        self.version_string = f"zeroshot-t{threshold:g}-{self.revision[:10]}-{target_hash}"
        self.source_data_hash = None
        self.last_probabilities: list[dict[str, float]] = []

    @property
    def config(self) -> dict:
        return {"model": self.model_name, "revision": self.revision, "hypotheses": ZEROSHOT_HYPOTHESES,
                "unclear_threshold": self.threshold, "target": self.target, "provisional": True,
                "training_data": "none for stance (zero-shot NLI)"}

    def _entailment_logits(self, pairs: list[tuple[str, str]]) -> list[float]:
        torch, out = self._torch, [0.0] * len(pairs)
        order = sorted(range(len(pairs)), key=lambda i: len(pairs[i][0]))  # less padding per batch
        for s in range(0, len(order), self.batch_size):
            idx = order[s : s + self.batch_size]
            enc = self._tok([pairs[i][0] for i in idx], [pairs[i][1] for i in idx], truncation="only_first",
                            max_length=320, padding=True, return_tensors="pt")
            with torch.no_grad():
                logits = self._model(**enc).logits[:, self._entail]
            for i, v in zip(idx, logits.tolist()):
                out[i] = v
        return out

    def predict(self, comment_text: str, policy_context: str = "", policy_section: str = "") -> StancePredictionResult:
        return self.predict_batch([(comment_text, policy_context, policy_section)])[0]

    def predict_batch(self, items: list[tuple[str, str, str]]) -> list[StancePredictionResult]:
        labels = list(ZEROSHOT_HYPOTHESES)
        pairs = []
        for text, context, _ in items:
            target = context or self.target
            if not target:
                raise ValueError("zero-shot stance needs a target (policy_context or target=)")
            pairs += [(text if text.strip() else ".", ZEROSHOT_HYPOTHESES[lab].format(target=target)) for lab in labels]
        logits = self._entailment_logits(pairs)
        results, self.last_probabilities = [], []
        for i in range(len(items)):
            label, probs = zero_shot_decide(logits[i * 3 : i * 3 + 3], labels, self.threshold)
            self.last_probabilities.append(probs)
            results.append(StancePredictionResult(label, None, 0.0, self.version_string))
        return results


def load_stance_classifier(kind: str | None = None, target: str | None = None, allow_download: bool = False):
    """kind: 'tfidf', 'zeroshot' or 'ollama' (experimental; default: POLICYLENS_STANCE_MODEL, else
    DEFAULT_STANCE_MODEL). An unreachable Ollama or a missing Ollama model raises StanceModelUnavailable."""
    kind = (kind or os.environ.get("POLICYLENS_STANCE_MODEL") or DEFAULT_STANCE_MODEL).lower()
    if kind == "tfidf":
        return TfidfLogRegProvisionalStanceClassifier()
    if kind == "zeroshot":
        return ZeroShotNliStanceClassifier(target=target, allow_download=allow_download)
    if kind == "ollama":
        from ml.pipeline.ollama_stance import OllamaStanceClassifier, OllamaUnavailable

        try:
            return OllamaStanceClassifier()
        except OllamaUnavailable as e:
            raise StanceModelUnavailable(str(e)) from e
    raise ValueError(f"unknown stance model {kind!r}; use 'tfidf', 'zeroshot' or 'ollama'")


# Default stance model, except for the MyGov demo (scripts/run_demo.py --mygov), which uses
# "zeroshot". Evidence from ml/pipeline/evaluate_stance_pilot.py on the 49 MyGov pilot items
# (2026-12-12):
#   - zero-shot agrees better with both annotators: Cohen's kappa 0.248 vs A and 0.249 vs B,
#     against 0.059 and 0.159 for tf-idf; on the 36 items A and B agree on, kappa 0.341 vs 0.117;
#   - it is multilingual, so it labels the Devanagari comments: of the 14 in the MyGov set,
#     tf-idf labels all 14 Unclear, zero-shot gives 9 Support / 5 Neutral (not yet checked
#     against human labels);
#   - but its accuracy on the agreed items only TIES the always-Support baseline (0.583 each;
#     tf-idf 0.417), and it never predicted Oppose there. With n=36 this is weak evidence.
# Either way its output is PROVISIONAL, like tf-idf's. tf-idf stays the default elsewhere: it
# needs no 560 MB download, and the synthetic demo is English only.
DEFAULT_STANCE_MODEL = "tfidf"
