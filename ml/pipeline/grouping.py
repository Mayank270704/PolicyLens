"""Concern grouping (implements backend.app.ml_interfaces.ConcernGrouper).

HDBSCAN first, as SEMANTIC_GROUPING_EXPERIMENT_PLAN.md specifies, so
comments that fit no group stay unassigned (noise) instead of being forced
into one. HDBSCAN on a few hundred short comments in 384 dimensions often
calls most points noise; when it finds fewer than two groups or leaves more
than MAX_NOISE_SHARE unassigned, K-Means is used instead and the run
records that. Stance is never an input.

Choosing k: silhouette scores on short comments about one policy are flat
and tiny (all below 0.13 for k = 2..12 on the demo set), so picking the
maximum is close to arbitrary and tends to return one giant cluster. K-Means
therefore uses the rule of thumb k = sqrt(n / 2), clamped to [2, MAX_K], or
POLICYLENS_CLUSTER_K when set. The silhouette of the chosen k is recorded so
a weak structure is visible rather than hidden.
"""
from __future__ import annotations

import math
import os

import numpy as np

from backend.app.ml_interfaces.concern_grouping import ClusterAssignment, ConcernGrouper

MAX_NOISE_SHARE = 0.5
MIN_COMMENTS = 6
MAX_K = 15


class AdaptiveConcernGrouper(ConcernGrouper):
    def __init__(self, seed: int = 0, k: int | None = None):
        self.seed = seed
        env_k = os.environ.get("POLICYLENS_CLUSTER_K", "").strip()
        self.k = k or (int(env_k) if env_k else None)
        self._method = "unfitted"
        self.params: dict = {}

    @property
    def method_name(self) -> str:
        return self._method

    def fit_predict(self, comment_ids: list[int], embeddings: list[list[float]]) -> list[ClusterAssignment]:
        n = len(comment_ids)
        if n < MIN_COMMENTS:
            raise ValueError(f"Need at least {MIN_COMMENTS} comments to group, got {n}")
        X = np.asarray(embeddings, dtype=np.float64)
        labels = self._hdbscan(X)
        n_clusters = len(set(labels) - {-1})
        noise_share = float(np.mean(labels == -1))
        if n_clusters < 2 or noise_share > MAX_NOISE_SHARE:
            self.params["hdbscan_rejected"] = {"clusters": n_clusters, "noise_share": round(noise_share, 3)}
            labels = self._kmeans(X)
        return [ClusterAssignment(cid, int(lab), int(lab) == -1) for cid, lab in zip(comment_ids, labels)]

    def _hdbscan(self, X: np.ndarray) -> np.ndarray:
        from sklearn.cluster import HDBSCAN

        min_cluster_size = max(3, round(len(X) * 0.03))
        self._method = "hdbscan"
        self.params = {"min_cluster_size": min_cluster_size, "metric": "euclidean_on_l2_normalized"}
        return HDBSCAN(min_cluster_size=min_cluster_size, metric="euclidean", copy=True).fit_predict(X)

    def _kmeans(self, X: np.ndarray) -> np.ndarray:
        from sklearn.cluster import KMeans
        from sklearn.metrics import silhouette_score

        k = self.k or round(math.sqrt(len(X) / 2))
        k = max(2, min(k, MAX_K, len(X) - 1))
        labels = KMeans(n_clusters=k, n_init=10, random_state=self.seed).fit_predict(X)
        self._method = "kmeans"
        self.params.update({
            "k": int(k), "k_rule": "POLICYLENS_CLUSTER_K" if self.k else "sqrt(n/2)",
            "silhouette_cosine": round(float(silhouette_score(X, labels, metric="cosine")), 4), "seed": self.seed,
        })
        return labels
