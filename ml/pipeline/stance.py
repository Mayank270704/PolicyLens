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

    def predict(self, comment_text: str, policy_context: str = "", policy_section: str = "") -> StancePredictionResult:
        return self.predict_batch([(comment_text, policy_context, policy_section)])[0]

    def predict_batch(self, items: list[tuple[str, str, str]]) -> list[StancePredictionResult]:
        labels = self._model.predict([text for text, _, _ in items])
        # confidence=0.0 is a placeholder required by the dataclass; it is not stored (see module docstring).
        return [StancePredictionResult(label, None, 0.0, self.version_string) for label in labels]
