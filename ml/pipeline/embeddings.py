"""Embedding providers for concern grouping (implements
backend.app.ml_interfaces.EmbeddingProvider).

Primary: sentence-transformers/all-MiniLM-L6-v2, the model the semantic-
grouping experiment plan specifies, run through plain transformers + mean
pooling (the installed sentence-transformers package cannot be imported in
this environment because of a TensorFlow/Keras conflict). Fallback:
TF-IDF + truncated SVD, used only when the MiniLM weights are unavailable;
the clustering run records which provider produced its vectors.
"""
from __future__ import annotations

import numpy as np

import ml.pipeline  # noqa: F401
from backend.app.ml_interfaces.embedding_provider import EmbeddingProvider

MINILM = "sentence-transformers/all-MiniLM-L6-v2"


class EmbeddingUnavailable(RuntimeError):
    pass


def _l2_normalize(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


class MiniLMEmbeddingProvider(EmbeddingProvider):
    def __init__(self, model_name: str = MINILM, allow_download: bool = False, batch_size: int = 32):
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer

            self._tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=not allow_download)
            self._model = AutoModel.from_pretrained(model_name, local_files_only=not allow_download)
        except Exception as e:
            raise EmbeddingUnavailable(f"Could not load {model_name}: {e}") from e
        self._model.eval()
        self._torch = torch
        self._name = model_name
        self._batch_size = batch_size

    def embed(self, texts: list[str]) -> list[list[float]]:
        torch = self._torch
        chunks = []
        for i in range(0, len(texts), self._batch_size):
            enc = self._tokenizer(texts[i : i + self._batch_size], truncation=True, max_length=256,
                                  padding=True, return_tensors="pt")
            with torch.no_grad():
                hidden = self._model(**enc).last_hidden_state
            mask = enc["attention_mask"].unsqueeze(-1).float()
            pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
            chunks.append(pooled.numpy())
        return _l2_normalize(np.vstack(chunks)).tolist() if chunks else []

    @property
    def model_name(self) -> str:
        return self._name

    @property
    def dimension(self) -> int:
        return int(self._model.config.hidden_size)


class TfidfSvdEmbeddingProvider(EmbeddingProvider):
    """Corpus-fitted fallback: no download, no pretrained weights."""

    def __init__(self, n_components: int = 100, seed: int = 0):
        self._n = n_components
        self._seed = seed
        self._dim = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        from sklearn.decomposition import TruncatedSVD
        from sklearn.feature_extraction.text import TfidfVectorizer

        X = TfidfVectorizer(stop_words="english", sublinear_tf=True, min_df=1).fit_transform(texts)
        n = max(2, min(self._n, X.shape[0] - 1, X.shape[1] - 1))
        Z = TruncatedSVD(n_components=n, random_state=self._seed).fit_transform(X)
        self._dim = Z.shape[1]
        return _l2_normalize(Z).tolist()

    @property
    def model_name(self) -> str:
        return "tfidf-svd"

    @property
    def dimension(self) -> int:
        return self._dim


def load_embedding_provider(allow_download: bool = False) -> EmbeddingProvider:
    """POLICYLENS_EMBEDDING_MODEL overrides the model, e.g.
    sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 for Hindi/Hinglish comments."""
    import os

    try:
        return MiniLMEmbeddingProvider(os.environ.get("POLICYLENS_EMBEDDING_MODEL") or MINILM, allow_download=allow_download)
    except EmbeddingUnavailable as e:
        print(f"[embeddings] {e}\n[embeddings] falling back to TF-IDF + SVD vectors")
        return TfidfSvdEmbeddingProvider()
