"""Experiment families A-C. Hyperparameters are fixed in advance (no tuning on evaluation rows).

A  classical: word 1-2 + char_wb 2-5 TF-IDF without a stopword list (negations stay), optional target words and
   target x word crosses; class-balanced LogisticRegression or LinearSVC.
B  embeddings: frozen sentence encoder (cached locally), [u], [v] or [u, v, |u-v|, u*v]; balanced LogReg.
C  zero-shot NLI (mDeBERTa, cached): target-aware hypotheses; low confidence is a review flag, not a class.
"""
from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import HashingVectorizer, TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.svm import LinearSVC

from ml.external_datasets.textnorm import text_key

from .data import Example

SEED = 20261221
WORD_PATTERN = r"(?u)\b\w[\w'’]*\b"  # keeps "no", "not", "don't"; no stopword list anywhere
EMB_CACHE = Path(os.environ.get("POLICYLENS_PHASE3_CACHE", "M:/cache/policylens_phase3"))
DEFAULT_ENCODER = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


# ---- A: classical ------------------------------------------------------------------------------------

class TfidfFeatures:
    """mode: 'text' (comment only), 'target' (target only: shortcut baseline) or 'pair' (both + crosses)."""

    def __init__(self, mode: str):
        if mode not in {"text", "target", "pair"}:
            raise ValueError(mode)
        self.mode = mode
        self.word = TfidfVectorizer(ngram_range=(1, 2), token_pattern=WORD_PATTERN, min_df=2, sublinear_tf=True,
                                    max_features=200_000, dtype=np.float32)
        self.char = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=2, sublinear_tf=True,
                                    max_features=300_000, dtype=np.float32)
        self.tgt = TfidfVectorizer(ngram_range=(1, 2), token_pattern=WORD_PATTERN, sublinear_tf=True,
                                   dtype=np.float32)
        self.cross = HashingVectorizer(n_features=2**18, tokenizer=str.split, token_pattern=None, lowercase=False,
                                       alternate_sign=False, binary=True, norm="l2", dtype=np.float32)

    @staticmethod
    def _crosses(rows):
        import re

        for r in rows:
            prefix = hashlib.sha256(text_key(r.target).encode()).hexdigest()[:12] + "_"
            yield " ".join(prefix + w for w in re.findall(WORD_PATTERN, text_key(r.text)))

    def fit(self, rows: list[Example]) -> "TfidfFeatures":
        if self.mode != "target":
            texts = [text_key(r.text) for r in rows]
            self.word.fit(texts)
            self.char.fit(texts)
        if self.mode != "text":
            self.tgt.fit([text_key(r.target) for r in rows])
        return self

    def transform(self, rows: list[Example]):
        blocks = []
        if self.mode != "target":
            texts = [text_key(r.text) for r in rows]
            blocks += [self.word.transform(texts), self.char.transform(texts)]
        if self.mode != "text":
            blocks.append(self.tgt.transform([text_key(r.target) for r in rows]))
        if self.mode == "pair":
            blocks.append(self.cross.transform(self._crosses(rows)))
        return hstack(blocks, format="csr")


def classifier(kind: str):
    if kind == "logreg":
        return LogisticRegression(C=1.0, class_weight="balanced", max_iter=3000, random_state=SEED)
    if kind == "svm":
        return LinearSVC(C=0.5, class_weight="balanced", max_iter=10_000, random_state=SEED)
    raise ValueError(kind)


class ClassicalModel:
    def __init__(self, mode: str, kind: str, extra=None):
        self.features, self.clf, self.extra = TfidfFeatures(mode), classifier(kind), extra

    def _x(self, rows, fit=False):
        x = self.features.fit(rows).transform(rows) if fit else self.features.transform(rows)
        if self.extra is not None:
            x = hstack([x, csr_matrix(self.extra(rows, fit))], format="csr")
        return x

    def fit(self, rows, labels):
        self.clf.fit(self._x(rows, fit=True), labels)
        return self

    def predict(self, rows):
        return self.clf.predict(self._x(rows)).tolist()


# ---- B: frozen sentence embeddings -----------------------------------------------------------------

class Encoder:
    """Reuses the application's MiniLM provider (mean pooling, local files only). Embeddings of unique strings
    are cached as .npy under EMB_CACHE, keyed by model and content hash; the cache holds vectors, not text."""

    def __init__(self, model_name: str = DEFAULT_ENCODER):
        import ml.pipeline  # noqa: F401  (USE_TF=0 before transformers)
        from ml.pipeline.embeddings import MiniLMEmbeddingProvider

        self.name = model_name
        self._provider = None
        self._make = lambda: MiniLMEmbeddingProvider(model_name, allow_download=False)
        self.dir = EMB_CACHE / "emb" / model_name.replace("/", "__")

    def encode(self, texts: list[str]) -> np.ndarray:
        uniq = sorted(set(texts))
        key = hashlib.sha256(("\x1e".join(uniq)).encode("utf-8")).hexdigest()[:24]
        path = self.dir / f"{key}.npy"
        if path.exists():
            mat = np.load(path, allow_pickle=False)
        else:
            if self._provider is None:
                self._provider = self._make()
            # Length-sorted batches pad far less; rows are put back in `uniq` order before caching.
            order = sorted(range(len(uniq)), key=lambda i: len(uniq[i]))
            done = np.asarray(self._provider.embed([uniq[i] for i in order]), dtype=np.float32)
            mat = np.empty_like(done)
            mat[order] = done
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp.npy")
            np.save(tmp, mat, allow_pickle=False)
            os.replace(tmp, path)
        index = {t: i for i, t in enumerate(uniq)}
        return mat[[index[t] for t in texts]]


def embedding_features(enc: Encoder, rows: list[Example], mode: str) -> np.ndarray:
    u = enc.encode([r.text for r in rows]) if mode != "target" else None
    v = enc.encode([r.target for r in rows]) if mode != "text" else None
    if mode == "text":
        return u
    if mode == "target":
        return v
    if mode == "pair":
        return np.hstack([u, v, np.abs(u - v), u * v])
    raise ValueError(mode)


class EmbeddingModel:
    def __init__(self, enc: Encoder, mode: str):
        self.enc, self.mode = enc, mode
        self.clf = LogisticRegression(C=1.0, class_weight="balanced", max_iter=5000, random_state=SEED)

    def fit(self, rows, labels):
        self.clf.fit(embedding_features(self.enc, rows, self.mode), labels)
        return self

    def predict(self, rows):
        return self.clf.predict(embedding_features(self.enc, rows, self.mode)).tolist()


# ---- C: zero-shot NLI ------------------------------------------------------------------------------

# Hypotheses keyed by canonical stance; each task maps them onto its own labels. Fixed before evaluation.
HYPOTHESES = {
    "app": {  # the application's current set (ml/pipeline/stance.py)
        "Support": "The writer is in favour of {target}.",
        "Oppose": "The writer is against {target}.",
        "Neutral": "The writer neither supports nor opposes {target}.",
    },
    "v2": {
        "Support": "The writer supports {target} or agrees with it.",
        "Oppose": "The writer opposes {target}, criticises it, or wants it rejected or withdrawn.",
        "Neutral": "The writer only asks about or gives information on {target}, without taking a side.",
        "Unclear": "The writer's view of {target} is mixed, conditional, or impossible to tell.",
        "None": "The text does not express any position on {target}.",
        "Yes": "The writer's answer to the question \"{target}\" is yes.",
        "No": "The writer's answer to the question \"{target}\" is no.",
    },
}
# task label -> canonical hypothesis key, per hypothesis set
TASK_HYPOTHESES = {
    "vast": {"app": {"pro": "Support", "con": "Oppose", "neutral": "Neutral"},
             "v2": {"pro": "Support", "con": "Oppose", "neutral": "Neutral"}},
    "semeval": {"app": {"FAVOR": "Support", "AGAINST": "Oppose", "NONE": "Neutral"},
                "v2": {"FAVOR": "Support", "AGAINST": "Oppose", "NONE": "None"}},
    "xstance": {"app": {"FAVOR": "Support", "AGAINST": "Oppose"},
                "v2": {"FAVOR": "Yes", "AGAINST": "No"}},
    "canada": {"app": {"Support": "Support", "Oppose": "Oppose", "Neutral": "Neutral"},
               "v2": {"Support": "Support", "Oppose": "Oppose", "Neutral": "Neutral", "Unclear": "Unclear"}},
}
REVIEW_FLAG_BELOW = 0.5


class ZeroShot:
    def __init__(self, task: str, hyp_set: str, nli=None):
        from ml.pipeline.stance import ZeroShotNliStanceClassifier

        self.task, self.hyp_set = task, hyp_set
        self.mapping = TASK_HYPOTHESES[task][hyp_set]
        self.nli = nli or ZeroShotNliStanceClassifier(target="(per item)")
        self.review_flags = 0
        self.last_probs: list[dict] = []

    def fit(self, rows, labels):
        return self  # no training

    def predict(self, rows):
        from ml.pipeline.stance import zero_shot_decide

        labels = list(self.mapping)
        pairs = [(r.text if r.text.strip() else ".", HYPOTHESES[self.hyp_set][self.mapping[lab]].format(target=r.target))
                 for r in rows for lab in labels]
        logits = self.nli._entailment_logits(pairs)
        out, self.last_probs, k = [], [], len(labels)
        for i in range(len(rows)):
            # Argmax over the task's own hypotheses. The application's threshold rule (Unclear when the top
            # probability < 0.5) is reproduced only for the 'app' set on the four-class Canadian task.
            threshold = REVIEW_FLAG_BELOW if (self.hyp_set == "app" and self.task == "canada") else 0.0
            label, probs = zero_shot_decide(logits[i * k:(i + 1) * k], labels, threshold)
            self.last_probs.append(probs)
            out.append(label)
        self.review_flags = sum(max(p.values()) < REVIEW_FLAG_BELOW for p in self.last_probs)
        return out


def timed(fn, *args):
    t = time.perf_counter()
    out = fn(*args)
    return out, time.perf_counter() - t
